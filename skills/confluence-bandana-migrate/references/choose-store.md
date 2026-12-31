# Choose a store for each Bandana site

Read only the sections that `plan.md` names under "Read next". Each site in `plan.json` has one primary rule
(`rule`) and any number of secondary rules (`secondary`); every rule has a section below with the same name.

A site that holds stored data is changed only together with its copy in the generated conversion task. The plan marks
such a site `coveredByTask: true` once its decisions are answered, its kind is not held and the task can copy it, and
`applyNow: true` once the release mode is set as well; the run then moves its reads and writes to the new store (see
[migration.md](migration.md#apply-in-this-order)). Every other site that holds stored data keeps its code, and the
report lists the site, its destination, its decisions and the release plan in [bridge-release.md](bridge-release.md).
Sites with no stored data (rule `bandana-type-no-data`) are changed without a conversion.

## Which store

Read the table top to bottom and use the first row that fits. "Today" says what this version of the skill does; "code
unchanged" holds while a decision of the site is open, and for a held kind.

| # | If the data is ... | Store | Today | Rule |
|---|---|---|---|---|
| 1 | A key Confluence owns (`ConfluenceBandanaKeys`, an `atlassian.confluence.` literal, `plugin.manager.state.Map`) | the API that owns this data ([table](#confluence-owned-keys)) | report | [`confluence-owned-key`](#confluence-owned-key) |
| 2 | Per user (one context per user, or user names in keys) | `UserPreferences` or SAL `UserSettingsService` | report; decision `per-user-store` | [`per-user`](#per-user) |
| 3 | A secret | none public on Confluence 10.2 | report; decision `secret` | [`secret`](#secret) |
| 4 | Global, `String` | `createGlobalSettings()`, same key | decision `key-prefix`; then copied by the generated task | [`global-simple`](#global-simple) |
| 5 | Global, `Boolean`, `Integer` or `Long` | `createGlobalSettings()`, same key | decision `key-prefix`; then copied by the generated task | [`global-simple`](#global-simple) |
| 6 | Space-scoped simple value, context from a `Space` or `Space.getKey()` | `createSettingsForKey(<space key>)`, same key, or an alternative you choose | decisions `space-destination`, `fallback-copy`, `key-prefix`; code unchanged | [`space-simple`](#space-simple) |
| 7 | Space-scoped, context from a supplied string | as row 6, after normalising to `Space.getKey()` | as row 6, plus `space-key-case` | [`supplied-space-key`](#supplied-space-key) |
| 8 | Global, `List<String>` with a static element type | plugin settings, same namespace and key | decision `key-prefix`; then copied by the generated task | [`string-collection`](#string-collection) |
| 9 | Global, `Map<String,String>` with static types | plugin settings, same namespace and key | decision `key-prefix`; then copied by the generated task | [`string-collection`](#string-collection) |
| 10 | `Set<String>`, `Properties`, a raw or wildcard collection, an ordered map or set, a list that may end in `""` | plugin settings | decision `collection-shape`; code unchanged | [`string-collection`](#string-collection) |
| 11 | Any other type (date, enum, app class, nested collection) stored by Confluence's default serializer | a `String` in plugin settings, same namespace and key, in a form you choose | decision `value-format`, never a default; code unchanged | [`unsupported-value`](#unsupported-value), [`xstream-class`](#xstream-class) |
| 12 | A value that can grow with users, spaces or entities, or a collection of non-`String` elements | Active Objects, or one entry per entity | report; decision `large-or-growing` | [`oversize-value`](#oversize-value), [`structured-data`](#structured-data) |
| 13 | A named `ConfluenceBandanaContext(<constant>)`, a `NoParentBandanaContext(<constant>)`, or an app context class with a constant `getContextKey()` | `createSettingsForKey(<that exact string>)`, same key | decision `context-string` (and `fallback-copy`); code unchanged | [`custom-context`](#custom-context) |
| 14 | A context that supplies its own serializer | as row 11, with the app's serializer as the candidate codec | decision `value-format`; code unchanged | [`custom-context`](#custom-context) |
| 15 | `getKeys(context)` | `ExtendedPluginSettings.getKeys()` on the same namespace, from an `ExtendedPluginSettingsFactory` import, filtered by the app's prefix in shared namespaces | decision `keys-enumeration`; code unchanged | [`key-listing`](#key-listing) |
| 16 | A read that relies on the space-to-global or named-to-global fallback | two-step read: own namespace, then global | unchanged until its copy is generated | [`fallback-read`](#fallback-read) |
| 17 | Writes (`setValue`, `removeValue`) | `put` or `remove` on the chosen store | follows the site's row; decision `empty-value` where `null` or `""` is written | [`write`](#write) |
| 17a | App code already reads or writes the same namespace and key in plugin settings | plugin settings, unchanged | decision `existing-new-store`; code unchanged | [`existing-new-store`](#existing-new-store) |
| 18 | `SettingsManager.getPluginSettings` or `updatePluginSettings` | global settings, key `plugin.settings.<plugin key>` | decision `value-format`; code unchanged | [`settings-manager`](#settings-manager) |
| 19 | Internal packages, `DefaultBandanaManager`, `BandanaManagerInternal` writes, SQL on `BANDANA`, a persisted `ConfluenceBandanaRecord` | none | report | [`internal-api-or-sql`](#internal-api-or-sql), [`internal-write-path`](#internal-write-path) |
| 20 | `ConfluenceBandanaRecord` used as a value holder; a `BandanaSerializer` called directly | an app-owned record with the same accessors; an app-owned codec | changed | [`bandana-type-no-data`](#bandana-type-no-data) |
| 21 | Keys over 100 characters, or keys built at run time | a shorter or hashed key | decision `key-scheme`; code unchanged | [`long-key`](#long-key) |
| 22 | How a class gets `BandanaManager` (injection, lookup, Spring XML, descriptor) | the new store's acquisition, in the class's existing style | changed only when every site of the class is changed | [`acquisition`](#acquisition) |
| 23 | `ConfluenceXStreamManager`, `com.thoughtworks.xstream` or `com.atlassian.confluence.setup.xstream` used directly | outside this migration | report | [`direct-xstream`](#direct-xstream) |

The decisions are described in [decisions.md](decisions.md#decision-catalogue). The store facts behind the
destinations are in [stores.md](stores.md).

## Rules

### `confluence-owned-key`

Findings: `key.confluence-owned`, `type.keys-constants`. Report only; the code is not changed.

The key holds Confluence's own data, not the app's. Find the API that owns this data in the
[table](#confluence-owned-keys) and decide how the app should use it. Never replace the Bandana read with a
plugin-settings read of the same key: Confluence moved several of these keys to dedicated tables, or to JSON values in
plugin settings, so the stored form is not a contract. `ConfluenceBandanaKeys` is deprecated for removal in 10.2.15 and
is gone in 11.1.0.

A key that starts with `plugin.settings.` is app-owned data, not Confluence's: see
[`settings-manager`](#settings-manager).

### `per-user`

Findings: a context or key built from a user name, user key or principal. Report only; decision `per-user-store`.

Per-user values do not belong in plugin settings. The candidates are `UserPreferences`, whose methods store `String`,
`Boolean` and `Long` values, and SAL `UserSettingsService`. `UserPreferences` has no namespace per app: every caller
shares one key space per user, so prefix the keys. The skill does not convert per-user values; you
design that copy.

### `secret`

Findings: `secret.hint` (a key, context or field name such as `password`, `token` or `credential` near a Bandana
call). Report only; decision `secret`.

Confluence 10.2.15 offers apps no secret store in its public API. Confluence 11.1.0 exports
`com.atlassian.secrets.api.plugins`. Whether a value is a secret is a heuristic; answering
`plugin-settings-plain` tells the skill to treat the site by its other rules.

### `global-simple`

Findings: `read.value`, `write.set`, `write.remove` on the global context (`GLOBAL_CONTEXT`, a context with no
argument or a `null` argument, or the literal `"_GLOBAL"`). Store: `createGlobalSettings()`, same key. Decision:
`key-prefix`.

A `String` written with `createGlobalSettings().put` on Confluence 10.2.15 was read back unchanged on 11.0.0 and
11.1.0 after the upgrade. On 10.2.15, `createGlobalSettings()` and `createSettingsForKey("_GLOBAL")` returned the
same value. Atlassian's own source-editor plugin moved a `Boolean` and a `List<String>` from the Bandana global context
to `createGlobalSettings()` under the same key strings.

Before and after, once the value has been copied:

```java
String title = (String) bandanaManager.getValue(ConfluenceBandanaContext.GLOBAL_CONTEXT, TITLE_KEY);
```

```java
String title = (String) pluginSettingsFactory.createGlobalSettings().get(TITLE_KEY);
```

### `space-simple`

Findings: `read.value`, `write.*` on `new ConfluenceBandanaContext(space)` or `new
ConfluenceBandanaContext(space.getKey())`. Decisions: `space-destination`, `fallback-copy`, `key-prefix`.

The skill does not yet convert space-scoped values automatically; it lists them as a decision with the options below.

- **Space-key namespace (recommended):** `createSettingsForKey(space.getKey())`, same key. Confluence's own code
  keeps its per-space plugin settings under the bare space key, and other apps can store keys there too.
- **App-owned namespace:** a namespace of your own per space, for example `com.example.teamboard:<space key>`. The copy
  and every read must use it. Values in an app-owned namespace are not in a space export, read `null` after a space
  import, and are not removed when the space is deleted (in tests on Confluence 10.2.15 and 11.0.0).
- **Space properties:** report only. The skill does not generate a copy into space properties; you design that copy
  and keep the code unchanged until it exists. One option, tried in a test on Confluence 10.2.15 and 11.0.0: the task
  copies each space's own values to the space-key namespace of plugin settings; later, an action that a system
  administrator triggers creates the space properties from that copy, first looking up each key and creating only
  keys that have no property yet (a second create of an existing key fails); on Confluence 11 the properties read
  back equal. In that test the action also worked when first run on Confluence 11, as long as the copy was in plugin
  settings. The task itself creates no space property: in tests, a caught failure of a space-property write inside
  the task rolled back the whole upgrade pass.

In tests on Confluence 10.2.15 and 11.0.0, deleting a space removed the plugin-settings rows whose namespace is exactly
the space key, and the space's properties, and left rows under an app-owned namespace such as
`com.example.app:<space key>`. A space export held the space-key namespace rows and the space properties, and no other
plugin-settings namespace; after a space import into a fresh instance, a value under an app-owned namespace read `null`.

Atlassian's Javadoc describes a Bandana space context as falling back to the global context (see
[`fallback-read`](#fallback-read)). A conversion must therefore read each space's own value only, never through that
fallback, or it copies global values into every space.

Test a conversion that visits every space on a copy of your largest customer site.

### `supplied-space-key`

Same as [`space-simple`](#space-simple), plus: the context is built from a string the code receives, not from a
`Space`. `ConfluenceBandanaContext(Space)` uses `space.getKey()` unchanged as the context key. The context string is
used exactly as the code supplies it; whether a string that differs from the stored space key in case finds the same
data has not been confirmed and can depend on your database. Decision `space-key-case`.

### `string-collection`

Findings: a `read.value` or `write.set` whose static type is a `List`, `Set`, `Map` or `Properties`. Store: plugin
settings, same namespace and key. Decision: `collection-shape`.

A `List<String>` written to plugin settings on Confluence 10.2.15 was read back with the same type and content on
11.0.0 and 11.1.0. The generated task copies a `List<String>` and a `Map<String,String>`. In tests on Confluence
10.2.15, the task copied a global `HashMap<String, String>` that was only in Bandana into plugin settings, and kept one
that Confluence 10.2 had already put there. After the upgrade, the app read the map on 11.0.0 with the same content.

The skill does not offer `copy-as-is` for a `LinkedHashMap`, `TreeMap` or `SortedMap`. Answer `convert` or
`report-only`, or change every read and write of the value to `Map` and stop relying on its order.

- Store only collections whose every element, and every map key and value, is a non-null `String`.
- Do not depend on the collection class or on trailing empty strings.

Plugin settings may already hold this key in an old form: in tests, values that Confluence 10.2.15 had stored through
Bandana's `setValue` were also in plugin settings under namespace = context string and the same key, with their Java
types (`Boolean`, `Integer`, `List`, `Set`, `Map`, `String`). When you change a value's form, treat a value of the old
form as missing or use a new key: in a test on Confluence 10.2.15 a `HashSet` found there made a `(String)` cast throw
`ClassCastException`.

### `unsupported-value`

Findings: a `read.value` or `write.set` whose type is outside String, Boolean, Integer, Long, `List<String>`,
`Map<String,String>`, `Set<String>` and `Properties`, including `unknown` and `unprovable` types. Decision
`value-format`, blocking, with no default.

Do not assume any value of these types is already in plugin settings.

Store only `String`, `Boolean`, `Integer`, `Long`, `List<String>` or `Map<String,String>` values in plugin settings. The
converted value is a `String` at the same namespace and key, in a form you choose:

- **The app's own codec** (`app-codec`): the conversion encodes each value and decodes it again before it stores it;
  a value that does not come back equal is skipped and reported, not copied.
- **A new String form** (`new-string-form`): you write the encoder and decoder.
- **Report only**: the value stays in Bandana.

In the 10.2 source, Confluence's default Bandana serializer is XStream, so the stored form of such a value is XStream
XML. Any other text form, the app's own codec included, is a new format for that value, and the scanner cannot prove
that a codec keeps every stored value. For example, a codec that joins fields with `;` and list items with `,` does
not round-trip a title or label that contains either character.

Do not use Jackson in code that must run on both Confluence 10.2 and 11: Jackson 2 (`com.fasterxml.jackson.core`,
`com.fasterxml.jackson.databind`) is on the 10.2.15 public package list and not on the 11.1.0 one, and Jackson 3
(`tools.jackson`) is on the 11.1.0 list and not on the 10.2.15 one. `ConfluenceJsonObjectMapper` is not public API.

### `xstream-class`

Same as [`unsupported-value`](#unsupported-value), plus: the value is an app class that Bandana stored through XStream,
usually allowed by an `<xstream-security>` module. Keep that module while any 10.2 code reads such values through
Bandana. On Confluence 11.0.0 the module was not enabled, while the plugin and its other modules were.

### `oversize-value`

Findings: none from source; a value's size is known only when it is read. Decision `large-or-growing`.

Keep each value's stored form at or under 90,000 characters: for a `String`, its length plus 18; for a list, set or
map, twice the total length of all elements, keys and values, plus 64 for each element and 64 more. A value that can
exceed that, or grows with users, spaces or entities, belongs in Active Objects or in one entry per entity. The skill
does not convert to Active Objects.

### `structured-data`

Same as [`oversize-value`](#oversize-value), plus: the value is a collection or map with non-`String` elements, keys or
values. Report only.

### `custom-context`

Findings: `read.value`, `write.*` or `read.keys` on a named `ConfluenceBandanaContext(<constant>)`, a
`NoParentBandanaContext(<constant>)`, or an app class that implements `BandanaContext` or `KeyedBandanaContext`
(`type.context-impl`). Decisions: `context-string`; `fallback-copy` for named contexts and for app contexts whose
`getParentContext()` does not return `null`; `value-format` when the context supplies its own serializer.

The skill does not yet convert values stored under a named or app-defined context automatically; it lists them as a
decision.

- Recommended namespace: the exact context string, same key. Take the string from the code that built the context,
  not from a guess: Atlassian's own first versions of one plugin's conversion read a context that differed from the
  one the plugin had written.
- Atlassian's 10.2.15 Javadoc describes `ConfluenceBandanaContext` as a context "which falls back to the global
  context if the key is not found". A named context therefore needs the two-step read of
  [`fallback-read`](#fallback-read).
- `NoParentBandanaContext` has no parent context, so its values need a single read.
- In the 10.2 source, the serializer for each Bandana read is taken from the context object, not from the stored row.
  A conversion must read through the app's own context object to get its values back in the form the app wrote.

A report item `code:<class>/-` with reason `context-unresolved` is a class whose Bandana use the scanner could not
reduce to a context and a key: an app context whose `getContextKey()` is not constant, a call whose context it could
not resolve, Bandana reached by reflection, Kotlin, Groovy or Scala code (read by type reference only), or a jar class
with no matching source. The skill changes nothing in such a class, and bridge verification fails while the class
refers to Bandana. Find its contexts and keys in the code, choose a store for each value with the
[table](#which-store), and list the class in the report.

### `key-listing`

Findings: `read.keys`. Decision `keys-enumeration`.

`ExtendedPluginSettings.getKeys()` is declared in both the 10.2.15 and the 11.1.0 API, and its package matches the
`com.atlassian.confluence.api.*` entry of both public package lists. Atlassian's bundled plugins replaced Bandana
`getKeys` calls with it. In tests on Confluence 10.2.15 and 11.0.0, an app built against 10.2.15 that imports
`ExtendedPluginSettingsFactory` listed with `getKeys()` the keys it had written to a namespace, and on 11.0.0 also the
keys it had written there on 10.2.15. In the `_GLOBAL` and space-key namespaces other code stores its own keys too, so
filter the listing by the app's key prefix there.

To list keys, import `ExtendedPluginSettingsFactory`; do not cast a `PluginSettingsFactory`. If the plugin imports both
`PluginSettingsFactory` and `ExtendedPluginSettingsFactory`, in any classes, put
`@Qualifier("extendedPluginSettingsFactory")` on every `PluginSettingsFactory` import; in tests an unqualified pair kept
the plugin from enabling on Confluence 10.2.15 and 11.0.0. A plugin that imports only `PluginSettingsFactory` needs no
qualifier: in the same tests it was enabled, and that qualifier without an `ExtendedPluginSettingsFactory` import kept
the plugin from starting.

### `fallback-read`

Secondary rule of a read site whose context has a parent (a space, a supplied string, a named
`ConfluenceBandanaContext`, or an app context whose `getParentContext()` is not `null`).

Atlassian's 10.2.15 Javadoc says `BandanaManager.getValue` gets the value "starting with the given context and looking
upwards", and that `ConfluenceBandanaContext` "falls back to the global context if the key is not found". Where the
app relied on that fallback, make it explicit in the migrated read:

```java
Object value = pluginSettingsFactory.createSettingsForKey(spaceKey).get(KEY);
if (value == null) {
    value = pluginSettingsFactory.createGlobalSettings().get(KEY);
}
```

A space or named context may store an empty value to override the global one. The conversion copies no empty value, and
the migrated two-step read then returns the global value for that context. This follows from the plugin-settings rules
and has not been run.

Move such a read only in the same change that copies the values for that namespace and key (see
[Copy before you move a read](decisions.md#copy-before-you-move-a-read)), and the global value of each key the read
falls back to: in the 10.2 source a space or named `ConfluenceBandanaContext` has the global context as its parent.
The generated conversion copies that global value too (`copy.fallbackGlobal` in
[plan-format.md](plan-format.md#planjson)), except for keys that a global site of the plan already copies to the same
plugin-settings key, and except for keys of a global site that the conversion does not copy: a report (a secret, or
an answer `report-only`, for example), a site with an open or held decision, or a site that an answer leaves without
a copy. Global sites are matched by the keys they cover, so a global listed-prefix site covers each literal key under
its prefix. Those global values stay in Bandana, as the global site's handling says. The space or named site is still
converted and its read moved, so for a space or context with no value of its own under those keys the migrated read
finds no value: `report.md` says so on the site's "Changed" line, and the conversion's outcome line names the site as
well as the global site. If the app needs those values, change the global site's answer. While the site's copy is
not generated, the read stays unchanged.

### `write`

Secondary rule of a site with `write.set` or `write.remove` findings. Decision `empty-value` where a literal `null` or
`""` is written.

The 10.2.15 `BandanaManager` declares only `getValue` and `getKeys`, so source that calls `setValue` or `removeValue`
was last built against an older API and does not compile against Confluence 10.2.15. A write moves to `put` or `remove`
on the site's destination, together with its reads. Never store `null` or an empty `String`; the `empty-value` decision
records what such a write meant.

### `existing-new-store`

Findings: `store.same-site` (app code that already calls `get`, `put` or `remove` on the plugin-settings namespace and
key of a Bandana site). Decision `existing-new-store`, blocking.

The public `BandanaManager` on Confluence 10.2.15 has no write method, so a conversion cannot remove the old Bandana
row. If the conversion copies only what is missing, a value that a user deleted in plugin settings comes back from that
row. Choose to skip the copy for this site, copy if missing (accepting that consequence), or overwrite.

### `settings-manager`

Findings: `legacy.settings-manager`. Store: global plugin settings, key `plugin.settings.<plugin key>`. Decision
`value-format`.

`SettingsManager.getPluginSettings` and `updatePluginSettings` are absent from `SettingsManager` in Confluence 10.2.15,
so this source does not compile against 10.2.15. Atlassian's newcode macro plugin replaced them with
`createGlobalSettings()` and the key `"plugin.settings." + PLUGIN_KEY`, the same key string the removed methods used.

### `internal-api-or-sql`

Findings: `type.internal`, `sql.bandana`, a persisted `type.record`. Report only.

On Confluence 10.2.15 the internal package `com.atlassian.bandana.dmz` was filtered for a third-party plugin (a
`DmzResolverHook` warning names it). The other internal packages (`com.atlassian.bandana.impl`,
`com.atlassian.confluence.setup.bandana.persistence`) are not on the public package list. None of them exists in
Confluence 11.1.0. The `BANDANA` table was still present after a default upgrade to 11.0.0 and to 11.1.0, but the
skill offers no route that reads it there.

### `internal-write-path`

Same as [`internal-api-or-sql`](#internal-api-or-sql), plus: the code writes through `BandanaManagerInternal`,
`DefaultBandanaManager` or a `bandanaManager` lookup by name. These declare the Bandana write methods that the public
`BandanaManager` lacks on 10.2. Never recommend them; move the data to its store instead.

### `bandana-type-no-data`

Findings: `type.record` used as a value holder; `type.serializer` called directly by app code. Changed.

`ConfluenceBandanaRecord` and `BandanaSerializer` are in packages Confluence 11.1.0 does not contain. When the code
uses them only to hold or encode values and stores nothing through them, replace them with app-owned types:

- a record class of the app with the same accessors;
- the app's own codec class with the same encode and decode methods. A class that implements `BandanaSerializer` for a
  Bandana context stays until that context's data is converted.

These edits carry no stored data, so they need no copy.

### `long-key`

Findings: `hint.long-key` (a constant key over 100 characters, or a key built at run time). Decision `key-scheme`.

Keep keys at or under 100 characters. A key built at run time can grow beyond that; choose a shorter or hashed key
scheme, and copy the values to it.

### `acquisition`

Secondary rule of a site whose class gets `BandanaManager` (`acquire.*` findings). Changed only when every site of
the class is changed.

Replace the acquisition in the class's existing style:

- Spring Scanner: `@ComponentImport PluginSettingsFactory` on the constructor parameter. If the plugin also imports
  `ExtendedPluginSettingsFactory`, in any class, add `@Qualifier("extendedPluginSettingsFactory")` to that parameter
  (see [`key-listing`](#key-listing)); in tests an unqualified pair kept the plugin from enabling.
- A class that already looks services up: `ComponentLocator.getComponent(PluginSettingsFactory.class)`.
- Spring XML or descriptor wiring: a `ComponentLocator` lookup, and remove the Bandana reference from the XML or the
  descriptor.

Confluence exports its plugin-settings factory under both `PluginSettingsFactory` and `ExtendedPluginSettingsFactory`.
Remove a class's Bandana acquisition only when every site the class serves is migrated (see
[Keep the lookup until every use is migrated](decisions.md#keep-the-lookup-until-every-use-is-migrated)).

### `direct-xstream`

Findings: `xstream.direct`. Report only.

Direct XStream use is a separate migration. The Confluence 11.1.0 WAR contains no XStream jar, apart from a private
copy inside one bundled plugin, and `com.atlassian.confluence.setup.xstream` is on the 10.2.15 public package list and
matches nothing on the 11.1.0 list. Finish any conversion that needs XStream on Confluence 10.2.

## Warnings

Warnings are listed in `plan.json` under each site's `warnings` and in the report. None of them blocks a site.

| Warning | Meaning | What to do |
|---|---|---|
| `empty-string-write` | A literal `""` is written | Never store an empty `String`; answer `empty-value` |
| `null-write` | A literal `null` is written | Never store `null`; answer `empty-value` |
| `early-read` | A Bandana read in a constructor, `onStart`, `afterPropertiesSet`, `@PostConstruct` or an event listener | Make the migrated read tolerate an empty store, and never fall back to Bandana there. Until the conversion task has run, never write a default to the new store there: such a value takes the place of the Bandana value ([bridge-release.md](bridge-release.md#release-lines)). Do not keep a value read there for later use unless the task refreshes it: in a test on Confluence 10.2.15, at a start the plugin was enabled about 2 seconds before its upgrade task ran, and a component that read the new store once at enable saw it empty and stayed stale after the task had copied the values |
| `dash-in-key` | A `-` in a context or key literal | Listed for review only |
| `ordered-collection` | An ordered map or set, or a list that may end in `""` | Do not depend on the collection class or on trailing empty strings; answer `collection-shape` |
| `space-loop` | The conversion would visit every space | Test it on a copy of your largest customer site |
| `existing-upgrade-task` | The module already has a plugin upgrade task | Number the conversion task above every existing task |
| `plugin-key-mismatch` | A task's `getPluginKey()` literal differs from `Atlassian-Plugin-Key` | Return the `Atlassian-Plugin-Key` value |
| `non-positive-build-number` | A task returns 0 or less from `getBuildNumber()` | Use build number 1 or more |
| `date-style-build-number` | A task uses a date-style build number such as `yyMMddHHmm` | `getBuildNumber()` returns an `int`; pick a small number above every existing task |
| `json-library` | Jackson or `ConfluenceJsonObjectMapper` in a file that uses Bandana | Do not use them in code that must run on both 10.2 and 11 ([`unsupported-value`](#unsupported-value)) |
| `content-property` | `ContentPropertyService` or `ContentPropertyManager` near Bandana use | Content properties belong to one content entity and have no space or global scope; not a destination for global or space data |
| `namespace-method` | `createSettingsForNamespace` | It is not in the 10.2.15 API; use `createSettingsForKey` |
| `velocity-template` | A Velocity template mentions Bandana | Check what the template reads; the scanner does not follow template expressions |
| `test-scope-only` | Every finding of the site is in test sources | Listed only; test sources never make a module applicable |

## Confluence-owned keys

The API that owns this data, for each key Confluence itself stored in Bandana. The skill names it and changes
nothing.

| Key | The API that owns this data |
|---|---|
| `atlassian.confluence.settings` | `GlobalSettingsManager` |
| `atlassian.confluence.space.settings` | `SpaceSettingsManager` |
| `atlassian.confluence.colour.scheme` | `ColourSchemeManager` |
| `atlassian.confluence.theme.settings` | `ThemeManager` |
| `atlassian.confluence.shortcut.links` | `ShortcutLinksManager` |
| `atlassian.confluence.smtp.mail.accounts` | `ConfluenceMailServerManager` |
| `atlassian.confluence.space.mailaccounts` | `SpacePropertyService` (a raw space property; no typed API) |
| `atlassian.confluence.css.resource.counter` | `CssResourceCounterManager` |
| `atlassian.confluence.css.resource.custom` | `StylesheetManager` |
| `atlassian.confluence.user.macros` | `UserMacroLibrary` |
| `plugin.manager.state.Map` | `PluginAccessor` |
| `atlassian.confluence.user.resources` | none |
| `atlassian.confluence.util.http` | none |

Keys that start with `plugin.settings.` are app-owned data, not Confluence's: in the 10.2.15 source no Confluence code
uses the `ConfluenceBandanaKeys.PLUGINS_SETTINGS_PREFIX` constant, and bundled plugins use the prefix only inside their
own plugin-settings keys. They follow [`settings-manager`](#settings-manager).
