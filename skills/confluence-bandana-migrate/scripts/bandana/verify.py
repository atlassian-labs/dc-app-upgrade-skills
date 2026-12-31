"""Bridge and strict checks of a built jar for confluence-bandana-migrate.

``verify`` proves the shape of a release, not its runtime behaviour: which classes name Bandana, which are created at
start, what the manifest imports, and what the source rescan still reads, writes or looks up. A class that the plan
records as residue, and that the jar and the rescan confirm as eligible, gives ``residue`` instead of ``fail``.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import replace
from typing import Dict, Iterable, List, Optional, Sequence, Set, Tuple

from bandana import build, catalog, classify, jar, matching, model, planmodel
from bandana import scan as scanner

PRESENCE_CHECK = catalog.BANDANA_MANAGER
VERSION_METHOD = 'com.atlassian.sal.api.ApplicationProperties#getVersion:'
NAMESPACE_METHOD = '#createSettingsForNamespace:'
UPGRADE_TASK_EXPORT = 'com.atlassian.sal.api.upgrade.PluginUpgradeTask'
DESCRIPTOR_MODULES = ('component', 'component-import', 'module-type')
MAX_MAJOR = 65


def _outer(name: str) -> str:
    return name.split('$', 1)[0]


def _member(name: str, names: Set[str]) -> bool:
    return name in names or _outer(name) in names


def _package(name: str) -> str:
    return name.rsplit('.', 1)[0] if '.' in name else ''


def _offender(kind: str, value: str, detail: str) -> Dict[str, str]:
    return {kind: value, 'detail': detail}


def _merge_exclusions(plan: planmodel.Plan, extra: Sequence[model.Exclusion]) -> List[model.Exclusion]:
    merged: List[model.Exclusion] = []
    seen: Set[Tuple[Optional[str], Optional[str]]] = set()
    for item in list(plan.excluded) + list(extra):
        key = (item.package, item.path)
        if key in seen:
            continue
        seen.add(key)
        merged.append(item)
    return merged


def _finding_excluded(finding: model.Finding, exclusions: Sequence[model.Exclusion]) -> bool:
    name = classify.class_of(finding) or ''
    package = _package(name)
    for item in exclusions:
        if item.package and package and scanner.package_excluded(package, item.package):
            return True
        if item.path and matching.path_matches(finding.file, item.path):
            return True
    return False


class _Facts:
    """Jar and plan facts shared by the checks."""

    def __init__(self, jar_scan: jar.JarScan, plan: planmodel.Plan, rescan: model.ScanResult, mode: str,
                 exclusions: Sequence[model.Exclusion]) -> None:
        self.jar_scan = jar_scan
        self.plan = plan
        self.rescan = rescan
        self.mode = mode
        self.exclusions = exclusions
        self.classes = sorted(jar_scan.classes, key=lambda c: (c.name, c.entry))
        self.quarantine: Set[str] = set(plan.quarantine.classes) if plan.quarantine else set()
        self.task_class = plan.task.class_name if plan.task else None
        self.residue_names = {r.class_name for r in plan.residue}
        self.start_loaded = {_outer(c.name) for c in self.classes if c.start_loaded}
        named: Set[str] = set()
        for item in self.classes:
            if not item.start_loaded:
                continue
            for value in item.signature_types:
                if _outer(value) != _outer(item.name):
                    named.add(_outer(value))
        self.named_by_start_loaded = named
        self.created_at_start = jar.created_at_start(self.classes)
        self.main_findings = [f for f in rescan.findings
                              if f.scope == 'main' and not _finding_excluded(f, exclusions)]
        self._eligible: Dict[str, bool] = {}

    def in_quarantine(self, name: str) -> bool:
        return _member(name, self.quarantine)

    def is_task(self, name: str) -> bool:
        return self.task_class is not None and (name == self.task_class or name.startswith(self.task_class + '$'))

    def residue_confirmed(self, name: str) -> bool:
        """The plan lists the class as residue, and the jar and the rescan confirm it is eligible."""
        outer = _outer(name)
        if self.mode != 'bridge' or outer not in self.residue_names:
            return False
        if outer not in self._eligible:
            self._eligible[outer] = self._check_eligible(outer)
        return self._eligible[outer]

    def _check_eligible(self, name: str) -> bool:
        if name in self.start_loaded or name in self.named_by_start_loaded or name in self.created_at_start:
            return False
        lookups = classify._lookup_classes(self.main_findings)
        for finding in self.main_findings:
            if _outer(classify.class_of(finding) or '') != name:
                continue
            sid = classify._site_id(finding, lookups)
            if sid is None:
                continue
            site = self.plan.site(sid)
            if site is None or not self._site_open(site):
                return False
        return True

    def _site_open(self, site: planmodel.Site) -> bool:
        if site.held_by:
            return True
        for decision_id in site.decisions:
            decision = self.plan.decision(decision_id)
            if decision is not None and (decision.blocking or decision.held_by):
                return True
        return False


def _required(check_id: str, mode: str, has_task: bool) -> Tuple[bool, bool]:
    """(applies, required) for a check in a mode."""
    info = catalog.CHECKS[check_id]
    rule = info.bridge if mode == 'bridge' else info.strict
    if rule == 'n/a':
        return False, False
    if rule == 'info':
        return True, False
    if rule == 'required-with-task':
        return True, has_task
    return True, True


def _result(check_id: str, required: bool, offenders: List[Dict[str, str]], residue: bool = False) -> \
        planmodel.CheckResult:
    if not offenders:
        outcome = 'pass'
    elif residue and all(o.get('detail', '').startswith('residue:') for o in offenders):
        outcome = 'residue'
    else:
        outcome = 'fail'
    return planmodel.CheckResult(id=check_id, result=outcome, required=required, offenders=offenders)


def _class_offenders(facts: _Facts, names: Iterable[Tuple[str, str]], residue_allowed: bool) -> \
        Tuple[List[Dict[str, str]], bool]:
    offenders: List[Dict[str, str]] = []
    any_residue = False
    for name, detail in names:
        if residue_allowed and facts.residue_confirmed(name):
            offenders.append(_offender('class', name, 'residue: ' + detail))
            any_residue = True
        else:
            offenders.append(_offender('class', name, detail))
    return offenders, any_residue


def _v1(facts: _Facts) -> planmodel.CheckResult:
    names = []
    for item in facts.classes:
        if not item.bandana_refs:
            continue
        if facts.mode == 'bridge' and facts.in_quarantine(item.name):
            continue
        names.append((item.name, 'names ' + ', '.join(sorted(item.bandana_refs)[:5])))
    offenders, residue = _class_offenders(facts, names, facts.mode == 'bridge')
    return _result('V1', True, offenders, residue)


def _v2(facts: _Facts, required: bool) -> planmodel.CheckResult:
    offenders = [_offender('class', c.name, 'created at start by ' + ', '.join(c.start_loaded_by or ['the plugin']))
                 for c in facts.classes if c.start_loaded and facts.in_quarantine(c.name)]
    return _result('V2', required, offenders)


def _v3(facts: _Facts, required: bool) -> planmodel.CheckResult:
    offenders = []
    for item in facts.classes:
        if facts.in_quarantine(item.name) or facts.is_task(item.name):
            continue
        named = sorted({_outer(r) for r in item.class_refs if facts.in_quarantine(r)})
        if named:
            offenders.append(_offender('class', item.name, 'refers to ' + ', '.join(named)))
    return _result('V3', required, offenders)


def _v4(facts: _Facts, required: bool) -> planmodel.CheckResult:
    if facts.task_class is None:
        return planmodel.CheckResult(id='V4', result='n/a', required=False, offenders=[])
    task = [c for c in facts.classes if c.name == facts.task_class]
    if not task:
        return _result('V4', required, [_offender('class', facts.task_class, 'the task class is not in the jar')])
    item = task[0]
    problems = []
    if PRESENCE_CHECK not in item.bandana_strings:
        problems.append('no presence check')
    if not any(ref.startswith(VERSION_METHOD) for ref in item.method_refs):
        problems.append('no product version read')
    task_refs = [c for c in facts.classes if facts.is_task(c.name) and c.bandana_refs]
    if task_refs:
        problems.append('names a Bandana type')
    if 'doUpgrade' not in item.athrow_methods:
        problems.append('doUpgrade never throws')
    bandana = {_outer(c.name) for c in facts.classes if c.bandana_refs} | facts.quarantine
    created = sorted({_outer(t) for c in facts.classes if facts.is_task(c.name) for t in c.init_new_types
                      if _outer(t) in bandana and not facts.is_task(t)})
    if created:
        problems.append('creates {} in its constructor or static initializer'.format(', '.join(created)))
    offenders = [_offender('class', item.name, '; '.join(problems))] if problems else []
    return _result('V4', required, offenders)


def _v5(facts: _Facts, required: bool) -> planmodel.CheckResult:
    names = []
    for item in facts.classes:
        if facts.in_quarantine(item.name) or facts.is_task(item.name):
            continue
        named = sorted({_outer(t) for t in item.signature_types if facts.in_quarantine(t)})
        if named:
            names.append((item.name, 'field or signature names ' + ', '.join(named)))
    offenders, residue = _class_offenders(facts, names, True)
    return _result('V5', required, offenders, residue)


def _v6(facts: _Facts) -> planmodel.CheckResult:
    jar_facts = facts.jar_scan.facts
    imports = {item.package: item for item in jar_facts.bandana_imports}
    offenders: List[Dict[str, str]] = []
    if facts.mode == 'strict':
        for package in sorted(imports):
            offenders.append(_offender('entry', imports[package].raw or package, 'Bandana import'))
        for entry in sorted(jar_facts.dynamic_imports):
            offenders.append(_offender('entry', entry, 'dynamic import covering Bandana'))
        return _result('V6', True, offenders)
    mandatory = [imports[p] for p in sorted(imports) if imports[p].resolution != 'optional']
    for item in mandatory:
        offenders.append(_offender('entry', item.raw or item.package, 'mandatory Bandana import'))
    for entry in sorted(jar_facts.dynamic_imports):
        offenders.append(_offender('entry', entry, 'dynamic import covering Bandana'))
    if facts.task_class is None:
        if not offenders:
            return planmodel.CheckResult(id='V6', result='n/a', required=False, offenders=[])
        return _result('V6', True, offenders)
    needed = set(catalog.BANDANA_ROOT_PACKAGES)
    for item in facts.classes:
        if facts.in_quarantine(item.name):
            needed.update(_package(ref) for ref in item.bandana_refs if catalog.is_bandana_name(ref))
    for package in sorted(needed):
        if package not in imports:
            offenders.append(_offender('entry', package, 'missing from Import-Package'))
    return _result('V6', True, offenders)


def _v7(facts: _Facts, required: bool) -> planmodel.CheckResult:
    offenders = [_offender('class', c.name, 'class file major version {}'.format(c.major))
                 for c in facts.classes if c.major > MAX_MAJOR]
    return _result('V7', required, offenders)


def _v8(facts: _Facts, required: bool) -> planmodel.CheckResult:
    jar_facts = facts.jar_scan.facts
    offenders = []
    if not jar_facts.plugin_key:
        offenders.append(_offender('entry', 'Atlassian-Plugin-Key', 'missing from the manifest'))
    for module_name in DESCRIPTOR_MODULES:
        count = jar_facts.descriptor_modules.get(module_name, 0)
        if count:
            offenders.append(_offender('entry', '<{}>'.format(module_name), '{} in the descriptor'.format(count)))
    return _result('V8', required, offenders)


def _v9(facts: _Facts, required: bool) -> planmodel.CheckResult:
    jar_facts = facts.jar_scan.facts
    offenders = []
    for name in sorted(set(jar_facts.descriptor_classes)):
        if catalog.is_bandana_name(name):
            offenders.append(_offender('entry', name, 'named in the plugin descriptor'))
    for name in sorted(set(jar_facts.spring_xml_classes)):
        if catalog.is_bandana_name(name):
            offenders.append(_offender('entry', name, 'named in Spring XML'))
    for finding in facts.main_findings:
        if finding.code in ('acquire.descriptor', 'acquire.spring-xml'):
            offenders.append(_offender('file', '{}:{}'.format(finding.file, finding.line), finding.code))
    return _result('V9', required, offenders)


def _v10(facts: _Facts, required: bool) -> planmodel.CheckResult:
    offenders = [_offender('class', c.name, 'calls createSettingsForNamespace') for c in facts.classes
                 if any(NAMESPACE_METHOD in ref for ref in c.method_refs)]
    return _result('V10', required, offenders)


def _v11(facts: _Facts, required: bool) -> planmodel.CheckResult:
    offenders = []
    for item in facts.classes:
        internal = sorted({r for r in item.class_refs if catalog.is_internal_name(r)})
        if internal:
            offenders.append(_offender('class', item.name, 'refers to internal ' + ', '.join(internal)))
        strings = sorted(set(item.bandana_strings))
        if facts.mode == 'bridge':
            if facts.in_quarantine(item.name):
                strings = []
            elif facts.is_task(item.name):
                strings = [s for s in strings if s != PRESENCE_CHECK]
        if strings:
            offenders.append(_offender('class', item.name, 'string constants ' + ', '.join(strings[:5])))
    return _result('V11', required, offenders)


def _reads_app_class(plan: planmodel.Plan) -> bool:
    for site in plan.sites:
        if site.covered_by_task and site.copy is not None and site.copy.expected == 'CONVERTED':
            return True
    return False


def _v12(facts: _Facts, applies_required: bool) -> planmodel.CheckResult:
    count = facts.jar_scan.facts.descriptor_modules.get('xstream-security', 0)
    if facts.mode == 'strict':
        offenders = [_offender('entry', '<xstream-security>', 'present')] if count else []
        return _result('V12', True, offenders)
    detail = '<xstream-security> {}; a covered site {} an app class'.format(
        'present' if count else 'absent', 'reads' if _reads_app_class(facts.plan) else 'does not read')
    return planmodel.CheckResult(id='V12', result='info', required=False,
                                 offenders=[_offender('entry', '<xstream-security>', detail)])


def _v13(facts: _Facts, required: bool) -> planmodel.CheckResult:
    if facts.task_class is None:
        return planmodel.CheckResult(id='V13', result='n/a', required=False, offenders=[])
    jar_facts = facts.jar_scan.facts
    wanted = '{}#{}'.format(facts.task_class, UPGRADE_TASK_EXPORT)
    exported = any(line.strip() == wanted for line in jar_facts.spring_index.get('exports', []))
    registration = facts.plan.task.registration if facts.plan.task else None
    if not exported and registration == 'xml':
        exported = facts.task_class in jar_facts.spring_xml_classes
    offenders = [] if exported else [_offender('class', facts.task_class, 'not exported as PluginUpgradeTask')]
    task = facts.plan.task
    if task is not None and registration == 'spring-scanner' and task.extended_factory_imports:
        # the generated task carries @Qualifier: the bundle must import its package
        resolution = build.evaluate_import(facts.jar_scan.import_entries, catalog.QUALIFIER_PACKAGE).resolution
        if resolution != 'mandatory':
            offenders.append(_offender('entry', catalog.QUALIFIER_PACKAGE, 'the task carries @Qualifier; the '
                                       'package is {} Import-Package'.format(
                                           'optional in' if resolution == 'optional' else 'missing from')))
    return _result('V13', required, offenders)


def _v14(facts: _Facts) -> planmodel.CheckResult:
    names: List[Tuple[str, str]] = []
    others: List[Dict[str, str]] = []
    for finding in facts.main_findings:
        code = finding.code
        if not (code.startswith('read.') or code.startswith('write.') or code.startswith('acquire.')):
            continue
        if facts.mode == 'bridge' and code == 'acquire.generated' and finding.facts.get('source') == 'import-package':
            continue
        name = classify.class_of(finding)
        where = '{}:{} {}'.format(finding.file, finding.line, code)
        if facts.mode == 'bridge' and code == 'acquire.reflective' and name is not None and facts.is_task(name) \
                and finding.facts.get('literal') == PRESENCE_CHECK:
            # the task's presence check names the manager class as a string; V4 requires it
            continue
        if name is None:
            others.append(_offender('file', '{}:{}'.format(finding.file, finding.line), code))
            continue
        if facts.mode == 'bridge' and facts.in_quarantine(name):
            continue
        names.append((name, where))
    offenders, residue = _class_offenders(facts, names, facts.mode == 'bridge')
    offenders = others + offenders
    return _result('V14', True, offenders, residue and not others)


def _v15(facts: _Facts, required: bool) -> planmodel.CheckResult:
    """Every data site of the plan that no task copy covers still has its reads and writes in the rescan, in the same
    classes, or the plan's task or a class of its quarantine set (the conversion) reads it: a read or write of stored
    data moves only together with its conversion."""
    lookups = classify._lookup_classes(facts.main_findings)
    reads: Dict[str, int] = {}
    writes: Dict[str, int] = {}
    classes: Dict[str, Set[str]] = {}
    contexts: Dict[str, Set[str]] = {}
    for finding in facts.main_findings:
        code = finding.code
        if code == 'legacy.settings-manager':
            # counted as classify counts a site's reads and writes: updatePluginSettings writes, any other method reads
            is_read = finding.facts.get('method') != 'updatePluginSettings'
        elif code.startswith('read.') or code.startswith('write.'):
            is_read = code.startswith('read.')
        else:
            continue
        sid = classify._site_id(finding, lookups)
        if sid is None:
            continue
        counts = reads if is_read else writes
        counts[sid] = counts.get(sid, 0) + 1
        classes.setdefault(sid, set()).add(_outer(classify.class_of(finding) or ''))
        if finding.context is not None and finding.context.app_class:
            contexts.setdefault(sid, set()).add(finding.context.app_class)
    # The plan lists, with a site's classes, the app-defined context that its reads and writes name and the
    # serializers of that context: those classes define the site and need not hold its reads or writes.
    rescan = replace(facts.rescan, findings=facts.main_findings)
    offenders = []
    for site in facts.plan.sites:
        if site.kind != 'data' or site.covered_by_task:
            continue
        missing = []
        if reads.get(site.id, 0) < len(site.reads):
            missing.append('reads {} of {}'.format(reads.get(site.id, 0), len(site.reads)))
        if writes.get(site.id, 0) < len(site.writes):
            missing.append('writes {} of {}'.format(writes.get(site.id, 0), len(site.writes)))
        found = classes.get(site.id, set())
        defining = {_outer(c) for name in sorted(contexts.get(site.id, ()))
                    for c in classify.context_classes(name, rescan)}
        gone = sorted({_outer(c) for c in site.classes} - found - defining)
        if gone and any(facts.in_quarantine(name) or facts.is_task(name) for name in found):
            gone = []       # the site moved, and the conversion (its task or a reader of its package) reads it
        if gone:
            missing.append('no longer in ' + ', '.join(gone))
        if missing:
            offenders.append(_offender('site', site.id, 'data site changed without a conversion: ' +
                                       '; '.join(missing)))
    return _result('V15', required, offenders)


def _plan_ref(plan: planmodel.Plan) -> planmodel.FileRef:
    text = json.dumps(model.to_json(plan), sort_keys=True, ensure_ascii=False)
    return planmodel.FileRef(path='', sha256='sha256:' + hashlib.sha256(text.encode('utf-8')).hexdigest())


def verify(jar_scan: jar.JarScan, plan: planmodel.Plan, rescan: model.ScanResult, *, mode: str,
           exclusions: Sequence[model.Exclusion] = ()) -> planmodel.VerifyResult:
    """Run checks V1 to V15 in bridge or strict mode and give a verdict."""
    if mode not in catalog.VERIFY_MODES:
        raise model.UsageError('mode must be bridge or strict')
    merged = _merge_exclusions(plan, exclusions)
    facts = _Facts(jar_scan, plan, rescan, mode, merged)
    has_task = plan.task is not None
    checks: List[planmodel.CheckResult] = []
    for check_id in catalog.CHECK_ORDER:
        applies, required = _required(check_id, mode, has_task)
        if check_id == 'V1':
            checks.append(_v1(facts))
        elif check_id == 'V6':
            checks.append(_v6(facts))
        elif check_id == 'V12':
            checks.append(_v12(facts, required))
        elif check_id == 'V14':
            checks.append(_v14(facts))
        elif not applies:
            checks.append(planmodel.CheckResult(id=check_id, result='n/a', required=False, offenders=[]))
        else:
            checks.append(_CHECKS[check_id](facts, required))
    failed = any(c.result == 'fail' and c.required for c in checks)
    residue_seen = any(c.result == 'residue' for c in checks)
    if failed:
        verdict = 'FAIL'
    elif residue_seen and mode == 'bridge':
        verdict = 'PASS_WITH_RESIDUE'
    else:
        verdict = 'PASS'
    residue_classes: Set[str] = set()
    for check in checks:
        for offender in check.offenders:
            if offender.get('detail', '').startswith('residue:') and 'class' in offender:
                residue_classes.add(_outer(offender['class']))
    residue = [r for r in plan.residue if r.class_name in residue_classes]
    complete = not jar_scan.incomplete and rescan.complete
    return planmodel.VerifyResult(
        schema=catalog.VERIFY_SCHEMA, mode=mode, verdict=verdict, complete=complete,
        jar=planmodel.FileRef(path=jar_scan.facts.path, sha256=jar_scan.facts.sha256), plan=_plan_ref(plan),
        plan_revision=plan.revision, rescan=None, checks=checks, residue=residue, excluded=merged,
        require_pass=None)


_CHECKS = {
    'V2': _v2, 'V3': _v3, 'V4': _v4, 'V5': _v5, 'V7': _v7, 'V8': _v8, 'V9': _v9, 'V10': _v10, 'V11': _v11,
    'V13': _v13, 'V15': _v15,
}


def unaccepted_residue(result: planmodel.VerifyResult, accept_from: Optional[planmodel.Plan]) -> List[str]:
    accepted = {r.class_name for r in accept_from.residue} if accept_from is not None else set()
    return sorted(r.class_name for r in result.residue if r.class_name not in accepted)


def require_pass_exit(result: planmodel.VerifyResult, accept_from: Optional[planmodel.Plan]) -> int:
    """Exit code of ``verify --require-pass``: 1 on FAIL, and on residue that ``accept_from`` does not list."""
    if result.verdict == 'FAIL':
        return 1
    if result.verdict == 'PASS_WITH_RESIDUE':
        if accept_from is None or unaccepted_residue(result, accept_from):
            return 1
    return 0
