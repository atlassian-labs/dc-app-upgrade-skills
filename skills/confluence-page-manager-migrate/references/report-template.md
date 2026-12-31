# Report template and reply

Write `report.md` in the evidence directory with these headings, in this order. Keep every heading; write "None."
under an empty one. Row numbers and decision IDs refer to [mappings.md](mappings.md). At `BLOCKED` or
`NOT_APPLICABLE`, and for an assessment-only request, nothing is edited: fill in what was found (for an assessment,
the planned changes go under "Changed"), and mark the checks that did not run `not run` with the reason. The
[Reply](#reply) and [Caller's arrays](#callers-arrays) sections below the template are not part of `report.md`.

```markdown
# Confluence page manager migration report: <module>

Status: <MIGRATED | MIGRATED_NEEDS_REVIEW | REPORT_ONLY | NOT_APPLICABLE | BLOCKED> because <one sentence>.
Outcome: <the outcome sentence for the status, from [Reply](#reply), word for word; also the reply's first line>
Target (aim): one jar built against Confluence 10.2.15 that also compiles against 11.1.0. Version property: <name>.
Decisions: D1 recommended option taken<, every other decision ID taken, each with "recommended option taken", or with "caller asked: <option>" when the caller asked for another option>.
Deviations: <None. | for each departure from a step or row of this skill: "<step or row>: <what was done instead>, because <reason>">.

## Changed

| # | File:line before any edit (as in the before compile) | Removed member (row) | Replacement | Kind |
|---|---|---|---|---|
| 1 | src/main/java/com/example/StatsResource.java:41 | countCurrentPages() (2) | getPageStatistics() → getCurrentPagesCount | mechanical |

## Needs review

One entry per guided change: file:line as in Changed, row, decision ID, "recommended option taken" or "caller asked: <option>", and the
difference the developer must check (from the row's notes in the mapping). Also the notes a mechanical row asks for, the entry of a replaced
version shim, and row 15b's test-run note.

## Tests moved

| File:line | Before | After |
|---|---|---|

## Import-Package

Packages added to a hand-written list, or "generated (`*`), unchanged".

## Not changed (report only)

| File:line | Removed member (row) | Why | What the developer can do |
|---|---|---|---|

For a reflective lookup whose names cannot all be told, write `names not known` as the removed member, and the
condition that failed under Why.

Below the table, when it has Java rows, or Kotlin rows in a module whose build compiles Kotlin, that call a removed
member directly: the module does not compile against
11.1.0 until these are redesigned or removed. In test runs on Confluence 11.0.0 and 11.1.0, unchanged jars that still
contained such calls installed and stayed enabled but threw `NoSuchMethodError` when one of these calls ran (an
`ITERATE_ALL` that only fed such a call did not fail by itself); this module's jars were not run. When it has Java
rows that reach a removed member by name: such a call compiles against 11.1.0 unchanged; in a test run on 11.0.0
an unchanged lookup on `PageManager` threw `NoSuchMethodException`; this module's jars were not run. For other rows
outside Java source or in bundled code, say that no test run covered them. For a row 15a call whose argument is
`ITERATE_ALL`, say that the 11.1.0 compile reports only the constant, not the call.

## Outside this skill

Compiler errors and search hits that belong to other migrations, with file:line and the migration they belong to.
Compiler warnings and notes (such as `unknown enum constant jakarta.persistence.*`) are not entries.

## Verification

| Check | Result | Ran? |
|---|---|---|
| Compile against 11.1.0 on JDK 25 (before / after, errors at removed members; partial: what was not compiled; for a module migrated under stop rule 3, its own line of the reactor summary) | | |
| Build against 10.2.15 with tests (before / after, test counts) | | |
| Searches and jar scan for removed members (lines left) | | |
| Import-Package of the built jar (rows 1, 7) | | |
| Diff (only hit lines, imports, moved tests, Import-Package) | | |
| Install on Confluence 10.2.15 and 11.1.0 test instances, same results | | not run by the skill |
```

End `report.md` with the summary line (one per module):
`confluence-page-manager-migrate: <STATUS> migrated=<n> review=<n> report-only=<n> outside=<n> report=<path>`.
`migrated` counts changed call sites (rows of "Changed"; a reflective dispatch gives one per removed name),
`review` the guided ones among them, `report-only` the rows of "Not changed", `outside` the entries of "Outside
this skill". Moved tests are not counted. The Deviations line records where the run did not follow this skill,
including commands the host refused and what was run instead; following a stop rule's own path is not a deviation,
and the line never permits a decision option that the caller did not ask for.

## Reply

The skill runs no jar on a Confluence site. Every run, at every status, ends with this reply.

**First line(s).** Take the one outcome sentence for the status. It is the `Outcome:` line of `report.md` and the
first line of your reply. One module: the sentence alone. Several modules: one line per module,
`<module>: <sentence>`, in the order of the summary lines. When a caller such as `migrate-dc-app` collects the
result, return these lines to it and let it format its own reply.

| Status | Outcome sentence |
|---|---|
| `MIGRATED`, `MIGRATED_NEEDS_REVIEW` | Migrated and built against 10.2.15; <compiled against 11.1.0 \| the 11.1.0 compile was not run: <reason>>; not run on a Confluence site. |
| `REPORT_ONLY` | Migrated <n> of <m> uses and built against 10.2.15; <compiled against 11.1.0 \| the 11.1.0 compile still fails at uses left unchanged \| the 11.1.0 compile was not run: <reason>>; not run on a Confluence site. |
| `NOT_APPLICABLE` | No use of these removed members found; nothing edited; not run on a Confluence site. |
| `BLOCKED` | Blocked, nothing edited: <reason>; not run on a Confluence site. |
| assessment only (status not `BLOCKED`) | Assessment only, nothing edited: <STATUS> expected; not run on a Confluence site. |

Here <n> is `migrated` and <m> is `migrated` plus `report-only` of the summary line. If 11.1.0 compile errors
outside this skill remain, write "compiled against 11.1.0 except for the errors listed as outside this skill" (for
`REPORT_ONLY` with failing uses: "the 11.1.0 compile still fails at uses left unchanged and at the errors listed as
outside this skill"); if that compile was partial, add "(partial: <what was not compiled>)".

**Every other sentence** of the reply has one of these shapes, filled from this run (`report.md` follows the
template above):
- changed: "`<file>:<line>`: `<old call>` replaced by `<new call>` (row <n>)", with the row's notes from
  [mappings.md](mappings.md) on what the new code does, read from the code (no test-run note); also
  "`<file>:<line>`: stub moved to `<replacement>` (D6)" and "`Import-Package`: `<package>` added (D7)";
- left: "`<file>:<line>`: `<member>` left unchanged (row <n>): <reason>", and what the developer can do; also
  "`<item>` unchanged: <reason>" for what is not a hit and was left as it is, such as
  "`Import-Package` unchanged: generated (`*`)" (under left, never under changed);
- to check: the report's Needs review entries, Decisions, Deviations and "Outside this skill" entries, in short,
  keeping each note's consequence and hedge (test-run notes stay in `report.md`);
- ran: the commands used, "Built against 10.2.15: <result>, <t> tests run, <f> failed", "Compiled against 11.1.0:
  <result, and the file:line of each error left>" and "Searches and jar scan: <lines left>";
- not run: "Not run on a Confluence site; installing it on 10.2.15 and 11.1.0 test instances is the developer's
  step", and "Nothing committed or pushed".

No jar was run, so do not claim what this module's jar or any other jar does when installed on a Confluence
version, and do not call the app ready or compatible: give the build or compile result instead (for example "the
11.1.0 compile still fails at `<file>:<line>`"). Copy the notes that mappings.md and this template give for a row as
written, with their hedges; test-run notes go in `report.md` only.

While a use is left unchanged, the migration is not complete: keep the status (`REPORT_ONLY`) and its outcome
sentence, and give each such use its left sentence. Never report such a run as `MIGRATED` or as fully migrated.

**Last line(s).** End the reply with the summary line(s) that end `report.md`, with the full report path.

## Caller's arrays

When `migrate-dc-app` (or another caller) asks for its report arrays, map this run to them at every status, also when the run stopped:
- `migrated_apis`: one line per row of "Changed", with its file:line and row; a guided row also names its decision
  ID, how it was taken and `needs review`.
- `skipped_candidates`: one line per item this run leaves unchanged, as
  `confluence-page-manager-migrate: <file>:<line>: <member> left unchanged (row <n>): <reason>`, one per row of "Not
  changed": a report-only row (9, 14, 15a), a non-Java hit outside SKILL.md step 5's rule or a hit in bundled code,
  a reflective call whose form or a condition of its rule does not fit, a protected path, a template that does not
  fit, a test that cannot keep its expected value or whose code stays unchanged, a call site restored after a
  failed check. Also `confluence-page-manager-migrate: <file>:<line>: outside this skill: <error or hit>; belongs to
  <migration>` for each entry of "Outside this skill"; for an assessment-only run, each planned change; at
  `BLOCKED`, each hit not edited (`not edited: the run stopped BLOCKED`); and
  `confluence-page-manager-migrate: <check>: not run: <reason>; left to <the caller or the developer>` for each
  check not run or only partly run: an 11.1.0 compile skipped under the caller's rule or a POM literal, a partial
  11.1.0 compile with what was not compiled, and, in every run, the
  install on Confluence 10.2.15 and 11.1.0 test instances, left to the developer. These items stay open for the
  developer; they are not blockers of this skill.
- `blockers`: only what stopped this run's work or a check it needs: each stop rule that made the status `BLOCKED`
  (an implemented, extended or wrapped manager, an internal manager class, a failed 10.2.15 baseline build, an
  11.1.0 compile that ran but could not compile or stopped in an upstream module, naming each such module; never a
  compile skipped under the caller's rule), and a required
  check of the final code that still fails (the 10.2.15 build with tests, or an 11.1.0 compile error at a line this
  run changed). Never a line that only says that uses remain unmigrated, and never an 11.1.0 compile error at a
  line listed in `skipped_candidates` or outside this skill.
