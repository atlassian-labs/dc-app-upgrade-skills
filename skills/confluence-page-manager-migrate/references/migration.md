# Migrate and verify

Load this after [SKILL.md](../SKILL.md) step 7. You have the list of hits, each with its row in
[mappings.md](mappings.md), and the 10.2.15 baseline test count. Run Maven as SKILL.md says (reactor root, `-pl`).

## Edit

1. For each mechanical or guided hit in Java source, and in main-source Kotlin where SKILL.md step 5 says so
   ([mappings.md](mappings.md#kotlin-main-source)), apply its row's template from [mappings.md](mappings.md).
   Keep the app's names, signatures, return types, REST and serialized shapes. Change nothing else in the method,
   except what [mappings.md](mappings.md#version-shims) changes for a version shim (a missing-member handler or a
   version check around the call).
2. Add the imports the template needs (`PageStatisticsDTO`, `BlogPostStatisticsDTO`, `ContentPermission`,
   `ConfluenceUser`, `ArrayList`, `LinkedHashMap`, `Map`, and for a reflective dispatch `Function`, `Objects`,
   `InvocationTargetException`) and remove imports left unused.
3. Leave unchanged: report-only rows, non-Java and bundled hits (test stubs and checks excepted, see Tests; the
   main-source Kotlin uses of SKILL.md step 5 and a reflective dispatch that meets the conditions of
   [mappings.md](mappings.md#reflective-dispatch-over-a-closed-set-of-names) are migrated), protected paths, the POM's Confluence version, and every line that is not a hit. Do not add
   dependencies, version checks or reflection (a migrated reflective dispatch keeps its old lookup as the default case, except where
   [mappings.md](mappings.md) removes it).
4. For each guided row, record the decision ID and `recommended option taken`, or `caller asked: <option>`
   when the caller asked for another option ([mappings.md](mappings.md#decisions)).
5. If a template does not fit the code (the result would change the app's public signature, or the call is in a
   generated source), leave that call unchanged and report it with the reason.
6. Move the tests (below) and fix `Import-Package` (below).

## Tests

A unit test that stubs or verifies a removed method stops compiling against 11.1.0; one that names it only as a
string (a `Proxy` handler or mock `Answer` keyed on the method name) still compiles. Once the code calls the
replacement, a key on the old name (or, for rows 1 and 8, which keep the name, on three arguments) no longer
matches; for rows 1 and 8, a key on the name alone still matches but gets the new arguments. Move the stub or check
to the replacement, and give it data that makes the migrated code produce the test's existing expected value.
Never change an expected value, delete a test or mark it skipped (decision D6). If that is not possible, leave the
test unchanged and report it.

| Before | After |
|---|---|
| `when(pageManager.countCurrentPages()).thenReturn(5)` | `when(pageManager.getPageStatistics()).thenReturn(Optional.of(new PageStatisticsDTO(0, 5, 0, 0, 0)))` |
| `when(pageManager.countDraftBlogs()).thenReturn(2)` | `when(pageManager.getBlogStatistics()).thenReturn(Optional.of(new BlogPostStatisticsDTO(0, 0, 2, 0, 0)))` |
| `when(pageManager.getBlogPostCount(key, day, period)).thenReturn(3L)` | `when(pageManager.getBlogPostDates(key, day, period)).thenReturn(Collections.nCopies(3, new Date()))` |
| `when(pageManager.spaceHasBlogPosts(key)).thenReturn(true)` | `when(pageManager.getNewestBlogPost(key)).thenReturn(new BlogPost())` (`null` for `false`) |
| `verify(pageManager).countCurrentPages()` | `verify(pageManager, atLeastOnce()).getPageStatistics()` |
| `verify(pageManager).refreshPage(page)` | `verify(pageManager).refreshContentEntity(page)`; the page needs body content |

- The DTO constructors take, in this order: all, current, draft, with unpublished changes, deleted. When a test
  stubs several page counts (or several blog counts), build one DTO that holds all of them.
- Keep a `verify` mode (`never()`, `times(n)`) where the row maps one call to one call. The six statistics counts
  share two calls, so map their `verify` and `times(n)` to `atLeastOnce()`; a `never()` or an exact count on them
  cannot be kept: leave that test unchanged and report it.
- Stubs for rows 1, 7 and 8 move to `getPageComments(long, Date)`, `getPagesWithPermissions` and
  `getRecentlyAddedBlogPosts(int, String)`. The data must pass the new filter: comments need a last modifier other than the
  ignored user (stub `getKey()` on mocked users: `when(user.getKey()).thenReturn(new UserKey("u1"))`), pages need
  distinct ids (`page.setId(n)`: row 7 keeps one page per id) and a permission set
  (`page.addPermission(ContentPermission.createGroupPermission(ContentPermission.VIEW_PERMISSION, "g"))`), posts
  need a creation date after `since`.

## Import-Package

If the bundle's `Import-Package` instruction is a hand-written list without `*` (in the POM's AMPS or bnd
configuration, or in a hand-written manifest), add what the guided rows applied now use, if it is not there yet,
without a version range (decision D7):

| Row applied | Package to import |
|---|---|
| 1 | `com.atlassian.sal.api.user` (`ConfluenceUser#getKey()` returns `UserKey`) |
| 7 | `com.atlassian.confluence.security` (`getContentPermissionSet` returns `ContentPermissionSet`) |

The other rows add no package. Without the import the bundle does not get the package: in a test run on 11.0.0, a
migrated row 1 without `com.atlassian.sal.api.user` failed with `NoClassDefFoundError` when it ran, while the app
stayed enabled. A generated list (`*`) picks the packages up by itself; leave it alone.

## Verify

Run the checks in this order, so that the jar left in `target/` is the 10.2.15 build of the final code. If a check
fails, fix it (at most two attempts per call site), or restore the call site and its test, report it and make the
status `REPORT_ONLY`; then run the checks again from 1.

1. **Compile against 11.1.0** on a JDK 25, as in [SKILL.md](../SKILL.md) step 1:
   `mvn -B clean test-compile -D<property>=11.1.0 -l <evidence>/compile-11.1.0-after.log`. When step 1 was skipped
   (the caller's rules forbid the override, or the version is a literal in the POM), skip this check for the same
   reason and report it as `not run: <reason>`; the checks below still run.
   Correct for `MIGRATED` and `MIGRATED_NEEDS_REVIEW`: no compiler error names a removed member of this skill;
   `BUILD SUCCESS` unless errors outside this skill remain, and those are listed in the report. Correct for
   `REPORT_ONLY`: the only such errors are at the unchanged lines the report lists. A correct result is a passed
   check even though the compile does not succeed: errors at the unchanged lines and errors outside this skill go
   to `skipped_candidates`, never to `blockers` (see
   [report-template.md](report-template.md#callers-arrays)). While main sources (or a Kotlin
   or Groovy step) still fail, test sources and later steps are not compiled, and past 100 errors changed lines
   may be hidden: record the check as partial and name what was not compiled.
2. **Build against 10.2.15 with tests**, on the app's usual JDK, as in SKILL.md step 2:
   `mvn -B clean package -D<property>=10.2.15 -l <evidence>/build-10.2.15-after.log`.
   Correct: `BUILD SUCCESS`, and at least the baseline's number of tests ran and passed. This jar is the release.
3. **Search and scan again** with the commands of SKILL.md step 3, run as written there (the `--exclude-dir` flags
   inline in each command, not in a shell variable), unpacking into `<evidence>/jar-after` and dropping search
   hits under the evidence directory as its Inputs say. Correct: only reported lines, the app's own methods of the
   same name, lookups by name that were not hits in step 3, and the name strings and default-case
   lookup of a migrated reflective dispatch remain (in its class file the names are string constants, not method
   references).
4. **Manifest of the 10.2.15 jar**, when row 1 or 7 was applied:

   ```bash
   unzip -p <module>/target/<artifact>.jar META-INF/MANIFEST.MF | tr -d '\r' | sed -e ':a' -e '$!N;s/\n //;ta' -e 'P;D' \
     | grep '^Import-Package' | tr ',' '\n' | grep -E 'com\.atlassian\.(sal\.api\.user|confluence\.security)'
   ```

   Correct: the package of each applied row is listed.
5. **Diff:** only hit lines, their imports, the moved tests and `Import-Package` changed (and, for a replaced
   version shim, its lookup, holder, check and fallback removed). No POM version change,
   no new dependency, no `dmz`, DAO, `ContentService`, CQL or `SearchManager` call, no new reflection.

Not evidence: a 10.2.15 build alone (the old code builds there too), or a clean 11.1.0 compile alone (it shows the
calls are gone, not that they give the same answers). Installing the jar on Confluence 10.2.15 and 11.1.0 test
instances and checking that the migrated features give the same results is the developer's step: list it as `not
run by the skill`.

Then write the report from [report-template.md](report-template.md) and reply as its
[Reply](report-template.md#reply) section says, also when another skill invoked this one or you write its reply.
