"""Shipped text carries no internal identifier shapes.

Checks SKILL.md, every reference document, the templates as written and as rendered, and the golden JSON for
evidence-, row-, rule- and observation-style IDs, ticket keys, workflow tags and commit-hash shapes. The patterns are
generic shapes only. Tag words are assembled at run time and every regular expression is written so that its own
text does not match it, so this file passes the same check.
"""

from __future__ import annotations

import json
import re
import unittest
from pathlib import Path
from typing import Dict, Iterator, List, Tuple

import support  # noqa: F401

from bandana import generate

import plan_fixtures as pf

SKILL_DIR = support.SKILL_DIR
GOLDEN_DIR = Path(__file__).resolve().parent / 'golden'

ID_SHAPES = [
    ('evidence id', re.compile(r'\bE-\d{3}\b')),
    ('row or gotcha id', re.compile(r'\b[MG]\d{1,2}\b')),
    ('rule id', re.compile(r'\b(?:B\d{1,2}[a-z]?|RF\d|S\d)\b')),
    ('observation id', re.compile(r'\b[RN]\d{1,2}\b')),
    ('ticket key', re.compile(r'\b[A-Z][0-9A-Z]+-\d+\b')),
    ('phase', re.compile(r'\bPhase \d\b')),
]
TICKET_ALLOWED = {'UTF' + '-8', 'SHA' + '-256'}
TAG_WORDS = ['P' + '2', 'P' + '2-L', 'RUN' + '-L', 'PR' + 'EC', 'D' + 'ES', 'S' + 'RC']
TAG_SHAPES = [re.compile(r'\b' + re.escape(word) + r'(?![\w-])') for word in TAG_WORDS] + [
    re.compile(re.escape('(' + 'held') + r'\b'), re.compile(re.escape('(' + 'design)'))]
DECISION_NUMBER = re.compile(r'\bD\d{1,3}\b')
CHECK_NUMBER = re.compile(r'\bV\d{1,2}\b')
HEX_TOKEN = re.compile(r'\b[0-9a-f]{7,40}\b')


def hex_shape(token: str) -> bool:
    return any(c.isdigit() for c in token) and any(c.isalpha() for c in token)


def shipped_documents() -> Iterator[Tuple[str, str]]:
    paths = [SKILL_DIR / 'SKILL.md'] + sorted((SKILL_DIR / 'references').rglob('*'))
    for path in paths:
        if path.is_file():
            yield path.relative_to(SKILL_DIR).as_posix(), path.read_text(encoding='utf-8')


def rendered_templates() -> Dict[str, str]:
    plan = pf.sample_plan('all-shapes')
    return {
        'rendered BandanaMigrationTask.java (Spring Scanner)': generate.render_task(plan, 'spring-scanner'),
        'rendered BandanaMigrationTask.java (XML)': generate.render_task(plan, 'xml'),
        'rendered LegacyBandanaReader.java': generate.render_reader(plan),
        'rendered task-registration.xml': generate.render_registration(plan),
    }


def golden_strings(data: object, key: str = '') -> Iterator[Tuple[str, str]]:
    if isinstance(data, dict):
        for name, value in data.items():
            yield from golden_strings(name, '')
            yield from golden_strings(value, name)
    elif isinstance(data, list):
        for value in data:
            yield from golden_strings(value, key)
    elif isinstance(data, str):
        yield key, data


def id_problems(text: str) -> List[str]:
    problems = []
    for name, pattern in ID_SHAPES:
        for match in pattern.finditer(text):
            if name == 'ticket key' and match.group(0) in TICKET_ALLOWED:
                continue
            problems.append('{} {!r}'.format(name, match.group(0)))
    for pattern in TAG_SHAPES:
        for match in pattern.finditer(text):
            problems.append('tag {!r}'.format(match.group(0)))
    return problems


def hex_problems(text: str) -> List[str]:
    problems = []
    for match in HEX_TOKEN.finditer(text):
        token = match.group(0)
        before = text[max(0, match.start() - 7):match.start()]
        if hex_shape(token) and before != 'sha256:':
            problems.append('hex {!r}'.format(token))
    return problems


def decision_number_problems(text: str) -> List[str]:
    """Display numbers 'D<n>' may appear only in '### D<n>' headings and the 'D<n>: <option>' answer form."""
    problems = []
    for line in text.splitlines():
        for match in DECISION_NUMBER.finditer(line):
            heading = line.lstrip().startswith('### ' + match.group(0) + ' ')
            answer = line[match.end():].startswith(':')
            if not (heading or answer):
                problems.append('decision number {!r} in {!r}'.format(match.group(0), line.strip()[:80]))
    return problems


def check_number_problems(name: str, text: str) -> List[str]:
    """Check IDs 'V<n>' may appear only in the check table of the verify reference."""
    problems = []
    for line in text.splitlines():
        if not CHECK_NUMBER.search(line):
            continue
        if name == 'references/verify.md' and line.lstrip().startswith('|'):
            continue
        problems.append('check id in {!r}'.format(line.strip()[:80]))
    return problems


class PatternSelfTests(unittest.TestCase):
    """The patterns match samples assembled from neutral pieces, and miss the allowed shapes."""

    def test_samples_match(self):
        samples = ['E' + '-' + '123', 'M' + '12', 'G' + '7', 'B' + '4', 'B' + '10a', 'RF' + '0', 'S' + '4',
                   'R' + '2', 'N' + '12', 'ABC' + '-' + '123', 'Pha' + 'se ' + '2'] + TAG_WORDS + [
                       '(' + 'held until later', '(' + 'design)']
        for sample in samples:
            self.assertTrue(id_problems('see ' + sample + ' here'), sample)
        self.assertTrue(hex_problems('commit ' + 'ab12' + 'cd34' + 'ef'))
        self.assertTrue(decision_number_problems('see ' + 'D' + '3 above'))
        self.assertTrue(check_number_problems('SKILL.md', 'check ' + 'V' + '6 fails'))

    def test_allowed_shapes(self):
        for text in ['UTF' + '-8', 'SHA' + '-256', 'Java 21', 'Confluence 10.2.13', 'Step 1', 'sha256:' + 'ab12' * 16,
                     'deadbeef', '12345678', 'RUN' + 'S', 'DESIGN']:
            self.assertEqual(id_problems(text) + hex_problems(text), [], text)
        self.assertEqual(decision_number_problems('### ' + 'D' + '1 `key-prefix@module`: Keep?'), [])
        self.assertEqual(decision_number_problems('reply "' + 'D' + '1: keep" for this report revision'), [])
        self.assertEqual(check_number_problems('references/verify.md', '| ' + 'V' + '1 | required |'), [])

    def test_this_file_passes(self):
        text = Path(__file__).read_text(encoding='utf-8')
        self.assertEqual(id_problems(text) + hex_problems(text), [])


class ShippedTextTests(unittest.TestCase):
    def test_skill_and_references(self):
        problems = []
        for name, text in shipped_documents():
            found = id_problems(text) + hex_problems(text) + check_number_problems(name, text)
            found += decision_number_problems(text)
            problems += ['{}: {}'.format(name, item) for item in found]
        self.assertEqual(problems, [])

    def test_rendered_templates(self):
        problems = []
        for name, text in rendered_templates().items():
            found = id_problems(text) + hex_problems(text) + decision_number_problems(text)
            found += check_number_problems(name, text)
            problems += ['{}: {}'.format(name, item) for item in found]
        self.assertEqual(problems, [])

    def test_golden_json(self):
        problems = []
        for path in sorted(GOLDEN_DIR.glob('*.json')):
            data = json.loads(path.read_text(encoding='utf-8'))
            for key, value in golden_strings(data):
                found = id_problems(value) + decision_number_problems(value)
                if key not in ('revision', 'planRevision') and not value.startswith('sha256:'):
                    found += hex_problems(value)
                problems += ['{}: {}'.format(path.name, item) for item in found]
        self.assertEqual(problems, [])


if __name__ == '__main__':
    unittest.main()
