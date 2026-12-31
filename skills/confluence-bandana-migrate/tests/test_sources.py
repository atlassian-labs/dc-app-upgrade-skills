"""Source detection: the lexer, name resolution, constants and every source finding code (groups A to E)."""

from __future__ import annotations

import support  # noqa: F401

import tempfile
import unittest
from pathlib import Path
from typing import Dict, List

from bandana import model, sources

PKG = 'package com.example.teamboard;\n\n'
BANDANA_IMPORTS = ('import com.atlassian.bandana.BandanaManager;\n'
                   'import com.atlassian.confluence.setup.bandana.ConfluenceBandanaContext;\n')


def scan(files: Dict[str, str]) -> List[model.Finding]:
    parsed = []
    for rel, text in files.items():
        language = sources.LANGUAGES[Path(rel).suffix]
        scope = 'test' if '/src/test/' in '/' + rel else 'main'
        parsed.append(sources.parse_text(text, rel, scope, language))
    constants = sources.build_constant_index(parsed)
    return sources.source_findings(parsed, constants)


def of(findings: List[model.Finding], code: str) -> List[model.Finding]:
    return [f for f in findings if f.code == code]


def java(body: str, imports: str = BANDANA_IMPORTS, name: str = 'BoardSettings') -> Dict[str, str]:
    return {'src/main/java/com/example/teamboard/{}.java'.format(name): PKG + imports + '\n' + body}


def settings_class(members: str, imports: str = BANDANA_IMPORTS, header: str = 'public class BoardSettings') -> str:
    return PKG + imports + '\n' + header + ' {\n' + members + '\n}\n'


SETTINGS = 'src/main/java/com/example/teamboard/BoardSettings.java'
KEYS = 'src/main/java/com/example/teamboard/BoardKeys.java'
KEYS_TEXT = (PKG + 'public final class BoardKeys {\n'
             '    static final String PREFIX = "com.example.teamboard.";\n'
             '    public static final String TITLE = PREFIX + "title";\n'
             '    public static final String LAYOUT = PREFIX + "layout";\n'
             '    private BoardKeys() {}\n'
             '}\n')


class LexerTest(unittest.TestCase):

    def test_comments_are_dropped_and_strings_kept(self):
        text = '// BandanaManager\n/* com.atlassian.bandana.BandanaManager */ String s = "// not a comment";'
        tokens = sources.lex(text, 'java')
        self.assertEqual([t.text for t in tokens], ['String', 's', '=', '"// not a comment"', ';'])
        self.assertEqual(tokens[3].kind, 'string')
        self.assertEqual(tokens[3].value, '// not a comment')
        self.assertEqual((tokens[0].line, tokens[0].column), (2, 44))

    def test_escapes_char_literals_and_text_blocks(self):
        text = 'char q = \'"\'; String a = "x\\"y\\u0041"; String b = """\n    line "one"\n    """;'
        tokens = sources.lex(text, 'java')
        values = [t.value for t in tokens if t.kind in ('string', 'char')]
        self.assertEqual(values[0], '"')
        self.assertEqual(values[1], 'x"yA')
        self.assertIn('line "one"', values[2])

    def test_kotlin_nested_comments_and_templates(self):
        text = '/* outer /* inner */ still comment */ val k = "a${map["b"]}c" + "plain"'
        tokens = sources.lex(text, 'kotlin')
        strings = [t for t in tokens if t.kind == 'string']
        self.assertEqual(len(strings), 2)
        self.assertTrue(strings[0].template)
        self.assertFalse(strings[1].template)
        self.assertNotIn('outer', [t.text for t in tokens])

    def test_java_block_comments_do_not_nest(self):
        tokens = sources.lex('/* a /* b */ int x;', 'java')
        self.assertEqual([t.text for t in tokens], ['int', 'x', ';'])

    def test_groovy_single_quoted_strings(self):
        tokens = sources.lex("def k = 'com.atlassian.bandana.BandanaManager'", 'groovy')
        self.assertEqual(tokens[-1].kind, 'string')
        self.assertEqual(tokens[-1].value, 'com.atlassian.bandana.BandanaManager')

    def test_generics_close_as_single_tokens(self):
        tokens = sources.lex('Map<String, List<String>> m;', 'java')
        self.assertEqual([t.text for t in tokens].count('>'), 2)

    def test_unterminated_string_raises(self):
        with self.assertRaises(ValueError):
            sources.lex('String s = "open;\n', 'java')
        with self.assertRaises(ValueError):
            sources.lex('/* never closed', 'java')

    def test_unbalanced_brackets_raise_on_parse(self):
        with self.assertRaises(ValueError):
            sources.parse_text(PKG + 'class A { void f() { }', 'A.java', 'main', 'java')


class ParseTest(unittest.TestCase):

    def test_parse_source_reads_a_file(self):
        with tempfile.TemporaryDirectory(prefix='bandana-test-') as tmp:
            path = Path(tmp) / 'BoardSettings.java'
            path.write_text(settings_class('    private BandanaManager bandanaManager;'), encoding='utf-8')
            sf = sources.parse_source(path, 'src/main/java/com/example/teamboard/BoardSettings.java', 'main')
        self.assertEqual(sf.language, 'java')
        self.assertEqual(sf.package, 'com.example.teamboard')
        self.assertIn('com.atlassian.bandana.BandanaManager', sf.imports)
        self.assertFalse(sf.lexical_only)
        self.assertEqual(sf.classes[0].name, 'com.example.teamboard.BoardSettings')
        self.assertIn('com.atlassian.bandana.BandanaManager', sf.classes[0].bandana_types)

    def test_parse_source_rejects_non_utf8(self):
        with tempfile.TemporaryDirectory(prefix='bandana-test-') as tmp:
            path = Path(tmp) / 'Bad.java'
            path.write_bytes(b'class Bad { String s = "\xff\xfe"; }')
            with self.assertRaises(UnicodeDecodeError):
                sources.parse_source(path, 'Bad.java', 'main')

    def test_resolve_name(self):
        sf = sources.parse_text(PKG + 'import com.atlassian.bandana.BandanaManager;\nimport com.other.*;\n'
                                'class A {}', 'A.java', 'main', 'java')
        self.assertEqual(sources.resolve_name('BandanaManager', sf), 'com.atlassian.bandana.BandanaManager')
        self.assertEqual(sources.resolve_name('String', sf), 'java.lang.String')
        self.assertEqual(sources.resolve_name('A', sf), 'com.example.teamboard.A')
        self.assertIsNone(sources.resolve_name('BandanaContext', sf))
        self.assertEqual(sources.resolve_name('com.atlassian.bandana.BandanaContext', sf),
                         'com.atlassian.bandana.BandanaContext')

    def test_wildcard_import_resolves_known_bandana_types(self):
        sf = sources.parse_text(PKG + 'import com.atlassian.bandana.*;\nclass A {}', 'A.java', 'main', 'java')
        self.assertEqual(sources.resolve_name('BandanaManager', sf), 'com.atlassian.bandana.BandanaManager')

    def test_source_classes_and_nested_names(self):
        text = settings_class('    static class Holder implements com.atlassian.bandana.BandanaContext {}\n'
                              '    private BandanaManager manager;\n'
                              '    public String title(String spaceKey) { return null; }',
                              header='@org.springframework.stereotype.Component\npublic class BoardSettings')
        sf = sources.parse_text(text, SETTINGS, 'main', 'java')
        names = [c.name for c in sf.classes]
        self.assertIn('com.example.teamboard.BoardSettings$Holder', names)
        outer = sf.classes[names.index('com.example.teamboard.BoardSettings')]
        self.assertTrue(outer.spring_managed)
        self.assertEqual(outer.start_loaded_by, ['annotation:Component'])
        self.assertIn('com.atlassian.bandana.BandanaManager', outer.field_types)
        self.assertIn('java.lang.String', outer.signature_types)

    def test_settings_factory_imports(self):
        imports = ('import com.atlassian.confluence.api.service.settings.ExtendedPluginSettingsFactory;\n'
                   'import com.atlassian.plugin.spring.scanner.annotation.imports.ComponentImport;\n'
                   'import com.atlassian.sal.api.pluginsettings.PluginSettingsFactory;\n'
                   'import org.springframework.beans.factory.annotation.Qualifier;\n')
        text = settings_class(
            '    @ComponentImport("namedFactory")\n'
            '    private ExtendedPluginSettingsFactory named;\n'
            '    private ExtendedPluginSettingsFactory notImported;\n'
            '    public BoardSettings(@ComponentImport final ExtendedPluginSettingsFactory factory,\n'
            '            @ComponentImport @Qualifier("extendedPluginSettingsFactory") PluginSettingsFactory settings,\n'
            '            final PluginSettingsFactory plain) {}\n'
            '    static class Inner {\n'
            '        Inner(@com.atlassian.plugin.spring.scanner.annotation.imports.ComponentImport(value = "x")\n'
            '              ExtendedPluginSettingsFactory f, @ComponentImport String other) {}\n'
            '    }', imports=imports)
        sf = sources.parse_text(text, SETTINGS, 'main', 'java')
        by_name = {c.name: c for c in sf.classes}
        extended = 'com.atlassian.confluence.api.service.settings.ExtendedPluginSettingsFactory'
        self.assertEqual(by_name['com.example.teamboard.BoardSettings'].settings_factory_imports, [
            extended, extended + '#namedFactory', 'com.atlassian.sal.api.pluginsettings.PluginSettingsFactory'])
        self.assertEqual(by_name['com.example.teamboard.BoardSettings$Inner'].settings_factory_imports,
                         [extended + '#x'])

    def test_member_facts(self):
        # modifiers, methods and constructors of main-scope Java classes, with types resolved across the scan's files
        codec = ('package com.example.teamboard;\n'
                 'import java.util.List;\n'
                 'import java.util.Map;\n'
                 'public final class LayoutCodec {\n'
                 '    public static String write(final Layout layout) { return null; }\n'
                 '    public static Layout read(String text) { return null; }\n'
                 '    static List<String> lines(final Iterable<?> items, int... sizes) { return null; }\n'
                 '    public static <T> T any(String text) { return null; }\n'
                 '    public static String checked(Object o) throws java.io.IOException, LayoutError { return null; }\n'
                 '    public static Map<String, String> pairs(CharSequence text) { return null; }\n'
                 '    private LayoutCodec() {}\n'
                 '    public static class Holder { public Holder(String a) {} Holder(long b) throws Exception {} }\n'
                 '    class Inner {}\n'
                 '    interface Parts { String part(); static String join(String a) { return a; } class Piece {} }\n'
                 '    enum Kind { A }\n'
                 '}\n')
        layout = ('package com.example.teamboard;\npublic class Layout {}\n'
                  'class LayoutError extends Exception {}\n')
        test_codec = 'package com.example.teamboard;\npublic class LayoutCodecTest { public void check() {} }\n'
        files = [sources.parse_text(codec, 'src/main/java/com/example/teamboard/LayoutCodec.java', 'main', 'java'),
                 sources.parse_text(layout, 'src/main/java/com/example/teamboard/Layout.java', 'main', 'java'),
                 sources.parse_text(test_codec, 'src/test/java/com/example/teamboard/LayoutCodecTest.java', 'test',
                                    'java')]
        sources.source_findings(files, sources.build_constant_index(files))
        by_name = {c.name: c for sf in files for c in sf.classes}
        found = by_name['com.example.teamboard.LayoutCodec']
        self.assertEqual(found.modifiers, ['final', 'public'])
        methods = {(m.name, tuple(m.params)): m for m in found.methods}
        write = methods[('write', ('com.example.teamboard.Layout',))]      # same package, another file
        self.assertEqual((write.modifiers, write.returns, write.generic), (['public', 'static'], 'java.lang.String',
                                                                            False))
        self.assertEqual(methods[('read', ('java.lang.String',))].returns, 'com.example.teamboard.Layout')
        lines = methods[('lines', ('java.lang.Iterable<?>', 'int[]'))]   # primitives are not boxed
        self.assertEqual((lines.modifiers, lines.returns), (['static'], 'java.util.List<java.lang.String>'))
        self.assertTrue(methods[('any', ('java.lang.String',))].generic)
        self.assertEqual(methods[('any', ('java.lang.String',))].throws, [])
        self.assertEqual(methods[('checked', ('java.lang.Object',))].throws,
                         ['java.io.IOException', 'com.example.teamboard.LayoutError'])
        self.assertEqual(methods[('pairs', ('java.lang.CharSequence',))].returns,
                         'java.util.Map<java.lang.String,java.lang.String>')
        self.assertEqual(methods[('<init>', ())].modifiers, ['private'])
        self.assertIsNone(methods[('<init>', ())].returns)
        holder = by_name['com.example.teamboard.LayoutCodec$Holder']
        self.assertEqual(holder.modifiers, ['public', 'static'])
        self.assertEqual([(m.name, m.modifiers, m.params, m.throws) for m in holder.methods],
                         [('<init>', ['public'], ['java.lang.String'], []),
                          ('<init>', [], ['long'], ['java.lang.Exception'])])
        self.assertEqual(by_name['com.example.teamboard.LayoutCodec$Inner'].modifiers, [])
        parts = by_name['com.example.teamboard.LayoutCodec$Parts']
        self.assertEqual(parts.modifiers, ['static'])                      # a nested interface is static
        self.assertEqual({m.name: m.modifiers for m in parts.methods},
                         {'part': ['abstract', 'public'], 'join': ['public', 'static']})
        self.assertEqual(by_name['com.example.teamboard.LayoutCodec$Parts$Piece'].modifiers, ['public', 'static'])
        self.assertEqual(by_name['com.example.teamboard.LayoutCodec$Kind'].modifiers, ['static'])
        test_class = by_name['com.example.teamboard.LayoutCodecTest']
        self.assertEqual((test_class.modifiers, test_class.methods), ([], []))   # test scope: not recorded
        again = model.from_json(model.SourceClass, model.to_json(found))
        self.assertEqual(again, found)

    def test_settings_factory_imports_through_confluence_import(self):
        # @ConfluenceImport is Spring Scanner's Confluence-only form of @ComponentImport (index file imports-confluence)
        imports = ('import com.atlassian.confluence.api.service.settings.ExtendedPluginSettingsFactory;\n'
                   'import com.atlassian.plugin.spring.scanner.annotation.imports.ConfluenceImport;\n'
                   'import com.atlassian.sal.api.pluginsettings.PluginSettingsFactory;\n')
        text = settings_class(
            '    @ConfluenceImport("namedFactory")\n'
            '    private PluginSettingsFactory named;\n'
            '    public BoardSettings(@ConfluenceImport final ExtendedPluginSettingsFactory factory) {}',
            imports=imports)
        sf = sources.parse_text(text, SETTINGS, 'main', 'java')
        by_name = {c.name: c for c in sf.classes}
        self.assertEqual(by_name['com.example.teamboard.BoardSettings'].settings_factory_imports, [
            'com.atlassian.confluence.api.service.settings.ExtendedPluginSettingsFactory',
            'com.atlassian.sal.api.pluginsettings.PluginSettingsFactory#namedFactory'])

    def test_calls_and_literals(self):
        text = settings_class('    private BandanaManager bandanaManager;\n'
                              '    String title() {\n'
                              '        return (String) bandanaManager.getValue(\n'
                              '            ConfluenceBandanaContext.GLOBAL_CONTEXT, /* key */'
                              ' "com.example.teamboard.title");\n'
                              '    }')
        sf = sources.parse_text(text, SETTINGS, 'main', 'java')
        call = next(c for c in sf.calls if c.method == 'getValue')
        self.assertEqual(call.receiver, 'bandanaManager')
        self.assertEqual(call.receiver_type, 'com.atlassian.bandana.BandanaManager')
        self.assertEqual(call.args[1], '"com.example.teamboard.title"')
        self.assertEqual(call.cast_type, 'java.lang.String')
        self.assertEqual(call.enclosing_member, 'title()')
        self.assertEqual(call.enclosing_class, 'com.example.teamboard.BoardSettings')
        self.assertIn('com.example.teamboard.title', [lit.value for lit in sf.literals])


class ConstantsTest(unittest.TestCase):

    def test_cross_file_concatenated_constants(self):
        files = [sources.parse_text(KEYS_TEXT, KEYS, 'main', 'java'),
                 sources.parse_text(PKG + 'import static com.example.teamboard.BoardKeys.TITLE;\n'
                                    'interface More { String SUB = TITLE + ".sub"; String OTHER = Other.X; }',
                                    'src/main/java/com/example/teamboard/More.java', 'main', 'java')]
        index = sources.build_constant_index(files)
        self.assertEqual(index['com.example.teamboard.BoardKeys.TITLE'], 'com.example.teamboard.title')
        self.assertEqual(index['com.example.teamboard.More.SUB'], 'com.example.teamboard.title.sub')
        self.assertNotIn('com.example.teamboard.More.OTHER', index)

    def test_non_final_or_non_string_fields_are_not_constants(self):
        sf = sources.parse_text(PKG + 'class K { static String A = "a"; static final int B = 1; '
                                'final String C = "c"; static final String D = "d"; }', 'K.java', 'main', 'java')
        self.assertEqual(sources.build_constant_index([sf]), {'com.example.teamboard.K.D': 'd'})

    def test_kotlin_const_val(self):
        sf = sources.parse_text('package com.example.teamboard\nobject Keys { const val TITLE = "t" }',
                                'Keys.kt', 'main', 'kotlin')
        self.assertEqual(sources.build_constant_index([sf]), {'com.example.teamboard.Keys.TITLE': 't'})


class TypeFindingsTest(unittest.TestCase):

    def test_type_public_from_import_wildcard_and_qualified_name(self):
        findings = scan(java('public class BoardSettings {\n'
                             '    private com.atlassian.confluence.setup.bandana.NoParentBandanaContext ctx;\n}\n',
                             imports='import com.atlassian.bandana.BandanaManager;\n'
                                     'import com.atlassian.confluence.setup.bandana.*;\n'))
        types = sorted(f.facts['type'] for f in of(findings, 'type.public'))
        self.assertEqual(types, ['com.atlassian.bandana.BandanaManager', 'com.atlassian.confluence.setup.bandana.*',
                                 'com.atlassian.confluence.setup.bandana.NoParentBandanaContext'])

    def test_type_public_negatives(self):
        comment_only = java('// import com.atlassian.bandana.BandanaManager;\n/* com.atlassian.bandana.X */\n'
                            'public class BoardSettings {}\n', imports='')
        string_only = java('public class BoardSettings { String n = "com.atlassian.bandana.BandanaManager"; }\n',
                           imports='')
        bamboo = java('public class BoardSettings {}\n',
                      imports='import com.atlassian.bamboo.bandana.BambooBandanaContext;\n')
        other = java('public class BoardSettings { private BandanaManager m; }\n',
                     imports='import com.example.other.BandanaManager;\n')
        for files in (comment_only, string_only, bamboo, other):
            self.assertEqual(of(scan(files), 'type.public'), [], files)
        self.assertEqual(len(of(scan(bamboo), 'bamboo.signal')), 1)
        self.assertEqual(len(of(scan(string_only), 'acquire.reflective')), 1)

    def test_kotlin_is_lexical(self):
        kt = {'src/main/kotlin/com/example/teamboard/Board.kt':
              'package com.example.teamboard\n'
              'import com.atlassian.bandana.BandanaManager\n'
              'import com.atlassian.confluence.setup.bandana.ConfluenceBandanaContext\n'
              'class Board(private val bandanaManager: BandanaManager) {\n'
              '    fun title() = bandanaManager.getValue(ConfluenceBandanaContext.GLOBAL_CONTEXT, "k")\n'
              '}\n'}
        findings = scan(kt)
        self.assertEqual(len(of(findings, 'type.public')), 2)
        self.assertEqual(of(findings, 'read.value'), [])
        sf = sources.parse_text(kt['src/main/kotlin/com/example/teamboard/Board.kt'], 'Board.kt', 'main', 'kotlin')
        self.assertTrue(sf.lexical_only)
        self.assertEqual(sf.calls, [])
        self.assertEqual(sf.classes[0].bandana_types,
                         ['com.atlassian.bandana.BandanaManager',
                          'com.atlassian.confluence.setup.bandana.ConfluenceBandanaContext'])

    def test_groovy_and_scala_are_lexical(self):
        groovy = ('package com.example.teamboard\n'
                  'import com.atlassian.bandana.BandanaManager\n'
                  'import org.springframework.beans.factory.annotation.Autowired\n'
                  'class Board {\n    @Autowired BandanaManager bandanaManager\n'
                  "    def title() { bandanaManager.getValue(null, 'com.example.teamboard.title') }\n}\n")
        scala = ('package com.example.teamboard\n'
                 'import com.atlassian.confluence.setup.bandana.{ConfluenceBandanaContext, KeyedBandanaContext => K}\n'
                 'class Board(ctx: ConfluenceBandanaContext) extends K\n')
        findings = scan({'src/main/groovy/com/example/teamboard/Board.groovy': groovy,
                         'src/main/scala/com/example/teamboard/Board.scala': scala})
        self.assertEqual(sorted(f.facts['type'] for f in of(findings, 'type.public')),
                         ['com.atlassian.bandana.BandanaManager',
                          'com.atlassian.confluence.setup.bandana.ConfluenceBandanaContext',
                          'com.atlassian.confluence.setup.bandana.KeyedBandanaContext'])
        self.assertEqual([(f.language, f.facts['target']) for f in of(findings, 'acquire.inject')],
                         [('groovy', 'field')])
        self.assertEqual(of(findings, 'read.value'), [])
        sf = sources.parse_text(scala, 'Board.scala', 'main', 'scala')
        self.assertEqual(sf.classes[0].extends, 'com.atlassian.confluence.setup.bandana.KeyedBandanaContext')

    def test_type_internal(self):
        findings = scan(java('public class BoardSettings {}\n',
                             imports='import com.atlassian.bandana.dmz.BandanaManagerInternal;\n'
                                     'import com.atlassian.bandana.DefaultBandanaManager;\n'
                                     'import com.atlassian.bandana.impl.*;\n'
                                     'import com.atlassian.confluence.setup.bandana.persistence.dao.'
                                     'ConfluenceBandanaRecordDao;\n'
                                     'import com.atlassian.confluence.impl.bandana.SomeType;\n'
                                     'import com.atlassian.bandana.BandanaManager;\n'))
        self.assertEqual(len(of(findings, 'type.internal')), 5)
        self.assertEqual([f.facts['type'] for f in of(findings, 'type.public')],
                         ['com.atlassian.bandana.BandanaManager'])

    def test_type_context_impl(self):
        text = (PKG + 'import com.atlassian.bandana.BandanaContext;\n'
                'import com.atlassian.confluence.setup.bandana.KeyedBandanaContext;\n'
                'public final class BoardContext implements KeyedBandanaContext {\n'
                '    static final String KEY = "com.example.teamboard.boards";\n'
                '    public String getContextKey() { return KEY; }\n'
                '    public BandanaContext getParentContext() { return null; }\n'
                '}\n')
        findings = scan({'src/main/java/com/example/teamboard/BoardContext.java': text})
        impl = of(findings, 'type.context-impl')
        self.assertEqual(len(impl), 1)
        self.assertEqual(impl[0].facts['contextKey']['value'], 'com.example.teamboard.boards')
        self.assertEqual(impl[0].facts['contextKey']['kind'], 'constant')
        self.assertIs(impl[0].facts['parentNull'], True)
        self.assertIs(impl[0].facts['serializerFactory'], False)
        self.assertTrue(impl[0].enclosing_class.implements_bandana)
        other = text.replace('import com.atlassian.confluence.setup.bandana.KeyedBandanaContext;',
                             'import com.example.other.KeyedBandanaContext;')
        self.assertEqual(of(scan({'src/main/java/com/example/teamboard/BoardContext.java': other}),
                            'type.context-impl'), [])

    def test_serializer_and_factory(self):
        serializer = (PKG + 'import com.atlassian.confluence.setup.bandana.BandanaSerializer;\n'
                      'import java.io.*;\n'
                      'public final class LayoutSerializer implements BandanaSerializer {\n'
                      '    public void serialize(Object value, Writer writer) throws IOException {\n'
                      '        writer.write(((BoardLayout) value).toText());\n'
                      '    }\n'
                      '    public Object deserialize(Reader reader) throws IOException {\n'
                      '        return BoardLayout.parse(reader.toString());\n'
                      '    }\n'
                      '}\n')
        layout = (PKG + 'public final class BoardLayout {\n'
                  '    public String toText() { return ""; }\n'
                  '    public static BoardLayout parse(String text) { return new BoardLayout(); }\n'
                  '}\n')
        context = (PKG + 'import com.atlassian.bandana.BandanaContext;\n'
                   'import com.atlassian.confluence.setup.bandana.*;\n'
                   'public final class LayoutContext implements KeyedBandanaContext, BandanaSerializerFactory {\n'
                   '    public String getContextKey() { return "com.example.teamboard.layout"; }\n'
                   '    public BandanaContext getParentContext() { return null; }\n'
                   '    public BandanaSerializer getSerializer() { return new LayoutSerializer(); }\n'
                   '}\n')
        base = 'src/main/java/com/example/teamboard/'
        files = {base + 'LayoutSerializer.java': serializer, base + 'BoardLayout.java': layout,
                 base + 'LayoutContext.java': context}
        findings = scan(files)
        ser = of(findings, 'type.serializer')
        self.assertEqual(len(ser), 1)
        self.assertIn('com.example.teamboard.BoardLayout#toText', ser[0].facts['codecCalls']['serialize'])
        self.assertIn('com.example.teamboard.BoardLayout#parse', ser[0].facts['codecCalls']['deserialize'])
        self.assertIs(ser[0].facts['usedDirectly'], False)
        self.assertEqual(len(of(findings, 'type.serializer-factory')), 1)
        self.assertIs(of(findings, 'type.context-impl')[0].facts['serializerFactory'], True)
        direct = dict(files)
        direct[base + 'Use.java'] = (PKG + 'import com.atlassian.confluence.setup.bandana.BandanaSerializer;\n'
                                     'class Use { Object f() throws Exception { BandanaSerializer s = '
                                     'new LayoutSerializer(); return s.deserialize(null); } }\n')
        self.assertIs(of(scan(direct), 'type.serializer')[0].facts['usedDirectly'], True)
        other = serializer.replace('com.atlassian.confluence.setup.bandana.BandanaSerializer',
                                   'com.example.other.BandanaSerializer')
        self.assertEqual(of(scan({base + 'LayoutSerializer.java': other}), 'type.serializer'), [])

    def test_type_record(self):
        holder = java('public class BoardSettings {\n'
                      '    Object row() { return new ConfluenceBandanaRecord("_GLOBAL", "k", "v"); }\n}\n',
                      imports='import com.atlassian.confluence.setup.bandana.ConfluenceBandanaRecord;\n')
        record = of(scan(holder), 'type.record')
        self.assertEqual(len(record), 1)
        self.assertIs(record[0].facts['persisted'], False)
        persisted = java('public class BoardSettings {\n'
                         '    String q = "from ConfluenceBandanaRecord r where r.key = :k";\n'
                         '    ConfluenceBandanaRecord last;\n}\n',
                         imports='import com.atlassian.confluence.setup.bandana.ConfluenceBandanaRecord;\n')
        self.assertIs(of(scan(persisted), 'type.record')[0].facts['persisted'], True)
        other = java('public class BoardSettings { ConfluenceBandanaRecord r; }\n',
                     imports='import com.example.other.ConfluenceBandanaRecord;\n')
        self.assertEqual(of(scan(other), 'type.record'), [])

    def test_keys_constants_and_owned_keys(self):
        files = java('public class BoardSettings {\n'
                     '    private BandanaManager bandanaManager;\n'
                     '    Object settings() { return bandanaManager.getValue(ConfluenceBandanaContext.GLOBAL_CONTEXT,'
                     ' ConfluenceBandanaKeys.SETTINGS); }\n'
                     '    String prefix() { return PLUGINS_SETTINGS_PREFIX; }\n}\n',
                     imports=BANDANA_IMPORTS + 'import com.atlassian.confluence.setup.bandana.ConfluenceBandanaKeys;\n'
                     'import static com.atlassian.confluence.setup.bandana.ConfluenceBandanaKeys.'
                     'PLUGINS_SETTINGS_PREFIX;\n')
        findings = scan(files)
        self.assertEqual(sorted(f.facts['constant'] for f in of(findings, 'type.keys-constants')),
                         ['PLUGINS_SETTINGS_PREFIX', 'SETTINGS'])
        owned = of(findings, 'key.confluence-owned')
        self.assertEqual(sorted((f.facts['ownedKey'], f.facts['prefix']) for f in owned),
                         [('atlassian.confluence.settings', False), ('plugin.settings.', True)])
        read = of(findings, 'read.value')[0]
        self.assertEqual(read.key.value, 'atlassian.confluence.settings')
        other = java('public class BoardSettings { String s = ConfluenceBandanaKeys.SETTINGS; }\n',
                     imports='import com.example.other.ConfluenceBandanaKeys;\n')
        self.assertEqual(of(scan(other), 'type.keys-constants'), [])

    def test_removed_members(self):
        files = java('public class BoardSettings {\n'
                     '    private BandanaManager bandanaManager;\n'
                     '    Object a(ConfluenceBandanaContext ctx) { return bandanaManager.getValue(ctx, "k", true); }\n'
                     '    String b(ConfluenceBandanaContext ctx) { return ctx.getSpaceKey(); }\n'
                     '    boolean c() { return ConfluenceBandanaContext.GLOBAL_CONTEXT.isGlobal(); }\n'
                     '    String d(Board board) { return board.getSpaceKey(); }\n}\n')
        members = sorted(f.facts['member'] for f in of(scan(files), 'type.removed-member'))
        self.assertEqual(members, ['getSpaceKey', 'getValue/3', 'isGlobal'])


class AcquisitionTest(unittest.TestCase):

    def test_component_import_on_constructor_parameter_and_field(self):
        files = java('@org.springframework.stereotype.Component\npublic class BoardSettings {\n'
                     '    @ComponentImport @Qualifier("bandanaManager") private BandanaManager field;\n'
                     '    public BoardSettings(@ComponentImport final BandanaManager bandanaManager) {}\n}\n',
                     imports=BANDANA_IMPORTS +
                     'import com.atlassian.plugin.spring.scanner.annotation.imports.ComponentImport;\n'
                     'import org.springframework.beans.factory.annotation.Qualifier;\n')
        found = of(scan(files), 'acquire.component-import')
        self.assertEqual(sorted((f.facts['target'], f.facts['qualifier']) for f in found),
                         [('field', 'bandanaManager'), ('param', None)])
        self.assertTrue(found[0].enclosing_class.spring_managed)

    def test_component_import_negatives(self):
        non_bandana = java('public class BoardSettings {\n'
                           '    public BoardSettings(@ComponentImport final SpaceManager spaceManager) {}\n}\n',
                           imports='import com.atlassian.plugin.spring.scanner.annotation.imports.ComponentImport;\n'
                                   'import com.atlassian.confluence.spaces.SpaceManager;\n')
        other_annotation = java('public class BoardSettings {\n'
                                '    public BoardSettings(@ComponentImport final BandanaManager m) {}\n}\n',
                                imports=BANDANA_IMPORTS + 'import com.example.other.ComponentImport;\n')
        self.assertEqual(of(scan(non_bandana), 'acquire.component-import'), [])
        findings = scan(other_annotation)
        self.assertEqual(of(findings, 'acquire.component-import'), [])
        self.assertEqual(len(of(findings, 'acquire.constructor-param')), 1)

    def test_confluence_import_field(self):
        files = java('public class BoardSettings {\n    @ConfluenceImport private BandanaManager bandanaManager;\n}\n',
                     imports=BANDANA_IMPORTS +
                     'import com.atlassian.plugin.spring.scanner.annotation.imports.ConfluenceImport;\n')
        found = of(scan(files), 'acquire.confluence-import')
        self.assertEqual([f.facts['target'] for f in found], ['field'])

    def test_inject_forms(self):
        files = java('public class BoardSettings {\n'
                     '    @Autowired private BandanaManager a;\n'
                     '    @Inject public BoardSettings(BandanaManager b,'
                     ' @Named("bandanaManager") BandanaManager c) {}\n'
                     '    @Autowired private SpaceManager notBandana;\n}\n',
                     imports=BANDANA_IMPORTS + 'import org.springframework.beans.factory.annotation.Autowired;\n'
                     'import javax.inject.Inject;\nimport javax.inject.Named;\n'
                     'import com.atlassian.confluence.spaces.SpaceManager;\n')
        found = of(scan(files), 'acquire.inject')
        self.assertEqual(sorted((f.facts['annotation'], f.facts['target']) for f in found),
                         [('Autowired', 'field'), ('Inject', 'param'), ('Named', 'param')])

    def test_kotlin_inject_forms(self):
        kt = ('package com.example.teamboard\n'
              'import com.atlassian.bandana.BandanaManager\n'
              'import javax.inject.Inject\n'
              'class Board @Inject constructor(private val bandanaManager: BandanaManager)\n'
              'class Other {\n    @Inject lateinit var manager: BandanaManager\n'
              '    @Inject lateinit var name: String\n}\n')
        found = of(scan({'src/main/kotlin/com/example/teamboard/Board.kt': kt}), 'acquire.inject')
        self.assertEqual(sorted(f.facts['target'] for f in found), ['field', 'param'])

    def test_setters(self):
        files = java('public class BoardSettings {\n'
                     '    public void setBandanaManager(BandanaManager bandanaManager) {}\n'
                     '    public void setStore(BandanaManager store) {}\n'
                     '    public void setTitle(String title) {}\n'
                     '    void wire(Other o, BandanaManager m) { o.setBandanaManager(m); }\n}\n')
        self.assertEqual(sorted(f.facts['setter'] for f in of(scan(files), 'acquire.setter')),
                         ['setBandanaManager', 'setStore'])

    def test_constructor_param(self):
        files = java('public class BoardSettings {\n'
                     '    public BoardSettings(BandanaManager bandanaManager, String name) {}\n}\n')
        found = of(scan(files), 'acquire.constructor-param')
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0].member, '<init>(BandanaManager,String)')

    def test_locator_and_container(self):
        files = java('public class BoardSettings {\n'
                     '    private BandanaManager held;\n'
                     '    Object a() { return ComponentLocator.getComponent(BandanaManager.class); }\n'
                     '    Object b() { return ContainerManager.getComponent("bandanaManager"); }\n'
                     '    Object c(org.springframework.context.ApplicationContext ctx) {'
                     ' return ctx.getBean(BandanaManager.class); }\n'
                     '    void d() { ContainerManager.autowireComponent(this); }\n'
                     '    Object e() { return ComponentLocator.getComponent(SpaceManager.class); }\n'
                     '    Object f() { return ContainerManager.getComponent("spaceManager"); }\n}\n',
                     imports=BANDANA_IMPORTS + 'import com.atlassian.sal.api.component.ComponentLocator;\n'
                     'import com.atlassian.spring.container.ContainerManager;\n'
                     'import com.atlassian.confluence.spaces.SpaceManager;\n')
        findings = scan(files)
        self.assertEqual(len(of(findings, 'acquire.locator')), 1)
        self.assertEqual(sorted(f.facts['form'] for f in of(findings, 'acquire.container')),
                         ['autowire', 'by-class', 'by-name'])
        self.assertEqual(of(findings, 'acquire.reflective'), [], 'the bean name is counted once, as a lookup')

    def test_bean_name_in_a_constant(self):
        files = java('final class HostWriter {\n'
                     '    private static final String BEAN = "bandanaManager";\n'
                     '    private static final String OTHER = "spaceManager";\n'
                     '    Object a() { return ContainerManager.getComponent(BEAN); }\n'
                     '    Object b() { return ContainerManager.getComponent(OTHER); }\n}\n',
                     imports='import com.atlassian.spring.container.ContainerManager;\n')
        findings = scan(files)
        found = of(findings, 'acquire.container')
        self.assertEqual([f.facts['form'] for f in found], ['by-name'])
        self.assertIn('getComponent(BEAN)', found[0].snippet)

    def test_autowire_without_bandana_field_is_not_an_acquisition(self):
        files = java('public class BoardSettings {\n    void d() { ContainerManager.autowireComponent(this); }\n}\n',
                     imports='import com.atlassian.spring.container.ContainerManager;\n')
        self.assertEqual(of(scan(files), 'acquire.container'), [])

    def test_reflective_literals(self):
        files = java('public class BoardSettings {\n'
                     '    static final String TYPE = "com.atlassian.bandana.BandanaManager";\n'
                     '    static final String BEAN = "bandanaManager";\n'
                     '    static final String BAMBOO = "com.atlassian.bamboo.bandana.BambooBandanaContext";\n'
                     '    // "com.atlassian.confluence.setup.bandana.ConfluenceBandanaContext"\n}\n', imports='')
        found = of(scan(files), 'acquire.reflective')
        self.assertEqual(sorted(f.facts['literal'] for f in found),
                         ['bandanaManager', 'com.atlassian.bandana.BandanaManager'])


class DataCallTest(unittest.TestCase):

    def read(self, members: str, extra: Dict[str, str] = None, imports: str = BANDANA_IMPORTS) -> List[model.Finding]:
        files = {SETTINGS: settings_class('    private BandanaManager bandanaManager;\n' + members, imports=imports)}
        files.update(extra or {})
        return scan(files)

    def test_global_context_shapes(self):
        shapes = ['ConfluenceBandanaContext.GLOBAL_CONTEXT', 'new ConfluenceBandanaContext()',
                  'new ConfluenceBandanaContext((String) null)', 'new ConfluenceBandanaContext((Space) null)',
                  'new ConfluenceBandanaContext("_GLOBAL")',
                  'new ConfluenceBandanaContext(ConfluenceBandanaContext.GLOBAL_CONTEXT_KEY)']
        for shape in shapes:
            findings = self.read('    String t() { return (String) bandanaManager.getValue(SHAPE, "k.t"); }'
                                 .replace('SHAPE', shape),
                                 imports=BANDANA_IMPORTS + 'import com.atlassian.confluence.spaces.Space;\n')
            reads = of(findings, 'read.value')
            self.assertEqual(len(reads), 1, shape)
            self.assertEqual((reads[0].context.kind, reads[0].context.value), ('global', '_GLOBAL'), shape)

    def test_space_named_supplied_and_no_parent_contexts(self):
        imports = BANDANA_IMPORTS + ('import com.atlassian.confluence.spaces.Space;\n'
                                     'import com.atlassian.confluence.setup.bandana.NoParentBandanaContext;\n')
        cases = {
            'new ConfluenceBandanaContext(space)': ('space', None),
            'new ConfluenceBandanaContext(space.getKey())': ('space', None),
            'new ConfluenceBandanaContext(BOARDS)': ('named', 'com.example.teamboard.boards'),
            'new ConfluenceBandanaContext(spaceKey)': ('supplied-string', None),
            'new NoParentBandanaContext(BOARDS)': ('no-parent', 'com.example.teamboard.boards'),
        }
        for expr, expected in cases.items():
            findings = self.read('    static final String BOARDS = "com.example.teamboard.boards";\n'
                                 '    Object v(Space space, String spaceKey) {{'
                                 ' return bandanaManager.getValue({}, "k"); }}'
                                 .format(expr), imports=imports)
            ctx = of(findings, 'read.value')[0].context
            self.assertEqual((ctx.kind, ctx.value), expected, expr)

    def test_conditional_context_gives_one_read_per_branch(self):
        members = ('    String label(String spaceKey) {\n'
                   '        return (String) bandanaManager.getValue(context(spaceKey),\n'
                   '                "com.example.teamboard.label");\n'
                   '    }\n'
                   '    private static ConfluenceBandanaContext context(String spaceKey) {\n'
                   '        return spaceKey == null || spaceKey.isBlank()\n'
                   '                ? ConfluenceBandanaContext.GLOBAL_CONTEXT\n'
                   '                : new ConfluenceBandanaContext(spaceKey);\n'
                   '    }\n')
        reads = of(self.read(members), 'read.value')
        self.assertEqual(sorted((r.context.kind, r.context.value) for r in reads),
                         [('global', '_GLOBAL'), ('supplied-string', None)])
        self.assertEqual({r.key.value for r in reads}, {'com.example.teamboard.label'})
        unresolved = members.replace('ConfluenceBandanaContext.GLOBAL_CONTEXT\n', 'pick(spaceKey)\n')
        reads = of(self.read(unresolved), 'read.value')
        self.assertEqual([r.context.kind for r in reads], ['unknown'])

    def test_app_context_class(self):
        context = (PKG + 'import com.atlassian.bandana.BandanaContext;\n'
                   'import com.atlassian.confluence.setup.bandana.KeyedBandanaContext;\n'
                   'final class BoardContext implements KeyedBandanaContext {\n'
                   '    public String getContextKey() { return "com.example.teamboard.ctx"; }\n'
                   '    public BandanaContext getParentContext() { return null; }\n}\n')
        findings = self.read('    String v() { return (String) bandanaManager.getValue(new BoardContext(), "k"); }',
                             {'src/main/java/com/example/teamboard/BoardContext.java': context})
        ctx = of(findings, 'read.value')[0].context
        self.assertEqual((ctx.kind, ctx.value, ctx.app_class, ctx.parent_null),
                         ('app-class', 'com.example.teamboard.ctx', 'com.example.teamboard.BoardContext', True))

    def test_key_shapes(self):
        cases = {
            '"com.example.teamboard.title"': ('literal', 'com.example.teamboard.title', None),
            'BoardKeys.TITLE': ('constant', 'com.example.teamboard.title', None),
            'BoardKeys.PREFIX + "title"': ('constant', 'com.example.teamboard.title', None),
            'BoardKeys.PREFIX + userKey': ('runtime', None, 'com.example.teamboard.'),
            'String.format("board.%s", userKey)': ('runtime', None, 'board.'),
            'keyFor(userKey)': ('runtime', None, None),
        }
        for expr, expected in cases.items():
            findings = self.read('    String keyFor(String k) { return k; }\n'
                                 '    Object v(String userKey) { return bandanaManager.getValue('
                                 'ConfluenceBandanaContext.GLOBAL_CONTEXT, EXPR); }'.replace('EXPR', expr),
                                 {KEYS: KEYS_TEXT})
            key = of(findings, 'read.value')[0].key
            self.assertEqual((key.kind, key.value, key.prefix), expected, expr)
        findings = self.read('    Object v(String userKey) { return bandanaManager.getValue('
                             'ConfluenceBandanaContext.GLOBAL_CONTEXT, BoardKeys.PREFIX + userKey); }',
                             {KEYS: KEYS_TEXT})
        key = of(findings, 'read.value')[0].key
        self.assertTrue(key.user_derived)
        self.assertEqual(len(of(findings, 'hint.long-key')), 1)

    def test_value_types(self):
        imports = BANDANA_IMPORTS + 'import java.util.*;\n'
        cases = {
            'String v() { return (String) bandanaManager.getValue(G, K); }': 'java.lang.String',
            'Boolean v() { return (Boolean) bandanaManager.getValue(G, K); }': 'java.lang.Boolean',
            'List<String> v() { return (List<String>) bandanaManager.getValue(G, K); }':
                'java.util.List<java.lang.String>',
            'Map<String, String> v() { return (Map<String, String>) bandanaManager.getValue(G, K); }':
                'java.util.Map<java.lang.String,java.lang.String>',
            'List v() { return (List) bandanaManager.getValue(G, K); }': 'java.util.List',
            'List<?> v() { return (List<?>) bandanaManager.getValue(G, K); }': 'java.util.List<?>',
            'void v() { Long n = (Long) bandanaManager.getValue(G, K); }': 'java.lang.Long',
            'Integer v() { return (Integer) Objects.requireNonNull(bandanaManager.getValue(G, K), "x"); }':
                'java.lang.Integer',
            'void v() { Object o = bandanaManager.getValue(G, K); if (o instanceof String) {} }': 'java.lang.String',
            'String v() { String s = (String) bandanaManager.getValue(G, K); return s; }': 'java.lang.String',
            'Object v() { return bandanaManager.getValue(G, K); }': 'unknown',
            'LinkedHashMap<String, String> v() {'
            ' return (LinkedHashMap<String, String>) bandanaManager.getValue(G, K); }':
                'java.util.LinkedHashMap<java.lang.String,java.lang.String>',
        }
        prefix = ('    static final ConfluenceBandanaContext G = ConfluenceBandanaContext.GLOBAL_CONTEXT;\n'
                  '    static final String K = "com.example.teamboard.k";\n    ')
        for member, expected in cases.items():
            findings = self.read(prefix + member, imports=imports)
            reads = of(findings, 'read.value')
            self.assertEqual(len(reads), 1, member)
            self.assertEqual(reads[0].value_type, expected, member)
            self.assertEqual((reads[0].context.kind, reads[0].key.value), ('global', 'com.example.teamboard.k'))
        ordered = self.read(prefix + 'Object v() { return (TreeMap<String, String>) bandanaManager.getValue(G, K); }',
                            imports=imports)
        self.assertEqual(of(ordered, 'hint.ordered-collection')[0].facts['type'],
                         'java.util.TreeMap<java.lang.String,java.lang.String>')
        plain = self.read(prefix + 'Object v() { return (HashMap<String, String>) bandanaManager.getValue(G, K); }',
                          imports=imports)
        self.assertEqual(of(plain, 'hint.ordered-collection'), [])

    def test_helper_methods_are_followed_to_their_callers(self):
        members = ('    static final String TITLE = "com.example.teamboard.title";\n'
                   '    static final String SIZE = "com.example.teamboard.size";\n'
                   '    public String title() { return (String) site(TITLE); }\n'
                   '    public Integer size() { return (Integer) site(SIZE); }\n'
                   '    private Object site(String key) {\n'
                   '        return bandanaManager.getValue(ConfluenceBandanaContext.GLOBAL_CONTEXT, key);\n'
                   '    }')
        reads = of(self.read(members), 'read.value')
        self.assertEqual(sorted((r.key.value, r.value_type) for r in reads),
                         [('com.example.teamboard.size', 'java.lang.Integer'),
                          ('com.example.teamboard.title', 'java.lang.String')])
        self.assertTrue(all(r.member == 'site(String)' for r in reads))
        self.assertEqual({r.facts['callers'][0]['member'] for r in reads}, {'title()', 'size()'})

    def test_helper_in_another_class_and_context_helper(self):
        usage = (PKG + BANDANA_IMPORTS + 'import com.atlassian.bandana.BandanaContext;\n'
                 'import com.atlassian.confluence.spaces.Space;\n'
                 'import com.atlassian.sal.api.component.ComponentLocator;\n'
                 'import java.util.Objects;\n'
                 'public final class SpaceBoards {\n'
                 '    public static String value(Space space, String key) {\n'
                 '        return (String) read(manager(), context(space), key);\n'
                 '    }\n'
                 '    private static BandanaContext context(Space space) {'
                 ' return new ConfluenceBandanaContext(space); }\n'
                 '    private static Object read(BandanaManager m, BandanaContext c, String key) {\n'
                 '        return Objects.requireNonNull(m.getValue(c, key), "missing");\n'
                 '    }\n'
                 '    private static BandanaManager manager() {\n'
                 '        return ComponentLocator.getComponent(BandanaManager.class);\n'
                 '    }\n'
                 '}\n')
        caller = (PKG + 'import com.atlassian.confluence.spaces.Space;\n'
                  'public class BoardResource {\n'
                  '    static final String COLUMNS = "com.example.teamboard.columns";\n'
                  '    String columns(Space space) { return SpaceBoards.value(space, COLUMNS); }\n'
                  '}\n')
        base = 'src/main/java/com/example/teamboard/'
        findings = scan({base + 'SpaceBoards.java': usage, base + 'BoardResource.java': caller})
        reads = of(findings, 'read.value')
        self.assertEqual(len(reads), 1)
        read = reads[0]
        self.assertEqual((read.context.kind, read.key.value, read.value_type),
                         ('space', 'com.example.teamboard.columns', 'java.lang.String'))
        self.assertEqual(read.enclosing_class.name, 'com.example.teamboard.SpaceBoards')
        self.assertEqual([c['class'] for c in read.facts['callers']],
                         ['com.example.teamboard.SpaceBoards', 'com.example.teamboard.BoardResource'])

    def test_context_and_key_assigned_in_the_constructor(self):
        members = ('    private final ConfluenceBandanaContext context;\n'
                   '    private final String key;\n'
                   '    public BoardSettings(BandanaManager m) {\n'
                   '        this.bandanaManager = m;\n'
                   '        this.context = new ConfluenceBandanaContext("com.example.teamboard.boards");\n'
                   '        key = "com.example.teamboard.title";\n'
                   '    }\n'
                   '    String v() { return (String) bandanaManager.getValue(context, key); }')
        read = of(self.read(members), 'read.value')[0]
        self.assertEqual((read.context.kind, read.context.value, read.key.value),
                         ('named', 'com.example.teamboard.boards', 'com.example.teamboard.title'))

    def test_test_callers_do_not_supply_main_scope_keys(self):
        test_caller = {'src/test/java/com/example/teamboard/BoardSettingsTest.java':
                       PKG + 'class BoardSettingsTest { void t(BoardSettings s) { s.get("from.a.test"); } }\n'}
        reads = of(self.read('    public Object get(String key) {\n'
                             '        return bandanaManager.getValue(ConfluenceBandanaContext.GLOBAL_CONTEXT, key);\n'
                             '    }', test_caller), 'read.value')
        self.assertEqual([(r.key.kind, r.key.value) for r in reads], [('runtime', None)])

    def test_helper_without_callers_keeps_a_runtime_key(self):
        reads = of(self.read('    public Object get(String key) {\n'
                             '        return bandanaManager.getValue(ConfluenceBandanaContext.GLOBAL_CONTEXT, key);\n'
                             '    }'), 'read.value')
        self.assertEqual(len(reads), 1)
        self.assertEqual((reads[0].key.kind, reads[0].key.expression), ('runtime', 'key'))

    def test_inline_receivers(self):
        imports = BANDANA_IMPORTS + ('import com.atlassian.sal.api.component.ComponentLocator;\n'
                                     'import com.atlassian.spring.container.ContainerManager;\n')
        members = ('    Object a() { return ComponentLocator.getComponent(BandanaManager.class)'
                   '.getValue(ConfluenceBandanaContext.GLOBAL_CONTEXT, "a"); }\n'
                   '    void b() { ((BandanaManager) ContainerManager.getComponent("bandanaManager"))'
                   '.setValue(ConfluenceBandanaContext.GLOBAL_CONTEXT, "b", "v"); }\n'
                   '    BandanaManager mgr() { return null; }\n'
                   '    Object c() { return mgr().getValue(ConfluenceBandanaContext.GLOBAL_CONTEXT, "c"); }')
        findings = self.read(members, imports=imports)
        self.assertEqual(sorted(f.key.value for f in of(findings, 'read.value')), ['a', 'c'])
        write = of(findings, 'write.set')[0]
        self.assertTrue(write.facts['lookup'])
        self.assertEqual(write.value_type, 'java.lang.String')
        self.assertNotIn('"v"', write.snippet)

    def test_read_negatives(self):
        other = {SETTINGS: settings_class('    private BandanaManager bandanaManager;\n'
                                          '    Object v() { return bandanaManager.getValue(null, "k"); }',
                                          imports='import com.example.other.BandanaManager;\n')}
        comment = {SETTINGS: settings_class('    private BandanaManager bandanaManager;\n'
                                            '    // Object v() { return bandanaManager.getValue(null, "k"); }')}
        map_receiver = {SETTINGS: settings_class('    private java.util.Map<String, String> bandanaManager;\n'
                                                 '    Object v() { return bandanaManager.getValue(null, "k"); }')}
        for files in (other, comment, map_receiver):
            self.assertEqual(of(scan(files), 'read.value'), [])

    def test_untyped_receivers_are_kept_as_unresolved(self):
        # a Bandana call whose receiver the scanner cannot type is never dropped: it is recorded with an unknown
        # context, which the plan turns into a report item of its class
        imports = BANDANA_IMPORTS + ('import java.util.Optional;\nimport java.util.function.Supplier;\n'
                                     'import java.util.function.BiFunction;\n')
        g = 'ConfluenceBandanaContext.GLOBAL_CONTEXT'
        shapes = {
            'array': '    BandanaManager[] ms;\n    Object v() { return ms[0].getValue(%s, "k.array"); }' % g,
            'ternary': '    BandanaManager other; boolean c;\n'
                       '    Object v() { return (c ? other : bandanaManager).getValue(%s, "k.ternary"); }' % g,
            'optional': '    Optional<BandanaManager> om;\n'
                        '    Object v() { return om.get().getValue(%s, "k.opt"); }' % g,
            'supplier': '    Supplier<BandanaManager> sm;\n'
                        '    void v(String x) { sm.get().setValue(%s, "k.sup", x); }' % g,
            'pattern': '    Object o;\n    Object v() { if (o instanceof BandanaManager bm) {'
                       ' return bm.getValue(%s, "k.pat"); } return null; }' % g,
        }
        for name, members in shapes.items():
            findings = [f for f in self.read(members, imports=imports) if f.code in ('read.value', 'write.set')]
            self.assertEqual(len(findings), 1, name)
            self.assertEqual((findings[0].context.kind, findings[0].facts.get('unresolved')),
                             ('unknown', 'receiver-unresolved'), name)
            self.assertTrue(findings[0].key.value.startswith('k.'), name)
        ref = self.read('    BiFunction<Object, String, Object> reader() { return bandanaManager::getValue; }\n'
                        '    Object w() { return BandanaManager::removeValue; }', imports=imports)
        refs = [f for f in ref if f.facts.get('unresolved') == 'method-reference']
        self.assertEqual(sorted(f.code for f in refs), ['read.value', 'write.remove'])
        self.assertTrue(all(f.context.kind == 'unknown' and f.key is None for f in refs))

    def test_untyped_receiver_negatives(self):
        # no Bandana type in the file, or a first argument that is not a Bandana context: not a Bandana call
        plain = {SETTINGS: settings_class('    Object[] ms;\n'
                                          '    Object v() { return ((Store) ms[0]).getValue("a", "k"); }',
                                          imports='')}
        other_arg = {SETTINGS: settings_class('    private BandanaManager bandanaManager; Object[] ms;\n'
                                              '    Object v(String a) { return ms[0].getValue(a, "k"); }')}
        for files in (plain, other_arg):
            self.assertEqual([f for f in scan(files) if f.code.startswith(('read.', 'write.'))], [])

    def test_enum_constant_bodies_are_scanned(self):
        text = (PKG + BANDANA_IMPORTS + 'public enum BoardSettings {\n'
                '    TITLE("t") {\n'
                '        Object read(BandanaManager m) {\n'
                '            return m.getValue(ConfluenceBandanaContext.GLOBAL_CONTEXT,\n'
                '                              "com.example.teamboard.title");\n'
                '        }\n'
                '    },\n'
                '    LAYOUT("l");\n'
                '    BoardSettings(String s) {}\n'
                '    Object read(BandanaManager m) { return null; }\n'
                '}\n')
        reads = of(scan({SETTINGS: text}), 'read.value')
        self.assertEqual([(r.key.value, r.context.kind) for r in reads], [('com.example.teamboard.title', 'global')])
        self.assertEqual(reads[0].enclosing_class.name, 'com.example.teamboard.BoardSettings')

    def test_keys_writes_and_removes(self):
        members = ('    static final String PREFIX = "com.example.teamboard.board.";\n'
                   '    static final ConfluenceBandanaContext BOARDS =\n'
                   '        new ConfluenceBandanaContext("com.example.teamboard.boards");\n'
                   '    void list() {\n'
                   '        for (String k : bandanaManager.getKeys(BOARDS)) { if (k.startsWith(PREFIX)) {} }\n'
                   '    }\n'
                   '    void put(java.util.List<String> labels) {\n'
                   '        bandanaManager.setValue(BOARDS, "labels", labels);\n'
                   '    }\n'
                   '    void clear() {\n'
                   '        bandanaManager.setValue(BOARDS, "a", null); bandanaManager.setValue(BOARDS, "b", "");\n'
                   '    }\n'
                   '    void drop() { bandanaManager.removeValue(BOARDS, "labels"); }')
        findings = self.read(members)
        keys = of(findings, 'read.keys')
        self.assertEqual(len(keys), 1)
        self.assertEqual((keys[0].context.kind, keys[0].facts['prefixFiltered'], keys[0].facts['prefix']),
                         ('named', True, 'com.example.teamboard.board.'))
        writes = of(findings, 'write.set')
        self.assertEqual(sorted((w.key.value, w.value_type, w.literal_write) for w in writes),
                         [('a', 'unknown', 'null'), ('b', 'java.lang.String', 'empty'),
                          ('labels', 'java.util.List<java.lang.String>', None)])
        self.assertEqual(sorted(f.facts['literal'] for f in of(findings, 'hint.null-empty-write')), ['empty', 'null'])
        self.assertEqual(len(of(findings, 'write.remove')), 1)

    def test_settings_manager(self):
        files = {SETTINGS: settings_class(
            '    private SettingsManager settingsManager;\n'
            '    Object a() { return settingsManager.getPluginSettings("com.example.teamboard"); }\n'
            '    void b(Object o) { settingsManager.updatePluginSettings("com.example.teamboard", o); }\n'
            '    Object c(Other other) { return other.getPluginSettings("x"); }',
            imports='import com.atlassian.confluence.setup.settings.SettingsManager;\n')}
        found = of(scan(files), 'legacy.settings-manager')
        self.assertEqual(sorted(f.facts['method'] for f in found), ['getPluginSettings', 'updatePluginSettings'])
        self.assertEqual(found[0].key.value, 'com.example.teamboard')


class SnippetMaskTest(unittest.TestCase):
    """No literal value reaches a snippet, whatever the finding and however long the line."""

    def findings(self, members: str) -> List[model.Finding]:
        return scan({SETTINGS: settings_class('    private BandanaManager m;\n' + members)})

    def assert_masked(self, findings: List[model.Finding], secret: str) -> None:
        self.assertTrue(findings)
        for finding in findings:
            self.assertNotIn(secret, finding.snippet, finding.code)
            self.assertNotIn(secret[:6], finding.snippet, finding.code)

    def test_value_that_straddles_the_snippet_limit(self):
        key = 'com.example.teamboard.apitoken.' + 'k' * 40
        line = ('    void w() { m.setValue(ConfluenceBandanaContext.GLOBAL_CONTEXT, "%s", "SECRETVALUE-abcdefghijk"); }'
                % key)
        self.assertGreater(line.index('SECRETVALUE'), sources.SNIPPET_LIMIT - 20)
        found = self.findings(line)
        self.assertIn('write.set', [f.code for f in found])
        self.assert_masked(found, 'SECRETVALUE-abcdefghijk')

    def test_other_findings_on_a_write_line(self):
        owned = self.findings('    void w() { m.setValue(ConfluenceBandanaContext.GLOBAL_CONTEXT, "plugin.settings.x", '
                              '"hunter2"); }')
        self.assertIn('key.confluence-owned', [f.code for f in owned])
        self.assert_masked(owned, 'hunter2')
        reflective = self.findings('    Object w() throws Exception { String p = "hunter2"; '
                                   'return Class.forName("com.atlassian.bandana.BandanaManager"); }')
        self.assertIn('acquire.reflective', [f.code for f in reflective])
        self.assert_masked(reflective, 'hunter2')

    def test_char_literal_and_text_block(self):
        char = self.findings("    void w() { m.setValue(ConfluenceBandanaContext.GLOBAL_CONTEXT, '\"' + \"k\", "
                             "\"hunter2\"); }")
        self.assert_masked(char, 'hunter2')
        block = self.findings('    void w() { m.setValue(ConfluenceBandanaContext.GLOBAL_CONTEXT, "k", """\n'
                              '        hunter2\n        """); }')
        self.assert_masked(block, 'hunter2')

    def test_masked_lines_keep_line_numbers(self):
        text = 'a = """\n  x\n  """;\nb = "y";\n'
        lines = sources.masked_lines(text, sources.lex(text, 'java'))
        self.assertEqual(lines, ['a = "..."', '', ';', 'b = "...";'])
        self.assertEqual(len(lines), len(text.splitlines()))


class OtherUsageTest(unittest.TestCase):

    def test_owned_key_literals(self):
        files = java('public class BoardSettings {\n'
                     '    String a = "atlassian.confluence.settings";\n'
                     '    String b = "plugin.settings.com.example.teamboard";\n'
                     '    String c = "atlassian.confluence.settings.extra";\n'
                     '    // "atlassian.confluence.colour.scheme"\n}\n', imports='')
        found = of(scan(files), 'key.confluence-owned')
        self.assertEqual(sorted((f.facts['ownedKey'], f.facts['prefix']) for f in found),
                         [('atlassian.confluence.settings', False), ('plugin.settings.', True)])

    def test_xstream_direct(self):
        files = java('public class BoardSettings { ConfluenceXStreamManager x; }\n',
                     imports='import com.thoughtworks.xstream.XStream;\n'
                             'import com.atlassian.confluence.setup.xstream.ConfluenceXStreamManager;\n'
                             '// import com.thoughtworks.xstream.io.Other;\n')
        self.assertEqual(len(of(scan(files), 'xstream.direct')), 2)

    def test_sql(self):
        files = java('public class BoardSettings {\n'
                     '    String q = "SELECT BANDANAVALUE FROM BANDANA WHERE BANDANAKEY = ?";\n'
                     '    String p = "delete from bandana where bandanakey = ?";\n'
                     '    String prose = "copied from Bandana";\n'
                     '    String ui = "Import from bandana and update the list";\n'
                     '    String help = "Values in the BANDANA table are read once";\n'
                     '    String where = " WHERE BANDANACONTEXT = ? AND BANDANAKEY = ?";\n'
                     '    String type = "com.atlassian.confluence.setup.bandana.BandanaContext";\n}\n', imports='')
        # two statements and one fragment that names BANDANA columns; the sentences are not SQL
        self.assertEqual(len(of(scan(files), 'sql.bandana')), 3)
        self.assertFalse(sources.is_bandana_sql('Import from bandana and update the list'))
        self.assertTrue(sources.is_bandana_sql('  (select count(*) from BANDANA)'))
        self.assertTrue(sources.is_bandana_sql('update bandana set bandanavalue = ?'))

    def test_signals_only_in_files_that_use_bandana(self):
        imports = ('import com.atlassian.confluence.api.service.content.ContentPropertyService;\n'
                   'import com.fasterxml.jackson.databind.ObjectMapper;\n')
        with_bandana = java('public class BoardSettings { BandanaManager m; }\n', imports=imports + BANDANA_IMPORTS)
        without = java('public class BoardSettings {}\n', imports=imports)
        findings = scan(with_bandana)
        self.assertEqual(len(of(findings, 'store.content-property')), 1)
        self.assertEqual(of(findings, 'json.library')[0].facts['library'], 'com.fasterxml.jackson')
        self.assertEqual(of(scan(without), 'store.content-property') + of(scan(without), 'json.library'), [])
        # ContentPropertyManager is in com.atlassian.confluence.core at both pins
        manager = java('public class BoardSettings { BandanaManager m; ContentPropertyManager c; }\n',
                       imports='import com.atlassian.confluence.core.ContentPropertyManager;\n' + BANDANA_IMPORTS)
        self.assertEqual([f.symbol for f in of(scan(manager), 'store.content-property')],
                         ['com.atlassian.confluence.core.ContentPropertyManager'])
        wrong = java('public class BoardSettings { BandanaManager m; }\n',
                     imports='import com.atlassian.confluence.content.ContentPropertyManager;\n' + BANDANA_IMPORTS)
        self.assertEqual(of(scan(wrong), 'store.content-property'), [])

    def test_super_and_qualified_this_receivers(self):
        # 'super.field' and 'Outer.this.field' are typed through the field, also with a context built by a helper
        files = {
            'src/main/java/com/example/teamboard/Base.java':
                'package com.example.teamboard;\nimport com.atlassian.bandana.BandanaManager;\n'
                'public abstract class Base { protected BandanaManager bandanaManager; }\n',
            'src/main/java/com/example/teamboard/Ctx.java':
                'package com.example.teamboard;\nimport com.atlassian.bandana.BandanaContext;\n'
                'import com.atlassian.confluence.setup.bandana.ConfluenceBandanaContext;\n'
                'public final class Ctx {\n'
                '    static BandanaContext g() { return ConfluenceBandanaContext.GLOBAL_CONTEXT; }\n}\n',
            'src/main/java/com/example/teamboard/Sub.java':
                'package com.example.teamboard;\npublic class Sub extends Base {\n'
                '    void del() { super.bandanaManager.removeValue(Ctx.g(), "k1"); }\n'
                '    Object get() { return this.bandanaManager.getValue(Ctx.g(), "k2"); }\n'
                '    class Inner { Object x() { return Sub.this.bandanaManager.getValue(Ctx.g(), "k3"); } }\n}\n',
        }
        found = scan(files)
        self.assertEqual(sorted((f.code, f.key.value) for f in found
                                if f.code in ('read.value', 'write.remove') and f.key),
                         [('read.value', 'k2'), ('read.value', 'k3'), ('write.remove', 'k1')])

    def test_secret_hints(self):
        findings = scan({SETTINGS: settings_class(
            '    private BandanaManager bandanaManager;\n'
            '    private String apiToken;\n'
            '    static final String TOKEN_KEY = "com.example.teamboard.api-token";\n'
            '    Object t() { return bandanaManager.getValue(ConfluenceBandanaContext.GLOBAL_CONTEXT, TOKEN_KEY); }\n'
            '    Object u() { return bandanaManager.getValue(ConfluenceBandanaContext.GLOBAL_CONTEXT, "title"); }')})
        hints = of(findings, 'secret.hint')
        self.assertEqual([f.facts['word'] for f in hints], ['token'] * 3)
        self.assertEqual(len([f for f in hints if f.member == 't()']), 1)
        self.assertEqual([f for f in hints if f.member == 'u()'], [])
        self.assertTrue(all('api-token' not in f.snippet for f in hints))

    def test_namespace_method(self):
        files = java('public class BoardSettings {\n'
                     '    Object s(ExtendedPluginSettingsFactory f) { return f.createSettingsForNamespace("x"); }\n'
                     '    // f.createSettingsForNamespace("y")\n}\n', imports='')
        self.assertEqual(len(of(scan(files), 'namespace-method')), 1)

    def test_store_same_site(self):
        members = ('    private PluginSettingsFactory factory;\n'
                   '    static final String TITLE = "com.example.teamboard.title";\n'
                   '    Object old() {\n'
                   '        return bandanaManager.getValue(ConfluenceBandanaContext.GLOBAL_CONTEXT, TITLE);\n'
                   '    }\n'
                   '    Object now() { PluginSettings s = factory.createGlobalSettings(); return s.get(TITLE); }\n'
                   '    void put() { factory.createGlobalSettings().put(TITLE, "x"); }\n'
                   '    Object other() { return factory.createGlobalSettings().get("unrelated"); }')
        files = {SETTINGS: settings_class('    private BandanaManager bandanaManager;\n' + members,
                                          imports=BANDANA_IMPORTS +
                                          'import com.atlassian.sal.api.pluginsettings.PluginSettings;\n'
                                          'import com.atlassian.sal.api.pluginsettings.PluginSettingsFactory;\n')}
        found = of(scan(files), 'store.same-site')
        self.assertEqual(sorted(f.facts['operation'] for f in found), ['get', 'put'])
        self.assertEqual({(f.context.kind, f.key.value) for f in found}, {('global', 'com.example.teamboard.title')})

    def test_test_scope(self):
        files = {'src/test/java/com/example/teamboard/BoardSettingsTest.java':
                 settings_class('    BandanaManager m;', header='public class BoardSettingsTest')}
        found = of(scan(files), 'type.public')
        self.assertEqual({f.scope for f in found}, {'test'})


class HintTest(unittest.TestCase):

    def test_early_reads(self):
        imports = BANDANA_IMPORTS + ('import javax.annotation.PostConstruct;\n'
                                     'import com.atlassian.event.api.EventListener;\n')
        read = 'bandanaManager.getValue(ConfluenceBandanaContext.GLOBAL_CONTEXT, "k")'
        members = ('    private BandanaManager bandanaManager;\n'
                   '    public BoardSettings(BandanaManager m) {{ this.bandanaManager = m; {r}; }}\n'
                   '    public void onStart() {{ {r}; }}\n'
                   '    public void afterPropertiesSet() {{ {r}; }}\n'
                   '    @PostConstruct void init() {{ {r}; }}\n'
                   '    @EventListener public void on(Object e) {{ {r}; }}\n'
                   '    public Object plain() {{ return {r}; }}').format(r=read)
        found = of(scan({SETTINGS: settings_class(members, imports=imports)}), 'hint.early-read')
        self.assertEqual(sorted(f.facts['where'] for f in found),
                         ['PostConstruct', 'afterPropertiesSet', 'constructor', 'listener', 'onStart'])

    def test_early_read_through_helpers(self):
        # afterPropertiesSet -> reload -> load -> a helper that holds the Bandana call
        members = ('    private BandanaManager bandanaManager;\n'
                   '    private Object flags;\n'
                   '    public void afterPropertiesSet() { reload(); }\n'
                   '    public void reload() { flags = load(); }\n'
                   '    private Object load() { return site("com.example.teamboard.flag"); }\n'
                   '    private Object site(String key) {\n'
                   '        return bandanaManager.getValue(ConfluenceBandanaContext.GLOBAL_CONTEXT, key);\n'
                   '    }\n')
        found = of(scan({SETTINGS: settings_class(members)}), 'hint.early-read')
        self.assertEqual([f.facts['where'] for f in found], ['afterPropertiesSet'])
        late = members.replace('public void afterPropertiesSet() { reload(); }', 'public void refresh() { reload(); }')
        self.assertEqual(of(scan({SETTINGS: settings_class(late)}), 'hint.early-read'), [])

    def test_existing_upgrade_tasks(self):
        def task(name, number, key='"com.example.teamboard"'):
            return (PKG + 'import com.atlassian.sal.api.upgrade.PluginUpgradeTask;\n'
                    'import com.atlassian.confluence.spaces.SpaceManager;\n'
                    'public class {n} implements PluginUpgradeTask {{\n'
                    '    private SpaceManager spaceManager;\n'
                    '    public int getBuildNumber() {{ return {b}; }}\n'
                    '    public String getShortDescription() {{ return "d"; }}\n'
                    '    public java.util.Collection doUpgrade() {{\n'
                    '        spaceManager.getAllSpaceKeys(null); return null;\n'
                    '    }}\n'
                    '    public String getPluginKey() {{ return {k}; }}\n'
                    '}}\n').format(n=name, b=number, k=key)
        base = 'src/main/java/com/example/teamboard/'
        found = of(scan({base + 'TaskA.java': task('TaskA', '20240101'), base + 'TaskB.java': task('TaskB', '0'),
                         base + 'TaskC.java': task('TaskC', '0')}), 'hint.existing-task')
        by_class = {f.enclosing_class.name.rsplit('.', 1)[-1]: f.facts for f in found}
        self.assertEqual(by_class['TaskA']['issues'], ['date-style'])
        self.assertEqual(by_class['TaskB']['issues'], ['non-positive', 'duplicate'])
        self.assertEqual(by_class['TaskA']['pluginKey'], 'com.example.teamboard')
        self.assertTrue(by_class['TaskA']['spaceLoop'])
        self.assertFalse(by_class['TaskA']['finalization'])
        self.assertTrue(found[0].enclosing_class.upgrade_task)
        facts = sources.upgrade_task_facts([sources.parse_text(task('TaskA', '3'), base + 'TaskA.java', 'main',
                                                               'java')])
        self.assertEqual((facts[0].build_number, facts[0].plugin_key), (3, 'com.example.teamboard'))

    def test_dash_and_long_keys(self):
        long_key = 'com.example.teamboard.' + 'x' * 90
        members = ('    private BandanaManager bandanaManager;\n'
                   '    static final ConfluenceBandanaContext G = ConfluenceBandanaContext.GLOBAL_CONTEXT;\n'
                   '    Object a() {{ return bandanaManager.getValue(G, "board-title"); }}\n'
                   '    Object b() {{ return bandanaManager.getValue(G, "{}"); }}\n'
                   '    Object c() {{ return bandanaManager.getValue(G, "title"); }}'
                   ).format(long_key)
        findings = scan({SETTINGS: settings_class(members)})
        self.assertEqual([f.facts['literal'] for f in of(findings, 'hint.dash')], ['board-title'])
        self.assertEqual([f.facts['length'] for f in of(findings, 'hint.long-key')], [len(long_key)])


if __name__ == '__main__':
    unittest.main()
