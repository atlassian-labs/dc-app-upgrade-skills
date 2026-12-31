# Dark-feature and core-feature API mappings

All types are in `com.atlassian.confluence.setup.settings`. `ConfluenceUser` is
`com.atlassian.confluence.user.ConfluenceUser`; `User` is `com.atlassian.user.User`.
Every replacement exists in Confluence 10.2.15 and 11, so no SDK bump is needed.

## Mappings

| Removed in Confluence 11 | JVM descriptor | Replacement | Safe to apply automatically |
|---|---|---|---|
| `DarkFeatures.isDarkFeatureEnabled(ConfluenceUser, String)` | `isDarkFeatureEnabled:(Lcom/atlassian/confluence/user/ConfluenceUser;Ljava/lang/String;)Z` | `DarkFeatures.isDarkFeatureEnabled(String)` | Yes. Report the user argument (see below). |
| `DarkFeatures.isDarkFeatureEnabled(User, String)` | `isDarkFeatureEnabled:(Lcom/atlassian/user/User;Ljava/lang/String;)Z` | `DarkFeatures.isDarkFeatureEnabled(String)` | Yes. Same report. |
| `DarkFeaturesManager.getDarkFeatures(ConfluenceUser)` | `getDarkFeatures:(Lcom/atlassian/confluence/user/ConfluenceUser;)Lcom/atlassian/confluence/setup/settings/DarkFeatures;` | `DarkFeaturesManager.getDarkFeaturesAllUsers()`; same return type | Yes. Same report. |
| `CoreFeaturesManager` (interface and service) | class removed | None. `isOnDemand()` is always `false` on Data Center | Yes for `isOnDemand()` calls. Report any other use. |

## Why the rewrite preserves behavior

On Confluence 10.2.15 (`javap -c`) both user overloads only call
`isDarkFeatureEnabled(String)`, `getDarkFeatures(ConfluenceUser)` only calls
`getDarkFeaturesAllUsers()`, and `DefaultCoreFeaturesManager.isOnDemand()` is
`iconst_0; ireturn`. The user argument was already ignored (read from the 10.2.15
bytecode). Confluence 11 has no per-user lookup:
`getDarkFeatures()`, `getDarkFeaturesAllUsers()` and `getSiteDarkFeatures()` return
the same site plus system set.

## Per-user APIs without a replacement

`DarkFeaturesManager.enableUserFeature(...)` and `disableUserFeature(...)` (all
overloads) are absent from the Confluence 11 interface. On 10.2 they already throw
`UnsupportedOperationException`, so such a call is already failing. Do **not** map
them to `enableSiteFeature`/`disableSiteFeature`: that changes the scope from one
user to the whole site and needs administrator permission. Report each call as
unsupported with file, line and feature key.

## Implementation classes that moved

`DefaultDarkFeaturesManager`, `VacantDarkFeaturesManager` and
`BuildNumberActivatedDarkFeatures` moved from `com.atlassian.confluence.setup.settings`
to `com.atlassian.confluence.impl.feature`. They are product internals with no
replacement. Do not retarget to the internal package: program against the
`DarkFeaturesManager` interface, or mock it. Report each use as unsupported.

The Spring bean `coreFeaturesManager` was also removed, so a
`<component-import interface="...CoreFeaturesManager"/>` can no longer be satisfied.
The `darkFeaturesManager` bean remains.

## Enabling a dark feature for a test run

Set the system property `atlassian.darkfeature.<key>=true` in the JVM arguments; it
is read once at product start; `atlassian.darkfeature.confluence.<key>` is also read.
A `<key>.disable` feature switches `<key>` off, and `atlassian.darkfeature.disabled=true`
turns all dark features off.
