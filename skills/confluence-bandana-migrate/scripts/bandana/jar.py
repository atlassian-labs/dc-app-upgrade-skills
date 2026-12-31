"""Built jars: the manifest, the Spring Scanner index, the plugin descriptor and Spring XML inside the jar, nested
jars, and a class-file parser (constant pool, members, signatures, annotations and bytecode opcodes).

Nothing here loads or runs a class; class files are read as data.
"""

from __future__ import annotations

import hashlib
import io
import re
import struct
import zipfile
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Dict, List, Optional, Sequence, Set, Tuple

from bandana import build, catalog, matching, model, sources

SPRING_INDEX_DIR = 'META-INF/plugin-components/'
NESTED_LIB_DIR = 'META-INF/lib/'
MAX_NESTING = 3
MAX_JAVA_MAJOR = 65
SNIPPET_LIMIT = 120


# =====================================================================================================================
# Class files
# =====================================================================================================================

@dataclass
class MemberInfo:
    name: str
    descriptor: str
    signature: Optional[str]
    access: int
    annotations: List[str]
    code: Optional[bytes]


@dataclass
class ClassInfo:
    name: str
    super_name: Optional[str]
    interfaces: List[str]
    access: int
    major: int
    minor: int
    signature: Optional[str]
    annotations: List[str]
    class_refs: List[str]
    strings: List[str]
    field_refs: List[Tuple[str, str, str]]
    method_refs: List[Tuple[str, str, str, bool]]
    fields: List[MemberInfo]
    methods: List[MemberInfo]
    method_types: List[str] = field(default_factory=list)     # CONSTANT_MethodType and invokedynamic descriptors
    pool_methods: Dict[int, Tuple[str, str, str]] = field(default_factory=dict)   # pool index -> (owner, name, desc)
    pool_classes: Dict[int, str] = field(default_factory=dict)                    # pool index -> class name


def _mutf8(raw: bytes) -> str:
    """Decode the modified UTF-8 of a class file (encoded NUL and surrogate pairs)."""
    try:
        return raw.decode('utf-8')
    except UnicodeDecodeError:
        pass
    text = raw.replace(b'\xc0\x80', b'\x00').decode('utf-8', errors='surrogatepass')
    try:
        return text.encode('utf-16', errors='surrogatepass').decode('utf-16')
    except UnicodeDecodeError:
        return text


def _dotted(internal: str) -> str:
    return internal.replace('/', '.')


def _class_constant_name(name: str) -> Optional[str]:
    """FQN of a CONSTANT_Class value; array descriptors reduced to their element type; None for primitive arrays."""
    if name.startswith('['):
        element = name.lstrip('[')
        if element.startswith('L') and element.endswith(';'):
            return _dotted(element[1:-1])
        return None
    return _dotted(name)


class _Reader:
    def __init__(self, data: bytes) -> None:
        self.data = data
        self.pos = 0

    def u1(self) -> int:
        if self.pos + 1 > len(self.data):
            raise ValueError('truncated class file')
        v = self.data[self.pos]
        self.pos += 1
        return v

    def u2(self) -> int:
        if self.pos + 2 > len(self.data):
            raise ValueError('truncated class file')
        v = struct.unpack_from('>H', self.data, self.pos)[0]
        self.pos += 2
        return v

    def u4(self) -> int:
        if self.pos + 4 > len(self.data):
            raise ValueError('truncated class file')
        v = struct.unpack_from('>I', self.data, self.pos)[0]
        self.pos += 4
        return v

    def take(self, n: int) -> bytes:
        if self.pos + n > len(self.data):
            raise ValueError('truncated class file')
        v = self.data[self.pos:self.pos + n]
        self.pos += n
        return v


def parse_class(data: bytes) -> ClassInfo:
    """Parse a class file. Raises ValueError on a malformed class file."""
    try:
        return _parse_class(data)
    except (struct.error, IndexError, KeyError, TypeError) as exc:
        raise ValueError('malformed class file: {}'.format(exc)) from None


def _parse_class(data: bytes) -> ClassInfo:
    r = _Reader(data)
    if r.take(4) != b'\xca\xfe\xba\xbe':
        raise ValueError('not a class file')
    minor = r.u2()
    major = r.u2()
    count = r.u2()
    pool: List[Optional[Tuple]] = [None] * count
    i = 1
    while i < count:
        tag = r.u1()
        if tag == 1:
            length = r.u2()
            pool[i] = (1, _mutf8(r.take(length)))
        elif tag in (3, 4):
            pool[i] = (tag, r.take(4))
        elif tag in (5, 6):
            pool[i] = (tag, r.take(8))
            i += 1
        elif tag in (7, 8, 16, 19, 20):
            pool[i] = (tag, r.u2())
        elif tag in (9, 10, 11, 12, 17, 18):
            pool[i] = (tag, r.u2(), r.u2())
        elif tag == 15:
            pool[i] = (tag, r.u1(), r.u2())
        else:
            raise ValueError('unknown constant pool tag {}'.format(tag))
        i += 1

    def utf8(index: int) -> str:
        entry = pool[index]
        if entry is None or entry[0] != 1:
            raise ValueError('constant {} is not Utf8'.format(index))
        return entry[1]

    def class_name(index: int) -> str:
        entry = pool[index]
        if entry is None or entry[0] != 7:
            raise ValueError('constant {} is not a class'.format(index))
        return utf8(entry[1])

    class_refs: List[str] = []
    strings: List[str] = []
    field_refs: List[Tuple[str, str, str]] = []
    method_refs: List[Tuple[str, str, str, bool]] = []
    method_types: List[str] = []
    pool_methods: Dict[int, Tuple[str, str, str]] = {}
    pool_classes: Dict[int, str] = {}
    for index, entry in enumerate(pool):
        if entry is None:
            continue
        tag = entry[0]
        if tag == 7:
            name = _class_constant_name(utf8(entry[1]))
            if name:
                class_refs.append(name)
                pool_classes[index] = name
        elif tag == 8:
            strings.append(utf8(entry[1]))
        elif tag in (9, 10, 11):
            owner = _class_constant_name(class_name(entry[1])) or class_name(entry[1])
            nat = pool[entry[2]]
            if nat is None or nat[0] != 12:
                raise ValueError('bad NameAndType')
            name, desc = utf8(nat[1]), utf8(nat[2])
            if tag == 9:
                field_refs.append((owner, name, desc))
            else:
                method_refs.append((owner, name, desc, tag == 11))
                pool_methods[index] = (owner, name, desc)
        elif tag == 16:
            method_types.append(utf8(entry[1]))
        elif tag in (17, 18):
            nat = pool[entry[2]]
            if nat is not None and nat[0] == 12:
                method_types.append(utf8(nat[2]))

    access = r.u2()
    this_class = _dotted(class_name(r.u2()))
    super_index = r.u2()
    super_name = _dotted(class_name(super_index)) if super_index else None
    interfaces = [_dotted(class_name(r.u2())) for _ in range(r.u2())]

    def attributes(owner_is_method: bool) -> Tuple[Optional[str], List[str], Optional[bytes]]:
        signature = None
        annotations: List[str] = []
        code = None
        for _ in range(r.u2()):
            name = utf8(r.u2())
            length = r.u4()
            body = r.take(length)
            if name == 'Signature' and length >= 2:
                signature = utf8(struct.unpack_from('>H', body, 0)[0])
            elif name in ('RuntimeVisibleAnnotations', 'RuntimeInvisibleAnnotations'):
                annotations.extend(_annotation_types(body, utf8))
            elif name == 'Code' and owner_is_method and length >= 8:
                code_length = struct.unpack_from('>I', body, 4)[0]
                code = bytes(body[8:8 + code_length])
        return signature, annotations, code

    fields: List[MemberInfo] = []
    for _ in range(r.u2()):
        f_access = r.u2()
        name = utf8(r.u2())
        desc = utf8(r.u2())
        sig, anns, _ = attributes(False)
        fields.append(MemberInfo(name, desc, sig, f_access, anns, None))
    methods: List[MemberInfo] = []
    for _ in range(r.u2()):
        m_access = r.u2()
        name = utf8(r.u2())
        desc = utf8(r.u2())
        sig, anns, code = attributes(True)
        methods.append(MemberInfo(name, desc, sig, m_access, anns, code))
    class_sig, class_anns, _ = attributes(False)
    return ClassInfo(
        name=this_class, super_name=super_name, interfaces=interfaces, access=access, major=major, minor=minor,
        signature=class_sig, annotations=class_anns, class_refs=class_refs, strings=strings, field_refs=field_refs,
        method_refs=method_refs, fields=fields, methods=methods, method_types=method_types, pool_methods=pool_methods,
        pool_classes=pool_classes)


def _annotation_types(body: bytes, utf8) -> List[str]:
    """Annotation type FQNs of a Runtime(In)VisibleAnnotations attribute body."""
    r = _Reader(body)
    out: List[str] = []

    def element_value() -> None:
        tag = chr(r.u1())
        if tag in 'BCDFIJSZsc':
            r.u2()
        elif tag == 'e':
            r.u2()
            r.u2()
        elif tag == '@':
            annotation(nested=True)
        elif tag == '[':
            for _ in range(r.u2()):
                element_value()
        else:
            raise ValueError('bad annotation element tag')

    def annotation(nested: bool = False) -> None:
        desc = utf8(r.u2())
        if not nested:
            types = descriptor_types(desc)
            if types:
                out.append(types[0])
        for _ in range(r.u2()):
            r.u2()
            element_value()

    for _ in range(r.u2()):
        annotation()
    return out


# ----- opcodes ---------------------------------------------------------------------------------------------------

def _opcode_lengths() -> Dict[int, int]:
    lengths: Dict[int, int] = {}
    for op in range(0x00, 0x10):
        lengths[op] = 1
    lengths[0x10] = 2
    lengths[0x11] = 3
    lengths[0x12] = 2
    lengths[0x13] = 3
    lengths[0x14] = 3
    for op in range(0x15, 0x1a):
        lengths[op] = 2
    for op in range(0x1a, 0x36):
        lengths[op] = 1
    for op in range(0x36, 0x3b):
        lengths[op] = 2
    for op in range(0x3b, 0x84):
        lengths[op] = 1
    lengths[0x84] = 3
    for op in range(0x85, 0x99):
        lengths[op] = 1
    for op in range(0x99, 0xa9):
        lengths[op] = 3
    lengths[0xa9] = 2
    for op in range(0xac, 0xb2):
        lengths[op] = 1
    for op in range(0xb2, 0xb9):
        lengths[op] = 3
    lengths[0xb9] = 5
    lengths[0xba] = 5
    lengths[0xbb] = 3
    lengths[0xbc] = 2
    lengths[0xbd] = 3
    lengths[0xbe] = 1
    lengths[0xbf] = 1
    lengths[0xc0] = 3
    lengths[0xc1] = 3
    lengths[0xc2] = 1
    lengths[0xc3] = 1
    lengths[0xc5] = 4
    lengths[0xc6] = 3
    lengths[0xc7] = 3
    lengths[0xc8] = 5
    lengths[0xc9] = 5
    lengths[0xca] = 1
    lengths[0xfe] = 1
    lengths[0xff] = 1
    return lengths


_LENGTHS = _opcode_lengths()
OP_ATHROW = 0xbf
OP_TABLESWITCH = 0xaa
OP_LOOKUPSWITCH = 0xab
OP_WIDE = 0xc4
OP_IINC = 0x84


def opcodes(code: bytes) -> List[Tuple[int, int]]:
    """(offset, opcode) for every instruction of a Code attribute; handles tableswitch, lookupswitch and wide.
    Raises ValueError for an unknown opcode or truncated code."""
    out: List[Tuple[int, int]] = []
    pc = 0
    n = len(code)
    while pc < n:
        op = code[pc]
        out.append((pc, op))
        if op == OP_TABLESWITCH:
            base = pc + 1 + ((4 - (pc + 1) % 4) % 4)
            if base + 12 > n:
                raise ValueError('truncated tableswitch')
            low, high = struct.unpack_from('>ii', code, base + 4)
            if high < low:
                raise ValueError('bad tableswitch')
            pc = base + 12 + 4 * (high - low + 1)
        elif op == OP_LOOKUPSWITCH:
            base = pc + 1 + ((4 - (pc + 1) % 4) % 4)
            if base + 8 > n:
                raise ValueError('truncated lookupswitch')
            npairs = struct.unpack_from('>i', code, base + 4)[0]
            if npairs < 0:
                raise ValueError('bad lookupswitch')
            pc = base + 8 + 8 * npairs
        elif op == OP_WIDE:
            if pc + 1 >= n:
                raise ValueError('truncated wide')
            pc += 6 if code[pc + 1] == OP_IINC else 4
        else:
            length = _LENGTHS.get(op)
            if length is None:
                raise ValueError('unknown opcode 0x{:02x} at {}'.format(op, pc))
            pc += length
        if pc > n:
            raise ValueError('truncated code')
    return out


OP_NEW = 0xbb
_INVOKE_OPS = frozenset((0xb6, 0xb7, 0xb8, 0xb9))     # invokevirtual, invokespecial, invokestatic, invokeinterface


def manager_calls(info: ClassInfo) -> Dict[str, int]:
    """Invoke instructions on a Bandana manager type in the class's code, per method name. A manager method that
    the constant pool names but no instruction of the class's code invokes counts once (a class read without code)."""
    counts: Dict[str, int] = {}
    invoked: Set[int] = set()
    for m in info.methods:
        if m.code is None:
            continue
        for pc, op in opcodes(m.code):
            if op not in _INVOKE_OPS or pc + 3 > len(m.code):
                continue
            index = struct.unpack_from('>H', m.code, pc + 1)[0]
            ref = info.pool_methods.get(index)
            if ref is None:
                continue
            invoked.add(index)
            if ref[0] in catalog.MANAGER_TYPES:
                counts[ref[1]] = counts.get(ref[1], 0) + 1
    for index, (owner, name, _) in info.pool_methods.items():
        if owner in catalog.MANAGER_TYPES and index not in invoked:
            counts[name] = max(counts.get(name, 0), 1)
    return dict(sorted(counts.items()))


def init_new_types(info: ClassInfo) -> List[str]:
    """The classes a constructor (<init>) or static initializer (<clinit>) of the class creates with 'new'."""
    out: Set[str] = set()
    for m in info.methods:
        if m.code is None or m.name not in ('<init>', '<clinit>'):
            continue
        for pc, op in opcodes(m.code):
            if op == OP_NEW and pc + 3 <= len(m.code):
                name = info.pool_classes.get(struct.unpack_from('>H', m.code, pc + 1)[0])
                if name and name != info.name:
                    out.add(name)
    return sorted(out)


def created_at_start(classes: Sequence[model.JarClass]) -> Set[str]:
    """Top-level names of the classes that a start-loaded class creates with 'new' in its constructor or static
    initializer, and the classes those create in theirs, transitively. A class created that way is loaded when the
    plugin starts, like the start-loaded class itself."""
    by_name = {c.name: c for c in classes}
    pending = [t for c in classes if c.start_loaded for t in c.init_new_types]
    seen: Set[str] = set()
    while pending:
        name = pending.pop()
        if name in seen:
            continue
        seen.add(name)
        item = by_name.get(name)
        if item is not None:
            pending.extend(item.init_new_types)
    return {name.split('$', 1)[0] for name in seen if name in by_name}


# ----- descriptors and signatures --------------------------------------------------------------------------------

def descriptor_types(descriptor: str) -> List[str]:
    """FQNs named in a field or method descriptor, in order."""
    out: List[str] = []
    i = 0
    n = len(descriptor)
    while i < n:
        ch = descriptor[i]
        if ch == 'L':
            j = descriptor.find(';', i)
            if j < 0:
                break
            out.append(_dotted(descriptor[i + 1:j]))
            i = j + 1
        else:
            i += 1
    return out


class _SigParser:
    def __init__(self, sig: str) -> None:
        self.s = sig
        self.out: List[str] = []

    def ref(self, i: int) -> int:
        s = self.s
        c = s[i]
        if c == 'L':
            j = i + 1
            start = j
            parts: List[str] = []
            slot = len(self.out)
            self.out.append('')
            while True:
                while s[j] not in '<;.':
                    j += 1
                parts.append(s[start:j])
                if s[j] == '<':
                    j = self.args(j)
                if s[j] == '.':
                    j += 1
                    start = j
                    continue
                if s[j] == ';':
                    self.out[slot] = _dotted(parts[0]) + ''.join('$' + p for p in parts[1:])
                    return j + 1
                raise ValueError('bad signature')
        if c == 'T':
            return s.index(';', i) + 1
        if c == '[':
            return self.typ(i + 1)
        raise ValueError('bad signature')

    def typ(self, i: int) -> int:
        if self.s[i] in 'BCDFIJSZV':
            return i + 1
        return self.ref(i)

    def args(self, i: int) -> int:
        i += 1
        while self.s[i] != '>':
            if self.s[i] == '*':
                i += 1
                continue
            if self.s[i] in '+-':
                i += 1
            i = self.typ(i)
        return i + 1

    def type_params(self, i: int) -> int:
        i += 1
        s = self.s
        while s[i] != '>':
            i = s.index(':', i)
            while s[i] == ':':
                i += 1
                if s[i] in 'LT[':
                    i = self.ref(i)
        return i + 1

    def parse(self) -> List[str]:
        s = self.s
        n = len(s)
        i = 0
        if s.startswith('<'):
            i = self.type_params(0)
        if i < n and s[i] == '(':
            i += 1
            while s[i] != ')':
                i = self.typ(i)
            i = self.typ(i + 1)
            while i < n and s[i] == '^':
                i = self.ref(i + 1)
        else:
            while i < n:
                i = self.typ(i)
        return self.out


def signature_types(signature: str) -> List[str]:
    """FQNs named in a generic Signature attribute (class, method or field signature), in order."""
    if not signature:
        return []
    try:
        return _SigParser(signature).parse()
    except (ValueError, IndexError):
        return [_dotted(m) for m in re.findall(r'(?<![\w/$])L([\w/$]+)[;<.]', signature)]


# =====================================================================================================================
# Manifest and jar
# =====================================================================================================================

def parse_manifest(data: bytes) -> Dict[str, str]:
    """Main section of a manifest; continuation lines (a leading space) are joined."""
    text = data.decode('utf-8', errors='replace')
    if text.startswith('﻿'):
        text = text[1:]
    headers: Dict[str, str] = {}
    last: Optional[str] = None
    for line in re.split(r'\r\n|\r|\n', text):
        if not line:
            if headers:
                break
            continue
        if line.startswith(' ') and last is not None:
            headers[last] += line[1:]
            continue
        name, sep, value = line.partition(':')
        if not sep:
            continue
        last = name.strip()
        headers[last] = value[1:] if value.startswith(' ') else value
    return headers


@dataclass
class JarScan:
    facts: model.JarFacts
    classes: List[model.JarClass]
    findings: List[model.Finding]
    incomplete: List[model.Incomplete]
    excluded_counts: Dict[str, Dict[str, int]]
    excluded_classes: List[str] = field(default_factory=list)     # classes a caller exclusion removed
    # entries of the top-level manifest's Import-Package (not written to scan.json)
    import_entries: List[build.ImportEntry] = field(default_factory=list)


def _exclusion_for(exclusions: Sequence[model.Exclusion], class_name: str, entry: str) -> Optional[str]:
    package = class_name.rsplit('.', 1)[0] if '.' in class_name else ''
    for ex in exclusions:
        if ex.source != 'caller':
            continue
        if ex.package and matching.package_excluded(package, ex.package):
            return ex.package
        if ex.path and matching.path_matches(entry, ex.path):
            return ex.path
    return None


def _empty_facts(display_path: str, sha: str) -> model.JarFacts:
    return model.JarFacts(path=display_path, sha256=sha, plugin_key=None, import_package_present=False,
                          bandana_imports=[], dynamic_imports=[], bundle_classpath=[], spring_index={},
                          descriptor_modules={name: 0 for name in build.MODULE_COUNT_ELEMENTS}, descriptor_classes=[],
                          spring_xml_classes=[], rest_packages=[], nested=[])


def read_jar(path: Path, display_path: str, exclusions: Sequence[model.Exclusion]) -> JarScan:
    """Scan a built jar (and the jars nested in it). A file that is not a readable zip gives an incomplete result."""
    try:
        data = Path(path).read_bytes()
    except OSError:
        return JarScan(_empty_facts(display_path, ''), [], [], [model.Incomplete(file=display_path,
                                                                                    reason='unreadable')], {})
    sha = 'sha256:' + hashlib.sha256(data).hexdigest()
    return scan_jar_bytes(data, display_path, exclusions, sha)


def scan_jar_bytes(data: bytes, display_path: str, exclusions: Sequence[model.Exclusion], sha: str = '') -> JarScan:
    if not sha:
        sha = 'sha256:' + hashlib.sha256(data).hexdigest()
    try:
        zf = zipfile.ZipFile(io.BytesIO(data))
    except (zipfile.BadZipFile, OSError, ValueError):
        return JarScan(_empty_facts(display_path, sha), [], [], [model.Incomplete(file=display_path,
                                                                                    reason='bad-zip')], {})
    scanner = _JarScanner(display_path, exclusions)
    with zf:
        scanner.scan_top(zf, sha)
    return scanner.result()


class _JarScanner:
    def __init__(self, display_path: str, exclusions: Sequence[model.Exclusion]) -> None:
        self.display = display_path
        self.exclusions = list(exclusions)
        self.facts = _empty_facts(display_path, '')
        self.classes: List[model.JarClass] = []
        self.infos: Dict[str, ClassInfo] = {}
        self.findings: List[model.Finding] = []
        self.incomplete: List[model.Incomplete] = []
        self.excluded: Dict[str, Dict[str, int]] = {}
        self.excluded_classes: Dict[str, str] = {}      # class name -> exclusion pattern
        self.raw_classes: List[Tuple[str, ClassInfo]] = []   # (entry path, info)
        self.descriptor_text: Optional[str] = None
        self.manifest_entry = display_path + '!/META-INF/MANIFEST.MF'
        self.import_entries: List[build.ImportEntry] = []

    # ----- reading ------------------------------------------------------------------------------------------------

    def scan_top(self, zf: zipfile.ZipFile, sha: str) -> None:
        self.facts.sha256 = sha
        names = zf.namelist()
        headers: Dict[str, str] = {}
        if 'META-INF/MANIFEST.MF' in names:
            headers = parse_manifest(self._read(zf, 'META-INF/MANIFEST.MF', self.display) or b'')
        self.headers = headers
        self.facts.plugin_key = headers.get('Atlassian-Plugin-Key') or None
        self.facts.import_package_present = 'Import-Package' in headers
        self.import_entries = build.parse_import_package(headers.get('Import-Package', ''))
        for entry in self.import_entries:
            if catalog.is_bandana_name(entry.pattern.lstrip('!')):
                resolution = 'optional' if entry.directives.get('resolution', '').lower() == 'optional' \
                    else 'mandatory'
                self.facts.bandana_imports.append(model.ManifestImport(package=entry.pattern, resolution=resolution,
                                                                       raw=entry.raw))
        for entry in build.parse_import_package(headers.get('DynamicImport-Package', '')):
            pattern = entry.pattern
            if any(build.pattern_matches(pattern, root) for root in catalog.BANDANA_ROOT_PACKAGES) or \
                    catalog.is_bandana_name(pattern.rstrip('*').rstrip('.')):
                self.facts.dynamic_imports.append(entry.raw)
        self.facts.bundle_classpath = [p.strip() for p in headers.get('Bundle-ClassPath', '').split(',') if p.strip()]
        # Spring Scanner index
        for name in sorted(names):
            if name.startswith(SPRING_INDEX_DIR) and not name.endswith('/'):
                text = (self._read(zf, name, self.display) or b'').decode('utf-8', errors='replace')
                lines = [ln.strip() for ln in text.splitlines() if ln.strip() and not ln.strip().startswith('#')]
                self.facts.spring_index[name[len(SPRING_INDEX_DIR):]] = lines
        # descriptor
        if 'atlassian-plugin.xml' in names:
            raw = self._read(zf, 'atlassian-plugin.xml', self.display)
            if raw is not None:
                try:
                    text = raw.decode('utf-8')
                    d = build.parse_descriptor(text, self.display + '!/atlassian-plugin.xml')
                    self.descriptor = d
                    self.facts.descriptor_modules = {name: d.modules.get(name, 0)
                                                     for name in build.MODULE_COUNT_ELEMENTS}
                    self.facts.descriptor_classes = sorted({c for c, _ in d.classes})
                    self.facts.rest_packages = sorted({p for p, _ in d.rest_packages})
                except (ValueError, UnicodeDecodeError):
                    self.incomplete.append(model.Incomplete(file=self.display + '!/atlassian-plugin.xml',
                                                            reason='parse-error'))
                    self.descriptor = None
        else:
            self.descriptor = None
        # Spring XML
        self.spring = []
        locations = build.spring_context_locations(headers.get('Spring-Context'))
        for name in sorted(names):
            if (name.startswith('META-INF/spring/') and name.endswith('.xml')) or \
                    build.is_spring_xml_entry(name, locations):
                raw = self._read(zf, name, self.display)
                if raw is None:
                    continue
                try:
                    sx = build.parse_spring_xml(raw.decode('utf-8'), self.display + '!/' + name)
                except (ValueError, UnicodeDecodeError):
                    self.incomplete.append(model.Incomplete(file=self.display + '!/' + name, reason='parse-error'))
                    continue
                self.spring.append(sx)
        self.facts.spring_xml_classes = sorted({c for sx in self.spring for c, _ in sx.bean_classes})
        # classes, then nested jars
        self.read_classes(zf, self.display, 0)

    def _read(self, zf: zipfile.ZipFile, name: str, owner: str) -> Optional[bytes]:
        try:
            return zf.read(name)
        except (zipfile.BadZipFile, OSError, ValueError, RuntimeError, NotImplementedError, KeyError):
            self.incomplete.append(model.Incomplete(file=owner + '!/' + name, reason='unreadable'))
            return None

    def read_classes(self, zf: zipfile.ZipFile, prefix: str, depth: int) -> None:
        names = sorted(zf.namelist())
        nested_names = set()
        if depth == 0:
            for cp in self.facts.bundle_classpath:
                if cp.endswith('.jar'):
                    nested_names.add(cp.lstrip('/'))
        for name in names:
            if name.endswith('.jar') and (name.startswith(NESTED_LIB_DIR) or name in nested_names):
                nested_names.add(name)
        for name in names:
            if not name.endswith('.class') or name.endswith('/'):
                continue
            base = PurePosixPath(name).name
            if base == 'module-info.class':
                continue
            raw = self._read(zf, name, prefix)
            if raw is None:
                continue
            entry = (prefix + '!/' + name)[len(self.display) + 2:] if prefix != self.display else name
            try:
                info = parse_class(raw)
                for m in info.methods:
                    if m.code is not None:
                        opcodes(m.code)
            except ValueError:
                self.incomplete.append(model.Incomplete(file=prefix + '!/' + name, reason='bad-class-file'))
                continue
            self.raw_classes.append((entry, info))
        if depth >= MAX_NESTING:
            return
        for name in sorted(nested_names):
            if name not in names:
                continue
            raw = self._read(zf, name, prefix)
            if raw is None:
                continue
            nested_display = prefix + '!/' + name
            self.facts.nested.append((nested_display)[len(self.display) + 2:])
            try:
                inner = zipfile.ZipFile(io.BytesIO(raw))
            except (zipfile.BadZipFile, OSError, ValueError):
                self.incomplete.append(model.Incomplete(file=nested_display, reason='bad-zip'))
                continue
            with inner:
                self.read_classes(inner, nested_display, depth + 1)

    # ----- results ------------------------------------------------------------------------------------------------

    def start_loaded_by(self, info: ClassInfo) -> List[str]:
        reasons: List[str] = []
        name = info.name
        for file, lines in sorted(self.facts.spring_index.items()):
            if file == 'imports' or file.startswith('imports'):
                continue
            for line in lines:
                if line.split('#', 1)[0].strip() == name:
                    reasons.append('index:' + file)
                    break
        if name in self.facts.descriptor_classes:
            reasons.append('descriptor')
        if name in self.facts.spring_xml_classes:
            reasons.append('spring-xml')
        for ann in info.annotations:
            if ann in catalog.START_LOADED_ANNOTATIONS:
                reasons.append('annotation:' + ann.rsplit('.', 1)[-1])
        package = name.rsplit('.', 1)[0] if '.' in name else ''
        for pkg in self.facts.rest_packages:
            if package == pkg or package.startswith(pkg + '.'):
                reasons.append('rest-package')
                break
        return reasons

    def finding(self, code: str, entry: str, language: str, facts: Optional[Dict] = None,
                symbol: Optional[str] = None, cls: Optional[model.EnclosingClass] = None,
                snippet: str = '') -> model.Finding:
        assert code in catalog.FINDING_CODES, code
        f = model.Finding(id='', code=code, file=entry, line=0, column=0, snippet=snippet[:SNIPPET_LIMIT],
                          scope='main', language=language, symbol=symbol, enclosing_class=cls, member=None,
                          context=None, key=None, value_type=None, literal_write=None, facts=dict(facts or {}))
        return f

    def result(self) -> JarScan:
        display = self.display
        referenced_packages: Set[str] = set()
        class_findings: List[Tuple[str, model.Finding]] = []     # (class name, finding)
        max_major = (0, '')
        for entry, info in self.raw_classes:
            own_types: List[str] = []
            for m in info.fields + info.methods:
                own_types.extend(descriptor_types(m.descriptor))
                if m.signature:
                    own_types.extend(signature_types(m.signature))
            if info.signature:
                own_types.extend(signature_types(info.signature))
            ref_types: List[str] = []
            for owner, name, desc in info.field_refs:
                ref_types.extend(descriptor_types(desc))
            for owner, name, desc, _ in info.method_refs:
                ref_types.extend(descriptor_types(desc))
            for desc in info.method_types:
                ref_types.extend(descriptor_types(desc))
            member_annotations = [a for m in info.fields + info.methods for a in m.annotations]
            class_refs = sorted({c for c in info.class_refs if c != info.name})
            all_names = set(class_refs) | set(own_types) | set(ref_types) | set(info.annotations) | \
                set(member_annotations)
            bandana_refs = sorted(n for n in all_names if catalog.is_bandana_name(n))
            bandana_strings = sorted({s for s in info.strings
                                      if sources.is_bandana_literal(s) or sources.is_bandana_sql(s)})
            supers = ([info.super_name] if info.super_name else []) + list(info.interfaces)
            implements_bandana = any(catalog.is_bandana_name(s) for s in supers)
            reasons = self.start_loaded_by(info)
            jc = model.JarClass(
                name=info.name, jar=display, entry=entry, major=info.major, annotations=list(info.annotations),
                implements_bandana=implements_bandana, bandana_refs=bandana_refs, bandana_strings=bandana_strings,
                class_refs=class_refs, signature_types=sorted(set(own_types)),
                method_refs=['{}#{}:{}'.format(o, n, d) for o, n, d, _ in info.method_refs],
                athrow_methods=sorted({m.name for m in info.methods if m.code is not None and
                                       any(op == OP_ATHROW for _, op in opcodes(m.code))}),
                start_loaded=bool(reasons), start_loaded_by=reasons, manager_calls=manager_calls(info),
                init_new_types=init_new_types(info))
            for ref in bandana_refs:
                referenced_packages.add(ref.rsplit('.', 1)[0])
            self.classes.append(jc)
            self.infos[info.name] = info
            if info.major > max_major[0]:
                max_major = (info.major, entry)
            ec = model.EnclosingClass(name=info.name, spring_managed=bool(reasons),
                                      implements_bandana=implements_bandana,
                                      upgrade_task=any(s in catalog.UPGRADE_TASK_INTERFACES for s in supers))
            where = display + '!/' + entry
            if bandana_refs:
                class_findings.append((info.name, self.finding('jar.class-ref', where, 'class', {'refs': bandana_refs},
                                                               symbol=info.name, cls=ec)))
                for ref in bandana_refs:
                    if catalog.is_internal_name(ref):
                        class_findings.append((info.name, self.finding('type.internal', where, 'class',
                                                                       {'type': ref}, symbol=ref, cls=ec)))
            if reasons and (bandana_refs or bandana_strings):
                class_findings.append((info.name, self.finding('jar.start-loaded', where, 'class', {'by': reasons},
                                                               symbol=info.name, cls=ec)))
            for value in bandana_strings:
                shown = value[:SNIPPET_LIMIT]
                class_findings.append((info.name, self.finding('jar.string-ref', where, 'class', {'value': shown},
                                                               symbol=info.name, cls=ec)))
                if sources.is_bandana_literal(value):
                    class_findings.append((info.name, self.finding('acquire.reflective', where, 'class',
                                                                   {'literal': value}, symbol=info.name, cls=ec)))
                if sources.is_bandana_sql(value):
                    class_findings.append((info.name, self.finding('sql.bandana', where, 'class', {},
                                                                   symbol=info.name, cls=ec)))
        # manifest findings
        findings: List[model.Finding] = []
        imported = {mi.package for mi in self.facts.bandana_imports}
        unimported = sorted(p for p in referenced_packages if p not in imported and
                            not any(build.pattern_matches(e.pattern, p) for e in self.import_entries))
        manifest = self.manifest_entry
        for mi in self.facts.bandana_imports:
            findings.append(self.finding('jar.import', manifest, 'manifest',
                                         {'package': mi.package, 'resolution': mi.resolution,
                                          'unimported': unimported}, symbol=mi.package, snippet=mi.raw))
        if not self.facts.bandana_imports and unimported:
            findings.append(self.finding('jar.import', manifest, 'manifest',
                                         {'package': None, 'resolution': 'absent', 'unimported': unimported}))
        for raw in self.facts.dynamic_imports:
            findings.append(self.finding('jar.dynamic-import', manifest, 'manifest', {'entry': raw}, snippet=raw))
        findings.append(self.finding('jar.plugin-key', manifest, 'manifest',
                                     {'present': self.facts.plugin_key is not None}))
        if max_major[0] > MAX_JAVA_MAJOR:
            findings.append(self.finding('jar.class-version', display + '!/' + max_major[1], 'class',
                                         {'major': max_major[0]}))
        # generated acquisitions
        for file, lines in sorted(self.facts.spring_index.items()):
            if not file.startswith('imports'):
                continue
            for line in lines:
                name = line.split('#', 1)[0].strip()
                if catalog.is_bandana_name(name):
                    findings.append(self.finding('acquire.generated', display + '!/' + SPRING_INDEX_DIR + file,
                                                 'manifest', {'source': 'spring-index'}, symbol=name,
                                                 snippet=line))
        for mi in self.facts.bandana_imports:
            if not any(p == mi.package or p.startswith(mi.package + '.') for p in referenced_packages):
                findings.append(self.finding('acquire.generated', manifest, 'manifest',
                                             {'source': 'import-package'}, symbol=mi.package, snippet=mi.raw))
        # exclusions
        kept_classes = []
        for jc in self.classes:
            pattern = _exclusion_for(self.exclusions, jc.name, jc.entry)
            if pattern is not None:
                self.excluded_classes[jc.name] = pattern
                self.excluded.setdefault(pattern, {})
            else:
                kept_classes.append(jc)
        for name, f in class_findings:
            pattern = self.excluded_classes.get(name)
            if pattern is not None:
                counts = self.excluded.setdefault(pattern, {})
                counts[f.code] = counts.get(f.code, 0) + 1
            else:
                findings.append(f)
        self.facts.path = display
        return JarScan(facts=self.facts, classes=kept_classes, findings=findings, incomplete=self.incomplete,
                       excluded_counts=self.excluded, excluded_classes=sorted(self.excluded_classes),
                       import_entries=list(self.import_entries))
