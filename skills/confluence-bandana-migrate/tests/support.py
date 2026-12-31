"""Shared test helpers of confluence-bandana-migrate (not a test module).

Importing this module puts the skill's ``scripts`` directory first on ``sys.path`` so that ``import bandana`` works
under ``python3 -I`` and from any working directory.
"""

from __future__ import annotations

import contextlib
import subprocess
import sys
from pathlib import Path
from typing import Iterator, Mapping, Optional, Sequence, Union

SKILL_DIR = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = SKILL_DIR / 'scripts'
ENTRY = SCRIPTS_DIR / 'bandana_scan.py'
REFERENCES_DIR = SKILL_DIR / 'references'
TEMPLATES_DIR = REFERENCES_DIR / 'templates'
TESTS_DIR = SKILL_DIR / 'tests'

if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))


def write_tree(root: Path, files: Mapping[str, Union[str, bytes]]) -> Path:
    """Write ``files`` (relative POSIX path -> text or bytes) under ``root`` and return ``root``."""
    root = Path(root)
    for rel, content in files.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(content, bytes):
            path.write_bytes(content)
        else:
            path.write_text(content, encoding='utf-8')
    return root


def run_cli(args: Sequence[str], cwd: Optional[Path] = None) -> 'subprocess.CompletedProcess[str]':
    """Run the entry script in a fresh isolated interpreter and capture its output as text."""
    return subprocess.run([sys.executable, '-I', '-B', str(ENTRY)] + [str(a) for a in args],
                          cwd=str(cwd) if cwd is not None else None, text=True, capture_output=True, check=False)


@contextlib.contextmanager
def held(*names: str) -> Iterator[None]:
    """Run the block with exactly the named holds active."""
    from bandana import catalog
    saved = catalog.HOLDS
    catalog.HOLDS = frozenset(names)
    try:
        yield
    finally:
        catalog.HOLDS = saved


@contextlib.contextmanager
def no_holds() -> Iterator[None]:
    """Run the block with every hold lifted."""
    with held():
        yield
