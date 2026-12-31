# PropertySet API mappings

`ConfluenceUser` is `com.atlassian.confluence.user.ConfluenceUser`. `PropertySet` is
`com.opensymphony.module.propertyset.PropertySet`. Every replacement below exists in
Confluence 10.2.15 and 11.1.0 (read from both jars), so the migrated app keeps
compiling against Confluence 10.2.

## What Confluence 11 removes

| Removed | JVM descriptor or type | Where the data stays |
|---|---|---|
| `UserAccessor#getPropertySet(ConfluenceUser): PropertySet` | `getPropertySet:(Lcom/atlassian/confluence/user/ConfluenceUser;)Lcom/opensymphony/module/propertyset/PropertySet;` | `OS_PROPERTYENTRY`, entity name `USERPROPS-<user key>`, entity id 0 |
| `ConfluenceUserPropertySetFactory` (and the `propertySetFactory` bean, a caching wrapper of it) | class removed; implements `com.atlassian.user.properties.PropertySetFactory`, which Confluence 11 no longer exports | the same user rows |
| `ConfluencePropertySetManager#getPropertySet(Object)`, `DefaultPropertySetManager`, the `propertySetManager` bean | class removed | `OS_PROPERTYENTRY`, entity name `confluence_ContentEntityObject`, entity id = the content id |
| `com.opensymphony.module.propertyset.*` | package no longer exported or shipped | n/a |

`ConfluencePropertySetManager` accepts only a `ContentEntityObject` (or its Hibernate
handle). A space property set is the property set of the space's `SpaceDescription`.

On Confluence 10.2.15 every property set these APIs return is wrapped in a
read-only property set: getters work, and `set…`, `remove` and `setAsActualType`
throw `UnsupportedOperationException` (observed for the user and the content
property sets). An app that still writes through PropertySet is already failing on
Confluence 10; the data it holds was written by an earlier Confluence.

Confluence 11 has no upgrade task that moves these rows: they stay in the table and
no API reads them.

## Classify each site

| Class | Signal | Action |
|---|---|---|
| `user` | `UserAccessor#getPropertySet(user)`, `new ConfluenceUserPropertySetFactory().getPropertySet(user)`, the `propertySetFactory` bean, `PropertySetFactory#getPropertySet(user)` | [User properties](#user-properties) |
| `content` | `ConfluencePropertySetManager#getPropertySet(ceo)` for a page, blog post, comment, attachment or custom content | [Content and space properties](#content-and-space-properties) |
| `space` | the same call for `space.getDescription()` | [Content and space properties](#content-and-space-properties) |
| `app-local` | the app creates the property set itself: `new MemoryPropertySet()`, `MapPropertySet`, `XMLPropertySet`, `PropertiesFilePropertySet`, `PropertySetManager.getInstance("memory", …)`, its own provider | [App-local use](#app-local-use) |
| `unknown` | a `PropertySet` that arrives as a parameter or field without a visible source, `PropertySetManager.getInstance("hibernate"/"ofbiz"/"jdbc", args)` | ask; do not guess |

A `PropertySetManager.getInstance("hibernate", {entityName, entityId})` with entity
name `USERPROPS-…` is `user`; with `confluence_ContentEntityObject` it is `content`.

## User properties

`UserAccessor#getUserPreferences(ConfluenceUser)` returns
`com.atlassian.confluence.user.UserPreferences`. Its implementation reads and writes
the rows with entity name `USERPROPS-<user key>`, the rows `getPropertySet(user)`
used. It recognizes five stored types and skips every other row:

| Stored type | Read with | Absent value (PropertySet returned) |
|---|---|---|
| String (up to 255 characters) | `getString(key): Optional<String>` | `orElse(null)` |
| Text (up to 100,000 characters) | `getString(key)` | `orElse(null)` |
| Boolean | `getBoolean(key): Optional<Boolean>` | `orElse(false)` |
| Long | `getLong(key): Optional<Long>` | `orElse(0L)` |
| Int | `getLong(key)`, then `intValue()` | `orElse(0)` |
| Date, Double, Object, Data, XML, Properties | no getter | needs a [data migration](migration.md#3-convert-stored-values) |

Calls:

| PropertySet | UserPreferences |
|---|---|
| `userAccessor.getPropertySet(user)` | `userAccessor.getUserPreferences(user)` |
| `getString(k)`, `getText(k)` | `getString(k).orElse(null)` |
| `getBoolean(k)` | `getBoolean(k).orElse(false)` |
| `getLong(k)` | `getLong(k).orElse(0L)` |
| `getInt(k)` | `getLong(k).map(Long::intValue).orElse(0)` |
| `setString(k, v)`, `setText(k, v)` | `setString(k, v)`; a value over 255 characters is stored as text |
| `setBoolean(k, v)`, `setLong(k, v)` | the same name |
| `setInt(k, v)` | `setLong(k, v)`; later reads use `getLong` |
| a write of another type to an existing key | the setter replaces the row's type and value in place |
| `remove(k)` | `remove(k)` |
| `exists(k)` | the typed getter's `isPresent()` |
| `set…(k, null)` | `remove(k)`; `setString` rejects null |
| `getKeys()`, `getKeys(prefix)`, `getType(k)` | no replacement; list the keys the app writes |

Limits checked by `UserPreferences`: a key of at most 200 characters, a value of at
most 100,000 characters. Report a longer key or value instead of truncating it.

## Content and space properties

| PropertySet | Replacement (`com.atlassian.confluence.api.service.content`) |
|---|---|
| `propertySetManager.getPropertySet(contentEntity)` | `ContentPropertyService` for content id `ContentId.of(entity.getId())` |
| `propertySetManager.getPropertySet(space.getDescription())` | `SpacePropertyService` for the space key |

The value is a JSON document (`JsonString`). Store each value under the same key,
as a JSON scalar, so that every app and the data migration agree on one form:

| Stored type | JSON value | Read back |
|---|---|---|
| String, Text | a JSON string, `"release-board"`, escaped as JSON | the decoded string |
| Boolean | `true` or `false` | `Boolean.parseBoolean` |
| Long, Int | a JSON number, `86400000` | `Long.parseLong`, then `intValue()` for an Int |
| Date | its epoch milliseconds as a JSON number | `new Date(Long.parseLong(json))` |
| Double | a JSON number from `Double.toString` | `Double.parseDouble` |
| Object, Data, XML, Properties | none defined; the developer chooses a JSON shape | blocked until chosen |

Reads: `service.find().withContentId(ContentId.of(id)).withPropertyKey(key).fetch()`
returns `Optional<JsonContentProperty>`; absent maps to the PropertySet default
above. Writes: `create(JsonContentProperty.builder().content(Content.buildReference(ContentId.of(id))).key(key).value(new JsonString(json)).build())`
for a new key, `update(...)` with the next version number for an existing one,
`delete(property)` for `remove`. The space service is the same shape with
`JsonSpaceProperty`, `withSpaceKey(key)` and `Space.buildReference`.

Limits: a key of at most 255 characters and a value of at most 32,768 characters
(`ContentPropertyService.MAXIMUM_KEY_LENGTH`, `MAXIMUM_VALUE_LENGTH`). Both services
check the current user's permission: viewing the content to read, editing it to
write. A read or write that runs without a request user, such as an upgrade task,
must run as a chosen user, for example
`AuthenticatedUserThreadLocal.asUser(user, callable)`.

Inject the service as the app injects other host services: a constructor
parameter with `@ComponentImport` (Spring Scanner) or an `<osgi:reference>`
(Spring XML). The host also has a `contentPropertyService` bean that
`ContainerManager.getComponent` returns; use that only where the class already
looks services up that way.

`ContentEntityObject#getProperties()` (`ContentProperties`, string and long values,
no permission check) is a different store that Confluence uses for its own flags;
use it only where the developer asks for it.

## App-local use

An OpenSymphony property set that the app creates and fills itself holds no
Confluence data. Replace it with plain Java: a `Map<String, Object>` for a memory or
map property set, `java.util.Properties` or the app's settings store for a file or
XML one. Keep the values, their types and the iteration order the app relies on
(`getKeys()` of `MemoryPropertySet` iterates in hash order; sort where the app
sorted). Bundling `opensymphony:propertyset` in the app is the alternative when
the app also uses its own provider; then embed the jar, keep its classes out of
`Import-Package`, and confirm that no bundled class reaches Confluence data.

## Packaging

Remove `com.opensymphony.module.propertyset` from `Import-Package` once no class
needs it. A bridge release keeps it as `resolution:=optional` while its
[legacy reader](migration.md#3-convert-stored-values) exists; nothing else may
import it. `com.atlassian.confluence.core`, `com.atlassian.confluence.user` and
`com.atlassian.confluence.api.service.content` stay exported.
