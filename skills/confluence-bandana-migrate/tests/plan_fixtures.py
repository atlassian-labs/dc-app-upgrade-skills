"""Builders for source trees, scans and plans used by the classification, generation, verify, report and CLI tests.

Not a test module. Scans are built from the data classes directly, so a plan test does not depend on the scanner;
``scan_tree`` runs the real scanner over a small module when a test wants the whole path. Every name is neutral.
"""

from __future__ import annotations

import contextlib
import hashlib
import tempfile
from pathlib import Path
from typing import Dict, Iterator, List, Mapping, Optional, Sequence

import support  # noqa: F401  (puts the skill's scripts directory on sys.path)

from bandana import catalog, classify, model, planmodel

PACKAGE = 'com.example.teamboard'
PLUGIN_KEY = 'com.example.teamboard'
SOURCE_ROOT = 'src/main/java/com/example/teamboard/'

DEFAULT_POM = '''<?xml version="1.0" encoding="UTF-8"?>
<project xmlns="http://maven.apache.org/POM/4.0.0">
    <modelVersion>4.0.0</modelVersion>
    <groupId>com.example</groupId>
    <artifactId>teamboard</artifactId>
    <version>1.0.0</version>
    <packaging>atlassian-plugin</packaging>
    <properties>
        <confluence.version>10.2.15</confluence.version>
        <maven.compiler.release>21</maven.compiler.release>
    </properties>
    <dependencies>
        <dependency>
            <groupId>com.atlassian.confluence</groupId>
            <artifactId>confluence</artifactId>
            <version>${confluence.version}</version>
            <scope>provided</scope>
        </dependency>
    </dependencies>
    <build>
        <plugins>
            <plugin>
                <groupId>com.atlassian.maven.plugins</groupId>
                <artifactId>confluence-maven-plugin</artifactId>
                <configuration>
                    <instructions>
                        <Atlassian-Plugin-Key>com.example.teamboard</Atlassian-Plugin-Key>
                        <Import-Package>
                            com.example.shared.*,
                            *
                        </Import-Package>
                    </instructions>
                </configuration>
            </plugin>
        </plugins>
    </build>
</project>
'''

DEFAULT_DESCRIPTOR = '''<atlassian-plugin key="com.example.teamboard" name="Team board" plugins-version="2">
    <plugin-info>
        <version>1.0.0</version>
    </plugin-info>
</atlassian-plugin>
'''


# ---------------------------------------------------------------------------------------------------------------------
# Holds
# ---------------------------------------------------------------------------------------------------------------------

@contextlib.contextmanager
def holds(*names: str) -> Iterator[None]:
    """Run with exactly the named holds active (none when called without names)."""
    saved = catalog.HOLDS
    catalog.HOLDS = frozenset(names)
    try:
        yield
    finally:
        catalog.HOLDS = saved


def all_holds_except(*names: str) -> List[str]:
    return [name for name in catalog.HOLD_NAMES if name not in names]


# ---------------------------------------------------------------------------------------------------------------------
# Scan-side builders
# ---------------------------------------------------------------------------------------------------------------------

def sha(text: str) -> str:
    return 'sha256:' + hashlib.sha256(text.encode('utf-8')).hexdigest()


def source_file(simple_name: str, package: str = PACKAGE) -> str:
    return 'src/main/java/' + package.replace('.', '/') + '/' + simple_name + '.java'


def enclosing(name: str, *, spring_managed: bool = False, implements_bandana: bool = False,
              upgrade_task: bool = False) -> model.EnclosingClass:
    return model.EnclosingClass(name=name, spring_managed=spring_managed, implements_bandana=implements_bandana,
                                upgrade_task=upgrade_task)


def context(kind: str, value: Optional[str] = None, *, expression: str = '', app_class: Optional[str] = None,
            parent_null: Optional[bool] = None, user_derived: bool = False) -> model.ContextFact:
    if value is None and kind == 'global':
        value = catalog.GLOBAL_NAMESPACE
    return model.ContextFact(kind=kind, value=value, expression=expression or kind, app_class=app_class,
                             parent_null=parent_null, user_derived=user_derived)


def key(value: Optional[str] = None, *, kind: str = 'literal', prefix: Optional[str] = None,
        user_derived: bool = False, expression: str = '') -> model.KeyFact:
    return model.KeyFact(kind=kind, value=value, prefix=prefix, length=len(value) if value is not None else None,
                         expression=expression or (value or 'key'), user_derived=user_derived)


def finding(code: str, cls: Optional[str], line: int, *, file: Optional[str] = None, column: int = 9,
            scope: str = 'main', language: str = 'java', symbol: Optional[str] = None,
            ctx: Optional[model.ContextFact] = None, k: Optional[model.KeyFact] = None,
            value_type: Optional[str] = None, literal_write: Optional[str] = None,
            member: Optional[str] = None, facts: Optional[Mapping[str, object]] = None,
            spring_managed: bool = False, implements_bandana: bool = False, upgrade_task: bool = False,
            snippet: str = '') -> model.Finding:
    if file is None:
        file = source_file(cls.rsplit('.', 1)[1]) if cls else 'pom.xml'
    return model.Finding(
        id='', code=code, file=file, line=line, column=column, snippet=snippet or code, scope=scope,
        language=language, symbol=symbol,
        enclosing_class=enclosing(cls, spring_managed=spring_managed, implements_bandana=implements_bandana,
                                  upgrade_task=upgrade_task) if cls else None,
        member=member, context=ctx, key=k, value_type=value_type, literal_write=literal_write,
        facts=dict(facts or {}))


def read(cls: str, line: int, ctx: model.ContextFact, k: model.KeyFact, value_type: Optional[str] = catalog.STRING,
         **kw) -> model.Finding:
    return finding('read.value', cls, line, symbol=catalog.BANDANA_MANAGER + '#getValue', ctx=ctx, k=k,
                   value_type=value_type, **kw)


def write(cls: str, line: int, ctx: model.ContextFact, k: model.KeyFact, value_type: Optional[str] = catalog.STRING,
          **kw) -> model.Finding:
    return finding('write.set', cls, line, symbol=catalog.BANDANA_MANAGER + '#setValue', ctx=ctx, k=k,
                   value_type=value_type, **kw)


def acquisition(cls: str, line: int, code: str = 'acquire.component-import', **kw) -> model.Finding:
    return finding(code, cls, line, facts=kw.pop('facts', {'target': 'param', 'qualifier': None}), **kw)


def build_facts(**overrides: object) -> model.BuildFacts:
    values: Dict[str, object] = dict(
        pom='pom.xml', confluence_compile='10.2.15', compiler_release=21, plugin_key=PLUGIN_KEY,
        spring_scanner=True, unit_tests=False, ao=False, import_instruction_present=True, instructions_empty=False,
        import_instruction='pom.xml:30', import_inherited=False,
        bandana_imports=[model.ImportResolution(package=p, resolution='mandatory', decided_by='*')
                         for p in catalog.BANDANA_ROOT_PACKAGES],
        upgrade_tasks=[], transformer_required=False, transformer_reasons=[], source_directory='src/main/java',
        resource_directory='src/main/resources', spring_xml_files=[],
        descriptor='src/main/resources/atlassian-plugin.xml',
        origins={}, qualifier_import=model.ImportResolution(package=catalog.QUALIFIER_PACKAGE,
                                                            resolution='mandatory', decided_by='*'))
    values.update(overrides)
    return model.BuildFacts(**values)


def jar_facts(**overrides: object) -> model.JarFacts:
    values: Dict[str, object] = dict(
        path='target/teamboard-1.0.0.jar', sha256=sha('jar'), plugin_key=PLUGIN_KEY, import_package_present=True,
        bandana_imports=[], dynamic_imports=[], bundle_classpath=[], spring_index={}, descriptor_modules={},
        descriptor_classes=[], spring_xml_classes=[], rest_packages=[], nested=[])
    values.update(overrides)
    return model.JarFacts(**values)


def jar_class(name: str, **overrides: object) -> model.JarClass:
    values: Dict[str, object] = dict(
        name=name, jar='target/teamboard-1.0.0.jar', entry=name.replace('.', '/') + '.class', major=65,
        annotations=[], implements_bandana=False, bandana_refs=[], bandana_strings=[], class_refs=[],
        signature_types=[], method_refs=[], athrow_methods=[], start_loaded=False, start_loaded_by=[])
    values.update(overrides)
    return model.JarClass(**values)


def source_class(name: str, **overrides: object) -> model.SourceClass:
    simple = name.rsplit('.', 1)[1]
    values: Dict[str, object] = dict(
        name=name, file=source_file(simple, name.rsplit('.', 1)[0]), line=5, scope='main', language='java',
        kind='class', annotations=[], extends=None, implements=[], spring_managed=False, start_loaded_by=[],
        field_types=[], signature_types=[], bandana_types=[], upgrade_task=False)
    values.update(overrides)
    return model.SourceClass(**values)


def number(findings: Sequence[model.Finding]) -> List[model.Finding]:
    """Give findings IDs F1, F2, ... in the scanner's order (file, line, column, code, snippet)."""
    ordered = sorted(findings, key=lambda f: (f.file, f.line, f.column, f.code, f.snippet))
    for index, item in enumerate(ordered, start=1):
        item.id = 'F{}'.format(index)
    return ordered


def scan_result(findings: Sequence[model.Finding], *, build: Optional[model.BuildFacts] = None,
                jars: Sequence[model.JarFacts] = (), source_classes: Sequence[model.SourceClass] = (),
                jar_classes: Sequence[model.JarClass] = (), complete: bool = True,
                excluded: Sequence[model.Exclusion] = (), gaps: Sequence[str] = (),
                file_hashes: Optional[Mapping[str, str]] = None, roots: Sequence[str] = ('module',)) -> \
        model.ScanResult:
    numbered = number(list(findings))
    hashes: Dict[str, str] = dict(file_hashes or {})
    if file_hashes is None:
        for item in numbered:
            if '!/' not in item.file:
                hashes.setdefault(item.file, sha(item.file))
        build_value = build or build_facts()
        if build_value.pom:
            hashes.setdefault(build_value.pom, sha(build_value.pom))
        for path in build_value.spring_xml_files:
            hashes.setdefault(path, sha(path))
    return model.ScanResult(
        schema=catalog.SCAN_SCHEMA, tool_version=catalog.TOOL_VERSION, roots=list(roots), jars=list(jars),
        build_log=None, complete=complete, incomplete=[], gaps=list(gaps), excluded=list(excluded),
        build=build or build_facts(), findings=numbered, source_classes=list(source_classes),
        jar_classes=list(jar_classes), file_hashes=dict(sorted(hashes.items())))


# ---------------------------------------------------------------------------------------------------------------------
# Source trees
# ---------------------------------------------------------------------------------------------------------------------

def java_module(files: Mapping[str, str], *, pom: Optional[str] = None) -> Dict[str, str]:
    """A minimal Maven module: the POM, the plugin descriptor and the given files (paths relative to the module)."""
    tree = {'pom.xml': pom if pom is not None else DEFAULT_POM,
            'src/main/resources/atlassian-plugin.xml': DEFAULT_DESCRIPTOR}
    tree.update(files)
    return tree


def write_files(root: Path, files: Mapping[str, object]) -> Path:
    for rel, content in files.items():
        target = root / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(content, bytes):
            target.write_bytes(content)
        else:
            with open(target, 'w', encoding='utf-8', newline='') as handle:
                handle.write(str(content))
    return root


def scan_tree(files: Mapping[str, str], jars: Sequence[Path] = (), **options: object) -> model.ScanResult:
    """Write a module tree to a temporary directory and run the real scanner over it."""
    from bandana import scan as scanner
    with tempfile.TemporaryDirectory(prefix='bandana-test-') as temp:
        root = write_files(Path(temp) / 'module', java_module(files))
        scan_options = scanner.ScanOptions(roots=[root], jars=list(jars), **options)  # type: ignore[arg-type]
        return scanner.run_scan(scan_options)


# ---------------------------------------------------------------------------------------------------------------------
# Sample scans and plans
# ---------------------------------------------------------------------------------------------------------------------

BOARD_SETTINGS = PACKAGE + '.BoardSettings'
SPACE_SETTINGS = PACKAGE + '.SpaceBoardSettings'
BOARD_STORE = PACKAGE + '.BoardStore'
LAYOUT_CONTEXT = PACKAGE + '.BoardLayoutContext'
LAYOUT = PACKAGE + '.BoardLayout'
RECORD_USAGE = PACKAGE + '.BoardRecordUsage'
REPORTING = PACKAGE + '.BoardReporting'


def _global_string_findings() -> List[model.Finding]:
    return [
        read(BOARD_SETTINGS, 42, context('global', expression='ConfluenceBandanaContext.GLOBAL_CONTEXT'),
             key(PACKAGE + '.title'), member='getTitle()', spring_managed=True),
        acquisition(BOARD_SETTINGS, 20, spring_managed=True),
        finding('type.public', BOARD_SETTINGS, 3, facts={'type': catalog.BANDANA_MANAGER}, spring_managed=True),
    ]


def _all_shapes_findings() -> List[model.Finding]:
    global_ctx = context('global', expression='ConfluenceBandanaContext.GLOBAL_CONTEXT')
    findings = _global_string_findings()
    findings += [
        read(BOARD_SETTINGS, 50, global_ctx, key(PACKAGE + '.enabled'), catalog.BOOLEAN, spring_managed=True),
        read(BOARD_SETTINGS, 55, global_ctx, key(PACKAGE + '.columns'), catalog.STRING_LIST, spring_managed=True),
        read(BOARD_SETTINGS, 60, global_ctx, key(PACKAGE + '.labels'), catalog.STRING_MAP, spring_managed=True),
        read(BOARD_SETTINGS, 65, global_ctx, key(PACKAGE + '.layout'), LAYOUT, spring_managed=True),
        read(SPACE_SETTINGS, 30, context('space', expression='new ConfluenceBandanaContext(space)'),
             key(PACKAGE + '.space.title')),
        read(BOARD_STORE, 30, context('named', PACKAGE + '.boards', expression='new ConfluenceBandanaContext(BOARDS)'),
             key(PACKAGE + '.board.owner')),
        read(BOARD_STORE, 40, context('no-parent', PACKAGE + '.archive',
                                      expression='new NoParentBandanaContext(ARCHIVE)'),
             key(PACKAGE + '.archive.owner')),
        read(BOARD_STORE, 50, context('named', PACKAGE + '.boards', expression='new ConfluenceBandanaContext(BOARDS)'),
             key(None, kind='runtime', prefix=PACKAGE + '.board.', expression='PREFIX + id')),
        read(BOARD_STORE, 60, context('app-class', PACKAGE + '.layouts', expression='new BoardLayoutContext()',
                                      app_class=LAYOUT_CONTEXT, parent_null=True),
             key(PACKAGE + '.board.layout')),
        finding('type.context-impl', LAYOUT_CONTEXT, 8, implements_bandana=True,
                facts={'contextKey': None, 'parentNull': True, 'serializerFactory': False}),
        finding('type.record', RECORD_USAGE, 12, facts={'persisted': False}),
        finding('sql.bandana', REPORTING, 22),
    ]
    return findings


def _sample_classes(kind: str) -> List[model.SourceClass]:
    classes = [source_class(BOARD_SETTINGS, spring_managed=True,
                            annotations=['org.springframework.stereotype.Component'],
                            start_loaded_by=['annotation:Component'])]
    if kind == 'all-shapes':
        classes += [source_class(SPACE_SETTINGS), source_class(BOARD_STORE),
                    source_class(LAYOUT_CONTEXT, implements=[catalog.BANDANA_CONTEXT], modifiers=['final', 'public']),
                    source_class(LAYOUT, modifiers=['final', 'public'], methods=LAYOUT_METHODS),
                    source_class(RECORD_USAGE), source_class(REPORTING)]
    return classes


# The codec of the all-shapes sample's layout site (its value-format answer names LAYOUT#toText and LAYOUT#parse):
# public String toText() and public static BoardLayout parse(String), as in a public final class BoardLayout.
LAYOUT_METHODS = [
    model.MethodFact(name='<init>', modifiers=['private'], params=[catalog.STRING], returns=None, generic=False),
    model.MethodFact(name='toText', modifiers=['public'], params=[], returns=catalog.STRING, generic=False),
    model.MethodFact(name='parse', modifiers=['public', 'static'], params=[catalog.STRING], returns=LAYOUT,
                     generic=False),
]


def sample_scan(kind: str = 'global-string') -> model.ScanResult:
    """A scan of a small neutral app. Kinds: 'global-string' (one global String read), 'all-shapes'."""
    if kind == 'global-string':
        findings = _global_string_findings()
    elif kind == 'all-shapes':
        findings = _all_shapes_findings()
    else:
        raise ValueError('unknown sample kind {!r}'.format(kind))
    return scan_result(findings, source_classes=_sample_classes(kind))


ALL_SHAPES_ANSWERS = {
    'context-string': ('same-context-string', {}),
    'fallback-copy': ('own-values-only', {}),
    'key-scheme': ('keep', {}),
    'space-key-case': ('normalise-to-space-key', {}),
    'value-format': ('app-codec', {'encode': LAYOUT + '#toText', 'decode': LAYOUT + '#parse'}),
    'collection-shape': ('copy-as-is', {}),
}


def answer_open(plan: planmodel.Plan, answers: Optional[Dict[str, planmodel.DecisionAnswer]] = None,
                choices: Mapping[str, object] = ALL_SHAPES_ANSWERS) -> Dict[str, planmodel.DecisionAnswer]:
    """Answers for every open decision whose slug has a choice in ``choices``."""
    out = dict(answers or {})
    for decision in plan.decisions:
        if decision.state != 'open' or decision.slug not in choices:
            continue
        option, params = choices[decision.slug]  # type: ignore[misc]
        out[decision.id] = planmodel.DecisionAnswer(answer=option, source='caller', params=dict(params),
                                                    revision=plan.revision)
    return out


def sample_plan(kind: str = 'global-string') -> planmodel.Plan:
    """A plan built with every hold lifted, so the task and its covered sites exist. 'all-shapes' answers the
    decisions that have no documented default."""
    scan = sample_scan(kind)
    with holds():
        plan = classify.build_plan(scan)
        answers: Dict[str, planmodel.DecisionAnswer] = {}
        for _ in range(3):
            more = answer_open(plan, answers)
            if more == answers:
                break
            answers = more
            plan = classify.build_plan(scan, answers)
    return plan
