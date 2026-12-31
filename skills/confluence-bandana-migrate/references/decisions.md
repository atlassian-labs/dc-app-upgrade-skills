# Decisions and refusal rules

Load this file whenever `plan.json` lists a decision. A decision is something the code cannot settle: the skill asks,
records the answer and its source, and never guesses.

## Refusal rules

These rules hold in every run, whatever the answers say.

### Copy before you move a read

Never move a read or write of a data site to a new store unless the same change adds the copy of exactly that
destination namespace and key to the conversion. If the conversion cannot be generated or registered, leave every
reader unchanged. Where the module already has unit tests and the caller allows test changes, also add a test that
pins the value, its type and its scope; otherwise record "no unit test added" as deferred.

The generated conversion task is that copy: move a read or write of a data site only for a site the plan marks
`coveredByTask: true`, after `generate` has written the task in the same change.

### Keep the same place

Never pick a destination store, namespace or key other than namespace = the Bandana context string and the same key
without a recorded decision.

### Do not reshape stored values

Never change a value's representation under an existing namespace and key without a `shape-change` answer of
`overwrite`. A conversion never overwrites a value already in the new store unless that answer says so.

### Only formats the app already owns

Never write a storage format the app does not already own (new JSON, a new text form, a new Active Objects schema)
without a decision. A value stored by Confluence's default serializer is stored as XStream XML, so writing it in the
app's own text codec is a new format for that value and needs a `value-format` answer.

### No service writes in the task

Never generate `SpacePropertyService` writes, Active Objects calls or other Confluence service writes inside a plugin
upgrade task. In tests on Confluence 10.2.15 and 11.0.0, a caught failure of a space-property write inside the task
rolled back the whole upgrade pass of the app, its earlier tasks' build numbers included, and the upgrade tasks of
other apps after it in that start did not run. A caught failure of an Active Objects transaction inside the task
rolled back that task's writes and its build number, and the task ran again at the next start.

### No internal routes

Never generate or suggest code that reaches `com.atlassian.bandana.dmz`, `com.atlassian.bandana.impl`,
`DefaultBandanaManager`, the `bandanaManager` bean by name, or SQL on the `BANDANA` table.

### Leave protected code alone

Never edit, clean or remove excluded or caller-protected code. Report a migration that would need such code to change
as a finding for review.

### Keep the lookup until every use is migrated

Remove a class's Bandana acquisition only when every site that class serves is migrated. Otherwise the class keeps it,
and the report lists it under "Still refers to Bandana" with what happens on Confluence 11.

### Stay buildable for 10.2

Never raise the Confluence compile version above 10.2, or the bytecode target above Java 21, in a release that converts
data on Confluence 10.2. Never raise a compile version below 10.2 without a `compile-baseline` answer. In a
non-interactive run an unanswered decision stays a decision, and only documented defaults apply.

## Decision record format

Every decision in `plan.json` and in the report carries:

- **ID**: `<slug>@<site ID>` for a site decision, `<slug>@module` for a module decision (see
  [plan-format.md](plan-format.md#site-ids)). The ID survives a rescan; the report's display number does not.
- **Sites**: file and line of every read and write, the context, the key and the value type.
- **Why the code cannot decide**: one sentence.
- **Question**: the closed question of the slug below.
- **Options**: each with its consequence, from this catalogue.
- **Default**: the documented default, if there is one and it is active (see
  [Documented defaults](#documented-defaults)).
- **What the skill does on accepting it**, and **while unanswered**.

Record answers in `decisions.json` (see [plan-format.md](plan-format.md#decisionsjson)) with their `source`:
`user` for an answer the developer gave, also when you or the caller relay it; `caller` only for an answer that the
caller's own instructions for this run give; `default` for an accepted documented default. Then run `plan` again. A `D<n>: <option>` reply in a conversation is valid only for the
report revision it was given for. An answer whose ID matches no decision of the new plan is listed as stale and never
applied elsewhere.

An answer to a decision whose site or option is held by this version of the skill (see
[plan-format.md](plan-format.md#site-kinds-the-skill-does-not-convert-yet)) is recorded but not applied.

## Decision catalogue

Every option below is a closed value; write it exactly as shown. "Report only" options keep the site in the report
and leave its code unchanged.

While any decision of a site is unanswered, the site's code is not changed, the class that serves it keeps its Bandana
reference, and the report states what happens to that class on Confluence 11 (see
[report-template.md](report-template.md#while-unanswered-sentences)).

### `release-mode`

How do you ship the conversion: one release for Confluence 10.2 and 11, or a separate 10.2-line release?

- `bridge`: one release that converts the data on Confluence 10.2 and also loads on 11: `generate` writes the
  conversion into the module, and the same jar is the release for both (see
  [bridge-release.md](bridge-release.md#release-lines)).
- `split`: two release lines, a 10.2-line release that converts the data and a later release for Confluence 11 with
  no Bandana code. See [bridge-release.md](bridge-release.md#release-lines).

Default: none active. While unanswered, `generate` refuses (`plan-status`) and no site the task would copy is
changed. The plan sets `split` without asking when the caller's plan for this run raises the module's bytecode target
above Java 21, compiles it against Confluence 11, or adds a shipped dependency compiled above Java 21 later.

### `compile-baseline`

May this release compile against Confluence 10.2.x?

- `raise-to-10.2`: change only the Confluence compile version of the module to 10.2.x; the change is listed under
  "Changed".
- `report-only`: leave the compile version; the module stays blocked for this migration.

Default: none. Raised when the module compiles against a Confluence version below 10.2. Below 10.0 only `report-only`
applies and the status is `blocked`.

### `space-destination`

Where should this app's per-space values be stored?

- `space-key-namespace`: `createSettingsForKey(<space key>)`, same key.
- `app-namespace` (param `namespace`): a namespace of the app's own per space; every read and the copy use it. Values in
  an app-owned namespace are not in a space export, read `null` after a space import, and are not removed when the space
  is deleted (in tests on Confluence 10.2.15 and 11.0.0).
- `space-properties`: report only. The skill does not generate a copy into space properties; you design it. One
  option, tried in a test on Confluence 10.2.15 and 11.0.0: the task copies each space's own values to the space-key
  namespace of plugin settings; later, an action that a system administrator triggers creates the space properties
  from that copy, first looking up each key and creating only keys that have no property yet (a second create of an
  existing key fails); on Confluence 11 the properties read back equal. In that test the action also worked when
  first run on Confluence 11, as long as the copy was in plugin settings.

In tests on Confluence 10.2.15 and 11.0.0, deleting a space removed the plugin-settings rows whose namespace is exactly
the space key, and the space's properties, and left rows under an app-owned namespace such as
`com.example.app:<space key>`. A space export held the space-key namespace rows and the space properties, and no other
plugin-settings namespace; after a space import into a fresh instance, a value under an app-owned namespace read `null`.

Default: none active (`space-key-namespace` is not yet a documented default). The skill does not yet convert
space-scoped values automatically; it lists them as a decision.

### `space-key-case`

Is the supplied context string always the space key exactly as Confluence stores it?

- `normalise-to-space-key`: the migrated code and the copy use `Space.getKey()` for the space the string names.
- `report-only`: leave the site in Bandana and report it.

Default: none.

### `collection-shape`

How should this collection be stored?

- `copy-as-is`: copy the collection unchanged. Valid only for `List` and `Map` types, and not offered for a
  `LinkedHashMap`, `TreeMap` or `SortedMap`.
- `convert` (params `encode`, `decode`): convert it with the named methods, given as `<class>#<method>`.
- `report-only`: leave it in Bandana and report it.

Default: none. Do not depend on the collection class or on trailing empty strings after the move.

Plugin settings may already hold this key in an old form: in tests, values that Confluence 10.2.15 had stored through
Bandana's `setValue` were also in plugin settings under namespace = context string and the same key, with their Java
types (`Boolean`, `Integer`, `List`, `Set`, `Map`, `String`). When you change a value's form, treat a value of the old
form as missing or use a new key: in a test on Confluence 10.2.15 a `HashSet` found there made a `(String)` cast throw
`ClassCastException`.

### `value-format`

Which String form should this value have in plugin settings?

- `app-codec` (params `encode`, `decode`): the app's own codec. Each value is encoded, decoded again and compared
  before it is stored; a value that does not come back equal is skipped and reported.
- `new-string-form` (params `encode`, `decode`): a new String form that you write.
- `report-only`: leave the value in Bandana and report it.

Default: none active. A value stored by Confluence's default serializer is XStream XML, so every String form is a new
format for it: this slug never has a default for such a value.

Plugin settings may already hold this key in an old form: in tests, values that Confluence 10.2.15 had stored through
Bandana's `setValue` were also in plugin settings under namespace = context string and the same key, with their Java
types (`Boolean`, `Integer`, `List`, `Set`, `Map`, `String`). When you change a value's form, treat a value of the old
form as missing or use a new key: in a test on Confluence 10.2.15 a `HashSet` found there made a `(String)` cast throw
`ClassCastException`.

### `context-string`

Which plugin-settings namespace should hold this context's values?

- `same-context-string`: the exact Bandana context string, same key.
- `app-namespace` (param `namespace`): another namespace of the app's own.
- `report-only`: leave the values in Bandana and report them.

Default: none. The skill does not yet convert values stored under a named or app-defined context automatically; it
lists them as a decision.

### `fallback-copy`

Should the copy include only values stored for this context itself?

- `own-values-only`: copy only the values stored for this context, never a value that a read would have found in the
  global context; the migrated read is two-step (see
  [choose-store.md](choose-store.md#fallback-read)).
- `report-only`: leave the site in Bandana and report it.

Default: none. An answer is recorded but not applied in this version.

### `existing-new-store`

The app already uses this plugin-settings key. What should the copy do there?

- `skip-copy`: no copy for this site; the app keeps what plugin settings hold.
- `copy-if-missing`: copy only when plugin settings hold nothing at that key. A value a user deleted in plugin
  settings comes back from the Bandana row, which the conversion cannot remove.
- `overwrite`: replace what plugin settings hold with the Bandana value. Overwrite once only: the task must not
  overwrite again on a later run. In a test on Confluence 10.2.15, a bundled conversion task made to run again copied
  the old Bandana value over a newer value the app had written to plugin settings. Guard the overwrite, for example with
  a per-key converted marker written in the same pass, or overwrite only a value that still has the old form.

Default: none.

### `empty-value`

What does an empty or null value written here mean?

- `means-unset`: treat it as "no value": the migrated write removes the key.
- `means-empty`: the app needs a stored empty value; choose a form that is not an empty `String`.
- `report-only`: leave the site in Bandana and report it.

Default: none. Never store `null` or an empty `String` in plugin settings. Also raised for every write under a space or
named context whose reads fall back to the global value.

A space or named context may store an empty value to override the global one. The conversion copies no empty value, and
the migrated two-step read then returns the global value for that context. This follows from the plugin-settings rules
and has not been run.

### `key-prefix`

Keep the Bandana key unchanged in plugin settings?

- `keep`: the same key.
- `prefix` (param `prefix`): add the prefix to the key in plugin settings; the copy writes the prefixed key.

Default: none active (`keep` is not yet a documented default).

### `key-scheme`

This key is built at run time or is longer than 100 characters. How should it be stored?

- `keep`: the same key. A key over 100 characters is skipped by the copy and reported.
- `rename` (param `key`): a shorter or hashed key of your choice.
- `report-only`: leave the site in Bandana and report it.

Default: none. Keep keys at or under 100 characters.

### `keys-enumeration`

How should the app list these keys after the migration?

- `list-keys`: `ExtendedPluginSettings.getKeys()` on the same namespace, filtered by the app's key prefix in the
  `_GLOBAL` and space-key namespaces.
- `app-index`: report only. The app keeps its own index of keys; you design it.
- `report-only`: leave the site in Bandana and report it.

Default: none.

### `large-or-growing`

This value can grow with users, spaces or entities. Where should it be stored?

- `keep-plugin-settings`: plugin settings, same namespace and key, within the size limit of
  [choose-store.md](choose-store.md#oversize-value).
- `report-only`: leave it in Bandana and report it; you design an Active Objects or per-entity store.

Default: none.

### `per-user-store`

Which per-user store should these values move to?

- `user-preferences`: report only; `UserPreferences`.
- `sal-user-settings`: report only; SAL `UserSettingsService`.
- `report-only`: report only.

Default: none. Every option is report only: the skill does not convert per-user values.

### `secret`

This value looks like a secret. Store it in plugin settings as it is?

- `plugin-settings-plain`: it is not a secret, or plain plugin settings are acceptable; the site is then classified by
  its other rules.
- `report-only`: leave it in Bandana and report it.

Default: none.

### `shape-change`

The new form differs from a form that may already be stored at this key. What should the copy do?

- `overwrite`: write the new form over whatever is stored. Overwrite once only: the task must not overwrite again on a
  later run. In a test on Confluence 10.2.15, a bundled conversion task made to run again copied the old Bandana value
  over a newer value the app had written to plugin settings. Guard the overwrite, for example with a per-key converted
  marker written in the same pass, or overwrite only a value that still has the old form.
- `new-key` (param `key`): write the new form under a new key; the migrated code reads the new key.
- `dual-reader`: keep the key; the migrated read accepts both forms.
- `report-only`: leave the site in Bandana and report it.

Default: none.

Plugin settings may already hold this key in an old form: in tests, values that Confluence 10.2.15 had stored through
Bandana's `setValue` were also in plugin settings under namespace = context string and the same key, with their Java
types (`Boolean`, `Integer`, `List`, `Set`, `Map`, `String`). When you change a value's form, treat a value of the old
form as missing or use a new key: in a test on Confluence 10.2.15 a `HashSet` found there made a `(String)` cast throw
`ClassCastException`.

### `task-registration`

How should the upgrade task be registered?

- `spring-scanner`: a Spring Scanner `@Component` exported with `@ExportAsService(PluginUpgradeTask.class)`.
- `xml`: a Spring XML `<bean>` for the task plus an `<osgi:service>` that exports it as
  `com.atlassian.sal.api.upgrade.PluginUpgradeTask`, with the `osgi` prefix bound to
  `http://www.springframework.org/schema/osgi`; the documented default for an app without Spring Scanner. In a test
  with the jar installed at product start (not through UPM), a task registered this way ran and copied on Confluence
  10.2.15, and the same jar was enabled on 11.0.0; without the `<osgi:service>` export the task never ran. With the
  prefix bound to `http://www.eclipse.org/gemini/blueprint/schema/service`, which has no namespace handler in
  Confluence, the app's Spring context failed on 10.2.15 and 11.0.0 and the app was disabled.
- `add-spring-scanner`: add the Spring Scanner build setup, then register as `spring-scanner`.
- `report-only`: no registration; the conversion is not added.

Default: `spring-scanner` when the plugin already builds with Spring Scanner (the Maven plugin and
`<atlassian-scanner:scan-indexes/>` are both present); otherwise `xml`.

### `import-instruction`

The build has no explicit Import-Package instruction. Add one?

- `add-explicit-instruction`: add an `Import-Package` instruction that imports both Bandana packages with
  `resolution:=optional`, followed by `*`.
- `report-only`: leave the build unchanged.

Default: none. Adding an instruction changes how every other package is imported, so it is never added unasked.

### `retire`

Has the 10.2-line release been published to customers?

- `confirmed-published`: the 10.2-line release is published; the skill may remove the conversion code and the Bandana
  imports from the tree (see [bridge-release.md](bridge-release.md#retire)).
- `not-yet`: keep the tree as it is; the status stays `blocked`.

Default: none, and never a default: only the caller or the user may answer. A patch file in the evidence directory is
not a confirmation. Customers who reach Confluence 11 without ever running the 10.2-line release cannot read the app's
data that existed only in Bandana.

### `zdu`

Does the app document zero-downtime upgrades?

Asked when the module already has a class that implements `com.atlassian.confluence.plugin.PluginUpgradeFinalizationTask`
(the finalization task). That public interface extends SAL's `PluginUpgradeTask`, and Confluence collects its services
in a separate list from the `PluginUpgradeTask` services. In this version every answer only records: the skill does
not change, register or generate a finalization task, and the report lists the existing one whatever the answer.

- `not-documented`: the app does not document zero-downtime upgrades. The answer is recorded; no code changes.
- `report-only`: the app documents zero-downtime upgrades, or you do not answer for it. The finalization task is
  reported and no code changes. An app that documents zero-downtime upgrades must design how its conversion task
  interacts with finalization itself; this version of the skill does not cover it.

Default: none.

## Documented defaults

A documented default applies without an answer and is recorded with `source: default`; the report lists it under
"Applied by documented default (review)". Only the defaults in this list may be used. Every other slug has no default
and blocks its site.

| Slug | Default | Active in this version |
|---|---|---|
| `task-registration` | `spring-scanner` with Spring Scanner, `xml` without | yes |
| `release-mode` | `bridge` | no; this decision has no documented default yet |
| `key-prefix` | `keep` | no; this decision has no documented default yet |
| `space-destination` | `space-key-namespace` | no; this decision has no documented default yet |
| `value-format` | `app-codec`, only for a context that supplies its own serializer | no; this decision has no documented default yet |

## Helper refusals

`generate` and `fix-imports` exit 3 when they refuse, and list each refusal in their result with one of these codes.
A refusal is a blocker: report it, and never write by hand what the helper refused.

| Code | Meaning |
|---|---|
| `held` | A site or option is held (see [plan-format.md](plan-format.md#site-kinds-the-skill-does-not-convert-yet)) |
| `open-blocking-decision` | A site meant for the conversion still has an open blocking decision |
| `no-covered-sites` | No site is covered by the conversion task |
| `registration-unavailable` | No registration form is available for the task, or the Spring Scanner form cannot be generated next to the module's other beans of a plugin-settings factory type: a `PluginSettingsFactory` import under another bean name than `pluginSettingsFactory`, an `ExtendedPluginSettingsFactory` import under another bean name than `extendedPluginSettingsFactory`, an `<osgi:reference>` of either factory, or an import of either factory that depends on a Spring profile |
| `hash-mismatch` | A file changed after `plan` recorded its hash; run `plan` again |
| `file-exists` | A target file exists and `plan` did not record it |
| `quarantine-in-exclusion` | The conversion package would sit inside an excluded package |
| `plugin-key-unknown` | The plugin key could not be read from the build or the manifest |
| `build-number-overflow` | No build number above the existing tasks fits an `int` |
| `unsupported-shape` | The conversion cannot build an app context (only `new <class>()` with no arguments or with constant arguments is supported, of a concrete public class of the module's Java sources, nested only as a public static class, with exactly one public constructor that takes those arguments and declares no checked exception, or with no constructor and no argument), or a site lists keys of an app context |
| `codec-missing` | A converting answer lacks its `encode` or `decode` method, or names a class or method that is not in the module's main Java sources |
| `codec-unusable` | The generated task could not call a converting answer's codec: the value type or the codec class is not public (a nested class must be public and static), the method is overloaded or generic, `encode` is not `public static String <name>(<value type or Object>)` or a `public String <name>()` of the value type itself, `decode` is not `public static <value type> <name>(String)`, or a method declares a checked exception. Name a codec of that shape, or answer `report-only` |
| `value-type-unknown` | A converting answer was given for a value whose type the scan does not know, for example one the app reads as `Object`, so no codec type can be checked. Answer `report-only`, or give the app's read one value type and run `scan` and `plan` again |
| `plan-status` | The plan's status is not `applicable`, or its release mode is open |
| `stale-plan` | The plan's schema differs, or a file it recorded is missing |
| `no-jar` | `fix-imports` needs `--jar` with a readable manifest; build first |
| `no-conversion-release` | `fix-imports` was asked for a release that converts no data |
| `no-instruction` | The build has no `Import-Package` instruction, or `<instructions>` is empty; answer `import-instruction` |
| `inherited-instruction` | The `Import-Package` instruction is in a parent POM, not in the module |
| `pom-manifest-disagree` | The POM evaluates both Bandana packages as optional but the built manifest does not |
| `existing-conversion` | The module already holds the conversion package that `generate` wrote (`generation.existingConversion` in `plan.json`); `generate` writes no second task. Run `plan` and `generate` on the module as it was before `generate` (see [migration.md](migration.md#answer-the-decisions)) |
| `qualifier-import-missing` | The task needs `@Qualifier` (the module imports `ExtendedPluginSettingsFactory`), and the POM's `Import-Package` does not import `org.springframework.beans.factory.annotation` without `resolution:=optional`; add the package, or end the instruction with `*`, and run `plan` again |
