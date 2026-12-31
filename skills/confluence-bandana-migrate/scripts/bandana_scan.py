#!/usr/bin/env python3
"""Command line of confluence-bandana-migrate: scan, plan, generate, fix-imports and verify.

Exit codes: 0 complete; 1 ``verify --require-pass`` did not pass; 2 incomplete inspection or an error; 3 a helper
refused; 64 a usage error. Run it as ``python3 -I <skill-directory>/scripts/bandana_scan.py <subcommand> ...``.
"""

from __future__ import annotations

import os
import sys

# python3 -I still writes bytecode: keep the installed skill directory free of __pycache__
sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import argparse  # noqa: E402
import hashlib  # noqa: E402
import traceback  # noqa: E402
from pathlib import Path  # noqa: E402
from typing import List, Optional, Sequence  # noqa: E402

from bandana import catalog, classify, generate, jar, model, planmodel, report, verify  # noqa: E402
from bandana import scan as scanner  # noqa: E402

EXIT_OK = 0
EXIT_NOT_PASSED = 1
EXIT_INCOMPLETE = 2
EXIT_REFUSED = 3
EXIT_USAGE = 64


class _Parser(argparse.ArgumentParser):
    """argparse with usage errors raised as model.UsageError (exit 64) instead of exit 2."""

    def error(self, message: str) -> None:  # type: ignore[override]
        raise model.UsageError('{}: {}'.format(self.prog, message))


def _parser() -> argparse.ArgumentParser:
    parser = _Parser(prog='bandana_scan.py', description='Find and migrate Confluence Bandana storage.')
    commands = parser.add_subparsers(dest='command', parser_class=_Parser)
    commands.required = True

    scan_cmd = commands.add_parser('scan', help='detect Bandana use in source, build files and built jars')
    scan_cmd.add_argument('--root', action='append', required=True, metavar='DIR')
    scan_cmd.add_argument('--jar', action='append', default=[], metavar='JAR')
    scan_cmd.add_argument('--build-log', metavar='FILE')
    scan_cmd.add_argument('--exclude-package', action='append', default=[], metavar='PKG')
    scan_cmd.add_argument('--exclude-path', action='append', default=[], metavar='GLOB')
    scan_cmd.add_argument('--out', required=True, metavar='SCAN_JSON')

    plan_cmd = commands.add_parser('plan', help='classify a scan into sites, decisions and a status')
    plan_cmd.add_argument('--scan', required=True, metavar='SCAN_JSON')
    plan_cmd.add_argument('--decisions', metavar='DECISIONS_JSON')
    plan_cmd.add_argument('--later-11-only', action='store_true')
    plan_cmd.add_argument('--out', required=True, metavar='PLAN_JSON')

    gen_cmd = commands.add_parser('generate', help='write the upgrade task and reader from the plan')
    gen_cmd.add_argument('--plan', required=True, metavar='PLAN_JSON')
    gen_cmd.add_argument('--root', required=True, metavar='DIR')
    gen_cmd.add_argument('--dry-run', action='store_true')
    gen_cmd.add_argument('--out', metavar='HELPER_JSON')

    fix_cmd = commands.add_parser('fix-imports', help='make the Bandana Import-Package entries optional')
    fix_cmd.add_argument('--plan', required=True, metavar='PLAN_JSON')
    fix_cmd.add_argument('--root', required=True, metavar='DIR')
    fix_cmd.add_argument('--jar', required=True, metavar='JAR')
    fix_cmd.add_argument('--dry-run', action='store_true')
    fix_cmd.add_argument('--out', metavar='HELPER_JSON')

    verify_cmd = commands.add_parser('verify', help='check a built jar in bridge or strict mode')
    verify_cmd.add_argument('--jar', required=True, metavar='JAR')
    verify_cmd.add_argument('--plan', required=True, metavar='PLAN_JSON')
    verify_cmd.add_argument('--scan', required=True, metavar='RESCAN_JSON')
    verify_cmd.add_argument('--mode', required=True, choices=list(catalog.VERIFY_MODES))
    verify_cmd.add_argument('--exclude-package', action='append', default=[], metavar='PKG')
    verify_cmd.add_argument('--exclude-path', action='append', default=[], metavar='GLOB')
    verify_cmd.add_argument('--require-pass', action='store_true')
    verify_cmd.add_argument('--accept-residue-from', metavar='PLAN_JSON')
    verify_cmd.add_argument('--out', required=True, metavar='VERIFY_JSON')
    return parser


def _file_ref(path: Path, relative_to: Path) -> planmodel.FileRef:
    digest = 'sha256:' + hashlib.sha256(path.read_bytes()).hexdigest()
    try:
        rel = os.path.relpath(str(path.resolve()), str(relative_to.resolve()))
    except ValueError:
        rel = path.name
    return planmodel.FileRef(path=Path(rel).as_posix(), sha256=digest)


def _write(path: Path, obj: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    model.write_json(path, model.to_json(obj))


def _write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, 'w', encoding='utf-8', newline='') as handle:
        handle.write(text)


def _require_file(value: str, what: str) -> Path:
    path = Path(value)
    if not path.is_file():
        raise model.UsageError('{} not found: {}'.format(what, value))
    return path


def _cmd_scan(args: argparse.Namespace) -> int:
    options = scanner.ScanOptions(
        roots=[Path(r) for r in args.root], jars=[Path(j) for j in args.jar],
        build_log=Path(args.build_log) if args.build_log else None,
        exclude_packages=list(args.exclude_package), exclude_paths=list(args.exclude_path))
    result = scanner.run_scan(options)
    out = Path(args.out)
    _write(out, result)
    print('scan: complete={} findings={} excluded={} -> {}'.format(
        'true' if result.complete else 'false', len(result.findings), len(result.excluded), out))
    return EXIT_OK if result.complete else EXIT_INCOMPLETE


def _cmd_plan(args: argparse.Namespace) -> int:
    scan_path = _require_file(args.scan, 'scan file')
    out = Path(args.out)
    result = model.load_scan(scan_path)
    answers = {}
    decisions_ref = None
    out_dir = out.parent if str(out.parent) else Path('.')
    out_dir.mkdir(parents=True, exist_ok=True)
    if args.decisions:
        decisions_path = _require_file(args.decisions, 'decisions file')
        answers = planmodel.load_decisions(decisions_path)
        decisions_ref = _file_ref(decisions_path, out_dir)
    plan = classify.build_plan(result, answers, later_11_only=args.later_11_only,
                               scan_ref=_file_ref(scan_path, out_dir), decisions_ref=decisions_ref)
    _write(out, plan)
    _write_text(out_dir / 'plan.md', report.render_plan_md(plan, result))
    _write_text(out_dir / 'report.md', report.render_report_md(plan, result))
    open_count = sum(1 for d in plan.decisions if d.blocking)
    print('plan: status={} sites={} reports={} decisions={} open={} -> {}'.format(
        plan.status, len(plan.sites), len(plan.reports), len(plan.decisions), open_count, out))
    return EXIT_OK if result.complete else EXIT_INCOMPLETE


def _same_directory(root: Path, module: str) -> bool:
    try:
        return root.resolve() == Path(module).resolve()
    except OSError:
        return False


def _helper_out(args: argparse.Namespace, result: planmodel.HelperResult) -> None:
    if args.out:
        _write(Path(args.out), result)


def _summary(name: str, result: planmodel.HelperResult, args: argparse.Namespace) -> None:
    details = ','.join(sorted({r.code for r in result.refusals})) or '-'
    target = ' -> {}'.format(args.out) if args.out else ''
    print('{}: result={} files={} refusals={}{}'.format(name, result.result, len(result.files), details, target))


def _run_helper(name: str, args: argparse.Namespace, call) -> int:
    plan = planmodel.load_plan(_require_file(args.plan, 'plan file'))
    root = Path(args.root)
    if not root.is_dir():
        raise model.UsageError('root not found: {}'.format(args.root))
    if not _same_directory(root, plan.module):
        raise model.UsageError('--root {} is not the module of the plan ({})'.format(args.root, plan.module))
    try:
        result = call(plan, root)
    except generate.Refused as refused:
        result = generate.refused_result(name, refused)
        _helper_out(args, result)
        _summary(name, result, args)
        for item in refused.refusals:
            print('{}: refused: {}: {}'.format(name, item.code, item.detail), file=sys.stderr)
        return EXIT_REFUSED
    except model.UsageError:
        raise
    except Exception:  # noqa: BLE001 - every other failure is an error result with exit 2
        traceback.print_exc()
        result = planmodel.helper_result(name, 'error')
        _helper_out(args, result)
        _summary(name, result, args)
        return EXIT_INCOMPLETE
    _helper_out(args, result)
    _summary(name, result, args)
    return EXIT_OK


def _cmd_generate(args: argparse.Namespace) -> int:
    return _run_helper('generate', args, lambda plan, root: generate.generate(plan, root, dry_run=args.dry_run))


def _cmd_fix_imports(args: argparse.Namespace) -> int:
    def call(plan: planmodel.Plan, root: Path) -> planmodel.HelperResult:
        jar_path = Path(args.jar)
        jar_scan = None
        if jar_path.is_file():
            jar_scan = jar.read_jar(jar_path, _display(jar_path, root), plan.excluded)
        return generate.fix_imports(plan, root, jar_scan, dry_run=args.dry_run)
    return _run_helper('fix-imports', args, call)


def _display(path: Path, root: Path) -> str:
    try:
        rel = os.path.relpath(str(path.resolve()), str(root.resolve()))
    except ValueError:
        return path.name
    return Path(rel).as_posix()


def _exclusions(args: argparse.Namespace) -> List[model.Exclusion]:
    items = [model.Exclusion(package=p, path=None, source='caller', codes=None) for p in args.exclude_package]
    items += [model.Exclusion(package=None, path=g, source='caller', codes=None) for g in args.exclude_path]
    return items


def _cmd_verify(args: argparse.Namespace) -> int:
    if args.accept_residue_from and not args.require_pass:
        raise model.UsageError('--accept-residue-from needs --require-pass')
    jar_path = _require_file(args.jar, 'jar')
    plan_path = _require_file(args.plan, 'plan file')
    rescan_path = _require_file(args.scan, 'scan file')
    plan = planmodel.load_plan(plan_path)
    rescan = model.load_scan(rescan_path)
    accept_from = None
    accept_path = None
    if args.accept_residue_from:
        accept_path = _require_file(args.accept_residue_from, 'plan file')
        accept_from = planmodel.load_plan(accept_path)
    out = Path(args.out)
    out_dir = out.parent if str(out.parent) else Path('.')
    out_dir.mkdir(parents=True, exist_ok=True)
    exclusions = _exclusions(args)
    merged = list(plan.excluded) + exclusions
    jar_scan = jar.read_jar(jar_path, _display(jar_path, out_dir), merged)
    result = verify.verify(jar_scan, plan, rescan, mode=args.mode, exclusions=exclusions)
    result.plan = _file_ref(plan_path, out_dir)
    result.rescan = _file_ref(rescan_path, out_dir)
    code = EXIT_OK
    if args.require_pass:
        code = verify.require_pass_exit(result, accept_from)
        result.require_pass = {
            'acceptedResidueFrom': _file_ref(accept_path, out_dir).path if accept_path is not None else None,
            'unacceptedResidue': verify.unaccepted_residue(result, accept_from),
            'exit': code,
        }
    if not result.complete:
        code = EXIT_INCOMPLETE
    _write(out, result)
    print('verify: mode={} verdict={} complete={} -> {}'.format(
        result.mode, result.verdict, 'true' if result.complete else 'false', out))
    return code


_COMMANDS = {
    'scan': _cmd_scan,
    'plan': _cmd_plan,
    'generate': _cmd_generate,
    'fix-imports': _cmd_fix_imports,
    'verify': _cmd_verify,
}


def main(argv: Optional[List[str]] = None) -> int:
    arguments: Sequence[str] = sys.argv[1:] if argv is None else argv
    try:
        args = _parser().parse_args(list(arguments))
        return _COMMANDS[args.command](args)
    except model.UsageError as exc:
        print('usage error: {}'.format(exc), file=sys.stderr)
        return EXIT_USAGE
    except SystemExit as exc:
        if exc.code in (0, None):
            return EXIT_OK
        return EXIT_USAGE
    except Exception:  # noqa: BLE001 - an unexpected failure is exit 2 with a traceback
        traceback.print_exc()
        return EXIT_INCOMPLETE


if __name__ == '__main__':
    sys.exit(main())
