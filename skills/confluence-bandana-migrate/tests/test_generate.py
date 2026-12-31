"""generate and fix-imports: rendered templates, refusals, numbers and keys, the Import-Package edit."""

from __future__ import annotations

import copy
import hashlib
import re
import tempfile
import unittest
from pathlib import Path

import support  # noqa: F401

from bandana import build, catalog, classify, generate, jar, model, planmodel

import plan_fixtures as pf

GLOBAL = pf.context('global', expression='GLOBAL_CONTEXT')
SPACE = pf.context('space', expression='new ConfluenceBandanaContext(space)')
TITLE = pf.PACKAGE + '.title'
BANDANA_SIMPLE_NAMES = sorted(catalog.BANDANA_TYPES)


def java_tokens(source: str):
    """Identifiers and dotted names of Java source, with comments and string and char literals removed."""
    text = re.sub(r'/\*.*?\*/', ' ', source, flags=re.S)
    text = re.sub(r'//[^\n]*', ' ', text)
    text = re.sub(r'"(?:[^"\\\n]|\\.)*"', ' ', text)
    text = re.sub(r"'(?:[^'\\\n]|\\.)'", ' ', text)
    return re.findall(r'[A-Za-z_$][\w$]*(?:\.[A-Za-z_$][\w$]*)*', text)


def string_literals(source: str):
    text = re.sub(r'//[^\n]*', ' ', source)
    return re.findall(r'"((?:[^"\\\n]|\\.)*)"', text)


def method_body(source: str, signature: str) -> str:
    """The text between the braces of the first method or constructor whose declaration contains ``signature``.
    Braces inside comments and string or char literals are not counted."""
    start = source.index(signature)
    open_at = source.index('{', start)
    depth, index = 0, open_at
    while index < len(source):
        char = source[index]
        if source.startswith('//', index):
            index = source.index('\n', index)
            continue
        if source.startswith('/*', index):
            index = source.index('*/', index) + 2
            continue
        if char in '"\'':
            match = re.compile(r'%s(?:[^%s\\\n]|\\.)*%s' % (char, char, char)).match(source, index)
            index = match.end() if match else index + 1
            continue
        if char == '{':
            depth += 1
        elif char == '}':
            depth -= 1
            if depth == 0:
                return source[open_at + 1:index]
        index += 1
    raise AssertionError('unbalanced braces after ' + signature)


def lifted_plan(kind='all-shapes'):
    return pf.sample_plan(kind)


class Workspace:
    """A module tree in a temporary directory, with the hashes a plan would record."""

    def __init__(self, test: unittest.TestCase, files=None):
        self.temp = tempfile.TemporaryDirectory(prefix='bandana-test-')
        test.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name) / 'module'
        pf.write_files(self.root, pf.java_module(files or {}))

    def hash(self, rel):
        return 'sha256:' + hashlib.sha256((self.root / rel).read_bytes()).hexdigest()

    def plan(self, base=None):
        plan = copy.deepcopy(base or lifted_plan())
        plan.module = str(self.root)
        plan.file_hashes = {rel: self.hash(rel) for rel in plan.file_hashes if (self.root / rel).exists()}
        plan.file_hashes['pom.xml'] = self.hash('pom.xml')
        return plan


class HelperFunctionTests(unittest.TestCase):
    def test_java_string(self):
        self.assertEqual(generate.java_string('a"b\\c'), '"a\\"b\\\\c"')
        self.assertEqual(generate.java_string('x\ny\tz\r'), '"x\\ny\\tz\\r"')
        self.assertEqual(generate.java_string('é'), '"\\u00e9"')
        self.assertEqual(generate.java_string('\x01'), '"\\u0001"')
        self.assertEqual(generate.java_string('\U0001F600'), '"\\ud83d\\ude00"')

    def test_marker_key(self):
        short = 'p' * 82
        self.assertEqual(generate.marker_key(short), short + ':bandana-migration')
        long_key = ''.join('k{}'.format(i % 10) for i in range(60))
        self.assertEqual(len(long_key), 120)
        marker = generate.marker_key(long_key)
        self.assertLessEqual(len(marker), catalog.KEY_LIMIT)
        self.assertEqual(len(marker), 91)
        digest = hashlib.sha256(long_key.encode('utf-8')).hexdigest()[:12]
        self.assertEqual(marker, long_key[:60] + '~' + digest + ':bandana-migration')
        self.assertEqual(generate.marker_key('p' * 83), 'p' * 60 + '~' +
                         hashlib.sha256(('p' * 83).encode('utf-8')).hexdigest()[:12] + ':bandana-migration')

    def test_choose_build_number(self):
        self.assertEqual(generate.choose_build_number([]), 1)
        self.assertEqual(generate.choose_build_number([None, -4, 0]), 1)
        self.assertEqual(generate.choose_build_number([3, None, 7]), 8)
        with self.assertRaises(generate.Refused) as caught:
            generate.choose_build_number([2 ** 31 - 1])
        self.assertEqual([r.code for r in caught.exception.refusals], ['build-number-overflow'])

    def test_templates_dir(self):
        self.assertEqual(generate.templates_dir(), support.TEMPLATES_DIR.resolve())
        for name in (generate.TASK_TEMPLATE, generate.READER_TEMPLATE, generate.REGISTRATION_TEMPLATE):
            self.assertTrue((generate.templates_dir() / name).is_file(), name)


class RenderTests(unittest.TestCase):
    def setUp(self):
        self.plan = lifted_plan()
        self.task = generate.render_task(self.plan, 'spring-scanner')
        self.reader = generate.render_reader(self.plan)

    def test_no_placeholder_or_marker_left(self):
        for text in (self.task, self.reader, generate.render_registration(self.plan),
                     generate.render_task(self.plan, 'xml')):
            self.assertNotIn('${', text)
            self.assertNotIn('//#', text)

    def test_task_names_no_bandana_type(self):
        for token in java_tokens(self.task):
            self.assertFalse(catalog.is_bandana_name(token), token)
            for part in token.split('.'):
                self.assertNotIn(part, BANDANA_SIMPLE_NAMES, token)

    def test_presence_check_and_version_gate(self):
        self.assertIn('com.atlassian.bandana.BandanaManager', string_literals(self.task))
        self.assertIn('Class.forName("com.atlassian.bandana.BandanaManager", false', self.task)
        self.assertRegex(self.task, r'majorVersion\(\w+\) >= 11')
        self.assertIn('getVersion()', self.task)
        do_upgrade = self.task[self.task.index('doUpgrade()'):]
        gate = do_upgrade.index('>= 11')
        presence = do_upgrade.index('bandanaIsPresent()')
        failure_path = do_upgrade[presence:do_upgrade.index('final LegacyBandanaReader legacy')]
        self.assertIn('throw new IllegalStateException', failure_path)
        self.assertNotIn('skipped', failure_path)
        self.assertLess(gate, presence)
        self.assertEqual(self.task.count('out.skipped('), 1)

    def test_settings_factory_methods(self):
        used = set(re.findall(r'settings\.(\w+)\(', self.task))
        self.assertTrue(used)
        self.assertLessEqual(used, {'createGlobalSettings', 'createSettingsForKey'})
        self.assertNotIn('createSettingsForNamespace', self.task)

    def test_reader_package_private_in_task_package(self):
        package = self.plan.task.package
        self.assertIn('package {};'.format(package), self.reader)
        self.assertIn('package {};'.format(package), self.task)
        self.assertRegex(self.reader, r'(?m)^final class LegacyBandanaReader\b')
        self.assertNotRegex(self.reader, r'public\s+(final\s+)?class\s+LegacyBandanaReader')
        self.assertNotRegex(self.reader, r'(?m)^@')

    def test_build_number_and_keys(self):
        self.assertIn('BUILD_NUMBER = {};'.format(self.plan.task.build_number), self.task)
        self.assertIn('PLUGIN_KEY = "{}";'.format(pf.PLUGIN_KEY), self.task)
        self.assertIn('MARKER_KEY = "{}";'.format(pf.PLUGIN_KEY + ':bandana-migration'), self.task)

    def test_site_blocks(self):
        for item in generate.covered_sites(self.plan):
            self.assertIn('// site: ' + item.id, self.task)
        self.assertIn('copyValue(settings.createGlobalSettings(), "_GLOBAL", "{0}", () -> legacy.read("_GLOBAL", '
                      '"{0}"), Expected.STRING, out);'.format(TITLE), self.task)
        self.assertIn('for (final String space : legacy.spaceKeys()) {', self.task)
        self.assertIn('legacy.readOwn(space, ', self.task)
        self.assertIn('legacy.readOwn("{}.boards", '.format(pf.PACKAGE), self.task)
        self.assertIn('legacy.readAppContext1(', self.task)
        self.assertIn('for (final String key : legacy.keys("{}.boards")) {{'.format(pf.PACKAGE), self.task)
        self.assertNotRegex(self.task, r'legacy\.read\("(?!_GLOBAL")')
        self.assertIn('Object readAppContext1(final String key) {', self.reader)
        self.assertIn('readGuarded(new {}(), key)'.format(pf.LAYOUT_CONTEXT), self.reader)

    def test_converted_block_has_round_trip(self):
        self.assertIn('Expected.converted({0}.class, {0}::toText, {0}::parse)'.format(pf.LAYOUT), self.task)
        self.assertIn('// bandana-migration: round-trip', self.task)
        self.assertIn('sameValue(original, back', self.task)

    def test_registration_variants(self):
        scanner_task = generate.render_task(self.plan, 'spring-scanner')
        xml_task = generate.render_task(self.plan, 'xml')
        self.assertIn('@ExportAsService(PluginUpgradeTask.class)', scanner_task)
        self.assertNotIn('ComponentLocator', scanner_task)
        self.assertIn('@ComponentImport final PluginSettingsFactory settings', scanner_task)
        self.assertIn('ComponentLocator.getComponent(PluginSettingsFactory.class)', xml_task)
        self.assertNotIn('@Component', xml_task)
        # XML registration: the no-argument constructor makes no lookup; doUpgrade() looks both services up first
        constructor = method_body(xml_task, 'public BandanaMigrationTask()')
        self.assertNotIn('ComponentLocator', constructor)
        upgrade = method_body(xml_task, 'doUpgrade()')
        statements = [s.strip() for s in re.sub(r'//[^\n]*', '', upgrade).split(';') if s.strip()]
        self.assertEqual(statements[:2], ['settings = ComponentLocator.getComponent(PluginSettingsFactory.class)',
                                          'product = ComponentLocator.getComponent(ApplicationProperties.class)'])
        self.assertNotRegex(xml_task, r'private final (PluginSettingsFactory settings|ApplicationProperties product);')
        self.assertNotIn('ComponentLocator', method_body(scanner_task, 'doUpgrade()'))
        registration = generate.render_registration(self.plan)
        self.assertIn('class="{}"'.format(self.plan.task.class_name), registration)
        self.assertIn('interface="com.atlassian.sal.api.upgrade.PluginUpgradeTask"', registration)

    def test_settings_import_unqualified_without_an_extended_import(self):
        self.assertEqual(self.plan.task.extended_factory_imports, [])
        self.assertIsNone(generate.settings_qualifier(self.plan.task))
        self.assertIn('public BandanaMigrationTask(@ComponentImport final PluginSettingsFactory settings,', self.task)
        self.assertNotIn('Qualifier', self.task)

    def test_settings_import_qualified_next_to_an_extended_import(self):
        plan = copy.deepcopy(self.plan)
        plan.task.extended_factory_imports = ['extendedPluginSettingsFactory']
        scanner_task = generate.render_task(plan, 'spring-scanner')
        self.assertIn('import org.springframework.beans.factory.annotation.Qualifier;\n', scanner_task)
        self.assertIn('public BandanaMigrationTask(@ComponentImport @Qualifier("extendedPluginSettingsFactory") '
                      'final PluginSettingsFactory settings,', scanner_task)
        self.assertEqual(scanner_task.count('@Qualifier('), 1)
        self.assertIn('@ComponentImport final ApplicationProperties product', scanner_task)
        self.assertNotIn('ExtendedPluginSettingsFactory', java_tokens(scanner_task))
        # the qualifier changes nothing else in the task
        self.assertEqual(scanner_task.replace('import org.springframework.beans.factory.annotation.Qualifier;\n', '')
                         .replace(' @Qualifier("extendedPluginSettingsFactory")', ''), self.task)
        # the XML variant looks the factory up through ComponentLocator and has no import to qualify
        self.assertEqual(generate.render_task(plan, 'xml'), generate.render_task(self.plan, 'xml'))
        self.assertNotIn('Qualifier', generate.render_task(plan, 'xml'))

    def test_settings_import_under_another_bean_name_is_not_rendered(self):
        plan = copy.deepcopy(self.plan)
        plan.task.extended_factory_imports = ['extendedPluginSettingsFactory', 'mine']
        with self.assertRaises(ValueError):
            generate.settings_qualifier(plan.task)
        with self.assertRaises(ValueError):
            generate.render_task(plan, 'spring-scanner')
        self.assertNotIn('Qualifier', generate.render_task(plan, 'xml'))

    def test_xml_lookups_are_checked_for_null(self):
        xml_task = generate.render_task(self.plan, 'xml')
        upgrade = method_body(xml_task, 'doUpgrade()')
        lookups = upgrade.index('product = ComponentLocator.getComponent(ApplicationProperties.class);')
        check = upgrade.index('if (settings == null || product == null) {')
        branch = method_body(upgrade[check:], 'if (settings == null || product == null)')
        self.assertLess(lookups, check)
        self.assertLess(check, upgrade.index('final Outcome out = new Outcome();'))
        self.assertLess(check, upgrade.index('productVersion()'))
        self.assertIn('finish(new Outcome().failed(', branch)
        self.assertLess(branch.index('finish('), branch.index('throw new IllegalStateException('))
        self.assertNotIn('return', branch)
        self.assertNotIn('settings == null', generate.render_task(self.plan, 'spring-scanner'))

    def test_site_comment_is_printable(self):
        item = copy.deepcopy(generate.covered_sites(self.plan)[0])
        item.id = 'global:_GLOBAL/a\nb\\u000aé'
        line = generate.site_block(item, self.plan, 0)[0]
        self.assertEqual(line, '        // site: global:_GLOBAL/a?b?u000a?')

    def test_listed_prefix_rename_target(self):
        item = copy.deepcopy(next(s for s in generate.covered_sites(self.plan) if s.copy.key_mode == 'listed-prefix'))
        item.copy.target_key = 'new.'
        lines = generate.site_block(item, self.plan, 0)
        self.assertTrue(any('"new." + key.substring({})'.format(len(item.copy.source_key)) in line
                            for line in lines))


SPACE_TITLE = 'space:<space key>/' + pf.PACKAGE + '.space.title'
NAMED_PREFIX = 'named:{0}.boards/{0}.board.<runtime>'.format(pf.PACKAGE)


def answer(option, **params):
    return planmodel.DecisionAnswer(answer=option, source='caller', params=dict(params), revision=None)


def do_upgrade_lines(task):
    """The statements of doUpgrade's try block, between the reader's creation and the marker."""
    body = method_body(task, 'public Collection<Message> doUpgrade()')
    start = body.index('        try {\n', body.index('legacy = new LegacyBandanaReader()'))
    return body[start:body.index('// bandana-migration: outcome-marker')]


class CopiesAndOutcomeTests(unittest.TestCase):
    """The global value a space or named read falls back to is copied and counted; every site and report of the
    plan that the task does not copy is named in the outcome line, so no value is left in Bandana without a word."""

    def setUp(self):
        self.plan = lifted_plan()

    def render(self, plan=None):
        with pf.holds():
            return generate.render_task(plan or self.plan, 'spring-scanner')

    def test_space_site_copies_the_global_value_it_falls_back_to(self):
        task = self.render()
        item = self.plan.site(SPACE_TITLE)
        self.assertTrue(item.copy.fallback_global)
        title = pf.PACKAGE + '.space.title'
        line = ('copyValue(settings.createGlobalSettings(), "_GLOBAL", "{0}", () -> legacy.read("_GLOBAL", "{0}"), '
                'Expected.STRING, out);'.format(title))
        self.assertEqual(task.count(line), 1)
        # after every site's own copy, inside the try block, through copyValue (so counted in the outcome line)
        block = do_upgrade_lines(task)
        self.assertGreater(block.index(line), block.index('for (final String space : legacy.spaceKeys()) {'))
        # a listed-prefix named site: every global key with the prefix
        self.assertIn('for (final String key : legacy.keys("_GLOBAL")) {{\n'
                      '            if (key.startsWith("{}.board.")) {{\n'
                      '                copyValue(settings.createGlobalSettings(), "_GLOBAL", key, () -> '
                      'legacy.read("_GLOBAL", key), Expected.STRING, out);'.format(pf.PACKAGE), task)
        # without the flag there is no global copy of that key
        plain = copy.deepcopy(self.plan)
        plain.site(SPACE_TITLE).copy.fallback_global = False
        self.assertNotIn(line, self.render(plain))

    def test_fallback_copy_written_once(self):
        # two sites that fall back to the same global key, and a covered global site of the same key and target
        plan = copy.deepcopy(self.plan)
        twin = copy.deepcopy(plan.site(SPACE_TITLE))
        twin.id = 'supplied-string:<supplied>/' + pf.PACKAGE + '.space.title'
        twin.context_kind = 'supplied-string'
        plan.sites.append(twin)
        title = pf.PACKAGE + '.space.title'
        line = 'copyValue(settings.createGlobalSettings(), "_GLOBAL", "{}"'.format(title)
        self.assertEqual(self.render(plan).count(line), 1)
        global_site = copy.deepcopy(next(s for s in plan.sites if s.id == 'global:_GLOBAL/' + TITLE))
        global_site.id, global_site.key = 'global:_GLOBAL/' + title, title
        global_site.copy.source_key = global_site.copy.target_key = title
        plan.sites.append(global_site)
        self.assertEqual(self.render(plan).count(line), 1)
        self.assertIn('// site: global:_GLOBAL/' + title, self.render(plan))

    def test_sites_the_task_does_not_copy_are_named(self):
        plan = copy.deepcopy(self.plan)
        reported = 'code:{}.BoardReporting/-'.format(pf.PACKAGE)
        self.assertEqual(generate.not_copied(plan), [(reported, 'report only: sql')])
        task = self.render(plan)
        skip = 'out.skip("{}", "not copied by this task (report only: sql)");'.format(reported)
        block = do_upgrade_lines(task)
        self.assertEqual(block.count(skip), 1)
        self.assertGreater(block.index(skip), block.rindex('copyValue('))
        # a site that is not covered: open decision, held, an answer without a copy, no copy at all
        open_site = plan.site(SPACE_TITLE)
        open_site.covered_by_task = False
        decision = plan.decision(open_site.decisions[0])
        decision.state, decision.blocking = 'open', True
        self.assertIn((SPACE_TITLE, 'decision open: ' + decision.slug), generate.not_copied(plan))
        self.assertNotIn('// site: ' + SPACE_TITLE, self.render(plan))
        self.assertIn('out.skip("{}", "not copied by this task (decision open: {})");'.format(
            SPACE_TITLE, decision.slug), self.render(plan))
        decision.state, decision.blocking = 'answered', False
        open_site.held_by = ['space-copy']
        with pf.holds('space-copy'):
            self.assertIn((SPACE_TITLE, 'held: space-copy'), generate.not_copied(plan))
        open_site.held_by = []
        decision.slug = 'existing-new-store'
        decision.answer = planmodel.DecisionAnswer('skip-copy', 'user', {}, None)
        self.assertIn((SPACE_TITLE, 'answer existing-new-store: skip-copy'), generate.not_copied(plan))
        decision.answer = None
        open_site.copy = None
        self.assertIn((SPACE_TITLE, 'no copy is generated for this site'), generate.not_copied(plan))

    def test_covered_site_whose_fallback_is_not_copied_is_named(self):
        # an app context with a parent: its reads can find values of the parent, which no copy of this task writes
        plan = copy.deepcopy(self.plan)
        app_site = next(s for s in plan.sites if s.copy is not None and s.copy.read_mode == 'app-context')
        self.assertNotIn((app_site.id, 'values its reads find outside its own context are not copied'),
                         generate.not_copied(plan))
        app_site.secondary.append('fallback-read')
        self.assertIn((app_site.id, 'values its reads find outside its own context are not copied'),
                      generate.not_copied(plan))

    def lifted(self, findings, answers):
        with pf.holds():
            return classify.build_plan(pf.scan_result(findings), answers)

    def test_listed_loops_skip_the_keys_of_sites_the_task_does_not_copy(self):
        prefix = pf.PACKAGE + '.board.'
        listed = pf.key(None, kind='runtime', prefix=prefix, expression='P + id')
        token = 'global:_GLOBAL/' + prefix + 'apitoken'
        secret = [pf.read(pf.BOARD_SETTINGS, 10, GLOBAL, pf.key(prefix + 'apitoken')),
                  pf.finding('secret.hint', pf.BOARD_SETTINGS, 10, facts={'word': 'token'})]
        skip_token = 'key.startsWith("{0}") && !key.equals("{0}apitoken")'.format(prefix)
        # a secret global literal under a space site's listed prefix: the fallback loop skips it, and the outcome
        # line names the global report and the space site whose reads fall back to it
        space_id = 'space:<space key>/' + prefix + '<runtime>'
        plan = self.lifted([pf.read(pf.SPACE_SETTINGS, 5, SPACE, listed)] + secret,
                           {'key-scheme@' + space_id: answer('keep')})
        self.assertEqual(plan.site(token).reason, 'secret')
        task = self.render(plan)
        fallback = task[task.index('// global value the reads of this site fall back to'):]
        self.assertIn('for (final String key : legacy.keys("_GLOBAL")) {\n            if (' + skip_token + ') {',
                      fallback)
        self.assertNotIn('"{}apitoken"'.format(prefix), task.replace('!key.equals("{}apitoken")'.format(prefix), ''
                                                                     ).split('// not copied by this task')[0])
        self.assertEqual(generate.not_copied(plan), [
            (token, 'report only: secret'),
            (space_id, generate.FALLBACK_NOT_COPIED_REASON + token)])
        # the space site's own loop lists each space, another context: no exclusion there
        self.assertIn('for (final String key : legacy.keys(space)) {\n                if (key.startsWith("'
                      + prefix + '")) {', task)
        # the same under a global listed site (its own loop over the global context)
        global_id = 'global:_GLOBAL/' + prefix + '<runtime>'
        plan = self.lifted([pf.read(pf.BOARD_SETTINGS, 5, GLOBAL, listed)] + secret,
                           {'key-scheme@' + global_id: answer('keep')})
        task = self.render(plan)
        own = task[task.index('// site: ' + global_id):]
        self.assertIn('    if (' + skip_token + ') {', own.split('// not copied')[0])
        # a secret space literal under a space listed prefix: the space loop skips it
        plan = self.lifted([pf.read(pf.SPACE_SETTINGS, 5, SPACE, listed),
                            pf.read(pf.SPACE_SETTINGS, 7, SPACE, pf.key(prefix + 'apitoken')),
                            pf.finding('secret.hint', pf.SPACE_SETTINGS, 7, facts={'word': 'token'})],
                           {'key-scheme@' + space_id: answer('keep')})
        self.assertEqual(plan.site('space:<space key>/' + prefix + 'apitoken').reason, 'secret')
        self.assertIn('for (final String key : legacy.keys(space)) {\n                if (' + skip_token + ') {',
                      self.render(plan))
        # a space report under a space listed prefix: the space loop skips it; a longer prefix too; a site whose
        # pattern covers the whole loop is not an exclusion
        exclusions = generate.loop_exclusions
        plan = copy.deepcopy(self.plan)
        space_report = copy.deepcopy(plan.site(SPACE_TITLE))
        space_report.id = 'space:<space key>/' + prefix + 'secret'
        space_report.key, space_report.handling, space_report.covered_by_task = prefix + 'secret', 'report', False
        space_report.copy = None
        plan.reports.append(space_report)
        longer = copy.deepcopy(space_report)
        longer.id, longer.key = 'space:<space key>/' + prefix + 'x.<runtime>', prefix + 'x.<runtime>'
        plan.reports.append(longer)
        wider = copy.deepcopy(space_report)
        wider.id, wider.key = 'space:<space key>/' + pf.PACKAGE + '.<runtime>', pf.PACKAGE + '.<runtime>'
        plan.reports.append(wider)
        self.assertEqual(exclusions(plan, '<space key>', prefix),
                         [('literal', prefix + 'secret'), ('prefix', prefix + 'x.')])
        self.assertEqual(exclusions(plan, '_GLOBAL', prefix), [])
        self.assertEqual(exclusions(plan, pf.PACKAGE + '.boards', prefix), [])
        # a named site of the same context string, uncovered: excluded from that context's loop only
        named = copy.deepcopy(space_report)
        named.id = 'named:{}.boards/{}secret'.format(pf.PACKAGE, prefix)
        named.context_kind, named.namespace = 'named', pf.PACKAGE + '.boards'
        plan.reports.append(named)
        self.assertEqual(exclusions(plan, pf.PACKAGE + '.boards', prefix), [('literal', prefix + 'secret')])
        self.assertEqual(generate.listed_condition('p.', [('literal', 'p.a'), ('prefix', 'p.b.')]),
                         'key.startsWith("p.") && !key.equals("p.a") && !key.startsWith("p.b.")')

    def test_literal_space_site_under_a_reported_global_prefix_copies_no_global_value(self):
        prefix = pf.PACKAGE + '.board.'
        owner = prefix + 'owner'
        global_id = 'global:_GLOBAL/' + prefix + '<runtime>'
        space_id = 'space:<space key>/' + owner
        plan = self.lifted([pf.read(pf.SPACE_SETTINGS, 5, SPACE, pf.key(owner)),
                            pf.read(pf.BOARD_SETTINGS, 10, GLOBAL, pf.key(None, kind='runtime', prefix=prefix,
                                                                          expression='P + id'))],
                           {'key-scheme@' + global_id: answer('report-only')})
        task = self.render(plan)
        self.assertNotIn('copyValue(settings.createGlobalSettings(), "_GLOBAL", "{}"'.format(owner), task)
        self.assertIn('// site: ' + space_id, task)
        self.assertEqual(generate.not_copied(plan), [
            (global_id, 'report only: answered-report-only'),
            (space_id, generate.FALLBACK_NOT_COPIED_REASON + global_id)])

    def test_covered_app_context_with_a_parent_is_named_whatever_the_global_keys(self):
        plan = copy.deepcopy(self.plan)
        app_site = next(s for s in plan.sites if s.copy is not None and s.copy.read_mode == 'app-context')
        app_site.secondary.append('fallback-read')
        covered_global = next(s for s in plan.sites if s.covered_by_task and s.context_kind == 'global')
        app_site.key = covered_global.key
        self.assertIn((app_site.id, generate.APP_PARENT_REASON), generate.not_copied(plan))

    def test_code_report_names_the_keys_of_its_calls(self):
        plan = copy.deepcopy(self.plan)
        reported = plan.site('code:{}.BoardReporting/-'.format(pf.PACKAGE))
        reported.reason, reported.code_keys = 'context-unresolved', [pf.PACKAGE + '.strict-mode']
        self.assertIn((reported.id, 'report only: context-unresolved (keys: {}.strict-mode)'.format(pf.PACKAGE)),
                      generate.not_copied(plan))

    def test_marker_length_estimate(self):
        template = (generate.templates_dir() / generate.TASK_TEMPLATE).read_text(encoding='utf-8')
        self.assertIn('MARKER_VALUE_LIMIT = {};'.format(generate.MARKER_VALUE_LIMIT), template)
        plan = copy.deepcopy(self.plan)
        text = generate.outcome_static_text(plan)
        self.assertEqual(text, 'completed; copied=0, kept=0, absent=0, unreadable=0, skipped=1, failed=0; '
                               'code:{}.BoardReporting/- not copied by this task (report only: sql)'.format(pf.PACKAGE))
        self.assertFalse(generate.marker_may_be_cut(plan))
        template_report = plan.site('code:{}.BoardReporting/-'.format(pf.PACKAGE))
        for number in range(14):
            extra = copy.deepcopy(template_report)
            extra.id = 'code:{}.BoardReporting{:02d}WithALongerClassNameThanUsual/-'.format(pf.PACKAGE, number)
            plan.reports.append(extra)
        self.assertGreaterEqual(len(generate.outcome_static_text(plan)), generate.MARKER_WARN_LENGTH)
        self.assertTrue(generate.marker_may_be_cut(plan))

    def test_task_with_every_site_copied_names_nothing(self):
        # every site covered and no report: no not-copied line (the generated source of such a module is unchanged)
        plan = lifted_plan('global-string')
        self.assertEqual(generate.not_copied(plan), [])
        self.assertNotIn('out.skip(', do_upgrade_lines(self.render(plan)))
        self.assertNotIn('// global value', self.render(plan))


class GenerateTests(unittest.TestCase):
    def refusal_codes(self, plan, root):
        with self.assertRaises(generate.Refused) as caught:
            generate.generate(plan, root)
        return [r.code for r in caught.exception.refusals]

    def test_writes_and_dry_run(self):
        space = Workspace(self)
        plan = space.plan()
        with pf.holds():
            preview = generate.generate(plan, space.root, dry_run=True)
            self.assertEqual(preview.result, 'dry-run')
            self.assertFalse((space.root / classify.task_paths(plan.task)[0]).exists())
            written = generate.generate(plan, space.root)
        self.assertEqual(written.result, 'written')
        task_path, reader_path = classify.task_paths(plan.task)
        self.assertEqual(sorted(f.path for f in written.files), sorted([task_path, reader_path]))
        self.assertEqual(preview.preview[task_path], (space.root / task_path).read_text(encoding='utf-8'))
        self.assertTrue(all(f.action == 'create' for f in written.files))
        for change in written.files:
            self.assertEqual(change.sha256, space.hash(change.path))

    def test_refused_while_held_today(self):
        space = Workspace(self)
        self.assertIn('held', self.refusal_codes(space.plan(), space.root))

    def test_space_site_refused_while_space_copy_held(self):
        space = Workspace(self)
        with pf.holds('space-copy'):
            codes = self.refusal_codes(space.plan(), space.root)
        self.assertEqual(codes.count('held'), 1)

    def test_xml_registration_and_the_task_are_not_held(self):
        # registration without Spring Scanner has no hold of its own, and the task is generated in this version:
        # with no site hold active, generate writes the XML-registered task without a held refusal
        space = Workspace(self, {'src/main/resources/META-INF/spring/context.xml': '<beans></beans>\n'})
        plan = space.plan(lifted_plan('global-string'))
        plan.task.registration = 'xml'
        plan.task.spring_xml = 'src/main/resources/META-INF/spring/context.xml'
        plan.file_hashes[plan.task.spring_xml] = space.hash(plan.task.spring_xml)
        self.assertNotIn('generated-task', catalog.HOLDS)
        preview = generate.generate(plan, space.root, dry_run=True)
        self.assertEqual(preview.result, 'dry-run')
        self.assertFalse(preview.refusals)

    def test_extended_import_under_another_bean_name_is_refused(self):
        space = Workspace(self, {'src/main/resources/META-INF/spring/context.xml': '<beans></beans>\n'})
        plan = space.plan()
        self.assertEqual(plan.task.registration, 'spring-scanner')
        plan.task.extended_factory_imports = ['mine']
        with pf.holds():
            with self.assertRaises(generate.Refused) as caught:
                generate.generate(plan, space.root, dry_run=True)
            self.assertEqual([r.code for r in caught.exception.refusals], ['registration-unavailable'])
            self.assertIn('mine', caught.exception.refusals[0].detail)
            plan.task.extended_factory_imports = ['extendedPluginSettingsFactory']
            preview = generate.generate(plan, space.root, dry_run=True)
            self.assertIn('@ComponentImport @Qualifier("extendedPluginSettingsFactory") final PluginSettingsFactory',
                          preview.preview[classify.task_paths(plan.task)[0]])
            # the XML variant has no import to qualify, so the bean name does not stop it
            plan.task.extended_factory_imports = ['mine']
            plan.task.registration = 'xml'
            plan.task.spring_xml = 'src/main/resources/META-INF/spring/context.xml'
            plan.file_hashes[plan.task.spring_xml] = space.hash(plan.task.spring_xml)
            xml_preview = generate.generate(plan, space.root, dry_run=True)
        self.assertEqual(xml_preview.result, 'dry-run')
        self.assertNotIn('Qualifier', xml_preview.preview[classify.task_paths(plan.task)[0]])
        with pf.holds():
            self.assertEqual(generate.generate(plan, space.root, dry_run=True).result, 'dry-run')

    def test_other_settings_factory_bean_is_refused(self):
        # a PluginSettingsFactory import under another bean name, an <osgi:reference> of either factory, or an
        # import that depends on a Spring profile: the task's own unqualified import is not a tested form next to it
        space = Workspace(self, {'src/main/resources/META-INF/spring/context.xml': '<beans></beans>\n'})
        plan = space.plan()
        plan.task.other_settings_factory_beans = ['com.atlassian.sal.api.pluginsettings.PluginSettingsFactory#foo '
                                                  '(index imports)']
        with pf.holds():
            with self.assertRaises(generate.Refused) as caught:
                generate.generate(plan, space.root, dry_run=True)
            self.assertEqual([r.code for r in caught.exception.refusals], ['registration-unavailable'])
            self.assertIn('PluginSettingsFactory#foo', caught.exception.refusals[0].detail)
            with self.assertRaises(ValueError):
                generate.render_task(plan, 'spring-scanner')
            plan.task.registration = 'xml'
            plan.task.spring_xml = 'src/main/resources/META-INF/spring/context.xml'
            plan.file_hashes[plan.task.spring_xml] = space.hash(plan.task.spring_xml)
            self.assertEqual(generate.generate(plan, space.root, dry_run=True).result, 'dry-run')

    def test_qualifier_import_missing_is_refused(self):
        space = Workspace(self)
        plan = space.plan()
        plan.task.extended_factory_imports = ['extendedPluginSettingsFactory']
        for value in ('absent', 'optional', None):
            with self.subTest(qualifier_import=value):
                plan.task.qualifier_import = value
                with pf.holds():
                    with self.assertRaises(generate.Refused) as caught:
                        generate.generate(plan, space.root, dry_run=True)
                self.assertEqual([r.code for r in caught.exception.refusals], ['qualifier-import-missing'])
                self.assertIn('org.springframework.beans.factory.annotation', caught.exception.refusals[0].detail)
        # without an Extended import the task carries no qualifier and needs no such import
        plan.task.extended_factory_imports = []
        with pf.holds():
            preview = generate.generate(plan, space.root, dry_run=True)
        self.assertNotIn('Qualifier', preview.preview[classify.task_paths(plan.task)[0]])

    def test_copy_the_task_could_not_compile_is_refused(self):
        # a decode method that returns Object, a codec class that is not public, a value of unknown type: the plan
        # covers no site, generate refuses with the site's code and writes nothing
        encode = model.MethodFact('write', ['public', 'static'], [pf.LAYOUT], catalog.STRING, False)
        decode = model.MethodFact('read', ['public', 'static'], [catalog.STRING], pf.LAYOUT, False)
        returns_object = model.MethodFact('read', ['public', 'static'], [catalog.STRING], 'java.lang.Object', False)
        codec = pf.PACKAGE + '.LayoutCodec'
        cases = [('decode returns Object', [encode, returns_object], ['public'], pf.LAYOUT, 'codec-unusable'),
                 ('codec not public', [encode, decode], [], pf.LAYOUT, 'codec-unusable'),
                 ('unknown value type', [encode, decode], ['public'], None, 'value-type-unknown'),
                 ('fits', [encode, decode], ['public'], pf.LAYOUT, None)]
        layout_key = pf.PACKAGE + '.layout'
        for name, methods, modifiers, value_type, code in cases:
            with self.subTest(name):
                findings = [pf.read(pf.BOARD_SETTINGS, 10, GLOBAL, pf.key(TITLE)),
                            pf.read(pf.BOARD_SETTINGS, 20, GLOBAL, pf.key(layout_key), value_type)]
                classes = [pf.source_class(pf.LAYOUT, modifiers=['public']),
                           pf.source_class(codec, modifiers=modifiers, methods=methods)]
                scan = pf.scan_result(findings, source_classes=classes)
                convert = planmodel.DecisionAnswer('app-codec', 'caller',
                                                   {'encode': codec + '#write', 'decode': codec + '#read'}, None)
                with pf.holds():
                    built = classify.build_plan(scan, {'value-format@global:_GLOBAL/' + layout_key: convert})
                space = Workspace(self)
                plan = space.plan(built)
                with pf.holds():
                    if code is None:
                        self.assertEqual(generate.generate(plan, space.root, dry_run=True).result, 'dry-run')
                        continue
                    codes = self.refusal_codes(plan, space.root)
                self.assertIn(code, codes)
                self.assertIn('no-covered-sites', codes)
                self.assertEqual([r.code for r in generate.task_refusals(plan)], [code])
                self.assertFalse((space.root / classify.task_paths(plan.task)[0]).exists())
        with self.assertRaises(ValueError):
            plan = lifted_plan()
            plan.sites[0].copy.problem = {'kind': 'other', 'detail': 'x'}
            generate.copy_problem_refusals(plan)

    def test_every_refusal_code(self):
        space = Workspace(self)
        base = space.plan()

        def codes(mutate, holds=()):
            plan = copy.deepcopy(base)
            mutate(plan)
            with pf.holds(*holds):
                try:
                    generate.generate(plan, space.root, dry_run=True)
                except generate.Refused as refused:
                    return [r.code for r in refused.refusals]
            return []

        def status(plan):
            plan.status = 'uncertain'

        def stale(plan):
            plan.file_hashes['src/main/java/Gone.java'] = pf.sha('gone')

        def open_decision(plan):
            covered = generate.covered_sites(plan)[0]
            decision = plan.decision(covered.decisions[0])
            decision.state, decision.blocking = 'open', True

        def no_registration(plan):
            plan.task.registration = None

        def no_sites(plan):
            for item in plan.sites:
                item.covered_by_task = False

        def no_key(plan):
            plan.task.plugin_key = None

        def overflow(plan):
            plan.task.build_number = 2 ** 31

        def excluded(plan):
            plan.excluded = [model.Exclusion(package=pf.PACKAGE, path=None, source='caller', codes={})]

        def codec(plan):
            item = next(s for s in generate.covered_sites(plan) if s.copy.expected == 'CONVERTED')
            item.copy.codec = {'type': pf.LAYOUT, 'encode': '', 'decode': ''}

        def shape(plan):
            item = next(s for s in generate.covered_sites(plan) if s.copy.read_mode == 'app-context')
            item.copy.app_context['construction'] = 'new {}(settings)'.format(pf.LAYOUT_CONTEXT)

        def problem(kind):
            def mutate(plan):
                item = next(s for s in generate.covered_sites(plan) if s.copy.expected == 'CONVERTED')
                item.copy.problem = {'kind': kind, 'detail': 'detail'}
            return mutate

        def exists(plan):
            target = space.root / classify.task_paths(plan.task)[0]
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text('class Existing {}\n', encoding='utf-8')

        def mismatch(plan):
            exists(plan)
            plan.file_hashes[classify.task_paths(plan.task)[0]] = pf.sha('older')

        self.assertEqual(codes(lambda plan: None), [])
        self.assertEqual(codes(lambda plan: None, holds=('generated-task',)), [])
        self.assertIn('held', codes(lambda plan: None, holds=('space-copy',)))
        self.assertIn('plan-status', codes(status))
        self.assertIn('stale-plan', codes(stale))
        self.assertIn('open-blocking-decision', codes(open_decision))
        self.assertIn('registration-unavailable', codes(no_registration))
        self.assertIn('no-covered-sites', codes(no_sites))
        self.assertIn('plugin-key-unknown', codes(no_key))
        self.assertIn('build-number-overflow', codes(overflow))
        self.assertIn('quarantine-in-exclusion', codes(excluded))
        self.assertIn('codec-missing', codes(codec))
        self.assertIn('unsupported-shape', codes(shape))
        self.assertIn('value-type-unknown', codes(problem('value-type')))
        self.assertIn('codec-unusable', codes(problem('codec')))
        self.assertIn('codec-missing', codes(problem('codec-missing')))
        self.assertIn('unsupported-shape', codes(problem('app-context')))
        self.assertIn('file-exists', codes(exists))
        target = space.root / classify.task_paths(base.task)[0]
        target.unlink()
        self.assertIn('hash-mismatch', codes(mismatch))
        target.unlink()

    def test_quarantine_segment_matching(self):
        space = Workspace(self)
        plan = space.plan()
        plan.excluded = [model.Exclusion(package=pf.PACKAGE + '.bandanamigrationx', path=None, source='caller',
                                         codes={})]
        with pf.holds():
            self.assertEqual(generate.generate(plan, space.root, dry_run=True).result, 'dry-run')

    def test_xml_registration_written(self):
        xml = ('<?xml version="1.0" encoding="UTF-8"?>\n'
               '<beans xmlns="http://www.springframework.org/schema/beans"\n'
               '       xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance"\n'
               '       xsi:schemaLocation="http://www.springframework.org/schema/beans '
               'http://www.springframework.org/schema/beans/spring-beans.xsd">\n'
               '</beans>\n')
        rel = 'src/main/resources/META-INF/spring/plugin-context.xml'
        space = Workspace(self, {rel: xml})
        plan = space.plan()
        plan.task.registration = 'xml'
        plan.task.spring_xml = rel
        plan.file_hashes[rel] = space.hash(rel)
        with pf.holds():
            result = generate.generate(plan, space.root)
        self.assertIn(rel, [f.path for f in result.files])
        text = (space.root / rel).read_text(encoding='utf-8')
        self.assertIn('xmlns:osgi="{}"'.format(generate.OSGI_NAMESPACE), text)
        self.assertIn(generate.OSGI_SCHEMA, text)
        self.assertIn('<bean id="bandanaMigrationTask" class="{}"/>'.format(plan.task.class_name), text)
        self.assertTrue(text.rstrip().endswith('</beans>'))
        self.assertTrue(text.startswith('<?xml version="1.0" encoding="UTF-8"?>\n<beans '))
        task_text = (space.root / classify.task_paths(plan.task)[0]).read_text(encoding='utf-8')
        self.assertIn('ComponentLocator.getComponent(ApplicationProperties.class)', task_text)

    def test_insert_registration_keeps_existing_namespace(self):
        xml = '<beans xmlns:osgi="{}">\n</beans>\n'.format(generate.OSGI_NAMESPACE)
        result = generate.insert_registration(xml, '    <bean id="x"/>\n')
        self.assertEqual(result, '<beans xmlns:osgi="{}">\n    <bean id="x"/>\n</beans>\n'.format(
            generate.OSGI_NAMESPACE))
        with self.assertRaises(ValueError):
            generate.insert_registration('<beans xmlns:osgi="http://example.com/other"></beans>', '<bean/>')

    def test_osgi_namespace_is_the_tested_one(self):
        # the tested registration bound the osgi prefix to the Spring DM URI; the Gemini Blueprint "service" URI has
        # no namespace handler in Confluence, and with it the plugin was disabled
        self.assertEqual(generate.OSGI_NAMESPACE, 'http://www.springframework.org/schema/osgi')
        self.assertEqual(generate.OSGI_SCHEMA, 'http://www.springframework.org/schema/osgi/spring-osgi.xsd')
        xml = ('<beans xmlns="http://www.springframework.org/schema/beans"\n'
               '       xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance"\n'
               '       xsi:schemaLocation="http://www.springframework.org/schema/beans '
               'http://www.springframework.org/schema/beans/spring-beans.xsd">\n</beans>\n')
        text = generate.insert_registration(xml, generate.render_registration(lifted_plan()))
        self.assertIn('xmlns:osgi="http://www.springframework.org/schema/osgi"', text)
        self.assertIn('http://www.springframework.org/schema/osgi http://www.springframework.org/schema/osgi/'
                      'spring-osgi.xsd"', text)
        self.assertNotIn('gemini', text)
        with self.assertRaises(ValueError):
            generate.insert_registration(
                '<beans xmlns:osgi="http://www.eclipse.org/gemini/blueprint/schema/service"></beans>', '<bean/>')


POM_TEMPLATE = '''<project>
    <build>
        <plugins>
            <plugin>
                <artifactId>confluence-maven-plugin</artifactId>
                <configuration>
                    <instructions>
                        <Atlassian-Plugin-Key>com.example.teamboard</Atlassian-Plugin-Key>
{instruction}                    </instructions>
                </configuration>
            </plugin>
        </plugins>
    </build>
</project>
'''


def import_block(lines):
    body = ''.join('                            {}\n'.format(line) for line in lines)
    return '                        <Import-Package>\n{}                        </Import-Package>\n'.format(body)


def manifest_scan(resolutions, refs=(catalog.BANDANA_MANAGER,)):
    imports = [model.ManifestImport(package=p, resolution=r, raw=p) for p, r in resolutions.items()]
    facts = pf.jar_facts(bandana_imports=imports)
    classes = [pf.jar_class(pf.PACKAGE + '.Reader', bandana_refs=list(refs))]
    return jar.JarScan(facts=facts, classes=classes, findings=[], incomplete=[], excluded_counts={})


class FixImportsTests(unittest.TestCase):
    def workspace(self, pom_text):
        space = Workspace(self)
        (space.root / 'pom.xml').write_text(pom_text, encoding='utf-8')
        plan = space.plan(lifted_plan('global-string'))
        return space, plan

    def run_fix(self, pom_text, jar_scan, *, mutate=None, holds=()):
        space, plan = self.workspace(pom_text)
        if mutate:
            mutate(plan)
        with pf.holds(*holds):
            result = generate.fix_imports(plan, space.root, jar_scan)
        return space, result

    def refused(self, pom_text, jar_scan, **kw):
        with self.assertRaises(generate.Refused) as caught:
            self.run_fix(pom_text, jar_scan, **kw)
        return [r.code for r in caught.exception.refusals]

    def test_bare_star_is_edited(self):
        pom_text = POM_TEMPLATE.format(instruction=import_block(['com.example.shared.*,', '*']))
        space, result = self.run_fix(pom_text, manifest_scan({'com.atlassian.bandana': 'mandatory'}))
        self.assertEqual(result.result, 'written')
        text = (space.root / 'pom.xml').read_text(encoding='utf-8')
        expected = pom_text.replace(
            '                            *\n',
            '                            ' + generate.OPTIONAL_ENTRIES + ',\n                            *\n')
        self.assertEqual(text, expected)

    def test_explicit_entries_replaced(self):
        pom_text = POM_TEMPLATE.format(instruction=import_block([
            'com.example.shared.*,', 'com.atlassian.bandana;version="[1,2)",',
            'com.atlassian.confluence.setup.bandana.*,', '*']))
        space, result = self.run_fix(pom_text, manifest_scan({'com.atlassian.bandana': 'mandatory'}))
        text = (space.root / 'pom.xml').read_text(encoding='utf-8')
        self.assertIn('                            com.example.shared.*,\n                            '
                      + generate.OPTIONAL_ENTRIES + ',\n                            *\n', text)
        self.assertNotIn('version="[1,2)"', text)
        self.assertEqual(text.count('com.atlassian.confluence.setup.bandana'), 1)

    def test_single_line_instruction(self):
        instruction = '                        <Import-Package>com.atlassian.*,*</Import-Package>\n'
        pom_text = POM_TEMPLATE.format(instruction=instruction)
        space, _result = self.run_fix(pom_text, manifest_scan({'com.atlassian.bandana': 'mandatory'}))
        text = (space.root / 'pom.xml').read_text(encoding='utf-8')
        self.assertIn('<Import-Package>{},com.atlassian.*,*</Import-Package>'.format(generate.OPTIONAL_ENTRIES),
                      text)

    def test_nothing_needed(self):
        pom_text = POM_TEMPLATE.format(instruction=import_block([
            'com.example.shared.*,', 'com.atlassian.bandana.*;resolution:=optional,',
            'com.atlassian.confluence.setup.bandana.*;resolution:=optional,', '*']))
        _space, result = self.run_fix(pom_text, manifest_scan({'com.atlassian.bandana': 'optional'}))
        self.assertEqual(result.result, 'nothing-needed')

    def test_pom_manifest_disagree(self):
        pom_text = POM_TEMPLATE.format(instruction=import_block([
            'com.atlassian.bandana.*;resolution:=optional,',
            'com.atlassian.confluence.setup.bandana.*;resolution:=optional,', '*']))
        self.assertEqual(self.refused(pom_text, manifest_scan({'com.atlassian.bandana': 'mandatory'})),
                         ['pom-manifest-disagree'])
        self.assertEqual(self.refused(pom_text, manifest_scan({})), ['pom-manifest-disagree'])

    def test_refusals(self):
        no_instruction = POM_TEMPLATE.format(instruction='')
        mandatory = manifest_scan({'com.atlassian.bandana': 'mandatory'})
        self.assertIn('no-instruction', self.refused(no_instruction, mandatory))
        self.assertIn('no-jar', self.refused(POM_TEMPLATE.format(instruction=import_block(['*'])), None))
        # no hold stops fix-imports: the task is generated in this version
        _space, result = self.run_fix(POM_TEMPLATE.format(instruction=import_block(['*'])), mandatory,
                                      holds=catalog.HOLD_NAMES)
        self.assertEqual(result.result, 'written')

        def no_task(plan):
            plan.task = None
        self.assertIn('no-conversion-release', self.refused(POM_TEMPLATE.format(instruction=import_block(['*'])),
                                                            mandatory, mutate=no_task))

        def stale_hash(plan):
            plan.file_hashes['pom.xml'] = pf.sha('older')
        self.assertIn('hash-mismatch', self.refused(POM_TEMPLATE.format(instruction=import_block(['*'])),
                                                    mandatory, mutate=stale_hash))

    def test_add_explicit_instruction(self):
        pom_text = POM_TEMPLATE.format(instruction='')

        def answered(plan):
            plan.decisions.append(planmodel.Decision(
                id='import-instruction@module', display=99, slug='import-instruction', scope='module', site=None,
                options=['add-explicit-instruction', 'report-only'], default=None, default_held_by=None,
                blocking=False, state='answered',
                answer=planmodel.DecisionAnswer('add-explicit-instruction', 'user', {}, None), held_by=[],
                consequence=None))
        space, result = self.run_fix(pom_text, manifest_scan({'com.atlassian.bandana': 'mandatory'}),
                                     mutate=answered)
        self.assertEqual(result.result, 'written')
        text = (space.root / 'pom.xml').read_text(encoding='utf-8')
        self.assertIn('<Import-Package>{},*</Import-Package>'.format(generate.OPTIONAL_ENTRIES), text)
        self.assertEqual(text.replace('\n                        <Import-Package>{},*</Import-Package>'.format(
            generate.OPTIONAL_ENTRIES), ''), pom_text)

    def test_inherited_instruction(self):
        parent = POM_TEMPLATE.format(instruction=import_block(['*'])).replace(
            '<project>', '<project>\n    <groupId>com.example</groupId>\n    <artifactId>parent</artifactId>\n'
                         '    <version>1</version>\n    <packaging>pom</packaging>')
        child = ('<project>\n    <parent>\n        <groupId>com.example</groupId>\n        <artifactId>parent'
                 '</artifactId>\n        <version>1</version>\n        <relativePath>../pom.xml</relativePath>\n'
                 '    </parent>\n    <artifactId>teamboard</artifactId>\n</project>\n')
        space = Workspace(self)
        (space.root / 'pom.xml').write_text(parent, encoding='utf-8')
        (space.root / 'child').mkdir()
        (space.root / 'child' / 'pom.xml').write_text(child, encoding='utf-8')
        plan = space.plan(lifted_plan('global-string'))
        plan.build['pom'] = 'child/pom.xml'
        plan.file_hashes['child/pom.xml'] = space.hash('child/pom.xml')
        info = build.read_pom(space.root / 'child' / 'pom.xml', space.root)
        self.assertIsNotNone(info.import_instruction)
        self.assertTrue(info.import_instruction.inherited)
        with self.assertRaises(generate.Refused) as caught:
            generate.fix_imports(plan, space.root, manifest_scan({'com.atlassian.bandana': 'mandatory'}))
        self.assertIn('inherited-instruction', [r.code for r in caught.exception.refusals])

if __name__ == '__main__':
    unittest.main()
