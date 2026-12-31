# Migrate an app off the hidden atlassian-user packages

Load this file after [SKILL.md](../SKILL.md) has classified the hits and no stop rule applies. Follow the steps in
order. Keep the evidence files named below in the evidence directory.

The commands are for Maven. For another build tool, run its equivalent and record the command in the report. When
other modules are given with the plugin module, run the searches, step 3 and step 7 in every given module, every
build from the reactor root with `-pl <plugin module> -am`, and step 6 on the plugin module's jar; write one report,
named for the plugin module.

## 1. Build the module unchanged against Confluence 10.2.x

[SKILL.md](../SKILL.md#detect) runs this step before the searches; it is here for the commands. Use the module's own
build command and profiles. When the POM takes the Confluence version from a property, pass 10.2.15 for it on the
command line (unless the caller's rules forbid overriding it; then build with the version the POM declares), for
example:

```bash
mvn -B clean package -Dconfluence.version=10.2.15
```

Otherwise build with the 10.2.x version the POM declares and record it. Never edit the POM for the version: if it
cannot build against 10.2.x without an edit, or the build fails, edit nothing; the status is `BUILD_FAILED` with the
reason `baseline`. Save the output of the step 6 command for this jar as `manifest-before.txt`.

## 2. Record the hits

Before you edit anything, write the Hits table of [outcome-template.md](outcome-template.md) to `hits.md` in the
evidence directory, with "What happened" left empty: the report copies the table and fills that column after the
edits.

## 3. Edit

1. Add the helper classes that the rewritten sites need, from [helpers.md](helpers.md).
2. Apply every `mechanical` row of [mappings.md](mappings.md#mechanical).
3. Apply the recommended option of every `guided` row of [mappings.md](mappings.md#guided-apply-the-recommended-option-and-list-it-for-review),
   unless the caller or the user gave another answer before the run. Record the option taken and its source.
4. Edit the build files and descriptors as [mappings.md](mappings.md#build-files-and-descriptors) says.
5. Change test sources only as [mappings.md](mappings.md#classify-a-hit) says.
6. Remove imports that no longer resolve to a used class. Touch nothing else: no reformatting, no unrelated fixes.

Leave every `unchanged`, `propertyset` and `not a use` hit exactly as it was.

## 4. Compile against the target Confluence 11 version where the caller and the build allow

Skip this step when the caller's rules forbid overriding the Confluence version for build validation (for example
"do not override `confluence.version` with the target version"); report it as `not run: <the caller's rule>`. The
compile is not a required step. Otherwise run it on JDK 25: the Confluence 11 classes are Java 25 class files. Keep
the module's Java release setting. Pass the target version that the caller gives (for example 11.1.0) on the command
line, with the module's own profile for Confluence 11 if it has one; never edit the build for it:

```bash
mvn -B clean compile -Dconfluence.version=<target version>
```

Read the result with the first row that matches:

| Result | Meaning | Report as |
|---|---|---|
| `bad class file` or `class file has wrong version 69.0` | The JDK is older than 25. It says nothing about the rewrite. | `not possible: JDK <n>` |
| `BUILD SUCCESS` | The rewrites use APIs present in the target. It shows nothing about the removed packages: classes of them are still on the Confluence 11 compile classpath ([SKILL.md](../SKILL.md#scope)). | `passed` |
| Errors only in PropertySet code left unchanged | That code needs the separate PropertySet migration. | `fails only at PropertySet code` |
| An error at a line this run changed | The rewrite is wrong. | status `BUILD_FAILED`; stop |
| Any other error, or the version cannot be set without editing the build | Outside this migration (another removed API, a site this run left as it was, the JDK, a build plugin). Do not fix it. | `not possible: <first error or reason>` |

## 5. Build against Confluence 10.2.x after the edits

Run the build of step 1 again, with the module's tests. This build comes last, so the jar left in `target/` is the
10.2.x jar. If it fails, stop: the status is `BUILD_FAILED`; report the first error and the edit it points to. When
only tests fail, the reason is `tests`; list them. Leave the edits in the working tree
for review.

## 6. Check the built manifest

```bash
unzip -p target/<artifact>.jar META-INF/MANIFEST.MF \
  | tr -d '\r' | sed -e ':a' -e '$!N;s/\n //;ta' -e 'P;D' \
  | grep -E '^(Import-Package|DynamicImport-Package):' \
  | grep -oE 'com\.atlassian\.user\.(properties|util|configuration|cache|security\.authentication)([.][A-Za-z0-9_.]*)?|com\.atlassian\.user\.?\*|com\.opensymphony\.module\.propertyset[A-Za-z0-9_.]*|com\.atlassian\.core\.propertyset[A-Za-z0-9_.]*'
```

Save the output as `manifest-after.txt`; the correct result is no output, or only packages that a reported
`unchanged` or `propertyset` item explains. A `DynamicImport-Package` wildcard is explained by its own row. For each
package, find the class that refers to it:

```bash
D="${TMPDIR:-/tmp}/jar-classes"; rm -rf "$D" && mkdir -p "$D" && unzip -oq target/<artifact>.jar -d "$D"
find "$D" -name '*.jar' -exec unzip -oq {} -d {}.d \;   # embedded jars
grep -rla 'com/atlassian/user/util' "$D"   # use the package found, with slashes
```

A class with an `unchanged` or `propertyset` row in that package explains it; with no such class, so does a literal
entry kept for such a row. An `Import-Package` wildcard never does. Any other class compiled from a given module's
sources is a missed hit: classify it, go back to step 3 once, and repeat steps 4 to 6. A class of an embedded library,
of a module that was not given, or from generated sources is an `unchanged` item ("upgrade or replace the library",
"migrate it in that module", "fix the generator"). A package still unexplained makes the status `BUILD_FAILED`.

## 7. Search again

Run the searches and the name trace of [SKILL.md](../SKILL.md#detect), with the `--exclude-dir` flags written inline
as there (not in an unquoted shell variable, which zsh does not split). Every hit left in main code, descriptors,
resource files or build files must be an `unchanged`, `propertyset` or `not a use` row of the hit table. A hit
that is not, or a search that could not run, is a blocker (step 8); do not edit further.
Also `git diff | grep -E '^\+.*ContainerManager\.getComponent'` prints nothing, and
`git diff | grep -E '^-.*com\.atlassian\.user\.[a-z.]+;resolution:=optional'` prints nothing while an
`unchanged` or `propertyset` hit in that package is left. Otherwise undo that edit (Stop rules) before reporting.

## Done when

None of steps 4 to 7 runs the app on a Confluence site. Name that check as deferred, with its owner (the caller or
the developer): install the jar on Confluence 10.2.15 and on the target version, check that the app is enabled,
and exercise each changed feature. For `NEEDS_PROPERTYSET_MIGRATION` only, add that the check on the target waits for
the separate PropertySet migration.

## 8. Report

Write `report.md` in the evidence directory from [outcome-template.md](outcome-template.md), with the status from
[SKILL.md](../SKILL.md#statuses). For a caller that collects the six string arrays, fill these four:

- `changed_files`: every file this run edited, added or deleted.
- `migrated_apis`: one line per changed site, `confluence-atlassian-user-migrate: <old API> -> <new API>: <file:line>`,
  with `(recommended option)` after each guided change (`(agent option)` for an option you chose yourself).
- `skipped_candidates`: every item this run left as it was, one line each,
  `confluence-atlassian-user-migrate: <file:line>: <reason>` (for a check: `confluence-atlassian-user-migrate:
  <check>: <reason>`, with `, owner <owner>` for a deferred one), with the reason from its report row. An item in two
  tables gets one line; `not a use` hits stay in the Hits table only:
  - each row under "Not changed": an `unchanged` hit with its note (a row under "Unchanged" in mappings.md with no
    supported replacement, a unit that a condition stops, with that condition, a hit that another rule holds
    `unchanged`, a protected path, a Kotlin, Groovy or Velocity source, a hit made only by a string, a class of an
    embedded library, of a module that was not given or from generated sources, a hit that matches no row), a
    main-code site left because the caller did not allow test changes, and a test hit not changed;
  - each row under "For the separate PropertySet migration", ending with "needs the separate PropertySet migration";
  - each `unchanged` or `propertyset` row under "Build files and descriptors", a kept literal `Import-Package` entry
    included (a `propertyset` one ends with "needs the separate PropertySet migration");
  - each site where the name trace stopped: "names read at run time from <source> were not checked";
  - for `REPORT_ONLY` and `NEEDS_PROPERTYSET_MIGRATION`, one line `confluence-atlassian-user-migrate:
    manifest-after.txt: <STATUS>: the built jar still imports <the packages in manifest-after.txt | no removed
    package>; the sites left are open for the developer`;
  - the deferred runtime check with its owner (for `NEEDS_PROPERTYSET_MIGRATION`, that the check on the target waits
    for the separate PropertySet migration), and a target compile that was not possible, was not run or failed only
    at PropertySet code, with its reason;
  - an evidence file that could not be written, `report.md` included, with its reason. It is not a blocker: the
    arrays and the reply carry the result. A required step that could not run is one (below); the target compile is
    not a required step.
- `blockers`: only what stopped this run or a check it requires, each with its reason:
  - the cause of `BUILD_FAILED`: the failed build against 10.2.x (`baseline`, or after the edits, with the failed
    tests for `tests`), the target compile error at a line this run changed, or a removed package in the built
    manifest that no reported item explains, with the class that refers to it;
  - with any status, a required step that could not run or whose check failed: a search of
    [SKILL.md](../SKILL.md#detect) Detect step 2 or of step 7 that could not run, a built manifest that Detect step 3
    or step 6 could not read, or a hit that step 7 finds that the Hits table does not hold as `unchanged`,
    `propertyset` or `not a use`.

  Otherwise `blockers` is empty. An item left as it was, and a removed package that a reported item explains, go in
  `skipped_candidates` only, never in `blockers` too. An empty `blockers` does not make the migration complete: the
  status and the outcome sentence still say what is left, and no reply reports a `REPORT_ONLY` or
  `NEEDS_PROPERTYSET_MIGRATION` run as fully migrated.

Then reply as [outcome-template.md](outcome-template.md#reply) says: the outcome sentence first, then that section's
sentence shapes, one report row per line, then the summary line. Never call the result ready, and write no sentence
about what any jar does or would do on a Confluence version that nobody ran it on.
