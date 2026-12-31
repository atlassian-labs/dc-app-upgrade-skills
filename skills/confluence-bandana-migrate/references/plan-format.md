# File formats

The JSON files the helper writes and reads, for anyone who scripts around it. All files are UTF-8 JSON with
two-space indentation. Paths are POSIX paths relative to the first `--root`; a jar entry is written
`<jar path>!/<entry>`. No file holds a stored value: only types, lengths and keys. Equal inputs give byte-equal
output: there are no timestamps and no absolute temporary paths.

## `scan.json`

Written by `scan`. Schema string `confluence-bandana-scan/1`.

| Key | Meaning |
|---|---|
| `schema`, `toolVersion` | schema string and helper version |
| `roots`, `jars`, `buildLog` | the inputs as given; `jars` holds per-jar facts (manifest imports, plugin key, Spring Scanner index, descriptor modules, nested jars) |
| `complete` | `false` when any file could not be read or parsed, or a `--jar` could not be read |
| `incomplete` | `{file, reason}`; reasons `parse-error`, `unreadable`, `bad-class-file`, `bad-zip`, `encoding` |
| `gaps` | `jar-not-scanned`, `jar-mismatch` (a `--jar` was read but holds no class, or misses a top-level class of a main-scope Java source file that no exclusion covers), `lexical-only:kotlin`, `lexical-only:groovy`, `lexical-only:scala`, `build-failed` (the build log has a compiler error, also one in a file outside every root, or reports a failed build: `BUILD FAILURE`, `[ERROR] Failed to execute goal`, Gradle's `FAILURE:` or `BUILD FAILED`), `nested-jar-unreadable` |
| `excluded` | `{package, path, source, codes}`: one entry per exclusion; `source` is `caller` or `default`; `codes` counts the hits per finding code (`null` for default exclusions, which are never read); `skippedSourceFiles` counts, for a default exclusion, the source files (`.java`, `.kt`, `.groovy`, `.scala`) below it that were not read (`null` for caller exclusions). An `--exclude-path` that excluded a class also adds the matching jar-entry pattern, with `source: caller` and `codes: {}`, so that `verify` excludes the same classes of the built jar. |
| `build` | build facts: Confluence compile version, compiler release, plugin key, Spring Scanner, unit tests, Active Objects, the `Import-Package` instruction and how each Bandana package and `org.springframework.beans.factory.annotation` (`qualifierImport`) resolve under it, the `<osgi:reference>` elements of either plugin-settings factory in Spring XML (`settingsFactoryReferences`), existing upgrade tasks, and the origin `file:line` of each fact |
| `findings` | one entry per finding (see [Finding codes](#finding-codes)): `id` (`F1`, `F2`, ... in file and line order), `code`, `file`, `line`, `column`, `snippet` (at most 120 characters), `scope` (`main` or `test`), `language`, `symbol`, `enclosingClass`, `member`, `context`, `key`, `valueType`, `literalWrite`, `facts` |
| `sourceClasses`, `jarClasses` | the class inventory: Spring-managed or start-loaded classes, Bandana types each class names, annotations, field and signature types; for a main-scope Java class also its `modifiers` and its `methods` and constructors (`name`, `modifiers`, `params`, `returns`, `generic`, `throws`), which `plan` uses to check that the conversion task can call a codec or create an app context |
| `jarMissingClasses` | with the gap `jar-mismatch`: `<class> (<file>:<line>)` for every top-level class of a main-scope Java source file that no exclusion covers and that the scanned jars miss, in file order; `plan.md` names the first five after the gaps. Empty otherwise, and when the jars hold no class and the module has no main Java class |
| `fileHashes` | `sha256:<hex>` of every text file read |

Value types are fully qualified names with generics and no spaces, for example `java.lang.String` or
`java.util.Map<java.lang.String,java.lang.String>`; `unprovable` means a raw or wildcard type where a static type was
needed, `unknown` means no evidence.

## `plan.json`

Written by `plan`, with `plan.md` and a `report.md` draft in the same directory. Schema string
`confluence-bandana-plan/1`.

| Key | Meaning |
|---|---|
| `revision` | first 8 hex characters of the sha256 of the decision IDs in display order. An answer that makes the plan raise or drop a decision changes it, and the `D<n>` numbers after that decision move: for example, the plan raises `task-registration` once a data site that is not report-only has no open decision of its own and no hold. Other answers do not change it |
| `module`, `scan`, `decisionsFile` | the module root, and `{path, sha256}` of the scan and of `decisions.json` |
| `status`, `statusReasons` | see [Statuses](#statuses) |
| `dependencies` | `["transformerless-plugin-conversion"]` when that conversion must run first |
| `gaps`, `sourceOnly`, `jarScanned` | inspection limits |
| `holds` | the site kinds and options this version does not convert (see [below](#site-kinds-the-skill-does-not-convert-yet)) |
| `generation` | `{available, heldBy, existingConversion}`; `heldBy` is empty in this version. `available` is `true`, and `generate` writes the task for the sites with `coveredByTask: true`, unless `existingConversion` lists a package: the scanned module already holds a conversion that `generate` wrote (`<package>.BandanaMigrationTask`, an upgrade task with the presence-check string, and `<package>.LegacyBandanaReader`, in a package whose last segment is `bandanamigration`, or that with a number). Then `available` is `false`, the classes of that task and reader are not sites, reports, classes or residue, `task` and `quarantine` describe that conversion, no site has `coveredByTask: true`, and `generate` refuses with `existing-conversion` |
| `releaseMode` | `{id, value, source, blockedBy}`; `value` is `bridge`, `split` or `null` while open, and `null` when the plan raises no `release-mode` decision (no data site other than report-only items; `plan.md` and the report print the mode as `not set`) |
| `build` | the build facts the plan used: `confluenceCompile`, `compilerRelease`, `pluginKey`, `springScanner`, `unitTests`, `bandanaImports` and `pom` (the module POM's path) |
| `sites` | sites the skill would convert, with `handling` `transform` or `transform-after-decision` |
| `reports` | sites that are reported only (`handling` `report`), each with a `reason` |
| `decisions` | every decision, ordered by `display` (see [decisions.md](decisions.md#decision-record-format)) |
| `invalidAnswers` | `{id, reason}` for answers that were not applied: `stale`, `unknown-option`, `missing-param`, `default-not-documented`, `source-not-allowed` |
| `classes` | per class: the sites it serves, whether it is Spring-managed or start-loaded, whether a start-loaded class creates it with `new` in its constructor or static initializer (`createdAtStart`; such a class is not residue), whether it still refers to Bandana after the planned edits |
| `excluded` | the exclusions, as in `scan.json` |
| `quarantine` | the package and classes that may refer to Bandana in a release that converts data, or `null` |
| `residue` | classes that keep a Bandana reference only because their decisions are open or held |
| `task` | the conversion task the plan describes (class, package, build number, plugin key, registration), or `null`. For the Spring Scanner form also: `extendedFactoryImports`, the bean names of the module's `ExtendedPluginSettingsFactory` imports that Confluence always reads (Spring Scanner index files `imports` and `imports-confluence`, `@ComponentImport` and `@ConfluenceImport` in main-scope sources; with one under the default name `extendedPluginSettingsFactory` the task's `PluginSettingsFactory` import carries `@Qualifier("extendedPluginSettingsFactory")`); `otherSettingsFactoryBeans`, the module's other beans of a plugin-settings factory type (a `PluginSettingsFactory` import under another bean name than `pluginSettingsFactory`, an `<osgi:reference>` of either factory, an import of either factory that depends on a Spring profile); `qualifierImport`, how the release imports `org.springframework.beans.factory.annotation` (`mandatory`, `optional`, `absent`, or `null` without a POM). When the Spring Scanner form cannot be generated for these beans (an Extended import under another bean name, any `otherSettingsFactoryBeans`, or a qualifier with `qualifierImport` other than `mandatory`), or when the copy of a site the task would convert has a `problem`, no site is covered by the task, and `plan.md` and `report.md` say why with the refusal code `generate` would give |
| `fileHashes` | sha256 of the files a helper may edit |

Each entry of `sites` and `reports` has: `id` (see [Site IDs](#site-ids)), `kind` (`data` or `code`), `rule` and
`secondary` (rules of [choose-store.md](choose-store.md#which-store)), `contextKind`, `namespace`, `key`, `valueType`,
`valueTypes`, `destination` (`{store, namespace, key, owner}`), `handling`, `coveredByTask`, `applyNow` (the agent may
change this site's code in this run; for a site the task copies, only once the release mode is set), `heldBy`,
`decisions` (decision IDs), `warnings` (see [choose-store.md](choose-store.md#warnings)), `reads`, `writes`,
`findings` (finding IDs), `classes`, `copy` (what a conversion would copy, or `null`), `reason`, and `codeKeys`
(for a code site, the key patterns of its Bandana reads and writes, `<all keys>` for a key listing; empty for a data
site).

A `copy` has, besides where it reads and writes and the expected type: `fallbackGlobal`, true for a space or named
site whose reads fall back to the global context, unless a global site of the plan whose key pattern covers the
site's (the same key, or a listed prefix the key starts with) is not copied by the conversion or already copies those
values to the same plugin-settings key; the conversion then also copies the global value of each such key into
global plugin settings under the site's plugin-settings key, and counts it in its outcome line. A listed-prefix copy
skips the literal keys, and the longer prefixes, of every site of the same context that the conversion does not
copy. And `problem` (`{kind, detail}`, or `null`): why the conversion task could not be
compiled with this copy. Kinds: `value-type` (a converting answer for a value whose type is not known, refusal
`value-type-unknown`), `codec-missing` and `codec` (the codec class or method is not in the module's main Java sources,
or cannot be called by the task: `codec-missing`, `codec-unusable`), `app-context` (the reader cannot create the app
context: `unsupported-shape`). See [decisions.md](decisions.md#helper-refusals).

The generated conversion reports, in its outcome line, every site and report of the plan that it does not copy, by site
ID and reason (counted as skipped), and a covered site whose reads can find values outside its own context that no copy
of the task writes: an app context class with a parent, and a space or named site whose reads fall back to the global
values of a global site that the conversion does not copy. Such an entry names a site, not a value: it covers every key
the site's reads and writes reach, in every space for a space site, other than the values that the copy of another site
of the same task handles (those are counted as copied, kept, absent, unreadable, skipped or failed). The reason of a
code report lists the key patterns of its Bandana calls (`codeKeys`). The outcome marker holds only the first 2,000
characters of the line; the WARN line in the log is the full record. When the part of the line known before the task
runs (the counts and these entries) is 1,500 characters or longer, `plan.md` and `report.md` say so.

Report reasons: `confluence-owned-key`, `internal-api`, `sql`, `internal-write-path`, `direct-xstream`, `per-user`,
`secret`, `structured-data`, `context-unresolved` (an app context whose `getContextKey()` is not constant, a context
the scanner could not resolve, or a class that refers to Bandana in a way the scanner cannot reduce to a site: Kotlin,
Groovy or Scala code, which it reads by type reference only, Bandana reached by reflection, or a jar class with no
matching source), `answered-report-only`, `space-properties-report-only`, `unsupported-shape`, `zdu-finalization`.

## `decisions.json`

Written by the agent or by you; read by `plan --decisions`. A flat JSON object: every key is a decision ID, and there
are no other top-level keys.

```json
{
  "value-format@global:_GLOBAL/com.example.teamboard.layout": {
    "answer": "app-codec",
    "encode": "com.example.teamboard.BoardLayout#toText",
    "decode": "com.example.teamboard.BoardLayout#parse",
    "source": "user"
  },
  "release-mode@module": {"answer": "split", "source": "user"}
}
```

| Field | Meaning |
|---|---|
| `answer` | required; one option of the slug ([decisions.md](decisions.md#decision-catalogue)) |
| `source` | required; `caller`, `user` or `default`. `user` is the developer's answer, also when it is relayed; `caller` is an answer that the caller's own instructions give. `default` is valid only for a slug with an active documented default; `retire` never accepts it |
| `encode`, `decode`, `namespace`, `prefix`, `key` | the parameters the option needs; `encode` and `decode` are `<class>#<method>` |
| `revision` | optional; the plan revision the answer was given for |
| `note` | optional; ignored |

## `verify.json`

Written by `verify`. Schema string `confluence-bandana-verify/1`.

| Key | Meaning |
|---|---|
| `mode` | `bridge` or `strict` |
| `verdict` | `PASS`, `PASS_WITH_RESIDUE` or `FAIL` (see [verify.md](verify.md#verdicts)) |
| `complete` | `false` when the jar could not be read or a class could not be parsed |
| `jar`, `plan`, `rescan`, `planRevision` | the inputs, as `{path, sha256}` |
| `checks` | one entry per check of [verify.md](verify.md#bridge-and-strict-checks): `id`, `result` (`pass`, `fail`, `residue`, `info`, `n/a`), `required`, `offenders` |
| `residue` | each residue class with its sites, its open or held decisions and what happens to it on Confluence 11 |
| `excluded` | the exclusions used, from the plan and the command line |
| `requirePass` | with `--require-pass`: `{acceptedResidueFrom, unacceptedResidue, exit}` |

## Helper results

`generate --out` and `fix-imports --out` write a result with schema string `confluence-bandana-helper/1`: `helper`
(`generate` or `fix-imports`), `result` (`written`, `nothing-needed`, `dry-run`, `refused`, `error`), `files`
(`{path, action, sha256}`, action `create` or `modify`), `refusals` (`{code, detail, site, decision, file}`, codes in
[decisions.md](decisions.md#helper-refusals)) and `preview` (with `--dry-run`: each path with its full new content).

## Finding codes

"Applicability" says whether a finding in main scope, not excluded, makes the module applicable.

| Code | What it finds | Applicability |
|---|---|---|
| `type.public` | an import or fully qualified use of `com.atlassian.bandana` or `com.atlassian.confluence.setup.bandana` | yes |
| `type.internal` | an internal Bandana package or class (`dmz`, `impl`, `persistence`, `com.atlassian.confluence.impl.bandana`, `DefaultBandanaManager`, `BandanaManagerInternal`) | yes |
| `type.context-impl` | an app class that implements `BandanaContext` or `KeyedBandanaContext`; its `getContextKey()` and whether `getParentContext()` returns `null` | yes |
| `type.serializer` | an app class that implements `BandanaSerializer`, and whether app code calls it directly | yes |
| `type.serializer-factory` | an app class that implements `BandanaSerializerFactory` | yes |
| `type.record` | use of `ConfluenceBandanaRecord`, persisted or as a value holder | yes |
| `type.keys-constants` | use of `ConfluenceBandanaKeys` | yes |
| `type.removed-member` | the three-argument `getValue`, `ConfluenceBandanaContext.getSpaceKey()` or `isGlobal()` | yes |
| `acquire.component-import` | `@ComponentImport` of a Bandana type on a constructor parameter or field | yes |
| `acquire.confluence-import` | `@ConfluenceImport` of a Bandana type | yes |
| `acquire.inject` | `@Autowired`, `@Inject` or `@Named` on a Bandana-typed parameter or field | yes |
| `acquire.setter` | a setter with a Bandana parameter, such as `setBandanaManager` | yes |
| `acquire.constructor-param` | an unannotated Bandana constructor parameter of a class named in the descriptor | yes |
| `acquire.locator` | `ComponentLocator.getComponent(BandanaManager.class)` | yes |
| `acquire.container` | a `ContainerManager` lookup of `bandanaManager`, or autowiring of a class with a Bandana field | yes |
| `acquire.descriptor` | a `<component-import>` of a Bandana interface | yes |
| `acquire.spring-xml` | an `<osgi:reference>` to a Bandana interface, a bean with a `bandanaManager` property or argument, or a host-components file | yes |
| `acquire.generated` | a Bandana import or Spring Scanner import entry in the jar with no source reference | yes |
| `acquire.reflective` | a string literal naming a Bandana class or `bandanaManager` | yes |
| `read.value` | `getValue(context, key)`, with the context, the key and the static value type. When the scanner could not follow the call, `facts.unresolved` names why (`receiver-unresolved` or `method-reference`) and the class becomes a `context-unresolved` report. | yes |
| `read.keys` | `getKeys(context)`, and whether the loop filters keys by a prefix. When the scanner could not follow the call, `facts.unresolved` names why (`receiver-unresolved` or `method-reference`) and the class becomes a `context-unresolved` report. | yes |
| `write.set` | `setValue`, with the static value type and a literal `null` or `""`. When the scanner could not follow the call, `facts.unresolved` names why (`receiver-unresolved` or `method-reference`) and the class becomes a `context-unresolved` report (`internal-write-path` for a write through an internal route or a manager looked up by name). | yes |
| `write.remove` | `removeValue`. When the scanner could not follow the call, `facts.unresolved` names why (`receiver-unresolved` or `method-reference`) and the class becomes a `context-unresolved` report (`internal-write-path` for a write through an internal route or a manager looked up by name). | yes |
| `legacy.settings-manager` | `SettingsManager.getPluginSettings` or `updatePluginSettings` | yes |
| `key.confluence-owned` | a literal equal to a Confluence-owned key, or starting with `plugin.settings.` | no |
| `xstream.module` | an `<xstream-security>` module and its types | no |
| `xstream.direct` | `ConfluenceXStreamManager`, `com.thoughtworks.xstream` or `com.atlassian.confluence.setup.xstream` | no |
| `sql.bandana` | a string literal that names the `BANDANA` table or one of its columns | yes |
| `velocity.bandana` | a Velocity template that mentions Bandana | yes |
| `store.content-property` | `ContentPropertyService` or `ContentPropertyManager` near Bandana use | no |
| `secret.hint` | a key, context or field name that suggests a secret, near a Bandana call | no |
| `json.library` | Jackson or `ConfluenceJsonObjectMapper` in a file that uses Bandana | no |
| `namespace-method` | `createSettingsForNamespace` | no |
| `store.same-site` | app code that calls `get`, `put` or `remove` on the plugin-settings namespace and key of a Bandana site | no |
| `bamboo.signal` | `com.atlassian.bamboo.bandana`, which is Bamboo's and not this migration | no |
| `hint.early-read` | a Bandana read in a constructor, `onStart`, `afterPropertiesSet`, `@PostConstruct` or a listener | no |
| `hint.existing-task` | an existing plugin upgrade task: its build number, plugin key, and whether it is a finalization task, names Bandana types, writes through services or loops over spaces | no |
| `hint.plugin-key` | a `getPluginKey()` literal that differs from `Atlassian-Plugin-Key` | no |
| `hint.dash` | a `-` in a context or key literal | no |
| `hint.long-key` | a constant key over 100 characters, or a key built at run time | no |
| `hint.null-empty-write` | a literal `null` or `""` written | no |
| `hint.ordered-collection` | an ordered map or set, or a list that may end in `""` | no |
| `build.import-mandatory` | a Bandana package that resolves as mandatory under the first matching `Import-Package` entry | no |
| `build.import-unlisted` | no Bandana entry in `Import-Package`; the trailing pattern decides | no |
| `build.release-above-21` | `maven.compiler.release` or `target` above 21 | no |
| `build.compile-sdk` | the Confluence compile version and where it is set | no |
| `build.transformer-required` | no `Atlassian-Plugin-Key` instruction, or `<component>`, `<component-import>` or `<module-type>` in the descriptor | no |
| `build.spring-scanner` | the Spring Scanner Maven plugin and `<atlassian-scanner:scan-indexes/>`, and which of them is present | no |
| `build.ao` | an Active Objects dependency or module | no |
| `build.unit-tests` | unit tests outside integration-test packages, with a test framework dependency | no |
| `build.compile-error` | a compiler error from `--build-log`, and whether it sits at a removed-member finding | no |
| `build.compile-baseline` | a Confluence compile version below 10.2 | no |
| `build.import-instruction` | whether the POM has an `Import-Package` instruction, whether `<instructions>` is empty, and whether the instruction is inherited | no |
| `jar.import` | a Bandana `Import-Package` entry of the built manifest and its resolution, and Bandana packages the classes reference but the manifest does not import | yes |
| `jar.dynamic-import` | a `DynamicImport-Package` entry that covers Bandana | yes |
| `jar.plugin-key` | whether the manifest has `Atlassian-Plugin-Key` | no |
| `jar.class-ref` | a class whose constant pool, descriptors or signatures name a Bandana type | yes |
| `jar.start-loaded` | a class the plugin system or Spring creates at start: named by the Spring Scanner index, a descriptor `class=` attribute or Spring XML, annotated as a component, or in a REST package | no |
| `jar.class-version` | a class file above major version 65 (Java 21) | no |
| `jar.string-ref` | a string constant naming a Bandana class, `bandanaManager` or the `BANDANA` table | yes |
| `jar.unmatched` | a jar class with Bandana references and no source finding, or a top-level class whose built classes (nested and anonymous classes included) make more calls to a Bandana manager's `getValue`, `setValue`, `removeValue` or `getKeys` than the source scan found reads and writes of that kind in it (`facts.calls`, `facts.jarCalls`, `facts.sourceCalls`, `facts.classes`) | yes |

## Site IDs

`<kind>:<namespace>/<key>`. The kind runs up to the first `:`, the namespace up to the first `/` after it, and the key
is the rest. In the namespace only, `%` is written `%25` and `/` is written `%2F`. IDs never contain line numbers, so
they survive edits elsewhere in the file. All reads and writes of the same kind, namespace and key are one site.

| Site | Kind | Namespace | Key |
|---|---|---|---|
| global context | `global` | `_GLOBAL` | literal key |
| space context | `space` | `<space key>` | literal key |
| context from a supplied string | `supplied-string` | `<supplied>` | literal key |
| `ConfluenceBandanaContext(<constant>)` | `named` | the constant | literal key |
| `NoParentBandanaContext(<constant>)` | `no-parent` | the constant | literal key |
| app context class with a constant `getContextKey()` | `app-class` | that value | literal key |
| `SettingsManager` plugin settings | `settings-manager` | `_GLOBAL` | `plugin.settings.<plugin key>` |
| code-only or class-level item | `code` | the class name | `-` |

A key built at run time with a constant prefix `p` is written `p<runtime>`, one without a prefix `<runtime>`, and a
`getKeys(context)` site has the key `<all keys>`. Examples: `global:_GLOBAL/com.example.teamboard.title`,
`space:<space key>/com.example.teamboard.columns`, `named:com.example.teamboard.boards/<all keys>`,
`code:com.example.teamboard.BoardRecordUsage/-`.

A decision ID is `<slug>@<site ID>`, or `<slug>@module` for a module decision; split it on the first `@`.

## Statuses

`status` is one of `applicable`, `already-compatible`, `not-applicable`, `uncertain` and `blocked`. Each status carries
one or more reasons in `statusReasons`:

| Reason | Status | When |
|---|---|---|
| `bandana-findings` | `applicable` | a Bandana finding in main scope that is not excluded |
| `no-findings-jar-scanned` | `not-applicable` | no applicability finding, and the built jar was scanned |
| `bamboo-only` | `not-applicable` | the only signal is Bamboo's own Bandana package |
| `jar-not-scanned` | `uncertain` | no applicability finding in source, but no built jar was scanned |
| `jar-mismatch` | `uncertain` | no applicability finding, or an existing conversion package only, and the scanned jar holds no class or misses a top-level class of the module's main Java sources (gap `jar-mismatch`): it was not built from these sources. Build the module and scan its own jar |
| `build-failed-unparsed` | `uncertain` | the build log shows a failed build, but no compiler error that the scan could map to a file of the module (for example a manifest, bnd or dependency error, or errors only outside the roots) |
| `scan-incomplete` | `uncertain` | the scan could not read every file (`scan.json` `complete` is `false`) |
| `compile-error-outside-removed-members` | `uncertain` | the build log has a compiler error that is not at a removed Bandana member |
| `source-only` | `applicable` | every compiler error sits at a removed Bandana member; the jar is scanned once those sites are changed |
| `removed-member-needs-decision` | `blocked` | a removed-member site needs a decision, so the module cannot be built yet |
| `lexical-only-without-jar` | `uncertain` | Kotlin, Groovy or Scala sources were read by type reference only, and no jar was scanned |
| `transformer-required` | `blocked` | the plugin needs `transformerless-plugin-conversion` first |
| `compiles-against-11` | `blocked` | the module compiles against Confluence 11; Bandana code cannot be built there |
| `bytecode-above-21` | `blocked` | the module targets bytecode above Java 21 |
| `compile-baseline-open` | `blocked` | the module compiles against a version below 10.2 and `compile-baseline` is open |
| `compile-baseline-below-10.0` | `blocked` | the module compiles against a version below 10.0 |
| `retire-unconfirmed` | `blocked` | the tree carries a release that converts data, the module now targets Confluence 11, and `retire` is not answered `confirmed-published` |
| `existing-bridge` | `already-compatible` | a built jar was scanned; every remaining Bandana reference is in classes that are not start-loaded and are used only by an existing upgrade task; that task holds the presence-check string, reads the product version, can throw from `doUpgrade` and is exported as a `PluginUpgradeTask`; both Bandana packages are optional in the built manifest; and the other bridge checks that a scan can read pass. Anything less is `applicable` (`bandana-findings`). Needs the module's sources as well as the jar, because the scanner finds the upgrade task in the sources: a jar scanned without them is not `already-compatible`. |

## Exit codes

| Subcommand | 0 | 1 | 2 | 3 | 64 |
|---|---|---|---|---|---|
| `scan` | complete | — | incomplete (`scan.json` still written) | — | usage error |
| `plan` | complete (status in the JSON) | — | the input scan is incomplete (`plan.json` still written) | — | usage error, wrong schema |
| `generate` | written, or dry run | — | error | refused | usage error |
| `fix-imports` | written, nothing needed, or dry run | — | error | refused | usage error |
| `verify` | complete (verdict in the JSON) | with `--require-pass`: `FAIL`, or `PASS_WITH_RESIDUE` with a residue class that `--accept-residue-from` does not list | incomplete | — | usage error |

Any nonzero exit of `scan`, `plan` or `verify` means inspection is incomplete. Any nonzero exit of `generate` or
`fix-imports` is a blocker. Never write by hand what a helper refused.

## Site kinds the skill does not convert yet

This version of the skill holds the following site kinds and options. A held site stays in the plan with `heldBy`
naming the hold, its code is not changed, and an answer to its decision is recorded but not applied.

| Hold | What it means |
|---|---|
| `space-copy` | The skill does not yet convert space-scoped values automatically; it lists them as a decision. |
| `named-context-copy` | The skill does not yet convert values stored under a named or app-defined context automatically; it lists them as a decision. |
| `default-release-mode` | This decision has no documented default yet; answer it to continue. |
| `default-key-prefix` | This decision has no documented default yet; answer it to continue. |
| `default-space-destination` | This decision has no documented default yet; answer it to continue. |
| `default-app-codec` | This decision has no documented default yet; answer it to continue. |

`plan.md` and the report print a `default-*` sentence only while a decision whose default it holds is still open.
