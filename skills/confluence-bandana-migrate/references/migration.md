# Migrate an app off Bandana

Load this file when `plan.json` has status `applicable`, or `blocked` with decisions or reports to list and none of
the status reasons `transformer-required`, `compiles-against-11` or `bytecode-above-21`. For `uncertain`, and for those
three reasons, stop and edit nothing (see the stop rule in [SKILL.md](../SKILL.md#stop-or-continue)). Work in the
caller's module scope and phase; never commit or push.

The skill generates the conversion task, its reader class and the task registration from the plan (`generate`), and
makes the module's Bandana imports optional (`fix-imports`). In the same change you move the reads and writes of every
site the task copies (`coveredByTask: true`) to the new store, in the order below. Every other site that holds stored
data keeps its code; the task's outcome line names it, and its data needs a conversion along
[bridge-release.md](bridge-release.md).

## The four decisions

Open each reference only when the plan needs it:

1. **Which store for each site**: [choose-store.md](choose-store.md), only the rule sections `plan.md` names under
   "Read next".
2. **Where the conversion runs** and 3. **how to ship it**: [bridge-release.md](bridge-release.md).
4. **How to verify**: [verify.md](verify.md).

Also open [decisions.md](decisions.md) whenever the plan lists a decision, [report-template.md](report-template.md)
when you write the report, [stores.md](stores.md) for a fact about a destination store, and
[plan-format.md](plan-format.md) to read or write the JSON files.

## Release mode

The `release-mode` decision has no documented default in this version.

- `split` is set by the plan, with `source: caller`, when the caller's plan for this run includes a later step that
  raises this module's bytecode target above Java 21, compiles it against Confluence 11, or adds a dependency the jar
  ships whose classes are compiled above Java 21 (`plan --later-11-only`). Such a class cannot load on the Java 21
  runtime of Confluence 10.2, so one jar for both versions would fail there.
- Status `blocked` with `compiles-against-11` or `bytecode-above-21`: the module already compiles against Confluence 11
  or targets bytecode above Java 21. Code that refers to Bandana types cannot compile against the Confluence 11.1.0
  artifacts alone, and Atlassian supports only Java 21 for Confluence 10.2, so the 10.2-line release must come from a
  tree that compiles against 10.2. Report it and edit nothing.
- A **source-only plan** (status reason `source-only`): every compiler error in `--build-log` sits at a removed
  Bandana member (a write, the three-argument `getValue`, `getSpaceKey()` or `isGlobal()`, or
  `SettingsManager.getPluginSettings` or `updatePluginSettings`). These members are absent from the Confluence 10.2.15
  API. They are data sites. This version does not convert a source-only plan: run neither `generate` nor
  `fix-imports` for it (`fix-imports` needs the built jar), and change none of its data sites. The module stays
  unbuildable against 10.2 until the developer changes these sites along the release lines of
  [bridge-release.md](bridge-release.md). Report every such site first. Any other compiler error makes the status
  `uncertain`.
- A module that compiles against a Confluence version below 10.2 raises `compile-baseline`; below 10.0 the status is
  `blocked`.
- A tree that already carries a release that converts data, and now targets Confluence 11, raises `retire`. It is
  never answered by a default (see [Split mode](#split-mode)).

## Answer the decisions

Answer every blocking decision from the caller, from the user, or from a default that
[decisions.md](decisions.md#documented-defaults) lists as active, and record each answer with its `source` in
`decisions.json` ([plan-format.md](plan-format.md#decisionsjson)). Never invent a default. Then run `plan` again with
`--decisions`:

```bash
python3 -I <skill-directory>/scripts/bandana_scan.py plan --scan <evidence>/scan.json --decisions <evidence>/decisions.json --out <evidence>/plan.json
```

In a non-interactive run an unanswered decision stays a decision: the site is reported and its code is not changed.
A reply of the form `D<n>: <option>` is valid only for the plan revision of the report it answers.

Answer every decision you can before `generate` runs. `plan` and `generate` work on the module as it was before
`generate`: on a module that already holds the conversion package that `generate` wrote, `plan` lists that package
in `generation.existingConversion`, plans no second task and marks no site `coveredByTask`, and `generate` refuses
with `existing-conversion`. To apply an answer given after `generate` ran, start again from the module as it was
before `generate` (without the generated package, the `fix-imports` edit and the moved sites): `scan`, `plan` with
every answer, then step 2 below.

## Apply in this order

1. Run `plan` with every recorded answer. Do not change a site whose decision is still open.
2. When the plan's `status` is `applicable`, it is not a source-only plan, its release mode is set and a site has
   `coveredByTask: true`, run `generate`, then `fix-imports` with the jar the scan read:

   ```bash
   python3 -I <skill-directory>/scripts/bandana_scan.py generate --plan <evidence>/plan.json --root <module> --out <evidence>/generate.json
   python3 -I <skill-directory>/scripts/bandana_scan.py fix-imports --plan <evidence>/plan.json --root <module> --jar <built jar> --out <evidence>/fix-imports.json
   ```

   `generate` writes the task, the reader class and the registration; `fix-imports` makes both Bandana packages
   optional in the POM's `Import-Package` instruction. A refusal (exit 3) is a blocker: report it and make no edit
   (see [When a helper cannot run](#when-a-helper-cannot-run)). Do not write the conversion task, the reader class or
   the task registration by hand instead.
3. Leave every other read and write of stored data unchanged, with its acquisition and any `<xstream-security>` module
   (see [Copy before you move a read](decisions.md#copy-before-you-move-a-read)).
4. Only when the plan's `status` is `applicable`, change the sites with `applyNow: true`: the sites the generated task
   copies, and the sites that hold no stored data (rule `bandana-type-no-data`). Follow each site's rule in
   [choose-store.md](choose-store.md#which-store). With any other status, change no site, whatever its `applyNow`.
   When the changed site's class keeps other Bandana sites, put the changed code in a class that does not refer to
   Bandana: in tests on Confluence 11, methods of a class that calls Bandana failed even when they did not call Bandana
   themselves (observed on 11.0.0).
5. Remove a class's Bandana acquisition only when every site the class serves was changed in step 4
   ([Keep the lookup until every use is migrated](decisions.md#keep-the-lookup-until-every-use-is-migrated)).
6. If `compile-baseline` is answered `raise-to-10.2`, change only the module's Confluence compile version to 10.2.x.
7. Add unit tests only where the module already has them and the caller allows test changes.
8. Build against Confluence 10.2.x, scan with the built jar, and verify ([Verify](#verify)), also when this run changed
   no code.

Every edit follows the refusal rules of [decisions.md](decisions.md#refusal-rules).

## Must not

- Call `SpacePropertyService` or Active Objects from a plugin upgrade task. In tests on Confluence 10.2.15 and
  11.0.0, a caught failure of a space-property write inside the task rolled back the whole upgrade pass of the app,
  its earlier tasks' build numbers included, and the upgrade tasks of other apps after it in that start did not run.
  A caught failure of an Active Objects transaction inside the task rolled back that task's writes and its build
  number, and the task ran again at the next start.
- Use `createSettingsForNamespace`: it is not in the Confluence 10.2.15 API.
- Recommend `BandanaManagerInternal`, `DefaultBandanaManager` or a `bandanaManager` lookup by name for writes. They are
  internal; `com.atlassian.bandana.dmz` was filtered for a third-party plugin on Confluence 10.2.15.
- Edit or delete Bandana rows or the `BANDANA` table.
- Edit excluded or caller-protected code.
- Add `DynamicImport-Package` for Bandana.
- Raise the Confluence compile version above 10.2, or the bytecode target above Java 21, in a module that still
  refers to Bandana.
- Hand-write what a helper refused.

## When a helper cannot run

When `python3` is missing, `scan`, `plan` or `verify` exits nonzero, or `generate` or `fix-imports` exits 2 or 3,
make no edit. The status is `uncertain` when only inspection was asked for, or `blocked` when edits were asked for,
with the cause in `blockers`. Never reproduce a helper's output by hand: a guarded helper's failure is a blocker, not
permission to do its work manually. The manual route in [bridge-release.md](bridge-release.md) is for a developer
working by hand, not for an agent run.

## Split mode

In split mode the tree this run leaves is the 10.2-line release: `generate` writes the conversion into it as in
bridge mode, and the report lists both release lines, the customer order and every site the generated task does not
copy. The skill exports no patch. The release for Confluence 11 is that tree after the conversion is retired, as
below.

If the tree already carries a release that converts data (status reason `retire-unconfirmed`), retire it only after
the caller or the user answers `retire` with `confirmed-published`. A patch file in the evidence directory is not a
confirmation. Then follow [bridge-release.md](bridge-release.md#retire), build, scan and run `verify --mode strict`.
Without that answer, stop: the status stays `blocked`, and the report says that customers who reach Confluence 11
without the 10.2-line release cannot read the app's data that existed only in Bandana.

## Verify

On every run that reaches this file, also one that changed no code, follow
[verify.md](verify.md#static-checks): build against Confluence 10.2.x, scan the tree with the built jar, run
`verify --mode bridge`, and run the unit tests where the module has them. Report the verdict with every offending
class. For `PASS_WITH_RESIDUE`, list every residue class with its open or held decisions and what happens to it on
Confluence 11. When the module does not build against Confluence 10.2, for example a source-only plan, there is no jar
to verify: report the failed build as the blocker, and in the report's "Bridge verification of the built jar" row
write `not run: the module does not build against Confluence 10.2`.

Runtime checks are deferred: name their owner (the caller, the harness or the developer) and point to the
[runtime protocol](verify.md#runtime-protocol). Never report that the app works on Confluence 11; report what passed and
what is deferred.

## Report

Write `report.md` from [report-template.md](report-template.md), starting from the draft `plan` wrote, in the evidence
directory (`.migration-state/evidence/confluence-bandana/<module>/` unless the caller names another). Put types and
lengths in the report, never stored values or credentials.

Map the results to the caller's arrays:

- `migrated_apis`: one line per changed site and one per applied default, marked `(documented default)`, as the
  report lists them under "Changed" and "Applied by documented default (review)".
- `skipped_candidates`: one line for each item this run leaves unchanged, as
  `confluence-bandana-migrate: <ID>: <file:line>: <reason>`: every open or held decision; every site not changed in
  this run, with why (its hold, the decisions it waits for, the release mode, a conversion task that cannot be
  generated, or the plan's status); every report-only site with its reason (for example a key Confluence owns, or
  direct XStream use, which is a separate migration); every upgrade finalization task and every warning the report
  lists under "Not changed (report only)", test-only code included; every class that still refers to Bandana outside the
  quarantine set, with why, the decisions that keep it and the sentence of
  [report-template.md](report-template.md#while-unanswered-sentences) that says what happens on Confluence 11; every
  exclusion with its source (protected code and test resources); the conversion task when it cannot be generated,
  with its refusal code; the bridge package kept on purpose; every deferred runtime check with its owner; bridge
  verification, with its reason, when it did not run. Give each line one location: the site ID and its `file:line`,
  the class or package, or the module for a module-wide item such as a deferred check. Do not merge several sites,
  warnings or checks into one line.
- `blockers`: only what stopped this run's work or a required check: every failed required `verify` check, a `verify`
  run that did not complete, every helper refusal or failure, a failed build against Confluence 10.2, a `blocked`
  plan with its status reasons, and an `uncertain` plan with its status reasons when the caller asked for edits.
  An item in `skipped_candidates` is never a blocker, and no blocker only says that unchanged items remain.
- `validation`: the build and the `verify` run, when they ran, or `not run` and the reason; runtime checks as
  `deferred`, with their owner.

Items left unchanged are not blockers, but while an unchanged or report-only site, an open or held decision, a class
that still refers to Bandana, or excluded code that reads or writes Bandana data remains, the migration is not
complete. Keep the plan status and the `verify` verdict (for example
`PASS_WITH_RESIDUE`), and say in the reply what is left and who owns it. Never report such a run as fully migrated.
