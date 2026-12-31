"""plan.md, the report.md draft and the orchestrator arrays for confluence-bandana-migrate.

Every developer-facing sentence the tool prints is a constant in this module, so the reference documents can quote
them verbatim. The report follows the headings of ``references/report-template.md``.

plan.md and report.md are written to the evidence directory, not to the skill, so they name the skill's references as
plain paths relative to the skill directory (``SKILL_PATHS_NOTE``), never as Markdown links that would not resolve.
"""

from __future__ import annotations

from typing import Dict, List, Mapping, Optional, Sequence, Tuple

from bandana import catalog, classify, generate, model, planmodel

CHOOSE_STORE = 'references/choose-store.md'
DECISIONS_DOC = 'references/decisions.md'
MIGRATION_DOC = 'references/migration.md'
VERIFY_DOC = 'references/verify.md'
TOOL = catalog.TOOL_NAME

SKILL_PATHS_NOTE = ('Paths that start with `references/` are relative to the directory of the {} skill.'
                    .format(TOOL))

REPORT_HEADINGS: Tuple[str, ...] = (
    '# Bandana migration report: <module>',
    '## What the app stores in Bandana',
    '## Decisions for you',
    '## Applied by documented default (review)',
    '## Changed',
    '## Kept on purpose',
    '## Still refers to Bandana',
    '## Not changed (report only)',
    '## Release instructions to publish for your customers',
    '## Verification',
)

_PLAIN = ('The features that use this class fail on Confluence 11 with `NoClassDefFoundError`; in tests, a class that '
          'calls Bandana failed from the first call into it, also through methods that do not call Bandana '
          'themselves. In tests where nothing loaded a Bandana class while the app started, the rest of the app kept '
          'working; this has not been checked for your app.')
CONSEQUENCE_SENTENCES: Dict[str, str] = {
    'mandatory-import': 'The app does not enable on Confluence 11 at all.',
    'spring-managed': 'This class still refers to Bandana. On Confluence 11 the whole app can be disabled at start.',
    'plain': _PLAIN,
    'plain-residue': _PLAIN + ' Its migrated methods may fail on Confluence 11 as well: in tests, methods of a class '
                              'that calls Bandana failed even when they did not call Bandana themselves. Move migrated '
                              'code to a class that does not refer to Bandana.',
}

_NO_DEFAULT = 'This decision has no documented default yet; answer it to continue.'
HELD_SENTENCES: Dict[str, str] = {
    'space-copy': 'The skill does not yet convert space-scoped values automatically; it lists them as a decision.',
    'named-context-copy': ('The skill does not yet convert values stored under a named or app-defined context '
                           'automatically; it lists them as a decision.'),
    'default-release-mode': _NO_DEFAULT,
    'default-key-prefix': _NO_DEFAULT,
    'default-space-destination': _NO_DEFAULT,
    'default-app-codec': _NO_DEFAULT,
}

RELEASE_NOTE_PARAGRAPH = (
    "Install the release that converts the app's data on Confluence 10.2 before you upgrade Confluence to 11. "
    "Atlassian's documentation says that data must be migrated before the upgrade, and that upgrades to 11.0 are "
    'supported from Confluence 10.2.13 or later. On Confluence 11 there is no Bandana API, and Atlassian\'s '
    'documentation says direct access to the Bandana database table is no longer possible.')
# Printed under "Not changed" whenever the release-order paragraph is printed (_converts_data).
NOT_COPIED_SENTENCE = (
    'Every stored value that no conversion task of this run copies stays only in Bandana until a 10.2-line release '
    'converts it, and once the site is on Confluence 11 the app cannot read data that existed only in Bandana. See '
    '`references/bridge-release.md#values-the-conversion-did-not-copy`.')
# Report-only code items whose class reads or writes Bandana data, or may: a Bandana use the scanner could not resolve,
# an internal Bandana API, SQL on the Bandana table, an internal write route, a template that reads Bandana. They need
# the release-order paragraph and the not-copied sentence as a data site does.
DATA_REPORT_REASONS: Tuple[str, ...] = ('context-unresolved', 'internal-api', 'sql', 'internal-write-path',
                                        'unsupported-shape')

# The statuses at which the stop rule of SKILL.md ("Stop or continue") stops the run: nothing is edited and verify is
# not run. A blocked plan stops only for these status reasons.
STOP_STATUSES: Tuple[str, ...] = ('not-applicable', 'already-compatible', 'uncertain')
STOP_BLOCKED_REASONS: Tuple[str, ...] = ('transformer-required', 'compiles-against-11', 'bytecode-above-21')
# The "Bridge verification" row of the draft at a stop-rule status.
VERIFY_NOT_RUN_AT_STOP = 'not run: the skill stops at status `{status}` ({reasons}) and edits nothing'

# Printed in report.md after the first paragraph when plan.json lists dependencies (status blocked,
# transformer-required: a stop-rule status). plan.md prints "Run first:" under "Status".
RUN_FIRST_SENTENCE = ('Run first: {dependencies}. The plugin needs that conversion before this migration, and this run '
                      'edits nothing.')
# The release mode of a plan that raises no release-mode decision (classify: no data site other than a report).
# After a held decision that has an answer (not an open decision), in the "Decisions that keep it" column of
# "Still refers to Bandana".
HELD_ANSWER_MARK = ' (recorded answer, not applied yet)'
RELEASE_MODE_NOT_RAISED = ('not set because this plan raises no `release-mode` decision: it has no data site other '
                           'than report-only items')
# Printed in plan.md after the gaps when the gap is jar-mismatch (scan.jarMissingClasses).
JAR_MISMATCH_EMPTY = 'Jar mismatch: the scanned jar holds no class.'
JAR_MISMATCH_CLASSES = ('Jar mismatch: the scanned jar lacks {count} top-level {noun} of the main Java sources, so it '
                        'was not built from these sources: {classes}.')
JAR_MISMATCH_SHOWN = 5

# KEPT_ON_PURPOSE[0] for a module with no <xstream-security> module (no xstream.module finding).
KEPT_BRIDGE_NO_XSTREAM = (
    'Bridge package `{package}`: the task and the only code that reads Bandana; the reading code runs only on '
    'Confluence 10.2. Delete the package and the two optional imports in the first release that drops 10.2, and only '
    'after the 10.2-line release has been published.')
KEPT_ON_PURPOSE: Tuple[str, ...] = (
    'Bridge package `{package}`: the task and the only code that reads Bandana; the reading code runs only on '
    'Confluence 10.2. Delete the package, the two optional imports and the `<xstream-security>` module in the first '
    'release that drops 10.2, and only after the 10.2-line release has been published.',
    '`Import-Package`: both Bandana packages are optional. An import audit on Confluence 11 may list them as optional '
    'imports with no exporter. That is expected: no class outside the bridge package refers to Bandana, except the '
    'classes listed under "Still refers to Bandana".',
)

# Printed in plan.md and under "Not changed" for each refusal that keeps the conversion task from being generated
# (generate.task_refusals: the module's plugin-settings factory beans, or a copy the task could not compile): no site
# is covered then.
TASK_NOT_GENERATED = ('The conversion task cannot be generated for this module ({code}): {detail}. No site is '
                      'copied by a task in this plan; see {ref}.')
# Added to a "Changed" line of a space or named site whose reads fall back to the global value (copy.fallbackGlobal).
FALLBACK_COPIED = ('The task also copies the global value of each key its reads fall back to into global plugin '
                   'settings.')
# Added to a "Changed" line of a covered site whose reads can find values the task does not copy
# (generate.not_copied names the site in the outcome line too). {sites}: the global sites whose keys overlap.
FALLBACK_NOT_COPIED = ('The task does not copy the global values its reads fall back to under the keys of {sites}, '
                       'which the task does not copy either: for a space or context with no value of its own under '
                       "those keys, the migrated read finds no value. The task's outcome line names this site.")
FALLBACK_UNCOPIED = ("The task does not copy the global values its reads fall back to; the task's outcome line names "
                     'this site.')
APP_PARENT_NOT_COPIED = ("Values its reads find in the parent context are not copied; the task's outcome line names "
                         'this site.')
# Printed in plan.md and under "Changed" when the outcome line's fixed part is long (generate.marker_may_be_cut).
# After the task line of "Changed": a site the task covers is copied only for values the task can store (the template's
# pre-validate skips, among others, a stored form over STORED_FORM_LIMIT); the size is known only when a value is read.
TASK_SKIPS = ('The task copies a value only if it can store it: it skips, for example, a value whose stored form is '
              'over 90,000 characters, and names it in its outcome line. A skipped value stays only in Bandana; see '
              '`references/bridge-release.md#values-the-conversion-did-not-copy`.')
MARKER_CUT = ('The outcome line of this task can be longer than the 2,000 characters the outcome marker holds: the '
              'marker keeps only the first 2,000 characters, and the WARN line in the log is the full record.')

VERIFICATION_ROWS: Tuple[str, ...] = (
    'Build against Confluence 10.2',
    'Bridge verification of the built jar',
    '10.2 test instance with pre-migration data: outcome line',
    'Control: same release straight on 11',
    '11 test instance: app enabled, no Bandana class errors, values read',
)
NOT_RUN_BY_SKILL = 'not run by the skill'
RUNTIME_OWNER = 'caller or developer'

WHAT_HAPPENS_CHANGED = 'changed'
WHAT_HAPPENS_DECISION = 'needs your decision'
WHAT_HAPPENS_REPORT = 'not changed (report only)'

WHY_SENTENCES: Dict[str, str] = {
    'release-mode': 'Whether one release serves Confluence 10.2 and 11 or a separate 10.2-line release is published is '
                    "a release choice for the app's owner.",
    'compile-baseline': 'The module compiles against Confluence below 10.2, and changing the compile dependency '
                        'changes '
                        'which Confluence versions the release supports.',
    'space-destination': "Where per-space values belong is a storage choice for the app's owner.",
    'space-key-case': 'The context string comes from app code, so the source does not show whether it is always the '
                      'space key as Confluence stores it.',
    'collection-shape': 'The collection type or its element order is not one the skill copies as it is.',
    'value-format': "The value's type is outside the types the skill copies into plugin settings, so it needs a "
                    "String form that the app's owner chooses.",
    'context-string': "The value is stored under the app's own context, and the namespace that holds it in plugin "
                      "settings is the app owner's choice.",
    'fallback-copy': 'The source does not show whether the app relies on values that a read through this context '
                     'can find outside the context itself.',
    'existing-new-store': 'App code already uses this plugin-settings key, so a copy could change values the app has '
                          'already written there.',
    'empty-value': ('App code writes null or an empty String here, or writes under a context whose reads fall back '
                    'to the global value, where an empty value overrides the global one; the source does not show '
                    'what such a value means to the app.'),
    'key-prefix': "Keeping the Bandana key or adding a prefix is a key-naming choice for the app's owner.",
    'key-scheme': 'The key is built at run time or is longer than 100 characters, so the stored keys cannot be read '
                  'from the source.',
    'keys-enumeration': 'The app lists the keys of this context, and how it lists them afterwards depends on how it '
                        'names its keys.',
    'large-or-growing': 'The value is a collection of non-String elements that can grow with the app\'s data.',
    'per-user-store': "The context or key is derived from a user, and the per-user store is the app owner's choice.",
    'secret': "A name near this value looks like a secret, and only the app's owner knows how it may be stored.",
    'shape-change': 'The stored form changes, and a value in the old form may already be stored at this key.',
    'task-registration': "How the upgrade task is registered depends on the app's build setup.",
    'import-instruction': 'The build has no explicit Import-Package instruction, and adding one can change how other '
                          'packages are imported.',
    'retire': 'Removing the conversion code is safe only after customers have had the 10.2-line release, which only '
              "the app's owner can confirm.",
    'zdu': "The app has an upgrade finalization task, and only the app's owner knows whether it documents "
           'zero-downtime upgrades.',
}

NO_CONSEQUENCE = 'No code is changed for this decision until it is answered.'

RECORDED_ANSWERS_LINE = 'Recorded answers (no code change in this version):'
# Module decisions whose answer shapes the generated task or the Import-Package edit.
_TASK_SHAPING_SLUGS = ('release-mode', 'task-registration', 'import-instruction')

REPORT_REASON_TEXT: Dict[str, str] = {
    'confluence-owned-key': 'a key Confluence owns; the data belongs to the API that owns it',
    'internal-api': 'internal Bandana API',
    'sql': 'SQL on the Bandana table',
    'internal-write-path': 'a write through an internal Bandana route',
    'direct-xstream': 'direct XStream use, which is a separate migration',
    'per-user': 'per-user data',
    'secret': 'a value that looks like a secret',
    'structured-data': 'structured data that can grow with the app',
    'context-unresolved': 'the Bandana context cannot be resolved from the source',
    'answered-report-only': 'answered as report only',
    'space-properties-report-only': 'space properties chosen; the skill does not generate that copy',
    'unsupported-shape': 'a shape the skill does not convert',
    'zdu-finalization': 'an upgrade finalization task',
}

STATUS_TEXT: Dict[str, str] = {
    'applicable': 'applicable',
    'already-compatible': 'already compatible',
    'not-applicable': 'not applicable',
    'uncertain': 'uncertain',
    'blocked': 'blocked',
}

NONE_LINE = 'None.'
# The reason of a skipped_candidates line for a warning the report lists under "Not changed (report only)".
WARNING_SKIP_TEXT: Dict[str, str] = {
    'test-scope-only': 'every finding is in test sources; test code is not changed',
}
WARNING_SKIP_DEFAULT = 'listed for review; not changed (see `references/choose-store.md#warnings`)'
# Printed after an exclusion whose code reads or writes Bandana data (its read.* and write.* counts are shown first).
EXCLUDED_DATA_SENTENCE = ('This excluded code reads or writes Bandana data; that data must still be converted on '
                          'Confluence 10.2 before the upgrade.')


# ---------------------------------------------------------------------------------------------------------------------
# Shared helpers
# ---------------------------------------------------------------------------------------------------------------------

def _code(value: Optional[str]) -> str:
    text = (value or '').replace('`', "'").replace('|', '\\|')
    return '`{}`'.format(text)


def _cell(value: str) -> str:
    return value.replace('|', '\\|').replace('\n', ' ')


def _findings_by_id(scan: model.ScanResult) -> Dict[str, model.Finding]:
    return {f.id: f for f in scan.findings}


def _where(site: planmodel.Site, findings: Mapping[str, model.Finding]) -> str:
    places = []
    for finding_id in site.findings:
        finding = findings.get(finding_id)
        if finding is not None:
            places.append((finding.file, finding.line))
    if not places:
        return '-'
    file_name, line = min(places)
    more = len(set(places)) - 1
    return '{}:{}'.format(file_name, line) + (' (+{} more)'.format(more) if more > 0 else '')


def _scope_text(site: planmodel.Site) -> str:
    kind = site.context_kind or site.kind
    if site.kind == 'code':
        return 'code'
    if kind in ('global', 'settings-manager'):
        return 'global'
    if kind in ('space', 'supplied-string'):
        return 'space'
    return '{} {}'.format(kind, _code(site.namespace))


def _what_happens(site: planmodel.Site, plan: planmodel.Plan) -> str:
    """``changed``; ``needs your decision`` for an open decision with nothing held, where an answer changes the
    code; ``not changed (report only)`` for everything else, held sites and every site of a plan at a stop-rule status
    (nothing is edited in that run, whatever is answered) included."""
    if site.apply_now:
        return WHAT_HAPPENS_CHANGED
    if stop_rule_status(plan):
        return WHAT_HAPPENS_REPORT
    if site.handling == 'report':
        return WHAT_HAPPENS_REPORT
    if site.covered_by_task and plan.status == 'applicable' and plan.release_mode.value is None and \
            plan.decision(plan.release_mode.id) is not None:
        return WHAT_HAPPENS_DECISION      # the task would copy it once the release mode is answered
    open_decision = any(plan.decision(d) is not None and plan.decision(d).blocking for d in site.decisions)
    if open_decision and not site.held_by:
        return WHAT_HAPPENS_DECISION
    return WHAT_HAPPENS_REPORT


def _ref(path: str) -> str:
    """A skill reference as plain text (relative to the skill directory, see ``SKILL_PATHS_NOTE``)."""
    return '`{}`'.format(path)


def _task_not_generated(plan: planmodel.Plan) -> List[str]:
    return [TASK_NOT_GENERATED.format(code=_code(refusal.code), detail=refusal.detail,
                                      ref=_ref(DECISIONS_DOC + '#helper-refusals'))
            for refusal in generate.task_refusals(plan)]


def _task_changes_code(plan: planmodel.Plan) -> bool:
    """True when the plan generates the conversion task (the 'Upgrade task' line under "Changed"). Like ``applyNow``,
    only for an applicable plan whose release mode is set: ``generate`` refuses any other plan (plan-status)."""
    return (plan.status == 'applicable' and plan.task is not None and plan.generation.available
            and plan.release_mode.value is not None and any(s.covered_by_task for s in plan.sites))


def answer_changes_code(decision: planmodel.Decision, plan: planmodel.Plan) -> bool:
    """True when the decision's answer (or applied default) changes code in this version: a site decision of a site
    that is changed, a module decision that shapes the generated task, or ``compile-baseline: raise-to-10.2`` (the
    compile version edit of the procedure). Every other answer is recorded only."""
    if decision.answer is None or decision.held_by:
        return False
    option = decision.answer.answer
    if option in catalog.slug(decision.slug).report_only_options:
        return False
    if decision.slug == 'compile-baseline':
        return option == 'raise-to-10.2'
    if decision.scope == 'site':
        site = plan.site(decision.site) if decision.site else None
        return site is not None and site.apply_now
    return decision.slug in _TASK_SHAPING_SLUGS and _task_changes_code(plan)


def _held_in_plan(plan: planmodel.Plan) -> List[str]:
    holds = set(plan.generation.held_by)
    for site in plan.all_sites():
        holds.update(site.held_by)
    for decision in plan.decisions:
        holds.update(decision.held_by)
        # a held default matters only while its decision is open: an answered decision needs no default
        if decision.default_held_by and decision.state == 'open':
            holds.add(decision.default_held_by)
    return [h for h in catalog.HOLD_NAMES if h in holds]


def _held_sentences(holds: Sequence[str]) -> List[str]:
    out: List[str] = []
    for hold in holds:
        sentence = HELD_SENTENCES.get(hold)
        if sentence and sentence not in out:
            out.append(sentence)
    return out


def _decision_open_or_held(decision: planmodel.Decision) -> bool:
    return decision.state == 'open' or bool(decision.held_by)


def _consequence(decision: planmodel.Decision) -> str:
    if decision.consequence is None:
        return NO_CONSEQUENCE
    return CONSEQUENCE_SENTENCES[decision.consequence]


def _release_text(plan: planmodel.Plan) -> str:
    mode = plan.release_mode
    build = plan.build
    basis = 'the module compiles against Confluence {} with Java release {}'.format(
        build.get('confluenceCompile') or 'an unknown version', build.get('compilerRelease') or 'unknown')
    if mode.value is not None:
        # 'caller' is both the plan's own split (plan --later-11-only) and an answer the caller's instructions give;
        # a developer's answer that is relayed is 'user' (decisions.md)
        source = {'caller': "the caller's instructions", 'default': 'the documented default'}.get(
            mode.source or '', 'your answer')
        return '{} because of {}, and {}'.format(mode.value, source, basis)
    if mode.blocked_by is not None:
        return 'open because the release is blocked ({}): {}'.format(mode.blocked_by, basis)
    if not any(d.id == mode.id for d in plan.decisions):
        return '{}; {}'.format(RELEASE_MODE_NOT_RAISED, basis)
    return 'open because the release-mode decision is not answered; {}'.format(basis)


def stop_rule_status(plan: planmodel.Plan) -> bool:
    """True when the plan's status is one at which the stop rule stops the run (nothing edited, verify not run)."""
    if plan.status in STOP_STATUSES:
        return True
    return plan.status == 'blocked' and any(r in STOP_BLOCKED_REASONS for r in plan.status_reasons)


def _jar_mismatch_text(scan: model.ScanResult) -> str:
    missing = scan.jar_missing_classes
    if not missing:
        return JAR_MISMATCH_EMPTY
    shown = []
    for entry in missing[:JAR_MISMATCH_SHOWN]:
        name, _sep, where = entry.partition(' (')
        shown.append('{} ({}'.format(_code(name), where) if where else _code(name))
    text = ', '.join(shown)
    if len(missing) > JAR_MISMATCH_SHOWN:
        text += ' and {} more'.format(len(missing) - JAR_MISMATCH_SHOWN)
    return JAR_MISMATCH_CLASSES.format(count=len(missing), noun='class' if len(missing) == 1 else 'classes',
                                       classes=text)


def _rule_link(rule: str) -> str:
    return _ref('{}#{}'.format(CHOOSE_STORE, rule))


def _slug_link(slug_name: str) -> str:
    return _ref('{}#{}'.format(DECISIONS_DOC, slug_name))


def _destination_text(site: planmodel.Site) -> str:
    destination = site.destination
    if destination is None:
        return '-'
    if destination.store == 'plugin-settings':
        return 'plugin settings {} / {}'.format(_code(destination.namespace), _code(destination.key))
    if destination.store == 'owning-api':
        return 'the API that owns this data ({})'.format(destination.owner or 'no public API')
    return destination.store


# ---------------------------------------------------------------------------------------------------------------------
# plan.md
# ---------------------------------------------------------------------------------------------------------------------

def render_plan_md(plan: planmodel.Plan, scan: model.ScanResult) -> str:
    lines: List[str] = ['# Bandana migration plan: {}'.format(plan.module), '', SKILL_PATHS_NOTE, '']
    lines += ['## Status', '']
    lines.append('- Status: {} ({})'.format(STATUS_TEXT.get(plan.status, plan.status),
                                            ', '.join(plan.status_reasons) or '-'))
    if plan.dependencies:
        lines.append('- Run first: {}'.format(', '.join(_code(d) for d in plan.dependencies)))
    lines.append('- Release mode: {}'.format(_release_text(plan)))
    lines.append('- Plan revision: {}'.format(_code(plan.revision)))
    lines.append('- Jar scanned: {}'.format('yes' if plan.jar_scanned else 'no'))
    if plan.source_only:
        lines.append('- Source-only plan: the module does not build against Confluence 10.2 until the removed '
                     'Bandana members are replaced.')
    if plan.gaps:
        lines.append('- Gaps: {}'.format(', '.join(plan.gaps)))
    if 'jar-mismatch' in plan.gaps:
        lines.append('- {}'.format(_jar_mismatch_text(scan)))
    for sentence in _task_not_generated(plan) + _held_sentences(_held_in_plan(plan)):
        lines.append('- {}'.format(sentence))
    if _task_changes_code(plan) and generate.marker_may_be_cut(plan):
        lines.append('- {}'.format(MARKER_CUT))
    lines += ['', '## Sites', '']
    all_sites = sorted(plan.all_sites(), key=lambda s: s.id)
    if all_sites:
        lines.append('| Site | Rule | Handling | What happens | Decisions |')
        lines.append('|---|---|---|---|---|')
        for site in all_sites:
            decisions = ', '.join(_code(d) for d in site.decisions) or '-'
            lines.append('| {} | {} | {} | {} | {} |'.format(
                _code(site.id), _code(site.rule), site.handling, _what_happens(site, plan), decisions))
    else:
        lines.append(NONE_LINE)
    warnings = classify.module_warnings(scan)
    site_warnings = [(w, s.id) for s in all_sites for w in s.warnings]
    if warnings or site_warnings:
        lines += ['', 'Warnings ({}):'.format(_ref(CHOOSE_STORE + '#warnings')), '']
        for name, site_id in site_warnings:
            lines.append('- {}: {}'.format(_code(name), _code(site_id)))
        for name, where in warnings:
            lines.append('- {}: {}'.format(_code(name), where))
    if plan.excluded:
        lines += ['', 'Exclusions:', '']
        for item in plan.excluded:
            lines.append('- ' + _exclusion_text(item))
    lines += ['', '## Decisions', '']
    if plan.decisions:
        lines.append('| # | ID | Slug | State | Default |')
        lines.append('|---|---|---|---|---|')
        for decision in plan.decisions:
            default = decision.default or ('held' if decision.default_held_by else '-')
            lines.append('| {} | {} | {} | {} | {} |'.format(
                decision.display, _code(decision.id), _code(decision.slug), decision.state, default))
    else:
        lines.append(NONE_LINE)
    if plan.invalid_answers:
        lines += ['', 'Answers not applied:', '']
        for item in plan.invalid_answers:
            lines.append('- {}: {}'.format(_code(item.id), item.reason))
    lines += ['', '## Read next', '']
    rules = sorted({s.rule for s in all_sites} | {r for s in all_sites for r in s.secondary})
    for rule_name in rules:
        lines.append('- {}'.format(_rule_link(rule_name)))
    for slug_name in [s for s in catalog.SLUG_ORDER if any(d.slug == s for d in plan.decisions)]:
        lines.append('- {}'.format(_slug_link(slug_name)))
    lines.append('- {}'.format(_ref(MIGRATION_DOC)))
    return '\n'.join(lines) + '\n'


def _excluded_data_codes(item: model.Exclusion) -> Dict[str, int]:
    """The read.* and write.* finding counts that an exclusion hid."""
    return {code: n for code, n in sorted((item.codes or {}).items())
            if n and (code.startswith('read.') or code.startswith('write.'))}


def _excluded_data(plan: planmodel.Plan) -> bool:
    return any(_excluded_data_codes(item) for item in plan.excluded)


def _exclusion_text(item: model.Exclusion) -> str:
    pattern = item.package if item.package else item.path
    text = 'Excluded by {}: {}'.format(item.source, _code(pattern))
    if item.skipped_source_files is not None:  # a default exclusion prints its count, also 0; a caller one has None
        text += ' ({} source file{} not read)'.format(item.skipped_source_files,
                                                      '' if item.skipped_source_files == 1 else 's')
    data = _excluded_data_codes(item)
    if data:
        text += ' ({}). {}'.format(', '.join('{} {}'.format(_code(c), n) for c, n in data.items()),
                                   EXCLUDED_DATA_SENTENCE)
    return text


# ---------------------------------------------------------------------------------------------------------------------
# report.md
# ---------------------------------------------------------------------------------------------------------------------

def _site_key_text(site: planmodel.Site) -> str:
    if site.kind == 'code':
        return '-'
    return _code(site.key)


def _decisions_section(plan: planmodel.Plan, findings: Mapping[str, model.Finding]) -> List[str]:
    lines = ['Each item is something the code cannot decide. Nothing in this list was changed.']
    shown = [d for d in plan.decisions if _decision_open_or_held(d)]
    if not shown:
        return lines + ['', NONE_LINE]
    for decision in shown:
        info = catalog.slug(decision.slug)
        lines += ['', '### D{} {}: {}'.format(decision.display, _code(decision.id), info.question)]
        why = WHY_SENTENCES.get(decision.slug, '')
        site = plan.site(decision.site) if decision.site else None
        # the holds of the decision and of its site: while one is active, an answer is recorded and changes no code
        holds = list(decision.held_by) + [h for h in (site.held_by if site is not None else [])
                                           if h not in decision.held_by]
        hold_text = _held_sentences(holds)
        if hold_text:
            why = (why + ' ' if why else '') + ' '.join(hold_text)
        if site is not None:
            why = '{} Site: {} at {}.'.format(why, _code(site.id), _where(site, findings)).strip()
        lines.append('- Why the code cannot decide: {}'.format(why))
        options = ', '.join(_code(option) for option in decision.options)
        lines.append('- Options: {} (see {})'.format(options, _slug_link(decision.slug)))
        if decision.default is not None:
            default = '{} (documented default; it applies unless you answer otherwise)'.format(decision.default)
        elif decision.default_held_by is not None and decision.state == 'open':
            default = 'none yet. {}'.format(HELD_SENTENCES.get(decision.default_held_by, _NO_DEFAULT))
        elif decision.default_held_by is not None:
            # an answered decision shown because it is held needs no default: its recorded answer follows
            default = 'none yet.'
        else:
            default = 'none.'
        if decision.answer is not None and holds:
            default += ' Recorded answer, not applied yet: {}.'.format(decision.answer.answer)
        lines.append('- Default if you agree: {}'.format(default))
        lines.append('- While unanswered: {}'.format(_consequence(decision)))
        lines.append('- How to answer: reply "D{}: <option>" for this report revision, or record the answer under '
                     'the ID above.'.format(decision.display))
    return lines


def _defaults_section(plan: planmodel.Plan) -> List[str]:
    lines = []
    for decision in plan.decisions:
        if decision.state != 'defaulted' or decision.answer is None:
            continue
        if answer_changes_code(decision, plan):
            effect = 'applied'
        elif decision.held_by:
            effect = 'recorded, not applied yet'
        else:
            effect = 'recorded; no code change in this version'
        lines.append('- {}: {} (documented default, {}). Answer the decision to choose another option.'.format(
            _code(decision.id), decision.answer.answer, effect))
    return lines or [NONE_LINE]


def _fallback_sentence(site: planmodel.Site, plan: planmodel.Plan) -> Optional[str]:
    """The "Changed" sentence for a covered site whose reads can find values the task does not copy, or None."""
    if not site.covered_by_task:
        return None
    reason = generate.fallback_reason(site, plan)
    if reason is None:
        return None
    if reason == generate.APP_PARENT_REASON:
        return APP_PARENT_NOT_COPIED
    missing = generate.fallback_not_copied(site, plan)
    if missing:
        return FALLBACK_NOT_COPIED.format(sites=', '.join(_code(s) for s in missing))
    return FALLBACK_UNCOPIED


def _changed_section(plan: planmodel.Plan, findings: Mapping[str, model.Finding]) -> List[str]:
    lines = []
    for site in sorted(plan.all_sites(), key=lambda s: s.id):
        if not site.apply_now:
            continue
        if site.kind == 'code':
            lines.append('- {} ({}): the Bandana type use is replaced by an app-owned equivalent ({}).'.format(
                _code(site.id), _where(site, findings), _rule_link(site.rule)))
        else:
            line = '- {} ({}): moved to {} and copied by the generated task ({}).'.format(
                _code(site.id), _where(site, findings), _destination_text(site), _rule_link(site.rule))
            if site.copy is not None and site.copy.fallback_global:
                line += ' ' + FALLBACK_COPIED
            sentence = _fallback_sentence(site, plan)
            if sentence:
                line += ' ' + sentence
            lines.append(line)
    if _task_changes_code(plan):
        lines.append('- Upgrade task {} (build number {}) and reader {} in package {}.'.format(
            _code(plan.task.class_name), plan.task.build_number, _code(plan.task.reader_class),
            _code(plan.task.package)))
        lines.append('- ' + TASK_SKIPS)
        if generate.marker_may_be_cut(plan):
            lines.append('- ' + MARKER_CUT)
    recorded = []
    for decision in plan.decisions:
        if decision.state != 'answered' or decision.answer is None or decision.held_by:
            continue
        if decision.answer.answer in catalog.slug(decision.slug).report_only_options:
            continue
        line = '- {}: answered {} ({}).'.format(_code(decision.id), decision.answer.answer, decision.answer.source)
        (lines if answer_changes_code(decision, plan) else recorded).append(line)
    lines = lines or [NONE_LINE]
    if recorded:
        lines += ['', RECORDED_ANSWERS_LINE, ''] + recorded
    return lines


def _kept_section(plan: planmodel.Plan, scan: model.ScanResult) -> List[str]:
    # only when this run generates the bridge package (an applicable plan with a covered site), as the task line
    if not _task_changes_code(plan):
        return [NONE_LINE]
    has_xstream_module = any(f.code == 'xstream.module' for f in scan.findings)
    bridge = KEPT_ON_PURPOSE[0] if has_xstream_module else KEPT_BRIDGE_NO_XSTREAM
    lines = ['- ' + bridge.format(package=plan.task.package), '- ' + KEPT_ON_PURPOSE[1]]
    return lines


def _why_still_refers(entry: planmodel.ClassEntry, plan: planmodel.Plan) -> str:
    reasons = []
    unchanged = [s for s in entry.sites if plan.site(s) is not None and not plan.site(s).apply_now]
    if unchanged:
        reasons.append('serves sites that are not changed')
    if entry.keeps_acquisition:
        reasons.append('keeps its Bandana lookup until every site it serves is migrated')
    if not reasons:
        reasons.append('uses a Bandana type the plan does not replace')
    return '; '.join(reasons)


def _keeping_decisions(entry: planmodel.ClassEntry, plan: planmodel.Plan) -> List[str]:
    """The open or held decisions of the sites a class serves, in site order."""
    decisions: List[str] = []
    for site_id in entry.sites:
        site = plan.site(site_id)
        if site is None:
            continue
        for decision_id in site.decisions:
            decision = plan.decision(decision_id)
            if decision is not None and _decision_open_or_held(decision) and decision_id not in decisions:
                decisions.append(decision_id)
    return decisions


def _still_refers_section(plan: planmodel.Plan) -> List[str]:
    rows = [e for e in plan.classes if e.still_refers]
    if not rows:
        return [NONE_LINE]
    lines = ['| Class | Why it still refers to Bandana | Decisions that keep it | On Confluence 11 |',
             '|---|---|---|---|']
    for entry in rows:
        decisions = _keeping_decisions(entry, plan)
        # a held decision with a recorded answer is not open: it is marked, as under "Decisions for you"
        lines.append('| {} | {} | {} | {} |'.format(
            _code(entry.name), _cell(_why_still_refers(entry, plan)),
            ', '.join(_code(d) + ('' if plan.decision(d).answer is None else HELD_ANSWER_MARK)
                      for d in decisions) or '-',
            _cell(CONSEQUENCE_SENTENCES[entry.consequence or 'plain'])))
    return lines


def _report_only_answers(site: planmodel.Site, plan: planmodel.Plan) -> List[str]:
    """The IDs of the decisions whose report-only answer made the site report-only, by classify's rule.

    Only an applied answer counts (answered, not held, site not held), as classify's draft.applied. An applied
    compile-baseline report-only comes first for a data site: it leaves every data site unconverted. Then the site's own
    applied answers, leaving out those that classify maps to another reason (space-destination space-properties,
    per-user-store)."""
    def applied_report_only(decision: Optional[planmodel.Decision]) -> bool:
        return decision is not None and decision.answer is not None and not decision.held_by and \
            decision.answer.answer in catalog.slug(decision.slug).report_only_options and \
            decision.slug != 'per-user-store' and \
            not (decision.slug == 'space-destination' and decision.answer.answer == 'space-properties')
    baseline = [d.id for d in plan.decisions if d.slug == 'compile-baseline' and applied_report_only(d)] \
        if site.kind == 'data' else []
    own = [] if site.held_by else [d for d in site.decisions if applied_report_only(plan.decision(d))]
    return baseline + own


def _not_changed_section(plan: planmodel.Plan, scan: model.ScanResult,
                         findings: Mapping[str, model.Finding]) -> List[str]:
    lines = []
    for site in sorted(plan.reports, key=lambda s: s.id):
        reason = REPORT_REASON_TEXT.get(site.reason or '', site.reason or '')
        if site.reason == 'answered-report-only':
            answered = _report_only_answers(site, plan)
            if answered:
                reason += ' in ' + ', '.join(_code(d) for d in answered)
        lines.append('- {} ({}): {} ({}).'.format(_code(site.id), _where(site, findings), reason,
                                                   _rule_link(site.rule)))
    for task_fact in scan.build.upgrade_tasks:
        if task_fact.finalization:
            lines.append('- {} ({}:{}): {}.'.format(_code(task_fact.class_name), task_fact.file, task_fact.line,
                                                    REPORT_REASON_TEXT['zdu-finalization']))
    for item in plan.excluded:
        lines.append('- ' + _exclusion_text(item))
    for name, where in classify.module_warnings(scan):
        lines.append('- Warning {} at {} ({}).'.format(_code(name), where, _ref(CHOOSE_STORE + '#warnings')))
    lines.extend('- ' + sentence for sentence in _task_not_generated(plan))
    sentences = _held_sentences(_held_in_plan(plan))
    if _converts_data(plan):
        sentences.append(NOT_COPIED_SENTENCE)
    if sentences:
        lines += ([''] if lines else []) + sentences
    return lines or [NONE_LINE]


def _has_data(plan: planmodel.Plan) -> bool:
    return any(s.kind == 'data' for s in plan.all_sites())


def _data_reports(plan: planmodel.Plan) -> bool:
    return any(s.kind == 'code' and s.reason in DATA_REPORT_REASONS for s in plan.reports)


def _converts_data(plan: planmodel.Plan) -> bool:
    """Whether the app's stored data needs the 10.2-line release: a data site, a report-only code item whose class
    reads or writes Bandana data (DATA_REPORT_REASONS), or an exclusion that hid a Bandana read or write."""
    return _has_data(plan) or _data_reports(plan) or _excluded_data(plan)


def _verification_section(plan: planmodel.Plan, verify: Optional[planmodel.VerifyResult]) -> List[str]:
    lines = ['| Check | Result | Ran? |', '|---|---|---|']
    for index, row in enumerate(VERIFICATION_ROWS):
        result, ran = '', 'no'
        if index >= 2:
            ran = NOT_RUN_BY_SKILL
        elif verify is not None and index == 0:
            result, ran = 'jar {} was built'.format(_code(verify.jar.path)), 'yes'
        elif verify is not None and index == 1:
            result, ran = '{} ({} mode)'.format(verify.verdict, verify.mode), 'yes'
        elif index == 1 and stop_rule_status(plan):
            result = VERIFY_NOT_RUN_AT_STOP.format(status=plan.status, reasons=', '.join(plan.status_reasons) or '-')
        lines.append('| {} | {} | {} |'.format(row, _cell(result), ran))
    return lines


def render_report_md(plan: planmodel.Plan, scan: model.ScanResult,
                     verify: Optional[planmodel.VerifyResult] = None) -> str:
    findings = _findings_by_id(scan)
    lines: List[str] = [REPORT_HEADINGS[0].replace('<module>', plan.module), '', SKILL_PATHS_NOTE, '']
    lines.append('Target: Confluence 11 (the conversion runs on Confluence 10.2). Mode: {}. Assessment: {} ({}). '
                 'Plan revision: {}.'.format(_release_text(plan), STATUS_TEXT.get(plan.status, plan.status),
                                             ', '.join(plan.status_reasons) or '-', plan.revision))
    if plan.dependencies:
        lines += ['', RUN_FIRST_SENTENCE.format(dependencies=', '.join(_code(d) for d in plan.dependencies))]
    lines += ['', REPORT_HEADINGS[1], '']
    rows = [s for s in sorted(plan.all_sites(), key=lambda item: item.id)]
    lines += ['| # | Where (file:line) | Scope | Key | Value type | What happens |', '|---|---|---|---|---|---|']
    for number, site in enumerate(rows, start=1):
        lines.append('| {} | {} | {} | {} | {} | {} |'.format(
            number, _cell(_where(site, findings)), _cell(_scope_text(site)), _cell(_site_key_text(site)),
            _cell(_code(site.value_type) if site.value_type else '-'), _what_happens(site, plan)))
    lines += ['', REPORT_HEADINGS[2], ''] + _decisions_section(plan, findings)
    lines += ['', REPORT_HEADINGS[3], ''] + _defaults_section(plan)
    lines += ['', REPORT_HEADINGS[4], ''] + _changed_section(plan, findings)
    lines += ['', REPORT_HEADINGS[5], ''] + _kept_section(plan, scan)
    lines += ['', REPORT_HEADINGS[6], ''] + _still_refers_section(plan)
    lines += ['', REPORT_HEADINGS[7], ''] + _not_changed_section(plan, scan, findings)
    lines += ['', REPORT_HEADINGS[8], '']
    lines.append(RELEASE_NOTE_PARAGRAPH if _converts_data(plan) else NONE_LINE)
    lines += ['', REPORT_HEADINGS[9], ''] + _verification_section(plan, verify)
    return '\n'.join(lines) + '\n'


# ---------------------------------------------------------------------------------------------------------------------
# Orchestrator arrays
# ---------------------------------------------------------------------------------------------------------------------

def _unchanged_reason(site: planmodel.Site, plan: planmodel.Plan) -> str:
    """Why a site that is not a report item is left unchanged in this run: the plan's status, a source-only plan, its
    holds, the open or held decisions it waits for, the release mode, or a conversion task that cannot be
    generated."""
    if plan.status != 'applicable':
        return 'the plan status is {} ({}), and no site is changed at this status'.format(
            plan.status, ', '.join(plan.status_reasons) or '-')
    parts: List[str] = []
    if plan.source_only:
        parts.append('source-only plan: this version does not convert it')
    for hold in site.held_by:
        sentence = (HELD_SENTENCES.get(hold) or 'held ({})'.format(hold)).rstrip('.')
        if sentence not in parts:
            parts.append(sentence)
    waiting = [d for d in site.decisions if plan.decision(d) is not None and _decision_open_or_held(plan.decision(d))]
    if waiting:
        parts.append('waits for {}'.format(', '.join(waiting)))
    if site.covered_by_task and plan.release_mode.value is None:
        parts.append('waits for {}'.format(plan.release_mode.id))
    refusals = generate.task_refusals(plan)
    if not parts and site.kind == 'data' and refusals:
        parts.append('the conversion task cannot be generated ({})'.format(', '.join(r.code for r in refusals)))
    return '; '.join(parts) or 'no conversion task of this run copies it'


def _class_where(name: str, scan: Optional[model.ScanResult]) -> str:
    """The first source file and line of a class's findings (a jar entry only when it has no source finding)."""
    if scan is None:
        return '-'
    places = [(f.file, f.line) for f in scan.findings if classify.class_of(f) == name]
    source = [p for p in places if '!/' not in p[0]]
    if not (source or places):
        return '-'
    file_name, line = min(source or places)
    return '{}:{}'.format(file_name, line)


def _verify_not_run_reason(plan: planmodel.Plan) -> str:
    """Why bridge verification did not run: a stop-rule status, a blocked plan, a module that does not build
    against Confluence 10.2 (a source-only plan), or no verify result given for this run."""
    reasons = ', '.join(plan.status_reasons) or '-'
    if stop_rule_status(plan):
        return 'the skill stops at status {} ({}) and edits nothing'.format(plan.status, reasons)
    if plan.status == 'blocked':
        return 'the plan status is blocked ({})'.format(reasons)
    if plan.source_only:
        return 'the module does not build against Confluence 10.2'
    return 'no verify result was given for this run'


def six_arrays(plan: planmodel.Plan, verify: Optional[planmodel.VerifyResult] = None,
               helpers: Sequence[planmodel.HelperResult] = (), *,
               scan: Optional[model.ScanResult] = None, edits_requested: bool = False) -> Dict[str, List[str]]:
    """The orchestrator's arrays: migrated_apis, skipped_candidates, blockers, validation. With ``scan``, every
    skipped candidate names its first file and line. ``edits_requested`` says that the caller asked for edits, not
    only for an assessment.

    skipped_candidates holds one line per item the run leaves unchanged, with its reason: open and held decisions,
    unchanged sites, report items, finalization tasks and warnings, classes that still refer to Bandana, exclusions,
    a conversion task that cannot be generated, the bridge package kept on purpose, deferred runtime checks, and
    bridge verification when it did not run. blockers holds only what stopped the selected work or a required check
    (references/migration.md#report): a failed required verify check, an incomplete verify run, every helper refusal
    or failure, a blocked plan, and an uncertain plan when edits were asked for (the skill edits nothing at that
    status). Items left unchanged are never blockers; they leave the migration incomplete."""
    findings = _findings_by_id(scan) if scan is not None else {}

    def place(site: Optional[planmodel.Site]) -> str:
        if site is None:
            return str(plan.build.get('pom') or 'module')
        return _where(site, findings) if findings else '-'

    migrated: List[str] = []
    skipped: List[str] = []
    blockers: List[str] = []
    validation: List[str] = []
    for site in sorted(plan.all_sites(), key=lambda s: s.id):
        if not site.apply_now:
            continue
        if site.kind == 'code':
            migrated.append('Bandana type use in {} -> app-owned equivalent'.format(site.namespace or site.id))
            continue
        destination = site.destination
        same_key = destination is not None and destination.key == site.key
        same_place = destination is not None and destination.namespace == site.namespace
        where = 'same key' if same_key and same_place else 'namespace {}, key {}'.format(
            destination.namespace if destination else '-', destination.key if destination else '-')
        migrated.append('Bandana {} {} -> plugin settings, {}'.format(site.context_kind, site.key, where))
    for helper in helpers:
        if helper.helper == 'generate' and helper.result == 'written' and plan.task is not None:
            migrated.append('upgrade task {} (build number {}) with reader {}'.format(
                plan.task.class_name, plan.task.build_number, plan.task.reader_class))
    for decision in plan.decisions:
        # a default that changes no code in this version is not a migrated API (it stays in the report)
        if decision.state == 'defaulted' and answer_changes_code(decision, plan):
            migrated.append('{}: {} (documented default)'.format(decision.id, decision.answer.answer))
    for decision in plan.decisions:
        if not _decision_open_or_held(decision):
            continue
        site = plan.site(decision.site) if decision.site else None
        state = 'held' if decision.held_by else 'open'
        skipped.append('{}: {}: {}: {} decision: {}'.format(TOOL, decision.id, place(site), state,
                                                             catalog.slug(decision.slug).question))
    for site in sorted(plan.sites, key=lambda s: s.id):
        if not site.apply_now:
            skipped.append('{}: {}: {}: not changed: {}'.format(TOOL, site.id, place(site),
                                                                _unchanged_reason(site, plan)))
    for site in sorted(plan.reports, key=lambda s: s.id):
        skipped.append('{}: {}: {}: {}'.format(TOOL, site.id, place(site),
                                               REPORT_REASON_TEXT.get(site.reason or '', site.reason or 'report only')))
    if scan is not None:
        for task_fact in scan.build.upgrade_tasks:
            if task_fact.finalization:
                skipped.append('{}: {}: {}:{}: not changed: {}'.format(
                    TOOL, task_fact.class_name, task_fact.file, task_fact.line,
                    REPORT_REASON_TEXT['zdu-finalization']))
        for name, where in classify.module_warnings(scan):
            skipped.append('{}: warning {}: {}: {}'.format(TOOL, name, where,
                                                           WARNING_SKIP_TEXT.get(name, WARNING_SKIP_DEFAULT)))
    for entry in plan.classes:
        if entry.still_refers:
            skipped.append('{}: {}: {}: still refers to Bandana ({}; decisions that keep it: {}): {}'.format(
                TOOL, entry.name, _class_where(entry.name, scan), _why_still_refers(entry, plan),
                ', '.join(_keeping_decisions(entry, plan)) or '-', CONSEQUENCE_SENTENCES[entry.consequence or 'plain']))
    for item in plan.excluded:
        pattern = item.package if item.package else item.path
        data = _excluded_data_codes(item)
        skipped.append('{}: excluded: {}: excluded by {}{}'.format(
            TOOL, pattern, item.source, '; ' + EXCLUDED_DATA_SENTENCE if data else ''))
    for refusal in generate.task_refusals(plan):
        skipped.append('{}: conversion task: {}: not generated ({}): {}'.format(TOOL, place(None), refusal.code,
                                                                              refusal.detail))
    if _task_changes_code(plan):
        skipped.append('{}: kept on purpose: {}: bridge package and the two optional Bandana imports'.format(
            TOOL, plan.task.package))
    for row in VERIFICATION_ROWS[2:]:
        skipped.append('{}: runtime check: {}: deferred (owner: {})'.format(TOOL, row, RUNTIME_OWNER))
    not_run = 'bridge verification: not run ({})'.format(_verify_not_run_reason(plan))
    if verify is None:
        skipped.append('{}: {}'.format(TOOL, not_run))
    if verify is not None and not verify.complete:
        blockers.append('{}: verify incomplete: the run did not finish (verdict {}), so the required checks did not '
                        'all run'.format(TOOL, verify.verdict))
    if verify is not None:
        for check in verify.checks:
            if check.result == 'fail' and check.required:
                details = '; '.join('{} {}'.format(o.get('class') or o.get('entry') or o.get('file') or '',
                                                   o.get('detail', '')).strip() for o in check.offenders[:5])
                blockers.append('{}: verify {} failed: {}'.format(TOOL, check.id, details))
    for helper in helpers:
        for refusal in helper.refusals:
            blockers.append('{}: {} refused: {}: {}'.format(TOOL, helper.helper, refusal.code, refusal.detail))
        if helper.result == 'error' or (helper.result == 'refused' and not helper.refusals):
            blockers.append('{}: {} failed: the helper ended with result {}, and its work is not done by hand'.format(
                TOOL, helper.helper, helper.result))
    if plan.status == 'blocked':
        blockers.append('{}: plan blocked: {}'.format(TOOL, ', '.join(plan.status_reasons)))
    if plan.status == 'uncertain' and edits_requested:
        blockers.append('{}: plan uncertain, and edits were asked for: {}; the skill edits nothing at this '
                        'status'.format(TOOL, ', '.join(plan.status_reasons) or '-'))
    if verify is not None:
        validation.append('bridge verification ({} mode): {}'.format(verify.mode, verify.verdict)
                          if verify.mode == 'bridge' else 'strict verification: {}'.format(verify.verdict))
    else:
        validation.append(not_run)
    for row in VERIFICATION_ROWS[2:]:
        validation.append('{}: deferred (owner: {})'.format(row, RUNTIME_OWNER))
    return {'migrated_apis': migrated, 'skipped_candidates': skipped, 'blockers': blockers, 'validation': validation}
