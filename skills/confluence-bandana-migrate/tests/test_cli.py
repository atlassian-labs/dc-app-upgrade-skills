"""The command line: subcommands, exit codes, output files, dry runs, hash refusals and isolated mode."""

from __future__ import annotations

import contextlib
import hashlib
import io
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import support  # noqa: F401

import bandana_scan
from bandana import catalog, planmodel

import plan_fixtures as pf

BOARD_SETTINGS = '''package com.example.teamboard;

import com.atlassian.bandana.BandanaManager;
import com.atlassian.confluence.setup.bandana.ConfluenceBandanaContext;

public class BoardSettings {
    private static final String TITLE = "com.example.teamboard.title";
    private final BandanaManager bandana;

    public BoardSettings(BandanaManager bandana) {
        this.bandana = bandana;
    }

    public String getTitle() {
        return (String) bandana.getValue(ConfluenceBandanaContext.GLOBAL_CONTEXT, TITLE);
    }
}
'''

SPRING_XML = '''<?xml version="1.0" encoding="UTF-8"?>
<beans xmlns="http://www.springframework.org/schema/beans"
       xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance"
       xsi:schemaLocation="http://www.springframework.org/schema/beans
           http://www.springframework.org/schema/beans/spring-beans.xsd">
</beans>
'''


def run_main(args):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = bandana_scan.main(list(args))
    return code, out.getvalue(), err.getvalue()


class CliTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='bandana-test-')
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.module = pf.write_files(self.base / 'module', pf.java_module({
            'src/main/java/com/example/teamboard/BoardSettings.java': BOARD_SETTINGS,
            'src/main/resources/META-INF/spring/plugin-context.xml': SPRING_XML}))
        self.evidence = self.base / 'evidence'

    def scan(self, *extra):
        out = self.evidence / 'scan.json'
        code, stdout, _err = run_main(['scan', '--root', str(self.module), '--out', str(out)] + list(extra))
        return code, stdout, out

    def plan(self, *extra, scan_path=None):
        if scan_path is None:
            _code, _stdout, scan_path = self.scan()
        out = self.evidence / 'plan.json'
        code, stdout, _err = run_main(['plan', '--scan', str(scan_path), '--out', str(out)] + list(extra))
        return code, stdout, out

    def test_usage_errors(self):
        for args in ([], ['nope'], ['scan', '--out', 'x.json'], ['plan', '--scan'], ['verify', '--mode', 'loose'],
                     ['scan', '--root', str(self.base / 'missing'), '--out', str(self.base / 's.json')]):
            code, _out, err = run_main(args)
            self.assertEqual(code, 64, args)
            self.assertTrue(err, args)
        code, _out, _err = run_main(['verify', '--jar', 'a.jar', '--plan', 'p.json', '--scan', 's.json',
                                     '--mode', 'bridge', '--accept-residue-from', 'p.json', '--out', 'v.json'])
        self.assertEqual(code, 64)

    def test_help_exits_zero(self):
        code, out, _err = run_main(['--help'])
        self.assertEqual(code, 0)
        self.assertIn('scan', out)

    def test_scan_and_plan(self):
        code, stdout, scan_path = self.scan()
        self.assertEqual(code, 0, stdout)
        self.assertTrue(stdout.startswith('scan: complete=true'))
        data = json.loads(scan_path.read_text(encoding='utf-8'))
        self.assertEqual(data['schema'], catalog.SCAN_SCHEMA)
        code, stdout, plan_path = self.plan(scan_path=scan_path)
        self.assertEqual(code, 0)
        self.assertRegex(stdout.strip(), r'^plan: status=\S+ sites=\d+ reports=\d+ decisions=\d+ open=\d+ -> ')
        plan = planmodel.load_plan(plan_path)
        self.assertEqual(plan.status, 'applicable')
        self.assertEqual(plan.scan.path, 'scan.json')
        self.assertEqual(plan.scan.sha256, 'sha256:' + hashlib.sha256(scan_path.read_bytes()).hexdigest())
        self.assertTrue((self.evidence / 'plan.md').is_file())
        self.assertTrue((self.evidence / 'report.md').is_file())
        self.assertIn('global:_GLOBAL/com.example.teamboard.title', [s.id for s in plan.all_sites()])
        first = plan_path.read_bytes()
        self.plan(scan_path=scan_path)
        self.assertEqual(plan_path.read_bytes(), first, 'equal inputs give byte-equal plans')

    def test_plan_rejects_other_schema(self):
        wrong = self.base / 'wrong.json'
        wrong.write_text(json.dumps({'schema': 'something-else/1'}), encoding='utf-8')
        code, _out, _err = run_main(['plan', '--scan', str(wrong), '--out', str(self.base / 'p.json')])
        self.assertEqual(code, 64)

    def test_plan_with_decisions(self):
        _code, _stdout, scan_path = self.scan()
        decisions = self.evidence / 'decisions.json'
        decisions.write_text(json.dumps({
            'key-prefix@global:_GLOBAL/com.example.teamboard.title': {'answer': 'keep', 'source': 'user'},
            'value-format@global:_GLOBAL/gone': {'answer': 'report-only', 'source': 'user'},
        }), encoding='utf-8')
        code, _stdout, plan_path = self.plan('--decisions', str(decisions), scan_path=scan_path)
        self.assertEqual(code, 0)
        plan = planmodel.load_plan(plan_path)
        self.assertEqual(plan.decision('key-prefix@global:_GLOBAL/com.example.teamboard.title').state, 'answered')
        self.assertEqual([(i.id, i.reason) for i in plan.invalid_answers],
                         [('value-format@global:_GLOBAL/gone', 'stale')])
        self.assertEqual(plan.decisions_file.path, 'decisions.json')

    def test_incomplete_scan(self):
        bad_jar = self.base / 'broken.jar'
        bad_jar.write_bytes(b'not a zip file')
        code, _stdout, scan_path = self.scan('--jar', str(bad_jar))
        self.assertEqual(code, 2)
        self.assertTrue(scan_path.is_file())
        code, _stdout, plan_path = self.plan(scan_path=scan_path)
        self.assertEqual(code, 2)
        self.assertEqual(planmodel.load_plan(plan_path).status, 'uncertain')

    def test_generate_refused_while_decisions_are_open(self):
        # the task is generated in this version, but not while the release mode and the site's decisions are open
        _code, _stdout, plan_path = self.plan()
        out = self.evidence / 'generate.json'
        code, stdout, err = run_main(['generate', '--plan', str(plan_path), '--root', str(self.module),
                                      '--out', str(out)])
        self.assertEqual(code, 3)
        self.assertIn('result=refused', stdout)
        self.assertIn('plan-status: release mode is not decided', err)
        self.assertNotIn('held', err)
        result = json.loads(out.read_text(encoding='utf-8'))
        self.assertEqual(result['schema'], catalog.HELPER_SCHEMA)
        self.assertEqual(result['result'], 'refused')
        codes = [r['code'] for r in result['refusals']]
        self.assertIn('plan-status', codes)
        self.assertIn('open-blocking-decision', codes)
        self.assertNotIn('held', codes)

    def test_plan_again_after_generate_recognises_the_conversion(self):
        # plan and generate work on the module as it was before generate: a scan of the generated module gives a plan
        # whose task and quarantine are the existing conversion, whose sites do not include the reader's own reads,
        # and that generate refuses (existing-conversion) without writing a second package
        _code, _stdout, scan_path = self.scan()
        decisions = self.evidence / 'decisions.json'
        decisions.write_text(json.dumps({
            'key-prefix@global:_GLOBAL/com.example.teamboard.title': {'answer': 'keep', 'source': 'user'},
            'release-mode@module': {'answer': 'bridge', 'source': 'user'},
        }), encoding='utf-8')
        code, _stdout, plan_path = self.plan('--decisions', str(decisions), scan_path=scan_path)
        self.assertEqual(code, 0)
        first = planmodel.load_plan(plan_path)
        self.assertEqual(first.generation.existing_conversion, [])
        self.assertTrue(first.generation.available)
        package = 'com.example.teamboard.bandanamigration'
        self.assertEqual(first.task.package, package)
        code, stdout, err = run_main(['generate', '--plan', str(plan_path), '--root', str(self.module),
                                      '--out', str(self.evidence / 'generate.json')])
        self.assertEqual(code, 0, stdout + err)
        package_dir = self.module / 'src/main/java/com/example/teamboard/bandanamigration'
        self.assertTrue((package_dir / 'LegacyBandanaReader.java').is_file())

        rescan = self.evidence / 'rescan.json'
        code, _stdout, _err = run_main(['scan', '--root', str(self.module), '--out', str(rescan)])
        self.assertEqual(code, 0)
        replan = self.evidence / 'replan.json'
        code, _stdout, _err = run_main(['plan', '--scan', str(rescan), '--decisions', str(decisions),
                                        '--out', str(replan)])
        self.assertEqual(code, 0)
        again = planmodel.load_plan(replan)
        self.assertEqual(again.generation.existing_conversion, [package])
        self.assertFalse(again.generation.available)
        self.assertEqual(again.task.package, package)
        self.assertEqual(again.task.class_name, package + '.BandanaMigrationTask')
        self.assertEqual(again.task.build_number, first.task.build_number)
        self.assertEqual(again.quarantine.classes, [package + '.LegacyBandanaReader'])
        ids = [s.id for s in again.all_sites()]
        self.assertFalse([i for i in ids if '<runtime>' in i or '<all keys>' in i], ids)
        self.assertFalse([i for i in ids if 'bandanamigration' in i], ids)
        self.assertFalse([c.name for c in again.classes if 'bandanamigration' in c.name])
        self.assertFalse([r.class_name for r in again.residue if 'bandanamigration' in r.class_name])
        self.assertFalse(any(s.covered_by_task for s in again.sites))
        self.assertIn('global:_GLOBAL/com.example.teamboard.title', ids)   # the app code was not moved here
        out = self.evidence / 'generate2.json'
        code, _stdout, err = run_main(['generate', '--plan', str(replan), '--root', str(self.module),
                                       '--out', str(out)])
        self.assertEqual(code, 3)
        codes = [r['code'] for r in json.loads(out.read_text(encoding='utf-8'))['refusals']]
        self.assertIn('existing-conversion', codes)
        self.assertFalse((self.module / 'src/main/java/com/example/teamboard/bandanamigration2').exists())
        report_text = (self.evidence / 'report.md').read_text(encoding='utf-8')
        self.assertIn('(`existing-conversion`)', report_text)

    def test_generate_root_must_be_the_module(self):
        _code, _stdout, plan_path = self.plan()
        other = self.base / 'other'
        other.mkdir()
        code, _out, _err = run_main(['generate', '--plan', str(plan_path), '--root', str(other)])
        self.assertEqual(code, 64)

    def lifted_plan(self):
        with pf.holds():
            _code, _stdout, plan_path = self.plan()
        return plan_path

    def test_generate_dry_run_and_write(self):
        plan_path = self.lifted_plan()
        out = self.evidence / 'generate.json'
        with pf.holds():
            code, stdout, _err = run_main(['generate', '--plan', str(plan_path), '--root', str(self.module),
                                           '--dry-run', '--out', str(out)])
        self.assertEqual(code, 0, stdout)
        result = json.loads(out.read_text(encoding='utf-8'))
        self.assertEqual(result['result'], 'dry-run')
        task_rel = next(p for p in result['preview'] if p.endswith('BandanaMigrationTask.java'))
        self.assertFalse((self.module / task_rel).exists())
        with pf.holds():
            code, _stdout, _err = run_main(['generate', '--plan', str(plan_path), '--root', str(self.module)])
        self.assertEqual(code, 0)
        self.assertTrue((self.module / task_rel).is_file())
        spring = (self.module / 'src/main/resources/META-INF/spring/plugin-context.xml').read_text(encoding='utf-8')
        self.assertIn('interface="com.atlassian.sal.api.upgrade.PluginUpgradeTask"', spring)

    def test_hash_refusal(self):
        plan_path = self.lifted_plan()
        pom = self.module / 'pom.xml'
        pom.write_text(pom.read_text(encoding='utf-8') + '<!-- changed -->\n', encoding='utf-8')
        with pf.holds():
            code, _stdout, err = run_main(['fix-imports', '--plan', str(plan_path), '--root', str(self.module),
                                           '--jar', str(self.base / 'missing.jar')])
        self.assertEqual(code, 3)
        self.assertIn('hash-mismatch', err)
        source = self.module / 'src/main/java/com/example/teamboard/BoardSettings.java'
        source.write_text(BOARD_SETTINGS + '\n', encoding='utf-8')
        target = self.module / 'src/main/java/com/example/teamboard/bandanamigration/BandanaMigrationTask.java'
        target.parent.mkdir(parents=True)
        target.write_text('class Local {}\n', encoding='utf-8')
        with pf.holds():
            code, _stdout, err = run_main(['generate', '--plan', str(plan_path), '--root', str(self.module)])
        self.assertEqual(code, 3)
        self.assertIn('file-exists', err)

    def test_isolated_mode_from_another_directory(self):
        elsewhere = self.base / 'elsewhere'
        elsewhere.mkdir()
        scan_path = self.evidence / 'iso-scan.json'
        completed = support.run_cli(['scan', '--root', str(self.module), '--out', str(scan_path)], cwd=elsewhere)
        self.assertEqual(completed.returncode, 0, completed.stderr)
        completed = support.run_cli(['plan', '--scan', str(scan_path), '--out', str(self.evidence / 'iso.json')],
                                    cwd=elsewhere)
        self.assertEqual(completed.returncode, 0, completed.stderr)
        completed = support.run_cli(['generate', '--plan', str(self.evidence / 'iso.json'), '--root',
                                     str(self.module)], cwd=elsewhere)
        self.assertEqual(completed.returncode, 3, completed.stderr)
        completed = support.run_cli([], cwd=elsewhere)
        self.assertEqual(completed.returncode, 64)

    def test_documented_call_writes_no_bytecode_into_the_skill(self):
        # the documented call is python3 -I, which ignores PYTHONDONTWRITEBYTECODE: the entry script must stop it
        scripts = self.base / 'installed' / 'scripts'
        shutil.copytree(support.SCRIPTS_DIR, scripts, ignore=shutil.ignore_patterns('__pycache__'))
        entry = scripts / 'bandana_scan.py'
        scan_path = self.evidence / 'bytecode-scan.json'
        for args in (['scan', '--root', str(self.module), '--out', str(scan_path)],
                     ['plan', '--scan', str(scan_path), '--out', str(self.evidence / 'bytecode-plan.json')]):
            completed = subprocess.run([sys.executable, '-I', str(entry)] + args, cwd=str(self.base), text=True,
                                       capture_output=True, check=False)
            self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertEqual(sorted(str(p.relative_to(scripts)) for p in scripts.rglob('__pycache__')), [])

    def test_verify_exit_codes(self):
        import classfile_builder as cb
        plan_path = self.lifted_plan()
        _code, _stdout, scan_path = self.scan()
        settings = cb.ClassFile('com/example/teamboard/BoardSettings')
        settings.field('bandana', 'Lcom/atlassian/bandana/BandanaManager;')
        jar_path = cb.make_jar(self.base / 'teamboard.jar',
                               {'com/example/teamboard/BoardSettings.class': settings},
                               manifest={'Atlassian-Plugin-Key': pf.PLUGIN_KEY,
                                         'Import-Package': 'com.atlassian.bandana,com.atlassian.confluence.setup.'
                                                           'bandana'})
        out = self.evidence / 'verify.json'
        args = ['verify', '--jar', str(jar_path), '--plan', str(plan_path), '--scan', str(scan_path),
                '--mode', 'bridge', '--out', str(out)]
        code, stdout, _err = run_main(args)
        self.assertEqual(code, 0, stdout)
        self.assertIn('verdict=FAIL', stdout)
        result = json.loads(out.read_text(encoding='utf-8'))
        self.assertEqual(result['schema'], catalog.VERIFY_SCHEMA)
        self.assertEqual([c['id'] for c in result['checks']], list(catalog.CHECK_ORDER))
        self.assertIsNone(result['requirePass'])
        self.assertEqual(result['plan']['path'], 'plan.json')
        code, _stdout, _err = run_main(args + ['--require-pass'])
        self.assertEqual(code, 1)
        result = json.loads(out.read_text(encoding='utf-8'))
        self.assertEqual(result['requirePass']['exit'], 1)
        code, _stdout, _err = run_main(args[:-2] + ['--out', str(self.evidence / 'v2.json'), '--require-pass',
                                                    '--accept-residue-from', str(plan_path)])
        self.assertEqual(code, 1)
        broken = self.base / 'broken.jar'
        broken.write_bytes(b'not a zip')
        code, _stdout, _err = run_main(['verify', '--jar', str(broken), '--plan', str(plan_path), '--scan',
                                        str(scan_path), '--mode', 'strict', '--out', str(out)])
        self.assertEqual(code, 2)
        code, _stdout, _err = run_main(['verify', '--jar', str(self.base / 'none.jar'), '--plan', str(plan_path),
                                        '--scan', str(scan_path), '--mode', 'strict', '--out', str(out)])
        self.assertEqual(code, 64)


if __name__ == '__main__':
    unittest.main()
