"""Exclusion matching shared by scan, jar, generate and verify, so they agree on what a caller exclusion removes."""

from __future__ import annotations

import fnmatch
import functools
import re


def package_excluded(package: str, excluded: str) -> bool:
    """Segment match: 'a.b.seed' excludes 'a.b.seed' and 'a.b.seed.x', not 'a.b.seedling' or 'a.b'."""
    excluded = excluded.strip()
    if excluded.endswith('.*'):
        excluded = excluded[:-2]
    excluded = excluded.rstrip('.')
    if not excluded:
        return False
    return package == excluded or package.startswith(excluded + '.')


@functools.lru_cache(maxsize=None)
def _glob_regex(pattern: str) -> 're.Pattern[str]':
    out = []
    i = 0
    while i < len(pattern):
        if pattern.startswith('**/', i):
            out.append('(?:.*/)?')
            i += 3
        elif pattern.startswith('**', i):
            out.append('.*')
            i += 2
        elif pattern[i] == '*':
            out.append('[^/]*')
            i += 1
        elif pattern[i] == '?':
            out.append('[^/]')
            i += 1
        else:
            out.append(re.escape(pattern[i]))
            i += 1
    return re.compile('^' + ''.join(out) + '$')


def path_matches(rel_path: str, pattern: str) -> bool:
    """fnmatch on the relative POSIX path, where '**/' also matches no directory at all."""
    return bool(_glob_regex(pattern).match(rel_path)) or fnmatch.fnmatchcase(rel_path, pattern)
