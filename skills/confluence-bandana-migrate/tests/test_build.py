"""Build files: POM and in-repo parents, descriptor, Spring XML, Velocity, build facts and the build log."""

from __future__ import annotations

import support  # noqa: F401

import tempfile
import unittest
from pathlib import Path
from typing import Dict, List

from bandana import build, catalog, model, sources

PARENT = """<?xml version="1.0" encoding="UTF-8"?>
<project xmlns="http://maven.apache.org/POM/4.0.0">
    <modelVersion>4.0.0</modelVersion>
    <groupId>com.example</groupId>
    <artifactId>teamboard-parent</artifactId>
    <version>1.0.0</version>
    <packaging>pom</packaging>
    <properties>
        <confluence.version>10.2.15</confluence.version>
        <maven.compiler.release>21</maven.compiler.release>
        <atlassian.plugin.key>${project.groupId}.${project.artifactId}</atlassian.plugin.key>
    </properties>
    <dependencyManagement>
        <dependencies>
            <dependency>
                <groupId>com.atlassian.confluence</groupId>
                <artifactId>confluence</artifactId>
                <version>${confluence.version}</version>
            </dependency>
        </dependencies>
    </dependencyManagement>
    <build>
        <pluginManagement>
            <plugins>
                <plugin>
                    <groupId>com.atlassian.maven.plugins</groupId>
                    <artifactId>confluence-maven-plugin</artifactId>
                    <configuration>
                        <instructions>
                            <Atlassian-Plugin-Key>${atlassian.plugin.key}</Atlassian-Plugin-Key>
                            <Import-Package>*</Import-Package>
                        </instructions>
                    </configuration>
                </plugin>
            </plugins>
        </pluginManagement>
    </build>
</project>
"""

MODULE = """<?xml version="1.0" encoding="UTF-8"?>
<project xmlns="http://maven.apache.org/POM/4.0.0">
    <modelVersion>4.0.0</modelVersion>
    <parent>
        <groupId>com.example</groupId>
        <artifactId>teamboard-parent</artifactId>
        <version>1.0.0</version>
    </parent>
    <artifactId>teamboard</artifactId>
    <properties>
{properties}
    </properties>
    <dependencies>
        <dependency>
            <groupId>com.atlassian.confluence</groupId>
            <artifactId>confluence</artifactId>
            <scope>provided</scope>
        </dependency>
        <dependency>
            <groupId>junit</groupId>
            <artifactId>junit</artifactId>
            <scope>test</scope>
        </dependency>
{dependencies}
    </dependencies>
    <build>
        <plugins>
            <plugin>
                <groupId>com.atlassian.plugin</groupId>
                <artifactId>atlassian-spring-scanner-maven-plugin</artifactId>
            </plugin>
        </plugins>
    </build>
</project>
"""

DESCRIPTOR = """<atlassian-plugin key="com.example.teamboard" name="Team board" plugins-version="2">
    <component-import key="bandanaManager" interface="com.atlassian.bandana.BandanaManager"/>
    <component-import key="other" interface="com.atlassian.sal.api.ApplicationProperties"/>
    <!-- <component-import key="old" interface="com.atlassian.bandana.dmz.BandanaManagerInternal"/> -->
    <component key="board" class="com.example.teamboard.BoardSettings"/>
    <rest key="rest" path="/teamboard" version="1">
        <package>com.example.teamboard.rest</package>
    </rest>
    <xstream-security key="types" name="types">
        <type>com.example.teamboard.BoardLayout</type>
    </xstream-security>
</atlassian-plugin>
"""

SPRING = """<?xml version="1.0" encoding="UTF-8"?>
<beans xmlns="http://www.springframework.org/schema/beans"
       xmlns:osgi="http://www.eclipse.org/gemini/blueprint/schema/service"
       xmlns:atlassian-scanner="http://www.atlassian.com/schema/atlassian-scanner/2">
    <atlassian-scanner:scan-indexes/>
    <osgi:reference id="bandanaManager" interface="com.atlassian.bandana.BandanaManager"/>
    <osgi:reference id="appProps" interface="com.atlassian.sal.api.ApplicationProperties"/>
    <!-- <osgi:reference id="x" interface="com.atlassian.bandana.BandanaManager"/> -->
    <bean id="layoutStore" class="com.example.teamboard.LayoutStore">
        <property name="bandanaManager" ref="bandanaManager"/>
    </bean>
    <bean id="columnStore" class="com.example.teamboard.ColumnStore">
        <constructor-arg ref="bandanaManager"/>
    </bean>
    <bean id="plain" class="com.example.teamboard.Plain">
        <property name="title" value="x"/>
    </bean>
</beans>
"""

HOST_COMPONENTS = """<beans xmlns="http://www.springframework.org/schema/beans">
    <bean id="bandanaManager" class="com.atlassian.plugin.osgi.bridge.external.HostComponentFactoryBean">
        <property name="filter" value="(&amp;(bean-name=bandanaManager)(plugins-host=true))"/>
    </bean>
</beans>
"""


def write_tree(root: Path, files: Dict[str, str]) -> Path:
    for rel, text in files.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding='utf-8')
    return root


def module(properties: str = '', dependencies: str = '') -> Dict[str, str]:
    return {'pom.xml': PARENT,
            'plugin/pom.xml': MODULE.replace('{properties}', properties).replace('{dependencies}', dependencies)}


def codes(findings: List[model.Finding], code: str) -> List[model.Finding]:
    return [f for f in findings if f.code == code]


class PomTest(unittest.TestCase):

    def test_parent_chain_properties_and_origins(self):
        with tempfile.TemporaryDirectory(prefix='bandana-test-') as tmp:
            root = write_tree(Path(tmp), module())
            info = build.read_pom(root / 'plugin' / 'pom.xml', root)
        self.assertEqual(info.path, 'plugin/pom.xml')
        self.assertEqual(info.parents, ['pom.xml'])
        self.assertEqual(info.confluence_compile, '10.2.15')
        self.assertEqual(info.confluence_origin, 'pom.xml:9')
        self.assertEqual((info.compiler_release, info.compiler_origin), (21, 'pom.xml:10'))
        self.assertEqual(info.plugin_key, 'com.example.teamboard')
        self.assertTrue(info.plugin_key_origin.startswith('pom.xml:'))
        self.assertTrue(info.spring_scanner_plugin)
        self.assertTrue(info.test_framework)
        self.assertFalse(info.ao_dependency)
        self.assertTrue(info.instructions_present)
        self.assertTrue(info.import_instruction.inherited)
        self.assertEqual(info.import_instruction.file, 'pom.xml')
        self.assertEqual(info.source_directory, 'src/main/java')

    def test_module_properties_override_the_parent(self):
        props = ('        <confluence.version>10.1.0</confluence.version>\n'
                 '        <maven.compiler.release>25</maven.compiler.release>')
        with tempfile.TemporaryDirectory(prefix='bandana-test-') as tmp:
            root = write_tree(Path(tmp), module(properties=props))
            info = build.read_pom(root / 'plugin' / 'pom.xml', root)
            facts, findings = build.build_facts([info], [], [], [], [])
        self.assertEqual((info.confluence_compile, info.confluence_origin), ('10.1.0', 'plugin/pom.xml:11'))
        self.assertEqual(info.compiler_release, 25)
        self.assertEqual(codes(findings, 'build.release-above-21')[0].facts, {'release': 25})
        self.assertEqual(codes(findings, 'build.compile-baseline')[0].facts, {'version': '10.1.0'})
        self.assertEqual(codes(findings, 'build.compile-sdk')[0].file, 'plugin/pom.xml')
        self.assertIsNone(facts.import_instruction)
        self.assertTrue(facts.import_inherited)
        self.assertEqual(codes(findings, 'build.import-mandatory')[0].file, 'pom.xml')

    def test_compile_11_is_reported_without_baseline_finding(self):
        with tempfile.TemporaryDirectory(prefix='bandana-test-') as tmp:
            root = write_tree(Path(tmp), module(properties='<confluence.version>11.0.0</confluence.version>'))
            info = build.read_pom(root / 'plugin' / 'pom.xml', root)
            _, findings = build.build_facts([info], [], [], [], [])
        self.assertEqual(codes(findings, 'build.compile-sdk')[0].facts, {'version': '11.0.0'})
        self.assertEqual(codes(findings, 'build.compile-baseline'), [])
        self.assertEqual(codes(findings, 'build.release-above-21'), [])

    def test_parent_above_the_scan_root_is_read(self):
        with tempfile.TemporaryDirectory(prefix='bandana-test-') as tmp:
            root = write_tree(Path(tmp), module())
            info = build.read_pom(root / 'plugin' / 'pom.xml', root / 'plugin')
        self.assertEqual(info.path, 'pom.xml')
        self.assertEqual(info.parents, ['../pom.xml'])
        self.assertEqual(info.confluence_origin, '../pom.xml:9')
        self.assertEqual(info.import_instruction.file, '../pom.xml')

    def test_parent_with_another_artifact_id_is_not_merged(self):
        with tempfile.TemporaryDirectory(prefix='bandana-test-') as tmp:
            files = module()
            files['pom.xml'] = files['pom.xml'].replace('teamboard-parent', 'unrelated', 1)
            root = write_tree(Path(tmp), files)
            info = build.read_pom(root / 'plugin' / 'pom.xml', root)
        self.assertEqual(info.parents, [])
        self.assertIsNone(info.confluence_compile)

    def test_test_scoped_confluence_artifacts_do_not_set_the_compile_version(self):
        dep = ('<dependency><groupId>com.atlassian.confluence</groupId>'
               '<artifactId>confluence-webdriver-pageobjects</artifactId><version>15.1.34</version>'
               '<scope>test</scope></dependency>')
        with tempfile.TemporaryDirectory(prefix='bandana-test-') as tmp:
            root = write_tree(Path(tmp), module(dependencies=dep))
            info = build.read_pom(root / 'plugin' / 'pom.xml', root)
        self.assertEqual(info.confluence_compile, '10.2.15')

    def test_ao_and_unit_tests(self):
        ao = ('<dependency><groupId>com.atlassian.activeobjects</groupId>'
              '<artifactId>activeobjects-plugin</artifactId></dependency>')
        test_src = {'src/test/java/com/example/teamboard/BoardTest.java':
                    'package com.example.teamboard;\nclass BoardTest {}\n'}
        it_src = {'src/test/java/it/com/example/teamboard/BoardIT.java':
                  'package it.com.example.teamboard;\nclass BoardIT {}\n'}
        with tempfile.TemporaryDirectory(prefix='bandana-test-') as tmp:
            root = write_tree(Path(tmp), module(dependencies=ao))
            info = build.read_pom(root / 'plugin' / 'pom.xml', root)
        self.assertTrue(info.ao_dependency)
        for files, expected in ((test_src, True), (it_src, False)):
            parsed = [sources.parse_text(text, rel, 'test', 'java') for rel, text in files.items()]
            facts, findings = build.build_facts([info], [], [], [], parsed)
            self.assertIs(facts.unit_tests, expected)
            self.assertEqual(bool(codes(findings, 'build.unit-tests')), expected)
            self.assertTrue(facts.ao)
            self.assertEqual(len(codes(findings, 'build.ao')), 1)

    def test_no_osgi_instructions_need_the_transformer(self):
        # an empty <instructions/> block and no <instructions> element both build a jar without OSGi headers: no
        # plugin key, and no Import-Package entry for either Bandana package
        amps = ('<plugin><groupId>com.atlassian.maven.plugins</groupId>'
                '<artifactId>confluence-maven-plugin</artifactId><configuration>{}</configuration></plugin>')
        pom = ('<?xml version="1.0" encoding="UTF-8"?>\n<project xmlns="http://maven.apache.org/POM/4.0.0">'
               '<modelVersion>4.0.0</modelVersion><groupId>com.example</groupId><artifactId>teamboard</artifactId>'
               '<version>1.0.0</version><properties><confluence.version>10.2.15</confluence.version></properties>'
               '<build><plugins>{}</plugins></build></project>\n')
        for label, configuration, empty in (('empty', '<instructions/>', True),
                                            ('missing', '<productVersion>10.2.15</productVersion>', False)):
            with self.subTest(instructions=label):
                with tempfile.TemporaryDirectory(prefix='bandana-test-') as tmp:
                    root = write_tree(Path(tmp), {'pom.xml': pom.format(amps.format(configuration))})
                    info = build.read_pom(root / 'pom.xml', root)
                    facts, _findings = build.build_facts([info], [], [], [], [])
                self.assertEqual(info.instructions_present, empty)
                self.assertEqual(facts.instructions_empty, empty)
                self.assertIsNone(facts.plugin_key)
                self.assertFalse(facts.import_instruction_present)
                self.assertIn('no-plugin-key', facts.transformer_reasons)
                self.assertTrue(facts.transformer_required)
                self.assertEqual({item.package: item.resolution for item in facts.bandana_imports},
                                 {root_pkg: 'absent' for root_pkg in catalog.BANDANA_ROOT_PACKAGES})

    def test_qualifier_import(self):
        # how the release imports the package of @Qualifier, which the Spring Scanner task needs next to an
        # ExtendedPluginSettingsFactory import: as the POM's instruction evaluates it, else the AMPS default
        amps = ('<plugin><groupId>com.atlassian.maven.plugins</groupId>'
                '<artifactId>confluence-maven-plugin</artifactId><configuration>{}</configuration></plugin>')
        pom = ('<?xml version="1.0" encoding="UTF-8"?>\n<project xmlns="http://maven.apache.org/POM/4.0.0">'
               '<modelVersion>4.0.0</modelVersion><groupId>com.example</groupId><artifactId>teamboard</artifactId>'
               '<version>1.0.0</version><build><plugins>{}</plugins></build></project>\n')
        cases = (('<instructions><Import-Package>*</Import-Package></instructions>', 'mandatory', '*'),
                 ('<instructions><Import-Package>com.atlassian.sal.api.*</Import-Package></instructions>', 'absent',
                  None),
                 ('<instructions><Import-Package>!org.springframework.beans.*,*</Import-Package></instructions>',
                  'absent', '!org.springframework.beans.*'),
                 ('<instructions><Import-Package>org.springframework.*;resolution:="optional",*</Import-Package>'
                  '</instructions>', 'optional', 'org.springframework.*;resolution:="optional"'),
                 ('<instructions><Atlassian-Plugin-Key>k</Atlassian-Plugin-Key></instructions>', 'optional',
                  '*;resolution:=optional'),
                 ('<productVersion>10.2.15</productVersion>', 'absent', None))
        for configuration, resolution, decided_by in cases:
            with self.subTest(configuration=configuration):
                with tempfile.TemporaryDirectory(prefix='bandana-test-') as tmp:
                    root = write_tree(Path(tmp), {'pom.xml': pom.format(amps.format(configuration))})
                    info = build.read_pom(root / 'pom.xml', root)
                    facts, _findings = build.build_facts([info], [], [], [], [])
                self.assertEqual((facts.qualifier_import.package, facts.qualifier_import.resolution,
                                  facts.qualifier_import.decided_by),
                                 (catalog.QUALIFIER_PACKAGE, resolution, decided_by))
        self.assertIsNone(build.build_facts([], [], [], [], [])[0].qualifier_import)

    def test_settings_factory_references(self):
        text = ('<beans xmlns="http://www.springframework.org/schema/beans" '
                'xmlns:osgi="http://www.springframework.org/schema/osgi">\n'
                '    <osgi:reference id="settings"'
                ' interface="com.atlassian.sal.api.pluginsettings.PluginSettingsFactory"/>\n'
                '    <osgi:reference id="ext">\n'
                '        <osgi:interfaces><value>com.atlassian.confluence.api.service.settings.'
                'ExtendedPluginSettingsFactory</value></osgi:interfaces>\n'
                '    </osgi:reference>\n'
                '    <osgi:reference id="appProps" interface="com.atlassian.sal.api.ApplicationProperties"/>\n'
                '</beans>\n')
        rel = 'src/main/resources/META-INF/spring/context.xml'
        facts, _findings = build.build_facts([], [], [build.parse_spring_xml(text, rel)], [], [])
        self.assertEqual(facts.settings_factory_references, [
            'com.atlassian.sal.api.pluginsettings.PluginSettingsFactory (' + rel + ':2)',
            'com.atlassian.confluence.api.service.settings.ExtendedPluginSettingsFactory (' + rel + ':3)'])
        self.assertEqual(build.build_facts([], [], [build.parse_spring_xml(SPRING, rel)], [], [])[0]
                         .settings_factory_references, [])

    def test_malformed_pom_raises(self):
        with tempfile.TemporaryDirectory(prefix='bandana-test-') as tmp:
            root = write_tree(Path(tmp), {'pom.xml': '<project><build></project>'})
            with self.assertRaises(ValueError):
                build.read_pom(root / 'pom.xml', root)


class DescriptorAndSpringTest(unittest.TestCase):

    def test_descriptor_facts_and_findings(self):
        d = build.parse_descriptor(DESCRIPTOR, 'src/main/resources/atlassian-plugin.xml')
        self.assertEqual(d.plugin_key, 'com.example.teamboard')
        self.assertEqual(d.modules['component-import'], 2)
        self.assertEqual(d.modules['component'], 1)
        self.assertEqual(d.modules['xstream-security'], 1)
        self.assertEqual([c for c, _ in d.classes], ['com.example.teamboard.BoardSettings'])
        self.assertEqual([p for p, _ in d.rest_packages], ['com.example.teamboard.rest'])
        facts, findings = build.build_facts([], [d], [], [], [])
        acquired = codes(findings, 'acquire.descriptor')
        self.assertEqual([f.facts['interface'] for f in acquired], ['com.atlassian.bandana.BandanaManager'])
        self.assertEqual(acquired[0].line, 2)
        self.assertEqual(sorted(f.facts['reason'] for f in codes(findings, 'build.transformer-required')),
                         ['component', 'component-import'])
        self.assertEqual(codes(findings, 'xstream.module')[0].facts, {'types': ['com.example.teamboard.BoardLayout']})
        self.assertEqual(facts.transformer_reasons, ['component', 'component-import'])

    def test_descriptor_without_legacy_modules(self):
        d = build.parse_descriptor('<atlassian-plugin key="k"><web-item key="w"/></atlassian-plugin>', 'a.xml')
        facts, findings = build.build_facts([], [d], [], [], [])
        self.assertFalse(facts.transformer_required)
        self.assertEqual(findings, [])

    def test_spring_xml_forms(self):
        sx = build.parse_spring_xml(SPRING, 'src/main/resources/META-INF/spring/plugin-context.xml')
        self.assertTrue(sx.scan_indexes)
        self.assertEqual([c for c, _ in sx.bean_classes], ['com.example.teamboard.LayoutStore',
                                                           'com.example.teamboard.ColumnStore',
                                                           'com.example.teamboard.Plain'])
        _, findings = build.build_facts([], [], [sx], [], [])
        forms = sorted((f.facts['form'], f.line) for f in codes(findings, 'acquire.spring-xml'))
        self.assertEqual(forms, [('bean-property', 10), ('bean-property', 13), ('osgi-reference', 6)])

    def test_host_components_file(self):
        rel = 'src/main/resources/META-INF/spring/atlassian-plugins-host-components.xml'
        sx = build.parse_spring_xml(HOST_COMPONENTS, rel)
        self.assertTrue(sx.is_host_components)
        _, findings = build.build_facts([], [], [sx], [], [])
        self.assertIn('host-components', [f.facts['form'] for f in codes(findings, 'acquire.spring-xml')])
        plain = build.parse_spring_xml('<beans><bean id="a" class="com.example.A"/></beans>',
                                       'src/main/resources/META-INF/spring/atlassian-plugins-host-components.xml')
        self.assertEqual(build.build_facts([], [], [plain], [], [])[1], [])

    def test_spring_scanner_needs_plugin_and_scan_indexes(self):
        sx = build.parse_spring_xml(SPRING, 'src/main/resources/META-INF/spring/plugin-context.xml')
        no_scan = build.parse_spring_xml('<beans/>', 'src/main/resources/META-INF/spring/plugin-context.xml')
        with tempfile.TemporaryDirectory(prefix='bandana-test-') as tmp:
            root = write_tree(Path(tmp), module())
            info = build.read_pom(root / 'plugin' / 'pom.xml', root)
        facts, findings = build.build_facts([info], [], [sx], [], [])
        self.assertTrue(facts.spring_scanner)
        self.assertEqual(codes(findings, 'build.spring-scanner')[0].facts, {'mavenPlugin': True, 'scanIndexes': True})
        self.assertEqual(facts.spring_xml_files, ['src/main/resources/META-INF/spring/plugin-context.xml'])
        facts, findings = build.build_facts([info], [], [no_scan], [], [])
        self.assertFalse(facts.spring_scanner)
        self.assertEqual(codes(findings, 'build.spring-scanner')[0].facts, {'mavenPlugin': True, 'scanIndexes': False})

    def test_start_loaded_classes_from_descriptor_spring_and_rest(self):
        files = {
            'src/main/java/com/example/teamboard/BoardSettings.java':
                'package com.example.teamboard;\nimport com.atlassian.bandana.BandanaManager;\n'
                'public class BoardSettings { private BandanaManager m;\n'
                '  public BoardSettings(BandanaManager m) { this.m = m; } }\n',
            'src/main/java/com/example/teamboard/LayoutStore.java':
                'package com.example.teamboard;\npublic class LayoutStore {}\n',
            'src/main/java/com/example/teamboard/rest/BoardResource.java':
                'package com.example.teamboard.rest;\npublic class BoardResource {}\n',
        }
        parsed = [sources.parse_text(t, rel, 'main', 'java') for rel, t in files.items()]
        findings = sources.source_findings(parsed, sources.build_constant_index(parsed))
        acquisition = codes(findings, 'acquire.constructor-param')[0]
        self.assertFalse(acquisition.enclosing_class.spring_managed)
        d = build.parse_descriptor(DESCRIPTOR, 'src/main/resources/atlassian-plugin.xml')
        sx = build.parse_spring_xml(SPRING, 'src/main/resources/META-INF/spring/plugin-context.xml')
        build.build_facts([], [d], [sx], [], parsed)
        by_name = {c.name: c for sf in parsed for c in sf.classes}
        self.assertEqual(by_name['com.example.teamboard.BoardSettings'].start_loaded_by, ['descriptor'])
        self.assertEqual(by_name['com.example.teamboard.LayoutStore'].start_loaded_by, ['spring-xml'])
        self.assertEqual(by_name['com.example.teamboard.rest.BoardResource'].start_loaded_by, ['rest-package'])
        self.assertTrue(acquisition.enclosing_class.spring_managed)

    def test_velocity(self):
        vm = build.parse_velocity('<p>$title</p>\n#set($x = $bandanaManager.getValue($ctx, "k"))\n', 'board.vm')
        _, findings = build.build_facts([], [], [], [vm, ('other.vm', '<p>plain</p>')], [])
        hits = codes(findings, 'velocity.bandana')
        self.assertEqual([(f.file, f.line, f.language) for f in hits], [('board.vm', 2, 'velocity')])

    def test_velocity_comments_and_prose_are_not_bandana_use(self):
        text = ('## settings used to live in Bandana before 2.0\n'
                '<p>Settings moved from bandana to plugin settings.</p>\n'
                '#* old: $bandanaManager.getValue($ctx, "k")\n'
                '   still a comment *# <p>$title</p>\n'
                '$!{action.bandanaTitle}\n'
                '<p>$title</p> ## $bandanaManager\n'
                '#set($cls = "com.atlassian.bandana.BandanaManager")\n')
        vm = build.parse_velocity(text, 'help.vm')
        self.assertEqual([line for line, _, _ in vm.hits], [5, 7])


class PluginKeyHintTest(unittest.TestCase):

    def test_task_plugin_key_differs_from_the_build(self):
        task = ('package com.example.teamboard;\n'
                'import com.atlassian.sal.api.upgrade.PluginUpgradeTask;\n'
                'public class BoardTask implements PluginUpgradeTask {\n'
                '  public int getBuildNumber() { return 3; }\n'
                '  public String getPluginKey() { return "com.example.old-key"; }\n'
                '}\n')
        parsed = [sources.parse_text(task, 'src/main/java/com/example/teamboard/BoardTask.java', 'main', 'java')]
        with tempfile.TemporaryDirectory(prefix='bandana-test-') as tmp:
            root = write_tree(Path(tmp), module())
            info = build.read_pom(root / 'plugin' / 'pom.xml', root)
        facts, findings = build.build_facts([info], [], [], [], parsed)
        hint = codes(findings, 'hint.plugin-key')
        self.assertEqual(hint[0].facts, {'taskKey': 'com.example.old-key', 'manifestKey': 'com.example.teamboard'})
        self.assertEqual(facts.upgrade_tasks[0].build_number, 3)
        same = task.replace('com.example.old-key', 'com.example.teamboard')
        parsed = [sources.parse_text(same, 'src/main/java/com/example/teamboard/BoardTask.java', 'main', 'java')]
        self.assertEqual(codes(build.build_facts([info], [], [], [], parsed)[1], 'hint.plugin-key'), [])


class BuildLogTest(unittest.TestCase):

    def test_maven_javac_and_kotlin_errors(self):
        with tempfile.TemporaryDirectory(prefix='bandana-test-') as tmp:
            root = write_tree(Path(tmp), {
                'plugin/src/main/java/com/example/teamboard/BoardSettings.java': 'class A {}',
                'plugin/src/main/kotlin/com/example/teamboard/Board.kt': 'class B',
                'lib/src/main/java/com/example/lib/Util.java': 'class C {}',
            })
            first = root / 'plugin'
            settings = first / 'src/main/java/com/example/teamboard/BoardSettings.java'
            log = '\n'.join([
                '[INFO] Compiling 3 source files',
                '[ERROR] {}:[12,34] cannot find symbol'.format(settings),
                '[ERROR]   symbol:   method getValue(com.atlassian.bandana.BandanaContext,java.lang.String,boolean)',
                '[ERROR]   location: variable bandanaManager of type com.atlassian.bandana.BandanaManager',
                '[ERROR] {}:[12,34] cannot find symbol'.format(settings),
                '/ci/workspace/plugin/src/main/java/com/example/teamboard/BoardSettings.java:20: error: '
                'package com.atlassian.bandana does not exist',
                'e: file://{}/src/main/kotlin/com/example/teamboard/Board.kt:5:9 Unresolved reference: BandanaManager'
                .format(first),
                '[ERROR] {}:[3,1] cannot find symbol'.format(root / 'lib/src/main/java/com/example/lib/Util.java'),
                '[ERROR] /elsewhere/Outside.java:[1,1] cannot find symbol',
            ])
            errors = build.parse_build_log(log, [first, root / 'lib'], first)
        got = [(e.file, e.line, e.column, e.symbol) for e in errors]
        self.assertEqual(got, [
            ('src/main/java/com/example/teamboard/BoardSettings.java', 12, 34, 'getValue'),
            ('src/main/java/com/example/teamboard/BoardSettings.java', 20, None, 'com.atlassian.bandana'),
            ('src/main/kotlin/com/example/teamboard/Board.kt', 5, 9, 'BandanaManager'),
            ('../lib/src/main/java/com/example/lib/Util.java', 3, 1, None),
        ])
        self.assertEqual(errors[0].message, 'cannot find symbol')


if __name__ == '__main__':
    unittest.main()
