# Behavior-preserving migration procedure

Use [api-mapping.md](api-mapping.md) for the replacements. Do all edits yourself
inside the approved scope; no other capability or its artifacts are prerequisites.
Keep the app's public names, REST and serialized shapes, and existing tests'
expected answers. Do not bump the Confluence SDK: every replacement exists in 10.2.

## 1. Rewrite the dark-feature calls

```java
// Before
boolean on = DarkFeatures.isDarkFeatureEnabled(user, KEY);          // ConfluenceUser or User
boolean on = manager.getDarkFeatures(user).isFeatureEnabled(KEY);

// After
boolean on = DarkFeatures.isDarkFeatureEnabled(KEY);
boolean on = manager.getDarkFeaturesAllUsers().isFeatureEnabled(KEY);
```

- Drop only the user argument. Keep the key, surrounding logic and exception
  handling. Remove imports, locals and parameters that become unused, but not a
  parameter of a public or overridden method: keep the signature and ignore the
  parameter, and say so in the evidence.
- Overload choice must follow the argument's declared type. If a `User` and a
  `ConfluenceUser` overload both appear, rewrite both.
- Unit tests that stub `getDarkFeatures(user)` or a user overload switch to the
  replacement; do not change the expected answers.

### Per-user usages (always report)

Per-user dark features no longer exist. For every rewritten call whose user
argument is **not** the current request user (a parameter, a content author, a
loop variable, unknown), still apply the rewrite, because the old call already
ignored the user, and record a **per-user finding**: file, line, key, and
"per-user semantics are not supported; the result is the site-level value". For a
call on the current user, record it as informational. Never report a clean
migration when per-user findings exist; list them in the caller's report format
for the app owner to decide whether the feature should be a site-level setting.

`enableUserFeature`, `disableUserFeature` and the moved classes
`DefaultDarkFeaturesManager`, `VacantDarkFeaturesManager` and
`BuildNumberActivatedDarkFeatures` have no replacement (see
[api-mapping.md](api-mapping.md)). Do not rewrite them, and do not rely on the build
to catch them: against the 10.2 compile API they still compile, then fail at run time.
Leave each use in place and report it as unsupported (file, line, key or class).
While one remains, the migration is **blocked**, not clean; follow the caller's
blocker policy.

## 2. Remove `CoreFeaturesManager`

`isOnDemand()` always returned `false` on Data Center, so:

1. Replace each `isOnDemand()` call with `false`, then simplify the condition and
   delete the branch that can no longer run. If the dead branch has side effects
   other than the unreachable code, or the condition mixes in other terms, keep
   the other terms and record the simplification.
2. Remove every remaining reference: the import, the field, the constructor or
   setter parameter and its argument at call sites and in tests, mocks and
   `@Mock`/`@ComponentImport`-style fields, `ComponentLocator` or `ContainerManager`
   lookups, a `<component-import>` or `<osgi:reference>` for the service in
   `atlassian-plugin.xml` or Spring XML, and a bean property that injected it.
3. Remove an `Import-Package` entry only if it existed solely for this type. The
   package `com.atlassian.confluence.setup.settings` itself still exports
   `DarkFeatures` and `DarkFeaturesManager`.

A class that becomes empty is deleted only when nothing else references it.

## 3. Verify

Report each kind of check separately; none replaces the others.

1. **Build:** clean build of each changed module against the compile API in use.
   Rebuild; an old artifact keeps the removed descriptors.
2. **Absence:** after the clean build, run
   `bash <this skill>/scripts/check-absence.sh <module-dir>` for each changed module.
   It disassembles `target/classes` and `target/test-classes` and searches
   descriptors, Spring XML and the Spring Scanner index. Only
   `ABSENCE CHECK PASSED` with exit 0 is clean; empty output or a missing marker is not.
   - `REMOVED API STILL REFERENCED`: finish steps 1 and 2, rebuild, rerun.
   - `UNSUPPORTED API IN USE`: the migration is blocked; report each hit (step 1).
   - `ABSENCE CHECK FAILED`: the scan did not complete (no classes, test sources
     without `target/test-classes`, no JDK `javap` (set `JAVAP`), an unreadable
     class file or a failed resource search). Fix the cause and rerun.

   Embedded JARs (`META-INF/lib/*.jar`) are not scanned: check them by hand.
3. **Behavior:** run the app's existing tests. Where the app has a runtime test
   harness, exercise both states on Confluence 11: a feature switched **on**
   (system property `atlassian.darkfeature.<key>=true` in the product JVM) and
   one left **off**. Each migrated path must report on for the first and off for
   the second. A call that only links, or a constant return, proves nothing.
4. **Runtime:** a successful plugin install is not evidence. If no Confluence 11
   run is possible, say the runtime check is deferred; do not claim it passed.

## Evidence and limits

Record exact target and compile API, each changed file and API, per-user findings,
unsupported calls, commands run and outcomes (including the absence check's
marker line). Missing runtime validation stays
deferred, not passed. This skill does not introduce a report format; use the
caller's.
