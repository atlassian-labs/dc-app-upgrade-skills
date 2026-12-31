# Report template

`plan` writes a draft `report.md` with these headings, in this order. On a run past the stop rule of
[SKILL.md](../SKILL.md#stop-or-continue), complete it after `verify` has run. At a stop-rule status nothing is edited
and `verify` is not run: the draft is the report, and its "Bridge verification of the built jar" row says that
`verify` was not run and why. Keep every heading, even when its section is empty ("None."). Put types and lengths in
the report, never stored values.

```markdown
# Bandana migration report: <module>

Paths that start with `references/` are relative to the directory of the confluence-bandana-migrate skill.

Target: Confluence 11 (the conversion runs on Confluence 10.2). Mode: <bridge | split | open | not set> because <of
the answer's source, and the compile dependency and Java release read from the POM>. Assessment: <status>. Plan
revision: <revision>.

## What the app stores in Bandana

| # | Where (file:line) | Scope | Key | Value type | What happens |
|---|---|---|---|---|---|
| 1 | src/main/java/com/example/teamboard/BoardSettings.java:42 | global | com.example.teamboard.title | java.lang.String | needs your decision |

## Decisions for you

Each item is something the code cannot decide. Nothing in this list was changed.

### D1 `key-prefix@global:_GLOBAL/com.example.teamboard.title`: Keep the Bandana key unchanged in plugin settings?
- Why the code cannot decide: ...
- Options: `keep`, `prefix` (see `references/decisions.md#key-prefix`)
- Default if you agree: none.
- While unanswered: <one of the sentences under "While unanswered sentences">
- How to answer: reply "D1: <option>" for this report revision, or record the answer under the ID above.

## Applied by documented default (review)

## Changed

## Kept on purpose

## Still refers to Bandana

| Class | Why it still refers to Bandana | Decisions that keep it | On Confluence 11 |
|---|---|---|---|

## Not changed (report only)

## Release instructions to publish for your customers

## Verification

| Check | Result | Ran? |
|---|---|---|
| Build against Confluence 10.2 | | no |
| Bridge verification of the built jar | | no |
| 10.2 test instance with pre-migration data: outcome line | | not run by the skill |
| Control: same release straight on 11 | | not run by the skill |
| 11 test instance: app enabled, no Bandana class errors, values read | | not run by the skill |
```

What each section holds:

- **Run first** (a line after the first paragraph, only when `plan.json` lists `dependencies`): "Run first:
  `<dependency>`. The plugin needs that conversion before this migration, and this run edits nothing."
- **Mode** (in the first paragraph): for a recorded answer, its `source`: "your answer" (`user`), "the caller's
  instructions" (`caller`, also the plan's own `split` of `plan --later-11-only`) or "the documented default"
  (`default`). `open` while the `release-mode` decision is not answered or the release is blocked. `not set` when the
  plan raises no `release-mode` decision because it has no data site other than report-only items. The report then
  lists no `release-mode` decision and offers no number to answer it with.
- **What the app stores in Bandana**: one row per site. "What happens" is `changed` (the skill changed the code in
  this run), `needs your decision` (an open decision and nothing held, or a site the task would copy while the release
  mode is open; never at a stop-rule status), or `not changed (report only)` (everything else, and every site at a
  stop-rule status, where the run edits nothing whatever is answered).
- **Decisions for you**: every open or held decision, with its display number, its stable ID and its question. The
  display number is valid only for this plan revision; the ID is stable.
- **Applied by documented default (review)**: each decision answered by a documented default, with its ID, the
  default and its effect: `applied`, `recorded, not applied yet` (the decision is held) or `recorded; no code change
  in this version`.
- **Changed**: every edit, and every answered decision whose answer changed code. After the task line: "The task
  copies a value only if it can store it: it skips, for example, a value whose stored form is over 90,000 characters,
  and names it in its outcome line. A skipped value stays only in Bandana; see
  `references/bridge-release.md#values-the-conversion-did-not-copy`." Answers that change no code (other
  than `report-only` answers and answers to held decisions) are listed below the line "Recorded answers (no code
  change in this version):".
- **Kept on purpose**: printed only when the run generates the conversion task: an `applicable` plan whose release
  mode is set and whose task copies at least one site.
- **Still refers to Bandana**: every class that keeps a Bandana reference, why, the decisions that
  keep it: open decisions, and held decisions with a recorded answer, which are not open and are marked "(recorded
  answer, not applied yet)"; and the sentence that says what happens on Confluence 11.
- **Not changed (report only)**: report-only sites with their reason, answers of `report-only` ("answered as
  report only in `<decision ID>`", naming the decision that was answered), the sentence "The
  conversion task cannot be generated for this module (`<code>`): <detail>. No site is copied by a task in this
  plan; see `references/decisions.md#helper-refusals`." when the module already holds the conversion package that
  `generate` wrote (`existing-conversion`), when the module's plugin-settings factory beans keep the
  Spring Scanner task from being generated, or once for each site whose copy the task could not compile (a codec or
  value type it cannot call or name, an app context it cannot create; the same sentences are in `plan.md` under
  "Status"), and every exclusion as
  `Excluded by <source>: <pattern>`, with the number of source files a default exclusion kept from the scan. An
  exclusion that hid Bandana reads or writes also lists their counts by finding code and the sentence "This excluded
  code reads or writes Bandana data; that data must still be converted on Confluence 10.2 before the upgrade." Last,
  whenever the release-order paragraph is printed, the not-copied sentence below.
- **Release instructions to publish for your customers**: the release-order paragraph whenever the app's stored data
  needs the 10.2-line release: a data site exists, a report-only item has the reason `context-unresolved`,
  `internal-api`, `sql`, `internal-write-path` or `unsupported-shape` (its class reads or writes Bandana in a way the
  skill does not convert, or the scanner could not follow), or an exclusion hid a Bandana read or write.
- **Verification**: "Ran?" is `no` at plan time and is filled in from `verify.json`. At a stop-rule status the result of
  the "Bridge verification of the built jar" row is "not run: the skill stops at status `<status>` (<reasons>) and
  edits nothing". The last three rows always say `not run by the skill`.

## While unanswered sentences

Each open decision's "While unanswered" line is one of these sentences, chosen by the class that serves the site:

- A mandatory Bandana import is still in the manifest: "The app does not enable on Confluence 11 at all." Not when the
  run generates the conversion task: its `fix-imports` makes both Bandana imports optional, so the sentences below
  describe the jar that run builds.
- A Spring-managed class (a bean, component, injected, REST or descriptor class), a class that a start-loaded class names in a field or a signature, or a class that a start-loaded class creates in its constructor or static initializer: "This class still refers to Bandana. On Confluence 11 the whole app can be disabled at start."
- Any other class: "The features that use this class fail on Confluence 11 with `NoClassDefFoundError`; in tests, a class that calls Bandana failed from the first call into it, also through methods that do not call Bandana themselves. In tests where nothing loaded a Bandana class while the app started, the rest of the app kept working; this has not been checked for your app."
- Such a class that also has migrated methods: the sentence above, followed by "Its migrated methods may fail on Confluence 11 as well: in tests, methods of a class that calls Bandana failed even when they did not call Bandana themselves. Move migrated code to a class that does not refer to Bandana."

Held site kinds and options are explained with these sentences:

- "The skill does not yet convert space-scoped values automatically; it lists them as a decision."
- "The skill does not yet convert values stored under a named or app-defined context automatically; it lists them as a decision."
- For a decision whose documented default is held, while it is open: "This decision has no documented default yet; answer it to continue."
  Once that decision is answered, and still listed under "Decisions for you" because it or its site is held, its
  "Default if you agree" line reads "none yet. Recorded answer, not applied yet: <answer>."

The release-order paragraph, printed whenever the app's stored data needs the 10.2-line release (see "Release
instructions" above):

> Install the release that converts the app's data on Confluence 10.2 before you upgrade Confluence to 11. Atlassian's documentation says that data must be migrated before the upgrade, and that upgrades to 11.0 are supported from Confluence 10.2.13 or later. On Confluence 11 there is no Bandana API, and Atlassian's documentation says direct access to the Bandana database table is no longer possible.

The not-copied sentence, printed under "Not changed (report only)" whenever the release-order paragraph is printed:

> Every stored value that no conversion task of this run copies stays only in Bandana until a 10.2-line release converts it, and once the site is on Confluence 11 the app cannot read data that existed only in Bandana. See `references/bridge-release.md#values-the-conversion-did-not-copy`.

Printed under "Kept on purpose" only when the run generates the conversion task:

- "Bridge package `<package>`: the task and the only code that reads Bandana; the reading code runs only on Confluence 10.2. Delete the package, the two optional imports and the `<xstream-security>` module in the first release that drops 10.2, and only after the 10.2-line release has been published." For a module with no `<xstream-security>` module: "Bridge package `<package>`: the task and the only code that reads Bandana; the reading code runs only on Confluence 10.2. Delete the package and the two optional imports in the first release that drops 10.2, and only after the 10.2-line release has been published."
- "`Import-Package`: both Bandana packages are optional. An import audit on Confluence 11 may list them as optional imports with no exporter. That is expected: no class outside the bridge package refers to Bandana, except the classes listed under "Still refers to Bandana"."

## Rules

1. Every decision keeps its stable ID next to its display number. A reply of the form `D<n>: <option>` is valid only
   for the plan revision of the report it answers; otherwise ask again.
2. Every decision states its documented default if one is active, and whether it applies unanswered.
3. Map the report to the caller's arrays as [migration.md](migration.md#report) describes. Every unchanged or
   report-only site, every open or held decision, every class that still refers to Bandana with its sentence from
   above, and excluded code that reads or writes Bandana data is a skipped candidate with its reason, not a blocker.
   The migration is not complete while any of them remains.
4. The release-order paragraph and the not-copied sentence appear whenever the app's stored data needs the 10.2-line
   release (see "Release instructions" above).
5. Never write that the app works on Confluence 11. Say what passed, what is deferred and who owns it.
