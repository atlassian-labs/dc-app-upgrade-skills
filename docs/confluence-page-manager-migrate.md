---
skill: confluence-page-manager-migrate
skill-sha256: 6ec4d454eae7
---

# Move off the PageManager and CommentManager methods removed in Confluence 11

Confluence 11 (11.0.0 and 11.1.0) removes 16 members of `PageManager`, `CommentManager` and `ContentEntityManager`
that Confluence 10.2.15 still has, without deprecating them first. Code that calls them no longer compiles against
Confluence 11. Most have a public replacement that exists in 10.2.15, 11.0.0 and 11.1.0, so one jar built against
10.2.15 can also compile against 11.1.0. Three have no public replacement. This guide covers the manual migration.
The [last section](#use-the-skill) describes the `confluence-page-manager-migrate` skill.

## Is my code affected?

The most reliable check is to compile against Confluence 11.1.0 (see [Before you start](#before-you-start)) and
read the errors. A removed member shows up as `cannot find symbol` with, for example,
`symbol: method countCurrentPages()` or `symbol: variable ITERATE_ALL`. The two three-argument methods show up as
`method getPageComments in interface com.atlassian.confluence.pages.CommentManager cannot be applied to given types`
(the same for `getRecentlyAddedBlogPosts`); in Kotlin, as `Unresolved reference '<name>'` or `Too many arguments
for 'fun getPageComments(...)'`. The compiler list can be incomplete: test sources are not compiled while main
sources fail, a build that compiles Java and Kotlin in separate steps stops at the first that fails, and a call
whose argument is itself an error
(`getRecentlyAddedEntities(null, ContentEntityManager.ITERATE_ALL)`) is reported only at the argument. Run the
searches below as well.

To find the uses without a build, or in files the compiler does not see (templates, scripts, reflection):

```bash
grep -rnE --exclude-dir={target,.git,node_modules,.migration-state,.agents,.claude,.rovodev,.rovo} \
  '\b(countCurrentPages|countDraftPages|countCurrentBlogs|countDraftBlogs|countPagesWithUnpublishedChanges|countBlogsWithUnpublishedChanges|getBlogPostCount|getPermissionPages|getUndefinedLinks|refreshPage|spaceHasBlogPosts|getPreviousVersionsOfPageWithTaskId|getRecentlyAddedEntities|ITERATE_ALL)\b' .
grep -rnE --exclude-dir={target,.git,node_modules,.migration-state,.agents,.claude,.rovodev,.rovo} \
  '\b(getPageComments|getRecentlyAddedBlogPosts)\s*\(' .
```

The excluded directories hold build output, installed agent skills (which name these methods) and the skill's
state. Keep the `--exclude-dir` flags inline as shown: zsh does not split an unquoted shell variable into words,
so flags kept in one exclude nothing. A hit matters only when it is called on a `PageManager`, `CommentManager`,
`CustomContentManager` or other `ContentEntityManager` (a statically imported `ITERATE_ALL` counts), and, for the
second search, only with three arguments. Your own method that happens to be called `refreshPage`, or a
comment that mentions a name, is not affected, and neither are the two-argument `getPageComments(long, Date)` and `getRecentlyAddedBlogPosts(int,
String)`, which Confluence 11 keeps.

The compile and the searches cover your module's own sources only. Code bundled into your jar (shaded classes or
jars inside it) or built in another module is not checked: search the unpacked jar's class files for the same
names, check each hit with `javap -c -p`, which shows the argument types, and migrate other modules on their own.

In test runs on 11.0.0 and 11.1.0, an old jar still read `ITERATE_ALL`'s value in a request that called no removed
method, because the compiler copies the constant's value into your class; only the next compile fails. For the other
members, the packages still resolve on Confluence 11: in test runs on 11.0.0 and 11.1.0, unchanged apps installed,
stayed enabled and failed only when a removed method was called (`NoSuchMethodError`, or, on 11.0.0,
`NoSuchMethodException` where the app looked the method up by name).

## Before you start

- **Target.** One jar built against Confluence 10.2.15 that also compiles against 11.1.0. No version checks and
  no reflection are needed: every replacement exists with the same signature in both versions.
- **Two builds.** Compile against 11.1.0 with your Confluence version property set on the command line, for
  example `mvn clean test-compile -Dconfluence.version=11.1.0` (in a multi-module build, from the root with
  `-pl <module> -am`). Use a JDK 25 for that compile: the 11.1.0 classes are Java 25 class files, and an older
  javac fails with `class file has wrong version 69.0`. Keep your own `release` level. Build and test against
  10.2.15 as usual (JDK 21 or later) last, so `target/` holds the 10.2.15 jar.
- **Permissions.** The removed methods and their replacements read the database without checking the caller's
  permissions. `ContentService` filters by the caller's view permission, so moving to it would drop content the
  caller cannot see. Do not move to it, CQL or `SearchManager` unless you mean to change what the feature returns.
- **Internal classes.** Do not move to `PageManagerInternal`, `CommentManagerInternal` or
  `ContentEntityManagerInternal`, which Confluence exposes only to its own plugins, or to `PageDao`, `BlogPostDao`,
  `AbstractPageDao` or `ContentEntityObjectDao`, which are gone in 11.0.0 and 11.1.0. If your app uses the internal
  managers, or implements or wraps one of the managers (a decorator, proxy or AOP advice that stands in for it, or a
  test class that implements it; mocks, test stubs built at run time such as a `Proxy`, and holding a manager and
  calling it are fine), deal with that first. Calls on those DAOs, whatever their name, belong to the separate
  migration off Confluence's internal persistence classes.
- **Data.** The removed methods are reads or a session refresh; there is no stored data to convert.

## Migrate

### 1. Replace the calls that have a direct public equivalent

| Removed | Replacement |
|---|---|
| `countCurrentPages()` | `getPageStatistics().map(PageStatisticsDTO::getCurrentPagesCount).orElse(0)` |
| `countDraftPages()` | `getPageStatistics().map(PageStatisticsDTO::getDraftPagesCount).orElse(0)` |
| `countPagesWithUnpublishedChanges()` | `getPageStatistics().map(PageStatisticsDTO::getPagesWithUnpublishedChangesCount).orElse(0)` |
| `countCurrentBlogs()` | `getBlogStatistics().map(BlogPostStatisticsDTO::getCurrentBlogsCount).orElse(0)` |
| `countDraftBlogs()` | `getBlogStatistics().map(BlogPostStatisticsDTO::getDraftBlogsCount).orElse(0)` |
| `countBlogsWithUnpublishedChanges()` | `getBlogStatistics().map(BlogPostStatisticsDTO::getBlogsWithUnpublishedChangesCount).orElse(0)` |
| `getBlogPostCount(key, day, period)` | `(long) getBlogPostDates(key, day, period).size()` |
| `spaceHasBlogPosts(key)` | `key != null && !key.isEmpty() && getNewestBlogPost(key) != null` |
| `ContentEntityManager.ITERATE_ALL` | `0` (but see step 3 when it is passed to `getRecentlyAddedEntities`) |

Check each statistics line against the table: the page and blog DTOs look alike and a wrong getter compiles.
The expressions are `Integer`: where the old call was an argument or an operand of `==`, assign it to an `int`
first.
`getAllPagesCount` counts every page row, whatever its status. The `spaceHasBlogPosts` guard is required, because
`getNewestBlogPost(null)` searches every space. `getBlogPostDates(...).size()` loads one date per post instead of
returning a count.

**Calls by name.** Reflection (`getMethod(name).invoke(pageManager)`, a `MethodHandle`, `getField("ITERATE_ALL")`)
compiles against Confluence 11 unchanged, but there the lookup finds no such member. Find these lookups as well
(flags inline, as above):

```bash
grep -rnE --exclude-dir={target,.git,node_modules,.migration-state,.agents,.claude,.rovodev,.rovo} \
  '\b(getMethods?|getDeclaredMethods?|getFields?|getDeclaredFields?|findVirtual|findStatic|findGetter|findStaticGetter|unreflect\w*|bind|findMethod|invokeMethod)\s*\(' .
```

A call through another helper, or a name built at run time from parts, may not be found by these searches. When the
lookup only ever searches a manager and your code fixes every name that can reach it (constants, an enum, a map, or
a check that rejects any other name), switch on the name before the lookup (on `Objects.toString(name, "")`, so that
a `null` name still reaches the old code): one case per removed name, giving its replacement from this guide, and
the old lookup as the default case. For `Method#invoke`, wrap the case's exceptions in `InvocationTargetException`
so that your handlers see what they saw before. If the lookups are kept in a map, put the switch before the map is
read and leave the removed names out where it is filled, unless other code reads the map's keys. A helper that also
looks up methods on your own objects, and names from settings or input with no such check, are yours to review. A
lookup that falls back to another value when the member is missing (a version shim), or a version check that sends
Confluence 11 to such a fallback, gives that fallback on Confluence 11: replace the lookup or check, the fallback
and the call by the replacement. Keep the call's other exception handlers, also a handler that gives the fallback
when the call itself fails. Leave the shim for review when the fallback checks a user's permissions
(`ContentService`, CQL, search, `PermissionManager` or any other such check), or when the handler does more than log
(writes state or sets a flag that other code reads).

### 2. Rewrite the calls whose edge cases need a check

**Comments since a date, ignoring one user.** Before:

```java
List<Comment> comments = commentManager.getPageComments(pageId, since, ignoreUser);
```

After (when `ignoreUser` is `null`, the two-argument call alone is the old behaviour):

```java
List<Comment> comments = new ArrayList<>();
for (Comment c : commentManager.getPageComments(pageId, since)) {
    ConfluenceUser modifier = c.getLastModifier();
    if (ignoreUser == null || (modifier != null && !modifier.getKey().equals(ignoreUser.getKey()))) {
        comments.add(c);
    }
}
```

The old query excluded by **last modifier**, not creator, and dropped comments with no last modifier. In Kotlin,
keep the explicit `modifier != null` check: `it.lastModifier?.key != ignore.key` keeps the comments with no last
modifier. The two-argument method has been deprecated since 7.3.0 and is still in 11.0.0 and 11.1.0; its note points
to `ContentService`, which checks permissions (see [Before you start](#before-you-start)).

**Pages with page-level permissions.** `getPagesWithPermissions(space)` returns **every** current page of the
space, with its permission sets loaded, despite its name. Filter it, and de-duplicate by id as the old method did
(in a test run on 10.2.15 it listed a page with two permission sets twice):

```java
Map<Long, Page> byId = new LinkedHashMap<>();
for (Page p : pageManager.getPagesWithPermissions(space)) {
    if (p.hasContentPermissions() || p.getContentPermissionSet(ContentPermission.SHARED_PERMISSION) != null) {
        byId.putIfAbsent(p.getId(), p);
    }
}
List<Page> pages = new ArrayList<>(byId.values());
```

`hasContentPermissions()` alone ignores "Share" permission sets, which the old query counted. Treat the result as
unordered, as before. It loads every current page of the space.

**Recent blog posts since a date.** Replace `getRecentlyAddedBlogPosts(max, since, key)` with
`recentBlogPostsSince(max, since, key)` and add:

```java
private List<BlogPost> recentBlogPostsSince(int max, Date since, String key) {
    if (since == null) {
        return pageManager.getRecentlyAddedBlogPosts(max, key);
    }
    if (key == null || key.isEmpty()) {
        throw new IllegalStateException("Cross-space since-blogs query not yet supported");
    }
    List<BlogPost> newer = new ArrayList<>();
    for (BlogPost b : pageManager.getRecentlyAddedBlogPosts(max > 0 ? max : Integer.MAX_VALUE, key)) {
        if (b.getCreationDate().getTime() > since.getTime()) {
            newer.add(b);
        }
    }
    return newer;
}
```

Both queries list current posts newest first, so this returns the same posts. Differences: the old exception was
thrown inside Confluence's transactional manager, which by the transaction setup in the source marks a
surrounding transaction for rollback; the new one does not (not confirmed on a running instance). With `max <= 0`
it loads every current post of the space.

**Refresh.** Replace `refreshPage(entity)` with:

```java
if (!entity.getBodyContents().isEmpty()) {
    pageManager.refreshContentEntity(entity);
} else {
    // no body content, so not refreshed; unsaved changes to this entity are kept
}
```

`refreshContentEntity` also refreshes the first body content. For an entity with no body it throws
`IndexOutOfBoundsException` inside the transactional manager, which by the transaction setup in the source marks
your surrounding transaction for rollback even if you catch the exception (not confirmed on a running instance).
With the guard, such an entity is not refreshed: its unsaved in-memory changes are no longer discarded and may be
written when the transaction commits (not confirmed on a running instance). Which entity types can
have no body is unconfirmed.

### 3. Decide what to do with the calls that have no replacement

- `getUndefinedLinks(spaceKey)`: no public replacement was found. Rebuilding it from outgoing links means reading
  all current content of every space, because the old query took links from any current content.
- `getPreviousVersionsOfPageWithTaskId(long, long, int)`: no replacement was found.
- `getRecentlyAddedEntities(spaceKey, max)` (with `ITERATE_ALL`): `getRecentlyAddedPages(int, String)` and
  `getRecentlyAddedBlogPosts(int, String)` cover pages and blog posts only; with a `null` key the old method also
  returned comments, attachments and other content. With a space key, the 10.2.15 source refers to a named query
  that is defined nowhere, and in a test run on 10.2.15 the call threw `IllegalArgumentException`. In a test run
  on 10.2.15 with a `null` key and `ITERATE_ALL` (`0`) as the limit, it returned nothing, not every entity.

These need a redesign or removal of the feature. Until then, the module does not compile against 11.1.0.

### 4. Move the unit tests

Tests that stub a removed method stop compiling. Move the stub to the replacement with data that keeps the
expected value, for example `when(pageManager.getPageStatistics()).thenReturn(Optional.of(new
PageStatisticsDTO(0, 5, 0, 0, 0)))` for `countCurrentPages()` returning 5. The constructor order is all, current,
draft, with unpublished changes, deleted. Do not change expected values.

A stub that names a removed method only as a string (a `Proxy` handler or mock `Answer`) still compiles, but it
has to move as well: once the code calls the replacement, a key on the old name (or, for `getPageComments` and
`getRecentlyAddedBlogPosts`, which keep their name, on three arguments) no longer matches; for those two, a key on
the name alone still matches but gets the new arguments. The second search misses such keys for those two
methods; search the test sources for them as words:
`grep -rnE '\b(getPageComments|getRecentlyAddedBlogPosts)\b' src/test`.

### 5. Check a hand-written Import-Package

If your `Import-Package` lists packages without `*`, the comment filter needs `com.atlassian.sal.api.user`
(`getKey()` returns `UserKey`) and the permission filter needs `com.atlassian.confluence.security`
(`ContentPermissionSet`). The other replacements add no package.

## Verify

1. Compile against 11.1.0 on JDK 25 (`mvn clean test-compile -Dconfluence.version=11.1.0`): no compiler error
   names a removed member, except at calls from step 3 that you have not redesigned yet. While main sources fail,
   test sources are not compiled, so the check is partial.
2. Build and test against 10.2.15: `BUILD SUCCESS`, the same tests pass. This is the jar you release.
3. Run the searches again, also the one from step 4: only those calls, your own methods of the same name,
   two-argument test stubs, lookups on your own classes and the name strings of a rewritten call by name remain.
4. If you changed `Import-Package`, check that the manifest of that 10.2.15 jar lists the added packages.
5. Install the 10.2.15 jar on a Confluence 10.2.15 and an 11.1.0 test instance and check that the migrated features
   give the same results.

A 10.2.15 build alone is not evidence: the old code builds there too. A clean 11.1.0 compile shows that the calls
are gone, not that they give the same answers.

## Troubleshooting

| Symptom | Cause or fix |
|---|---|
| `class file has wrong version 69.0` when compiling against 11.1.0 | The compile runs on a JDK older than 25. Use JDK 25 for the 11.1.0 compile. |
| `method getPageComments ... cannot be applied to given types` | The three-argument call; see step 2. |
| A count is off after the migration | A wrong DTO or getter (step 1). The new statistics run as SQL; in test runs on 10.2.15 and 11.0.0 they included a page created earlier in the same transaction, but other unsaved changes in the same transaction were not tested. |
| The permission list includes unrestricted pages | The `getPagesWithPermissions` filter is missing (step 2). |
| Comments with no last modifier appear when a user is ignored | The filter keeps a `null` last modifier; drop it (step 2). |
| `NoClassDefFoundError` for `UserKey` (seen in a test run) or, expected but not tested, `ContentPermissionSet` | A hand-written `Import-Package` lacks the package (step 5). In a test run on 11.0.0 the comment filter failed this way without `com.atlassian.sal.api.user`. |

## Use the skill

Ask your agent to run `confluence-page-manager-migrate` on the module. It compiles the module against 11.1.0 on JDK
25, builds it against 10.2.15 with your tests, and takes the compiler errors, the searches above (also the
test-source one from step 4) and a scan of the built jar's class files for bundled code as the list of uses. It
stops without editing when the app implements or wraps one of the managers, uses the internal managers, or cannot be
built against 10.2.15 or compiled against 11.1.0 at all. When the 11.1.0 compile stops in a module that this one
depends on, at these removed members, it migrates that module first if your module scope allows, then this one. It
lists uses of the removed DAOs for the separate persistence migration.

It then rewrites the calls in steps 1 and 2 the way this guide shows, moves the unit tests (also stubs that name a
removed method as a string, and tests in another language your build compiles and runs), and adds missing packages
to a hand-written `Import-Package`. It does not change your Confluence version, add dependencies or change
permission semantics. Where it would need your decision, it takes the option this guide recommends and records that
it did. It rewrites calls by name when your code fixes the names, also a version shim (noted for your review), and
direct calls in Kotlin main code when your build compiles Kotlin. Calls from step 3, other uses outside Java and
Kotlin source (other than those tests), reflection written in Kotlin and anything it cannot rewrite safely are left
unchanged and listed. It verifies with the 11.1.0 compile, the 10.2.15 build and tests, the searches and the
manifest, and writes `report.md` to `.migration-state/evidence/confluence-page-manager/<module>/`. The result is one
of `MIGRATED`, `MIGRATED_NEEDS_REVIEW` (an edge-case rewrite from step 2 was applied, or a version shim was
migrated), `REPORT_ONLY` (something from step 3 or another use was left unchanged), `NOT_APPLICABLE` or `BLOCKED`,
stated in one fixed sentence that says what was built and compiled, where the skill got that far, and that the app
was not run on a Confluence site. That sentence opens the agent's reply. The reply states only what was changed,
left unchanged or is for you to check, and what was built, compiled, tested and scanned.

It leaves to you the redesign of the calls in step 3, the review of each step 2 rewrite, and the check on running
10.2.15 and 11.1.0 instances.
When a caller such as `migrate-dc-app` collects the result in report arrays, each use the skill left, each item
that belongs to another migration and each check it did not run is a skipped candidate with its file, line and
reason. Blockers hold only what stopped the run, such as a failed build. A run that left uses still ends `REPORT_ONLY`.
