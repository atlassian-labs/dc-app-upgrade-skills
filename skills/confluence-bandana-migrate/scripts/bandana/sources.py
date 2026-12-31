"""Source scanning: a lexer for JVM languages and the Bandana facts found in Java, Kotlin, Groovy and Scala files.

Comments are dropped by the lexer, so a name that appears only in a comment is never a finding. String and character
literals are kept as tokens and collected separately.

Java files are parsed into classes, members, local variables and calls. A call such as
``bandanaManager.getValue(context, key)`` is matched on the resolved type of its receiver, and its context, key and
value type are extracted from the arguments: through ``static final String`` constants in any scanned file, through
local variables and fields with a single value, and through small helper methods of the app (a helper whose parameter
is passed to the Bandana call is followed to each of its callers in the scanned sources).

Kotlin, Groovy and Scala files are scanned lexically: imports, type references, annotations and string literals only,
never call or argument facts (``SourceFile.lexical_only``).
"""

from __future__ import annotations

import bisect
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, Iterator, List, Mapping, Optional, Sequence, Set, Tuple

from bandana import catalog, model

LANGUAGES = {'.java': 'java', '.kt': 'kotlin', '.kts': 'kotlin', '.groovy': 'groovy', '.scala': 'scala'}
LEXICAL_LANGUAGES = ('kotlin', 'groovy', 'scala')
SNIPPET_LIMIT = 120
_MAX_FRAMES = 4
_MAX_DEPTH = 8


# =====================================================================================================================
# Public data classes
# =====================================================================================================================

@dataclass
class Token:
    kind: str                 # 'ident' | 'string' | 'char' | 'number' | 'op'
    text: str                 # source text
    value: str                # decoded value of a string or char literal; the text otherwise
    line: int
    column: int
    start: int
    end: int
    template: bool = False    # a string with interpolation (Kotlin, Groovy, Scala)


@dataclass
class CallSite:
    line: int
    column: int
    receiver: str
    receiver_type: Optional[str]
    method: str
    args: List[str]
    enclosing_class: str
    enclosing_member: Optional[str]
    cast_type: Optional[str]
    target_type: Optional[str]
    snippet: str


@dataclass
class Literal:
    line: int
    column: int
    value: str
    enclosing_class: Optional[str]


@dataclass
class SourceFile:
    path: str
    language: str
    scope: str
    package: str
    imports: List[str]
    classes: List[model.SourceClass]
    calls: List[CallSite]
    literals: List[Literal]
    constants: Dict[str, str]
    lexical_only: bool


# =====================================================================================================================
# Lexer
# =====================================================================================================================

_OPS = ('...', '->', '::', '==', '!=', '<=', '>=', '&&', '||', '++', '--', '+=', '-=', '*=', '/=', '%=', '&=', '|=',
        '^=', '?.', '?:', '!!', '=>')
_ESCAPES = {'n': '\n', 't': '\t', 'b': '\b', 'r': '\r', 'f': '\f', 's': ' ', '"': '"', "'": "'", '\\': '\\',
            '$': '$', '0': '\0'}
_NUMBER = re.compile(
    r'(?:0[xX][0-9a-fA-F_]+|0[bB][01_]+|\d[\d_]*(?:\.\d[\d_]*)?(?:[eE][+-]?\d+)?|\.\d[\d_]*(?:[eE][+-]?\d+)?)'
    r'[lLfFdD]?')


def _is_ident_start(ch: str) -> bool:
    return ch.isalpha() or ch in '_$'


def _is_ident_part(ch: str) -> bool:
    return ch.isalnum() or ch in '_$'


def _unescape(raw: str) -> str:
    out: List[str] = []
    i = 0
    n = len(raw)
    while i < n:
        ch = raw[i]
        if ch != '\\' or i + 1 >= n:
            out.append(ch)
            i += 1
            continue
        nxt = raw[i + 1]
        if nxt == 'u':
            j = i + 1
            while j < n and raw[j] == 'u':
                j += 1
            digits = raw[j:j + 4]
            if len(digits) == 4 and all(c in '0123456789abcdefABCDEF' for c in digits):
                out.append(chr(int(digits, 16)))
                i = j + 4
                continue
            out.append(ch)
            i += 1
            continue
        if nxt in '01234567':
            j = i + 1
            limit = 3 if nxt in '0123' else 2
            while j < n and j - (i + 1) < limit and raw[j] in '01234567':
                j += 1
            out.append(chr(int(raw[i + 1:j], 8)))
            i = j
            continue
        if nxt == '\n':
            i += 2
            continue
        out.append(_ESCAPES.get(nxt, nxt))
        i += 2
    return ''.join(out)


class _Lexer:
    def __init__(self, text: str, language: str) -> None:
        self.text = text
        self.language = language
        self.n = len(text)
        self.line_starts = [0]
        for k, ch in enumerate(text):
            if ch == '\n':
                self.line_starts.append(k + 1)

    def position(self, offset: int) -> Tuple[int, int]:
        line = bisect.bisect_right(self.line_starts, offset)
        return line, offset - self.line_starts[line - 1] + 1

    def _skip_block_comment(self, i: int) -> int:
        nested = self.language in ('kotlin', 'scala')
        depth = 1
        j = i + 2
        while j < self.n:
            if nested and self.text.startswith('/*', j):
                depth += 1
                j += 2
                continue
            if self.text.startswith('*/', j):
                depth -= 1
                j += 2
                if depth == 0:
                    return j
                continue
            j += 1
        raise ValueError('unterminated comment at offset {}'.format(i))

    def _skip_template(self, j: int) -> int:
        """Skip the expression of '${' ... '}' starting after the brace; returns the offset after the closing brace."""
        depth = 1
        while j < self.n:
            ch = self.text[j]
            if ch in '"\'':
                j = self._string(j, ch)[0]
                continue
            if self.text.startswith('//', j):
                k = self.text.find('\n', j)
                j = self.n if k < 0 else k
                continue
            if self.text.startswith('/*', j):
                j = self._skip_block_comment(j)
                continue
            if ch == '{':
                depth += 1
            elif ch == '}':
                depth -= 1
                if depth == 0:
                    return j + 1
            j += 1
        raise ValueError('unterminated string template')

    def _string(self, i: int, quote: str) -> Tuple[int, str, bool]:
        """Lex a string starting at i with the given quote character. Returns (end, value, template)."""
        text = self.text
        lang = self.language
        interpolating = lang in ('kotlin', 'groovy', 'scala') and quote == '"'
        triple = text.startswith(quote * 3, i)
        if triple:
            j = i + 3
            while True:
                k = text.find(quote * 3, j)
                if k < 0:
                    raise ValueError('unterminated text block at offset {}'.format(i))
                backslashes = 0
                b = k - 1
                while b >= i + 3 and text[b] == '\\' and lang in ('java', 'groovy'):
                    backslashes += 1
                    b -= 1
                if backslashes % 2 == 1:
                    j = k + 1
                    continue
                if interpolating:
                    seg = text[j:k]
                    t = seg.find('${')
                    if t >= 0:
                        j = self._skip_template(j + t + 2)
                        continue
                while text.startswith(quote, k + 3):
                    k += 1
                break
            raw = text[i + 3:k]
            end = k + 3
            if lang == 'java':
                nl = raw.find('\n')
                raw = raw[nl + 1:] if nl >= 0 else raw
            value = _unescape(raw) if lang in ('java', 'groovy') else raw
            template = interpolating and '$' in raw
            return end, value, template
        j = i + 1
        template = False
        while j < self.n:
            ch = text[j]
            if ch == '\\':
                j += 2
                continue
            if ch == quote:
                break
            if ch == '\n' and lang != 'groovy':
                raise ValueError('unterminated string at offset {}'.format(i))
            if interpolating and ch == '$' and j + 1 < self.n:
                if text[j + 1] == '{':
                    template = True
                    j = self._skip_template(j + 2)
                    continue
                if _is_ident_start(text[j + 1]):
                    template = True
            j += 1
        if j >= self.n:
            raise ValueError('unterminated string at offset {}'.format(i))
        raw = text[i + 1:j]
        return j + 1, _unescape(raw), template

    def run(self) -> List[Token]:
        text = self.text
        n = self.n
        tokens: List[Token] = []
        i = 0
        if self.language in ('groovy', 'kotlin') and text.startswith('#!'):
            k = text.find('\n')
            i = n if k < 0 else k
        while i < n:
            ch = text[i]
            if ch in ' \t\r\n\f\v﻿':
                i += 1
                continue
            if ch == '/' and i + 1 < n and text[i + 1] == '/':
                k = text.find('\n', i)
                i = n if k < 0 else k
                continue
            if ch == '/' and i + 1 < n and text[i + 1] == '*':
                i = self._skip_block_comment(i)
                continue
            line, column = self.position(i)
            if ch == '"' or (ch == "'" and self.language == 'groovy'):
                end, value, template = self._string(i, ch)
                tokens.append(Token('string', text[i:end], value, line, column, i, end, template))
                i = end
                continue
            if ch == "'":
                if self.language == 'scala' and i + 2 < n and _is_ident_start(text[i + 1]) and text[i + 2] != "'":
                    tokens.append(Token('op', "'", "'", line, column, i, i + 1))
                    i += 1
                    continue
                j = i + 1
                while j < n and text[j] != "'":
                    if text[j] == '\\':
                        j += 1
                    if text[j] == '\n':
                        raise ValueError('unterminated character literal at offset {}'.format(i))
                    j += 1
                if j >= n:
                    raise ValueError('unterminated character literal at offset {}'.format(i))
                tokens.append(Token('char', text[i:j + 1], _unescape(text[i + 1:j]), line, column, i, j + 1))
                i = j + 1
                continue
            if ch == '`' and self.language in ('kotlin', 'scala'):
                k = text.find('`', i + 1)
                if k < 0:
                    raise ValueError('unterminated backtick name at offset {}'.format(i))
                tokens.append(Token('ident', text[i:k + 1], text[i + 1:k], line, column, i, k + 1))
                i = k + 1
                continue
            if _is_ident_start(ch):
                j = i + 1
                while j < n and _is_ident_part(text[j]):
                    j += 1
                word = text[i:j]
                tokens.append(Token('ident', word, word, line, column, i, j))
                i = j
                continue
            if ch.isdigit() or (ch == '.' and i + 1 < n and text[i + 1].isdigit()):
                m = _NUMBER.match(text, i)
                end = m.end() if m else i + 1
                tokens.append(Token('number', text[i:end], text[i:end], line, column, i, end))
                i = end
                continue
            for op in _OPS:
                if text.startswith(op, i):
                    tokens.append(Token('op', op, op, line, column, i, i + len(op)))
                    i += len(op)
                    break
            else:
                tokens.append(Token('op', ch, ch, line, column, i, i + 1))
                i += 1
        return tokens


def lex(text: str, language: str) -> List[Token]:
    """Tokens of a JVM-language source. Comments are dropped; string and char literals are kept as tokens.

    Raises ValueError for an unterminated comment, string or character literal.
    """
    return _Lexer(text, language).run()


# =====================================================================================================================
# Shared name tables
# =====================================================================================================================

_JAVA_KEYWORDS = frozenset((
    'abstract', 'assert', 'boolean', 'break', 'byte', 'case', 'catch', 'char', 'class', 'const', 'continue',
    'default', 'do', 'double', 'else', 'enum', 'extends', 'final', 'finally', 'float', 'for', 'goto', 'if',
    'implements', 'import', 'instanceof', 'int', 'interface', 'long', 'native', 'new', 'package', 'private',
    'protected', 'public', 'return', 'short', 'static', 'strictfp', 'super', 'switch', 'synchronized', 'this',
    'throw', 'throws', 'transient', 'try', 'void', 'volatile', 'while', 'true', 'false', 'null',
))
_PRIMITIVES = frozenset(('boolean', 'byte', 'char', 'short', 'int', 'long', 'float', 'double', 'void'))
_MODIFIERS = frozenset(('public', 'protected', 'private', 'static', 'final', 'abstract', 'native', 'synchronized',
                        'transient', 'volatile', 'strictfp', 'default', 'sealed'))
_TYPE_KEYWORDS = frozenset(('class', 'interface', 'enum', 'record'))
_NOT_A_TYPE = _JAVA_KEYWORDS - _PRIMITIVES

_JAVA_LANG = frozenset((
    'String', 'Object', 'Boolean', 'Integer', 'Long', 'Short', 'Byte', 'Character', 'Double', 'Float', 'Number',
    'Iterable', 'Class', 'Enum', 'Exception', 'RuntimeException', 'Error', 'Throwable', 'Thread', 'System', 'Math',
    'StringBuilder', 'StringBuffer', 'CharSequence', 'Comparable', 'Runnable', 'Void', 'Override', 'Deprecated',
    'SuppressWarnings', 'FunctionalInterface', 'SafeVarargs', 'IllegalStateException', 'IllegalArgumentException',
    'UnsupportedOperationException', 'NullPointerException', 'ClassNotFoundException', 'ClassLoader',
    'AutoCloseable', 'Record',
))
_JAVA_UTIL = frozenset((
    'List', 'Map', 'Set', 'Collection', 'ArrayList', 'LinkedList', 'HashMap', 'LinkedHashMap', 'TreeMap',
    'SortedMap', 'NavigableMap', 'HashSet', 'LinkedHashSet', 'TreeSet', 'SortedSet', 'NavigableSet', 'Properties',
    'Optional', 'Objects', 'Collections', 'Arrays', 'Date', 'UUID', 'Iterator', 'Queue', 'Deque', 'Locale',
    'Hashtable', 'Vector', 'Stack', 'EnumMap', 'EnumSet', 'Dictionary',
))

# External names that a wildcard import can bring in and that the scanner cares about.
_KNOWN_EXTERNAL = frozenset(
    set(catalog.BANDANA_FQNS)
    | set(catalog.START_LOADED_ANNOTATIONS)
    | set(catalog.INJECT_ANNOTATIONS)
    | set(catalog.QUALIFIER_ANNOTATIONS)
    | set(catalog.POST_CONSTRUCT_ANNOTATIONS)
    | set(catalog.EVENT_LISTENER_ANNOTATIONS)
    | set(catalog.CONTAINER_MANAGERS)
    | set(catalog.PLUGIN_SETTINGS_FACTORIES)
    | set(catalog.UPGRADE_TASK_INTERFACES)
    | set(catalog.CONTENT_PROPERTY_TYPES)
    | {catalog.COMPONENT_IMPORT, catalog.CONFLUENCE_IMPORT, catalog.COMPONENT_LOCATOR, catalog.SETTINGS_MANAGER,
       catalog.PLUGIN_SETTINGS, catalog.SPACE, 'com.atlassian.confluence.spaces.SpaceManager',
       'com.atlassian.confluence.api.service.content.SpacePropertyService',
       'com.atlassian.activeobjects.external.ActiveObjects', 'org.hibernate.Session',
       'com.atlassian.confluence.setup.xstream.ConfluenceXStreamManager',
       'com.atlassian.sal.api.ApplicationProperties'}
)

_PASS_THROUGH = frozenset(('requireNonNull', 'requireNonNullElse', 'checkNotNull'))
_SECRET = re.compile(r'(?i)(password|secret|token|credential|apikey|licen[cs]e)')
_USER = re.compile(r'(?i)(user|principal)')
_SQL_TABLE = re.compile(r'(?i:\b(?:from|join|into|update|table)\s+)[`"\[]?(?:BANDANA|bandana)\b(?![.\w])')
# A statement starts with its verb ('select ... from BANDANA'); a sentence that only mentions Bandana is not one.
_SQL_STATEMENT = re.compile(r'(?i)^[\s(]*(?:select|insert|update|delete|merge|with|create|alter|drop|truncate)\b')
_SQL_COLUMN = re.compile(r'\b(?:BANDANA(?:ID|CONTEXT|KEY|VALUE)|bandana(?:id|context|key|value))\b')
_BANDANA_NAME_LITERAL = re.compile(
    r'^(?:com[./]atlassian[./](?:bandana|confluence[./]setup[./]bandana|confluence[./]impl[./]bandana))'
    r'(?:[./][A-Za-z_$][\w$]*)*$')
_HQL_RECORD = re.compile(r'\bConfluenceBandanaRecord\b')
_SPACE_TEXT = re.compile(r'(?i)space')


def is_bandana_literal(value: str) -> bool:
    """True for a string naming a Bandana class or package, or the 'bandanaManager' bean name."""
    if value == catalog.BANDANA_MANAGER_BEAN:
        return True
    return bool(_BANDANA_NAME_LITERAL.match(value)) and catalog.is_bandana_name(value.replace('/', '.'))


def is_bandana_sql(value: str) -> bool:
    """True for a string with a BANDANA* column, or an SQL statement (it starts with its verb) with BANDANA as a
    table name."""
    if _SQL_COLUMN.search(value):
        return True
    return bool(_SQL_TABLE.search(value) and _SQL_STATEMENT.search(value))


def _snippet_of(text_lines: Sequence[str], line: int) -> str:
    if 1 <= line <= len(text_lines):
        return text_lines[line - 1].strip()[:SNIPPET_LIMIT]
    return ''


def _mask_strings(snippet: str) -> str:
    """Replace the content of string literals in a snippet, so that a written value never reaches the output.

    Snippets built from ``masked_lines`` are already masked from the tokens; this regex pass is a second guard."""
    return re.sub(r'"(?:[^"\\]|\\.)*"', '"..."', snippet)


def masked_lines(text: str, tokens: Sequence[Token]) -> List[str]:
    """The lines of ``text`` with every string, character and text-block literal replaced by ``"..."``.

    The masking works on the lexer's tokens, not on a pattern, so that a literal that a snippet would cut in two, a
    character literal holding a quote, or a text block never shows its content. Line numbers are kept: a literal that
    spans lines leaves its line breaks after the placeholder."""
    parts: List[str] = []
    last = 0
    for tok in tokens:
        if tok.kind not in ('string', 'char') or tok.start < last:
            continue
        span = text[tok.start:tok.end]
        breaks = len((span + 'x').splitlines()) - 1
        parts.append(text[last:tok.start])
        parts.append(('"..."' if tok.kind == 'string' else "'...'") + '\n' * breaks)
        last = tok.end
    parts.append(text[last:])
    return ''.join(parts).splitlines()


# =====================================================================================================================
# Java structure
# =====================================================================================================================

Range = Tuple[int, int]     # token indices [start, end)


@dataclass
class _Annotation:
    name: str
    fqn: Optional[str]
    args: Optional[Range]
    index: int
    line: int
    column: int

    @property
    def simple(self) -> str:
        return self.name.rsplit('.', 1)[-1]


@dataclass
class _Param:
    name: str
    type_text: str
    annotations: List[_Annotation]
    index: int
    line: int
    column: int


@dataclass
class _Field:
    name: str
    type_text: str
    modifiers: Set[str]
    annotations: List[_Annotation]
    init: Optional[Range]
    index: int
    line: int
    column: int
    cls: '_Class'


@dataclass
class _Method:
    name: str
    params: List[_Param]
    return_type: Optional[str]
    modifiers: Set[str]
    annotations: List[_Annotation]
    body: Optional[Range]
    index: int
    line: int
    column: int
    is_ctor: bool
    type_params: List[str]
    cls: '_Class'
    kind: str = 'method'       # 'method' | 'ctor' | 'init' | 'clinit'
    throws: List[str] = field(default_factory=list)   # the types of the throws clause, as written

    def signature(self) -> str:
        if self.kind == 'clinit':
            return '<clinit>()'
        names = []
        for p in self.params:
            base = re.sub(r'<.*>', '', p.type_text)
            names.append(base.rsplit('.', 1)[-1].replace('...', '[]'))
        name = '<init>' if self.kind in ('ctor', 'init') else self.name
        return '{}({})'.format(name, ','.join(names))


@dataclass
class _Class:
    name: str
    dotted: str                # 'com.example.Outer.Inner'
    fqn: str                   # 'com.example.Outer$Inner'
    kind: str
    annotations: List[_Annotation]
    extends: List[str]
    implements: List[str]
    index: int
    line: int
    column: int
    body: Range
    outer: Optional['_Class']
    type_params: List[str] = field(default_factory=list)
    fields: List[_Field] = field(default_factory=list)
    methods: List[_Method] = field(default_factory=list)
    nested: List['_Class'] = field(default_factory=list)
    anonymous: bool = False
    constant_args: List[Range] = field(default_factory=list)   # arguments of enum constants, scanned like initializers
    modifiers: Set[str] = field(default_factory=set)           # as declared


@dataclass
class _Local:
    name: str
    type_text: Optional[str]   # None for 'var'
    init: Optional[Range]
    index: int
    scope_end: int
    assignments: List[Range] = field(default_factory=list)


@dataclass
class _JCall:
    name: str
    index: int                 # token index of the method name
    open: int
    close: int
    receiver: Optional[Range]
    args: List[Range]
    method: Optional[_Method]
    cls: _Class


@dataclass
class _Import:
    name: str                  # 'a.b.C', 'a.b.*', 'a.b.C.NAME' (static)
    static: bool
    wildcard: bool
    alias: Optional[str]
    line: int
    column: int


class _Unit:
    """One parsed Java file."""

    def __init__(self, sf: SourceFile, text: str, tokens: List[Token]) -> None:
        self.sf = sf
        self.text = text
        self.lines = masked_lines(text, tokens)     # snippet text: literals masked (no stored value in output)
        self.tokens = tokens
        self.match: Dict[int, int] = {}
        self.package = ''
        self.imports: List[_Import] = []
        self.import_range_end = 0
        self.classes: List[_Class] = []        # every class, nested ones included, in source order
        self.locals: Dict[int, List[_Local]] = {}   # id(method) -> locals
        self.calls: List[_JCall] = []
        self.const_exprs: Dict[str, Tuple[_Class, Range]] = {}
        self._compute_matches()

    # ----- token helpers ------------------------------------------------------------------------------------------

    def _compute_matches(self) -> None:
        stack: List[int] = []
        pairs = {')': '(', ']': '[', '}': '{'}
        for k, tok in enumerate(self.tokens):
            if tok.kind != 'op':
                continue
            if tok.text in '([{':
                stack.append(k)
            elif tok.text in ')]}':
                if not stack or self.tokens[stack[-1]].text != pairs[tok.text]:
                    raise ValueError('unbalanced {!r} at line {}'.format(tok.text, tok.line))
                o = stack.pop()
                self.match[o] = k
                self.match[k] = o
        if stack:
            raise ValueError('unbalanced {!r} at line {}'.format(self.tokens[stack[-1]].text,
                                                                  self.tokens[stack[-1]].line))

    def t(self, k: int) -> str:
        if 0 <= k < len(self.tokens):
            return self.tokens[k].text
        return ''

    def is_ident(self, k: int) -> bool:
        return 0 <= k < len(self.tokens) and self.tokens[k].kind == 'ident'

    def text_of(self, a: int, b: int) -> str:
        """Source text of tokens [a, b) with comments and runs of whitespace replaced by one space."""
        if a >= b:
            return ''
        parts = [self.tokens[a].text]
        for k in range(a + 1, b):
            if self.tokens[k].start > self.tokens[k - 1].end:
                parts.append(' ')
            parts.append(self.tokens[k].text)
        return ''.join(parts)

    def compact(self, a: int, b: int) -> str:
        return ''.join(self.tokens[k].text if self.tokens[k].text not in ('extends', 'super')
                       else ' ' + self.tokens[k].text + ' ' for k in range(a, b))

    def snippet(self, line: int) -> str:
        return _snippet_of(self.lines, line)

    def skip_angles(self, k: int) -> Optional[int]:
        """Index of the '>' closing the '<' at k when the bracketed tokens look like type arguments."""
        depth = 0
        j = k
        n = len(self.tokens)
        while j < n:
            tx = self.tokens[j].text
            kind = self.tokens[j].kind
            if tx == '<':
                depth += 1
            elif tx == '>':
                depth -= 1
                if depth == 0:
                    return j
            elif kind == 'ident' or tx in ('.', ',', '?', '&', '@'):
                pass
            elif tx == '[' and self.t(j + 1) == ']':
                j += 1
            elif tx == '(' and self.tokens[j - 1].kind == 'ident' and self.t(j - 2) == '@':
                j = self.match.get(j, j)
            else:
                return None
            j += 1
        return None

    def split_commas(self, a: int, b: int) -> List[Range]:
        """Top-level comma-separated parts of [a, b)."""
        parts: List[Range] = []
        start = a
        k = a
        while k < b:
            tx = self.tokens[k].text
            kind = self.tokens[k].kind
            if kind == 'op' and tx in '([{':
                k = self.match[k] + 1
                continue
            if kind == 'op' and tx == '<' and k > a and (self.t(k - 1) == '.' or (
                    self.is_ident(k - 1) and self.t(k - 1)[:1].isupper())):
                close = self.skip_angles(k)
                if close is not None and close < b:
                    k = close + 1
                    continue
            if kind == 'op' and tx == ',':
                parts.append((start, k))
                start = k + 1
            k += 1
        if start < b or parts:
            parts.append((start, b))
        return [p for p in parts if p[0] < p[1]]

    def parse_annotation(self, k: int) -> Tuple[Optional[_Annotation], int]:
        """Annotation at k ('@'); returns (annotation, next index)."""
        if self.t(k) != '@' or not self.is_ident(k + 1) or self.t(k + 1) == 'interface':
            return None, k
        tok = self.tokens[k]
        j = k + 1
        parts = [self.t(j)]
        j += 1
        while self.t(j) == '.' and self.is_ident(j + 1):
            parts.append(self.t(j + 1))
            j += 2
        args = None
        if self.t(j) == '(':
            args = (j + 1, self.match[j])
            j = self.match[j] + 1
        return _Annotation('.'.join(parts), None, args, k, tok.line, tok.column), j

    def parse_type(self, k: int, *, allow_var: bool = False) -> Optional[Tuple[str, int]]:
        """A type starting at k: returns (compact text, next index) or None."""
        j = k
        while self.t(j) == '@':
            _, j2 = self.parse_annotation(j)
            if j2 == j:
                return None
            j = j2
        if not self.is_ident(j):
            return None
        word = self.t(j)
        if word in _NOT_A_TYPE and not (allow_var and word == 'var'):
            return None
        start = j
        j += 1
        while True:
            if self.t(j) == '<':
                close = self.skip_angles(j)
                if close is None:
                    break
                j = close + 1
            if self.t(j) == '.' and self.is_ident(j + 1) and self.t(j + 1) not in _NOT_A_TYPE:
                j += 2
                continue
            break
        while self.t(j) == '[' and self.t(j + 1) == ']':
            j += 2
        if self.t(j) == '...':
            j += 1
        text = self.compact(start, j)
        text = re.sub(r'@[\w.]+(\([^)]*\))?', '', text)
        return text, j


def _parse_java(unit: _Unit) -> None:
    toks = unit.tokens
    n = len(toks)
    k = 0
    # package (annotations may precede it in package-info files)
    while unit.t(k) == '@':
        _, k2 = unit.parse_annotation(k)
        if k2 == k:
            break
        k = k2
    if unit.t(k) == 'package':
        j = k + 1
        parts = []
        while j < n and unit.t(j) != ';':
            parts.append(unit.t(j))
            j += 1
        unit.package = ''.join(parts)
        k = j + 1
    else:
        k = 0
    while unit.t(k) == 'import' or unit.t(k) == ';':
        if unit.t(k) == ';':
            k += 1
            continue
        tok = toks[k]
        j = k + 1
        static = False
        if unit.t(j) == 'static':
            static = True
            j += 1
        parts = []
        while j < n and unit.t(j) != ';':
            parts.append(unit.t(j))
            j += 1
        name = ''.join(parts)
        unit.imports.append(_Import(name, static, name.endswith('.*'), None, tok.line, tok.column))
        k = j + 1
    unit.import_range_end = k
    _parse_type_decls(unit, k, n, None)
    for cls in unit.classes:
        for member in cls.methods:
            if member.body is not None:
                _scan_body(unit, cls, member, member.body)
        for fld in cls.fields:
            if fld.init is not None:
                _scan_body(unit, cls, None, fld.init)
        for rng in cls.constant_args:
            _scan_body(unit, cls, None, rng)


def _parse_type_decls(unit: _Unit, a: int, b: int, outer: Optional[_Class]) -> None:
    """Top-level (or nested) type declarations in [a, b). Anything else is skipped."""
    k = a
    while k < b:
        annotations: List[_Annotation] = []
        modifiers: Set[str] = set()
        j = k
        while j < b:
            if unit.t(j) == '@' and unit.t(j + 1) != 'interface':
                ann, j2 = unit.parse_annotation(j)
                if ann is None:
                    break
                annotations.append(ann)
                j = j2
            elif unit.t(j) in _MODIFIERS or (unit.t(j) == 'non' and unit.t(j + 1) == '-'):
                if unit.t(j) == 'non':
                    j += 3
                else:
                    modifiers.add(unit.t(j))
                    j += 1
            else:
                break
        if unit.t(j) in _TYPE_KEYWORDS and unit.is_ident(j + 1) or (unit.t(j) == '@' and unit.t(j + 1) == 'interface'):
            end = _parse_class(unit, j, annotations, outer, modifiers)
            k = end
            continue
        if unit.t(j) == '{':
            k = unit.match[j] + 1
            continue
        k = j + 1


def _parse_class(unit: _Unit, k: int, annotations: List[_Annotation], outer: Optional[_Class],
                 modifiers: Optional[Set[str]] = None) -> int:
    """Class declaration at k (the keyword), with the modifiers written before it. Returns the index after its
    body."""
    if unit.t(k) == '@':
        kind = 'interface'
        k += 1
    else:
        kind = unit.t(k)
    tok = unit.tokens[k + 1]
    name = tok.text
    j = k + 2
    type_params: List[str] = []
    if unit.t(j) == '<':
        close = unit.skip_angles(j)
        if close is not None:
            type_params = _type_param_names(unit, j + 1, close)
            j = close + 1
    record_params: List[_Param] = []
    if kind == 'record' and unit.t(j) == '(':
        record_params = _parse_params(unit, j + 1, unit.match[j])
        j = unit.match[j] + 1
    extends: List[str] = []
    implements: List[str] = []
    while j < len(unit.tokens) and unit.t(j) != '{':
        word = unit.t(j)
        if word in ('extends', 'implements', 'permits'):
            target = extends if word == 'extends' else implements if word == 'implements' else None
            j += 1
            while True:
                parsed = unit.parse_type(j)
                if parsed is None:
                    break
                if target is not None:
                    target.append(parsed[0])
                j = parsed[1]
                if unit.t(j) == ',':
                    j += 1
                    continue
                break
            continue
        j += 1
    if unit.t(j) != '{':
        return j
    if kind == 'interface':
        implements = extends + implements
        extends = []
    if outer is None:
        dotted = (unit.package + '.' + name) if unit.package else name
        fqn = dotted
    else:
        dotted = outer.dotted + '.' + name
        fqn = outer.fqn + '$' + name
    cls = _Class(name, dotted, fqn, kind, annotations, extends, implements, k, tok.line, tok.column,
                 (j + 1, unit.match[j]), outer, type_params, modifiers=set(modifiers or ()))
    unit.classes.append(cls)
    if outer is not None:
        outer.nested.append(cls)
    for p in record_params:
        cls.fields.append(_Field(p.name, p.type_text, {'private', 'final'}, p.annotations, None, p.index, p.line,
                                 p.column, cls))
    _parse_members(unit, cls)
    return unit.match[j] + 1


def _type_param_names(unit: _Unit, a: int, b: int) -> List[str]:
    names = []
    for part in unit.split_commas(a, b):
        k = part[0]
        while unit.t(k) == '@':
            _, k = unit.parse_annotation(k)
        if unit.is_ident(k):
            names.append(unit.t(k))
    return names


def _parse_params(unit: _Unit, a: int, b: int) -> List[_Param]:
    params: List[_Param] = []
    for start, end in unit.split_commas(a, b):
        annotations: List[_Annotation] = []
        k = start
        while k < end:
            if unit.t(k) == '@':
                ann, k2 = unit.parse_annotation(k)
                if ann is None:
                    break
                annotations.append(ann)
                k = k2
            elif unit.t(k) == 'final':
                k += 1
            else:
                break
        parsed = unit.parse_type(k)
        if parsed is None:
            continue
        type_text, k = parsed
        if unit.t(k) == 'this':
            continue
        if not unit.is_ident(k):
            continue
        tok = unit.tokens[k]
        params.append(_Param(tok.text, type_text, annotations, k, tok.line, tok.column))
    return params


def _throws_clause(unit: _Unit, a: int, b: int) -> List[str]:
    """The types of a ``throws`` clause in the tokens [a, b) after a parameter list, as written; [] without one."""
    k = a
    while k < b and unit.t(k) != 'throws':
        k += 1
    out: List[str] = []
    k += 1
    while k < b:
        while unit.t(k) == '@':
            ann, k2 = unit.parse_annotation(k)
            if ann is None or k2 == k:
                break
            k = k2
        parsed = unit.parse_type(k)
        if parsed is None:
            break
        out.append(parsed[0])
        k = parsed[1]
        if unit.t(k) != ',':
            break
        k += 1
    return out


def _skip_to_member_end(unit: _Unit, k: int, b: int) -> int:
    while k < b:
        tx = unit.t(k)
        if tx == ';':
            return k + 1
        if tx == '{':
            return unit.match[k] + 1
        if tx in ('(', '['):
            k = unit.match[k] + 1
            continue
        k += 1
    return b


def _declarator_end(unit: _Unit, k: int, b: int) -> int:
    """End of a field initializer starting at k: the next top-level ',' or ';'."""
    while k < b:
        tx = unit.t(k)
        kind = unit.tokens[k].kind
        if kind == 'op' and tx in '([{':
            k = unit.match[k] + 1
            continue
        if kind == 'op' and tx == '<' and (unit.t(k - 1) == '.' or (unit.is_ident(k - 1)
                                                                     and unit.t(k - 1)[:1].isupper())):
            close = unit.skip_angles(k)
            if close is not None and close < b:
                k = close + 1
                continue
        if kind == 'op' and tx in (',', ';'):
            return k
        k += 1
    return b


def _parse_members(unit: _Unit, cls: _Class) -> None:
    a, b = cls.body
    k = a
    if cls.kind == 'enum':
        while k < b:
            while unit.t(k) == '@':
                _, k2 = unit.parse_annotation(k)
                if k2 == k:
                    break
                k = k2
            if unit.is_ident(k):
                k += 1
                if unit.t(k) == '(':
                    if unit.match[k] > k + 1:
                        cls.constant_args.append((k + 1, unit.match[k]))
                    k = unit.match[k] + 1
                if unit.t(k) == '{':
                    # an enum constant body is an anonymous class body: its members are read as members of the
                    # enum, as the calls of an anonymous class in a method body belong to that method's class
                    _parse_member_range(unit, cls, k + 1, unit.match[k])
                    k = unit.match[k] + 1
            if unit.t(k) == ',':
                k += 1
                continue
            if unit.t(k) == ';':
                k += 1
            break
    _parse_member_range(unit, cls, k, b)


def _parse_member_range(unit: _Unit, cls: _Class, k: int, b: int) -> None:
    """Fields, methods, initializers and nested types of ``cls`` in the token range [k, b)."""
    while k < b:
        tx = unit.t(k)
        if tx == ';':
            k += 1
            continue
        annotations: List[_Annotation] = []
        modifiers: Set[str] = set()
        while k < b:
            if unit.t(k) == '@' and unit.t(k + 1) != 'interface':
                ann, k2 = unit.parse_annotation(k)
                if ann is None:
                    break
                annotations.append(ann)
                k = k2
            elif unit.t(k) in _MODIFIERS:
                modifiers.add(unit.t(k))
                k += 1
            elif unit.t(k) == 'non' and unit.t(k + 1) == '-' and unit.t(k + 2) == 'sealed':
                k += 3
            else:
                break
        if k >= b:
            break
        if (unit.t(k) in _TYPE_KEYWORDS and unit.is_ident(k + 1)) or (
                unit.t(k) == '@' and unit.t(k + 1) == 'interface'):
            k = _parse_class(unit, k, annotations, cls, modifiers)
            continue
        if unit.t(k) == '{':
            end = unit.match[k]
            kind = 'clinit' if 'static' in modifiers else 'init'
            tok = unit.tokens[k]
            m = _Method('<clinit>' if kind == 'clinit' else '<init>', [], None, modifiers, annotations,
                        (k + 1, end), k, tok.line, tok.column, False, [], cls, kind)
            cls.methods.append(m)
            k = end + 1
            continue
        type_params: List[str] = []
        if unit.t(k) == '<':
            close = unit.skip_angles(k)
            if close is None:
                k = _skip_to_member_end(unit, k, b)
                continue
            type_params = _type_param_names(unit, k + 1, close)
            k = close + 1
            while unit.t(k) == '@':
                ann, k2 = unit.parse_annotation(k)
                if ann is None:
                    break
                annotations.append(ann)
                k = k2
        # compact canonical constructor of a record: 'Name {'
        if cls.kind == 'record' and unit.t(k) == cls.name and unit.t(k + 1) == '{':
            tok = unit.tokens[k]
            end = unit.match[k + 1]
            cls.methods.append(_Method('<init>', [], None, modifiers, annotations, (k + 2, end), k, tok.line,
                                       tok.column, True, type_params, cls, 'ctor'))
            k = end + 1
            continue
        if unit.t(k) == cls.name and unit.t(k + 1) == '(':
            tok = unit.tokens[k]
            close = unit.match[k + 1]
            params = _parse_params(unit, k + 2, close)
            j = close + 1
            body = None
            while j < b and unit.t(j) not in ('{', ';'):
                j += 1
            thrown = _throws_clause(unit, close + 1, j)
            if unit.t(j) == '{':
                body = (j + 1, unit.match[j])
                j = unit.match[j] + 1
            else:
                j += 1
            cls.methods.append(_Method('<init>', params, None, modifiers, annotations, body, k, tok.line, tok.column,
                                       True, type_params, cls, 'ctor', thrown))
            k = j
            continue
        parsed = unit.parse_type(k)
        if parsed is None:
            k = _skip_to_member_end(unit, k, b)
            continue
        type_text, j = parsed
        if not unit.is_ident(j):
            k = _skip_to_member_end(unit, k, b)
            continue
        if unit.t(j + 1) == '(':
            tok = unit.tokens[j]
            close = unit.match[j + 1]
            params = _parse_params(unit, j + 2, close)
            m_end = close + 1
            body = None
            while m_end < b and unit.t(m_end) not in ('{', ';'):
                if unit.t(m_end) in ('(', '['):
                    m_end = unit.match[m_end]
                m_end += 1
            thrown = _throws_clause(unit, close + 1, m_end)
            if unit.t(m_end) == '{':
                body = (m_end + 1, unit.match[m_end])
                m_end = unit.match[m_end] + 1
            else:
                m_end += 1
            if cls.kind == 'interface' and not ({'default', 'static', 'private'} & modifiers):
                modifiers = modifiers | {'abstract'}
            cls.methods.append(_Method(tok.text, params, type_text, modifiers, annotations, body, j, tok.line,
                                       tok.column, False, type_params, cls, 'method', thrown))
            k = m_end
            continue
        # fields
        if cls.kind == 'interface':
            modifiers = modifiers | {'public', 'static', 'final'}
        while True:
            if not unit.is_ident(j):
                j = _skip_to_member_end(unit, j, b)
                break
            tok = unit.tokens[j]
            name_idx = j
            j += 1
            ftype = type_text
            while unit.t(j) == '[' and unit.t(j + 1) == ']':
                ftype += '[]'
                j += 2
            init = None
            if unit.t(j) == '=':
                end = _declarator_end(unit, j + 1, b)
                init = (j + 1, end)
                j = end
            cls.fields.append(_Field(tok.text, ftype, set(modifiers), annotations, init, name_idx, tok.line,
                                     tok.column, cls))
            if unit.t(j) == ',':
                j += 1
                continue
            j += 1
            break
        k = j


_COMPOUND_ASSIGN = frozenset(('+=', '-=', '++', '--', '*=', '/=', '%=', '&=', '|=', '^='))
_STATEMENT_KEYWORDS = frozenset(('return', 'throw', 'new', 'if', 'else', 'while', 'for', 'do', 'switch', 'case',
                                 'try', 'catch', 'finally', 'break', 'continue', 'assert', 'synchronized', 'yield',
                                 'this', 'super', 'default'))


def _scan_body(unit: _Unit, cls: _Class, method: Optional[_Method], rng: Range) -> None:
    """Locals and calls in a member body or field initializer."""
    a, b = rng
    toks = unit.tokens
    locals_: List[_Local] = unit.locals.setdefault(id(method) if method is not None else -1 - a, [])
    block_stack: List[int] = [b]
    k = a
    while k < b:
        tok = toks[k]
        tx = tok.text
        if tok.kind == 'op':
            if tx == '{':
                block_stack.append(unit.match[k])
            elif tx == '}':
                if len(block_stack) > 1:
                    block_stack.pop()
        prev = unit.t(k - 1) if k > a else '{'
        at_statement = prev in ('{', '}', ';') or k == a or (
            prev == '(' and unit.t(k - 2) in ('for', 'try', 'catch')) or (prev == ':' and method is not None and
                                                                             _after_case_label(unit, k - 1, a))
        if at_statement and method is not None and tok.kind == 'ident' and tx not in _STATEMENT_KEYWORDS:
            _try_local(unit, k, b, block_stack[-1], locals_)
        if tok.kind == 'ident' and unit.t(k + 1) == '(' and tx not in _JAVA_KEYWORDS:
            call = _make_call(unit, k, cls, method)
            if call is not None:
                unit.calls.append(call)
        k += 1
    # assignments of locals
    for loc in locals_:
        j = loc.index + 1
        while j < loc.scope_end and j < b:
            if toks[j].kind == 'ident' and toks[j].text == loc.name and unit.t(j - 1) != '.':
                nxt = unit.t(j + 1)
                if nxt == '=' :
                    end = _statement_end(unit, j + 2, loc.scope_end)
                    loc.assignments.append((j + 2, end))
                elif nxt in _COMPOUND_ASSIGN or unit.t(j - 1) in ('++', '--'):
                    loc.assignments.append((j, j))
            j += 1


def _after_case_label(unit: _Unit, colon: int, a: int) -> bool:
    k = colon - 1
    while k >= a and unit.t(k) not in (';', '{', '}', '?'):
        if unit.t(k) in ('case', 'default'):
            return True
        k -= 1
    return False


def _statement_end(unit: _Unit, k: int, b: int) -> int:
    while k < b:
        tx = unit.t(k)
        if unit.tokens[k].kind == 'op' and tx in '([{':
            k = unit.match[k] + 1
            continue
        if tx in (';', ',', ')') :
            return k
        k += 1
    return b


def _try_local(unit: _Unit, k: int, b: int, scope_end: int, out: List[_Local]) -> bool:
    j = k
    while True:
        if unit.t(j) == 'final':
            j += 1
        elif unit.t(j) == '@':
            ann, j2 = unit.parse_annotation(j)
            if ann is None:
                return False
            j = j2
        else:
            break
    if unit.t(j) == 'var' and unit.is_ident(j + 1):
        type_text: Optional[str] = None
        j += 1
    else:
        parsed = unit.parse_type(j)
        if parsed is None:
            return False
        type_text, j = parsed
    if not unit.is_ident(j) or unit.t(j) in _JAVA_KEYWORDS:
        return False
    if unit.t(j + 1) not in ('=', ';', ',', ':', ')'):
        return False
    if unit.t(j + 1) == ')' and unit.t(k - 1) != '(':
        return False
    while True:
        name_idx = j
        j += 1
        while unit.t(j) == '[' and unit.t(j + 1) == ']':
            j += 2
        init = None
        if unit.t(j) == '=':
            end = _statement_end(unit, j + 1, b)
            init = (j + 1, end)
            j = end
        out.append(_Local(unit.t(name_idx), type_text, init, name_idx, scope_end))
        if unit.t(j) == ',' and unit.is_ident(j + 1) and unit.t(j + 2) in ('=', ';', ','):
            j += 1
            continue
        break
    return True


def _primary_start(unit: _Unit, j: int) -> Optional[int]:
    """Start index of the primary expression that ends at token j."""
    tx = unit.t(j)
    if j < 0:
        return None
    if tx == ')':
        o = unit.match[j]
        if unit.is_ident(o - 1) and unit.t(o - 1) not in _JAVA_KEYWORDS or unit.t(o - 1) in ('this', 'super'):
            s = o - 1
            if unit.t(s - 1) == '>' and unit.t(s - 2) != '-':
                # generic method call: x.<T>name(...)
                depth = 0
                q = s - 1
                while q >= 0:
                    if unit.t(q) == '>':
                        depth += 1
                    elif unit.t(q) == '<':
                        depth -= 1
                        if depth == 0:
                            break
                    q -= 1
                if unit.t(q - 1) == '.':
                    s = q
            return s
        if unit.t(o - 1) == '>':
            # new Foo<...>(...)
            depth = 0
            q = o - 1
            while q >= 0:
                if unit.t(q) == '>':
                    depth += 1
                elif unit.t(q) == '<':
                    depth -= 1
                    if depth == 0:
                        break
                q -= 1
            if unit.is_ident(q - 1):
                return q - 1
        return o
    if tx == ']':
        o = unit.match[j]
        return _primary_start(unit, o - 1)
    if unit.is_ident(j) or unit.tokens[j].kind in ('string', 'char', 'number'):
        return j
    return None


def _chain_start(unit: _Unit, k: int) -> Optional[int]:
    """Start index of the receiver chain of the call whose name is at k; None for an unqualified call."""
    if unit.t(k - 1) != '.':
        return None
    s = _primary_start(unit, k - 2)
    if s is None:
        return None
    while unit.t(s - 1) == '.':
        s2 = _primary_start(unit, s - 2)
        if s2 is None:
            break
        s = s2
    if unit.t(s - 1) == 'new':
        s -= 1
    return s


def _make_call(unit: _Unit, k: int, cls: _Class, method: Optional[_Method]) -> Optional[_JCall]:
    prev = unit.t(k - 1)
    if prev == 'new':
        return None
    if prev == '>':
        # either a generic method call 'x.<T>name(' or a declaration 'List<String> name('
        depth = 0
        q = k - 1
        while q >= 0:
            if unit.t(q) == '>':
                depth += 1
            elif unit.t(q) == '<':
                depth -= 1
                if depth == 0:
                    break
            q -= 1
        if unit.t(q - 1) != '.':
            return None
        recv_end = q - 1
    elif prev == '.':
        recv_end = k - 1
    else:
        if (unit.is_ident(k - 1) and unit.t(k - 1) not in _STATEMENT_KEYWORDS and unit.t(k - 1) not in (
                'instanceof',)) or prev == ']':
            return None   # a declaration: 'Type name('
        recv_end = None
    close = unit.match[k + 1]
    receiver: Optional[Range] = None
    if recv_end is not None:
        s = _chain_start(unit, recv_end + 1) if unit.t(recv_end) == '.' else None
        if s is None:
            return None
        if unit.t(s) == 'new' and all(unit.is_ident(q) or unit.t(q) == '.' for q in range(s + 1, recv_end)):
            return None   # 'new a.b.Name(' is a creation, not a call
        receiver = (s, recv_end)
    args = unit.split_commas(k + 2, close)
    return _JCall(unit.t(k), k, k + 1, close, receiver, args, method, cls)


# =====================================================================================================================
# Name and type resolution
# =====================================================================================================================

class _Index:
    """Classes, constants and callers across every parsed Java file of one scan."""

    def __init__(self, files: Sequence[SourceFile], constants: Optional[Mapping[str, str]] = None) -> None:
        self.files = list(files)
        self.units: List[_Unit] = [f._unit for f in files if getattr(f, '_unit', None) is not None]  # type: ignore
        self.classes: Dict[str, Tuple[_Class, _Unit]] = {}
        self.known: Set[str] = set()
        for unit in self.units:
            for cls in unit.classes:
                self.classes[cls.dotted] = (cls, unit)
                self.classes[cls.fqn] = (cls, unit)
                self.known.add(cls.dotted)
        for f in files:
            for sc in f.classes:
                self.known.add(sc.name.replace('$', '.'))
        self.constants: Dict[str, str] = dict(catalog.BANDANA_CONSTANTS)
        if constants:
            self.constants.update(constants)
        self.calls_by_name: Dict[str, List[Tuple[_Unit, _JCall]]] = {}
        for unit in self.units:
            for call in unit.calls:
                self.calls_by_name.setdefault(call.name, []).append((unit, call))

    def cls(self, name: Optional[str]) -> Optional[Tuple[_Class, _Unit]]:
        if not name:
            return None
        base = re.sub(r'<.*', '', name)
        return self.classes.get(base)


def _imports_of(sf: SourceFile) -> List[_Import]:
    unit = getattr(sf, '_unit', None)
    if unit is not None:
        return unit.imports
    return getattr(sf, '_imports', [])


def _resolve(name: str, unit_sf: SourceFile, cls: Optional[_Class], known: Optional[Set[str]]) -> Optional[str]:
    """Resolve a simple or qualified type name to a dotted FQN, or None."""
    if not name:
        return None
    name = re.sub(r'<.*', '', name).replace('...', '')
    while name.endswith('[]'):
        name = name[:-2]
    if not name:
        return None
    first, _, rest = name.partition('.')
    if rest:
        head = _resolve(first, unit_sf, cls, known) if first[:1].isupper() else None
        if head is not None:
            return head + '.' + rest
        return name
    simple = name
    # type variables and nested classes visible from the class
    c = cls
    while c is not None:
        if simple in c.type_params:
            return None
        for nested in c.nested:
            if nested.name == simple:
                return nested.dotted
        if c.name == simple:
            return c.dotted
        c = c.outer
    unit = getattr(unit_sf, '_unit', None)
    if unit is not None:
        for top in unit.classes:
            if top.outer is None and top.name == simple:
                return top.dotted
    for imp in _imports_of(unit_sf):
        if imp.static or imp.wildcard:
            continue
        local = imp.alias or imp.name.rsplit('.', 1)[-1]
        if local == simple:
            return imp.name
    package = unit_sf.package
    same = (package + '.' + simple) if package else simple
    if known and same in known:
        return same
    if simple in _JAVA_LANG:
        return 'java.lang.' + simple
    candidates = []
    for imp in _imports_of(unit_sf):
        if imp.static or not imp.wildcard:
            continue
        pkg = imp.name[:-2]
        full = pkg + '.' + simple
        if full in _KNOWN_EXTERNAL or (known and full in known) or (pkg == 'java.util' and simple in _JAVA_UTIL):
            candidates.append(full)
    if len(candidates) == 1:
        return candidates[0]
    return None


def resolve_name(simple_or_qualified: str, sf: SourceFile) -> Optional[str]:
    """Resolve a type name as written in ``sf`` to its fully qualified name (dots), or None when unknown."""
    return _resolve(simple_or_qualified, sf, None, None)


def _split_type_args(text: str) -> Tuple[str, List[str], str]:
    """'Map<String,List<X>>[]' -> ('Map', ['String', 'List<X>'], '[]')."""
    suffix = ''
    while text.endswith('[]'):
        suffix += '[]'
        text = text[:-2]
    if text.endswith('...'):
        suffix += '[]'
        text = text[:-3]
    lt = text.find('<')
    if lt < 0 or not text.endswith('>'):
        return text, [], suffix
    base = text[:lt]
    inner = text[lt + 1:-1]
    args = []
    depth = 0
    start = 0
    for i, ch in enumerate(inner):
        if ch == '<':
            depth += 1
        elif ch == '>':
            depth -= 1
        elif ch == ',' and depth == 0:
            args.append(inner[start:i])
            start = i + 1
    args.append(inner[start:])
    return base, [a.strip() for a in args], suffix


def _canon(text: Optional[str], sf: SourceFile, cls: Optional[_Class], known: Optional[Set[str]],
           type_vars: Sequence[str] = (), box: bool = True) -> Optional[str]:
    """Canonical type string (5.3) of a type as written; None when the base type cannot be resolved."""
    if not text:
        return None
    text = text.strip()
    base, args, suffix = _split_type_args(text)
    base = base.strip()
    if base == '?':
        return '?'
    if base.startswith('?'):
        bound = base[1:].strip()
        word, _, rest = bound.partition(' ')
        inner = _canon(rest, sf, cls, known, type_vars)
        return '? {} {}'.format(word, inner or rest)
    if base in catalog.PRIMITIVE_BOXES:
        resolved = catalog.PRIMITIVE_BOXES[base] if (box and not suffix) else base
    elif base in type_vars:
        return catalog.UNPROVABLE
    else:
        resolved = _resolve(base, sf, cls, known)
        if resolved is None:
            return None
    if args:
        if args == ['']:
            return resolved + suffix
        out = []
        for arg in args:
            c = _canon(arg, sf, cls, known, type_vars)
            out.append(c if c else arg.replace(' ', ''))
        resolved += '<' + ','.join(out) + '>'
    return resolved + suffix


def _base(type_str: Optional[str]) -> Optional[str]:
    if not type_str:
        return None
    return re.sub(r'<.*', '', type_str)


# =====================================================================================================================
# Constant and expression evaluation
# =====================================================================================================================

@dataclass
class _Frame:
    unit: _Unit
    cls: _Class
    method: Optional[_Method]
    pos: int
    call: Optional[_JCall]


@dataclass
class _KeyVal:
    kind: str                       # 'literal' | 'constant' | 'runtime' | 'unknown'
    value: Optional[str] = None
    prefix: Optional[str] = None
    expression: str = ''
    dep: bool = False               # depends on a parameter of the outermost frame's method
    texts: List[str] = field(default_factory=list)


@dataclass
class _CtxVal:
    kind: str
    value: Optional[str] = None
    expression: str = ''
    app_class: Optional[str] = None
    parent_null: Optional[bool] = None
    dep: bool = False
    texts: List[str] = field(default_factory=list)
    serializer_factory: bool = False
    alternatives: List['_CtxVal'] = field(default_factory=list)   # the branches of 'c ? x : y', each resolved


class _Evaluator:
    def __init__(self, index: _Index) -> None:
        self.index = index

    # ----- lookups ------------------------------------------------------------------------------------------------

    def known(self) -> Set[str]:
        return self.index.known

    def canon(self, text: Optional[str], unit: _Unit, cls: Optional[_Class], method: Optional[_Method] = None,
              box: bool = True) -> Optional[str]:
        tvars: List[str] = []
        if method is not None:
            tvars.extend(method.type_params)
        c = cls
        while c is not None:
            tvars.extend(c.type_params)
            c = c.outer
        return _canon(text, unit.sf, cls, self.index.known, tvars, box)

    def local(self, frame: _Frame, name: str) -> Optional[_Local]:
        if frame.method is None:
            return None
        best = None
        for loc in frame.unit.locals.get(id(frame.method), []):
            if loc.name == name and loc.index < frame.pos <= loc.scope_end:
                if best is None or loc.index > best.index:
                    best = loc
        return best

    def param(self, frame: _Frame, name: str) -> Optional[Tuple[int, _Param]]:
        if frame.method is None:
            return None
        for i, p in enumerate(frame.method.params):
            if p.name == name:
                return i, p
        return None

    def field_of(self, cls: Optional[_Class], name: str, depth: int = 0) -> Optional[Tuple[_Field, _Unit]]:
        """A field visible from cls: its own, its outer classes', or a source superclass's or interface's."""
        c = cls
        while c is not None:
            for f in c.fields:
                if f.name == name:
                    entry = self.index.cls(c.dotted)
                    return f, entry[1] if entry else None  # type: ignore
            if depth < 4:
                entry = self.index.cls(c.dotted)
                unit = entry[1] if entry else None
                if unit is not None:
                    for sup in c.extends + c.implements:
                        resolved = self.index.cls(_resolve(sup, unit.sf, c, self.index.known))
                        if resolved is not None:
                            hit = self.field_of(resolved[0], name, depth + 1)
                            if hit is not None:
                                return hit
            c = c.outer
        return None

    def methods_named(self, cls: Optional[_Class], name: str, arity: int) -> List[_Method]:
        out = []
        c = cls
        while c is not None:
            out.extend(m for m in c.methods if m.name == name and m.kind == 'method' and len(m.params) == arity)
            if out:
                return out
            entry = self.index.cls(c.dotted)
            unit = entry[1] if entry else None
            if unit is not None:
                for sup in c.extends:
                    resolved = self.index.cls(_resolve(sup, unit.sf, c, self.index.known))
                    if resolved is not None:
                        hits = self.methods_named(resolved[0], name, arity)
                        if hits:
                            return hits
            c = c.outer
        return out

    def single_return(self, method: _Method, unit: _Unit) -> Optional[Range]:
        """The expression of the only 'return' statement of a method body, if there is exactly one."""
        if method.body is None:
            return None
        a, b = method.body
        found = []
        k = a
        while k < b:
            if unit.t(k) == 'return':
                end = _statement_end(unit, k + 1, b)
                while unit.t(end) == ',' or unit.t(end) == ')':
                    end = _statement_end(unit, end + 1, b)
                found.append((k + 1, end))
                k = end
            else:
                k += 1
        if len(found) == 1 and found[0][0] < found[0][1]:
            return found[0]
        return None

    def static_import_constant(self, unit: _Unit, name: str) -> Optional[str]:
        for imp in unit.imports:
            if not imp.static:
                continue
            if imp.wildcard:
                key = imp.name[:-2] + '.' + name
            elif imp.name.rsplit('.', 1)[-1] == name:
                key = imp.name
            else:
                continue
            if key in self.index.constants:
                return key
        return None

    def static_import_owner(self, unit: _Unit, name: str) -> Optional[str]:
        for imp in unit.imports:
            if not imp.static:
                continue
            if imp.wildcard:
                continue
            if imp.name.rsplit('.', 1)[-1] == name:
                return imp.name.rsplit('.', 1)[0]
        for imp in unit.imports:
            if imp.static and imp.wildcard:
                owner = imp.name[:-2]
                if owner + '.' + name in self.index.constants or owner in catalog.BANDANA_FQNS:
                    return owner
        return None

    def constant_key(self, unit: _Unit, cls: Optional[_Class], name: str) -> Optional[str]:
        """Index key of a constant referred to by a simple name from cls."""
        c = cls
        while c is not None:
            key = c.dotted + '.' + name
            if key in self.index.constants:
                return key
            for sup in c.extends + c.implements:
                sup_fqn = _resolve(sup, unit.sf, c, self.index.known)
                if sup_fqn and sup_fqn + '.' + name in self.index.constants:
                    return sup_fqn + '.' + name
                entry = self.index.cls(sup_fqn)
                if entry is not None:
                    hit = self.constant_key(entry[1], entry[0], name)
                    if hit:
                        return hit
            c = c.outer
        return self.static_import_constant(unit, name)

    def qualified_constant(self, unit: _Unit, cls: Optional[_Class], parts: List[str]) -> Optional[str]:
        """Index key for 'Type.NAME' or 'a.b.Type.NAME'."""
        owner = '.'.join(parts[:-1])
        owner_fqn = _resolve(owner, unit.sf, cls, self.index.known)
        if owner_fqn is None and len(parts) > 2:
            owner_fqn = owner
        if owner_fqn is None:
            return None
        key = owner_fqn + '.' + parts[-1]
        if key in self.index.constants:
            return key
        entry = self.index.cls(owner_fqn)
        if entry is not None:
            return self.constant_key(entry[1], entry[0], parts[-1])
        return None

    # ----- ranges ------------------------------------------------------------------------------------------------

    @staticmethod
    def strip(unit: _Unit, a: int, b: int) -> Range:
        while a < b and unit.t(a) == '(' and unit.match.get(a) == b - 1:
            a += 1
            b -= 1
        return a, b

    def strip_cast(self, unit: _Unit, a: int, b: int) -> Tuple[Range, Optional[str]]:
        """Remove a leading cast '(Type) expr'. Returns the remaining range and the cast text."""
        a, b = self.strip(unit, a, b)
        if unit.t(a) == '(' and a in unit.match:
            close = unit.match[a]
            if close < b - 1:
                parsed = unit.parse_type(a + 1)
                if parsed is not None and parsed[1] == close:
                    nxt = unit.tokens[close + 1]
                    if nxt.kind in ('ident', 'string', 'char', 'number') or nxt.text in ('(', '!', '~'):
                        return self.strip(unit, close + 1, b), parsed[0]
        return (a, b), None

    def pass_through(self, unit: _Unit, a: int, b: int) -> Range:
        """'Objects.requireNonNull(x, ...)' -> x."""
        while True:
            a, b = self.strip(unit, a, b)
            if b - 1 > a and unit.t(b - 1) == ')':
                o = unit.match[b - 1]
                name_idx = o - 1
                if unit.t(name_idx) in _PASS_THROUGH:
                    head_ok = name_idx == a or (unit.t(name_idx - 1) == '.' and _chain_start(unit, name_idx) == a)
                    if head_ok:
                        args = unit.split_commas(o + 1, b - 1)
                        if args:
                            a, b = args[0]
                            continue
            return a, b

    def is_param_dep(self, frames: List[_Frame], level: int) -> bool:
        return level == len(frames) - 1

    # ----- keys --------------------------------------------------------------------------------------------------

    def eval_key(self, frames: List[_Frame], level: int, a: int, b: int, depth: int = 0) -> _KeyVal:
        frame = frames[level]
        unit = frame.unit
        (a, b), _ = self.strip_cast(unit, a, b)
        a, b = self.pass_through(unit, a, b)
        text = unit.text_of(a, b)
        if a >= b:
            return _KeyVal('unknown', expression=text, texts=[text])
        if depth > _MAX_DEPTH:
            return _KeyVal('runtime', expression=text, texts=[text])
        toks = unit.tokens
        # concatenation
        parts = self.split_plus(unit, a, b)
        if len(parts) > 1:
            vals = [self.eval_key(frames, level, pa, pb, depth + 1) for pa, pb in parts]
            texts = [text] + [t for v in vals for t in v.texts]
            dep = any(v.dep for v in vals)
            if all(v.kind in ('literal', 'constant') and v.value is not None for v in vals):
                kind = 'literal' if all(v.kind == 'literal' for v in vals) else 'constant'
                return _KeyVal(kind, ''.join(v.value or '' for v in vals), None, text, dep, texts)
            prefix = ''
            for v in vals:
                if v.kind in ('literal', 'constant') and v.value is not None:
                    prefix += v.value
                else:
                    if v.kind == 'runtime' and v.prefix:
                        prefix += v.prefix
                    break
            return _KeyVal('runtime', None, prefix or None, text, dep, texts)
        if b - a == 1:
            tok = toks[a]
            if tok.kind == 'string':
                if tok.template:
                    lead = re.split(r'\$', tok.value, 1)[0]
                    return _KeyVal('runtime', None, lead or None, text, False, [text])
                return _KeyVal('literal', tok.value, None, text, False, [text])
            if tok.kind in ('number', 'char') or tok.text in ('true', 'false', 'null'):
                return _KeyVal('unknown', None, None, text, False, [text])
            if tok.kind == 'ident':
                return self.key_ident(frames, level, a, tok.text, text, depth)
        # qualified name
        if all((unit.is_ident(q) if (q - a) % 2 == 0 else unit.t(q) == '.') for q in range(a, b)) and (b - a) % 2 == 1:
            parts_n = [unit.t(q) for q in range(a, b, 2)]
            if parts_n[0] == 'this' and len(parts_n) == 2:
                return self.key_ident(frames, level, b - 1, parts_n[1], text, depth, field_only=True)
            key = self.qualified_constant(unit, frame.cls, parts_n)
            if key is not None:
                return _KeyVal('constant', self.index.constants[key], None, text, False, [text])
            return _KeyVal('runtime', None, None, text, False, [text])
        # String.format("prefix%s", ...)
        if unit.t(b - 1) == ')' and unit.t(unit.match[b - 1] - 1) == 'format':
            o = unit.match[b - 1]
            args = unit.split_commas(o + 1, b - 1)
            if args:
                fmt = self.eval_key(frames, level, args[0][0], args[0][1], depth + 1)
                prefix = None
                if fmt.value:
                    prefix = fmt.value.split('%', 1)[0] or None
                dep = any(self.eval_key(frames, level, x, y, depth + 1).dep for x, y in args[1:])
                return _KeyVal('runtime', None, prefix, text, dep, [text])
        # unqualified helper call returning a key
        if unit.t(b - 1) == ')' and unit.is_ident(a) and unit.t(a + 1) == '(' and unit.match.get(a + 1) == b - 1:
            args = unit.split_commas(a + 2, b - 1)
            for m in self.methods_named(frame.cls, unit.t(a), len(args)):
                ret = self.single_return(m, self._unit_of(m.cls) or unit)
                if ret is not None and len(frames) < _MAX_FRAMES + 2:
                    call = _JCall(unit.t(a), a, a + 1, b - 1, None, args, frame.method, frame.cls)
                    inner = [_Frame(self._unit_of(m.cls) or unit, m.cls, m, ret[0], None)]
                    sub = self.eval_key(inner + [_Frame(unit, frame.cls, frame.method, a, call)] + frames[level + 1:],
                                        0, ret[0], ret[1], depth + 1)
                    sub.expression = text
                    sub.texts = [text] + sub.texts
                    return sub
        dep = any(self.ident_is_param(frames, level, q) for q in range(a, b) if unit.is_ident(q))
        return _KeyVal('runtime', None, None, text, dep, [text])

    def _unit_of(self, cls: _Class) -> Optional[_Unit]:
        entry = self.index.cls(cls.dotted)
        return entry[1] if entry else None

    def ident_is_param(self, frames: List[_Frame], level: int, q: int) -> bool:
        frame = frames[level]
        unit = frame.unit
        if unit.t(q - 1) == '.':
            return False
        name = unit.t(q)
        if self.local(_Frame(unit, frame.cls, frame.method, q, None), name) is not None:
            return False
        hit = self.param(frame, name)
        if hit is None:
            return False
        if level + 1 < len(frames):
            return False
        return True

    def split_plus(self, unit: _Unit, a: int, b: int) -> List[Range]:
        parts = []
        start = a
        k = a
        while k < b:
            tx = unit.t(k)
            if unit.tokens[k].kind == 'op' and tx in '([{':
                k = unit.match[k] + 1
                continue
            if tx in ('?', '==', '!=', '&&', '||', '<', '>', '<=', '>=', '-', '*', '/', '%'):
                return [(a, b)]
            if tx == '+' and k > start:
                parts.append((start, k))
                start = k + 1
            k += 1
        parts.append((start, b))
        return parts

    def subst(self, frames: List[_Frame], level: int, index: int) -> Optional[Tuple[int, Range]]:
        """Argument range, in the caller frame, for parameter `index` of frame `level`."""
        if level + 1 >= len(frames):
            return None
        call = frames[level + 1].call
        if call is None or index >= len(call.args):
            return None
        return level + 1, call.args[index]

    def key_ident(self, frames: List[_Frame], level: int, q: int, name: str, text: str, depth: int,
                  field_only: bool = False) -> _KeyVal:
        frame = frames[level]
        unit = frame.unit
        if not field_only:
            loc = self.local(_Frame(unit, frame.cls, frame.method, q, None), name)
            if loc is not None:
                rng = self.single_value(loc)
                if rng is not None:
                    sub = self.eval_key(frames, level, rng[0], rng[1], depth + 1)
                    sub.texts = [text] + sub.texts
                    return sub
                return _KeyVal('runtime', None, None, text, False, [text])
            hit = self.param(frame, name)
            if hit is not None:
                sub_rng = self.subst(frames, level, hit[0])
                if sub_rng is not None:
                    lvl, (x, y) = sub_rng
                    sub = self.eval_key(frames, lvl, x, y, depth + 1)
                    sub.texts = [text] + sub.texts
                    return sub
                return _KeyVal('runtime', None, None, text, self.is_param_dep(frames, level), [text])
        key = self.constant_key(unit, frame.cls, name)
        if key is not None:
            return _KeyVal('constant', self.index.constants[key], None, text, False, [text])
        found = self.field_of(frame.cls, name)
        if found is not None:
            value = self.field_value(found[0], found[1])
            if value is not None:
                fframe, (x, y) = value
                sub = self.eval_key([fframe], 0, x, y, depth + 1)
                sub.texts = [text] + sub.texts
                return sub
        return _KeyVal('runtime', None, None, text, False, [text])

    def field_value(self, fld: _Field, funit: Optional[_Unit]) -> Optional[Tuple[_Frame, Range]]:
        """Where a field gets its only value: its initializer when it is final and not assigned elsewhere, or
        the single assignment in a constructor or initializer block when it has none."""
        if funit is None:
            return None
        cls = fld.cls
        assignments: List[Tuple[_Method, Range]] = []
        for m in cls.methods:
            if m.body is None:
                continue
            a, b = m.body
            for k in range(a, b):
                if funit.t(k) != fld.name or funit.t(k + 1) != '=':
                    continue
                if funit.t(k - 1) == '.' and funit.t(k - 2) != 'this':
                    continue
                if funit.t(k - 1) != '.' and (self.local(_Frame(funit, cls, m, k, None), fld.name) is not None or
                                              self.param(_Frame(funit, cls, m, k, None), fld.name) is not None):
                    continue
                assignments.append((m, (k + 2, _statement_end(funit, k + 2, b))))
        if fld.init is not None:
            if assignments:
                return None
            if 'final' in fld.modifiers or 'private' in fld.modifiers or cls.kind == 'interface':
                return _Frame(funit, cls, None, fld.init[0], None), fld.init
            return None
        if len(assignments) == 1 and assignments[0][0].kind in ('ctor', 'init', 'clinit'):
            m, rng = assignments[0]
            return _Frame(funit, cls, m, rng[0], None), rng
        return None

    @staticmethod
    def single_value(loc: _Local) -> Optional[Range]:
        if loc.init is not None and not loc.assignments:
            return loc.init
        if loc.init is None and len(loc.assignments) == 1 and loc.assignments[0][0] < loc.assignments[0][1]:
            return loc.assignments[0]
        return None

    # ----- contexts ----------------------------------------------------------------------------------------------

    def eval_ctx(self, frames: List[_Frame], level: int, a: int, b: int, depth: int = 0) -> _CtxVal:
        frame = frames[level]
        unit = frame.unit
        (a, b), _ = self.strip_cast(unit, a, b)
        a, b = self.pass_through(unit, a, b)
        text = unit.text_of(a, b)
        if a >= b or depth > _MAX_DEPTH:
            return _CtxVal('unknown', expression=text, texts=[text])
        # cond ? x : y, where both branches resolve: one context per branch
        split = self.conditional(unit, a, b)
        if split is not None:
            branches = [self.eval_ctx(frames, level, x, y, depth + 1) for x, y in split]
            flat: List[_CtxVal] = []
            for branch in branches:
                flat.extend(branch.alternatives or [branch])
            if all(branch.kind != 'unknown' for branch in flat):
                return _CtxVal('unknown', expression=text, dep=any(branch.dep for branch in flat),
                               texts=[text] + [t for branch in flat for t in branch.texts], alternatives=flat)
            return _CtxVal('unknown', expression=text, dep=any(branch.dep for branch in flat), texts=[text])
        # GLOBAL_CONTEXT
        names = self.dotted_names(unit, a, b)
        if names is not None:
            if names[-1] == 'GLOBAL_CONTEXT':
                owner = '.'.join(names[:-1])
                owner_fqn = (_resolve(owner, unit.sf, frame.cls, self.index.known) if owner
                             else self.static_import_owner(unit, 'GLOBAL_CONTEXT'))
                if owner_fqn == catalog.CONFLUENCE_BANDANA_CONTEXT:
                    return _CtxVal('global', catalog.GLOBAL_NAMESPACE, text, texts=[text])
            if len(names) == 1 or (len(names) == 2 and names[0] == 'this'):
                return self.ctx_ident(frames, level, b - 1, names[-1], text, depth, field_only=len(names) == 2)
            return _CtxVal('unknown', expression=text, texts=[text])
        # new X(...)
        if unit.t(a) == 'new':
            parsed = unit.parse_type(a + 1)
            if parsed is not None and unit.t(parsed[1]) == '(':
                open_ = parsed[1]
                close = unit.match[open_]
                type_fqn = _resolve(parsed[0], unit.sf, frame.cls, self.index.known)
                args = unit.split_commas(open_ + 1, close)
                return self.ctx_new(frames, level, type_fqn, args, text, depth)
        # helper call returning a context
        if unit.t(b - 1) == ')' and unit.is_ident(a) and unit.t(a + 1) == '(' and unit.match.get(a + 1) == b - 1:
            args = unit.split_commas(a + 2, b - 1)
            for m in self.methods_named(frame.cls, unit.t(a), len(args)):
                munit = self._unit_of(m.cls) or unit
                ret = self.single_return(m, munit)
                if ret is not None:
                    call = _JCall(unit.t(a), a, a + 1, b - 1, None, args, frame.method, frame.cls)
                    inner = [_Frame(munit, m.cls, m, ret[0], None),
                             _Frame(unit, frame.cls, frame.method, a, call)] + frames[level + 1:]
                    sub = self.eval_ctx(inner, 0, ret[0], ret[1], depth + 1)
                    sub.texts = [text] + sub.texts
                    return sub
        return _CtxVal('unknown', expression=text, texts=[text])

    @staticmethod
    def conditional(unit: _Unit, a: int, b: int) -> Optional[List[Range]]:
        """The two branches of a top-level conditional expression 'cond ? x : y' in [a, b), or None."""
        question = None
        level = 0
        k = a
        while k < b:
            tok = unit.tokens[k]
            if tok.kind == 'op' and tok.text in '([{' and k in unit.match:
                k = unit.match[k] + 1
                continue
            if tok.kind == 'op' and tok.text == '?':
                if question is None:
                    question = k
                else:
                    level += 1
            elif tok.kind == 'op' and tok.text == ':' and question is not None:
                if level == 0:
                    if question + 1 < k < b - 1:
                        return [(question + 1, k), (k + 1, b)]
                    return None
                level -= 1
            elif tok.kind == 'op' and tok.text in ('=', '->', ';'):
                return None
            k += 1
        return None

    @staticmethod
    def dotted_names(unit: _Unit, a: int, b: int) -> Optional[List[str]]:
        if (b - a) % 2 == 0:
            return None
        names = []
        for q in range(a, b):
            if (q - a) % 2 == 0:
                if not unit.is_ident(q):
                    return None
                names.append(unit.t(q))
            elif unit.t(q) != '.':
                return None
        return names

    def ctx_ident(self, frames: List[_Frame], level: int, q: int, name: str, text: str, depth: int,
                  field_only: bool = False) -> _CtxVal:
        frame = frames[level]
        unit = frame.unit
        if not field_only:
            loc = self.local(_Frame(unit, frame.cls, frame.method, q, None), name)
            if loc is not None:
                rng = self.single_value(loc)
                if rng is not None:
                    sub = self.eval_ctx(frames, level, rng[0], rng[1], depth + 1)
                    sub.texts = [text] + sub.texts
                    return sub
                return _CtxVal('unknown', expression=text, texts=[text])
            hit = self.param(frame, name)
            if hit is not None:
                sub_rng = self.subst(frames, level, hit[0])
                if sub_rng is not None:
                    lvl, (x, y) = sub_rng
                    sub = self.eval_ctx(frames, lvl, x, y, depth + 1)
                    sub.texts = [text] + sub.texts
                    return sub
                return _CtxVal('unknown', expression=text, dep=self.is_param_dep(frames, level), texts=[text])
        if not field_only and name == 'GLOBAL_CONTEXT' and \
                self.static_import_owner(unit, name) == catalog.CONFLUENCE_BANDANA_CONTEXT:
            return _CtxVal('global', catalog.GLOBAL_NAMESPACE, text, texts=[text])
        found = self.field_of(frame.cls, name)
        if found is not None:
            value = self.field_value(found[0], found[1])
            if value is not None:
                fframe, (x, y) = value
                sub = self.eval_ctx([fframe], 0, x, y, depth + 1)
                sub.texts = [text] + sub.texts
                return sub
        return _CtxVal('unknown', expression=text, texts=[text])

    def ctx_new(self, frames: List[_Frame], level: int, type_fqn: Optional[str], args: List[Range], text: str,
                depth: int) -> _CtxVal:
        frame = frames[level]
        unit = frame.unit
        if type_fqn == catalog.CONFLUENCE_BANDANA_CONTEXT:
            if not args:
                return _CtxVal('global', catalog.GLOBAL_NAMESPACE, text, texts=[text])
            if len(args) != 1:
                return _CtxVal('unknown', expression=text, texts=[text])
            (x, y), cast = self.strip_cast(unit, *args[0])
            if y - x == 1 and unit.t(x) == 'null':
                return _CtxVal('global', catalog.GLOBAL_NAMESPACE, text, texts=[text])
            cast_fqn = _resolve(cast, unit.sf, frame.cls, self.index.known) if cast else None
            if cast_fqn == catalog.SPACE:
                return _CtxVal('space', None, text, texts=[text])
            arg_type = self.type_of(frames, level, x, y, depth + 1)
            if _base(arg_type) == catalog.SPACE:
                return _CtxVal('space', None, text, texts=[text])
            if unit.t(y - 1) == ')' and unit.t(unit.match[y - 1] - 1) in ('getKey', 'getSpaceKey') and \
                    unit.match[y - 1] + 1 == y - 1:
                recv = _chain_start(unit, unit.match[y - 1] - 1)
                if recv is not None:
                    recv_type = self.type_of(frames, level, recv, unit.match[y - 1] - 2, depth + 1)
                    recv_text = unit.text_of(recv, unit.match[y - 1] - 2)
                    if _base(recv_type) == catalog.SPACE or (recv_type is None and _SPACE_TEXT.search(recv_text)):
                        return _CtxVal('space', None, text, texts=[text])
            key = self.eval_key(frames, level, x, y, depth + 1)
            if key.kind in ('literal', 'constant') and key.value is not None:
                if key.value == catalog.GLOBAL_NAMESPACE:
                    return _CtxVal('global', catalog.GLOBAL_NAMESPACE, text, texts=[text] + key.texts)
                return _CtxVal('named', key.value, text, texts=[text] + key.texts)
            if arg_type is not None and _base(arg_type) != catalog.STRING:
                return _CtxVal('unknown', None, text, dep=key.dep, texts=[text] + key.texts)
            return _CtxVal('supplied-string', None, text, dep=key.dep, texts=[text] + key.texts)
        if type_fqn == catalog.NO_PARENT_BANDANA_CONTEXT:
            if len(args) == 1:
                key = self.eval_key(frames, level, args[0][0], args[0][1], depth + 1)
                if key.kind in ('literal', 'constant') and key.value is not None:
                    return _CtxVal('no-parent', key.value, text, parent_null=True, texts=[text] + key.texts)
                return _CtxVal('no-parent', None, text, parent_null=True, dep=key.dep, texts=[text] + key.texts)
            return _CtxVal('no-parent', None, text, parent_null=True, texts=[text])
        entry = self.index.cls(type_fqn)
        if entry is not None and self.is_context_class(entry[0], entry[1]):
            info = self.app_context(entry[0], entry[1])
            return _CtxVal('app-class', info[0].value if info[0].kind in ('literal', 'constant') else None, text,
                           entry[0].fqn, info[1], False, [text] + info[0].texts, info[2])
        return _CtxVal('unknown', expression=text, texts=[text])

    @staticmethod
    def enclosing_named(cls: Optional[_Class], name: str) -> Optional[_Class]:
        """The class itself or an enclosing class whose simple or dotted name is ``name`` ('Outer' in 'Outer.this')."""
        c = cls
        while c is not None:
            if c.name == name or c.dotted == name or c.dotted.endswith('.' + name):
                return c
            c = c.outer
        return None

    def superclass_of(self, cls: Optional[_Class], unit: _Unit) -> Optional[str]:
        """The resolved superclass of a class ('super'), when it is declared."""
        if cls is None or not cls.extends or cls.kind == 'interface':
            return None
        return _resolve(cls.extends[0], unit.sf, cls, self.index.known)

    def supertypes(self, cls: _Class, unit: _Unit, depth: int = 0) -> List[str]:
        """Resolved supertypes of a class, transitively through classes in the scanned sources."""
        out: List[str] = []
        for sup in cls.extends + cls.implements:
            fqn = _resolve(sup, unit.sf, cls, self.index.known)
            if fqn is None:
                continue
            out.append(fqn)
            entry = self.index.cls(fqn)
            if entry is not None and depth < 6:
                out.extend(self.supertypes(entry[0], entry[1], depth + 1))
        return out

    def is_context_class(self, cls: _Class, unit: _Unit) -> bool:
        sups = self.supertypes(cls, unit)
        return any(s in catalog.CONTEXT_INTERFACES or s in catalog.CONTEXT_CLASSES for s in sups)

    def app_context(self, cls: _Class, unit: _Unit) -> Tuple[_KeyVal, Optional[bool], bool]:
        """(getContextKey() value, getParentContext() returns null, implements BandanaSerializerFactory)."""
        key = _KeyVal('unknown')
        parent_null: Optional[bool] = None
        for m in cls.methods:
            if m.name == 'getContextKey' and not m.params:
                ret = self.single_return(m, unit)
                if ret is not None:
                    key = self.eval_key([_Frame(unit, cls, m, ret[0], None)], 0, ret[0], ret[1])
                else:
                    key = _KeyVal('runtime')
            if m.name == 'getParentContext' and not m.params:
                ret = self.single_return(m, unit)
                if ret is not None:
                    parent_null = ret[1] - ret[0] == 1 and unit.t(ret[0]) == 'null'
                else:
                    parent_null = False
        serializer_factory = catalog.BANDANA_SERIALIZER_FACTORY in self.supertypes(cls, unit)
        return key, parent_null, serializer_factory

    # ----- types -------------------------------------------------------------------------------------------------

    def type_of(self, frames: List[_Frame], level: int, a: int, b: int, depth: int = 0) -> Optional[str]:
        """Static type of an expression, canonical, when it can be determined."""
        frame = frames[level]
        unit = frame.unit
        a, b = self.strip(unit, a, b)
        if a >= b or depth > _MAX_DEPTH:
            return None
        (x, y), cast = self.strip_cast(unit, a, b)
        if cast is not None:
            return self.canon(cast, unit, frame.cls, frame.method)
        a, b = self.pass_through(unit, a, b)
        if b - a == 1:
            tok = unit.tokens[a]
            if tok.kind == 'string':
                return catalog.STRING
            if tok.kind == 'number':
                return catalog.LONG if tok.text[-1:] in 'lL' else (
                    'java.lang.Double' if re.search(r'[.eEdD]', tok.text) and not tok.text.startswith('0x')
                    else catalog.INTEGER)
            if tok.text in ('true', 'false'):
                return catalog.BOOLEAN
            if tok.kind == 'char':
                return 'java.lang.Character'
            if tok.text == 'this':
                return frame.cls.dotted
            if tok.text == 'super':
                return self.superclass_of(frame.cls, unit)
            if tok.kind == 'ident':
                return self.ident_type(frames, level, a, tok.text, depth)
            return None
        if unit.t(a) == 'new':
            parsed = unit.parse_type(a + 1)
            if parsed is not None:
                return self.canon(parsed[0], unit, frame.cls, frame.method)
            return None
        if len(self.split_plus(unit, a, b)) > 1:
            parts = self.split_plus(unit, a, b)
            if any(self.type_of(frames, level, pa, pb, depth + 1) == catalog.STRING for pa, pb in parts):
                return catalog.STRING
            return None
        if unit.t(b - 1) == 'class' and unit.t(b - 2) == '.':
            return 'java.lang.Class'
        names = self.dotted_names(unit, a, b)
        if names is not None:
            if names[0] in ('this', 'super') and len(names) == 2:
                found = self.field_of(frame.cls, names[1])
                if found is not None:
                    return self.canon(found[0].type_text, found[1] or unit, found[0].cls)
                return None
            if 'this' in names[1:]:
                # 'Outer.this' or 'Outer.this.field': the enclosing class named before 'this'
                k = names.index('this', 1)
                outer = self.enclosing_named(frame.cls, '.'.join(names[:k]))
                if outer is None or len(names) > k + 2:
                    return None
                if len(names) == k + 1:
                    return outer.dotted
                found = self.field_of(outer, names[k + 1])
                if found is not None:
                    return self.canon(found[0].type_text, found[1] or unit, found[0].cls)
                return None
            owner = _resolve('.'.join(names[:-1]), unit.sf, frame.cls, self.index.known)
            entry = self.index.cls(owner)
            if entry is not None:
                found = self.field_of(entry[0], names[-1])
                if found is not None:
                    return self.canon(found[0].type_text, found[1] or entry[1], found[0].cls)
            if owner == catalog.CONFLUENCE_BANDANA_CONTEXT and names[-1] == 'GLOBAL_CONTEXT':
                return catalog.CONFLUENCE_BANDANA_CONTEXT
            return None
        if unit.t(b - 1) == ')':
            o = unit.match[b - 1]
            name_idx = o - 1
            if not unit.is_ident(name_idx):
                return None
            name = unit.t(name_idx)
            args = unit.split_commas(o + 1, b - 1)
            if name_idx == a:
                for m in self.methods_named(frame.cls, name, len(args)):
                    if m.return_type:
                        rt = self.canon(m.return_type, self._unit_of(m.cls) or unit, m.cls, m)
                        if rt and rt != catalog.UNPROVABLE:
                            return rt
                return None
            if unit.t(name_idx - 1) != '.':
                return None
            recv_start = _chain_start(unit, name_idx)
            if recv_start is None:
                return None
            recv_text = unit.text_of(recv_start, name_idx - 1)
            recv_fqn = _resolve(recv_text, unit.sf, frame.cls, self.index.known) if recv_text[:1].isupper() else None
            if name == 'getComponent' and args and recv_fqn == catalog.COMPONENT_LOCATOR:
                lit = self.class_literal(unit, frame.cls, args[0])
                if lit:
                    return lit
            recv_type = recv_fqn or self.type_of(frames, level, recv_start, name_idx - 1, depth + 1)
            base = _base(recv_type)
            if base in catalog.PLUGIN_SETTINGS_FACTORIES and name in ('createGlobalSettings', 'createSettingsForKey'):
                return catalog.PLUGIN_SETTINGS
            entry = self.index.cls(base)
            if entry is not None:
                for m in self.methods_named(entry[0], name, len(args)):
                    if m.return_type:
                        rt = self.canon(m.return_type, entry[1], m.cls, m)
                        if rt and rt != catalog.UNPROVABLE:
                            return rt
            return None
        return None

    def class_literal(self, unit: _Unit, cls: Optional[_Class], rng: Range) -> Optional[str]:
        a, b = rng
        if b - a >= 3 and unit.t(b - 1) == 'class' and unit.t(b - 2) == '.':
            return _resolve(unit.compact(a, b - 2), unit.sf, cls, self.index.known)
        return None

    def ident_type(self, frames: List[_Frame], level: int, q: int, name: str, depth: int) -> Optional[str]:
        frame = frames[level]
        unit = frame.unit
        loc = self.local(_Frame(unit, frame.cls, frame.method, q, None), name)
        if loc is not None:
            if loc.type_text is None:
                if loc.init is not None:
                    return self.type_of(frames, level, loc.init[0], loc.init[1], depth + 1)
                return None
            return self.canon(loc.type_text, unit, frame.cls, frame.method)
        hit = self.param(frame, name)
        if hit is not None:
            declared = self.canon(hit[1].type_text, unit, frame.cls, frame.method)
            if declared in (None, 'java.lang.Object', catalog.UNPROVABLE):
                sub_rng = self.subst(frames, level, hit[0])
                if sub_rng is not None:
                    lvl, (x, y) = sub_rng
                    return self.type_of(frames, lvl, x, y, depth + 1) or declared
            return declared
        found = self.field_of(frame.cls, name)
        if found is not None:
            return self.canon(found[0].type_text, found[1] or unit, found[0].cls)
        return None


# =====================================================================================================================
# parse_source
# =====================================================================================================================

def parse_source(path: Path, rel: str, scope: str) -> SourceFile:
    """Parse one source file. Raises UnicodeDecodeError for a file that is not UTF-8, ValueError when it cannot be
    lexed or its brackets do not balance."""
    data = Path(path).read_bytes()
    text = data.decode('utf-8')
    if text.startswith('﻿'):
        text = text[1:]
    language = LANGUAGES.get(Path(rel).suffix, LANGUAGES.get(Path(path).suffix, 'java'))
    return parse_text(text, rel, scope, language)


def parse_text(text: str, rel: str, scope: str, language: str) -> SourceFile:
    """Parse source text (the work of ``parse_source`` without reading a file)."""
    tokens = lex(text, language)
    sf = SourceFile(path=rel, language=language, scope=scope, package='', imports=[], classes=[], calls=[],
                    literals=[], constants={}, lexical_only=language in LEXICAL_LANGUAGES)
    sf._tokens = tokens  # type: ignore[attr-defined]
    sf._text = text  # type: ignore[attr-defined]
    if language == 'java':
        unit = _Unit(sf, text, tokens)
        _parse_java(unit)
        sf._unit = unit  # type: ignore[attr-defined]
        sf.package = unit.package
        sf.imports = [('static ' if imp.static else '') + imp.name for imp in unit.imports]
        index = _Index([sf])
        ev = _Evaluator(index)
        _java_source_classes(sf, unit, ev)
        _collect_constants(sf, unit)
        sf.constants = _resolve_constants([sf], {})
        _java_calls_and_literals(sf, unit, ev)
    else:
        sf._unit = None  # type: ignore[attr-defined]
        _parse_lexical(sf, text, tokens)
    return sf


# ---------------------------------------------------------------------------------------------------------------------
# Java: classes, constants, calls
# ---------------------------------------------------------------------------------------------------------------------

def _annotation_fqn(ann: _Annotation, unit: _Unit, cls: Optional[_Class], known: Optional[Set[str]]) -> Optional[str]:
    if ann.fqn is None:
        ann.fqn = _resolve(ann.name, unit.sf, cls, known)
    return ann.fqn


def _class_ranges(cls: _Class) -> List[Range]:
    """Token ranges of a class body excluding nested classes."""
    a, b = cls.body
    cuts = sorted((n.index, n.body[1] + 1) for n in cls.nested)
    out = []
    pos = a
    for s, e in cuts:
        if s > pos:
            out.append((pos, s))
        pos = max(pos, e)
    if pos < b:
        out.append((pos, b))
    return out


def _bandana_refs_in(unit: _Unit, cls: Optional[_Class], ranges: Sequence[Range], known: Optional[Set[str]]
                     ) -> List[Tuple[int, str]]:
    """(token index, FQN) of every Bandana type named in the ranges: simple names resolved through imports and
    qualified names written in full."""
    out: List[Tuple[int, str]] = []
    for a, b in ranges:
        k = a
        while k < b:
            tok = unit.tokens[k]
            if tok.kind != 'ident' or unit.t(k - 1) == '.':
                k += 1
                continue
            # qualified name
            j = k
            parts = [tok.text]
            while unit.t(j + 1) == '.' and unit.is_ident(j + 2):
                parts.append(unit.t(j + 2))
                j += 2
            dotted = '.'.join(parts)
            if len(parts) > 2 and catalog.is_bandana_name(dotted) or catalog.is_bamboo_name(dotted) and len(parts) > 2:
                # longest prefix that names a class (first upper-case segment) or the full package
                cut = len(parts)
                for i, p in enumerate(parts):
                    if p[:1].isupper():
                        cut = i + 1
                        break
                name = '.'.join(parts[:cut])
                out.append((k, name))
                k = j + 1
                continue
            if tok.text[:1].isupper():
                fqn = _resolve(tok.text, unit.sf, cls, known)
                if fqn and (catalog.is_bandana_name(fqn) or catalog.is_bamboo_name(fqn)):
                    out.append((k, fqn))
            k = j + 1 if len(parts) > 1 and not tok.text[:1].isupper() else k + 1
    return out


def _java_source_classes(sf: SourceFile, unit: _Unit, ev: _Evaluator) -> None:
    known = ev.index.known
    for cls in unit.classes:
        anns = []
        start_loaded_by = []
        for ann in cls.annotations:
            fqn = _annotation_fqn(ann, unit, cls.outer, known)
            anns.append(fqn or ann.name)
            if fqn in catalog.START_LOADED_ANNOTATIONS:
                start_loaded_by.append('annotation:' + fqn.rsplit('.', 1)[-1])
        field_types = []
        for f in cls.fields:
            c = ev.canon(f.type_text, unit, cls)
            field_types.append(c or f.type_text)
        sig_types = []
        factory_imports = _factory_imports(cls.fields, field_types, unit, cls, known)
        for m in cls.methods:
            if m.kind in ('init', 'clinit'):
                continue
            param_types = []
            for p in m.params:
                c = ev.canon(p.type_text, unit, cls, m)
                sig_types.append(c or p.type_text)
                param_types.append(c or p.type_text)
            factory_imports.extend(_factory_imports(m.params, param_types, unit, cls, known))
            if m.return_type and m.return_type != 'void':
                c = ev.canon(m.return_type, unit, cls, m)
                sig_types.append(c or m.return_type)
        refs = sorted({fqn for _, fqn in _bandana_refs_in(unit, cls, _class_ranges(cls) + [(cls.index, cls.body[0])],
                                                          known) if catalog.is_bandana_name(fqn)})
        extends = _resolve(cls.extends[0], sf, cls, known) if cls.extends else None
        implements = [(_resolve(i, sf, cls, known) or i) for i in cls.implements]
        sups = set(([extends] if extends else []) + implements)
        sc = model.SourceClass(
            name=cls.fqn, file=sf.path, line=cls.line, scope=sf.scope, language=sf.language,
            kind=cls.kind if cls.kind in ('class', 'interface', 'enum', 'record') else 'class',
            annotations=anns, extends=extends or (cls.extends[0] if cls.extends else None), implements=implements,
            spring_managed=bool(start_loaded_by), start_loaded_by=start_loaded_by,
            field_types=field_types, signature_types=sig_types, bandana_types=refs,
            upgrade_task=bool(sups & set(catalog.UPGRADE_TASK_INTERFACES)),
            settings_factory_imports=sorted(set(factory_imports)),
        )
        sf.classes.append(sc)


def _factory_imports(members: Sequence[Any], types: Sequence[str], unit: _Unit, cls: _Class,
                     known: Optional[Set[str]]) -> List[str]:
    """Spring Scanner imports of a plugin-settings factory among fields or parameters, in the form of the Spring
    Scanner index (``<interface>`` or ``<interface>#<bean name>`` when ``@ComponentImport`` or ``@ConfluenceImport``
    names the bean)."""
    out: List[str] = []
    for member, type_name in zip(members, types):
        if type_name not in catalog.PLUGIN_SETTINGS_FACTORIES:
            continue
        for ann in member.annotations:
            if _annotation_fqn(ann, unit, cls, known) not in (catalog.COMPONENT_IMPORT, catalog.CONFLUENCE_IMPORT):
                continue
            names = [unit.tokens[q].value for q in range(*ann.args)
                     if unit.tokens[q].kind == 'string'] if ann.args is not None else []
            out.append(type_name + ('#' + names[0] if names and names[0] else ''))
    return out


def _collect_constants(sf: SourceFile, unit: _Unit) -> None:
    for cls in unit.classes:
        for f in cls.fields:
            if f.init is None:
                continue
            if not ({'static', 'final'} <= f.modifiers):
                continue
            if f.type_text not in ('String', 'java.lang.String'):
                continue
            unit.const_exprs[cls.dotted + '.' + f.name] = (cls, f.init)


def _resolve_constants(files: Sequence[SourceFile], seed: Mapping[str, str]) -> Dict[str, str]:
    """Fixed-point evaluation of every static final String initializer of the given files."""
    index = _Index(files, seed)
    ev = _Evaluator(index)
    pending: Dict[str, Tuple[_Unit, _Class, Range]] = {}
    for f in files:
        unit = getattr(f, '_unit', None)
        if unit is None:
            for key, value in getattr(f, '_lexical_constants', {}).items():
                index.constants.setdefault(key, value)
            continue
        for key, (cls, rng) in unit.const_exprs.items():
            pending[key] = (unit, cls, rng)
    resolved: Dict[str, str] = {}
    changed = True
    while changed and pending:
        changed = False
        for key in list(pending):
            unit, cls, rng = pending[key]
            val = ev.eval_key([_Frame(unit, cls, None, rng[0], None)], 0, rng[0], rng[1])
            if val.kind in ('literal', 'constant') and val.value is not None:
                resolved[key] = val.value
                index.constants[key] = val.value
                del pending[key]
                changed = True
    for f in files:
        for key, value in getattr(f, '_lexical_constants', {}).items():
            resolved.setdefault(key, value)
    return resolved


def build_constant_index(files: Sequence[SourceFile]) -> Dict[str, str]:
    """Every ``static final String`` constant of the files (Kotlin ``const val`` included), resolved across files:
    'com.example.Keys.TITLE' -> value."""
    return _resolve_constants(files, {})


def _java_calls_and_literals(sf: SourceFile, unit: _Unit, ev: _Evaluator) -> None:
    for call in unit.calls:
        tok = unit.tokens[call.index]
        frame = _Frame(unit, call.cls, call.method, call.index, call)
        receiver_text = unit.text_of(*call.receiver) if call.receiver else ''
        receiver_type = None
        if call.receiver:
            receiver_type = _receiver_type(ev, [frame], call)
        cast, target, _ = _flow_type(ev, frame, call)
        sf.calls.append(CallSite(
            line=tok.line, column=tok.column, receiver=receiver_text, receiver_type=receiver_type, method=call.name,
            args=[unit.text_of(x, y) for x, y in call.args], enclosing_class=call.cls.fqn,
            enclosing_member=call.method.signature() if call.method else None, cast_type=cast, target_type=target,
            snippet=unit.snippet(tok.line)))
    for k, tok in enumerate(unit.tokens):
        if tok.kind == 'string':
            cls = _class_at(unit, k)
            sf.literals.append(Literal(tok.line, tok.column, tok.value, cls.fqn if cls else None))


def _class_at(unit: _Unit, k: int) -> Optional[_Class]:
    best = None
    for cls in unit.classes:
        if cls.index <= k < cls.body[1]:
            if best is None or cls.index > best.index:
                best = cls
    return best


def _receiver_type(ev: _Evaluator, frames: List[_Frame], call: _JCall) -> Optional[str]:
    unit = frames[0].unit
    if call.receiver is None:
        return None
    a, b = call.receiver
    text = unit.text_of(a, b)
    # 'Outer.this.field' and 'super.field' are expressions, not type names: typed by type_of below
    qualified_self = any(unit.t(q) in ('this', 'super') for q in range(a, b))
    if text[:1].isupper() and not qualified_self and \
            all(unit.is_ident(q) or unit.t(q) == '.' for q in range(a, b)):
        fqn = _resolve(text, unit.sf, call.cls, ev.index.known)
        last = text.rsplit('.', 1)[-1]
        looks_like_type = not (last.isupper() or (last.upper() == last and '_' in last))
        if fqn is not None and (ev.index.cls(fqn) is not None or fqn in _KNOWN_EXTERNAL or
                                ('.' in fqn and looks_like_type)):
            if ev.local(_Frame(unit, call.cls, call.method, a, None), text) is None and \
                    ev.field_of(call.cls, text) is None:
                return fqn
    return ev.type_of(frames, 0, a, b)


def _flow_type(ev: _Evaluator, frame: _Frame, call: _JCall) -> Tuple[Optional[str], Optional[str], bool]:
    """(cast type, assignment or declaration target type, value flows to 'return') of a call expression."""
    unit = frame.unit
    start = call.receiver[0] if call.receiver else call.index
    end = call.close
    # widen through pass-through calls and parentheses
    while True:
        if unit.t(start - 1) == '(' and unit.match.get(start - 1) == end + 1:
            start -= 1
            end += 1
            continue
        if unit.t(start - 1) == '(' and unit.t(start - 2) in _PASS_THROUGH:
            open_ = start - 2 + 1
            close = unit.match[open_]
            args = unit.split_commas(open_ + 1, close)
            if args and args[0][0] == start:
                name_idx = start - 2
                head = _chain_start(unit, name_idx) if unit.t(name_idx - 1) == '.' else name_idx
                if head is None:
                    break
                start = head
                end = close
                continue
        break
    cast = None
    if unit.t(start - 1) == ')':
        o = unit.match[start - 1]
        parsed = unit.parse_type(o + 1)
        before = unit.t(o - 1)
        if parsed is not None and parsed[1] == start - 1 and not (unit.is_ident(o - 1) and before not in (
                'return', 'yield', 'case', 'else', 'throw')) and before not in (')', ']'):
            cast = ev.canon(parsed[0], unit, frame.cls, frame.method)
            if cast is None:
                cast = parsed[0]
            start = o
            while unit.t(start - 1) == '(' and unit.match.get(start - 1, -1) > end:
                end = unit.match[start - 1]
                start -= 1
    target = None
    flows_to_return = False
    prev = unit.t(start - 1)
    after = unit.t(end + 1)
    if after == '.' and cast is None:
        return None, None, False
    if prev == '=' and unit.is_ident(start - 2):
        name = unit.t(start - 2)
        loc = ev.local(_Frame(unit, frame.cls, frame.method, start, None), name)
        if loc is not None and loc.index == start - 2:
            target = ev.canon(loc.type_text, unit, frame.cls, frame.method) if loc.type_text else None
            if target == 'java.lang.Object' and frame.method is not None and frame.method.body is not None:
                target = _instanceof_after(ev, unit, frame, name, start)
        elif loc is not None:
            target = ev.canon(loc.type_text, unit, frame.cls, frame.method) if loc.type_text else None
        else:
            found = ev.field_of(frame.cls, name)
            if found is not None:
                target = ev.canon(found[0].type_text, found[1] or unit, found[0].cls)
            elif frame.method is None:
                pass
    elif prev == 'return' and frame.method is not None and not _in_nested_function(unit, frame.method, start):
        flows_to_return = True
        rt = ev.canon(frame.method.return_type, unit, frame.cls, frame.method) if frame.method.return_type else None
        if rt not in (None, 'java.lang.Object'):
            target = rt
    if target == 'java.lang.Object':
        target = None
    if cast == 'java.lang.Object':
        cast = None
    return cast, target, flows_to_return and cast is None and target is None


def _in_nested_function(unit: _Unit, method: _Method, k: int) -> bool:
    """True when token k sits in a lambda body or an anonymous-class method inside the method's body."""
    if method.body is None:
        return False
    a, b = method.body
    q = k - 1
    while q >= a:
        if unit.t(q) == '}' and q in unit.match:
            q = unit.match[q] - 1
            continue
        if unit.t(q) == '{' and unit.match.get(q, -1) >= k:
            before = unit.t(q - 1)
            if before == '->':
                return True
            if before == ')':
                o = unit.match[q - 1]
                if unit.is_ident(o - 1) and unit.t(o - 1) not in _JAVA_KEYWORDS and \
                        (unit.is_ident(o - 2) or unit.t(o - 2) in ('>', ']')) and \
                        unit.t(o - 2) not in _STATEMENT_KEYWORDS:
                    return True
        q -= 1
    return False


def _instanceof_after(ev: _Evaluator, unit: _Unit, frame: _Frame, name: str, start: int) -> Optional[str]:
    assert frame.method is not None and frame.method.body is not None
    a, b = frame.method.body
    for k in range(start, b - 2):
        if unit.t(k) == name and unit.t(k + 1) == 'instanceof':
            parsed = unit.parse_type(k + 2)
            if parsed is not None:
                return ev.canon(parsed[0], unit, frame.cls, frame.method)
    return None


# =====================================================================================================================
# Lexical languages
# =====================================================================================================================

_LEX_CLASS_WORDS = ('class', 'interface', 'object', 'trait')


def _parse_lexical(sf: SourceFile, text: str, tokens: List[Token]) -> None:
    lines = masked_lines(text, tokens)
    imports: List[_Import] = []
    n = len(tokens)
    k = 0
    match: Dict[int, int] = {}
    stack: List[int] = []
    for i, tok in enumerate(tokens):
        if tok.kind != 'op':
            continue
        if tok.text in '([{':
            stack.append(i)
        elif tok.text in ')]}' and stack:
            o = stack.pop()
            match[o] = i
            match[i] = o
    sf._lex_match = match  # type: ignore[attr-defined]
    while k < n:
        tok = tokens[k]
        if tok.kind == 'ident' and tok.text == 'package' and not sf.package:
            j = k + 1
            parts = []
            while j < n and tokens[j].line == tok.line and (tokens[j].kind == 'ident' or tokens[j].text == '.'):
                parts.append(tokens[j].text)
                j += 1
            sf.package = ''.join(parts)
            k = j
            continue
        if tok.kind == 'ident' and tok.text == 'import' and (k == 0 or tokens[k - 1].line != tok.line
                                                             or tokens[k - 1].text == ';'):
            j = k + 1
            static = False
            if j < n and tokens[j].text == 'static':
                static = True
                j += 1
            parts = []
            while j < n and tokens[j].line == tok.line and (tokens[j].kind == 'ident' or tokens[j].text in ('.', '*')):
                parts.append(tokens[j].text)
                j += 1
            base = ''.join(parts)
            if j < n and tokens[j].text == '{' and tokens[j].line == tok.line:
                close = match.get(j, j)
                inner = tokens[j + 1:close]
                q = 0
                while q < len(inner):
                    if inner[q].kind == 'ident':
                        name = inner[q].text
                        alias = None
                        if q + 2 < len(inner) and inner[q + 1].text == '=>' and inner[q + 2].kind == 'ident':
                            alias = inner[q + 2].text
                            q += 2
                        if name == '_':
                            imports.append(_Import(base + '*', static, True, None, tok.line, tok.column))
                        else:
                            imports.append(_Import(base + name, static, False, alias, tok.line, tok.column))
                    q += 1
                j = close + 1
            else:
                alias = None
                if j + 1 < n and tokens[j].text == 'as' and tokens[j + 1].kind == 'ident':
                    alias = tokens[j + 1].text
                    j += 2
                if base.endswith('._'):
                    base = base[:-1] + '*'
                imports.append(_Import(base, static, base.endswith('.*'), alias, tok.line, tok.column))
            k = j
            continue
        k += 1
    sf._imports = imports  # type: ignore[attr-defined]
    sf.imports = [('static ' if imp.static else '') + imp.name for imp in imports]
    sf._lines = lines  # type: ignore[attr-defined]
    # classes
    containers: List[Tuple[int, int, str, str]] = []    # (open index, close index, fqn, dotted)
    lexical_constants: Dict[str, str] = {}
    for i, tok in enumerate(tokens):
        if tok.kind != 'ident' or tok.text not in _LEX_CLASS_WORDS:
            continue
        if i > 0 and tokens[i - 1].text in ('.', '::'):
            continue
        j = i + 1
        name = None
        if j < n and tokens[j].kind == 'ident' and tokens[j].text not in ('{', ':'):
            name = tokens[j].text
            j += 1
        companion = i > 0 and tokens[i - 1].text == 'companion'
        if name is None and not companion:
            continue
        # annotations and modifiers before the keyword
        anns: List[str] = []
        q = i - 1
        while q >= 0 and (tokens[q].kind == 'ident' or tokens[q].text in ('@', '.', ')')):
            if tokens[q].text == ')' and q in match:
                q = match[q] - 1
                continue
            if tokens[q].text == '@' and q + 1 < n:
                parts = [tokens[q + 1].text]
                r = q + 2
                while r + 1 < n and tokens[r].text == '.' and tokens[r + 1].kind == 'ident':
                    parts.append(tokens[r + 1].text)
                    r += 2
                anns.insert(0, '.'.join(parts))
            if tokens[q].line != tok.line and tokens[q].text != '@' and (q == 0 or tokens[q - 1].text != '@') \
                    and tokens[q].text not in ('public', 'private', 'internal', 'open', 'abstract', 'final', 'data',
                                               'sealed', 'enum', 'annotation', 'case', 'companion', 'inner',
                                               'protected', 'static', 'implicit', 'value') \
                    and not (q + 1 < n and tokens[q + 1].text == '.'):
                break
            q -= 1
        # supertypes up to the body
        supers: List[str] = []
        body_open = None
        r = j
        if r < n and tokens[r].text == '<':
            depth = 0
            while r < n:
                if tokens[r].text == '<':
                    depth += 1
                elif tokens[r].text == '>':
                    depth -= 1
                    if depth == 0:
                        r += 1
                        break
                r += 1
        while r < n:
            tx = tokens[r].text
            if tx == '{':
                body_open = r
                break
            if tx in ('(', '[') and r in match:
                r = match[r] + 1
                continue
            if tokens[r].kind == 'ident' and tx not in ('extends', 'implements', 'with', 'constructor', 'where',
                                                        'private', 'internal', 'protected', 'public', 'val', 'var'):
                if r > j and tokens[r - 1].text in (':', ',', 'extends', 'implements', 'with'):
                    parts = [tx]
                    s = r
                    while s + 2 < n and tokens[s + 1].text == '.' and tokens[s + 2].kind == 'ident':
                        parts.append(tokens[s + 2].text)
                        s += 2
                    supers.append('.'.join(parts))
                    r = s + 1
                    continue
            if tx in (';', '}') or (tokens[r].kind == 'ident' and tx in _LEX_CLASS_WORDS + ('fun', 'def', 'val',
                                                                                          'var') and r > j):
                break
            r += 1
        close = match.get(body_open, n) if body_open is not None else i
        outer = None
        for c in reversed(containers):
            if c[0] < i < c[1]:
                outer = c
                break
        sname = name or 'Companion'
        if outer is None:
            dotted = (sf.package + '.' + sname) if sf.package else sname
            fqn = dotted
        else:
            dotted = outer[3] + '.' + sname
            fqn = outer[2] + '$' + sname
        if body_open is not None:
            containers.append((body_open, close, fqn, dotted))
        if companion and outer is not None:
            containers[-1] = (body_open if body_open is not None else i, close, outer[2], outer[3]) \
                if body_open is not None else containers[-1]
            continue
        resolved_anns = [(_resolve(a, sf, None, None) or a) for a in anns]
        start_loaded_by = ['annotation:' + a.rsplit('.', 1)[-1] for a in resolved_anns
                           if a in catalog.START_LOADED_ANNOTATIONS]
        resolved_supers = [(_resolve(s, sf, None, None) or s) for s in supers]
        hi = close if body_open is not None else i
        refs = set()
        for q2 in range(i, min(max(hi, j), n)):
            t2 = tokens[q2]
            if t2.kind == 'ident' and t2.text[:1].isupper():
                fq = _resolve(t2.text, sf, None, None)
                if fq and catalog.is_bandana_name(fq):
                    refs.add(fq)
        for s in resolved_supers:
            if catalog.is_bandana_name(s):
                refs.add(s)
        kind = 'interface' if tok.text in ('interface', 'trait') else 'object' if tok.text == 'object' else 'class'
        if kind == 'class' and i > 0 and tokens[i - 1].text == 'enum':
            kind = 'enum'
        sf.classes.append(model.SourceClass(
            name=fqn, file=sf.path, line=tokens[j - 1].line if name else tok.line, scope=sf.scope,
            language=sf.language, kind=kind, annotations=resolved_anns,
            extends=resolved_supers[0] if resolved_supers else None,
            implements=resolved_supers[1:] if len(resolved_supers) > 1 else [],
            spring_managed=bool(start_loaded_by), start_loaded_by=start_loaded_by, field_types=[],
            signature_types=[], bandana_types=sorted(refs),
            upgrade_task=bool(set(resolved_supers) & set(catalog.UPGRADE_TASK_INTERFACES))))
    # Kotlin const val
    for i, tok in enumerate(tokens):
        if tok.text == 'const' and i + 4 < n and tokens[i + 1].text == 'val' and tokens[i + 2].kind == 'ident':
            q = i + 3
            if tokens[q].text == ':':
                q += 2
            if q + 1 < n and tokens[q].text == '=' and tokens[q + 1].kind == 'string' and not tokens[q + 1].template:
                owner = None
                for c in reversed(containers):
                    if c[0] < i < c[1]:
                        owner = c[3]
                        break
                if owner:
                    lexical_constants[owner + '.' + tokens[i + 2].text] = tokens[q + 1].value
    sf._lexical_constants = lexical_constants  # type: ignore[attr-defined]
    sf.constants = dict(lexical_constants)
    sf._containers = containers  # type: ignore[attr-defined]
    for k, tok in enumerate(tokens):
        if tok.kind == 'string':
            owner = None
            for c in reversed(containers):
                if c[0] < k < c[1]:
                    owner = c[2]
                    break
            sf.literals.append(Literal(tok.line, tok.column, tok.value, owner))


# =====================================================================================================================
# Findings
# =====================================================================================================================

class _Emitter:
    def __init__(self, index: _Index, ev: _Evaluator) -> None:
        self.index = index
        self.ev = ev
        self.findings: List[model.Finding] = []
        self.enclosing: Dict[str, model.EnclosingClass] = {}
        self.source_classes: Dict[str, model.SourceClass] = {}
        for f in index.files:
            for sc in f.classes:
                self.source_classes[sc.name] = sc

    def enclosing_class(self, fqn: Optional[str]) -> Optional[model.EnclosingClass]:
        if fqn is None:
            return None
        sc = self.source_classes.get(fqn)
        implements_bandana = False
        upgrade = False
        spring = False
        if sc is not None:
            sups = ([sc.extends] if sc.extends else []) + list(sc.implements)
            implements_bandana = any(catalog.is_bandana_name(s) for s in sups if s)
            upgrade = sc.upgrade_task
            spring = sc.spring_managed
        ec = model.EnclosingClass(name=fqn, spring_managed=spring, implements_bandana=implements_bandana,
                                  upgrade_task=upgrade)
        return ec

    def emit(self, code: str, sf: SourceFile, line: int, column: int, snippet: str, *, symbol: Optional[str] = None,
             cls: Optional[str] = None, member: Optional[str] = None, context: Optional[model.ContextFact] = None,
             key: Optional[model.KeyFact] = None, value_type: Optional[str] = None,
             literal_write: Optional[str] = None, facts: Optional[Dict[str, Any]] = None) -> model.Finding:
        assert code in catalog.FINDING_CODES, code
        finding = model.Finding(
            id='', code=code, file=sf.path, line=line, column=column, snippet=snippet[:SNIPPET_LIMIT],
            scope=sf.scope, language=sf.language, symbol=symbol, enclosing_class=self.enclosing_class(cls),
            member=member, context=context, key=key, value_type=value_type, literal_write=literal_write,
            facts=dict(facts or {}))
        self.findings.append(finding)
        return finding


def _lines_of(sf: SourceFile) -> List[str]:
    unit = getattr(sf, '_unit', None)
    if unit is not None:
        return unit.lines
    return getattr(sf, '_lines', [])


def snippet_at(sf: SourceFile, line: int) -> str:
    """The snippet of a line of a parsed file, with every literal masked (see ``masked_lines``)."""
    return _snippet_of(_lines_of(sf), line)


def _import_findings(em: _Emitter, sf: SourceFile, imports: Sequence[_Import], bandana_file: bool) -> None:
    lines = _lines_of(sf)
    for imp in imports:
        name = imp.name
        type_name = name
        if imp.static and not imp.wildcard:
            type_name = name.rsplit('.', 1)[0]
        elif imp.static and imp.wildcard:
            type_name = name[:-2]
        snippet = _snippet_of(lines, imp.line)
        if catalog.is_bamboo_name(name):
            em.emit('bamboo.signal', sf, imp.line, imp.column, snippet, symbol=type_name)
            continue
        if catalog.is_bandana_name(name):
            code = 'type.internal' if catalog.is_internal_name(type_name) else 'type.public'
            em.emit(code, sf, imp.line, imp.column, snippet, symbol=type_name, facts={'type': type_name})
            continue
        if any(catalog._in_package(type_name.rstrip('.*'), p) for p in catalog.XSTREAM_PACKAGES) or \
                type_name.rsplit('.', 1)[-1] in catalog.XSTREAM_SIMPLE_NAMES:
            em.emit('xstream.direct', sf, imp.line, imp.column, snippet, symbol=type_name, facts={'type': type_name})
            continue
        if bandana_file:
            for pkg in catalog.JSON_PACKAGES:
                if catalog._in_package(type_name.rstrip('.*'), pkg):
                    em.emit('json.library', sf, imp.line, imp.column, snippet, symbol=type_name,
                            facts={'library': pkg})
                    break
            else:
                if type_name.rsplit('.', 1)[-1] in catalog.JSON_SIMPLE_NAMES:
                    em.emit('json.library', sf, imp.line, imp.column, snippet, symbol=type_name,
                            facts={'library': type_name.rsplit('.', 1)[-1]})
                elif type_name in catalog.CONTENT_PROPERTY_TYPES:
                    em.emit('store.content-property', sf, imp.line, imp.column, snippet, symbol=type_name)


def _literal_findings(em: _Emitter, sf: SourceFile, tokens: Sequence[Token], consumed: Set[int],
                      class_at, bandana_file: bool) -> None:
    lines = _lines_of(sf)
    for k, tok in enumerate(tokens):
        if tok.kind != 'string':
            continue
        value = tok.value
        cls = class_at(k)
        snippet = _snippet_of(lines, tok.line)
        if k not in consumed and is_bandana_literal(value):
            em.emit('acquire.reflective', sf, tok.line, tok.column, snippet, cls=cls, facts={'literal': value})
        if is_bandana_sql(value):
            em.emit('sql.bandana', sf, tok.line, tok.column, snippet, cls=cls)
        if value in catalog.CONFLUENCE_OWNED_KEYS:
            em.emit('key.confluence-owned', sf, tok.line, tok.column, snippet, cls=cls,
                    facts={'ownedKey': value, 'prefix': False})
        elif value.startswith(catalog.PLUGIN_SETTINGS_PREFIX):
            em.emit('key.confluence-owned', sf, tok.line, tok.column, snippet, cls=cls,
                    facts={'ownedKey': catalog.PLUGIN_SETTINGS_PREFIX, 'prefix': True})


def _lexical_findings(em: _Emitter, sf: SourceFile) -> None:
    tokens: List[Token] = sf._tokens  # type: ignore[attr-defined]
    imports: List[_Import] = sf._imports  # type: ignore[attr-defined]
    lines = _lines_of(sf)
    match: Dict[int, int] = sf._lex_match  # type: ignore[attr-defined]
    containers = sf._containers  # type: ignore[attr-defined]

    def class_at(k: int) -> Optional[str]:
        for c in reversed(containers):
            if c[0] < k < c[1]:
                return c[2]
        return sf.classes[0].name if sf.classes else None

    import_lines = {imp.line for imp in imports}
    uses_bandana = any(catalog.is_bandana_name(imp.name) for imp in imports)
    # qualified Bandana names written in code
    n = len(tokens)
    k = 0
    while k < n:
        tok = tokens[k]
        if tok.kind == 'ident' and tok.line not in import_lines and (k == 0 or tokens[k - 1].text != '.'):
            parts = [tok.text]
            j = k
            while j + 2 < n and tokens[j + 1].text == '.' and tokens[j + 2].kind == 'ident':
                parts.append(tokens[j + 2].text)
                j += 2
            dotted = '.'.join(parts)
            if len(parts) > 2 and (catalog.is_bandana_name(dotted) or catalog.is_bamboo_name(dotted)):
                cut = len(parts)
                for i, p in enumerate(parts):
                    if p[:1].isupper():
                        cut = i + 1
                        break
                name = '.'.join(parts[:cut])
                snippet = _snippet_of(lines, tok.line)
                if catalog.is_bamboo_name(name):
                    em.emit('bamboo.signal', sf, tok.line, tok.column, snippet, symbol=name, cls=class_at(k))
                else:
                    uses_bandana = True
                    code = 'type.internal' if catalog.is_internal_name(name) else 'type.public'
                    em.emit(code, sf, tok.line, tok.column, snippet, symbol=name, cls=class_at(k),
                            facts={'type': name})
                k = j + 1
                continue
        k += 1
    _import_findings(em, sf, imports, uses_bandana)
    _literal_findings(em, sf, tokens, set(), class_at, uses_bandana)
    # annotation-based acquisitions
    for k, tok in enumerate(tokens):
        if tok.text != '@' or k + 1 >= n or tokens[k + 1].kind != 'ident':
            continue
        parts = [tokens[k + 1].text]
        j = k + 2
        while j + 1 < n and tokens[j].text == '.' and tokens[j + 1].kind == 'ident':
            parts.append(tokens[j + 1].text)
            j += 2
        ann = _resolve('.'.join(parts), sf, None, None)
        if ann not in (catalog.COMPONENT_IMPORT, catalog.CONFLUENCE_IMPORT) and ann not in catalog.INJECT_ANNOTATIONS:
            continue
        if j < n and tokens[j].text == '(' and j in match:
            j = match[j] + 1
        targets: List[Tuple[int, str]] = []
        if j < n and tokens[j].text == 'constructor' and j + 1 < n and tokens[j + 1].text == '(':
            close = match.get(j + 1, j + 1)
            for q in range(j + 2, close):
                if tokens[q].kind == 'ident' and tokens[q].text[:1].isupper():
                    fq = _resolve(tokens[q].text, sf, None, None)
                    if fq and catalog.is_bandana_name(fq):
                        targets.append((q, 'param'))
        else:
            depth = 0
            for q in range(j, min(n, j + 16)):
                tx = tokens[q].text
                if tx in ('(', '[', '{'):
                    depth += 1
                    if tx == '{':
                        break
                elif tx in (')', ']'):
                    if depth == 0:
                        break
                    depth -= 1
                elif tx in (',', ';', '=') and depth == 0:
                    break
                elif tokens[q].kind == 'ident' and tx[:1].isupper():
                    fq = _resolve(tx, sf, None, None)
                    if fq and catalog.is_bandana_name(fq):
                        inside = any(o < k and match.get(o, -1) > k for o in match if tokens[o].text == '(')
                        targets.append((q, 'param' if inside else 'field'))
                        break
        snippet = _snippet_of(lines, tok.line)
        simple = parts[-1]
        for q, target in targets:
            if ann == catalog.COMPONENT_IMPORT:
                em.emit('acquire.component-import', sf, tok.line, tok.column, snippet, cls=class_at(k),
                        symbol=_resolve(tokens[q].text, sf, None, None), facts={'target': target, 'qualifier': None})
            elif ann == catalog.CONFLUENCE_IMPORT:
                em.emit('acquire.confluence-import', sf, tok.line, tok.column, snippet, cls=class_at(k),
                        symbol=_resolve(tokens[q].text, sf, None, None), facts={'target': target})
            else:
                em.emit('acquire.inject', sf, tok.line, tok.column, snippet, cls=class_at(k),
                        symbol=_resolve(tokens[q].text, sf, None, None),
                        facts={'annotation': simple, 'target': target})
    # setter declarations
    for k, tok in enumerate(tokens):
        if tok.kind != 'ident' or not tok.text.startswith('set') or len(tok.text) < 4 or not tok.text[3].isupper():
            continue
        if k + 1 >= n or tokens[k + 1].text != '(' or k == 0:
            continue
        if tokens[k - 1].text not in ('fun', 'def', 'void') and not (tokens[k - 1].kind == 'ident'
                                                                     and tokens[k - 1].text in ('public', 'private',
                                                                                                'protected')):
            continue
        close = match.get(k + 1, k + 1)
        for q in range(k + 2, close):
            if tokens[q].kind == 'ident' and tokens[q].text[:1].isupper():
                fq = _resolve(tokens[q].text, sf, None, None)
                if fq and catalog.is_bandana_name(fq):
                    em.emit('acquire.setter', sf, tok.line, tok.column, _snippet_of(lines, tok.line),
                            cls=class_at(k), symbol=fq, facts={'setter': tok.text})
                    break


# ---------------------------------------------------------------------------------------------------------------------
# Java findings
# ---------------------------------------------------------------------------------------------------------------------

_BANDANA_CALL_CODES = {'getValue': 'read.value', 'getKeys': 'read.keys', 'setValue': 'write.set',
                       'removeValue': 'write.remove'}
_BANDANA_CALL_ARITY = {'getValue': (2, 3), 'getKeys': (1,), 'setValue': (3,), 'removeValue': (2,)}


@dataclass
class _DataHit:
    code: str
    sf: SourceFile
    frames: List[_Frame]
    call: _JCall
    ctx: Optional[_CtxVal]
    key: Optional[_KeyVal]
    value_type: Optional[str]
    literal_write: Optional[str]
    symbol: str
    facts: Dict[str, Any]


class _JavaScanner:
    def __init__(self, em: _Emitter, sf: SourceFile) -> None:
        self.em = em
        self.ev = em.ev
        self.index = em.index
        self.sf = sf
        self.unit: _Unit = sf._unit  # type: ignore[attr-defined]
        self.consumed: Set[int] = set()
        self.data_hits: List[_DataHit] = []

    def known(self) -> Set[str]:
        return self.index.known

    def canon(self, text: Optional[str], cls: Optional[_Class], method: Optional[_Method] = None) -> Optional[str]:
        return self.ev.canon(text, self.unit, cls, method)

    def ann_fqn(self, ann: _Annotation, cls: Optional[_Class]) -> Optional[str]:
        return _annotation_fqn(ann, self.unit, cls, self.known())

    def class_at(self, k: int) -> Optional[str]:
        c = _class_at(self.unit, k)
        return c.fqn if c else None

    def tok(self, k: int) -> Token:
        return self.unit.tokens[k]

    def snippet(self, line: int) -> str:
        return self.unit.snippet(line)

    def run(self) -> None:
        unit = self.unit
        uses_bandana = bool(_bandana_refs_in(unit, None, [(0, len(unit.tokens))], self.known())) or any(
            catalog.is_bandana_name(i.name) for i in unit.imports)
        self.uses_bandana = uses_bandana
        _import_findings(self.em, self.sf, unit.imports, uses_bandana)
        self.qualified_type_uses()
        for cls in unit.classes:
            self.class_findings(cls)
            self.acquisitions(cls)
        self.call_findings()
        self.method_ref_findings()
        _literal_findings(self.em, self.sf, unit.tokens, self.consumed, self.class_at, uses_bandana)
        self.keys_constants()

    # ----- types -------------------------------------------------------------------------------------------------

    def qualified_type_uses(self) -> None:
        unit = self.unit
        ranges = [(unit.import_range_end, len(unit.tokens))]
        seen: Set[int] = set()
        for k, fqn in _bandana_refs_in(unit, None, ranges, self.known()):
            tok = self.tok(k)
            if tok.text[:1].isupper():
                continue    # simple names: the import is the finding
            if k in seen:
                continue
            seen.add(k)
            snippet = self.snippet(tok.line)
            if catalog.is_bamboo_name(fqn):
                self.em.emit('bamboo.signal', self.sf, tok.line, tok.column, snippet, symbol=fqn,
                             cls=self.class_at(k))
                continue
            code = 'type.internal' if catalog.is_internal_name(fqn) else 'type.public'
            self.em.emit(code, self.sf, tok.line, tok.column, snippet, symbol=fqn, cls=self.class_at(k),
                         facts={'type': fqn})

    def class_findings(self, cls: _Class) -> None:
        unit = self.unit
        ev = self.ev
        sups = ev.supertypes(cls, unit)
        direct = [(_resolve(s, unit.sf, cls, self.known()) or s) for s in cls.extends + cls.implements]
        snippet = self.snippet(cls.line)
        if any(s in catalog.CONTEXT_INTERFACES or s in catalog.CONTEXT_CLASSES for s in sups):
            key, parent_null, serializer_factory = ev.app_context(cls, unit)
            self.em.emit('type.context-impl', self.sf, cls.line, cls.column, snippet, cls=cls.fqn,
                         symbol=next((s for s in direct if catalog.is_bandana_name(s)), None),
                         facts={'contextKey': model.to_json(self.key_fact(key)), 'parentNull': parent_null,
                                'serializerFactory': serializer_factory})
        if catalog.BANDANA_SERIALIZER in sups:
            self.em.emit('type.serializer', self.sf, cls.line, cls.column, snippet, cls=cls.fqn,
                         symbol=catalog.BANDANA_SERIALIZER,
                         facts={'codecCalls': self.codec_calls(cls), 'usedDirectly': self.used_directly(cls)})
        if catalog.BANDANA_SERIALIZER_FACTORY in sups:
            self.em.emit('type.serializer-factory', self.sf, cls.line, cls.column, snippet, cls=cls.fqn,
                         symbol=catalog.BANDANA_SERIALIZER_FACTORY)
        # ConfluenceBandanaRecord use
        refs = _bandana_refs_in(unit, cls, _class_ranges(cls), self.known())
        record_refs = [k for k, fqn in refs if fqn == catalog.CONFLUENCE_BANDANA_RECORD]
        if record_refs:
            k = record_refs[0]
            tok = self.tok(k)
            self.em.emit('type.record', self.sf, tok.line, tok.column, self.snippet(tok.line), cls=cls.fqn,
                         symbol=catalog.CONFLUENCE_BANDANA_RECORD, facts={'persisted': self.record_persisted()})

    def record_persisted(self) -> bool:
        unit = self.unit
        for imp in unit.imports:
            if imp.name in ('org.hibernate.Session', 'org.hibernate.query.Query') or \
                    imp.name.endswith('ConfluenceBandanaRecordDao'):
                return True
        for tok in unit.tokens:
            if tok.kind == 'string' and _HQL_RECORD.search(tok.value):
                return True
            if tok.kind == 'ident' and tok.text in ('ConfluenceBandanaRecordDao', 'HibernateTemplate'):
                return True
        return False

    def codec_calls(self, cls: _Class) -> Dict[str, List[str]]:
        out: Dict[str, List[str]] = {'serialize': [], 'deserialize': []}
        for call in self.unit.calls:
            if call.cls is not cls or call.method is None or call.method.name not in out:
                continue
            frame = _Frame(self.unit, cls, call.method, call.index, call)
            owner = None
            if call.receiver is not None:
                owner = _receiver_type(self.ev, [frame], call)
                if owner is None:
                    owner = self.unit.text_of(*call.receiver)
            else:
                owner = cls.fqn
            symbol = '{}#{}'.format(_base(owner) or owner, call.name)
            if symbol not in out[call.method.name]:
                out[call.method.name].append(symbol)
        return out

    def used_directly(self, cls: _Class) -> bool:
        for unit in self.index.units:
            toks = unit.tokens
            for k, tok in enumerate(toks):
                if tok.text != 'new':
                    continue
                parsed = unit.parse_type(k + 1)
                if parsed is None:
                    continue
                owner = _class_at(unit, k)
                fqn = _resolve(parsed[0], unit.sf, owner, self.known())
                if fqn != cls.dotted:
                    continue
                member = _member_at(unit, k)
                if member is not None and member.name == 'getSerializer':
                    continue
                return True
            for call in unit.calls:
                if call.name not in ('serialize', 'deserialize') or call.receiver is None:
                    continue
                if call.cls is cls:
                    continue
                rt = _receiver_type(self.ev, [_Frame(unit, call.cls, call.method, call.index, call)], call)
                if _base(rt) in (catalog.BANDANA_SERIALIZER, cls.dotted):
                    return True
        return False

    # ----- acquisitions ------------------------------------------------------------------------------------------

    def bandana_type(self, text: str, cls: _Class, method: Optional[_Method] = None) -> Optional[str]:
        c = self.canon(text, cls, method)
        base = _base(c)
        if base and catalog.is_bandana_name(base):
            return base
        return None

    def acquisitions(self, cls: _Class) -> None:
        for f in cls.fields:
            btype = self.bandana_type(f.type_text, cls)
            if btype is None:
                continue
            self.annotated_acquisition(f.annotations, cls, None, 'field', btype, f.line, f.column, f.name)
        for m in cls.methods:
            if m.kind in ('init', 'clinit'):
                continue
            m_anns = {self.ann_fqn(a, cls): a for a in m.annotations}
            inject_on_member = next((a for fq, a in m_anns.items() if fq in catalog.INJECT_ANNOTATIONS), None)
            bandana_params = [(p, self.bandana_type(p.type_text, cls, m)) for p in m.params]
            bandana_params = [(p, t) for p, t in bandana_params if t]
            is_setter = (not m.is_ctor and m.name.startswith('set') and len(m.name) > 3 and m.name[3].isupper()
                         and len(m.params) == 1)
            if is_setter and bandana_params or (m.name == 'setBandanaManager' and not m.is_ctor):
                self.em.emit('acquire.setter', self.sf, m.line, m.column, self.snippet(m.line), cls=cls.fqn,
                             member=m.signature(), symbol=bandana_params[0][1] if bandana_params else None,
                             facts={'setter': m.name})
                continue
            for p, btype in bandana_params:
                if self.annotated_acquisition(p.annotations, cls, m, 'param', btype, p.line, p.column, p.name):
                    continue
                if inject_on_member is not None:
                    self.em.emit('acquire.inject', self.sf, p.line, p.column, self.snippet(p.line), cls=cls.fqn,
                                 member=m.signature(), symbol=btype,
                                 facts={'annotation': inject_on_member.simple, 'target': 'param'})
                elif m.is_ctor:
                    self.em.emit('acquire.constructor-param', self.sf, p.line, p.column, self.snippet(p.line),
                                 cls=cls.fqn, member=m.signature(), symbol=btype)

    def annotated_acquisition(self, annotations: Sequence[_Annotation], cls: _Class, method: Optional[_Method],
                              target: str, btype: str, line: int, column: int, name: str) -> bool:
        fqns = [(self.ann_fqn(a, cls), a) for a in annotations]
        member = method.signature() if method else None
        qualifier = None
        for fq, a in fqns:
            if fq in catalog.QUALIFIER_ANNOTATIONS or (fq in ('javax.inject.Named', 'jakarta.inject.Named')):
                if a.args is not None:
                    vals = [self.tok(q).value for q in range(*a.args) if self.tok(q).kind == 'string']
                    if vals:
                        qualifier = vals[0]
        for fq, a in fqns:
            if fq == catalog.COMPONENT_IMPORT:
                self.em.emit('acquire.component-import', self.sf, a.line, a.column, self.snippet(a.line),
                             cls=cls.fqn, member=member, symbol=btype, facts={'target': target, 'qualifier': qualifier})
                return True
        for fq, a in fqns:
            if fq == catalog.CONFLUENCE_IMPORT:
                self.em.emit('acquire.confluence-import', self.sf, a.line, a.column, self.snippet(a.line),
                             cls=cls.fqn, member=member, symbol=btype, facts={'target': target})
                return True
        for fq, a in fqns:
            if fq in catalog.INJECT_ANNOTATIONS:
                self.em.emit('acquire.inject', self.sf, a.line, a.column, self.snippet(a.line), cls=cls.fqn,
                             member=member, symbol=btype, facts={'annotation': a.simple, 'target': target})
                return True
        return False

    # ----- calls -------------------------------------------------------------------------------------------------

    def call_findings(self) -> None:
        unit = self.unit
        ev = self.ev
        bandana_classes: Set[int] = set()
        for call in unit.calls:
            frame = _Frame(unit, call.cls, call.method, call.index, call)
            tok = self.tok(call.index)
            member = call.method.signature() if call.method else None
            name = call.name
            args = call.args
            # lookups
            if name in ('getComponent', 'getBean', 'getComponentOfType', 'getOsgiComponentOfType',
                        'autowireComponent'):
                self.lookup_call(call, frame, tok, member)
            if name == 'createSettingsForNamespace':
                self.em.emit('namespace-method', self.sf, tok.line, tok.column, self.snippet(tok.line),
                             cls=call.cls.fqn, member=member)
            rtype = _receiver_type(ev, [frame], call) if call.receiver is not None else None
            rbase = _base(rtype)
            if call.receiver is None:
                sups = ev.supertypes(call.cls, unit)
                if any(s in catalog.MANAGER_TYPES for s in sups):
                    rbase = next(s for s in sups if s in catalog.MANAGER_TYPES)
            if rbase in catalog.MANAGER_TYPES:
                handled = self.bandana_call(call, frame, rbase)
                if handled:
                    bandana_classes.add(id(call.cls))
            elif rbase is None and call.receiver is not None and self.uses_bandana and \
                    len(args) in _BANDANA_CALL_ARITY.get(name, ()) and self.bandana_context_arg(frame, args[0]):
                # a Bandana call whose receiver the scanner cannot type ('(c ? a : b).getValue(..)', 'ms[0]',
                # 'opt.get()', a pattern binding): never dropped, it becomes a report item of its class
                self.unresolved_call(_BANDANA_CALL_CODES[name], frame, tok, member, args, 'receiver-unresolved')
            if rbase == catalog.SETTINGS_MANAGER and name in ('getPluginSettings', 'updatePluginSettings'):
                key = ev.eval_key([frame], 0, *args[0]) if args else _KeyVal('unknown')
                self.em.emit('legacy.settings-manager', self.sf, tok.line, tok.column, self.snippet(tok.line),
                             cls=call.cls.fqn, member=member, symbol=rbase + '#' + name,
                             key=self.key_fact(key), facts={'method': name})
            if name in ('getSpaceKey', 'isGlobal') and not args and call.receiver is not None:
                if rbase == catalog.CONFLUENCE_BANDANA_CONTEXT or (rbase is None and self.receiver_is_context(call)):
                    self.em.emit('type.removed-member', self.sf, tok.line, tok.column, self.snippet(tok.line),
                                 cls=call.cls.fqn, member=member,
                                 symbol=catalog.CONFLUENCE_BANDANA_CONTEXT + '#' + name,
                                 facts={'member': name})
        for cls in unit.classes:
            if id(cls) in bandana_classes:
                for f in cls.fields:
                    m = _SECRET.search(f.name)
                    if m:
                        self.em.emit('secret.hint', self.sf, f.line, f.column, _mask_strings(self.snippet(f.line)),
                                     cls=cls.fqn, facts={'word': m.group(1).lower()})

    def bandana_context_arg(self, frame: _Frame, rng: Range) -> bool:
        """True when the first argument of a call is a Bandana context: it resolves to one, or its type is one."""
        ctx = self.ev.eval_ctx([frame], 0, *rng)
        if ctx.kind != catalog.UNKNOWN or ctx.alternatives:
            return True
        arg_type = _base(self.ev.type_of([frame], 0, *rng))
        return arg_type is not None and catalog.is_bandana_name(arg_type)

    def unresolved_call(self, code: str, frame: _Frame, tok: Token, member: Optional[str], args: Sequence[Range],
                        why: str) -> None:
        """A Bandana read or write that the scanner cannot reduce to a site. Its context is recorded as unknown, so
        the plan lists the class as a report item (``context-unresolved``) whatever other sites the class serves."""
        unit = self.unit
        key = None
        if code != 'read.keys' and len(args) >= 2:
            key = self.key_fact(self.ev.eval_key([frame], 0, *args[1]))
        expression = unit.text_of(*args[0])[:SNIPPET_LIMIT] if args else ''
        context = model.ContextFact(kind=catalog.UNKNOWN, value=None, expression=expression, app_class=None,
                                    parent_null=None, user_derived=bool(_USER.search(expression)))
        value_type = catalog.UNKNOWN if code in ('read.value', 'write.set') else None
        self.em.emit(code, self.sf, tok.line, tok.column, self.snippet(tok.line), cls=frame.cls.fqn, member=member,
                     context=context, key=key, value_type=value_type, facts={'unresolved': why})

    def method_ref_findings(self) -> None:
        """'bandanaManager::getValue' and the like: a Bandana call the scanner cannot follow to its arguments."""
        unit = self.unit
        for k, tok in enumerate(unit.tokens):
            if tok.text != '::' or tok.kind != 'op':
                continue
            name = unit.t(k + 1)
            if name not in _BANDANA_CALL_CODES:
                continue
            start = _primary_start(unit, k - 1)
            if start is None:
                continue
            while unit.t(start - 1) == '.':
                before = _primary_start(unit, start - 2)
                if before is None:
                    break
                start = before
            cls = _class_at(unit, k)
            if cls is None:
                continue
            method = _member_at(unit, k)
            call = _JCall(name, k + 1, k + 1, k + 1, (start, k), [], method, cls)
            frame = _Frame(unit, cls, method, k, call)
            rbase = _base(_receiver_type(self.ev, [frame], call))
            if rbase not in catalog.MANAGER_TYPES:
                continue
            name_tok = unit.tokens[k + 1]
            self.unresolved_call(_BANDANA_CALL_CODES[name], frame, name_tok,
                                 method.signature() if method else None, [], 'method-reference')

    def receiver_is_context(self, call: _JCall) -> bool:
        a, b = call.receiver  # type: ignore[misc]
        if self.unit.t(a) == 'new':
            parsed = self.unit.parse_type(a + 1)
            if parsed is not None:
                return _resolve(parsed[0], self.sf, call.cls, self.known()) == catalog.CONFLUENCE_BANDANA_CONTEXT
        return False

    def lookup_call(self, call: _JCall, frame: _Frame, tok: Token, member: Optional[str]) -> None:
        unit = self.unit
        recv_text = unit.text_of(*call.receiver) if call.receiver else ''
        recv_fqn = None
        if call.receiver:
            recv_fqn = _resolve(recv_text, self.sf, call.cls, self.known()) if recv_text[:1].isupper() else None
            if recv_fqn is None:
                recv_fqn = _base(self.ev.type_of([frame], 0, *call.receiver))
        is_locator = recv_fqn == catalog.COMPONENT_LOCATOR
        is_container = recv_fqn in catalog.CONTAINER_MANAGERS or 'ContainerManager' in recv_text or \
            'getContainerContext' in recv_text
        snippet = self.snippet(tok.line)
        if call.name == 'autowireComponent':
            if is_container or not recv_text:
                if any(self.bandana_type(f.type_text, call.cls) for f in call.cls.fields):
                    self.em.emit('acquire.container', self.sf, tok.line, tok.column, snippet, cls=call.cls.fqn,
                                 member=member, facts={'form': 'autowire'})
            return
        bandana_class = None
        bean_name = None
        bean_constant = False
        for x, y in call.args:
            lit = self.ev.class_literal(unit, call.cls, (x, y))
            if lit and catalog.is_bandana_name(lit):
                bandana_class = lit
            if y - x == 1 and unit.tokens[x].kind == 'string' and unit.tokens[x].value == catalog.BANDANA_MANAGER_BEAN:
                bean_name = x
            elif bean_name is None and len(call.args) == 1 and (is_container or not recv_text):
                # the bean name held in a constant: 'getComponent(BEAN)' with BEAN = "bandanaManager"
                value = self.ev.eval_key([frame], 0, x, y)
                if value.kind == 'constant' and value.value == catalog.BANDANA_MANAGER_BEAN:
                    bean_constant = True
        if bandana_class is None and bean_name is None and not bean_constant:
            return
        if bean_constant and bean_name is None:
            self.em.emit('acquire.container', self.sf, tok.line, tok.column, snippet, cls=call.cls.fqn,
                         member=member, symbol=catalog.BANDANA_MANAGER, facts={'form': 'by-name'})
            return
        if is_locator and bandana_class:
            self.em.emit('acquire.locator', self.sf, tok.line, tok.column, snippet, cls=call.cls.fqn, member=member,
                         symbol=bandana_class)
            return
        if bean_name is not None:
            self.consumed.add(bean_name)
            self.em.emit('acquire.container', self.sf, tok.line, tok.column, snippet, cls=call.cls.fqn,
                         member=member, symbol=catalog.BANDANA_MANAGER, facts={'form': 'by-name'})
            return
        self.em.emit('acquire.container', self.sf, tok.line, tok.column, snippet, cls=call.cls.fqn, member=member,
                     symbol=bandana_class, facts={'form': 'by-class'})

    def key_fact(self, key: Optional[_KeyVal]) -> Optional[model.KeyFact]:
        if key is None:
            return None
        text = ' '.join(key.texts) if key.texts else key.expression
        return model.KeyFact(kind=key.kind, value=key.value, prefix=key.prefix,
                             length=len(key.value) if key.value is not None else None,
                             expression=key.expression[:SNIPPET_LIMIT], user_derived=bool(_USER.search(text)))

    def ctx_fact(self, ctx: Optional[_CtxVal]) -> Optional[model.ContextFact]:
        if ctx is None:
            return None
        text = ' '.join(ctx.texts) if ctx.texts else ctx.expression
        return model.ContextFact(kind=ctx.kind, value=ctx.value, expression=ctx.expression[:SNIPPET_LIMIT],
                                 app_class=ctx.app_class, parent_null=ctx.parent_null,
                                 user_derived=bool(_USER.search(text)))

    def callers(self, frame: _Frame) -> List[Tuple[_Unit, _JCall]]:
        method = frame.method
        if method is None or method.kind != 'method':
            return []
        out = []
        cls = method.cls
        main_only = frame.unit.sf.scope == 'main'
        for unit, call in self.index.calls_by_name.get(method.name, []):
            if len(call.args) != len(method.params):
                continue
            if main_only and unit.sf.scope != 'main':
                continue    # test code never supplies the keys of a main-scope site
            if call.method is method:
                continue    # recursion
            if call.receiver is None:
                c = call.cls
                visible = False
                while c is not None:
                    if c is cls:
                        visible = True
                        break
                    c = c.outer
                if not visible:
                    sups = self.ev.supertypes(call.cls, unit)
                    visible = cls.dotted in sups
                if visible:
                    out.append((unit, call))
                continue
            a, b = call.receiver
            text = unit.text_of(a, b)
            if text == 'this' and call.cls is cls:
                out.append((unit, call))
                continue
            if text[:1].isupper() and _resolve(text, unit.sf, call.cls, self.known()) == cls.dotted:
                out.append((unit, call))
                continue
            rt = self.ev.type_of([_Frame(unit, call.cls, call.method, call.index, call)], 0, a, b)
            if _base(rt) == cls.dotted:
                out.append((unit, call))
        return out

    def chains(self, frames: List[_Frame], needs: List[bool]) -> Iterator[List[_Frame]]:
        """Frame chains for a Bandana call: itself, or one chain per caller when a value comes from a parameter."""
        if not any(needs) or len(frames) >= _MAX_FRAMES:
            yield frames
            return
        top = frames[-1]
        callers = self.callers(top)
        if not callers:
            yield frames
            return
        for unit, call in callers:
            yield frames + [_Frame(unit, call.cls, call.method, call.index, call)]

    def bandana_call(self, call: _JCall, frame: _Frame, rbase: str) -> bool:
        name = call.name
        nargs = len(call.args)
        if name == 'getValue' and nargs in (2, 3):
            code = 'read.value'
        elif name == 'getKeys' and nargs == 1:
            code = 'read.keys'
        elif name == 'setValue' and nargs == 3:
            code = 'write.set'
        elif name == 'removeValue' and nargs == 2:
            code = 'write.remove'
        else:
            return False
        tok = self.tok(call.index)
        if name == 'getValue' and nargs == 3:
            self.em.emit('type.removed-member', self.sf, tok.line, tok.column, self.snippet(tok.line),
                         cls=call.cls.fqn, member=call.method.signature() if call.method else None,
                         symbol=rbase + '#getValue', facts={'member': 'getValue/3'})
        work: List[List[_Frame]] = [[frame]]
        done: List[Tuple[List[_Frame], _CtxVal, Optional[_KeyVal], Optional[Range]]] = []
        while work:
            frames = work.pop(0)
            ctx = self.ev.eval_ctx(frames, 0, *call.args[0])
            key = self.ev.eval_key(frames, 0, *call.args[1]) if nargs >= 2 else None
            value_rng = call.args[2] if code == 'write.set' else None
            value_dep = False
            if value_rng is not None:
                value_dep = self.value_dep(frames, value_rng)
            flow_dep = False
            if code == 'read.value':
                flow_dep = self.flow_needs_caller(frames)
            needs = [ctx.dep, bool(key and key.dep), value_dep, flow_dep]
            expanded = list(self.chains(frames, needs))
            if len(expanded) == 1 and expanded[0] is frames:
                done.append((frames, ctx, key, value_rng))
            else:
                work.extend(expanded)
        for frames, ctx, key, value_rng in done:
            # a conditional context ('blank ? GLOBAL_CONTEXT : new ConfluenceBandanaContext(key)') is one finding per
            # branch: each branch stores its values in its own place
            for alternative in (ctx.alternatives or [ctx]):
                self.emit_data(code, call, frames, alternative, key, value_rng, rbase)
        return True

    def value_dep(self, frames: List[_Frame], rng: Range) -> bool:
        frame = frames[0]
        unit = frame.unit
        a, b = self.ev.strip(unit, *rng)
        lvl = 0
        while b - a == 1 and unit.is_ident(a):
            hit = self.ev.param(frames[lvl], unit.t(a)) if lvl < len(frames) else None
            if hit is None or self.ev.local(_Frame(unit, frames[lvl].cls, frames[lvl].method, a, None),
                                            unit.t(a)) is not None:
                return False
            sub = self.ev.subst(frames, lvl, hit[0])
            if sub is None:
                return True
            lvl, (a, b) = sub
            unit = frames[lvl].unit
            a, b = self.ev.strip(unit, a, b)
        return False

    def flow_needs_caller(self, frames: List[_Frame]) -> bool:
        """True when the value of the read is returned unchanged by the outermost frame's method."""
        level = len(frames) - 1
        frame = frames[level]
        call = frame.call
        assert call is not None
        cast, target, returned = _flow_type(self.ev, frame, call)
        return bool(returned) and cast is None and target is None

    def value_type_of_read(self, frames: List[_Frame]) -> Optional[str]:
        for frame in frames:
            call = frame.call
            assert call is not None
            cast, target, returned = _flow_type(self.ev, frame, call)
            if cast:
                return cast
            if target:
                return target
            if not returned:
                return None
        return None

    def emit_data(self, code: str, call: _JCall, frames: List[_Frame], ctx: _CtxVal, key: Optional[_KeyVal],
                  value_rng: Optional[Range], rbase: str) -> None:
        # The finding sits at the Bandana call itself; callers that supplied its context, key or value type are
        # listed in facts['callers'], nearest first.
        here = frames[0]
        tok = here.unit.tokens[call.index]
        sf = here.unit.sf
        member = here.method.signature() if here.method else None
        snippet = here.unit.snippet(tok.line)
        value_type = None
        literal_write = None
        facts: Dict[str, Any] = {}
        if code == 'read.value':
            value_type = self.value_type_of_read(frames) or catalog.UNKNOWN
        elif code == 'write.set' and value_rng is not None:
            unit = frames[0].unit
            a, b = self.ev.strip(unit, *value_rng)
            vtok = unit.tokens[a] if b - a == 1 else None
            if vtok is not None and vtok.text == 'null':
                literal_write = 'null'
            elif vtok is not None and vtok.kind == 'string' and vtok.value == '':
                literal_write = 'empty'
            value_type = self.ev.type_of(frames, 0, a, b) or catalog.UNKNOWN
            if value_type == 'java.lang.Object':
                value_type = catalog.UNKNOWN
            snippet = _mask_strings(snippet)
        if code.startswith('write.') and self.receiver_by_name(frames[0], call):
            facts['lookup'] = True
        if code == 'read.keys':
            prefix = self.prefix_filter(frames[0])
            facts = {'prefixFiltered': prefix is not None, 'prefix': prefix}
        if len(frames) > 1:
            facts['callers'] = [{'file': f.unit.sf.path, 'line': f.unit.tokens[f.call.index].line,
                                 'class': f.cls.fqn, 'member': f.method.signature() if f.method else None}
                                for f in frames[1:] if f.call is not None]
        finding = self.em.emit(code, sf, tok.line, tok.column, snippet, symbol=rbase + '#' + call.name,
                               cls=here.cls.fqn, member=member, context=self.ctx_fact(ctx), key=self.key_fact(key),
                               value_type=value_type, literal_write=literal_write, facts=facts)
        self.data_hits.append(_DataHit(code, sf, frames, call, ctx, key, value_type, literal_write,
                                       rbase + '#' + call.name, facts))
        self.hints(finding, frames, ctx, key, code, literal_write, value_type)

    def receiver_by_name(self, frame: _Frame, call: _JCall) -> bool:
        """True when the receiver is a manager looked up by its bean name (directly or through a variable)."""
        if call.receiver is None:
            return False
        unit = frame.unit
        texts = [unit.text_of(*call.receiver)]
        a, b = self.ev.strip(unit, *call.receiver)
        if b - a == 1 and unit.is_ident(a):
            loc = self.ev.local(_Frame(unit, frame.cls, frame.method, a, None), unit.t(a))
            rng = self.ev.single_value(loc) if loc is not None else None
            if rng is None and loc is None:
                found = self.ev.field_of(frame.cls, unit.t(a))
                if found is not None and found[0].init is not None and found[1] is not None:
                    texts.append(found[1].text_of(*found[0].init))
            elif rng is not None:
                texts.append(unit.text_of(*rng))
        quoted = '"{}"'.format(catalog.BANDANA_MANAGER_BEAN)
        return any('getComponent' in t and quoted in t for t in texts)

    def prefix_filter(self, frame: _Frame) -> Optional[str]:
        method = frame.method
        if method is None or method.body is None:
            return None
        unit = frame.unit
        for call in unit.calls:
            if call.method is method and call.name == 'startsWith' and call.args:
                val = self.ev.eval_key([_Frame(unit, call.cls, method, call.index, call)], 0, *call.args[0])
                if val.kind in ('literal', 'constant') and val.value is not None:
                    return val.value
        return None

    def hints(self, finding: model.Finding, frames: List[_Frame], ctx: _CtxVal, key: Optional[_KeyVal], code: str,
              literal_write: Optional[str], value_type: Optional[str]) -> None:
        loc_sf = frames[0].unit.sf
        line, column, snippet = finding.line, finding.column, finding.snippet
        cls = finding.enclosing_class.name if finding.enclosing_class else None
        member = finding.member
        em = self.em
        # early read
        if code.startswith('read.'):
            where = None
            for f in frames:
                where = self.early_where(f)
                if where:
                    break
            if where is None:
                where = self.early_caller(frames[-1])
            if where:
                em.emit('hint.early-read', loc_sf, line, column, snippet, cls=cls, member=member,
                        facts={'where': where})
        # dash, long keys
        for literal in ([ctx.value] if ctx.value and ctx.kind != 'global' else []) + (
                [key.value] if key is not None and key.value else []):
            if '-' in literal:
                em.emit('hint.dash', loc_sf, line, column, snippet, cls=cls, member=member,
                        facts={'literal': literal})
        if key is not None:
            if key.kind in ('literal', 'constant') and key.value is not None and len(key.value) > catalog.KEY_LIMIT:
                em.emit('hint.long-key', loc_sf, line, column, snippet, cls=cls, member=member,
                        facts={'length': len(key.value)})
            elif key.kind == 'runtime':
                em.emit('hint.long-key', loc_sf, line, column, snippet, cls=cls, member=member,
                        facts={'runtime': True})
        if literal_write:
            em.emit('hint.null-empty-write', loc_sf, line, column, snippet, cls=cls, member=member,
                    facts={'literal': literal_write})
        if value_type and _base(value_type) in catalog.ORDERED_TYPES:
            em.emit('hint.ordered-collection', loc_sf, line, column, snippet, cls=cls, member=member,
                    facts={'type': value_type})
        # secrets named in the key or context
        texts = []
        if key is not None:
            texts.extend(key.texts)
            if key.value:
                texts.append(key.value)
        texts.extend(ctx.texts)
        if ctx.value:
            texts.append(ctx.value)
        for t in texts:
            m = _SECRET.search(t)
            if m:
                em.emit('secret.hint', loc_sf, line, column, _mask_strings(snippet), cls=cls, member=member,
                        facts={'word': m.group(1).lower()})
                break

    def early_caller(self, frame: _Frame, depth: int = _MAX_FRAMES) -> Optional[str]:
        """The early-start member (constructor, onStart, afterPropertiesSet, @PostConstruct, listener) that reaches
        the frame's method through at most ``depth`` calls in the scanned main-scope sources, or None."""
        seen: Set[Tuple[int, int]] = set()
        queue: List[Tuple[_Frame, int]] = [(frame, 0)]
        while queue:
            current, level = queue.pop(0)
            if level >= depth:
                continue
            for unit, call in self.callers(current):
                marker = (id(unit), call.index)
                if marker in seen:
                    continue
                seen.add(marker)
                caller = _Frame(unit, call.cls, call.method, call.index, call)
                where = self.early_where(caller)
                if where:
                    return where
                queue.append((caller, level + 1))
        return None

    def early_where(self, frame: _Frame) -> Optional[str]:
        method = frame.method
        if method is None:
            return None
        if method.kind in ('ctor', 'init'):
            return 'constructor'
        if method.name == 'onStart' and not method.params:
            return 'onStart'
        if method.name == 'afterPropertiesSet' and not method.params:
            return 'afterPropertiesSet'
        for ann in method.annotations:
            fq = self.ev.canon(ann.name, frame.unit, frame.cls) if ann.fqn is None else ann.fqn
            fq = _annotation_fqn(ann, frame.unit, frame.cls, self.known()) or fq
            if fq in catalog.POST_CONSTRUCT_ANNOTATIONS:
                return 'PostConstruct'
            if fq in catalog.EVENT_LISTENER_ANNOTATIONS:
                return 'listener'
        return None

    def keys_constants(self) -> None:
        """References to ConfluenceBandanaKeys constants."""
        unit = self.unit
        toks = unit.tokens
        for k in range(unit.import_range_end, len(toks)):
            tok = toks[k]
            if tok.kind != 'ident' or unit.t(k - 1) == '.':
                continue
            parts = [tok.text]
            j = k
            while unit.t(j + 1) == '.' and unit.is_ident(j + 2):
                parts.append(unit.t(j + 2))
                j += 2
            owner = None
            constant = None
            if len(parts) >= 2:
                owner_fqn = _resolve('.'.join(parts[:-1]), unit.sf, _class_at(unit, k), self.known())
                if owner_fqn == catalog.CONFLUENCE_BANDANA_KEYS:
                    owner, constant = owner_fqn, parts[-1]
            elif self.ev.static_import_owner(unit, tok.text) == catalog.CONFLUENCE_BANDANA_KEYS and \
                    unit.t(k + 1) != '(':
                owner, constant = catalog.CONFLUENCE_BANDANA_KEYS, tok.text
            if owner is None or constant is None:
                continue
            snippet = self.snippet(tok.line)
            cls = self.class_at(k)
            member = _member_at(unit, k)
            msig = member.signature() if member else None
            self.em.emit('type.keys-constants', self.sf, tok.line, tok.column, snippet, cls=cls, member=msig,
                         symbol=owner + '.' + constant, facts={'constant': constant})
            value = catalog.BANDANA_CONSTANTS.get(owner + '.' + constant)
            if value in catalog.CONFLUENCE_OWNED_KEYS:
                self.em.emit('key.confluence-owned', self.sf, tok.line, tok.column, snippet, cls=cls, member=msig,
                             facts={'ownedKey': value, 'prefix': False})
            elif value == catalog.PLUGIN_SETTINGS_PREFIX:
                self.em.emit('key.confluence-owned', self.sf, tok.line, tok.column, snippet, cls=cls, member=msig,
                             facts={'ownedKey': value, 'prefix': True})


def _member_at(unit: _Unit, k: int) -> Optional[_Method]:
    best = None
    for cls in unit.classes:
        for m in cls.methods:
            if m.body is not None and m.body[0] <= k < m.body[1]:
                if best is None or m.body[0] > best.body[0]:  # type: ignore[index]
                    best = m
    return best


# ---------------------------------------------------------------------------------------------------------------------
# Cross-file findings: plugin-settings use of a Bandana site, existing upgrade tasks
# ---------------------------------------------------------------------------------------------------------------------

def _plugin_settings_namespace(ev: _Evaluator, frame: _Frame, rng: Range, depth: int = 0
                               ) -> Optional[Tuple[str, Optional[str], str]]:
    """(kind, value, expression) of the PluginSettings namespace an expression stands for."""
    unit = frame.unit
    a, b = ev.strip(unit, *rng)
    a, b = ev.pass_through(unit, a, b)
    if a >= b or depth > 4:
        return None
    text = unit.text_of(a, b)
    if b - a == 1 and unit.is_ident(a):
        name = unit.t(a)
        loc = ev.local(_Frame(unit, frame.cls, frame.method, a, None), name)
        if loc is not None:
            rv = ev.single_value(loc)
            return _plugin_settings_namespace(ev, frame, rv, depth + 1) if rv else None
        found = ev.field_of(frame.cls, name)
        if found is not None and found[0].init is not None and found[1] is not None:
            f = found[0]
            return _plugin_settings_namespace(ev, _Frame(found[1], f.cls, None, f.init[0], None), f.init, depth + 1)
        return None
    if unit.t(b - 1) == ')':
        o = unit.match[b - 1]
        name = unit.t(o - 1)
        if name == 'createGlobalSettings':
            return 'global', catalog.GLOBAL_NAMESPACE, text
        if name == 'createSettingsForKey':
            args = unit.split_commas(o + 1, b - 1)
            if len(args) != 1:
                return None
            x, y = args[0]
            if unit.t(y - 1) == ')' and unit.t(unit.match[y - 1] - 1) == 'getKey':
                recv = _chain_start(unit, unit.match[y - 1] - 1)
                if recv is not None:
                    rt = ev.type_of([frame], 0, recv, unit.match[y - 1] - 2)
                    if _base(rt) == catalog.SPACE or (rt is None and _SPACE_TEXT.search(unit.text_of(recv, y))):
                        return 'space', None, text
            key = ev.eval_key([frame], 0, x, y)
            if key.kind in ('literal', 'constant') and key.value is not None:
                if key.value == catalog.GLOBAL_NAMESPACE:
                    return 'global', catalog.GLOBAL_NAMESPACE, text
                return 'named', key.value, text
    return None


def _namespace_of(kind: str, value: Optional[str]) -> Optional[str]:
    if kind == 'global':
        return catalog.GLOBAL_NAMESPACE
    if kind == 'space':
        return catalog.SPACE_KEY_NAMESPACE
    if kind in ('named', 'no-parent', 'app-class'):
        return value
    return None


def _same_site_findings(em: _Emitter, scanners: Sequence[_JavaScanner]) -> None:
    sites: Set[Tuple[str, str]] = set()
    for sc in scanners:
        for hit in sc.data_hits:
            if hit.ctx is None or hit.key is None:
                continue
            ns = _namespace_of(hit.ctx.kind, hit.ctx.value)
            if ns is None or hit.key.kind not in ('literal', 'constant') or hit.key.value is None:
                continue
            sites.add((ns, hit.key.value))
    if not sites:
        return
    ev = em.ev
    for sc in scanners:
        unit = sc.unit
        for call in unit.calls:
            if call.name not in ('get', 'put', 'remove') or call.receiver is None or not call.args:
                continue
            frame = _Frame(unit, call.cls, call.method, call.index, call)
            rt = _receiver_type(ev, [frame], call)
            if _base(rt) != catalog.PLUGIN_SETTINGS:
                continue
            ns = _plugin_settings_namespace(ev, frame, call.receiver)
            if ns is None:
                continue
            key = ev.eval_key([frame], 0, *call.args[0])
            if key.kind not in ('literal', 'constant') or key.value is None:
                continue
            namespace = _namespace_of(ns[0], ns[1])
            if (namespace, key.value) not in sites:
                continue
            tok = unit.tokens[call.index]
            snippet = unit.snippet(tok.line)
            if call.name == 'put':
                snippet = _mask_strings(snippet)
            em.emit('store.same-site', unit.sf, tok.line, tok.column, snippet, symbol=catalog.PLUGIN_SETTINGS + '#' +
                    call.name, cls=call.cls.fqn, member=call.method.signature() if call.method else None,
                    context=model.ContextFact(kind=ns[0], value=ns[1], expression=ns[2][:SNIPPET_LIMIT],
                                              app_class=None, parent_null=None, user_derived=False),
                    key=sc.key_fact(key), facts={'operation': call.name})


_DATE_STYLE = re.compile(r'^(19|20)\d{6,}$')


def _int_value(ev: _Evaluator, unit: _Unit, cls: _Class, method: _Method) -> Optional[int]:
    ret = ev.single_return(method, unit)
    if ret is None:
        return None
    a, b = ev.strip(unit, *ret)
    if b - a == 2 and unit.t(a) == '-' and unit.tokens[a + 1].kind == 'number':
        txt = unit.t(a + 1).rstrip('lL').replace('_', '')
        return -int(txt) if txt.isdigit() else None
    if b - a == 1:
        tok = unit.tokens[a]
        if tok.kind == 'number':
            txt = tok.text.rstrip('lL').replace('_', '')
            return int(txt) if txt.isdigit() else None
        if tok.kind == 'ident':
            for f in cls.fields:
                if f.name == tok.text and f.init is not None and f.init[1] - f.init[0] == 1:
                    t2 = unit.tokens[f.init[0]]
                    if t2.kind == 'number' and t2.text.rstrip('lL').replace('_', '').isdigit():
                        return int(t2.text.rstrip('lL').replace('_', ''))
    # ModelVersion.valueOf("3")
    for k in range(a, b):
        if unit.tokens[k].kind == 'string' and unit.tokens[k].value.strip().isdigit():
            return int(unit.tokens[k].value.strip())
    return None


def upgrade_task_facts(files: Sequence[SourceFile], constants: Optional[Mapping[str, str]] = None
                       ) -> List[model.UpgradeTaskFact]:
    """One fact per class that implements a plugin, finalization or Active Objects upgrade-task interface."""
    return [fact for fact, _ in _upgrade_tasks(_Index(files, constants or {}))]


def _upgrade_tasks(index: _Index) -> List[Tuple[model.UpgradeTaskFact, Tuple[_Unit, _Class]]]:
    ev = _Evaluator(index)
    out = []
    for unit in index.units:
        for cls in unit.classes:
            sups = ev.supertypes(cls, unit)
            if not set(sups) & set(catalog.UPGRADE_TASK_INTERFACES):
                continue
            build_number = None
            plugin_key = None
            for m in cls.methods:
                if m.name in ('getBuildNumber', 'getModelVersion') and not m.params:
                    build_number = _int_value(ev, unit, cls, m)
                if m.name == 'getPluginKey' and not m.params:
                    ret = ev.single_return(m, unit)
                    if ret is not None:
                        val = ev.eval_key([_Frame(unit, cls, m, ret[0], None)], 0, *ret)
                        if val.kind in ('literal', 'constant'):
                            plugin_key = val.value
            refs = _bandana_refs_in(unit, cls, _class_ranges(cls) + [(cls.index, cls.body[0])], index.known)
            service_writes = False
            space_loop = False
            for k in range(cls.body[0], cls.body[1]):
                tok = unit.tokens[k]
                if tok.kind != 'ident':
                    continue
                if tok.text in ('getAllSpaces', 'getAllSpaceKeys', 'getSpaces') and unit.t(k + 1) == '(':
                    space_loop = True
                if tok.text[:1].isupper():
                    fq = _resolve(tok.text, unit.sf, cls, index.known)
                    if fq in ('com.atlassian.confluence.api.service.content.SpacePropertyService',
                              'com.atlassian.activeobjects.external.ActiveObjects'):
                        service_writes = True
            fact = model.UpgradeTaskFact(
                class_name=cls.fqn, file=unit.sf.path, line=cls.line, build_number=build_number,
                plugin_key=plugin_key, finalization=catalog.FINALIZATION_TASK in sups,
                bandana_types=any(catalog.is_bandana_name(fq) for _, fq in refs), service_writes=service_writes,
                space_loop=space_loop)
            out.append((fact, (unit, cls)))
    return out


def _existing_task_findings(em: _Emitter) -> None:
    tasks = _upgrade_tasks(em.index)
    counts: Dict[Tuple[Optional[str], Optional[int]], int] = {}
    for fact, _ in tasks:
        counts[(fact.plugin_key, fact.build_number)] = counts.get((fact.plugin_key, fact.build_number), 0) + 1
    for fact, (unit, cls) in tasks:
        issues = []
        if fact.build_number is not None and fact.build_number <= 0:
            issues.append('non-positive')
        if fact.build_number is not None and _DATE_STYLE.match(str(fact.build_number)):
            issues.append('date-style')
        if fact.build_number is not None and counts[(fact.plugin_key, fact.build_number)] > 1:
            issues.append('duplicate')
        em.emit('hint.existing-task', unit.sf, cls.line, cls.column, unit.snippet(cls.line), cls=cls.fqn,
                facts={'buildNumber': fact.build_number, 'pluginKey': fact.plugin_key,
                       'finalization': fact.finalization, 'bandanaTypes': fact.bandana_types,
                       'serviceWrites': fact.service_writes, 'spaceLoop': fact.space_loop, 'issues': issues})


def source_findings(files: Sequence[SourceFile], constants: Mapping[str, str]) -> List[model.Finding]:
    """Findings of groups A to E (5.1) for the parsed files. IDs are left empty."""
    index = _Index(files, constants)
    ev = _Evaluator(index)
    em = _Emitter(index, ev)
    # transitive upgrade-task flags on source classes
    for unit in index.units:
        for cls in unit.classes:
            if set(ev.supertypes(cls, unit)) & set(catalog.UPGRADE_TASK_INTERFACES):
                sc = em.source_classes.get(cls.fqn)
                if sc is not None:
                    sc.upgrade_task = True
    _member_facts(index, ev, em)
    scanners = []
    for sf in files:
        if getattr(sf, '_unit', None) is not None:
            scanner = _JavaScanner(em, sf)
            scanner.run()
            scanners.append(scanner)
        elif hasattr(sf, '_tokens'):
            _lexical_findings(em, sf)
    _same_site_findings(em, scanners)
    _existing_task_findings(em)
    # remember which EnclosingClass objects belong to which source class, so that build facts can update them
    _register_enclosing(files, em.findings)
    return em.findings


def _member_facts(index: _Index, ev: _Evaluator, em: _Emitter) -> None:
    """The modifiers, methods and constructors of every main-scope Java class, with types resolved against every
    parsed file (a type of the same package is found only through the whole scan's index)."""
    for unit in index.units:
        for cls in unit.classes:
            sc = em.source_classes.get(cls.fqn)
            if sc is None or sc.scope != 'main' or sc.language != 'java':
                continue
            modifiers = set(cls.modifiers)
            if cls.outer is not None:
                if cls.outer.kind == 'interface':
                    modifiers |= {'public', 'static'}
                if cls.kind in ('enum', 'record', 'interface'):
                    modifiers.add('static')
            methods: List[model.MethodFact] = []
            for member in cls.methods:
                if member.kind in ('init', 'clinit'):
                    continue
                declared = set(member.modifiers)
                if cls.kind == 'interface' and 'private' not in declared:
                    declared.add('public')
                params = [ev.canon(p.type_text, unit, cls, member, box=False) or p.type_text for p in member.params]
                returns = None
                if member.kind != 'ctor' and member.return_type:
                    returns = ev.canon(member.return_type, unit, cls, member, box=False) or member.return_type
                methods.append(model.MethodFact(
                    name='<init>' if member.kind == 'ctor' else member.name, modifiers=sorted(declared),
                    params=params, returns=returns, generic=bool(member.type_params),
                    throws=[ev.canon(t, unit, cls, member, box=False) or t for t in member.throws]))
            sc.modifiers = sorted(modifiers)
            sc.methods = methods


def _register_enclosing(files: Sequence[SourceFile], findings: Sequence[model.Finding]) -> None:
    by_name: Dict[str, List[model.EnclosingClass]] = {}
    for finding in findings:
        if finding.enclosing_class is not None:
            by_name.setdefault(finding.enclosing_class.name, []).append(finding.enclosing_class)
    for sf in files:
        sf._enclosing = by_name  # type: ignore[attr-defined]


def mark_spring_managed(files: Sequence[SourceFile], class_name: str, reason: str) -> bool:
    """Record that a source class is start-loaded for a non-annotation reason ('descriptor', 'spring-xml',
    'rest-package'). Updates the SourceClass and the enclosing-class facts of findings already emitted."""
    found = False
    for sf in files:
        for sc in sf.classes:
            if sc.name == class_name or sc.name.replace('$', '.') == class_name:
                found = True
                sc.spring_managed = True
                if reason not in sc.start_loaded_by:
                    sc.start_loaded_by.append(reason)
        for ec in getattr(sf, '_enclosing', {}).get(class_name, []):
            ec.spring_managed = True
    return found
