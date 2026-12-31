---
skill: confluence-bandana-migrate
skill-sha256: d59b19337986
---

# Migrate a Confluence app off Bandana for Confluence 11

Confluence 11 removes Bandana: the packages `com.atlassian.bandana` and
`com.atlassian.confluence.setup.bandana`, with `BandanaManager`,
`ConfluenceBandanaContext`, the Bandana contexts, serializers and records. On
Confluence 11 there is no Bandana API, and Atlassian's documentation says direct
access to the Bandana database table is no longer possible, so the data your
app stored in Bandana has to be converted while the site still runs Confluence
10.2. This page covers finding your Bandana usage, choosing a supported store
for each value, converting the stored data on Confluence 10.2, and releasing a
version for Confluence 11 that contains no Bandana code. The
[last section](#use-the-skill) describes the `confluence-bandana-migrate`
skill. Statements about Confluence 11 classes, packages and bundled apps were
checked against Confluence 11.1.0; each test result names the versions it was
observed on.

## Is my code affected?

Search your source, descriptors and Spring XML, then check the built jar:

```bash
git grep -n -E 'com\.atlassian\.(bandana|confluence\.setup\.bandana)|BandanaManager|ConfluenceBandana|BandanaSerializer|bandanaManager|BANDANA'
unzip -p target/<plugin>.jar META-INF/MANIFEST.MF
javap -v -p -cp target/classes <class> | grep -E 'com/atlassian/(bandana|confluence/setup/bandana)'
```

Your app is affected if the search finds executable code, a descriptor or
Spring XML that uses either package, if the built manifest's `Import-Package`
lists either package, or if `javap` shows a Bandana name in the constant pool
of any class. Hits only in comments do not count. Look for these shapes too:

- `BandanaManager` reached without a typed import: setter injection, a
  container lookup by the bean name `bandanaManager`, an `<osgi:reference>` or
  `<component-import>` in XML, Kotlin or Groovy code.
- Your own classes that implement `BandanaContext`, `KeyedBandanaContext`,
  `BandanaSerializer` or `BandanaSerializerFactory`.
- `SettingsManager.getPluginSettings` and `updatePluginSettings`. In older
  Confluence versions these stored their value in Bandana, in the global
  context under the key `plugin.settings.<pluginKey>`. Neither method is in
  the Confluence 10.2.15 API.
- SQL against the `BANDANA` table.
- Keys that Confluence itself owns: constants of `ConfluenceBandanaKeys`, or
  literals such as `atlassian.confluence.settings`.

A clean source search is not enough on its own. The built jar also contains
embedded libraries and generated code, so check its manifest and classes as
well.

You can skip this migration when the search and the jar check find nothing.
Bamboo's `com.atlassian.bamboo.bandana` is a Bamboo API and not part of this
migration. Confluence Cloud apps are out of scope. Code that uses XStream
directly (`ConfluenceXStreamManager`, `com.thoughtworks.xstream`) is a separate
migration; this one covers values that Bandana stored with XStream.

## Before you start

- **Plan the release route.** Either one release that converts the data on
  Confluence 10.2 and also loads on 11, or two lines: a 10.2-line release that
  converts the data and an 11-line release that contains no Bandana code at
  all. Atlassian shipped several of its own bundled apps as two lines: the
  versions bundled with Confluence 10.2.15 contain a Bandana upgrade task, and
  the versions bundled with 11.1.0 do not. One release is the route the skill
  generates ([step 4](#4-release-the-conversion)); this guide's manual steps
  build two lines. Either way, this guide calls the release that converts the
  data the 10.2-line release, and your customers have to install it, and let
  its conversion run, before they upgrade Confluence to 11.
- **Know the supported versions.** Atlassian's documentation says that upgrades
  to Confluence 11.0 are supported from 10.2.13 or later, that Confluence 10.2
  supports only Java 21, and that Confluence 11 runs only on Java 25.
- **Build the 10.2-line release against Confluence 10.2.** Declare
  `com.atlassian.confluence:confluence:10.2.x` at `provided` scope and compile
  for Java 21 bytecode. That dependency brings in `confluence-bandana` at
  `provided` scope. A plugin compiled for Java 21 was enabled both on
  Confluence 10.2.15 running Java 21 and on 11.0.0 and 11.1.0 running Java 25.
  Every library the release bundles must run on Java 21 too. For example,
  Blocklist XStream adapter 5.0.2 is compiled for Java 25, so a release that
  bundles it cannot be the one jar for both versions.
- **With two lines, build the 11-line release against Confluence 11.** The
  Confluence 11.1.0 artifacts contain no Bandana classes. With one release, the
  one jar is the 10.2-line release, built against Confluence 10.2.
- **Get a test site with real Bandana data.** The Confluence 10.2.15
  `BandanaManager` declares only `getValue(BandanaContext, String)` and
  `getKeys(BandanaContext)`, and Atlassian's documentation calls Bandana
  read-only from Confluence 10.0. You cannot create Bandana data on 10.2
  through the public API, so you need a site that already has it. Use a copy
  of a site that ran Confluence 9 with your app. If you have none, install
  Confluence 9.x and the release of your app that stored data in Bandana,
  create data through your app's own UI or REST API, upgrade that instance to
  Confluence 10.2.13 or later, and copy its home directory and database before
  each test. Confluence 10 also ran a one-time copy at upgrade; do not assume it
  copied any particular key. Treat whatever you find in plugin settings
  afterwards as a fact about your instance, not as a rule.
- **List your Bandana data.** For every read and write, note the class, the
  context (global, a space, a named string or your own context class), the key
  and the Java type of the value.
- **Know how your plugin registers components.** Note whether it uses Spring
  Scanner, and which upgrade tasks it already has and their build numbers.
- **Convert a transformed plugin first.** If your plugin has no
  `Atlassian-Plugin-Key` in its manifest, convert it with
  [`transformerless-plugin-conversion`](transformerless-plugin-conversion.md)
  first: Confluence 11 no longer transforms plugins. On Confluence 11.0.0 such
  a jar is refused when uploaded, and one already installed is not loaded.

## Migrate

### 1. Choose a store for each value

Keep the Bandana key and use the Bandana context string as the plugin-settings
namespace unless you have a reason to change them. The skill's
[store table](../skills/confluence-bandana-migrate/references/choose-store.md#which-store)
has one section per case.

| If the value is | Store it in | Notes |
|---|---|---|
| Global, a `String` or `List<String>` | `pluginSettingsFactory.createGlobalSettings()`, same key | A `String` and a `List<String>` stored this way on Confluence 10.2.15 were read back with the same type and value on 11.0.0 and 11.1.0 after the upgrade. |
| Global, a `Boolean`, `Integer`, `Long` or `Map<String, String>` | `createGlobalSettings()`, same key | In tests, global `Boolean`, `Integer` and `Long` values and a global `HashMap<String, String>` written on Confluence 10.2.15 read back on 11.0.0 and 11.1.0 with the same Java type and value. |
| Per space, with the context built from a `Space` or its key | `createSettingsForKey(space.getKey())`, same key; or a namespace of your own; or space properties | Confluence uses the bare space key as the plugin-settings namespace for its own per-space settings. In tests on Confluence 10.2.15 and 11.0.0, deleting a space removed the plugin-settings rows whose namespace is exactly the space key, and the space's properties, and left rows under an app-owned namespace such as `com.example.app:<space key>`. A space export held the space-key namespace rows and the space properties, and no other plugin-settings namespace; after a space import into a fresh instance, a value under an app-owned namespace read `null`. If you choose space properties (`SpacePropertyService`), you design that copy yourself. |
| Under `new ConfluenceBandanaContext("<string>")`, `new NoParentBandanaContext("<string>")`, or your own context class | `createSettingsForKey("<that exact string>")`, same key | Atlassian's bundled apps moved such data to a namespace with the same string. Take the string exactly from the code that wrote the data: one of Atlassian's own upgrade tasks read the wrong context in its first development versions. |
| Any other type (your own class, `Date`, an enum), or a value written by your own `BandanaSerializer` | a `String` in plugin settings, same namespace and key, in a form you choose | Bandana stored these as text from a serializer: XStream XML by default, or your serializer's own text. The new form is your decision; check that every value survives a round trip before you store it. |
| A key list from `getKeys(context)` | `ExtendedPluginSettings.getKeys()` on the same namespace | It is in the Confluence 10.2.15 and 11.1.0 APIs, and Atlassian's bundled apps made this swap. In tests on Confluence 10.2.15 and 11.0.0, an app built against 10.2.15 that imports `ExtendedPluginSettingsFactory` listed with `getKeys()` the keys it had written to a namespace, and on 11.0.0 also the keys it had written there on 10.2.15. Import `ExtendedPluginSettingsFactory` to get it; do not cast a `PluginSettingsFactory`. If your plugin also imports `PluginSettingsFactory`, qualify that import ([step 2](#2-move-your-apps-reads-and-writes-to-the-new-store)). Filter by your own key prefix in shared namespaces (below). |
| Read or written through `SettingsManager.getPluginSettings` | `createGlobalSettings()`, key `plugin.settings.<pluginKey>` | This is the replacement Atlassian made in its own code. The stored form is your decision. |
| Per user (one context per user, or user names in keys) | `UserPreferences` or SAL `UserSettingsService` | `UserPreferences` stores `String`, `Boolean` and `Long` values. |
| A secret | no public secret store on Confluence 10.2 | Confluence 11.1.0 exports `com.atlassian.secrets.api.plugins`; Confluence 10.2.15 has no public secret API. |
| Large, or a single key that grows with users, spaces or other entities | Active Objects, or one entry per entity | Your design. |
| A key that Confluence owns | the Confluence API that owns this data | Never read the same key from plugin settings instead: Confluence has moved some of its own data, such as user macros and custom stylesheets, to dedicated tables. See the [owned keys](../skills/confluence-bandana-migrate/references/choose-store.md#confluence-owned-keys). |
| Through internal Bandana types (`com.atlassian.bandana.dmz`, `com.atlassian.bandana.impl`, `DefaultBandanaManager`) or SQL on `BANDANA` | none | Not supported. Confluence 10.2.15 kept `com.atlassian.bandana.dmz` from a third-party plugin, and does not export the `impl` and `persistence` packages. |
| `ConfluenceBandanaRecord` used as a value holder, or a `BandanaSerializer` you call directly | a class of your own with the same accessors, or a plain codec class | No stored data is involved. |

For every value in plugin settings:

- Store only `String`, `Boolean`, `Integer`, `Long`, `List<String>` or
  `Map<String, String>` values, with no null element.
- Keep keys at or under 100 characters.
- Keep each value's stored form at or under 90,000 characters: for a `String`,
  its length plus 18; for a list, set or map, twice the total length of all
  elements, keys and values, plus 64 for each element and 64 more.
- Never store null or an empty `String`; treat them as "not storable".
- Do not depend on the collection class or on trailing empty strings.
- Use `createSettingsForKey`. `createSettingsForNamespace` is not in the
  Confluence 10.2.15 API: in a test, an app built against Confluence 11.0.0
  that calls it was enabled on 10.2.15, and every call failed there with
  `NoSuchMethodError`.
- In `_GLOBAL` and in space-key namespaces, prefix your keys and filter key
  lists by that prefix. SAL's `PluginSettingsFactory` documentation says the
  global namespace is shared by every component of the product and that other
  apps may store settings in a space-key namespace.
- Confluence 11 does not offer apps the Jackson 2 packages
  `com.fasterxml.jackson.core` and `com.fasterxml.jackson.databind`; it offers
  Jackson 3 (`tools.jackson`) instead. See
  [`jackson-3-migrate`](jackson-3-migrate.md) before you pick JSON as a stored
  form. `ConfluenceJsonObjectMapper` is not a public API.

### 2. Move your app's reads and writes to the new store

Do this in the 10.2-line release, so that only the conversion task reads
Bandana.

```java
// Before
String title = (String) bandanaManager.getValue(ConfluenceBandanaContext.GLOBAL_CONTEXT, TITLE_KEY);
// After
String title = (String) pluginSettingsFactory.createGlobalSettings().get(TITLE_KEY);
```

Atlassian made this swap in its own code with the same key strings.
Replace the `BandanaManager` field or parameter with `PluginSettingsFactory`
in the style the class already uses, for example
`@ComponentImport PluginSettingsFactory`. Confluence exports its plugin
settings factory under both `PluginSettingsFactory` and
`ExtendedPluginSettingsFactory`. If your plugin imports both, in any classes,
put `@Qualifier("extendedPluginSettingsFactory")` on every
`PluginSettingsFactory` import: in tests an unqualified pair kept the plugin
from enabling on Confluence 10.2.15 and 11.0.0. A plugin that imports only
`PluginSettingsFactory` needs no qualifier.

A Bandana read through a space context, or through any
`ConfluenceBandanaContext` whose key is not `_GLOBAL`, returned the global value
when that context had none. The 10.2.15 Javadoc of `BandanaManager.getValue`
documents the lookup in the parent context, and in Confluence 10.2's code the
parent of every such context is the global context. To keep that behaviour,
read your own namespace first and then the global one:

```java
// Before
String columns = (String) bandanaManager.getValue(new ConfluenceBandanaContext(space), COLUMNS_KEY);
// After
Object own = pluginSettingsFactory.createSettingsForKey(space.getKey()).get(COLUMNS_KEY);
String columns = (String) (own != null ? own : pluginSettingsFactory.createGlobalSettings().get(COLUMNS_KEY));
```

A read through `NoParentBandanaContext`, or through your own context class whose
`getParentContext()` returns null, becomes a single read.

Writes become `put` and `remove` on the new store. If your source still calls
`setValue` or `removeValue`, it was last built against an API older than
Confluence 10.0.1, which removed both methods from `BandanaManager`. These
members are not in the Confluence 10.2.15 API either: the three-argument
`getValue(context, key, lookUp)`, `ConfluenceBandanaContext.getSpaceKey()` and
`isGlobal()`, and `SettingsManager.getPluginSettings` and
`updatePluginSettings`. Where the old code called `getValue` with
`lookUp = false`, Atlassian replaced the call with a read through
`new NoParentBandanaContext(<context string>)`.

Readers must work while the new store is still empty, for example before the
conversion task has run. After the migration, read only the new store.

Until the conversion task has run, for example until a marker key that your
task writes when it finishes is present, your app must not write defaults to
the new store and should not save settings to it. If it has to save, it should
write only the fields the user changed. A value written to the new store before
the conversion runs takes the place of the Bandana value: the task keeps every
value it finds in the new store and does not copy the Bandana value for that
key, and a later copy-if-missing task does not copy it either. Two common
causes are a settings form that shows empty fields and is saved again, and code
that stores a default when a read returns null.

### 3. Write the conversion task

The conversion is a SAL `PluginUpgradeTask` in the 10.2-line release; Atlassian's
"Preparing for Confluence 10.0" page tells vendors to migrate their data with
one. Atlassian's own 10.2-line apps register theirs with Spring Scanner, as a
`@Component` with `@ExportAsService(PluginUpgradeTask.class)`, take
`BandanaManager` as a `@ComponentImport` constructor parameter, read through
`getValue` and `getKeys`, and write to plugin settings. Confluence collects every
OSGi service that a plugin publishes under
`com.atlassian.sal.api.upgrade.PluginUpgradeTask`.

```java
@Component
@ExportAsService(PluginUpgradeTask.class)
public class BoardSettingsUpgradeTask implements PluginUpgradeTask {
    private static final Logger log = LoggerFactory.getLogger(BoardSettingsUpgradeTask.class);
    private static final String TITLE_KEY = "com.example.teamboard.title";
    private final BandanaManager bandanaManager;
    private final PluginSettingsFactory pluginSettingsFactory;

    public BoardSettingsUpgradeTask(@ComponentImport BandanaManager bandanaManager,
                                    @ComponentImport PluginSettingsFactory pluginSettingsFactory) {
        this.bandanaManager = bandanaManager;
        this.pluginSettingsFactory = pluginSettingsFactory;
    }

    @Override public int getBuildNumber() { return 1; }    // above every other task of this app
    @Override public String getPluginKey() { return "com.example.teamboard"; }
    @Override public String getShortDescription() { return "Copy board settings from Bandana to plugin settings"; }

    @Override
    public Collection<Message> doUpgrade() {
        int copied = 0, kept = 0, skipped = 0;
        PluginSettings global = pluginSettingsFactory.createGlobalSettings();
        if (global.get(TITLE_KEY) != null) {
            kept++;                                          // never overwrite the new store
        } else {
            Object value = bandanaManager.getValue(ConfluenceBandanaContext.GLOBAL_CONTEXT, TITLE_KEY);
            if (value instanceof String && !((String) value).isEmpty()) {
                global.put(TITLE_KEY, value);
                copied++;
            } else if (value != null) {
                skipped++;                                   // log the key and the reason
            }
        }
        log.warn("Board settings migration finished: copied={}, kept={}, skipped={}", copied, kept, skipped);
        return List.of();
    }
}
```

Rules for the task:

1. Return the plugin key of your `Atlassian-Plugin-Key` from `getPluginKey()`.
2. Use a build number of 1 or more, above every other upgrade task of your
   plugin. It is an `int`: a date-style number such as `yyMMddHHmm` does not fit.
3. Read the new store first and copy only what is missing. Never write to or
   delete from Bandana; the public `BandanaManager` has no method for it. Until
   the task has run, the rest of your app must not write defaults to the new
   store and should write only the fields a user changed; see the end of
   [step 2](#2-move-your-apps-reads-and-writes-to-the-new-store).
4. Copy only values of the type you expect, and check each value against the
   limits in step 1 before you call `put`. Wrap each value's read, conversion
   and `put`, record the key and the exception of a value that fails, and go
   on with the next value. In a test on Confluence 10.2.15 with an H2
   database, a caught failure of a plugin-settings call (a key over 100
   characters, a value over the size limit, a `get` or `put` over a stored
   value that could not be read) did not undo the upgrade pass: SAL recorded
   the task as done and did not run it again. The task then returns success,
   the outcome line reports its key and the exception, and the value stays
   only in Bandana; to copy it later, see "Values the conversion did not copy"
   in [step 4](#4-release-the-conversion).
5. For a conversion to a new `String` form, decode the text you are about to
   store and compare it with the value you read. Skip and report a value that
   differs. In a test, comparing the decoded value field by field refused a
   label containing a comma and a title containing a semicolon that a
   comparison of the re-encoded text would have let through.
6. For a space or a named context, do not read through a parented
   `ConfluenceBandanaContext`. By Confluence 10.2's code and the documented
   contract of `getValue`, such a read answers a missing value with the global
   one, so it can copy a global value into every space or named namespace.
   `NoParentBandanaContext` is the public context class with no parent, and
   Atlassian's own tasks read through it. In a test on Confluence 10.2.15 with
   `String` values in current spaces and in named string contexts, reading each
   context through `NoParentBandanaContext(<context string>)`, and copying only
   keys that `getKeys` lists for that context, copied only each context's own
   values. A read through the parented context copied the global value into
   contexts that lacked the key, and a parented read with the `getKeys` check
   still did so for a listed value that could not be read. Archived spaces and
   contexts that have their own serializer were not part of that test, and a
   read through `NoParentBandanaContext(<context string>)` does not use the
   serializer of your own context class (rule 7). Test your copy with a key that
   exists in the global context and in only some spaces. Also copy the global
   value of each key such a read falls back to into global plugin settings,
   under the key the migrated read looks up, unless the task already copies it
   as a global value: the two-step read finds it only there. In a test on
   Confluence 10.2.15, a conversion that copied only each space's own values
   left those global values only in Bandana, and on 10.2.15 and 11.0.0 the
   app's two-step read then returned no value for a space that had none of its
   own.
7. For your own context class, read through an instance of that class: Bandana
   takes the serializer from the context object, not from the stored row. Keep
   your `<xstream-security>` module in the 10.2-line release while the task reads
   your own classes. In a test on Confluence 10.2.15, an upgrade task read the
   app's own class through Bandana with that module in place, when the app was
   installed at product start.
8. To visit every space, take the union of `SpaceManager.getAllSpaceKeys(status)`
   over every `SpaceStatus` value; `getAllSpaces()` is deprecated for removal.
   Spaces that are archived or have no status may be missed; check your site.
   Atlassian had to batch one of its own tasks after it went through every space
   in one long transaction, so test the task on a copy of your largest customer
   site.
9. Do not write space properties, Active Objects or other Confluence services
   from the task. In tests on Confluence 10.2.15 and 11.0.0, a caught failure of
   a space-property write inside the task rolled back the whole upgrade pass of
   the app, its earlier tasks' build numbers included, and the upgrade tasks of
   other apps after it in that start did not run. A caught failure of an Active
   Objects transaction inside the task rolled back that task's writes and its
   build number, and the task ran again at the next start.
10. Log the outcome at `WARN`, with counts of copied, kept, skipped and failed
    values and a reason for each skip. SAL logs a task that succeeded at
    `INFO`, and the log configuration that ships in Confluence 10.2.15,
    11.0.0 and 11.1.0 does not show those lines.
11. Return an empty collection.

SAL's `PluginUpgradeManager` documentation guarantees only that upgrade tasks
run when the plugin system is initialized, not when a plugin is enabled or
updated. In tests on Confluence 10.2.15 and 11.0.0, a first install through
UPM into a running instance ran the app's upgrade tasks during the install. In
tests on 10.2.15, an upload through UPM over an installed earlier release that
had no upgrade task (bundled at start, or uploaded earlier through UPM) also ran
the new release's upgrade task during the upload. An upload over an earlier
release was not tried on 11.0.0. If the outcome line has
not appeared after an install, restart Confluence. Until the outcome line has
appeared, the write rule at the end of
[step 2](#2-move-your-apps-reads-and-writes-to-the-new-store) applies.

### 4. Release the conversion

- **One release.** This is the route the skill generates (its `bridge` release
  mode): the release that converts the data is also your release for
  Confluence 11. Its built manifest imports both Bandana packages with
  `resolution:=optional`, and only the reader class the skill generates names a
  Bandana type. In tests on Confluence 10.2.15 and 11.0.0 with jars that the
  skill generated, installed at product start, on an H2 database: the jar
  converted the values it covers on 10.2.15; after that site was upgraded, the
  same jar was enabled on 11.0.0 with no Bandana class error, read the
  converted values and did not run the task again; and on a 10.2.15 site that
  was upgraded to 11.0.0 without it, its task found no Bandana and was marked
  done, and the values that existed only in Bandana were missing. Both upgrade
  results were seen again on 11.1.0, for a plugin's global values. A generated
  task installed through UPM was not tried. This guide does not describe how to
  write such a jar by hand: a task written as in
  [step 3](#3-write-the-conversion-task) belongs in a 10.2-line release of two
  lines. Retire the conversion only in a later release, as the 11-line release
  below does.
- **Two lines: the 10.2-line release** carries the task and your migrated code.
  Publish it for Confluence 10.2 only. On Confluence 11, a jar that imports a
  Bandana package without `resolution:=optional` is not enabled, and one that
  imports them optionally fails at the first Bandana class it loads.
- **Two lines: the 11-line release** deletes the task, every Bandana reference,
  both Bandana entries of `Import-Package` and any `<xstream-security>` module.
  Number every later upgrade task above the 10.2-line task: SAL skips a task
  whose build number is not above the number it stored for your plugin. The
  stored build number cannot tell the 11-line release whether the 10.2-line task
  ever ran on that site. List the release for Confluence 11 as compatible with
  Confluence 11 only. On a 10.2 site that never ran the 10.2-line release it
  converts nothing, and once the site is on 11 the app cannot read data that
  existed only in Bandana. What UPM or the Marketplace offer a Confluence 10.2
  site has not been checked.
- **Publish the customer order yourself.** Atlassian's pages give the upgrade
  order at product level only and do not say which app release to install on
  Confluence 10.2. For apps that are compatible once both are updated, UPM's
  compatibility check tells administrators to upgrade the application and then
  the app, which is the wrong order here. Put this in your release notes:

  > Install the release that converts the app's data on Confluence 10.2 before
  > you upgrade Confluence to 11. Atlassian's documentation says that data must
  > be migrated before the upgrade, and that upgrades to 11.0 are supported from
  > Confluence 10.2.13 or later. On Confluence 11 there is no Bandana API, and
  > Atlassian's documentation says direct access to the Bandana database table
  > is no longer possible.

- **Values the conversion did not copy.** Once SAL has stored the task's build
  number, the same release does not run that task again. Values the outcome line
  reports as skipped, unreadable or failed stay only in Bandana. On Confluence
  10.2.15, a space import whose export holds Bandana rows under the space key,
  for example an export taken before the migration, brought those rows in after
  the task had run. The import ran Confluence's own copy for the imported space
  keys and no plugin upgrade task, so the app's converted key stayed absent
  while the Bandana value was still readable. In that test the same conversion,
  run on demand afterwards, converted the value: offer administrators a way to
  run the conversion for imported spaces on Confluence 10.2. To recover values
  that were not copied, fix the cause, then publish a later 10.2-line release
  with a higher-numbered task that copies only the keys that the first task's
  outcome line reported as not copied. Reuse the copy-if-missing parts of the
  old task's code, never an overwrite. A new copy-if-missing pass over every key
  also restores values that users removed through the new store since the first
  pass, because their Bandana rows are still there. This follows from the
  records of the first conversion and has not been run as a remedy release.
- **Rollback.** The task reads through the public `BandanaManager`, which has no
  method that changes or removes Bandana data, so the migration does not change
  or remove your app's Bandana data on 10.2. Values your app writes after the
  migration exist only in the new store: in a test, an older release started on
  Confluence 10.2 in place of the new one did not see them. After an upgrade to
  Confluence 11.0.0 or 11.1.0 the `BANDANA` table and its rows were still there,
  but on Confluence 11 there is no Bandana API, and Atlassian's documentation
  says direct access to the Bandana database table is no longer possible, so the
  table is not a rollback path.

### Cases that need judgment

- **Space values.** Which store, and whether the old fallback to the global
  value has to stay. The stores differ in what happens when a space is deleted
  or exported.
- **Named contexts and your own context classes.** Which namespace holds them,
  and whether a parent context's values belong to them.
- **The stored form of other types.** Which `String` form, written by which
  code, and what to do with a value that does not survive the round trip.
- **Collections.** `Set<String>`, `Properties`, raw or wildcard types, ordered
  collections, and lists that can end in `""`.
- **Empty values.** What a null or empty value written by the old code meant.
- **Keys.** A prefix, a key over 100 characters, or keys built at run time.
- **Key lists.** How the app lists its keys after the migration.
- **An app that already uses the same plugin-settings key**, for example after
  an earlier release moved its writes without a conversion. Copy-if-missing would
  bring back a value a user deleted there, because the Bandana value is still in
  place. Decide whether to skip the copy, copy if missing, or overwrite.
- **Per-user values, secrets, and large or growing values.**
- **A module that compiles against a Confluence version below 10.2.** Whether
  the 10.2-line release may raise it.

### Things that do not work

- **Converting on Confluence 11.** There is no Bandana API there, and
  Atlassian's documentation says direct access to the Bandana database table is
  no longer possible and that the migration must be complete before the
  upgrade.
- **Bandana in a class the plugin creates at start, in a release meant for 11.**
  On Confluence 11.0.0, a plugin whose Spring context referenced a Bandana type
  at start was disabled, even with optional imports.
- **Mandatory Bandana imports in a release meant for 11.** The plugin is not
  enabled.
- **Internal Bandana types for writes** (`BandanaManagerInternal`,
  `DefaultBandanaManager`, the `bandanaManager` bean by name). Confluence 10.2.15
  kept `com.atlassian.bandana.dmz` from a third-party plugin, and all of them
  are gone in 11.
- **Editing or deleting `BANDANA` rows.**

## Verify

Static checks, for each release:

```bash
mvn -pl <plugin-module> -am clean verify
unzip -p target/<plugin>.jar META-INF/MANIFEST.MF
javap -v -p -cp target/classes <class> | grep -E 'major version|com/atlassian/(bandana|confluence/setup/bandana)'
```

- The 10.2-line release builds against Confluence 10.2.x, its classes show
  `major version: 65` (Java 21) or lower, and its manifest has
  `Atlassian-Plugin-Key` and imports every Bandana package that the task uses. A
  missing entry is a failure, not a pass. In a test on Confluence 10.2.15, a
  release whose built manifest left the Bandana packages out could not load
  Bandana classes; its task reported that there was nothing to convert, SAL
  recorded it as done, and at the next start after the imports were fixed it
  did not run.
- With one release, that jar is the only one: its manifest imports both
  Bandana packages with `resolution:=optional`, and only the generated reader
  class refers to a Bandana type.
- With two lines, the 11-line release builds against Confluence 11, its
  manifest has `Atlassian-Plugin-Key` and no Bandana entry in `Import-Package`,
  `javap` shows no Bandana name in any class, and the search from
  [Is my code affected?](#is-my-code-affected) finds only comments.
- With Python 3, the skill's scanner checks the 11-line jar of two lines for
  you:

  ```bash
  python3 -I <skill-directory>/scripts/bandana_scan.py scan --root <module> --jar target/<plugin>.jar --out <evidence>/scan.json
  python3 -I <skill-directory>/scripts/bandana_scan.py plan --scan <evidence>/scan.json --out <evidence>/plan.json
  python3 -I <skill-directory>/scripts/bandana_scan.py verify --jar target/<plugin>.jar --plan <evidence>/plan.json --scan <evidence>/scan.json --mode strict --out <evidence>/verify.json
  ```

  Passing looks like verdict `PASS` in `verify.json`. For the one jar of the
  one-release route, run the same commands with `--mode bridge` instead: that
  jar keeps its reader and its optional Bandana imports, so `--mode strict`
  fails for it.

Runtime checks, on disposable copies of a 10.2 test site that holds your app's
data from before the migration (see [Before you start](#before-you-start)).
Running the release stores the task's build number in that copy, so the same
copy cannot test the conversion twice.

1. **Conversion on 10.2.** Install the 10.2-line release. Pass: the log has your
   task's outcome line with its counts, every skipped value has a reason, and the
   app shows the old values through its own UI or REST API. Restart; the outcome
   line does not appear again.
2. **Confluence 11 on the same data.** Upgrade that same copy to Confluence 11
   and install the 11-line release (with one release, keep the same jar). Pass: the app is enabled, the log has no
   `NoClassDefFoundError` or `ClassNotFoundException` naming a Bandana class,
   and the values from step 1 are shown with the same types and scope.
3. **Control.** Take a second copy of the pre-migration data, skip the
   10.2-line release, and upgrade it to Confluence 11 with the 11-line release
   (with one release, the same jar, installed only after the upgrade).
   Values that existed only in Bandana should be missing. If nothing is missing,
   your test data was already in plugin settings before your task ran, and step
   1 proved nothing about the task.
4. **Fresh installs.** On a fresh Confluence 10.2, the 10.2-line release's
   outcome line reports nothing copied and nothing failed. On a fresh
   Confluence 11, the 11-line release is enabled. With one release, use the
   same jar for both.
5. **Writes before the conversion.** On another copy of the pre-migration data,
   install the 10.2-line release. If its outcome line has not appeared, change
   one setting through the app's UI and save it before the first restart, then
   restart Confluence. Pass: the outcome line appears, the setting you changed
   keeps its new value, and the app's other values still show their old values
   from Bandana. If the outcome line appeared during the install, this check
   cannot be run that way; review the app's write paths against the write rule
   in [Move your app's reads and writes](#2-move-your-apps-reads-and-writes-to-the-new-store)
   instead.

What is not evidence:

- A green build, or a clean source search without the jar check.
- The `<pluginKey>:build` entry in plugin settings. SAL stores the number of a
  task that succeeded whether or not there was any data to convert, and keeps
  no record of the data.
- SAL's own "Upgraded plugin" line. It is not shown at the default log levels,
  and it says nothing about your data either.
- A test against an empty store, or a test whose data was already in plugin
  settings before the task ran.

## Troubleshooting

| Symptom | Cause and fix |
|---|---|
| Confluence 11: `missing requirement [...] osgi.wiring.package=com.atlassian.bandana`, and the plugin is not enabled | The jar imports a Bandana package without `resolution:=optional`. Remove the Bandana entries from the 11-line release (with one release, make both optional) and check the built manifest. |
| Confluence 11: the plugin is disabled, with `ClassNotFoundException` for `com.atlassian.bandana.BandanaManager` while its Spring context starts | The Spring context references a Bandana type, for example through an `<osgi:reference>` to `BandanaManager`. Remove every Bandana reference from the 11-line release (with one release, from every class but the generated reader). |
| Confluence 11: the plugin is enabled, and a feature fails with `NoClassDefFoundError` naming a Bandana class | A class that still calls Bandana, loaded only when the feature runs; its other methods fail too. Migrate it, or move the code the feature needs out of it. |
| No SAL line about your upgrade task, on 10.2 or 11 | Normal at the default log levels. Rely on your task's own `WARN` line. |
| Confluence 10.2: a `DmzResolverHook` warning that `com.atlassian.bandana.dmz` is internal and is not available for export to your plugin | That internal package is not available to third-party plugins. Use the public `BandanaManager` only. |
| The build against Confluence 10.2 fails at a Bandana call | The call uses a member that the Confluence 10.2.15 API no longer has. See [step 2](#2-move-your-apps-reads-and-writes-to-the-new-store). |
| Confluence 11: the `<xstream-security>` module is not enabled | Confluence 11 has no such module type; the plugin and its other modules stay enabled. Remove the module from the 11-line release. |

## Use the skill

Ask your agent: "Use `confluence-bandana-migrate` to assess this Confluence
plugin's Bandana usage for Confluence 11."

The skill needs Python 3.9 or later and uses only its standard library. Without
`python3`, or when a scanner step fails, it reports the assessment as uncertain
or blocked and changes nothing. It works like this:

1. **Build.** It builds the module with its own profiles so that the jar can be
   scanned. A failed build is not a clean scan: the compiler output goes to the
   scanner, and a compile error outside a removed Bandana member makes the
   result uncertain.
2. **Scan.** `bandana_scan.py scan` reads source, descriptors, Spring XML, the
   POM, and the built jar with its nested jars. It skips every package or path
   that you or the repository's policy declare protected, and lists each
   exclusion in the report.
3. **Plan.** `bandana_scan.py plan` lists every Bandana site that the scanner
   can resolve with its scope, key and value type, the store it recommends, and
   the decisions only you can make. Classes whose Bandana calls it cannot follow
   are listed as report items. The plan's status is `applicable`, `already-compatible`, `not-applicable`,
   `uncertain` or `blocked`. A clean source scan with no built jar is
   uncertain, not a pass. The skill stops when nothing is actionable.
4. **Decide.** Each decision has a stable ID, such as
   `value-format@global:_GLOBAL/com.example.teamboard.layout`, with its options,
   their consequences, and what happens while it is unanswered. Answer with
   the decision's number and option as the report shows them, or record the
   answer under its ID in `decisions.json`, and run `plan` again.
5. **Change.** Once you have answered the release mode (one release for
   Confluence 10.2 and 11, or two release lines) and a site's decisions,
   `bandana_scan.py generate` writes the conversion task, its
   reader class and the task registration for every site it can copy, and
   `bandana_scan.py fix-imports` makes both Bandana packages optional in
   `Import-Package`; the agent then moves those sites' reads and writes to
   plugin settings in the same change. Sites it does not copy, such as
   space-scoped values and values under a named or app-defined context,
   which it does not convert yet, keep their code, and the task's outcome
   line names them. It also replaces a
   `ConfluenceBandanaRecord` used only as a value holder, and a
   `BandanaSerializer` called directly, with classes of your own.
6. **Verify.** `bandana_scan.py verify` checks the built jar against the plan;
   the agent checks the tree it leaves with `--mode bridge`, which with one
   release is the jar for both versions. `--mode strict` passes only a jar with
   no Bandana reference and no Bandana import, such as the 11-line release of
   two lines. Runtime checks are recorded as deferred.
7. **Report.** It writes `scan.json`, `plan.json`, `plan.md` and `report.md`,
   and later `decisions.json`, `generate.json`, `fix-imports.json` and
   `verify.json`, to
   `.migration-state/evidence/confluence-bandana/<module>/`. Reports carry types
   and lengths, never stored values.

It leaves these to you: every decision; the conversion of the sites it does not
copy, and building and publishing the releases; the cases it only reports, such
as keys Confluence owns, internal APIs and SQL, per-user values, secrets, large
values and space properties; publishing the customer release order; and the
runtime checks.
