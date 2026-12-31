---
skill: jira12-api-migrate
skill-sha256: 5e22cc9b11a7
---

# Find and fix Jira 12 API changes in your app

Jira 12 removes or replaces constructors, methods, fields and classes that
apps could use on Jira 11 and that no library migration explains. An
[inventory](../skills/jira12-api-migrate/references/api-inventory.tsv) lists a
selection of them. This page explains how to find your uses of them without
moving to the Jira 12 SDK first, how to fix what you find, and in detail how to
migrate classes that extend a Jira class whose constructor was replaced. The
last section explains the corresponding skill.

## Is my code affected?

Take `api-inventory.tsv` from the skill's `references` directory, list its Jira
classes, their packages and the changed instance methods, and search your app
for them:

```bash
tail -n +2 api-inventory.tsv | cut -f4,11 | tr '\t ' '\n\n' | sed -e 's/[$].*//' -e '/^$/d' -e p -e 's/[.][^.]*$/.*/' | sort -u > jira12-api-names.txt
printf '%s(\n' indexField optimize getIndexName recoverIndexFromBackup safeRecoverIndexFromBackup toOption isPreview canChangeOwner >> jira12-api-names.txt
grep -rnFf jira12-api-names.txt --exclude-dir=target --include='*.java' --include='*.kt' --include='*.groovy' --include='*.scala' --include='*.xml' --include='*.vm' .
```

A hit is a candidate. The inventory row of that class says which member changed
(`kind`, `member`, `change`) and what to do (`hint`); your code is affected when
it uses that member. A class name in `atlassian-plugin.xml`, Spring XML, a
template or a reflective lookup counts; comments and plain strings do not.

A hit on `package.*` is a wildcard import: check that file for the package's
listed classes. A hit on a method name is a call in a file that may name no
listed class, such as `indexField` in a subclass of your own indexer base class:
check which type the call is made on. Look separately at `Import-Package`
instructions, because a package that lost all its classes, such as
`com.atlassian.jira.board`, cannot be imported on Jira 12. A library you embed
can use these members too: search its class files for the same names written
with `/`. You need a version of that library built for Jira 12.

Two classes need a closer look. A hit on `JiraUrl` matters where your code
creates a `JiraUrl` object or calls a member on one; code that calls only the
static `constructBaseUrl` or `extractActionFromURL` is not affected. A hit on
`PagerFilter` matters only where a call that takes a typed list or collection
follows `PagerFilter.getUnlimitedFilter()` directly or is made on a `var`
variable that holds its result, where such a variable is passed on, returned or
assigned as a typed filter such as `PagerFilter<Issue>`, or where the result is
cast to one, and only for your build against the Jira 12 SDK: the built app
keeps working.

You can skip this migration when the search of your whole app finds no use of a
listed member. An empty result for part of the app proves nothing.

The inventory covers a selection of changes, not every changed member. Jira API
that changed because a library changed belongs to the migration of that library
(Joda-Time, Commons Collections, Jackson, HttpClient, Lucene); for Lucene that
includes Jira's query mappers, comparators, collectors and other classes built
on Lucene types. Packages that Jira 12 still ships but no longer exports to apps
are not in the inventory either. What the inventory does list is in scope here,
whatever its class is built on. `JiraUrl` is such a class: it lost its
HttpClient 3 supertype, and code can use it without naming an HttpClient type.

## Before you start

- The signatures were read from the class files of Jira 11.3.7 and Jira 12.0.0.
  For another Jira 12 release, check the members you use against its own class
  files.
- Rows with the route `both-sdks` have a replacement that already exists in
  Jira 11. You can fix them today, before you build against Jira 12.
- Rows with the route `target-sdk-only` are the replaced constructors. The fixed
  class compiles only against the Jira 12 SDK, with `jira-api` and `jira-core`
  on the same version, and needs a JDK 25 compiler. The result runs on Jira 12
  and later, not on Jira 11.
- Rows with the route `no-replacement` need a decision about your feature, not a
  code substitution.

## Migrate

### Custom field indexers

`BaseCustomFieldIndexer` keeps one constructor in Jira 12, the one that takes a
`com.atlassian.jira.search.Field`. The four that take a `KeywordField`,
`DoubleField`, `LongField` or `DateTimeField` are gone, and so is the protected
`indexField` helper. Both fixes compile against Jira 11 and Jira 12, so you can
make them today and ship one binary.

Cast the typed field in your `super(...)` call:

```java
// Before: compiled against Jira 11 this calls the typed constructor
super(fieldVisibilityManager, customField, keywordField);
// After: calls the retained constructor on both versions
super(fieldVisibilityManager, customField, (Field) keywordField);
```

If you already build against the Jira 12 SDK, the unchanged call compiles and
picks the retained constructor. A binary built against Jira 11 without the cast
still fails on Jira 12 with `NoSuchMethodError`.

Replace the removed helper with what it did:

```java
// Before
indexField(collector, value, issue);
// After
if (value != null && !value.isBlank() && isFieldVisibleAndInScope(issue)) {
    collector.add(field.name(), value);
}
```

### Crowd event listeners

Jira 12 no longer ships `UserDeletedEvent`, `GroupMembershipCreatedEvent` and
`GroupMembershipDeletedEvent` under `com.atlassian.crowd.event`. It publishes
only `UsersDeletedEvent`, `GroupMembershipsCreatedEvent` and
`GroupMembershipsDeletedEvent`, which carry a collection of names. Jira 11
publishes both kinds for every change except the automatic ones described below,
so you can make this fix today and ship one binary.

A listener with a handler for a removed event loses more than that event. Jira
reads all handler methods when the listener is registered, so the registration
fails with `NoClassDefFoundError` and none of that listener's handlers runs,
including those for other events. If the listener is a Spring bean, the bean is
not created, and the Spring context that holds it fails to start with a bean
creation error caused by that `NoClassDefFoundError`.

Move each handler to the plural event and run its body once per name:

```java
// Before
@EventListener
public void onUserDeleted(UserDeletedEvent event) {
    cleanUp(event.getUsername());
}
// After
@EventListener
public void onUsersDeleted(UsersDeletedEvent event) {
    for (String username : event.getUsernames()) {
        cleanUp(username);
    }
}
```

The membership events have `getEntityNames()` in place of `getEntityName()`;
`getGroupName()` and `getMembershipType()` are unchanged. Remove the old
handler. On Jira 11 both events arrive, so keeping both would handle each change
twice.

A membership listener needs a second handler. When Crowd changes a membership
itself during delegated authentication, it publishes
`AutoGroupMembershipCreatedEvent` or `AutoGroupMembershipDeletedEvent` and no
plural event. On Jira 11 these extended the singular events, so your old handler
received them. On Jira 12 they extend `DirectoryEvent`, and a listener moved only
to the plural event misses them without any error:

```java
@EventListener
public void onMembershipsCreated(GroupMembershipsCreatedEvent event) {
    for (String memberName : event.getEntityNames()) {
        memberAdded(event.getGroupName(), memberName);
    }
}

@EventListener
public void onAutomaticMembershipCreated(AutoGroupMembershipCreatedEvent event) {
    memberAdded(event.getGroupName(), event.getEntityName());
}
```

Skip the second handler only if your old handler deliberately ignored automatic
events. If your listener already had its own handler for an automatic event,
that event ran both handlers on Jira 11; make the automatic handler do the work
of both.

### `JiraUrl` objects

On Jira 11 `com.atlassian.jira.util.http.JiraUrl` extends `HttpURL` of Commons
HttpClient 3. Jira 12 does not ship that library: `JiraUrl` extends no class
there, has no constructor you can call and keeps only its static
`constructBaseUrl` and `extractActionFromURL`. Code that creates a `JiraUrl`
fails on Jira 12 with `NoSuchMethodError`, even when the class names no
HttpClient type. `java.net.URI` reads a URL and Jira's
`com.atlassian.jira.util.UrlBuilder` builds one. Both exist in Jira 11 and
Jira 12, so you can make this fix today and ship one binary.

Read the parts of a URL with `java.net.URI`:

```java
// Before
JiraUrl link = new JiraUrl(url);
return link.getHost() + ":" + link.getPort() + link.getPath() + "?" + link.getQuery();
// After
URI link = new URI(url);
int port = link.getPort() == -1 ? 80 : link.getPort();
return link.getHost() + ":" + port + link.getRawPath() + "?" + link.getRawQuery();
```

| `JiraUrl` | `java.net.URI` | Difference |
|---|---|---|
| `new JiraUrl(text)` | `new URI(text)` | `JiraUrl` accepted unescaped text, such as a space or the `{` and `^` that Jira lets through in the query of a request URL, and threw `URIException` for `null` and for every scheme but `http`, `https` included. `URI` accepts any scheme and rejects such text with `URISyntaxException` and `null` with `NullPointerException`; its constructors that take the parts separately escape them, but turn every `%` into `%25`. |
| `getHost()` | `getHost()` | `URI` returns `null` for a host name it does not accept, such as one with an underscore. |
| `getPort()` | `getPort()` | `JiraUrl` returned 80 where the text names no port; `URI` returns -1. |
| `getPath()` | `getRawPath()` | Both return the path as written; `URI.getPath()` decodes escapes. For a URL with a host and no path `JiraUrl` returned `/` and `URI` returns an empty string. |
| `getQuery()` | `getRawQuery()` | Both return the query as written; `URI.getQuery()` decodes escapes. `JiraUrl` turned `+` into a space and returned `null` for an empty query (`/p?`), where `URI` returns an empty string. Both return `null` for a URL without a `?`. |
| `toString()` | `toString()` | `JiraUrl` escaped its text again (`%` became `%25`), wrote the scheme in lower case and left out user info, a fragment and an empty query or port; `URI` returns the text as written. |

Outside these cases both forms return the same strings for a well-formed `http`
URL. Keep the old result where the URLs your app handles need it.

Add query parameters with `UrlBuilder`:

```java
// Before
JiraUrl link = new JiraUrl(baseUrl + "/issues/");
link.setQuery(List.of(new NameValuePair("jql", jql)));
return link.toString();
// After
return new UrlBuilder(baseUrl + "/issues/").addParameter("jql", jql).asUrlString();
```

`setQuery` replaced the query; `UrlBuilder` appends to one that its base text
already has. It neither checks nor escapes the base text, and parameters added
to a base with a fragment land after the fragment: pass the URL without query
and fragment where the old query must go. A form decoder then reads the same
names and values from both, but `addParameter` writes a space as `+` where
`setQuery` wrote `%20`, and it percent-encodes `!`, `~`, `'`, `(` and `)`.
`setQuery` encoded in UTF-8; `new UrlBuilder(base)` uses the encoding Jira is
configured with, and `new UrlBuilder(base, "UTF-8", false)` names it.

Replace `URIException` in a `throws` clause or a `catch` block with
`URISyntaxException`, which `new URI(text)` throws. Unlike `URIException` it is
not an `IOException`, so a `catch (IOException e)` no longer covers the
constructor.

These uses need your judgment and should not be changed mechanically: another
inherited member (`getURI()`, `getScheme()`, `getFragment()`, a setter), a class
of yours that extends `JiraUrl`, and a `JiraUrl` that you pass to HttpClient 3,
which belongs to your HttpClient migration.

### Other changes with a replacement in both versions

| You use | Use instead |
|---|---|
| `Analyzer.DEFAULT_EXACT` | `Analyzer.EXACT` |
| `IndexRecoveryManager.recoverIndexFromBackup(File, TaskProgressSink)`, `safeRecoverIndexFromBackup(File, TaskProgressSink)` | `recoverIndexFromBackup(IndexRecoveryParams)`. Build the parameters with `isSafeRecovery(false)` for the first or `isSafeRecovery(true)` for the second, and `shouldSynchronizeInCluster(false)` for both, as Jira 11 did; both flags default to `true` |
| The `DocumentIssueImpl` constructor that takes a `com.atlassian.jira.search.Document` and no `IssueFieldsLoadMetricsCollector` | The constructor with the same arguments followed by an `IssueFieldsLoadMetricsCollector`; Jira 11 passed `new NoOpIssueFieldsLoadMetricsCollector()`. The constructors that take a Lucene `Document` belong to the Lucene migration |
| `DatabaseType.MY_SQL8` | `isMySQLCompatible()`, `getTypeName()` or `forDatabaseTypeName(String)` |
| `Jackson3JaxbJsonMarshaller` | `JaxbJsonMarshaller.marshal` |
| `ClusterManager.ALL_NODES`, `ANY_NODE` | The same constants on `MessageHandlerService` |
| `ChangeSharedDashboardOwner.canChangeOwner()` | `!hasAnyErrors()` |
| `BoardWorkflowService` | `WorkflowSchemeManager`, `WorkflowManager`, `SearchService` and `ProjectManager`, the services it was built on; no single class replaces it |
| UPM `Either` projections' `toOption()` | `Either.fold`, `isLeft()` or `isRight()` |
| UPM `I18nMessageParams.build(String, Serializable...)` | The `I18nMessageParams(String, Serializable[])` constructor, which takes the parameters as an array |
| `PagerFilter.getUnlimitedFilter()` directly followed by a call that takes a typed list or collection, such as `.getCurrentPage(issues)` | A `PagerFilter<Issue>` variable that holds the filter, or `PagerFilter.<Issue>getUnlimitedFilter()`. The method became generic, which changes nothing for a built app; only the build against the Jira 12 SDK fails |

### Changes without a replacement

Boards in Jira core (the rest of `com.atlassian.jira.board` and its QueryDSL
classes; unrelated to Jira Software boards), the index `optimize` operations,
the index tuning constants of `APKeys.JiraIndexConfiguration`,
`EntityIndexExtractor.Context.getIndexName()`, `CompositeKeyCache`,
`ExecutionTimeHelper`, the preview members of `EditAnnouncementBanner` and
`MimeUtils` of the importers plugin are gone. Decide what your feature does
without them. Do not replace `optimize` with a reindex.

The plugin framework's module descriptor classes in
`com.atlassian.plugin.osgi.factory.descriptor` are gone too. The `component`,
`component-import` and `module-type` declarations in your own
`atlassian-plugin.xml` are a different migration, the
[transformerless plugin conversion](transformerless-plugin-conversion.md).

### Replaced constructors

The inventory lists nineteen Jira classes, mostly web actions, whose only
constructor was replaced. A class of yours that extends one of them, or
constructs it, fails with `NoSuchMethodError` the first time it is created on
Jira 12, or with `IllegalAccessError` where the Jira class is
`ViewDefaultProjectRoleActors`.

1. Set the owning module's Jira SDK to the target version and check the
   effective POM. Changing only the Jira version you test on does not change
   what the code compiles against. Fix the module's other findings from this
   page in the same change: a `JiraUrl` object, a singular Crowd event, an
   `indexField` call and the chained `PagerFilter` call no longer compile
   against the Jira 12 SDK.
2. Add the new parameter to your class's constructor and pass the arguments to
   `super(...)` in the order of the Jira 12 signature.

   | Change | Classes |
   |---|---|
   | Adds a trailing `PageBuilderService` | `EditCustomFieldOptions`, `IntegrityCheckerAction`, `ViewListeners`, `AddIssueSecurity`, `SendBulkMail`, `AddNotification`, `AddPermission`, `EditUserProjectRoles`, `ViewDefaultProjectRoleActors`, `EditNestedGroups`, `FilterPickerPopup`, `IssuePicker` |
   | No-argument constructor becomes `(PageBuilderService)` | `GroupPickerBrowser` |
   | Inserts `ProjectManager` as the fifth parameter; `PageBuilderService` replaces `JiraWebResourceManager` | `UserPickerBrowser` |
   | Inserts `ProjectManager` as the fourth parameter | `UserPickerFilter` |
   | Inserts `WatcherService` as the second parameter | `ManageWatchers` |
   | `WatcherService` replaces `WatcherManager` | `VoteOrWatchIssue` |
   | Adds a trailing `NonceService` | `CommentTabPanel` |
   | Adds a trailing `ApplicationProperties` (Jira's, not SAL's) | `URLCFType` |

3. Make the new service available the same way as your existing constructor
   arguments. If your app declares its host imports explicitly, add the new
   service there.
4. Remove a parameter from your own class only where Jira removed it and your
   class no longer uses it.

```java
// Jira 11: a subclass of EditCustomFieldOptions
super(issueManager, reindexMessageManager, managedConfigurationItemService);
// Jira 12: the subclass's own constructor also takes a PageBuilderService
super(issueManager, reindexMessageManager, managedConfigurationItemService, pageBuilderService);
```

Where the new parameter is not the last one, rewrite the whole argument list:

```java
// Jira 11
super(emailFormatter, fieldConfigManager, groupManager, permissionManager, userFilterManager,
        userSearchService, jiraWebResourceManager, applicationProperties);
// Jira 12
super(emailFormatter, fieldConfigManager, groupManager, permissionManager, projectManager,
        userFilterManager, userSearchService, pageBuilderService, applicationProperties);
```

These cases need judgment and should not be changed mechanically:

- Do not pass `null` for a new service and do not write a stand-in for it.
- `ManageWatchers`: seven methods no longer declare `GenericEntityException`.
  Remove the clause from your overrides and adjust `catch` blocks that the
  compiler now rejects.
- `CommentTabPanel`: `NonceService` comes from an `internal` package. Confirm
  that your target offers it to apps before you extend the class on Jira 12.
- If you cannot move the owning module to the Jira 12 SDK yet, leave the class
  as it is. Reflection, or deleting the subclass, hides the problem instead of
  fixing it.

## Verify

1. Repeat the search. The removed Crowd events and the method calls you fixed
   must no longer appear, except `recoverIndexFromBackup`, whose replacement
   keeps the name. A fixed indexer or action still appears, because it still
   names the Jira class, and so does an automatic membership event. For an
   indexer, rebuild and check the compiled class: `javap -c -p` must show the
   `invokespecial` of `BaseCustomFieldIndexer.<init>` ending with
   `Lcom/atlassian/jira/search/Field;)V` and no call of `indexField`.
2. For `JiraUrl`, rebuild and check the compiled class. The command must print
   nothing, or only calls of the two static methods and HttpClient 3 uses that
   belong to your HttpClient migration:

   ```bash
   javap -c -p -classpath target/classes your.app.YourClass | grep -E 'util.http.JiraUrl|commons.httpclient'
   ```

   Then compare what the changed code returns with what it returned on Jira 11,
   for the kinds of URL your app handles. A class that calls only the static
   methods still appears in the search.
3. For a replaced constructor, clean-build the owning module against the Jira 12
   SDK and check the compiled call. The `invokespecial` of the Jira class's
   `<init>` must show the Jira 12 parameter list:

   ```bash
   javap -c -p -classpath target/classes your.app.YourAction | grep invokespecial | tr ';' '\n'
   ```

4. Install the app on your exact Jira 12 version and exercise each affected
   feature: open the action or picker, trigger the event, run the indexer, use
   the feature that reads or builds the URL.

A successful build against the Jira 11 SDK or an empty search is not evidence
that the feature works on Jira 12.

## Troubleshooting

| Symptom | Cause or fix |
|---|---|
| `NoSuchMethodError` naming `<init>` of a Jira class, or `IllegalAccessError` naming `AbstractRoleActors.<init>` | The class was compiled against Jira 11. For `BaseCustomFieldIndexer` and `DocumentIssueImpl`, use the constructor that exists in both versions, as shown under Migrate. For a replaced constructor, rebuild the owning module against the Jira 12 SDK with the new constructor. `JiraUrl` has no constructor on Jira 12: replace the object, as shown under Migrate. |
| `NoClassDefFoundError` naming an `org.apache.commons.httpclient` class in code that uses `JiraUrl` | Jira 12 does not ship HttpClient 3, so the `URIException` or `NameValuePair` around a `JiraUrl` object is gone too. Replace the object and those types, as shown under Migrate. Bundling HttpClient 3 does not bring the `JiraUrl` constructor back. |
| `NoSuchMethodError`, `NoSuchFieldError` or `NoClassDefFoundError` naming another Jira member | Look the class up in the inventory; its row carries the replacement, if there is one. If the class is not listed, the change is outside the inventory's selection: it may belong to a library's migration (the class extends or uses a library type) or to a package that Jira 12 no longer exports to apps. Compare the member in both versions with `javap`. |
| The built app runs, but the build against Jira 12 fails on a constant | Constants are copied into the app at compile time, so the old binary keeps working. The inventory row of the constant carries the replacement, if there is one. |
| `NoClassDefFoundError` naming a Crowd event, also as the cause of a bean creation error, and none of a listener's handlers runs | The listener has a handler for a removed singular event. Move it to the plural event; the whole listener registers again. |
| A listener moved to a plural Crowd event no longer sees automatic group membership changes | The `AutoGroupMembership*` events no longer extend a membership event. Add a handler for them. |
| Compile error: constructor cannot be applied to given types, or for `VoteOrWatchIssue` incompatible types between `WatcherManager` and `WatcherService` | The module compiles against one SDK and the source is written for the other. Check the effective Jira SDK version of that module. For `JiraUrl` no source fits the Jira 12 SDK: replace the object. |
| Compile error against the Jira 12 SDK: `incompatible types: List<Issue> cannot be converted to List<Object>` or `PagerFilter<Object> cannot be converted to PagerFilter<Issue>` | A call directly follows `PagerFilter.getUnlimitedFilter()`, which became generic, or its result is cast or held in a `var` variable. Name the element type, as shown under Migrate, and remove the cast. |
| Compile error on a subclass of `GroupPickerBrowser` that has no constructor | The implicit `super()` no longer exists. Add a constructor that takes `PageBuilderService`. |
| The build cannot read Jira class files | Jira 12 class files need JDK 25. |
| The build passes but an action fails when it is first opened | The new service is not available to your plugin. Declare it with your other host imports. |

## Use the skill

Ask your agent to run `jira12-api-migrate` on your app and name the Jira version
you are moving to.

The skill searches your source, descriptors and templates for the classes and
methods of its inventory and checks each hit against the changed member. For
each replaced constructor it resolves the constructor your class invokes, notes
how the object is created and where its arguments come from, and reads the
owning module's effective POM for the Jira SDK and Java level. For each
`JiraUrl` object it notes the members used and where the text of the URL comes
from. It writes what it found to
`.migration-state/evidence/jira12-api/discovery.md` unless you give it another
location, and it stops there when you ask for an assessment only.

It repairs custom field indexers, Crowd listeners and `JiraUrl` objects where
the code lives, without changing your build, as described under Migrate. When
the build change is allowed, it moves the module that owns a replaced
constructor call to the target SDK, rewrites each constructor from the exact
signature and wires the new services. In that module it also repairs the chained
`PagerFilter` call, which no longer compiles there. It then clean-builds, checks
the compiled descriptors and records the result in `verification.md` next to the
discovery notes.

It deliberately leaves these to you: every other finding, which it reports with
its repair, where one exists, but does not edit; runtime checks on Jira 12 that
it could not run, which it records as deferred; classes in a module whose SDK
you do not allow it to change, or that would not compile against the Jira 12 SDK
because of a finding it does not edit (reported as skipped, not repaired);
embedded libraries that need their own Jira 12 build; uses of a `JiraUrl` object
that the table under Migrate does not cover, and a `JiraUrl` created from text
that comes from a request, or where your code or its tests show that the text
can hold unescaped characters or be `null`, or that `URIException` rejected
other schemes, which it reports for review; and the decision about
`CommentTabPanel`.
