---
skill: confluence-darkfeatures-migrate
skill-sha256: 25184cf75479
---

# Migrate Confluence apps off the removed dark-feature and core-feature APIs

Confluence 11 removes four APIs: the `CoreFeaturesManager` service, the two
`DarkFeatures.isDarkFeatureEnabled(user, key)` overloads and
`DarkFeaturesManager.getDarkFeatures(user)`. An app compiled against Confluence 10
still builds, then fails with `NoClassDefFoundError` or `NoSuchMethodError` the
first time one of these calls runs. Confluence supports only site-level dark
features, so the replacements drop the user. This page shows how to find and
replace the calls and how to verify them. The last section describes the skill.

## Is my code affected?

```bash
grep -rnE --exclude-dir=target --exclude-dir=node_modules --exclude-dir=.git \
  'CoreFeaturesManager|coreFeaturesManager|isOnDemand\(|isDarkFeatureEnabled\(|getDarkFeatures\(|enableUserFeature|disableUserFeature|DefaultDarkFeaturesManager|VacantDarkFeaturesManager|BuildNumberActivatedDarkFeatures' .
```

Resolve each hit. A `getDarkFeatures` on another type is not affected, and a call
needs no import of the removed class: check injected fields, `ComponentLocator`
and `ContainerManager` lookups, mocks, templates and `atlassian-plugin.xml`.
Pick the overload by the argument's declared type. You can skip the change when
the search finds only `isDarkFeatureEnabled(String)` and `getDarkFeaturesAllUsers()`.
Compiling is not proof: the failures appear at run time.

## Before you start

- Target Confluence 11.0.0 or later. You do not need to raise your Confluence SDK
  version: all replacements exist in Confluence 10.2, so one build runs on both.
- Decide who owns the per-user findings. Per-user dark features are gone; the user
  you pass was already ignored on Confluence 10.2, so results do not change, but
  code that suggested a per-user switch is misleading and should be reviewed.

## Migrate

| Before | After |
|---|---|
| `DarkFeatures.isDarkFeatureEnabled(user, key)` (`ConfluenceUser` or `User`) | `DarkFeatures.isDarkFeatureEnabled(key)` |
| `darkFeaturesManager.getDarkFeatures(user)` | `darkFeaturesManager.getDarkFeaturesAllUsers()` |
| `coreFeaturesManager.isOnDemand()` | `false`, then delete the dead branch |

1. Replace the dark-feature calls and remove variables and imports that become
   unused. Keep the signature of a public method, even if its user parameter is no
   longer used.
2. Remove `CoreFeaturesManager` completely: the import, field, constructor or
   setter parameter and its callers, any `ComponentLocator` lookup, the
   `<component-import>` or Spring reference to the service, and mocks in tests.
   `isOnDemand()` always returned `false` on Data Center.
3. For every call whose user is not the current request user, note that the check
   is now explicitly site-wide. If the code meant to enable a feature for one
   user, decide whether a site-level setting is acceptable.
4. `enableUserFeature` and `disableUserFeature` have no replacement. Do not switch
   them to `enableSiteFeature`: that changes the scope to the whole site and
   needs administrator permission. They already throw `UnsupportedOperationException`
   on Confluence 10.2, and they still compile against it, so the build will not
   flag them. Remove the feature or redesign it.
5. `DefaultDarkFeaturesManager`, `VacantDarkFeaturesManager` and
   `BuildNumberActivatedDarkFeatures` moved to an internal package in Confluence 11
   and are not public API. Code that names them, such as a test that builds a
   `DefaultDarkFeaturesManager`, no longer links. Use or mock the
   `DarkFeaturesManager` interface instead.

## Verify

After a clean build, run the skill's absence check on each changed module. It
needs a JDK `javap` (or `JAVAP=/path/to/javap`); `<skill-directory>` is the
installed `confluence-darkfeatures-migrate` skill folder:

```bash
bash <skill-directory>/scripts/check-absence.sh path/to/module
```

It disassembles `target/classes` and `target/test-classes` and searches
`atlassian-plugin.xml`, Spring XML and the Spring Scanner index. Only a final
`ABSENCE CHECK PASSED` line is a clean result. `REMOVED API STILL REFERENCED` means
a call or descriptor remains. `UNSUPPORTED API IN USE` lists `enableUserFeature`,
`disableUserFeature` or a moved class, which steps 4 and 5 must remove.
`ABSENCE CHECK FAILED` means the scan did not complete: the module or its tests
were not built, `javap` is missing or could not read every class file, or a
resource search failed. Fix the cause and rerun. Check embedded JARs by hand.

Then exercise the code on Confluence 11 with one dark feature on and one off.
Start the product with `-Datlassian.darkfeature.<key>=true` for the feature that
should be on (`-Datlassian.darkfeature.confluence.<key>=true` also works); the
property is read once at startup. Each path must report on for that key and off
for the other. A successful install, or a call that only links, is not evidence.

## Troubleshooting

| Symptom | Cause or fix |
|---|---|
| `NoClassDefFoundError` for `CoreFeaturesManager` | A reference remains, often in Spring or plugin XML. Remove it and rebuild. |
| `NoSuchMethodError` for `isDarkFeatureEnabled` or `getDarkFeatures` | The built artifact still holds the old call. Rewrite it and do a clean build. |
| `NoSuchMethodError` for `enableUserFeature`/`disableUserFeature`, or `NoClassDefFoundError` for `DefaultDarkFeaturesManager` and the other moved classes | No replacement. Remove or redesign the feature (steps 4 and 5). |
| A feature stays off despite the property | The property is read at JVM start: restart the product. Check its spelling, `atlassian.darkfeature.disabled` (it turns all dark features off) and any `<key>.disable` feature, which switches `<key>` off. |

## Use the skill

Ask your agent to run `confluence-darkfeatures-migrate` on a Confluence 11
app. It resolves the target and compile API, searches source, descriptors and
templates for the removed APIs, injected services and moved classes, classifies
each user argument and writes its findings to
`.migration-state/evidence/confluence-darkfeatures/discovery.md`. It concludes
"not applicable" only after recording how many files it searched. It then applies
the replacements above, removes the injected service, and reports every per-user
usage. A remaining `enableUserFeature` or `disableUserFeature` call or moved class
is reported as a blocker, not as a clean migration. It verifies with a clean
build, the absence check and your tests, and says when the Confluence 11 run is
still to be done. It does not change per-user semantics for you, replace the
per-user setters, or commit.
