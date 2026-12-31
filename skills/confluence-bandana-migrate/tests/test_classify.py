"""Classification: sites, rules, decisions, holds, statuses, classes, residue, quarantine and the task."""

from __future__ import annotations

import json
import re
import tempfile
import unittest
from pathlib import Path

import support  # noqa: F401

from bandana import build as build_files, catalog, classify, model, planmodel

import plan_fixtures as pf

GLOBAL = pf.context('global', expression='GLOBAL_CONTEXT')
SPACE = pf.context('space', expression='new ConfluenceBandanaContext(space)')
TITLE = pf.PACKAGE + '.title'
GOLDEN = Path(__file__).resolve().parent / 'golden'


def plan_of(findings, **kw):
    answers = kw.pop('answers', {})
    later = kw.pop('later_11_only', False)
    return classify.build_plan(pf.scan_result(findings, **kw), answers, later_11_only=later)


def site(plan, site_id):
    found = plan.site(site_id)
    if found is None:
        raise AssertionError('no site {} in {}'.format(site_id, [s.id for s in plan.all_sites()]))
    return found


def slugs(plan, site_id):
    return [d.split('@', 1)[0] for d in site(plan, site_id).decisions]


def answer(option, source='caller', **params):
    return planmodel.DecisionAnswer(answer=option, source=source, params=dict(params), revision=None)


def global_read(key_value=TITLE, value_type=catalog.STRING, line=10, cls=pf.BOARD_SETTINGS, **kw):
    return pf.read(cls, line, GLOBAL, pf.key(key_value), value_type, **kw)


class SiteIdTests(unittest.TestCase):
    def test_site_id_shapes(self):
        cases = [
            (pf.read('com.example.teamboard.A', 1, GLOBAL, pf.key('k.one')), 'global:_GLOBAL/k.one'),
            (pf.read('com.example.teamboard.A', 1, SPACE, pf.key('k.one')), 'space:<space key>/k.one'),
            (pf.read('com.example.teamboard.A', 1, pf.context('supplied-string', expression='spaceKey'),
                     pf.key('k.one')), 'supplied-string:<supplied>/k.one'),
            (pf.read('com.example.teamboard.A', 1, pf.context('named', 'com.example.teamboard.boards'),
                     pf.key('k.one')), 'named:com.example.teamboard.boards/k.one'),
            (pf.read('com.example.teamboard.A', 1, pf.context('no-parent', 'archive'), pf.key('k.one')),
             'no-parent:archive/k.one'),
            (pf.read('com.example.teamboard.A', 1, pf.context('app-class', 'layouts',
                                                             app_class='com.example.teamboard.Ctx'),
                     pf.key('k.one')), 'app-class:layouts/k.one'),
            (pf.read('com.example.teamboard.A', 1, GLOBAL, pf.key(None, kind='runtime', prefix='k.')),
             'global:_GLOBAL/k.<runtime>'),
            (pf.read('com.example.teamboard.A', 1, GLOBAL, pf.key(None, kind='runtime')),
             'global:_GLOBAL/<runtime>'),
            (pf.finding('read.keys', 'com.example.teamboard.A', 1, ctx=GLOBAL), 'global:_GLOBAL/<all keys>'),
            (pf.finding('legacy.settings-manager', 'com.example.teamboard.A', 1, k=pf.key('com.example.teamboard'),
                        facts={'method': 'getPluginSettings'}),
             'settings-manager:_GLOBAL/plugin.settings.com.example.teamboard'),
            (pf.finding('legacy.settings-manager', 'com.example.teamboard.A', 1, k=pf.key(None, kind='runtime'),
                        facts={'method': 'getPluginSettings'}),
             'settings-manager:_GLOBAL/plugin.settings.<plugin key>'),
            (pf.finding('sql.bandana', 'com.example.teamboard.A', 1), 'code:com.example.teamboard.A/-'),
            (pf.read('com.example.teamboard.A', 1, pf.context('unknown'), pf.key('k')),
             'code:com.example.teamboard.A/-'),
            (pf.read('com.example.teamboard.A', 1, pf.context('app-class', None, app_class='x.Ctx'), pf.key('k')),
             'code:com.example.teamboard.A/-'),
        ]
        for item, expected in cases:
            scan = pf.scan_result([item])
            self.assertEqual(classify.site_id(scan.findings[0], scan), expected)

    def test_namespace_escaping(self):
        item = pf.read('com.example.teamboard.A', 1, pf.context('named', 'a/b%c'), pf.key('k/1'))
        scan = pf.scan_result([item])
        self.assertEqual(classify.site_id(scan.findings[0], scan), 'named:a%2Fb%25c/k/1')

    def test_non_site_codes(self):
        for code in ('acquire.locator', 'type.public', 'hint.dash', 'build.ao', 'jar.class-ref'):
            scan = pf.scan_result([pf.finding(code, 'com.example.teamboard.A', 1)])
            self.assertIsNone(classify.site_id(scan.findings[0], scan), code)

    def test_ids_survive_renumbering(self):
        first = [global_read(line=10), pf.read(pf.SPACE_SETTINGS, 5, SPACE, pf.key('s.k'))]
        second = [pf.finding('hint.dash', pf.BOARD_STORE, 1), global_read(line=99),
                  pf.read(pf.SPACE_SETTINGS, 77, SPACE, pf.key('s.k'))]
        one, two = plan_of(first), plan_of(second)
        self.assertEqual(sorted(s.id for s in one.all_sites()), sorted(s.id for s in two.all_sites()))
        self.assertEqual([d.id for d in one.decisions], [d.id for d in two.decisions])
        self.assertEqual(one.revision, two.revision)

    def test_class_without_a_site_is_reported(self):
        # a class that gets Bandana but whose use the scanner cannot reduce to a site is never left out of the plan
        plan = plan_of([global_read(line=10), pf.finding('acquire.locator', pf.BOARD_STORE, 1)])
        item = plan.site('code:{}/-'.format(pf.BOARD_STORE))
        self.assertIsNotNone(item)
        self.assertEqual((item.handling, item.rule, item.reason), ('report', 'custom-context', 'context-unresolved'))
        entry = next(e for e in plan.classes if e.name == pf.BOARD_STORE)
        self.assertTrue(entry.still_refers)
        self.assertFalse(entry.eligible_residue)
        # the manager bean looked up by name, with no call the scanner can see: an internal write route
        plan = plan_of([global_read(line=10), pf.finding('acquire.container', pf.BOARD_STORE, 1,
                                                         facts={'form': 'by-name'})])
        item = plan.site('code:{}/-'.format(pf.BOARD_STORE))
        self.assertEqual((item.rule, item.reason), ('internal-write-path', 'internal-write-path'))

    def test_several_reads_and_writes_are_one_site(self):
        plan = plan_of([global_read(line=10), global_read(line=20),
                        pf.write(pf.BOARD_SETTINGS, 30, GLOBAL, pf.key(TITLE))])
        data = [s for s in plan.all_sites() if s.kind == 'data']
        self.assertEqual(len(data), 1)
        self.assertEqual(len(data[0].reads), 2)
        self.assertEqual(len(data[0].writes), 1)
        self.assertIn('write', data[0].secondary)


class RuleTests(unittest.TestCase):
    """One small plan per public rule."""

    def primary(self, findings, site_id, **kw):
        return site(plan_of(findings, **kw), site_id).rule

    def test_global_simple(self):
        plan = plan_of([global_read()])
        item = site(plan, 'global:_GLOBAL/' + TITLE)
        self.assertEqual(item.rule, 'global-simple')
        self.assertEqual(item.destination.store, 'plugin-settings')
        self.assertEqual(item.destination.namespace, '_GLOBAL')
        self.assertEqual(item.destination.key, TITLE)
        self.assertEqual(item.copy.expected, 'STRING')
        self.assertEqual(item.copy.read_mode, 'exact-global')

    def test_space_simple_and_fallback_read(self):
        plan = plan_of([pf.read(pf.SPACE_SETTINGS, 5, SPACE, pf.key('s.k'))])
        item = site(plan, 'space:<space key>/s.k')
        self.assertEqual(item.rule, 'space-simple')
        self.assertIn('fallback-read', item.secondary)
        self.assertIn('global-simple', item.secondary)

    def test_supplied_space_key(self):
        ctx = pf.context('supplied-string', expression='spaceKey')
        plan = plan_of([pf.read(pf.SPACE_SETTINGS, 5, ctx, pf.key('s.k'))])
        item = site(plan, 'supplied-string:<supplied>/s.k')
        self.assertEqual(item.rule, 'supplied-space-key')
        self.assertIn('space-key-case', slugs(plan, item.id))

    def test_custom_context(self):
        for kind in ('named', 'no-parent'):
            plan = plan_of([pf.read(pf.BOARD_STORE, 5, pf.context(kind, 'boards'), pf.key('b.k'))])
            item = site(plan, '{}:boards/b.k'.format(kind))
            self.assertEqual(item.rule, 'custom-context')
            self.assertIn('context-string', slugs(plan, item.id))
            self.assertEqual(item.destination.namespace, 'boards')
        no_parent = plan_of([pf.read(pf.BOARD_STORE, 5, pf.context('no-parent', 'boards'), pf.key('b.k'))])
        self.assertNotIn('fallback-read', site(no_parent, 'no-parent:boards/b.k').secondary)

    def test_app_context_parent(self):
        def app(parent_null):
            return pf.read(pf.BOARD_STORE, 5, pf.context('app-class', 'layouts', app_class=pf.LAYOUT_CONTEXT,
                                                         parent_null=parent_null,
                                                         expression='new BoardLayoutContext()'), pf.key('b.k'))
        with pf.holds():
            no_parent = plan_of([app(True)])
            parented = plan_of([app(None)])
        self.assertNotIn('fallback-copy', slugs(no_parent, 'app-class:layouts/b.k'))
        self.assertIn('fallback-copy', slugs(parented, 'app-class:layouts/b.k'))
        self.assertIn('fallback-read', site(parented, 'app-class:layouts/b.k').secondary)

    def test_key_listing(self):
        plan = plan_of([pf.finding('read.keys', pf.BOARD_STORE, 5, ctx=pf.context('named', 'boards'),
                                   facts={'prefixFiltered': False, 'prefix': None})])
        item = site(plan, 'named:boards/<all keys>')
        self.assertEqual(item.rule, 'custom-context')
        self.assertIn('key-listing', item.secondary)
        self.assertIn('keys-enumeration', slugs(plan, item.id))
        global_listing = plan_of([pf.finding('read.keys', pf.BOARD_STORE, 5, ctx=GLOBAL)])
        self.assertEqual(site(global_listing, 'global:_GLOBAL/<all keys>').rule, 'key-listing')
        self.assertNotIn('key-prefix', slugs(global_listing, 'global:_GLOBAL/<all keys>'))

    def test_long_key(self):
        long_key = 'k' * 101
        self.assertEqual(self.primary([global_read(long_key)], 'global:_GLOBAL/' + long_key), 'long-key')
        runtime = pf.read(pf.BOARD_SETTINGS, 5, GLOBAL, pf.key(None, kind='runtime', prefix='board.'))
        plan = plan_of([runtime])
        self.assertEqual(site(plan, 'global:_GLOBAL/board.<runtime>').rule, 'long-key')
        self.assertIn('key-scheme', slugs(plan, 'global:_GLOBAL/board.<runtime>'))
        self.assertEqual(self.primary([global_read('k' * 100)], 'global:_GLOBAL/' + 'k' * 100), 'global-simple')

    def test_string_collection(self):
        for value_type in (catalog.STRING_LIST, catalog.STRING_MAP, catalog.STRING_SET, catalog.PROPERTIES,
                           'java.util.List', 'java.util.ArrayList<java.lang.String>'):
            plan = plan_of([global_read(value_type=value_type)])
            self.assertEqual(site(plan, 'global:_GLOBAL/' + TITLE).rule, 'string-collection', value_type)
        set_plan = plan_of([global_read(value_type=catalog.STRING_SET)])
        decision = set_plan.decision('collection-shape@global:_GLOBAL/' + TITLE)
        self.assertNotIn('copy-as-is', decision.options)
        # plugin settings return every Map as a HashMap: an ordered map is not offered copy-as-is
        # (HoldTests.test_ordered_map_is_not_offered_copy_as_is)
        ordered = plan_of([global_read(value_type='java.util.LinkedHashMap<java.lang.String,java.lang.String>')])
        self.assertNotIn('copy-as-is', ordered.decision('collection-shape@global:_GLOBAL/' + TITLE).options)
        raw_map = plan_of([global_read(value_type='java.util.Map')])
        self.assertIn('copy-as-is', raw_map.decision('collection-shape@global:_GLOBAL/' + TITLE).options)
        list_plan = plan_of([global_read(value_type=catalog.STRING_LIST)])
        self.assertNotIn('collection-shape', slugs(list_plan, 'global:_GLOBAL/' + TITLE))

    def test_structured_data_is_report(self):
        plan = plan_of([global_read(value_type='java.util.List<java.lang.Integer>')])
        item = site(plan, 'global:_GLOBAL/' + TITLE)
        self.assertEqual(item.rule, 'structured-data')
        self.assertEqual(item.handling, 'report')
        self.assertIn('large-or-growing', slugs(plan, item.id))

    def test_unsupported_value_and_xstream_class(self):
        plan = plan_of([global_read(value_type='java.util.Date')])
        self.assertEqual(site(plan, 'global:_GLOBAL/' + TITLE).rule, 'unsupported-value')
        self.assertIn('value-format', slugs(plan, 'global:_GLOBAL/' + TITLE))
        unknown = plan_of([global_read(value_type=None)])
        self.assertEqual(site(unknown, 'global:_GLOBAL/' + TITLE).rule, 'unsupported-value')
        app = plan_of([global_read(value_type=pf.LAYOUT)], source_classes=[pf.source_class(pf.LAYOUT)])
        item = site(app, 'global:_GLOBAL/' + TITLE)
        self.assertEqual(item.rule, 'xstream-class')
        decision = app.decision('value-format@' + item.id)
        self.assertIsNone(decision.default)
        self.assertTrue(decision.blocking)

    def test_confluence_owned_key(self):
        owned = 'atlassian.confluence.colour.scheme'
        plan = plan_of([global_read(owned)])
        item = site(plan, 'global:_GLOBAL/' + owned)
        self.assertEqual(item.rule, 'confluence-owned-key')
        self.assertEqual(item.handling, 'report')
        self.assertEqual(item.reason, 'confluence-owned-key')
        self.assertEqual(item.destination.store, 'owning-api')
        self.assertEqual(item.destination.owner, 'ColourSchemeManager')

    def test_plugin_settings_prefix_is_settings_manager(self):
        prefixed = 'plugin.settings.com.example.teamboard'
        plan = plan_of([global_read(prefixed), pf.finding('key.confluence-owned', pf.BOARD_SETTINGS, 10,
                                                          facts={'ownedKey': prefixed, 'prefix': True})])
        item = site(plan, 'global:_GLOBAL/' + prefixed)
        self.assertEqual(item.rule, 'settings-manager')
        self.assertNotEqual(item.handling, 'report')

    def test_settings_manager(self):
        plan = plan_of([pf.finding('legacy.settings-manager', pf.BOARD_SETTINGS, 5, k=pf.key(pf.PLUGIN_KEY),
                                   facts={'method': 'getPluginSettings'})])
        item = site(plan, 'settings-manager:_GLOBAL/plugin.settings.' + pf.PLUGIN_KEY)
        self.assertEqual(item.rule, 'settings-manager')
        self.assertIn('value-format', slugs(plan, item.id))

    def test_per_user(self):
        plan = plan_of([pf.read(pf.BOARD_SETTINGS, 5, GLOBAL, pf.key(None, kind='runtime', prefix='u.',
                                                                     user_derived=True))])
        item = site(plan, 'global:_GLOBAL/u.<runtime>')
        self.assertEqual(item.rule, 'per-user')
        self.assertEqual(item.handling, 'report')
        self.assertIn('per-user-store', slugs(plan, item.id))

    def test_secret_and_plain_answer(self):
        findings = [global_read('board.apitoken'), pf.finding('secret.hint', pf.BOARD_SETTINGS, 10,
                                                              facts={'word': 'token'})]
        plan = plan_of(findings)
        item = site(plan, 'global:_GLOBAL/board.apitoken')
        self.assertEqual(item.rule, 'secret')
        self.assertEqual(item.handling, 'report')
        answered = plan_of(findings, answers={'secret@' + item.id: answer('plugin-settings-plain')})
        moved = site(answered, item.id)
        self.assertEqual(moved.rule, 'global-simple')
        self.assertNotEqual(moved.handling, 'report')

    def test_internal_api_sql_and_write_path(self):
        plan = plan_of([
            pf.finding('type.internal', pf.REPORTING, 3, facts={'type': 'com.atlassian.bandana.impl.X'}),
            pf.finding('sql.bandana', pf.BOARD_STORE, 4),
            pf.finding('write.set', pf.BOARD_SETTINGS, 5, symbol='com.atlassian.bandana.DefaultBandanaManager#setValue',
                       ctx=GLOBAL, k=pf.key('k'), value_type=catalog.STRING),
        ])
        reporting = site(plan, 'code:' + pf.REPORTING + '/-')
        self.assertEqual((reporting.rule, reporting.reason, reporting.handling),
                         ('internal-api-or-sql', 'internal-api', 'report'))
        store = site(plan, 'code:' + pf.BOARD_STORE + '/-')
        self.assertEqual((store.rule, store.reason), ('internal-api-or-sql', 'sql'))
        writer = site(plan, 'code:' + pf.BOARD_SETTINGS + '/-')
        self.assertEqual((writer.rule, writer.reason), ('internal-write-path', 'internal-write-path'))

    def test_public_write_with_unresolved_context(self):
        unknown = pf.context('unknown', expression='pick(spaceKey)')
        plan = plan_of([pf.finding('write.set', pf.BOARD_SETTINGS, 5, symbol=catalog.BANDANA_MANAGER + '#setValue',
                                   ctx=unknown, k=pf.key('k'), value_type=catalog.STRING)])
        writer = site(plan, 'code:' + pf.BOARD_SETTINGS + '/-')
        self.assertEqual((writer.rule, writer.reason, writer.handling),
                         ('custom-context', 'context-unresolved', 'report'))

    def test_direct_xstream(self):
        plan = plan_of([global_read(), pf.finding('xstream.direct', pf.REPORTING, 3,
                                                  facts={'type': 'com.thoughtworks.xstream.XStream'})])
        item = site(plan, 'code:' + pf.REPORTING + '/-')
        self.assertEqual((item.rule, item.reason), ('direct-xstream', 'direct-xstream'))

    def test_bandana_type_no_data(self):
        plan = plan_of([pf.finding('type.record', pf.RECORD_USAGE, 3, facts={'persisted': False}),
                        pf.finding('type.serializer', pf.LAYOUT, 3, implements_bandana=True,
                                   facts={'usedDirectly': True, 'codecCalls': {}})])
        for name in (pf.RECORD_USAGE, pf.LAYOUT):
            item = site(plan, 'code:' + name + '/-')
            self.assertEqual(item.rule, 'bandana-type-no-data')
            self.assertEqual(item.handling, 'transform')
            self.assertTrue(item.apply_now)
            self.assertEqual(item.held_by, [])
        persisted = plan_of([pf.finding('type.record', pf.RECORD_USAGE, 3, facts={'persisted': True})])
        self.assertEqual(site(persisted, 'code:' + pf.RECORD_USAGE + '/-').handling, 'report')

    def test_direct_serializer_user_is_changed_with_the_serializer(self):
        # a class that names only the serializer type is changed with the serializer's code-only site
        caller = pf.finding('jar.class-ref', None, 0, file='app.jar!/com/example/teamboard/LayoutText.class',
                            language='class', facts={'refs': [catalog.BANDANA_SERIALIZER]})
        plan = plan_of([pf.finding('type.serializer', pf.LAYOUT, 3, implements_bandana=True,
                                   facts={'usedDirectly': True, 'codecCalls': {}}), caller])
        self.assertIsNone(plan.site('code:com.example.teamboard.LayoutText/-'))
        entry = next(e for e in plan.classes if e.name == 'com.example.teamboard.LayoutText')
        self.assertEqual(entry.sites, ['code:' + pf.LAYOUT + '/-'])
        self.assertFalse(entry.still_refers)
        other = pf.finding('jar.class-ref', None, 0, file='app.jar!/com/example/teamboard/LayoutText.class',
                           language='class', facts={'refs': [catalog.BANDANA_MANAGER]})
        plan = plan_of([pf.finding('type.serializer', pf.LAYOUT, 3, implements_bandana=True,
                                   facts={'usedDirectly': True, 'codecCalls': {}}), other])
        self.assertEqual(plan.site('code:com.example.teamboard.LayoutText/-').reason, 'context-unresolved')

    def test_existing_new_store(self):
        same = pf.finding('store.same-site', pf.BOARD_SETTINGS, 70, ctx=GLOBAL, k=pf.key(TITLE),
                          facts={'operation': 'put'})
        plan = plan_of([global_read(), same])
        item = site(plan, 'global:_GLOBAL/' + TITLE)
        self.assertIn('existing-new-store', item.secondary)
        self.assertIn('existing-new-store', slugs(plan, item.id))
        self.assertIn('shape-change', slugs(plan, item.id))

    def test_acquisition_secondary(self):
        plan = plan_of([global_read(), pf.acquisition(pf.BOARD_SETTINGS, 4)])
        self.assertIn('acquisition', site(plan, 'global:_GLOBAL/' + TITLE).secondary)

    def test_oversize_value_never_assigned(self):
        plan = pf.sample_plan('all-shapes')
        self.assertFalse(any(s.rule == 'oversize-value' or 'oversize-value' in s.secondary
                             for s in plan.all_sites()))

    def test_empty_value(self):
        plan = plan_of([pf.write(pf.BOARD_SETTINGS, 5, GLOBAL, pf.key(TITLE), literal_write='empty')])
        item = site(plan, 'global:_GLOBAL/' + TITLE)
        self.assertIn('empty-value', slugs(plan, item.id))
        self.assertIn('empty-string-write', item.warnings)

    def test_empty_value_for_a_space_write_with_a_fallback_read(self):
        # a space may store "" to override the global value; the conversion copies no empty value, and the two-step
        # read then returns the global value: the write gets the decision even when its value is not a literal
        findings = [pf.read(pf.BOARD_SETTINGS, 10, SPACE, pf.key('s.k')),
                    pf.write(pf.BOARD_SETTINGS, 20, SPACE, pf.key('s.k'))]
        plan = plan_of(findings)
        item = site(plan, 'space:<space key>/s.k')
        self.assertIn('fallback-read', item.secondary)
        self.assertIn('empty-value', slugs(plan, item.id))
        # a global write has no fallback read, and a Boolean cannot be empty
        self.assertNotIn('empty-value', slugs(plan_of([global_read(), pf.write(pf.BOARD_SETTINGS, 20, GLOBAL,
                                                                                pf.key(TITLE))]),
                                              'global:_GLOBAL/' + TITLE))
        typed = plan_of([pf.read(pf.BOARD_SETTINGS, 10, SPACE, pf.key('s.b'), value_type=catalog.BOOLEAN),
                         pf.write(pf.BOARD_SETTINGS, 20, SPACE, pf.key('s.b'), value_type=catalog.BOOLEAN)])
        self.assertNotIn('empty-value', slugs(typed, 'space:<space key>/s.b'))


class HoldTests(unittest.TestCase):
    def test_generated_task_is_not_held(self):
        # the conversion task is generated in this version: generation is available under the shipped holds, and
        # a global data site carries no hold of its own
        self.assertNotIn('generated-task', catalog.HOLD_NAMES)
        plan = plan_of([global_read()])
        self.assertTrue(plan.generation.available)
        self.assertEqual(plan.generation.held_by, [])
        self.assertNotIn('generated-task', plan.holds)
        item = site(plan, 'global:_GLOBAL/' + TITLE)
        self.assertEqual(item.held_by, [])
        self.assertEqual(classify.site_holds(item), [])
        # the held defaults still keep the site from changing until key-prefix and release-mode are answered
        self.assertFalse(item.covered_by_task)
        self.assertFalse(item.apply_now)
        answered = plan_of([global_read()], answers={'key-prefix@global:_GLOBAL/' + TITLE: answer('keep'),
                                                     'release-mode@module': answer('bridge')})
        done = site(answered, 'global:_GLOBAL/' + TITLE)
        self.assertEqual((done.handling, done.covered_by_task, done.apply_now), ('transform', True, True))
        self.assertIsNotNone(answered.task)

    def test_a_copied_site_changes_only_once_the_release_mode_is_set(self):
        # generate refuses while the release mode is open (plan-status), so a site the task would copy is not applyNow
        # until then; a code-only site is not affected
        findings = [global_read(), pf.finding('type.record', pf.BOARD_SETTINGS, 30)]
        key_prefix = 'key-prefix@global:_GLOBAL/' + TITLE
        waiting = plan_of(findings, answers={key_prefix: answer('keep')})
        self.assertIsNone(waiting.release_mode.value)
        item = site(waiting, 'global:_GLOBAL/' + TITLE)
        self.assertEqual((item.covered_by_task, item.apply_now), (True, False))
        set_mode = plan_of(findings, answers={key_prefix: answer('keep'), 'release-mode@module': answer('split')})
        self.assertEqual(set_mode.release_mode.value, 'split')
        self.assertTrue(site(set_mode, 'global:_GLOBAL/' + TITLE).apply_now)
        code_sites = [s for s in waiting.sites if s.kind == 'code']
        for code_site in code_sites:
            self.assertEqual(code_site.apply_now, site(set_mode, code_site.id).apply_now)

    def test_everything_lifted_makes_global_string_apply_now(self):
        with pf.holds():
            plan = plan_of([global_read(), pf.acquisition(pf.BOARD_SETTINGS, 4)])
        item = site(plan, 'global:_GLOBAL/' + TITLE)
        self.assertEqual(item.handling, 'transform')
        self.assertTrue(item.covered_by_task)
        self.assertTrue(item.apply_now)
        self.assertEqual(plan.release_mode.value, 'bridge')
        self.assertEqual(plan.release_mode.source, 'default')
        self.assertIsNotNone(plan.task)
        self.assertEqual(plan.task.registration, 'spring-scanner')
        entry = next(c for c in plan.classes if c.name == pf.BOARD_SETTINGS)
        self.assertTrue(entry.all_resolved)
        self.assertFalse(entry.keeps_acquisition)
        self.assertFalse(entry.still_refers)

    def test_today_global_string_waits(self):
        plan = plan_of([global_read()])
        item = site(plan, 'global:_GLOBAL/' + TITLE)
        self.assertEqual(item.handling, 'transform-after-decision')
        self.assertFalse(item.covered_by_task)
        self.assertFalse(item.apply_now)
        decision = plan.decision('key-prefix@' + item.id)
        self.assertEqual((decision.default, decision.default_held_by, decision.blocking),
                         (None, 'default-key-prefix', True))
        self.assertIsNone(plan.task)
        self.assertIsNone(plan.release_mode.value)
        release = plan.decision('release-mode@module')
        self.assertEqual(release.default_held_by, 'default-release-mode')
        self.assertEqual(plan.holds, sorted(catalog.HOLD_NAMES))

    def test_default_key_prefix(self):
        with pf.holds(*pf.all_holds_except('default-key-prefix')):
            plan = plan_of([global_read()])
        decision = plan.decision('key-prefix@global:_GLOBAL/' + TITLE)
        self.assertEqual((decision.state, decision.default, decision.blocking), ('defaulted', 'keep', False))
        self.assertEqual(decision.answer.source, 'default')

    def test_space_copy(self):
        findings = [pf.read(pf.SPACE_SETTINGS, 5, SPACE, pf.key('s.k'))]
        held_plan = plan_of(findings)
        item = site(held_plan, 'space:<space key>/s.k')
        self.assertIn('space-copy', item.held_by)
        self.assertIn('fallback-copy', slugs(held_plan, item.id))
        self.assertEqual(item.handling, 'transform-after-decision')
        destination = held_plan.decision('space-destination@' + item.id)
        self.assertIn(destination.default_held_by, ('default-space-destination', 'space-copy'))
        with pf.holds():
            free = plan_of(findings)
        item = site(free, 'space:<space key>/s.k')
        self.assertNotIn('fallback-copy', slugs(free, item.id))
        self.assertEqual(free.decision('space-destination@' + item.id).default, 'space-key-namespace')
        self.assertTrue(item.copy.space_loop)
        self.assertIn('space-loop', item.warnings)
        self.assertTrue(item.apply_now)

    def test_named_context_copy(self):
        findings = [pf.read(pf.BOARD_STORE, 5, pf.context('named', 'boards'), pf.key('b.k'))]
        held_plan = plan_of(findings)
        item = site(held_plan, 'named:boards/b.k')
        self.assertIn('named-context-copy', item.held_by)
        self.assertIn('fallback-copy', slugs(held_plan, item.id))
        answered = plan_of(findings, answers={'context-string@named:boards/b.k': answer('same-context-string')})
        decision = answered.decision('context-string@named:boards/b.k')
        self.assertEqual(decision.state, 'answered')
        self.assertIn('named-context-copy', decision.held_by)
        self.assertEqual(site(answered, item.id).handling, 'transform-after-decision')
        with pf.holds():
            free = plan_of(findings, answers={'context-string@named:boards/b.k': answer('same-context-string')})
        self.assertNotIn('fallback-copy', slugs(free, item.id))
        self.assertTrue(site(free, item.id).apply_now)
        self.assertEqual(site(free, item.id).copy.read_mode, 'own')

    def test_typed_values(self):
        # typed values are no longer held: with the default holds a Boolean, Integer, Long or Map<String,String>
        # global site raises no typed-carry decision and has no hold (a Map: test_map_is_copied)
        self.assertNotIn('typed-values', catalog.HOLD_NAMES)
        for value_type, expected in ((catalog.BOOLEAN, 'BOOLEAN'), (catalog.INTEGER, 'INTEGER'),
                                     (catalog.LONG, 'LONG'), (catalog.STRING_MAP, 'STRING_MAP')):
            with self.subTest(value_type=value_type):
                findings = [global_read(value_type=value_type)]
                held_plan = plan_of(findings)
                item = site(held_plan, 'global:_GLOBAL/' + TITLE)
                self.assertNotIn('typed-values', item.held_by)
                self.assertNotIn('typed-values', classify.site_holds(item))
                self.assertEqual(classify.site_holds(item), [])
                self.assertNotIn('typed-carry', slugs(held_plan, item.id))
                self.assertIsNone(held_plan.decision('typed-carry@' + item.id))
                self.assertNotIn('typed-values', held_plan.holds)
                with pf.holds():
                    free = plan_of(findings)
                self.assertNotIn('typed-carry', slugs(free, item.id))
                self.assertEqual(site(free, item.id).copy.expected, expected)

    def test_map_is_copied(self):
        # with the shipped holds a global Map<String,String> site, and a raw or wildcard Map answered copy-as-is, is
        # covered by the generated task as STRING_MAP once release-mode and key-prefix are answered; it is held by
        # nothing, and map-copy is not a hold
        site_id = 'global:_GLOBAL/' + TITLE
        answers = {'key-prefix@' + site_id: answer('keep'), 'release-mode@module': answer('bridge')}
        as_is = dict(answers, **{'collection-shape@' + site_id: answer('copy-as-is')})
        for value_type, plan_answers in ((catalog.STRING_MAP, answers),
                                         ('java.util.HashMap<java.lang.String,java.lang.String>', answers),
                                         ('java.util.Map', as_is), ('java.util.HashMap', as_is),
                                         ('java.util.Map<?,?>', as_is),
                                         ('java.util.Map<java.lang.String,?>', as_is)):
            with self.subTest(value_type=value_type):
                plan = plan_of([global_read(value_type=value_type)], answers=plan_answers)
                item = site(plan, site_id)
                self.assertEqual(item.held_by, [])
                self.assertEqual(classify.site_holds(item), [])
                self.assertNotIn('map-copy', plan.holds)
                self.assertTrue(item.covered_by_task)
                self.assertTrue(item.apply_now)
                self.assertEqual(item.handling, 'transform')
                self.assertEqual(item.copy.expected, 'STRING_MAP')
                self.assertEqual((item.copy.read_context, item.copy.target_namespace, item.copy.target_key),
                                 ('_GLOBAL', '_GLOBAL', TITLE))
                self.assertIsNotNone(plan.task)
        # Map<String,String> needs no collection-shape decision; a raw or wildcard Map does, and with it open there
        # is no copy
        self.assertNotIn('collection-shape', slugs(plan_of([global_read(value_type=catalog.STRING_MAP)]), site_id))
        for value_type in ('java.util.Map', 'java.util.Map<?,?>'):
            with self.subTest(open_shape=value_type):
                plan = plan_of([global_read(value_type=value_type)], answers=answers)
                item = site(plan, site_id)
                self.assertIn('collection-shape', slugs(plan, site_id))
                self.assertFalse(item.covered_by_task)
                self.assertTrue(item.copy is None or item.copy.expected is None)
        # a Map with a non-String value type is structured data, reported and never copied as STRING_MAP
        item = site(plan_of([global_read(value_type='java.util.Map<java.lang.String,java.lang.Integer>')],
                            answers=as_is), site_id)
        self.assertEqual(item.rule, 'structured-data')
        self.assertFalse(item.covered_by_task)
        self.assertTrue(item.copy is None or item.copy.expected != 'STRING_MAP')

    def test_ordered_map_is_not_offered_copy_as_is(self):
        # plugin settings return a Map as a java.util.HashMap: a LinkedHashMap, TreeMap or SortedMap site is offered
        # convert or report-only, a copy-as-is answer to it is refused and the site is not covered
        site_id = 'global:_GLOBAL/' + TITLE
        answers = {'key-prefix@' + site_id: answer('keep'), 'release-mode@module': answer('bridge'),
                   'collection-shape@' + site_id: answer('copy-as-is')}
        for base in ('java.util.LinkedHashMap', 'java.util.TreeMap', 'java.util.SortedMap'):
            for value_type in (base + '<java.lang.String,java.lang.String>', base):
                with self.subTest(value_type=value_type):
                    plan = plan_of([global_read(value_type=value_type)], answers=answers)
                    decision = plan.decision('collection-shape@' + site_id)
                    self.assertEqual(decision.options, ['convert', 'report-only'])
                    self.assertNotEqual(decision.state, 'answered')
                    item = site(plan, site_id)
                    self.assertFalse(item.covered_by_task)
                    self.assertTrue(item.copy is None or item.copy.expected is None)
        # an ordered List keeps copy-as-is (plugin settings keep a List's order)
        listed = plan_of([global_read(value_type='java.util.LinkedList<java.lang.String>')])
        self.assertNotIn('collection-shape', slugs(listed, site_id))

    def test_typed_carry_answer_recorded_under_the_held_version(self):
        # an answer to typed-carry that a plan made while typed-values was held is listed as stale and not applied
        findings = [global_read(value_type=catalog.BOOLEAN)]
        site_id = 'global:_GLOBAL/' + TITLE
        for option in ('carry-typed', 'report-only'):
            with self.subTest(option=option):
                plan = plan_of(findings, answers={'typed-carry@' + site_id: answer(option)})
                self.assertEqual({i.id: i.reason for i in plan.invalid_answers}, {'typed-carry@' + site_id: 'stale'})
                self.assertIsNone(plan.decision('typed-carry@' + site_id))
                plain = plan_of(findings)
                self.assertEqual(site(plan, site_id).handling, site(plain, site_id).handling)
                self.assertEqual(site(plan, site_id).held_by, site(plain, site_id).held_by)
                with pf.holds():
                    free = plan_of(findings, answers={'typed-carry@' + site_id: answer(option)})
                self.assertEqual({i.id: i.reason for i in free.invalid_answers}, {'typed-carry@' + site_id: 'stale'})
                self.assertTrue(site(free, site_id).apply_now)
                self.assertEqual(site(free, site_id).copy.expected, 'BOOLEAN')

    def test_key_listing_api(self):
        # key listing is no longer held: with the default holds a list-keys answer has no hold of its own, and
        # neither has the site
        findings = [pf.finding('read.keys', pf.BOARD_STORE, 5, ctx=GLOBAL)]
        held_plan = plan_of(findings, answers={'keys-enumeration@global:_GLOBAL/<all keys>': answer('list-keys')})
        item = site(held_plan, 'global:_GLOBAL/<all keys>')
        self.assertNotIn('key-listing-api', item.held_by)
        self.assertNotIn('key-listing-api', classify.site_holds(item))
        self.assertEqual(classify.site_holds(item), [])
        decision = held_plan.decision('keys-enumeration@' + item.id)
        self.assertEqual(decision.held_by, [])
        self.assertEqual(decision.state, 'answered')
        self.assertNotIn('key-listing-api', held_plan.holds)
        with pf.holds():
            free = plan_of(findings, answers={'keys-enumeration@global:_GLOBAL/<all keys>': answer('list-keys')})
        self.assertEqual(free.decision('keys-enumeration@' + item.id).held_by, [])

    def test_xml_registration(self):
        # registration without Spring Scanner is no longer held: xml is the documented default for such a build
        build = pf.build_facts(spring_scanner=False, spring_xml_files=['src/main/resources/META-INF/spring/c.xml'])
        self.assertNotIn('xml-registration', catalog.HOLD_NAMES)
        with pf.holds():
            plan = plan_of([global_read()], build=build)
        registration = plan.decision('task-registration@module')
        self.assertEqual((registration.default, registration.default_held_by), ('xml', None))
        self.assertEqual(registration.held_by, [])
        self.assertIsNotNone(plan.task)
        self.assertEqual(plan.task.registration, 'xml')
        self.assertEqual(plan.task.spring_xml, 'src/main/resources/META-INF/spring/c.xml')
        self.assertEqual(site(plan, 'global:_GLOBAL/' + TITLE).held_by, [])
        with pf.holds():
            answered = plan_of([global_read()], build=build, answers={'task-registration@module': answer('xml')})
        decision = answered.decision('task-registration@module')
        self.assertEqual((decision.state, decision.held_by), ('answered', []))
        self.assertEqual(answered.task.registration, 'xml')
        self.assertEqual(site(answered, 'global:_GLOBAL/' + TITLE).held_by, [])
        with pf.holds():
            free = plan_of([global_read()], build=build)
        self.assertEqual(free.task.registration, 'xml')
        self.assertTrue(site(free, 'global:_GLOBAL/' + TITLE).covered_by_task)

    def test_default_app_codec(self):
        findings = [
            pf.read(pf.BOARD_STORE, 5, pf.context('app-class', 'layouts', app_class=pf.LAYOUT_CONTEXT,
                                                  parent_null=True, expression='new BoardLayoutContext()'),
                    pf.key('b.layout'), pf.LAYOUT),
            pf.finding('type.context-impl', pf.LAYOUT_CONTEXT, 3, implements_bandana=True,
                       facts={'serializerFactory': True, 'parentNull': True, 'contextKey': None}),
            pf.finding('type.serializer', pf.PACKAGE + '.BoardLayoutSerializer', 3, implements_bandana=True,
                       facts={'usedDirectly': False, 'codecCalls': {'serialize': [pf.LAYOUT + '#toText'],
                                                                   'deserialize': [pf.LAYOUT + '#parse']}}),
        ]
        classes = [pf.source_class(pf.LAYOUT)]
        held_plan = plan_of(findings, source_classes=classes)
        decision = held_plan.decision('value-format@app-class:layouts/b.layout')
        self.assertEqual((decision.default, decision.default_held_by), (None, 'default-app-codec'))
        with pf.holds():
            free = plan_of(findings, source_classes=classes,
                           answers={'context-string@app-class:layouts/b.layout': answer('same-context-string')})
        decision = free.decision('value-format@app-class:layouts/b.layout')
        self.assertEqual((decision.state, decision.default), ('defaulted', 'app-codec'))
        item = site(free, 'app-class:layouts/b.layout')
        self.assertEqual(item.copy.expected, 'CONVERTED')
        self.assertEqual(item.copy.codec, {'type': pf.LAYOUT, 'encode': pf.LAYOUT + '#toText',
                                           'decode': pf.LAYOUT + '#parse'})
        self.assertEqual(item.copy.app_context['construction'], 'new {}()'.format(pf.LAYOUT_CONTEXT))
        self.assertIn(pf.LAYOUT_CONTEXT, free.quarantine.existing_classes)
        self.assertIn(pf.PACKAGE + '.BoardLayoutSerializer', free.quarantine.classes)


class AnswerTests(unittest.TestCase):
    def test_stale_and_invalid_answers(self):
        findings = [global_read(value_type='java.util.Date')]
        site_id = 'global:_GLOBAL/' + TITLE
        answers = {
            'value-format@global:_GLOBAL/gone': answer('app-codec', encode='a.B#c', decode='a.B#d'),
            'value-format@' + site_id: answer('app-codec'),
            'key-prefix@' + site_id: answer('rename-it'),
            'release-mode@module': answer('bridge', source='default'),
        }
        plan = plan_of(findings, answers=answers)
        reasons = {item.id: item.reason for item in plan.invalid_answers}
        self.assertEqual(reasons['value-format@global:_GLOBAL/gone'], 'stale')
        self.assertEqual(reasons['value-format@' + site_id], 'missing-param')
        self.assertEqual(reasons['key-prefix@' + site_id], 'unknown-option')
        self.assertEqual(reasons['release-mode@module'], 'default-not-documented')
        self.assertTrue(plan.decision('value-format@' + site_id).blocking)
        self.assertIsNone(plan.site('global:_GLOBAL/gone'))

    def test_retire_source(self):
        build = pf.build_facts()
        plan = plan_of([global_read()], build=build, later_11_only=True,
                       answers={'retire@module': answer('confirmed-published', source='default')})
        self.assertEqual({i.id: i.reason for i in plan.invalid_answers}['retire@module'], 'source-not-allowed')
        self.assertEqual((plan.release_mode.value, plan.release_mode.source), ('split', 'caller'))

    def test_report_only_answer(self):
        plan = plan_of([global_read(value_type='java.util.Date')],
                       answers={'value-format@global:_GLOBAL/' + TITLE: answer('report-only')})
        item = site(plan, 'global:_GLOBAL/' + TITLE)
        self.assertEqual((item.handling, item.reason), ('report', 'answered-report-only'))
        self.assertIn(item, plan.reports)

    def test_space_properties_report_only(self):
        with pf.holds():
            plan = plan_of([pf.read(pf.SPACE_SETTINGS, 5, SPACE, pf.key('s.k'))],
                           answers={'space-destination@space:<space key>/s.k': answer('space-properties')})
        item = site(plan, 'space:<space key>/s.k')
        self.assertEqual((item.handling, item.reason), ('report', 'space-properties-report-only'))
        self.assertEqual(item.destination.store, 'space-properties')

    def test_key_prefix_answer_changes_destination(self):
        with pf.holds():
            plan = plan_of([global_read()], answers={'key-prefix@global:_GLOBAL/' + TITLE:
                                                    answer('prefix', prefix='teamboard:')})
        item = site(plan, 'global:_GLOBAL/' + TITLE)
        self.assertEqual(item.destination.key, 'teamboard:' + TITLE)
        self.assertEqual(item.copy.target_key, 'teamboard:' + TITLE)
        self.assertEqual(item.copy.source_key, TITLE)

    def test_converting_answer_raises_shape_change(self):
        findings = [global_read(value_type=catalog.STRING_SET)]
        plan = plan_of(findings, answers={'collection-shape@global:_GLOBAL/' + TITLE:
                                          answer('convert', encode='a.Codec#write', decode='a.Codec#read')})
        self.assertIn('shape-change', slugs(plan, 'global:_GLOBAL/' + TITLE))

    def test_decision_order_and_revision(self):
        findings = [pf.read(pf.SPACE_SETTINGS, 5, SPACE, pf.key('s.k')), global_read(line=3)]
        plan = plan_of(findings)
        modules = [d for d in plan.decisions if d.scope == 'module']
        self.assertEqual([d.display for d in plan.decisions], list(range(1, len(plan.decisions) + 1)))
        self.assertEqual(plan.decisions[:len(modules)], modules)
        order = {name: i for i, name in enumerate(catalog.SLUG_ORDER)}
        site_decisions = plan.decisions[len(modules):]
        self.assertTrue(site_decisions[0].site.startswith('global:'), 'BoardSettings.java sorts first')
        firsts = [d for d in site_decisions if d.site == site_decisions[0].site]
        self.assertEqual([order[d.slug] for d in firsts], sorted(order[d.slug] for d in firsts))
        self.assertEqual(plan.revision, catalog.plan_revision([d.id for d in plan.decisions]))
        held_answer = plan_of(findings, answers={'space-destination@space:<space key>/s.k':
                                                 answer('space-key-namespace')})
        self.assertEqual(held_answer.revision, plan.revision, 'an answer that changes no decision keeps the revision')
        moved = plan_of(findings, answers={'key-prefix@global:_GLOBAL/' + TITLE: answer('keep')})
        self.assertIn('task-registration@module', [d.id for d in moved.decisions])
        self.assertNotEqual(moved.revision, plan.revision, 'a new decision gives a new revision')


class StatusTests(unittest.TestCase):
    def status(self, findings, **kw):
        plan = plan_of(findings, **kw)
        return plan.status, plan.status_reasons

    def test_no_findings(self):
        self.assertEqual(self.status([], jars=[pf.jar_facts()]), ('not-applicable', ['no-findings-jar-scanned']))
        self.assertEqual(self.status([]), ('uncertain', ['jar-not-scanned']))
        self.assertEqual(self.status([pf.finding('bamboo.signal', pf.BOARD_STORE, 3)]),
                         ('not-applicable', ['bamboo-only']))
        test_only = [global_read(scope='test', file='src/test/java/com/example/teamboard/BoardSettingsTest.java')]
        self.assertEqual(self.status(test_only, jars=[pf.jar_facts()]),
                         ('not-applicable', ['no-findings-jar-scanned']))

    def test_test_scope_site_dropped(self):
        test_file = 'src/test/java/com/example/teamboard/BoardSettingsTest.java'
        scan = pf.scan_result([global_read(), global_read('test.only', scope='test', file=test_file)])
        plan = classify.build_plan(scan)
        self.assertIsNone(plan.site('global:_GLOBAL/test.only'))
        self.assertIn('global:_GLOBAL/test.only', classify.sites_only_in_tests(scan))
        self.assertIn(('test-scope-only', test_file + ':10'), classify.module_warnings(scan))

    def test_incomplete(self):
        self.assertEqual(self.status([global_read()], complete=False), ('uncertain', ['scan-incomplete']))

    def test_applicable(self):
        self.assertEqual(self.status([global_read()]), ('applicable', ['bandana-findings']))

    def test_transformer(self):
        plan = plan_of([global_read()], build=pf.build_facts(transformer_required=True,
                                                             transformer_reasons=['component']))
        self.assertEqual((plan.status, plan.status_reasons), ('blocked', ['transformer-required']))
        self.assertEqual(plan.dependencies, ['transformerless-plugin-conversion'])

    def test_no_osgi_instructions_plan_blocked(self):
        # build facts read from a POM with an empty <instructions/> block or with no <instructions> element: the
        # jar would have no plugin key and no Bandana import, so the plan needs the transformerless conversion
        amps = ('<plugin><groupId>com.atlassian.maven.plugins</groupId>'
                '<artifactId>confluence-maven-plugin</artifactId><configuration>{}</configuration></plugin>')
        pom = ('<?xml version="1.0" encoding="UTF-8"?>\n<project xmlns="http://maven.apache.org/POM/4.0.0">'
               '<modelVersion>4.0.0</modelVersion><groupId>com.example</groupId><artifactId>teamboard</artifactId>'
               '<version>1.0.0</version><properties><confluence.version>10.2.15</confluence.version>'
               '<maven.compiler.release>21</maven.compiler.release></properties>'
               '<build><plugins>{}</plugins></build></project>\n')
        for label, configuration in (('empty', '<instructions/>'), ('missing', '')):
            with self.subTest(instructions=label):
                with tempfile.TemporaryDirectory(prefix='bandana-test-') as tmp:
                    root = Path(tmp)
                    (root / 'pom.xml').write_text(pom.format(amps.format(configuration)), encoding='utf-8')
                    facts, _findings = build_files.build_facts([build_files.read_pom(root / 'pom.xml', root)],
                                                               [], [], [], [])
                self.assertEqual(facts.transformer_reasons, ['no-plugin-key'])
                self.assertEqual({i.resolution for i in facts.bandana_imports}, {'absent'})
                plan = plan_of([global_read()], build=facts)
                self.assertEqual((plan.status, plan.status_reasons), ('blocked', ['transformer-required']))
                self.assertEqual(plan.dependencies, ['transformerless-plugin-conversion'])

    def test_apply_now_needs_an_applicable_plan(self):
        # a code-only site is changed in this run only when the whole plan is applicable
        record = pf.finding('type.record', pf.RECORD_USAGE, 3, facts={'persisted': False})
        code_id = 'code:' + pf.RECORD_USAGE + '/-'
        kotlin = global_read(language='kotlin', file='src/main/kotlin/com/example/teamboard/BoardSettings.kt')
        cases = [
            ('blocked', ['transformer-required'], dict(build=pf.build_facts(
                transformer_required=True, transformer_reasons=['component']))),
            ('uncertain', ['scan-incomplete'], dict(complete=False)),
            ('uncertain', ['lexical-only-without-jar'], dict(extra=[kotlin])),
        ]
        for status, reasons, kw in cases:
            with self.subTest(status=status, reasons=reasons):
                extra = kw.pop('extra', [])
                plan = plan_of([record] + extra, **kw)
                self.assertEqual((plan.status, plan.status_reasons), (status, reasons))
                item = site(plan, code_id)
                self.assertEqual((item.kind, item.handling), ('code', 'transform'))
                self.assertFalse(item.apply_now)
                self.assertFalse(any(s.apply_now for s in plan.all_sites()))
        plan = plan_of([record])
        self.assertEqual(plan.status, 'applicable')
        self.assertTrue(site(plan, code_id).apply_now)
        with pf.holds():
            blocked = plan_of([global_read(), record], build=pf.build_facts(
                transformer_required=True, transformer_reasons=['component']))
        self.assertEqual(blocked.status, 'blocked')
        self.assertFalse(any(s.apply_now for s in blocked.all_sites()))

    def test_compile_errors(self):
        removed = pf.write(pf.BOARD_SETTINGS, 30, GLOBAL, pf.key(TITLE))
        error_at = pf.finding('build.compile-error', None, 30, file=removed.file,
                              facts={'message': 'cannot find symbol', 'symbol': 'setValue', 'atRemovedMember': True,
                                     'finding': None})
        other = pf.finding('build.compile-error', None, 80, file=removed.file,
                           facts={'message': 'cannot find symbol', 'symbol': 'foo', 'atRemovedMember': False,
                                  'finding': None})
        self.assertEqual(self.status([removed, error_at, other]),
                         ('uncertain', ['compile-error-outside-removed-members']))
        status, reasons = self.status([removed, error_at])
        self.assertEqual(status, 'blocked')
        self.assertEqual(reasons, ['removed-member-needs-decision'])
        with pf.holds():
            plan = plan_of([removed, error_at])
        self.assertEqual((plan.status, plan.status_reasons), ('applicable', ['bandana-findings', 'source-only']))
        self.assertTrue(plan.source_only)

    def test_lexical_only(self):
        kotlin = global_read(language='kotlin', file='src/main/kotlin/com/example/teamboard/BoardSettings.kt')
        self.assertEqual(self.status([kotlin]), ('uncertain', ['lexical-only-without-jar']))
        self.assertEqual(self.status([kotlin], jars=[pf.jar_facts()])[0], 'applicable')

    def test_compile_versions(self):
        cases = [
            (dict(confluence_compile='11.0.0'), ('blocked', ['compiles-against-11']), 'compiles-against-11'),
            (dict(compiler_release=25), ('blocked', ['bytecode-above-21']), 'bytecode-above-21'),
            (dict(confluence_compile='9.2.1'), ('blocked', ['compile-baseline-below-10.0']),
             'compile-baseline-below-10.0'),
            (dict(confluence_compile='10.1.3'), ('blocked', ['compile-baseline-open']), 'compile-baseline-open'),
        ]
        for overrides, expected, blocked_by in cases:
            plan = plan_of([global_read()], build=pf.build_facts(**overrides))
            self.assertEqual((plan.status, plan.status_reasons), expected, overrides)
            self.assertEqual(plan.release_mode.blocked_by, blocked_by)
            self.assertIsNone(plan.decision('release-mode@module'))
        below = plan_of([global_read()], build=pf.build_facts(confluence_compile='9.2.1'))
        self.assertEqual(below.decision('compile-baseline@module').options, ['report-only'])
        answered = plan_of([global_read()], build=pf.build_facts(confluence_compile='10.1.3'),
                           answers={'compile-baseline@module': answer('raise-to-10.2')})
        self.assertEqual(answered.status, 'applicable')

    BRIDGE_SHAPE = ('presence', 'version', 'throw', 'export')

    def existing_bridge(self, presence=None, shape=BRIDGE_SHAPE, task_refs_reader=True, build_task=True,
                        task_creates_reader=False, **build):
        """An existing conversion package: an upgrade task that reaches a reader class, the only Bandana user.
        ``shape`` names the task facts that bridge verification requires of the task."""
        task = model.UpgradeTaskFact(class_name=pf.PACKAGE + '.upgrade.MigrationTask', file='T.java', line=3,
                                     build_number=1, plugin_key=pf.PLUGIN_KEY, finalization=False,
                                     bandana_types=False, service_writes=False, space_loop=False)
        reader = pf.PACKAGE + '.upgrade.LegacyReader'
        findings = [pf.read(reader, 10, GLOBAL, pf.key(TITLE), file='src/main/java/com/example/teamboard/upgrade/'
                                                                     'LegacyReader.java')]
        if presence is not None:
            # the task's presence check: a string naming a Bandana class, in the start-loaded task
            findings.append(pf.finding('acquire.reflective', task.class_name, 20, file='src/main/java/com/example/'
                                       'teamboard/upgrade/MigrationTask.java', facts={'literal': presence},
                                       upgrade_task=True))
        imports = [model.ManifestImport(package=p, resolution='optional', raw=p + ';resolution:=optional')
                   for p in catalog.BANDANA_ROOT_PACKAGES]
        task_class = pf.jar_class(
            task.class_name, class_refs=[reader] if task_refs_reader else [], start_loaded=True,
            bandana_strings=[catalog.BANDANA_MANAGER] if 'presence' in shape else [],
            method_refs=[classify.BRIDGE_VERSION_METHOD + '()Ljava/lang/String;'] if 'version' in shape else [],
            athrow_methods=['doUpgrade'] if 'throw' in shape else [],
            init_new_types=[reader] if task_creates_reader else [])
        index = {'exports': ['{}#{}'.format(task.class_name, classify.BRIDGE_TASK_EXPORT)]} if 'export' in shape \
            else {}
        jar_classes = [pf.jar_class(reader, bandana_refs=[catalog.BANDANA_MANAGER]), task_class,
                       pf.jar_class(pf.BOARD_SETTINGS, start_loaded=True)]
        return plan_of(findings, build=pf.build_facts(upgrade_tasks=[task] if build_task else [], **build),
                       jars=[pf.jar_facts(bandana_imports=imports, spring_index=index)], jar_classes=jar_classes)

    def test_existing_bridge(self):
        plan = self.existing_bridge()
        self.assertEqual((plan.status, plan.status_reasons), ('already-compatible', ['existing-bridge']))
        plan = self.existing_bridge(confluence_compile='11.0.0')
        self.assertEqual((plan.status, plan.status_reasons), ('blocked', ['retire-unconfirmed']))
        self.assertIsNotNone(plan.decision('retire@module'))

    def test_existing_bridge_needs_sources_and_pom(self):
        # the same jar facts with no upgrade task in the build facts and no source finding marked as an upgrade
        # task (a jar scanned without its module) are not recognised as an existing conversion package
        plan = self.existing_bridge(build_task=False)
        self.assertEqual((plan.status, plan.status_reasons), ('applicable', ['bandana-findings']))
        self.assertIsNotNone(plan.site('global:_GLOBAL/' + TITLE))

    def test_existing_bridge_needs_the_bridge_task_shape(self):
        # a task without the presence check, the product-version read, the throw in doUpgrade or the
        # PluginUpgradeTask export fails bridge verification, so the plan lists the sites
        for missing in self.BRIDGE_SHAPE:
            shape = tuple(item for item in self.BRIDGE_SHAPE if item != missing)
            plan = self.existing_bridge(shape=shape)
            self.assertEqual((plan.status, plan.status_reasons), ('applicable', ['bandana-findings']), missing)
            self.assertIsNotNone(plan.site('global:_GLOBAL/' + TITLE))

    def test_existing_bridge_needs_a_task_that_reaches_the_bandana_class(self):
        # an upgrade task that refers to no Bandana class (an unrelated task; the class reached by reflection)
        plan = self.existing_bridge(task_refs_reader=False)
        self.assertEqual((plan.status, plan.status_reasons), ('applicable', ['bandana-findings']))

    def test_existing_bridge_task_that_creates_its_reader_at_construction(self):
        # the start-loaded task creates the Bandana reader in its constructor: the reader loads at start, so this is
        # not a bridge that loads on Confluence 11 (source reading of the observed shape; this task variant was not run)
        plan = self.existing_bridge(task_creates_reader=True)
        self.assertEqual((plan.status, plan.status_reasons), ('applicable', ['bandana-findings']))

    def test_bridge_constants_match_verify(self):
        from bandana import verify
        self.assertEqual(classify.BRIDGE_PRESENCE_CHECK, verify.PRESENCE_CHECK)
        self.assertEqual(classify.BRIDGE_VERSION_METHOD, verify.VERSION_METHOD)
        self.assertEqual(classify.BRIDGE_TASK_EXPORT, verify.UPGRADE_TASK_EXPORT)
        self.assertEqual(classify._BRIDGE_DESCRIPTOR_MODULES, verify.DESCRIPTOR_MODULES)
        self.assertEqual(classify._BRIDGE_MAX_MAJOR, verify.MAX_MAJOR)

    def test_existing_bridge_with_presence_check(self):
        plan = self.existing_bridge(presence=catalog.BANDANA_MANAGER)
        self.assertEqual((plan.status, plan.status_reasons), ('already-compatible', ['existing-bridge']))
        plan = self.existing_bridge(presence='bandanaManager')
        self.assertEqual(plan.status, 'applicable')


class ClassAndResidueTests(unittest.TestCase):
    def mixed(self, **kw):
        findings = [global_read(cls=pf.BOARD_SETTINGS), pf.read(pf.BOARD_SETTINGS, 40, SPACE, pf.key('s.k')),
                    pf.acquisition(pf.BOARD_SETTINGS, 4)]
        kw.setdefault('build', pf.build_facts(bandana_imports=[
            model.ImportResolution(package=p, resolution='optional', decided_by=p + '.*')
            for p in catalog.BANDANA_ROOT_PACKAGES]))
        with pf.holds(*pf.all_holds_except('default-key-prefix', 'default-release-mode')):
            return plan_of(findings, **kw)

    def test_mixed_class_keeps_acquisition(self):
        plan = self.mixed()
        self.assertTrue(site(plan, 'global:_GLOBAL/' + TITLE).apply_now)
        self.assertFalse(site(plan, 'space:<space key>/s.k').apply_now)
        entry = next(c for c in plan.classes if c.name == pf.BOARD_SETTINGS)
        self.assertFalse(entry.all_resolved)
        self.assertTrue(entry.keeps_acquisition)
        self.assertTrue(entry.still_refers)
        self.assertTrue(entry.eligible_residue)
        self.assertEqual(entry.consequence, 'plain-residue')
        residue = [r for r in plan.residue if r.class_name == pf.BOARD_SETTINGS]
        self.assertEqual(len(residue), 1)
        self.assertTrue(all(d.endswith('space:<space key>/s.k') for d in residue[0].decisions))

    def test_spring_managed_class_is_not_residue(self):
        plan = self.mixed(source_classes=[pf.source_class(pf.BOARD_SETTINGS, spring_managed=True,
                                                          start_loaded_by=['annotation:Component'])])
        entry = next(c for c in plan.classes if c.name == pf.BOARD_SETTINGS)
        self.assertTrue(entry.still_refers)
        self.assertFalse(entry.eligible_residue)
        self.assertEqual(entry.consequence, 'spring-managed')
        self.assertEqual(plan.residue, [])

    def test_named_by_signature(self):
        bean = pf.source_class(pf.BOARD_STORE, spring_managed=True, start_loaded_by=['annotation:Component'],
                               field_types=[pf.BOARD_SETTINGS])
        plan = self.mixed(source_classes=[bean, pf.source_class(pf.BOARD_SETTINGS)])
        entry = next(c for c in plan.classes if c.name == pf.BOARD_SETTINGS)
        self.assertTrue(entry.named_by_signature)
        self.assertFalse(entry.eligible_residue)
        self.assertEqual(entry.consequence, 'spring-managed')

    def test_created_in_a_start_loaded_constructor(self):
        # a start-loaded bean creates the class with 'new' in its constructor and keeps it in an Object field
        holder = pf.jar_class(pf.BOARD_STORE, start_loaded=True, start_loaded_by=['index:component'],
                              init_new_types=[pf.BOARD_SETTINGS], class_refs=[pf.BOARD_SETTINGS])
        settings = pf.jar_class(pf.BOARD_SETTINGS, bandana_refs=[catalog.BANDANA_MANAGER])
        plan = self.mixed(jars=[pf.jar_facts()], jar_classes=[holder, settings])
        entry = next(c for c in plan.classes if c.name == pf.BOARD_SETTINGS)
        self.assertTrue(entry.created_at_start)
        self.assertFalse(entry.named_by_signature)
        self.assertFalse(entry.eligible_residue)
        self.assertEqual(entry.consequence, 'spring-managed')
        self.assertEqual(plan.residue, [])
        # the same bean creating it inside a method leaves it eligible
        later = pf.jar_class(pf.BOARD_STORE, start_loaded=True, start_loaded_by=['index:component'],
                             class_refs=[pf.BOARD_SETTINGS])
        plan = self.mixed(jars=[pf.jar_facts()], jar_classes=[later, settings])
        entry = next(c for c in plan.classes if c.name == pf.BOARD_SETTINGS)
        self.assertFalse(entry.created_at_start)
        self.assertTrue(entry.eligible_residue)

    def test_mandatory_import_consequence(self):
        plan = plan_of([global_read()], jars=[pf.jar_facts(bandana_imports=[model.ManifestImport(
            package='com.atlassian.bandana', resolution='mandatory', raw='com.atlassian.bandana')])])
        decision = plan.decision('key-prefix@global:_GLOBAL/' + TITLE)
        self.assertEqual(decision.consequence, 'mandatory-import')

    def test_plain_consequence_today(self):
        plan = plan_of([global_read()], build=pf.build_facts(bandana_imports=[
            model.ImportResolution(package=p, resolution='optional', decided_by=p + '.*')
            for p in catalog.BANDANA_ROOT_PACKAGES]))
        self.assertEqual(plan.decision('key-prefix@global:_GLOBAL/' + TITLE).consequence, 'plain')
        self.assertEqual([r.class_name for r in plan.residue], [pf.BOARD_SETTINGS])

    def test_consequence_of_the_jar_the_run_builds(self):
        # A run that generates the conversion also runs fix-imports, which makes both Bandana imports optional: the
        # class consequences then describe that jar, not the scanned jar with its mandatory imports.
        mandatory = [pf.jar_facts(bandana_imports=[model.ManifestImport(
            package=p, resolution='mandatory', raw=p) for p in catalog.BANDANA_ROOT_PACKAGES])]
        set_key = pf.PACKAGE + '.tags'
        findings = [global_read(), global_read(set_key, value_type='java.util.Set<java.lang.String>', line=20)]
        covered = {'key-prefix@global:_GLOBAL/' + TITLE: answer('keep'), 'release-mode@module': answer('bridge')}
        open_id = 'collection-shape@global:_GLOBAL/' + set_key

        plan = plan_of(findings, jars=mandatory, answers=covered)
        self.assertTrue(site(plan, 'global:_GLOBAL/' + TITLE).covered_by_task)
        self.assertTrue(plan.decision(open_id).blocking)
        self.assertEqual(plan.decision(open_id).consequence, 'plain-residue')
        entry = next(c for c in plan.classes if c.name == pf.BOARD_SETTINGS)
        self.assertEqual(entry.consequence, 'plain-residue')
        # Spring-managed: the Spring sentence, not the mandatory one
        bean = plan_of(findings, jars=mandatory, answers=covered,
                       source_classes=[pf.source_class(pf.BOARD_SETTINGS, spring_managed=True)])
        self.assertEqual(bean.decision(open_id).consequence, 'spring-managed')
        # No conversion generated in this run: the scanned jar's mandatory import decides
        unset = dict(covered)
        del unset['release-mode@module']
        self.assertEqual(plan_of(findings, jars=mandatory, answers=unset).decision(open_id).consequence,
                         'mandatory-import')
        nothing = {'release-mode@module': answer('bridge')}
        self.assertEqual(plan_of(findings, jars=mandatory, answers=nothing).decision(open_id).consequence,
                         'mandatory-import')
        # fix-imports cannot edit an inherited instruction, or a missing one while import-instruction is open
        inherited = plan_of(findings, jars=mandatory, answers=covered, build=pf.build_facts(import_inherited=True))
        self.assertEqual(inherited.decision(open_id).consequence, 'mandatory-import')
        missing = plan_of(findings, jars=mandatory, answers=covered,
                          build=pf.build_facts(import_instruction_present=False, import_instruction=None))
        self.assertTrue(missing.decision('import-instruction@module').blocking)
        self.assertEqual(missing.decision(open_id).consequence, 'mandatory-import')
        added = dict(covered)
        added['import-instruction@module'] = answer('add-explicit-instruction')
        answered = plan_of(findings, jars=mandatory, answers=added,
                           build=pf.build_facts(import_instruction_present=False, import_instruction=None))
        self.assertEqual(answered.decision(open_id).consequence, 'plain-residue')


class QuarantineAndTaskTests(unittest.TestCase):
    def test_quarantine_package(self):
        scan = pf.scan_result([global_read(cls=pf.PACKAGE + '.a.One'), global_read('k2', cls=pf.PACKAGE + '.b.Two')])
        self.assertEqual(classify.quarantine_package(scan), pf.PACKAGE + '.bandanamigration')
        taken = pf.scan_result([global_read()], source_classes=[
            pf.source_class(pf.PACKAGE + '.bandanamigration.Old')])
        self.assertEqual(classify.quarantine_package(taken), pf.PACKAGE + '.bandanamigration2')
        apart = pf.scan_result([global_read(cls='org.example.one.A'), global_read('k2', cls='net.example.B')])
        self.assertEqual(classify.quarantine_package(apart), 'org.example.one.bandanamigration')

    def test_task(self):
        existing = model.UpgradeTaskFact(class_name=pf.PACKAGE + '.Upgrade7', file='U.java', line=1, build_number=7,
                                         plugin_key=pf.PLUGIN_KEY, finalization=False, bandana_types=False,
                                         service_writes=False, space_loop=False)
        with pf.holds():
            plan = plan_of([global_read()], build=pf.build_facts(upgrade_tasks=[existing]))
        task = plan.task
        self.assertEqual(task.class_name, pf.PACKAGE + '.bandanamigration.BandanaMigrationTask')
        self.assertEqual(task.reader_class, pf.PACKAGE + '.bandanamigration.LegacyBandanaReader')
        self.assertEqual(task.build_number, 8)
        self.assertEqual(task.marker_key, pf.PLUGIN_KEY + ':bandana-migration')
        self.assertEqual(task.existing_tasks, [pf.PACKAGE + '.Upgrade7'])
        self.assertEqual(plan.quarantine.classes, [task.reader_class])
        self.assertIn('pom.xml', plan.file_hashes)
        self.assertIn(pf.source_file('BoardSettings'), plan.file_hashes)

    def test_manifest_plugin_key_wins(self):
        with pf.holds():
            plan = plan_of([global_read()], jars=[pf.jar_facts(plugin_key='com.example.teamboard.real')])
        self.assertEqual(plan.task.plugin_key, 'com.example.teamboard.real')

    def test_extended_factory_imports(self):
        extended = catalog.EXTENDED_SETTINGS_FACTORY
        plain = catalog.PLUGIN_SETTINGS_FACTORIES[0]
        with pf.holds():
            none = plan_of([global_read()], jars=[pf.jar_facts(spring_index={'imports': [plain]})],
                           source_classes=[pf.source_class(pf.PACKAGE + '.Store', settings_factory_imports=[plain])])
            from_jar = plan_of([global_read()], jars=[pf.jar_facts(spring_index={'imports': [plain, extended]})])
            from_source = plan_of([global_read()], source_classes=[
                pf.source_class(pf.PACKAGE + '.Keys', settings_factory_imports=[extended])])
            named = plan_of([global_read()], jars=[pf.jar_facts(spring_index={'imports': [extended + '#mine']})],
                            source_classes=[pf.source_class(pf.PACKAGE + '.Keys', settings_factory_imports=[extended])])
            test_only = plan_of([global_read()], source_classes=[
                pf.source_class(pf.PACKAGE + '.KeysTest', scope='test', settings_factory_imports=[extended])])
            other_index = plan_of([global_read()], jars=[pf.jar_facts(spring_index={'exports': [extended]})])
        self.assertEqual(none.task.extended_factory_imports, [])
        self.assertEqual(from_jar.task.extended_factory_imports, ['extendedPluginSettingsFactory'])
        self.assertEqual(from_source.task.extended_factory_imports, ['extendedPluginSettingsFactory'])
        self.assertEqual(named.task.extended_factory_imports, ['extendedPluginSettingsFactory', 'mine'])
        self.assertEqual(test_only.task.extended_factory_imports, [])
        self.assertEqual(other_index.task.extended_factory_imports, [])
        for plan in (none, from_jar, from_source, test_only, other_index):
            self.assertEqual(plan.task.other_settings_factory_beans, [])

    def test_settings_factory_beans_index_files(self):
        # Confluence reads imports and imports-confluence (@ConfluenceImport); another product's file is not read in
        # Confluence; a profile-<name>/ file is read only when the profile is active, which the scan cannot know
        extended = catalog.EXTENDED_SETTINGS_FACTORY
        cases = (({'imports-confluence': [extended]}, ['extendedPluginSettingsFactory'], []),
                 ({'imports-jira': [extended, catalog.PLUGIN_SETTINGS_FACTORIES[0] + '#foo']}, [], []),
                 ({'profile-x/imports': [extended]}, [],
                  [extended + ' (index profile-x/imports, depends on a Spring profile)']),
                 ({'profile-x/imports-confluence': [extended + '#mine']}, [],
                  [extended + '#mine (index profile-x/imports-confluence, depends on a Spring profile)']))
        for index, names, other in cases:
            with self.subTest(index=index):
                scan = pf.scan_result([global_read()], jars=[pf.jar_facts(spring_index=index)])
                self.assertEqual(classify.settings_factory_beans(scan), (names, other))

    def test_other_settings_factory_beans(self):
        plain = catalog.PLUGIN_SETTINGS_FACTORIES[0]
        extended = catalog.EXTENDED_SETTINGS_FACTORY
        named = plain + '#foo'
        reference = plain + ' (src/main/resources/META-INF/spring/context.xml:4)'
        cases = (
            ({'jars': [pf.jar_facts(spring_index={'imports': [plain, plain + '#pluginSettingsFactory']})]}, []),
            ({'jars': [pf.jar_facts(spring_index={'imports': [named]})]}, [named + ' (index imports)']),
            ({'source_classes': [pf.source_class(pf.PACKAGE + '.Store', settings_factory_imports=[named])]},
             [named + ' (' + pf.PACKAGE + '.Store)']),
            ({'source_classes': [pf.source_class(pf.PACKAGE + '.StoreTest', scope='test',
                                                 settings_factory_imports=[named])]}, []),
            ({'source_classes': [pf.source_class(pf.PACKAGE + '.Keys', settings_factory_imports=[extended],
                                                 annotations=[catalog.PROFILE_ANNOTATIONS[1]])]},
             [extended + ' (' + pf.PACKAGE + '.Keys, depends on a Spring profile)']),
            ({'build': pf.build_facts(settings_factory_references=[reference])}, ['osgi:reference ' + reference]),
        )
        for kw, other in cases:
            with self.subTest(other=other):
                with pf.holds():
                    plan = plan_of([global_read()], **kw)
                self.assertEqual(plan.task.other_settings_factory_beans, other)
                self.assertEqual(plan.task.extended_factory_imports, [])
                site = plan.sites[0]
                problem = classify.task_registration_problem(plan.task)
                if other:
                    # the task cannot be generated next to such a bean: no site is covered or changed
                    self.assertEqual(problem[0], 'beans')
                    self.assertIn(other[0], problem[1])
                    self.assertFalse(site.covered_by_task)
                    self.assertFalse(site.apply_now)
                else:
                    self.assertIsNone(problem)
                    self.assertTrue(site.covered_by_task)
                    self.assertTrue(site.apply_now)
                # the XML form looks the factory up through ComponentLocator: no bean of the module stops it
                xml = planmodel.TaskSpec(**dict(vars(plan.task), registration='xml'))
                self.assertIsNone(classify.task_registration_problem(xml))

    def test_qualifier_import(self):
        extended = catalog.EXTENDED_SETTINGS_FACTORY
        jars = [pf.jar_facts(spring_index={'imports': [extended]})]
        instruction = catalog.decision_id('import-instruction', None)

        def resolution(value):
            return model.ImportResolution(package=catalog.QUALIFIER_PACKAGE, resolution=value, decided_by=None)

        cases = ((pf.build_facts(), {}, 'mandatory', None),
                 (pf.build_facts(qualifier_import=resolution('optional')), {}, 'optional', 'qualifier-import'),
                 (pf.build_facts(qualifier_import=resolution('absent')), {}, 'absent', 'qualifier-import'),
                 (pf.build_facts(qualifier_import=None), {}, None, 'qualifier-import'),
                 (pf.build_facts(import_instruction_present=False, import_instruction=None,
                                 qualifier_import=resolution('absent')),
                  {instruction: answer('add-explicit-instruction')}, 'mandatory', None))
        for build, answers, value, code in cases:
            with self.subTest(value=value, answers=answers):
                with pf.holds():
                    plan = plan_of([global_read()], jars=jars, build=build, answers=answers)
                self.assertEqual(plan.task.qualifier_import, value)
                problem = classify.task_registration_problem(plan.task)
                self.assertEqual(problem[0] if problem else None, code)
                self.assertEqual(plan.sites[0].covered_by_task, code is None)
                # without an Extended import the task carries no qualifier, so the import does not matter
                plain = planmodel.TaskSpec(**dict(vars(plan.task), extended_factory_imports=[]))
                self.assertIsNone(classify.task_registration_problem(plain))


def method(name, params=(), returns=None, *modifiers, generic=False):
    return model.MethodFact(name=name, modifiers=sorted(modifiers), params=list(params), returns=returns,
                            generic=generic)


OBJECT = 'java.lang.Object'
CODEC = pf.PACKAGE + '.LayoutCodec'
STATIC_ENCODE = method('write', [pf.LAYOUT], catalog.STRING, 'public', 'static')
STATIC_DECODE = method('read', [catalog.STRING], pf.LAYOUT, 'public', 'static')
CONVERT = answer('app-codec', encode=CODEC + '#write', decode=CODEC + '#read')


def converting_plan(value_type=pf.LAYOUT, codec_methods=(STATIC_ENCODE, STATIC_DECODE), codec_modifiers=('public',),
                    layout_modifiers=('public',), convert=CONVERT, extra_classes=()):
    """A lifted plan with one covered global String site and one global site of ``value_type`` answered with a
    converting value-format answer whose codec class has the given facts."""
    classes = [pf.source_class(pf.LAYOUT, modifiers=list(layout_modifiers)),
               pf.source_class(CODEC, modifiers=list(codec_modifiers), methods=list(codec_methods))]
    classes += list(extra_classes)
    findings = [global_read(), global_read(pf.PACKAGE + '.layout', value_type=value_type, line=20)]
    with pf.holds():
        return plan_of(findings, source_classes=classes,
                       answers={'value-format@global:_GLOBAL/' + pf.PACKAGE + '.layout': convert})


class GeneratedCodeTests(unittest.TestCase):
    """What the generated task copies and calls: the global value a space or named read falls back to, a
    converting answer on a value of unknown type, and the codecs and app contexts it must compile against."""

    SPACE_ID = 'space:<space key>/s.k'

    def test_space_read_copies_the_global_value_it_falls_back_to(self):
        space_read = pf.read(pf.SPACE_SETTINGS, 5, SPACE, pf.key('s.k'))
        with pf.holds():
            alone = plan_of([space_read])
        item = site(alone, self.SPACE_ID)
        self.assertIn('fallback-read', item.secondary)
        self.assertTrue(item.covered_by_task)
        self.assertTrue(item.copy.fallback_global)
        # a global site of the same key copies it (same plugin-settings key): no second copy
        with pf.holds():
            both = plan_of([space_read, global_read('s.k')])
        self.assertFalse(site(both, self.SPACE_ID).copy.fallback_global)
        self.assertEqual(site(both, 'global:_GLOBAL/s.k').copy.read_mode, 'exact-global')
        # a global site answered report-only: the global value stays in Bandana, as answered
        with pf.holds():
            reported = plan_of([space_read, global_read('s.k', value_type='java.util.Date')],
                               answers={'value-format@global:_GLOBAL/s.k': answer('report-only')})
        self.assertEqual(reported.site('global:_GLOBAL/s.k').handling, 'report')
        self.assertFalse(site(reported, self.SPACE_ID).copy.fallback_global)
        with pf.holds():
            reported = plan_of([space_read, global_read('s.k', value_type='java.util.Date')],
                               answers={'value-format@global:_GLOBAL/s.k': answer('report-only'),
                                        'key-prefix@global:_GLOBAL/s.k': answer('prefix', prefix='x:')})
        self.assertEqual(reported.site('global:_GLOBAL/s.k').destination.key, 'x:s.k')
        self.assertFalse(site(reported, self.SPACE_ID).copy.fallback_global)
        # a global site whose plugin-settings key differs: the space site's migrated read looks at its own key
        with pf.holds():
            renamed = plan_of([space_read, global_read('s.k')],
                              answers={'key-prefix@global:_GLOBAL/s.k': answer('prefix', prefix='x:')})
        self.assertTrue(site(renamed, self.SPACE_ID).copy.fallback_global)
        # a named ConfluenceBandanaContext falls back to the global context too; NoParentBandanaContext does not
        named = pf.read(pf.BOARD_STORE, 30, pf.context('named', pf.PACKAGE + '.boards'), pf.key('n.k'))
        no_parent = pf.read(pf.BOARD_STORE, 40, pf.context('no-parent', pf.PACKAGE + '.archive'), pf.key('p.k'))
        with pf.holds():
            plan = plan_of([named, no_parent], answers={
                'context-string@named:{}.boards/n.k'.format(pf.PACKAGE): answer('same-context-string'),
                'context-string@no-parent:{}.archive/p.k'.format(pf.PACKAGE): answer('same-context-string')})
        self.assertTrue(site(plan, 'named:{}.boards/n.k'.format(pf.PACKAGE)).copy.fallback_global)
        self.assertFalse(site(plan, 'no-parent:{}.archive/p.k'.format(pf.PACKAGE)).copy.fallback_global)
        # a write-only space site has no read that falls back
        with pf.holds():
            written = plan_of([pf.write(pf.SPACE_SETTINGS, 5, SPACE, pf.key('s.k'))])
        self.assertFalse(site(written, self.SPACE_ID).copy.fallback_global)

    def test_global_sites_are_matched_by_the_keys_they_cover(self):
        prefix = pf.PACKAGE + '.board.'
        listed = pf.key(None, kind='runtime', prefix=prefix, expression='P + id')
        space_listed = pf.read(pf.SPACE_SETTINGS, 5, SPACE, listed)
        space_literal = pf.read(pf.SPACE_SETTINGS, 5, SPACE, pf.key(prefix + 'owner'))
        space_listed_id = 'space:<space key>/' + prefix + '<runtime>'
        space_literal_id = 'space:<space key>/' + prefix + 'owner'
        global_listed_id = 'global:_GLOBAL/' + prefix + '<runtime>'
        keep_space = {'key-scheme@' + space_listed_id: answer('keep')}

        def flag(plan, site_id):
            return site(plan, site_id).copy.fallback_global

        # a secret global literal under the space site's prefix covers only part of it: the fallback copy stays,
        # and the generated loop skips that key (test_generate)
        with pf.holds():
            plan = plan_of([space_listed, global_read(prefix + 'apitoken'),
                            pf.finding('secret.hint', pf.BOARD_SETTINGS, 10, facts={'word': 'token'})],
                           answers=keep_space)
        self.assertEqual(site(plan, 'global:_GLOBAL/' + prefix + 'apitoken').reason, 'secret')
        self.assertTrue(flag(plan, space_listed_id))
        # a global listed site answered report-only covers a literal space key: no fallback copy of it
        global_listed = pf.read(pf.BOARD_SETTINGS, 10, GLOBAL, listed)
        with pf.holds():
            plan = plan_of([space_literal, global_listed], answers={'key-scheme@' + global_listed_id:
                                                                    answer('report-only')})
        self.assertEqual(site(plan, global_listed_id).handling, 'report')
        self.assertTrue(site(plan, space_literal_id).covered_by_task)
        self.assertFalse(flag(plan, space_literal_id))
        # the same global site with an open decision is not copied either, whatever its copy would be
        for answers in ({}, {'key-prefix@' + global_listed_id: answer('prefix', prefix='x:')}):
            with pf.holds():
                plan = plan_of([space_literal, global_listed], answers=answers)
            self.assertEqual(site(plan, global_listed_id).handling, 'transform-after-decision')
            self.assertFalse(flag(plan, space_literal_id), answers)
        # copied to the same plugin-settings keys: that loop copies the value; under a prefix it does not. The
        # space read sits in a file that sorts before or after the global one (findings, and so sites, come in
        # file order): every copy is known before the flag is set
        for space_class in (pf.SPACE_SETTINGS, pf.REPORTING):
            space_owner = pf.read(space_class, 5, SPACE, pf.key(prefix + 'owner'))
            with pf.holds():
                plan = plan_of([space_owner, global_listed], answers={'key-scheme@' + global_listed_id:
                                                                      answer('keep')})
            self.assertTrue(site(plan, global_listed_id).covered_by_task)
            self.assertFalse(flag(plan, space_literal_id), space_class)
            with pf.holds():
                plan = plan_of([space_owner, global_listed], answers={
                    'key-scheme@' + global_listed_id: answer('keep'),
                    'key-prefix@' + global_listed_id: answer('prefix', prefix='x:')})
            self.assertTrue(flag(plan, space_literal_id), space_class)
        # a listed global site with a longer prefix covers part of a listed space site; a shorter one all of it
        narrower = pf.read(pf.BOARD_SETTINGS, 10, GLOBAL, pf.key(None, kind='runtime', prefix=prefix + 'x.',
                                                                 expression='P + id'))
        narrower_id = 'global:_GLOBAL/' + prefix + 'x.<runtime>'
        with pf.holds():
            plan = plan_of([space_listed, narrower], answers=dict(keep_space, **{
                'key-scheme@' + narrower_id: answer('report-only')}))
        self.assertTrue(flag(plan, space_listed_id))
        space_narrower = pf.read(pf.SPACE_SETTINGS, 5, SPACE, pf.key(None, kind='runtime', prefix=prefix + 'x.',
                                                                     expression='P + id'))
        space_narrower_id = 'space:<space key>/' + prefix + 'x.<runtime>'
        for option, expected in (('report-only', False), ('keep', False)):
            with pf.holds():
                plan = plan_of([space_narrower, global_listed], answers={
                    'key-scheme@' + space_narrower_id: answer('keep'),
                    'key-scheme@' + global_listed_id: answer(option)})
            self.assertTrue(site(plan, space_narrower_id).covered_by_task, option)
            self.assertEqual(flag(plan, space_narrower_id), expected, option)
        # helpers
        literal, listed_reach = ('literal', prefix + 'owner'), ('prefix', prefix)
        self.assertEqual(classify.key_reach(prefix + '<runtime>'), listed_reach)
        self.assertIsNone(classify.key_reach(catalog.ALL_KEYS))
        self.assertIsNone(classify.key_reach('<runtime>'))
        self.assertTrue(classify.key_covers(listed_reach, literal))
        self.assertFalse(classify.key_covers(literal, listed_reach))
        self.assertTrue(classify.keys_overlap(literal, listed_reach))
        self.assertFalse(classify.keys_overlap(('literal', 'a'), ('prefix', 'b')))
        self.assertTrue(classify.keys_overlap(('prefix', 'a.b.'), ('prefix', 'a.')))

    def test_code_report_records_the_keys_of_its_calls(self):
        # NoParentBandanaContext(<a parameter>): the context is not resolved, and the code report keeps the key
        unresolved = pf.context('no-parent', None, expression='new NoParentBandanaContext(spaceKey)')
        strict = pf.read(pf.BOARD_STORE, 12, unresolved, pf.key(pf.PACKAGE + '.strict-mode'))
        listing = pf.finding('read.keys', pf.BOARD_STORE, 14, ctx=unresolved)
        with pf.holds():
            plan = plan_of([strict, listing, global_read()])
        report_id = 'code:{}/-'.format(pf.BOARD_STORE)
        item = site(plan, report_id)
        self.assertEqual((item.handling, item.reason), ('report', 'context-unresolved'))
        self.assertEqual(item.code_keys, [catalog.ALL_KEYS, pf.PACKAGE + '.strict-mode'])
        self.assertEqual(site(plan, 'global:_GLOBAL/' + TITLE).code_keys, [])

    def test_converting_answer_on_a_value_of_unknown_type_is_refused(self):
        plan = converting_plan(value_type=None)
        item = site(plan, 'global:_GLOBAL/{}.layout'.format(pf.PACKAGE))
        self.assertEqual(item.handling, 'transform')
        self.assertEqual(item.copy.expected, 'CONVERTED')
        self.assertEqual(item.copy.problem['kind'], 'value-type')
        # the task is not generated at all: no site is covered or changed, not even the String site
        self.assertFalse(any(s.covered_by_task or s.apply_now for s in plan.sites))
        self.assertIsNone(converting_plan().sites[1].copy.problem)
        self.assertTrue(all(s.covered_by_task for s in converting_plan().sites))

    def test_codec_checks(self):
        public_static = ('public', 'static')
        cases = [
            ('typed static codec', {}, None),
            ('encode takes Object', {'codec_methods': (method('write', [OBJECT], catalog.STRING,
                                                              *public_static), STATIC_DECODE)}, None),
            ('decode takes CharSequence', {'codec_methods': (STATIC_ENCODE, method(
                'read', ['java.lang.CharSequence'], pf.LAYOUT, *public_static))}, None),
            ('decode returns Object', {'codec_methods': (STATIC_ENCODE, method(
                'read', [catalog.STRING], OBJECT, *public_static))}, 'codec'),
            ('codec class not public', {'codec_modifiers': ('final',)}, 'codec'),
            ('encode not static, not of the value type', {'codec_methods': (
                method('write', [], catalog.STRING, 'public'), STATIC_DECODE)}, 'codec'),
            ('encode not public', {'codec_methods': (method('write', [pf.LAYOUT], catalog.STRING, 'static'),
                                                     STATIC_DECODE)}, 'codec'),
            ('encode takes another type', {'codec_methods': (method('write', ['java.util.Map'], catalog.STRING,
                                                                    *public_static), STATIC_DECODE)}, 'codec'),
            ('decode not static', {'codec_methods': (STATIC_ENCODE, method('read', [catalog.STRING], pf.LAYOUT,
                                                                           'public'))}, 'codec'),
            ('encode returns a List', {'codec_methods': (method('write', ['java.lang.Iterable<?>'],
                                                                'java.util.List<java.lang.String>', *public_static),
                                                         STATIC_DECODE)}, 'codec'),
            ('decode takes two parameters', {'codec_methods': (STATIC_ENCODE, method(
                'read', [catalog.STRING, OBJECT], pf.LAYOUT, *public_static))}, 'codec'),
            ('overloaded encode', {'codec_methods': (STATIC_ENCODE, method('write', [OBJECT], catalog.STRING,
                                                                           *public_static), STATIC_DECODE)},
             'codec'),
            ('generic decode', {'codec_methods': (STATIC_ENCODE, method('read', [catalog.STRING], pf.LAYOUT,
                                                                        *public_static, generic=True))}, 'codec'),
            ('no decode method', {'codec_methods': (STATIC_ENCODE,)}, 'codec-missing'),
            ('codec class not in the sources', {'convert': answer('app-codec', encode='a.Missing#write',
                                                                  decode='a.Missing#read')}, 'codec-missing'),
            ('value type not public', {'layout_modifiers': ()}, 'codec'),
            ('encode throws a checked exception', {'codec_methods': (model.MethodFact(
                'write', ['public', 'static'], [pf.LAYOUT], catalog.STRING, False, ['java.io.IOException']),
                STATIC_DECODE)}, 'codec'),
            ('decode throws an unchecked JDK exception', {'codec_methods': (STATIC_ENCODE, model.MethodFact(
                'read', ['public', 'static'], [catalog.STRING], pf.LAYOUT, False,
                ['java.lang.IllegalArgumentException']))}, None),
            ('decode throws an app exception that is unchecked', {
                'codec_methods': (STATIC_ENCODE, model.MethodFact('read', ['public', 'static'], [catalog.STRING],
                                                                  pf.LAYOUT, False, [pf.PACKAGE + '.BadLayout'])),
                'extra_classes': [pf.source_class(pf.PACKAGE + '.BadLayout',
                                                  extends='java.lang.IllegalStateException')]},
             None),
            ('decode throws an app exception that is checked', {
                'codec_methods': (STATIC_ENCODE, model.MethodFact('read', ['public', 'static'], [catalog.STRING],
                                                                  pf.LAYOUT, False, [pf.PACKAGE + '.BadLayout'])),
                'extra_classes': [pf.source_class(pf.PACKAGE + '.BadLayout', extends='java.lang.Exception')]},
             'codec'),
        ]
        for name, kw, kind in cases:
            with self.subTest(name):
                plan = converting_plan(**kw)
                item = site(plan, 'global:_GLOBAL/{}.layout'.format(pf.PACKAGE))
                problem = item.copy.problem
                self.assertEqual(problem['kind'] if problem else None, kind, problem)
                self.assertEqual(all(s.covered_by_task for s in plan.sites), kind is None)

    def test_codec_instance_method_of_the_value_type(self):
        # LAYOUT#toText as Function<BoardLayout, String>: the method reference's receiver is the value
        layout = pf.source_class(pf.LAYOUT, modifiers=['public'], methods=pf.LAYOUT_METHODS)
        convert = answer('app-codec', encode=pf.LAYOUT + '#toText', decode=pf.LAYOUT + '#parse')
        with pf.holds():
            plan = plan_of([global_read(pf.PACKAGE + '.layout', value_type=pf.LAYOUT)], source_classes=[layout],
                           answers={'value-format@global:_GLOBAL/' + pf.PACKAGE + '.layout': convert})
        self.assertIsNone(plan.sites[0].copy.problem)
        # the same instance method on another class than the value type is not a Function<T, String>
        other = answer('app-codec', encode=CODEC + '#toText', decode=pf.LAYOUT + '#parse')
        codec = pf.source_class(CODEC, modifiers=['public'], methods=[method('toText', [], catalog.STRING, 'public')])
        with pf.holds():
            plan = plan_of([global_read(pf.PACKAGE + '.layout', value_type=pf.LAYOUT)],
                           source_classes=[layout, codec],
                           answers={'value-format@global:_GLOBAL/' + pf.PACKAGE + '.layout': other})
        self.assertEqual(plan.sites[0].copy.problem['kind'], 'codec')

    def test_nested_classes_and_hidden_packages(self):
        nested = CODEC + '$Inner'
        convert = answer('app-codec', encode=nested + '#write', decode=nested + '#read')
        for modifiers, outer, kind in ((['public', 'static'], ('public',), None), (['public'], ('public',), 'codec'),
                                       (['static'], ('public',), 'codec'), (['public', 'static'], (), 'codec')):
            with self.subTest(modifiers=modifiers, outer=outer):
                inner = pf.source_class(nested, modifiers=modifiers, methods=[STATIC_ENCODE, STATIC_DECODE])
                plan = converting_plan(convert=convert, codec_methods=(), codec_modifiers=outer,
                                       extra_classes=[inner])
                problem = site(plan, 'global:_GLOBAL/{}.layout'.format(pf.PACKAGE)).copy.problem
                self.assertEqual(problem['kind'] if problem else None, kind)
        # a package whose first segment the generated code declares is read as that name (JLS 6.5.2)
        hidden = 'product.layout.Codec'
        codec = pf.source_class(hidden, modifiers=['public'], methods=[STATIC_ENCODE, STATIC_DECODE])
        plan = converting_plan(convert=answer('app-codec', encode=hidden + '#write', decode=hidden + '#read'),
                               extra_classes=[codec])
        problem = site(plan, 'global:_GLOBAL/{}.layout'.format(pf.PACKAGE)).copy.problem
        self.assertEqual(problem['kind'], 'codec')
        self.assertIn("'product'", problem['detail'])

    def test_app_context_checks(self):
        ctx_class = pf.PACKAGE + '.LayoutContext'

        def context_plan(construction, modifiers=('public',), methods=(), kind='class'):
            context = pf.context('app-class', 'layouts', expression=construction, app_class=ctx_class,
                                 parent_null=True)
            classes = [pf.source_class(ctx_class, modifiers=list(modifiers), methods=list(methods), kind=kind,
                                       implements=[catalog.BANDANA_CONTEXT])]
            with pf.holds():
                return plan_of([pf.read(pf.BOARD_STORE, 60, context, pf.key('a.k'))], source_classes=classes,
                               answers={'context-string@app-class:layouts/a.k': answer('same-context-string')})

        new = 'new {}()'.format(ctx_class)
        one = 'new {}("x")'.format(ctx_class)
        string_ctor = method('<init>', [catalog.STRING], None, 'public')
        cases = [
            ('no constructor, no argument', context_plan(new), None),
            ('public constructor that takes the constant', context_plan(one, methods=[string_ctor]), None),
            ('class not public', context_plan(new, modifiers=('final',)), 'app-context'),
            ('abstract class', context_plan(new, modifiers=('public', 'abstract')), 'app-context'),
            ('enum', context_plan(new, kind='enum'), 'app-context'),
            ('private constructor', context_plan(new, methods=[method('<init>', [], None, 'private')]),
             'app-context'),
            ('argument without a constructor', context_plan(one), 'app-context'),
            ('constructor of another type', context_plan(one, methods=[method('<init>', ['int'], None, 'public')]),
             'app-context'),
            ('two constructors that take it', context_plan(one, methods=[
                string_ctor, method('<init>', [OBJECT], None, 'public')]), 'app-context'),
            ('construction with a variable', context_plan('new {}(name)'.format(ctx_class), methods=[string_ctor]),
             'app-context'),
            ('constructor that throws a checked exception', context_plan(one, methods=[model.MethodFact(
                '<init>', ['public'], [catalog.STRING], None, False, ['java.lang.Exception'])]), 'app-context'),
            ('constructor that throws an unchecked exception', context_plan(one, methods=[model.MethodFact(
                '<init>', ['public'], [catalog.STRING], None, False, ['java.lang.RuntimeException'])]), None),
        ]
        for name, plan, kind in cases:
            with self.subTest(name):
                item = plan.sites[0]
                self.assertEqual(item.copy.read_mode, 'app-context')
                problem = item.copy.problem
                self.assertEqual(problem['kind'] if problem else None, kind, problem)
                self.assertEqual(item.covered_by_task, kind is None)

    def test_literal_arguments(self):
        cases = [('"x"', catalog.STRING, True), ('"x"', 'java.lang.CharSequence', True), ('"x"', 'int', False),
                 ('1', 'int', True), ('1', 'long', True), ('1', 'java.lang.Integer', True), ('1', 'short', False),
                 ('1L', 'int', False), ('1L', 'java.lang.Long', True), ('1.5', 'double', True),
                 ('1.5', 'float', False), ('1.5f', 'float', True), ("'c'", 'char', True), ('true', 'boolean', True),
                 ('null', catalog.STRING, True), ('null', 'int', False), ('x', catalog.STRING, False)]
        for arg, param, ok in cases:
            with self.subTest(arg=arg, param=param):
                self.assertEqual(classify._accepts(param, arg), ok)

    def test_generated_scope_names_cover_the_templates(self):
        # every name in scope where the rendered task and reader write an app class by its qualified name (doUpgrade
        # and readAppContext<n>: class fields, nested and own types, imports, the method's locals and parameters) is
        # in GENERATED_SCOPE_NAMES, and every listed name occurs in a template
        from bandana import generate, sources
        plan = pf.sample_plan('all-shapes')
        with pf.holds():
            rendered = {'task': generate.render_task(plan, 'spring-scanner'), 'reader': generate.render_reader(plan)}
        rendered['xml'] = generate.render_task(plan, 'xml')
        in_scope = set()
        for name, text in rendered.items():
            parsed = sources.parse_text(text, 'X.java', 'main', 'java')
            unit = parsed._unit
            top = unit.classes[0]
            in_scope.add(top.name)
            in_scope.update(f.name for f in top.fields)
            in_scope.update(n.name for n in top.nested)
            in_scope.update(i.name.rsplit('.', 1)[-1] for i in unit.imports)
            method_name = 'readAppContext1' if name == 'reader' else 'doUpgrade'
            member = next(m for m in top.methods if m.name == method_name)
            in_scope.update(p.name for p in member.params)
            body = unit.text_of(*member.body)
            in_scope.update(re.findall(r'\bfinal\s+[\w.<>,?\[\] |]+?\s+(\w+)\s*[=:;)]', body))
        self.assertIn('legacy', in_scope)
        self.assertIn('space', in_scope)
        self.assertLessEqual(in_scope, classify.GENERATED_SCOPE_NAMES, in_scope - classify.GENERATED_SCOPE_NAMES)
        templates = ''.join((generate.templates_dir() / name).read_text(encoding='utf-8')
                            for name in (generate.TASK_TEMPLATE, generate.READER_TEMPLATE))
        words = set(re.findall(r'\b\w+\b', templates))
        self.assertLessEqual(classify.GENERATED_SCOPE_NAMES, words, classify.GENERATED_SCOPE_NAMES - words)


class GoldenTests(unittest.TestCase):
    """The sample plans are stable; regenerate the files with write_golden() after an intended change."""

    def test_golden_plans(self):
        for name, plan in golden_plans().items():
            path = GOLDEN / name
            self.assertTrue(path.is_file(), 'missing golden file {}'.format(path.name))
            expected = json.loads(path.read_text(encoding='utf-8'))
            self.assertEqual(model.to_json(plan), expected, name)

    def test_plan_round_trip(self):
        plan = pf.sample_plan('all-shapes')
        data = model.to_json(plan)
        again = planmodel.plan_from_json(json.loads(json.dumps(data)))
        self.assertEqual(model.to_json(again), data)


def golden_plans():
    return {
        'plan-global-string.json': classify.build_plan(pf.sample_scan('global-string')),
        'plan-all-shapes-lifted.json': pf.sample_plan('all-shapes'),
    }


def write_golden():
    GOLDEN.mkdir(exist_ok=True)
    for name, plan in golden_plans().items():
        model.write_json(GOLDEN / name, model.to_json(plan))


if __name__ == '__main__':
    unittest.main()
