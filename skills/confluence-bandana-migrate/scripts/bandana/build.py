"""Build files: Maven POMs (with in-repo parents), the plugin descriptor, Spring XML, Velocity templates, the bnd
Import-Package instruction and its first-match evaluation, and compiler errors from a build log.

XML is read with the standard expat parser so that every element keeps its line and the character offsets of its
content; that lets ``fix-imports`` edit an ``<Import-Package>`` instruction while leaving every other byte unchanged.
"""

from __future__ import annotations

import fnmatch
import os
import re
import xml.parsers.expat
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

from bandana import catalog, model, sources

_sources = sources   # build_facts takes a parameter named 'sources'

POM_LANGUAGE = 'pom'
XML_LANGUAGE = 'xml'
VELOCITY_LANGUAGE = 'velocity'
SNIPPET_LIMIT = 120

AMPS_PLUGINS = ('confluence-maven-plugin', 'amps-maven-plugin', 'maven-amps-plugin', 'maven-confluence-plugin',
                'maven-bundle-plugin', 'confluence-plugin')
SPRING_SCANNER_PLUGIN = 'atlassian-spring-scanner-maven-plugin'
TEST_FRAMEWORK_GROUPS = ('junit', 'org.junit', 'org.junit.jupiter', 'org.junit.vintage', 'org.testng',
                         'org.spockframework')
HOST_COMPONENTS_FILE = 'atlassian-plugins-host-components.xml'
# AMPS adds this Import-Package when <instructions> is not empty and has no Import-Package key (read from the AMPS
# source; the resulting manifest is not checked by the scanner). Observed in a build with AMPS 9.12.6: an
# <instructions> block with no Import-Package entry wrote every computed import with resolution:=optional.
AMPS_DEFAULT_IMPORT = '*;resolution:=optional'
MODULE_COUNT_ELEMENTS = ('component', 'component-import', 'module-type', 'xstream-security')
TRANSFORMER_ELEMENTS = ('component', 'component-import', 'module-type')


# =====================================================================================================================
# XML with positions
# =====================================================================================================================

@dataclass
class XmlNode:
    tag: str                       # as written, prefix included ('osgi:reference')
    attrs: Dict[str, str]
    line: int
    column: int
    start: int                     # character offset of '<'
    content_start: int             # character offset after the start tag's '>'
    content_end: int               # character offset of '</' (equal to content_start for an empty element)
    end: int                       # character offset after the element
    children: List['XmlNode'] = field(default_factory=list)
    text: str = ''

    @property
    def local(self) -> str:
        return self.tag.rsplit(':', 1)[-1]

    def child(self, name: str) -> Optional['XmlNode']:
        for c in self.children:
            if c.local == name:
                return c
        return None

    def kids(self, name: str) -> List['XmlNode']:
        return [c for c in self.children if c.local == name]

    def path(self, *names: str) -> Optional['XmlNode']:
        node: Optional[XmlNode] = self
        for name in names:
            if node is None:
                return None
            node = node.child(name)
        return node

    def value(self, *names: str) -> Optional[str]:
        node = self.path(*names)
        if node is None:
            return None
        return node.text.strip()

    def walk(self) -> Iterable['XmlNode']:
        yield self
        for c in self.children:
            yield from c.walk()


def _tag_end(data: bytes, start: int) -> int:
    """Byte index of the '>' that closes the tag starting at start."""
    quote = 0
    k = start + 1
    n = len(data)
    while k < n:
        ch = data[k]
        if quote:
            if ch == quote:
                quote = 0
        elif ch in (0x22, 0x27):
            quote = ch
        elif ch == 0x3e:
            return k
        k += 1
    return n - 1


def parse_xml(text: str) -> XmlNode:
    """Parse XML text into nodes with line numbers and character offsets. Raises ValueError on malformed XML."""
    data = text.encode('utf-8')
    ascii_only = len(data) == len(text)
    cache: Dict[int, int] = {}

    def char_offset(b: int) -> int:
        if ascii_only:
            return b
        if b not in cache:
            cache[b] = len(data[:b].decode('utf-8', errors='replace'))
        return cache[b]

    parser = xml.parsers.expat.ParserCreate()
    stack: List[XmlNode] = []
    texts: List[List[str]] = []
    holder: List[XmlNode] = []

    def on_start(name: str, attrs: Dict[str, str]) -> None:
        b = parser.CurrentByteIndex
        end = _tag_end(data, b)
        empty = data[end - 1:end] == b'/'
        cs = char_offset(end + 1)
        node = XmlNode(name, dict(attrs), parser.CurrentLineNumber, parser.CurrentColumnNumber + 1, char_offset(b),
                       cs, cs, cs)
        node._empty = empty  # type: ignore[attr-defined]
        if stack:
            stack[-1].children.append(node)
        else:
            holder.append(node)
        stack.append(node)
        texts.append([])

    def on_end(name: str) -> None:
        node = stack.pop()
        node.text = ''.join(texts.pop())
        if getattr(node, '_empty', False):
            node.content_end = node.content_start
            node.end = node.content_start
        else:
            b = parser.CurrentByteIndex
            node.content_end = char_offset(b)
            node.end = char_offset(_tag_end(data, b) + 1)

    def on_text(value: str) -> None:
        if texts:
            texts[-1].append(value)

    parser.StartElementHandler = on_start
    parser.EndElementHandler = on_end
    parser.CharacterDataHandler = on_text
    try:
        parser.Parse(data, True)
    except xml.parsers.expat.ExpatError as exc:
        raise ValueError('malformed XML: {}'.format(exc)) from None
    if not holder:
        raise ValueError('no XML element')
    return holder[0]


def _read_text(path: Path) -> str:
    text = Path(path).read_bytes().decode('utf-8')
    return text[1:] if text.startswith('\ufeff') else text


def _line_snippet(text: str, line: int) -> str:
    lines = text.splitlines()
    if 1 <= line <= len(lines):
        return lines[line - 1].strip()[:SNIPPET_LIMIT]
    return ''


def _posix_rel(path: Path, root: Path) -> str:
    try:
        rel = os.path.relpath(str(Path(path).resolve()), str(Path(root).resolve()))
    except ValueError:
        return Path(path).as_posix()
    return PurePosixPath(*Path(rel).parts).as_posix()


# =====================================================================================================================
# Import-Package: bnd syntax and first-match evaluation
# =====================================================================================================================

@dataclass
class ImportEntry:
    pattern: str
    negated: bool
    directives: Dict[str, str]
    attributes: Dict[str, str]
    raw: str
    start: int
    end: int


@dataclass
class ImportInstruction:
    file: str
    start: int
    end: int
    text: str
    line: int
    inherited: bool
    entries: List[ImportEntry]


_XML_COMMENT = re.compile(r'<!--.*?-->', re.S)


def _blank_comments(text: str) -> str:
    return _XML_COMMENT.sub(lambda m: re.sub(r'[^\n]', ' ', m.group(0)), text)


def _split_outside_quotes(text: str, sep: str, offset: int = 0) -> List[Tuple[int, int]]:
    """(start, end) ranges of text split on sep, ignoring separators in quotes or inside '${...}'."""
    parts = []
    start = 0
    quote = ''
    depth = 0
    k = 0
    n = len(text)
    while k < n:
        ch = text[k]
        if quote:
            if ch == quote:
                quote = ''
        elif ch in '"\'':
            quote = ch
        elif text.startswith('${', k):
            depth += 1
            k += 2
            continue
        elif ch == '}' and depth:
            depth -= 1
        elif ch == sep and not depth:
            parts.append((offset + start, offset + k))
            start = k + 1
        k += 1
    parts.append((offset + start, offset + n))
    return parts


def _unquote(value: str) -> str:
    value = value.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in '"\'':
        return value[1:-1]
    return value


def parse_import_package(text: str, base_offset: int = 0) -> List[ImportEntry]:
    """Entries of an OSGi/bnd Import-Package value, in order.

    Comma-separated; quoted attribute values may contain commas; whitespace and newlines are ignored; XML comments
    are ignored; '${...}' is kept as written. A clause that names several packages ('a;b;version=1') gives one entry
    per package, sharing the clause's raw text and offsets.
    """
    clean = _blank_comments(text)
    entries: List[ImportEntry] = []
    for s, e in _split_outside_quotes(clean, ','):
        piece = clean[s:e]
        lead = len(piece) - len(piece.lstrip())
        trail = len(piece.rstrip())
        if trail <= lead:
            continue
        rs, re_ = s + lead, s + trail
        raw = text[rs:re_]
        directives: Dict[str, str] = {}
        attributes: Dict[str, str] = {}
        names: List[str] = []
        for ps, pe in _split_outside_quotes(clean[rs:re_], ';'):
            part = clean[rs + ps:rs + pe].strip()
            if not part:
                continue
            if ':=' in part:
                k, _, v = part.partition(':=')
                directives[k.strip()] = _unquote(v)
            elif '=' in part and not part.startswith('${'):
                k, _, v = part.partition('=')
                attributes[k.strip()] = _unquote(v)
            else:
                names.append(re.sub(r'\s+', '', part))
        for name in names:
            entries.append(ImportEntry(pattern=name, negated=name.startswith('!'), directives=dict(directives),
                                       attributes=dict(attributes), raw=raw, start=base_offset + rs,
                                       end=base_offset + re_))
    return entries


def pattern_matches(pattern: str, package: str) -> bool:
    """bnd package pattern match: '*' matches any run of characters; a pattern ending '.*' also matches the package
    named before '.*'; otherwise the match is exact. A leading '!' is ignored here."""
    p = pattern.strip()
    if p.startswith('!'):
        p = p[1:]
    if p.endswith('.*') and package == p[:-2]:
        return True
    regex = '^' + '.*'.join(re.escape(part) for part in p.split('*')) + '$'
    return re.match(regex, package) is not None


def evaluate_import(entries: Sequence[ImportEntry], package: str) -> model.ImportResolution:
    """First matching entry decides: negated -> 'absent'; resolution:=optional -> 'optional'; else 'mandatory'.
    No matching entry -> 'absent' with decided_by None."""
    for entry in entries:
        if pattern_matches(entry.pattern, package):
            if entry.negated:
                resolution = 'absent'
            elif entry.directives.get('resolution', '').strip().lower() == 'optional':
                resolution = 'optional'
            else:
                resolution = 'mandatory'
            return model.ImportResolution(package=package, resolution=resolution, decided_by=entry.raw)
    return model.ImportResolution(package=package, resolution='absent', decided_by=None)


def evaluation_entries(instruction: ImportInstruction, properties: Mapping[str, str]) -> List[ImportEntry]:
    """Entries to evaluate: the instruction as written, with '${...}' POM properties substituted (default profile
    values only). The offsets of substituted entries do not point into the file; edit with instruction.entries."""
    if '${' not in _blank_comments(instruction.text):
        return list(instruction.entries)
    resolved = _resolve_props(_blank_comments(instruction.text), properties) or ''
    return parse_import_package(resolved)


def is_bandana_pattern(pattern: str) -> bool:
    """True for an entry written for a Bandana package (not a broader pattern that happens to cover one)."""
    p = pattern.lstrip('!').strip()
    base = p[:-2] if p.endswith('.*') else p.rstrip('*').rstrip('.')
    return bool(base) and catalog.is_bandana_name(base)


# =====================================================================================================================
# POM
# =====================================================================================================================

@dataclass
class PomInfo:
    path: str
    parents: List[str]
    properties: Dict[str, str]
    confluence_compile: Optional[str]
    confluence_origin: Optional[str]
    compiler_release: Optional[int]
    compiler_origin: Optional[str]
    plugin_key: Optional[str]
    plugin_key_origin: Optional[str]
    spring_scanner_plugin: bool
    ao_dependency: bool
    test_framework: bool
    instructions_present: bool
    instructions_empty: bool
    import_instruction: Optional[ImportInstruction]
    source_directory: str
    resource_directory: str
    spring_scanner_origin: Optional[str] = None
    instructions_origin: Optional[str] = None
    artifact: Optional[str] = None
    spring_context: Optional[str] = None      # the <Spring-Context> instruction, as written


@dataclass
class _PomDoc:
    rel: str
    text: str
    root: XmlNode
    path: Path


_PROP = re.compile(r'\$\{([^}]+)\}')


def _resolve_props(value: Optional[str], props: Mapping[str, str], depth: int = 0) -> Optional[str]:
    if value is None:
        return None
    if depth > 10 or '${' not in value:
        return value

    def sub(m: 're.Match[str]') -> str:
        name = m.group(1)
        if name in props:
            return props[name]
        return m.group(0)

    out = _PROP.sub(sub, value)
    if out == value:
        return out
    return _resolve_props(out, props, depth + 1)


def _load_pom_chain(path: Path, root: Path) -> List[_PomDoc]:
    chain: List[_PomDoc] = []
    seen = set()
    cur: Optional[Path] = Path(path)
    while cur is not None and len(chain) < 12:
        resolved = cur.resolve()
        if resolved in seen:
            break
        seen.add(resolved)
        text = _read_text(cur)
        doc = parse_xml(text)
        chain.append(_PomDoc(_posix_rel(cur, root), text, doc, cur))
        parent = doc.child('parent')
        if parent is None:
            break
        rel_node = parent.child('relativePath')
        if rel_node is not None and not rel_node.text.strip():
            break
        rel_path = rel_node.text.strip() if rel_node is not None else '../pom.xml'
        candidate = (cur.parent / rel_path)
        if candidate.is_dir():
            candidate = candidate / 'pom.xml'
        if not candidate.is_file():
            break
        parent_doc = parse_xml(_read_text(candidate))
        want = parent.value('artifactId')
        have = parent_doc.value('artifactId')
        if want and have and want != have:
            break
        cur = candidate
    return chain


def _project_props(doc: XmlNode) -> Dict[str, str]:
    props: Dict[str, str] = {}
    parent = doc.child('parent')
    group = doc.value('groupId') or (parent.value('groupId') if parent is not None else None)
    version = doc.value('version') or (parent.value('version') if parent is not None else None)
    artifact = doc.value('artifactId')
    for key, val in (('groupId', group), ('version', version), ('artifactId', artifact)):
        if val is not None:
            props['project.' + key] = val
            props['pom.' + key] = val
            props[key] = val
    if parent is not None:
        for key in ('groupId', 'version', 'artifactId'):
            val = parent.value(key)
            if val is not None:
                props['project.parent.' + key] = val
    return props


def _plugins(doc: XmlNode, management: bool = True) -> List[XmlNode]:
    out = []
    build = doc.child('build')
    if build is None:
        return out
    plugins = build.child('plugins')
    if plugins is not None:
        out.extend(plugins.kids('plugin'))
    if management:
        mgmt = build.path('pluginManagement', 'plugins')
        if mgmt is not None:
            out.extend(mgmt.kids('plugin'))
    for profile_holder in (doc.child('profiles'),):
        if profile_holder is None:
            continue
        for profile in profile_holder.kids('profile'):
            active = profile.path('activation', 'activeByDefault')
            if active is None or active.text.strip() != 'true':
                continue
            pb = profile.path('build', 'plugins')
            if pb is not None:
                out.extend(pb.kids('plugin'))
    return out


def _dependencies(doc: XmlNode, management: bool) -> List[XmlNode]:
    out = []
    deps = doc.child('dependencies')
    if deps is not None:
        out.extend(deps.kids('dependency'))
    if management:
        mgmt = doc.path('dependencyManagement', 'dependencies')
        if mgmt is not None:
            out.extend(mgmt.kids('dependency'))
    return out


def _origin(doc: _PomDoc, line: int) -> str:
    return '{}:{}'.format(doc.rel, line)


def read_pom(path: Path, root: Path) -> PomInfo:
    """Read a module POM, merging the parents found on disk through <relativePath> (default ../pom.xml) whose
    artifactId matches; a parent above the scan root is read too and named relative to it ('../pom.xml').
    Test-scoped dependencies do not set the Confluence compile version. Raises ValueError on malformed XML and
    UnicodeDecodeError on a file that is not UTF-8."""
    chain = _load_pom_chain(path, root)
    module = chain[0]
    props: Dict[str, str] = {}
    prop_origin: Dict[str, str] = {}
    for doc in reversed(chain):
        props.update(_project_props(doc.root))
        node = doc.root.child('properties')
        if node is not None:
            for child in node.children:
                props[child.local] = child.text.strip()
                prop_origin[child.local] = _origin(doc, child.line)

    def value_origin(raw: Optional[str], node_line: int, doc: _PomDoc) -> Optional[str]:
        if raw is None:
            return None
        m = re.fullmatch(r'\s*\$\{([^}]+)\}\s*', raw)
        if m and m.group(1) in prop_origin:
            inner = props.get(m.group(1), '')
            m2 = re.fullmatch(r'\s*\$\{([^}]+)\}\s*', inner)
            if m2 and m2.group(1) in prop_origin:
                return prop_origin[m2.group(1)]
            return prop_origin[m.group(1)]
        return _origin(doc, node_line)

    # Confluence compile version
    confluence_compile = None
    confluence_origin = None
    best_rank = 99
    for doc in chain:
        plain = _dependencies(doc.root, False)
        managed = [d for d in _dependencies(doc.root, True) if all(d is not p for p in plain)]
        for management, deps in ((False, plain), (True, managed)):
            for dep in deps:
                if dep.value('groupId') != 'com.atlassian.confluence':
                    continue
                if (dep.value('scope') or '') == 'test':
                    continue
                version_node = dep.child('version')
                if version_node is None:
                    continue
                artifact = dep.value('artifactId') or ''
                rank = 0 if artifact == 'confluence' else 1 if artifact in ('confluence-api', 'confluence-java-api') \
                    else 2
                rank = rank * 2 + (1 if management else 0)
                if rank < best_rank:
                    resolved = _resolve_props(version_node.text.strip(), props)
                    if resolved and '${' not in resolved:
                        best_rank = rank
                        confluence_compile = resolved
                        confluence_origin = value_origin(version_node.text.strip(), version_node.line, doc)
    if confluence_compile is None and 'confluence.version' in props:
        resolved = _resolve_props(props['confluence.version'], props)
        if resolved and '${' not in resolved:
            confluence_compile = resolved
            confluence_origin = prop_origin.get('confluence.version')

    # compiler release
    compiler_release = None
    compiler_origin = None
    for key in ('maven.compiler.release', 'maven.compiler.target'):
        if key in props:
            num = _java_version(_resolve_props(props[key], props))
            if num is not None:
                compiler_release, compiler_origin = num, prop_origin.get(key)
                break
    if compiler_release is None:
        for doc in chain:
            for plugin in _plugins(doc.root):
                if plugin.value('artifactId') != 'maven-compiler-plugin':
                    continue
                for key in ('release', 'target'):
                    node = plugin.path('configuration', key)
                    if node is not None:
                        num = _java_version(_resolve_props(node.text.strip(), props))
                        if num is not None:
                            compiler_release = num
                            compiler_origin = value_origin(node.text.strip(), node.line, doc)
                            break
                if compiler_release is not None:
                    break
            if compiler_release is not None:
                break

    # AMPS instructions
    instructions_present = False
    instructions_empty = False
    instructions_origin = None
    import_instruction = None
    plugin_key = None
    plugin_key_origin = None
    spring_context = None
    found_instructions = False
    for depth_index, doc in enumerate(chain):
        for plugin in _plugins(doc.root):
            if plugin.value('artifactId') not in AMPS_PLUGINS:
                continue
            instr = plugin.path('configuration', 'instructions')
            if instr is None:
                continue
            if not found_instructions:
                found_instructions = True
                instructions_present = True
                instructions_empty = not instr.children
                instructions_origin = _origin(doc, instr.line)
            key_node = instr.child('Atlassian-Plugin-Key')
            if key_node is not None and plugin_key is None:
                plugin_key = _resolve_props(key_node.text.strip(), props)
                plugin_key_origin = _origin(doc, key_node.line)
            sc_node = instr.child('Spring-Context')
            if sc_node is not None and spring_context is None:
                spring_context = _resolve_props(sc_node.text.strip(), props)
            imp = instr.child('Import-Package')
            if imp is not None and import_instruction is None:
                content = doc.text[imp.content_start:imp.content_end]
                import_instruction = ImportInstruction(
                    file=doc.rel, start=imp.content_start, end=imp.content_end, text=content, line=imp.line,
                    inherited=depth_index > 0, entries=parse_import_package(content, imp.content_start))
        if found_instructions and import_instruction is not None and plugin_key is not None:
            break

    spring_scanner = False
    spring_scanner_origin = None
    ao = False
    tests = False
    for doc in chain:
        for plugin in _plugins(doc.root, management=False):
            if plugin.value('artifactId') == SPRING_SCANNER_PLUGIN and not spring_scanner:
                spring_scanner = True
                spring_scanner_origin = _origin(doc, plugin.line)
        for dep in _dependencies(doc.root, False):
            group = dep.value('groupId') or ''
            artifact = dep.value('artifactId') or ''
            if 'activeobjects' in artifact or group == 'com.atlassian.activeobjects':
                ao = True
            if group in TEST_FRAMEWORK_GROUPS or artifact.startswith('junit'):
                tests = True

    source_directory = 'src/main/java'
    resource_directory = 'src/main/resources'
    build = module.root.child('build')
    if build is not None:
        sd = build.value('sourceDirectory')
        if sd:
            source_directory = _strip_basedir(sd)
        res = build.path('resources', 'resource', 'directory')
        if res is not None and res.text.strip():
            resource_directory = _strip_basedir(res.text.strip())
    info = PomInfo(
        path=module.rel, parents=[d.rel for d in chain[1:]], properties=props,
        confluence_compile=confluence_compile, confluence_origin=confluence_origin,
        compiler_release=compiler_release, compiler_origin=compiler_origin,
        plugin_key=plugin_key, plugin_key_origin=plugin_key_origin,
        spring_scanner_plugin=spring_scanner, ao_dependency=ao, test_framework=tests,
        instructions_present=instructions_present, instructions_empty=instructions_empty,
        import_instruction=import_instruction, source_directory=source_directory,
        resource_directory=resource_directory, spring_scanner_origin=spring_scanner_origin,
        instructions_origin=instructions_origin, artifact=module.root.value('artifactId'),
        spring_context=spring_context)
    info._texts = {d.rel: d.text for d in chain}  # type: ignore[attr-defined]
    return info


SPRING_XML_DEFAULT = 'META-INF/spring/*.xml'


def spring_context_locations(header: Optional[str]) -> List[str]:
    """Bundle entry patterns of a Spring-Context manifest header or instruction ('spring/*.xml, a.xml;timeout:=60'):
    directives dropped, 'classpath:' and 'osgibundle:' prefixes removed, '*' read as META-INF/spring/*.xml."""
    out: List[str] = []
    for part in (header or '').split(','):
        location = part.split(';', 1)[0].strip()
        for prefix in ('classpath*:', 'classpath:', 'osgibundle:'):
            if location.startswith(prefix):
                location = location[len(prefix):]
        location = location.lstrip('/')
        if location == '*':
            location = SPRING_XML_DEFAULT
        if location and location not in out:
            out.append(location)
    return out


def is_spring_xml_entry(entry: str, locations: Sequence[str]) -> bool:
    """True for a bundle entry (a path inside the jar, or below the resource directory) that Spring loads: one in
    META-INF/spring/ ending in .xml, or one that a Spring-Context location names."""
    if not entry.endswith('.xml'):
        return False
    parent = entry.rsplit('/', 1)[0] if '/' in entry else ''
    if parent == 'META-INF/spring' or parent.endswith('/META-INF/spring'):
        return True
    return any(fnmatch.fnmatchcase(entry, loc) for loc in locations)


def _strip_basedir(value: str) -> str:
    for prefix in ('${project.basedir}/', '${basedir}/', '${pom.basedir}/'):
        if value.startswith(prefix):
            return value[len(prefix):]
    return value


def _java_version(value: Optional[str]) -> Optional[int]:
    if not value:
        return None
    value = value.strip()
    if value.startswith('1.'):
        value = value[2:]
    return int(value) if value.isdigit() else None


def version_tuple(version: Optional[str]) -> Optional[Tuple[int, ...]]:
    """(10, 2, 15) for '10.2.15'; None when the version does not start with a number."""
    if not version:
        return None
    parts = []
    for piece in re.split(r'[.\-]', version):
        if piece.isdigit():
            parts.append(int(piece))
        else:
            break
    return tuple(parts) if parts else None


# =====================================================================================================================
# Descriptor, Spring XML, Velocity
# =====================================================================================================================

@dataclass
class DescriptorInfo:
    path: str
    plugin_key: Optional[str]
    modules: Dict[str, int]                         # direct children counted: MODULE_COUNT_ELEMENTS, plus 'ao'
    module_lines: Dict[str, int]                    # first line of each counted module element
    classes: List[Tuple[str, int]]                  # every class= attribute value, with its line
    rest_packages: List[Tuple[str, int]]
    component_imports: List[Tuple[str, int]]        # component-import interfaces
    xstream_types: List[Tuple[List[str], int]]      # per <xstream-security>: its <type> list
    bandana_refs: List[Tuple[str, int]]             # any attribute value or text naming a Bandana type
    text: str = ''


def parse_descriptor(text: str, rel: str) -> DescriptorInfo:
    root = parse_xml(text)
    modules = {name: 0 for name in MODULE_COUNT_ELEMENTS + ('ao',)}
    module_lines: Dict[str, int] = {}
    for child in root.children:
        if child.local in modules:
            modules[child.local] += 1
            module_lines.setdefault(child.local, child.line)
    classes = []
    rest = []
    imports = []
    xstream = []
    refs = []
    for node in root.walk():
        if 'class' in node.attrs:
            classes.append((node.attrs['class'].strip(), node.line))
        for value in node.attrs.values():
            if _names_bandana(value):
                refs.append((value.strip(), node.line))
        if not node.children and _names_bandana(node.text):
            refs.append((node.text.strip(), node.line))
        if node.local == 'rest':
            for pkg in node.kids('package'):
                if pkg.text.strip():
                    rest.append((pkg.text.strip(), pkg.line))
        if node.local == 'component-import':
            if node.attrs.get('interface'):
                imports.append((node.attrs['interface'].strip(), node.line))
            for iface in node.kids('interface'):
                if iface.text.strip():
                    imports.append((iface.text.strip(), iface.line))
        if node.local == 'xstream-security':
            types = [t.text.strip() for t in node.walk() if t.local == 'type' and t.text.strip()]
            xstream.append((types, node.line))
    return DescriptorInfo(path=rel, plugin_key=root.attrs.get('key'), modules=modules, module_lines=module_lines,
                          classes=classes, rest_packages=rest, component_imports=imports, xstream_types=xstream,
                          bandana_refs=refs, text=text)


def read_descriptor(path: Path, rel: str) -> DescriptorInfo:
    """Read atlassian-plugin.xml. Raises ValueError on malformed XML."""
    return parse_descriptor(_read_text(path), rel)


@dataclass
class SpringXmlInfo:
    path: str
    bean_classes: List[Tuple[str, int]]
    osgi_references: List[Tuple[str, int]]          # interfaces of <osgi:reference>
    bandana_beans: List[Tuple[str, int]]            # beans with a bandanaManager property or constructor-arg
    bandana_refs: List[Tuple[str, int]]             # attribute values naming a Bandana type, outside osgi:reference
    scan_indexes: bool
    is_host_components: bool
    bandana_lines: List[int]                        # lines mentioning Bandana (host-components files)
    exported_services: List[Tuple[str, str]] = field(default_factory=list)   # (bean ref, interface)
    text: str = ''


def parse_spring_xml(text: str, rel: str) -> SpringXmlInfo:
    root = parse_xml(text)
    beans: List[Tuple[str, int]] = []
    refs: List[Tuple[str, int]] = []
    osgi: List[Tuple[str, int]] = []
    bandana_beans: List[Tuple[str, int]] = []
    exported: List[Tuple[str, str]] = []
    scan = False
    for node in root.walk():
        local = node.local
        if local == 'scan-indexes':
            scan = True
        if local == 'bean' and node.attrs.get('class'):
            beans.append((node.attrs['class'].strip(), node.line))
        if local == 'reference':
            ifaces = []
            if node.attrs.get('interface'):
                ifaces.append(node.attrs['interface'].strip())
            holder = node.child('interfaces')
            if holder is not None:
                ifaces.extend(v.text.strip() for v in holder.walk() if v.local == 'value' and v.text.strip())
            for iface in ifaces:
                osgi.append((iface, node.line))
            continue
        if local == 'service':
            ref = node.attrs.get('ref', '')
            if node.attrs.get('interface'):
                exported.append((ref, node.attrs['interface'].strip()))
            holder = node.child('interfaces')
            if holder is not None:
                exported.extend((ref, v.text.strip()) for v in holder.walk() if v.local == 'value' and v.text.strip())
        if local == 'bean':
            for child in node.children:
                if child.local in ('property', 'constructor-arg'):
                    name = child.attrs.get('name', '')
                    ref = child.attrs.get('ref', '')
                    ref_child = child.child('ref')
                    if ref_child is not None:
                        ref = ref_child.attrs.get('bean', ref)
                    if catalog.BANDANA_MANAGER_BEAN in (name, ref):
                        bandana_beans.append((node.attrs.get('id') or node.attrs.get('class') or '', child.line))
        for value in node.attrs.values():
            if _names_bandana(value):
                refs.append((value.strip(), node.line))
        if not node.children and local != 'value' and _names_bandana(node.text):
            refs.append((node.text.strip(), node.line))
    is_host = PurePosixPath(rel).name == HOST_COMPONENTS_FILE
    lines = []
    if is_host:
        for i, line in enumerate(text.splitlines(), 1):
            if 'bandana' in line.lower():
                lines.append(i)
    osgi_lines = {line for _, line in osgi}
    refs = [(v, line) for v, line in refs if line not in osgi_lines]
    return SpringXmlInfo(path=rel, bean_classes=beans, osgi_references=osgi, bandana_beans=bandana_beans,
                         bandana_refs=refs, scan_indexes=scan, is_host_components=is_host, bandana_lines=lines,
                         exported_services=exported, text=text)


def read_spring_xml(path: Path, rel: str) -> SpringXmlInfo:
    """Read a Spring XML file (META-INF/spring/*.xml). Raises ValueError on malformed XML."""
    return parse_spring_xml(_read_text(path), rel)


def _names_bandana(value: str) -> bool:
    value = (value or '').strip()
    if not value or len(value) > 300:
        return False
    for token in re.split(r'[\s,;()]+', value):
        if token and sources.is_bandana_literal(token) and token != catalog.BANDANA_MANAGER_BEAN:
            return True
    return False


@dataclass
class VelocityInfo:
    path: str
    hits: List[Tuple[int, int, str]]               # (line, column, snippet) of lines mentioning Bandana


# A Velocity reference ('$bandanaManager', '$!{action.bandanaValue}', '$x.getBandana().value') and a Bandana class
# or package name; comments ('## ...', '#* ... *#') are not template code.
_VM_REFERENCE = re.compile(r'\$!?\{?[A-Za-z_][\w-]*(?:\.[A-Za-z_][\w-]*(?:\([^)]*\))?)*')
_VM_BANDANA_NAME = re.compile(r'com\.atlassian\.(?:bandana|confluence\.setup\.bandana)\b|'
                              r'\bBandana(?:Manager|Context)\b')


def _velocity_code(lines: Sequence[str]) -> List[str]:
    """The lines of a template with '##' line comments and '#* *#' block comments blanked out."""
    out: List[str] = []
    in_block = False
    for line in lines:
        kept = []
        k = 0
        while k < len(line):
            if in_block:
                end = line.find('*#', k)
                if end < 0:
                    kept.append(' ' * (len(line) - k))
                    k = len(line)
                else:
                    kept.append(' ' * (end + 2 - k))
                    k = end + 2
                    in_block = False
                continue
            block = line.find('#*', k)
            comment = line.find('##', k)
            if comment >= 0 and (block < 0 or comment < block):
                kept.append(line[k:comment])
                break
            if block >= 0:
                kept.append(line[k:block])
                in_block = True
                k = block + 2
                continue
            kept.append(line[k:])
            break
        out.append(''.join(kept))
    return out


def parse_velocity(text: str, rel: str) -> VelocityInfo:
    """Lines of a template whose code (comments excluded) has a reference naming Bandana or a Bandana class or
    package name."""
    hits = []
    lines = text.splitlines()
    for i, code in enumerate(_velocity_code(lines), 1):
        k = next((m.start() for m in _VM_REFERENCE.finditer(code) if 'bandana' in m.group(0).lower()), -1)
        if k < 0:
            name = _VM_BANDANA_NAME.search(code)
            k = name.start() if name else -1
        if k >= 0:
            hits.append((i, k + 1, lines[i - 1].strip()[:SNIPPET_LIMIT]))
    return VelocityInfo(rel, hits)


def read_velocity(path: Path, rel: str) -> VelocityInfo:
    return parse_velocity(_read_text(path), rel)


# =====================================================================================================================
# Build facts and findings
# =====================================================================================================================

def _finding(code: str, file: str, line: int, snippet: str, language: str, facts: Optional[Dict[str, Any]] = None,
             symbol: Optional[str] = None, column: int = 1, cls: Optional[model.EnclosingClass] = None,
             scope: str = 'main') -> model.Finding:
    assert code in catalog.FINDING_CODES, code
    return model.Finding(id='', code=code, file=file, line=line, column=column, snippet=snippet[:SNIPPET_LIMIT],
                         scope=scope, language=language, symbol=symbol, enclosing_class=cls, member=None,
                         context=None, key=None, value_type=None, literal_write=None, facts=dict(facts or {}))


def _split_origin(origin: Optional[str], default_file: str) -> Tuple[str, int]:
    if origin and ':' in origin:
        file, _, line = origin.rpartition(':')
        if line.isdigit():
            return file, int(line)
    return default_file, 1


def _coerce_velocity(items: Sequence[Any]) -> List[VelocityInfo]:
    out = []
    for item in items or ():
        if isinstance(item, VelocityInfo):
            out.append(item)
        elif isinstance(item, (tuple, list)) and len(item) == 2:
            out.append(parse_velocity(str(item[1]), str(item[0])))
    return out


def _is_test_only_class(sc: model.SourceClass) -> bool:
    name = sc.name
    simple = name.rsplit('.', 1)[-1].split('$')[0]
    package = name.rsplit('.', 1)[0] if '.' in name else ''
    return package == 'it' or package.startswith('it.') or simple.endswith('IT')


def build_facts(poms: Sequence[PomInfo], descriptors: Sequence[DescriptorInfo], spring_xml: Sequence[SpringXmlInfo],
                velocity: Sequence[Any], sources: Sequence[_sources.SourceFile]
                ) -> Tuple[model.BuildFacts, List[model.Finding]]:
    """Build facts of the module (the first POM) and the findings of group F, the descriptor, Spring XML and Velocity
    codes of groups B and D, and plugin-key hints for existing upgrade tasks.

    Also records which source classes are start-loaded by the descriptor, Spring XML or a REST package."""
    findings: List[model.Finding] = []
    pom = poms[0] if poms else None
    descriptor = descriptors[0] if descriptors else None
    springs = list(spring_xml)
    vms = _coerce_velocity(velocity)
    src_files = list(sources or ())

    # start-loaded source classes
    if descriptor is not None:
        for name, _ in descriptor.classes:
            _sources.mark_spring_managed(src_files, name, 'descriptor')
        for pkg, _ in descriptor.rest_packages:
            for sf in src_files:
                for sc in sf.classes:
                    dotted = sc.name.replace('$', '.')
                    if dotted.startswith(pkg + '.') and sf.scope == 'main':
                        _sources.mark_spring_managed(src_files, sc.name, 'rest-package')
    for sx in springs:
        for name, _ in sx.bean_classes:
            _sources.mark_spring_managed(src_files, name, 'spring-xml')

    upgrade_tasks = _sources.upgrade_task_facts(src_files)
    scan_indexes = any(sx.scan_indexes for sx in springs)
    origins: Dict[str, str] = {}
    imports: List[model.ImportResolution] = []
    qualifier_import: Optional[model.ImportResolution] = None
    transformer_reasons: List[str] = []
    unit_tests = False
    if pom is not None:
        has_tests = any(sf.scope == 'test' and any(not _is_test_only_class(sc) for sc in sf.classes)
                        for sf in src_files)
        unit_tests = has_tests and pom.test_framework
        for name, origin in (('confluenceCompile', pom.confluence_origin), ('compilerRelease', pom.compiler_origin),
                             ('pluginKey', pom.plugin_key_origin), ('springScanner', pom.spring_scanner_origin),
                             ('instructions', pom.instructions_origin)):
            if origin:
                origins[name] = origin
        instr = pom.import_instruction
        if instr is not None:
            origins['importInstruction'] = '{}:{}'.format(instr.file, instr.line)
            eval_entries = evaluation_entries(instr, pom.properties)
            for root_pkg in catalog.BANDANA_ROOT_PACKAGES:
                imports.append(evaluate_import(eval_entries, root_pkg))
            qualifier_import = evaluate_import(eval_entries, catalog.QUALIFIER_PACKAGE)
        elif pom.instructions_present and not pom.instructions_empty:
            default_entries = parse_import_package(AMPS_DEFAULT_IMPORT)
            for root_pkg in catalog.BANDANA_ROOT_PACKAGES:
                imports.append(evaluate_import(default_entries, root_pkg))
            qualifier_import = evaluate_import(default_entries, catalog.QUALIFIER_PACKAGE)
        else:
            for root_pkg in catalog.BANDANA_ROOT_PACKAGES:
                imports.append(model.ImportResolution(package=root_pkg, resolution='absent', decided_by=None))
            qualifier_import = model.ImportResolution(package=catalog.QUALIFIER_PACKAGE, resolution='absent',
                                                      decided_by=None)
        if not pom.plugin_key:
            transformer_reasons.append('no-plugin-key')
    if descriptor is not None:
        for element in TRANSFORMER_ELEMENTS:
            if descriptor.modules.get(element, 0) > 0:
                transformer_reasons.append(element)

    facts = model.BuildFacts(
        pom=pom.path if pom else None,
        confluence_compile=pom.confluence_compile if pom else None,
        compiler_release=pom.compiler_release if pom else None,
        plugin_key=pom.plugin_key if pom else None,
        spring_scanner=bool(pom and pom.spring_scanner_plugin and scan_indexes),
        unit_tests=unit_tests,
        ao=bool((pom and pom.ao_dependency) or (descriptor and descriptor.modules.get('ao', 0))),
        import_instruction_present=bool(pom and pom.import_instruction is not None),
        instructions_empty=bool(pom and pom.instructions_empty),
        import_instruction=('{}:{}'.format(pom.import_instruction.file, pom.import_instruction.line)
                            if pom and pom.import_instruction and not pom.import_instruction.inherited else None),
        import_inherited=bool(pom and pom.import_instruction and pom.import_instruction.inherited),
        bandana_imports=imports,
        upgrade_tasks=upgrade_tasks,
        transformer_required=bool(transformer_reasons),
        transformer_reasons=transformer_reasons,
        source_directory=pom.source_directory if pom else 'src/main/java',
        resource_directory=pom.resource_directory if pom else 'src/main/resources',
        spring_xml_files=sorted(sx.path for sx in springs),
        descriptor=descriptor.path if descriptor else None,
        origins=origins,
        qualifier_import=qualifier_import,
        settings_factory_references=['{} ({}:{})'.format(iface, sx.path, line) for sx in springs
                                     for iface, line in sx.osgi_references
                                     if iface in catalog.PLUGIN_SETTINGS_FACTORIES],
    )

    # ----- group F ---------------------------------------------------------------------------------------------
    if pom is not None:
        pom_file = pom.path
        instr = pom.import_instruction
        if instr is not None:
            ifile, iline = instr.file, instr.line
        else:
            ifile, iline = _split_origin(pom.instructions_origin, pom_file)
        for res in imports:
            if res.resolution == 'mandatory':
                findings.append(_finding('build.import-mandatory', ifile, iline, _pom_line(pom, ifile, iline),
                                         POM_LANGUAGE, {'package': res.package, 'decidedBy': res.decided_by}))
            if instr is not None:
                decider = next((e for e in evaluation_entries(instr, pom.properties)
                                if pattern_matches(e.pattern, res.package)), None)
                if decider is None or not is_bandana_pattern(decider.pattern):
                    findings.append(_finding('build.import-unlisted', ifile, iline, _pom_line(pom, ifile, iline),
                                             POM_LANGUAGE, {'package': res.package, 'decidedBy': res.decided_by}))
        findings.append(_finding('build.import-instruction', ifile, iline, _pom_line(pom, ifile, iline), POM_LANGUAGE,
                                 {'present': instr is not None, 'instructionsEmpty': pom.instructions_empty,
                                  'inherited': bool(instr and instr.inherited)}))
        if pom.compiler_release is not None and pom.compiler_release > 21:
            f, line = _split_origin(pom.compiler_origin, pom_file)
            findings.append(_finding('build.release-above-21', f, line, _pom_line(pom, f, line), POM_LANGUAGE,
                                     {'release': pom.compiler_release}))
        if pom.confluence_compile:
            f, line = _split_origin(pom.confluence_origin, pom_file)
            findings.append(_finding('build.compile-sdk', f, line, _pom_line(pom, f, line), POM_LANGUAGE,
                                     {'version': pom.confluence_compile}))
            vt = version_tuple(pom.confluence_compile)
            if vt is not None and vt < (10, 2):
                findings.append(_finding('build.compile-baseline', f, line, _pom_line(pom, f, line), POM_LANGUAGE,
                                         {'version': pom.confluence_compile}))
        if 'no-plugin-key' in transformer_reasons:
            f, line = _split_origin(pom.instructions_origin, pom_file)
            findings.append(_finding('build.transformer-required', f, line, _pom_line(pom, f, line), POM_LANGUAGE,
                                     {'reason': 'no-plugin-key'}))
        if pom.spring_scanner_plugin or scan_indexes:
            f, line = _split_origin(pom.spring_scanner_origin, pom_file)
            findings.append(_finding('build.spring-scanner', f, line, _pom_line(pom, f, line), POM_LANGUAGE,
                                     {'mavenPlugin': pom.spring_scanner_plugin, 'scanIndexes': scan_indexes}))
        if facts.ao:
            findings.append(_finding('build.ao', pom_file, 1, _pom_line(pom, pom_file, 1), POM_LANGUAGE))
        if unit_tests:
            findings.append(_finding('build.unit-tests', pom_file, 1, _pom_line(pom, pom_file, 1), POM_LANGUAGE))
    elif scan_indexes:
        sx = next(s for s in springs if s.scan_indexes)
        findings.append(_finding('build.spring-scanner', sx.path, 1, '', XML_LANGUAGE,
                                 {'mavenPlugin': False, 'scanIndexes': True}))

    # ----- descriptor --------------------------------------------------------------------------------------------
    for d in descriptors:
        for element in TRANSFORMER_ELEMENTS:
            if d is descriptor and d.modules.get(element, 0) > 0:
                line = d.module_lines[element]
                findings.append(_finding('build.transformer-required', d.path, line, _line_snippet(d.text, line),
                                         XML_LANGUAGE, {'reason': element}))
        seen_lines = set()
        for iface, line in d.component_imports:
            if catalog.is_bandana_name(iface):
                seen_lines.add(line)
                findings.append(_finding('acquire.descriptor', d.path, line, _line_snippet(d.text, line), XML_LANGUAGE,
                                         {'interface': iface}, symbol=iface))
        for value, line in d.bandana_refs:
            if line in seen_lines:
                continue
            seen_lines.add(line)
            findings.append(_finding('acquire.descriptor', d.path, line, _line_snippet(d.text, line), XML_LANGUAGE,
                                     {'interface': value}, symbol=value))
        for types, line in d.xstream_types:
            findings.append(_finding('xstream.module', d.path, line, _line_snippet(d.text, line), XML_LANGUAGE,
                                     {'types': types}))

    # ----- Spring XML --------------------------------------------------------------------------------------------
    for sx in springs:
        for iface, line in sx.osgi_references:
            if catalog.is_bandana_name(iface):
                findings.append(_finding('acquire.spring-xml', sx.path, line, _line_snippet(sx.text, line),
                                         XML_LANGUAGE, {'form': 'osgi-reference'}, symbol=iface))
        lines_done = set()
        for bean, line in sx.bandana_beans:
            lines_done.add(line)
            findings.append(_finding('acquire.spring-xml', sx.path, line, _line_snippet(sx.text, line), XML_LANGUAGE,
                                     {'form': 'bean-property'}, symbol=bean or None))
        for value, line in sx.bandana_refs:
            if line in lines_done:
                continue
            lines_done.add(line)
            findings.append(_finding('acquire.spring-xml', sx.path, line, _line_snippet(sx.text, line), XML_LANGUAGE,
                                     {'form': 'bean-property'}, symbol=value))
        if sx.is_host_components and sx.bandana_lines:
            line = sx.bandana_lines[0]
            findings.append(_finding('acquire.spring-xml', sx.path, line, _line_snippet(sx.text, line), XML_LANGUAGE,
                                     {'form': 'host-components'}))

    # ----- Velocity ----------------------------------------------------------------------------------------------
    for vm in vms:
        for line, column, snippet in vm.hits:
            findings.append(_finding('velocity.bandana', vm.path, line, snippet, VELOCITY_LANGUAGE, column=column))

    # ----- plugin key of existing upgrade tasks ------------------------------------------------------------------
    manifest_key = pom.plugin_key if pom else None
    if manifest_key and '${' not in manifest_key:
        for task in upgrade_tasks:
            if task.plugin_key and task.plugin_key != manifest_key:
                sf = next((s for s in src_files if s.path == task.file), None)
                snippet = ''
                scope = 'main'
                language = 'java'
                if sf is not None:
                    lines = getattr(sf, '_text', '').splitlines()
                    snippet = lines[task.line - 1].strip() if 0 < task.line <= len(lines) else ''
                    scope = sf.scope
                    language = sf.language
                cls = model.EnclosingClass(name=task.class_name, spring_managed=False, implements_bandana=False,
                                           upgrade_task=True)
                for s in src_files:
                    for sc in s.classes:
                        if sc.name == task.class_name:
                            cls.spring_managed = sc.spring_managed
                findings.append(_finding('hint.plugin-key', task.file, task.line, snippet, language,
                                         {'taskKey': task.plugin_key, 'manifestKey': manifest_key}, cls=cls,
                                         scope=scope))
    return facts, findings


def _pom_line(pom: PomInfo, file: str, line: int) -> str:
    text = getattr(pom, '_texts', {}).get(file)
    if text is None:
        return ''
    return _line_snippet(text, line)


# =====================================================================================================================
# Build log
# =====================================================================================================================

@dataclass
class CompileErrorFact:
    file: str
    line: int
    column: Optional[int]
    message: str
    symbol: Optional[str]


_MAVEN_ERROR = re.compile(r'^\[ERROR\]\s+(?P<file>(?:[A-Za-z]:)?[^\s:\[][^:\[]*\.(?:java|kt|groovy|scala)):'
                          r'\[(?P<line>\d+)(?:,(?P<col>\d+))?\]\s*(?P<msg>.*)$')
_JAVAC_ERROR = re.compile(r'^(?P<file>(?:[A-Za-z]:)?[^\s:][^:]*\.(?:java|kt|groovy|scala)):(?P<line>\d+):'
                          r'(?:(?P<col>\d+):)?\s*error:\s*(?P<msg>.*)$')
_KOTLIN_ERROR = re.compile(r'^e:\s+(?:file://)?(?P<file>[^\s:]+\.(?:kt|kts|java)):(?P<line>\d+):(?P<col>\d+)\s+'
                           r'(?P<msg>.*)$')
_SYMBOL_LINE = re.compile(r'^\s*(?:\[ERROR\]\s*)?symbol:\s*(?P<kind>\w+)\s+(?P<name>[\w$.]+)')
_PACKAGE_MISSING = re.compile(r'package\s+(?P<name>[\w.]+)\s+does not exist')
_UNRESOLVED = re.compile(r'Unresolved reference:?\s*\'?(?P<name>[\w$.]+)')


def _map_log_path(raw: str, roots: Sequence[Path], first_root: Path) -> Optional[str]:
    raw = raw.strip()
    candidate = Path(raw)
    for root in roots:
        try:
            if candidate.is_absolute():
                candidate.resolve().relative_to(Path(root).resolve())
                return _posix_rel(candidate, first_root)
        except ValueError:
            continue
    posix = raw.replace('\\', '/')
    marker = posix.find('/src/')
    tails = []
    if marker >= 0:
        tails.append(posix[marker + 1:])
    if not candidate.is_absolute():
        tails.append(posix)
    for tail in tails:
        for root in roots:
            hits = sorted(Path(root).glob('**/' + tail)) if '*' not in tail else []
            if not hits and (Path(root) / tail).is_file():
                hits = [Path(root) / tail]
            if hits:
                return _posix_rel(hits[0], first_root)
    return None


_BUILD_FAILURE = re.compile(r'^(?:\[INFO\]\s+)?BUILD FAILURE\b|^\[ERROR\]\s+Failed to execute goal\b|'
                            r'^FAILURE:\s|^BUILD FAILED\b', re.M)


def build_log_failed(text: str) -> bool:
    """True when a Maven or Gradle log reports a failed build ('BUILD FAILURE', '[ERROR] Failed to execute goal',
    Gradle's 'FAILURE:' or 'BUILD FAILED'), or has a compiler error line, also one in a file outside every root."""
    if _BUILD_FAILURE.search(text):
        return True
    return any(_MAVEN_ERROR.match(line.rstrip()) or _JAVAC_ERROR.match(line.rstrip()) or
               _KOTLIN_ERROR.match(line.rstrip()) for line in text.splitlines())


def parse_build_log(text: str, roots: Sequence[Path], first_root: Path) -> List[CompileErrorFact]:
    """Compiler errors of a Maven, javac or Kotlin build log, with paths made relative to the first root. Errors in
    files outside every root are dropped; the same error printed twice is kept once."""
    out: List[CompileErrorFact] = []
    seen = set()
    lines = text.splitlines()
    for i, line in enumerate(lines):
        stripped = line.rstrip()
        m = _MAVEN_ERROR.match(stripped) or _JAVAC_ERROR.match(stripped) or _KOTLIN_ERROR.match(stripped)
        if not m:
            continue
        rel = _map_log_path(m.group('file'), roots, first_root)
        if rel is None:
            continue
        message = m.group('msg').strip()[:200]
        col = m.group('col')
        symbol = None
        for nxt in lines[i + 1:i + 6]:
            sm = _SYMBOL_LINE.match(nxt)
            if sm:
                name = sm.group('name')
                symbol = name.split('(')[0]
                break
            if _MAVEN_ERROR.match(nxt.rstrip()) or _JAVAC_ERROR.match(nxt.rstrip()):
                break
        if symbol is None:
            pm = _PACKAGE_MISSING.search(message) or _UNRESOLVED.search(message)
            if pm:
                symbol = pm.group('name')
        key = (rel, int(m.group('line')), col, message)
        if key in seen:
            continue
        seen.add(key)
        out.append(CompileErrorFact(file=rel, line=int(m.group('line')), column=int(col) if col else None,
                                    message=message, symbol=symbol))
    return out
