# Behavior-preserving migration procedure

## Establish scope and contracts

Record exact target Jira, compile-time SDK, active Maven profiles, CC3/CC4 versions
and packaging owners. Inventory each usage: source, operation, replacement,
input/output examples, null/order/mutation rules and verification. Use
[api-mapping.md](api-mapping.md) only for its named signatures. Inspect actual
producer artifacts for additional candidates; obtain confirmation rather than
inventing product changes or replacement APIs.

Preserve app-owned public names, REST/serialized shapes, persisted data, exported
interfaces and existing expected answers. A library migration does not authorize
an unrelated breaking change. Trace templates, callbacks, reflection and consumers,
not only Java imports. Ask before changing a behavior intentionally.

## Dependencies and ownership

Perform these changes yourself within approved scope; no bundling capability or
its artifacts are prerequisites.

| Owner | Declaration / runtime owner | Required action |
|---|---|---|
| Jira plugin | Direct `org.apache.commons:commons-collections4`, `provided` | Import Jira's exported packages; never embed or export a private CC4 copy. |
| Shared library embedded by Jira and other products | Direct CC4, `compile` | Migrate its owned CC3 usage too; use no Jira APIs. Declare the dependency in this module, not only a consumer or parent. |
| Other product plugin consuming that library | Product-specific packaging | Inspect read-only and report required work, with paths and evidence. Do not edit it in a Jira-scoped run. |

For Jira 12.0.0, compile both Jira and shared code against **CC4 4.4**.
Confluence 11.0.0 and RefApp 9.0.6 carry 4.5.0 internally; that is not a version or
export guarantee for a Jira app. Recheck later Jira targets. Platform 9 BOMs do
not declare a CC4 version. Omit an explicit version only after the effective model
proves applicable management supplies the verified compatible version.

```xml
<!-- In the shared library: direct dependency, not only dependencyManagement. -->
<dependency>
  <groupId>org.apache.commons</groupId>
  <artifactId>commons-collections4</artifactId>
  <version>4.4</version>
  <scope>compile</scope>
</dependency>
```

The Jira plugin declares the same coordinates/version directly with
`<scope>provided</scope>`. This direct declaration takes precedence over the
shared library's transitive compile dependency. Verify the effective tree and
packaged artifact; do not assume custom embedding rules respect Maven scope.
Preserve unrelated dependency management and existing instructions.

Confluence 11.0.0 does not export CC4. Its consumer must separately provide a
private CC4 runtime after a shared-module migration. In particular, an embedding
allowlist containing only the shared artifact does not include its CC4 dependency;
a trailing mandatory `Import-Package: *` can then generate an unresolved CC4
import. Report the consumer POM, allowlist, import policy and required separate
bundling, without changing that consumer. Do not leave shared source on CC3 to
avoid this follow-up, and do not claim the whole multi-product reactor is ready.

Remove CC3 declarations only after checking owned code, generated adapters,
serializers, reflection, tests and embedded legacy dependencies. A skipped old
Jira call can still need CC3 at compile time; do not remove its prerequisite or
bundle CC3 in an attempt to repair the removed descriptor.

## Adapt owned collection operations

Choose replacements by actual behavior, not package spelling. The following
contracts are verified for CC3 3.2.2 `MultiHashMap` and CC4 4.4
`ArrayListValuedHashMap`; inspect other implementations and factories separately.
For `a -> [1,2]` and `b -> [3]`:

| Operation | Old behavior | CC4 behavior / preserving choice |
|---|---|---|
| `size()` | 2 keys | 3 mappings; use `keySet().size()` for the old key count |
| `get(missing)` | `null` | Empty live collection; `containsKey` tests presence, `asMap().get` preserves null lookup |
| `entrySet()` | Key to collection, 2 entries | `asMap().entrySet()`; `entries()` instead has 3 flattened entries |
| `values()` | Flattened values for this implementation | Flattened values; verify other old implementations |
| `put(key,value)` | Returns the inserted value | Returns boolean; adapt any caller observing the result |
| `remove(key,value)` | Removed value or null | `removeMapping` returns boolean; preserve return/error contracts explicitly |
| `remove(key)` | Collection as `Object`, or null if absent | Collection, empty if absent; adapt null-sensitive consumers |
| `Map` relationship | Implements `Map` | Not a `Map`; select a suitable view, never cast |

### Before and after

```java
// Before: keys, missing key and one entry per key.
MultiMap index = new MultiHashMap();
index.put("alice", "A");
index.put("alice", "B");
int owners = index.size();
Collection<?> absent = (Collection<?>) index.get("nobody");
for (Object item : index.entrySet()) {
    Map.Entry<?, ?> entry = (Map.Entry<?, ?>) item;
    render(entry.getKey(), ((Collection<?>) entry.getValue()).size());
}
```

```java
// After: same meanings, not just renamed types.
MultiValuedMap<String, String> index = new ArrayListValuedHashMap<>();
index.put("alice", "A");
index.put("alice", "B");
int owners = index.keySet().size();
Collection<String> absent = index.asMap().get("nobody");
for (Map.Entry<String, Collection<String>> entry : index.asMap().entrySet()) {
    render(entry.getKey(), entry.getValue().size());
}
```

Alternatively use `!index.containsKey(key)` for a missing-key branch. Do not use
`get(key) == null` on CC4, or replace a null test with `isEmpty()` without checking
whether a stored empty collection is meaningful in the old implementation.
`get` is a live view: reads do not insert a key, mutation may. `asMap()` is not a
universal mutable `Map` substitute; audit every operation on the returned view.

Preserve list-versus-set multiplicity, per-key order, nulls, iterator removal,
view liveness, equality, exception handling and concurrency. `MultiValueMap`
custom factories can implement set semantics; do not always replace them with
`ArrayListValuedHashMap`. Do not sort or deduplicate unless the old contract did.
For other collections verify union **multiplicity**, LRU access order/eviction,
BidiMap uniqueness/replacement, and predicate/transformer behavior. CC4 functional
interfaces are not `java.util.function` interfaces; adapt explicitly when needed.
Avoid CC4 APIs introduced after 4.4 when the runtime is 4.4.

Trace every receiver whose type changes, including inferred types and templates.
A `MultiValuedMap` is not a `Map`; test the actual rendering engine and select
`values()`, `entries()` or `asMap().entrySet()` according to what that consumer
previously iterated. Do not assume a particular Velocity/WebWork/Soy/JSTL adapter
or change rendered output to silence an error. Recheck serializers, persisted
representations and third-party adapters as independent contracts.

## Jira API boundaries

A full migration targets the actual Jira 12 compile API as well as runtime. An old
SDK declaration is a migration input, not inherently a prohibition on changing
it. Confirm authorization for the owning build configuration; use the caller's
exact target and compatible dependency management rather than guessing versions.

Adapt changed parameters, return types, fields, implementations and callbacks,
and rebuild all affected consumers against the actual **Jira 12 compile-time
API**, not just a Jira 12 test runtime. For example:

```java
// Jira 11 compilation
MultiMap inverted = com.atlassian.jira.util.MapUtils.invertMap(input);
int keys = inverted.size();
// Jira 12 compilation
MultiValuedMap<?, ?> inverted = com.atlassian.jira.util.MapUtils.invertMap(input);
int keys = inverted.keySet().size();
```

The changed return type is part of the JVM method descriptor. Even assigning the
result to `Object` does not preserve old bytecode linkage. Fields have type
descriptors too; see [diagnostics.md](diagnostics.md). Bundling CC3 restores
neither an old method nor an old field.

If the caller authorizes a target SDK property in a dedicated boundary module,
update that exact property and migrate the calls owned by that module. Check its
effective compile dependencies, not the unrelated root/plugin SDK. Keep independent
boundary modules and their properties unchanged when their skills are not selected.
A boundary module that calls Jira is Jira-specific, not a product-neutral shared
library: declare its CC4 as `provided`; only genuinely shared code uses `compile`.

If the caller actually prohibits the required target compile API, leave each affected boundary
unchanged and report source/member, actual SDK and required Jira 12 rebuild as a
skipped candidate. Do not override the SDK, hide the call behind reflection,
rewrite it to avoid the API under test, weaken assertions or call it repaired.
Continue independent owned/shared library migration only if the old boundary
still compiles; otherwise report the concrete coupled blocker.

### Handoff and manual completion when the SDK is pinned

The partial result may contain migrated app/shared collections and correct CC4
scopes, but still has old Jira member descriptors. It is not a deployable Jira 12
migration merely because it builds. Hand over each unchanged call site and its
old/target signature, the effective SDK and source of the pin, completed file
changes, behavioral evidence, and passed/failed/deferred checks. Follow the
caller's reporting contract; do not erase a blocking issue to obtain a successful
status. Required build failures remain blockers; explicitly delegated runtime
checks are deferred, never passed.

The owner can finish in the ordinary app repository, or authorize a follow-up
agent run, without changing the previous partial result's readiness claim:

1. Permit the Jira 12 build change. Update the property, parent/BOM or dependency
   management that actually supplies Jira API/core dependencies, and align any
   directly declared versions. Verify the effective POM and resolved tree. A
   runtime-only profile or testing the old JAR on Jira 12 is insufficient.
2. Adapt every listed boundary against those target signatures, including inferred
   return types, callbacks/implementations and changed fields. Preserve app
   behavior, not just compilation: `invertMap`'s old key count uses
   `MultiValuedMap.keySet().size()`, not its mapping-count `size()`.
3. Remove unused CC3 declarations/imports only after checking the rebuilt code,
   reflection and legacy dependencies. Keep Jira CC4 direct `provided` and shared
   CC4 direct `compile`; verify the packaged JAR contains no private CC4 copy.
4. Clean-build all affected consumers against the target API, run actual-method
   tests, then install on that exact Jira version and exercise the repaired host
   calls and affected features. An expected legacy linkage failure in a diagnostic
   test is not evidence of repair. Investigate other API failures or obtain scope
   approval; do not suppress tests or migrate unrelated areas without permission.
5. In a separate product-scoped change, package CC4 for each non-Jira consumer
   that needs it and validate that product. The Jira run does not complete this
   work. Record remaining limitations before making any readiness claim.

If authorization or target artifacts are still missing, stop at the documented
partial result. No SDK-pinned partial build establishes target-API compatibility.

## Exceptional private CC3 bundling

Only retain privately bundled CC3 for a demonstrated unavoidable legacy binary
that cannot safely migrate or be replaced. Record why, its reviewed version and
exact consumers. This skill performs the narrow packaging change itself using
the app's existing embedding model. Existing catalog bundling tools need their
own applicability check; never assume a tool supports CC4 or extend its catalog.

Declare the required CC3 dependency at the packaging owner, include the required
classes/JAR in the actual bundle, exclude private CC3 packages from imports where
necessary, and keep them out of exports. Inspect nested JARs and reachable
transitives. Do not make all imports optional or suppress required imports
without supplying their classes. Keep private types inside the owning
implementation: not in host calls, exported APIs, OSGi services or callbacks.
A second classloader's copy can cause `LinkageError: loader constraint violation`.
CC4 in a Jira plugin is **never** this exception: it must come from Jira.

## Verify and report

Before you report, rerun `grep -rnE 'org\.apache\.commons\.collections\.' <module>/src/main`
for the selected module and every in-scope embedded module. A hit without a
recorded private-CC3 exception means the migration is incomplete; it is not a
skipped candidate.

1. Run the smallest build/tests with the caller's profiles. Exercise real migrated
   methods against fixed examples: empty/missing/null input, repeated keys/values,
   key and mapping counts, order, mutation results, live views and exceptions.
   Compare old/new implementations where practical without changing approved
   expectations to agree with new code.
2. Inspect the effective dependency tree per packaging owner, compiled descriptors,
   plugin manifest (unfold continuation lines), nested JARs and classes. Check
   root and subpackage CC4 imports and compatible version ranges; no embedded or
   exported CC4 in Jira. Remove stale CC3 imports only when no runtime consumer
   remains. Plain shared libraries need no new AMPS/OSGi configuration.
3. Exercise plugin enablement **and feature calls** on the exact Jira target,
   including Jira boundary calls, templates and serializers. If runtime checks
   belong to the caller, record them as deferred to that owner. Compilation,
   dependency scope, synthetic classloader tests and empty grep are not runtime
   proof.
4. In the caller's existing report format list changed files, old/new mappings,
   passed/failed/deferred checks and commands, private CC3 justification if any,
   skipped Jira boundaries and remaining blockers. Name other product consumers
   requiring separate CC4 bundling, with POM/embedding evidence. Do not silently
   edit those consumers or claim cross-product readiness.

Without a requested report path, place the verification narrative beside discovery
as `.migration-state/evidence/jira-collections4/verification.md`. Generate all
prerequisites from the app and selected target.
