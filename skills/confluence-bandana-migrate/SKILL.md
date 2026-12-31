---
name: confluence-bandana-migrate
description: Find a Confluence Data Center app's Bandana storage (com.atlassian.bandana, com.atlassian.confluence.setup.bandana, BandanaManager in any form, ConfluenceBandanaContext, Bandana serializers and records), which Confluence 11 removes. Select when app code, descriptors, Spring XML or the built manifest reference these packages, when code looks Bandana up by name, or when a Confluence 11 failure names a Bandana class. Scans source and the built jar, assigns every stored value a supported store, generates the upgrade task that copies the values of the sites it covers into plugin settings on Confluence 10.2, replaces Bandana types that hold no stored data, and reports every storage decision and the release plan for converting data on Confluence 10.2.
metadata:
  version: 0.1.0
---

# Confluence Bandana storage migration

## Scope

- Confluence 11.1.0 has no class in `com.atlassian.bandana`, `com.atlassian.confluence.setup.bandana` or their
  sub-packages. On Confluence 11 an app whose built manifest imports a Bandana package as mandatory is not enabled
  (observed on 11.0.0). With optional imports the app is enabled, and its first call that reaches a Bandana class
  fails with `NoClassDefFoundError` (observed on 11.0.0 and 11.1.0); if its Spring context refers to a Bandana class
  at start, the app is disabled (observed on 11.0.0).
- The data must be converted while the site still runs Confluence 10.2: Atlassian's documentation says that migrating
  data will no longer be possible in Confluence 11.0 and must be completed before the upgrade. On 10.2.15 the public
  `BandanaManager` declares only `getValue` and `getKeys`. On Confluence 11 there is no Bandana API, and Atlassian's
  documentation says direct access to the Bandana database table is no longer possible.
- Not in scope: Bamboo's `com.atlassian.bamboo.bandana`, Confluence Cloud, Jira, and Confluence 9.x. Direct XStream
  use is a separate migration; this skill covers XStream-serialised values stored in Bandana.
- Honour the caller's phase, module scope, Maven profiles and protected paths. Never commit or push.

## Inputs

The module or modules, the target (Confluence 11), Maven profiles, the packages and paths that the caller or the
repository's own policy declares protected, the later steps of the caller's plan, and the evidence directory
(default `.migration-state/evidence/confluence-bandana/<module>/`).

## Build first

Build the module with its own profiles so that the jar can be scanned. A failed build is not a clean scan: keep the
compiler output and pass it to `scan --build-log <log>`. When every compiler error sits at a removed Bandana member
(a write, the three-argument `getValue`, `getSpaceKey()` or `isGlobal()`, or `SettingsManager.getPluginSettings` or
`updatePluginSettings`), the plan is a source-only plan and the procedure continues. Any other compiler error makes
the status `uncertain`.

## Detect

```bash
python3 -I <skill-directory>/scripts/bandana_scan.py scan --root <module> --jar <built jar> [--build-log <log>] [--exclude-package <package>]... [--exclude-path <glob>]... --out <evidence>/scan.json
python3 -I <skill-directory>/scripts/bandana_scan.py plan --scan <evidence>/scan.json --out <evidence>/plan.json
```

- Pass every package and path that the caller or the repository's policy declares protected, with
  `--exclude-package` or `--exclude-path`. Add no exclusion of your own, edit no excluded code, and name every
  exclusion and its source in the report. The built-in exclusions (test resources and `*.properties` files under
  test directories) are always on and are listed as `source: default`, with the number of source files each kept from
  the scan. The scan never enters version-control or `node_modules` directories, nor, outside `src`, `target`,
  `.migration-state` or the agent folders the skill catalog is installed in (`.claude`, `.rovodev`, `.rovo`,
  `.agents`).
- Add `--later-11-only` to `plan` when the caller's plan for this run includes a later step that raises this module's
  bytecode target above Java 21, compiles it against Confluence 11, or adds a dependency the jar ships whose classes
  are compiled above Java 21 (such as Blocklist XStream adapter 5.0.2, compiled for Java 25).
- Any nonzero exit of `scan` or `plan`, or no `python3`, means inspection is incomplete: the status is `uncertain`
  (`blocked` when the caller needs edits), never `not-applicable`. Do not hand-write what a helper would produce.

## Decide applicability

Read `status` and `statusReasons` from `plan.json` ([plan-format.md](references/plan-format.md#statuses)):

- `applicable`: Bandana findings in main-scope code or in the built jar. A source-only plan is `applicable`; the jar
  is scanned once the module builds.
- `not-applicable`: no finding and the built jar was scanned, or only Bamboo's Bandana package.
- `uncertain`: a clean source scan with no built jar (only the built jar shows what the classes and the manifest really
  reference), an incomplete scan, or a compiler error outside removed members.
- `blocked`: `dependencies` names `transformerless-plugin-conversion` (report it and stop), the module compiles
  against Confluence 11 or targets above Java 21, or a decision keeps the module from building.
- `already-compatible`: the module's sources and its built jar were scanned, and the only Bandana use is an existing
  conversion package that passes the bridge checks (an upgrade task with the presence check, the product-version read
  and a throw, exported as `PluginUpgradeTask`, and classes only it uses), with both Bandana packages imported as
  optional and no `DynamicImport-Package`.

## Evidence outputs

`scan.json`, `plan.json`, `plan.md` and the `report.md` draft from `plan`; on a run past the stop rule, also
`decisions.json` (when a decision is answered), `generate.json` and `fix-imports.json` (when the run generates the
conversion), the rescan and `verify.json`, whether or not the run changed code.
Reports hold types and lengths only, never stored values or credentials.

## Stop or continue

Stop for an assessment-only request, when the status is `not-applicable` or `already-compatible`, or when the plan lists
no site, decision or report and no exclusion hid a Bandana read or write. Code that an exclusion protects and that reads
or writes Bandana data still needs its data converted on Confluence 10.2: report it as a finding for review (see
[decisions.md](references/decisions.md#leave-protected-code-alone)). Also stop and edit nothing when the status is
`uncertain`, or `blocked` with the status reason `transformer-required`, `compiles-against-11` or `bytecode-above-21`:
report the status, its reasons and the `report.md` draft. A run that stops does not run `verify`. At a status named
in this section, the draft's "Bridge verification of the built jar" row already says that it was not run and why; for
any other stop, write `not run` and the reason in that row. Map a stopped run to the caller's arrays as
[migration.md](references/migration.md#report) describes: the status reasons of a `blocked` status, or of
`uncertain` when the caller asked for edits, are `blockers`; every site, decision, report item, exclusion and class
that still refers to Bandana is one of the `skipped_candidates`, with its reason. Otherwise load
[references/migration.md](references/migration.md).
