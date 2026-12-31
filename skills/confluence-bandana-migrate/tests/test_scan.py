"""The scan pipeline: walking, default and caller exclusions, finding IDs, build logs, jars, hashes and determinism."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

import support  # noqa: F401

import classfile_builder as cb
from bandana import build, catalog, classify, model, report
from bandana import jar as jars
from bandana import scan as scanner

import plan_fixtures as pf

BOARD_SETTINGS = '''package com.example.teamboard;

import com.atlassian.bandana.BandanaManager;
import com.atlassian.confluence.setup.bandana.ConfluenceBandanaContext;

public class BoardSettings {
    private final BandanaManager bandanaManager;

    public BoardSettings(BandanaManager bandanaManager) {
        this.bandanaManager = bandanaManager;
    }

    public String title() {
        return (String) bandanaManager.getValue(ConfluenceBandanaContext.GLOBAL_CONTEXT, "com.example.teamboard.title");
    }

    public void save(String value) {
        bandanaManager.setValue(ConfluenceBandanaContext.GLOBAL_CONTEXT, "com.example.teamboard.title", value);
    }
}
'''
SETTINGS_PATH = 'src/main/java/com/example/teamboard/BoardSettings.java'
NESTED_SETTINGS = BOARD_SETTINGS.replace('    public void save(String value) {', '''    class Inner {
        Object hidden() {
            return BoardSettings.this.bandanaManager.getValue(ConfluenceBandanaContext.GLOBAL_CONTEXT, "a");
        }
    }

    Object hidden2() {
        return new Object() {
            Object x() {
                return BoardSettings.this.bandanaManager.getValue(ConfluenceBandanaContext.GLOBAL_CONTEXT, "b");
            }
        }.toString();
    }

    public void save(String value) {''')
OTHER_PATH = 'src/main/java/com/example/teamboard/BoardView.java'
OTHER = 'package com.example.teamboard;\n\npublic class BoardView {\n    String name() { return missing(); }\n}\n'


def line_of(text: str, fragment: str) -> int:
    return next(n for n, line in enumerate(text.splitlines(), 1) if fragment in line)


class ScanTestCase(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix='bandana-test-')
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)

    def module(self, files=None, name='module'):
        tree = {SETTINGS_PATH: BOARD_SETTINGS}
        tree.update(files or {})
        return pf.write_files(self.base / name, pf.java_module(tree))

    def scan(self, root, **options):
        return scanner.run_scan(scanner.ScanOptions(roots=[root], **options))


class WalkTests(ScanTestCase):
    def test_skipped_directories_are_not_walked(self):
        hidden = 'import com.atlassian.bandana.BandanaManager;\nclass X { BandanaManager m; }\n'
        root = self.module({name + '/com/example/X.java': hidden
                            for name in ('target', '.git', 'node_modules', '.migration-state', '.rovodev', '.rovo',
                                         '.claude', '.agents')})
        result = self.scan(root)
        self.assertTrue(result.findings)
        for finding in result.findings:
            for name in scanner.WALK_SKIP:
                self.assertNotIn(name + '/', finding.file)
        self.assertFalse(any(rel.split('/')[0] in scanner.WALK_SKIP for rel in result.file_hashes))

    def test_packages_named_like_skipped_directories_are_read(self):
        # a Java package 'target' or 'expectations' is source, not build output or test data
        read = ('package com.acme.{pkg};\nimport com.atlassian.bandana.BandanaManager;\n'
                'import com.atlassian.confluence.setup.bandana.ConfluenceBandanaContext;\n'
                'public class E1 {{ BandanaManager m;\n'
                '  Object v() {{ return m.getValue(ConfluenceBandanaContext.GLOBAL_CONTEXT, "acme.{pkg}"); }} }}\n')
        root = self.module({'src/main/java/com/acme/{}/E1.java'.format(pkg): read.format(pkg=pkg)
                            for pkg in ('target', 'expectations', 'node_modules_x')})
        result = self.scan(root)
        keys = sorted(f.key.value for f in result.findings if f.code == 'read.value' and f.key)
        self.assertIn('acme.target', keys)
        self.assertIn('acme.expectations', keys)
        self.assertIn('src/main/java/com/acme/target/E1.java', result.file_hashes)
        self.assertTrue(scanner.walk_skips('target'))
        self.assertTrue(scanner.walk_skips('module/target'))
        self.assertFalse(scanner.walk_skips('src/main/java/com/acme/target'))
        self.assertTrue(scanner.walk_skips('src/main/frontend/node_modules'))
        self.assertTrue(scanner.walk_skips('src/.git'))
        for name in ('.claude', '.rovodev', '.rovo', '.agents'):
            self.assertTrue(scanner.walk_skips(name), name)
            self.assertTrue(scanner.walk_skips('module/' + name), name)
            self.assertFalse(scanner.walk_skips('src/main/java/com/acme/' + name), name)

    def test_installed_skill_catalog_is_not_read_as_module_source(self):
        # install.sh copies the migration catalog, with Java sources of its own, into an agent folder of the project
        # (.claude, .rovodev or .rovo when present, else .agents). A clean module whose jar holds its only class stays
        # not-applicable with the catalog installed: the catalog's classes are not counted against the jar.
        clean = 'package com.example.teamboard;\npublic class BoardSettings {}\n'
        recipe = ('package com.example.recipes;\nimport com.atlassian.bandana.BandanaManager;\n'
                  'public class Recipe { BandanaManager m; }\n')
        own = cb.make_jar(self.base / 'own.jar', {'com/example/teamboard/BoardSettings.class': cb.ClassFile(
            'com/example/teamboard/BoardSettings')}, manifest={'Atlassian-Plugin-Key': 'com.example.teamboard'})
        for folder in ('.claude', '.rovodev', '.rovo', '.agents'):
            with self.subTest(folder=folder):
                root = self.module({SETTINGS_PATH: clean,
                                    folder + '/recipes/openrewrite/src/main/java/com/example/recipes/Recipe.java':
                                        recipe}, name='module' + folder)
                result = self.scan(root, jars=[own])
                self.assertNotIn('jar-mismatch', result.gaps)
                self.assertEqual(result.jar_missing_classes, [])
                self.assertFalse(any(f.file.startswith(folder + '/') for f in result.findings))
                self.assertEqual([c.name for c in result.source_classes], ['com.example.teamboard.BoardSettings'])
                self.assertFalse(any(rel.startswith(folder + '/') for rel in result.file_hashes))
                plan = classify.build_plan(result)
                self.assertEqual((plan.status, plan.status_reasons), ('not-applicable', ['no-findings-jar-scanned']))

    def test_default_exclusions(self):
        cases = {
            'src/test/resources/data/X.java': scanner.DEFAULT_TEST_RESOURCES,
            'src/test/resources/expected.txt': scanner.DEFAULT_TEST_RESOURCES,
            'src/test/resources/expectations/upgrade.properties': scanner.DEFAULT_TEST_RESOURCES,
            'src/test/java/com/example/x.properties': '**/test/**/*.properties',
            'src/it/java/x.properties': '**/src/it/**/*.properties',
            'tests/data/x.properties': '**/tests/**/*.properties',
        }
        for rel, pattern in cases.items():
            self.assertEqual(scanner.default_excluded(rel), pattern, rel)
        for rel in ('src/main/resources/app.properties', 'src/main/java/expectations.java', 'src/test/java/X.java',
                    'pom.xml', 'a/expectations/upgrade.properties', 'src/main/java/com/acme/expectations/Y.java'):
            self.assertIsNone(scanner.default_excluded(rel), rel)
        result = self.scan(self.module({'src/test/resources/data/X.java': 'class X {}\n'}))
        defaults = [e for e in result.excluded if e.source == 'default']
        self.assertEqual([e.path for e in defaults], list(scanner.DEFAULT_EXCLUSIONS))
        self.assertTrue(all(e.codes is None and e.package is None for e in defaults))
        # the source files a default exclusion kept from the scan are counted
        self.assertEqual([e.skipped_source_files for e in defaults], [1, 0, 0, 0])

    def test_test_sources_are_test_scope(self):
        test_source = BOARD_SETTINGS.replace('class BoardSettings', 'class BoardSettingsTest').replace(
            'public BoardSettings(', 'public BoardSettingsTest(')
        root = self.module({'src/test/java/com/example/teamboard/BoardSettingsTest.java': test_source})
        result = self.scan(root)
        scopes = {f.file: f.scope for f in result.findings if f.code == 'read.value'}
        self.assertEqual(scopes[SETTINGS_PATH], 'main')
        self.assertEqual(scopes['src/test/java/com/example/teamboard/BoardSettingsTest.java'], 'test')
        self.assertEqual(scanner.scope_of('module/src/it/java/A.java'), 'test')
        self.assertEqual(scanner.scope_of('src/main/java/test/A.java'), 'main')

    def test_usage_errors(self):
        with self.assertRaises(model.UsageError):
            self.scan(self.base / 'missing')
        root = self.module()
        with self.assertRaises(model.UsageError):
            self.scan(root, build_log=self.base / 'no-such.log')
        with self.assertRaises(model.UsageError):
            self.scan(root, exclude_paths=['../elsewhere/**'])
        with self.assertRaises(model.UsageError):
            self.scan(root, exclude_packages=['not a package'])
        inside = self.scan(root, exclude_paths=[str(root) + '/src/main/java/**'])
        self.assertIn('src/main/java/**', [e.path for e in inside.excluded])

    def test_unparseable_source_is_incomplete(self):
        root = self.module({'src/main/java/com/example/teamboard/Broken.java': 'class Broken { String s = "open; }\n',
                            'src/main/java/com/example/teamboard/Latin.java': b'class Latin { String s = "\xe9"; }\n'})
        result = self.scan(root)
        self.assertFalse(result.complete)
        reasons = {i.file: i.reason for i in result.incomplete}
        self.assertEqual(reasons['src/main/java/com/example/teamboard/Broken.java'], 'parse-error')
        self.assertEqual(reasons['src/main/java/com/example/teamboard/Latin.java'], 'encoding')


class FindingTests(ScanTestCase):
    def test_ids_follow_file_line_order(self):
        result = self.scan(self.module())
        keys = [(f.file, f.line, f.column, f.code, f.snippet) for f in result.findings]
        self.assertEqual(keys, sorted(keys))
        self.assertEqual([f.id for f in result.findings], ['F{}'.format(n) for n in range(1, len(keys) + 1)])

    def test_output_is_deterministic_and_relative(self):
        root = self.module()
        one = json.dumps(model.to_json(self.scan(root)), indent=2, ensure_ascii=False)
        two = json.dumps(model.to_json(self.scan(root)), indent=2, ensure_ascii=False)
        self.assertEqual(one, two)
        self.assertNotIn(str(self.base), one.replace(json.dumps(str(root))[1:-1], ''))
        result = self.scan(root)
        self.assertEqual(result.schema, catalog.SCAN_SCHEMA)
        self.assertEqual(result.roots, [str(root)])
        for rel, digest in result.file_hashes.items():
            self.assertFalse(rel.startswith('/'), rel)
            self.assertRegex(digest, r'^sha256:[0-9a-f]{64}$')
        self.assertIn(SETTINGS_PATH, result.file_hashes)
        self.assertIn('pom.xml', result.file_hashes)
        self.assertIn('src/main/resources/atlassian-plugin.xml', result.file_hashes)

    def test_json_round_trip(self):
        result = self.scan(self.module())
        data = model.to_json(result)
        again = model.to_json(model.scan_from_json(data))
        self.assertEqual(data, again)
        with self.assertRaises(model.UsageError):
            model.scan_from_json(dict(data, schema='something-else/1'))

    def test_second_root_paths(self):
        root = self.module()
        shared = pf.write_files(self.base / 'shared', {
            'src/main/java/com/example/shared/Helper.java':
                'package com.example.shared;\nimport com.atlassian.bandana.BandanaManager;\n'
                'public class Helper { BandanaManager m; }\n'})
        result = scanner.run_scan(scanner.ScanOptions(roots=[root, shared]))
        files = {f.file for f in result.findings}
        self.assertIn('../shared/src/main/java/com/example/shared/Helper.java', files)

    def test_lexical_only_gap(self):
        kotlin = ('package com.example.teamboard\n\nimport com.atlassian.bandana.BandanaManager\n\n'
                  'class BoardStore(private val bandana: BandanaManager)\n')
        result = self.scan(self.module({'src/main/kotlin/com/example/teamboard/BoardStore.kt': kotlin}))
        self.assertIn('lexical-only:kotlin', result.gaps)
        self.assertIn('jar-not-scanned', result.gaps)


class BuildLogTests(ScanTestCase):
    def log(self, *errors):
        path = self.base / 'build.log'
        path.write_text('\n'.join('[ERROR] {}:[{},9] cannot find symbol'.format(f, n) for f, n in errors) + '\n',
                        encoding='utf-8')
        return path

    def test_errors_at_removed_members_give_a_source_only_plan(self):
        root = self.module()
        write_line = line_of(BOARD_SETTINGS, 'setValue(')
        result = self.scan(root, build_log=self.log((str(root / SETTINGS_PATH), write_line)))
        errors = [f for f in result.findings if f.code == 'build.compile-error']
        self.assertEqual(len(errors), 1)
        write = next(f for f in result.findings if f.code == 'write.set')
        self.assertEqual(errors[0].facts['finding'], write.id)
        self.assertTrue(errors[0].facts['atRemovedMember'])
        self.assertIn('build-failed', result.gaps)
        plan = classify.build_plan(result)
        self.assertTrue(plan.source_only)
        # today's holds keep a decision open on the write site, so the module cannot be made buildable yet
        self.assertEqual((plan.status, plan.status_reasons), ('blocked', ['removed-member-needs-decision']))
        with support.no_holds():
            lifted = classify.build_plan(result)
        self.assertEqual((lifted.status, lifted.status_reasons), ('applicable', ['bandana-findings', 'source-only']))

    def test_other_error_gives_uncertain(self):
        root = self.module({OTHER_PATH: OTHER})
        write_line = line_of(BOARD_SETTINGS, 'setValue(')
        log = self.log((str(root / SETTINGS_PATH), write_line), (str(root / OTHER_PATH), line_of(OTHER, 'missing')))
        result = self.scan(root, build_log=log)
        errors = {f.file: f for f in result.findings if f.code == 'build.compile-error'}
        self.assertFalse(errors[OTHER_PATH].facts['atRemovedMember'])
        self.assertIsNone(errors[OTHER_PATH].facts['finding'])
        plan = classify.build_plan(result)
        self.assertEqual((plan.status, plan.status_reasons), ('uncertain', ['compile-error-outside-removed-members']))

    def test_errors_outside_every_root_are_dropped(self):
        root = self.module()
        result = self.scan(root, build_log=self.log(('/elsewhere/project/src/main/java/Z.java', 3)))
        self.assertEqual([f for f in result.findings if f.code == 'build.compile-error'], [])
        # the build still failed: the error lines are dropped, the failure is not
        self.assertIn('build-failed', result.gaps)
        plan = classify.build_plan(result)
        self.assertEqual((plan.status, plan.status_reasons), ('uncertain', ['build-failed-unparsed']))

    def test_failure_without_a_compiler_error_line(self):
        root = self.module()
        path = self.base / 'bnd.log'
        path.write_text('[INFO] BUILD FAILURE\n[ERROR] Failed to execute goal com.atlassian.maven.plugins:amps-maven-'
                        'plugin:9.1.1:generate-manifest (default-generate-manifest) on project app: Bundle has '
                        'errors: Unresolved references to [com.atlassian.bandana] by class(es) on the '
                        'Bundle-Classpath\n', encoding='utf-8')
        result = self.scan(root, build_log=path)
        self.assertIn('build-failed', result.gaps)
        plan = classify.build_plan(result)
        self.assertEqual((plan.status, plan.status_reasons), ('uncertain', ['build-failed-unparsed']))
        for text in ('BUILD FAILED in 3s\n', 'FAILURE: Build failed with an exception.\n'):
            self.assertTrue(build.build_log_failed(text), text)
        self.assertFalse(build.build_log_failed('[INFO] BUILD SUCCESS\n[WARNING] deprecated\n'))
        clean = self.base / 'ok.log'
        clean.write_text('[INFO] BUILD SUCCESS\n', encoding='utf-8')
        self.assertNotIn('build-failed', self.scan(root, build_log=clean).gaps)


class JarTests(ScanTestCase):
    def built_jar(self, *, index_imports=(), manifest=None, extra=None):
        cf = cb.ClassFile('com/example/teamboard/BoardSettings')
        cf.annotate('Lorg/springframework/stereotype/Component;')
        cf.field('bandanaManager', 'Lcom/atlassian/bandana/BandanaManager;')
        entries = {'com/example/teamboard/BoardSettings.class': cf}
        entries.update(cb.spring_index(component=['com.example.teamboard.BoardSettings'], imports=index_imports))
        entries.update(extra or {})
        headers = manifest or {'Atlassian-Plugin-Key': 'com.example.teamboard',
                               'Import-Package': 'com.atlassian.bandana,com.atlassian.confluence.setup.bandana'}
        return cb.make_jar(self.base / 'app.jar', entries, manifest=headers)

    def test_jar_facts_and_relative_entries(self):
        root = self.module()
        result = self.scan(root, jars=[self.built_jar()])
        self.assertEqual(len(result.jars), 1)
        self.assertEqual(result.jars[0].path, '../app.jar')
        self.assertNotIn('jar-not-scanned', result.gaps)
        refs = [f for f in result.findings if f.code == 'jar.class-ref']
        self.assertEqual([f.file for f in refs], ['../app.jar!/com/example/teamboard/BoardSettings.class'])
        self.assertEqual([f.code for f in result.findings if f.code == 'jar.unmatched'], [])

    def test_unmatched_jar_class(self):
        cf = cb.ClassFile('com/example/teamboard/Generated')
        cf.field('m', 'Lcom/atlassian/bandana/BandanaManager;')
        root = self.module()
        result = self.scan(root, jars=[self.built_jar(extra={'com/example/teamboard/Generated.class': cf})])
        unmatched = [f for f in result.findings if f.code == 'jar.unmatched']
        self.assertEqual([f.facts['class'] for f in unmatched], ['com.example.teamboard.Generated'])

    def test_spring_index_import_with_a_source_component_import(self):
        annotated = BOARD_SETTINGS.replace(
            'import com.atlassian.bandana.BandanaManager;',
            'import com.atlassian.bandana.BandanaManager;\n'
            'import com.atlassian.plugin.spring.scanner.annotation.imports.ComponentImport;').replace(
            'public BoardSettings(BandanaManager', 'public BoardSettings(@ComponentImport BandanaManager')
        jar_path = self.built_jar(index_imports=[catalog.BANDANA_MANAGER])
        plain = self.scan(self.module(name='plain'), jars=[jar_path])
        def index_findings(result):
            return [f for f in result.findings
                    if f.code == 'acquire.generated' and f.facts['source'] == 'spring-index']
        self.assertEqual([f.symbol for f in index_findings(plain)], [catalog.BANDANA_MANAGER])
        imported = self.scan(self.module({SETTINGS_PATH: annotated}, name='imported'), jars=[jar_path])
        self.assertEqual(index_findings(imported), [])

    def test_unreadable_jars(self):
        root = self.module()
        bad = self.base / 'bad.jar'
        bad.write_bytes(b'not a zip')
        result = self.scan(root, jars=[bad, self.base / 'missing.jar'])
        self.assertFalse(result.complete)
        self.assertEqual(result.jars, [])
        self.assertIn('jar-not-scanned', result.gaps)
        self.assertEqual(sorted(i.reason for i in result.incomplete), ['bad-zip', 'unreadable'])

    def test_unreadable_nested_jar(self):
        root = self.module()
        result = self.scan(root, jars=[self.built_jar(extra={'META-INF/lib/broken.jar': b'not a zip'})])
        self.assertIn('nested-jar-unreadable', result.gaps)
        self.assertFalse(result.complete)

    def test_manifest_plugin_key_decides_the_task_key_hint(self):
        task = ('package com.example.teamboard;\nimport com.atlassian.sal.api.upgrade.PluginUpgradeTask;\n'
                'public class OldTask implements PluginUpgradeTask {\n'
                '    public int getBuildNumber() { return 1; }\n'
                '    public String getShortDescription() { return "d"; }\n'
                '    public java.util.Collection doUpgrade() { return null; }\n'
                '    public String getPluginKey() { return "com.example.teamboard"; }\n}\n')
        root = self.module({'src/main/java/com/example/teamboard/OldTask.java': task})
        source_only = self.scan(root)
        self.assertEqual([f for f in source_only.findings if f.code == 'hint.plugin-key'], [])
        headers = {'Atlassian-Plugin-Key': 'com.example.teamboard.app',
                   'Import-Package': 'com.atlassian.bandana,com.atlassian.confluence.setup.bandana'}
        with_jar = self.scan(root, jars=[self.built_jar(manifest=headers)])
        hints = [f for f in with_jar.findings if f.code == 'hint.plugin-key']
        self.assertEqual([(h.facts['taskKey'], h.facts['manifestKey']) for h in hints],
                         [('com.example.teamboard', 'com.example.teamboard.app')])

    def test_caller_exclusions_cover_jar_classes(self):
        seed = cb.ClassFile('com/example/teamboard/seed/Seed')
        seed.string('bandanaManager')
        root = self.module()
        result = self.scan(root, jars=[self.built_jar(extra={'com/example/teamboard/seed/Seed.class': seed})],
                           exclude_packages=['com.example.teamboard.seed'])
        self.assertFalse(any('seed/' in f.file for f in result.findings))
        caller = next(e for e in result.excluded if e.source == 'caller')
        self.assertGreaterEqual(caller.codes.get('jar.string-ref', 0), 1)
        self.assertNotIn('com.example.teamboard.seed.Seed', [c.name for c in result.jar_classes])


    def test_path_exclusions_cover_classes_compiled_from_excluded_sources(self):
        # the caller's glob is relative to the source root; the jar entries of the classes compiled from the
        # excluded files are excluded too, and the plan records their entry patterns for verify
        from bandana import jar as jars, verify
        seed_source = ('package com.example.teamboard.seed;\n\n'
                       'import com.atlassian.bandana.BandanaManager;\n'
                       'import com.atlassian.confluence.setup.bandana.ConfluenceBandanaContext;\n\n'
                       'public class Seed {\n'
                       '    private BandanaManager bandanaManager;\n'
                       '    void seed() {\n'
                       '        bandanaManager.setValue(ConfluenceBandanaContext.GLOBAL_CONTEXT, "s", "v");\n'
                       '    }\n'
                       '}\n')
        glob = 'src/main/java/com/example/teamboard/seed/**'
        seed = cb.ClassFile('com/example/teamboard/seed/Seed')
        seed.field('bandanaManager', 'Lcom/atlassian/bandana/BandanaManager;')
        seed.method_ref('com/atlassian/bandana/BandanaManager', 'setValue',
                        '(Lcom/atlassian/bandana/BandanaContext;Ljava/lang/String;Ljava/lang/Object;)V', interface=True)
        inner = cb.ClassFile('com/example/teamboard/seed/Seed$1')
        inner.field('m', 'Lcom/atlassian/bandana/BandanaManager;')
        root = self.module({'src/main/java/com/example/teamboard/seed/Seed.java': seed_source})
        jar_path = self.built_jar(extra={'com/example/teamboard/seed/Seed.class': seed,
                                         'com/example/teamboard/seed/Seed$1.class': inner})
        result = self.scan(root, jars=[jar_path], exclude_paths=[glob])
        self.assertFalse(any('seed/' in f.file for f in result.findings))
        self.assertNotIn('com.example.teamboard.seed.Seed', [c.name for c in result.jar_classes])
        caller = {e.path: e for e in result.excluded if e.source == 'caller'}
        self.assertGreaterEqual(caller[glob].codes.get('jar.class-ref', 0), 2)
        self.assertGreaterEqual(caller[glob].codes.get('write.set', 0), 1)
        self.assertEqual(sorted(p for p in caller if p != glob),
                         ['**/com/example/teamboard/seed/Seed$*.class', '**/com/example/teamboard/seed/Seed.class'])
        plan = classify.build_plan(result)
        self.assertFalse(any('seed' in s.id for s in plan.all_sites()))
        built = jars.read_jar(jar_path, 'app.jar', plan.excluded)
        self.assertNotIn('com.example.teamboard.seed.Seed', [c.name for c in built.classes])
        checked = verify.verify(built, plan, result, mode='strict')
        named = next(c for c in checked.checks if c.id == catalog.CHECK_ORDER[0])
        self.assertFalse(any('seed' in (o.get('class') or '') for o in named.offenders))

    def test_jar_call_the_source_scan_did_not_follow(self):
        # the built class calls removeValue, but no source finding of the class removes a value
        cf = cb.ClassFile('com/example/teamboard/BoardSettings')
        cf.field('bandanaManager', 'Lcom/atlassian/bandana/BandanaManager;')
        context_and_key = '(Lcom/atlassian/bandana/BandanaContext;Ljava/lang/String;'
        for name, desc in (('getValue', context_and_key + ')Ljava/lang/Object;'),
                           ('setValue', context_and_key + 'Ljava/lang/Object;)V'),
                           ('removeValue', context_and_key + ')V')):
            cf.method_ref('com/atlassian/bandana/BandanaManager', name, desc, interface=True)
        root = self.module()
        jar_path = cb.make_jar(self.base / 'calls.jar', {'com/example/teamboard/BoardSettings.class': cf},
                               manifest={'Atlassian-Plugin-Key': 'com.example.teamboard'})
        result = self.scan(root, jars=[jar_path])
        unmatched = [f for f in result.findings if f.code == 'jar.unmatched']
        self.assertEqual([(f.facts['class'], f.facts['calls']) for f in unmatched],
                         [('com.example.teamboard.BoardSettings', ['write.remove'])])
        plan = classify.build_plan(result)
        report_item = plan.site('code:com.example.teamboard.BoardSettings/-')
        self.assertIsNotNone(report_item)
        self.assertEqual(report_item.reason, 'context-unresolved')
        self.assertIsNotNone(plan.site('global:_GLOBAL/com.example.teamboard.title'))
        matched = self.scan(self.module(name='matched'), jars=[self.built_jar()])
        self.assertEqual([f for f in matched.findings if f.code == 'jar.unmatched'], [])

    def test_jar_calls_are_counted_per_top_level_class(self):
        # the source shows one getValue in BoardSettings; the built inner and anonymous classes call getValue again
        # (a call the source scan could not follow): one visible call no longer hides the others
        get = ('invokeinterface', 'com/atlassian/bandana/BandanaManager', 'getValue',
               '(Lcom/atlassian/bandana/BandanaContext;Ljava/lang/String;)Ljava/lang/Object;')
        put = ('invokeinterface', 'com/atlassian/bandana/BandanaManager', 'setValue',
               '(Lcom/atlassian/bandana/BandanaContext;Ljava/lang/String;Ljava/lang/Object;)V')
        outer = cb.ClassFile('com/example/teamboard/BoardSettings')
        outer.field('bandanaManager', 'Lcom/atlassian/bandana/BandanaManager;')
        outer.method('title', '()Ljava/lang/String;', code=[get, ('areturn',)])
        outer.method('save', '(Ljava/lang/String;)V', code=[put, ('return',)])
        entries = {'com/example/teamboard/BoardSettings.class': outer}
        for name in ('BoardSettings$Inner', 'BoardSettings$1'):
            inner = cb.ClassFile('com/example/teamboard/' + name)
            inner.field('this$0', 'Lcom/example/teamboard/BoardSettings;')
            inner.method('hidden', '()Ljava/lang/Object;', code=[get, ('areturn',)])
            entries['com/example/teamboard/{}.class'.format(name)] = inner
        jar_path = cb.make_jar(self.base / 'nested.jar', entries,
                               manifest={'Atlassian-Plugin-Key': 'com.example.teamboard'})
        scanned = jars.read_jar(jar_path, 'nested.jar', [])
        calls = {c.name: c.manager_calls for c in scanned.classes}
        self.assertEqual(calls['com.example.teamboard.BoardSettings'], {'getValue': 1, 'setValue': 1})
        self.assertEqual(calls['com.example.teamboard.BoardSettings$Inner'], {'getValue': 1})
        result = self.scan(self.module(), jars=[jar_path])
        unmatched = [f for f in result.findings if f.code == 'jar.unmatched']
        self.assertEqual([(f.facts['class'], f.facts['calls'], f.facts['jarCalls'], f.facts['sourceCalls'])
                          for f in unmatched],
                         [('com.example.teamboard.BoardSettings', ['read.value'], {'read.value': 3},
                           {'read.value': 1})])
        self.assertEqual(unmatched[0].facts['classes'], ['com.example.teamboard.BoardSettings',
                                                          'com.example.teamboard.BoardSettings$1',
                                                          'com.example.teamboard.BoardSettings$Inner'])
        plan = classify.build_plan(result)
        self.assertIsNotNone(plan.site('code:com.example.teamboard.BoardSettings/-'))
        self.assertIsNotNone(plan.site('global:_GLOBAL/com.example.teamboard.title'))
        # the same calls in source, through 'BoardSettings.this', leave nothing unmatched
        followed = self.scan(self.module({SETTINGS_PATH: NESTED_SETTINGS}, name='followed'), jars=[jar_path])
        self.assertEqual([f for f in followed.findings if f.code == 'jar.unmatched'], [])
        self.assertEqual(sorted(f.key.value for f in followed.findings if f.code == 'read.value'),
                         ['a', 'b', 'com.example.teamboard.title'])

    def test_jar_with_no_class_or_another_module_is_not_a_scanned_jar(self):
        # a module whose Bandana use the source scan cannot see, with an empty jar or one of another module
        root = self.module({SETTINGS_PATH: 'package com.example.teamboard;\npublic class BoardSettings {}\n'})
        empty = cb.make_jar(self.base / 'empty.jar', {}, manifest={'Atlassian-Plugin-Key': 'com.example.teamboard'})
        other = cb.make_jar(self.base / 'other.jar', {'com/example/other/Other.class': cb.ClassFile(
            'com/example/other/Other')}, manifest={'Atlassian-Plugin-Key': 'com.example.other'})
        own = cb.make_jar(self.base / 'own.jar', {'com/example/teamboard/BoardSettings.class': cb.ClassFile(
            'com/example/teamboard/BoardSettings')}, manifest={'Atlassian-Plugin-Key': 'com.example.teamboard'})
        for jar_path in (empty, other):
            result = self.scan(root, jars=[jar_path])
            self.assertIn('jar-mismatch', result.gaps, jar_path.name)
            plan = classify.build_plan(result)
            self.assertEqual((plan.status, plan.status_reasons), ('uncertain', ['jar-mismatch']), jar_path.name)
            # the classes the gap is about are recorded and named in plan.md
            self.assertEqual(result.jar_missing_classes,
                             ['com.example.teamboard.BoardSettings ({}:2)'.format(SETTINGS_PATH)], jar_path.name)
            self.assertEqual(model.from_json(model.ScanResult, json.loads(json.dumps(model.to_json(result))))
                             .jar_missing_classes, result.jar_missing_classes)
            self.assertIn('- Jar mismatch: the scanned jar lacks 1 top-level class of the main Java sources, so it '
                          'was not built from these sources: `com.example.teamboard.BoardSettings` ({}:2).\n'
                          .format(SETTINGS_PATH), report.render_plan_md(plan, result))
        result = self.scan(root, jars=[own])
        self.assertNotIn('jar-mismatch', result.gaps)
        self.assertEqual(result.jar_missing_classes, [])
        self.assertEqual(classify.build_plan(result).status, 'not-applicable')
        self.assertNotIn('Jar mismatch', report.render_plan_md(classify.build_plan(result), result))

    def test_spring_context_header_names_the_spring_xml(self):
        xml = ('<beans xmlns="http://www.springframework.org/schema/beans" '
               'xmlns:osgi="http://www.eclipse.org/gemini/blueprint/schema/blueprint">'
               '<bean id="settings" class="com.example.teamboard.BoardSettings"/>'
               '<osgi:reference id="bandanaManager" interface="com.atlassian.bandana.BandanaManager"/></beans>')
        cf = cb.ClassFile('com/example/teamboard/BoardSettings')
        cf.field('bandanaManager', 'Lcom/atlassian/bandana/BandanaManager;')
        for header, where in (('spring/*.xml', 'spring/ctx.xml'), ('*', 'META-INF/spring/ctx.xml'),
                              ('classpath:config/ctx.xml;timeout:=60', 'config/ctx.xml')):
            jar_path = cb.make_jar(self.base / 'sc.jar', {'com/example/teamboard/BoardSettings.class': cf,
                                                          where: xml},
                                   manifest={'Atlassian-Plugin-Key': 'com.example.teamboard',
                                             'Spring-Context': header})
            item = jars.read_jar(jar_path, 'sc.jar', []).classes[0]
            self.assertEqual((item.start_loaded, item.start_loaded_by), (True, ['spring-xml']), header)
        unnamed = cb.make_jar(self.base / 'unnamed.jar', {'com/example/teamboard/BoardSettings.class': cf,
                                                          'spring/ctx.xml': xml},
                              manifest={'Atlassian-Plugin-Key': 'com.example.teamboard'})
        self.assertFalse(jars.read_jar(unnamed, 'unnamed.jar', []).classes[0].start_loaded)
        # source side: the POM's <Spring-Context> instruction names the file below the resource directory
        pom = pf.DEFAULT_POM.replace('<instructions>', '<instructions>\n<Spring-Context>spring/*.xml</Spring-Context>',
                                     1)
        self.assertIn('<Spring-Context>', pom)
        tree = pf.java_module({SETTINGS_PATH: BOARD_SETTINGS, 'src/main/resources/spring/ctx.xml': xml}, pom=pom)
        result = self.scan(pf.write_files(self.base / 'sc-module', tree))
        self.assertIn('src/main/resources/spring/ctx.xml', result.build.spring_xml_files)
        self.assertIn('acquire.spring-xml', {f.code for f in result.findings})
        source_class = next(c for c in result.source_classes if c.name == 'com.example.teamboard.BoardSettings')
        self.assertIn('spring-xml', source_class.start_loaded_by)
        plain = pf.write_files(self.base / 'plain-module', pf.java_module(
            {SETTINGS_PATH: BOARD_SETTINGS, 'src/main/resources/spring/ctx.xml': xml}))
        self.assertEqual(self.scan(plain).build.spring_xml_files, [])

if __name__ == '__main__':
    unittest.main()
