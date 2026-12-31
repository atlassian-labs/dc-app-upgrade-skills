"""The skill text matches the code: commands, anchors, decision questions and options, table rows and links."""

from __future__ import annotations

import re
import unittest
from pathlib import Path
from typing import Dict, List, Set

import support  # noqa: F401

import bandana_scan
from bandana import catalog, report

SKILL_DIR = support.SKILL_DIR
REFERENCES = support.REFERENCES_DIR
DOCUMENTS = [SKILL_DIR / 'SKILL.md'] + sorted(REFERENCES.glob('*.md'))


def github_anchor(heading: str) -> str:
    text = heading.strip().lower()
    text = re.sub(r'[^\w\- ]', '', text)
    return text.replace(' ', '-')


def headings(path: Path) -> List[str]:
    out = []
    fenced = False
    for line in path.read_text(encoding='utf-8').split('\n'):
        if line.startswith('```'):
            fenced = not fenced
            continue
        if not fenced:
            match = re.match(r'#{1,6} (.*)$', line)
            if match:
                out.append(match.group(1))
    return out


def anchors(path: Path) -> Set[str]:
    return {github_anchor(h) for h in headings(path)}


def section(text: str, heading: str) -> str:
    """The text under a heading line, up to the next heading of the same or a higher level."""
    level = len(heading) - len(heading.lstrip('#'))
    start = text.index(heading + '\n') + len(heading) + 1
    stop = re.compile(r'^#{1,%d} ' % level, re.M).search(text, start)
    return text[start:stop.start() if stop else len(text)]


def first_cells(text: str) -> List[str]:
    return re.findall(r'^\| `([^`]+)` \|', text, re.M)


def subcommand_flags() -> Dict[str, Set[str]]:
    parser = bandana_scan._parser()
    sub_action = next(a for a in parser._actions if a.__class__.__name__ == '_SubParsersAction')
    flags: Dict[str, Set[str]] = {}
    for name, sub in sub_action.choices.items():
        flags[name] = {opt for action in sub._actions for opt in action.option_strings if opt.startswith('--')}
    return flags


class CommandTests(unittest.TestCase):
    def test_commands_use_existing_subcommands_and_flags(self):
        flags = subcommand_flags()
        self.assertEqual(set(flags), {'scan', 'plan', 'generate', 'fix-imports', 'verify'})
        problems = []
        for path in DOCUMENTS:
            text = path.read_text(encoding='utf-8')
            for match in re.finditer(r'bandana_scan\.py\s+([a-z-]+)([^\n`]*)', text):
                command, rest = match.group(1), match.group(2)
                if command not in flags:
                    problems.append('{}: unknown subcommand {}'.format(path.name, command))
                    continue
                for flag in re.findall(r'(--[a-z0-9-]+)', rest):
                    if flag not in flags[command]:
                        problems.append('{}: {} has no {}'.format(path.name, command, flag))
            for match in re.finditer(r'`(scan|plan|generate|fix-imports|verify)( --[^`]*)`', text):
                for flag in re.findall(r'(--[a-z0-9-]+)', match.group(2)):
                    if flag not in flags[match.group(1)]:
                        problems.append('{}: {} has no {}'.format(path.name, match.group(1), flag))
        self.assertEqual(problems, [])

    def test_skill_front_matter(self):
        text = (SKILL_DIR / 'SKILL.md').read_text(encoding='utf-8')
        front = text.split('---\n')[1]
        self.assertIn('name: ' + catalog.TOOL_NAME + '\n', front)
        self.assertRegex(front, r'(?m)^description: \S.*$')
        self.assertIn('  version: ' + catalog.TOOL_VERSION, front)


class AnchorTests(unittest.TestCase):
    def test_rules_and_warnings(self):
        path = REFERENCES / 'choose-store.md'
        found = anchors(path)
        for name in catalog.RULE_NAMES:
            self.assertIn(name, found)
        for name in ('which-store', 'warnings', 'confluence-owned-keys'):
            self.assertIn(name, found)
        warnings = first_cells(section(path.read_text(encoding='utf-8'), '## Warnings'))
        self.assertEqual(sorted(warnings), sorted(catalog.WARNING_NAMES))
        rule_headings = [github_anchor(h) for h in headings(path) if h.startswith('`')]
        self.assertEqual(sorted(rule_headings), sorted(catalog.RULE_NAMES))

    def test_decisions(self):
        path = REFERENCES / 'decisions.md'
        text = path.read_text(encoding='utf-8')
        found = anchors(path)
        for name in ('refusal-rules', 'decision-record-format', 'decision-catalogue', 'documented-defaults',
                     'helper-refusals'):
            self.assertIn(name, found)
        for name, info in catalog.SLUGS.items():
            with self.subTest(slug=name):
                body = section(text, '### `{}`'.format(name))
                self.assertEqual(body.strip().split('\n\n')[0].strip(), info.question)
                listed = re.findall(r'^- `([a-z0-9.-]+)`', body, re.M)
                self.assertEqual([o for o in listed if o in info.options], list(info.options))
                self.assertEqual([o for o in listed if o not in info.options], [])
        refusals = first_cells(section(text, '## Helper refusals'))
        self.assertEqual(sorted(refusals), sorted(catalog.REFUSAL_CODE_NAMES))
        for item in catalog.REFUSAL_RULES:
            self.assertIn(item.anchor.split('#', 1)[1], found)
        rule_section = section(text, '## Refusal rules')
        self.assertEqual(sorted(re.findall(r'^### (.+)$', rule_section, re.M)),
                         sorted(item.heading for item in catalog.REFUSAL_RULES))

    def test_plan_format_tables(self):
        path = REFERENCES / 'plan-format.md'
        text = path.read_text(encoding='utf-8')
        found = anchors(path)
        for name in ('scanjson', 'planjson', 'decisionsjson', 'verifyjson', 'helper-results', 'finding-codes',
                     'site-ids', 'statuses', 'exit-codes', 'site-kinds-the-skill-does-not-convert-yet'):
            self.assertIn(name, found)
        codes = first_cells(section(text, '## Finding codes'))
        self.assertEqual(sorted(codes), sorted(catalog.FINDING_CODES))
        statuses = first_cells(section(text, '## Statuses'))
        self.assertTrue(set(catalog.STATUS_REASONS) <= set(statuses))
        self.assertTrue(set(statuses) <= set(catalog.STATUS_REASONS) | set(catalog.STATUSES))
        holds = first_cells(section(text, '## Site kinds the skill does not convert yet'))
        self.assertEqual(sorted(holds), sorted(catalog.HOLD_NAMES))
        for reason in catalog.REPORT_REASONS:
            self.assertIn('`{}`'.format(reason), text)
        for gap in catalog.GAPS:
            self.assertIn('`{}`'.format(gap), text)

    def test_verify_checks(self):
        path = REFERENCES / 'verify.md'
        text = path.read_text(encoding='utf-8')
        for name in ('static-checks', 'bridge-and-strict-checks', 'verdicts', 'runtime-protocol',
                     'what-is-not-evidence', 'manual-checks-without-python', 'diagnostics'):
            self.assertIn(name, anchors(path))
        rows = re.findall(r'^\| (V\d+) \|', text, re.M)
        self.assertEqual(rows, list(catalog.CHECK_ORDER))

    def test_other_reference_headings(self):
        required = {
            'migration.md': ['the-four-decisions', 'release-mode', 'answer-the-decisions', 'apply-in-this-order',
                             'must-not', 'when-a-helper-cannot-run', 'split-mode', 'verify', 'report'],
            'bridge-release.md': ['release-lines', 'customer-release-order', 'numbering',
                                  'values-the-conversion-did-not-copy', 'retire', 'rollback'],
            'stores.md': ['plugin-settings', 'space-properties', 'active-objects', 'user-stores', 'release-order'],
            'report-template.md': ['while-unanswered-sentences', 'rules'],
        }
        for name, wanted in required.items():
            found = anchors(REFERENCES / name)
            for anchor in wanted:
                self.assertIn(anchor, found, name)

    def test_catalog_anchors_resolve(self):
        refs = [catalog.FINDING_CODES_ANCHOR, catalog.HOLDS_ANCHOR, catalog.STATUSES_ANCHOR, catalog.CHECKS_ANCHOR,
                catalog.VERDICTS_ANCHOR]
        refs += [r.anchor for r in catalog.RULES.values()] + [s.anchor for s in catalog.SLUGS.values()]
        refs += [w.anchor for w in catalog.WARNINGS.values()] + [r.anchor for r in catalog.REFUSAL_CODES.values()]
        refs += [r.anchor for r in catalog.REFUSAL_RULES]
        for ref in sorted(set(refs)):
            path, _, anchor = ref.partition('#')
            target = SKILL_DIR / path
            self.assertTrue(target.is_file(), ref)
            self.assertIn(anchor, anchors(target), ref)


def flat(text: str) -> str:
    """Whitespace collapsed, so that a sentence wrapped across lines still matches."""
    return ' '.join(text.split())


class TextFromCodeTests(unittest.TestCase):
    """Sentences that report.py prints and the references quote must be the same strings."""

    def test_while_unanswered_sentences_are_verbatim(self):
        text = (REFERENCES / 'report-template.md').read_text(encoding='utf-8')
        body = flat(section(text, '## While unanswered sentences'))
        plain = report.CONSEQUENCE_SENTENCES['plain']
        for name, sentence in report.CONSEQUENCE_SENTENCES.items():
            with self.subTest(consequence=name):
                if name == 'plain-residue':
                    # the template gives the residue sentence as "the sentence above, followed by" its suffix
                    self.assertTrue(sentence.startswith(plain + ' '))
                    sentence = sentence[len(plain) + 1:]
                self.assertIn('"{}"'.format(flat(sentence)), body)

    def test_held_sentences_are_quoted_as_rendered(self):
        text = (REFERENCES / 'report-template.md').read_text(encoding='utf-8')
        body = flat(section(text, '## While unanswered sentences'))
        for hold in catalog.HOLD_NAMES:
            sentence = report.HELD_SENTENCES[hold]
            if sentence == report._NO_DEFAULT:
                continue
            with self.subTest(hold=hold):
                rendered = report._held_sentences([hold])
                self.assertEqual(rendered, [sentence])
                self.assertIn('- "{}"'.format(flat(rendered[0])), body)

    def test_template_lists_only_active_hold_sentences(self):
        # a hold that is lifted takes its sentence out of the template as well
        text = (REFERENCES / 'report-template.md').read_text(encoding='utf-8')
        body = section(text, '## While unanswered sentences')
        listed = body.split('Held site kinds and options are explained with these sentences:', 1)[1]
        listed = listed.split('The release-order paragraph', 1)[0]
        quoted = [flat(m) for m in re.findall(r'^- "(.*)"$', listed, re.M)]
        expected = [flat(s) for s in report._held_sentences(catalog.HOLD_NAMES) if s != report._NO_DEFAULT]
        self.assertEqual(sorted(quoted), sorted(expected))

    def test_text_names_only_active_holds(self):
        # a hold that is lifted is no longer named as a hold anywhere in SKILL.md or the references
        for path in [SKILL_DIR / 'SKILL.md'] + sorted(REFERENCES.glob('*.md')):
            text = path.read_text(encoding='utf-8')
            with self.subTest(file=path.name):
                for name in re.findall(r'\bholds? `([a-z][a-z-]*)`', text):
                    self.assertIn(name, catalog.HOLD_NAMES)
                self.assertNotIn('`map-copy`', text)

    def test_migration_runs_generate_then_fix_imports(self):
        raw = (REFERENCES / 'migration.md').read_text(encoding='utf-8')
        order = flat(section(raw, '## Apply in this order'))
        self.assertLess(order.index('bandana_scan.py generate --plan'),
                        order.index('bandana_scan.py fix-imports --plan'))
        self.assertIn('it is not a source-only plan, its release mode is set', order)
        self.assertNotIn('refuse with `held`', flat(raw))

    def test_no_text_says_the_task_is_not_generated(self):
        # the conversion task is generated in this version: no reference, and no sentence the code prints, says
        # otherwise
        self.assertNotIn('generated-task', report.HELD_SENTENCES)
        for path in DOCUMENTS:
            with self.subTest(document=path.name):
                text = flat(path.read_text(encoding='utf-8'))
                self.assertNotIn('does not yet generate the conversion', text)
                self.assertNotIn('does not generate the conversion', text)
                self.assertNotIn('generation.available: false', text)

    def test_plan_format_excluded_row_and_unresolved_facts(self):
        text = (REFERENCES / 'plan-format.md').read_text(encoding='utf-8')
        scan_rows = [line for line in section(text, '## `scan.json`').split('\n') if line.startswith('| `excluded` |')]
        self.assertEqual(len(scan_rows), 1)
        self.assertIn('codes: {}', scan_rows[0])
        self.assertIn('caller', scan_rows[0])
        codes = section(text, '## Finding codes')
        self.assertIn('facts.unresolved', codes)
        self.assertIn('context-unresolved', codes)


class VerifyScopeTests(unittest.TestCase):
    """One rule for verify in every place that states it: run on every run past the stop rule, also when no code
    changed; not run at a stop-rule status, and the draft says so (report.stop_rule_status)."""

    def test_stop_rule_names_the_statuses_the_draft_marks(self):
        text = flat(section((SKILL_DIR / 'SKILL.md').read_text(encoding='utf-8'), '## Stop or continue'))
        named = set(re.findall(r'`([a-z0-9-]+)`', text))
        statuses = {s for s in named if s in catalog.STATUSES}
        reasons = {r for r in named if r in catalog.STATUS_REASONS}
        self.assertEqual(statuses, set(report.STOP_STATUSES) | {'blocked'})
        self.assertEqual(reasons, set(report.STOP_BLOCKED_REASONS))
        self.assertIn('A run that stops does not run `verify`.', text)
        self.assertIn('"Bridge verification of the built jar" row already says that it was not run and why', text)
        self.assertIn(report.VERIFICATION_ROWS[1], text)

    def test_every_place_runs_verify_past_the_stop_rule_also_without_code_changes(self):
        skill = flat((SKILL_DIR / 'SKILL.md').read_text(encoding='utf-8'))
        self.assertIn('on a run past the stop rule, also `decisions.json` (when a decision is answered), '
                      '`generate.json` and `fix-imports.json` (when the run generates the conversion), the rescan '
                      'and `verify.json`, whether or not the run changed code', skill)
        self.assertNotIn('after editing, `decisions.json`', skill)
        verify = flat((REFERENCES / 'verify.md').read_text(encoding='utf-8'))
        self.assertIn('Every run past the stop rule of [SKILL.md](../SKILL.md#stop-or-continue), also one that changed '
                      'no code:', verify)
        self.assertNotIn('Every run that changed code', verify)
        migration = flat((REFERENCES / 'migration.md').read_text(encoding='utf-8'))
        self.assertIn('and verify ([Verify](#verify)), also when this run changed no code.', migration)
        self.assertIn('On every run that reaches this file, also one that changed no code, follow', migration)
        template = flat((REFERENCES / 'report-template.md').read_text(encoding='utf-8'))
        self.assertIn('On a run past the stop rule of [SKILL.md](../SKILL.md#stop-or-continue), complete it after '
                      '`verify` has run. At a stop-rule status nothing is edited and `verify` is not run', template)
        self.assertNotIn('in this order. Complete it after `verify` has run.', template)
        # with no jar there is nothing to verify: the same row text in verify.md and migration.md
        row = '`not run: the module does not build against Confluence 10.2`'
        self.assertIn(row, verify)
        self.assertIn(row, migration)

    def test_walk_skips_are_the_ones_skill_md_names(self):
        from bandana import scan as scanner
        text = flat((SKILL_DIR / 'SKILL.md').read_text(encoding='utf-8'))
        sentence = text.split('The scan never enters', 1)[1].split('\n', 1)[0].split('- Add', 1)[0]
        named = set(re.findall(r'`([^`]+)`', sentence))
        self.assertEqual(named - {'src'}, set(scanner.WALK_SKIP) - {'.git', '.hg', '.svn'} | {'node_modules'})
        self.assertEqual(set(scanner.AGENT_DIRS), {'.claude', '.rovodev', '.rovo', '.agents'})



class WarningTextTests(unittest.TestCase):
    def test_early_read_row_names_the_stale_snapshot(self):
        # the run-confirmed start order on 10.2.15: the plugin is enabled before its task runs, so a value read once
        # at enable stays stale unless the task refreshes it
        text = (REFERENCES / 'choose-store.md').read_text(encoding='utf-8')
        rows = [line for line in section(text, '## Warnings').split('\n') if line.startswith('| `early-read` |')]
        self.assertEqual(len(rows), 1)
        self.assertIn('Do not keep a value read there for later use unless the task refreshes it', rows[0])
        self.assertIn('the plugin was enabled about 2 seconds before its upgrade task ran', rows[0])
        self.assertIn('saw it empty and stayed stale after the task had copied the values', rows[0])

class StrictModeScopeTests(unittest.TestCase):
    """`verify --mode strict` is for a jar with no Bandana at all: the release for Confluence 11 of the two-line route,
    or a release that retires the conversion. The one jar of the one-release route (`bridge`) keeps its reader and
    optional Bandana imports, so strict fails for it: no sentence may ask for strict without naming its route."""

    MARKERS = ('two lines', 'two-line', 'retire', '`split`')

    def sentences(self, path):
        lines = [line for line in path.read_text(encoding='utf-8').splitlines()
                 if not line.lstrip().startswith(('|', '#', '```', 'python3 '))]
        return re.split(r'(?<=[.!?])\s+(?=[A-Z`(\[*-])', flat('\n'.join(lines)))

    def test_no_sentence_asks_for_strict_on_the_one_jar(self):
        for path in [SKILL_DIR / 'SKILL.md', REFERENCES / 'verify.md', REFERENCES / 'migration.md']:
            for sentence in self.sentences(path):
                if '--mode strict' not in sentence:
                    continue
                with self.subTest(path=path.name, sentence=sentence[:80]):
                    self.assertTrue(any(marker in sentence for marker in self.MARKERS), sentence)

    def test_the_one_release_jar_is_checked_in_bridge_mode(self):
        verify = flat((REFERENCES / 'verify.md').read_text(encoding='utf-8'))
        self.assertIn('With one release (`bridge`), the tree this run leaves is also the release for Confluence 11: '
                      'check it with `--mode bridge` only.', verify)
        self.assertIn('With one release: skip this item; item 2 applies to the one jar.', verify)
        self.assertNotIn('For the built jar of the release for Confluence 11, run the same `verify` command with '
                         '`--mode strict`', verify)


class LinkTests(unittest.TestCase):
    def test_relative_links_resolve(self):
        problems = []
        for path in DOCUMENTS:
            fenced = False
            for number, line in enumerate(path.read_text(encoding='utf-8').split('\n'), 1):
                if line.startswith('```'):
                    fenced = not fenced
                    continue
                if fenced:
                    continue
                for match in re.finditer(r'\]\(([^)\s]+)\)', line):
                    link = match.group(1)
                    if re.match(r'^[a-z]+:', link):
                        continue
                    target_text, _, anchor = link.partition('#')
                    target = (path.parent / target_text).resolve() if target_text else path
                    if not target.exists():
                        problems.append('{}:{}: missing {}'.format(path.name, number, link))
                    elif anchor and target.suffix == '.md' and anchor not in anchors(target):
                        problems.append('{}:{}: no heading for {}'.format(path.name, number, link))
        self.assertEqual(problems, [])


if __name__ == '__main__':
    unittest.main()
