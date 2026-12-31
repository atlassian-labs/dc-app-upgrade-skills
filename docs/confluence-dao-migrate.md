---
skill: confluence-dao-migrate
skill-sha256: 225f203ade3b
---

# Move off the Confluence persistence DAOs

Confluence 11.0.0 removes the persistence DAOs from the plugin API: `CustomContentDao`, `ContentEntityObjectDao`,
`LabelDao`, `NotificationDao`, `AttachmentDao`, `BlogPostDao`, `PageDao`, `SpacePermissionDao`,
`HibernateSpacePermissionDao`, `SpaceDao`, `UpdateAttachmentsOnFileSystemException` and the Hibernate DAO classes beside
them. The interfaces moved to `com.atlassian.confluence.internal` and `com.atlassian.confluence.impl` packages, which
Confluence does not export to plugins on 10.2.15, 11.0.0 or 11.1.0, so changing the import does not help: the app has to call
the public managers instead. This guide covers the manual migration to one jar that builds against Confluence 10.2.15
and also compiles against 11.1.0. The [last section](#use-the-skill) describes the `confluence-dao-migrate` skill.

## Is my code affected?

Your app is affected if its code, descriptors, Spring XML, POM or bnd files name one of the removed types or packages, or
look a DAO up by bean name. A quick first search:

```bash
grep -rnE --include='*.java' --include='*.kt' --include='*.xml' --include='*.bnd' \
  --exclude-dir=target --exclude-dir=.git --exclude-dir=node_modules --exclude-dir=.migration-state \
  --exclude-dir=.agents --exclude-dir=.claude --exclude-dir=.rovodev --exclude-dir=.rovo \
  -e 'com\.atlassian\.confluence\.(content\.persistence|core\.persistence|labels\.persistence\.dao|mail\.notification\.persistence|pages\.persistence\.dao|security\.persistence\.dao|spaces\.persistence\.dao)' \
  -e "[\"'](spaceDao|pageDao|blogPostDao|labelDao|notificationDao|contentEntityObjectDao|spacePermissionDao|customContentDao|hibernateAttachmentDao|hibernateFileSystemAttachmentDao|hibernateDatabaseAttachmentDao|attachmentDaoFactory)[\"']" .
```

Not every match is affected. Some of these packages keep other public types on 11.0.0 and 11.1.0, for example `CommentDao`,
`LabelSearchResult`, `HibernateContentQueryFactory`, and those need no change. The Detect section of the skill's
`SKILL.md` has the exact searches, including the full list of removed type names and a check for wildcard imports.
These searches do not look inside libraries your plugin bundles or shades.
An app class of your own that happens to be called `PageDao` is not affected.

You can skip this migration when nothing matches. Hits in `com.atlassian.confluence.content.render.xhtml.migration`
belong to the separate wiki conversion migration.

## Before you start

- The app must build against Confluence 10.2.15. The mappings were checked against the 10.2.15 and 11.0.0 APIs (in this
  guide, "both versions"), and the managers' signatures, the removed types and the bean names were re-checked against
  11.1.0. What this guide says was seen on test sites was seen on those two versions, not again on 11.1.0. Confluence
  9.x and earlier are out of scope.
- No data migration is needed. These DAOs read and write Confluence's own tables, never app-owned data.
- Decide how to handle space-permission writes. The `SpacePermissionManager` writes check that the current user may set
  the permission, and their deprecation notes point only to internal types, so do not follow them. The Java API
  `SpacePermissionService` has non-deprecated grant and remove methods on both versions; this guide has not compared its
  permission check or its behaviour with no signed-in user (scheduled jobs, event listeners, upgrade tasks).
- The compile against 11.1.0 needs JDK 25 (its classes are Java 25 class files). The 10.2.15 build keeps the JDK and
  release level your POM already uses.

## Migrate

1. **Replace the wiring.** On 10.2.15 only `CustomContentDao` was a host component. The other DAOs were reached by bean
   name. On 11.0.0 and 11.1.0 most of those names still find a bean, of an internal type your app cannot name; the file-system,
   database and factory attachment beans are gone. Inject the manager instead:

   ```java
   // Before (10.2 only)
   SpaceDao spaceDao = (SpaceDao) ContainerManager.getComponent("spaceDao");

   // After (10.2.15 and 11.1.0)
   @Inject
   public TotalResource(@ComponentImport SpaceManager spaceManager) { this.spaceManager = spaceManager; }
   ```

   | Bean name or DAO | Manager |
   |---|---|
   | `spaceDao` | `com.atlassian.confluence.spaces.SpaceManager` |
   | `pageDao`, `blogPostDao` | `com.atlassian.confluence.pages.PageManager` |
   | `contentEntityObjectDao` | `com.atlassian.confluence.core.ContentEntityManager` |
   | `customContentDao`, `@ComponentImport CustomContentDao`, `importOsgiService(CustomContentDao.class)` | `com.atlassian.confluence.content.CustomContentManager` |
   | `labelDao` | `com.atlassian.confluence.labels.LabelManager` |
   | `notificationDao` | `com.atlassian.confluence.mail.notification.NotificationManager` |
   | `spacePermissionDao` | `com.atlassian.confluence.security.SpacePermissionManager` |
   | `hibernateAttachmentDao`, `hibernateFileSystemAttachmentDao`, `hibernateDatabaseAttachmentDao` | `com.atlassian.confluence.pages.AttachmentManager` |

   - **Spring Java config** (`atlassian-plugins-osgi-javaconfig`): a `@Bean` method that returns a DAO, by
     `importOsgiService(<Dao>.class)` or a bean-name lookup, becomes `importOsgiService(<Manager>.class)`; delete it when
     the configuration already imports the manager (the DAO bean's import options, a service filter included, go with
     it). If there is no manager bean and the DAO import has a service filter, review the filter: it was written for
     the DAO service. Change the `@Bean` method parameters and constructors that took the DAO. Where another `@Bean`
     method calls the DAO's `@Bean` method, or looks the DAO up in its body, give that method a parameter of the manager
     type instead. Where a `@Bean` method parameter names the DAO bean with `@Qualifier`, point the qualifier at the
     manager bean you keep (its own qualifier, or its bean name); when you change a qualified DAO `@Bean` method into the
     manager bean, keep its name and qualifier, and give that qualifier to every other parameter that took the DAO bean. A class that a `@Bean` method creates and that looks the DAO up in its own
     code is left for review.
   - **Fields, getters and interface methods typed as the DAO** (for example a `protected` field in a base class) cannot
     stay: change their type to the manager, with every override, implementer, caller and test mock (add stubs for the
     extra lookups the new calls make). If other apps can call them (the package is exported), leave them for a redesign.
   - **Static helpers** that look a DAO up and return it, also through a private lookup method, with a private cache
     field or map, or as one generic helper that takes the DAO class: inject the manager into the classes that call the
     helper or keep a method reference to it in a field. A `private static final` field that holds a method reference on
     the helper's result becomes an instance field set in the constructor. Delete the helper and its cache. A helper that
     takes the bean name and also serves a bean that stays on 11.1.0 (such as `anyTypeDao`) stays for that bean only. A
     lookup used from other static code needs a redesign.
   - **Classes your code creates with `new`** that look a DAO up in their own code: when every `new` is in an instance
     method or constructor of a component or REST resource (or another such class) of your plugin, or in a field
     initialiser that you move into each constructor, not in static code, nothing else creates them, they have no subclass, are not `Serializable`, are not
     Spring beans, are not records, Kotlin data classes, Scala case classes or Lombok classes with generated members,
     and their package is not exported, add a constructor parameter of the manager type, pass the creator's injected
     manager, and delete the lookups (seen on test sites on both versions).
   - **Base classes that look the DAO up for their subclasses**, where each subclass passes a fixed bean name and DAO
     class to `super(..)` (`super(SpaceDao.class, "spaceDao")`) or the base class names the bean itself: when every
     subclass is a class you would migrate as above (an anonymous subclass in such a class passes the manager in its
     `new`; a test subclass passes a fake or `null` manager to `super(..)`) and the package is not exported, give the base class a constructor
     parameter of its type variable (or of the manager), let each subclass bind it to the manager
     (`extends DaoSupport<SpaceManager>`), inject the manager and pass it to `super(..)`, and delete the lookup (seen on
     test sites on both versions with names passed to `super(..)`; a name fixed in the base class was not run). A bean
     name read from configuration or built at run time needs a redesign.
   - **A Spring XML `<bean>` that makes the DAO** (your own `FactoryBean`, or a `factory-method`, given a fixed bean
     name such as `<constructor-arg value="hibernateAttachmentDao"/>`) for components that take the DAO type as a
     constructor parameter: when nothing else names the bean's id (`ref`, `depends-on`, `@Qualifier`, `getBean`, a
     `#{..}` expression, an OSGi service), delete the `<bean>` and inject the manager into those classes. Do not change the `<bean>` to make the
     manager instead: that is a second bean of the manager type beside the one you import, and the plugin is disabled
     on both versions (seen on test sites). Keep the factory class while other beans use it.
   - **`ContentEntityManager`**: `PageManager`, `CommentManager` and `CustomContentManager` extend it. In a plugin that
     imports one of them, a plain `@ComponentImport ContentEntityManager` matches two beans and the plugin is disabled on
     both versions (seen on test sites). Add `@Qualifier("contentEntityManager")` to the parameter (Java config: the
     qualifier of the `ContentEntityManager` bean you keep, when you kept a qualified DAO bean).

2. **Change the calls.** Most reads keep their name or have a close equivalent. The skill's `references/mappings.md`
   has the full table and marks what was also seen on test sites; the rest comes from the product source on both
   versions. The cases that compile but behave differently are the ones to watch:

   | DAO call | Manager call | Watch for |
   |---|---|---|
   | `customContentDao.findTotalInSpace(space.getId(), key)` | `customContentManager.findTotalInSpace(space, key)` | Objects instead of ids. For a bare id, load the object and check for null first: the manager calls `getId()` on it. Not `findAllInSpace(space).size()`, which counts every type and status. |
   | `spaceDao.findPageTotal(space)` | `spaceManager.findPageTotal(space)` | Returns `long`. Not `pageManager.getPageCount(key)`, which leaves out edit drafts of existing pages. |
   | `pageDao.getPage(space, title)` | `pageManager.getPage(space.getKey(), title)` | Takes the key. The DAO returned null for a null space; check for null first. |
   | `blogPostDao.getBlogPostDates(space)` | `pageManager.getBlogPostDates(space.getKey())` | Takes the key; check the space for null first. |
   | `notificationDao.findNotificationByUserAndSpace(user, space)` | `notificationManager.getNotificationByUserAndSpace(user, space.getKey())` | Use the `String` overload. The `(User, Space)` overload finds only watches with no content type, so it misses a blog-only space watch. |
   | `spaceDao.findSpaceKeysWithStatus(status)` | `spaceManager.getAllSpaceKeys(SpaceStatus.valueOf(status))` | Takes the enum. `valueOf` throws for an unknown or null name, as the DAO itself did; now it throws before the manager call. |
   | `spacePermissionDao.findPermissionsForUserInSpace(user, space)` | `spacePermissionManager.getPermissionsForUser(user, space)` | Direct rows only. Not `hasPermission(type, space, user)`, which is effective permission. |
   | `spacePermissionDao.save(permission)` | `spacePermissionManager.savePermission(permission)` | Adds a check that the current user may set the permission (`InsufficientPrivilegeException` otherwise; seen on test sites for a write with no signed-in user), validation, cache flushes and save events. Keep it on code paths that only space or Confluence administrators reach. If your own event listener for permission events also writes permissions, wrap each of your writes in a per-thread flag and let the listener return while the flag is set, or your writes now reach it again; a write in a listener runs as the user whose change raised the event, inside that change's transaction, so a write that user may not make also fails that change: keep listener writes in the space the event is for, or test the user's right first and skip the write (read from the Confluence source, not run). Work your admin-only request hands to your own thread runs its writes inside `AuthenticatedUserThreadLocal.asUser(<the user of that request>, ..)` (an executor worker and save and remove listeners seen on test sites on both versions; other thread forms and listeners on other permission events not run). |
   | `spacePermissionDao.remove(permission)` | `spacePermissionManager.removePermission(permission)` | Does nothing for a permission that was never saved; read it first. From source, not run. |
   | `attachmentDao.getLatestVersionsOfAttachments(page)` | `attachmentManager.getLatestVersionsOfAttachments(page)` | Not `getAllVersionsOfAttachments`, which returns every version. |
   | `labelDao.findCurrentContentForLabelAndSpace(label, key)` | `labelManager.getCurrentContentForLabelAndSpace(label, key)`, keeping only items whose `isCurrent()` is true | Includes drafts and sorts oldest first. Returns nothing for a blank key and fails for null, where the DAO searched all spaces: for such a key call `getCurrentContentForLabel(label)`. Fails for a null label, where the DAO returned an empty list: check for null first (also for `getCurrentContentForLabel`, `getSpacesWithLabel` and `getSpacesContainingContentWithLabel`). Pass a label read from storage: for a `new Label(..)` the DAO found nothing, while these manager methods look up the stored label of that name. The list cannot be changed: copy it before sorting it in place. |
   | `customContentDao.findByPluginModuleKeys(keys, request)`, `findInSpaceByPluginModuleKeys(keys, spaceId, request)` | `customContentManager.findByPluginModuleKeys(keys, request)`, `findInSpaceByPluginModuleKeys(keys, space, request)` | Returns a `PageResponse` with at most the limit, only items the current user may view, sorted by id ascending also for a reverse cursor, where the DAO returned one row more, unfiltered, in the cursor's direction. Sort a reverse page back to descending ids; use `hasMore()` instead of comparing the size with the limit, and take the next cursor from `getPrevCursor()` (reverse) or `getNextCursor()` whenever `hasMore()` is true, also when the page has no rows the user may view (the manager then takes the cursor from the rows it read; from source, not run). The filter also applies where no user is signed in (a job, listener or executor; on test sites such a job got none of the items): for such a scan of one space read `customContentManager.findAllInSpace(space)` and keep the latest versions with your module keys past your cursor, sorted by id; this loads every custom content item of the space (seen on test sites on both versions). Never set a user to get past the filter. |
   | `pageDao.getDraftChildren(page, request)` | `pageManager.getDraftChildren(page, request, Depth.ROOT)` | Returns a `PageResponse` with at most the limit, where the DAO returned one row more when there were more: use `hasMore()` instead of comparing the size with the limit, and drop the code that cut the extra row. This holds only when that test and cut come first: code that filters or reads the list before them, or uses every row, is left for review, because the manager decides `hasMore()` and cuts the list before your code sees it. The list cannot be changed: copy it before `removeIf` or `sort` (seen on test sites on both versions). |
   | `labelDao.findRecentlyUsed(n)` | `LabelUtil.extractLabelsFromLabellings(labelManager.getRecentlyUsedLabellings(n))` | Not `getRecentlyUsedLabels(n)`: it removes repeated labels, so counts per label change (seen on test sites on both versions). `LabelUtil` (`com.atlassian.confluence.util`) does what the DAO did with the same labellings. |
   | `labelDao.findGlobalLabelsByNamePrefix(prefix, request)` | `labelManager.findGlobalLabelsByNamePrefix(start, limit, prefix).getList()` | Returns at most 50 rows and no `hasMore`. Where the code needs `hasMore`, more than 50 rows or the `PageResponse` itself (for example a `PaginationBatch` for `PaginationService`), read in calls of at most 50 rows with one row past the limit and build the response with `PageResponseImpl.filteredResponse(request, rows, null)` (the skill's `references/migration.md` has the method; seen on test sites on both versions). |
   | `LabelDao.UNLIMITED`, `NO_LIMIT`, `NO_OFFSET` | the values `0`, `-1`, `-1` | The class is gone on 11.0.0 and 11.1.0, so a static import does not compile. Do not use the `LabelManager` constants of the same names: `LabelManager.NO_OFFSET` is `0`. |
   | `labelDao.findBySpace(key, namespace)`, `labelDao.findByDetails(name, namespace, owner)` | `labelManager.getLabelsByDetail(null, namespace, key, null)`, `labelManager.getLabelsByDetail(name, namespace, null, owner)` | The manager takes the space key third and the owner fourth. It runs the same DAO query (seen on test sites with no label name). Not `getLabelsInSpace(key)`, which reads only global labels. |
   | `attachmentDao.getAttachment(page, name, version)` | `version <= 0 ? null : attachmentManager.getAttachment(page, name, version)` | The manager returns the latest version for a version of 0 or less, where the DAO found none: keep the check in every caller (seen on test sites on both versions). Where the page or name can be null, first throw `IllegalArgumentException` when either is null and the version is 0 or less, as the DAO did. Not for content held as a `Comment`: the manager looks on the page or blog post that holds it, where the DAO looked on the comment. |
   | `pageDao.getTopLevelPages(space)` | `pageManager.getTopLevelPages(space)` | Sorted again by position and natural title order (`Page 2` before `Page 10`), where the DAO used the database's title order. |
   | `pageDao.getChildrenIds(page, List.of(ContentStatus.CURRENT))` | `pageManager.getChildrenIds(page)` | The DAO's own one-argument form is that call. Other status lists have no replacement. |
   | `pageDao.getPageCount(space.getKey(), List.of(ContentStatus.CURRENT))` | `(long) pageManager.getPages(space, true).size()` | Loads every current page of the space instead of counting in the database. Pass the `Space` whose key was passed. A null `space` threw at `space.getKey()`; `getPages(null, true)` returns an empty list. Other status lists have no replacement. |
   | `attachmentDao.countLatestVersionsOfAttachmentsWithAnyStatus(page)` | `attachmentManager.getLatestVersionsOfAttachmentsWithAnyStatus(page).size()` | Loads the attachments instead of counting them. `AttachmentManager.countLatestVersionsOfAttachmentsWithAnyStatus` is gone in 11.0.0 and 11.1.0. |
   | `pageDao.countCurrentPages()` | `pageManager.getPageStatistics().map(PageStatisticsDTO::getCurrentPagesCount)` | Returns an `Optional`. The like-named `PageManager.countCurrentPages()` is gone in 11.0.0 and 11.1.0. |

3. **Fix the exceptions.** `AttachmentManager.getAttachmentData` does not throw `AttachmentDataNotFoundException`; it
   returns null (seen on test sites on both versions). A Java `catch` for it no longer compiles, so turn the catch body
   into a null check:

   ```java
   // Before
   try (InputStream in = attachmentDao.getAttachmentData(att)) { return in.readAllBytes().length; }
   catch (AttachmentDataNotFoundException e) { return -1; }

   // After
   InputStream data = attachmentManager.getAttachmentData(att);
   if (data == null) { return -1; }
   try (InputStream in = data) { return in.readAllBytes().length; }
   ```

   `UpdateAttachmentsOnFileSystemException` is unchecked and gone on 11.0.0 and 11.1.0, so delete its `catch` clauses. On 10.2.15
   `PageManager` can still throw it when a page or blog post moves to another space and the attachment files on ver003
   file-system storage cannot be moved: where the `try` moves pages, decide what should happen without the catch. Do
   not catch its superclass `ConfluenceEventPropagatingException` instead: that also catches every other subclass. The
   same holds for its class literal in a list of exceptions your code matches (a retry or rollback list): where the code
   the list guards moves no pages and does not throw it itself, remove it from the list, keep the other classes, and
   delete a test that only throws it. This holds where the listed class does the check (`X.class.isInstance(e)`); a check
   written the other way round (`e.getClass().isAssignableFrom(X.class)`) also matches its superclasses, so removing it
   changes what the list matches: decide what that code should match.

4. **Clean up `Import-Package`.** Remove entries for packages that 11.0.0 and 11.1.0 no longer have:
   `com.atlassian.confluence.content.persistence` (that package only; `content.persistence.hibernate` stays), and
   `mail.notification.persistence`, `spaces.persistence.dao`, `labels.persistence.dao.hibernate`,
   `pages.persistence.dao.hibernate`, `pages.persistence.dao.bulk.attachment.delete` and
   `security.persistence.dao.hibernate.legacy` with their subpackages. If your list has no `*` entry, also add every
   package your new code uses that the list does not match yet, such as the manager's package,
   `com.atlassian.confluence.util` for `LabelUtil` or `com.atlassian.confluence.api.model.pagination` for
   `PageResponseImpl`: bnd imports only the packages an entry matches, and the build does not warn about the others.

Cases that need judgment and should not be changed mechanically:

- **No replacement on both versions**: for example `NotificationDao.findAllNotificationsBySpace`,
  `SpaceDao.performOnAll`, `AttachmentDao.getBackingStorageType`, and subclassing the Hibernate DAO base classes. Redesign
  the feature; keep app-owned data in Active Objects.
- **Space-permission writes** reached by users who are not space or Confluence administrators, or with no signed-in
  user (see "Before you start").
- **Transactions.** On 10.2.15 the DAO beans were not wrapped in a transaction proxy, except `contentEntityObjectDao`,
  whose interface is `@Transactional(readOnly = true)`; the managers are. A call made outside a transaction now runs in
  its own, read-only for the `get*`, `find*`, `count*` and `is*` methods of `PageManager` and `ContentEntityManager`
  (from source; not run).
  A call inside a product service's callback that opens a transaction, such as a `PaginationService` batch, joins that
  transaction (from source; not run).
- **Events.** Manager writes publish events and flush caches that DAO writes skipped, so your own listeners now see the
  app's writes, unless you guard them as the `savePermission` row says.
- **Writes through `ContentEntityObjectDao.save` and `AttachmentDao`**: the managers publish events and, for content,
  depend on the `SaveContext` you pass.
- **Do not follow the old javadoc** to `PageDaoInternal`, `ContentEntityObjectDaoInternal`,
  `SpacePermissionSaverInternal` or `SpacePermissionManagerInternal`: they are internal on both versions.
- **Deprecated managers.** Several manager methods are deprecated but present and public on 10.2.15, 11.0.0 and 11.1.0.
  `SpaceManager.getSpace`, `PageManager.getPage`, `ContentEntityManager.getById` and `AttachmentManager.getAttachment`
  point to the Java API services, `LabelManager.getLabelsByDetail` to `LabelService`, and
  `LabelManager.getRecentlyUsedLabellingsInSpace` to `SpaceLabelService`; two
  `LabelManager` reads point to other `LabelManager` methods;
  `CustomContentManager.findAllInSpace(Space)` has no replacement; the space-permission writes point to internal types
  only. Moving off them is a separate step.

## Verify

```bash
mvn -B clean package -DskipTests -Dconfluence.version=11.1.0   # on JDK 25: compiles against 11.1.0
mvn -B clean package -Dconfluence.version=10.2.15              # last, with tests: the jar to install
JAR=target/<artifactId>-<version>.jar                          # the plugin jar, not -sources or -tests
unzip -p "$JAR" META-INF/MANIFEST.MF | tr -d '\r' | sed -e ':a' -e '$!N;s/\n //;ta' -e 'P;D' \
  | grep '^Import-Package' | tr ',' '\n' > imports.txt        # must not be empty
grep -E 'com\.atlassian\.confluence\.(content\.persistence([;"]|$)|(mail\.notification\.persistence|spaces\.persistence\.dao|labels\.persistence\.dao\.hibernate|pages\.persistence\.dao\.hibernate|pages\.persistence\.dao\.bulk\.attachment\.delete|security\.persistence\.dao\.hibernate\.legacy)([.;"]|$))' imports.txt
                                                               # no output
```

A passing result: the 11.1.0 compile succeeds or fails only for reasons outside this migration, the 10.2.15 build
succeeds, the search in "Is my code affected?" finds only types that remain on 11.1.0, `imports.txt` has the
`Import-Package` header and the last search prints nothing, and, if your list has no `*` entry, `imports.txt` names
every package your new code uses. The `-Dconfluence.version` switch works only when your POM
takes the version from that property; `mvn dependency:list` with the same flag shows which
`com.atlassian.confluence:confluence` version was used.

A build is not evidence of runtime behaviour. Install the 10.2.15-built jar on Confluence 10.2.15 and 11.1.0 and check
that the plugin is enabled, that the features that used the DAOs return the same results, that calls made outside a
transaction still behave, and that your listeners cope with events for the app's own writes.

## Troubleshooting

| Symptom | Cause or fix |
|---|---|
| `cannot find symbol` for a DAO type when compiling against 11.1.0 | A use is left. Search again, including wildcard imports of `pages.persistence.dao.*`, `labels.persistence.dao.*` and `security.persistence.dao.*`. |
| `exception AttachmentDataNotFoundException is never thrown` | The catch around `getAttachmentData` must become a null check (Migrate, step 3). |
| `incompatible types: possible lossy conversion from long to int` after `findPageTotal` | The manager returns `long`. Widen the variable, or wrap the call in `Math.toIntExact(..)` where it must stay `int`. |
| `InsufficientPrivilegeException` from a space-permission write | The manager checks that the current user may set the permission. Keep the call on administrator-only paths (Before you start). |
| `class file has wrong version 69.0, should be 65.0` when compiling against 11.1.0 | The build ran on JDK 21. Compile against 11.1.0 on JDK 25; the code needs no change. |
| Plugin disabled, `expected single matching bean but found 2: contentEntityManager,pageManager` | Add `@Qualifier("contentEntityManager")` to the `ContentEntityManager` parameter (Migrate, step 1). |
| `UnsupportedOperationException` from `sort` or `removeIf` on a manager result | The list the manager returned cannot be changed (for example `PageResponse.getResults()`); copy it with `new ArrayList<>(..)` first. |
| A blog-only space watch is no longer found | The `(User, Space)` overload of `getNotificationByUserAndSpace` was used; use the `String` overload. |

## Use the skill

Ask your agent to migrate the app off the Confluence persistence DAOs, or to prepare it for Confluence 11; the
`confluence-dao-migrate` skill is selected when the code names one of the removed types or packages or looks a DAO up by
bean name.

`migrate-dc-app` runs this migration first, before `java-25-readiness`. The skill builds the app against 10.2.15 before
and after its edits, on the JDK and release level the POM already uses, and only compiles it against 11.1.0, so the
10.2.15 build is the one jar for both versions; run it before any migration that raises the bytecode target or compiles
against Confluence 11. It wires managers in either the Spring Scanner or the `<component-import>` style, so it does not
need `transformerless-plugin-conversion` first: a `<component-import>` it adds is converted when that migration runs.

The skill searches code, descriptors, Spring XML, POMs and bnd files with fixed patterns, gives every use a row in its
mapping table, and marks it mechanical, guided or report-only. It never waits for an answer: a guided row has one
recommended option that it applies only when the row's precondition holds (for example, a space-permission write only
on a code path that only space or Confluence administrators reach, from your listener for permission events, or on your thread for such a path), and it lists each one for review. When there is something to change, it
builds the app against 10.2.15 first and edits nothing if that fails. It rewrites the calls, injects the managers in
the way the app already gets host components, fixes the two exception cases, cleans `Import-Package`, then compiles
against 11.1.0 where the POM allows, builds against 10.2.15 last, searches again, and checks that jar's manifest and
the diff. It writes `report.md` (default `.migration-state/evidence/confluence-dao-migrate/<module>/`) with one status:
`MIGRATED`, `MIGRATED_NEEDS_REVIEW`, `REPORT_ONLY`, `NOT_AFFECTED` or `BLOCKED`, and lists every deprecated method it
used. When a caller such as `migrate-dc-app` collects the result in report arrays, each call the skill left, each class
that still refers to a removed type, each item that belongs to another migration and each check it left to the caller
or to you (the 11.1.0 compile when it could not run, the install) is a skipped candidate with its file, line and
reason. Blockers hold only what stopped the run or a check it needs, such as a failed build. A run that left calls
still ends `REPORT_ONLY` (or `BLOCKED`), never `MIGRATED`.

It deliberately leaves to you: calls with no replacement on both versions, space-permission writes that
non-administrators, jobs or upgrade tasks can reach, content and attachment writes, calls whose new return type would change a field or
a method signature (paging code inside the app that carries a custom content page is the exception), and any install on
a running Confluence. It never uses internal types. Its reply starts with one outcome sentence, the same as the report's
`Outcome:` line, for example
`Outcome: MIGRATED; this skill's build against 10.2.15 PASS; this skill's compile against 11.1.0 PASS; no jar was run on a Confluence site.`
Then come the report path, what it changed, the recommended options and what behaves differently,
the deprecated targets, what it left or was blocked on, the behaviour to review, what belongs to another migration,
what it built, compiled, tested and scanned, and the findings of checks you ran (not their sentences about what a jar
does); it says nothing about what a jar does on a Confluence version, because it runs none.
