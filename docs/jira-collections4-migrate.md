---
skill: jira-collections4-migrate
skill-sha256: 9e8f96301331
---

# Migrate Jira apps to Commons Collections 4

Jira 12 replaces the public Commons Collections 3 library with Commons
Collections 4 and changes several Jira API signatures to use the new types.
Migrate both your own collections and affected Jira calls while preserving their
behavior. The last section explains the corresponding skill.

**Status:** use this guidance conditionally for Jira apps that own CC3 usage or
changed Jira API descriptors. Successful migration of app-owned collections is not
proof that changed Jira calls were rebuilt and run on Jira 12.

## Is my code affected?

Search source and configuration, then trace real callers and consumers:

```bash
git grep -n -E 'org\.apache\.commons\.collections\.|commons-collections|invertMap|getAssociatedWorkflows|getConfigsByConfig|getWorkflowTransitionMap|setWorkflowTransitionMap|getIssuesInContext|getBulkEditBeans|TO_GENERIC_VALUE|getIsSetPredicate'
```

Include shared libraries, callbacks, overrides, `CustomFieldParams.transform`,
Kotlin/Groovy/Scala source, generated adapters, reflection, templates and
serializers. An inferred return type can hide a changed Jira call without any
CC3 import. Comments and test-only dependencies alone do not require migration.

You can skip the change when complete inspection finds no relevant usage, or
when your app already uses the target APIs and correctly packaged CC4 with
verified behavior. Successful compilation alone does not establish readiness.
This migration targets Jira, not other product plugins.

## Before you start

- The migrated Jira artifact supports Jira 12 and later, not Jira 11. Establish
  the exact target and the **compile-time** Jira SDK independently from the test
  runtime. Check APIs and exports again for later versions.
- Jira 12.0.0 exports CC4 **4.4**. Verify the target distribution's
  `WEB-INF/classes/osgi/public-packages.txt`, `public-packages-excludes.txt` and
  shipped library; a library present in a distribution can still be internal
  rather than publicly exported.
  Resolve the Jira WAR as `com.atlassian.jira:atlassian-jira-webapp:TARGET_VERSION:war`.
- Identify packaging owners and shared-module consumers. Shared code compiles
  against 4.4 for that Jira target, even if another product ships a newer library.
  Platform 9 BOMs do not provide a CC4 version; inspect effective management.
- Keep fixed examples and tests for counts, absent keys, duplicate values, order,
  mutations, templates and serialized output. Do not change expected answers to
  match the new implementation.

## Migrate

### 1. Declare dependencies at their owners

Replace owned CC3 usage in Jira-specific **and shared** code. The shared module
itself declares:

```xml
<dependency>
  <groupId>org.apache.commons</groupId>
  <artifactId>commons-collections4</artifactId>
  <version>4.4</version>
  <scope>compile</scope>
</dependency>
```

The Jira plugin declares the same dependency directly with `provided` scope.
This direct declaration takes precedence over the shared module's transitive
compile dependency. Jira must import its host's CC4, **never bundle it**.
Keep Jira APIs out of the shared module. Omit the explicit version only if the
effective model demonstrably manages the correct target-compatible version.

Other product consumers require separate packaging work. Confluence 11.0.0
keeps CC4 4.5.0 internal, so a plugin embedding the migrated shared library must
bundle CC4 itself. An embedding allowlist containing only the shared library
plus a mandatory wildcard package import is insufficient. Make that change in
a separate product-scoped task, not silently during a Jira migration.

### 2. Preserve semantics, not just class names

Before:

```java
MultiMap index = new MultiHashMap();
index.put("owner", "A");
index.put("owner", "B");
int owners = index.size();
Collection<?> issues = (Collection<?>) index.get(person);
String text = issues == null ? "unassigned" : issues.size() + " issues";
```

After:

```java
MultiValuedMap<String, String> index = new ArrayListValuedHashMap<>();
index.put("owner", "A");
index.put("owner", "B");
int owners = index.keySet().size();
String text = index.containsKey(person)
        ? index.get(person).size() + " issues" : "unassigned";
```

| CC3 operation or contract | CC4 choice |
|---|---|
| Key count with `size()` | `keySet().size()`; CC4 `size()` counts mappings |
| Missing-key null lookup | `containsKey` for presence, or `asMap().get` for a null-sensitive lookup |
| Grouped `entrySet()` | `asMap().entrySet()`, not flattened `entries()` |
| `MultiHashMap` duplicate values | List-valued map; inspect custom factories before choosing a replacement |
| `put` and two-argument `remove` results | Adapt inserted/removed-value contracts to the target boolean operations explicitly |
| A `Map` consumer | Select the required view; `MultiValuedMap` is not a `Map` |

Review live views, nulls, stored empty collections, per-key order, iterator
mutation, exception behavior and concurrency. Do not assume `asMap()` supports
all operations of an arbitrary mutable `Map`. Verify union multiplicity, LRU
access order, BidiMap uniqueness and functional-interface behavior too.

Trace templates and serializers to the changed value; test their actual output
instead of assuming how a rendering engine iterates the new type. Preserve app
API names, wire formats and persisted data unless a separate breaking change is
explicitly approved.

For the remaining Jira API mappings, inspect the combined
[API inventory](../skills/jira-collections4-migrate/references/api-inventory.tsv)
and select the right target type. Do not assume every declaration is a CC4 replacement.
`PluginVelocityResourceLoader` `ExtendedProperties` maps to `org.apache.velocity.util.ExtProperties`,
and `ListEventTypes` uses `com.atlassian.jira.util.collect.MultiMap`. Check class
hierarchy, fields and generic bounds before editing.

### 3. Adapt and rebuild Jira API calls

```java
// Before, compiled against Jira 11:
MultiMap result = com.atlassian.jira.util.MapUtils.invertMap(input);
int keys = result.size();
// After, compiled against Jira 12:
MultiValuedMap<?, ?> result = com.atlassian.jira.util.MapUtils.invertMap(input);
int keys = result.keySet().size();
```

A changed return type changes the JVM descriptor; even assigning the result to
`Object` does not repair old bytecode. Inspect changed parameters, fields,
callbacks and implementations as well. The named target transformer APIs take
`Transformer<Object,Object>`, not `Transformer<String,String>`; avoid raw casts.

A full migration must update the **compile-time** Jira API to the authorized
exact target, not just change the product runtime. An old version in the POM is
not by itself a requirement to keep it. Confirm permission to edit its owning
property, parent/BOM or dependency management, including any explicit API/core
versions. Check the effective POM and dependency tree after the change.

When the caller explicitly requires the old SDK, leave affected Jira boundaries
unchanged. Independent collection code may migrate if it still compiles, but the
result is **partial, not ready for Jira 12 deployment**. Keep the remaining source
locations and old/target signatures in the report. Do not hide calls behind
reflection or call an unchanged boundary repaired.

#### Finish a partial migration manually

1. Review the report and obtain permission to update the compile-time SDK. Work
   in your actual app's build configuration; changing only a test-runtime profile
   does not change the API used by the compiler.
2. Align Jira dependencies to the exact target, then adapt all reported host
   calls, fields and implementations. For `MapUtils.invertMap`, use the CC4
   `MultiValuedMap` result shown above and preserve key-count semantics. Rebuild
   every consumer; replacing imports without recompilation leaves old bytecode.
3. Remove now-unused CC3 dependencies/imports after inspecting all consumers,
   including reflection and third-party libraries. Keep CC4 `provided` in Jira
   and `compile` in shared code, with no embedded CC4 in the Jira plugin.
4. Run a clean target-API build and behavior tests. Install the resulting plugin
   on the exact Jira target and invoke the previously broken paths. They must
   actually work, not merely match an expected diagnostic failure. Verify feature
   output, packaging, services and callbacks as applicable; do not hide unrelated
   compilation failures or silently expand the migration scope.
5. Complete the separate CC4 packaging task for other product plugins embedding
   shared code. Verify those products separately before claiming their readiness.

You may authorize a second skill run for these steps instead of performing them
manually. Either route requires new evidence; earlier partial-build results do
not establish success for the newly compiled target artifact.

### 4. Review exceptional private dependencies

Only an unavoidable legacy dependency justifies private CC3. Choose a reviewed
version, package its required classes with the owning app, and verify private
imports/exports and consumers. Keep its types away from host calls, exported
interfaces, OSGi services and callbacks. A private copy can cause a classloader
constraint violation across those boundaries. Existing catalog bundling tools
need an applicability check; they are not a prerequisite for this migration.
Private CC3 never restores a removed Jira method. CC4 in Jira is never bundled.

## Verify

With your actual module and profiles, run the project's corresponding commands:

```bash
mvn -pl <jira-module> -am verify -P<profiles>
mvn -pl <jira-module> help:effective-pom -P<profiles>
mvn -pl <jira-module> dependency:tree -P<profiles> \
  -Dincludes=commons-collections:commons-collections,org.apache.commons:commons-collections4
jar tf <built-plugin.jar>
unzip -p <built-plugin.jar> META-INF/MANIFEST.MF
```

Repeat dependency inspection for the shared library. Unfold manifest continuation
lines and inspect nested JARs, not only top-level filenames. Expect correct root
and subpackage CC4 imports, a compatible version range and no embedded CC4 in
Jira. Explain remaining CC3 consumers rather than deleting their prerequisites.

Exercise actual methods with empty, missing and null input, repeated keys/values,
counts, ordering, views and mutation returns. Install on the exact Jira target
and exercise Jira calls, templates and serializers. Plugin enablement alone,
a clean search, a dependency tree or synthetic JVM tests are not sufficient.
Validate other product consumers separately; document checks you could not run.

## Troubleshooting

| Symptom | Cause or next check |
|---|---|
| CC4 version missing in Maven | Check effective dependency management; do not assume Platform 9 manages it. |
| `MultiMap` cannot become `MultiValuedMap` at a Jira call | The compiler may still resolve the old Jira SDK. Runtime configuration alone is insufficient. |
| `NoSuchMethodError` at `MapUtils.invertMap` | Rebuild an adapted caller against the target API; bundling CC3 does not restore the descriptor. |
| `NoSuchFieldError` | Check a changed field's descriptor and rebuild its consumer. |
| Missing CC3/CC4 package or class | Inspect host exports, imports, actual embedding and the product-specific owner. |
| Loader constraint violation | A private type crossed a host boundary. Jira CC4 must be host-owned. |
| Wrong counts, missing-key response or output | Recheck collection semantics and views; do not alter expected answers. |

## Use the skill

Ask: “Use `jira-collections4-migrate` to assess this Jira plugin and its shared
modules for Jira 12, then apply the approved migration without changing other
product plugins.”

The skill discovers executable source/configuration, API calls, Maven scopes,
shared consumers, target exports and built bundle contents. It distinguishes
applicable, already compatible, not applicable and uncertain/blocked findings,
and stops when no actionable migration remains. It uses AI-guided local changes,
not a global type-replacement recipe. The bundled API inventory describes the
verified versions; for another target, the skill verifies relevant used members
in their actual producer artifacts. You do not need to regenerate a complete
Jira/GreenHopper API catalog to migrate your plugin.

Evidence defaults to `.migration-state/evidence/jira-collections4/discovery.md`
and `verification.md` unless you request another location. It preserves behavior,
adds owner-specific dependencies, verifies build/tests and packaging, and records
runtime checks separately. Your existing report format remains unchanged.
The developer owns unresolved API/SDK decisions, separate non-Jira packaging,
unsupported mappings and any runtime checks that could not be completed.

### What you receive and where the run ends

- **Assessment/no actionable finding:** evidence and a reasoned decision; no
  speculative source edits. Missing prerequisites or unresolved semantics remain
  visible, not an assertion of compatibility.
- **Caller-pinned old SDK with changed Jira calls:** independent collection code
  and dependency changes may be delivered after permitted checks, together with
  a list of untouched Jira calls and the completion checklist above. This is a
  partial result, not a deployment-ready artifact. Genuine build/required-check
  failures can stop the run earlier; no fixed number of changed files is promised.
- **Authorized target-API migration:** adapt the calls and build the approved
  module or whole app against Jira 12, then validate packaging and actual feature
  invocation on that target. If the
  caller owns runtime testing, hand off the rebuilt artifact with that validation
  explicitly deferred. Until it passes, report runtime readiness as unverified.

This describes intended behavior in an ordinary app repository, not a claim that
all paths have been validated by this catalog.
