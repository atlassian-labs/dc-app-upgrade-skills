# Migrate indexers, Crowd listeners, JiraUrl objects and replaced constructors

Use [api-inventory.tsv](api-inventory.tsv) for the exact signatures and
[api-mapping.md](api-mapping.md) for the new types. The TSV's rows are long, and
a few cells alone exceed 500 characters: select the columns you need and print
one parameter per line (`cut -f7,8 | tr '\t;' '\n\n'`) instead of printing whole
rows. Work on one resolved class at a time.

## Custom field indexers

`BaseCustomFieldIndexer` keeps one constructor in Jira 12,
`(FieldVisibilityManager, CustomField, com.atlassian.jira.search.Field)`, and
loses the four that take a `KeywordField`, `DoubleField`, `LongField` or
`DateTimeField` and the protected `indexField` helper. Both repairs compile
against the Jira 11 and the Jira 12 SDK. Make them in the module that owns the
class and leave its SDK property alone.

1. In each `super(...)` call that passes a typed field, cast that argument to
   `com.atlassian.jira.search.Field`. Keep the app class's own constructor
   signature, so its callers do not change.

   ```java
   // Before: compiled against Jira 11 this binds to the typed constructor
   super(fieldVisibilityManager, customField, keywordField);
   // After: binds to the retained constructor on both SDKs
   super(fieldVisibilityManager, customField, (Field) keywordField);
   ```

   The cast is what selects the retained constructor while the module compiles
   against a Jira 11 SDK, where all five overloads exist. Against a Jira 12 SDK
   the unchanged call already resolves to it, but a binary built against Jira 11
   without the cast still fails on Jira 12 with `NoSuchMethodError`.
2. Replace each call to `indexField(collector, value, issue)` with what the
   helper did on the baseline:

   ```java
   // Before
   indexField(collector, value, issue);
   // After
   if (value != null && !value.isBlank() && isFieldVisibleAndInScope(issue)) {
       collector.add(field.name(), value);
   }
   ```

   `field` is the protected field of `BaseCustomFieldIndexer`; write `this.field`
   where a local name shadows it. Keep `field.name()` as the first argument of
   `collector.add`: the helper passed it. `field` is a
   `com.atlassian.jira.search.Field`, which declares `name()` and no `getName()`
   or `getId()`. The custom field's id (`getCustomField().getId()`, the
   indexer's own `getId()`) equals `field.name()` only where that `Field` was
   built with the id as its name. Evaluate the value expression once. A call
   made through the app's own subclass of an indexer is the same call. Leave
   numeric and date handling as it is.
3. Verify: `javap -c -p` on the class shows the `invokespecial` of
   `BaseCustomFieldIndexer.<init>` with `Lcom/atlassian/jira/search/Field;` as
   its last parameter and no call of `indexField`.

## Crowd event listeners

Jira 12 no longer ships three Crowd events and publishes only their plural
counterparts. Jira 11 has the plural events too and publishes them for every
change except the automatic ones of step 3, so the repair compiles against the
Jira 11 SDK and runs on both versions. The plural events live in the
same artifact as the removed ones (`crowd-events`). Make the repair in the module
that owns the class and leave its SDK property and dependencies alone.

| Removed | Listen to | Names |
|---|---|---|
| `com.atlassian.crowd.event.user.UserDeletedEvent` | `com.atlassian.crowd.event.user.UsersDeletedEvent` | `getUsernames()` for `getUsername()` |
| `com.atlassian.crowd.event.group.GroupMembershipCreatedEvent` | `com.atlassian.crowd.event.group.GroupMembershipsCreatedEvent` | `getEntityNames()` for `getEntityName()` |
| `com.atlassian.crowd.event.group.GroupMembershipDeletedEvent` | `com.atlassian.crowd.event.group.GroupMembershipsDeletedEvent` | `getEntityNames()` for `getEntityName()` |

`getGroupName()`, `getMembershipType()`, `getDirectory()`, `getDirectoryId()`,
`getSource()` and `getTimestamp()` are unchanged.

1. Change the handler's parameter to the plural event and run the old handler
   body once per name. Keep the app's own callbacks and their arguments.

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

   A bulk change arrives as one plural event with several names, where the
   baseline sent one singular event per name. Keep everything the old handler
   did inside the loop; batching it is the owner's decision.
2. Do not keep the singular handler beside the new one. On the target its
   parameter type cannot be loaded, so registering the listener fails with
   `NoClassDefFoundError` and none of its handlers runs. On the baseline both
   events are published, so both handlers would run for one change.
3. For a group membership handler, add a second handler for the automatic event,
   `AutoGroupMembershipCreatedEvent` or `AutoGroupMembershipDeletedEvent`, that
   runs the same logic with `getEntityName()`.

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

   Crowd publishes the automatic events when it changes a membership itself
   during delegated authentication, and no plural event for that change. On the
   baseline they extended the singular events, so the old handler received them.
   On the target they extend `DirectoryEvent`. Without the second handler the
   listener builds, registers and silently misses those changes. Two exceptions:
   - The old handler skipped automatic events, for example with an `instanceof`
     check that returns early: add no handler and remove the dead check.
   - The class already has its own handler for the automatic event: on the
     baseline an automatic change ran both handlers, so make that handler also
     do what the singular one did.
4. Replace other uses the same way. An `instanceof` or cast inside a handler of
   a broader type (`DirectoryEvent`, `Object`) becomes a branch for the plural
   event that loops over the names, plus a branch for the automatic event where
   step 3 applies. A class literal in a list of handled event types becomes the
   plural class, plus the automatic class under the same rule. A test that
   constructs a removed event constructs the plural one with a one-element list:
   `new UsersDeletedEvent(source, directory, List.of(username))` or
   `new GroupMembershipsCreatedEvent(source, directory, List.of(entityName), groupName, membershipType)`.
5. Verify: rebuild; the class no longer names a removed event and `javap -p`
   shows every handler taking a plural or an automatic event. On the exact Jira
   target, delete a test user and change a test group membership and confirm the
   app reacted once per name. If runtime checks belong to the caller, record
   them as deferred to that owner.

## JiraUrl objects

In Jira 12 `com.atlassian.jira.util.http.JiraUrl` no longer extends
`org.apache.commons.httpclient.HttpURL` and has no constructor an app can call.
Only its static `constructBaseUrl` and `extractActionFromURL` remain, and a
class that calls only those needs no change. A binary built against Jira 11
that creates a `JiraUrl` fails on Jira 12 with `NoSuchMethodError` at that call,
or with `NoClassDefFoundError` where the code reaches an HttpClient 3 class
first, such as `URIException` in a `catch` block. The repair uses
`java.net.URI` and `com.atlassian.jira.util.UrlBuilder`, which exist on both
versions, so it compiles against the Jira 11 and the Jira 12 SDK. Make it in
the module that owns the class and leave its SDK property alone. In a module
that is compiled against the Jira 12 SDK, the one that the constructor
migration below moves there included, the legacy form no longer compiles:
repair it in the same pass. The member table and the differences in behavior
are in [api-mapping.md](api-mapping.md#jiraurl).

1. Where the code reads parts of a URL, parse the text with `new URI(text)` and
   replace each accessor as its row of the table says.

   ```java
   // Before
   JiraUrl link = new JiraUrl(url);
   return link.getHost() + ":" + link.getPort() + link.getPath() + "?" + link.getQuery();
   // After
   URI link = new URI(url);
   int port = link.getPort() == -1 ? 80 : link.getPort();
   return link.getHost() + ":" + port + link.getRawPath() + "?" + link.getRawQuery();
   ```

   `getRawPath()` and `getRawQuery()` return the text as written, as `JiraUrl`
   did; `getPath()` and `getQuery()` decode it. Keep the default of 80 where the
   port is used: `JiraUrl` returned it for a URL without a port. For a
   well-formed `http` URL both forms return the same strings outside the cases
   of the table: a URL without a path, a `+` or nothing after the `?`, a host
   name that `java.net.URI` does not accept, text that is not escaped, another
   scheme.
2. Where the code sets a query with `setQuery`, add the parameters with
   `UrlBuilder` and drop the `NameValuePair` list.

   ```java
   // Before
   JiraUrl link = new JiraUrl(baseUrl + "/issues/");
   link.setQuery(Arrays.asList(new NameValuePair("jql", jql), new NameValuePair("tempMax", "50")));
   return link.toString();
   // After
   return new UrlBuilder(baseUrl + "/issues/")
           .addParameter("jql", jql)
           .addParameter("tempMax", "50")
           .asUrlString();
   ```

   The parameters decode to the same values, but the text differs: `UrlBuilder`
   writes a space as `+` where `setQuery` wrote `%20`, and it appends to a query
   that the base already has. Update a test that compares the whole string.
3. Replace `URIException` in a `throws` clause or a `catch` block with
   `URISyntaxException` where `new URI(text)` is called, and remove it where
   nothing throws it any more. `URISyntaxException` is not an `IOException`: a
   `catch (IOException e)` that covered the old constructor no longer covers the
   new one. A method that declares `throws Exception` needs no change.
4. Remove the imports of `JiraUrl` and of the `org.apache.commons.httpclient`
   types that the class no longer uses. What else the class does with
   HttpClient belongs to the HttpClient migration: leave it.
5. Do not edit a **Review** item of the mapping. Return it as a skipped
   candidate with the member, where it is used and where the text of the URL
   comes from; it stays open for the owner.
6. Verify: rebuild and run
   `javap -c -p CLASS | grep -E 'util.http.JiraUrl|commons.httpclient'`. It
   prints nothing, or only calls of the two static methods, the HttpClient uses
   left for that migration and the **Review** items returned in step 5. Run the
   tests of the changed code, or call it with the kinds of URL the app handles,
   and compare the result with the one on the baseline. On the exact Jira
   target, use the feature that reads or builds the URL. If runtime checks
   belong to the caller, record them as deferred to that owner.

## Source-only changes

A row with the same descriptor in `before_descriptor` and `after_descriptor`
changed for the compiler only. A built app keeps running on Jira 12; the source
stops compiling once its module is compiled against the Jira 12 SDK. Repair it
in such a module, in the same pass that changes the SDK; the repaired form also
compiles against the Jira 11 SDK. In a module that stays on the Jira 11 SDK
nothing fails: report the finding with its hint.

`PagerFilter.getUnlimitedFilter()` became generic. A call chained to its result
now infers `PagerFilter<Object>` and rejects a typed list or collection:

```java
// Before: compiles against the Jira 11 SDK only
List<Issue> page = PagerFilter.getUnlimitedFilter().getCurrentPage(issues);
// Jira 12 SDK: error: incompatible types: List<Issue> cannot be converted to List<Object>

// After: compiles against both SDKs
PagerFilter<Issue> filter = PagerFilter.getUnlimitedFilter();
List<Issue> page = filter.getCurrentPage(issues);
```

`PagerFilter.<Issue>getUnlimitedFilter().getCurrentPage(issues)` is the same
repair in one expression. A cast of the result to a typed filter such as
`PagerFilter<Issue>` fails too: remove the cast, and name the type as above
where a call follows it or it initializes a `var` variable. A call whose result
is passed on, returned or assigned to a variable of a declared type without
such a cast compiles unchanged and is not a finding;
[api-mapping.md](api-mapping.md#pagerfilter) lists the forms. Verify by
compiling the module against the Jira 12 SDK.

The rest of this reference is the `constructor-replacement` migration. Its
closing paragraph, on where the verification narrative goes, applies to every
family.

## Establish scope

Work from the discovery record. Preserve app-owned public names, descriptor
keys, action aliases and behavior. This migration adds constructor
dependencies; it does not authorize unrelated changes.

## Compile the owning module against Jira 12

The target constructor does not exist in the Jira 11 SDK and the legacy one does
not exist in Jira 12, so no source form compiles against both, and a binary
built against Jira 11 fails on Jira 12 with `NoSuchMethodError` at the first
construction (`IllegalAccessError` where the Jira class is
`ViewDefaultProjectRoleActors`). Confirm authority for the build change, then:

1. Set the property, parent or dependency management that supplies `jira-api` and
   `jira-core` for the owning module to the exact target version. Keep both
   artifacts on the same version and `provided`. Verify the effective POM and the
   resolved tree; a runtime-only profile is not a compile-time change.
2. Compile with a JDK that reads the target class files (JDK 25 for Jira 12).
   Keep the module's own release level unless the caller changes it.
3. When the caller authorizes one dedicated module's SDK property, update that
   exact property and migrate the calls that module owns. It is the property
   that the module's `jira-api` and `jira-core` versions already refer to:
   change only its value. Do not rename it and do not add a property with
   another name, even when the caller calls it by another name. Leave the root
   SDK and other modules' properties unchanged; code compiled against them must
   keep compiling.
4. Repair the module's other findings in the same pass. Against the Jira 12 SDK
   a legacy `JiraUrl` object, a singular Crowd event, an `indexField` call and a
   source-only finding no longer compile, so the module does not build until
   they are repaired as described above.
5. Move a module only when the code in it that this skill leaves unrepaired
   compiles against the Jira 12 SDK as it is: its report-only findings and
   **Review** items. A use of a removed member in source does not; a class name
   in a descriptor or template does not stop the build. If unrepaired code
   still fails to compile after the repairs of step 4, restore the module's SDK
   and the constructor changes made for it, keep the repairs that compile
   against both SDKs, and report those constructor calls as under "When the SDK
   is pinned", naming the finding that holds the module back.

## Adapt each constructor

1. Add the new parameter types to the app class's own constructor and pass every
   argument to `super(...)` in the exact order of the target signature, the
   row's `after_descriptor`; `change` names the difference. Four targets are not
   "append one argument": `UserPickerBrowser`, `UserPickerFilter`,
   `ManageWatchers` and `VoteOrWatchIssue`. Rewrite those argument lists from
   the target signature, not by position.
2. Supply each new argument from the same source as the existing ones.
   - An object Jira constructs (a web action, a tab panel or a custom field
     type): add the constructor parameter. When the app declares its host
     imports explicitly (Spring Scanner annotations, a `component-import`
     element or an OSGi reference in Spring XML), declare the new service the
     way the existing imports are declared.
   - An object the app constructs with `new` (`UserPickerFilter`): pass the
     component the caller already holds, or obtain it the way its sibling
     arguments are obtained. A legacy call without arguments
     (`GroupPickerBrowser`) has no sibling: obtain the service in the method
     that creates the object, the way the module's other app-constructed
     objects obtain their Jira components, and keep that method's signature,
     so its callers do not change.

   Never pass `null` for a new service and do not write a stand-in implementation.
3. Remove a parameter only when the target signature dropped it and nothing else
   in the class uses it (`JiraWebResourceManager` in `UserPickerBrowser`,
   `WatcherManager` in `VoteOrWatchIssue`). Keep it when app code still calls it.
4. Recompile and recheck overrides and callers in the same class. In
   `ManageWatchers` seven methods no longer declare `GenericEntityException`: an
   override must drop the clause, and a `try`/`catch` of that exception around
   those calls no longer compiles unless something else in the block throws it.
5. Update every caller of the app class's changed constructor, including tests,
   factories and descriptors that name constructor arguments.

### Before and after

```java
// Jira 11 compilation
public class AcmeOptionsAction extends EditCustomFieldOptions {
    public AcmeOptionsAction(IssueManager issueManager, ReindexMessageManager reindexMessageManager,
                             ManagedConfigurationItemService managedConfigurationItemService) {
        super(issueManager, reindexMessageManager, managedConfigurationItemService);
    }
}
```

```java
// Jira 12 compilation
public class AcmeOptionsAction extends EditCustomFieldOptions {
    public AcmeOptionsAction(IssueManager issueManager, ReindexMessageManager reindexMessageManager,
                             ManagedConfigurationItemService managedConfigurationItemService,
                             PageBuilderService pageBuilderService) {
        super(issueManager, reindexMessageManager, managedConfigurationItemService, pageBuilderService);
    }
}
```

An inserted and an exchanged parameter in one signature:

```java
// Jira 11 compilation
super(emailFormatter, fieldConfigManager, groupManager, permissionManager, userFilterManager,
        userSearchService, jiraWebResourceManager, applicationProperties);
// Jira 12 compilation
super(emailFormatter, fieldConfigManager, groupManager, permissionManager, projectManager,
        userFilterManager, userSearchService, pageBuilderService, applicationProperties);
```

## When the SDK is pinned

If the caller actually prohibits the target compile API for the owning module,
leave each affected class unchanged and report its source, owner, invoked and
target constructor, the effective SDK and where it is pinned, as a skipped
candidate. Do not override the SDK, move the call behind reflection, delete the
subclass or call it repaired. The partial result is not a Jira 12 migration,
even when it builds.

The owner can finish in the ordinary app repository: permit the Jira 12 build
change for the owning module, align `jira-api`, `jira-core` and any directly
declared Jira dependency on the target version, adapt each listed class to the
target signature and wire the new services, then clean-build and open each
affected action, picker or panel on that exact Jira version.

## Verify and report

1. Clean-build the owning module against the target SDK and its consumers
   against the SDK each of them declares, with the caller's profiles. A build
   of the owning module against the old SDK proves nothing about the target
   constructor.
2. Inspect the compiled class
   (`javap -c -p CLASS | grep invokespecial | tr ';' '\n'`, one parameter per
   line): the `invokespecial` of the listed owner's `<init>` must carry the
   target descriptor.
3. Check the wiring: every new constructor parameter of a Jira-constructed class
   resolves in the app's container. A missing import does not fail the build; it
   shows at plugin enablement or when Jira first creates the object.
4. Exercise each affected object on the exact Jira target: open the action or
   picker, load the tab panel. If runtime checks belong to the caller, record
   them as deferred to that owner. Compilation and an empty search are not
   runtime proof.
5. In the caller's existing report format list changed files, each class with
   its old and new constructor, the build change, passed/failed/deferred checks
   and commands, skipped candidates and remaining blockers.

Without a requested report path, place the verification narrative beside
discovery as `.migration-state/evidence/jira12-api/verification.md`. Generate all
prerequisites from the app and the selected target.
