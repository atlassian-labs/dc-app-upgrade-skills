# Failure diagnosis

These are sanitized signatures, not customer logs. Separate observations from
hypotheses and synthetic JVM demonstrations. Inspect the earliest relevant cause,
the resolved compile/runtime versions, the actual plugin JAR and the caller.

| Stage / signature | Interpretation and next action |
|---|---|
| Maven: dependency version missing for `commons-collections4` | Inspect effective dependency management and active profiles. Platform 9 BOMs do not supply its version. Resolve the exact Jira target; do not infer management from a BOM name. |
| Compile: `MultiMap cannot be converted to MultiValuedMap` at a Jira call | The compiler may still resolve a pre-12 Jira API. A runtime-only version change does not change compilation. If the caller pins the old SDK, leave that boundary unchanged and report it as skipped. Otherwise obtain authorization to compile against the target API. Never cast unrelated interfaces or use reflection to hide the mismatch. |
| Compile: `Transformer<String,String>` incompatible with `Transformer<Object,Object>` | The named Jira target signatures require invariant `Object,Object` type arguments. Adapt at the boundary and preserve input validation; do not erase the type with a raw cast. |
| Compile: missing `entrySet()` on `MultiValuedMap` | Use `asMap().entrySet()` when the old contract grouped values by key. `entries()` is flattened and is not an equivalent repair. |
| Enablement: unresolved `osgi.wiring.package=org.apache.commons.collections` | A mandatory CC3 import remains without a provider. Migrate owned code; inspect any unavoidable legacy dependency before a justified private bundle. An optional import only defers resolution failure. |
| Enablement: unresolved `org.apache.commons.collections4` | Verify exact product/version and public exports, root and subpackages, import range and the real packaging owner. A non-Jira consumer may require separate private CC4 packaging; do not edit that consumer during a Jira-scoped run. |
| Invocation: `NoClassDefFoundError` / `ClassNotFoundException` naming CC3 or CC4 | Compile availability is not runtime availability. Inspect imports, exclusions, nested JARs and class origins. Preserve the first failure if later calls report initialization errors. |
| Invocation: `NoSuchMethodError: 'org.apache.commons.collections.MultiMap com.atlassian.jira.util.MapUtils.invertMap(java.util.Map)'` | Old bytecode requests the removed JVM return descriptor. Recompile an adapted caller against Jira 12; bundling CC3 cannot restore the method. Distinguish this from a library-version mismatch inside CC4. |
| Invocation: `NoSuchFieldError` for a changed field such as `IssueFactory.TO_GENERIC_VALUE` | A field descriptor also contains its type. Recompile the consumer against the confirmed target field; this is not a missing-method failure. |
| Invocation: `AbstractMethodError` | Inspect implementations/subclasses and the exact target interface descriptor. Rebuild affected producers and consumers; do not assume namespace replacement is sufficient. |
| Invocation: `LinkageError: loader constraint violation` naming a collection type | A private copy crossed a boundary wired to another loader. Jira CC4 must be provided/imported, never embedded. Private CC3 must remain inside its owning implementation. Do not export a private copy to mask the issue. |
| Invocation: `ClassCastException` between collection types or loaders | Check API type compatibility and class identity separately. CC3 and CC4 are not interchangeable, and `MultiValuedMap` is not a `java.util.Map`. Inspect the actual template/serializer contract instead of adding a cast. |
| No exception, but counts or rendered output change | Check key count versus mapping count, missing key versus empty view, grouped versus flattened entries, duplicate handling and ordering. Restore the old behavior, not the expected values. |

## Evidence and limits

Record exact versions, source locations, signatures/descriptors, sanitized primary
errors, commands and outcomes. Successful compilation, a clean source search,
Maven scope, synthetic classloader tests or plugin enablement alone do not prove
feature compatibility. Exercise real app methods and consumers. Missing runtime
validation stays deferred, not passed. Preserve the caller's reporting format;
this skill does not introduce a new orchestrator report contract.
