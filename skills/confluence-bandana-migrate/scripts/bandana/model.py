"""Scan-side data classes of confluence-bandana-migrate, their JSON form, and the usage error.

Every data class is written to JSON by ``to_json`` and read back by ``from_json``. JSON keys are the camelCase form
of the field names (``spring_managed`` -> ``springManaged``); keys of ``Dict`` fields are kept as they are. Every key
is always present (``None`` is written as ``null``), in field order.
"""

from __future__ import annotations

import dataclasses
import json
import sys
import typing
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional

from bandana import catalog


class UsageError(Exception):
    """A command-line or input error: a missing root or file, an exclusion outside every root, a wrong schema."""


class ScanIncomplete(Exception):
    """Not raised: an incomplete scan is recorded as data (``ScanResult.complete`` and ``incomplete``)."""


@dataclass
class ContextFact:
    kind: str                     # catalog.CONTEXT_KINDS
    value: Optional[str]
    expression: str
    app_class: Optional[str]
    parent_null: Optional[bool]
    user_derived: bool


@dataclass
class KeyFact:
    kind: str                     # 'literal' | 'constant' | 'runtime' | 'unknown'
    value: Optional[str]
    prefix: Optional[str]
    length: Optional[int]
    expression: str
    user_derived: bool


@dataclass
class EnclosingClass:
    name: str
    spring_managed: bool
    implements_bandana: bool
    upgrade_task: bool


@dataclass
class Finding:
    id: str
    code: str                     # catalog.FINDING_CODES
    file: str
    line: int
    column: int
    snippet: str
    scope: str                    # 'main' | 'test'
    language: str
    symbol: Optional[str]
    enclosing_class: Optional[EnclosingClass]
    member: Optional[str]
    context: Optional[ContextFact]
    key: Optional[KeyFact]
    value_type: Optional[str]
    literal_write: Optional[str]  # 'null' | 'empty' | None
    facts: Dict[str, Any]


@dataclass
class Incomplete:
    file: str
    reason: str                   # catalog.INCOMPLETE_REASONS


@dataclass
class Exclusion:
    package: Optional[str]
    path: Optional[str]
    source: str                   # 'caller' | 'default'
    codes: Optional[Dict[str, int]]
    # default exclusions: the source files (.java, .kt, .groovy, .scala) below the pattern that were not read
    skipped_source_files: Optional[int] = None


@dataclass
class ImportResolution:
    package: str
    resolution: str               # 'optional' | 'mandatory' | 'absent'
    decided_by: Optional[str]


@dataclass
class UpgradeTaskFact:
    class_name: str
    file: str
    line: int
    build_number: Optional[int]
    plugin_key: Optional[str]
    finalization: bool
    bandana_types: bool
    service_writes: bool
    space_loop: bool


@dataclass
class BuildFacts:
    pom: Optional[str]
    confluence_compile: Optional[str]
    compiler_release: Optional[int]
    plugin_key: Optional[str]
    spring_scanner: bool
    unit_tests: bool
    ao: bool
    import_instruction_present: bool
    instructions_empty: bool
    import_instruction: Optional[str]
    import_inherited: bool
    bandana_imports: List[ImportResolution]
    upgrade_tasks: List[UpgradeTaskFact]
    transformer_required: bool
    transformer_reasons: List[str]
    source_directory: str
    resource_directory: str
    spring_xml_files: List[str]
    descriptor: Optional[str]
    origins: Dict[str, str]
    # how the POM's Import-Package instruction (or the AMPS default) imports the package of @Qualifier,
    # org.springframework.beans.factory.annotation; None without a POM
    qualifier_import: Optional[ImportResolution] = None
    # <osgi:reference> elements of the module's Spring XML files whose interface is PluginSettingsFactory or
    # ExtendedPluginSettingsFactory, as '<interface> (<file>:<line>)'
    settings_factory_references: List[str] = dataclasses.field(default_factory=list)


@dataclass
class ManifestImport:
    package: str
    resolution: str               # 'optional' | 'mandatory'
    raw: str


@dataclass
class JarFacts:
    path: str
    sha256: str
    plugin_key: Optional[str]
    import_package_present: bool
    bandana_imports: List[ManifestImport]
    dynamic_imports: List[str]
    bundle_classpath: List[str]
    spring_index: Dict[str, List[str]]
    descriptor_modules: Dict[str, int]
    descriptor_classes: List[str]
    spring_xml_classes: List[str]
    rest_packages: List[str]
    nested: List[str]


@dataclass
class JarClass:
    name: str
    jar: str
    entry: str
    major: int
    annotations: List[str]
    implements_bandana: bool
    bandana_refs: List[str]
    bandana_strings: List[str]
    class_refs: List[str]
    signature_types: List[str]
    method_refs: List[str]
    athrow_methods: List[str]
    start_loaded: bool
    start_loaded_by: List[str]
    # invoke instructions on a Bandana manager type, per method name ('getValue': 2)
    manager_calls: Dict[str, int] = dataclasses.field(default_factory=dict)
    # classes created with 'new' in a constructor or static initializer
    init_new_types: List[str] = dataclasses.field(default_factory=list)


@dataclass
class MethodFact:
    name: str                     # '<init>' for a constructor
    modifiers: List[str]          # as declared, plus 'public' for an interface method that is not private
    params: List[str]             # canonical types, primitives not boxed; the type as written when not resolved
    returns: Optional[str]        # canonical return type; None for a constructor
    generic: bool                 # the method declares type parameters
    throws: List[str] = dataclasses.field(default_factory=list)   # the throws clause, canonical types


@dataclass
class SourceClass:
    name: str
    file: str
    line: int
    scope: str
    language: str
    kind: str                     # 'class' | 'interface' | 'enum' | 'record' | 'object'
    annotations: List[str]
    extends: Optional[str]
    implements: List[str]
    spring_managed: bool
    start_loaded_by: List[str]
    field_types: List[str]
    signature_types: List[str]
    bandana_types: List[str]
    upgrade_task: bool
    # Spring Scanner imports (@ComponentImport, @ConfluenceImport) of PluginSettingsFactory or
    # ExtendedPluginSettingsFactory on fields and parameters, as the Spring Scanner index writes them: '<interface>',
    # or '<interface>#<bean name>' when the import names a bean
    settings_factory_imports: List[str] = dataclasses.field(default_factory=list)
    # Main-scope Java classes only: the class's modifiers as declared, plus 'public' and 'static' where the language
    # implies them (a member type of an interface; 'static' for a nested enum, record or interface), and its methods
    # and constructors. Used to check that generated code can call a codec or create an app context.
    modifiers: List[str] = dataclasses.field(default_factory=list)
    methods: List[MethodFact] = dataclasses.field(default_factory=list)


@dataclass
class ScanResult:
    schema: str
    tool_version: str
    roots: List[str]
    jars: List[JarFacts]
    build_log: Optional[str]
    complete: bool
    incomplete: List[Incomplete]
    gaps: List[str]
    excluded: List[Exclusion]
    build: BuildFacts
    findings: List[Finding]
    source_classes: List[SourceClass]
    jar_classes: List[JarClass]
    file_hashes: Dict[str, str]
    # with the gap jar-mismatch: '<class> (<file>:<line>)' of each main-scope Java class the scanned jars miss
    jar_missing_classes: List[str] = dataclasses.field(default_factory=list)


# ---------------------------------------------------------------------------------------------------------------------
# JSON
# ---------------------------------------------------------------------------------------------------------------------

def camel(name: str) -> str:
    """The JSON key of a field name: ``spring_managed`` -> ``springManaged``."""
    head, *rest = name.split('_')
    return head + ''.join(part[:1].upper() + part[1:] for part in rest)


def to_json(obj: Any) -> Any:
    """The JSON value of a data class instance, list, dict or scalar."""
    if dataclasses.is_dataclass(obj) and not isinstance(obj, type):
        return {camel(f.name): to_json(getattr(obj, f.name)) for f in dataclasses.fields(obj)}
    if isinstance(obj, dict):
        return {key: to_json(value) for key, value in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [to_json(value) for value in obj]
    return obj


_HINTS: Dict[type, Dict[str, Any]] = {}


def _hints(cls: type) -> Dict[str, Any]:
    hints = _HINTS.get(cls)
    if hints is None:
        module = sys.modules.get(cls.__module__)
        hints = typing.get_type_hints(cls, globalns=vars(module) if module else None)
        _HINTS[cls] = hints
    return hints


def _convert(tp: Any, data: Any) -> Any:
    if data is None or tp is Any:
        return data
    origin = getattr(tp, '__origin__', None)
    args = getattr(tp, '__args__', ()) or ()
    if origin is typing.Union:
        options = [a for a in args if a is not type(None)]
        return _convert(options[0], data) if len(options) == 1 else data
    if origin in (list, List):
        item = args[0] if args else Any
        if not isinstance(data, list):
            raise ValueError('expected a JSON array, found {}'.format(type(data).__name__))
        return [_convert(item, value) for value in data]
    if origin in (dict, Dict):
        value_type = args[1] if len(args) > 1 else Any
        if not isinstance(data, dict):
            raise ValueError('expected a JSON object, found {}'.format(type(data).__name__))
        return {key: _convert(value_type, value) for key, value in data.items()}
    if isinstance(tp, type) and dataclasses.is_dataclass(tp):
        return from_json(tp, data)
    return data


def from_json(cls: type, data: Any) -> Any:
    """An instance of the data class ``cls`` from its JSON value. A missing key takes the field's default, else
    ``None``. Raises ValueError when the value has the wrong JSON shape."""
    if not isinstance(data, dict):
        raise ValueError('expected a JSON object for {}, found {}'.format(cls.__name__, type(data).__name__))
    hints = _hints(cls)
    values: Dict[str, Any] = {}
    for f in dataclasses.fields(cls):
        key = camel(f.name)
        if key in data:
            values[f.name] = _convert(hints[f.name], data[key])
        elif f.default is not dataclasses.MISSING:
            values[f.name] = f.default
        elif f.default_factory is not dataclasses.MISSING:  # type: ignore[misc]
            values[f.name] = f.default_factory()  # type: ignore[misc]
        else:
            values[f.name] = None
    return cls(**values)


def write_json(path: Path, data: Any) -> None:
    """Write JSON as UTF-8 with two-space indentation and a trailing newline."""
    with open(str(path), 'w', encoding='utf-8', newline='\n') as fh:
        json.dump(data, fh, indent=2, ensure_ascii=False)
        fh.write('\n')


def read_json(path: Path) -> Any:
    with open(str(path), encoding='utf-8') as fh:
        return json.load(fh)


def scan_from_json(data: Any) -> ScanResult:
    if not isinstance(data, dict) or data.get('schema') != catalog.SCAN_SCHEMA:
        found = data.get('schema') if isinstance(data, dict) else type(data).__name__
        raise UsageError('not a {} file (schema {!r})'.format(catalog.SCAN_SCHEMA, found))
    try:
        return from_json(ScanResult, data)
    except (TypeError, ValueError) as exc:
        raise UsageError('malformed {} file: {}'.format(catalog.SCAN_SCHEMA, exc))


def load_scan(path: Path) -> ScanResult:
    """Read scan.json. Raises UsageError when the file is missing, unreadable or of another schema."""
    try:
        data = read_json(Path(path))
    except (OSError, ValueError) as exc:
        raise UsageError('cannot read scan {}: {}'.format(path, exc))
    return scan_from_json(data)
