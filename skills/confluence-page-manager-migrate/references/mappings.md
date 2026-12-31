# Removed members and their replacements

Every replacement below exists with the same signature in Confluence 10.2.15, 11.0.0 and 11.1.0. None of the removed
methods and none of the replacements checks the caller's permissions: they read the database directly, so the
migration keeps that. The replacements need no package the old calls did not, except
`com.atlassian.sal.api.user` (row 1) and `com.atlassian.confluence.security` (row 7), both exported to apps in
both versions.

| # | Removed member (10.2.15) | Replacement | Kind |
|---|---|---|---|
| 1 | `CommentManager#getPageComments(long, Date, ConfluenceUser)` | `getPageComments(long, Date)` plus a filter on the last modifier | guided |
| 2 | `PageManager#countCurrentPages()` | `getPageStatistics()` → `PageStatisticsDTO#getCurrentPagesCount` | mechanical |
| 3 | `PageManager#countDraftPages()` | `getPageStatistics()` → `getDraftPagesCount` | mechanical |
| 4 | `PageManager#countCurrentBlogs()` | `getBlogStatistics()` → `BlogPostStatisticsDTO#getCurrentBlogsCount` | mechanical |
| 5 | `PageManager#countDraftBlogs()` | `getBlogStatistics()` → `getDraftBlogsCount` | mechanical |
| 6 | `PageManager#getBlogPostCount(String, Calendar, int)` | `getBlogPostDates(String, Calendar, int).size()` | mechanical |
| 7 | `PageManager#getPermissionPages(Space)` | `getPagesWithPermissions(Space)`, filtered and de-duplicated | guided |
| 8 | `PageManager#getRecentlyAddedBlogPosts(int, Date, String)` | `getRecentlyAddedBlogPosts(int, String)`, filtered by date | guided |
| 9 | `PageManager#getUndefinedLinks(String)` | none public | report-only |
| 10 | `PageManager#refreshPage(ContentEntityObject)` | `refreshContentEntity(ContentEntityObject)` behind a body guard | guided |
| 11 | `PageManager#spaceHasBlogPosts(String)` | `getNewestBlogPost(String) != null` behind a null guard | mechanical |
| 12 | `PageManager#countPagesWithUnpublishedChanges()` | `getPageStatistics()` → `getPagesWithUnpublishedChangesCount` | mechanical |
| 13 | `PageManager#countBlogsWithUnpublishedChanges()` | `getBlogStatistics()` → `getBlogsWithUnpublishedChangesCount` | mechanical |
| 14 | `PageManager#getPreviousVersionsOfPageWithTaskId(long, long, int)` | none found | report-only |
| 15a | `ContentEntityManager#getRecentlyAddedEntities(String, int)`, on every manager that extends it (`PageManager`, `CommentManager`, `CustomContentManager`) | none exact | report-only |
| 15b | the constant `ContentEntityManager.ITERATE_ALL` (also reached through those managers, such as `PageManager.ITERATE_ALL`) | the literal `0` | mechanical |

In the templates, `pageManager` and `commentManager` stand for the app's own field or variable. Keep the app's
variable names, return types and surrounding code; replace only the call. Where a removed call is used inline,
extract the template into a private method of the same class rather than inlining a loop into an expression. If
the receiver is not a field, pass it to that method as its first parameter; make the method static when the caller
is static. A method reference to a removed method (`pageManager::countCurrentPages`) becomes a lambda with the same
parameters whose body is the template; it still runs only when called. A removed member reached by name through
reflection: see [Reflective dispatch](#reflective-dispatch-over-a-closed-set-of-names).

## 2-5, 12, 13: page and blog statistics

```java
// before
int current = pageManager.countCurrentPages();
// after
int current = pageManager.getPageStatistics().map(PageStatisticsDTO::getCurrentPagesCount).orElse(0);
```

| Removed | Replacement expression |
|---|---|
| `countCurrentPages()` | `getPageStatistics().map(PageStatisticsDTO::getCurrentPagesCount).orElse(0)` |
| `countDraftPages()` | `getPageStatistics().map(PageStatisticsDTO::getDraftPagesCount).orElse(0)` |
| `countPagesWithUnpublishedChanges()` | `getPageStatistics().map(PageStatisticsDTO::getPagesWithUnpublishedChangesCount).orElse(0)` |
| `countCurrentBlogs()` | `getBlogStatistics().map(BlogPostStatisticsDTO::getCurrentBlogsCount).orElse(0)` |
| `countDraftBlogs()` | `getBlogStatistics().map(BlogPostStatisticsDTO::getDraftBlogsCount).orElse(0)` |
| `countBlogsWithUnpublishedChanges()` | `getBlogStatistics().map(BlogPostStatisticsDTO::getBlogsWithUnpublishedChangesCount).orElse(0)` |

- The expressions are `Integer`, not `int`: where the call was an argument or an operand of `==`, assign it to an
  `int` first.
- Each DTO has five getters, and the page and blog DTOs look alike. Using the wrong DTO or getter compiles; check
  each line against this table. `getAllPagesCount` and `getAllBlogsCount` count every row of that content type
  (`COUNT(*)`), whatever its status: they are not "current".
- The source shows the same conditions as before (current: no original version and status `current`; draft: no
  original version and status `draft`; unpublished changes: an original version and status `draft`). The new
  counts run as plain SQL, the old ones as HQL.
- In test runs on 10.2.15 and 11.0.0 the new current-page count
  included a page created earlier in the same transaction, as the old count did; other unsaved changes in the same
  transaction were not tested. Where the app counts right after changing content in the same transaction, say so
  under "Needs review".

## 6: blog post count

```java
long n = pageManager.getBlogPostCount(spaceKey, postingDay, period);              // before
long n = (long) pageManager.getBlogPostDates(spaceKey, postingDay, period).size(); // after
```

Same filters in the source (lower-cased space key, the same date range, current posts only); a `null` date gives
0 before and after. It loads one date per matching post instead of a count.

## 11: does a space have blog posts

```java
boolean has = pageManager.spaceHasBlogPosts(spaceKey);                                                 // before
boolean has = spaceKey != null && !spaceKey.isEmpty() && pageManager.getNewestBlogPost(spaceKey) != null; // after
```

The guard is required: `getNewestBlogPost(null)` searches every space, so without it a `null` key returns true when
any space has a blog post. Trashed posts and drafts are excluded before and after.

## 15b: `ITERATE_ALL`

Replace `ContentEntityManager.ITERATE_ALL` (or `PageManager.ITERATE_ALL`, or a static import of it) by `0` and
remove the import that is now unused. Exception: where it is the argument of a `getRecentlyAddedEntities` call (row
15a), leave both unchanged. In test runs on 11.0.0 and 11.1.0, an unchanged app still read `0` from the constant in
a request that called no removed method.

## 1: page comments since a date, ignoring one user (guided)

```java
// before
List<Comment> comments = commentManager.getPageComments(pageId, since, ignoreUser);
// after
List<Comment> comments = pageCommentsSince(pageId, since, ignoreUser);

private List<Comment> pageCommentsSince(long pageId, Date since, ConfluenceUser ignoreUser) {
    List<Comment> comments = commentManager.getPageComments(pageId, since);
    if (ignoreUser == null) {
        return comments;
    }
    List<Comment> kept = new ArrayList<>();
    for (Comment comment : comments) {
        ConfluenceUser modifier = comment.getLastModifier();
        if (modifier != null && !modifier.getKey().equals(ignoreUser.getKey())) {
            kept.add(comment);
        }
    }
    return kept;
}
```

- Where the argument is the literal `null`, the call becomes `commentManager.getPageComments(pageId, since)` with no
  filter: the old method did exactly that.
- The filter is on the **last modifier**, not the creator, and drops comments with no last modifier (the old SQL
  `<>` did). Order (oldest change first) is the same query's.
- `getPageComments(long, Date)` has been deprecated since 7.3.0 and is still in 11.0.0 and 11.1.0. Its note points
  plugins to `ContentService#find`, whose finder filters by the caller's view permission: following it would drop
  comments on content the caller cannot see (decision D2). If the build fails on deprecation warnings, add
  `@SuppressWarnings("deprecation")` to the new private method only.
- `getKey()` returns `com.atlassian.sal.api.user.UserKey`: the bundle now imports `com.atlassian.sal.api.user`
  ([migration.md](migration.md#import-package)).

## 7: pages with page-level permissions (guided)

```java
// before
List<Page> pages = pageManager.getPermissionPages(space);
// after
List<Page> pages = pagesWithPermissionSets(space);

private List<Page> pagesWithPermissionSets(Space space) {
    Map<Long, Page> byId = new LinkedHashMap<>();
    for (Page page : pageManager.getPagesWithPermissions(space)) {
        if (page.hasContentPermissions()
                || page.getContentPermissionSet(ContentPermission.SHARED_PERMISSION) != null) {
            byId.putIfAbsent(page.getId(), page);
        }
    }
    return new ArrayList<>(byId.values());
}
```

- Despite its name, `getPagesWithPermissions(space)` returns **every** current page of the space, with its
  permission sets loaded. The filter is required.
- `hasContentPermissions()` alone ignores permission sets of type "Share"; the old query counted any set. The
  second condition restores that (decision D3).
- The old result had no defined order; treat it as unordered. The old method removed duplicate rows, so the template
  de-duplicates by id: in a test run on 10.2.15, `getPagesWithPermissions` listed a page with two permission sets
  twice (once on 11.0.0).
- It loads every current page of the space, not only restricted ones: more memory on large spaces.
- `getContentPermissionSet` returns `com.atlassian.confluence.security.ContentPermissionSet`: the bundle now imports
  `com.atlassian.confluence.security`.

## 8: recent blog posts since a date (guided)

```java
// before
List<BlogPost> posts = pageManager.getRecentlyAddedBlogPosts(maxPosts, since, spaceKey);
// after
List<BlogPost> posts = recentBlogPostsSince(maxPosts, since, spaceKey);

private List<BlogPost> recentBlogPostsSince(int maxPosts, Date since, String spaceKey) {
    if (since == null) {
        return pageManager.getRecentlyAddedBlogPosts(maxPosts, spaceKey);
    }
    if (spaceKey == null || spaceKey.isEmpty()) {
        throw new IllegalStateException("Cross-space since-blogs query not yet supported");
    }
    List<BlogPost> newer = new ArrayList<>();
    for (BlogPost post : pageManager.getRecentlyAddedBlogPosts(maxPosts > 0 ? maxPosts : Integer.MAX_VALUE, spaceKey)) {
        if (post.getCreationDate().getTime() > since.getTime()) {
            newer.add(post);
        }
    }
    return newer;
}
```

- Both queries return current posts of the space, newest first, so the posts newer than `since` come first and
  "limit, then filter" returns the same posts as the old query.
- The old method threw the same `IllegalStateException` for a missing space key, and treated `maxPosts <= 0` as
  "no limit"; with `since == null` it passed `maxPosts` on unchanged. The template keeps all three (decision D4).
- Differences: the old exception was thrown inside Confluence's transactional manager; by the transaction setup in
  the source, that marks a surrounding transaction for rollback even when the caller catches it, and the new one,
  thrown in app code, does not (not confirmed on a running instance). With `maxPosts <= 0` the new code loads every
  current post of the space. The old SQL compared dates in the database, the new code in milliseconds;
  sub-millisecond differences are not checked.

## 10: refresh an entity (guided)

```java
pageManager.refreshPage(entity);                 // before
if (!entity.getBodyContents().isEmpty()) {       // after
    pageManager.refreshContentEntity(entity);
} else {
    // Needs review: no body content, so not refreshed; unsaved changes to this entity are kept
}
```

- `refreshContentEntity` also refreshes `getBodyContents().get(0)`, so for an entity with no body content it throws
  `IndexOutOfBoundsException` inside Confluence's transactional manager. By the transaction setup in the source,
  that marks the caller's surrounding transaction for rollback even if the caller catches it (not confirmed on a
  running instance). The guard avoids that, but a body-less entity is then not refreshed (decision D5): its unsaved
  in-memory changes are no longer discarded and may be written when the surrounding transaction commits (not
  confirmed on a running instance). Say this in the "Needs review" entry. Which entity types can have no body is
  unconfirmed.
- As before, refresh inside a transaction that loaded the entity (what the test runs on 10.2.15, 11.0.0 and 11.1.0
  did).

## 9: undefined links (report-only)

Leave the call unchanged. No public replacement was found: `PageManagerInternal#getUndefinedLinks` is internal,
`LinkManager` has no such query, and rebuilding it from `getOutgoingLinks()` means reading all current content of
every space (the old query took links from any current content). The old method with a `null` key covered all spaces.
Tell the developer it has no public replacement; the feature needs a redesign or removal.

## 14: previous versions of a page with a task id (report-only)

Leave the call unchanged. No replacement was found.

## 15a: recently added entities (report-only)

Leave the call unchanged, with its `ITERATE_ALL` argument, and say in the report: `getRecentlyAddedPages(int,
String)` and `getRecentlyAddedBlogPosts(int, String)` cover pages and blog posts only; the removed method with a
`null` key also returned comments, attachments, user information, space descriptions and other content types.
`ContentService` filters by the caller's view permission; search and CQL are different queries again. With a space
key, the 10.2.15 source refers to a named query that is defined nowhere. In a test run on 10.2.15 the call
with a space key threw `IllegalArgumentException` ("No query defined for that name"). In a test run on 10.2.15 with a `null` key
and `ITERATE_ALL` (`0`) as the limit, it returned nothing, not every entity.

## Kotlin (main source)

For the Kotlin uses that SKILL.md step 5 migrates. Write the row's Java template in Kotlin statement by statement:
the same calls in the same order, the same guards and filters, the same result type, and the row's notes and
decision. The expressions of rows 2-5, 11, 12 and 13 and the body of row 10 compile in Kotlin as written
(`PageStatisticsDTO::getCurrentPagesCount` included); row 6 is
`pageManager.getBlogPostDates(spaceKey, postingDay, period).size.toLong()`; row 15b is `0`. In rows 1, 7 and 8
write locals as `val`, loops as `for (x in ...)`, `new X()` as `X()` and `a ? b : c` as `if (a) b else c`. Put a helper where the Java rule puts it; for a receiver
that is not a field (an implicit receiver, a parameter), make it a private extension function of the manager.

- Null rule: keep the Java template's null behaviour. Compare with `null` where it does (`modifier != null && ...`)
  and call through a platform-type value (`T!`) where it does, so that a `null` there throws as in Java. No `?.`
  or `?:` may keep an element the Java template drops or turn its exception into a value:
  `it.lastModifier?.key != ignoreUser.key` keeps the comments with no last modifier, which row 1 drops.
- A safe call on a nullable manager (`pageManager?.countCurrentPages()`) keeps its `null`:
  `pageManager?.let { <the template on it> }`.
- A callable reference to a removed member used as a function value (`pageManager::getPermissionPages`,
  `PageManager::countCurrentPages`) becomes a lambda with the same parameters whose body is the template.
- Row 1's deprecation: `@Suppress("DEPRECATION")` on the new private function, only if the build fails on warnings.

```kotlin
// before: an extension function, implicit receiver
fun CommentManager.recentComments(pageId: Long, since: Date, ignore: ConfluenceUser?): List<Comment> =
    getPageComments(pageId, since, ignore)
// after
fun CommentManager.recentComments(pageId: Long, since: Date, ignore: ConfluenceUser?): List<Comment> =
    pageCommentsSince(pageId, since, ignore)

private fun CommentManager.pageCommentsSince(pageId: Long, since: Date, ignoreUser: ConfluenceUser?): List<Comment> {
    val comments = getPageComments(pageId, since)
    if (ignoreUser == null) {
        return comments
    }
    val kept = ArrayList<Comment>()
    for (comment in comments) {
        val modifier = comment.getLastModifier()
        if (modifier != null && !modifier.getKey().equals(ignoreUser.getKey())) {
            kept.add(comment)
        }
    }
    return kept
}
```

## Reflective dispatch over a closed set of names

A call that reaches a removed member by its name compiles against Confluence 11 unchanged; the 11.0.0 and 11.1.0
managers no longer declare these members. In test runs on 11.0.0 an unchanged `getMethod` or `findVirtual` lookup on
`PageManager` threw `NoSuchMethodException`; in unit tests, `getField("ITERATE_ALL")` threw `NoSuchFieldException`
and a `getMethods()` loop matched nothing. The forms this section covers: `getMethod`, `getDeclaredMethod` or a loop
over `getMethods()` matched by name, then `Method#invoke`; a `MethodHandle` from `findVirtual` or `unreflect`, then
`invoke`, `invokeExact` or `invokeWithArguments`; `getField("ITERATE_ALL")`. Other lookups that the fourth search
finds (`bind`, `findStatic`, `findGetter`, `findStaticGetter`, `unreflectGetter`, `getDeclaredField`, a
`getFields()` loop, library helpers such as `ReflectionUtils.findMethod` or `invokeMethod`) are report-only, with
the reason "form not covered". Migrate the removed names of a covered call when all of these hold; otherwise leave
the call unchanged and report the condition that failed:

1. The class it searches is one of the managers on every path: a class literal, the `getClass()` of a value
   declared as one, or a `Class` or `Object` parameter to which every caller in the module passes one. A lookup
   that can also get another class or object (a helper that the module also passes its own objects to), or whose
   class cannot be told, fails it.
2. Every name that can reach the lookup is known from the code: string or enum constants, map or switch entries,
   the methods of an interface the module declares (a `Proxy` that forwards them by name), or a resource the
   module bundles and reads from its own jar. A name from settings, input, system properties or a file outside the
   jar counts only behind a check that rejects every name outside such a set. A name built from parts counts only
   when each part comes from such a set, so that the full list of names can be written down.
3. Each removed name of the set has a row other than 9, 14 and 15a, and the call passes arguments whose declared
   types are that method's parameter types (not an `Object[]` filled elsewhere).
4. The code uses the `Method`, handle or field (and a map that holds them, with its keys) only for this call. A
   handler that answers a missing member (`NoSuchMethodException`, `NoSuchMethodError`, `NoSuchFieldException`) by
   getting the value another way (a version shim) fits only as [Version shims](#version-shims) says; a handler
   that only rethrows or wraps the exception gets no value another way, and stays as it is.

Each removed name is one use: a row of "Changed" at the line of the lookup, with the row's kind, or of "Not
changed". A guided row brings its decision and "Needs review" entry, as for a direct call. In place of the lookup
and call, inside the same `try`, switch on `Objects.toString(name, "")`: one case per removed name of the set,
giving the row's template; the default case is the old lookup and call, unchanged, with `name` itself. The check
that rejects unknown names, the kept names of the set, stored name strings and every exception handler stay as
they are.

```java
// before
Method m = PageManager.class.getMethod(name);
Object value = m.invoke(pageManager);
// after
Object value;
switch (Objects.toString(name, "")) {
    case "countCurrentPages":
        value = asInvoked(pageManager, pm -> pm.getPageStatistics().map(PageStatisticsDTO::getCurrentPagesCount).orElse(0));
        break;
    default:
        Method m = PageManager.class.getMethod(name);
        value = m.invoke(pageManager);
}

// Gives what Method#invoke gave: a null receiver throws at once, what the call throws comes wrapped.
private static <M> Object asInvoked(M receiver, Function<M, Object> call) throws InvocationTargetException {
    Objects.requireNonNull(receiver);
    try {
        return call.apply(receiver);
    } catch (RuntimeException | Error e) {
        throw new InvocationTargetException(e);
    }
}
```

- `Method#invoke` returns a primitive result boxed (`int` as `Integer`, `long` as `Long`, `boolean` as `Boolean`)
  and `null` for `void`. The templates give the same types as an `Object` (row 6 keeps its `(long)` cast; row 10
  runs the guarded call, then returns `null`), so the code after the call stays as it is. A `null` name reaches
  the default case, so it gets what the old lookup gave it: `getMethod` throws `NullPointerException`, a loop
  matched with `m.getName().equals(name)` finds nothing.
- A `MethodHandle` throws what the method throws, unwrapped: there the case gives the template's value directly,
  with the cast the old call had (`(int) h.invokeExact(pageManager)`), and no `asInvoked`.
- `getField("ITERATE_ALL")`: the case gives `0` (row 15b).
- A lookup done once and kept in a map filled at start: where the map is filled, leave out the lookup of each
  removed name (in a loop, a `case` per removed name that goes on to the next name). Put the switch before the map
  is read, ahead of its `get`, its `null` or `containsKey` check and the call, so that a removed name never reaches
  them; the default case is that read, check and call, unchanged. When other code also reads the map's keys (a list
  of names, a `containsKey` elsewhere), it would lose the removed names: leave the call report-only (condition 4).
- One `Method` or handle kept in a field for a removed name: remove the field, and where it was called give the
  row's template (through `asInvoked` for a `Method`).

### Version shims

A version shim is a missing-member handler (`NoSuchMethodException`, `NoSuchMethodError` or `NoSuchFieldException`,
alone or with other lookup exceptions such as `IllegalAccessException`, or a wider type that also catches them, such
as `ReflectiveOperationException`, `Exception` or `Throwable`; caught at the lookup or the call) that only leaves a
`null` or a flag behind, or only returns or feeds a fallback value (a constant such as `0`, `Optional.empty()` or an
empty list, or another call). The 11.0.0 and 11.1.0 managers do not declare the removed members, so there the lookup
fails and the code gives the fallback. When conditions 1-3 hold, replace the lookup, the field or holder class that
keeps its result, the `null` or flag check and the primary call by the row's template, keeping what the primary path
did with the value (a cast, `Optional.of(...)`), and drop the fallback branch and the handler (with its log line)
where they serve only removed names; a handler that also serves the default case stays for it. A handler that gives
the fallback and also catches what the call itself throws (`InvocationTargetException`, or a wider type around the
call) stays as well, with its fallback, as the call's handler around the template: the old call's own exceptions
reached that fallback on 10.2.15 too. The call's other handlers stay, with the template through `asInvoked` for a
`Method`; drop from them only an exception type that the new code cannot throw and the compiler rejects (such as
`IllegalAccessException`). Count each removed name as guided (`review`), with this Needs review entry:
"`<file>:<line>`: version shim replaced (row <n>). Confluence 11 does not declare `<member>`, and the old code
answered its absence with <the fallback, read from the code>; it now calls the row's replacement, which both
versions declare."

- The shim stays report-only (condition 4) when the fallback checks a user's permissions (`ContentService`, CQL,
  `SearchManager`, `PermissionManager` or any other check of what a user may see or do; row 7's
  `getPagesWithPermissions` is not one): dropping it would change permission semantics. It also stays report-only
  when its handler does more (writes state, or sets a flag that other code reads).
- A direct call inside a `catch (NoSuchMethodError e)` takes its row's template; the handler stays, and the call
  counts as guided (`review`) with the same Needs review entry, as above.
- A version check (a build number or version compared with a bound) that sends Confluence 11 to a fallback and
  10.2.15 to a direct call of a removed member is a shim too: keep only the branch with the call, give the call its
  row's template, and remove the check and the fallback branch (keep the version read where other code uses it). The
  same limits, count and Needs review entry apply. Each version's jar has its numbers in
  `com/atlassian/confluence/default.properties`: `build.number` 9422 and `marketplace.build.number` 23568 on
  10.2.15, 9526 and 24080 on 11.0.0, 9600 and 24252 on 11.1.0. When the code does not show which branch each version
  takes, give the call its row's template, keep the check and its fallback, and end the entry with "The version
  check was kept: check which branch Confluence 11 takes."

## Decisions

Each has a recommended option. Running without a person, take it and record `recommended option taken` with the
decision ID in the report's Decisions line.

| ID | Question | Recommended option | Other options (only when the caller asks) |
|---|---|---|---|
| D1 | One jar for 10.2 and 11, or separate builds? | One jar built against 10.2.15; no version switches, no reflection added | none in this skill |
| D2 | Row 1: keep the unchecked read or move to `ContentService`? | Keep: `getPageComments(long, Date)` plus the filter | `ContentService` (adds view-permission filtering) |
| D3 | Row 7: do pages whose only permission set is "Share" count? | Yes, as before (`|| getContentPermissionSet("Share") != null`) | `hasContentPermissions()` only |
| D4 | Row 8: keep the `IllegalStateException` and the unlimited case? | Keep both, as the template does | none in this skill |
| D5 | Row 10: what to do with a body-less entity? | Skip the refresh (guard); its unsaved changes are kept | none public found |
| D6 | A test stubs or verifies a removed method | Move the stub or check to the replacement, with stub data that keeps the test's expected values ([migration.md](migration.md#tests)) | none: if that is not possible, leave the test unchanged and report it |
| D7 | A hand-written `Import-Package` lacks a package that a guided row now uses | Add it without a version range | none |

## Outside this skill

Report these if the 11.1.0 compile or the search names them, and change nothing:

- other members that Confluence 11 removes from the same packages: `AttachmentManager#deepAttachmentDelete`,
  `countLatestVersionsOfAttachmentsWithAnyStatus`, `getLastAddedVersionsOf`, `getBackingStorageType` and
  `getRemappedAttachmentIds`; `DraftManager#getOrCreate(ConfluenceUser, String, String)`; the static
  `Attachment#getDescriptionForMimeType(String, String)`;
- removed classes: `PageDao`, `BlogPostDao`, `AbstractPageDao`, `ContentEntityObjectDao` (and every call on them,
  whatever its name), `DefaultAttachmentManager`, `AttachmentData`,
  `AttachmentDataStorageType`, `DefaultLinkManager`, `DefaultTitleContentMappingManager`, `BodyTypeUserType`, and
  the classes of `links.persistence.dao`, `pages.persistence.dao.hibernate` and `core.persistence.hibernate`, the
  attachment DAOs and `bulk.attachment.delete` classes of `pages.persistence.dao`, the DAOs of `pages.attachments`,
  `AncestorsDao`, `DefaultAncestorsDao` and `pages.templates.persistence.dao` (the separate migration off
  Confluence's internal persistence classes);
- `ConfluencePropertySetManager` and `DefaultPropertySetManager`: the separate PropertySet migration;
- the removed `ConfluenceWysiwygConverter` conversion methods: the separate wiki conversion migration;
- any other removal: report it, and name a migration only where this list gives one.
