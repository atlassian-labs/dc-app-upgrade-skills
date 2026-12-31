---
name: confluence-page-manager-migrate
description: Move a Confluence Data Center app off the PageManager, CommentManager and ContentEntityManager members that Confluence 11 removes (countCurrentPages, countDraftPages, countCurrentBlogs, countDraftBlogs, countPagesWithUnpublishedChanges, countBlogsWithUnpublishedChanges, getBlogPostCount, getPermissionPages, getUndefinedLinks, refreshPage, spaceHasBlogPosts, getPreviousVersionsOfPageWithTaskId, the three-argument getRecentlyAddedBlogPosts and getPageComments, getRecentlyAddedEntities and the ITERATE_ALL constant). Select when app or test code uses one of them, or when a Confluence 11 compile error or NoSuchMethodError names one. Rewrites the calls that have a public replacement on both Confluence 10.2 and 11, so one jar built against 10.2 compiles against 11, marks the rewrites whose edge cases differ for review, and reports the calls that have no public replacement.
metadata:
  version: 0.1.0
---

# Confluence 11 PageManager and CommentManager removals

## Scope

- Confluence 11 (11.0.0 and 11.1.0) removes 16 members of `PageManager`, `CommentManager` and `ContentEntityManager`
  that Confluence 10.2.15 still has, none of them deprecated there. [mappings.md](references/mappings.md) lists them
  with their replacements. They are reads or a session refresh; no stored data changes format, so there is no data
  migration.
- The goal is one jar, built against Confluence **10.2.15**, that also compiles against **11.1.0**. Every
  replacement exists with the same signature in both versions. No version switches, no reflection added.
- In test runs on 11.0.0 and 11.1.0, unchanged apps installed, stayed enabled and failed only when a removed method
  was called (`NoSuchMethodError`, or, in runs on 11.0.0, `NoSuchMethodException` where the app looked the method up
  by name). In those runs a use of `ITERATE_ALL` alone still read its value (the compiler copies it into the app's
  class); only the next compile fails.
- Not in scope: Confluence 9.x, Cloud, and other Confluence 11 removals (report them, see
  [mappings.md](references/mappings.md#outside-this-skill)). PropertySet code belongs to the separate PropertySet
  migration, wiki markup conversion to the separate wiki conversion migration.
- Honour the caller's phase, module scope, Maven profiles and protected paths. Never commit or push.

## Running without a person

Every decision this skill can meet has a recommended option ([mappings.md](references/mappings.md#decisions)).
With nobody to ask, take it, record it as `recommended option taken` and go on; never wait for an answer. Never
change permission semantics (no move to `ContentService`, CQL or `SearchManager`) unless the caller asked for that
in so many words.

## Inputs

The module, the Maven profiles, protected paths, and the evidence directory (default
`.migration-state/evidence/confluence-page-manager/<module>/`). Build logs and `report.md` go there; a log of one
reactor build that serves several modules may sit once in the common parent of their evidence directories (by
default `.migration-state/evidence/confluence-page-manager/`), and each report names its full path. If the evidence
directory is inside `<module>` but not under `.migration-state`, drop every hit of the searches whose path is under
it, and keep the jar-scan hits (that scan reads only its own `<evidence>/jar-*` folder). Do not add its name to
`--exclude-dir`: that skips every directory with that name, `<module>` itself included. In a multi-module build, run
every Maven command from the reactor root with `-pl <module> -am`.

## Steps

Run steps 1-3 in this order: step 1's `clean` deletes the jar, and the jar scan reads the step-2 jar.

1. **Compile against 11.1.0.** Find the property that sets the version of `com.atlassian.confluence:confluence`
   (or of the Confluence BOM), often `confluence.version`. On a JDK 25 (11.1.0 classes are Java 25 class files; an
   older javac fails with `class file has wrong version 69.0`), run `mvn -B clean test-compile -D<property>=11.1.0
   -l <evidence>/compile-11.1.0-before.log`, with the app's Confluence 11 profile if it has one. If the version is
   a literal in the POM, do not edit it: record this compile as `not run: version is a literal in the POM`. Keep
   the app's `release` level. Skip this step when the caller's rules forbid overriding the Confluence version for
   build validation (for example "do not override `confluence.version` with the target version"), and record it as
   `not run: <the caller's rule>`. A skipped step 1 is not a stop: step 3 then finds the hits with the searches and
   the jar scan alone.
2. **Baseline build against 10.2.15**, on the app's usual JDK (21 or later; 10.2.15 classes are Java 21 class
   files): `mvn -B clean package -D<property>=10.2.15 -l <evidence>/build-10.2.15-before.log` with the app's own
   tests and profiles. Record the test count. This leaves the baseline jar in `target/`.
3. **Detect.** The compiler output (when step 1 ran), the searches and the jar scan together are the list of hits:
   `grep -E -A3 'ERROR.*\.(java|kt)' <evidence>/compile-11.1.0-before.log`. A removed member shows as
   `cannot find symbol` (`symbol: method countCurrentPages()`, `symbol: variable ITERATE_ALL`), a three-argument
   `getPageComments` or `getRecentlyAddedBlogPosts` as `cannot be applied to given types`; in Kotlin as
   `Unresolved reference '<name>'` or `Too many arguments for 'fun getPageComments(...)'`. The compiler list is not
   complete: test sources are not compiled while main sources fail, a build that compiles Java and Kotlin in
   separate steps stops at the first that fails (the other's errors are not shown), a call whose argument is itself
   an error (such as
   `getRecentlyAddedEntities(null, ContentEntityManager.ITERATE_ALL)`) is reported only at the argument, and only
   the first 100 errors are shown.
   So always run the searches (they also find templates, scripts, reflection and strings) and scan the class files
   of the jar from step 2 for bundled code (shaded classes, jars inside it):

   ```bash
   N='countCurrentPages|countDraftPages|countCurrentBlogs|countDraftBlogs|countPagesWithUnpublishedChanges|countBlogsWithUnpublishedChanges|getBlogPostCount|getPermissionPages|getUndefinedLinks|refreshPage|spaceHasBlogPosts|getPreviousVersionsOfPageWithTaskId|getRecentlyAddedEntities|ITERATE_ALL'
   grep -rnE --exclude-dir={target,.git,node_modules,.migration-state,.agents,.claude,.rovodev,.rovo} "\b($N)\b" <module>
   grep -rnE --exclude-dir={target,.git,node_modules,.migration-state,.agents,.claude,.rovodev,.rovo} \
     '\b(getPageComments|getRecentlyAddedBlogPosts)\s*\(' <module>
   grep -rnE --exclude-dir={target,.git,node_modules,.migration-state,.agents,.claude,.rovodev,.rovo} \
     '\b(getPageComments|getRecentlyAddedBlogPosts)\b' <module>/src/test
   grep -rnE --exclude-dir={target,.git,node_modules,.migration-state,.agents,.claude,.rovodev,.rovo} \
     '\b(getMethods?|getDeclaredMethods?|getFields?|getDeclaredFields?|findVirtual|findStatic|findGetter|findStaticGetter|unreflect\w*|bind|findMethod|invokeMethod)\s*\(' <module>
   J=<evidence>/jar-before; mkdir "$J" && unzip -q -o <module>/target/<artifact>.jar -d "$J" \
     && find "$J" -name '*.jar' -exec sh -c 'unzip -q -o "$1" -d "$1.x"' _ {} \; \
     && grep -rlaE --include='*.class' "$N|getPageComments|getRecentlyAddedBlogPosts" "$J"
   ```

   Run each line as written: the `--exclude-dir` flags inline in each command, never in an unquoted shell variable
   (zsh does not split it into words, so nothing is excluded), and the jar scan as one `&&` chain. Each scan
   unpacks into a new folder and deletes nothing: `jar-before` here, `jar-rerun` when stop rule 3 runs
   steps 1-3 again, `jar-after` in the verification; if `mkdir` says the folder exists, add `-2`, `-3`, and so on.
   A class file holds each called method's name and parameter types, but not `ITERATE_ALL` (its value is copied
   in). A jar hit in a class not under `<module>/target/classes` is bundled code. A hit in a class under it whose
   source the searches found is covered by them; confirm every other jar hit with `javap -c -p`. For the last two
   names only these descriptors are hits: `getPageComments:(JLjava/util/Date;Lcom/atlassian/confluence/user/ConfluenceUser;)`
   and `getRecentlyAddedBlogPosts:(ILjava/util/Date;Ljava/lang/String;)`.

   A Java or Kotlin hit counts only when the receiver (in Kotlin also an implicit one: that of an extension
   function, or of a lambda with receiver such as `with`, `run` or `apply`) is a `PageManager`, `CommentManager`,
   `CustomContentManager` or other `ContentEntityManager` (the compiler's `location:` line, or the declared type; a type variable or wildcard
   counts when its bound, or the type argument it takes where the call is written, is one of these managers, such
   as a field of type `M` used in a subclass of `Base<PageManager>`), and, for the second search,
   only with three arguments; a statically imported `ITERATE_ALL` is a hit. A hit with no typed receiver (outside
   Java and Kotlin source, reflection, strings, bundled code) counts when it names a removed member on a manager or
   on an object whose type cannot be told. Not hits: an app's own method that happens to be called `refreshPage`, and a
   Java comment or Javadoc that only mentions a name. The third search (test sources; skip it if there are none)
   finds stubs and checks that name the last two methods as a string or by reflection; typed calls there belong to
   the second search. Such a hit counts when it is keyed on three arguments (a key or parameter list), or on the
   name alone while the code it tests calls the three-argument form. The fourth search finds lookups by name (JDK
   reflection and `MethodHandles.Lookup`, and helpers such as Spring `ReflectionUtils` or Commons `MethodUtils`),
   also where no name is written out (names built at run time). Such a lookup counts when the class or object it
   searches is, or can be, one of these managers (a class literal such as `PageManager.class`, the `getClass()` of a
   value declared as one, a `Class` or `Object` parameter that the module passes one to, or a value whose type
   cannot be told, such as an `Object` from `ContainerManager.getComponent`) and the names that can reach it include
   a removed member or cannot all be told. For `getPageComments` and `getRecentlyAddedBlogPosts`, only a lookup with
   the three-argument parameter types, or with parameter types that cannot be told, counts. Each removed name it can
   get is one hit, also when the first search found the name's string; a lookup whose names cannot all be told is
   one hit. A call by name through a helper that the fourth search does not list, with a name built at run time
   from parts, is found neither by the searches nor by the jar scan: they cannot rule it out.
4. **Stop rules** (edit nothing, status `BLOCKED`, report the reason):
   - the app implements or extends `PageManager`, `CommentManager` or `ContentEntityManager` (or
     `DefaultPageManager` and the like), or wraps one: a decorator, proxy or AOP advice that stands in for the
     manager, in main or test code; a test class that implements one of them also blocks. Mocks, test stubs built
     at run time that answer the calls themselves (a `Proxy` or mock `Answer`), and classes that only hold a
     manager and call it, are fine;
   - the app uses `PageManagerInternal`, `CommentManagerInternal` or `ContentEntityManagerInternal`: internal
     classes exposed only to Atlassian's own plugins; the developer must move off them first;
   - step 2 failed, or step 1 ran but could not compile at all (artifacts do not resolve, no JDK 25), or stopped in an
     upstream module of the reactor before reaching this one (Maven marks this one `SKIPPED`). Name each upstream
     module that failed. If a failed module's errors include removed members of this skill and the caller's module
     scope and protected paths allow it, migrate it first with this skill (its own evidence directory and report);
     then, in the same run, migrate this module, running steps 1-3 again (the compile, the build, the compiler-output
     read, the searches and a `jar-rerun` scan), and let that report replace this one.
     If step 1 then stops in another upstream module, treat that one the same way. This module stays `BLOCKED`
     for an assessment-only request, when the upstream errors are all outside this skill, when the caller's scope
     or protected paths exclude that module, or when step 1 stops again in a module this skill has already been
     run on in this run (this ends any loop).

   Compiler errors in this module that are not at a removed member of this skill do not block: list them under
   "Outside this skill" and go on. Compiler warnings and notes are not entries.
5. **Classify** every hit by its row in [mappings.md](references/mappings.md): mechanical, guided or report-only.
   Hits outside Java source (Kotlin, Groovy, Velocity, scripts, non-Java reflection, strings) and in bundled code are
   report-only, with three exceptions. A direct use in main-source Kotlin, in a module whose build (its POM or a
   parent) runs the `kotlin-maven-plugin` `compile` goal, takes its row's template written in Kotlin
   ([mappings.md](references/mappings.md#kotlin-main-source)): a call on a receiver typed as one of the managers,
   written out or implicit, an `ITERATE_ALL`, and a callable reference to a removed member used as a function
   value. Reflection written in Kotlin (`KClass` members, `::class.java` lookups, a callable reference used as a
   `KFunction`, such as its `name` or `call`) and `.kts` scripts stay report-only. A hit in test code (any language
   the module's build compiles and runs) that stubs or checks a removed member, also by its name as a string (a `Proxy` handler or mock `Answer` keyed on the
   method name), follows the Tests rule of [migration.md](references/migration.md#tests) (D6): it moves with the
   code it tests, and is report-only only when that code stays unchanged or the rule cannot keep the expected
   value. A Java reflective call (`Method#invoke`, a `MethodHandle`, a field read by name) over names that the code
   fixes is migrated by their rows when its form and the conditions of
   [mappings.md](references/mappings.md#reflective-dispatch-over-a-closed-set-of-names) fit (a version shim, a
   missing-member handler that gives a fallback, included where it says); otherwise it is
   report-only, with the form or condition that did not fit. A direct call inside a `catch (NoSuchMethodError e)`,
   or behind a version check that sends Confluence 11 to a fallback, is a version shim too
   ([mappings.md](references/mappings.md#version-shims)). An `ITERATE_ALL` that is the argument of a
   `getRecentlyAddedEntities` call is report-only together with that call (row 15a; see the exception under row
   15b).
6. **Decide the status** (closed list; the first that applies wins):

   | Status | When |
   |---|---|
   | `BLOCKED` | a stop rule applies; nothing is edited |
   | `REPORT_ONLY` | at least one hit is left unchanged, for any reason: rows 9, 14, 15a, a non-Java hit (Kotlin outside step 5's rule) or bundled hit, a reflective call whose form or a condition of its rule does not fit, a protected path, a template that does not fit, a test that cannot keep its expected value, a failed check. Other hits are still migrated |
   | `MIGRATED_NEEDS_REVIEW` | every hit is migrated and at least one used a guided row (1, 7, 8, 10) or migrated a version shim |
   | `MIGRATED` | every hit is migrated, all of them mechanical (2-6, 11-13, 15b) |
   | `NOT_APPLICABLE` | no hit (step 3) |

   For an assessment-only request, give the status the migration would reach, start the Status sentence with
   `assessment only, nothing edited:`, and count the planned changes.
7. **Stop or continue, then reply.** Stop for an assessment-only request, at `BLOCKED` or `NOT_APPLICABLE`, or when
   every hit is report-only: write the report from [report-template.md](references/report-template.md) and edit
   nothing. Otherwise load [migration.md](references/migration.md) and follow it; it ends with the verification and
   the report. Every run ends with the reply that
   [report-template.md](references/report-template.md#reply) gives (the outcome sentence first, then its sentence
   shapes, then the summary line). When `migrate-dc-app` or another caller asks for its report arrays, open the
   [Caller's arrays](references/report-template.md#callers-arrays) section and map the run to it as it says, at
   every status. In short: `blockers` holds only a stop rule that made the status `BLOCKED` and a required check of
   the final code that fails (the 10.2.15 build with tests, or an 11.1.0 compile error at a line this run changed).
   An 11.1.0 compile error at a use this run leaves unchanged (report-only rows, "Outside this skill", another
   migration's code) is never a blocker: it goes to `skipped_candidates` with its location and reason, as does a
   check not run.
