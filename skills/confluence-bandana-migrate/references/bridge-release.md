# Release plan for the conversion

Load this file when `plan.json` has any data site. It describes where the conversion runs and how the releases that
carry it are shipped.

The app's Bandana data must be converted while the site still runs Confluence 10.2. Atlassian's documentation says
that migrating data will no longer be possible in Confluence 11.0 and must be completed before the upgrade. On
Confluence 10.2.15 the public `BandanaManager` declares only `getValue` and `getKeys`, so the conversion reads Bandana
and writes the new store; it cannot change Bandana. Atlassian's page on preparing for Confluence 10.0 suggests
implementing SAL's `PluginUpgradeTask` in the app and exporting it as an OSGi service to migrate data.

The skill generates this conversion for every site the plan marks `coveredByTask: true` (`generate`): an upgrade
task, a reader class that holds its only Bandana calls, and the task's registration. It also makes both Bandana
packages optional in the module's `Import-Package` instruction (`fix-imports`). The generated task follows the task
rules below. Sites the task does not copy keep their code, and its outcome line names each of them. Their conversion
is the developer's to write later, along the same rules: do not write it as part of this migration (see
[migration.md](migration.md#apply-in-this-order), steps 2 to 4).

## Release lines

The plan's `release-mode` decision says which of two routes you take.

With one release (`bridge`), the release that converts the data is also the release for Confluence 11. Its built
manifest imports both Bandana packages with `resolution:=optional`, and only the reader class names a Bandana type. In
tests on Confluence 10.2.15 and 11.0.0 with jars that the skill generated, installed at product start, on an H2
database: the jar converted the values it covers on 10.2.15; after that site was upgraded, the same jar was enabled on
11.0.0 with no Bandana class error, read the converted values and did not run the task again; and on a 10.2.15 site that was
upgraded to 11.0.0 without it, its task found no Bandana and was marked done, and the values that existed only in
Bandana were missing. Both upgrade results were seen again on 11.1.0, for a plugin's global values. A generated task
installed through UPM was not tried. The rules for the 10.2-line release below
apply to it; retire its conversion only in a later release (see [Retire](#retire)).

With two lines (`split`), ship:

1. **The 10.2-line release** carries the conversion task, and the app code in it reads and writes the new store for
   every site the task copies; only the task refers to Bandana. Build it against Confluence 10.2.x with Java 21
   bytecode: Atlassian supports only Java 21 for Confluence 10.2. Its manifest imports every Bandana package the task
   uses.

   Until the task has run, for example until a marker key that the task writes when it finishes is present, the app must
   not write defaults to the new store and should not save settings to it; if it has to save, it should write only the
   fields the user changed. A value written to the new store before the conversion runs takes the place of the Bandana
   value: the task keeps every value it finds in the new store and does not copy the Bandana value for that key, and a
   later copy-if-missing task does not copy it either. Two common causes are a settings form that shows empty fields and
   is saved again, and code that stores a default when a read returns null.
2. **The release for Confluence 11** has no Bandana code, no Bandana import and no conversion task. Check its built
   jar with `verify --mode strict` (see [verify.md](verify.md#bridge-and-strict-checks)).
   List the release for Confluence 11 as compatible with Confluence 11 only. On a 10.2 site that never ran the 10.2-line
   release it converts nothing, and once the site is on 11 the app cannot read data that existed only in Bandana. What
   UPM or the Marketplace offer a Confluence 10.2 site has not been checked.

Atlassian shipped its own plugins that carried Bandana conversion tasks this way: a different jar on each product
line, the 10.2-line jar with the task and the 11-line jar without it.

Write the conversion task of the 10.2-line release as follows; the task `generate` writes follows the same rules for
the sites it copies:

1. Implement SAL's `PluginUpgradeTask` (`getBuildNumber`, `getShortDescription`, `doUpgrade`, `getPluginKey`). The
   interface is the same in the SAL versions of Confluence 10.2.15 and 11.1.0. Publish it as an OSGi service under that
   interface: Atlassian's own transformerless plugins use a Spring Scanner `@Component` with
   `@ExportAsService(PluginUpgradeTask.class)`, and Confluence collects every OSGi service published under
   `PluginUpgradeTask`.
2. Return the plugin's `Atlassian-Plugin-Key` from `getPluginKey()`.
3. For each site the plan lists: read the new store first and copy only what is missing; read Bandana for exactly the
   site's context and key; copy only a value of the expected type; write it under namespace = the Bandana context
   string and the same key, unless a recorded decision says otherwise. Never write to or delete from Bandana. Until the
   task has run, the rest of the app must not write defaults to the new store (release line 1 above).
   Plugin settings may already hold this key in an old form: in tests, values that Confluence 10.2.15 had stored through
   Bandana's `setValue` were also in plugin settings under namespace = context string and the same key, with their Java
   types (`Boolean`, `Integer`, `List`, `Set`, `Map`, `String`). When you change a value's form, treat a value of the
   old form as missing or use a new key: in a test on Confluence 10.2.15 a `HashSet` found there made a `(String)` cast
   throw `ClassCastException`.
4. Do not read a space or named context through a parented `ConfluenceBandanaContext` in the conversion. Atlassian's
   Javadoc describes that context as falling back to the global context, so such a read can copy a global value into
   every space or named namespace. `NoParentBandanaContext` is the public context class with no parent, and
   Atlassian's own tasks read through it. In a test on Confluence 10.2.15 with `String` values in current spaces and
   in named string contexts, reading each context through `NoParentBandanaContext(<context string>)` and copying only
   keys that `getKeys` lists for that context copied only each context's own values; a read through the parented
   context copied the global value into contexts that lacked the key, and a parented read with the `getKeys` check
   still did so for a listed value that could not be read. Archived spaces and contexts that have their own
   serializer were not part of that test; a read through `NoParentBandanaContext(<context string>)` does not use the
   app's serializer. How to read only a context's own values for your app is the `fallback-copy` decision. Test your
   copy with a key that exists in the global context and in only some spaces. Also copy the global value of each key
   such a read falls back to into global plugin settings, under the key the migrated read looks up, unless a global
   site of the plan copies it: the migrated two-step read finds it only there. In a test on Confluence 10.2.15, a
   conversion that copied only each space's own values left those global values only in Bandana, and on 10.2.15 and
   11.0.0 the app's two-step read then returned no value for a space that had none of its own.
5. To visit every space, take the union of `SpaceManager.getAllSpaceKeys(status)` over every `SpaceStatus` value;
   `getAllSpaces()` is deprecated for removal. Spaces that are archived or have no status may be missed; check your
   site. Test the task on a copy of your largest customer site.
6. Before every `get` and `put`, check the key and the value against [stores.md](stores.md#plugin-settings): key at
   most 100 characters; an accepted type with no null element; not `null` and not an empty `String`; stored form at
   most 90,000 characters. Wrap each value's whole step, record the key and the exception of a value that fails, and
   go on with the next value. In a test on Confluence 10.2.15 with an H2 database, a caught failure of a plugin-settings
   call (a key over 100 characters, a value over the size limit, a `get` or `put` over a stored value that could not be
   read) did not undo the upgrade pass: SAL recorded the task as done and did not run it again. The task then returns
   success, the outcome line reports its key and the exception, and the value stays only in Bandana; to copy it later,
   see [Values the conversion did not copy](#values-the-conversion-did-not-copy).
7. Do not call `SpacePropertyService`, Active Objects or other Confluence service writes in the task. In tests on
   Confluence 10.2.15 and 11.0.0, a caught failure of a space-property write inside the task rolled back the whole
   upgrade pass of the app, its earlier tasks' build numbers included, and the upgrade tasks of other apps after it
   in that start did not run. A caught failure of an Active Objects transaction inside the task rolled back that
   task's writes and its build number, and the task ran again at the next start.
8. Log the outcome at WARN, with the counts of kept, copied, skipped and unreadable values and the key and reason of
   every value not copied, never a value itself. SAL's own success lines are not written at the default log levels of
   Confluence 10.2.15, 11.0.0 and 11.1.0, so the task's line is the trace you have.
9. Return an empty collection on success: SAL stores the task's build number when `doUpgrade()` returns `null` or an
   empty collection.

## Customer release order

Customers must install the 10.2-line release on Confluence 10.2, and let it convert the data, before they upgrade
Confluence to 11. Publish the paragraph in [stores.md](stores.md#release-order) with the release.

The release for Confluence 11 cannot repair a site that skipped the 10.2-line release: by its build number alone it
cannot tell a fresh Confluence 11 install from a site on which the conversion never ran. On Confluence 11 there is no
Bandana API, and Atlassian's documentation says direct access to the Bandana database table is no longer possible.

## Numbering

- Use build number 1 or more. `getBuildNumber()` returns an `int`, so pick a small number above every existing task
  of the app, not a date-style number.
- SAL stores one number per plugin, `<plugin key>:build`, in global plugin settings. The number is set even when a
  task moved nothing, so it is not evidence that data moved.
- Number every task of every later release above the conversion task. A conversion task with build number 1 that had
  run on Confluence 10.2.15 did not run again on 11.0.0 or 11.1.0; a later task with the same number would not run
  either.

## Values the conversion did not copy

The task copies what Bandana holds when it runs, once. A conversion task with build number 1 that had run on
Confluence 10.2.15 did not run again on 11.0.0 or 11.1.0. By SAL's code, a task numbered at or below the stored number
does not run, so the same task does not copy again. Values that the outcome line reports as skipped, unreadable or
failed, and anything that reaches Bandana after the task ran, stay only in Bandana.

On Confluence 10.2.15, a space import whose export holds Bandana rows under the space key, for example an export taken
before the migration, brought those rows in after the task had run. The import ran Confluence's own copy for the
imported space keys and no plugin upgrade task, so the app's converted key stayed absent while the Bandana value was
still readable. In that test the same conversion, run on demand afterwards, converted the value: offer administrators a
way to run the conversion for imported spaces on Confluence 10.2.

To recover values that were not copied, fix the cause, then publish a later 10.2-line release with a higher-numbered
task that copies only the keys that the first task's outcome line reported as not copied. An entry of the generated
conversion that names a site of the plan instead of a `<namespace>/<key>` stands for every key that site reads or
writes, in every space for a space site; for a site the conversion copies, it stands for the values that its reads find
outside the site's own context. Reuse the copy-if-missing parts of the old task's code, never an overwrite. A new
copy-if-missing pass over every key also restores values that users removed through the new store since the first pass,
because their Bandana rows are still there. This follows from the records of the first conversion and has not been run
as a remedy release.

## Retire

Retire the conversion only after the 10.2-line release has been published to customers, and only on an explicit
`retire` answer of `confirmed-published` (see [decisions.md](decisions.md#retire)):

1. Delete the conversion task and every class that refers to Bandana.
2. Remove both Bandana imports and any `<xstream-security>` module.
3. Keep every later task numbered above the retired task.
4. Build, scan the jar and run `verify --mode strict`; it must pass.

Customers who reach Confluence 11 without ever running the 10.2-line release cannot read the app's data that existed
only in Bandana.

## Rollback

- Through the public API the conversion can only read Bandana: on Confluence 10.2.15 `BandanaManager` declares only
  `getValue` and `getKeys`. A conversion written that way does not change or remove the app's Bandana data on 10.2.
- Values the app writes after the migration exist only in the new store: in a test, an older release started on
  Confluence 10.2 in place of the new one did not see them.
- After a default upgrade to Confluence 11.0.0 the `BANDANA` table was still present with the same number of rows. On
  Confluence 11 there is no Bandana API, and Atlassian's documentation says direct access to the Bandana database table
  is no longer possible, so the table is not a rollback path.
- In a test on Confluence 10.2.15, an older release started in place of the new one read its Bandana values as they
  were before the migration. A value removed through the new store after the migration came back in the older release
  (tested in the global context only). Going back to the new release did not run the conversion again. A downgrade
  through UPM was not tried.
