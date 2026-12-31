"""Plan-side data classes of confluence-bandana-migrate: plan.json, decisions.json, verify.json and helper results.

JSON keys are the camelCase form of the field names, written and read through ``model.to_json`` and
``model.from_json``. ``decisions.json`` has its own flat format (one object per decision ID) and is read by
``load_decisions``.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional

from bandana import catalog, model


@dataclass
class FileRef:
    path: str
    sha256: str


@dataclass
class DecisionAnswer:
    answer: str
    source: str                  # 'caller' | 'user' | 'default'
    params: Dict[str, str] = field(default_factory=dict)
    revision: Optional[str] = None


@dataclass
class Decision:
    id: str
    display: int
    slug: str
    scope: str                   # 'site' | 'module'
    site: Optional[str]
    options: List[str]
    default: Optional[str]
    default_held_by: Optional[str]
    blocking: bool
    state: str                   # 'open' | 'answered' | 'defaulted'
    answer: Optional[DecisionAnswer]
    held_by: List[str]
    consequence: Optional[str]


@dataclass
class InvalidAnswer:
    id: str
    reason: str                  # catalog.INVALID_ANSWER_REASONS


@dataclass
class Destination:
    store: str                   # catalog.STORES
    namespace: Optional[str]
    key: Optional[str]
    owner: Optional[str]


@dataclass
class CopySpec:
    read_mode: str               # 'exact-global' | 'own' | 'app-context'
    read_context: str
    target_namespace: str
    target_key: str
    source_key: str
    key_mode: str                # 'literal' | 'listed-prefix'
    space_loop: bool
    expected: str                # catalog.EXPECTED
    codec: Optional[Dict[str, str]]
    app_context: Optional[Dict[str, str]]
    # A space or named site whose read falls back to the global context: the task also copies the global value of
    # each key the fallback reaches into global plugin settings (no global site of the plan copies or reports it).
    fallback_global: bool = False
    # Why the task cannot be generated with this copy ({kind, detail}; kinds in classify.COPY_PROBLEM_KINDS), or
    # None. A plan with a covered-to-be site that has a problem covers no site; generate refuses with its code.
    problem: Optional[Dict[str, str]] = None


@dataclass
class Site:
    id: str
    kind: str                    # 'data' | 'code'
    rule: str
    secondary: List[str]
    context_kind: Optional[str]
    namespace: Optional[str]
    key: Optional[str]
    value_type: Optional[str]
    value_types: List[str]
    destination: Optional[Destination]
    handling: str                # 'transform' | 'transform-after-decision' | 'report'
    covered_by_task: bool
    apply_now: bool
    held_by: List[str]
    decisions: List[str]
    warnings: List[str]
    reads: List[str]
    writes: List[str]
    classes: List[str]
    findings: List[str]
    copy: Optional[CopySpec]
    reason: Optional[str]
    # A code site: the key patterns of its Bandana reads and writes, so the generated task's outcome line can name
    # the values a code report leaves in Bandana. Empty for a data site.
    code_keys: List[str] = field(default_factory=list)


@dataclass
class ClassEntry:
    name: str
    spring_managed: bool
    start_loaded: bool
    named_by_signature: bool
    implements_bandana: bool
    sites: List[str]
    acquisitions: List[str]
    all_resolved: bool
    keeps_acquisition: bool
    still_refers: bool
    eligible_residue: bool
    consequence: Optional[str]
    # created with 'new' in the constructor or static initializer of a start-loaded class, or of a class so created
    created_at_start: bool = False


@dataclass
class Residue:
    class_name: str
    spring_managed: bool
    named_by_signature: bool
    sites: List[str]
    decisions: List[str]
    consequence: str


@dataclass
class Quarantine:
    package: str
    classes: List[str]
    existing_classes: List[str]


@dataclass
class TaskSpec:
    class_name: str
    reader_class: str
    package: str
    build_number: int
    plugin_key: Optional[str]
    marker_key: Optional[str]
    registration: Optional[str]  # 'spring-scanner' | 'xml' | None
    source_directory: str
    spring_xml: Optional[str]
    existing_tasks: List[str]
    # bean names of the module's Spring Scanner imports of ExtendedPluginSettingsFactory that Confluence always reads
    # (built jar's Spring Scanner index files 'imports' and 'imports-confluence', main-scope Java sources); an import
    # that names no bean has the name 'extendedPluginSettingsFactory'
    extended_factory_imports: List[str] = field(default_factory=list)
    # the module's other beans of a plugin-settings factory type next to which the task's own unqualified import is
    # not a tested form: PluginSettingsFactory imports under another bean name than 'pluginSettingsFactory',
    # <osgi:reference> elements of either factory, and imports of either factory that depend on a Spring profile
    other_settings_factory_beans: List[str] = field(default_factory=list)
    # how the release's Import-Package imports org.springframework.beans.factory.annotation (the package of
    # @Qualifier): 'mandatory', 'optional' or 'absent' as the POM evaluates it, 'mandatory' when the
    # import-instruction answer adds an instruction ending '*'; None when no POM was read
    qualifier_import: Optional[str] = None


@dataclass
class ReleaseMode:
    id: str
    value: Optional[str]         # 'bridge' | 'split' | None
    source: Optional[str]
    blocked_by: Optional[str]


@dataclass
class Generation:
    available: bool
    held_by: List[str]
    # the packages of conversions that generate already wrote into the scanned tree (classify.own_conversions);
    # while one is listed, available is false and generate refuses with existing-conversion
    existing_conversion: List[str] = field(default_factory=list)


@dataclass
class Plan:
    schema: str
    revision: str
    tool_version: str
    module: str
    scan: Optional[FileRef]
    decisions_file: Optional[FileRef]
    status: str
    status_reasons: List[str]
    dependencies: List[str]
    gaps: List[str]
    source_only: bool
    jar_scanned: bool
    holds: List[str]
    generation: Generation
    release_mode: ReleaseMode
    build: Dict[str, Any]
    sites: List[Site]
    reports: List[Site]
    decisions: List[Decision]
    invalid_answers: List[InvalidAnswer]
    classes: List[ClassEntry]
    excluded: List[model.Exclusion]
    quarantine: Optional[Quarantine]
    residue: List[Residue]
    task: Optional[TaskSpec]
    file_hashes: Dict[str, str]

    def all_sites(self) -> List[Site]:
        return list(self.sites) + list(self.reports)

    def site(self, site_id: str) -> Optional[Site]:
        for item in self.all_sites():
            if item.id == site_id:
                return item
        return None

    def decision(self, decision_id: str) -> Optional[Decision]:
        for item in self.decisions:
            if item.id == decision_id:
                return item
        return None


@dataclass
class Refusal:
    code: str                    # catalog.REFUSAL_CODES
    detail: str
    site: Optional[str] = None
    decision: Optional[str] = None
    file: Optional[str] = None


@dataclass
class FileChange:
    path: str
    action: str                  # 'create' | 'modify'
    sha256: str


@dataclass
class HelperResult:
    schema: str
    helper: str                  # 'generate' | 'fix-imports'
    result: str                  # 'written' | 'nothing-needed' | 'dry-run' | 'refused' | 'error'
    files: List[FileChange]
    refusals: List[Refusal]
    preview: Dict[str, str]


@dataclass
class CheckResult:
    id: str
    result: str                  # 'pass' | 'fail' | 'residue' | 'info' | 'n/a'
    required: bool
    offenders: List[Dict[str, str]]


@dataclass
class VerifyResult:
    schema: str
    mode: str                    # 'bridge' | 'strict'
    verdict: str                 # 'PASS' | 'PASS_WITH_RESIDUE' | 'FAIL'
    complete: bool
    jar: FileRef
    plan: FileRef
    plan_revision: str
    rescan: Optional[FileRef]
    checks: List[CheckResult]
    residue: List[Residue]
    excluded: List[model.Exclusion]
    require_pass: Optional[Dict[str, Any]]


def helper_result(helper: str, result: str, files: Optional[List[FileChange]] = None,
                  refusals: Optional[List[Refusal]] = None,
                  preview: Optional[Dict[str, str]] = None) -> HelperResult:
    return HelperResult(schema=catalog.HELPER_SCHEMA, helper=helper, result=result, files=list(files or []),
                        refusals=list(refusals or []), preview=dict(preview or {}))


def plan_from_json(data: Any) -> Plan:
    if not isinstance(data, dict) or data.get('schema') != catalog.PLAN_SCHEMA:
        found = data.get('schema') if isinstance(data, dict) else type(data).__name__
        raise model.UsageError('not a {} file (schema {!r})'.format(catalog.PLAN_SCHEMA, found))
    return model.from_json(Plan, data)


def load_plan(path: Path) -> Plan:
    """Read plan.json. Raises model.UsageError when the file is missing, unreadable or of another schema."""
    try:
        data = model.read_json(Path(path))
    except (OSError, ValueError) as exc:
        raise model.UsageError('cannot read plan {}: {}'.format(path, exc))
    return plan_from_json(data)


def decisions_from_json(data: Any) -> Dict[str, DecisionAnswer]:
    """Parse the flat decisions.json object: decision ID -> {answer, source, params..., revision, note}."""
    if not isinstance(data, Mapping):
        raise model.UsageError('decisions file must hold one JSON object keyed by decision ID')
    answers: Dict[str, DecisionAnswer] = {}
    for key, entry in data.items():
        if not isinstance(key, str) or '@' not in key:
            raise model.UsageError('not a decision ID: {!r}'.format(key))
        if not isinstance(entry, Mapping):
            raise model.UsageError('decision {} must be a JSON object'.format(key))
        answer = entry.get('answer')
        source = entry.get('source')
        if not isinstance(answer, str) or not isinstance(source, str):
            raise model.UsageError('decision {} needs string fields "answer" and "source"'.format(key))
        params = {name: str(entry[name]) for name in catalog.ANSWER_PARAMS
                  if name in entry and entry[name] is not None}
        revision = entry.get('revision')
        answers[key] = DecisionAnswer(answer=answer, source=source, params=params,
                                      revision=str(revision) if revision is not None else None)
    return answers


def decisions_to_json(answers: Mapping[str, DecisionAnswer]) -> Dict[str, Dict[str, str]]:
    """The flat decisions.json form of a set of answers."""
    out: Dict[str, Dict[str, str]] = {}
    for key in sorted(answers):
        item = answers[key]
        entry: Dict[str, str] = {'answer': item.answer}
        for name in catalog.ANSWER_PARAMS:
            if name in item.params:
                entry[name] = item.params[name]
        entry['source'] = item.source
        if item.revision is not None:
            entry['revision'] = item.revision
        out[key] = entry
    return out


def load_decisions(path: Path) -> Dict[str, DecisionAnswer]:
    """Read decisions.json. Raises model.UsageError when the file is missing or malformed."""
    try:
        data = model.read_json(Path(path))
    except (OSError, ValueError) as exc:
        raise model.UsageError('cannot read decisions {}: {}'.format(path, exc))
    return decisions_from_json(data)
