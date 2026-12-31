---
skill: confluence-propertyset-migrate
skill-sha256: 24bcef132363
---

# Migrate Confluence apps off OpenSymphony PropertySet

Confluence 11 removes OpenSymphony PropertySet (`com.opensymphony.module.propertyset`)
and the Confluence APIs that hand it out: `UserAccessor.getPropertySet(ConfluenceUser)`,
`ConfluencePropertySetManager` and `ConfluenceUserPropertySetFactory`. An app
compiled against Confluence 10 still builds, then fails with `NoClassDefFoundError`
or `NoSuchMethodError` the first time one of these calls runs. The stored values
stay in the database, but nothing on Confluence 11 reads them. This page shows how
to find the calls, move the code to the supported stores, convert the data that
needs it, and verify the result. The last section describes the skill.

## Is my code affected?

```bash
grep -rnE --exclude-dir=target --exclude-dir=node_modules --exclude-dir=.git \
  'com[.]opensymphony[.]module[.]propertyset|ConfluencePropertySetManager|DefaultPropertySetManager|ConfluenceUserPropertySetFactory|getPropertySet[[:space:]]*[(]|propertySetManager|propertySetFactory|PropertySetFactory|com[.]atlassian[.]user[.]properties|com[.]atlassian[.]core[.]propertyset' .
```

Check `atlassian-plugin.xml`, Spring XML and the built manifest too: a
`<component-import>` of `propertySetManager`, or a mandatory `Import-Package` of
`com.opensymphony.module.propertyset`, stops the app on Confluence 11 even without
a call. An `opensymphony:propertyset` jar that your app bundles for its own data is
not affected.

## What changes

| Removed | Replacement | Data |
|---|---|---|
| `userAccessor.getPropertySet(user)`, `ConfluenceUserPropertySetFactory` | `userAccessor.getUserPreferences(user)` | Same rows. String, Text, Boolean, Long and Int values need no conversion; Date, Double and object values do. |
| `propertySetManager.getPropertySet(page)` (any content) | `ContentPropertyService` | Different store: convert every value. |
| `propertySetManager.getPropertySet(space.getDescription())` | `SpacePropertyService` | Different store: convert every value. |
| your own `MemoryPropertySet`, `MapPropertySet`, `XMLPropertySet` | plain Java (`Map`, `Properties`) or a bundled library | None. |

Two facts shape the migration:

- **Confluence 10 is already read-only.** On Confluence 10.2 these property sets
  throw `UnsupportedOperationException` from every `set…` and `remove` call. Code
  that writes through PropertySet is already failing; reading still works.
- **The data has to move while you are on Confluence 10.2.** Every replacement
  exists in Confluence 10.2, so one release built against 10.2 can read the old
  values and write them to the new stores. On Confluence 11 the old values can no
  longer be read through any API.

## Before you start

- Target Confluence 11.0.0 or later. Keep compiling against Confluence 10.2; do
  not raise the SDK in this release.
- List every key your app stores, with its value type and owner (user, content,
  space). `UserPreferences` has no `getKeys()`.
- Decide how your upgrade task finds the content and spaces that carry your
  properties: your own index, a label, a custom content type, or a CQL query.
  Users are enumerated with `userAccessor.getUserNames()`.
- Choose a user to run the content conversion as: `ContentPropertyService` and
  `SpacePropertyService` check that the current user may edit the content.

## Migrate

### User properties

```java
// Before
PropertySet properties = userAccessor.getPropertySet(user);
String board = properties.getString("board");
int columns = properties.getInt("columns");
Date lastSeen = properties.getDate("last-seen");

// After
UserPreferences preferences = userAccessor.getUserPreferences(user);
String board = preferences.getString("board").orElse(null);
int columns = preferences.getLong("columns").map(Long::intValue).orElse(0);
Date lastSeen = preferences.getLong("last-seen").map(Date::new).orElse(null);
```

`getUserPreferences` reads the rows that `getPropertySet` read, so `board` and
`columns` keep their values without a data migration. It cannot read a Date,
Double or object value. Store such a value in a form it can read (a Date as epoch
milliseconds, a Double as a string) and convert the existing rows with an upgrade
task (below). Keys are limited to 200 characters and values to 100,000.

### Content and space properties

```java
// Before
String board = propertySetManager.getPropertySet(page).getString("board");

// After: the same key, the value as JSON
String board = contentPropertyService.find()
        .withContentId(ContentId.of(page.getId()))
        .withPropertyKey("board")
        .fetch()
        .map(property -> Json.decodeString(property.getValue().getValue()))
        .orElse(null);
```

Store each value as a JSON scalar under the same key: a string as a JSON string, a
boolean as `true`/`false`, a number as a JSON number, a date as its epoch
milliseconds. `SpacePropertyService` works the same way for a space. Both check
permissions: code without a request user must run as a chosen user, for example
with `AuthenticatedUserThreadLocal.asUser(user, callable)`.

### Convert stored data on Confluence 10.2

Add a SAL `PluginUpgradeTask` to the release that ships these changes:

1. On Confluence 11 or later it does nothing.
2. It names no PropertySet type itself; one separate reader class does, created
   only on Confluence 10.2. Import `com.opensymphony.module.propertyset` with
   `resolution:=optional` so the release still installs on Confluence 11.
3. For each user, it converts each Date or Double value with
   `preferences.setLong`/`setString`, which rewrites the same row. It skips a value
   already converted.
4. For each content entity or space your app knows about, it copies each value to
   `ContentPropertyService` or `SpacePropertyService` in its JSON form, as the
   chosen user, unless the new property already exists. It leaves the old row.
5. It logs how many values it converted, kept, found absent, skipped and failed,
   and a second run converts nothing.

Tell customers to install this release on Confluence 10.2 before they upgrade to
Confluence 11. Remove the task and the optional import in the first release that
no longer supports Confluence 10.2.

### App-local use

Replace your own memory, map, file or XML property set with a `Map`, `Properties`
or your settings store, keeping the values and their order. Remove
`com.opensymphony.module.propertyset` from `Import-Package`.

## Verify

1. Clean-build the module against Confluence 10.2.
2. Check the built classes, descriptors and manifest for leftover references:
   `bash <skill-directory>/scripts/check-absence.sh <module> [reader-package]`
   must print `ABSENCE CHECK PASSED` (`<skill-directory>` is the installed `confluence-propertyset-migrate` skill
   folder).
3. On Confluence 10.2 with existing PropertySet data, install the release and check
   the upgrade task's summary line, then that the migrated code returns each value.
4. On Confluence 11, check that every migrated read returns the stored type and
   value.

## Troubleshooting

| Symptom | Cause |
|---|---|
| `NoClassDefFoundError: com/opensymphony/module/propertyset/...` | Code or a class signature still uses PropertySet. |
| `NoSuchMethodError: ... UserAccessor.getPropertySet(...)` | A user property read that was not migrated. |
| `NoClassDefFoundError: com/atlassian/confluence/core/ConfluencePropertySetManager` | A content or space property read that was not migrated. |
| The app does not start on Confluence 11 | A mandatory `Import-Package` of `com.opensymphony.module.propertyset`, or a `<component-import>` of `propertySetManager`. |
| `UnsupportedOperationException` on Confluence 10.2 | A write through a read-only property set; migrate it. |
| A user value reads as empty after the change | A Date, Double or object value that was not converted. |
| A content value reads as empty on Confluence 11 | The upgrade task did not run on 10.2, or the user cannot view the content. |

## The `confluence-propertyset-migrate` skill

The skill automates the steps above in your repository.

- **Detection.** It searches source, tests, templates, descriptors, Spring XML,
  POMs, bnd files and the built manifest for the removed types, the
  `propertySetManager` and `propertySetFactory` beans and the OpenSymphony package,
  and resolves each hit. It classifies each site as user, content, space,
  app-local or unknown, and records every key and value type.
- **Evidence.** It writes its discovery to
  `.migration-state/evidence/confluence-propertyset/discovery.md` unless you name
  another location.
- **Changes.** It rewrites user sites to `UserPreferences`, content and space
  sites to `ContentPropertyService` and `SpacePropertyService`, and app-local sites
  to plain Java. When stored data needs converting, it adds the upgrade task above,
  registered the way your plugin registers components. It asks before guessing:
  an unknown site, a value type without a defined conversion, or content without
  an enumeration stops it.
- **Verification.** It clean-builds each changed module, runs
  `scripts/check-absence.sh`, which disassembles main and test classes and searches
  descriptors, Spring XML, the Spring Scanner index and the manifest, and runs your
  tests. Runtime and data checks it cannot run are reported as deferred.
