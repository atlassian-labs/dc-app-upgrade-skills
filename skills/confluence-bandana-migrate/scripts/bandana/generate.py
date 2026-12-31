"""Template rendering, ``generate`` and ``fix-imports`` for confluence-bandana-migrate.

``generate`` writes the upgrade task, the quarantine reader and (for XML registration) the Spring XML entries from the
templates under ``references/templates/``. ``fix-imports`` edits only the Bandana entries of the POM's
``Import-Package`` instruction. Both take every parameter from the plan, check holds, decisions and file hashes, and
raise ``Refused`` instead of writing anything when a check fails.
"""

from __future__ import annotations

import hashlib
import re
import string
from pathlib import Path
from typing import Dict, List, Mapping, Optional, Sequence, Tuple

from bandana import build, catalog, classify, jar, matching, planmodel
from bandana import scan as scanner

BEAN_ID = 'bandanaMigrationTask'
TASK_TEMPLATE = 'BandanaMigrationTask.java.tmpl'
READER_TEMPLATE = 'LegacyBandanaReader.java.tmpl'
REGISTRATION_TEMPLATE = 'task-registration.xml.tmpl'
# The osgi namespace of the tested XML registration. In tests the same <bean> plus <osgi:service> ran with the prefix
# bound to this URI; bound to http://www.eclipse.org/gemini/blueprint/schema/service, for which Confluence's Gemini
# Blueprint has no namespace handler, the plugin's Spring context failed and the plugin was disabled.
OSGI_NAMESPACE = 'http://www.springframework.org/schema/osgi'
OSGI_SCHEMA = 'http://www.springframework.org/schema/osgi/spring-osgi.xsd'
XSI_NAMESPACE = 'http://www.w3.org/2001/XMLSchema-instance'
OPTIONAL_ENTRIES = ('com.atlassian.bandana.*;resolution:=optional,'
                    'com.atlassian.confluence.setup.bandana.*;resolution:=optional')
MAX_BUILD_NUMBER = 2 ** 31 - 1
MODULE_GENERATION_SLUGS = ('release-mode', 'compile-baseline', 'task-registration')
_MARKER = re.compile(r'^(if scanner|if xml|if qualifier|else|end)$')


class Refused(Exception):
    """A helper refused; carries the list of refusals."""

    def __init__(self, refusals: Sequence[planmodel.Refusal]) -> None:
        self.refusals = list(refusals)
        super().__init__('; '.join('{}: {}'.format(r.code, r.detail) for r in self.refusals))


def _refusal(code: str, detail: str, *, site: Optional[str] = None, decision: Optional[str] = None,
             file: Optional[str] = None) -> planmodel.Refusal:
    return planmodel.Refusal(code=code, detail=detail, site=site, decision=decision, file=file)


# ---------------------------------------------------------------------------------------------------------------------
# Small pure helpers
# ---------------------------------------------------------------------------------------------------------------------

def templates_dir() -> Path:
    return Path(__file__).resolve().parents[2] / 'references' / 'templates'


def java_string(value: str) -> str:
    """A double-quoted Java string literal; characters outside printable ASCII are written as \\uXXXX."""
    out = ['"']
    for char in value:
        code = ord(char)
        if char == '\\':
            out.append('\\\\')
        elif char == '"':
            out.append('\\"')
        elif char == '\n':
            out.append('\\n')
        elif char == '\r':
            out.append('\\r')
        elif char == '\t':
            out.append('\\t')
        elif code < 0x20 or code > 0x7e:
            if code > 0xFFFF:
                code -= 0x10000
                out.append('\\u{:04x}\\u{:04x}'.format(0xD800 + (code >> 10), 0xDC00 + (code & 0x3FF)))
            else:
                out.append('\\u{:04x}'.format(code))
        else:
            out.append(char)
    out.append('"')
    return ''.join(out)


def marker_key(plugin_key: str) -> str:
    """'<plugin key>:bandana-migration', shortened with a hash when it would exceed the key limit."""
    plain = plugin_key + catalog.MARKER_SUFFIX
    if len(plain) <= catalog.KEY_LIMIT:
        return plain
    digest = hashlib.sha256(plugin_key.encode('utf-8')).hexdigest()[:12]
    return plugin_key[:60] + '~' + digest + catalog.MARKER_SUFFIX


def choose_build_number(existing: Sequence[Optional[int]]) -> int:
    """One above every existing upgrade task's build number, and at least 1."""
    number = max([n for n in existing if n is not None] + [0]) + 1
    number = max(number, 1)
    if number > MAX_BUILD_NUMBER:
        raise Refused([_refusal('build-number-overflow',
                                'the next build number {} does not fit in an int'.format(number))])
    return number


def _sha_text(text: str) -> str:
    return 'sha256:' + hashlib.sha256(text.encode('utf-8')).hexdigest()


def _printable(value: str) -> str:
    return ''.join(ch if 0x20 <= ord(ch) <= 0x7e and ch != '\\' else '?' for ch in value)


def _source_name(fqn: str) -> str:
    return fqn.replace('$', '.')


def _method_ref(symbol: str) -> str:
    owner, _, method = symbol.partition('#')
    return '{}::{}'.format(_source_name(owner), method)


def _expected_expr(copy: planmodel.CopySpec) -> str:
    if copy.expected == 'CONVERTED':
        codec = copy.codec or {}
        return 'Expected.converted({}.class, {}, {})'.format(
            _source_name(codec.get('type', '')), _method_ref(codec.get('encode', '')),
            _method_ref(codec.get('decode', '')))
    return 'Expected.' + copy.expected


def _factory(namespace_expr: str, namespace: Optional[str]) -> str:
    if namespace == catalog.GLOBAL_NAMESPACE:
        return 'settings.createGlobalSettings()'
    return 'settings.createSettingsForKey({})'.format(namespace_expr)


def covered_sites(plan: planmodel.Plan) -> List[planmodel.Site]:
    return [s for s in sorted(plan.sites, key=lambda item: item.id) if s.covered_by_task and s.copy is not None]


def _app_context_numbers(plan: planmodel.Plan) -> Dict[str, int]:
    numbers: Dict[str, int] = {}
    for site in covered_sites(plan):
        if site.copy is not None and site.copy.read_mode == 'app-context':
            numbers[site.id] = len(numbers) + 1
    return numbers


# ---------------------------------------------------------------------------------------------------------------------
# Rendering
# ---------------------------------------------------------------------------------------------------------------------

def site_block(site: planmodel.Site, plan: planmodel.Plan, index: int) -> List[str]:
    """Java lines (indented 8 spaces) copying one covered site. ``index`` numbers the site among the covered
    app-context sites (``readAppContext<index>``) and is ignored for other sites."""
    copy = site.copy
    if copy is None:
        raise ValueError('site {} has no copy entry'.format(site.id))
    pad = ' ' * 8
    lines = [pad + '// site: ' + _printable(site.id)]
    expected = _expected_expr(copy)
    source = java_string(copy.source_key)
    if copy.key_mode == 'literal':
        target = java_string(copy.target_key)
    else:
        target = 'key' if copy.target_key == copy.source_key else '{} + key.substring({})'.format(
            java_string(copy.target_key), len(copy.source_key))
    if copy.space_loop:
        lines.append(pad + 'for (final String space : legacy.spaceKeys()) {')
        if copy.key_mode == 'literal':
            lines.append(pad + '    copyValue(settings.createSettingsForKey(space), space, {}, '
                               '() -> legacy.readOwn(space, {}), {}, out);'.format(target, source, expected))
        else:
            lines.append(pad + '    for (final String key : legacy.keys(space)) {')
            lines.append(pad + '        if ({}) {{'.format(listed_condition(
                copy.source_key, loop_exclusions(plan, catalog.SPACE_KEY_NAMESPACE, copy.source_key))))
            lines.append(pad + '            copyValue(settings.createSettingsForKey(space), space, {}, '
                               '() -> legacy.readOwn(space, key), {}, out);'.format(target, expected))
            lines.append(pad + '        }')
            lines.append(pad + '    }')
        lines.append(pad + '}')
        return lines
    namespace = java_string(copy.target_namespace)
    factory = _factory(namespace, copy.target_namespace)
    context = java_string(copy.read_context)
    listed_context = copy.read_context
    if copy.read_mode == 'exact-global':
        read_literal = 'legacy.read({}, {})'.format(java_string(catalog.GLOBAL_NAMESPACE), source)
        read_listed = 'legacy.read({}, key)'.format(java_string(catalog.GLOBAL_NAMESPACE))
        listing = 'legacy.keys({})'.format(java_string(catalog.GLOBAL_NAMESPACE))
        listed_context = catalog.GLOBAL_NAMESPACE
    elif copy.read_mode == 'own':
        read_literal = 'legacy.readOwn({}, {})'.format(context, source)
        read_listed = 'legacy.readOwn({}, key)'.format(context)
        listing = 'legacy.keys({})'.format(context)
    elif copy.read_mode == 'app-context':
        if copy.key_mode != 'literal':
            raise ValueError('listed keys on an app context are not generated')
        read_literal = 'legacy.readAppContext{}({})'.format(index, source)
        read_listed = ''
        listing = ''
    else:
        raise ValueError('unknown read mode {!r}'.format(copy.read_mode))
    if copy.key_mode == 'literal':
        lines.append(pad + 'copyValue({}, {}, {}, () -> {}, {}, out);'.format(
            factory, namespace, target, read_literal, expected))
    else:
        lines.append(pad + 'for (final String key : {}) {{'.format(listing))
        lines.append(pad + '    if ({}) {{'.format(listed_condition(
            copy.source_key, loop_exclusions(plan, listed_context, copy.source_key))))
        lines.append(pad + '        copyValue({}, {}, {}, () -> {}, {}, out);'.format(
            factory, namespace, target, read_listed, expected))
        lines.append(pad + '    }')
        lines.append(pad + '}')
    return lines


def fallback_global_key(site: planmodel.Site) -> Optional[Tuple[str, str, str]]:
    """(key mode, Bandana key or prefix, plugin-settings key or prefix) of the global value a space or named site's
    read falls back to and the task copies (``CopySpec.fallback_global``), or None."""
    copy = site.copy
    if copy is None or not copy.fallback_global:
        return None
    return copy.key_mode, copy.source_key, copy.target_key


def not_copied_data_sites(plan: planmodel.Plan) -> List[planmodel.Site]:
    """Every data site and data report of the plan whose own block the task does not render (not covered, or no
    copy): the sites ``not_copied`` names."""
    covered_ids = {s.id for s in covered_sites(plan)}
    return [s for s in sorted(plan.all_sites(), key=lambda item: item.id)
            if s.kind == 'data' and s.id not in covered_ids]


def loop_exclusions(plan: planmodel.Plan, context: Optional[str], prefix: str) -> List[classify.KeyReach]:
    """The keys a listed-prefix loop over ``context`` (``_GLOBAL``, ``<space key>`` or a context string) with
    ``prefix`` must skip: the literal key, or the longer prefix, of every data site or report of the same context
    that the task does not copy and whose keys lie inside the loop's. Its not-copied line names those values, so the
    loop does not copy them under another site's name. A site whose pattern covers the whole loop is not an
    exclusion: the loop's own site was answered for these keys (for the global-fallback copy, which has no site of
    its own, ``classify._fallback_global`` handles that case)."""
    loop = ('prefix', prefix)
    out: List[classify.KeyReach] = []
    for site in not_copied_data_sites(plan):
        if classify.own_context(site.context_kind, site.namespace) != context:
            continue
        reach = classify.key_reach(site.key)
        if reach is None or reach == loop or not classify.key_covers(loop, reach):
            continue
        if reach not in out:
            out.append(reach)
    return sorted(out)


def listed_condition(prefix: str, exclusions: Sequence[classify.KeyReach]) -> str:
    """The Java condition of a listed-prefix loop: the key has the prefix and is none of the excluded keys."""
    parts = ['key.startsWith({})'.format(java_string(prefix))]
    for kind, value in exclusions:
        parts.append('!key.{}({})'.format('equals' if kind == 'literal' else 'startsWith', java_string(value)))
    return ' && '.join(parts)


def fallback_block(site: planmodel.Site, plan: planmodel.Plan) -> List[str]:
    """Java lines copying the global value of each key the site's read falls back to, into global plugin settings
    under the site's plugin-settings key, with the site's expected type. A listed-prefix loop skips the keys of the
    global sites that the task does not copy (``loop_exclusions``)."""
    copy = site.copy
    if copy is None:
        raise ValueError('site {} has no copy entry'.format(site.id))
    pad = ' ' * 8
    expected = _expected_expr(copy)
    source = java_string(copy.source_key)
    global_name = java_string(catalog.GLOBAL_NAMESPACE)
    lines = [pad + '// global value the reads of this site fall back to: ' + _printable(site.id)]
    if copy.key_mode == 'literal':
        lines.append(pad + 'copyValue(settings.createGlobalSettings(), {}, {}, () -> legacy.read({}, {}), {}, '
                           'out);'.format(global_name, java_string(copy.target_key), global_name, source, expected))
        return lines
    target = 'key' if copy.target_key == copy.source_key else '{} + key.substring({})'.format(
        java_string(copy.target_key), len(copy.source_key))
    lines.append(pad + 'for (final String key : legacy.keys({})) {{'.format(global_name))
    lines.append(pad + '    if ({}) {{'.format(listed_condition(
        copy.source_key, loop_exclusions(plan, catalog.GLOBAL_NAMESPACE, copy.source_key))))
    lines.append(pad + '        copyValue(settings.createGlobalSettings(), {}, {}, () -> legacy.read({}, key), {}, '
                       'out);'.format(global_name, target, global_name, expected))
    lines.append(pad + '    }')
    lines.append(pad + '}')
    return lines


# Answers after which a site of the plan has no copy (classify._copy).
_NO_COPY_ANSWERS = (('existing-new-store', 'skip-copy'), ('existing-new-store', 'overwrite'),
                    ('shape-change', 'overwrite'), ('key-scheme', 'rename'), ('space-destination', 'app-namespace'))


def _not_copied_reason(site: planmodel.Site, plan: planmodel.Plan) -> str:
    if site.handling == 'report':
        reason = 'report only: ' + (site.reason or 'reported')
        if site.kind == 'code' and site.code_keys:
            reason += ' (keys: {})'.format(', '.join(site.code_keys))
        return reason
    holds = sorted(set(h for h in site.held_by if catalog.is_held(h)))
    decisions = [plan.decision(d) for d in site.decisions]
    holds += sorted(set(h for d in decisions if d is not None for h in d.held_by
                        if catalog.is_held(h)) - set(holds))
    if holds:
        return 'held: ' + ', '.join(holds)
    open_slugs = sorted(set(d.slug for d in decisions if d is not None and d.blocking))
    if open_slugs:
        return 'decision open: ' + ', '.join(open_slugs)
    for decision in decisions:
        if decision is not None and decision.answer is not None and \
                (decision.slug, decision.answer.answer) in _NO_COPY_ANSWERS:
            return 'answer {}: {}'.format(decision.slug, decision.answer.answer)
    if site.copy is None:
        return 'no copy is generated for this site'
    return 'not covered by the task'


# The reason given for a covered app-context site whose reads can find values in the parent context.
APP_PARENT_REASON = 'values its reads find outside its own context are not copied'
# The reason given for a covered space or named site whose reads fall back to global values that the task does not
# copy, followed by the IDs of the global sites (each named in a line of its own) whose keys overlap the site's.
FALLBACK_NOT_COPIED_REASON = 'global values its reads fall back to; see '
# The reason given for a covered space or named site with a fallback read and no copy of the global values at all.
FALLBACK_UNCOPIED_REASON = 'global values its reads fall back to are not copied'


def _global_sites(plan: planmodel.Plan) -> List[planmodel.Site]:
    return [s for s in sorted(plan.all_sites(), key=lambda item: item.id)
            if s.kind == 'data' and s.context_kind in classify.GLOBAL_CONTEXT_KINDS]


def fallback_not_copied(site: planmodel.Site, plan: planmodel.Plan) -> List[str]:
    """IDs of the global sites that the task does not copy and whose keys overlap the keys a covered space or named
    site's reads fall back to: the global values those reads find on Confluence 10.2 that the task leaves in Bandana
    (the fallback copy is not made, or its loop skips their keys)."""
    reach = classify.key_reach(site.key)
    covered_ids = {s.id for s in covered_sites(plan)}
    return [g.id for g in _global_sites(plan)
            if g.id not in covered_ids and classify.keys_overlap(classify.key_reach(g.key), reach)]


def fallback_reason(site: planmodel.Site, plan: planmodel.Plan) -> Optional[str]:
    """Why some values a covered site's reads find outside its own context are not copied, or None."""
    copy = site.copy
    if 'fallback-read' not in site.secondary or copy is None:
        return None
    if site.context_kind not in classify.SPACE_KINDS + ('named',):
        # an app context: its parent is the app's own getParentContext(), not provably the global context
        return APP_PARENT_REASON
    missing = fallback_not_copied(site, plan)
    if missing:
        return FALLBACK_NOT_COPIED_REASON + ', '.join(missing)
    if copy.fallback_global:
        return None
    covered = covered_sites(plan)
    if any(g.context_kind in classify.GLOBAL_CONTEXT_KINDS and
           classify.key_covers(classify.key_reach(g.key), classify.key_reach(site.key)) and
           classify.global_copy_covers(g.copy, copy) for g in covered):
        return None
    return FALLBACK_UNCOPIED_REASON


def not_copied(plan: planmodel.Plan) -> List[Tuple[str, str]]:
    """(site ID, reason) for everything the plan lists whose values the generated task does not copy: every data site
    it does not cover, every report (a code report with the keys of its Bandana calls), and a covered site whose
    reads can find values outside its own context that no copy of the task writes: an app context with a parent,
    and a space or named site whose reads fall back to global values of a global site that is not copied. The task
    reports each in its outcome line, so a value left in Bandana is never left without a word."""
    covered = covered_sites(plan)
    covered_ids = {s.id for s in covered}
    out: List[Tuple[str, str]] = []
    for site in sorted(plan.sites, key=lambda item: item.id):
        if site.kind == 'data' and site.id not in covered_ids:
            out.append((site.id, _not_copied_reason(site, plan)))
    for site in sorted(plan.reports, key=lambda item: item.id):
        out.append((site.id, _not_copied_reason(site, plan)))
    for site in covered:
        reason = fallback_reason(site, plan)
        if reason is not None:
            out.append((site.id, reason))
    return out


# MARKER_VALUE_LIMIT of the task template: the marker value holds at most the first 2,000 characters of the outcome
# line (test_generate checks the two agree). The WARN line in the log is the full record.
MARKER_VALUE_LIMIT = 2000
# From this length of the outcome line's fixed part (status, counts and the not-copied entries), plan.md and
# report.md say that the marker may hold only the start of the line: per-value entries are added at run time.
MARKER_WARN_LENGTH = 1500


def outcome_static_text(plan: planmodel.Plan) -> str:
    """The part of the task's outcome line that is known before it runs: the status and counts with one-digit
    values, and one entry per ``not_copied`` item (``Outcome.skip``: site ID, a space and the reason)."""
    entries = ['{} not copied by this task ({})'.format(site_id, reason) for site_id, reason in not_copied(plan)]
    text = 'completed; copied=0, kept=0, absent=0, unreadable=0, skipped={}, failed=0'.format(len(entries))
    return text + ('; ' + '; '.join(entries) if entries else '')


def marker_may_be_cut(plan: planmodel.Plan) -> bool:
    """True when the outcome line's fixed part alone is ``MARKER_WARN_LENGTH`` characters or longer."""
    return len(outcome_static_text(plan)) >= MARKER_WARN_LENGTH


def not_copied_block(plan: planmodel.Plan) -> List[str]:
    pad = ' ' * 8
    lines: List[str] = []
    for site_id, reason in not_copied(plan):
        lines.append(pad + '// not copied by this task: ' + _printable(site_id))
        lines.append(pad + 'out.skip({}, {});'.format(java_string(site_id),
                                                       java_string('not copied by this task ({})'.format(reason))))
    return lines


def _conditional(text: str, flags: Mapping[str, bool]) -> str:
    out: List[str] = []
    active: Optional[bool] = None
    for line in text.splitlines(keepends=True):
        stripped = line.strip()
        if stripped.startswith('//#') and _MARKER.match(stripped[3:].strip()):
            word = stripped[3:].strip()
            if word.startswith('if '):
                if active is not None:
                    raise ValueError('nested template condition')
                active = bool(flags.get(word[3:].strip()))
            elif word == 'else':
                if active is None:
                    raise ValueError('template else without if')
                active = not active
            else:
                if active is None:
                    raise ValueError('template end without if')
                active = None
            continue
        if active is None or active:
            out.append(line)
    if active is not None:
        raise ValueError('template condition not closed')
    return ''.join(out)


def _render(name: str, flags: Mapping[str, bool], mapping: Mapping[str, str]) -> str:
    text = (templates_dir() / name).read_text(encoding='utf-8')
    processed = _conditional(text, flags)
    if '//#' in processed:
        raise ValueError('template {} keeps a condition marker'.format(name))
    template = string.Template(processed)
    skeleton = template.substitute({key: '' for key in mapping})
    if '${' in skeleton:
        raise ValueError('template {} keeps a placeholder'.format(name))
    return template.substitute(mapping)


def _require_task(plan: planmodel.Plan) -> planmodel.TaskSpec:
    if plan.task is None:
        raise ValueError('the plan has no task')
    return plan.task


def settings_qualifier(task: planmodel.TaskSpec) -> Optional[str]:
    """The ``@Qualifier`` value for the Spring Scanner task's ``PluginSettingsFactory`` import: Spring Scanner's
    default bean name of an ``ExtendedPluginSettingsFactory`` import when the module has such an import, else None.
    Raises ValueError when the Spring Scanner form cannot be generated for the module's plugin-settings factory beans
    (``classify.scanner_import_problem``: an Extended import under another bean name, another bean of a factory
    type, or a qualifier whose package the release does not import)."""
    problem = classify.scanner_import_problem(task)
    if problem is not None:
        raise ValueError(problem[1])
    return catalog.EXTENDED_SETTINGS_FACTORY_BEAN if task.extended_factory_imports else None


def scanner_import_refusal(task: planmodel.TaskSpec) -> Optional[planmodel.Refusal]:
    """The refusal for the Spring Scanner form of the task when it cannot be generated for the module's
    plugin-settings factory beans (``classify.scanner_import_problem``), else None."""
    problem = classify.scanner_import_problem(task)
    if problem is None:
        return None
    kind, detail = problem
    return _refusal('qualifier-import-missing' if kind == 'qualifier-import' else 'registration-unavailable', detail)


def task_registration_refusal(task: Optional[planmodel.TaskSpec]) -> Optional[planmodel.Refusal]:
    """``scanner_import_refusal`` for a task registered through Spring Scanner; None for any other task."""
    if classify.task_registration_problem(task) is None:
        return None
    return scanner_import_refusal(task)


# Refusal code of each CopySpec.problem kind (classify.COPY_PROBLEM_KINDS).
COPY_PROBLEM_CODES = {
    'value-type': 'value-type-unknown',
    'codec-missing': 'codec-missing',
    'codec': 'codec-unusable',
    'app-context': 'unsupported-shape',
}


def copy_problem_refusals(plan: planmodel.Plan) -> List[planmodel.Refusal]:
    """One refusal per site the task would copy (``transform``, with a copy) whose copy it cannot compile
    (``CopySpec.problem``). Any such site keeps the whole task from being generated: the plan covers no site."""
    refusals: List[planmodel.Refusal] = []
    for site in sorted(plan.sites, key=lambda item: item.id):
        copy = site.copy
        if site.kind != 'data' or site.handling != 'transform' or copy is None or not copy.problem:
            continue
        kind = copy.problem.get('kind', '')
        code = COPY_PROBLEM_CODES.get(kind)
        if code is None:
            raise ValueError('unknown copy problem kind {!r}'.format(kind))
        refusals.append(_refusal(code, 'site {}: {}'.format(site.id, copy.problem.get('detail', '')), site=site.id))
    return refusals


def existing_conversion_refusals(plan: planmodel.Plan) -> List[planmodel.Refusal]:
    """One refusal per conversion package that generate already wrote into the scanned tree
    (``generation.existingConversion``): generate never writes a second task next to it."""
    return [_refusal('existing-conversion', 'the module already holds the conversion package {} that generate wrote; '
                                            'run plan and generate on the module as it was before generate'
                     .format(package)) for package in plan.generation.existing_conversion]


def task_refusals(plan: planmodel.Plan) -> List[planmodel.Refusal]:
    """The refusals that keep the conversion task from being generated for the plan's module whatever the holds:
    a conversion that generate already wrote into the tree (``existing_conversion_refusals``), the Spring Scanner
    form's plugin-settings factory beans (``task_registration_refusal``) and every copy the task could not compile
    (``copy_problem_refusals``). The plan covers no site when this is not empty."""
    existing = existing_conversion_refusals(plan)
    if existing:
        return existing
    refusals = copy_problem_refusals(plan)
    registration = task_registration_refusal(plan.task)
    return ([registration] if registration is not None else []) + refusals


def render_task(plan: planmodel.Plan, registration: str) -> str:
    task = _require_task(plan)
    scanner_variant = registration == 'spring-scanner'
    qualifier = settings_qualifier(task) if scanner_variant else None
    numbers = _app_context_numbers(plan)
    blocks: List[str] = []
    copied_globals = set()
    for site in covered_sites(plan):
        blocks.extend(site_block(site, plan, numbers.get(site.id, 0)))
        if site.copy is not None and site.copy.read_mode == 'exact-global':
            copied_globals.add((site.copy.key_mode, site.copy.source_key, site.copy.target_key))
    for site in covered_sites(plan):
        key = fallback_global_key(site)
        if key is not None and key not in copied_globals:
            copied_globals.add(key)
            blocks.extend(fallback_block(site, plan))
    blocks.extend(not_copied_block(plan))
    mapping = {
        'package': task.package,
        'buildNumber': str(task.build_number),
        'pluginKey': java_string(task.plugin_key or '')[1:-1],
        'markerKey': java_string(task.marker_key or '')[1:-1],
        'siteBlocks': '\n'.join(blocks),
        'settingsImport': '@ComponentImport' + (' @Qualifier({})'.format(java_string(qualifier)) if qualifier else ''),
    }
    flags = {'scanner': scanner_variant, 'xml': registration == 'xml', 'qualifier': qualifier is not None}
    return _render(TASK_TEMPLATE, flags, mapping)


def render_reader(plan: planmodel.Plan) -> str:
    task = _require_task(plan)
    numbers = _app_context_numbers(plan)
    methods: List[str] = []
    for site in covered_sites(plan):
        if site.id not in numbers or site.copy is None or not site.copy.app_context:
            continue
        construction = site.copy.app_context.get('construction', '')
        methods.extend([
            '',
            '    Object readAppContext{}(final String key) {{'.format(numbers[site.id]),
            '        return readGuarded({}, key);'.format(_source_construction(construction)),
            '    }',
        ])
    mapping = {'package': task.package, 'appContextMethods': '\n'.join(methods)}
    return _render(READER_TEMPLATE, {}, mapping)


def _source_construction(construction: str) -> str:
    match = re.match(r'^\s*new\s+([A-Za-z_$][\w$.]*)', construction)
    if not match:
        return construction
    return 'new ' + _source_name(match.group(1)) + construction[match.end():]


def render_registration(plan: planmodel.Plan) -> str:
    task = _require_task(plan)
    return _render(REGISTRATION_TEMPLATE, {}, {'beanId': BEAN_ID, 'taskClass': task.class_name})


# ---------------------------------------------------------------------------------------------------------------------
# Spring XML insertion
# ---------------------------------------------------------------------------------------------------------------------

_BEANS_OPEN = re.compile(r'<(?:(?P<prefix>[\w.-]+):)?beans\b(?P<attrs>[^>]*)>', re.S)
_BEANS_CLOSE = re.compile(r'</(?:[\w.-]+:)?beans\s*>')


def insert_registration(xml: str, fragment: str) -> str:
    """Insert the registration fragment before ``</beans>``, declaring the osgi namespace (``OSGI_NAMESPACE``) if
    needed. Every other byte is kept. Raises ValueError when the file has no usable ``<beans>`` element."""
    opening = _BEANS_OPEN.search(xml)
    closings = list(_BEANS_CLOSE.finditer(xml))
    if opening is None or not closings:
        raise ValueError('no <beans> element')
    attrs = opening.group('attrs')
    bound = re.search(r'\bxmlns:osgi\s*=\s*(["\'])(.*?)\1', attrs, re.S)
    if bound is not None and bound.group(2) != OSGI_NAMESPACE:
        raise ValueError('the osgi prefix is bound to another namespace')
    new_attrs = attrs
    self_closing = new_attrs.rstrip().endswith('/')
    if self_closing:
        raise ValueError('empty <beans/> element')
    if bound is None:
        new_attrs = new_attrs + ' xmlns:osgi="{}"'.format(OSGI_NAMESPACE)
        location = re.search(r'\bxsi:schemaLocation\s*=\s*(["\'])(.*?)\1', new_attrs, re.S)
        if location is not None:
            value = location.group(2)
            if OSGI_NAMESPACE not in value.split():
                quote = location.group(1)
                replacement = 'xsi:schemaLocation={q}{v} {ns} {xsd}{q}'.format(
                    q=quote, v=value.rstrip(), ns=OSGI_NAMESPACE, xsd=OSGI_SCHEMA)
                new_attrs = new_attrs[:location.start()] + replacement + new_attrs[location.end():]
        else:
            if not re.search(r'\bxmlns:xsi\s*=', new_attrs):
                new_attrs = new_attrs + ' xmlns:xsi="{}"'.format(XSI_NAMESPACE)
            new_attrs = new_attrs + ' xsi:schemaLocation="{} {}"'.format(OSGI_NAMESPACE, OSGI_SCHEMA)
    close = closings[-1]
    before = xml[:close.start()]
    if not before.endswith('\n'):
        fragment = '\n' + fragment
    if not fragment.endswith('\n'):
        fragment = fragment + '\n'
    result = before + fragment + xml[close.start():]
    start, end = opening.start('attrs'), opening.end('attrs')
    return result[:start] + new_attrs + result[end:]


# ---------------------------------------------------------------------------------------------------------------------
# generate
# ---------------------------------------------------------------------------------------------------------------------

def _file_sha(path: Path) -> str:
    return scanner.sha256_file(path)


def _hash_refusals(plan: planmodel.Plan, root: Path, paths: Sequence[str],
                   must_exist_recorded: bool) -> List[planmodel.Refusal]:
    refusals: List[planmodel.Refusal] = []
    for rel in paths:
        target = root / rel
        recorded = plan.file_hashes.get(rel)
        if not target.exists():
            continue
        if recorded is None:
            if must_exist_recorded:
                refusals.append(_refusal('file-exists', 'the plan did not record {}; rerun plan'.format(rel),
                                         file=rel))
            continue
        if _file_sha(target) != recorded:
            refusals.append(_refusal('hash-mismatch', '{} changed since plan ran; rerun plan'.format(rel), file=rel))
    return refusals


def _generate_refusals(plan: planmodel.Plan, root: Path) -> List[planmodel.Refusal]:
    refusals: List[planmodel.Refusal] = []
    task = plan.task
    covered = covered_sites(plan)
    registration = task.registration if task is not None else None
    # existing-conversion: the tree already holds the conversion generate wrote; never a second task
    refusals.extend(existing_conversion_refusals(plan))
    # held
    for site in covered:
        for hold in classify.site_holds(site):
            refusals.append(_refusal('held', 'site kind held: {}'.format(hold), site=site.id))
    # plan-status
    if plan.status != 'applicable':
        refusals.append(_refusal('plan-status', 'plan status is {}'.format(plan.status)))
    if plan.release_mode.value is None:
        refusals.append(_refusal('plan-status', 'release mode is not decided', decision=plan.release_mode.id))
    # stale-plan
    if plan.schema != catalog.PLAN_SCHEMA:
        refusals.append(_refusal('stale-plan', 'plan schema {}'.format(plan.schema)))
    for rel in sorted(plan.file_hashes):
        if not (root / rel).exists() and (task is None or rel not in classify.task_paths(task)):
            refusals.append(_refusal('stale-plan', '{} no longer exists; rerun plan'.format(rel), file=rel))
    # open-blocking-decision
    covered_ids = {s.id for s in covered}
    for decision in plan.decisions:
        relevant = decision.site in covered_ids or (decision.scope == 'module' and
                                                    decision.slug in MODULE_GENERATION_SLUGS)
        if decision.blocking and relevant:
            refusals.append(_refusal('open-blocking-decision', 'decision is open', decision=decision.id,
                                     site=decision.site))
    # registration-unavailable
    if task is not None and registration is None:
        refusals.append(_refusal('registration-unavailable', 'no task registration form is resolved'))
    if task is not None and registration == 'xml' and not task.spring_xml:
        refusals.append(_refusal('registration-unavailable', 'XML registration needs exactly one Spring XML file'))
    if task is not None and registration == 'spring-scanner':
        refusal = scanner_import_refusal(task)
        if refusal is not None:
            refusals.append(refusal)
    # value-type-unknown, codec-missing, codec-unusable, unsupported-shape: a copy the task could not compile
    refusals.extend(copy_problem_refusals(plan))
    if task is None:
        refusals.append(_refusal('no-covered-sites', 'the plan has no task'))
    elif not covered:
        refusals.append(_refusal('no-covered-sites', 'no site is covered by the task'))
    if task is not None and not task.plugin_key:
        refusals.append(_refusal('plugin-key-unknown', 'the plugin key is not known'))
    if task is not None and not 1 <= task.build_number <= MAX_BUILD_NUMBER:
        refusals.append(_refusal('build-number-overflow', 'build number {} is outside 1 to {}'.format(
            task.build_number, MAX_BUILD_NUMBER)))
    if task is not None:
        for exclusion in plan.excluded:
            if exclusion.package and scanner.package_excluded(task.package, exclusion.package):
                refusals.append(_refusal('quarantine-in-exclusion', 'package {} is inside excluded {}'.format(
                    task.package, exclusion.package)))
            if exclusion.path:
                for rel in classify.task_paths(task):
                    if matching.path_matches(rel, exclusion.path):
                        refusals.append(_refusal('quarantine-in-exclusion', '{} matches excluded path {}'.format(
                            rel, exclusion.path), file=rel))
    for site in covered:
        copy = site.copy
        if copy is not None and copy.expected == 'CONVERTED':
            codec = copy.codec or {}
            if not all(codec.get(name) for name in ('type', 'encode', 'decode')) or \
                    '#' not in codec.get('encode', '') or '#' not in codec.get('decode', ''):
                refusals.append(_refusal('codec-missing', 'the conversion has no encode and decode method',
                                         site=site.id))
    for site in covered:
        copy = site.copy
        if copy is None or copy.read_mode != 'app-context':
            continue
        context = copy.app_context or {}
        if copy.key_mode != 'literal':
            refusals.append(_refusal('unsupported-shape', 'listed keys on an app context', site=site.id))
        if not classify.construction_supported(context.get('construction'), context.get('class')):
            refusals.append(_refusal('unsupported-shape', 'the app context is not created with new and constant '
                                                          'arguments', site=site.id))
    if task is not None:
        paths = list(classify.task_paths(task))
        if registration == 'xml' and task.spring_xml:
            paths.append(task.spring_xml)
        refusals.extend(_hash_refusals(plan, root, paths, must_exist_recorded=True))
    return refusals


def generate(plan: planmodel.Plan, root: Path, *, dry_run: bool = False) -> planmodel.HelperResult:
    """Write the task, the reader and (XML registration) the Spring XML entries. Raises Refused."""
    root = Path(root)
    refusals = _generate_refusals(plan, root)
    if refusals:
        raise Refused(refusals)
    task = _require_task(plan)
    registration = task.registration or ''
    task_path, reader_path = classify.task_paths(task)
    contents: Dict[str, str] = {task_path: render_task(plan, registration), reader_path: render_reader(plan)}
    if registration == 'xml' and task.spring_xml:
        xml_path = root / task.spring_xml
        bom, xml = _read_exact(xml_path)
        try:
            contents[task.spring_xml] = bom + insert_registration(xml, render_registration(plan))
        except ValueError as exc:
            raise Refused([_refusal('registration-unavailable', str(exc), file=task.spring_xml)])
    return _write(root, 'generate', contents, dry_run)


def _write(root: Path, helper: str, contents: Mapping[str, str], dry_run: bool) -> planmodel.HelperResult:
    changes = [planmodel.FileChange(path=rel, action='modify' if (root / rel).exists() else 'create',
                                    sha256=_sha_text(text)) for rel, text in sorted(contents.items())]
    if dry_run:
        return planmodel.helper_result(helper, 'dry-run', changes, [], dict(sorted(contents.items())))
    for rel, text in sorted(contents.items()):
        target = root / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        with open(target, 'w', encoding='utf-8', newline='') as handle:
            handle.write(text)
    return planmodel.helper_result(helper, 'written', changes, [], {})


# ---------------------------------------------------------------------------------------------------------------------
# fix-imports
# ---------------------------------------------------------------------------------------------------------------------

def _root_match(pattern: str) -> bool:
    bare = pattern[1:] if pattern.startswith('!') else pattern
    return any(build.pattern_matches(bare, root) for root in catalog.BANDANA_ROOT_PACKAGES)


def _names_bandana(pattern: str) -> bool:
    return build.is_bandana_pattern(pattern)


def _decision_applied(plan: planmodel.Plan, decision_id: str, option: str) -> bool:
    decision = plan.decision(decision_id)
    return (decision is not None and decision.answer is not None and decision.answer.answer == option and
            not decision.held_by)


def _referenced_packages(jar_scan: jar.JarScan) -> List[str]:
    packages = set()
    for jar_class in jar_scan.classes:
        for ref in jar_class.bandana_refs:
            if catalog.is_bandana_name(ref):
                packages.add(ref.rsplit('.', 1)[0] if '.' in ref else ref)
    return sorted(packages)


def _manifest_consistent(jar_scan: jar.JarScan) -> Tuple[bool, str]:
    imports = {item.package: item.resolution for item in jar_scan.facts.bandana_imports}
    mandatory = sorted(p for p, r in imports.items() if r != 'optional')
    if mandatory:
        return False, 'the built manifest imports {} as mandatory'.format(', '.join(mandatory))
    missing = [p for p in _referenced_packages(jar_scan) if p not in imports]
    if missing:
        return False, 'the built manifest does not import {}'.format(', '.join(missing))
    return True, ''


def _read_exact(path: Path) -> Tuple[str, str]:
    """(byte-order mark or '', text) of a UTF-8 file, newlines kept as written."""
    text = Path(path).read_bytes().decode('utf-8')
    if text.startswith('\ufeff'):
        return '\ufeff', text[1:]
    return '', text


def _locate_text(text: str, entries: Sequence[build.ImportEntry]) -> Optional[str]:
    """The POM text whose offsets the instruction entries use (as written first, then with universal newlines)."""
    for candidate in (text, text.replace('\r\n', '\n')):
        if all(candidate[e.start:e.end] == e.raw for e in entries):
            return candidate
    return None


def edit_import_instruction(text: str, entries: Sequence[build.ImportEntry]) -> str:
    """Insert the optional Bandana entries before the first entry that matches a Bandana root package, and remove
    every other entry that names a Bandana package, with its separator. Other bytes are unchanged. Raises ValueError
    for an instruction the edit cannot handle."""
    clauses: List[Tuple[int, int, List[str]]] = []
    for entry in sorted(entries, key=lambda e: (e.start, e.end)):
        if clauses and clauses[-1][0] == entry.start and clauses[-1][1] == entry.end:
            clauses[-1][2].append(entry.pattern)
        else:
            clauses.append((entry.start, entry.end, [entry.pattern]))
    if not clauses:
        raise ValueError('the instruction has no entries')
    for _start, _end, patterns in clauses:
        named = [_names_bandana(p) for p in patterns]
        if any(named) and not all(named):
            raise ValueError('an Import-Package clause mixes Bandana and other packages')
    first_index = next((i for i, c in enumerate(clauses) if any(_root_match(p) for p in c[2])), 0)
    first = clauses[first_index]
    explicit = [i for i, c in enumerate(clauses) if all(_names_bandana(p) for p in c[2])]
    multiline = any('\n' in text[a[1]:b[0]] for a, b in zip(clauses, clauses[1:]))
    line_start = text.rfind('\n', 0, first[0]) + 1
    indent = re.match(r'[ \t]*', text[line_start:first[0]]).group(0)
    removed = set(i for i in explicit if i != first_index)
    deletions: List[Tuple[int, int]] = []
    for index in sorted(removed):
        start, end, _patterns = clauses[index]
        if index + 1 < len(clauses):
            deletions.append((start, clauses[index + 1][0]))
        else:
            keep = next((j for j in range(index - 1, -1, -1) if j not in removed), None)
            deletions.append((clauses[keep][1] if keep is not None else start, end))
    if first_index in explicit:
        edits = [(first[0], first[1], OPTIONAL_ENTRIES)]
    else:
        edits = [(first[0], first[0], OPTIONAL_ENTRIES + ',' + ('\n' + indent if multiline else ''))]
    merged: List[Tuple[int, int]] = []
    for start, end in sorted(deletions):
        if merged and start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(end, merged[-1][1]))
        else:
            merged.append((start, end))
    operations = [(start, end, '') for start, end in merged] + edits
    operations.sort(key=lambda op: (op[0], op[1]), reverse=True)
    result = text
    for start, end, replacement in operations:
        result = result[:start] + replacement + result[end:]
    return result


def add_explicit_instruction(text: str) -> str:
    """Add an Import-Package instruction (optional Bandana entries, then '*') inside the only <instructions>."""
    elements = list(re.finditer(r'<instructions\s*/>|<instructions\s*>', text))
    if len(elements) != 1:
        raise ValueError('expected exactly one <instructions> element, found {}'.format(len(elements)))
    element = elements[0]
    line_start = text.rfind('\n', 0, element.start()) + 1
    indent = re.match(r'[ \t]*', text[line_start:element.start()]).group(0)
    newline = '\r\n' if '\r\n' in text else '\n'
    instruction = '<Import-Package>{},*</Import-Package>'.format(OPTIONAL_ENTRIES)
    if element.group(0).endswith('/>'):
        replacement = '<instructions>{nl}{ind}    {ins}{nl}{ind}</instructions>'.format(
            nl=newline, ind=indent, ins=instruction)
        return text[:element.start()] + replacement + text[element.end():]
    addition = '{nl}{ind}    {ins}'.format(nl=newline, ind=indent, ins=instruction)
    return text[:element.end()] + addition + text[element.end():]


def fix_imports(plan: planmodel.Plan, root: Path, jar_scan: Optional[jar.JarScan], *,
                dry_run: bool = False) -> planmodel.HelperResult:
    """Make both Bandana root packages optional in the POM's Import-Package instruction. Raises Refused."""
    root = Path(root)
    refusals: List[planmodel.Refusal] = []
    if plan.task is None or not covered_sites(plan):
        refusals.append(_refusal('no-conversion-release', 'the plan has no task that converts data'))
    unreadable = jar_scan is None or any(
        item.reason in ('bad-zip', 'unreadable') and not ('!/' in item.file)
        for item in jar_scan.incomplete)
    if unreadable:
        refusals.append(_refusal('no-jar', 'the built jar or its manifest could not be read; build first'))
    pom_rel = str(plan.build.get('pom') or 'pom.xml')
    pom_path = root / pom_rel
    info = None
    if not pom_path.exists():
        refusals.append(_refusal('no-instruction', 'no POM at {}'.format(pom_rel), file=pom_rel))
    else:
        info = build.read_pom(pom_path, root)
    add_instruction = _decision_applied(plan, catalog.decision_id('import-instruction', None),
                                        'add-explicit-instruction')
    instruction = info.import_instruction if info is not None else None
    if info is not None and (instruction is None or info.instructions_empty) and not add_instruction:
        refusals.append(_refusal('no-instruction', 'the POM has no Import-Package instruction', file=pom_rel,
                                 decision=catalog.decision_id('import-instruction', None)))
    if instruction is not None and instruction.inherited:
        refusals.append(_refusal('inherited-instruction', 'the Import-Package instruction is in {}'.format(
            instruction.file), file=instruction.file))
    if info is not None:
        recorded = plan.file_hashes.get(pom_rel)
        if recorded is None or _file_sha(pom_path) != recorded:
            refusals.append(_refusal('hash-mismatch', '{} changed since plan ran; rerun plan'.format(pom_rel),
                                     file=pom_rel))
    pom_optional = False
    if instruction is not None and not instruction.inherited:
        entries = build.evaluation_entries(instruction, info.properties if info is not None else {})
        resolutions = [build.evaluate_import(entries, r).resolution for r in catalog.BANDANA_ROOT_PACKAGES]
        pom_optional = all(r == 'optional' for r in resolutions)
    nothing_needed = False
    if pom_optional and jar_scan is not None and not unreadable:
        consistent, why = _manifest_consistent(jar_scan)
        if consistent:
            nothing_needed = True
        else:
            refusals.append(_refusal('pom-manifest-disagree', 'the POM makes both Bandana packages optional but {}'
                                     .format(why), file=pom_rel))
    if refusals:
        raise Refused(refusals)
    if nothing_needed:
        return planmodel.helper_result('fix-imports', 'nothing-needed')
    assert info is not None
    bom, text = _read_exact(pom_path)
    if instruction is None or info.instructions_empty:
        try:
            new_text = add_explicit_instruction(text)
        except ValueError as exc:
            raise Refused([_refusal('no-instruction', str(exc), file=pom_rel)])
    else:
        located = _locate_text(text, instruction.entries)
        if located is None:
            raise Refused([_refusal('no-instruction', 'the instruction text could not be located', file=pom_rel)])
        try:
            new_text = edit_import_instruction(located, instruction.entries)
        except ValueError as exc:
            raise Refused([_refusal('no-instruction', str(exc), file=pom_rel)])
    return _write(root, 'fix-imports', {pom_rel: bom + new_text}, dry_run)


def refused_result(helper: str, error: Refused) -> planmodel.HelperResult:
    return planmodel.helper_result(helper, 'refused', [], error.refusals, {})
