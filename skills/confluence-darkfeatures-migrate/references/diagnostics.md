# Failure diagnosis

Signatures from Confluence 11.0.0. Classify the earliest relevant cause, and
separate observed runtime behavior from source-only evidence.

| Signature | Interpretation and next action |
|---|---|
| `NoClassDefFoundError: com/atlassian/confluence/setup/settings/CoreFeaturesManager` | App compiled against Confluence 10 uses the removed service. Apply [migration.md](migration.md). Bundling the class cannot restore it. |
| `NoSuchMethodError: ... DarkFeatures.isDarkFeatureEnabled(Lcom/atlassian/confluence/user/ConfluenceUser;Ljava/lang/String;)Z` (or `Lcom/atlassian/user/User;`) | Old bytecode calls a removed overload. Rewrite to `isDarkFeatureEnabled(String)` and rebuild. |
| `NoSuchMethodError: ... DarkFeaturesManager.getDarkFeatures(Lcom/atlassian/confluence/user/ConfluenceUser;)...` | Use `getDarkFeaturesAllUsers()`. |
| Unsatisfied service reference or `UnsatisfiedDependencyException` naming `coreFeaturesManager` | A `<component-import>`, `<osgi:reference>` or constructor parameter still requests the removed service. Remove it, not only the call. |
| Compile: `cannot find symbol` for the removed overloads | Apply the replacement. Do not cast or use reflection to hide it. |
| A feature stays off despite the system property | Read once at JVM start. Check spelling, `atlassian.darkfeature.disabled` and any `<key>.disable` feature. |
| Compile: `cannot find symbol` for `enableUserFeature` / `disableUserFeature`, or `DefaultDarkFeaturesManager` and the other moved classes | No replacement. Report as unsupported. |
| `NoSuchMethodError: ... DarkFeaturesManager.enableUserFeature(...)` or `disableUserFeature(...)` | Per-user setter removed; no replacement. Report as unsupported; the migration is blocked. |
| `NoClassDefFoundError: com/atlassian/confluence/setup/settings/DefaultDarkFeaturesManager` (or `VacantDarkFeaturesManager`, `BuildNumberActivatedDarkFeatures`) | Class moved to an internal package. Use or mock `DarkFeaturesManager`; report as unsupported. |

The `NoClassDefFoundError`/`NoSuchMethodError` calls fail only when first reached.
A successful install does not show the app is clear: inspect bytecode with
`javap -c` or exercise each path.

Record exact versions, source locations, descriptors, sanitized errors and
commands. A clean compile or plugin enablement alone does not prove compatibility.
