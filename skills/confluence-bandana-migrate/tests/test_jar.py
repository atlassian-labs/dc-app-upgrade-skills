"""Class-file parsing, the opcode walker, signatures, manifests and jar scanning on jars built at run time."""

from __future__ import annotations

import support  # noqa: F401

import tempfile
import unittest
from pathlib import Path

import classfile_builder as cb
from bandana import jar, model

BM = 'com/atlassian/bandana/BandanaManager'
CTX = 'com/atlassian/bandana/BandanaContext'
BM_DESC = 'L' + BM + ';'
COMPONENT = 'Lorg/springframework/stereotype/Component;'
PKG = 'com/example/teamboard/'
IMPORTS = 'com.atlassian.bandana;resolution:=optional,com.atlassian.confluence.setup.bandana;resolution:=optional'


def settings_class(name: str = 'BoardSettings', annotate: bool = True) -> cb.ClassFile:
    cf = cb.ClassFile(PKG + name)
    if annotate:
        cf.annotate(COMPONENT)
    cf.field('bandanaManager', BM_DESC)
    cf.method('<init>', '(' + BM_DESC + ')V',
              code=[('aload_0',), ('invokespecial', 'java/lang/Object', '<init>', '()V'), ('return',)])
    cf.method('title', '()Ljava/lang/String;', code=[
        ('aload_0',), ('getfield', PKG + name, 'bandanaManager', BM_DESC),
        ('getstatic', 'com/atlassian/confluence/setup/bandana/ConfluenceBandanaContext', 'GLOBAL_CONTEXT',
         'Lcom/atlassian/confluence/setup/bandana/ConfluenceBandanaContext;'),
        ('ldc', 'com.example.teamboard.title'),
        ('invokeinterface', BM, 'getValue', '(' + 'L' + CTX + ';Ljava/lang/String;)Ljava/lang/Object;'),
        ('checkcast', 'java/lang/String'), ('areturn',)])
    return cf


def plain_class(name: str) -> cb.ClassFile:
    return cb.ClassFile(PKG + name).method('run', '()V', code=[('return',)])


def scan(entries, manifest=None, exclusions=()):
    with tempfile.TemporaryDirectory(prefix='bandana-test-') as tmp:
        path = cb.make_jar(Path(tmp) / 'teamboard.jar', entries, manifest=manifest)
        return jar.read_jar(path, 'target/teamboard.jar', list(exclusions))


def codes(result, code):
    return [f for f in result.findings if f.code == code]


class ClassFileTest(unittest.TestCase):

    def test_round_trip(self):
        cf = cb.ClassFile(PKG + 'BoardSettings', interfaces=['java/io/Serializable'], major=61,
                          signature='Ljava/lang/Object;Ljava/util/function/Supplier<Ljava/util/List<'
                                    'Lcom/example/teamboard/BoardLayout;>;>;')
        cf.annotate(COMPONENT)
        cf.field('labels', 'Ljava/util/List;', signature='Ljava/util/List<Ljava/lang/String;>;',
                 annotations=['Ljavax/inject/Inject;'])
        cf.method('get', '()Ljava/lang/Object;', code=[('aconst_null',), ('areturn',)])
        cf.class_ref('[[L' + CTX + ';').class_ref('[I').string('nul\x00and\U0001F600')
        cf.method_ref(BM, 'getKeys', '(L' + CTX + ';)Ljava/lang/Iterable;', interface=True)
        cf.field_ref(PKG + 'Other', 'count', 'I')
        info = jar.parse_class(cf.to_bytes())
        self.assertEqual(info.name, 'com.example.teamboard.BoardSettings')
        self.assertEqual(info.super_name, 'java.lang.Object')
        self.assertEqual(info.interfaces, ['java.io.Serializable'])
        self.assertEqual((info.major, info.minor), (61, 0))
        self.assertEqual(info.annotations, ['org.springframework.stereotype.Component'])
        self.assertIn('com.atlassian.bandana.BandanaContext', info.class_refs)
        self.assertNotIn('I', info.class_refs)
        self.assertIn('nul\x00and\U0001F600', info.strings)
        self.assertIn(('com.atlassian.bandana.BandanaManager', 'getKeys',
                       '(Lcom/atlassian/bandana/BandanaContext;)Ljava/lang/Iterable;', True), info.method_refs)
        self.assertIn(('com.example.teamboard.Other', 'count', 'I'), info.field_refs)
        self.assertEqual(info.fields[0].signature, 'Ljava/util/List<Ljava/lang/String;>;')
        self.assertEqual(info.fields[0].annotations, ['javax.inject.Inject'])
        self.assertEqual(info.methods[0].code, bytes([0x01, 0xb0]))
        self.assertIn('com.example.teamboard.BoardLayout', jar.signature_types(info.signature))

    def test_malformed_class_files(self):
        for data in (b'', b'\xca\xfe\xba\xbe', b'not a class', cb.ClassFile(PKG + 'A').to_bytes()[:-3]):
            with self.assertRaises(ValueError):
                jar.parse_class(data)


class OpcodeTest(unittest.TestCase):

    def test_switch_padding_at_every_alignment(self):
        for lead in range(4):
            code = [('nop',)] * lead + [('tableswitch', 0, 2), ('lookupswitch', 2), ('wide_iinc', 3, 300),
                                        ('athrow',)]
            body = cb.ClassFile(PKG + 'A').method('m', '()V', code=code).to_bytes()
            info = jar.parse_class(body)
            ops = [op for _, op in jar.opcodes(info.methods[0].code)]
            self.assertEqual(ops, [0x00] * lead + [0xaa, 0xab, 0xc4, 0xbf], lead)

    def test_unknown_and_truncated_code(self):
        with self.assertRaises(ValueError):
            jar.opcodes(bytes([0xba, 0x00]))
        with self.assertRaises(ValueError):
            jar.opcodes(bytes([0xcb]))


class SignatureTest(unittest.TestCase):

    def test_descriptor_types(self):
        self.assertEqual(jar.descriptor_types('(L' + CTX + ';[Ljava/lang/String;IJ)' + BM_DESC),
                         ['com.atlassian.bandana.BandanaContext', 'java.lang.String',
                          'com.atlassian.bandana.BandanaManager'])

    def test_signature_types(self):
        sig = ('<T:Ljava/lang/Object;K::Ljava/lang/Comparable<TK;>;>(Ljava/util/Map<TK;+L' + CTX + ';>;'
               '[TT;)Lcom/example/Outer<Ljava/lang/String;>.Inner<*>;^Ljava/io/IOException;')
        self.assertEqual(jar.signature_types(sig), ['java.lang.Object', 'java.lang.Comparable', 'java.util.Map',
                                                    'com.atlassian.bandana.BandanaContext', 'com.example.Outer$Inner',
                                                    'java.lang.String', 'java.io.IOException'])
        self.assertEqual(jar.signature_types('TLIST;'), [])
        self.assertEqual(jar.signature_types(''), [])


class ManifestTest(unittest.TestCase):

    def test_wrapped_manifest(self):
        long_value = ','.join('com.example.teamboard.package{}'.format(i) for i in range(10))
        text = cb.manifest_text({'Import-Package': long_value, 'Atlassian-Plugin-Key': 'com.example.teamboard'})
        self.assertTrue(text.startswith('Manifest-Version: 1.0\r\n'))
        headers = jar.parse_manifest(text.encode('utf-8'))
        self.assertEqual(headers['Import-Package'], long_value)
        self.assertEqual(headers['Atlassian-Plugin-Key'], 'com.example.teamboard')

    def test_lf_endings_and_missing_trailing_newline(self):
        headers = jar.parse_manifest(b'Manifest-Version: 1.0\nBundle-ClassPath: .,META-INF/lib/a.jar')
        self.assertEqual(headers['Bundle-ClassPath'], '.,META-INF/lib/a.jar')


class JarScanTest(unittest.TestCase):

    def test_imports_class_refs_and_start_loading(self):
        entries = {PKG + 'BoardSettings.class': settings_class(),
                   PKG + 'Plain.class': plain_class('Plain')}
        entries.update(cb.spring_index(component=['com.example.teamboard.BoardSettings'],
                                       imports=[BM.replace('/', '.')]))
        result = scan(entries, manifest={'Atlassian-Plugin-Key': 'com.example.teamboard',
                                         'Import-Package': IMPORTS + ',com.example.lib'})
        facts = result.facts
        self.assertEqual(facts.path, 'target/teamboard.jar')
        self.assertTrue(facts.sha256.startswith('sha256:') and len(facts.sha256) == 71)
        self.assertEqual(facts.plugin_key, 'com.example.teamboard')
        self.assertTrue(facts.import_package_present)
        self.assertEqual([(m.package, m.resolution) for m in facts.bandana_imports],
                         [('com.atlassian.bandana', 'optional'),
                          ('com.atlassian.confluence.setup.bandana', 'optional')])
        self.assertEqual(facts.spring_index['imports'], ['com.atlassian.bandana.BandanaManager'])
        by_name = {c.name: c for c in result.classes}
        settings = by_name['com.example.teamboard.BoardSettings']
        self.assertTrue(settings.start_loaded)
        self.assertEqual(settings.start_loaded_by, ['index:component', 'annotation:Component'])
        self.assertIn('com.atlassian.bandana.BandanaManager', settings.bandana_refs)
        self.assertIn('com.atlassian.confluence.setup.bandana.ConfluenceBandanaContext', settings.bandana_refs)
        self.assertIn('com.atlassian.bandana.BandanaManager', settings.signature_types)
        self.assertIn('com.atlassian.bandana.BandanaManager#getValue:(Lcom/atlassian/bandana/BandanaContext;'
                      'Ljava/lang/String;)Ljava/lang/Object;', settings.method_refs)
        self.assertFalse(by_name['com.example.teamboard.Plain'].start_loaded)
        self.assertEqual(by_name['com.example.teamboard.Plain'].bandana_refs, [])
        imports = codes(result, 'jar.import')
        self.assertEqual([(f.facts['package'], f.facts['resolution'], f.facts['unimported']) for f in imports],
                         [('com.atlassian.bandana', 'optional', []),
                          ('com.atlassian.confluence.setup.bandana', 'optional', [])])
        self.assertEqual(imports[0].file, 'target/teamboard.jar!/META-INF/MANIFEST.MF')
        self.assertEqual(imports[0].line, 0)
        self.assertEqual([f.facts for f in codes(result, 'jar.plugin-key')], [{'present': True}])
        self.assertEqual(len(codes(result, 'jar.class-ref')), 1)
        self.assertEqual(codes(result, 'jar.class-ref')[0].file,
                         'target/teamboard.jar!/com/example/teamboard/BoardSettings.class')
        self.assertEqual(codes(result, 'jar.start-loaded')[0].facts['by'], ['index:component', 'annotation:Component'])
        self.assertEqual([f.facts['source'] for f in codes(result, 'acquire.generated')], ['spring-index'])
        self.assertEqual(result.incomplete, [])

    def test_mandatory_and_unimported_packages(self):
        result = scan({PKG + 'BoardSettings.class': settings_class()},
                      manifest={'Import-Package': 'com.atlassian.bandana'})
        facts = codes(result, 'jar.import')[0].facts
        self.assertEqual(facts, {'package': 'com.atlassian.bandana', 'resolution': 'mandatory',
                                 'unimported': ['com.atlassian.confluence.setup.bandana']})
        result = scan({PKG + 'BoardSettings.class': settings_class()}, manifest={'Atlassian-Plugin-Key': 'k'})
        self.assertFalse(result.facts.import_package_present)
        self.assertEqual(codes(result, 'jar.import')[0].facts['resolution'], 'absent')

    def test_generated_import_without_class_references(self):
        result = scan({PKG + 'Plain.class': plain_class('Plain')},
                      manifest={'Import-Package': IMPORTS + ',*'})
        self.assertEqual([(f.facts['source'], f.symbol) for f in codes(result, 'acquire.generated')],
                         [('import-package', 'com.atlassian.bandana'),
                          ('import-package', 'com.atlassian.confluence.setup.bandana')])
        self.assertEqual(codes(result, 'jar.class-ref'), [])

    def test_dynamic_imports_and_missing_plugin_key(self):
        result = scan({PKG + 'Plain.class': plain_class('Plain')},
                      manifest={'DynamicImport-Package': 'com.example.*,com.atlassian.*'})
        self.assertEqual([f.facts['entry'] for f in codes(result, 'jar.dynamic-import')], ['com.atlassian.*'])
        self.assertEqual([f.facts for f in codes(result, 'jar.plugin-key')], [{'present': False}])
        narrow = scan({PKG + 'Plain.class': plain_class('Plain')},
                      manifest={'DynamicImport-Package': 'com.example.*'})
        self.assertEqual(codes(narrow, 'jar.dynamic-import'), [])

    def test_start_loaded_by_descriptor_spring_xml_and_rest_package(self):
        descriptor = ('<atlassian-plugin key="com.example.teamboard">\n'
                      '  <web-item key="w" class="com.example.teamboard.Item"/>\n'
                      '  <rest key="r" path="/x" version="1"><package>com.example.teamboard.rest</package></rest>\n'
                      '</atlassian-plugin>\n')
        spring = '<beans><bean id="s" class="com.example.teamboard.Store"/></beans>'
        entries = {PKG + 'Item.class': plain_class('Item'), PKG + 'Store.class': plain_class('Store'),
                   PKG + 'rest/Resource.class': plain_class('rest/Resource'),
                   PKG + 'Other.class': plain_class('Other'),
                   'atlassian-plugin.xml': descriptor, 'META-INF/spring/plugin-context.xml': spring}
        result = scan(entries, manifest={'Atlassian-Plugin-Key': 'k'})
        by = {c.name.rsplit('.', 1)[-1]: c.start_loaded_by for c in result.classes}
        self.assertEqual(by, {'Item': ['descriptor'], 'Store': ['spring-xml'], 'Resource': ['rest-package'],
                              'Other': []})
        self.assertEqual(result.facts.descriptor_classes, ['com.example.teamboard.Item'])
        self.assertEqual(result.facts.rest_packages, ['com.example.teamboard.rest'])
        self.assertEqual(result.facts.spring_xml_classes, ['com.example.teamboard.Store'])
        self.assertEqual(result.facts.descriptor_modules['component'], 0)

    def test_classes_created_in_constructors_and_static_initializers(self):
        holder = cb.ClassFile(PKG + 'Holder')
        holder.method('<init>', '()V', code=[('aload_0',), ('new', PKG + 'LegacyHelper'), ('dup',),
                                             ('invokespecial', PKG + 'LegacyHelper', '<init>', '()V'), ('return',)])
        holder.method('<clinit>', '()V', code=[('new', 'java/lang/Object'), ('pop',), ('return',)])
        holder.method('later', '()V', code=[('new', PKG + 'Later'), ('pop',), ('return',)])
        info = jar.parse_class(holder.to_bytes())
        self.assertEqual(jar.init_new_types(info), ['com.example.teamboard.LegacyHelper', 'java.lang.Object'])

    def test_strings_versions_internal_refs_and_athrow(self):
        cf = cb.ClassFile(PKG + 'Task', major=69)
        cf.method('doUpgrade', '()Ljava/util/Collection;', code=[
            ('ldc', 'com.atlassian.bandana.BandanaManager'), ('pop',),
            ('new', 'java/lang/IllegalStateException'), ('dup',),
            ('invokespecial', 'java/lang/IllegalStateException', '<init>', '()V'), ('athrow',)])
        cf.string('bandanaManager').string('SELECT BANDANAVALUE FROM BANDANA').string('com.atlassian.bamboo.bandana.X')
        internal = cb.ClassFile(PKG + 'Internal').class_ref('com/atlassian/bandana/dmz/BandanaManagerInternal')
        result = scan({PKG + 'Task.class': cf, PKG + 'Internal.class': internal})
        task = next(c for c in result.classes if c.name.endswith('Task'))
        self.assertEqual(task.athrow_methods, ['doUpgrade'])
        self.assertEqual(task.bandana_refs, [])
        self.assertEqual(task.bandana_strings, ['SELECT BANDANAVALUE FROM BANDANA', 'bandanaManager',
                                                'com.atlassian.bandana.BandanaManager'])
        self.assertEqual(len(codes(result, 'jar.string-ref')), 3)
        self.assertEqual(sorted(f.facts['literal'] for f in codes(result, 'acquire.reflective')),
                         ['bandanaManager', 'com.atlassian.bandana.BandanaManager'])
        self.assertEqual(len(codes(result, 'sql.bandana')), 1)
        self.assertEqual([f.facts['major'] for f in codes(result, 'jar.class-version')], [69])
        self.assertEqual([f.facts['type'] for f in codes(result, 'type.internal')],
                         ['com.atlassian.bandana.dmz.BandanaManagerInternal'])

    def test_bamboo_and_same_simple_name_are_not_bandana(self):
        cf = cb.ClassFile(PKG + 'Other').class_ref('com/atlassian/bamboo/bandana/BambooBandanaContext') \
            .class_ref('com/example/other/BandanaManager')
        result = scan({PKG + 'Other.class': cf})
        self.assertEqual(result.classes[0].bandana_refs, [])
        self.assertEqual(codes(result, 'jar.class-ref'), [])

    def test_nested_jars(self):
        inner = cb.make_jar_bytes({'com/example/lib/Helper.class': cb.ClassFile(
            'com/example/lib/Helper').class_ref(BM)})
        classpath = cb.make_jar_bytes({'com/example/cp/Cp.class': cb.ClassFile('com/example/cp/Cp')})
        entries = {PKG + 'Plain.class': plain_class('Plain'), 'META-INF/lib/helper.jar': inner,
                   'lib/cp.jar': classpath, 'META-INF/lib/broken.jar': b'not a zip'}
        result = scan(entries, manifest={'Bundle-ClassPath': '.,lib/cp.jar'})
        self.assertEqual(sorted(result.facts.nested), ['META-INF/lib/broken.jar', 'META-INF/lib/helper.jar',
                                                       'lib/cp.jar'])
        helper = next(c for c in result.classes if c.name == 'com.example.lib.Helper')
        self.assertEqual(helper.entry, 'META-INF/lib/helper.jar!/com/example/lib/Helper.class')
        self.assertEqual(helper.jar, 'target/teamboard.jar')
        self.assertIn('com.example.cp.Cp', [c.name for c in result.classes])
        self.assertEqual(codes(result, 'jar.class-ref')[0].file,
                         'target/teamboard.jar!/META-INF/lib/helper.jar!/com/example/lib/Helper.class')
        self.assertEqual([(i.file, i.reason) for i in result.incomplete],
                         [('target/teamboard.jar!/META-INF/lib/broken.jar', 'bad-zip')])

    def test_bad_class_and_bad_zip(self):
        result = scan({PKG + 'Bad.class': b'\xca\xfe\xba\xbe\x00', PKG + 'Plain.class': plain_class('Plain')})
        self.assertEqual([i.reason for i in result.incomplete], ['bad-class-file'])
        self.assertEqual([c.name for c in result.classes], ['com.example.teamboard.Plain'])
        with tempfile.TemporaryDirectory(prefix='bandana-test-') as tmp:
            path = Path(tmp) / 'broken.jar'
            path.write_bytes(b'not a zip at all')
            broken = jar.read_jar(path, 'broken.jar', [])
            missing = jar.read_jar(Path(tmp) / 'missing.jar', 'missing.jar', [])
        self.assertEqual([i.reason for i in broken.incomplete], ['bad-zip'])
        self.assertEqual([i.reason for i in missing.incomplete], ['unreadable'])

    def test_exclusions_by_package_segment_and_path(self):
        seed = cb.ClassFile('com/example/teamboard/seed/Seed').class_ref(BM).string('bandanaManager')
        seedling = cb.ClassFile('com/example/teamboard/seedling/Grow').class_ref(BM)
        other = cb.ClassFile('com/example/teamboard/tools/Tool').class_ref(BM)
        entries = {'com/example/teamboard/seed/Seed.class': seed,
                   'com/example/teamboard/seedling/Grow.class': seedling,
                   'com/example/teamboard/tools/Tool.class': other}
        exclusions = [model.Exclusion(package='com.example.teamboard.seed', path=None, source='caller', codes=None),
                      model.Exclusion(package=None, path='**/tools/**', source='caller', codes=None)]
        result = scan(entries, exclusions=exclusions)
        self.assertEqual([c.name for c in result.classes], ['com.example.teamboard.seedling.Grow'])
        self.assertEqual(result.excluded_counts['com.example.teamboard.seed'],
                         {'jar.class-ref': 1, 'jar.string-ref': 1, 'acquire.reflective': 1})
        self.assertEqual(result.excluded_counts['**/tools/**'], {'jar.class-ref': 1})
        self.assertEqual([f.symbol for f in codes(result, 'jar.class-ref')], ['com.example.teamboard.seedling.Grow'])
        unexcluded = scan(entries)
        self.assertEqual(len(codes(unexcluded, 'jar.class-ref')), 3)


if __name__ == '__main__':
    unittest.main()
