"""plan.md, the report.md draft and the orchestrator arrays."""

from __future__ import annotations

import copy
import re
import unittest

import support  # noqa: F401

from bandana import catalog, classify, generate, model, planmodel, report

import plan_fixtures as pf

TEMPLATE = support.REFERENCES_DIR / 'report-template.md'


def template_block():
    text = TEMPLATE.read_text(encoding='utf-8')
    match = re.search(r'```markdown\n(.*?)\n```', text, re.S)
    if match is None:
        raise AssertionError('report-template.md has no fenced markdown block')
    return text, match.group(1)


def headings(markdown, levels=(1, 2)):
    out = []
    for line in markdown.splitlines():
        match = re.match(r'^(#+) ', line)
        if match and len(match.group(1)) in levels:
            out.append(line.strip())
    return out


class TemplateTests(unittest.TestCase):
    def test_headings_equal_the_template(self):
        _text, block = template_block()
        self.assertEqual(headings(block), list(report.REPORT_HEADINGS))

    def test_sentences_are_in_the_template(self):
        text, _block = template_block()
        flat = ' '.join(text.split())
        for name, sentence in report.CONSEQUENCE_SENTENCES.items():
            if name == 'plain-residue':
                self.assertTrue(sentence.startswith(report.CONSEQUENCE_SENTENCES['plain']))
                sentence = sentence[len(report.CONSEQUENCE_SENTENCES['plain']):].strip()
            self.assertIn(' '.join(sentence.split()), flat, name)
        for name, sentence in report.HELD_SENTENCES.items():
            self.assertIn(sentence, flat, name)
        self.assertIn(report.RELEASE_NOTE_PARAGRAPH, flat)
        self.assertIn(report.NOT_COPIED_SENTENCE, flat)
        self.assertIn(report.EXCLUDED_DATA_SENTENCE, flat)
        for reason in report.DATA_REPORT_REASONS:
            self.assertIn('`{}`'.format(reason), flat)
        self.assertIn(report.VERIFY_NOT_RUN_AT_STOP.format(status='<status>', reasons='<reasons>'), flat)
        for item in report.KEPT_ON_PURPOSE:
            self.assertIn(item.format(package='<package>'), flat)
        for row in report.VERIFICATION_ROWS:
            self.assertIn(row, text)

    def test_every_hold_and_class_has_a_sentence(self):
        self.assertEqual(sorted(report.HELD_SENTENCES), sorted(catalog.HOLD_NAMES))
        self.assertEqual(sorted(report.CONSEQUENCE_SENTENCES), sorted(catalog.CONSEQUENCE_CLASSES))
        self.assertEqual(sorted(report.WHY_SENTENCES), sorted(catalog.SLUG_ORDER))
        self.assertEqual(sorted(report.REPORT_REASON_TEXT), sorted(catalog.REPORT_REASONS))


# The consequence sentences after the Confluence 11 observations of classes that still call Bandana.
PLAIN_SENTENCE = ('The features that use this class fail on Confluence 11 with `NoClassDefFoundError`; in tests, a '
                  'class that calls Bandana failed from the first call into it, also through methods that do not call '
                  'Bandana themselves. In tests where nothing loaded a Bandana class while the app started, the rest '
                  'of the app kept working; this has not been checked for your app.')
RESIDUE_SUFFIX = ('Its migrated methods may fail on Confluence 11 as well: in tests, methods of a class that calls '
                  'Bandana failed even when they did not call Bandana themselves. Move migrated code to a class that '
                  'does not refer to Bandana.')


class ConsequenceTests(unittest.TestCase):
    def test_constants(self):
        self.assertEqual(report.CONSEQUENCE_SENTENCES['plain'], PLAIN_SENTENCE)
        self.assertEqual(report.CONSEQUENCE_SENTENCES['plain-residue'], PLAIN_SENTENCE + ' ' + RESIDUE_SUFFIX)
        self.assertEqual(report.CONSEQUENCE_SENTENCES['spring-managed'],
                         'This class still refers to Bandana. On Confluence 11 the whole app can be disabled at start.')

    @staticmethod
    def optional_build():
        return pf.build_facts(bandana_imports=[
            model.ImportResolution(package=p, resolution='optional', decided_by=p + '.*')
            for p in catalog.BANDANA_ROOT_PACKAGES])

    def unanswered_lines(self, plan, scan):
        return [line for line in report.render_report_md(plan, scan).splitlines()
                if line.startswith('- While unanswered: ')]

    def test_rendered_plain_line(self):
        scan = pf.scan_result([pf.read(pf.BOARD_SETTINGS, 10, pf.context('global', expression='GLOBAL_CONTEXT'),
                                       pf.key(pf.PACKAGE + '.title'))], build=self.optional_build())
        plan = classify.build_plan(scan)
        decision = plan.decision('key-prefix@global:_GLOBAL/' + pf.PACKAGE + '.title')
        self.assertEqual(decision.consequence, 'plain')
        self.assertIn('- While unanswered: ' + PLAIN_SENTENCE, self.unanswered_lines(plan, scan))

    def test_rendered_plain_residue_line(self):
        # one site of the class is converted in this run and another stays open
        global_ctx = pf.context('global', expression='GLOBAL_CONTEXT')
        space_ctx = pf.context('space', expression='new ConfluenceBandanaContext(space)')
        scan = pf.scan_result([pf.read(pf.BOARD_SETTINGS, 10, global_ctx, pf.key(pf.PACKAGE + '.title')),
                               pf.read(pf.BOARD_SETTINGS, 40, space_ctx, pf.key('s.k')),
                               pf.acquisition(pf.BOARD_SETTINGS, 4)], build=self.optional_build())
        with pf.holds(*pf.all_holds_except('default-key-prefix', 'default-release-mode')):
            plan = classify.build_plan(scan)
            lines = self.unanswered_lines(plan, scan)
        residue = [d for d in plan.decisions if d.consequence == 'plain-residue']
        self.assertTrue(residue)
        self.assertIn('- While unanswered: ' + PLAIN_SENTENCE + ' ' + RESIDUE_SUFFIX, lines)


class ReportTests(unittest.TestCase):
    def test_draft_report_today(self):
        scan = pf.sample_scan('all-shapes')
        plan = classify.build_plan(scan)
        text = report.render_report_md(plan, scan)
        self.assertEqual(headings(text), [h.replace('<module>', plan.module) for h in report.REPORT_HEADINGS])
        self.assertNotIn('does not yet generate the conversion task', text)
        self.assertIn(report.HELD_SENTENCES['space-copy'], text)
        self.assertIn(report.RELEASE_NOTE_PARAGRAPH, text)
        self.assertNotIn('Bridge package', text)
        changed = [line for line in text.splitlines() if line.endswith('| {} |'.format(report.WHAT_HAPPENS_CHANGED))]
        self.assertEqual(len(changed), 1, 'only the code-only site changes today')
        for decision in plan.decisions:
            if decision.state == 'open' or decision.held_by:
                self.assertIn('### D{} `{}`: {}'.format(decision.display, decision.id,
                                                       catalog.slug(decision.slug).question), text)
                self.assertIn('reply "D{}: <option>" for this report revision'.format(decision.display), text)
        for line in text.splitlines():
            if re.search(r'\bD\d+\b', line):
                self.assertTrue(line.startswith('### D') or 'reply "D' in line, line)
        self.assertIn('| Bridge verification of the built jar |  | no |', text)
        self.assertIn('| Control: same release straight on 11 |  | not run by the skill |', text)
        self.assertIn('Plan revision: {}.'.format(plan.revision), text)

    def test_excluded_code_that_reads_bandana_data_is_reported(self):
        # the only Bandana read is in a caller-protected package: no site, but the data still has to be converted
        hidden = model.Exclusion(package='com.example.teamboard.seed', path=None, source='caller',
                                 codes={'read.value': 1, 'write.set': 2, 'jar.class-ref': 1})
        typed = model.Exclusion(package='com.example.teamboard.ui', path=None, source='caller',
                                codes={'type.public': 1})
        defaults = model.Exclusion(package=None, path='**/src/test/resources/**', source='default', codes=None,
                                   skipped_source_files=2)
        scan = pf.scan_result([pf.finding('jar.class-ref', pf.BOARD_SETTINGS, 0)], jars=[pf.jar_facts()],
                              excluded=[defaults, hidden, typed])
        plan = classify.build_plan(scan)
        self.assertEqual(plan.sites, [])
        text = report.render_report_md(plan, scan)
        self.assertIn('Excluded by caller: `com.example.teamboard.seed` (`read.value` 1, `write.set` 2). ' +
                      report.EXCLUDED_DATA_SENTENCE, text)
        self.assertIn('Excluded by caller: `com.example.teamboard.ui`\n', text)
        self.assertIn('Excluded by default: `**/src/test/resources/**` (2 source files not read)', text)
        self.assertIn(report.RELEASE_NOTE_PARAGRAPH, text)
        arrays = report.six_arrays(plan, scan=scan)
        self.assertIn('confluence-bandana-migrate: excluded: com.example.teamboard.seed: excluded by caller; ' +
                      report.EXCLUDED_DATA_SENTENCE, arrays['skipped_candidates'])
        self.assertIn(report.NOT_COPIED_SENTENCE, text)
        # without the hidden read, and with no class that may read Bandana data, the release paragraph is not printed
        plain = pf.scan_result([pf.finding('type.record', pf.RECORD_USAGE, 12, facts={'persisted': False})],
                               jars=[pf.jar_facts()], excluded=[typed])
        plain_text = report.render_report_md(classify.build_plan(plain), plain)
        self.assertNotIn(report.RELEASE_NOTE_PARAGRAPH, plain_text)
        self.assertNotIn(report.NOT_COPIED_SENTENCE, plain_text)
        self.assertIn('## Release instructions to publish for your customers\n\nNone.\n', plain_text)

    def test_report_only_bandana_use_needs_the_release_paragraph(self):
        # A Kotlin class whose Bandana reads the scanner cannot follow: no data site, one report-only code item
        # (custom-context, context-unresolved). Its values still have to be converted on Confluence 10.2.
        kotlin = 'src/main/kotlin/com/example/teamboard/BoardSettings.kt'
        built = 'target/teamboard-1.0.0.jar!/com/example/teamboard/BoardSettings.class'
        scan = pf.scan_result([
            pf.finding('type.public', pf.BOARD_SETTINGS, 3, file=kotlin, language='kotlin',
                       symbol=catalog.BANDANA_MANAGER),
            pf.acquisition(pf.BOARD_SETTINGS, 10, code='acquire.inject', file=kotlin, language='kotlin'),
            pf.finding('jar.class-ref', pf.BOARD_SETTINGS, 0, file=built, language='class'),
            pf.finding('jar.unmatched', pf.BOARD_SETTINGS, 0, file=built, language='class'),
        ], jars=[pf.jar_facts()], gaps=['lexical-only:kotlin'])
        plan = classify.build_plan(scan)
        self.assertEqual((plan.status, plan.sites), ('applicable', []))
        self.assertEqual([(r.kind, r.rule, r.reason) for r in plan.reports],
                         [('code', 'custom-context', 'context-unresolved')])
        text = report.render_report_md(plan, scan)
        self.assertIn('## Release instructions to publish for your customers\n\n' + report.RELEASE_NOTE_PARAGRAPH,
                      text)
        not_changed = text.split('## Not changed (report only)', 1)[1].split('\n## ', 1)[0]
        self.assertIn(report.NOT_COPIED_SENTENCE, not_changed)
        # every reason of DATA_REPORT_REASONS prints them; a report of another reason does not
        for reason in catalog.REPORT_REASONS:
            with self.subTest(reason=reason):
                plan.reports[0].reason = reason
                text = report.render_report_md(plan, scan)
                self.assertEqual(report.RELEASE_NOTE_PARAGRAPH in text, reason in report.DATA_REPORT_REASONS)
                self.assertEqual(report.NOT_COPIED_SENTENCE in text, reason in report.DATA_REPORT_REASONS)
        self.assertEqual(sorted(set(report.DATA_REPORT_REASONS) - set(catalog.REPORT_REASONS)), [])

    def test_not_copied_sentence_with_data_sites(self):
        scan = pf.sample_scan('all-shapes')
        text = report.render_report_md(classify.build_plan(scan), scan)
        self.assertIn(report.RELEASE_NOTE_PARAGRAPH, text)
        self.assertEqual(text.count(report.NOT_COPIED_SENTENCE), 1)
        not_changed = text.split('## Not changed (report only)', 1)[1].split('\n## ', 1)[0]
        self.assertIn(report.NOT_COPIED_SENTENCE, not_changed)
        self.assertIn('only in Bandana', report.NOT_COPIED_SENTENCE)
        self.assertIn('`references/bridge-release.md#values-the-conversion-did-not-copy`', report.NOT_COPIED_SENTENCE)

    def test_release_mode_not_set_without_a_data_site(self):
        # a plan with no data site raises no release-mode decision; the mode line must not name one as open
        scan = pf.scan_result([pf.finding('jar.class-ref', pf.BOARD_SETTINGS, 0)], jars=[pf.jar_facts()])
        plan = classify.build_plan(scan)
        self.assertFalse(any(d.slug == 'release-mode' for d in plan.decisions))
        for text in (report.render_report_md(plan, scan), report.render_plan_md(plan, scan)):
            self.assertIn(report.RELEASE_MODE_NOT_RAISED + '; the module compiles against Confluence 10.2.15', text)
            self.assertNotIn('release-mode decision is not answered', text)
            self.assertNotRegex(text, r'\bD\d+\b')
        # a plan whose only data items are report-only (per-user here) has decisions, but no release-mode decision
        global_ctx = pf.context('global', expression='ConfluenceBandanaContext.GLOBAL_CONTEXT')
        per_user = pf.key(None, kind='runtime', prefix=pf.PACKAGE + '.user.', expression='PREFIX + user.getName()',
                          user_derived=True)
        scan = pf.scan_result([pf.read(pf.BOARD_SETTINGS, 40, global_ctx, per_user)])
        plan = classify.build_plan(scan)
        self.assertEqual(([s.id for s in plan.sites], [(r.kind, r.reason) for r in plan.reports]),
                         ([], [('data', 'per-user')]))
        self.assertTrue(plan.decisions)
        self.assertFalse(any(d.slug == 'release-mode' for d in plan.decisions))
        text = report.render_report_md(plan, scan)
        self.assertIn('Mode: ' + report.RELEASE_MODE_NOT_RAISED + ';', text)
        self.assertIn(report.RELEASE_NOTE_PARAGRAPH, text)
        # with a data site the decision exists and the mode is open until it is answered
        scan = pf.sample_scan('global-string')
        plan = classify.build_plan(scan)
        self.assertTrue(any(d.slug == 'release-mode' for d in plan.decisions))
        text = report.render_report_md(plan, scan)
        self.assertIn('Mode: open because the release-mode decision is not answered;', text)
        self.assertNotIn(report.RELEASE_MODE_NOT_RAISED, text)

    def test_verification_row_at_a_stop_rule_status(self):
        scan = pf.sample_scan('global-string')
        cases = [('uncertain', ['jar-mismatch'], True), ('not-applicable', ['no-findings-jar-scanned'], True),
                 ('already-compatible', ['existing-bridge'], True), ('blocked', ['transformer-required'], True),
                 ('blocked', ['compiles-against-11'], True), ('blocked', ['bytecode-above-21'], True),
                 ('blocked', ['removed-member-needs-decision', 'source-only'], False),
                 ('applicable', ['bandana-findings'], False)]
        for status, reasons, stops in cases:
            with self.subTest(status=status, reasons=reasons):
                plan = classify.build_plan(scan)
                plan.status, plan.status_reasons = status, reasons
                self.assertEqual(report.stop_rule_status(plan), stops)
                text = report.render_report_md(plan, scan)
                expected = ('| Bridge verification of the built jar | not run: the skill stops at status `{}` ({}) '
                            'and edits nothing | no |'.format(status, ', '.join(reasons)))
                if stops:
                    self.assertIn(expected, text)
                else:
                    self.assertIn('| Bridge verification of the built jar |  | no |', text)
                self.assertIn('| Build against Confluence 10.2 |  | no |', text)
        # a verify result, when one is given, is reported as it is
        plan = classify.build_plan(scan)
        plan.status, plan.status_reasons = 'blocked', ['transformer-required']
        result = planmodel.VerifyResult(
            schema=catalog.VERIFY_SCHEMA, mode='bridge', verdict='FAIL', complete=True,
            jar=planmodel.FileRef('target/teamboard.jar', pf.sha('jar')), plan=planmodel.FileRef('plan.json', 'x'),
            plan_revision=plan.revision, rescan=None, checks=[], residue=[], excluded=[], require_pass=None)
        self.assertIn('| Bridge verification of the built jar | FAIL (bridge mode) | yes |',
                      report.render_report_md(plan, scan, result))

    def test_while_unanswered_sentence(self):
        scan = pf.sample_scan('global-string')
        plan = classify.build_plan(scan)
        text = report.render_report_md(plan, scan)
        decision = plan.decision('key-prefix@global:_GLOBAL/' + pf.PACKAGE + '.title')
        self.assertIn('- While unanswered: {}'.format(report.CONSEQUENCE_SENTENCES[decision.consequence]), text)

    def test_module_decisions_name_no_class_consequence(self):
        # release-mode or import-instruction left open does not keep a class referring to Bandana
        scan = pf.sample_scan('all-shapes')
        plan = classify.build_plan(scan)
        text = report.render_report_md(plan, scan)
        module = [d for d in plan.decisions if d.scope == 'module' and (d.state == 'open' or d.held_by)]
        self.assertTrue(module)
        for decision in module:
            self.assertIsNone(decision.consequence, decision.id)
            block = text.split('### D{} '.format(decision.display), 1)[1].split('\n### ', 1)[0]
            self.assertIn('- While unanswered: {}'.format(report.NO_CONSEQUENCE), block)

    def test_answers_that_change_code_are_listed_as_changed(self):
        # with the shipped holds, a global String site waits for key-prefix and release-mode; once both are
        # answered the generated task copies it, and both answers are listed as changing code
        scan = pf.sample_scan('global-string')
        key_prefix = 'key-prefix@global:_GLOBAL/' + pf.PACKAGE + '.title'
        before = classify.build_plan(scan)
        row = [line for line in report.render_report_md(before, scan).splitlines() if line.startswith('| 1 |')]
        self.assertTrue(row[0].endswith('| {} |'.format(report.WHAT_HAPPENS_DECISION)), row)
        answers = {key_prefix: planmodel.DecisionAnswer('keep', 'user', {}, None),
                   'release-mode@module': planmodel.DecisionAnswer('split', 'user', {}, None)}
        plan = classify.build_plan(scan, answers)
        text = report.render_report_md(plan, scan)
        row = [line for line in text.splitlines() if line.startswith('| 1 |')]
        self.assertTrue(row[0].endswith('| {} |'.format(report.WHAT_HAPPENS_CHANGED)), row)
        changed = text.split('## Changed\n', 1)[1].split('\n## ', 1)[0]
        listed, _, recorded = changed.partition(report.RECORDED_ANSWERS_LINE)
        self.assertIn('copied by the generated task', listed)
        self.assertIn('Upgrade task `{}`'.format(plan.task.class_name), listed)
        self.assertIn('`{}`: answered keep (user).'.format(key_prefix), listed)
        self.assertIn('`release-mode@module`: answered split (user).', listed)
        self.assertNotIn(key_prefix, recorded)
        arrays = report.six_arrays(plan, scan=scan)
        self.assertTrue(any('com.example.teamboard.title' in line for line in arrays['migrated_apis']))

    def test_a_copied_site_waits_for_the_release_mode(self):
        # key-prefix answered, release mode open: generate would refuse (plan-status), so the report lists the site as
        # needing a decision and names no task under "Changed" or "Kept on purpose"
        scan = pf.sample_scan('global-string')
        key_prefix = 'key-prefix@global:_GLOBAL/' + pf.PACKAGE + '.title'
        plan = classify.build_plan(scan, {key_prefix: planmodel.DecisionAnswer('keep', 'user', {}, None)})
        self.assertTrue(plan.sites[0].covered_by_task)
        text = report.render_report_md(plan, scan)
        row = [line for line in text.splitlines() if line.startswith('| 1 |')]
        self.assertTrue(row[0].endswith('| {} |'.format(report.WHAT_HAPPENS_DECISION)), row)
        changed = text.split('## Changed\n', 1)[1].split('\n## ', 1)[0]
        self.assertNotIn('Upgrade task', changed)
        self.assertNotIn('Bridge package', text)
        self.assertFalse(report._task_changes_code(plan))
        self.assertEqual(report.six_arrays(plan, scan=scan)['migrated_apis'], [])

    def test_raise_to_10_2_is_listed_as_changed(self):
        scan = pf.scan_result(pf.sample_scan('global-string').findings,
                              build=pf.build_facts(confluence_compile='10.1.3'))
        plan = classify.build_plan(scan, {'compile-baseline@module': planmodel.DecisionAnswer(
            'raise-to-10.2', 'user', {}, None)})
        changed = report.render_report_md(plan, scan).split('## Changed\n', 1)[1].split('\n## ', 1)[0]
        listed = changed.partition(report.RECORDED_ANSWERS_LINE)[0]
        self.assertIn('`compile-baseline@module`: answered raise-to-10.2 (user).', listed)

    def test_lifted_report_lists_changes_and_kept_items(self):
        plan = pf.sample_plan('all-shapes')
        scan = pf.sample_scan('all-shapes')
        text = report.render_report_md(plan, scan)
        self.assertIn('Bridge package `{}`'.format(plan.task.package), text)
        self.assertIn('| {} |'.format(report.WHAT_HAPPENS_CHANGED), text)
        self.assertIn('Upgrade task `{}`'.format(plan.task.class_name), text)
        self.assertIn('(documented default, applied)', text)
        self.assertIn('Excluded by', report.render_report_md(self.with_exclusion(plan), scan))

    def test_task_is_not_listed_as_changed_unless_the_plan_is_applicable(self):
        # with every hold lifted, a blocked plan still describes a task, but generate refuses it, so the report lists
        # neither the task nor a task-shaping default as a change
        findings = pf.sample_scan('global-string').findings
        blocked_build = pf.build_facts(transformer_required=True, transformer_reasons=['component'])
        for build, status in ((None, 'applicable'), (blocked_build, 'blocked')):
            with self.subTest(status=status):
                scan = pf.scan_result(findings, **({'build': build} if build is not None else {}))
                with pf.holds():
                    plan = classify.build_plan(scan)
                    text = report.render_report_md(plan, scan)
                self.assertEqual(plan.status, status)
                self.assertIsNotNone(plan.task)
                self.assertTrue(any(s.covered_by_task for s in plan.sites))
                changed = text.split('## Changed\n', 1)[1].split('\n## ', 1)[0]
                defaults = text.split('## Applied by documented default (review)\n', 1)[1].split('\n## ', 1)[0]
                task_line = 'Upgrade task `{}`'.format(plan.task.class_name)
                if status == 'applicable':
                    self.assertIn(task_line, changed)
                    self.assertIn('`release-mode@module`: bridge (documented default, applied)', defaults)
                else:
                    self.assertNotIn(task_line, changed)
                    self.assertNotIn('(documented default, applied)', defaults)
                    self.assertFalse(any(s.apply_now for s in plan.all_sites()))

    def test_kept_on_purpose_only_when_the_task_is_generated(self):
        # the bridge package is "kept on purpose" only in a run that generates it; a blocked plan in a copy with every
        # hold lifted describes a task, but generate refuses it, so neither the section nor the array line names it
        findings = pf.sample_scan('global-string').findings
        blocked_build = pf.build_facts(transformer_required=True, transformer_reasons=['component'])
        bridge_line = 'Bridge package `{}`'
        for build, status, holds in ((None, 'applicable', ()), (blocked_build, 'blocked', ())):
            with self.subTest(status=status, holds=holds):
                scan = pf.scan_result(findings, **({'build': build} if build is not None else {}))
                with pf.holds(*holds):
                    plan = classify.build_plan(scan)
                    text = report.render_report_md(plan, scan)
                    arrays = report.six_arrays(plan, scan=scan)
                self.assertEqual(plan.status, status)
                self.assertIsNotNone(plan.task)
                kept = text.split('## Kept on purpose\n', 1)[1].split('\n## ', 1)[0]
                lines = [v for values in arrays.values() for v in values if 'kept on purpose' in v]
                if status == 'applicable' and not holds:
                    self.assertIn(bridge_line.format(plan.task.package), kept)
                    self.assertEqual(len(lines), 1)
                else:
                    self.assertNotIn('Bridge package', kept)
                    self.assertIn(report.NONE_LINE, kept)
                    self.assertEqual(lines, [])
        # with the shipped holds the task is generated once the site's key-prefix and the release mode are answered
        scan = pf.scan_result(findings)
        answers = {'key-prefix@global:_GLOBAL/' + pf.PACKAGE + '.title': planmodel.DecisionAnswer('keep', 'user', {},
                                                                                                None),
                   'release-mode@module': planmodel.DecisionAnswer('bridge', 'user', {}, None)}
        unanswered = classify.build_plan(scan)
        self.assertIsNone(unanswered.task)
        self.assertNotIn('Bridge package', report.render_report_md(unanswered, scan))
        plan = classify.build_plan(scan, answers)
        kept = report.render_report_md(plan, scan).split('## Kept on purpose\n', 1)[1].split('\n## ', 1)[0]
        self.assertIn(bridge_line.format(plan.task.package), kept)

    def test_task_that_cannot_be_generated_changes_nothing(self):
        # an Extended import under another bean name (or another bean of a factory type): generate refuses the
        # Spring Scanner task, so the plan covers no site and neither plan.md nor report.md describes a task change
        findings = pf.sample_scan('global-string').findings
        extended = catalog.EXTENDED_SETTINGS_FACTORY
        for jars in ([pf.jar_facts(spring_index={'imports': [extended + '#mine']})],
                     [pf.jar_facts(spring_index={'imports': [catalog.PLUGIN_SETTINGS_FACTORIES[0] + '#foo']})]):
            with self.subTest(index=jars[0].spring_index):
                scan = pf.scan_result(findings, jars=jars)
                with pf.holds():
                    plan = classify.build_plan(scan)
                    text = report.render_report_md(plan, scan)
                    plan_text = report.render_plan_md(plan, scan)
                    arrays = report.six_arrays(plan, scan=scan)
                self.assertEqual(plan.status, 'applicable')
                self.assertIsNotNone(plan.task)
                self.assertFalse(any(site.apply_now or site.covered_by_task for site in plan.sites))
                changed = text.split('## Changed\n', 1)[1].split('\n## ', 1)[0]
                kept = text.split('## Kept on purpose\n', 1)[1].split('\n## ', 1)[0]
                not_changed = text.split('## Not changed (report only)\n', 1)[1].split('\n## ', 1)[0]
                self.assertNotIn('Upgrade task', changed)
                self.assertEqual(kept.strip(), report.NONE_LINE)
                refusal = generate.task_registration_refusal(plan.task)
                self.assertEqual(refusal.code, 'registration-unavailable')
                sentence = report.TASK_NOT_GENERATED.format(code='`registration-unavailable`', detail=refusal.detail,
                                                            ref='`references/decisions.md#helper-refusals`')
                self.assertIn('- ' + sentence, not_changed)
                self.assertIn('- ' + sentence, plan_text.split('## Sites', 1)[0])
                values = [v for items in arrays.values() for v in items]
                self.assertEqual([v for v in values if 'kept on purpose' in v], [])
                self.assertEqual(len([v for v in values if 'conversion task' in v and 'not generated' in v]), 1)
        # a task that can be generated prints no such sentence
        scan = pf.scan_result(findings, jars=[pf.jar_facts(spring_index={'imports': [extended]})])
        with pf.holds():
            plan = classify.build_plan(scan)
            self.assertNotIn('cannot be generated', report.render_report_md(plan, scan))
            self.assertNotIn('cannot be generated', report.render_plan_md(plan, scan))
        self.assertTrue(all(site.apply_now for site in plan.sites))

    def test_copy_the_task_could_not_compile_is_named(self):
        # a converting answer whose decode method returns Object: no site is covered, and plan.md, report.md and
        # the arrays name the refusal with the site and the code generate gives
        layout_key = pf.PACKAGE + '.layout'
        codec = pf.PACKAGE + '.LayoutCodec'
        methods = [model.MethodFact('write', ['public', 'static'], [pf.LAYOUT], catalog.STRING, False),
                   model.MethodFact('read', ['public', 'static'], [catalog.STRING], 'java.lang.Object', False)]
        findings = pf.sample_scan('global-string').findings + [
            pf.read(pf.BOARD_SETTINGS, 20, pf.context('global', expression='GLOBAL_CONTEXT'), pf.key(layout_key),
                    pf.LAYOUT)]
        scan = pf.scan_result(findings, source_classes=[pf.source_class(pf.LAYOUT, modifiers=['public']),
                                                        pf.source_class(codec, modifiers=['public'],
                                                                        methods=methods)])
        convert = planmodel.DecisionAnswer('app-codec', 'caller', {'encode': codec + '#write',
                                                                   'decode': codec + '#read'}, None)
        with pf.holds():
            plan = classify.build_plan(scan, {'value-format@global:_GLOBAL/' + layout_key: convert})
            text = report.render_report_md(plan, scan)
            plan_text = report.render_plan_md(plan, scan)
            arrays = report.six_arrays(plan, scan=scan)
        self.assertFalse(any(site.apply_now or site.covered_by_task for site in plan.sites))
        refusals = generate.task_refusals(plan)
        self.assertEqual([r.code for r in refusals], ['codec-unusable'])
        sentence = report.TASK_NOT_GENERATED.format(code='`codec-unusable`', detail=refusals[0].detail,
                                                    ref='`references/decisions.md#helper-refusals`')
        self.assertIn('global:_GLOBAL/' + layout_key, refusals[0].detail)
        not_changed = text.split('## Not changed (report only)\n', 1)[1].split('\n## ', 1)[0]
        self.assertIn('- ' + sentence, not_changed)
        self.assertIn('- ' + sentence, plan_text.split('## Sites', 1)[0])
        self.assertNotIn('Upgrade task', text.split('## Changed\n', 1)[1].split('\n## ', 1)[0])
        values = [v for items in arrays.values() for v in items]
        self.assertEqual(len([v for v in values if 'not generated (codec-unusable)' in v]), 1)

    def test_changed_line_names_the_global_fallback_copy(self):
        plan = pf.sample_plan('all-shapes')
        with pf.holds():
            text = report.render_report_md(plan, pf.sample_scan('all-shapes'))
        changed = text.split('## Changed\n', 1)[1].split('\n## ', 1)[0]
        lines = {line.split('`')[1]: line for line in changed.splitlines() if line.startswith('- `')}
        space = 'space:<space key>/' + pf.PACKAGE + '.space.title'
        self.assertIn(report.FALLBACK_COPIED, lines[space])
        self.assertNotIn(report.FALLBACK_COPIED, lines['global:_GLOBAL/' + pf.PACKAGE + '.title'])
        self.assertNotIn(report.FALLBACK_COPIED, lines['no-parent:{0}.archive/{0}.archive.owner'.format(pf.PACKAGE)])

    def changed_lines(self, plan, scan):
        with pf.holds():
            text = report.render_report_md(plan, scan)
        changed = text.split('## Changed\n', 1)[1].split('\n## ', 1)[0]
        return {line.split('`')[1]: line for line in changed.splitlines() if line.startswith('- `')}, changed

    def test_changed_line_names_fallback_values_the_task_does_not_copy(self):
        import copy
        plan = pf.sample_plan('all-shapes')
        scan = pf.sample_scan('all-shapes')
        space = 'space:<space key>/' + pf.PACKAGE + '.space.title'
        # a global report whose key covers the space site's: the global values stay in Bandana, and the space
        # site's line says so
        reported = copy.deepcopy(plan.site(space))
        reported.id = 'global:_GLOBAL/' + pf.PACKAGE + '.space.<runtime>'
        reported.context_kind, reported.namespace, reported.key = 'global', '_GLOBAL', pf.PACKAGE + '.space.<runtime>'
        reported.handling, reported.covered_by_task, reported.apply_now, reported.copy = 'report', False, False, None
        reported.reason = 'secret'
        plan.reports.append(reported)
        plan.site(space).copy.fallback_global = False
        lines, _changed = self.changed_lines(plan, scan)
        self.assertIn(report.FALLBACK_NOT_COPIED.format(sites='`{}`'.format(reported.id)), lines[space])
        self.assertNotIn(report.FALLBACK_COPIED, lines[space])
        # an app context with a parent: values found in the parent are not copied
        app_site = next(s for s in plan.sites if s.copy is not None and s.copy.read_mode == 'app-context')
        self.assertNotIn(report.APP_PARENT_NOT_COPIED, lines[app_site.id])
        app_site.secondary.append('fallback-read')
        lines, _changed = self.changed_lines(plan, scan)
        self.assertIn(report.APP_PARENT_NOT_COPIED, lines[app_site.id])

    def test_marker_limit_is_named_for_a_long_outcome_line(self):
        import copy
        plan = pf.sample_plan('all-shapes')
        scan = pf.sample_scan('all-shapes')
        _lines, changed = self.changed_lines(plan, scan)
        self.assertNotIn(report.MARKER_CUT, changed)
        base = plan.site('code:{}.BoardReporting/-'.format(pf.PACKAGE))
        for number in range(20):
            extra = copy.deepcopy(base)
            extra.id = 'code:{}.BoardReporting{:02d}WithALongerClassNameThanUsual/-'.format(pf.PACKAGE, number)
            plan.reports.append(extra)
        self.assertTrue(generate.marker_may_be_cut(plan))
        _lines, changed = self.changed_lines(plan, scan)
        self.assertIn('- ' + report.MARKER_CUT, changed)
        with pf.holds():
            self.assertIn('- ' + report.MARKER_CUT, report.render_plan_md(plan, scan))
        # a plan whose task is not generated says nothing about the marker
        plan.generation = planmodel.Generation(available=False, held_by=[])
        self.assertNotIn(report.MARKER_CUT, report.render_plan_md(plan, scan))

    @staticmethod
    def with_exclusion(plan):
        from bandana import model
        plan.excluded = [model.Exclusion(package=pf.PACKAGE + '.seedling', path=None, source='caller',
                                         codes={'acquire.reflective': 2})]
        return plan

    def test_verification_rows_filled(self):
        plan = pf.sample_plan('global-string')
        result = planmodel.VerifyResult(
            schema=catalog.VERIFY_SCHEMA, mode='bridge', verdict='PASS', complete=True,
            jar=planmodel.FileRef('target/teamboard.jar', pf.sha('jar')), plan=planmodel.FileRef('plan.json', 'x'),
            plan_revision=plan.revision, rescan=None, checks=[], residue=[], excluded=[], require_pass=None)
        text = report.render_report_md(plan, pf.sample_scan('global-string'), result)
        self.assertIn('| Bridge verification of the built jar | PASS (bridge mode) | yes |', text)
        self.assertIn('| 11 test instance: app enabled, no Bandana class errors, values read |  | '
                      'not run by the skill |', text)

    def test_plan_md(self):
        scan = pf.sample_scan('all-shapes')
        plan = classify.build_plan(scan)
        text = report.render_plan_md(plan, scan)
        self.assertEqual(headings(text), ['# Bandana migration plan: ' + plan.module, '## Status', '## Sites',
                                          '## Decisions', '## Read next'])
        self.assertIn('- `references/choose-store.md#global-simple`', text)
        self.assertIn('- `references/decisions.md#key-prefix`', text)
        self.assertTrue(text.rstrip().endswith('`references/migration.md`'))
        self.assertNotRegex(text, r'\bD\d+\b')
        self.assertIn(report.SKILL_PATHS_NOTE, text)

    def test_no_relative_links(self):
        # plan.md and report.md are written to the evidence directory: a Markdown link to references/ would not
        # resolve there, so the skill's references are named as plain paths relative to the skill directory
        scan = pf.sample_scan('all-shapes')
        for plan in (classify.build_plan(scan), pf.sample_plan('all-shapes')):
            for text in (report.render_plan_md(plan, scan), report.render_report_md(plan, scan)):
                self.assertNotRegex(text, r'\]\((?!https?:)[^)]*\)')
                self.assertIn(report.SKILL_PATHS_NOTE, text)
        text = report.render_report_md(classify.build_plan(scan), scan)
        self.assertIn(report.HELD_SENTENCES['space-copy'], text)
        self.assertIn('- Options: `keep`, `prefix` (see `references/decisions.md#key-prefix`)', text)


class ArrayTests(unittest.TestCase):
    def test_arrays_today(self):
        scan = pf.sample_scan('all-shapes')
        plan = classify.build_plan(scan)
        arrays = report.six_arrays(plan, scan=scan)
        self.assertEqual(sorted(arrays), ['blockers', 'migrated_apis', 'skipped_candidates', 'validation'])
        self.assertTrue(all(line.startswith('confluence-bandana-migrate: ') for line in arrays['skipped_candidates']))
        self.assertTrue(any('deferred' in line for line in arrays['validation']))
        self.assertEqual(arrays['blockers'], [])
        self.assertTrue(any('still refers to Bandana' in line for line in arrays['skipped_candidates']))
        open_ids = [d.id for d in plan.decisions if d.state == 'open' or d.held_by]
        for decision_id in open_ids:
            self.assertTrue(any(': {}: '.format(decision_id) in line for line in arrays['skipped_candidates']),
                            decision_id)
        record = 'code:{}/-'.format(pf.RECORD_USAGE)
        self.assertTrue(any(record in line for line in arrays['migrated_apis']))

    def test_arrays_with_verify_and_helpers(self):
        plan = pf.sample_plan('global-string')
        check_id = catalog.CHECK_ORDER[5]
        refusal = planmodel.Refusal('held', 'the skill does not yet generate the conversion task')
        helper = planmodel.helper_result('generate', 'refused', refusals=[refusal])
        written = planmodel.helper_result('generate', 'written')
        failing = planmodel.VerifyResult(
            schema=catalog.VERIFY_SCHEMA, mode='bridge', verdict='FAIL', complete=True,
            jar=planmodel.FileRef('t.jar', 'x'), plan=planmodel.FileRef('p.json', 'x'), plan_revision=plan.revision,
            rescan=None, checks=[planmodel.CheckResult(check_id, 'fail', True, [{'entry': 'com.atlassian.bandana',
                                                                             'detail': 'mandatory'}])],
            residue=[], excluded=[], require_pass=None)
        arrays = report.six_arrays(plan, failing, [helper, written])
        self.assertTrue(any('verify {} failed'.format(check_id) in line for line in arrays['blockers']))
        self.assertTrue(any('generate refused: held:' in line for line in arrays['blockers']))
        self.assertTrue(any('upgrade task ' + plan.task.class_name in line for line in arrays['migrated_apis']))
        self.assertTrue(any('(documented default)' in line for line in arrays['migrated_apis']))
        self.assertIn('bridge verification (bridge mode): FAIL', arrays['validation'])

    def test_items_left_unchanged_are_skipped_candidates(self):
        # every item the run leaves unchanged is one skipped candidate with its place and its reason, and none of
        # them is a blocker: blockers hold only what stopped the selected work or a required check
        scan = pf.sample_scan('all-shapes')
        plan = classify.build_plan(scan)
        arrays = report.six_arrays(plan, scan=scan)
        skipped = arrays['skipped_candidates']
        self.assertEqual(arrays['blockers'], [])
        findings = {f.id: f for f in scan.findings}
        still = [e for e in plan.classes if e.still_refers]
        self.assertTrue(still)
        for entry in still:
            lines = [line for line in skipped if line.startswith('{}: {}: '.format(report.TOOL, entry.name))]
            self.assertEqual(len(lines), 1, entry.name)
            self.assertRegex(lines[0], r'^[^:]+: [^:]+: src/main/java/[^:]+\.java:\d+: still refers to Bandana \(')
            self.assertTrue(lines[0].endswith(report.CONSEQUENCE_SENTENCES[entry.consequence]), lines[0])
        unchanged = [s for s in plan.sites if not s.apply_now]
        self.assertTrue(unchanged)
        for site in unchanged:
            prefix = '{}: {}: {}: not changed: '.format(report.TOOL, site.id, report._where(site, findings))
            lines = [line for line in skipped if line.startswith(prefix)]
            self.assertEqual(len(lines), 1, site.id)
            self.assertGreater(len(lines[0]), len(prefix), site.id)
        for site in plan.reports:
            self.assertTrue(any(line.startswith('{}: {}: '.format(report.TOOL, site.id)) for line in skipped), site.id)
        space = [line for line in skipped if ': space:<space key>/' in line and ': not changed: ' in line]
        self.assertTrue(space)
        self.assertTrue(all(report.HELD_SENTENCES['space-copy'].rstrip('.') + '; waits for ' in line for line in space),
                        space)
        named = [line for line in skipped if ': named:' in line and ': not changed: ' in line]
        self.assertTrue(named)
        self.assertTrue(all(report.HELD_SENTENCES['named-context-copy'].rstrip('.') + '; waits for ' in line
                            for line in named), named)
        # a site that waits for an open decision names it
        title = 'global:_GLOBAL/' + pf.PACKAGE + '.title'
        line = next(line for line in skipped if line.startswith('{}: {}: '.format(report.TOOL, title)))
        self.assertIn('key-prefix@' + title, line)
        # with every decision answered and every hold lifted, nothing is left: no site or class line
        plan = pf.sample_plan('all-shapes')
        with pf.holds():
            arrays = report.six_arrays(plan, scan=scan)
        self.assertEqual(arrays['blockers'], [])
        self.assertFalse(any(': not changed: ' in line or 'still refers to Bandana' in line
                             for line in arrays['skipped_candidates'] if 'Reporting' not in line))

    def test_blockers_are_failures_only(self):
        # a blocked plan, a failed required check and a helper refusal are blockers; the sites it leaves are not
        findings = pf.sample_scan('global-string').findings
        scan = pf.scan_result(findings, build=pf.build_facts(transformer_required=True,
                                                              transformer_reasons=['component']))
        plan = classify.build_plan(scan)
        self.assertEqual(plan.status, 'blocked')
        arrays = report.six_arrays(plan, scan=scan)
        self.assertEqual(arrays['blockers'], ['confluence-bandana-migrate: plan blocked: transformer-required'])
        site = plan.sites[0]
        self.assertIn('confluence-bandana-migrate: {}: {}: not changed: the plan status is blocked '
                      '(transformer-required), and no site is changed at this status'.format(
                          site.id, report._where(site, {f.id: f for f in scan.findings})),
                      arrays['skipped_candidates'])
        self.assertTrue(any(line.startswith('confluence-bandana-migrate: {}: '.format(pf.BOARD_SETTINGS)) and
                            'still refers to Bandana' in line for line in arrays['skipped_candidates']))
        # a check that is not required, or that passes with residue, is no blocker
        plan = classify.build_plan(pf.scan_result(findings))
        quiet = planmodel.VerifyResult(
            schema=catalog.VERIFY_SCHEMA, mode='bridge', verdict='PASS_WITH_RESIDUE', complete=True,
            jar=planmodel.FileRef('t.jar', 'x'), plan=planmodel.FileRef('p.json', 'x'), plan_revision=plan.revision,
            rescan=None, checks=[planmodel.CheckResult(catalog.CHECK_ORDER[0], 'residue', True, [{'class': 'X'}]),
                                 planmodel.CheckResult(catalog.CHECK_ORDER[11], 'fail', False, [{'class': 'Y'}])],
            residue=[], excluded=[], require_pass=None)
        self.assertEqual(report.six_arrays(plan, quiet)['blockers'], [])

    def test_finalization_tasks_and_warnings_are_skipped_candidates(self):
        test_file = 'src/test/java/com/example/teamboard/BoardSettingsTest.java'
        task = model.UpgradeTaskFact(class_name=pf.PACKAGE + '.upgrade.FinishTask', file='F.java', line=7,
                                     build_number=2, plugin_key=pf.PLUGIN_KEY, finalization=True,
                                     bandana_types=False, service_writes=False, space_loop=False)
        findings = pf.sample_scan('global-string').findings + [
            pf.read(pf.BOARD_SETTINGS, 10, pf.context('global', expression='GLOBAL_CONTEXT'), pf.key('test.only'),
                    scope='test', file=test_file)]
        scan = pf.scan_result(findings, build=pf.build_facts(upgrade_tasks=[task]))
        plan = classify.build_plan(scan)
        skipped = report.six_arrays(plan, scan=scan)['skipped_candidates']
        self.assertIn('confluence-bandana-migrate: {}: F.java:7: not changed: {}'.format(
            task.class_name, report.REPORT_REASON_TEXT['zdu-finalization']), skipped)
        self.assertIn('confluence-bandana-migrate: warning test-scope-only: {}:10: {}'.format(
            test_file, report.WARNING_SKIP_TEXT['test-scope-only']), skipped)

    def test_failed_inspection_and_helpers_are_blockers(self):
        # an incomplete scan blocks a run that asked for edits (an assessment only reports the status); a helper that
        # ended with an error and an incomplete verify run are blockers
        findings = pf.sample_scan('global-string').findings
        scan = pf.scan_result(findings, complete=False)
        plan = classify.build_plan(scan)
        self.assertEqual((plan.status, plan.status_reasons), ('uncertain', ['scan-incomplete']))
        self.assertEqual(report.six_arrays(plan, scan=scan)['blockers'], [])
        self.assertEqual(report.six_arrays(plan, scan=scan, edits_requested=True)['blockers'],
                         ['confluence-bandana-migrate: plan uncertain, and edits were asked for: scan-incomplete; '
                          'the skill edits nothing at this status'])
        plan = classify.build_plan(pf.scan_result(findings))
        error = planmodel.helper_result('generate', 'error')
        incomplete = planmodel.VerifyResult(
            schema=catalog.VERIFY_SCHEMA, mode='bridge', verdict='FAIL', complete=False,
            jar=planmodel.FileRef('t.jar', 'x'), plan=planmodel.FileRef('p.json', 'x'), plan_revision=plan.revision,
            rescan=None, checks=[], residue=[], excluded=[], require_pass=None)
        self.assertEqual(report.six_arrays(plan, incomplete, [error])['blockers'], [
            'confluence-bandana-migrate: verify incomplete: the run did not finish (verdict FAIL), so the required '
            'checks did not all run',
            'confluence-bandana-migrate: generate failed: the helper ended with result error, and its work is not '
            'done by hand'])
        self.assertEqual(report.six_arrays(plan, None, [planmodel.helper_result('generate', 'written')])['blockers'],
                         [])

    def test_verification_not_run_is_named_with_its_reason(self):
        findings = pf.sample_scan('global-string').findings
        scan = pf.scan_result(findings, complete=False)
        arrays = report.six_arrays(classify.build_plan(scan), scan=scan)
        line = 'bridge verification: not run (the skill stops at status uncertain (scan-incomplete) and edits nothing)'
        self.assertIn(line, arrays['validation'])
        self.assertIn('confluence-bandana-migrate: ' + line, arrays['skipped_candidates'])
        plan = classify.build_plan(pf.scan_result(findings))
        self.assertIn('bridge verification: not run (no verify result was given for this run)',
                      report.six_arrays(plan)['validation'])
        source_only = copy.deepcopy(plan)
        source_only.source_only = True
        self.assertIn('bridge verification: not run (the module does not build against Confluence 10.2)',
                      report.six_arrays(source_only)['validation'])
        verified = report.six_arrays(plan, planmodel.VerifyResult(
            schema=catalog.VERIFY_SCHEMA, mode='bridge', verdict='PASS', complete=True,
            jar=planmodel.FileRef('t.jar', 'x'), plan=planmodel.FileRef('p.json', 'x'), plan_revision=plan.revision,
            rescan=None, checks=[], residue=[], excluded=[], require_pass=None))
        self.assertFalse(any('not run' in line for items in verified.values() for line in items))

    def test_each_unchanged_reason_is_named(self):
        # the release mode a covered site waits for, a conversion task that cannot be generated, and a source-only plan
        scan = pf.sample_scan('global-string')
        with pf.holds():
            plan = classify.build_plan(scan)
        waiting = copy.deepcopy(plan)
        waiting.release_mode.value = None
        site = waiting.sites[0]
        self.assertTrue(site.covered_by_task)
        site.apply_now = False
        self.assertEqual(report._unchanged_reason(site, waiting), 'waits for ' + waiting.release_mode.id)
        jars = [pf.jar_facts(spring_index={'imports': [catalog.EXTENDED_SETTINGS_FACTORY + '#mine']})]
        refused_scan = pf.scan_result(scan.findings, jars=jars)
        with pf.holds():
            refused = classify.build_plan(refused_scan)
            skipped = report.six_arrays(refused, scan=refused_scan)['skipped_candidates']
        site = refused.sites[0]
        self.assertIn('confluence-bandana-migrate: {}: {}: not changed: the conversion task cannot be generated '
                      '(registration-unavailable)'.format(site.id, report._where(site, {f.id: f for f in
                                                                                       refused_scan.findings})),
                      skipped)
        context = pf.context('global', expression='GLOBAL_CONTEXT')
        removed = pf.write(pf.BOARD_SETTINGS, 30, context, pf.key(pf.PACKAGE + '.title'))
        error_at = pf.finding('build.compile-error', None, 30, file=removed.file,
                              facts={'message': 'cannot find symbol', 'symbol': 'setValue', 'atRemovedMember': True,
                                     'finding': None})
        space = [f for f in pf.sample_scan('all-shapes').findings if f.file.endswith('/SpaceBoardSettings.java')]
        self.assertTrue(space)
        with pf.holds('space-copy'):
            source_only = classify.build_plan(pf.scan_result([removed, error_at] + space))
        self.assertTrue(source_only.source_only)
        unchanged = [s for s in source_only.sites if not s.apply_now]
        self.assertTrue(unchanged)
        for site in unchanged:
            self.assertTrue(report._unchanged_reason(site, source_only).startswith(
                'source-only plan: this version does not convert it; '), site.id)

    def test_class_place_prefers_a_source_file_to_a_jar_entry(self):
        source = pf.read(pf.BOARD_SETTINGS, 42, pf.context('global', expression='GLOBAL_CONTEXT'),
                         pf.key(pf.PACKAGE + '.title'))
        entry = 'app.jar!/' + pf.BOARD_SETTINGS.replace('.', '/') + '.class'
        jar = pf.read(None, 1, pf.context('global', expression='GLOBAL_CONTEXT'), pf.key(pf.PACKAGE + '.title'),
                      file=entry)
        self.assertEqual(report._class_where(pf.BOARD_SETTINGS, pf.scan_result([jar, source])),
                         '{}:42'.format(source.file))
        self.assertEqual(report._class_where(pf.BOARD_SETTINGS, pf.scan_result([jar])), entry + ':1')
        self.assertEqual(report._class_where(pf.BOARD_SETTINGS, None), '-')


def _section(text, heading):
    return text.split('## {}\n'.format(heading), 1)[1].split('\n## ', 1)[0]


KEY_PREFIX_TITLE = 'key-prefix@global:_GLOBAL/' + pf.PACKAGE + '.title'


class AnswerAndStatusTextTests(unittest.TestCase):
    """Report and plan text that depends on the answers and the status (seen in pilot scoring)."""

    @staticmethod
    def answers(*ids):
        options = {KEY_PREFIX_TITLE: 'keep', 'release-mode@module': 'bridge'}
        return {i: planmodel.DecisionAnswer(options[i], 'user', {}, None) for i in ids}

    def test_held_default_sentence_only_while_its_decision_is_open(self):
        # the key-prefix and release-mode defaults are held; the sentence that asks for an answer is printed while
        # one of those decisions is open, and not once both are answered
        scan = pf.sample_scan('global-string')
        for ids, printed in (((), True), ((KEY_PREFIX_TITLE,), True), ((KEY_PREFIX_TITLE, 'release-mode@module'),
                                                                       False)):
            with self.subTest(answered=ids):
                plan = classify.build_plan(scan, self.answers(*ids))
                self.assertTrue(any(d.default_held_by for d in plan.decisions))
                not_changed = _section(report.render_report_md(plan, scan), 'Not changed (report only)')
                plan_md = report.render_plan_md(plan, scan)
                self.assertEqual(report._NO_DEFAULT in not_changed, printed)
                self.assertEqual(report._NO_DEFAULT in plan_md, printed)
        self.assertEqual([d.state for d in plan.decisions if d.default_held_by], ['answered', 'answered'])
        # an answered decision still listed under "Decisions for you" because it or its site is held (space-copy)
        # shows its recorded answer, not the sentence that asks for one
        scan = pf.sample_scan('all-shapes')
        draft = classify.build_plan(scan)
        plan = classify.build_plan(scan, {d.id: planmodel.DecisionAnswer(d.options[0], 'user', {}, None)
                                          for d in draft.decisions if d.default_held_by})
        held_answers = [d for d in plan.decisions if d.default_held_by and d.held_by]
        self.assertEqual(sorted({h for d in held_answers for h in d.held_by}), ['space-copy'])
        self.assertTrue(all(d.state == 'answered' for d in plan.decisions if d.default_held_by))
        text = report.render_report_md(plan, scan)
        decisions = _section(text, 'Decisions for you')
        self.assertNotIn(report._NO_DEFAULT, text)
        self.assertEqual(decisions.count('- Default if you agree: none yet. Recorded answer, not applied yet: '),
                         len(held_answers))
        self.assertNotIn(report._NO_DEFAULT, report.render_plan_md(plan, scan))
        template = ' '.join(TEMPLATE.read_text(encoding='utf-8').split())
        self.assertIn('"Default if you agree" line reads "none yet. Recorded answer, not applied yet: <answer>."',
                      template)

    def test_revision_changes_when_an_answer_adds_a_decision(self):
        # answering the site's key-prefix lets the plan raise task-registration: the revision changes and the D
        # number of every decision after it moves; an answer that adds no decision keeps the revision
        scan = pf.sample_scan('global-string')
        before = classify.build_plan(scan)
        mode_only = classify.build_plan(scan, self.answers('release-mode@module'))
        after = classify.build_plan(scan, self.answers(KEY_PREFIX_TITLE))
        self.assertIsNone(before.decision('task-registration@module'))
        self.assertIsNotNone(after.decision('task-registration@module'))
        self.assertEqual(mode_only.revision, before.revision)
        self.assertNotEqual(after.revision, before.revision)
        self.assertNotEqual(after.decision(KEY_PREFIX_TITLE).display, before.decision(KEY_PREFIX_TITLE).display)
        text = (support.REFERENCES_DIR / 'plan-format.md').read_text(encoding='utf-8')
        row = [line for line in text.splitlines() if line.startswith('| `revision` |') and 'sha256' in line]
        self.assertEqual(len(row), 1)
        self.assertNotIn('display order; answers do not change it', row[0])
        self.assertIn('An answer that makes the plan raise or drop a decision changes it', row[0])
        self.assertIn('the plan raises `task-registration` once a data site', row[0])

    def test_no_decision_row_at_a_stop_rule_status(self):
        # at a stop-rule status the run edits nothing, so no row asks for a decision; a blocked plan that does not
        # stop still does
        findings = pf.sample_scan('global-string').findings
        stop = pf.scan_result(findings, build=pf.build_facts(transformer_required=True,
                                                             transformer_reasons=['component']))
        plan = classify.build_plan(stop)
        self.assertEqual((plan.status, plan.status_reasons), ('blocked', ['transformer-required']))
        self.assertTrue(report.stop_rule_status(plan))
        self.assertTrue(any(d.state == 'open' for d in plan.decisions))
        row = [line for line in report.render_report_md(plan, stop).splitlines() if line.startswith('| 1 |')]
        self.assertTrue(row[0].endswith('| {} |'.format(report.WHAT_HAPPENS_REPORT)), row)
        sites = [line for line in report.render_plan_md(plan, stop).splitlines() if line.startswith('| `global:')]
        self.assertTrue(sites and all(report.WHAT_HAPPENS_DECISION not in line for line in sites), sites)
        scan = pf.sample_scan('global-string')
        plan = classify.build_plan(scan)
        plan.status, plan.status_reasons = 'blocked', ['removed-member-needs-decision', 'source-only']
        self.assertFalse(report.stop_rule_status(plan))
        row = [line for line in report.render_report_md(plan, scan).splitlines() if line.startswith('| 1 |')]
        self.assertTrue(row[0].endswith('| {} |'.format(report.WHAT_HAPPENS_DECISION)), row)
        template = ' '.join(TEMPLATE.read_text(encoding='utf-8').split())
        self.assertIn('never at a stop-rule status), or `not changed (report only)` (everything else, and every site '
                      'at a stop-rule status', template)

    def test_kept_bridge_sentence_names_the_xstream_module_only_when_present(self):
        findings = pf.sample_scan('global-string').findings
        module = pf.finding('xstream.module', None, 7, file='src/main/resources/atlassian-plugin.xml',
                            language='xml', facts={'types': [pf.LAYOUT]})
        answers = self.answers(KEY_PREFIX_TITLE, 'release-mode@module')
        for extra, expected in (([], report.KEPT_BRIDGE_NO_XSTREAM), ([module], report.KEPT_ON_PURPOSE[0])):
            with self.subTest(xstream_module=bool(extra)):
                scan = pf.scan_result(list(findings) + extra)
                plan = classify.build_plan(scan, answers)
                self.assertTrue(report._task_changes_code(plan))
                kept = _section(report.render_report_md(plan, scan), 'Kept on purpose')
                self.assertIn('- ' + expected.format(package=plan.task.package), kept)
                self.assertEqual('<xstream-security>' in kept, bool(extra))
        self.assertIn(report.KEPT_BRIDGE_NO_XSTREAM.format(package='<package>'),
                      ' '.join(TEMPLATE.read_text(encoding='utf-8').split()))

    def test_report_names_the_dependency_to_run_first(self):
        findings = pf.sample_scan('global-string').findings
        stop = pf.scan_result(findings, build=pf.build_facts(transformer_required=True,
                                                             transformer_reasons=['component']))
        plan = classify.build_plan(stop)
        self.assertEqual(plan.dependencies, [catalog.TRANSFORMER_DEPENDENCY])
        text = report.render_report_md(plan, stop)
        sentence = report.RUN_FIRST_SENTENCE.format(dependencies='`transformerless-plugin-conversion`')
        intro = text.split('\n## ', 1)[0]
        self.assertIn('\n' + sentence + '\n', intro)
        scan = pf.sample_scan('global-string')
        self.assertNotIn('Run first', report.render_report_md(classify.build_plan(scan), scan))
        self.assertIn(report.RUN_FIRST_SENTENCE.format(dependencies='`<dependency>`'),
                      ' '.join(TEMPLATE.read_text(encoding='utf-8').split()))



class TrialReportTextTests(unittest.TestCase):
    """Report text that trial runs showed wrong or missing: the Mode source, the held answers under "Still refers", the
    zero count of a default exclusion and the decision of a report-only answer."""

    @staticmethod
    def user(answer):
        return planmodel.DecisionAnswer(answer, 'user', {}, None)

    def test_mode_line_names_the_answer_source(self):
        # a relayed developer answer is 'user'; 'caller' is the caller's instructions, the plan's own split included
        scan = pf.sample_scan('global-string')
        for source, later, expected in (('user', False, 'bridge because of your answer'),
                                        ('caller', False, "bridge because of the caller's instructions"),
                                        (None, True, "split because of the caller's instructions")):
            with self.subTest(source=source, later_11_only=later):
                answers = {KEY_PREFIX_TITLE: self.user('keep')}
                if source is not None:
                    answers['release-mode@module'] = planmodel.DecisionAnswer('bridge', source, {}, None)
                plan = classify.build_plan(scan, answers, later_11_only=later)
                intro = report.render_report_md(plan, scan).split('\n## ', 1)[0]
                self.assertIn('Mode: {}, and the module compiles'.format(expected), intro)
                self.assertNotIn('later steps', intro)
        decisions = ' '.join((support.REFERENCES_DIR / 'decisions.md').read_text(encoding='utf-8').split())
        self.assertIn('`user` for an answer the developer gave, also when you or the caller relay it; `caller` only '
                      "for an answer that the caller's own instructions for this run give", decisions)
        plan_format = (support.REFERENCES_DIR / 'plan-format.md').read_text(encoding='utf-8')
        self.assertIn('"release-mode@module": {"answer": "split", "source": "user"}', plan_format)
        self.assertIn("`user` is the developer's answer, also when it is relayed", plan_format)
        template = ' '.join(TEMPLATE.read_text(encoding='utf-8').split())
        self.assertNotIn("the caller's later steps", template)
        self.assertIn('"the caller\'s instructions" (`caller`, also the plan\'s own `split` of `plan --later-11-only`)',
                      template)

    def test_still_refers_marks_held_decisions_with_a_recorded_answer(self):
        # "Recorded answer, not applied yet" is not an open decision: the column marks it
        scan = pf.sample_scan('all-shapes')
        draft = classify.build_plan(scan)
        self.assertNotIn(report.HELD_ANSWER_MARK, report.render_report_md(draft, scan))
        plan = classify.build_plan(scan, {d.id: self.user(d.options[0]) for d in draft.decisions})
        text = report.render_report_md(plan, scan)
        section = _section(text, 'Still refers to Bandana')
        # the heading does not call the listed decisions open
        self.assertIn('\n## Still refers to Bandana\n', text)
        self.assertNotIn('open decisions', text.split('\n## Still refers to Bandana', 1)[1].split('\n', 1)[0])
        self.assertIn('| Class | Why it still refers to Bandana | Decisions that keep it | On Confluence 11 |', section)
        self.assertNotIn('Open decisions', section)
        listed = re.findall(r'`([^`]+@[^`]+)`( \(recorded answer, not applied yet\))?', section)
        self.assertTrue(listed)
        for decision_id, mark in listed:
            with self.subTest(decision=decision_id):
                decision = plan.decision(decision_id)
                self.assertTrue(decision.state == 'open' or decision.held_by)
                self.assertEqual(bool(mark), decision.answer is not None)
        self.assertTrue(any(mark for _d, mark in listed))
        template = ' '.join(TEMPLATE.read_text(encoding='utf-8').split())
        self.assertIn('| Class | Why it still refers to Bandana | Decisions that keep it | On Confluence 11 |',
                      TEMPLATE.read_text(encoding='utf-8'))
        self.assertIn('held decisions with a recorded answer, which are not open and are marked "({})"'.format(
            report.HELD_ANSWER_MARK.strip(' ()')), template)
        self.assertIn('\n## Still refers to Bandana\n', TEMPLATE.read_text(encoding='utf-8'))
        self.assertIn('- **Still refers to Bandana**: every class', template)
        # the residue list is the same open-or-held set
        for name in ('plan-format.md', 'verify.md', 'migration.md'):
            ref = ' '.join((TEMPLATE.parent / name).read_text(encoding='utf-8').split())
            with self.subTest(reference=name):
                self.assertNotIn('residue class with its open decisions', ref)
                self.assertNotIn('sites, open decisions', ref)
                self.assertIn('open or held decisions', ref)

    def test_default_exclusion_prints_a_zero_count(self):
        defaults = model.Exclusion(package=None, path='**/src/test/resources/**', source='default', codes=None,
                                   skipped_source_files=0)
        caller = model.Exclusion(package='com.example.teamboard.ui', path=None, source='caller', codes={})
        scan = pf.scan_result(pf.sample_scan('global-string').findings, excluded=[defaults, caller])
        scan = model.from_json(model.ScanResult, model.to_json(scan))
        text = report.render_report_md(classify.build_plan(scan), scan)
        self.assertIn('- Excluded by default: `**/src/test/resources/**` (0 source files not read)\n', text)
        self.assertIn('- Excluded by caller: `com.example.teamboard.ui`\n', text)

    def test_report_only_answer_names_its_decision(self):
        scan = pf.sample_scan('all-shapes')
        layout = 'value-format@global:_GLOBAL/com.example.teamboard.layout'
        plan = classify.build_plan(scan, {layout: self.user('report-only')})
        site = next(s for s in plan.reports if layout in s.decisions)
        self.assertEqual(site.reason, 'answered-report-only')
        not_changed = _section(report.render_report_md(plan, scan), 'Not changed (report only)')
        self.assertIn('`{}` ('.format(site.id), not_changed)
        self.assertIn(': answered as report only in `{}` ('.format(layout), not_changed)
        # a compile-baseline answer of report-only names that module decision
        old = pf.scan_result(pf.sample_scan('global-string').findings,
                             build=pf.build_facts(confluence_compile='10.0.1'))
        plan = classify.build_plan(old, {'compile-baseline@module': self.user('report-only')})
        self.assertIn(': answered as report only in `compile-baseline@module` (',
                      _section(report.render_report_md(plan, old), 'Not changed (report only)'))
        # a held answer is not applied (classify's draft.applied), so it is not named; compile-baseline is
        old = pf.scan_result(scan.findings, build=pf.build_facts(confluence_compile='10.0.1'))
        owner = 'context-string@named:com.example.teamboard.boards/com.example.teamboard.board.owner'
        title = 'space-destination@space:<space key>/com.example.teamboard.space.title'
        held_answers = {owner: self.user('report-only'), title: self.user('space-properties')}
        alone = classify.build_plan(old, held_answers)
        for decision_id in held_answers:
            with self.subTest(answer=decision_id):
                decision = alone.decision(decision_id)
                self.assertEqual(decision.state, 'answered')
                self.assertTrue(decision.held_by)
                self.assertNotIn(decision.site, {s.id for s in alone.reports})
        plan = classify.build_plan(old, dict(held_answers, **{'compile-baseline@module': self.user('report-only')}))
        not_changed = _section(report.render_report_md(plan, old), 'Not changed (report only)')
        for decision_id in held_answers:
            with self.subTest(site=decision_id):
                site = plan.site(plan.decision(decision_id).site)
                self.assertEqual(site.reason, 'answered-report-only')
                line = next(x for x in not_changed.splitlines() if x.startswith('- `{}` ('.format(site.id)))
                self.assertIn(': answered as report only in `compile-baseline@module` (', line)
                self.assertNotIn(decision_id, line)
        # an applied own answer that also reports the site is named after compile-baseline
        both = classify.build_plan(old, {'compile-baseline@module': self.user('report-only'),
                                         layout: self.user('report-only')})
        self.assertIn(': answered as report only in `compile-baseline@module`, `{}` ('.format(layout),
                      _section(report.render_report_md(both, old), 'Not changed (report only)'))
        self.assertIn('answers of `report-only` ("answered as report only in `<decision ID>`"',
                      ' '.join(TEMPLATE.read_text(encoding='utf-8').split()))

    def test_changed_says_the_task_skips_what_it_cannot_store(self):
        # a covered site is "copied by the generated task", but the task's pre-validate skips a value over its limit
        scan = pf.sample_scan('global-string')
        plan = classify.build_plan(scan, {KEY_PREFIX_TITLE: self.user('keep'),
                                          'release-mode@module': self.user('bridge')})
        changed = _section(report.render_report_md(plan, scan), 'Changed').splitlines()
        task_line = next(i for i, line in enumerate(changed) if line.startswith('- Upgrade task '))
        self.assertEqual(changed[task_line + 1], '- ' + report.TASK_SKIPS)
        self.assertNotIn(report.TASK_SKIPS, report.render_report_md(classify.build_plan(scan), scan))
        task = (support.TEMPLATES_DIR / 'BandanaMigrationTask.java.tmpl').read_text(encoding='utf-8')
        self.assertIn('STORED_FORM_LIMIT = 90000;', task)
        self.assertIn('out.skip(where, "not storable: " + problem);', task)
        self.assertIn(report.TASK_SKIPS, ' '.join(TEMPLATE.read_text(encoding='utf-8').split()))


if __name__ == '__main__':
    unittest.main()
