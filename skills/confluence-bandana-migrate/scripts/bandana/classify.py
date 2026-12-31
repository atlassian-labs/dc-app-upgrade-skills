"""Classification for confluence-bandana-migrate: findings become sites, sites get rules and decisions, the plan
gets a status, a quarantine set, a task and a residue set.

The input is a ``model.ScanResult``; the output is a ``planmodel.Plan``. Nothing here reads files: every fact comes
from the scan. Holds are read through ``catalog.is_held`` at call time.
"""

from __future__ import annotations

import posixpath
import re
from dataclasses import dataclass, field, replace
from typing import Dict, Iterable, List, Mapping, Optional, Sequence, Set, Tuple

from bandana import catalog, jar, model, planmodel

GLOBAL = catalog.GLOBAL_NAMESPACE

READ_CODES = ('read.value', 'read.keys')
WRITE_CODES = ('write.set', 'write.remove')
DATA_CODES = READ_CODES + WRITE_CODES + ('legacy.settings-manager',)
TYPE_CODES_UNRESOLVED = ('type.internal', 'type.keys-constants', 'type.context-impl', 'type.serializer',
                         'type.serializer-factory', 'type.record')

# Order of 8.2 of the build contract: report rules, context rules, key rules, type rules.
DATA_RULE_ORDER = (
    'confluence-owned-key', 'internal-api-or-sql', 'internal-write-path', 'per-user', 'secret', 'settings-manager',
    'custom-context', 'supplied-space-key', 'space-simple',
    'key-listing', 'long-key',
    'structured-data', 'xstream-class', 'unsupported-value', 'string-collection', 'global-simple',
)
ALWAYS_SECONDARY = ('fallback-read', 'write', 'existing-new-store', 'acquisition')
CODE_RULE_ORDER = ('confluence-owned-key', 'internal-api-or-sql', 'internal-write-path', 'direct-xstream',
                   'custom-context', 'bandana-type-no-data')
REPORT_RULES = frozenset(('confluence-owned-key', 'internal-api-or-sql', 'internal-write-path', 'per-user', 'secret',
                          'structured-data', 'direct-xstream', 'custom-context'))
DATA_REPORT_RULES = frozenset(('confluence-owned-key', 'internal-api-or-sql', 'internal-write-path', 'per-user',
                               'secret', 'structured-data'))

SPACE_KINDS = ('space', 'supplied-string')
NAMED_KINDS = ('named', 'no-parent', 'app-class')
TYPED_SCALARS = (catalog.BOOLEAN, catalog.INTEGER, catalog.LONG)
EXPECTED_BY_TYPE = {
    catalog.STRING: 'STRING', catalog.BOOLEAN: 'BOOLEAN', catalog.INTEGER: 'INTEGER', catalog.LONG: 'LONG',
}
CONVERTING_ANSWERS = (('value-format', 'app-codec'), ('value-format', 'new-string-form'),
                      ('collection-shape', 'convert'))
SEVERITY = ('plain', 'plain-residue', 'spring-managed', 'mandatory-import')
QUARANTINE_SEGMENT = 'bandanamigration'
TASK_SIMPLE_NAME = 'BandanaMigrationTask'
READER_SIMPLE_NAME = 'LegacyBandanaReader'
MAX_BUILD_NUMBER = 2 ** 31 - 1

_LIST_BASES = ('java.util.List',)
_SET_BASES = ('java.util.Set', 'java.util.LinkedHashSet', 'java.util.TreeSet', 'java.util.SortedSet')
_MAP_BASES = ('java.util.Map', 'java.util.LinkedHashMap', 'java.util.TreeMap', 'java.util.SortedMap')
_JDK_PREFIXES = ('java.', 'javax.', 'jakarta.', 'kotlin.', 'scala.', 'groovy.')
_LITERAL_ARG = re.compile(r'''^\s*(?:"(?:[^"\\]|\\.)*"|'(?:[^'\\]|\\.)'|-?\d+[lL]?|-?\d+\.\d+[fFdD]?'''
                          r'''|true|false|null)\s*$''')
_NEW_EXPR = re.compile(r'^\s*new\s+([A-Za-z_$][\w$.]*)\s*\((.*)\)\s*$', re.S)
_JAVA_NAME = re.compile(r'^[A-Za-z_$][\w$]*(?:\.[A-Za-z_$][\w$]*)+$')


# ---------------------------------------------------------------------------------------------------------------------
# Types
# ---------------------------------------------------------------------------------------------------------------------

def split_type(value: str) -> Tuple[str, List[str]]:
    """Split 'java.util.Map<java.lang.String,java.util.List<java.lang.String>>' into its base and top-level args."""
    value = (value or '').strip()
    start = value.find('<')
    if start < 0 or not value.endswith('>'):
        return value, []
    base = value[:start]
    inner = value[start + 1:-1]
    args: List[str] = []
    depth = 0
    current = ''
    for char in inner:
        if char == '<':
            depth += 1
        elif char == '>':
            depth -= 1
        if char == ',' and depth == 0:
            args.append(current.strip())
            current = ''
        else:
            current += char
    if current.strip():
        args.append(current.strip())
    return base, args


def normalise_type(value: Optional[str]) -> str:
    """Canonical form used for rules: ArrayList/LinkedList become List, HashMap becomes Map, HashSet becomes Set."""
    if not value:
        return catalog.UNKNOWN
    value = value.replace(' ', '')
    value = catalog.PRIMITIVE_BOXES.get(value, value)
    base, args = split_type(value)
    base = catalog.NORMALISED_COLLECTIONS.get(base, base)
    if not args:
        return base
    return '{}<{}>'.format(base, ','.join(normalise_type(arg) if arg != '?' else '?' for arg in args))


def is_ordered(value: str) -> bool:
    return split_type(value)[0] in catalog.ORDERED_TYPES


def type_kind(value: str, app_classes: Iterable[str] = ()) -> str:
    """One of: string, scalar, list, map, set, properties, raw, structured, app-class, other."""
    value = normalise_type(value)
    if value == catalog.STRING:
        return 'string'
    if value in TYPED_SCALARS:
        return 'scalar'
    if value == catalog.PROPERTIES:
        return 'properties'
    base, args = split_type(value)
    if base in _LIST_BASES or base in _SET_BASES:
        if len(args) != 1 or args[0] == '?' or args[0].startswith('?'):
            return 'raw'
        if args[0] != catalog.STRING:
            return 'structured'
        return 'list' if base in _LIST_BASES else 'set'
    if base in _MAP_BASES:
        if len(args) != 2 or any(arg == '?' or arg.startswith('?') for arg in args):
            return 'raw'
        if args[0] != catalog.STRING or args[1] != catalog.STRING:
            return 'structured'
        return 'map'
    if value in (catalog.UNKNOWN, catalog.UNPROVABLE) or value.endswith('[]'):
        return 'other'
    if base in set(app_classes):
        return 'app-class'
    return 'other'


def raw_type(value: str) -> str:
    return split_type(normalise_type(value))[0]


# ---------------------------------------------------------------------------------------------------------------------
# Site IDs
# ---------------------------------------------------------------------------------------------------------------------

def _owner(symbol: Optional[str]) -> str:
    return (symbol or '').split('#', 1)[0]


def class_of(finding: model.Finding) -> Optional[str]:
    """The class a finding sits in: its enclosing class, or for a jar entry the class named by the entry path."""
    if finding.enclosing_class is not None and finding.enclosing_class.name:
        return finding.enclosing_class.name
    if '!/' in finding.file and finding.file.endswith('.class'):
        entry = finding.file.rsplit('!/', 1)[1]
        return entry[:-len('.class')].replace('/', '.')
    return None


def _code_site(finding: model.Finding) -> str:
    owner = class_of(finding) or finding.file
    return catalog.site_id('code', owner, catalog.CODE_KEY)


def _key_pattern(key: Optional[model.KeyFact]) -> str:
    if key is None:
        return catalog.runtime_key(None)
    if key.kind in ('literal', 'constant') and key.value is not None:
        return key.value
    if key.kind == 'runtime':
        return catalog.runtime_key(key.prefix)
    return catalog.runtime_key(None)


def _context_namespace(context: Optional[model.ContextFact]) -> Optional[Tuple[str, str]]:
    """(kind, namespace) of a resolvable context, or None when the context cannot be resolved."""
    if context is None:
        return None
    kind = context.kind
    if kind == 'global':
        return kind, GLOBAL
    if kind == 'space':
        return kind, catalog.SPACE_KEY_NAMESPACE
    if kind == 'supplied-string':
        return kind, catalog.SUPPLIED_NAMESPACE
    if kind in NAMED_KINDS:
        if context.value is None or context.value == '':
            return None
        if context.value == GLOBAL:
            return 'global', GLOBAL
        return kind, context.value
    return None


def _settings_manager_key(finding: model.Finding) -> str:
    key = finding.key
    if key is not None and key.kind in ('literal', 'constant') and key.value:
        return catalog.settings_manager_key(key.value)
    return catalog.settings_manager_key(None)


def _is_internal_write(finding: model.Finding, lookup_classes: Set[str]) -> bool:
    if finding.code not in WRITE_CODES:
        return False
    owner = _owner(finding.symbol)
    if owner and catalog.is_internal_name(owner):
        return True
    if finding.facts.get('internal') or finding.facts.get('lookup'):
        return True
    return (class_of(finding) or '') in lookup_classes


def _lookup_classes(findings: Iterable[model.Finding]) -> Set[str]:
    """Classes that look the Bandana manager up by bean name (a lookup route, not the public API)."""
    out: Set[str] = set()
    for finding in findings:
        if finding.code == 'acquire.container' and finding.facts.get('form') == 'by-name':
            name = class_of(finding)
            if name:
                out.add(name)
    return out


def _record_persisted(finding: model.Finding) -> bool:
    return bool(finding.facts.get('persisted'))


def _serializer_direct(finding: model.Finding) -> bool:
    return bool(finding.facts.get('usedDirectly'))


def _site_id(finding: model.Finding, lookup_classes: Set[str]) -> Optional[str]:
    code = finding.code
    if code in READ_CODES + WRITE_CODES:
        if _is_internal_write(finding, lookup_classes):
            return _code_site(finding)
        resolved = _context_namespace(finding.context)
        if resolved is None:
            return _code_site(finding)
        kind, namespace = resolved
        key = catalog.ALL_KEYS if code == 'read.keys' else _key_pattern(finding.key)
        return catalog.site_id(kind, namespace, key)
    if code == 'legacy.settings-manager':
        return catalog.site_id('settings-manager', GLOBAL, _settings_manager_key(finding))
    if code == 'type.record':
        return _code_site(finding)
    if code == 'type.serializer':
        return _code_site(finding) if _serializer_direct(finding) else None
    if code in ('type.internal', 'type.keys-constants', 'sql.bandana', 'xstream.direct', 'velocity.bandana'):
        return _code_site(finding)
    return None


def site_id(finding: model.Finding, scan: model.ScanResult) -> Optional[str]:
    """Stable site ID of a finding (section 7 of the plan format); None for codes that are not sites."""
    return _site_id(finding, _lookup_classes(f for f in scan.findings if f.scope == 'main'))


# ---------------------------------------------------------------------------------------------------------------------
# Scan-level facts
# ---------------------------------------------------------------------------------------------------------------------

def _package_of(name: str) -> str:
    return name.rsplit('.', 1)[0] if '.' in name else ''


@dataclass
class _ClassFacts:
    spring_managed: bool = False
    start_loaded: bool = False
    named_by_signature: bool = False
    implements_bandana: bool = False
    created_at_start: bool = False


def _class_facts(scan: model.ScanResult) -> Dict[str, _ClassFacts]:
    facts: Dict[str, _ClassFacts] = {}
    for source in scan.source_classes:
        item = facts.setdefault(source.name, _ClassFacts())
        item.spring_managed = item.spring_managed or source.spring_managed
        if not scan.jars:
            item.start_loaded = item.start_loaded or bool(source.start_loaded_by)
        if any(catalog.is_bandana_name(name) for name in [source.extends or ''] + list(source.implements)):
            item.implements_bandana = True
    for finding in scan.findings:
        enclosing = finding.enclosing_class
        if enclosing is not None and enclosing.name:
            item = facts.setdefault(enclosing.name, _ClassFacts())
            item.spring_managed = item.spring_managed or enclosing.spring_managed
            item.implements_bandana = item.implements_bandana or enclosing.implements_bandana
    if scan.jars:
        for jar_class in scan.jar_classes:
            outer = jar_class.name.split('$', 1)[0]
            item = facts.setdefault(outer, _ClassFacts())
            item.start_loaded = item.start_loaded or jar_class.start_loaded
            item.implements_bandana = item.implements_bandana or jar_class.implements_bandana
        for jar_class in scan.jar_classes:
            if not jar_class.start_loaded:
                continue
            for named in jar_class.signature_types:
                outer = named.split('$', 1)[0]
                if outer in facts and outer != jar_class.name.split('$', 1)[0]:
                    facts[outer].named_by_signature = True
        for outer in jar.created_at_start(scan.jar_classes):
            if outer in facts:
                facts[outer].created_at_start = True
    else:
        for source in scan.source_classes:
            if not (source.start_loaded_by or source.spring_managed):
                continue
            for named in list(source.field_types) + list(source.signature_types):
                base = split_type(named)[0]
                for candidate in (base, base.split('$', 1)[0]):
                    if candidate in facts and candidate != source.name:
                        facts[candidate].named_by_signature = True
    return facts


def residue_eligible(class_name: str, scan: model.ScanResult) -> Tuple[bool, bool, bool]:
    """(not start-loaded and not created by a start-loaded class's constructor or static initializer, not named in a
    start-loaded class's fields or signatures, every read and write finding of the class maps to a site ID). The plan
    adds the open-decision condition; verify recomputes the first two from the built jar."""
    facts = _class_facts(scan).get(class_name, _ClassFacts())
    lookups = _lookup_classes(f for f in scan.findings if f.scope == 'main')
    mapped = all(_site_id(f, lookups) is not None for f in scan.findings
                 if f.scope == 'main' and class_of(f) == class_name and f.code in DATA_CODES)
    return (not (facts.start_loaded or facts.created_at_start), not facts.named_by_signature, mapped)


def _app_class_names(scan: model.ScanResult) -> Set[str]:
    names = {c.name for c in scan.source_classes}
    names.update(c.name for c in scan.jar_classes)
    return names


def _main_findings(scan: model.ScanResult) -> List[model.Finding]:
    return [f for f in scan.findings if f.scope == 'main']


def _data_site_classes(scan: model.ScanResult) -> List[str]:
    lookups = _lookup_classes(_main_findings(scan))
    ordered: List[str] = []
    for finding in sorted(_main_findings(scan), key=lambda f: (f.file, f.line, f.column)):
        if finding.code not in DATA_CODES:
            continue
        sid = _site_id(finding, lookups)
        if sid is None or sid.startswith('code:'):
            continue
        name = class_of(finding)
        if name and name not in ordered:
            ordered.append(name)
    return ordered


def _source_packages(scan: model.ScanResult) -> Set[str]:
    packages = {_package_of(c.name) for c in scan.source_classes}
    packages.update(_package_of(c.name) for c in scan.jar_classes)
    return packages


def quarantine_package(scan: model.ScanResult) -> str:
    """'<base>.bandanamigration' for the longest common package of the main-scope classes serving data sites; a
    numeric suffix is added while a package of that name already exists."""
    classes = _data_site_classes(scan)
    if not classes:
        classes = [n for n in (class_of(f) for f in sorted(_main_findings(scan), key=lambda f: (f.file, f.line))) if n]
    packages = [_package_of(name).split('.') if _package_of(name) else [] for name in classes]
    base: List[str] = []
    if packages:
        for parts in zip(*packages):
            if all(part == parts[0] for part in parts):
                base.append(parts[0])
            else:
                break
        if not base:
            base = packages[0]
    prefix = '.'.join(base)
    existing = _source_packages(scan)
    number = 1
    while True:
        segment = QUARANTINE_SEGMENT + (str(number) if number > 1 else '')
        candidate = prefix + '.' + segment if prefix else segment
        if candidate not in existing:
            return candidate
        number += 1


# The package generate writes: the last segment is QUARANTINE_SEGMENT, with a number from 2 when a package of that name
# already existed (quarantine_package).
_CONVERSION_SEGMENT = re.compile('^' + QUARANTINE_SEGMENT + r'(?:[2-9]|[1-9][0-9]+)?$')


@dataclass
class OwnConversion:
    package: str
    task_class: str
    reader_class: str
    build_number: Optional[int]
    plugin_key: Optional[str]
    spring_managed: bool


def own_conversions(scan: model.ScanResult) -> List[OwnConversion]:
    """The conversions that ``generate`` already wrote into the scanned tree. Each is a package whose last segment is
    ``bandanamigration`` (or that with a number, as ``quarantine_package`` names it) that holds the main-scope upgrade
    task ``BandanaMigrationTask``, which names no Bandana type and holds the presence-check string, and the class
    ``LegacyBandanaReader``. ``build_plan`` leaves the classes of both out of the sites, reports, classes and residue,
    describes the first conversion as the plan's task and quarantine, and covers no site: ``generate`` refuses with
    ``existing-conversion`` instead of writing a second task."""
    names = {c.name for c in scan.source_classes if c.scope == 'main'}
    names.update(c.name for c in scan.jar_classes)
    facts = {t.class_name: t for t in scan.build.upgrade_tasks}
    sources = {c.name: c for c in scan.source_classes if c.scope == 'main'}
    tasks = set(facts) | {name for name, c in sources.items() if c.upgrade_task}
    presence = {(class_of(f) or '').split('$', 1)[0] for f in _main_findings(scan) if _presence_check_only(f)}
    presence.update(c.name for c in scan.jar_classes if BRIDGE_PRESENCE_CHECK in c.bandana_strings)
    out: List[OwnConversion] = []
    for task in sorted(tasks):
        package = _package_of(task)
        if task.rsplit('.', 1)[-1] != TASK_SIMPLE_NAME or not _CONVERSION_SEGMENT.match(package.rsplit('.', 1)[-1]):
            continue
        reader = package + '.' + READER_SIMPLE_NAME
        fact = facts.get(task)
        source = sources.get(task)
        if reader not in names or task not in presence:
            continue
        if (fact is not None and fact.bandana_types) or (source is not None and source.bandana_types):
            continue
        out.append(OwnConversion(
            package=package, task_class=task, reader_class=reader,
            build_number=fact.build_number if fact is not None else None,
            plugin_key=fact.plugin_key if fact is not None else None,
            spring_managed=bool(source is not None and source.spring_managed)))
    return out


def _conversion_class(name: Optional[str], conversions: Sequence[OwnConversion]) -> bool:
    if not name:
        return False
    outer = name.split('$', 1)[0]
    return any(outer in (c.task_class, c.reader_class) for c in conversions)


def _without_conversions(scan: model.ScanResult, conversions: Sequence[OwnConversion]) -> model.ScanResult:
    """The scan with the findings, classes and upgrade tasks of the conversions' task and reader left out."""
    if not conversions:
        return scan
    files = tuple('/' + name.replace('.', '/') + '.java'
                  for c in conversions for name in (c.task_class, c.reader_class))

    def ours(finding: model.Finding) -> bool:
        name = class_of(finding)
        if name:
            return _conversion_class(name, conversions)
        return ('/' + finding.file).endswith(files)

    build = replace(scan.build, upgrade_tasks=[t for t in scan.build.upgrade_tasks
                                               if not _conversion_class(t.class_name, conversions)])
    return replace(scan, build=build, findings=[f for f in scan.findings if not ours(f)],
                   source_classes=[c for c in scan.source_classes if not _conversion_class(c.name, conversions)],
                   jar_classes=[c for c in scan.jar_classes if not _conversion_class(c.name, conversions)])


def _version_tuple(value: Optional[str]) -> Optional[Tuple[int, ...]]:
    if not value:
        return None
    match = re.match(r'^\s*(\d+)(?:\.(\d+))?(?:\.(\d+))?', value)
    if not match:
        return None
    return tuple(int(part) for part in match.groups() if part is not None)


def _effective_mandatory(scan: model.ScanResult) -> bool:
    if scan.jars:
        return any(item.resolution == 'mandatory' for jar_facts in scan.jars for item in jar_facts.bandana_imports)
    return any(item.resolution == 'mandatory' for item in scan.build.bandana_imports)


def _plugin_key(scan: model.ScanResult) -> Optional[str]:
    for jar_facts in scan.jars:
        if jar_facts.plugin_key:
            return jar_facts.plugin_key
    return scan.build.plugin_key


# ---------------------------------------------------------------------------------------------------------------------
# Site building
# ---------------------------------------------------------------------------------------------------------------------

@dataclass
class _Builder:
    id: str
    kind: str                                   # 'data' | 'code'
    context_kind: Optional[str] = None
    namespace: Optional[str] = None
    key: Optional[str] = None
    findings: List[model.Finding] = field(default_factory=list)
    code_rules: Dict[str, str] = field(default_factory=dict)    # rule -> report reason (code items)
    same_site: List[model.Finding] = field(default_factory=list)
    warnings: Set[str] = field(default_factory=set)
    ordered_hint: bool = False
    # computed
    rules: List[str] = field(default_factory=list)
    slugs: List[str] = field(default_factory=list)
    value_type: Optional[str] = None
    value_types: List[str] = field(default_factory=list)
    held_by: List[str] = field(default_factory=list)
    applied: Dict[str, planmodel.DecisionAnswer] = field(default_factory=dict)
    report_answer: Optional[str] = None          # reason when a report-only answer applies
    handling: str = 'transform'
    destination: Optional[planmodel.Destination] = None
    copy: Optional[planmodel.CopySpec] = None
    classes: List[str] = field(default_factory=list)
    covered: bool = False
    apply_now: bool = False

    def first_position(self) -> Tuple[str, int, int]:
        if not self.findings:
            return ('', 0, 0)
        first = min(self.findings, key=lambda f: (f.file, f.line, f.column))
        return (first.file, first.line, first.column)

    def reads(self) -> List[model.Finding]:
        return [f for f in self.findings if f.code in READ_CODES or
                (f.code == 'legacy.settings-manager' and f.facts.get('method') != 'updatePluginSettings')]

    def writes(self) -> List[model.Finding]:
        return [f for f in self.findings if f.code in WRITE_CODES or
                (f.code == 'legacy.settings-manager' and f.facts.get('method') == 'updatePluginSettings')]

    def context(self) -> Optional[model.ContextFact]:
        for finding in self.findings:
            if finding.context is not None:
                return finding.context
        return None


def _code_rule_for(finding: model.Finding) -> Tuple[str, str]:
    code = finding.code
    if code == 'type.keys-constants':
        return 'confluence-owned-key', 'confluence-owned-key'
    if code == 'type.internal':
        return 'internal-api-or-sql', 'internal-api'
    if code == 'sql.bandana':
        return 'internal-api-or-sql', 'sql'
    if code == 'velocity.bandana':
        return 'internal-api-or-sql', 'unsupported-shape'
    if code == 'xstream.direct':
        return 'direct-xstream', 'direct-xstream'
    if code in WRITE_CODES:
        return 'internal-write-path', 'internal-write-path'
    if code == 'type.record':
        if _record_persisted(finding):
            return 'internal-api-or-sql', 'internal-api'
        return 'bandana-type-no-data', ''
    if code == 'type.serializer':
        return 'bandana-type-no-data', ''
    return 'custom-context', 'context-unresolved'


def _build_sites(scan: model.ScanResult) -> Tuple[Dict[str, _Builder], Dict[str, List[str]]]:
    main = _main_findings(scan)
    lookups = _lookup_classes(main)
    builders: Dict[str, _Builder] = {}
    test_ids: Dict[str, List[str]] = {}
    for finding in scan.findings:
        sid = _site_id(finding, lookups)
        if sid is None:
            continue
        if finding.scope != 'main':
            if finding.code in DATA_CODES:
                test_ids.setdefault(sid, []).append(finding.id)
            continue
        if finding.code == 'xstream.direct' and not any(f.code in catalog.APPLICABILITY_CODES for f in main):
            continue
        kind_text, namespace, key = catalog.parse_site_id(sid)
        if kind_text == 'code':
            builder = builders.setdefault(sid, _Builder(id=sid, kind='code', context_kind=None,
                                                        namespace=namespace, key=key))
            rule_name, reason = _code_rule_for(finding)
            if finding.code in WRITE_CODES and not _is_internal_write(finding, lookups):
                # a public-API write whose context the scanner could not resolve is not an internal route
                rule_name, reason = 'custom-context', 'context-unresolved'
            builder.code_rules.setdefault(rule_name, reason)
        else:
            builder = builders.setdefault(sid, _Builder(id=sid, kind='data', context_kind=kind_text,
                                                        namespace=namespace, key=key))
        builder.findings.append(finding)
    test_only = {sid: ids for sid, ids in test_ids.items() if sid not in builders}
    # PluginSettings use at the same namespace and key as a Bandana data site.
    for finding in main:
        if finding.code != 'store.same-site':
            continue
        resolved = _context_namespace(finding.context)
        key = _key_pattern(finding.key)
        for builder in builders.values():
            if builder.kind != 'data':
                continue
            namespace_matches = resolved is not None and (
                resolved[1] == builder.namespace or
                (resolved[1] in (catalog.SPACE_KEY_NAMESPACE, catalog.SUPPLIED_NAMESPACE) and
                 builder.namespace in (catalog.SPACE_KEY_NAMESPACE, catalog.SUPPLIED_NAMESPACE)))
            if namespace_matches and key == builder.key:
                builder.same_site.append(finding)
    return builders, test_only


def _match_hints(scan: model.ScanResult, builders: Dict[str, _Builder]) -> List[Tuple[str, model.Finding]]:
    """Attach hint and warning findings to sites; returns the module-level warnings that match no site."""
    module: List[Tuple[str, model.Finding]] = []
    data = [b for b in builders.values() if b.kind == 'data']

    def by_line(finding: model.Finding) -> List[_Builder]:
        return [b for b in data if any(f.file == finding.file and f.line == finding.line for f in b.findings)]

    def by_class(finding: model.Finding) -> List[_Builder]:
        name = class_of(finding)
        return [b for b in data if any(f.file == finding.file and class_of(f) == name for f in b.findings)]

    def by_file(finding: model.Finding) -> List[_Builder]:
        return [b for b in data if any(f.file == finding.file for f in b.findings)]

    for finding in _main_findings(scan):
        code = finding.code
        names: List[str] = []
        matcher = by_file
        if code == 'hint.null-empty-write':
            names = ['null-write' if finding.facts.get('literal') == 'null' else 'empty-string-write']
            matcher = by_line
        elif code == 'hint.early-read':
            names = ['early-read']
            matcher = by_line
        elif code == 'hint.dash':
            names = ['dash-in-key']
            matcher = by_line
        elif code == 'hint.ordered-collection':
            names = ['ordered-collection']
            matcher = by_class
        elif code == 'hint.existing-task':
            names = ['existing-upgrade-task']
            issues = finding.facts.get('issues') or []
            if 'non-positive' in issues:
                names.append('non-positive-build-number')
            if 'date-style' in issues:
                names.append('date-style-build-number')
        elif code == 'hint.plugin-key':
            names = ['plugin-key-mismatch']
        elif code == 'json.library':
            names = ['json-library']
        elif code == 'store.content-property':
            names = ['content-property']
        elif code == 'namespace-method':
            names = ['namespace-method']
        elif code == 'velocity.bandana':
            module.append(('velocity-template', finding))
            continue
        else:
            continue
        targets = matcher(finding)
        if not targets and matcher is by_line:
            targets = by_class(finding)
        if not targets:
            for name in names:
                module.append((name, finding))
            continue
        for builder in targets:
            builder.warnings.update(names)
            if code == 'hint.ordered-collection':
                builder.ordered_hint = True
    for builder in data:
        for write in builder.writes():
            if write.literal_write == 'null':
                builder.warnings.add('null-write')
            elif write.literal_write == 'empty':
                builder.warnings.add('empty-string-write')
        if '-' in (builder.key or '') or (builder.context_kind in NAMED_KINDS and '-' in (builder.namespace or '')):
            builder.warnings.add('dash-in-key')
    return module


# ---------------------------------------------------------------------------------------------------------------------
# Rules, holds and decisions per site
# ---------------------------------------------------------------------------------------------------------------------

@dataclass
class _Context:
    scan: model.ScanResult
    app_classes: Set[str]
    class_findings: Dict[str, List[model.Finding]]
    secret_hints: List[model.Finding]
    serializer_contexts: Set[str]
    codec_calls: Optional[Tuple[str, str]]


def _site_value_type(builder: _Builder) -> Tuple[str, List[str]]:
    raw = sorted({f.value_type for f in builder.findings if f.value_type})
    known = sorted({normalise_type(v) for v in raw if normalise_type(v) not in (catalog.UNKNOWN,)})
    if len(known) == 1:
        return known[0], raw
    if not known:
        return catalog.UNKNOWN, raw
    return catalog.UNKNOWN, raw


def _is_secret(builder: _Builder, ctx: _Context) -> bool:
    for hint in ctx.secret_hints:
        word = str(hint.facts.get('word') or '').lower()
        if word and (word in (builder.key or '').lower() or word in (builder.namespace or '').lower()):
            return True
        for finding in builder.findings:
            if (class_of(finding) and class_of(finding) == class_of(hint) and finding.member and
                    finding.member == hint.member):
                return True
    return False


def _is_per_user(builder: _Builder) -> bool:
    for finding in builder.findings:
        if finding.context is not None and finding.context.user_derived:
            return True
        if finding.key is not None and finding.key.user_derived:
            return True
    return False


def _is_owned_key(builder: _Builder, ctx: _Context) -> bool:
    if builder.key and catalog.is_confluence_owned_key(builder.key):
        return True
    lines = {(f.file, f.line) for f in builder.findings}
    for finding in _main_findings(ctx.scan):
        if finding.code == 'key.confluence-owned' and not finding.facts.get('prefix'):
            if (finding.file, finding.line) in lines and catalog.is_confluence_owned_key(
                    str(finding.facts.get('ownedKey') or '')):
                return True
    return False


def _parent_null(builder: _Builder) -> Optional[bool]:
    context = builder.context()
    return context.parent_null if context is not None else None


def _app_context_class(builder: _Builder) -> Optional[str]:
    context = builder.context()
    return context.app_class if context is not None else None


def _serializer_context(builder: _Builder, ctx: _Context) -> bool:
    return builder.context_kind == 'app-class' and (_app_context_class(builder) or '') in ctx.serializer_contexts


def _kind_override(builder: _Builder, kind: str) -> str:
    applied = builder.applied.get('large-or-growing')
    if kind == 'structured' and applied is not None and applied.answer == 'keep-plugin-settings':
        return 'other'
    return kind


def _data_rules(builder: _Builder, ctx: _Context) -> List[str]:
    matched: List[str] = []
    value_type = builder.value_type or catalog.UNKNOWN
    kind = _kind_override(builder, type_kind(value_type, ctx.app_classes))
    if _is_owned_key(builder, ctx):
        matched.append('confluence-owned-key')
    if any(catalog.is_internal_name(_owner(f.symbol)) for f in builder.reads() if f.symbol):
        matched.append('internal-api-or-sql')
    if _is_per_user(builder):
        matched.append('per-user')
    secret_applied = builder.applied.get('secret')
    plain = secret_applied is not None and secret_applied.answer == 'plugin-settings-plain'
    if _is_secret(builder, ctx) and not plain:
        matched.append('secret')
    if builder.context_kind == 'settings-manager' or (builder.key or '').startswith(catalog.PLUGIN_SETTINGS_PREFIX):
        matched.append('settings-manager')
    if builder.context_kind in NAMED_KINDS:
        matched.append('custom-context')
    if builder.context_kind == 'supplied-string':
        matched.append('supplied-space-key')
    if builder.context_kind == 'space':
        matched.append('space-simple')
    key = builder.key or ''
    if key == catalog.ALL_KEYS:
        matched.append('key-listing')
    elif catalog.RUNTIME_KEY in key or len(key) > catalog.KEY_LIMIT:
        matched.append('long-key')
    if key != catalog.ALL_KEYS:
        if kind == 'structured':
            matched.append('structured-data')
        elif kind == 'app-class':
            matched.append('xstream-class')
        elif kind == 'other':
            matched.append('unsupported-value')
        elif kind in ('list', 'map', 'set', 'properties', 'raw'):
            matched.append('string-collection')
        elif kind in ('string', 'scalar'):
            matched.append('global-simple')
    ordered = [name for name in DATA_RULE_ORDER if name in matched]
    secondary: List[str] = []
    if _has_fallback_read(builder):
        secondary.append('fallback-read')
    if builder.writes():
        secondary.append('write')
    if builder.same_site:
        secondary.append('existing-new-store')
    if any(f.code.startswith('acquire.') for name in builder.classes for f in ctx.class_findings.get(name, [])):
        secondary.append('acquisition')
    return ordered + [name for name in secondary if name not in ordered]


def _code_rules(builder: _Builder) -> List[str]:
    return [name for name in CODE_RULE_ORDER if name in builder.code_rules]


def _site_holds(builder: _Builder, ctx: _Context) -> List[str]:
    """Holds that apply to a site."""
    holds: List[str] = []
    if builder.kind != 'data':
        return holds
    if builder.context_kind in SPACE_KINDS and catalog.is_held('space-copy'):
        holds.append('space-copy')
    if builder.context_kind in NAMED_KINDS and catalog.is_held('named-context-copy'):
        holds.append('named-context-copy')
    return holds


def site_holds(site: planmodel.Site) -> List[str]:
    """Holds active now that apply to a plan site by its kind, type and rules (generate re-checks them)."""
    holds: List[str] = []
    if site.kind != 'data':
        return holds
    if site.context_kind in SPACE_KINDS and catalog.is_held('space-copy'):
        holds.append('space-copy')
    if site.context_kind in NAMED_KINDS and catalog.is_held('named-context-copy'):
        holds.append('named-context-copy')
    for name in site.held_by:
        if catalog.is_held(name) and name not in holds:
            holds.append(name)
    return holds


def _site_slugs(builder: _Builder, ctx: _Context) -> List[str]:
    if builder.kind != 'data':
        return []
    rules = set(builder.rules)
    slugs: Set[str] = set()
    value_type = normalise_type(builder.value_type)
    kind = _kind_override(builder, type_kind(value_type, ctx.app_classes))
    namespace = _destination_namespace(builder)
    if namespace in (GLOBAL, catalog.SPACE_KEY_NAMESPACE) and builder.rules and \
            builder.rules[0] not in DATA_REPORT_RULES and builder.key != catalog.ALL_KEYS:
        slugs.add('key-prefix')
    if kind in ('set', 'properties', 'raw') or (kind in ('list', 'map') and (is_ordered(value_type) or
                                                                             builder.ordered_hint)):
        slugs.add('collection-shape')
    if rules & {'xstream-class', 'unsupported-value', 'settings-manager'} or (
            _serializer_context(builder, ctx) and value_type not in catalog.PLUGIN_SETTINGS_TYPES):
        slugs.add('value-format')
    if builder.context_kind in SPACE_KINDS:
        slugs.add('space-destination')
        if builder.context_kind == 'supplied-string':
            slugs.add('space-key-case')
        if catalog.is_held('space-copy'):
            slugs.add('fallback-copy')
    if builder.context_kind in NAMED_KINDS:
        slugs.add('context-string')
        if builder.context_kind == 'named' and catalog.is_held('named-context-copy'):
            slugs.add('fallback-copy')
        if builder.context_kind == 'app-class' and _parent_null(builder) is not True:
            slugs.add('fallback-copy')
    if 'key-listing' in rules:
        slugs.add('keys-enumeration')
    if 'long-key' in rules:
        slugs.add('key-scheme')
    if any(w.literal_write in ('null', 'empty') for w in builder.writes()) or \
            builder.warnings & {'null-write', 'empty-string-write'}:
        slugs.add('empty-value')
    # A write under a context with a parent may store an empty value that overrides the global one; the conversion
    # does not copy an empty value and the migrated two-step read then returns the global value.
    if _has_fallback_read(builder) and value_type not in TYPED_SCALARS and \
            any(w.code == 'write.set' for w in builder.writes()):
        slugs.add('empty-value')
    if builder.same_site:
        slugs.add('existing-new-store')
    if 'structured-data' in rules or (builder.key != catalog.ALL_KEYS and
                                      type_kind(value_type, ctx.app_classes) == 'structured'):
        slugs.add('large-or-growing')
    if 'per-user' in rules:
        slugs.add('per-user-store')
    if 'secret' in rules or _is_secret(builder, ctx):
        slugs.add('secret')
    converting = any((name, answer.answer) in CONVERTING_ANSWERS for name, answer in builder.applied.items())
    if (converting and value_type in catalog.UPGRADE_COPY_TYPES) or builder.same_site:
        slugs.add('shape-change')
    return [name for name in catalog.SLUG_ORDER if name in slugs]


def _has_fallback_read(builder: _Builder) -> bool:
    """The site reads through a context whose parent is the global context (rule ``fallback-read``)."""
    return bool(builder.reads()) and (builder.context_kind in ('space', 'supplied-string', 'named') or
                                      (builder.context_kind == 'app-class' and _parent_null(builder) is not True))


def _destination_namespace(builder: _Builder) -> Optional[str]:
    kind = builder.context_kind
    if kind in ('global', 'settings-manager'):
        return GLOBAL
    if kind in SPACE_KINDS:
        answer = builder.applied.get('space-destination')
        if answer is not None and answer.answer == 'app-namespace':
            return answer.params.get('namespace')
        return catalog.SPACE_KEY_NAMESPACE
    if kind in NAMED_KINDS:
        answer = builder.applied.get('context-string')
        if answer is not None and answer.answer == 'app-namespace':
            return answer.params.get('namespace')
        return builder.namespace
    return None


def _destination_key(builder: _Builder) -> Optional[str]:
    key = builder.key
    if key is None or key == catalog.ALL_KEYS:
        return None
    for slug_name, option, param in (('shape-change', 'new-key', 'key'), ('key-scheme', 'rename', 'key')):
        answer = builder.applied.get(slug_name)
        if answer is not None and answer.answer == option and answer.params.get(param):
            return answer.params[param]
    answer = builder.applied.get('key-prefix')
    if answer is not None and answer.answer == 'prefix':
        return answer.params.get('prefix', '') + key
    return key


def _destination(builder: _Builder) -> Optional[planmodel.Destination]:
    if builder.kind != 'data':
        return None
    primary = builder.rules[0] if builder.rules else None
    if primary == 'confluence-owned-key':
        return planmodel.Destination('owning-api', None, builder.key, catalog.owned_key_owner(builder.key or ''))
    if primary == 'per-user':
        return planmodel.Destination('user-store', None, None, None)
    if primary in ('secret', 'internal-api-or-sql', 'internal-write-path'):
        return planmodel.Destination('none', None, None, None)
    if primary == 'structured-data':
        return planmodel.Destination('active-objects', None, None, None)
    answer = builder.applied.get('space-destination')
    if answer is not None and answer.answer == 'space-properties':
        return planmodel.Destination('space-properties', None, builder.key, None)
    return planmodel.Destination('plugin-settings', _destination_namespace(builder), _destination_key(builder), None)


@dataclass
class _DecisionDraft:
    id: str
    slug: str
    scope: str
    site: Optional[str]
    options: List[str]
    default: Optional[str]
    default_held_by: Optional[str]
    default_params: Dict[str, str]
    held_by: List[str]
    position: Tuple[str, int, int]
    answer: Optional[planmodel.DecisionAnswer] = None
    state: str = 'open'
    applied: bool = False


def _site_default(slug_name: str, builder: _Builder, ctx: _Context) -> Tuple[Optional[str], Optional[str],
                                                                               Dict[str, str]]:
    info = catalog.slug(slug_name)
    if info.default is None:
        return None, None, {}
    if slug_name == 'value-format':
        if not _serializer_context(builder, ctx) or ctx.codec_calls is None:
            return None, None, {}
        params = {'encode': ctx.codec_calls[0], 'decode': ctx.codec_calls[1]}
        if catalog.is_held('default-app-codec'):
            return None, 'default-app-codec', {}
        return 'app-codec', None, params
    if slug_name == 'space-destination':
        for hold in ('default-space-destination', 'space-copy'):
            if catalog.is_held(hold):
                return None, hold, {}
        return info.default, None, {}
    if info.default_hold and catalog.is_held(info.default_hold):
        return None, info.default_hold, {}
    return info.default, None, {}


def _site_options(slug_name: str, builder: _Builder, ctx: _Context) -> List[str]:
    options = list(catalog.slug(slug_name).options)
    if slug_name == 'collection-shape':
        kind = type_kind(normalise_type(builder.value_type), ctx.app_classes)
        base = raw_type(builder.value_type or '')
        if not (kind in ('list', 'map') or (kind == 'raw' and (base in _LIST_BASES or base in _MAP_BASES))):
            options = [o for o in options if o != 'copy-as-is']
        elif base in _MAP_BASES and base in catalog.ORDERED_TYPES:
            # Plugin settings return every Map as a java.util.HashMap, so a copy as it is would break a read that
            # casts to the ordered class (ClassCastException) and loses the order.
            options = [o for o in options if o != 'copy-as-is']
    return options


def _validate(draft: _DecisionDraft, answer: planmodel.DecisionAnswer) -> Optional[str]:
    if answer.source not in catalog.ANSWER_SOURCES:
        return 'source-not-allowed'
    if answer.source == 'default' and draft.slug in catalog.NO_DEFAULT_SOURCE_SLUGS:
        return 'source-not-allowed'
    if answer.answer not in draft.options:
        return 'unknown-option'
    required = catalog.slug(draft.slug).params.get(answer.answer, ())
    if any(not answer.params.get(name) for name in required):
        return 'missing-param'
    if answer.source == 'default' and (draft.default is None or draft.default != answer.answer):
        return 'default-not-documented'
    return None


def _resolve(draft: _DecisionDraft, answers: Mapping[str, planmodel.DecisionAnswer], site_held: Sequence[str],
             invalid: Dict[str, str]) -> None:
    answer = answers.get(draft.id)
    reason = _validate(draft, answer) if answer is not None else None
    if answer is not None and reason is not None:
        invalid[draft.id] = reason
        answer = None
    if answer is not None:
        params = dict(answer.params)
        if answer.source == 'default' and not params:
            params = dict(draft.default_params)
        draft.answer = planmodel.DecisionAnswer(answer.answer, answer.source, params, answer.revision)
        draft.state = 'defaulted' if answer.source == 'default' else 'answered'
    elif draft.default is not None:
        draft.answer = planmodel.DecisionAnswer(draft.default, 'default', dict(draft.default_params), None)
        draft.state = 'defaulted'
    else:
        draft.answer = None
        draft.state = 'open'
    draft.held_by = sorted(set(draft.held_by))
    draft.applied = draft.answer is not None and not draft.held_by and not site_held


def _site_drafts(builder: _Builder, ctx: _Context) -> List[_DecisionDraft]:
    drafts: List[_DecisionDraft] = []
    site_held = _site_holds(builder, ctx)
    for slug_name in builder.slugs:
        default, default_held_by, params = _site_default(slug_name, builder, ctx)
        draft_holds = list(site_held)
        drafts.append(_DecisionDraft(
            id=catalog.decision_id(slug_name, builder.id), slug=slug_name, scope='site', site=builder.id,
            options=_site_options(slug_name, builder, ctx), default=default, default_held_by=default_held_by,
            default_params=params, held_by=sorted(set(draft_holds)), position=builder.first_position()))
    return drafts


def _classify_site(builder: _Builder, ctx: _Context, answers: Mapping[str, planmodel.DecisionAnswer],
                   invalid: Dict[str, str]) -> List[_DecisionDraft]:
    """Rules, decisions and applied answers of one site; repeats while an applied answer changes the rules."""
    drafts: List[_DecisionDraft] = []
    builder.applied = {}
    for _ in range(4):
        builder.rules = _data_rules(builder, ctx) if builder.kind == 'data' else _code_rules(builder)
        builder.slugs = _site_slugs(builder, ctx)
        builder.held_by = _site_holds(builder, ctx)
        drafts = _site_drafts(builder, ctx)
        local_invalid: Dict[str, str] = {}
        for draft in drafts:
            _resolve(draft, answers, builder.held_by, local_invalid)
        applied = {d.slug: d.answer for d in drafts if d.applied and d.answer is not None}
        if applied == builder.applied:
            invalid.update(local_invalid)
            break
        builder.applied = applied
    else:
        invalid.update(local_invalid)
    return drafts


# ---------------------------------------------------------------------------------------------------------------------
# Handling and copy
# ---------------------------------------------------------------------------------------------------------------------

def _report_reason(builder: _Builder) -> Optional[str]:
    if builder.kind == 'code':
        primary = builder.rules[0] if builder.rules else None
        if primary is None or primary == 'bandana-type-no-data':
            return None
        return builder.code_rules.get(primary) or None
    primary = builder.rules[0] if builder.rules else None
    if primary in DATA_REPORT_RULES:
        if primary == 'internal-api-or-sql':
            return 'internal-api'
        return primary
    return None


def _apply_report_answers(builder: _Builder) -> None:
    builder.report_answer = None
    for slug_name, answer in builder.applied.items():
        info = catalog.slug(slug_name)
        if answer.answer in info.report_only_options:
            if slug_name == 'space-destination' and answer.answer == 'space-properties':
                builder.report_answer = 'space-properties-report-only'
            elif slug_name == 'per-user-store':
                builder.report_answer = builder.report_answer or 'per-user'
            else:
                builder.report_answer = builder.report_answer or 'answered-report-only'


def _construction(builder: _Builder) -> Optional[str]:
    context = builder.context()
    if context is None or not context.app_class:
        return None
    match = _NEW_EXPR.match(context.expression or '')
    if not match:
        return context.expression or None
    args_text = match.group(2).strip()
    args = [a for a in _split_args(args_text)] if args_text else []
    if all(_LITERAL_ARG.match(arg) for arg in args):
        return 'new {}({})'.format(context.app_class, ', '.join(arg.strip() for arg in args))
    return context.expression


def _split_args(text: str) -> List[str]:
    args: List[str] = []
    depth = 0
    quote = ''
    current = ''
    escape = False
    for char in text:
        if quote:
            current += char
            if escape:
                escape = False
            elif char == '\\':
                escape = True
            elif char == quote:
                quote = ''
            continue
        if char in '"\'':
            quote = char
        elif char in '([{<':
            depth += 1
        elif char in ')]}>':
            depth -= 1
        if char == ',' and depth == 0:
            args.append(current)
            current = ''
            continue
        current += char
    args.append(current)
    return args


def construction_supported(construction: Optional[str], app_class: Optional[str]) -> bool:
    """True for 'new <FQN>()' with no arguments or with constant arguments only."""
    if not construction or not app_class:
        return False
    match = _NEW_EXPR.match(construction)
    if not match or match.group(1) != app_class:
        return False
    args_text = match.group(2).strip()
    if not args_text:
        return True
    return all(_LITERAL_ARG.match(arg) for arg in _split_args(args_text))


# ---------------------------------------------------------------------------------------------------------------------
# What the generated task calls: codecs and app contexts it must be able to compile against
# ---------------------------------------------------------------------------------------------------------------------

# Kinds of CopySpec.problem; generate.COPY_PROBLEM_CODES maps each to its refusal code.
COPY_PROBLEM_KINDS = ('value-type', 'codec-missing', 'codec', 'app-context')
_OBJECT = 'java.lang.Object'
_STRING = 'java.lang.String'
_CHAR_SEQUENCE = 'java.lang.CharSequence'
_PRIMITIVE_NAMES = ('boolean', 'byte', 'char', 'short', 'int', 'long', 'float', 'double')
# Parameter types (erased) that accept a constant argument of each kind in a method or constructor call.
_LITERAL_PARAMS = {
    'string': (_STRING, _OBJECT, _CHAR_SEQUENCE),
    'char': ('char', 'int', 'long', 'float', 'double', 'java.lang.Character', _OBJECT),
    'int': ('int', 'long', 'float', 'double', 'java.lang.Integer', 'java.lang.Number', _OBJECT),
    'long': ('long', 'float', 'double', 'java.lang.Long', 'java.lang.Number', _OBJECT),
    'float': ('float', 'double', 'java.lang.Float', 'java.lang.Number', _OBJECT),
    'double': ('double', 'java.lang.Double', 'java.lang.Number', _OBJECT),
    'boolean': ('boolean', 'java.lang.Boolean', _OBJECT),
}


# Every name the generated task and reader declare or import where they write an app class by its fully qualified
# name (a codec, the value type, an app context). A package whose first segment is one of them is read as that
# variable or type instead (JLS 6.5.2), and the generated code does not compile.
GENERATED_SCOPE_NAMES = frozenset((
    # task: fields, constants, locals, nested and own types
    'log', 'settings', 'product', 'out', 'version', 'legacy', 'space', 'key', 'marker', 'e', 'BUILD_NUMBER',
    'PLUGIN_KEY', 'MARKER_KEY', 'KEY_LIMIT', 'STORED_FORM_LIMIT', 'MARKER_VALUE_LIMIT', 'BandanaMigrationTask',
    'Rejected', 'Expected', 'Outcome',
    # reader: fields, parameters, own type
    'bandana', 'listedKeys', 'GLOBAL', 'UNREADABLE', 'context', 'LegacyBandanaReader',
    # imported simple names of both templates
    'ApplicationProperties', 'Message', 'PluginSettings', 'PluginSettingsFactory', 'PluginUpgradeTask',
    'ExportAsService', 'ComponentImport', 'Component', 'Qualifier', 'ComponentLocator', 'Logger', 'LoggerFactory',
    'Array', 'Field', 'Modifier', 'ArrayList', 'Collection', 'HashMap', 'Iterator', 'List', 'Map', 'Set', 'Function',
    'Predicate', 'Supplier', 'BandanaContext', 'BandanaManager', 'ConfluenceBandanaContext', 'NoParentBandanaContext',
    'SpaceManager', 'SpaceStatus', 'HashSet', 'LinkedHashSet', 'TreeSet',
))


# JDK exception types that are unchecked (subclasses of RuntimeException or Error). A codec method or an app-context
# constructor that declares any other exception type, unless an app class proves it unchecked, cannot be called where
# the generated code calls it (a Function method reference, or a method without a throws clause).
_UNCHECKED_JDK = frozenset((
    'java.lang.RuntimeException', 'java.lang.Error', 'java.lang.IllegalArgumentException',
    'java.lang.IllegalStateException', 'java.lang.NullPointerException', 'java.lang.UnsupportedOperationException',
    'java.lang.IndexOutOfBoundsException', 'java.lang.ArrayIndexOutOfBoundsException',
    'java.lang.StringIndexOutOfBoundsException', 'java.lang.ArithmeticException', 'java.lang.ClassCastException',
    'java.lang.NumberFormatException', 'java.lang.SecurityException', 'java.lang.ArrayStoreException',
    'java.lang.NegativeArraySizeException', 'java.io.UncheckedIOException', 'java.util.NoSuchElementException',
    'java.util.ConcurrentModificationException', 'java.util.MissingResourceException',
))


def _dotted(name: Optional[str]) -> str:
    return (name or '').replace('$', '.')


def _hidden_package(name: str) -> Optional[str]:
    """Why the generated code cannot write ``name`` by its qualified name, or None (GENERATED_SCOPE_NAMES)."""
    first = _dotted(name).split('.', 1)[0]
    if first in GENERATED_SCOPE_NAMES:
        return 'the first segment {!r} of {} is also a name the generated code declares or imports, so Java reads it ' \
               'as that name'.format(first, _dotted(name))
    return None


def _erasure(type_name: Optional[str]) -> str:
    return re.sub(r'<.*>', '', type_name or '').strip()


class JavaClasses:
    """The main-scope Java classes of a scan, by dotted name and by binary name (``Outer$Inner``)."""

    def __init__(self, scan: model.ScanResult) -> None:
        main = [sc for sc in scan.source_classes if sc.scope == 'main' and sc.language == 'java']
        self.by_binary: Dict[str, model.SourceClass] = {sc.name: sc for sc in main}
        self.by_dotted: Dict[str, model.SourceClass] = {_dotted(sc.name): sc for sc in main}

    def get(self, name: Optional[str]) -> Optional[model.SourceClass]:
        return self.by_binary.get(name or '') or self.by_dotted.get(_dotted(name))


def _access_problem(name: str, classes: JavaClasses) -> Optional[str]:
    """Why generated code in another package cannot name the class, or None: the class and every class around it
    must be public, and a nested class static; and its package must not be hidden by a name of the generated code."""
    hidden = _hidden_package(name)
    if hidden is not None:
        return hidden
    current = classes.get(name)
    if current is None:
        return '{} is not a Java class of the module\'s main sources'.format(_dotted(name))
    while True:
        if 'public' not in current.modifiers:
            return '{} is not public'.format(_dotted(current.name))
        if '$' not in current.name:
            return None
        if 'static' not in current.modifiers:
            return '{} is an inner class, not a static nested class'.format(_dotted(current.name))
        outer = classes.by_binary.get(current.name.rsplit('$', 1)[0])
        if outer is None:
            return 'the class around {} is not in the scan'.format(_dotted(current.name))
        current = outer


def _checked(thrown: Sequence[str], classes: 'JavaClasses') -> List[str]:
    """The declared exception types that are not proven unchecked: a JDK type of _UNCHECKED_JDK, or a main-source
    class whose superclass chain reaches one."""
    out: List[str] = []
    for name in thrown:
        current: Optional[str] = _erasure(name)
        seen: Set[str] = set()
        while current and current not in _UNCHECKED_JDK and current not in seen:
            seen.add(current)
            found = classes.get(current)
            current = _erasure(found.extends) if found is not None and found.extends else None
        if not current or current not in _UNCHECKED_JDK:
            out.append(_dotted(name))
    return out


def _literal_kind(arg: str) -> Optional[str]:
    text = arg.strip()
    if text == 'null':
        return 'null'
    if text in ('true', 'false'):
        return 'boolean'
    if text.startswith('"'):
        return 'string'
    if text.startswith("'"):
        return 'char'
    if re.match(r'^-?\d+$', text):
        return 'int'
    if re.match(r'^-?\d+[lL]$', text):
        return 'long'
    if re.match(r'^-?\d+\.\d+[fF]$', text):
        return 'float'
    if re.match(r'^-?\d+\.\d+[dD]?$', text):
        return 'double'
    return None


def _accepts(param: str, arg: str) -> bool:
    kind = _literal_kind(arg)
    erased = _erasure(param)
    if kind == 'null':
        return erased not in _PRIMITIVE_NAMES
    return kind is not None and erased in _LITERAL_PARAMS[kind]


def _codec_problem(copy: planmodel.CopySpec, classes: JavaClasses) -> Optional[Tuple[str, str]]:
    """(kind, detail) when the task's ``Expected.converted(T.class, C::encode, D::decode)`` would not compile, else
    None. Only what the scan proves is accepted: T a JDK type or a public class of the module's main sources; each
    method the only one of its name in a public main-source Java class, public and not generic; ``encode`` returning
    String and either static taking T or Object, or an instance method of T taking nothing; ``decode`` static, taking
    String, CharSequence or Object and returning T."""
    codec = copy.codec or {}
    value_type = codec.get('type') or ''
    if not _JAVA_NAME.match(value_type) or value_type in (catalog.UNKNOWN, catalog.UNPROVABLE):
        return ('value-type', 'the value\'s type is not known ({}): the scan cannot tell which class the codec '
                              'converts, for example because the app reads the value as Object; answer report-only, '
                              'or give the app\'s read a single value type'.format(value_type or 'none'))
    type_name = _dotted(value_type)
    if not type_name.startswith(('java.', 'javax.')):
        problem = _access_problem(value_type, classes)
        if problem is not None:
            return ('codec', 'the value type {} cannot be named by the task: {}'.format(type_name, problem))
    for role in ('encode', 'decode'):
        symbol = codec.get(role) or ''
        owner, _, method = symbol.partition('#')
        if not owner or not method:
            return ('codec-missing', 'the {} method is not given as <class>#<method> ({!r})'.format(role, symbol))
        owner_class = classes.get(owner)
        if owner_class is None:
            return ('codec-missing', 'the {} class {} is not a Java class of the module\'s main sources'.format(
                role, _dotted(owner)))
        problem = _access_problem(owner, classes)
        if problem is not None:
            return ('codec', 'the {} method {} cannot be called from the task: {}'.format(role, symbol, problem))
        named = [m for m in owner_class.methods if m.name == method]
        if not named:
            return ('codec-missing', '{} declares no method {}'.format(_dotted(owner), method))
        if len(named) > 1:
            return ('codec', '{} declares more than one method {}; name a method that is not overloaded'.format(
                _dotted(owner), method))
        found = named[0]
        static = 'static' in found.modifiers
        param = _erasure(found.params[0]) if len(found.params) == 1 else None
        returns = _erasure(found.returns)
        if role == 'encode':
            # Function<T, String>: a static method that takes T (or Object), or an instance method of T itself that
            # takes nothing (the method reference's receiver is the value)
            fits = returns == _STRING and ((static and param in (type_name, _OBJECT)) or
                                           (not static and not found.params and _dotted(owner) == type_name))
            wanted = 'public static String {0}({1} or Object), or public String {0}() of {1}'.format(method,
                                                                                                 type_name)
        else:
            fits = static and param in (_STRING, _CHAR_SEQUENCE, _OBJECT) and returns == type_name
            wanted = 'public static {} {}(String)'.format(type_name, method)
        if 'public' not in found.modifiers or found.generic or not fits:
            return ('codec', 'the {} method {} is not {}: it is declared {}'.format(
                role, symbol, wanted, _declared(found)))
        checked = _checked(found.throws, classes)
        if checked:
            return ('codec', 'the {} method {} declares {}, which the task\'s method reference cannot throw'.format(
                role, symbol, ', '.join(checked)))
    return None


def _declared(found: model.MethodFact) -> str:
    return '{}{}{} {}({})'.format(' '.join(found.modifiers) + ' ' if found.modifiers else '',
                                  '<...> ' if found.generic else '', found.returns or 'void', found.name,
                                  ', '.join(found.params))


def _app_context_problem(copy: planmodel.CopySpec, classes: JavaClasses) -> Optional[Tuple[str, str]]:
    """(kind, detail) when the reader's ``new C(<constants>)`` would not compile from the task's package, else
    None: C a concrete public class of the module's main sources (a nested one static) with exactly one public
    constructor that takes the constant arguments, or no constructor at all and no argument."""
    context = copy.app_context or {}
    name = context.get('class') or ''
    construction = context.get('construction') or ''
    if copy.key_mode != 'literal':
        return ('app-context', 'listed keys on an app context are not generated')
    if not construction_supported(construction, name):
        return ('app-context', 'the app context is not created with new and constant arguments')
    found = classes.get(name)
    if found is None:
        return ('app-context', 'the app context class {} is not a Java class of the module\'s main '
                               'sources'.format(_dotted(name)))
    if found.kind != 'class' or 'abstract' in found.modifiers:
        return ('app-context', 'the app context class {} is not a concrete class'.format(_dotted(name)))
    problem = _access_problem(name, classes)
    if problem is not None:
        return ('app-context', 'the reader cannot create the app context: {}'.format(problem))
    match = _NEW_EXPR.match(construction)
    args_text = match.group(2).strip() if match else ''
    args = _split_args(args_text) if args_text else []
    constructors = [m for m in found.methods if m.name == '<init>']
    if not constructors:
        if args:
            return ('app-context', '{} declares no constructor that takes {}'.format(_dotted(name), args_text))
        return None
    usable = [c for c in constructors if 'public' in c.modifiers and len(c.params) == len(args)
              and all(_accepts(p, a) for p, a in zip(c.params, args))]
    if len(usable) != 1:
        return ('app-context', '{} has {} public constructors that take ({}); the reader needs exactly '
                               'one'.format(_dotted(name), len(usable), args_text))
    checked = _checked(usable[0].throws, classes)
    if checked:
        return ('app-context', 'the constructor of {} declares {}, which the reader does not '
                               'catch'.format(_dotted(name), ', '.join(checked)))
    return None


def copy_problem(copy: planmodel.CopySpec, classes: JavaClasses) -> Optional[Dict[str, str]]:
    """``CopySpec.problem`` for a copy: why the generated task or reader would not compile with it, or None."""
    found = None
    if copy.expected == 'CONVERTED':
        found = _codec_problem(copy, classes)
    if found is None and copy.read_mode == 'app-context':
        found = _app_context_problem(copy, classes)
    if found is None:
        return None
    return {'kind': found[0], 'detail': found[1]}


KeyReach = Tuple[str, str]     # ('literal', key) or ('prefix', prefix)
GLOBAL_CONTEXT_KINDS = ('global', 'settings-manager')


def key_reach(key: Optional[str]) -> Optional[KeyReach]:
    """The keys a site key pattern stands for: ``('literal', key)``, ``('prefix', prefix)`` for ``<prefix><runtime>``,
    or None when the pattern proves no key (``<all keys>``, ``<runtime>`` without a prefix, no key)."""
    if key is None or key == catalog.ALL_KEYS:
        return None
    if catalog.RUNTIME_KEY in key:
        prefix = key.replace(catalog.RUNTIME_KEY, '')
        if not prefix or key != prefix + catalog.RUNTIME_KEY:
            return None
        return 'prefix', prefix
    return 'literal', key


def key_covers(outer: Optional[KeyReach], inner: Optional[KeyReach]) -> bool:
    """True when every key of ``inner`` is a key of ``outer``: the same literal key, a literal key or a prefix that
    starts with ``outer``'s prefix."""
    if outer is None or inner is None:
        return False
    if outer[0] == 'literal':
        return inner == outer
    return inner[1].startswith(outer[1])


def keys_overlap(first: Optional[KeyReach], second: Optional[KeyReach]) -> bool:
    """True when some key is a key of both patterns (one covers the other)."""
    return key_covers(first, second) or key_covers(second, first)


def own_context(context_kind: Optional[str], namespace: Optional[str]) -> Optional[str]:
    """The Bandana context whose own values a site of this kind reads and writes, as the conversion lists them: the
    global context (``_GLOBAL``), every space (``<space key>``, for space and supplied-string sites), or the context
    string of a named or ``NoParentBandanaContext`` site. None for an app context class (read through the app's own
    context object) and for code sites."""
    if context_kind in GLOBAL_CONTEXT_KINDS:
        return GLOBAL
    if context_kind in SPACE_KINDS:
        return catalog.SPACE_KEY_NAMESPACE
    if context_kind in ('named', 'no-parent'):
        return namespace
    return None


def copy_maps_key_as(outer: planmodel.CopySpec, key: str, target: str) -> bool:
    """True when copy ``outer`` writes the Bandana key ``key`` (a key or, for a listed-prefix ``key``, every key with
    that prefix) to the plugin-settings key ``target`` (a key, or the prefix that replaces ``key``)."""
    if outer.key_mode == 'literal':
        return outer.source_key == key and outer.target_key == target
    if not key.startswith(outer.source_key):
        return False
    return outer.target_key + key[len(outer.source_key):] == target


def global_copy_covers(other_copy: Optional[planmodel.CopySpec], copy: planmodel.CopySpec) -> bool:
    """True when ``other_copy``, the copy of a global site, writes every global value that the fallback copy of
    ``copy`` (a space or named site's copy) would write, to the same plugin-settings key in global plugin settings."""
    if other_copy is None or other_copy.target_namespace != GLOBAL:
        return False
    if copy.key_mode == 'listed-prefix' and other_copy.key_mode == 'literal':
        return False
    return copy_maps_key_as(other_copy, copy.source_key, copy.target_key)


def _fallback_global(builder: _Builder, builders: Iterable[_Builder]) -> bool:
    """True when the task copies, besides this site's own values, the global value of each key its read falls back
    to. A read through a space or named ``ConfluenceBandanaContext`` finds the global value when the context has none
    (its parent is the global context); the migrated two-step read finds it only in global plugin settings.

    Global sites are matched by the keys they cover, not by equal key patterns. Not when a global site whose key
    pattern covers this site's is not copied (a report, an open or held decision, an answer after which it has no
    copy): its not-copied line names the value, and the value stays in Bandana, as answered. Not when a global site
    whose key pattern covers this site's already copies every such value to the same plugin-settings key. A global
    site that covers only some of the keys is left to the generated loop, which skips the keys of every such site
    that is not copied (``generate.loop_exclusions``)."""
    copy = builder.copy
    if copy is None or copy.read_mode != 'own' or builder.context_kind not in SPACE_KINDS + ('named',):
        return False
    if not _has_fallback_read(builder):
        return False
    reach = key_reach(builder.key)
    for other in builders:
        if other.kind != 'data' or other.context_kind not in GLOBAL_CONTEXT_KINDS:
            continue
        if not key_covers(key_reach(other.key), reach):
            continue
        if other.handling != 'transform' or other.copy is None:
            return False
        if global_copy_covers(other.copy, copy):
            return False
    return True


def _code_keys(builder: _Builder) -> List[str]:
    """Key patterns of a code site's Bandana reads and writes (``<all keys>`` for a key listing): the values a code
    report leaves in Bandana, named in the generated task's outcome line."""
    if builder.kind != 'code':
        return []
    keys: Set[str] = set()
    for finding in builder.reads() + builder.writes():
        if finding.code not in READ_CODES + WRITE_CODES:
            continue
        keys.add(catalog.ALL_KEYS if finding.code == 'read.keys' else _key_pattern(finding.key))
    return sorted(keys)


def _expected(builder: _Builder, ctx: _Context) -> Tuple[Optional[str], Optional[Dict[str, str]]]:
    value_type = normalise_type(builder.value_type)
    kind = _kind_override(builder, type_kind(value_type, ctx.app_classes))
    for slug_name in ('value-format', 'collection-shape'):
        answer = builder.applied.get(slug_name)
        if answer is not None and (slug_name, answer.answer) in CONVERTING_ANSWERS:
            # The type is kept even when it is not a class name (an 'unknown' or 'unprovable' value, for example a
            # getter that returns Object): copy_problem then refuses the answer, so the site is never covered and
            # left uncopied without a word.
            codec = {'type': raw_type(value_type), 'encode': answer.params.get('encode', ''),
                     'decode': answer.params.get('decode', '')}
            return 'CONVERTED', codec
    shape = builder.applied.get('collection-shape')
    if shape is not None and shape.answer == 'copy-as-is':
        base = raw_type(value_type)
        if base in _LIST_BASES:
            return 'STRING_LIST', None
        if base in _MAP_BASES:
            return 'STRING_MAP', None
        return None, None
    if 'value-format' in builder.slugs or 'collection-shape' in builder.slugs:
        return None, None
    if kind == 'string':
        return 'STRING', None
    if kind == 'scalar':
        return EXPECTED_BY_TYPE[value_type], None
    if kind == 'list':
        return 'STRING_LIST', None
    if kind == 'map':
        return 'STRING_MAP', None
    return None, None


def _copy(builder: _Builder, ctx: _Context) -> Optional[planmodel.CopySpec]:
    destination = builder.destination
    if builder.kind != 'data' or destination is None or destination.store != 'plugin-settings':
        return None
    if destination.namespace is None or builder.key is None or builder.key == catalog.ALL_KEYS:
        return None
    if catalog.PLUGIN_KEY_PLACEHOLDER in builder.key or catalog.PLUGIN_KEY_PLACEHOLDER in (destination.key or ''):
        return None
    for slug_name, bad in (('existing-new-store', ('skip-copy', 'overwrite')), ('shape-change', ('overwrite',))):
        answer = builder.applied.get(slug_name)
        if answer is not None and answer.answer in bad:
            return None
    kind = builder.context_kind
    space_loop = kind in SPACE_KINDS
    if space_loop and destination.namespace != catalog.SPACE_KEY_NAMESPACE:
        return None
    if kind in ('global', 'settings-manager'):
        read_mode, read_context = 'exact-global', GLOBAL
    elif space_loop:
        read_mode, read_context = 'own', catalog.SPACE_KEY_NAMESPACE
    elif kind in ('named', 'no-parent'):
        read_mode, read_context = 'own', builder.namespace or ''
    elif kind == 'app-class':
        read_mode, read_context = 'app-context', builder.namespace or ''
    else:
        return None
    key = builder.key
    target = destination.key or key
    if catalog.RUNTIME_KEY in key:
        prefix = key.replace(catalog.RUNTIME_KEY, '')
        scheme = builder.applied.get('key-scheme')
        if not prefix or key != prefix + catalog.RUNTIME_KEY:
            return None
        if scheme is not None and scheme.answer != 'keep':
            return None
        if catalog.RUNTIME_KEY not in target or target != target.replace(catalog.RUNTIME_KEY, '') + catalog.RUNTIME_KEY:
            return None
        source_key, target_key, key_mode = prefix, target.replace(catalog.RUNTIME_KEY, ''), 'listed-prefix'
    else:
        source_key, target_key, key_mode = key, target, 'literal'
    expected, codec = _expected(builder, ctx)
    if expected is None:
        return None
    app_context = None
    if read_mode == 'app-context':
        app_context = {'class': _app_context_class(builder) or '', 'construction': _construction(builder) or ''}
    return planmodel.CopySpec(
        read_mode=read_mode, read_context=read_context, target_namespace=destination.namespace,
        target_key=target_key, source_key=source_key, key_mode=key_mode, space_loop=space_loop,
        expected=expected, codec=codec, app_context=app_context)


# ---------------------------------------------------------------------------------------------------------------------
# Status
# ---------------------------------------------------------------------------------------------------------------------

def _add_unresolved_classes(scan: model.ScanResult, builders: Dict[str, '_Builder']) -> None:
    """A class that refers to Bandana but serves no site (Bandana reached by reflection, a lookup whose calls sit
    elsewhere, Kotlin, Groovy or Scala code read by type reference only, a jar class with no matching source) gets a
    code report item, so that the plan never presents such a class as needing nothing."""
    served: Set[str] = set()
    for builder in builders.values():
        for name in builder.classes:
            served.add(name)
            served.add(name.split('$', 1)[0])
    tasks = {t.class_name for t in scan.build.upgrade_tasks}
    tasks.update(c.name for c in scan.source_classes if c.upgrade_task)
    main = _main_findings(scan)
    lookups = _lookup_classes(main)
    # Types that a code-only site replaces with an app-owned type (a value-holder record, a directly used serializer).
    replaced: Dict[str, List['_Builder']] = {}
    for builder in builders.values():
        if builder.kind != 'code' or builder.code_rules.get('bandana-type-no-data') is None:
            continue
        for finding in builder.findings:
            if finding.code == 'type.serializer':
                replaced.setdefault(catalog.BANDANA_SERIALIZER, []).append(builder)
            elif finding.code == 'type.record':
                replaced.setdefault(catalog.CONFLUENCE_BANDANA_RECORD, []).append(builder)
    unserved: Dict[str, List[model.Finding]] = {}
    for finding in main:
        if finding.code not in catalog.APPLICABILITY_CODES:
            continue
        name = class_of(finding)
        if not name:
            continue
        if (name in served or name.split('$', 1)[0] in served) and finding.code != 'jar.unmatched':
            # a served class still gets a report item for a manager call that the source scan did not follow
            continue
        if name.split('$', 1)[0] in tasks and _presence_check_only(finding):
            continue
        unserved.setdefault(name, []).append(finding)
    for name, items in sorted(unserved.items()):
        refs: Set[str] = set()
        type_only = True
        for finding in items:
            if finding.code == 'jar.class-ref':
                refs.update(finding.facts.get('refs') or [])
            elif finding.code == 'type.public' and finding.facts.get('type'):
                refs.add(finding.facts['type'])
            else:
                type_only = False
        if type_only and refs and all(ref in replaced for ref in refs):
            # the class only names types that a code-only site replaces: it is changed with that site
            for ref in sorted(refs):
                for builder in replaced[ref]:
                    if name not in builder.classes:
                        builder.classes.append(name)
            continue
        for finding in items:
            _add_unresolved(builders, name, finding, lookups)


def _add_unresolved(builders: Dict[str, '_Builder'], name: str, finding: model.Finding, lookups: Set[str]) -> None:
    """Add a finding to the code report item of a class that serves no site."""
    sid = catalog.site_id('code', name, catalog.CODE_KEY)
    builder = builders.get(sid)
    if builder is None:
        builder = _Builder(id=sid, kind='code', context_kind=None, namespace=name, key=catalog.CODE_KEY)
        builder.classes = [name]
        builders[sid] = builder
    if name in lookups:
        # the manager bean looked up by name: the route to the write methods the public interface lacks
        builder.code_rules.setdefault('internal-write-path', 'internal-write-path')
    else:
        builder.code_rules.setdefault('custom-context', 'context-unresolved')
    if finding not in builder.findings:
        builder.findings.append(finding)


def _presence_check_only(finding: model.Finding) -> bool:
    """A string constant that names only the manager class, as an upgrade task's presence check does."""
    if finding.code == 'acquire.reflective':
        return finding.facts.get('literal') == catalog.BANDANA_MANAGER
    if finding.code == 'jar.string-ref':
        return finding.facts.get('value') == catalog.BANDANA_MANAGER
    return False


# The shape facts that bridge verification requires of an upgrade task (verify.py: the task shape and the export),
# read from the scanned jar.
BRIDGE_PRESENCE_CHECK = catalog.BANDANA_MANAGER
BRIDGE_VERSION_METHOD = 'com.atlassian.sal.api.ApplicationProperties#getVersion:'
BRIDGE_TASK_EXPORT = 'com.atlassian.sal.api.upgrade.PluginUpgradeTask'
_BRIDGE_DESCRIPTOR_MODULES = ('component', 'component-import', 'module-type')
_BRIDGE_MAX_MAJOR = 65


def _bridge_task_problems(task: model.JarClass, task_classes: Sequence[model.JarClass],
                          jars: Sequence[model.JarFacts], bandana_classes: Iterable[str] = ()) -> List[str]:
    """What keeps an existing upgrade task from passing the bridge checks of the task itself (shape and export)."""
    problems = []
    bandana = set(bandana_classes)
    if any(t.split('$', 1)[0] in bandana for item in task_classes for t in item.init_new_types):
        problems.append('creates a Bandana class in its constructor or static initializer')
    if BRIDGE_PRESENCE_CHECK not in task.bandana_strings:
        problems.append('no presence check')
    if not any(ref.startswith(BRIDGE_VERSION_METHOD) for ref in task.method_refs):
        problems.append('no product version read')
    if any(item.bandana_refs for item in task_classes):
        problems.append('names a Bandana type')
    if 'doUpgrade' not in task.athrow_methods:
        problems.append('doUpgrade never throws')
    wanted = '{}#{}'.format(task.name, BRIDGE_TASK_EXPORT)
    exported = any(line.strip() == wanted for facts in jars for line in facts.spring_index.get('exports', []))
    if not exported and not any(task.name in facts.spring_xml_classes for facts in jars):
        problems.append('not exported as PluginUpgradeTask')
    return problems


def _existing_bridge(scan: model.ScanResult) -> bool:
    """True only for a jar whose remaining Bandana use is a conversion package that passes the bridge checks
    (status ``already-compatible``, reason ``existing-bridge``): every class that refers to Bandana is reached from
    an existing upgrade task that has the presence check, reads the product version, throws from ``doUpgrade`` and is
    exported as a ``PluginUpgradeTask``; no such class is created at start or used by any other class; both Bandana
    packages are optional imports. Anything less gives ``applicable``, so that the sites and decisions are listed."""
    if not scan.jars:
        return False
    if not scan.build.upgrade_tasks and not any(c.upgrade_task for c in scan.source_classes):
        return False
    imports = {item.package: item.resolution for jar_facts in scan.jars for item in jar_facts.bandana_imports}
    if any(imports.get(root) != 'optional' for root in catalog.BANDANA_ROOT_PACKAGES):
        return False
    if any(resolution != 'optional' for resolution in imports.values()):
        return False
    if any(jar_facts.dynamic_imports for jar_facts in scan.jars):
        return False
    tasks = {t.class_name for t in scan.build.upgrade_tasks}
    tasks.update(c.name for c in scan.source_classes if c.upgrade_task)
    tasks.update(f.enclosing_class.name for f in scan.findings
                 if f.enclosing_class is not None and f.enclosing_class.upgrade_task)
    tasks = {t.split('$', 1)[0] for t in tasks}
    bandana_classes: Set[str] = set()
    for finding in _main_findings(scan):
        if finding.code not in catalog.APPLICABILITY_CODES:
            continue
        if finding.code == 'acquire.generated' and finding.facts.get('source') == 'import-package':
            continue        # the optional imports themselves, checked above
        if finding.code in ('acquire.descriptor', 'acquire.spring-xml', 'velocity.bandana', 'jar.dynamic-import'):
            return False    # Bandana named outside the classes, or a dynamic import
        name = class_of(finding)
        if not name:
            if finding.code.startswith(('read.', 'write.', 'acquire.')):
                return False    # a Bandana use the plan cannot attach to a class
            continue        # an import line or a manifest entry
        outer = name.split('$', 1)[0]
        if outer in tasks and _presence_check_only(finding):
            # an upgrade task's presence check names the manager class as a string and nothing else
            continue
        bandana_classes.add(outer)
    if not bandana_classes:
        return False
    by_outer: Dict[str, List[model.JarClass]] = {}
    for jar_class in scan.jar_classes:
        by_outer.setdefault(jar_class.name.split('$', 1)[0], []).append(jar_class)
    if any(name not in by_outer for name in bandana_classes):
        return False        # a Bandana class the jar does not show
    for jar_class in scan.jar_classes:
        outer = jar_class.name.split('$', 1)[0]
        if jar_class.major > _BRIDGE_MAX_MAJOR:
            return False    # bytecode above Java 21
        if any(catalog.is_internal_name(ref) for ref in jar_class.class_refs):
            return False    # internal Bandana API
        if any('#createSettingsForNamespace:' in ref for ref in jar_class.method_refs):
            return False    # a method the 10.2 API does not have
        if outer in bandana_classes and jar_class.start_loaded:
            return False    # a Bandana class created at start
        if jar_class.start_loaded and any(t.split('$', 1)[0] in bandana_classes for t in jar_class.init_new_types):
            return False    # a start-loaded class (the task too) creates a Bandana class in its constructor
        if outer in bandana_classes or outer in tasks:
            continue
        if any(ref.split('$', 1)[0] in bandana_classes for ref in jar_class.class_refs):
            return False    # a class outside the package uses a Bandana class
        if any(ref.split('$', 1)[0] in bandana_classes for ref in jar_class.signature_types):
            return False    # a field or signature names a Bandana class
    for jar_facts in scan.jars:
        if not jar_facts.plugin_key or any(jar_facts.descriptor_modules.get(m, 0) for m in _BRIDGE_DESCRIPTOR_MODULES):
            return False    # no plugin key, or a component, component-import or module-type module
        if any(catalog.is_bandana_name(n) for n in list(jar_facts.descriptor_classes) +
               list(jar_facts.spring_xml_classes)):
            return False    # Bandana named in the descriptor or Spring XML
    # Every Bandana class is reached from a task that passes the task checks: an existing task covers it.
    reached: Set[str] = set()
    for task in sorted(tasks):
        if task in bandana_classes:
            return False    # the start-loaded task itself names Bandana
        task_classes = by_outer.get(task, [])
        main = next((c for c in task_classes if c.name == task), None)
        if main is None:
            continue
        refs = {ref.split('$', 1)[0] for item in task_classes for ref in item.class_refs}
        if not refs & bandana_classes:
            continue        # a task that converts nothing from Bandana
        if _bridge_task_problems(main, task_classes, scan.jars, bandana_classes):
            return False
        pending = sorted(refs & bandana_classes)
        while pending:
            name = pending.pop()
            if name in reached:
                continue
            reached.add(name)
            for item in by_outer.get(name, []):
                pending.extend(sorted({r.split('$', 1)[0] for r in item.class_refs} & bandana_classes - reached))
    return reached == bandana_classes


def _compile_errors(scan: model.ScanResult) -> List[model.Finding]:
    return [f for f in scan.findings if f.code == 'build.compile-error']


@dataclass
class _Status:
    status: str
    reasons: List[str]
    source_only: bool
    release_blocked_by: Optional[str]
    dependencies: List[str]


def _status(scan: model.ScanResult, builders: Mapping[str, _Builder], decisions: Sequence[_DecisionDraft],
            existing_bridge: bool) -> _Status:
    build = scan.build
    compile_version = _version_tuple(build.confluence_compile)
    release_blocked: Optional[str] = None
    if compile_version is not None and compile_version[0] >= 11:
        release_blocked = 'compiles-against-11'
    elif build.compiler_release is not None and build.compiler_release > 21:
        release_blocked = 'bytecode-above-21'
    elif compile_version is not None and compile_version[0] < 10:
        release_blocked = 'compile-baseline-below-10.0'
    elif compile_version is not None and compile_version < (10, 2):
        baseline = next((d for d in decisions if d.slug == 'compile-baseline'), None)
        if baseline is None or baseline.state == 'open':
            release_blocked = 'compile-baseline-open'
    if existing_bridge and release_blocked in ('compiles-against-11', 'bytecode-above-21'):
        retire = next((d for d in decisions if d.slug == 'retire'), None)
        if retire is None or retire.answer is None or retire.answer.answer != 'confirmed-published':
            release_blocked = 'retire-unconfirmed'
        else:
            release_blocked = None

    def result(status: str, reasons: List[str], source_only: bool = False, deps: Optional[List[str]] = None) -> _Status:
        return _Status(status, reasons, source_only, release_blocked, deps or [])

    if not scan.complete:
        return result('uncertain', ['scan-incomplete'])
    main = _main_findings(scan)
    applicable = [f for f in main if f.code in catalog.APPLICABILITY_CODES]
    if 'build-failed' in scan.gaps and not _compile_errors(scan) and not any(
            (e.codes or {}).get('build.compile-error') for e in scan.excluded):
        # the log shows a failed build, but no compiler error the scan could map to a file of the module
        return result('uncertain', ['build-failed-unparsed'])
    if not applicable:
        if any(f.code == 'bamboo.signal' for f in main):
            return result('not-applicable', ['bamboo-only'])
        if scan.jars and 'jar-mismatch' in scan.gaps:
            return result('uncertain', ['jar-mismatch'])
        if scan.jars:
            return result('not-applicable', ['no-findings-jar-scanned'])
        return result('uncertain', ['jar-not-scanned'])
    if build.transformer_required:
        return result('blocked', ['transformer-required'], deps=[catalog.TRANSFORMER_DEPENDENCY])
    source_only = False
    errors = _compile_errors(scan)
    if errors:
        if any(not e.facts.get('atRemovedMember') for e in errors):
            return result('uncertain', ['compile-error-outside-removed-members'])
        source_only = True
        error_findings = {str(e.facts.get('finding')) for e in errors if e.facts.get('finding')}
        error_lines = {(e.file, e.line) for e in errors}
        for builder in builders.values():
            ids = {f.id for f in builder.findings}
            lines = {(f.file, f.line) for f in builder.findings}
            if ids & error_findings or lines & error_lines:
                if any(d.site == builder.id and d.state == 'open' for d in decisions):
                    return result('blocked', ['removed-member-needs-decision'], source_only=True)
    if not scan.jars and any(f.language in ('kotlin', 'groovy', 'scala') for f in applicable):
        return result('uncertain', ['lexical-only-without-jar'], source_only=source_only)
    if release_blocked in ('compiles-against-11', 'bytecode-above-21', 'retire-unconfirmed',
                           'compile-baseline-below-10.0', 'compile-baseline-open'):
        return result('blocked', [release_blocked], source_only=source_only)
    if existing_bridge and not (compile_version is not None and compile_version[0] >= 11) and not (
            build.compiler_release is not None and build.compiler_release > 21):
        if 'jar-mismatch' in scan.gaps:
            return result('uncertain', ['jar-mismatch'])
        return result('already-compatible', ['existing-bridge'])
    reasons = ['bandana-findings'] + (['source-only'] if source_only else [])
    return result('applicable', reasons, source_only=source_only)


# ---------------------------------------------------------------------------------------------------------------------
# Plan
# ---------------------------------------------------------------------------------------------------------------------

def _class_findings(scan: model.ScanResult) -> Dict[str, List[model.Finding]]:
    out: Dict[str, List[model.Finding]] = {}
    for finding in _main_findings(scan):
        name = class_of(finding)
        if name:
            out.setdefault(name, []).append(finding)
    return out


def _serializer_contexts(scan: model.ScanResult) -> Set[str]:
    names: Set[str] = set()
    for finding in _main_findings(scan):
        name = class_of(finding)
        if not name:
            continue
        if finding.code == 'type.context-impl' and finding.facts.get('serializerFactory'):
            names.add(name)
        if finding.code == 'type.serializer-factory':
            names.add(name)
    for source in scan.source_classes:
        if catalog.BANDANA_SERIALIZER_FACTORY in source.implements:
            names.add(source.name)
    return names


def _codec_calls(scan: model.ScanResult) -> Optional[Tuple[str, str]]:
    calls = []
    for finding in _main_findings(scan):
        if finding.code != 'type.serializer':
            continue
        codec = finding.facts.get('codecCalls') or {}
        encode = codec.get('serialize') or []
        decode = codec.get('deserialize') or []
        if len(encode) == 1 and len(decode) == 1:
            calls.append((str(encode[0]), str(decode[0])))
        else:
            return None
    if len(set(calls)) == 1:
        return calls[0]
    return None


def _module_draft(slug_name: str, options: Optional[List[str]] = None, default: Optional[str] = None,
                  default_held_by: Optional[str] = None) -> _DecisionDraft:
    return _DecisionDraft(id=catalog.decision_id(slug_name, None), slug=slug_name, scope='module', site=None,
                          options=list(options if options is not None else catalog.slug(slug_name).options),
                          default=default, default_held_by=default_held_by, default_params={}, held_by=[],
                          position=('', 0, 0))


def _severity(names: Iterable[Optional[str]]) -> Optional[str]:
    best: Optional[str] = None
    for name in names:
        if name is None:
            continue
        if best is None or SEVERITY.index(name) > SEVERITY.index(best):
            best = name
    return best


def _target_paths(task: planmodel.TaskSpec) -> List[str]:
    folder = posixpath.join(task.source_directory, *task.package.split('.')) if task.package else \
        task.source_directory
    return [posixpath.normpath(posixpath.join(folder, TASK_SIMPLE_NAME + '.java')),
            posixpath.normpath(posixpath.join(folder, READER_SIMPLE_NAME + '.java'))]


def task_paths(task: planmodel.TaskSpec) -> List[str]:
    """Paths (relative to the module root) of the generated task and reader."""
    return _target_paths(task)


def _context_classes(context_class: str, serializer_contexts: Set[str], scan: model.ScanResult) -> List[str]:
    return [context_class] + (_serializer_classes_for(context_class, scan) if context_class in serializer_contexts
                              else [])


def context_classes(context_class: str, scan: model.ScanResult) -> List[str]:
    """The classes that the plan lists with a data site because the site is read through the app-defined context
    ``context_class``: the context class and, for a context that supplies a serializer, the serializer classes linked
    to it in ``scan``. They need not hold a read or write of the site."""
    return _context_classes(context_class, _serializer_contexts(scan), scan)


def _serializer_classes_for(context_class: str, scan: model.ScanResult) -> List[str]:
    serializers = sorted({class_of(f) for f in _main_findings(scan) if f.code == 'type.serializer' and class_of(f)})
    linked: List[str] = []
    if scan.jars:
        refs = set()
        for jar_class in scan.jar_classes:
            if jar_class.name.split('$', 1)[0] == context_class:
                refs.update(r.split('$', 1)[0] for r in jar_class.class_refs)
        linked = [name for name in serializers if name in refs]
    else:
        package = _package_of(context_class)
        linked = [name for name in serializers if _package_of(name) == package]
    return linked


def sites_only_in_tests(scan: model.ScanResult) -> Dict[str, List[str]]:
    """Site IDs whose findings are all in test scope, with their finding IDs (listed with 'test-scope-only')."""
    return _build_sites(scan)[1]


def settings_factory_beans(scan: model.ScanResult) -> Tuple[List[str], List[str]]:
    """The module's Spring Scanner beans of a plugin-settings factory type, as (bean names of the
    ExtendedPluginSettingsFactory imports that Confluence always reads, other beans next to which the task's own
    unqualified ``PluginSettingsFactory`` import is not a tested form).

    Imports come from every scanned jar's Spring Scanner index and from the ``@ComponentImport`` and
    ``@ConfluenceImport`` fields and parameters of main-scope Java sources. Confluence reads the index files
    ``imports`` and ``imports-confluence``; other products' files are not read there. An import that names no bean
    gets Spring Scanner's default name. Listed as other: a ``PluginSettingsFactory`` import under another name than
    the default, an import of either factory in a ``profile-<name>/`` index file or in a class under a profile
    annotation (whether the profile is active is not known), and an ``<osgi:reference>`` of either factory."""
    entries: List[Tuple[str, str, bool]] = []          # (index entry, where, depends on a profile)
    for jar_facts in scan.jars:
        for name, lines in sorted(jar_facts.spring_index.items()):
            parts = name.split('/')
            if parts[-1] not in catalog.CONFLUENCE_IMPORT_INDEX_FILES:
                continue
            entries.extend((line.strip(), 'index ' + name, len(parts) > 1) for line in lines if line.strip())
    for source_class in scan.source_classes:
        if source_class.scope == 'main':
            profiled = any(a in catalog.PROFILE_ANNOTATIONS for a in source_class.annotations)
            entries.extend((entry, source_class.name, profiled) for entry in source_class.settings_factory_imports)
    extended: Set[str] = set()
    other: Set[str] = set()
    for entry, where, profiled in entries:
        interface, _, bean = (part.strip() for part in entry.partition('#'))
        if interface not in catalog.PLUGIN_SETTINGS_FACTORIES:
            continue
        if profiled:
            other.add('{} ({}, depends on a Spring profile)'.format(entry, where))
        elif interface == catalog.EXTENDED_SETTINGS_FACTORY:
            extended.add(bean or catalog.EXTENDED_SETTINGS_FACTORY_BEAN)
        elif bean and bean != catalog.SETTINGS_FACTORY_BEAN:
            other.add('{} ({})'.format(entry, where))
    other.update('osgi:reference ' + item for item in scan.build.settings_factory_references)
    return sorted(extended), sorted(other)


def _scanner_import_problem(extended: Sequence[str], other: Sequence[str],
                            qualifier_import: Optional[str]) -> Optional[Tuple[str, str]]:
    if other:
        return ('beans', 'the module has another bean of a plugin-settings factory type: {}; the '
                'task\'s own PluginSettingsFactory import is not a tested form next to it'.format('; '.join(other)))
    names = sorted(set(extended) - {catalog.EXTENDED_SETTINGS_FACTORY_BEAN})
    if names:
        return ('beans', 'the module imports ExtendedPluginSettingsFactory as bean {}; only an '
                'import under the default name {} is handled'.format(', '.join(names),
                                                                      catalog.EXTENDED_SETTINGS_FACTORY_BEAN))
    if extended and qualifier_import != 'mandatory':
        how = {'optional': 'imports it only with resolution:=optional',
               'absent': 'does not import it'}.get(qualifier_import or '', 'could not be read')
        return ('qualifier-import', 'the task needs @Qualifier from {} next to the '
                'ExtendedPluginSettingsFactory import, and the module\'s Import-Package {}; add the package to '
                'Import-Package (or end the instruction with *) and run plan again'.format(catalog.QUALIFIER_PACKAGE,
                                                                                            how))
    return None


def scanner_import_problem(task: planmodel.TaskSpec) -> Optional[Tuple[str, str]]:
    """(kind, detail) when the Spring Scanner form of the task cannot be generated for the module's plugin-settings
    factory beans, else None. Kind 'beans': another bean of a factory type, or an Extended import under another bean
    name; kind 'qualifier-import': the task needs @Qualifier and the release does not import its package
    (``generate.scanner_import_refusal`` gives the refusal code)."""
    return _scanner_import_problem(task.extended_factory_imports or [], task.other_settings_factory_beans or [],
                                   task.qualifier_import)


def task_registration_problem(task: Optional[planmodel.TaskSpec]) -> Optional[Tuple[str, str]]:
    """``scanner_import_problem`` for a task registered through Spring Scanner; None for any other task."""
    if task is None or task.registration != 'spring-scanner':
        return None
    return scanner_import_problem(task)


def build_plan(scan: model.ScanResult, answers: Mapping[str, planmodel.DecisionAnswer] = {}, *,
               later_11_only: bool = False, scan_ref: Optional[planmodel.FileRef] = None,
               decisions_ref: Optional[planmodel.FileRef] = None) -> planmodel.Plan:
    """Classify a scan into a plan (sites, reports, decisions, classes, status, quarantine, task, residue)."""
    # A conversion that generate already wrote into the tree is not app Bandana use: its classes serve no site, and
    # the plan describes it instead of planning a second task. The status and the existing-bridge test read the whole
    # scan.
    conversions = own_conversions(scan)
    full_scan = scan
    scan = _without_conversions(full_scan, conversions)
    builders, _test_only = _build_sites(scan)
    class_findings = _class_findings(scan)
    ctx = _Context(scan=scan, app_classes=_app_class_names(scan), class_findings=class_findings,
                   secret_hints=[f for f in _main_findings(scan) if f.code == 'secret.hint'],
                   serializer_contexts=_serializer_contexts(scan), codec_calls=_codec_calls(scan))
    for builder in builders.values():
        builder.value_type, builder.value_types = _site_value_type(builder) if builder.kind == 'data' else \
            (None, [])
        names: List[str] = []
        for finding in builder.findings:
            name = class_of(finding)
            if name and name not in names:
                names.append(name)
        app_context = _app_context_class(builder) if builder.kind == 'data' else None
        for name in _context_classes(app_context, ctx.serializer_contexts, scan) if app_context else []:
            if name not in names:
                names.append(name)
        builder.classes = names
    _add_unresolved_classes(scan, builders)
    _match_hints(scan, builders)

    invalid: Dict[str, str] = {}
    site_drafts: List[_DecisionDraft] = []
    for builder in builders.values():
        site_drafts.extend(_classify_site(builder, ctx, answers, invalid))
    drafts_by_site: Dict[str, List[_DecisionDraft]] = {}
    for draft in site_drafts:
        drafts_by_site.setdefault(draft.site or '', []).append(draft)

    for builder in builders.values():
        builder.destination = _destination(builder)
        _apply_report_answers(builder)
        reason = _report_reason(builder)
        own = drafts_by_site.get(builder.id, [])
        if reason is not None or builder.report_answer is not None:
            builder.handling = 'report'
        elif any(d.state == 'open' for d in own) or builder.held_by:
            builder.handling = 'transform-after-decision'
        else:
            builder.handling = 'transform'
    # Copies after every site's handling is known, and the global-fallback copy of a space or named site after every
    # copy: it depends on the handling and the copy of the global sites whose keys cover the site's.
    java_classes = JavaClasses(scan)
    for builder in builders.values():
        builder.copy = _copy(builder, ctx) if builder.handling != 'report' else None
    for builder in builders.values():
        if builder.copy is not None:
            builder.copy.fallback_global = _fallback_global(builder, builders.values())
            builder.copy.problem = copy_problem(builder.copy, java_classes)

    data_sites = [b for b in builders.values() if b.kind == 'data' and b.handling != 'report']
    transform_data = [b for b in data_sites if b.handling == 'transform']
    would_cover = [b for b in transform_data if b.copy is not None]
    # A site whose copy the task cannot compile (copy_problem) keeps the whole task from being generated, as a
    # registration problem does: no site is covered, and the plan, the report and generate name the refusal.
    copy_problems = [b for b in would_cover if b.copy is not None and b.copy.problem]
    existing_bridge = _existing_bridge(full_scan)

    # Module decisions.
    build = scan.build
    module_drafts: List[_DecisionDraft] = []
    compile_version = _version_tuple(build.confluence_compile)
    if compile_version is not None and compile_version < (10, 2) and data_sites:
        options = list(catalog.slug('compile-baseline').options)
        if compile_version[0] < 10:
            options = ['report-only']
        module_drafts.append(_module_draft('compile-baseline', options))
    if transform_data:
        if build.spring_scanner:
            module_drafts.append(_module_draft('task-registration', default='spring-scanner'))
        else:
            module_drafts.append(_module_draft('task-registration', default='xml'))
    if data_sites and (not build.import_instruction_present or build.instructions_empty):
        module_drafts.append(_module_draft('import-instruction'))
    above_line = (compile_version is not None and compile_version[0] >= 11) or (
        build.compiler_release is not None and build.compiler_release > 21)
    if later_11_only or (existing_bridge and above_line):
        module_drafts.append(_module_draft('retire'))
    if any(t.finalization for t in build.upgrade_tasks):
        module_drafts.append(_module_draft('zdu'))
    for draft in module_drafts:
        _resolve(draft, answers, (), invalid)

    status_info = _status(full_scan, builders, site_drafts + module_drafts, existing_bridge)
    release_id = catalog.decision_id('release-mode', None)
    release_value: Optional[str] = None
    release_source: Optional[str] = None
    if status_info.release_blocked_by is None and data_sites:
        info = catalog.slug('release-mode')
        held = info.default_hold is not None and catalog.is_held(info.default_hold)
        draft = _module_draft('release-mode', default=None if held else info.default,
                              default_held_by=info.default_hold if held else None)
        if later_11_only:
            draft.answer = planmodel.DecisionAnswer('split', 'caller', {}, None)
            draft.state = 'answered'
            draft.applied = True
            if release_id in answers and answers[release_id].answer != 'split':
                invalid[release_id] = 'unknown-option'
        else:
            _resolve(draft, answers, (), invalid)
        module_drafts.insert(0, draft)
        if draft.applied and draft.answer is not None:
            release_value, release_source = draft.answer.answer, draft.answer.source
        if release_value == 'split' and not any(d.slug == 'retire' for d in module_drafts):
            retire = _module_draft('retire')
            _resolve(retire, answers, (), invalid)
            module_drafts.append(retire)
    release_mode = planmodel.ReleaseMode(release_id, release_value, release_source, status_info.release_blocked_by)

    # Compile baseline answered 'report-only': nothing is converted.
    baseline = next((d for d in module_drafts if d.slug == 'compile-baseline'), None)
    if baseline is not None and baseline.applied and baseline.answer is not None and \
            baseline.answer.answer == 'report-only':
        for builder in data_sites:
            builder.handling = 'report'
            builder.report_answer = 'answered-report-only'
            builder.copy = None
        data_sites, transform_data, would_cover = [], [], []

    # Registration, coverage, apply_now.
    registration: Optional[str] = None
    registration_draft = next((d for d in module_drafts if d.slug == 'task-registration'), None)
    if registration_draft is not None and registration_draft.answer is not None:
        option = registration_draft.answer.answer
        if option in ('spring-scanner', 'add-spring-scanner'):
            registration = 'spring-scanner'
        elif option == 'xml':
            registration = 'xml'
    # The Spring Scanner form of the task needs plugin-settings factory beans it can be generated next to; when it
    # cannot be, no site is covered and the plan and the report say why (task_registration_problem).
    extended_imports, other_factory_beans = settings_factory_beans(scan)
    instruction_draft = next((d for d in module_drafts if d.slug == 'import-instruction'), None)
    if instruction_draft is not None and instruction_draft.applied and instruction_draft.answer is not None and \
            instruction_draft.answer.answer == 'add-explicit-instruction':
        qualifier_import: Optional[str] = 'mandatory'      # fix-imports adds an instruction that ends with '*'
    else:
        qualifier_import = build.qualifier_import.resolution if build.qualifier_import is not None else None
    registration_problem = _scanner_import_problem(extended_imports, other_factory_beans, qualifier_import) \
        if registration == 'spring-scanner' else None
    registration_resolved = registration_draft is not None and registration_draft.applied and \
        registration is not None and registration_problem is None and not copy_problems and not conversions
    # A site's code is changed in this run only when the plan as a whole is applicable: a blocked, uncertain,
    # not-applicable or already-compatible plan lists no site as applyNow. A site the task copies is changed only
    # once the release mode is set: generate refuses while it is open (plan-status).
    plan_applicable = status_info.status == 'applicable'
    for builder in builders.values():
        builder.covered = builder in would_cover and registration_resolved
        builder.apply_now = plan_applicable and ((builder.covered and release_value is not None) or (
            builder.kind == 'code' and builder.handling == 'transform'))
        if builder.copy is not None and builder.copy.space_loop and builder.handling != 'report':
            builder.warnings.add('space-loop')

    # Decision order, display numbers and revision.
    module_order = {name: index for index, name in enumerate(catalog.SLUG_ORDER)}
    module_drafts.sort(key=lambda d: module_order[d.slug])
    site_drafts.sort(key=lambda d: (d.position, d.site or '', module_order[d.slug]))
    ordered = module_drafts + site_drafts
    revision = catalog.plan_revision([d.id for d in ordered])

    # Quarantine and task.
    quarantine: Optional[planmodel.Quarantine] = None
    task: Optional[planmodel.TaskSpec] = None
    if conversions:
        # The conversion already in the tree is the plan's task and quarantine (verify checks the tree against
        # them); no site is covered, and generate refuses with existing-conversion.
        first = conversions[0]
        quarantine = planmodel.Quarantine(package=first.package, classes=sorted(c.reader_class for c in conversions),
                                          existing_classes=[])
        plugin_key = first.plugin_key or _plugin_key(scan)
        from bandana import generate as _generate  # late import: generate imports this module
        spring_xml = build.spring_xml_files[0] if len(build.spring_xml_files) == 1 else None
        task = planmodel.TaskSpec(
            class_name=first.task_class, reader_class=first.reader_class, package=first.package,
            build_number=first.build_number if first.build_number is not None else 0, plugin_key=plugin_key,
            marker_key=_generate.marker_key(plugin_key) if plugin_key else None,
            registration='spring-scanner' if first.spring_managed else 'xml',
            source_directory=build.source_directory or 'src/main/java', spring_xml=spring_xml,
            existing_tasks=sorted({t.class_name for t in build.upgrade_tasks}),
            extended_factory_imports=extended_imports, other_settings_factory_beans=other_factory_beans,
            qualifier_import=qualifier_import)
    elif would_cover:
        package = quarantine_package(scan)
        existing: List[str] = []
        for builder in would_cover:
            if builder.copy is not None and builder.copy.app_context:
                context_class = builder.copy.app_context.get('class') or ''
                for name in [context_class] + _serializer_classes_for(context_class, scan):
                    if name and name not in existing:
                        existing.append(name)
        reader = package + '.' + READER_SIMPLE_NAME
        quarantine = planmodel.Quarantine(package=package, classes=[reader] + sorted(existing),
                                          existing_classes=sorted(existing))
        numbers: List[Optional[int]] = [t.build_number for t in build.upgrade_tasks]
        for finding in _main_findings(scan):
            if finding.code == 'hint.existing-task' and isinstance(finding.facts.get('buildNumber'), int):
                numbers.append(finding.facts['buildNumber'])
        build_number = max([n for n in numbers if n is not None] + [0]) + 1
        build_number = max(build_number, 1)
        plugin_key = _plugin_key(scan)
        from bandana import generate as _generate  # late import: generate imports this module
        spring_xml = build.spring_xml_files[0] if len(build.spring_xml_files) == 1 else None
        task = planmodel.TaskSpec(
            class_name=package + '.' + TASK_SIMPLE_NAME, reader_class=reader, package=package,
            build_number=build_number, plugin_key=plugin_key,
            marker_key=_generate.marker_key(plugin_key) if plugin_key else None,
            registration=registration, source_directory=build.source_directory or 'src/main/java',
            spring_xml=spring_xml, existing_tasks=sorted({t.class_name for t in build.upgrade_tasks}),
            extended_factory_imports=extended_imports, other_settings_factory_beans=other_factory_beans,
            qualifier_import=qualifier_import)

    # Classes, consequences and residue.
    quarantine_names = set(quarantine.classes) if quarantine else set()
    facts = _class_facts(scan)
    mandatory = _effective_mandatory(scan)
    if mandatory and _imports_made_optional(status_info, release_value, builders.values(), build, instruction_draft,
                                            conversions):
        # The run that generates the conversion also makes both Bandana imports optional (fix-imports, migration.md
        # Apply in this order step 2), so the consequences describe the jar that run builds, not the scanned one.
        mandatory = False
    all_builders = sorted(builders.values(), key=lambda b: b.id)
    served: Dict[str, List[_Builder]] = {}
    for builder in all_builders:
        for name in builder.classes:
            served.setdefault(name, []).append(builder)
    class_names: Set[str] = set(served)
    for name, items in class_findings.items():
        if any(f.code.startswith('acquire.') or f.code.startswith('type.') or f.code in ('jar.class-ref',
                                                                                         'jar.unmatched')
               for f in items):
            class_names.add(name)
    open_sites: Set[str] = set()
    for builder in all_builders:
        own = drafts_by_site.get(builder.id, [])
        if any(d.state == 'open' or d.held_by for d in own) or builder.held_by:
            open_sites.add(builder.id)
    entries: List[planmodel.ClassEntry] = []
    residue: List[planmodel.Residue] = []
    for name in sorted(class_names):
        item = facts.get(name, _ClassFacts())
        sites = served.get(name, [])
        findings = class_findings.get(name, [])
        acquisitions = sorted((f.id for f in findings if f.code.startswith('acquire.')), key=_finding_sort_key)
        all_resolved = all(b.apply_now for b in sites)
        keeps = (not all_resolved) and bool(acquisitions)
        resolved_codes = {'type.record', 'type.serializer'} if any(
            b.kind == 'code' and b.apply_now and b.id == catalog.site_id('code', name, catalog.CODE_KEY)
            for b in sites) else set()
        unresolved_type = any(f.code in TYPE_CODES_UNRESOLVED and f.code not in resolved_codes for f in findings) or \
            any(f.code == 'jar.unmatched' for f in findings)
        inside = name in quarantine_names
        still = (not inside) and (any(not b.apply_now for b in sites) or keeps or unresolved_type)
        remaining = [b for b in sites if not b.apply_now]
        if remaining:
            all_open = all(b.id in open_sites for b in remaining)
        else:
            all_open = item.implements_bandana and bool(open_sites)
        eligible = still and not item.start_loaded and not item.named_by_signature and not item.created_at_start \
            and all_open
        if mandatory:
            consequence = 'mandatory-import'
        elif item.spring_managed or item.start_loaded or item.named_by_signature or item.created_at_start:
            consequence = 'spring-managed'
        elif any(b.apply_now for b in sites):
            consequence = 'plain-residue'
        else:
            consequence = 'plain'
        entries.append(planmodel.ClassEntry(
            name=name, spring_managed=item.spring_managed, start_loaded=item.start_loaded,
            named_by_signature=item.named_by_signature, implements_bandana=item.implements_bandana,
            sites=[b.id for b in sites], acquisitions=acquisitions, all_resolved=all_resolved, keeps_acquisition=keeps,
            still_refers=still, eligible_residue=eligible, consequence=consequence if still else None,
            created_at_start=item.created_at_start))
        if eligible:
            open_decisions = [d.id for d in ordered if d.site in {b.id for b in remaining} and (
                d.state == 'open' or d.held_by)]
            residue.append(planmodel.Residue(class_name=name, spring_managed=item.spring_managed,
                                             named_by_signature=item.named_by_signature,
                                             sites=[b.id for b in sites], decisions=open_decisions,
                                             consequence=consequence))
    entry_by_name = {e.name: e for e in entries}

    def site_consequence(builder: _Builder) -> str:
        values = [entry_by_name[n].consequence for n in builder.classes if n in entry_by_name]
        best = _severity(values)
        if best is None:
            best = 'mandatory-import' if mandatory else 'plain'
        return best

    by_id = {b.id: b for b in builders.values()}
    decisions: List[planmodel.Decision] = []
    for display, draft in enumerate(ordered, start=1):
        # A module decision (release-mode, compile-baseline, task-registration, import-instruction, retire, zdu) is
        # not what keeps a class referring to Bandana, so it names no class consequence: the report prints the fixed
        # no-code-change sentence for it. A site decision takes the consequence of the classes that serve the site.
        consequence: Optional[str] = None
        if draft.scope == 'site' and draft.site in by_id:
            consequence = site_consequence(by_id[draft.site])
        decisions.append(planmodel.Decision(
            id=draft.id, display=display, slug=draft.slug, scope=draft.scope, site=draft.site,
            options=list(draft.options), default=draft.default, default_held_by=draft.default_held_by,
            blocking=draft.state == 'open', state=draft.state, answer=draft.answer, held_by=list(draft.held_by),
            consequence=consequence))
    decision_ids_by_site: Dict[str, List[str]] = {}
    for decision in decisions:
        if decision.site:
            decision_ids_by_site.setdefault(decision.site, []).append(decision.id)

    sites: List[planmodel.Site] = []
    reports: List[planmodel.Site] = []
    for builder in all_builders:
        rules = builder.rules or ['bandana-type-no-data']
        site = planmodel.Site(
            id=builder.id, kind=builder.kind, rule=rules[0], secondary=list(rules[1:]),
            context_kind=builder.context_kind, namespace=builder.namespace if builder.kind == 'data' else None,
            key=builder.key if builder.kind == 'data' else None,
            value_type=builder.value_type, value_types=list(builder.value_types), destination=builder.destination,
            handling=builder.handling, covered_by_task=builder.covered, apply_now=builder.apply_now,
            held_by=sorted(set(builder.held_by)),
            decisions=decision_ids_by_site.get(builder.id, []), warnings=sorted(builder.warnings),
            reads=sorted((f.id for f in builder.reads()), key=_finding_sort_key),
            writes=sorted((f.id for f in builder.writes()), key=_finding_sort_key),
            classes=list(builder.classes),
            findings=sorted((f.id for f in builder.findings + builder.same_site), key=_finding_sort_key),
            copy=builder.copy,
            reason=(builder.report_answer or _report_reason(builder)) if builder.handling == 'report' else None,
            code_keys=_code_keys(builder))
        (reports if builder.handling == 'report' else sites).append(site)

    file_hashes: Dict[str, str] = {}
    candidates: List[str] = []
    if build.pom:
        candidates.append(build.pom)
    if task is not None:
        if task.spring_xml:
            candidates.append(task.spring_xml)
        candidates.extend(_target_paths(task))
    for builder in all_builders:
        if builder.apply_now:
            candidates.extend(f.file for f in builder.findings)
    for path in candidates:
        if path in scan.file_hashes:
            file_hashes[path] = scan.file_hashes[path]

    flat_build = {
        'confluenceCompile': build.confluence_compile,
        'compilerRelease': build.compiler_release,
        'pluginKey': _plugin_key(scan),
        'springScanner': build.spring_scanner,
        'unitTests': build.unit_tests,
        'bandanaImports': [model.to_json(item) for item in build.bandana_imports],
        'pom': build.pom,
    }
    invalid_answers = [planmodel.InvalidAnswer(id=key, reason=value) for key, value in sorted(invalid.items())]
    known_ids = {d.id for d in decisions}
    for key in sorted(answers):
        if key not in known_ids and key not in invalid:
            invalid_answers.append(planmodel.InvalidAnswer(id=key, reason='stale'))
    invalid_answers.sort(key=lambda item: item.id)

    holds = catalog.active_holds()
    return planmodel.Plan(
        schema=catalog.PLAN_SCHEMA, revision=revision, tool_version=catalog.TOOL_VERSION,
        module=scan.roots[0] if scan.roots else '', scan=scan_ref, decisions_file=decisions_ref,
        status=status_info.status, status_reasons=status_info.reasons, dependencies=status_info.dependencies,
        gaps=list(scan.gaps), source_only=status_info.source_only, jar_scanned=bool(scan.jars), holds=holds,
        generation=planmodel.Generation(available=not conversions, held_by=[],
                                        existing_conversion=[c.package for c in conversions]),
        release_mode=release_mode, build=flat_build, sites=sites, reports=reports, decisions=decisions,
        invalid_answers=invalid_answers, classes=entries, excluded=list(scan.excluded), quarantine=quarantine,
        residue=residue, task=task, file_hashes=file_hashes)


def _imports_made_optional(status_info: _Status, release_value: Optional[str], builders: Iterable[_Builder],
                           build: model.BuildFacts, instruction_draft: Optional[_DecisionDraft],
                           conversions: Sequence[OwnConversion]) -> bool:
    """True when the procedure runs generate and then fix-imports on this plan (migration.md Apply in this order step
    2: an applicable plan that is not source-only, its release mode set, a site covered by the task) and fix-imports
    can edit the module's own Import-Package instruction, or add one by the import-instruction answer."""
    if status_info.status != 'applicable' or status_info.source_only or release_value is None or conversions:
        return False
    if not any(b.covered for b in builders):
        return False
    if instruction_draft is not None:
        return instruction_draft.applied and instruction_draft.answer is not None and \
            instruction_draft.answer.answer == 'add-explicit-instruction'
    return build.import_instruction_present and not build.instructions_empty and not build.import_inherited


def _finding_sort_key(finding_id: str) -> Tuple[int, str]:
    digits = finding_id[1:] if finding_id[:1] == 'F' else ''
    return (int(digits), finding_id) if digits.isdigit() else (1 << 30, finding_id)


def module_warnings(scan: model.ScanResult) -> List[Tuple[str, str]]:
    """Warnings that belong to no site, as (warning, 'file:line'), plus 'test-scope-only' for test-only sites."""
    builders, test_only = _build_sites(scan)
    for builder in builders.values():
        names: List[str] = []
        for finding in builder.findings:
            name = class_of(finding)
            if name and name not in names:
                names.append(name)
        builder.classes = names
    out = [(name, '{}:{}'.format(f.file, f.line)) for name, f in _match_hints(scan, builders)]
    by_id = {f.id: f for f in scan.findings}
    for sid in sorted(test_only):
        first = by_id.get(test_only[sid][0])
        where = '{}:{}'.format(first.file, first.line) if first else sid
        out.append(('test-scope-only', where))
    return out
