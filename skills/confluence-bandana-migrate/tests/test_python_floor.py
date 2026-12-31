"""Every Python file of the skill parses as Python 3.9 and follows the module conventions (docstring, postponed
annotations, standard library only)."""

from __future__ import annotations

import ast
import sys
import unittest
from pathlib import Path
from typing import List

import support  # noqa: F401

PYTHON_FILES = sorted(p for p in support.SKILL_DIR.rglob('*.py') if '__pycache__' not in p.parts)
STDLIB_ROOTS = {
    '__future__', 'argparse', 'ast', 'bisect', 'collections', 'contextlib', 'copy', 'dataclasses', 'fnmatch',
    'functools', 'hashlib', 'io', 'itertools', 'json', 'math', 'os', 'pathlib', 'posixpath', 're', 'shutil',
    'string', 'struct', 'subprocess', 'sys', 'tempfile', 'textwrap', 'traceback', 'typing', 'unittest', 'xml',
    'zipfile',
}
LOCAL_ROOTS = {'bandana', 'bandana_scan', 'support', 'classfile_builder', 'plan_fixtures'}


def imported_roots(tree: ast.AST) -> List[str]:
    roots = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            roots.extend(alias.name.split('.')[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            roots.append(node.module.split('.')[0])
    return roots


class PythonFloorTests(unittest.TestCase):
    def test_files_found(self):
        names = {p.name for p in PYTHON_FILES}
        for name in ('bandana_scan.py', 'scan.py', 'model.py', 'catalog.py', 'support.py', 'test_python_floor.py'):
            self.assertIn(name, names)

    def test_parses_as_python_39(self):
        for path in PYTHON_FILES:
            with self.subTest(path=path.name):
                ast.parse(path.read_text(encoding='utf-8'), filename=str(path), feature_version=(3, 9))

    def test_no_constructs_after_39(self):
        for path in PYTHON_FILES:
            tree = ast.parse(path.read_text(encoding='utf-8'), feature_version=(3, 9))
            for node in ast.walk(tree):
                if sys.version_info >= (3, 10) and type(node).__name__ == 'Match':
                    self.fail('{}: match statement'.format(path.name))
                if isinstance(node, ast.Call) and getattr(node.func, 'id', None) == 'dataclass':
                    for keyword in node.keywords:
                        self.assertNotIn(keyword.arg, ('slots', 'kw_only'), path.name)

    def test_module_conventions(self):
        for path in PYTHON_FILES:
            with self.subTest(path=path.name):
                text = path.read_text(encoding='utf-8')
                tree = ast.parse(text, feature_version=(3, 9))
                self.assertIsNotNone(ast.get_docstring(tree), 'module docstring')
                if path.name != '__init__.py':
                    self.assertIn('from __future__ import annotations', text)
                for line in text.splitlines():
                    self.assertLessEqual(len(line), 120, line[:60])

    def test_standard_library_only(self):
        for path in PYTHON_FILES:
            tree = ast.parse(path.read_text(encoding='utf-8'), feature_version=(3, 9))
            for root in imported_roots(tree):
                self.assertIn(root, STDLIB_ROOTS | LOCAL_ROOTS, '{} imports {}'.format(path.name, root))


if __name__ == '__main__':
    unittest.main()
