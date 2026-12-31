"""The ``scan`` pipeline of confluence-bandana-migrate: walk the roots, apply exclusions, parse sources, build files and
built jars, number the findings and record what was read.

The scan never writes into the scanned tree and never reads a default-excluded file. Caller exclusions are applied
after parsing: their hits are counted per finding code in ``excluded[]`` and removed from ``findings[]``.
"""

from __future__ import annotations

import hashlib
import os
import re
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Dict, Iterator, List, Optional, Sequence, Set, Tuple

from bandana import build, catalog, jar, model, sources
from bandana.matching import package_excluded, path_matches

# Directories the walk never enters: version control and installed dependencies anywhere; build output and tool
# state only outside a source tree (a directory below a 'src' directory is always walked, so a Java package named
# 'target' is read). The agent folders are those install.sh copies the migration catalog into (.claude, .rovodev,
# .rovo, .agents): the catalog's own Java sources are not the module's.
VCS_DIRS = frozenset({'.git', '.hg', '.svn'})
DEPENDENCY_DIRS = frozenset({'node_modules'})
AGENT_DIRS = frozenset({'.claude', '.rovodev', '.rovo', '.agents'})
BUILD_DIRS = frozenset({'target', '.migration-state'}) | AGENT_DIRS
WALK_SKIP = VCS_DIRS | DEPENDENCY_DIRS | BUILD_DIRS

DEFAULT_TEST_RESOURCES = '**/src/test/resources/**'
DEFAULT_TEST_PROPERTIES = ('**/src/it/**/*.properties', '**/test/**/*.properties', '**/tests/**/*.properties')
DEFAULT_EXCLUSIONS: Tuple[str, ...] = (DEFAULT_TEST_RESOURCES,) + DEFAULT_TEST_PROPERTIES

# A compiler error at one of these findings is at a member that the Confluence 10.2 API no longer has.
REMOVED_MEMBER_CODES = ('type.removed-member', 'write.set', 'write.remove', 'legacy.settings-manager')

SNIPPET_LIMIT = 120
# The manager calls a source finding must account for when a built class makes them (jar.unmatched otherwise).
_MANAGER_CALL_CODES = {'getValue': 'read.value', 'getKeys': 'read.keys', 'setValue': 'write.set',
                       'removeValue': 'write.remove'}
_PACKAGE_NAME = re.compile(r'^[A-Za-z_$][\w$]*(?:\.[A-Za-z_$][\w$]*)*$')
_STRING_LITERAL = re.compile(r'"(?:[^"\\]|\\.)*"')


@dataclass
class ScanOptions:
    roots: List[Path]
    jars: List[Path] = field(default_factory=list)
    build_log: Optional[Path] = None
    exclude_packages: List[str] = field(default_factory=list)
    exclude_paths: List[str] = field(default_factory=list)      # fnmatch globs on the relative path; '**' allowed


# ---------------------------------------------------------------------------------------------------------------------
# Small public helpers
# ---------------------------------------------------------------------------------------------------------------------

def _segments(rel_path: str) -> List[str]:
    return [part for part in PurePosixPath(rel_path).parts if part not in ('', '.')]


def _has_run(parts: Sequence[str], run: Sequence[str]) -> bool:
    n = len(run)
    return any(list(parts[i:i + n]) == list(run) for i in range(len(parts) - n + 1))


def default_excluded(rel_path: str) -> Optional[str]:
    """The default exclusion pattern that covers ``rel_path`` (relative to the root it was found under), or None."""
    parts = _segments(rel_path)
    dirs = parts[:-1]
    if _has_run(dirs, ('src', 'test', 'resources')):
        return DEFAULT_TEST_RESOURCES
    if parts and parts[-1].endswith('.properties'):
        if _has_run(dirs, ('src', 'it')):
            return DEFAULT_TEST_PROPERTIES[0]
        if 'test' in dirs:
            return DEFAULT_TEST_PROPERTIES[1]
        if 'tests' in dirs:
            return DEFAULT_TEST_PROPERTIES[2]
    return None


def walk_skips(rel_dir: str) -> bool:
    """True for a directory (relative to its root) that the walk does not enter: a version-control or dependency
    directory anywhere, a build-output or tool directory that is not below a 'src' directory."""
    parts = _segments(rel_dir)
    if not parts:
        return False
    name = parts[-1]
    if name in VCS_DIRS or name in DEPENDENCY_DIRS:
        return True
    return name in BUILD_DIRS and 'src' not in parts[:-1]


def sha256_file(path: Path) -> str:
    """'sha256:<64 hex>' of a file's bytes."""
    digest = hashlib.sha256()
    with open(str(path), 'rb') as fh:
        for block in iter(lambda: fh.read(1 << 16), b''):
            digest.update(block)
    return 'sha256:' + digest.hexdigest()


def scope_of(rel_path: str) -> str:
    """'test' for files under src/test or src/it, else 'main'."""
    dirs = _segments(rel_path)[:-1]
    return 'test' if _has_run(dirs, ('src', 'test')) or _has_run(dirs, ('src', 'it')) else 'main'


def _mask_strings(text: str) -> str:
    return _STRING_LITERAL.sub('"..."', text)


# ---------------------------------------------------------------------------------------------------------------------
# Pipeline
# ---------------------------------------------------------------------------------------------------------------------

@dataclass
class _Walked:
    path: Path
    rel: str            # relative to the first root (POSIX, '../' for other roots)
    root_rel: str       # relative to the root it was found under


class _Scan:
    def __init__(self, options: ScanOptions) -> None:
        self.options = options
        self.roots = [Path(r) for r in options.roots]
        self.first = self.roots[0] if self.roots else Path('.')
        self.first_abs = Path(os.path.abspath(str(self.first)))
        self.incomplete: List[model.Incomplete] = []
        self.hashes: Dict[str, str] = {}
        self.packages: List[str] = []
        self.paths: List[str] = []
        self.counts: Dict[Tuple[str, str], Dict[str, int]] = {}
        self.skipped_sources: Dict[str, int] = {}      # default exclusion pattern -> source files not read

    # ----- validation ---------------------------------------------------------------------------------------------

    def validate(self) -> None:
        if not self.roots:
            raise model.UsageError('at least one --root is required')
        for root in self.roots:
            if not root.is_dir():
                raise model.UsageError('root is not a directory: {}'.format(root))
        root_abs = [Path(os.path.abspath(str(r))) for r in self.roots]
        for raw in self.options.exclude_packages:
            pkg = raw.strip()
            if pkg.endswith('.*'):
                pkg = pkg[:-2]
            if not _PACKAGE_NAME.match(pkg):
                raise model.UsageError('not a package name: {!r}'.format(raw))
            self.packages.append(pkg)
        def inside(path: Path) -> bool:
            return any(path == r or r in path.parents for r in root_abs)

        for raw in self.options.exclude_paths:
            pattern = raw.strip().replace('\\', '/')
            if not pattern:
                raise model.UsageError('empty --exclude-path')
            absolute = pattern.startswith('/') or os.path.isabs(pattern)
            fixed = re.split(r'[*?\[]', pattern, maxsplit=1)[0]
            if absolute or '..' in _segments(fixed):
                base = Path(fixed) if absolute else self.first_abs / fixed
                base_abs = Path(os.path.normpath(os.path.abspath(str(base))))
                if not (inside(base_abs) or (not fixed.endswith('/') and inside(base_abs.parent))):
                    raise model.UsageError('exclusion outside every root: {}'.format(raw))
                if absolute:
                    # store the pattern relative to the first root, like every other path of the scan
                    rest = pattern[len(fixed):]
                    rel = Path(os.path.relpath(str(base_abs), str(self.first_abs))).as_posix()
                    if rel == '.':
                        pattern = rest.lstrip('/') or '**'
                    else:
                        pattern = rel + ('/' if fixed.endswith('/') else '') + rest
            self.paths.append(pattern)
        if self.options.build_log is not None:
            log = Path(self.options.build_log)
            if not log.is_file() or not os.access(str(log), os.R_OK):
                raise model.UsageError('build log is not a readable file: {}'.format(log))

    # ----- paths and exclusions -----------------------------------------------------------------------------------

    def rel(self, path: Path) -> str:
        try:
            return Path(os.path.relpath(os.path.abspath(str(path)), str(self.first_abs))).as_posix()
        except ValueError:
            return Path(path).name

    def walk(self) -> Iterator[_Walked]:
        seen: Set[str] = set()
        for root in self.roots:
            root_abs = os.path.abspath(str(root))
            for current, dirs, files in os.walk(root_abs):
                rel_dir = Path(os.path.relpath(current, root_abs)).as_posix()
                rel_dir = '' if rel_dir == '.' else rel_dir
                dirs[:] = sorted(d for d in dirs if not walk_skips((rel_dir + '/' if rel_dir else '') + d))
                for name in sorted(files):
                    root_rel = (rel_dir + '/' if rel_dir else '') + name
                    pattern = default_excluded(root_rel)
                    if pattern is not None:
                        if PurePosixPath(name).suffix in sources.LANGUAGES:
                            self.skipped_sources[pattern] = self.skipped_sources.get(pattern, 0) + 1
                        continue
                    path = Path(current) / name
                    rel = self.rel(path)
                    if rel in seen:
                        continue
                    seen.add(rel)
                    yield _Walked(path, rel, root_rel)

    def path_exclusion(self, rel: str) -> Optional[str]:
        for pattern in self.paths:
            if path_matches(rel, pattern):
                return pattern
        return None

    def package_exclusion(self, package: str) -> Optional[str]:
        for pkg in self.packages:
            if package_excluded(package, pkg):
                return pkg
        return None

    def count(self, kind: str, pattern: str, code: str, n: int = 1) -> None:
        counts = self.counts.setdefault((kind, pattern), {})
        counts[code] = counts.get(code, 0) + n

    def hash(self, path: Path, rel: str) -> None:
        try:
            self.hashes[rel] = sha256_file(path)
        except OSError:
            pass

    def add_incomplete(self, rel: str, exc: BaseException) -> None:
        if isinstance(exc, UnicodeDecodeError):
            reason = 'encoding'
        elif isinstance(exc, OSError):
            reason = 'unreadable'
        else:
            reason = 'parse-error'
        self.incomplete.append(model.Incomplete(file=rel, reason=reason))

    # ----- run ----------------------------------------------------------------------------------------------------

    def run(self) -> model.ScanResult:
        self.validate()
        walked = list(self.walk())
        files: List[sources.SourceFile] = []
        excluded_files: Dict[str, str] = {}          # source path -> exclusion key 'p:<pkg>' / 'g:<glob>'
        lexical_languages: Set[str] = set()
        descriptor_paths: List[_Walked] = []
        xml_paths: List[_Walked] = []
        velocity_paths: List[_Walked] = []
        pom_paths: List[Path] = []
        for root in self.roots:
            pom = root / 'pom.xml'
            if pom.is_file():
                pom_paths.append(pom)
        for item in walked:
            suffix = PurePosixPath(item.root_rel).suffix
            scope = scope_of(item.root_rel)
            if suffix in sources.LANGUAGES:
                try:
                    sf = sources.parse_source(item.path, item.rel, scope)
                except (ValueError, UnicodeDecodeError, OSError, RecursionError) as exc:
                    self.add_incomplete(item.rel, exc)
                    continue
                self.hash(item.path, item.rel)
                files.append(sf)
                if sf.lexical_only and not item.root_rel.endswith('.gradle.kts'):
                    lexical_languages.add(sf.language)
                pkg_hit = self.package_exclusion(sf.package) if sf.package else None
                if pkg_hit is not None:
                    excluded_files[sf.path] = 'p:' + pkg_hit
                else:
                    glob_hit = self.path_exclusion(sf.path)
                    if glob_hit is not None:
                        excluded_files[sf.path] = 'g:' + glob_hit
                continue
            if scope != 'main':
                continue
            name = PurePosixPath(item.root_rel).name
            parent = PurePosixPath(item.root_rel).parent.as_posix()
            if name == 'atlassian-plugin.xml':
                descriptor_paths.append(item)
            elif suffix == '.xml' and name != 'pom.xml':
                xml_paths.append(item)
            elif suffix == '.vm':
                velocity_paths.append(item)

        # build files
        poms: List[build.PomInfo] = []
        for pom_path in pom_paths:
            rel = self.rel(pom_path)
            try:
                info = build.read_pom(pom_path, self.first)
            except (ValueError, UnicodeDecodeError, OSError, RecursionError) as exc:
                self.add_incomplete(rel, exc)
                continue
            poms.append(info)
            self.hash(pom_path, info.path)
            for parent_rel in info.parents:
                parent_path = Path(os.path.normpath(str(self.first_abs / parent_rel)))
                self.hash(parent_path, parent_rel)
        resource_dir = poms[0].resource_directory if poms else 'src/main/resources'
        # Spring XML: META-INF/spring/*.xml, and the entries a <Spring-Context> instruction names (paths in the jar,
        # so below the resource directory)
        locations = build.spring_context_locations(poms[0].spring_context if poms else None)
        resource_prefix = resource_dir.strip('/') + '/'
        spring_paths: List[_Walked] = []
        for item in xml_paths:
            entry = item.root_rel[len(resource_prefix):] if item.root_rel.startswith(resource_prefix) else None
            parent = PurePosixPath(item.root_rel).parent.as_posix()
            if parent == 'META-INF/spring' or parent.endswith('/META-INF/spring') or \
                    (entry is not None and build.is_spring_xml_entry(entry, locations)):
                spring_paths.append(item)
        module_descriptor = resource_dir.rstrip('/') + '/atlassian-plugin.xml'
        descriptor_paths.sort(key=lambda w: (w.rel != module_descriptor, w.rel))
        descriptors = []
        for item in descriptor_paths:
            try:
                descriptors.append(build.read_descriptor(item.path, item.rel))
            except (ValueError, UnicodeDecodeError, OSError, RecursionError) as exc:
                self.add_incomplete(item.rel, exc)
                continue
            self.hash(item.path, item.rel)
        springs = []
        for item in spring_paths:
            try:
                springs.append(build.read_spring_xml(item.path, item.rel))
            except (ValueError, UnicodeDecodeError, OSError, RecursionError) as exc:
                self.add_incomplete(item.rel, exc)
                continue
            self.hash(item.path, item.rel)
        velocity = []
        for item in velocity_paths:
            try:
                velocity.append(build.read_velocity(item.path, item.rel))
            except (ValueError, UnicodeDecodeError, OSError) as exc:
                self.add_incomplete(item.rel, exc)
                continue
            self.hash(item.path, item.rel)

        # source findings, then build facts (which also mark start-loaded source classes)
        constants = sources.build_constant_index(files)
        findings: List[model.Finding] = list(sources.source_findings(files, constants))
        facts, build_findings = build.build_facts(poms, descriptors, springs, velocity, files)
        findings.extend(build_findings)

        # built jars. A path glob names source files; the classes compiled from them are excluded in the jar too, by
        # entry patterns derived from the excluded files' class names (counted under the caller's glob).
        derived = self.derived_class_patterns(files, excluded_files)
        caller_exclusions = [model.Exclusion(package=p, path=None, source='caller', codes=None) for p in self.packages]
        caller_exclusions += [model.Exclusion(package=None, path=g, source='caller', codes=None) for g in self.paths]
        caller_exclusions += [model.Exclusion(package=None, path=d, source='caller', codes=None) for d in derived]
        derived_used: Set[str] = set()
        jar_facts: List[model.JarFacts] = []
        jar_classes: List[model.JarClass] = []
        jar_findings: List[model.Finding] = []
        jar_gaps: Set[str] = set()
        jar_class_names: Set[str] = set()
        for jar_path in self.options.jars:
            display = self.rel(Path(jar_path))
            scanned = jar.read_jar(Path(jar_path), display, caller_exclusions)
            top_failed = any(i.file == display and i.reason in ('unreadable', 'bad-zip') for i in scanned.incomplete)
            self.incomplete.extend(scanned.incomplete)
            if top_failed:
                continue
            for item in scanned.incomplete:
                if item.reason == 'bad-zip' and '!/' in item.file:
                    jar_gaps.add('nested-jar-unreadable')
            jar_facts.append(scanned.facts)
            jar_classes.extend(scanned.classes)
            jar_class_names.update(c.name for c in scanned.classes)
            jar_class_names.update(scanned.excluded_classes)
            jar_findings.extend(scanned.findings)
            for pattern, codes in scanned.excluded_counts.items():
                if pattern in derived:
                    derived_used.add(pattern)
                    pattern = derived[pattern]
                kind = 'p' if pattern in self.packages else 'g'
                for code, n in codes.items():
                    self.count(kind, pattern, code, n)
                self.counts.setdefault((kind, pattern), {})

        # caller exclusions on source and build-file findings
        kept: List[model.Finding] = []
        for finding in findings:
            key = excluded_files.get(finding.file)
            if key is None and finding.language in (build.XML_LANGUAGE, build.VELOCITY_LANGUAGE):
                hit = self.path_exclusion(finding.file)
                key = 'g:' + hit if hit is not None else None
            if key is not None:
                self.count(key[0], key[2:], finding.code)
            else:
                kept.append(finding)
        findings = kept

        # source context needed by the jar findings
        source_acquired = {f.symbol for f in findings
                           if f.code in ('acquire.component-import', 'acquire.confluence-import')
                           and f.scope == 'main' and f.symbol}
        jar_findings = [f for f in jar_findings
                        if not (f.code == 'acquire.generated' and f.facts.get('source') == 'spring-index'
                                and f.symbol in source_acquired)]
        findings.extend(jar_findings)
        unmatched = self.unmatched(jar_findings, files, findings, excluded_files)
        unmatched += self.unmatched_calls(jar_classes, jar_findings, files, findings, excluded_files, unmatched)
        findings.extend(unmatched)
        self.manifest_plugin_key(findings, facts, files, jar_facts)

        # compiler errors from the build log
        errors: List[model.Finding] = []
        build_failed = False
        if self.options.build_log is not None:
            try:
                text = Path(self.options.build_log).read_text(encoding='utf-8', errors='replace')
            except OSError as exc:
                raise model.UsageError('build log is not readable: {}'.format(exc))
            # a failure the log reports without a compiler error line in a file of the module (a manifest or
            # dependency error, or errors only outside the roots) still makes the build failed
            build_failed = build.build_log_failed(text)
            for error in build.parse_build_log(text, self.roots, self.first):
                build_failed = True
                key = excluded_files.get(error.file)
                if key is None:
                    hit = self.path_exclusion(error.file)
                    key = 'g:' + hit if hit is not None else None
                finding = self.compile_error(error, files)
                if key is not None:
                    self.count(key[0], key[2:], finding.code)
                else:
                    errors.append(finding)
        findings.extend(errors)

        # numbering
        findings.sort(key=lambda f: (f.file, f.line, f.column, f.code, f.snippet))
        for number, finding in enumerate(findings, 1):
            finding.id = 'F{}'.format(number)
        at_member: Dict[Tuple[str, int], str] = {}
        for finding in findings:
            if finding.code in REMOVED_MEMBER_CODES:
                at_member.setdefault((finding.file, finding.line), finding.id)
        for finding in errors:
            hit = at_member.get((finding.file, finding.line))
            finding.facts['atRemovedMember'] = hit is not None
            finding.facts['finding'] = hit

        # exclusions, gaps, classes
        excluded: List[model.Exclusion] = [model.Exclusion(package=None, path=p, source='default', codes=None,
                                                           skipped_source_files=self.skipped_sources.get(p, 0))
                                           for p in DEFAULT_EXCLUSIONS]
        for pkg in self.packages:
            codes = self.counts.get(('p', pkg), {})
            excluded.append(model.Exclusion(package=pkg, path=None, source='caller', codes=dict(sorted(codes.items()))))
        for glob in self.paths:
            codes = self.counts.get(('g', glob), {})
            excluded.append(model.Exclusion(package=None, path=glob, source='caller',
                                            codes=dict(sorted(codes.items()))))
        # the jar-entry patterns that excluded a class, so that verify excludes the same classes of the built jar
        for pattern in sorted(derived_used):
            excluded.append(model.Exclusion(package=None, path=pattern, source='caller', codes={}))
        gaps: Set[str] = set(jar_gaps)
        jar_missing: List[str] = []
        if not jar_facts:
            gaps.add('jar-not-scanned')
        elif self.jar_mismatch(files, excluded_files, jar_class_names):
            gaps.add('jar-mismatch')
            jar_missing = self.jar_missing_classes(files, excluded_files, jar_class_names)
        for language in lexical_languages:
            gaps.add('lexical-only:' + language)
        if build_failed:
            gaps.add('build-failed')
        source_classes = [sc for sf in files if sf.path not in excluded_files for sc in sf.classes]
        complete = not self.incomplete
        return model.ScanResult(
            schema=catalog.SCAN_SCHEMA, tool_version=catalog.TOOL_VERSION,
            roots=[str(r) for r in self.options.roots], jars=jar_facts,
            build_log=self.rel(Path(self.options.build_log)) if self.options.build_log is not None else None,
            complete=complete, incomplete=self.incomplete, gaps=[g for g in catalog.GAPS if g in gaps],
            excluded=excluded, build=facts, findings=findings, source_classes=source_classes,
            jar_classes=jar_classes, file_hashes=dict(sorted(self.hashes.items())), jar_missing_classes=jar_missing)

    @staticmethod
    def jar_mismatch(files: Sequence[sources.SourceFile], excluded_files: Dict[str, str],
                     jar_class_names: Set[str]) -> bool:
        """True when the scanned jars hold no class, or miss a top-level class of a main-scope Java source file that
        no exclusion covers: the jars were not built from these sources (another module, an empty or stale build)."""
        if not jar_class_names:
            return True
        return bool(_Scan.jar_missing_classes(files, excluded_files, jar_class_names))

    @staticmethod
    def jar_missing_classes(files: Sequence[sources.SourceFile], excluded_files: Dict[str, str],
                            jar_class_names: Set[str]) -> List[str]:
        """'<class> (<file>:<line>)' for every top-level class of a main-scope Java source file that no exclusion
        covers and that the scanned jars miss, in file order: the classes the gap jar-mismatch is about."""
        out: List[str] = []
        for sf in files:
            if sf.scope != 'main' or sf.language != 'java' or sf.path in excluded_files:
                continue
            for sc in sf.classes:
                if '$' not in sc.name and sc.name not in jar_class_names:
                    out.append('{} ({}:{})'.format(sc.name, sf.path, sc.line))
        return out

    # ----- derived exclusions and findings -------------------------------------------------------------------------

    @staticmethod
    def derived_class_patterns(files: Sequence[sources.SourceFile], excluded_files: Dict[str, str]) -> Dict[str, str]:
        """Jar-entry patterns ('**/a/b/Name.class', '**/a/b/Name$*.class') of the classes declared in source files
        that a caller path glob excludes, each mapped to that glob."""
        out: Dict[str, str] = {}
        for sf in files:
            key = excluded_files.get(sf.path)
            if key is None or not key.startswith('g:'):
                continue
            for sc in sf.classes:
                top = sc.name.split('$', 1)[0]
                if not top:
                    continue
                base = '**/' + top.replace('.', '/')
                out.setdefault(base + '.class', key[2:])
                out.setdefault(base + '$*.class', key[2:])
        return out

    @staticmethod
    def unmatched_calls(jar_classes: Sequence[model.JarClass], jar_findings: Sequence[model.Finding],
                        files: Sequence[sources.SourceFile], findings: Sequence[model.Finding],
                        excluded_files: Dict[str, str], unmatched: Sequence[model.Finding]) -> List[model.Finding]:
        """jar.unmatched for a top-level class whose built classes (nested and anonymous classes included) make more
        calls to a Bandana manager's getValue, setValue, removeValue or getKeys than the source scan found reads and
        writes of that kind in the class: a call the source scan could not follow."""
        file_of: Dict[str, str] = {}
        for sf in files:
            for sc in sf.classes:
                file_of.setdefault(sc.name.split('$', 1)[0], sf.path)
        source_counts: Dict[str, Dict[str, int]] = {}
        for finding in findings:
            if finding.language in ('class', 'manifest') or finding.enclosing_class is None or \
                    finding.scope != 'main' or finding.code not in _MANAGER_CALL_CODES.values():
                continue
            counts = source_counts.setdefault(finding.enclosing_class.name.split('$', 1)[0], {})
            counts[finding.code] = counts.get(finding.code, 0) + 1
        flagged = {f.symbol for f in unmatched if f.symbol}
        class_ref = {f.symbol: f for f in jar_findings if f.code == 'jar.class-ref' and f.symbol}
        groups: Dict[str, List[model.JarClass]] = {}
        for item in jar_classes:
            outer = item.name.split('$', 1)[0]
            path = file_of.get(outer)
            if path is None or path in excluded_files:
                continue
            groups.setdefault(outer, []).append(item)
        out = []
        for outer, items in sorted(groups.items()):
            if any(item.name in flagged for item in items):
                continue
            jar_counts: Dict[str, int] = {}
            callers: Dict[str, Set[str]] = {}
            for item in items:
                for method, n in item.manager_calls.items():
                    code = _MANAGER_CALL_CODES.get(method)
                    if code is None:
                        continue
                    jar_counts[code] = jar_counts.get(code, 0) + n
                    callers.setdefault(code, set()).add(item.name)
            found = source_counts.get(outer, {})
            missing = sorted(c for c, n in jar_counts.items() if n > found.get(c, 0))
            if not missing:
                continue
            names = sorted({name for c in missing for name in callers[c]})
            anchor_name = outer if outer in names and outer in class_ref else next(
                (name for name in names if name in class_ref), None)
            if anchor_name is None:
                continue
            anchor = class_ref[anchor_name]
            out.append(model.Finding(
                id='', code='jar.unmatched', file=anchor.file, line=anchor.line, column=anchor.column,
                snippet=anchor.snippet, scope=anchor.scope, language=anchor.language, symbol=anchor.symbol,
                enclosing_class=anchor.enclosing_class, member=None, context=None, key=None, value_type=None,
                literal_write=None,
                facts={'class': anchor_name, 'calls': missing, 'classes': names,
                       'jarCalls': {c: jar_counts[c] for c in missing}, 'sourceCalls': {c: found.get(c, 0)
                                                                                       for c in missing}}))
        return out

    @staticmethod
    def unmatched(jar_findings: Sequence[model.Finding], files: Sequence[sources.SourceFile],
                  findings: Sequence[model.Finding], excluded_files: Dict[str, str]) -> List[model.Finding]:
        """jar.unmatched for every jar class with Bandana references whose source file shows no Bandana finding."""
        file_of: Dict[str, str] = {}
        for sf in files:
            for sc in sf.classes:
                file_of.setdefault(sc.name.split('$', 1)[0], sf.path)
        seen_files = {f.file for f in findings if f.language not in ('class', 'manifest')} | set(excluded_files)
        out = []
        for finding in jar_findings:
            if finding.code != 'jar.class-ref' or not finding.symbol:
                continue
            top = finding.symbol.split('$', 1)[0]
            path = file_of.get(top)
            if path is not None and path in seen_files:
                continue
            out.append(model.Finding(
                id='', code='jar.unmatched', file=finding.file, line=finding.line, column=finding.column,
                snippet=finding.snippet, scope=finding.scope, language=finding.language, symbol=finding.symbol,
                enclosing_class=finding.enclosing_class, member=None, context=None, key=None, value_type=None,
                literal_write=None, facts={'class': finding.symbol}))
        return out

    @staticmethod
    def manifest_plugin_key(findings: List[model.Finding], facts: model.BuildFacts,
                            files: Sequence[sources.SourceFile], jar_facts: Sequence[model.JarFacts]) -> None:
        """When a built jar was scanned, its Atlassian-Plugin-Key decides hint.plugin-key (the built manifest wins
        over the POM)."""
        keys = [j.plugin_key for j in jar_facts if j.plugin_key]
        if not keys:
            return
        manifest_key = keys[0]
        existing = {(f.file, f.line): f for f in findings if f.code == 'hint.plugin-key'}
        findings[:] = [f for f in findings if f.code != 'hint.plugin-key']
        by_path = {sf.path: sf for sf in files}
        classes = {sc.name: sc for sf in files for sc in sf.classes}
        for task in facts.upgrade_tasks:
            if not task.plugin_key or task.plugin_key == manifest_key:
                continue
            old = existing.get((task.file, task.line))
            if old is not None:
                old.facts = dict(old.facts, taskKey=task.plugin_key, manifestKey=manifest_key)
                findings.append(old)
                continue
            sf = by_path.get(task.file)
            snippet = sources.snippet_at(sf, task.line) if sf is not None else ''
            sc = classes.get(task.class_name)
            findings.append(model.Finding(
                id='', code='hint.plugin-key', file=task.file, line=task.line, column=1, snippet=snippet,
                scope=sf.scope if sf else 'main', language=sf.language if sf else 'java', symbol=None,
                enclosing_class=model.EnclosingClass(name=task.class_name,
                                                     spring_managed=bool(sc and sc.spring_managed),
                                                     implements_bandana=False, upgrade_task=True),
                member=None, context=None, key=None, value_type=None, literal_write=None,
                facts={'taskKey': task.plugin_key, 'manifestKey': manifest_key}))

    @staticmethod
    def compile_error(error: build.CompileErrorFact, files: Sequence[sources.SourceFile]) -> model.Finding:
        suffix = PurePosixPath(error.file).suffix
        snippet = ''
        for sf in files:
            if sf.path == error.file:
                snippet = _mask_strings(sources.snippet_at(sf, error.line))
                break
        return model.Finding(
            id='', code='build.compile-error', file=error.file, line=error.line, column=error.column or 0,
            snippet=snippet, scope=scope_of(error.file), language=sources.LANGUAGES.get(suffix, 'java'),
            symbol=error.symbol, enclosing_class=None, member=None, context=None, key=None, value_type=None,
            literal_write=None,
            facts={'message': error.message, 'symbol': error.symbol, 'atRemovedMember': False, 'finding': None})


def run_scan(options: ScanOptions) -> model.ScanResult:
    """Scan the roots, jars and build log of ``options``. Raises model.UsageError for a missing root, an exclusion
    outside every root or an unreadable build log; everything else that cannot be read is recorded as incomplete."""
    return _Scan(options).run()
