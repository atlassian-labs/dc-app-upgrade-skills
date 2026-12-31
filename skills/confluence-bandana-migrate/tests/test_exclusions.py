"""Exclusions: package segments, protected code found without the option and listed with it, default exclusions,
and how plan, report and verify treat excluded hits."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

import support  # noqa: F401

from bandana import classify, jar, model, report
from bandana import scan as scanner

import plan_fixtures as pf

PROTECTED = 'com.example.teamboard.fixture.seed'

SEED_SOURCE = '''package com.example.teamboard.fixture.seed;

public final class BoardSeed {
    static final String MANAGER = "com.atlassian.bandana.BandanaManager";
    static final String BEAN = "bandanaManager";
    static final String QUERY = "select BANDANAKEY from BANDANA where BANDANACONTEXT = ?";

    private BoardSeed() {
    }
}
'''

SEEDLING_SOURCE = SEED_SOURCE.replace('fixture.seed;', 'fixture.seedling;').replace('BoardSeed', 'BoardSeedling')

APP_SOURCE = '''package com.example.teamboard;

import com.atlassian.bandana.BandanaManager;
import com.atlassian.confluence.setup.bandana.ConfluenceBandanaContext;

public class BoardSettings {
    private final BandanaManager bandana;

    public BoardSettings(BandanaManager bandana) {
        this.bandana = bandana;
    }

    public String getTitle() {
        return (String) bandana.getValue(ConfluenceBandanaContext.GLOBAL_CONTEXT, "com.example.teamboard.title");
    }
}
'''

TEST_RESOURCE = 'import com.atlassian.bandana.BandanaManager; bandanaManager select * from BANDANA\n'


class SegmentTests(unittest.TestCase):
    def test_package_segments(self):
        self.assertTrue(scanner.package_excluded('a.b.seed', 'a.b.seed'))
        self.assertTrue(scanner.package_excluded('a.b.seed.x', 'a.b.seed'))
        self.assertFalse(scanner.package_excluded('a.b.seedling', 'a.b.seed'))
        self.assertFalse(scanner.package_excluded('a.b', 'a.b.seed'))

    def test_jar_scan_agrees_with_source_scan(self):
        # One matcher for both scans: a 'pkg.*' exclusion once removed source findings but not jar findings.
        caller = [model.Exclusion(package='a.b.seed.*', path=None, source='caller', codes=None)]
        self.assertTrue(scanner.package_excluded('a.b.seed.x', 'a.b.seed.*'))
        self.assertEqual(jar._exclusion_for(caller, 'a.b.seed.x.Seed', 'a/b/seed/x/Seed.class'), 'a.b.seed.*')
        self.assertIsNone(jar._exclusion_for(caller, 'a.b.seedling.Seed', 'a/b/seedling/Seed.class'))
        by_path = [model.Exclusion(package=None, path='**/seed/**', source='caller', codes=None)]
        self.assertEqual(jar._exclusion_for(by_path, 'a.b.seed.Seed', 'a/b/seed/Seed.class'), '**/seed/**')


class ScanExclusionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='bandana-test-')
        self.addCleanup(self.temp.cleanup)
        self.root = pf.write_files(Path(self.temp.name) / 'module', pf.java_module({
            'src/main/java/com/example/teamboard/BoardSettings.java': APP_SOURCE,
            'src/main/java/com/example/teamboard/fixture/seed/BoardSeed.java': SEED_SOURCE,
            'src/main/java/com/example/teamboard/fixture/seedling/BoardSeedling.java': SEEDLING_SOURCE,
            'src/test/resources/expectations/sample.txt': TEST_RESOURCE,
            'src/test/resources/data/BoardData.java': 'package x; ' + TEST_RESOURCE,
            'src/test/java/com/example/teamboard/expected.properties': 'key=' + TEST_RESOURCE,
        }))

    def run_scan(self, **options):
        return scanner.run_scan(scanner.ScanOptions(roots=[self.root], **options))

    @staticmethod
    def in_files(result, fragment):
        return [f for f in result.findings if fragment in f.file]

    def test_protected_package_found_without_the_option(self):
        result = self.run_scan()
        seed = self.in_files(result, 'fixture/seed/')
        codes = {f.code for f in seed}
        self.assertIn('acquire.reflective', codes)
        self.assertIn('sql.bandana', codes)

    def test_protected_package_moved_to_excluded(self):
        result = self.run_scan(exclude_packages=[PROTECTED])
        self.assertEqual(self.in_files(result, 'fixture/seed/'), [])
        self.assertTrue(self.in_files(result, 'fixture/seedling/'), 'segment matching keeps the sibling package')
        caller = [e for e in result.excluded if e.source == 'caller']
        self.assertEqual([e.package for e in caller], [PROTECTED])
        counts = caller[0].codes or {}
        self.assertGreaterEqual(counts.get('acquire.reflective', 0), 1)
        self.assertGreaterEqual(counts.get('sql.bandana', 0), 1)

    def test_path_exclusion(self):
        result = self.run_scan(exclude_paths=['**/fixture/seed/**'])
        self.assertEqual(self.in_files(result, 'fixture/seed/'), [])
        self.assertIn('**/fixture/seed/**', [e.path for e in result.excluded if e.source == 'caller'])

    def test_default_exclusions_are_never_read(self):
        result = self.run_scan()
        self.assertEqual(self.in_files(result, 'src/test/resources/'), [])
        self.assertEqual([f for f in result.findings if f.file.endswith('.properties')], [])
        for rel in result.file_hashes:
            self.assertNotIn('src/test/resources/', rel)
            self.assertFalse(rel.endswith('expected.properties'), rel)
        defaults = [e for e in result.excluded if e.source == 'default']
        self.assertTrue(defaults)
        self.assertTrue(all(e.codes is None for e in defaults))

    def test_exclusion_outside_every_root(self):
        with self.assertRaises(model.UsageError):
            self.run_scan(exclude_paths=['/elsewhere/**'])

    def test_plan_and_report_list_exclusions(self):
        result = self.run_scan(exclude_packages=[PROTECTED])
        plan = classify.build_plan(result)
        self.assertIn(PROTECTED, [e.package for e in plan.excluded])
        self.assertFalse(any('fixture/seed/' in f.file for s in plan.all_sites() for f in result.findings
                             if f.id in s.findings))
        text = report.render_report_md(plan, result)
        self.assertIn('Excluded by caller: `{}`'.format(PROTECTED), text)
        arrays = report.six_arrays(plan, scan=result)
        self.assertTrue(any(PROTECTED in line and 'excluded by caller' in line
                            for line in arrays['skipped_candidates']))


if __name__ == '__main__':
    unittest.main()
