"""The vocabulary: finding codes, names, rules, holds, decisions, refusals, checks and the ID helpers."""

from __future__ import annotations

import hashlib
import unittest

import support  # noqa: F401

from bandana import catalog, report

NOT_APPLICABILITY = {
    'key.confluence-owned', 'xstream.module', 'xstream.direct', 'store.content-property', 'secret.hint',
    'json.library', 'namespace-method', 'store.same-site', 'bamboo.signal', 'hint.early-read', 'hint.existing-task',
    'hint.plugin-key', 'hint.dash', 'hint.long-key', 'hint.null-empty-write', 'hint.ordered-collection',
    'build.import-mandatory', 'build.import-unlisted', 'build.release-above-21', 'build.compile-sdk',
    'build.transformer-required', 'build.spring-scanner', 'build.ao', 'build.unit-tests', 'build.compile-error',
    'build.compile-baseline', 'build.import-instruction', 'jar.plugin-key', 'jar.start-loaded', 'jar.class-version',
}


class FindingCodeTests(unittest.TestCase):
    def test_codes(self):
        self.assertEqual(len(catalog.FINDING_CODES), 61)
        self.assertEqual(set(catalog.FINDING_CODES) - set(catalog.APPLICABILITY_CODES), NOT_APPLICABILITY)
        emitters = {'sources', 'build', 'jar', 'scan'}
        for code, info in catalog.FINDING_CODES.items():
            self.assertEqual(info.code, code)
            self.assertTrue(set(e.strip() for e in info.emitter.split(',')) <= emitters, code)
        self.assertEqual(catalog.FINDING_CODES_ANCHOR, 'references/plan-format.md#finding-codes')


class NameTests(unittest.TestCase):
    def test_bandana_names(self):
        for name in ('com.atlassian.bandana.BandanaManager', 'com.atlassian.bandana', 'com.atlassian.bandana.impl.X',
                     'com.atlassian.confluence.setup.bandana.ConfluenceBandanaContext',
                     'com.atlassian.confluence.impl.bandana.X'):
            self.assertTrue(catalog.is_bandana_name(name), name)
        for name in ('com.atlassian.bamboo.bandana.BambooBandanaContext', 'com.atlassian.bandanax.Y',
                     'com.example.bandana.Store', 'java.lang.String'):
            self.assertFalse(catalog.is_bandana_name(name), name)
        for fqn in catalog.BANDANA_TYPES.values():
            self.assertTrue(catalog.is_bandana_name(fqn), fqn)
        self.assertTrue(catalog.is_internal_name('com.atlassian.bandana.DefaultBandanaManager'))
        self.assertTrue(catalog.is_internal_name('com.atlassian.bandana.dmz.BandanaManagerInternal'))
        self.assertFalse(catalog.is_internal_name(catalog.BANDANA_MANAGER))

    def test_owned_keys(self):
        self.assertEqual(len(catalog.CONFLUENCE_OWNED_KEYS), 13)
        self.assertTrue(catalog.is_confluence_owned_key('atlassian.confluence.settings'))
        self.assertFalse(catalog.is_confluence_owned_key('plugin.settings.com.example.teamboard'))
        self.assertEqual(catalog.owned_key_owner('atlassian.confluence.user.resources'), None)

    def test_limits(self):
        self.assertEqual((catalog.KEY_LIMIT, catalog.MARKER_SUFFIX, catalog.GLOBAL_NAMESPACE),
                         (100, ':bandana-migration', '_GLOBAL'))


class RuleAndSlugTests(unittest.TestCase):
    def test_rules(self):
        self.assertEqual(len(catalog.RULE_NAMES), 23)
        self.assertEqual(len(set(catalog.RULE_NAMES)), 23)
        for name in catalog.RULE_NAMES:
            self.assertEqual(catalog.rule(name).anchor, 'references/choose-store.md#' + name)

    def test_slugs(self):
        self.assertEqual(list(catalog.SLUG_ORDER), list(catalog.SLUGS))
        self.assertEqual(len(catalog.SLUGS), 21)
        for name, info in catalog.SLUGS.items():
            self.assertEqual(info.anchor, 'references/decisions.md#' + name)
            self.assertIn(info.scope, ('site', 'module'))
            self.assertTrue(info.options, name)
            self.assertTrue(set(info.report_only_options) <= set(info.options), name)
            self.assertTrue(set(info.params) <= set(info.options), name)
            if info.default is not None:
                self.assertIn(info.default, info.options, name)
            self.assertTrue(info.question.endswith('?'), name)

    def test_holds(self):
        self.assertEqual(catalog.HOLDS, frozenset(catalog.HOLD_NAMES))
        self.assertEqual(catalog.HOLD_NAMES, (
            'space-copy', 'named-context-copy',
            'default-release-mode', 'default-key-prefix', 'default-space-destination', 'default-app-codec'))
        self.assertEqual(len(catalog.HOLD_NAMES), 6)
        # the generated task copies a Map<String,String>: no hold of that name, and no held sentence for it
        self.assertNotIn('map-copy', catalog.HOLDS)
        self.assertNotIn('map-copy', report.HELD_SENTENCES)
        # the conversion task is generated: no hold of that name, and no held sentence for it
        self.assertNotIn('generated-task', catalog.HOLDS)
        self.assertNotIn('generated-task', report.HELD_SENTENCES)
        self.assertNotIn('xml-registration', catalog.HOLDS)
        self.assertNotIn('key-listing-api', catalog.HOLDS)
        self.assertNotIn('key-listing-api', report.HELD_SENTENCES)
        self.assertNotIn('typed-values', catalog.HOLDS)
        self.assertNotIn('typed-values', report.HELD_SENTENCES)
        # the retired slug is gone from the catalogue; an answer an earlier plan recorded for it is listed as stale
        # (test_classify.HoldTests.test_typed_carry_answer_recorded_under_the_held_version)
        self.assertNotIn('typed-carry', catalog.SLUGS)
        self.assertNotIn('typed-carry', report.WHY_SENTENCES)
        for name in catalog.HOLD_NAMES:
            self.assertTrue(catalog.is_held(name), name)
        with support.held('space-copy'):
            self.assertTrue(catalog.is_held('space-copy'))
            self.assertFalse(catalog.is_held('named-context-copy'))
        with support.no_holds():
            self.assertEqual(catalog.active_holds(), [])
        self.assertTrue(catalog.is_held('named-context-copy'))

    def test_other_vocabularies(self):
        self.assertEqual(len(catalog.WARNING_NAMES), 15)
        self.assertEqual(len(catalog.REFUSAL_CODE_NAMES), 22)
        self.assertIn('existing-conversion', catalog.REFUSAL_CODE_NAMES)
        self.assertEqual(len(catalog.REFUSAL_RULES), 9)
        for item in catalog.REFUSAL_RULES:
            slug = item.heading.lower().replace('.', '').replace(' ', '-')
            self.assertEqual(item.anchor, 'references/decisions.md#' + slug)
        self.assertEqual(list(catalog.CHECK_ORDER), ['V{}'.format(n) for n in range(1, 16)])
        self.assertEqual(catalog.VERDICTS, ('PASS', 'PASS_WITH_RESIDUE', 'FAIL'))
        self.assertEqual(len(catalog.STATUS_REASONS), 18)
        self.assertEqual(catalog.CONSEQUENCE_CLASSES, ('spring-managed', 'plain', 'plain-residue', 'mandatory-import'))


class IdTests(unittest.TestCase):
    def test_site_ids(self):
        value = catalog.site_id('named', 'a/b%c', 'k/1')
        self.assertEqual(value, 'named:a%2Fb%25c/k/1')
        self.assertEqual(catalog.parse_site_id(value), ('named', 'a/b%c', 'k/1'))
        self.assertEqual(catalog.parse_site_id('global:_GLOBAL/com.example.teamboard.title'),
                         ('global', '_GLOBAL', 'com.example.teamboard.title'))

    def test_decision_ids_and_revision(self):
        self.assertEqual(catalog.decision_id('release-mode', None), 'release-mode@module')
        self.assertEqual(catalog.split_decision_id('key-prefix@global:_GLOBAL/a@b'),
                         ('key-prefix', 'global:_GLOBAL/a@b'))
        ids = ['release-mode@module', 'key-prefix@global:_GLOBAL/k']
        expected = hashlib.sha256('\n'.join(ids).encode('utf-8')).hexdigest()[:8]
        self.assertEqual(catalog.plan_revision(ids), expected)


if __name__ == '__main__':
    unittest.main()
