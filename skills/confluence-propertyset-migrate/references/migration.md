# Behavior- and data-preserving migration procedure

Use [api-mapping.md](api-mapping.md) for the replacements, value forms and limits.
Do all edits yourself inside the approved scope; no other capability or its
artifacts are prerequisites. Keep the app's public names, REST and serialized
shapes, keys, and existing tests' expected answers. Do not bump the Confluence SDK:
every replacement exists in Confluence 10.2.

## 1. Rewrite user properties

```java
// Before
PropertySet properties = userAccessor.getPropertySet(user);
String board = properties.getString(BOARD_KEY);
int columns = properties.getInt(COLUMNS_KEY);
properties.setBoolean(PINNED_KEY, true);

// After
UserPreferences preferences = userAccessor.getUserPreferences(user);
String board = preferences.getString(BOARD_KEY).orElse(null);
int columns = preferences.getLong(COLUMNS_KEY).map(Long::intValue).orElse(0);
preferences.setBoolean(PINNED_KEY, true);
```

- Map each call with the [user table](api-mapping.md#user-properties). Keep the
  key and the default the old call returned for an absent value. A setter that
  already throws `UnsupportedOperationException` on Confluence 10 becomes a working
  write; say so in the evidence, as it changes behavior on 10.2.
- `new ConfluenceUserPropertySetFactory().getPropertySet(user)` and the
  `propertySetFactory` bean become `userAccessor.getUserPreferences(user)`; inject
  or look up `UserAccessor` (`userAccessor` bean) the way the class already gets
  host services. Remove the factory field, its constructor or setter parameter, a
  `<component-import>` or `<osgi:reference>` for it, and mocks in tests.
- A value of a type `UserPreferences` cannot read (Date, Double, Object, Data, XML,
  Properties) changes form: read and write the converted form of
  [step 3](#3-convert-stored-values) (a Date as `getLong(k).map(Date::new)`, a
  Double as `getString(k).map(Double::valueOf)`), and add that step's conversion.
- `getKeys()` has no replacement: replace it with the list of keys the app writes,
  or report the site.
- A key over 200 characters or a value over 100,000 characters cannot be stored:
  report the site; do not truncate.

## 2. Rewrite content and space properties

```java
// Before
PropertySet properties = propertySetManager.getPropertySet(page);
String board = properties.getString(BOARD_KEY);
long ttl = properties.getLong(TTL_KEY);

// After
String board = contentProperty(page.getId(), BOARD_KEY).map(Json::decodeString).orElse(null);
long ttl = contentProperty(page.getId(), TTL_KEY).map(Long::parseLong).orElse(0L);

private Optional<String> contentProperty(long contentId, String key) {
    return contentPropertyService.find()
            .withContentId(ContentId.of(contentId))
            .withPropertyKey(key)
            .fetch()
            .map(property -> property.getValue().getValue());
}
```

- Store each value under the same key, in the JSON form of the
  [content table](api-mapping.md#content-and-space-properties). Decode a JSON string
  with the JSON library the app already bundles; if it bundles none, write a small
  app-owned codec for JSON strings (quote, backslash, control characters,
  `\uXXXX`). Do not import a JSON library from the product.
- A write of an existing key reads the property, then calls `update` with
  `Version.builder().number(current + 1)`; a new key calls `create`. `remove(k)`
  becomes `delete` of the fetched property.
- A space property set (`getPropertySet(space.getDescription())`) uses
  `SpacePropertyService` for the space key in the same way.
- Keep permission behavior visible: the services check the current user. Code that
  ran without a request user (a job, a listener, an upgrade task) must run as a
  user the developer names; record that user. A read the user may not see returns
  nothing, which differs from PropertySet: report each such site.
- Remove the `ConfluencePropertySetManager` field, its constructor or setter
  parameter and callers, `ContainerManager`/`ComponentLocator` lookups of
  `propertySetManager`, a `<component-import>` or `<osgi:reference>` for it, and
  mocks in tests.

## 3. Convert stored values

Two kinds of stored data are unreadable on Confluence 11 after the code change:
every content and space value (a different store), and every user value of a type
`UserPreferences` cannot read. Convert them in a **bridge release** that still
runs on Confluence 10.2, through a SAL `PluginUpgradeTask`. Customers install it
on 10.2 before upgrading; say so in the report and release notes. A customer who
upgrades Confluence first can no longer convert: the rows stay, unreadable.

Write the task as follows, in one new package of the plugin:

1. **Task class** implementing `com.atlassian.sal.api.upgrade.PluginUpgradeTask`,
   with the plugin's key, a build number above every existing task of the plugin,
   and no PropertySet type in its signatures, fields or imports.
2. **Product-line gate**: read the version from SAL `ApplicationProperties`; on
   Confluence 11 or later, log that there is nothing to convert and return.
3. **Presence check**: `Class.forName("com.opensymphony.module.propertyset.PropertySet",
   false, UserAccessor.class.getClassLoader())`. Not present on 10.2 means the
   import is wrong: fail the task with that message.
4. **Legacy reader**: one class, the only one that names PropertySet types, created
   only after the gate. It reads one typed value: `getPropertySet(user)` or
   `propertySetManager.getPropertySet(entity)`, then `exists(k)`, `getType(k)` and the
   typed getter. It never writes: Confluence 10.2's property sets are read-only. Keep `com.opensymphony.module.propertyset` in `Import-Package` with
   `resolution:=optional`, so the bridge release still resolves on Confluence 11.
5. **Owners**: users from `userAccessor.getUserNames()` (resolve each with
   `getUserByName`); content and spaces from the enumeration the developer
   supplied in discovery. Never scan all content without that answer.
6. **Per value, idempotent**:
   - user Date: if `preferences.getLong(k)` is present, keep it; otherwise read the
     date and call `preferences.setLong(k, date.getTime())`, which rewrites the same
     row as a long;
   - user Double: the same with `setString(k, Double.toString(v))`, kept when
     `preferences.getString(k)` is present;
   - content or space value: if the service has the key, keep it; otherwise read the
     typed value and `create` it in its JSON form, as the named user. Leave the
     PropertySet row: Confluence 11 never reads it, and it allows a rollback;
   - Object, Data, XML, Properties: convert only with the developer's chosen shape;
     otherwise report and skip.
   A value that cannot be converted (limits, permission, a type the code did not
   expect) is skipped and reported with owner and key; it never stops the others.
   Run each owner in its own transaction (SAL `TransactionTemplate`), and process
   users and content in pages, not all at once.
7. **Outcome**: log one summary line (`converted`, `kept`, `absent`, `skipped`,
   `failed` counts) and return messages for failures. A second run converts
   nothing and keeps everything.
8. **Registration**: the way the plugin registers components. Spring XML: a
   `<bean>` and an `<osgi:service interface="com.atlassian.sal.api.upgrade.PluginUpgradeTask">`
   for it in the plugin's Spring XML. Spring Scanner: `@Component` and
   `@ExportAsService(PluginUpgradeTask.class)`. Never a `<component>` in
   `atlassian-plugin.xml` of a transformerless plugin.

Delete the task's package, and the optional import, in the first release that no
longer supports Confluence 10.2.

## 4. Replace app-local OpenSymphony use

Replace each `app-local` site as in [api-mapping.md](api-mapping.md#app-local-use).
Keep the values, types and order the code returns. Remove the OpenSymphony
dependency from the POM when nothing uses it; keep a bundled
`opensymphony:propertyset` only when the app needs its own provider, embedded and
out of `Import-Package`.

## 5. Descriptors and packaging

Remove `<component-import>`, `<osgi:reference>` and bean properties for
`propertySetManager`, `propertySetFactory`, `ConfluencePropertySetManager` and
`PropertySetFactory`. Remove `com.opensymphony.module.propertyset` and
`com.atlassian.user.properties` from `Import-Package` unless the step 3 reader needs
the first (optional only). Remove a provided `opensymphony:propertyset` dependency
the code no longer needs.

## 6. Verify

Report each kind of check separately; none replaces the others.

1. **Build:** clean build of each changed module against the compile API in use,
   through `test-compile` or a later phase (for example
   `mvn clean test-compile`, or `package -DskipTests`). `compile` alone and
   `-Dmaven.test.skip` leave `target/test-classes` missing, and the absence
   check below then fails.
2. **Absence:** after the clean build, run
   `bash <this skill>/scripts/check-absence.sh <module-dir> [reader-package]` for
   each changed module, passing the step 3 reader's package if there is one. It
   disassembles `target/classes` and `target/test-classes`, and searches
   descriptors, Spring XML and the Spring Scanner index. Only
   `ABSENCE CHECK PASSED` with exit 0 is clean.
   - `REMOVED API STILL REFERENCED`: finish steps 1, 2, 4 and 5, rebuild, rerun.
   - `ABSENCE CHECK FAILED`: the scan did not complete (no classes, test sources
     without `target/test-classes`, no JDK `javap` (set `JAVAP`), an unreadable
     class file, a failed resource search, a mandatory PropertySet import). Fix the
     cause and rerun.

   Embedded JARs (`META-INF/lib/*.jar`) are not scanned: check them by hand.
3. **Behavior:** run the app's existing tests. Where the app has a runtime test
   harness, store each value type for a user and for a content entity, then read it
   through the migrated code on Confluence 11: each read must return the stored
   type and value. A call that only links, or a constant, proves nothing.
4. **Data migration:** on Confluence 10.2 with stored PropertySet data, install the
   bridge release and check that the task converted each value (its summary line),
   then that the migrated reads return them, then that a second run converts
   nothing. If no Confluence 10.2 run is possible, say the data check is deferred.
5. **Runtime:** a successful plugin install is not evidence. If no Confluence 11
   run is possible, say the runtime check is deferred; do not claim it passed.

## Evidence and limits

Record exact target and compile API, each changed file and API, the owner kind and
value types of each site, the upgrade task's build number, owners, run-as user and
skipped types, reported sites, commands run and outcomes (including the absence
check's marker line). Missing runtime or data validation stays deferred, not
passed. This skill does not introduce a report format; use the caller's.
