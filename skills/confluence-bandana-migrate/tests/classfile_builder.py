"""Builds minimal valid class files and jars at test run time, so that no binary fixture is checked in.

Class files carry a constant pool (Utf8, Class, String, NameAndType, Fieldref, Methodref, InterfaceMethodref),
interfaces, fields and methods with Signature and RuntimeVisibleAnnotations attributes, and Code attributes built
from a small instruction list. They are meant to be parsed, not run: there is no StackMapTable.
"""

from __future__ import annotations

import io
import struct
import zipfile
from pathlib import Path
from typing import Dict, List, Mapping, Optional, Sequence, Tuple, Union

ACC_PUBLIC = 0x0001
ACC_PRIVATE = 0x0002
ACC_STATIC = 0x0008
ACC_FINAL = 0x0010
ACC_SUPER = 0x0020
ACC_INTERFACE = 0x0200
ACC_ABSTRACT = 0x0400

_SIMPLE_OPS = {
    'nop': 0x00, 'aconst_null': 0x01, 'iconst_0': 0x03, 'iconst_1': 0x04, 'aload_0': 0x2a, 'aload_1': 0x2b,
    'aload_2': 0x2c, 'astore_1': 0x4c, 'astore_2': 0x4d, 'pop': 0x57, 'dup': 0x59, 'swap': 0x5f, 'ireturn': 0xac,
    'areturn': 0xb0, 'return': 0xb1, 'arraylength': 0xbe, 'athrow': 0xbf,
}
_FIELD_OPS = {'getstatic': 0xb2, 'putstatic': 0xb3, 'getfield': 0xb4, 'putfield': 0xb5}
_METHOD_OPS = {'invokevirtual': 0xb6, 'invokespecial': 0xb7, 'invokestatic': 0xb8}
_CLASS_OPS = {'new': 0xbb, 'anewarray': 0xbd, 'checkcast': 0xc0, 'instanceof': 0xc1}
DATE_TIME = (1980, 1, 1, 0, 0, 0)


def mutf8(value: str) -> bytes:
    """Modified UTF-8 as used by class files: NUL as two bytes, supplementary characters as surrogate pairs."""
    out = bytearray()
    units = value.encode('utf-16-be', errors='surrogatepass')
    for i in range(0, len(units), 2):
        u = (units[i] << 8) | units[i + 1]
        if 0x0001 <= u <= 0x007f:
            out.append(u)
        elif u <= 0x07ff:
            out.append(0xc0 | (u >> 6))
            out.append(0x80 | (u & 0x3f))
        else:
            out.append(0xe0 | (u >> 12))
            out.append(0x80 | ((u >> 6) & 0x3f))
            out.append(0x80 | (u & 0x3f))
    return bytes(out)


def _arg_slots(descriptor: str) -> int:
    """Argument slots of a method descriptor (long and double count twice)."""
    slots = 0
    i = descriptor.index('(') + 1
    while descriptor[i] != ')':
        ch = descriptor[i]
        if ch in 'JD':
            slots += 2
            i += 1
        elif ch == 'L':
            slots += 1
            i = descriptor.index(';', i) + 1
        elif ch == '[':
            while descriptor[i] == '[':
                i += 1
            if descriptor[i] == 'L':
                i = descriptor.index(';', i) + 1
            else:
                i += 1
            slots += 1
        else:
            slots += 1
            i += 1
    return slots


class _Pool:
    def __init__(self) -> None:
        self.entries: List[bytes] = []
        self.index: Dict[Tuple, int] = {}

    def _add(self, key: Tuple, data: bytes) -> int:
        if key in self.index:
            return self.index[key]
        idx = len(self.entries) + 1
        self.entries.append(data)
        self.index[key] = idx
        return idx

    def utf8(self, value: str) -> int:
        raw = mutf8(value)
        return self._add(('utf8', value), struct.pack('>BH', 1, len(raw)) + raw)

    def cls(self, internal: str) -> int:
        name = self.utf8(internal)
        return self._add(('class', internal), struct.pack('>BH', 7, name))

    def string(self, value: str) -> int:
        idx = self.utf8(value)
        return self._add(('string', value), struct.pack('>BH', 8, idx))

    def nat(self, name: str, descriptor: str) -> int:
        n = self.utf8(name)
        d = self.utf8(descriptor)
        return self._add(('nat', name, descriptor), struct.pack('>BHH', 12, n, d))

    def ref(self, tag: int, owner: str, name: str, descriptor: str) -> int:
        c = self.cls(owner)
        nt = self.nat(name, descriptor)
        return self._add(('ref', tag, owner, name, descriptor), struct.pack('>BHH', tag, c, nt))

    def to_bytes(self) -> bytes:
        return struct.pack('>H', len(self.entries) + 1) + b''.join(self.entries)


class ClassFile:
    """A class file under construction. Names are internal form ('com/example/teamboard/BoardSettings')."""

    def __init__(self, name: str, *, super_name: str = 'java/lang/Object', interfaces: Sequence[str] = (),
                 major: int = 65, access: int = ACC_PUBLIC | ACC_SUPER, signature: Optional[str] = None) -> None:
        self.pool = _Pool()
        self.name = name
        self.access = access
        self.major = major
        self.this_index = self.pool.cls(name)
        self.super_index = self.pool.cls(super_name) if super_name else 0
        self.interface_indexes = [self.pool.cls(i) for i in interfaces]
        self.signature = signature
        self.annotations: List[str] = []
        self.fields: List[Tuple[int, str, str, Optional[str], Sequence[str]]] = []
        self.methods: List[Tuple[int, str, str, Optional[str], Sequence[str], Optional[bytes]]] = []

    def annotate(self, descriptor: str) -> 'ClassFile':
        self.annotations.append(descriptor)
        return self

    def field(self, name: str, descriptor: str, *, access: int = ACC_PRIVATE, signature: Optional[str] = None,
              annotations: Sequence[str] = ()) -> 'ClassFile':
        self.fields.append((access, name, descriptor, signature, tuple(annotations)))
        return self

    def method(self, name: str, descriptor: str, *, access: int = ACC_PUBLIC, signature: Optional[str] = None,
               annotations: Sequence[str] = (), code: Optional[Sequence[Tuple]] = None) -> 'ClassFile':
        body = self._assemble(code) if code is not None else None
        self.methods.append((access, name, descriptor, signature, tuple(annotations), body))
        return self

    def class_ref(self, internal_name: str) -> 'ClassFile':
        self.pool.cls(internal_name)
        return self

    def method_ref(self, owner: str, name: str, descriptor: str, *, interface: bool = False) -> 'ClassFile':
        self.pool.ref(11 if interface else 10, owner, name, descriptor)
        return self

    def field_ref(self, owner: str, name: str, descriptor: str) -> 'ClassFile':
        self.pool.ref(9, owner, name, descriptor)
        return self

    def string(self, value: str) -> 'ClassFile':
        self.pool.string(value)
        return self

    # ----- code ---------------------------------------------------------------------------------------------------

    def _assemble(self, code: Sequence[Tuple]) -> bytes:
        out = bytearray()
        for ins in code:
            op = ins[0]
            if op in _SIMPLE_OPS:
                out.append(_SIMPLE_OPS[op])
            elif op in ('ldc', 'ldc_class'):
                idx = self.pool.string(ins[1]) if op == 'ldc' else self.pool.cls(ins[1])
                if idx <= 0xff:
                    out += struct.pack('>BB', 0x12, idx)
                else:
                    out += struct.pack('>BH', 0x13, idx)
            elif op in _CLASS_OPS:
                out += struct.pack('>BH', _CLASS_OPS[op], self.pool.cls(ins[1]))
            elif op in _METHOD_OPS:
                out += struct.pack('>BH', _METHOD_OPS[op], self.pool.ref(10, ins[1], ins[2], ins[3]))
            elif op == 'invokeinterface':
                idx = self.pool.ref(11, ins[1], ins[2], ins[3])
                out += struct.pack('>BHBB', 0xb9, idx, 1 + _arg_slots(ins[3]), 0)
            elif op in _FIELD_OPS:
                out += struct.pack('>BH', _FIELD_OPS[op], self.pool.ref(9, ins[1], ins[2], ins[3]))
            elif op == 'bipush':
                out += struct.pack('>Bb', 0x10, ins[1])
            elif op == 'sipush':
                out += struct.pack('>Bh', 0x11, ins[1])
            elif op == 'goto':
                out += struct.pack('>Bh', 0xa7, ins[1])
            elif op == 'tableswitch':
                low, high = ins[1], ins[2]
                out.append(0xaa)
                while len(out) % 4:
                    out.append(0)
                out += struct.pack('>iii', 0, low, high)
                out += b'\x00\x00\x00\x00' * (high - low + 1)
            elif op == 'lookupswitch':
                npairs = ins[1]
                out.append(0xab)
                while len(out) % 4:
                    out.append(0)
                out += struct.pack('>ii', 0, npairs)
                for k in range(npairs):
                    out += struct.pack('>ii', k, 0)
            elif op == 'wide_iinc':
                out += struct.pack('>BBHh', 0xc4, 0x84, ins[1], ins[2])
            else:
                raise ValueError('unsupported instruction {!r}'.format(op))
        return bytes(out)

    # ----- output -------------------------------------------------------------------------------------------------

    def _annotations_attr(self, descriptors: Sequence[str]) -> bytes:
        body = struct.pack('>H', len(descriptors))
        for d in descriptors:
            body += struct.pack('>HH', self.pool.utf8(d), 0)
        return struct.pack('>HI', self.pool.utf8('RuntimeVisibleAnnotations'), len(body)) + body

    def _signature_attr(self, signature: str) -> bytes:
        return struct.pack('>HIH', self.pool.utf8('Signature'), 2, self.pool.utf8(signature))

    def _code_attr(self, code: bytes) -> bytes:
        body = struct.pack('>HHI', 16, 16, len(code)) + code + struct.pack('>HH', 0, 0)
        return struct.pack('>HI', self.pool.utf8('Code'), len(body)) + body

    def to_bytes(self) -> bytes:
        members = []
        for access, name, desc, sig, anns in self.fields:
            attrs = []
            if sig:
                attrs.append(self._signature_attr(sig))
            if anns:
                attrs.append(self._annotations_attr(anns))
            members.append(('f', struct.pack('>HHHH', access, self.pool.utf8(name), self.pool.utf8(desc), len(attrs))
                            + b''.join(attrs)))
        for access, name, desc, sig, anns, code in self.methods:
            attrs = []
            if code is not None:
                attrs.append(self._code_attr(code))
            if sig:
                attrs.append(self._signature_attr(sig))
            if anns:
                attrs.append(self._annotations_attr(anns))
            members.append(('m', struct.pack('>HHHH', access, self.pool.utf8(name), self.pool.utf8(desc), len(attrs))
                            + b''.join(attrs)))
        class_attrs = []
        if self.signature:
            class_attrs.append(self._signature_attr(self.signature))
        if self.annotations:
            class_attrs.append(self._annotations_attr(self.annotations))
        fields = [b for kind, b in members if kind == 'f']
        methods = [b for kind, b in members if kind == 'm']
        out = bytearray(b'\xca\xfe\xba\xbe')
        out += struct.pack('>HH', 0, self.major)
        out += self.pool.to_bytes()
        out += struct.pack('>HHH', self.access, self.this_index, self.super_index)
        out += struct.pack('>H', len(self.interface_indexes))
        for idx in self.interface_indexes:
            out += struct.pack('>H', idx)
        out += struct.pack('>H', len(fields)) + b''.join(fields)
        out += struct.pack('>H', len(methods)) + b''.join(methods)
        out += struct.pack('>H', len(class_attrs)) + b''.join(class_attrs)
        return bytes(out)


def _wrap(line: str) -> List[str]:
    """Split a manifest line into pieces of at most 72 bytes; continuation pieces start with one space."""
    pieces: List[str] = []
    current = ''
    size = 0
    limit = 72
    for ch in line:
        n = len(ch.encode('utf-8'))
        if size + n > limit:
            pieces.append(current)
            current = ' '
            size = 1
        current += ch
        size += n
    pieces.append(current)
    return pieces


def manifest_text(headers: Mapping[str, str]) -> str:
    """Manifest text: 'Manifest-Version: 1.0' first, lines wrapped at 72 bytes, CRLF line endings."""
    lines = ['Manifest-Version: 1.0']
    for name, value in headers.items():
        if name == 'Manifest-Version':
            continue
        lines.append('{}: {}'.format(name, value))
    out = []
    for line in lines:
        out.extend(_wrap(line))
    return '\r\n'.join(out) + '\r\n\r\n'


def spring_index(component: Sequence[str] = (), imports: Sequence[str] = (),
                 exports: Sequence[str] = ()) -> Dict[str, str]:
    """Spring Scanner index files: 'META-INF/plugin-components/<file>' -> text."""
    out = {}
    for name, lines in (('component', component), ('imports', imports), ('exports', exports)):
        if lines:
            out['META-INF/plugin-components/' + name] = '\n'.join(lines) + '\n'
    return out


EntryValue = Union[bytes, str, ClassFile]


def make_jar_bytes(entries: Mapping[str, EntryValue], *,
                   manifest: Optional[Union[Mapping[str, str], str]] = None) -> bytes:
    """A jar as bytes. ClassFile values are serialised, str values are UTF-8, the manifest goes first."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w', zipfile.ZIP_DEFLATED) as zf:
        if manifest is not None:
            text = manifest if isinstance(manifest, str) else manifest_text(manifest)
            zf.writestr(zipfile.ZipInfo('META-INF/MANIFEST.MF', DATE_TIME), text.encode('utf-8'))
        for name, value in entries.items():
            if isinstance(value, ClassFile):
                data = value.to_bytes()
            elif isinstance(value, str):
                data = value.encode('utf-8')
            else:
                data = bytes(value)
            info = zipfile.ZipInfo(name, DATE_TIME)
            info.compress_type = zipfile.ZIP_STORED if name.endswith('.jar') else zipfile.ZIP_DEFLATED
            zf.writestr(info, data)
    return buf.getvalue()


def make_jar(path: Path, entries: Mapping[str, EntryValue], *,
             manifest: Optional[Union[Mapping[str, str], str]] = None) -> Path:
    """Write a jar. A bytes value under META-INF/lib/ is a nested jar (build it with make_jar_bytes)."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(make_jar_bytes(entries, manifest=manifest))
    return path
