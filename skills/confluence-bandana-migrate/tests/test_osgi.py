"""Import-Package parsing (bnd syntax) and first-match evaluation for the two Bandana root packages."""

from __future__ import annotations

import support  # noqa: F401

import tempfile
import unittest
from pathlib import Path

import classfile_builder as cb
from bandana import build, jar

ROOT = 'com.atlassian.bandana'
SETUP = 'com.atlassian.confluence.setup.bandana'


def resolutions(text: str):
    entries = build.parse_import_package(text)
    return tuple(build.evaluate_import(entries, pkg).resolution for pkg in (ROOT, SETUP))


POM = """<?xml version="1.0" encoding="UTF-8"?>
<project xmlns="http://maven.apache.org/POM/4.0.0">
    <modelVersion>4.0.0</modelVersion>
    <groupId>com.example</groupId>
    <artifactId>teamboard</artifactId>
    <version>1.0.0</version>
    <build>
        <plugins>
            <plugin>
                <groupId>com.atlassian.maven.plugins</groupId>
                <artifactId>confluence-maven-plugin</artifactId>
                <configuration>
                    {instructions}
                </configuration>
            </plugin>
        </plugins>
    </build>
</project>
"""


def pom_facts(instructions: str):
    with tempfile.TemporaryDirectory(prefix='bandana-test-') as tmp:
        root = Path(tmp)
        (root / 'pom.xml').write_text(POM.replace('{instructions}', instructions), encoding='utf-8')
        info = build.read_pom(root / 'pom.xml', root)
        facts, findings = build.build_facts([info], [], [], [], [])
        text = (root / 'pom.xml').read_text(encoding='utf-8')
    return info, facts, findings, text


class EvaluationTest(unittest.TestCase):

    def test_bare_star_is_mandatory(self):
        self.assertEqual(resolutions('*'), ('mandatory', 'mandatory'))

    def test_bandana_entries_before_star_are_optional(self):
        self.assertEqual(resolutions('com.atlassian.bandana.*;resolution:=optional,'
                                     'com.atlassian.confluence.setup.bandana.*;resolution:=optional,*'),
                         ('optional', 'optional'))
        self.assertEqual(resolutions('com.atlassian.bandana;resolution:=optional,'
                                     'com.atlassian.confluence.setup.bandana;resolution:=optional,*'),
                         ('optional', 'optional'))

    def test_broader_pattern_first_wins(self):
        self.assertEqual(resolutions('com.atlassian.*,com.atlassian.bandana;resolution:=optional,'
                                     'com.atlassian.confluence.setup.bandana;resolution:=optional,*'),
                         ('mandatory', 'mandatory'))

    def test_earlier_confluence_wildcard_decides_setup_package_only(self):
        self.assertEqual(resolutions('com.atlassian.confluence.*,*;resolution:=optional'),
                         ('optional', 'mandatory'))
        res = build.evaluate_import(build.parse_import_package('com.atlassian.confluence.*,*;resolution:=optional'),
                                    SETUP)
        self.assertEqual(res.decided_by, 'com.atlassian.confluence.*')

    def test_fixture_shape_bandana_entries_after_others_before_star(self):
        text = ('com.example.board.api,\n'
                '    com.example.board.spi;resolution:=optional,\n'
                '    com.atlassian.bandana;resolution:=optional,\n'
                '    com.atlassian.confluence.setup.bandana;resolution:=optional,\n'
                '    *')
        self.assertEqual(resolutions(text), ('optional', 'optional'))

    def test_quoted_attributes_with_commas(self):
        text = 'com.example.lib;version="[1,2)",com.atlassian.bandana;resolution:=optional;version="[0,99)",*'
        entries = build.parse_import_package(text)
        self.assertEqual([e.pattern for e in entries], ['com.example.lib', ROOT, '*'])
        self.assertEqual(entries[0].attributes, {'version': '[1,2)'})
        self.assertEqual(entries[1].directives, {'resolution': 'optional'})
        self.assertEqual(resolutions(text), ('optional', 'mandatory'))

    def test_quoted_directive_and_whitespace(self):
        text = '\n   com.atlassian.bandana ;\n  resolution:="optional" ,\n   *  \n'
        self.assertEqual(resolutions(text), ('optional', 'mandatory'))

    def test_several_packages_in_one_clause(self):
        entries = build.parse_import_package('com.atlassian.bandana;com.atlassian.confluence.setup.bandana;'
                                             'resolution:=optional,*')
        self.assertEqual([e.pattern for e in entries], [ROOT, SETUP, '*'])
        self.assertEqual(entries[0].raw, entries[1].raw)
        self.assertEqual(resolutions('com.atlassian.bandana;com.atlassian.confluence.setup.bandana;'
                                     'resolution:=optional,*'), ('optional', 'optional'))

    def test_negation_and_no_match(self):
        self.assertEqual(resolutions('!com.atlassian.bandana.*,*'), ('absent', 'mandatory'))
        entries = build.parse_import_package('!com.atlassian.bandana.*,*')
        self.assertTrue(entries[0].negated)
        res = build.evaluate_import(build.parse_import_package('com.example.*'), ROOT)
        self.assertEqual((res.resolution, res.decided_by), ('absent', None))

    def test_glob_patterns(self):
        self.assertTrue(build.pattern_matches('org.apache.felix.resolver*', 'org.apache.felix.resolver.util'))
        self.assertTrue(build.pattern_matches('org.apache.felix.resolver*', 'org.apache.felix.resolverx'))
        self.assertTrue(build.pattern_matches('com.atlassian.confluence.setup.bandana*', SETUP))
        self.assertTrue(build.pattern_matches('com.atlassian.bandana.*', ROOT))
        self.assertTrue(build.pattern_matches('com.atlassian.bandana.*', ROOT + '.impl'))
        self.assertFalse(build.pattern_matches('com.atlassian.bandana.*', 'com.atlassian.bandanax'))
        self.assertFalse(build.pattern_matches('com.atlassian.bandana', ROOT + '.impl'))
        self.assertTrue(build.pattern_matches('*', ROOT))
        self.assertEqual(resolutions('com.atlassian.confluence.setup.bandana*;resolution:=optional,'
                                     'com.atlassian.bandan*;resolution:=optional,*'), ('optional', 'optional'))

    def test_property_placeholders_are_kept_as_written(self):
        entries = build.parse_import_package('${extra.imports},*')
        self.assertEqual(entries[0].pattern, '${extra.imports}')
        instruction = build.ImportInstruction(file='pom.xml', start=0, end=0, text='${extra.imports},*', line=1,
                                              inherited=False, entries=entries)
        evaluated = build.evaluation_entries(instruction,
                                             {'extra.imports': 'com.atlassian.bandana;resolution:=optional'})
        self.assertEqual(build.evaluate_import(evaluated, ROOT).resolution, 'optional')
        self.assertEqual(build.evaluate_import(evaluated, SETUP).resolution, 'mandatory')

    def test_is_bandana_pattern(self):
        self.assertTrue(build.is_bandana_pattern('com.atlassian.bandana.*'))
        self.assertTrue(build.is_bandana_pattern('com.atlassian.confluence.setup.bandana'))
        self.assertFalse(build.is_bandana_pattern('com.atlassian.*'))
        self.assertFalse(build.is_bandana_pattern('*'))


class PomInstructionTest(unittest.TestCase):

    def test_xml_comments_inside_import_package_and_offsets(self):
        info, facts, findings, text = pom_facts(
            '<instructions>\n'
            '                        <Atlassian-Plugin-Key>com.example.teamboard</Atlassian-Plugin-Key>\n'
            '                        <Import-Package>\n'
            '                            <!-- com.atlassian.*, -->\n'
            '                            com.atlassian.bandana;resolution:=optional,\n'
            '                            com.atlassian.confluence.setup.bandana;resolution:=optional,\n'
            '                            *\n'
            '                        </Import-Package>\n'
            '                    </instructions>')
        instr = info.import_instruction
        self.assertIsNotNone(instr)
        self.assertEqual([e.pattern for e in instr.entries], [ROOT, SETUP, '*'])
        for entry in instr.entries:
            self.assertEqual(text[entry.start:entry.end], entry.raw)
        self.assertEqual(text[instr.start:instr.end], instr.text)
        self.assertIn('<!--', instr.text)
        self.assertEqual([(r.package, r.resolution) for r in facts.bandana_imports],
                         [(ROOT, 'optional'), (SETUP, 'optional')])
        self.assertEqual([f for f in findings if f.code in ('build.import-mandatory', 'build.import-unlisted')], [])
        self.assertEqual(facts.import_instruction, 'pom.xml:{}'.format(instr.line))
        self.assertFalse(facts.import_inherited)

    def test_bare_star_gives_mandatory_and_unlisted_findings(self):
        _, facts, findings, _ = pom_facts('<instructions><Atlassian-Plugin-Key>k</Atlassian-Plugin-Key>'
                                          '<Import-Package>*</Import-Package></instructions>')
        codes = sorted((f.code, f.facts['package']) for f in findings
                       if f.code in ('build.import-mandatory', 'build.import-unlisted'))
        self.assertEqual(codes, [('build.import-mandatory', ROOT), ('build.import-mandatory', SETUP),
                                 ('build.import-unlisted', ROOT), ('build.import-unlisted', SETUP)])
        self.assertEqual({f.facts['decidedBy'] for f in findings if f.code == 'build.import-mandatory'}, {'*'})

    def test_no_import_package_with_other_instructions_uses_the_amps_default(self):
        _, facts, findings, _ = pom_facts('<instructions><Atlassian-Plugin-Key>k</Atlassian-Plugin-Key>'
                                          '</instructions>')
        self.assertEqual([(r.resolution, r.decided_by) for r in facts.bandana_imports],
                         [('optional', build.AMPS_DEFAULT_IMPORT)] * 2)
        self.assertFalse(facts.import_instruction_present)
        instr = [f for f in findings if f.code == 'build.import-instruction'][0]
        self.assertEqual(instr.facts, {'present': False, 'instructionsEmpty': False, 'inherited': False})

    def test_empty_instructions_give_no_import_package(self):
        _, facts, findings, _ = pom_facts('<instructions/>')
        self.assertEqual([r.resolution for r in facts.bandana_imports], ['absent', 'absent'])
        self.assertTrue(facts.instructions_empty)
        instr = [f for f in findings if f.code == 'build.import-instruction'][0]
        self.assertEqual(instr.facts['instructionsEmpty'], True)
        self.assertIn('no-plugin-key', facts.transformer_reasons)


class ManifestImportTest(unittest.TestCase):

    def test_continuation_lines(self):
        value = ('com.example.board.api,com.example.board.spi;resolution:=optional,'
                 'com.atlassian.bandana;resolution:=optional,'
                 'com.atlassian.confluence.setup.bandana;resolution:=optional,*')
        text = cb.manifest_text({'Import-Package': value, 'Atlassian-Plugin-Key': 'com.example.teamboard'})
        self.assertTrue(all(len(line.encode('utf-8')) <= 72 for line in text.split('\r\n')))
        headers = jar.parse_manifest(text.encode('utf-8'))
        self.assertEqual(headers['Import-Package'], value)
        self.assertEqual(resolutions(headers['Import-Package']), ('optional', 'optional'))

    def test_continuation_inside_a_package_name(self):
        raw = (b'Manifest-Version: 1.0\r\nImport-Package: com.atlassian.ban\r\n dana;resolution:=optional,*\r\n'
               b'\r\nName: other\r\nImport-Package: ignored\r\n')
        headers = jar.parse_manifest(raw)
        self.assertEqual(headers['Import-Package'], 'com.atlassian.bandana;resolution:=optional,*')
        self.assertEqual(resolutions(headers['Import-Package']), ('optional', 'mandatory'))


if __name__ == '__main__':
    unittest.main()
