---
name: confluence-darkfeatures-migrate
description: Migrate Confluence Data Center apps to Confluence 11 after the removal of CoreFeaturesManager, the two DarkFeatures.isDarkFeatureEnabled(user, key) overloads, DarkFeaturesManager.getDarkFeatures(user) and enableUserFeature/disableUserFeature, and the move of DefaultDarkFeaturesManager, VacantDarkFeaturesManager and BuildNumberActivatedDarkFeatures out of the public API. Select for executable use of those APIs or classes, injected CoreFeaturesManager services, or NoClassDefFoundError/NoSuchMethodError naming them. Apply the site-level replacements and report every per-user usage and unsupported call.
metadata:
  version: 0.1.0
---

# Confluence 11 dark-feature and core-feature API migration

Behavior-preserving migration in the app owner's repository. Target **Confluence
11 only**; Jira has no equivalent removal. Honor the caller's assess/apply/verify
phase, module scope and Maven profiles. Never commit, push or widen scope implicitly.

Confluence 11 removes `CoreFeaturesManager`, the two
`DarkFeatures.isDarkFeatureEnabled(user, key)` overloads and
`DarkFeaturesManager.getDarkFeatures(user)`. The replacements exist in 10.2, so no
SDK bump is needed, and they keep today's behavior (the user was already ignored).
The per-user *intent* of the old call is lost, so report it, never convert silently.
`enableUserFeature`/`disableUserFeature` and the moved implementation classes have
no replacement; report them as unsupported.
Replacements and descriptors: [api-mapping.md](references/api-mapping.md).

## Discover before editing

1. Resolve the exact target (11.0.0 or later) and the compile-time Confluence
   API from POMs and the caller's profiles. A runtime version property is not a
   compiler dependency.
2. Inspect in-scope JVM source (Java, Kotlin, Groovy, Scala), Velocity/JSP
   templates, `atlassian-plugin.xml`, Spring XML and test sources. Search
   `CoreFeaturesManager`, `coreFeaturesManager`, `isOnDemand`,
   `isDarkFeatureEnabled`, `getDarkFeatures`, `enableUserFeature`,
   `disableUserFeature`, `DefaultDarkFeaturesManager`, `VacantDarkFeaturesManager`,
   `BuildNumberActivatedDarkFeatures` (moved internal classes, report only; see
   [api-mapping.md](references/api-mapping.md)). Resolve symbols: a `getDarkFeatures` on another type,
   or a same-named app class, is not a finding. A hit needs no import of
   the removed class (injected fields, inferred types, `ComponentLocator` and
   `ContainerManager` lookups, mocks).
3. For each `isDarkFeatureEnabled(user, key)` and `getDarkFeatures(user)` call,
   classify the user argument: the current request user
   (`AuthenticatedUserThreadLocal.get()`), another user, or unknown. Check the
   overload by the argument's declared type; `javap -c` the built class when
   unclear.
4. Inspect shared libraries and embedded modules that the plugin ships, and the
   built artifact. Failed discovery, an unresolved POM or an unreadable module is
   not a clean scan.
5. Classify supplied failures with [diagnostics.md](references/diagnostics.md).

Write evidence to the caller's requested location, otherwise
`.migration-state/evidence/confluence-darkfeatures/discovery.md`: target and
compile API, one row per finding (file, line, API, user-argument class, planned
action), packaging and descriptor hits, gaps. No credentials or customer data.

## Decide

- **applicable:** at least one executable use of a removed API, of
  `enableUserFeature`/`disableUserFeature` or of a moved class (both reported as
  unsupported), or an injected `CoreFeaturesManager`.
- **already-compatible:** only the replacements are used, and no removed type or
  descriptor remains in source, descriptors or the built artifact.
- **not-applicable:** complete inspection finds no relevant use. Prove the scan ran: record how many source files it searched, and treat zero files, or empty output from a command whose guard or success marker did not print, as a failed scan, not a clean one. Cross-check with a second method (for example `grep -r` and a file listing) before concluding.
- **uncertain/blocked:** scope, target or an unreadable module. Ask; do not guess.

Stop on assessment-only requests or when nothing actionable remains. Otherwise
load [migration.md](references/migration.md) and apply it.
