"""Vocabulary of the confluence-bandana-migrate skill: finding codes, names, rules, holds, decisions and IDs.

Every name in this module is part of the skill's public output (scan.json, plan.json, verify.json, the report) or of
the reference documents that explain it. Other modules read holds through ``is_held`` at call time so that a test can
patch ``HOLDS``.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from typing import Dict, FrozenSet, List, Mapping, Optional, Sequence, Tuple

TOOL_NAME = 'confluence-bandana-migrate'
TOOL_VERSION = '0.1.0'
SCAN_SCHEMA = 'confluence-bandana-scan/1'
PLAN_SCHEMA = 'confluence-bandana-plan/1'
VERIFY_SCHEMA = 'confluence-bandana-verify/1'
HELPER_SCHEMA = 'confluence-bandana-helper/1'

PLAN_FORMAT = 'references/plan-format.md'
CHOOSE_STORE = 'references/choose-store.md'
DECISIONS_DOC = 'references/decisions.md'
VERIFY_DOC = 'references/verify.md'


# ---------------------------------------------------------------------------------------------------------------------
# Small record types
# ---------------------------------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class FindingCodeInfo:
    code: str
    emitter: str                  # 'sources', 'build', 'jar', 'scan' or a comma-separated pair
    applicability: bool           # counts toward applicability when in main scope and not excluded
    facts: Tuple[str, ...]        # keys of Finding.facts


@dataclass(frozen=True)
class RuleInfo:
    name: str
    anchor: str


@dataclass(frozen=True)
class SlugInfo:
    name: str
    scope: str                                  # 'site' | 'module'
    options: Tuple[str, ...]
    params: Mapping[str, Tuple[str, ...]]       # option -> required params
    default: Optional[str]
    default_hold: Optional[str]
    report_only_options: Tuple[str, ...]
    question: str
    anchor: str


@dataclass(frozen=True)
class WarningInfo:
    name: str
    anchor: str


@dataclass(frozen=True)
class RefusalInfo:
    code: str
    anchor: str


@dataclass(frozen=True)
class RefusalRuleInfo:
    heading: str
    anchor: str


@dataclass(frozen=True)
class CheckInfo:
    id: str
    bridge: str                   # 'required' | 'required-with-task' | 'info'
    strict: str                   # 'required' | 'n/a'


# ---------------------------------------------------------------------------------------------------------------------
# 5.1 Finding codes
# ---------------------------------------------------------------------------------------------------------------------

def _fc(code: str, emitter: str, app: bool, *facts: str) -> FindingCodeInfo:
    return FindingCodeInfo(code, emitter, app, tuple(facts))


_FINDING_CODE_LIST = (
    _fc('type.public', 'sources', True, 'type'),
    _fc('type.internal', 'sources,jar', True, 'type'),
    _fc('type.context-impl', 'sources', True, 'contextKey', 'parentNull', 'serializerFactory'),
    _fc('type.serializer', 'sources', True, 'codecCalls', 'usedDirectly'),
    _fc('type.serializer-factory', 'sources', True),
    _fc('type.record', 'sources', True, 'persisted'),
    _fc('type.keys-constants', 'sources', True, 'constant'),
    _fc('type.removed-member', 'sources', True, 'member'),
    _fc('acquire.component-import', 'sources', True, 'target', 'qualifier'),
    _fc('acquire.confluence-import', 'sources', True, 'target'),
    _fc('acquire.inject', 'sources', True, 'annotation', 'target'),
    _fc('acquire.setter', 'sources', True, 'setter'),
    _fc('acquire.constructor-param', 'sources', True),
    _fc('acquire.locator', 'sources', True),
    _fc('acquire.container', 'sources', True, 'form'),
    _fc('acquire.descriptor', 'build', True, 'interface'),
    _fc('acquire.spring-xml', 'build', True, 'form'),
    _fc('acquire.generated', 'jar', True, 'source'),
    _fc('acquire.reflective', 'sources,jar', True, 'literal'),
    _fc('read.value', 'sources', True),
    _fc('read.keys', 'sources', True, 'prefixFiltered', 'prefix'),
    _fc('write.set', 'sources', True),
    _fc('write.remove', 'sources', True),
    _fc('legacy.settings-manager', 'sources', True, 'method'),
    _fc('key.confluence-owned', 'sources', False, 'ownedKey', 'prefix'),
    _fc('xstream.module', 'build', False, 'types'),
    _fc('xstream.direct', 'sources', False, 'type'),
    _fc('sql.bandana', 'sources,jar', True),
    _fc('velocity.bandana', 'build', True),
    _fc('store.content-property', 'sources', False),
    _fc('secret.hint', 'sources', False, 'word'),
    _fc('json.library', 'sources', False, 'library'),
    _fc('namespace-method', 'sources', False),
    _fc('store.same-site', 'sources', False, 'operation'),
    _fc('bamboo.signal', 'sources', False),
    _fc('hint.early-read', 'sources', False, 'where'),
    _fc('hint.existing-task', 'sources', False, 'buildNumber', 'pluginKey', 'finalization', 'bandanaTypes',
        'serviceWrites', 'spaceLoop', 'issues'),
    _fc('hint.plugin-key', 'build,scan', False, 'taskKey', 'manifestKey'),
    _fc('hint.dash', 'sources', False, 'literal'),
    _fc('hint.long-key', 'sources', False, 'length', 'runtime'),
    _fc('hint.null-empty-write', 'sources', False, 'literal'),
    _fc('hint.ordered-collection', 'sources', False, 'type'),
    _fc('build.import-mandatory', 'build', False, 'package', 'decidedBy'),
    _fc('build.import-unlisted', 'build', False, 'package', 'decidedBy'),
    _fc('build.release-above-21', 'build', False, 'release'),
    _fc('build.compile-sdk', 'build', False, 'version'),
    _fc('build.transformer-required', 'build', False, 'reason'),
    _fc('build.spring-scanner', 'build', False, 'mavenPlugin', 'scanIndexes'),
    _fc('build.ao', 'build', False),
    _fc('build.unit-tests', 'build', False),
    _fc('build.compile-error', 'scan', False, 'message', 'symbol', 'atRemovedMember', 'finding'),
    _fc('build.compile-baseline', 'build', False, 'version'),
    _fc('build.import-instruction', 'build', False, 'present', 'instructionsEmpty', 'inherited'),
    _fc('jar.import', 'jar', True, 'package', 'resolution', 'unimported'),
    _fc('jar.dynamic-import', 'jar', True, 'entry'),
    _fc('jar.plugin-key', 'jar', False, 'present'),
    _fc('jar.class-ref', 'jar', True, 'refs'),
    _fc('jar.start-loaded', 'jar', False, 'by'),
    _fc('jar.class-version', 'jar', False, 'major'),
    _fc('jar.string-ref', 'jar', True, 'value'),
    _fc('jar.unmatched', 'scan', True, 'class'),
)

FINDING_CODES: Dict[str, FindingCodeInfo] = {info.code: info for info in _FINDING_CODE_LIST}
APPLICABILITY_CODES: FrozenSet[str] = frozenset(info.code for info in _FINDING_CODE_LIST if info.applicability)
FINDING_CODES_ANCHOR = PLAN_FORMAT + '#finding-codes'


# ---------------------------------------------------------------------------------------------------------------------
# 5.2 Names and types
# ---------------------------------------------------------------------------------------------------------------------

BANDANA_ROOT_PACKAGES: Tuple[str, ...] = ('com.atlassian.bandana', 'com.atlassian.confluence.setup.bandana')
IMPL_BANDANA_PACKAGE = 'com.atlassian.confluence.impl.bandana'
BAMBOO_PACKAGE = 'com.atlassian.bamboo.bandana'
INTERNAL_PACKAGES: Tuple[str, ...] = (
    'com.atlassian.bandana.dmz',
    'com.atlassian.bandana.impl',
    'com.atlassian.confluence.setup.bandana.persistence',
    'com.atlassian.confluence.impl.bandana',
)
INTERNAL_CLASSES: Tuple[str, ...] = (
    'com.atlassian.bandana.DefaultBandanaManager',
    'com.atlassian.bandana.dmz.BandanaManagerInternal',
)

_BANDANA = 'com.atlassian.bandana.'
_SETUP = 'com.atlassian.confluence.setup.bandana.'
BANDANA_TYPES: Dict[str, str] = {
    'BandanaManager': _BANDANA + 'BandanaManager',
    'BandanaContext': _BANDANA + 'BandanaContext',
    'BandanaPersister': _BANDANA + 'BandanaPersister',
    'DefaultBandanaManager': _BANDANA + 'DefaultBandanaManager',
    'BandanaManagerInternal': _BANDANA + 'dmz.BandanaManagerInternal',
    'ConfluenceBandanaContext': _SETUP + 'ConfluenceBandanaContext',
    'ConfluenceBandanaKeys': _SETUP + 'ConfluenceBandanaKeys',
    'ConfluenceBandanaRecord': _SETUP + 'ConfluenceBandanaRecord',
    'BandanaSerializer': _SETUP + 'BandanaSerializer',
    'BandanaSerializerFactory': _SETUP + 'BandanaSerializerFactory',
    'KeyedBandanaContext': _SETUP + 'KeyedBandanaContext',
    'NoParentBandanaContext': _SETUP + 'NoParentBandanaContext',
    'XStreamBandanaSerializer': _SETUP + 'XStreamBandanaSerializer',
    'XStreamBandanaSerializerFactory': _SETUP + 'XStreamBandanaSerializerFactory',
    'BandanaPersisterSupport': _SETUP + 'BandanaPersisterSupport',
    'ConfluenceDaoBandanaPersister': _SETUP + 'ConfluenceDaoBandanaPersister',
    'ConfluenceBandanaRecordDao': _SETUP + 'persistence.dao.ConfluenceBandanaRecordDao',
}
BANDANA_FQNS: FrozenSet[str] = frozenset(BANDANA_TYPES.values())

BANDANA_MANAGER = BANDANA_TYPES['BandanaManager']
BANDANA_CONTEXT = BANDANA_TYPES['BandanaContext']
CONFLUENCE_BANDANA_CONTEXT = BANDANA_TYPES['ConfluenceBandanaContext']
NO_PARENT_BANDANA_CONTEXT = BANDANA_TYPES['NoParentBandanaContext']
KEYED_BANDANA_CONTEXT = BANDANA_TYPES['KeyedBandanaContext']
CONFLUENCE_BANDANA_KEYS = BANDANA_TYPES['ConfluenceBandanaKeys']
CONFLUENCE_BANDANA_RECORD = BANDANA_TYPES['ConfluenceBandanaRecord']
BANDANA_SERIALIZER = BANDANA_TYPES['BandanaSerializer']
BANDANA_SERIALIZER_FACTORY = BANDANA_TYPES['BandanaSerializerFactory']

# Types whose instances answer getValue, getKeys, setValue and removeValue.
MANAGER_TYPES: FrozenSet[str] = frozenset((
    BANDANA_MANAGER, BANDANA_TYPES['DefaultBandanaManager'], BANDANA_TYPES['BandanaManagerInternal'],
))
CONTEXT_INTERFACES: Tuple[str, ...] = (BANDANA_CONTEXT, KEYED_BANDANA_CONTEXT)
CONTEXT_CLASSES: Tuple[str, ...] = (CONFLUENCE_BANDANA_CONTEXT, NO_PARENT_BANDANA_CONTEXT)
SERIALIZER_INTERFACES: Tuple[str, ...] = (BANDANA_SERIALIZER, BANDANA_SERIALIZER_FACTORY)

# Constants of the Bandana API that app code refers to by name. Values are those of the pinned 10.2 source.
BANDANA_CONSTANTS: Dict[str, str] = {
    CONFLUENCE_BANDANA_CONTEXT + '.GLOBAL_CONTEXT_KEY': '_GLOBAL',
    CONFLUENCE_BANDANA_KEYS + '.SETTINGS': 'atlassian.confluence.settings',
    CONFLUENCE_BANDANA_KEYS + '.SPACE_SETTINGS': 'atlassian.confluence.space.settings',
    CONFLUENCE_BANDANA_KEYS + '.PLUGINS_SETTINGS_PREFIX': 'plugin.settings.',
    CONFLUENCE_BANDANA_KEYS + '.SPACE_MAIL_ACCOUNTS': 'atlassian.confluence.space.mailaccounts',
    CONFLUENCE_BANDANA_KEYS + '.COLOUR_SCHEME': 'atlassian.confluence.colour.scheme',
    CONFLUENCE_BANDANA_KEYS + '.SHORTCUT_LINKS': 'atlassian.confluence.shortcut.links',
    CONFLUENCE_BANDANA_KEYS + '.THEME_SETTINGS': 'atlassian.confluence.theme.settings',
    CONFLUENCE_BANDANA_KEYS + '.USER_RESOURCES': 'atlassian.confluence.user.resources',
    CONFLUENCE_BANDANA_KEYS + '.HTTP_CONFIG': 'atlassian.confluence.util.http',
    CONFLUENCE_BANDANA_KEYS + '.MAIL_ACCOUNTS': 'atlassian.confluence.smtp.mail.accounts',
    CONFLUENCE_BANDANA_KEYS + '.CSS_RESOURCE_COUNTER': 'atlassian.confluence.css.resource.counter',
    CONFLUENCE_BANDANA_KEYS + '.CUSTOM_CSS': 'atlassian.confluence.css.resource.custom',
}

START_LOADED_ANNOTATIONS: Tuple[str, ...] = (
    'org.springframework.stereotype.Component',
    'org.springframework.stereotype.Service',
    'org.springframework.stereotype.Controller',
    'org.springframework.web.bind.annotation.RestController',
    'jakarta.inject.Named',
    'javax.inject.Named',
    'com.atlassian.plugin.spring.scanner.annotation.export.ExportAsService',
    'com.atlassian.plugin.spring.scanner.annotation.component.Scanned',
    'jakarta.ws.rs.Path',
    'javax.ws.rs.Path',
)

COMPONENT_IMPORT = 'com.atlassian.plugin.spring.scanner.annotation.imports.ComponentImport'
CONFLUENCE_IMPORT = 'com.atlassian.plugin.spring.scanner.annotation.imports.ConfluenceImport'
INJECT_ANNOTATIONS: Tuple[str, ...] = (
    'org.springframework.beans.factory.annotation.Autowired',
    'javax.inject.Inject',
    'jakarta.inject.Inject',
    'javax.inject.Named',
    'jakarta.inject.Named',
)
QUALIFIER_ANNOTATIONS: Tuple[str, ...] = ('org.springframework.beans.factory.annotation.Qualifier',)
POST_CONSTRUCT_ANNOTATIONS: Tuple[str, ...] = ('javax.annotation.PostConstruct', 'jakarta.annotation.PostConstruct')
EVENT_LISTENER_ANNOTATIONS: Tuple[str, ...] = (
    'com.atlassian.event.api.EventListener',
    'org.springframework.context.event.EventListener',
)

COMPONENT_LOCATOR = 'com.atlassian.sal.api.component.ComponentLocator'
CONTAINER_MANAGERS: Tuple[str, ...] = ('com.atlassian.spring.container.ContainerManager',
                                       'bucket.container.ContainerManager')
SETTINGS_MANAGER = 'com.atlassian.confluence.setup.settings.SettingsManager'
PLUGIN_SETTINGS = 'com.atlassian.sal.api.pluginsettings.PluginSettings'
PLUGIN_SETTINGS_FACTORIES: Tuple[str, ...] = (
    'com.atlassian.sal.api.pluginsettings.PluginSettingsFactory',
    'com.atlassian.confluence.api.service.settings.ExtendedPluginSettingsFactory',
)
EXTENDED_SETTINGS_FACTORY = PLUGIN_SETTINGS_FACTORIES[1]
# Spring Scanner's bean name for an import of ExtendedPluginSettingsFactory that names no bean (the interface's simple
# name with its first character lowercased)
EXTENDED_SETTINGS_FACTORY_BEAN = 'extendedPluginSettingsFactory'
# the same for an import of PluginSettingsFactory: the bean name of the generated task's own import
SETTINGS_FACTORY_BEAN = 'pluginSettingsFactory'
# Spring Scanner import index files that Confluence reads for every plugin: the plain file and the per-product file of
# @ConfluenceImport (the runtime reads a file and the current product's form of it). Other products' files are not
# read in Confluence; files under profile-<name>/ are read only when that profile is active.
CONFLUENCE_IMPORT_INDEX_FILES: Tuple[str, ...] = ('imports', 'imports-confluence')
# annotations that put a class's (or a package's) Spring Scanner imports into profile-<name>/ index files
PROFILE_ANNOTATIONS: Tuple[str, ...] = ('com.atlassian.plugin.spring.scanner.annotation.Profile',
                                        'org.springframework.context.annotation.Profile')
# the package of @Qualifier, which the bundle imports when the generated task carries the qualifier
QUALIFIER_PACKAGE = 'org.springframework.beans.factory.annotation'
SPACE = 'com.atlassian.confluence.spaces.Space'
UPGRADE_TASK_INTERFACES: Tuple[str, ...] = (
    'com.atlassian.sal.api.upgrade.PluginUpgradeTask',
    'com.atlassian.confluence.plugin.PluginUpgradeFinalizationTask',
    'com.atlassian.activeobjects.external.ActiveObjectsUpgradeTask',
)
FINALIZATION_TASK = 'com.atlassian.confluence.plugin.PluginUpgradeFinalizationTask'
CONTENT_PROPERTY_TYPES: Tuple[str, ...] = (
    'com.atlassian.confluence.api.service.content.ContentPropertyService',
    'com.atlassian.confluence.core.ContentPropertyManager',
)
XSTREAM_PACKAGES: Tuple[str, ...] = ('com.thoughtworks.xstream', 'com.atlassian.confluence.setup.xstream')
XSTREAM_SIMPLE_NAMES: Tuple[str, ...] = ('ConfluenceXStreamManager',)
JSON_PACKAGES: Tuple[str, ...] = ('com.fasterxml.jackson', 'tools.jackson')
JSON_SIMPLE_NAMES: Tuple[str, ...] = ('ConfluenceJsonObjectMapper',)

GLOBAL_NAMESPACE = '_GLOBAL'
PLUGIN_SETTINGS_PREFIX = 'plugin.settings.'
KEY_LIMIT = 100
STORED_FORM_LIMIT = 90000
MARKER_SUFFIX = ':bandana-migration'
MARKER_VALUE_LIMIT = 2000
BANDANA_MANAGER_BEAN = 'bandanaManager'

# Keys that Confluence itself keeps in Bandana, and the API that owns that data (None: no API).
CONFLUENCE_OWNED_KEYS: Dict[str, Optional[str]] = {
    'atlassian.confluence.settings': 'GlobalSettingsManager',
    'atlassian.confluence.space.settings': 'SpaceSettingsManager',
    'atlassian.confluence.colour.scheme': 'ColourSchemeManager',
    'atlassian.confluence.theme.settings': 'ThemeManager',
    'atlassian.confluence.shortcut.links': 'ShortcutLinksManager',
    'atlassian.confluence.smtp.mail.accounts': 'ConfluenceMailServerManager',
    'atlassian.confluence.space.mailaccounts': 'SpacePropertyService',
    'atlassian.confluence.css.resource.counter': 'CssResourceCounterManager',
    'atlassian.confluence.css.resource.custom': 'StylesheetManager',
    'atlassian.confluence.user.macros': 'UserMacroLibrary',
    'plugin.manager.state.Map': 'PluginAccessor',
    'atlassian.confluence.user.resources': None,
    'atlassian.confluence.util.http': None,
}


def _in_package(fqn: str, package: str) -> bool:
    return fqn == package or fqn.startswith(package + '.')


def is_bandana_name(fqn: str) -> bool:
    """True for a class or package name in a removed Bandana package (sub-packages included), never for Bamboo's."""
    if not fqn:
        return False
    name = fqn.replace('/', '.').rstrip('.*').rstrip('.')
    if _in_package(name, BAMBOO_PACKAGE):
        return False
    return any(_in_package(name, root) for root in BANDANA_ROOT_PACKAGES + (IMPL_BANDANA_PACKAGE,))


def is_internal_name(fqn: str) -> bool:
    """True for a name in an internal Bandana package or for one of the internal Bandana classes."""
    name = fqn.replace('/', '.').rstrip('.*').rstrip('.')
    if name in INTERNAL_CLASSES:
        return True
    return any(_in_package(name, package) for package in INTERNAL_PACKAGES)


def is_bamboo_name(fqn: str) -> bool:
    return _in_package(fqn.replace('/', '.').rstrip('.*').rstrip('.'), BAMBOO_PACKAGE)


def bandana_root_of(package: str) -> Optional[str]:
    """The root Bandana package a package belongs to, or None."""
    for root in BANDANA_ROOT_PACKAGES + (IMPL_BANDANA_PACKAGE,):
        if _in_package(package, root):
            return root
    return None


# ---------------------------------------------------------------------------------------------------------------------
# 5.3 Canonical type strings
# ---------------------------------------------------------------------------------------------------------------------

STRING = 'java.lang.String'
BOOLEAN = 'java.lang.Boolean'
INTEGER = 'java.lang.Integer'
LONG = 'java.lang.Long'
STRING_LIST = 'java.util.List<java.lang.String>'
STRING_MAP = 'java.util.Map<java.lang.String,java.lang.String>'
STRING_SET = 'java.util.Set<java.lang.String>'
PROPERTIES = 'java.util.Properties'
UNPROVABLE = 'unprovable'
UNKNOWN = 'unknown'

PLUGIN_SETTINGS_TYPES: Tuple[str, ...] = (STRING, BOOLEAN, INTEGER, LONG, STRING_LIST, STRING_MAP)
UPGRADE_COPY_TYPES: Tuple[str, ...] = (STRING, BOOLEAN, INTEGER, LONG, STRING_LIST, STRING_SET, STRING_MAP)
NORMALISED_COLLECTIONS: Dict[str, str] = {
    'java.util.ArrayList': 'java.util.List',
    'java.util.LinkedList': 'java.util.List',
    'java.util.HashMap': 'java.util.Map',
    'java.util.HashSet': 'java.util.Set',
}
ORDERED_TYPES: Tuple[str, ...] = (
    'java.util.LinkedHashMap', 'java.util.TreeMap', 'java.util.SortedMap',
    'java.util.LinkedHashSet', 'java.util.TreeSet', 'java.util.SortedSet',
)
PRIMITIVE_BOXES: Dict[str, str] = {
    'boolean': BOOLEAN, 'byte': 'java.lang.Byte', 'char': 'java.lang.Character', 'short': 'java.lang.Short',
    'int': INTEGER, 'long': LONG, 'float': 'java.lang.Float', 'double': 'java.lang.Double',
}


# ---------------------------------------------------------------------------------------------------------------------
# 5.4 Context kinds, stores, expected types, gaps
# ---------------------------------------------------------------------------------------------------------------------

CONTEXT_KINDS: Tuple[str, ...] = ('global', 'space', 'named', 'supplied-string', 'no-parent', 'app-class', 'unknown')
STORES: Tuple[str, ...] = ('plugin-settings', 'space-properties', 'active-objects', 'user-store', 'owning-api',
                           'app-owned-type', 'none')
EXPECTED: Tuple[str, ...] = ('STRING', 'BOOLEAN', 'INTEGER', 'LONG', 'STRING_LIST', 'STRING_MAP', 'CONVERTED')
GAPS: Tuple[str, ...] = ('jar-not-scanned', 'jar-mismatch', 'lexical-only:kotlin', 'lexical-only:groovy',
                         'lexical-only:scala', 'build-failed', 'nested-jar-unreadable')
INCOMPLETE_REASONS: Tuple[str, ...] = ('parse-error', 'unreadable', 'bad-class-file', 'bad-zip', 'encoding')

SPACE_KEY_NAMESPACE = '<space key>'
SUPPLIED_NAMESPACE = '<supplied>'
ALL_KEYS = '<all keys>'
RUNTIME_KEY = '<runtime>'
PLUGIN_KEY_PLACEHOLDER = '<plugin key>'
CODE_KEY = '-'


# ---------------------------------------------------------------------------------------------------------------------
# 5.5 Public rules
# ---------------------------------------------------------------------------------------------------------------------

RULE_NAMES: Tuple[str, ...] = (
    'confluence-owned-key', 'per-user', 'secret', 'global-simple', 'space-simple', 'supplied-space-key',
    'string-collection', 'unsupported-value', 'xstream-class', 'oversize-value', 'structured-data', 'custom-context',
    'key-listing', 'fallback-read', 'write', 'existing-new-store', 'settings-manager', 'internal-api-or-sql',
    'internal-write-path', 'bandana-type-no-data', 'long-key', 'acquisition', 'direct-xstream',
)
RULES: Dict[str, RuleInfo] = {name: RuleInfo(name, CHOOSE_STORE + '#' + name) for name in RULE_NAMES}


def rule(name: str) -> RuleInfo:
    return RULES[name]


# ---------------------------------------------------------------------------------------------------------------------
# 5.6 Holds
# ---------------------------------------------------------------------------------------------------------------------

HOLD_NAMES: Tuple[str, ...] = (
    'space-copy', 'named-context-copy',
    'default-release-mode', 'default-key-prefix', 'default-space-destination', 'default-app-codec',
)
HOLDS: FrozenSet[str] = frozenset(HOLD_NAMES)
HOLDS_ANCHOR = PLAN_FORMAT + '#site-kinds-the-skill-does-not-convert-yet'


def is_held(name: str) -> bool:
    """True while the named hold is active. Reads the module-level HOLDS at call time."""
    return name in HOLDS


def active_holds() -> List[str]:
    return sorted(HOLDS)


# ---------------------------------------------------------------------------------------------------------------------
# 5.7 Decision slugs
# ---------------------------------------------------------------------------------------------------------------------

def _slug(name: str, scope: str, options: Sequence[str], question: str, *,
          params: Optional[Mapping[str, Sequence[str]]] = None, default: Optional[str] = None,
          default_hold: Optional[str] = None, report_only: Sequence[str] = ()) -> SlugInfo:
    return SlugInfo(
        name=name, scope=scope, options=tuple(options),
        params={k: tuple(v) for k, v in (params or {}).items()},
        default=default, default_hold=default_hold, report_only_options=tuple(report_only),
        question=question, anchor=DECISIONS_DOC + '#' + name,
    )


_SLUG_LIST = (
    _slug('release-mode', 'module', ('bridge', 'split'),
          'How do you ship the conversion: one release for Confluence 10.2 and 11, or a separate 10.2-line release?',
          default='bridge', default_hold='default-release-mode'),
    _slug('compile-baseline', 'module', ('raise-to-10.2', 'report-only'),
          'May this release compile against Confluence 10.2.x?', report_only=('report-only',)),
    _slug('space-destination', 'site', ('space-key-namespace', 'app-namespace', 'space-properties'),
          "Where should this app's per-space values be stored?",
          params={'app-namespace': ('namespace',)}, default='space-key-namespace',
          default_hold='default-space-destination', report_only=('space-properties',)),
    _slug('space-key-case', 'site', ('normalise-to-space-key', 'report-only'),
          'Is the supplied context string always the space key exactly as Confluence stores it?',
          report_only=('report-only',)),
    _slug('collection-shape', 'site', ('copy-as-is', 'convert', 'report-only'),
          'How should this collection be stored?',
          params={'convert': ('encode', 'decode')}, report_only=('report-only',)),
    _slug('value-format', 'site', ('app-codec', 'new-string-form', 'report-only'),
          'Which String form should this value have in plugin settings?',
          params={'app-codec': ('encode', 'decode'), 'new-string-form': ('encode', 'decode')},
          default='app-codec', default_hold='default-app-codec', report_only=('report-only',)),
    _slug('context-string', 'site', ('same-context-string', 'app-namespace', 'report-only'),
          "Which plugin-settings namespace should hold this context's values?",
          params={'app-namespace': ('namespace',)}, report_only=('report-only',)),
    _slug('fallback-copy', 'site', ('own-values-only', 'report-only'),
          'Should the copy include only values stored for this context itself?', report_only=('report-only',)),
    _slug('existing-new-store', 'site', ('skip-copy', 'copy-if-missing', 'overwrite'),
          'The app already uses this plugin-settings key. What should the copy do there?'),
    _slug('empty-value', 'site', ('means-unset', 'means-empty', 'report-only'),
          'What does an empty or null value written here mean?', report_only=('report-only',)),
    _slug('key-prefix', 'site', ('keep', 'prefix'),
          'Keep the Bandana key unchanged in plugin settings?',
          params={'prefix': ('prefix',)}, default='keep', default_hold='default-key-prefix'),
    _slug('key-scheme', 'site', ('keep', 'rename', 'report-only'),
          'This key is built at run time or is longer than 100 characters. How should it be stored?',
          params={'rename': ('key',)}, report_only=('report-only',)),
    _slug('keys-enumeration', 'site', ('list-keys', 'app-index', 'report-only'),
          'How should the app list these keys after the migration?', report_only=('app-index', 'report-only')),
    _slug('large-or-growing', 'site', ('keep-plugin-settings', 'report-only'),
          'This value can grow with users, spaces or entities. Where should it be stored?',
          report_only=('report-only',)),
    _slug('per-user-store', 'site', ('user-preferences', 'sal-user-settings', 'report-only'),
          'Which per-user store should these values move to?',
          report_only=('user-preferences', 'sal-user-settings', 'report-only')),
    _slug('secret', 'site', ('plugin-settings-plain', 'report-only'),
          'This value looks like a secret. Store it in plugin settings as it is?', report_only=('report-only',)),
    _slug('shape-change', 'site', ('overwrite', 'new-key', 'dual-reader', 'report-only'),
          'The new form differs from a form that may already be stored at this key. What should the copy do?',
          params={'new-key': ('key',)}, report_only=('report-only',)),
    _slug('task-registration', 'module', ('spring-scanner', 'xml', 'add-spring-scanner', 'report-only'),
          'How should the upgrade task be registered?', default='spring-scanner', report_only=('report-only',)),
    _slug('import-instruction', 'module', ('add-explicit-instruction', 'report-only'),
          'The build has no explicit Import-Package instruction. Add one?', report_only=('report-only',)),
    _slug('retire', 'module', ('confirmed-published', 'not-yet'),
          'Has the 10.2-line release been published to customers?'),
    _slug('zdu', 'module', ('not-documented', 'report-only'),
          'Does the app document zero-downtime upgrades?', report_only=('report-only',)),
)

SLUG_ORDER: Tuple[str, ...] = tuple(info.name for info in _SLUG_LIST)
SLUGS: Dict[str, SlugInfo] = {info.name: info for info in _SLUG_LIST}
MODULE_SLUGS: Tuple[str, ...] = tuple(info.name for info in _SLUG_LIST if info.scope == 'module')
SITE_SLUGS: Tuple[str, ...] = tuple(info.name for info in _SLUG_LIST if info.scope == 'site')
# Slugs whose answer must come from the caller or the user, never from a default.
NO_DEFAULT_SOURCE_SLUGS: Tuple[str, ...] = ('retire',)
ANSWER_SOURCES: Tuple[str, ...] = ('caller', 'user', 'default')
ANSWER_PARAMS: Tuple[str, ...] = ('encode', 'decode', 'namespace', 'prefix', 'key')
INVALID_ANSWER_REASONS: Tuple[str, ...] = ('stale', 'unknown-option', 'missing-param', 'default-not-documented',
                                           'source-not-allowed')


def slug(name: str) -> SlugInfo:
    return SLUGS[name]


# ---------------------------------------------------------------------------------------------------------------------
# 5.8 to 5.14 Warnings, report reasons, statuses, refusals, checks, consequences
# ---------------------------------------------------------------------------------------------------------------------

WARNING_NAMES: Tuple[str, ...] = (
    'empty-string-write', 'null-write', 'early-read', 'dash-in-key', 'ordered-collection', 'space-loop',
    'existing-upgrade-task', 'plugin-key-mismatch', 'non-positive-build-number', 'date-style-build-number',
    'json-library', 'content-property', 'namespace-method', 'velocity-template', 'test-scope-only',
)
WARNINGS: Dict[str, WarningInfo] = {name: WarningInfo(name, CHOOSE_STORE + '#warnings') for name in WARNING_NAMES}

REPORT_REASONS: Tuple[str, ...] = (
    'confluence-owned-key', 'internal-api', 'sql', 'internal-write-path', 'direct-xstream', 'per-user', 'secret',
    'structured-data', 'context-unresolved', 'answered-report-only', 'space-properties-report-only',
    'unsupported-shape', 'zdu-finalization',
)

STATUSES: Tuple[str, ...] = ('applicable', 'already-compatible', 'not-applicable', 'uncertain', 'blocked')
STATUS_REASONS: Tuple[str, ...] = (
    'bandana-findings', 'no-findings-jar-scanned', 'bamboo-only', 'jar-not-scanned', 'scan-incomplete',
    'compile-error-outside-removed-members', 'source-only', 'lexical-only-without-jar', 'transformer-required',
    'compiles-against-11', 'bytecode-above-21', 'compile-baseline-open', 'compile-baseline-below-10.0',
    'removed-member-needs-decision', 'retire-unconfirmed', 'existing-bridge', 'jar-mismatch',
    'build-failed-unparsed',
)
STATUSES_ANCHOR = PLAN_FORMAT + '#statuses'
TRANSFORMER_DEPENDENCY = 'transformerless-plugin-conversion'

REFUSAL_CODE_NAMES: Tuple[str, ...] = (
    'held', 'open-blocking-decision', 'no-covered-sites', 'registration-unavailable', 'hash-mismatch', 'file-exists',
    'quarantine-in-exclusion', 'plugin-key-unknown', 'build-number-overflow', 'unsupported-shape', 'codec-missing',
    'plan-status', 'stale-plan', 'no-jar', 'no-conversion-release', 'no-instruction', 'inherited-instruction',
    'pom-manifest-disagree', 'qualifier-import-missing', 'value-type-unknown', 'codec-unusable', 'existing-conversion',
)
REFUSAL_CODES: Dict[str, RefusalInfo] = {
    code: RefusalInfo(code, DECISIONS_DOC + '#helper-refusals') for code in REFUSAL_CODE_NAMES
}

_REFUSAL_RULE_HEADINGS: Tuple[Tuple[str, str], ...] = (
    ('Copy before you move a read', 'copy-before-you-move-a-read'),
    ('Keep the same place', 'keep-the-same-place'),
    ('Do not reshape stored values', 'do-not-reshape-stored-values'),
    ('Only formats the app already owns', 'only-formats-the-app-already-owns'),
    ('No service writes in the task', 'no-service-writes-in-the-task'),
    ('No internal routes', 'no-internal-routes'),
    ('Leave protected code alone', 'leave-protected-code-alone'),
    ('Keep the lookup until every use is migrated', 'keep-the-lookup-until-every-use-is-migrated'),
    ('Stay buildable for 10.2', 'stay-buildable-for-102'),
)
REFUSAL_RULES: Tuple[RefusalRuleInfo, ...] = tuple(
    RefusalRuleInfo(heading, DECISIONS_DOC + '#' + anchor) for heading, anchor in _REFUSAL_RULE_HEADINGS
)

_CHECK_LIST = (
    CheckInfo('V1', 'required', 'required'),
    CheckInfo('V2', 'required', 'n/a'),
    CheckInfo('V3', 'required', 'n/a'),
    CheckInfo('V4', 'required', 'n/a'),
    CheckInfo('V5', 'required', 'n/a'),
    CheckInfo('V6', 'required-with-task', 'required'),
    CheckInfo('V7', 'required', 'n/a'),
    CheckInfo('V8', 'required', 'required'),
    CheckInfo('V9', 'required', 'required'),
    CheckInfo('V10', 'required', 'n/a'),
    CheckInfo('V11', 'required', 'required'),
    CheckInfo('V12', 'info', 'required'),
    CheckInfo('V13', 'required-with-task', 'n/a'),
    CheckInfo('V14', 'required', 'required'),
    CheckInfo('V15', 'required', 'n/a'),
)
CHECKS: Dict[str, CheckInfo] = {info.id: info for info in _CHECK_LIST}
CHECK_ORDER: Tuple[str, ...] = tuple(info.id for info in _CHECK_LIST)
CHECKS_ANCHOR = VERIFY_DOC + '#bridge-and-strict-checks'
VERDICTS: Tuple[str, ...] = ('PASS', 'PASS_WITH_RESIDUE', 'FAIL')
VERDICTS_ANCHOR = VERIFY_DOC + '#verdicts'
VERIFY_MODES: Tuple[str, ...] = ('bridge', 'strict')

CONSEQUENCE_CLASSES: Tuple[str, ...] = ('spring-managed', 'plain', 'plain-residue', 'mandatory-import')


# ---------------------------------------------------------------------------------------------------------------------
# 6 IDs
# ---------------------------------------------------------------------------------------------------------------------

SITE_KINDS: Tuple[str, ...] = ('global', 'space', 'supplied-string', 'named', 'no-parent', 'app-class',
                               'settings-manager', 'code')
MODULE_SCOPE = 'module'


def encode_namespace(namespace: str) -> str:
    """Escape a site namespace: '%' becomes '%25' and '/' becomes '%2F' (namespace only)."""
    return namespace.replace('%', '%25').replace('/', '%2F')


def decode_namespace(namespace: str) -> str:
    return namespace.replace('%2F', '/').replace('%2f', '/').replace('%25', '%')


def site_id(kind: str, namespace: str, key: str) -> str:
    """'<kind>:<namespace>/<key>' with the namespace escaped."""
    return '{}:{}/{}'.format(kind, encode_namespace(namespace), key)


def parse_site_id(value: str) -> Tuple[str, str, str]:
    """Split a site ID into (kind, namespace, key); the namespace is unescaped."""
    kind, sep, rest = value.partition(':')
    if not sep:
        raise ValueError('not a site id: {!r}'.format(value))
    namespace, sep, key = rest.partition('/')
    if not sep:
        raise ValueError('not a site id: {!r}'.format(value))
    return kind, decode_namespace(namespace), key


def runtime_key(prefix: Optional[str]) -> str:
    """Key pattern of a runtime key: '<prefix><runtime>' or '<runtime>'."""
    return (prefix or '') + RUNTIME_KEY


def settings_manager_key(plugin_key: Optional[str]) -> str:
    return PLUGIN_SETTINGS_PREFIX + (plugin_key if plugin_key else PLUGIN_KEY_PLACEHOLDER)


def decision_id(slug_name: str, site: Optional[str]) -> str:
    """'<slug>@<site id>' for a site decision, '<slug>@module' for a module decision."""
    return '{}@{}'.format(slug_name, site if site is not None else MODULE_SCOPE)


def split_decision_id(value: str) -> Tuple[str, Optional[str]]:
    """Split on the first '@'. Returns (slug, site id), the site being None for module decisions."""
    slug_name, sep, rest = value.partition('@')
    if not sep:
        raise ValueError('not a decision id: {!r}'.format(value))
    return slug_name, (None if rest == MODULE_SCOPE else rest)


def plan_revision(decision_ids: Sequence[str]) -> str:
    """First 8 hex characters of the sha256 of the decision IDs in display order, joined by newlines."""
    return hashlib.sha256('\n'.join(decision_ids).encode('utf-8')).hexdigest()[:8]


def owned_key_owner(key: str) -> Optional[str]:
    return CONFLUENCE_OWNED_KEYS.get(key)


def is_confluence_owned_key(key: str) -> bool:
    return key in CONFLUENCE_OWNED_KEYS
