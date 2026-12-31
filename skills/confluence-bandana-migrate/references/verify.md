# Verify

`verify` checks the shape of a built jar, not its runtime behaviour. The runtime protocol below is for the developer's
own test instances; the skill never runs it and never claims that it passed.

## Static checks

Every run past the stop rule of [SKILL.md](../SKILL.md#stop-or-continue), also one that changed no code:

1. Build the module against Confluence 10.2.x. A failed build is a blocker, and with no jar there is nothing to verify:
   the report's bridge verification row says `not run: the module does not build against Confluence 10.2`.
2. Scan the tree with the built jar, and verify the jar against the plan:

   ```bash
   python3 -I <skill-directory>/scripts/bandana_scan.py scan --root <module> --jar <built jar> --out <evidence>/rescan.json
   python3 -I <skill-directory>/scripts/bandana_scan.py verify --jar <built jar> --plan <evidence>/plan.json --scan <evidence>/rescan.json --mode bridge --out <evidence>/verify.json
   ```

   This is the check of the tree the run leaves, edited or not. With two lines (`split`), run the same `verify`
   command with `--mode strict` instead of `--mode bridge` on the built jar of the release for Confluence 11. With one
   release (`bridge`), the tree this run leaves is also the release for Confluence 11: check it with `--mode bridge`
   only. Its reader names Bandana and both Bandana imports are optional, so `--mode strict` fails for it by design;
   `--mode strict` applies to the later release that retires the conversion (see
   [bridge-release.md](bridge-release.md#retire)).

   Pass every caller exclusion of the first scan to both commands again (`--exclude-package`, `--exclude-path`).
3. Run the module's unit tests, where it has them.

Choose the mode by what the jar is for:

- `--mode bridge` for the tree the run leaves. It lists every class that still refers to Bandana and whether that
  class is residue (see [Verdicts](#verdicts)). A data site that the generated task does not copy keeps its Bandana
  reads and writes, so its class is residue or fails: report the verdict and every offending class.
- `--mode strict` for the release for Confluence 11 of the two-line route, and for a release that retires the
  conversion: such a release must have no Bandana at all. Pass looks like: verdict `PASS`. Never for the one jar of
  the one-release route.

Any nonzero exit of `scan` or `verify` means the inspection is incomplete.

### Bridge and strict checks

| Check | What it checks | Bridge | Strict |
|---|---|---|---|
| V1 | Every class with a Bandana reference in its constant pool is in the plan's quarantine set | required | no such class at all |
| V2 | No quarantine class is start-loaded (Spring Scanner index, descriptor, Spring XML, component annotation, REST package) | required | n/a |
| V3 | A quarantine class is referenced only by the task class or by other quarantine classes | required | n/a |
| V4 | The task class holds the presence-check string `com.atlassian.bandana.BandanaManager`, calls `ApplicationProperties.getVersion`, names no Bandana type, its `doUpgrade` can throw, and its constructor and static initializer create no class that refers to Bandana | required | n/a |
| V5 | No class outside the quarantine set has a quarantine type in a field or method descriptor | required | n/a |
| V6 | Both `com.atlassian.bandana` and `com.atlassian.confluence.setup.bandana`, and every other Bandana package a quarantine class references, are in the built manifest's `Import-Package` with `resolution:=optional`; no Bandana entry is mandatory; no `DynamicImport-Package` covers Bandana. A missing entry fails | required when the plan has a task | no Bandana import at all |
| V7 | Every class file is major version 65 (Java 21) or lower | required | n/a |
| V8 | `Atlassian-Plugin-Key` is present, and the descriptor has no `<component>`, `<component-import>` or `<module-type>` | required | required |
| V9 | No descriptor or Spring XML file references a Bandana type | required | required |
| V10 | No class references `createSettingsForNamespace` | required | n/a |
| V11 | No class references the internal Bandana packages, `DefaultBandanaManager` or `BandanaManagerInternal`; no Bandana name string outside the quarantine set and the exclusions | required | required, and no Bandana name string at all |
| V12 | An `<xstream-security>` module is present only if a site reads an app class | info | must be absent |
| V13 | The jar exports the task as a `PluginUpgradeTask` service (Spring Scanner index line or Spring XML service); when the plan's Spring Scanner task carries `@Qualifier` (the module imports `ExtendedPluginSettingsFactory`), the built manifest's `Import-Package` also imports `org.springframework.beans.factory.annotation` without `resolution:=optional` | required when the plan has a task | n/a |
| V14 | The rescan, main scope only, has no `read.*`, `write.*` or `acquire.*` finding outside the quarantine set and the plan's residue classes | required | no such finding at all |
| V15 | Every data site of the plan that no task copy covers still has its reads and writes (`read.*`, `write.*` and `legacy.settings-manager` findings) in the rescan, as many as the plan lists, in the classes that held them, or in the plan's task class or a class of its quarantine set. A site read through an app-defined context also keeps the serializer classes of that context. Otherwise "data site changed without a conversion" | required | n/a |

Excluded packages and paths are printed with their counts and do not change the verdict.

### Verdicts

- `PASS`: every required check passes.
- `PASS_WITH_RESIDUE` (bridge mode only): the only failures of the quarantine, descriptor-type and rescan checks are
  classes in the plan's `residue` list, each of them not start-loaded, not created in the constructor or static
  initializer of a start-loaded class, not named in a field, constructor, method or generic signature of any
  start-loaded class, and referring to Bandana only for sites whose decisions are open or held; every
  other check passes. `verify` recomputes these facts from the jar and the rescan, so a residue class that the jar
  contradicts is a `FAIL`. Each residue class is listed with its open or held decisions and what happens to it on
  Confluence 11. It is not a pass for the features those classes serve.
- `FAIL`: any required check fails for a class that is not eligible residue.

`verify --require-pass` exits 1 on `FAIL`, and on `PASS_WITH_RESIDUE` unless `--accept-residue-from <plan.json>` lists
every residue class.

## Runtime protocol

For the developer, on disposable copies of a staging home and its database. Running a release stores the task's build
number on that home, so one copy cannot test the conversion twice.

**Step 1. Build checks (no product needed).**

1. Build the 10.2-line release against Confluence 10.2.x. Pass: the build succeeds.
2. `unzip -p target/<jar> META-INF/MANIFEST.MF`: the 10.2-line release imports every Bandana package its conversion
   task uses, and `Atlassian-Plugin-Key` is present.
3. With two lines: build the release for Confluence 11, scan it and run `verify --mode strict` as in
   [Static checks](#static-checks). Pass: verdict `PASS`. With one release: skip this item; item 2 applies to the one
   jar.
4. Unit tests pass, where your module has them.

**Step 2. Confluence 10.2 with realistic data.** Use a disposable copy of a 10.2 site that holds your app's data from
before the migration. The public 10.2 API cannot create Bandana data, so the source is a site that ran Confluence 9
with your app. If you have none, build one with public tools: install Confluence 9.x and the release of your app that
stored data in Bandana, create data through the app's own UI or REST API, upgrade that instance to Confluence 10.2.13
or later, and copy its home and database before each run. What Confluence's own upgrade to 10 does to your data on
the way has not been checked here, so treat what you then find in plugin settings as a fact about your instance only.

1. Install the 10.2-line release. SAL's `PluginUpgradeManager` documentation guarantees only that upgrade tasks run
   when the plugin system is initialized, not when a plugin is enabled or updated. If the outcome line has not
   appeared after an install, restart Confluence. In tests on Confluence 10.2.15 and 11.0.0, a first install through
   UPM into a running instance ran the app's upgrade tasks during the install. In tests on 10.2.15, an upload through
   UPM over an installed earlier release that had no upgrade task (bundled at start, or uploaded earlier through UPM)
   also ran the new release's upgrade task during the upload. An upload over an earlier release was not tried on
   11.0.0.
2. Pass: the log has your task's WARN outcome line with its counts; every value not copied has a key and a reason; the
   app shows the old values through its own UI or REST API.
3. Restart Confluence. Pass: no second outcome line.

**Step 3. Confluence 11 on the same data.** Upgrade that same copy (same home, same database) to Confluence 11 and
install the release for Confluence 11 (with one release, keep the same jar). Pass: the app is enabled; the log has
no `NoClassDefFoundError` or `ClassNotFoundException` that names a Bandana class; the values from Step 2 are shown
with the same types and scope. No outcome line from your task: in tests the task that had run on 10.2 did not run on
11 (observed on 11.0.0 and 11.1.0).

**Step 4. Control.** Take a second disposable copy of the pre-migration 10.2 data, skip Step 2, and upgrade it straight
to Confluence 11 with the release for Confluence 11. Expected: values that existed only in Bandana are missing. If
nothing is missing, your test data was already in plugin settings before your release ran, and Step 3 proves nothing
about the conversion.

**Step 5. Fresh installs.** On a fresh Confluence 10.2, install the 10.2-line release: the outcome line reports nothing
copied and nothing failed. On a fresh Confluence 11, install the release for Confluence 11: the app is enabled.

**Step 6. Publish.** With two lines, publish the release for Confluence 11 only after the 10.2-line release, with the
release order of [stores.md](stores.md#release-order). Any task it adds is numbered above the conversion task.

## What is not evidence

- A green build.
- A clean source search without the built jar's manifest and classes: the manifest the build produces decides what
  the app imports.
- `<plugin key>:build` in plugin settings: it is set even when the task moved nothing.
- SAL's `Current version is` line, written when SAL's upgrade logging is at INFO. On Confluence 10.2.15 it was written
  at the end of every upgrade pass, also after a task threw, and it showed the new number even when the app's upgrade
  transaction was rolled back afterwards. Check the stored `<plugin key>:build` value, or a value your task writes,
  after the start.
- The absence of SAL's own "Upgraded plugin" lines: they are not written at the default log levels of Confluence
  10.2.15, 11.0.0 and 11.1.0.
- A test whose data was already in plugin settings before the release ran.
- A test against an empty store.

## Manual checks without Python

For a developer working by hand. An agent run without the helper is `uncertain`; this list does not replace it.

- Sources, descriptors and Spring XML:

  ```bash
  git grep -n -E 'com\.atlassian\.(bandana|confluence\.setup\.bandana)|BandanaManager|ConfluenceBandana|BandanaSerializer|bandanaManager|BANDANA'
  ```

  Hits only in comments do not count. A Bamboo import (`com.atlassian.bamboo.bandana`) is not this migration.
- The built manifest: `unzip -p <jar> META-INF/MANIFEST.MF`. Join continuation lines (lines that start with one
  space) before you search. With two lines, the release for Confluence 11 has no Bandana entry in `Import-Package`
  or `DynamicImport-Package`. A release that converts data, the one jar of the one-release route included, imports
  every Bandana package its task uses, each with `resolution:=optional`, and has no Bandana entry in
  `DynamicImport-Package`; a missing entry is a failure, not a pass. In a test on Confluence 10.2.15, a release whose built manifest left
  the Bandana packages out could not load Bandana classes; its task reported that there was nothing to convert, SAL
  recorded it as done, and at the next start after the imports were fixed it did not run.
- Spring-managed classes: `unzip -l <jar> 'META-INF/plugin-components/*'`, then `unzip -p <jar>` of each index file.
- Each class: `javap -v -p -cp <jar> <class>`, and look for Bandana names in the constant pool.

## Diagnostics

| Where | Symptom | Meaning |
|---|---|---|
| Confluence 11 | `Unable to resolve ... missing requirement ... osgi.wiring.package=com.atlassian.bandana`, then `Unable to enable plugin`; the plugin is not enabled | the built manifest imports a Bandana package as mandatory |
| Confluence 11 | The plugin is enabled, and a feature fails with `NoClassDefFoundError` naming a Bandana class, for example `com/atlassian/bandana/BandanaContext` | Bandana imports are optional, and unmigrated code reached a Bandana class at use |
| Confluence 11 | `ClassNotFoundException` for a Bandana class while the plugin container starts, `Unable to start the plugin container`, and the plugin is DISABLED | the plugin's Spring context refers to a Bandana class at start, for example an `osgi:reference` to `BandanaManager` |
| Confluence 11 | The `<xstream-security>` module is not enabled while the plugin and its other modules are | expected: Confluence 11 has no such module type, and the product log names nothing |
| 10.2 or 11 | No SAL line about the upgrade task | normal at default log levels; rely on the task's own WARN line |
| 10.2 | A WARN line `Invalid upgrade task: jdk.proxy...` with `Unknown app` and `getShortDescription returns null` | a Spring Scanner task whose `getShortDescription()` returned null; SAL does not run it, and the line names neither your class nor your plugin key (seen on Confluence 10.2.15) |
| 10.2 or 11 | `Upgrade failed:` at every start, and the plugin is enabled | your task throws; SAL stores no build number for it, calls it again at the next start, and does not call your app's higher-numbered tasks |
| 10.2 | A `DmzResolverHook` warning: `Package com.atlassian.bandana.dmz is internal and is not available for export to plugin <key>` | that internal package is filtered for third-party plugins |
