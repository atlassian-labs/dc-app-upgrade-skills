---
name: jira-collections4-migrate
description: Migrate vendor-owned Maven apps to Jira 12 after Commons Collections 3 export withdrawal and Jira API signature changes. Select for executable CC3 usage, including in shared libraries, changed Jira collection APIs or collection build/linkage failures. Preserve behavior; use host-provided CC4 in Jira and declare CC4 in shared libraries, reporting separate packaging work for other products.
metadata:
  version: 0.1.0
---

# Jira 12 Commons Collections migration

AI-guided, behavior-preserving migration in an ordinary app repository; no global
type-replacement recipe. Target **Jira 12**, producing artifacts for Jira 12 and
later, not a Jira 11-compatible binary. Recheck APIs/exports for later targets.
Honor the caller's assess/apply/verify phase, module scope and Maven profiles.
Never commit, push or widen scope implicitly.

Migrate owned CC3 code to CC4, **including every in-scope shared library the
plugin embeds, in the same task**. That is source migration, not dependency
bundling. Packaging work that the migration leaves for another product's plugin
is reported and is not a reason to keep shared source on CC3. Jira plugins use
CC4 as a direct **provided** dependency, never embedded. Declare CC4 as
`provided` in the Jira plugin's own POM even when the plugin already compiles
through a shared library's CC4: otherwise the plugin can package a private copy,
and Jira calls whose signatures name CC4 types then fail with a `LinkageError`.
Shared libraries use a direct **compile** dependency and no Jira APIs. Other
product plugins are read-only consumers in a Jira run: identify their required
packaging work. Another product consuming a shared library, or the library
documenting that it uses CC3, is never a reason to skip it when the caller lists
it in scope: migrate it and report the other consumers' packaging separately.
Private CC3 is only an evidence-backed exception for an unavoidable legacy
dependency, not the default for shared code and not a repair for a changed Jira
signature. Private types must not cross host or cross-bundle API boundaries.

## Discover before editing

1. Confirm the exact target and compile-time Jira SDK separately. Inspect target
   distribution `WEB-INF/classes/osgi/public-packages.txt` and
   `public-packages-excludes.txt`, plus the shipped CC4 artifact. Resolve missing
   artifacts through the caller's Maven settings; a dependency JAR alone is not
   proof of an OSGi export. Do not depend on another capability's export snapshots.
   Resolve the Jira WAR as `com.atlassian.jira:atlassian-jira-webapp:TARGET_VERSION:war`.
   Jira 12.0.0 exports CC4 **4.4**; do not infer the version from another product.
2. Inspect in-scope Java/Kotlin/Groovy/Scala source, generated-source inputs,
   descriptors, reflection, serializers and view models for executable
   `org.apache.commons.collections.` usage and affected Jira members. Search
   [api-inventory.tsv](references/api-inventory.tsv) member names even without CC3
   imports: inferred types, callbacks, overrides and fields can hide dependencies.
   Inspect all relevant rows, including nested/protected members, generic signatures
   and class hierarchies; use [api-mapping.md](references/api-mapping.md) for exceptions.
   For different versions, inspect the relevant used declarations in their actual
   producers (`javap -protected -s` and generic signatures), including Software
   bundles where used. The inventory is version-specific; a full product rescan
   is not a prerequisite. Unavailable relevant APIs mean incomplete inspection,
   not an unaffected app.
   Comments and plain strings are not applicability; executable class-name strings are.
   Run the search as a shell command for every in-scope module, embedded shared
   libraries included, for example
   `grep -rnE 'org\.apache\.commons\.collections\.' MODULE/src/main`. An empty
   result from another search tool alone does not show that a module is clean.
3. Read effective POMs and dependency trees with the caller's profiles for CC3,
   CC4 and `jira-api`: resolved versions, management, scopes and embedded consumers.
   If resolution fails, inspect parents/declarations first; failure is not a clean
   scan. Trace shared-module consumers read-only, including other product plugins.
   Maven resolves a relative `-Doutput` or `-DoutputFile` against a POM's
   directory, not the shell's working directory, and `dependency:tree` writes its
   file once per module. Pass an absolute path, with `-DappendOutput=true` for
   `dependency:tree` in a reactor so that later modules do not overwrite it.
4. Inspect actual plugin contents, nested JARs, unfolded manifest headers,
   `Bundle-ClassPath`, imports/exports and authoritative AMPS/bnd configuration.
   Source and Maven scopes alone do not establish runtime ownership. Distinguish
   test-only libraries and unavoidable transitive legacy consumers.
5. Inventory existing behavioral contracts: key versus mapping counts, missing
   keys, live views, duplicates, order, mutations/return values, nulls, serialization
   and templates. Preserve approved examples and assertions, not just compilation.
   Diagnose supplied failures with [diagnostics.md](references/diagnostics.md).

Write evidence to the caller's requested location, otherwise
`.migration-state/evidence/jira-collections4/discovery.md`: scope/consumers;
source locations; resolved dependencies and old/target signatures; export and
packaging evidence; behavioral contracts; per-finding decisions and uninspected
areas. Keep credentials, sensitive payloads and signed URLs out of reports.

## Decide

- **applicable:** confirmed owned CC3 usage (including shared modules), a changed
  Jira signature, or actionable collection dependency/packaging failure.
- **already-compatible:** target calls and behavior are verified, Jira imports
  its CC4, shared dependency declarations are correct and any private CC3 exception
  is justified and contained. A clean grep or build alone is insufficient.
- **not-applicable:** complete inspection finds no relevant usage, or the caller
  requests a different product. Report out-of-scope consumer work separately.
- **uncertain/blocked:** scope, target artifacts, configuration or semantics are
  unresolved. Ask rather than invent a replacement or call this a clean scan.

Changed Jira API boundaries require rebuilding against the target compile-time
API. Establish permission per owning module/property; an old SDK version alone
is not a prohibition. When the caller authorizes an isolated boundary module's
SDK update, use that exception and repair its calls; a different module's pinned
SDK must not cause those authorized calls to be skipped. Resolve the effective
compile API and clean-rebuild that module. Preserve unrelated SDK properties.
Only genuinely prohibited boundaries remain unchanged and reported as unresolved;
follow the caller's blocker/partial-work policy. Do not use reflection or suppress
the calls. A partial result is not Jira 12 readiness; provide manual completion
steps from the migration reference.

Stop for assessment-only requests or when no actionable migration remains.
Otherwise load [migration.md](references/migration.md). Three of its sections
apply to every migration, whatever the findings:
"Establish scope and contracts", "Dependencies and ownership" and
"Verify and report". Then load the scoped API mapping. Report using the
caller's existing format.
