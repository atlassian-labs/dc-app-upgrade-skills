# Outcome template

Write `report.md` in the evidence directory with these headings, in this order, also when the run stops early. Keep
every heading; write "None." under an empty one. Never put passwords or other credentials in it.

The first line after the title is the summary line, and the next is the `Outcome:` line, which holds the outcome
sentence. Every reply that reports this result starts with that sentence ([Reply](#reply) below). Copy it word for word
and fill only the angle brackets; `<outcome>` is, by status:

- `MIGRATED`, `MIGRATED_WITH_REVIEW`: `Migrated <changed> sites (<review> for review)`;
- `REPORT_ONLY`, `NEEDS_PROPERTYSET_MIGRATION`: `Migrated <changed> sites and left <unchanged + propertyset> sites as
  they were, so the built jar still imports <the packages in manifest-after.txt, or "no removed package">`;
- `NOTHING_TO_MIGRATE`: `Nothing to migrate`;
- `BUILD_FAILED`: `Stopped: <the failed build or the unexplained import>`.

The build slot gives the last build against 10.2.x that ran: the one after the edits; `not run after the edits` when
the run stopped before it (at a failed target compile); the build before the edits at the `baseline` and
`NOTHING_TO_MIGRATE` stops. The compile slot is `failed at <file:line>` when it failed at a line this run changed.

The report follows the same rule as the reply ([Reply](#reply)): it states what was built, compiled, tested and
scanned, and nothing about what a jar does on a Confluence version. A review note of `mappings.md` that says what the
skill's own tests ran is about those tests, not this jar; copy it as it is.

```markdown
# atlassian-user migration report: <artifactId>

confluence-atlassian-user-migrate: status=<STATUS> changed=<n> review=<n> unchanged=<n> propertyset=<n>
Outcome: <outcome>; build against <10.2.x version> <passed | failed | not run after the edits>; compile against <target version> <passed | failed at <file:line> | not possible: <reason> | fails only at PropertySet code | not run: <reason>>; not run on a Confluence site.

Target: one jar for Confluence 10.2.15 and <target version>. Built against: <Confluence version and build command>.
Test changes: <allowed (default) | not allowed (caller) | <the caller's own limit> (caller)>.
Status: <STATUS>, because <one sentence>.

## Hits

| # | File:line | Removed API | Kind | What happened |
|---|---|---|---|---|
| 1 | src/main/java/com/example/files/Exporter.java:12 | `com.atlassian.user.util.FileUtils.copyFile` | mechanical | changed |

## Changed

| # | File:line | Before | After | Note |
|---|---|---|---|---|

Helpers added: <file, package.class; for the `isRejectedPassword` method, file, package.class.method> or none.

## Applied with the recommended option (review)

| # | File:line | Decision | Option taken | Source | Review note |
|---|---|---|---|---|---|

## Not changed

| # | File:line | Removed API | Why | What to do |
|---|---|---|---|---|

## For the separate PropertySet migration

| # | File:line | Use |
|---|---|---|

## Build files and descriptors

| File | Entry | What happened |
|---|---|---|

## Verification

| Check | Result | Ran? |
|---|---|---|
| Build against 10.2.x before the edits | | |
| Compile against <target version> | | |
| Build against 10.2.x after the edits, with tests | | |
| Built manifest: removed packages still imported | | |
| Search again | | |
| App enabled and working on Confluence 10.2.15 and <target version> | deferred to <owner> | not run by the skill |
```

What each part holds:

- **Summary line**: `changed` counts rows under "Changed" and "Applied with the recommended option (review)";
  `review` counts the second table alone; `unchanged` counts rows under "Not changed" in main code, descriptors and
  build files, and the `unchanged` rows of "Build files and descriptors"; `propertyset` counts the PropertySet table. A line that search D found outside a descriptor or Spring XML is a Hits
  row only: it takes the kind of the site that reads it (or `not a use`) and is no row of its own in the other tables or
  in these counts; the row of that site names it. The same holds for a name constant, field or returned value that
  step 1 of the `RepositoryAccessor` unit in `mappings.md` makes part of a site, and for the map, `put` calls,
  constants and catch clauses that the `DefaultEntityQueryParser.init` row there makes part of its site.
- **Hits**: every use found by the searches and the name trace (one row per use, as SKILL.md "Detect" step 2 says,
  so Hits rows need not match review rows), every call
  that step 8 of the `InvalidPasswordException` unit in `mappings.md` wraps, and every removed package in the built
  manifest, `not a use` included. "Removed API" names the API, with `(value at <file:line>)` for a hit that the name
  trace resolved. "What happened" is `changed`, `changed (recommended option)`, `not changed` or `not a use: <reason>`
  (the reason from rule 1 of "Classify a hit" in `mappings.md`), followed by `; names read at run time from <source>
  were not checked` where the name trace stopped at that site. A hit in test sources is of the type `test` in "Kind". A built-manifest
  package is a row of the type `manifest` (in "Kind") with `gone after rebuild` or `still imported (item #n)`, where
  #n is the row that explains it. Hits rows give line numbers from before the edits; "Changed", review and "Not
  changed" rows give them after the edits, with `(was <n>)` where they moved, and a deleted line or file by its number
  before the edits with `(deleted)`.
- **Changed**: each mechanical edit with the note from its row in `mappings.md`, and each changed test site.
- **Applied with the recommended option (review)**: each guided edit, one row per site, except in the `Authenticator`
  and `RepositoryAccessor` units: there, one row per class for its injection (fields, constructor parameters and
  assignments, a descriptor element, and the deleted lookup with a reflective chain, its name constants and the
  resource keys it read), and one per rewritten call outside such a chain, with the catch clauses of the `try` around it (with several such
  calls in one `try`, the first takes them); in the `GenericCacheWrapper` and `CacheFactoryAware` units and the app
  `Authenticator` unit, one row per file of the unit; in an app-built `DefaultRepositoryAccessor` unit, one row per
  receiver and one for the deleted code. "Source" is `recommended`, `caller`, `user` or `agent` (an option you
  chose yourself; give the reason in "Review note"). For a deleted or moved catch clause, quote the old lines in
  "Review note".
- **Not changed**: each `unchanged` hit, and each test hit that was not changed, with the note from `mappings.md`
  under "What to do" (for a hit that matches no row, the note in rule 3 of "Classify a hit").
- **Build files and descriptors**: each entry that a rule under "Build files and descriptors" in `mappings.md` covers;
  its Hits row takes that rule's kind. It is not repeated under "Changed" or "Not changed" and is not counted in
  `changed`; an `unchanged` entry is counted in `unchanged`, so a `REPORT_ONLY` that only such an entry causes has
  `unchanged` of at least 1.
- **For the separate PropertySet migration**: each `propertyset` hit. Add the sentence: "This code was not changed.
  It needs the separate PropertySet migration."
- **Verification**: results as defined in `migration.md` steps 1 and 4 to 7; for a target compile that was not
  possible, the first error, and for one not run, the reason. At a stop, write `not run` and the reason in each row that did not run. At the
  `NOTHING_TO_MIGRATE` stop: the build before the edits, its result; built manifest, `none` (read at Detect step 3);
  the target compile, the build after the edits and search again, `not run: nothing to migrate`.
- For an app whose plugin key starts with `com.atlassian` or `com.riadalabs`, or is a bundled plugin key, add under
  "Verification" the plugin-key sentence: "The plugin key <starts with `com.atlassian` | starts with `com.riadalabs` |
  is a bundled plugin key>; the Confluence 11.0.0 and 11.1.0 plugin-system code treats such an app as internal and does not
  refuse it the hidden packages (read from the code, not run)." It states what the code says, so the rule above
  allows it.

## Reply

Every reply that reports this run follows these rules. When a caller such as `migrate-dc-app` collects the result,
return these lines to it and let it format its own reply.

1. Its first line is the outcome sentence: the report's `Outcome:` line without `Outcome: `. With one plugin module
   nothing comes before it; with several, each module's line starts with `<artifactId>: `, one line per module in
   the order of the runs. The summary line is the reply's last line (one per module).
2. Between them, say what this run changed, built, compiled, tested, scanned and left, and what it lists for
   review, in sentences of these shapes:
   - `Changed <file:line>: <old API> -> <new API>.`, one for each row under "Changed", and `Left <file:line> as it
     was: <reason from the report>.`, one for each row under "Not changed" and "For the separate PropertySet
     migration".
   - `Not a use: <file:line>: <its reason in Hits>.` and `Kept <packages>: still exported by Confluence 11.0.0 and 11.1.0.`
   - `Changed files: <every file this run edited, added or deleted>.`
   - `The build against <10.2.x version> <passed | failed at <first error>>, with <n> tests.` or `The build against
     <10.2.x version> was not run after the edits: <reason>.`
   - `The compile against <target version> <passed | failed at <file:line> | failed only at PropertySet code | was not possible:
     <reason> | was not run: <reason>>.`
   - `The built jar imports <the packages in manifest-after.txt | no removed package>.`
   - `The public API scan rates <package> <its rating>.` (the rating only, not the scan's sentence about the bundle);
     this is that scan skill's result line, and one line may name every package with the same rating.
   - `<file:line> still names <package>; what is left: <the change the report names>.`
   - `Not run on a Confluence site: <the deferred check>, owner <the caller | the developer>.`
   - `Review <file:line>: <option taken> (source <source>); <the first sentence of its review note>.`, one line for
     each row under "Applied with the recommended option (review)", with the row's first file:line; for the source
     `agent`, the reason in place of the note. Copy the note's first sentence whole, up to its full stop.
   - `Report: <path to report.md>.`, and `<the caller's item>: <its value>.` for anything else the caller asks for.
   - Each `Changed <file:line>`, `Left` and `Review` line (not `Changed files:`) names one report row and one
     file:line (for `Review`, the row's first); never join two rows in one line (`Changed A.java:71: ...` and
     `Changed A.java:92: ...` are two lines, never `Changed A.java:71, 92: ...`). A request for a short reply
     does not change these shapes; shorten by pointing to the report, not by joining rows.
3. This skill runs no jar. Do not describe the result as ready or not ready, and do not say what any jar does or
   would do on a Confluence version: say what the code, the build and the manifest show, for example "the built jar
   still imports `<package>`" or "the public API scan rates `<package>` internal and mandatory".
