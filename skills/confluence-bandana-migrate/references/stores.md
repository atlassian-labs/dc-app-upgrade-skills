# Destination stores

Open this file when a decision or a rule needs a fact about a destination store. A cell that says "not yet
confirmed" means exactly that: check it on your own test instance before you rely on it.

## Plugin settings

SAL `PluginSettingsFactory`: `createGlobalSettings()` for the global namespace, `createSettingsForKey(<namespace>)`
for any other namespace.

| Topic | Plugin settings |
|---|---|
| Value types | A `String` and a `List<String>` written on Confluence 10.2.15 were read back with the same type and content on 11.0.0 and 11.1.0. Store only `String`, `Boolean`, `Integer`, `Long`, `List<String>` or `Map<String,String>` values, with no null element. |
| Size | Keep each value's stored form at or under 90,000 characters: for a `String`, its length plus 18; for a list, set or map, twice the total length of all elements, keys and values, plus 64 for each element and 64 more. |
| Keys | Keep keys at or under 100 characters. |
| Null and empty values | Never store `null` or an empty `String`; treat them as "not storable". |
| Collections on read | Do not depend on the collection class or on trailing empty strings. |
| Namespace sharing | `_GLOBAL` and the space-key namespaces are shared: SAL stores every plugin's upgrade build number in the global namespace under `<plugin key>:build`, and Confluence's own code stores per-space data, such as colour schemes, under the bare space key. Prefix the app's keys there, and filter any key listing by that prefix. |
| Namespace methods | `createSettingsForNamespace` is not in the 10.2.15 API; use `createSettingsForKey`. |
| Space deletion and space export | In tests on Confluence 10.2.15 and 11.0.0, deleting a space removed the plugin-settings rows whose namespace is exactly the space key and left rows under an app-owned namespace such as `com.example.app:<space key>`. A space export held the space-key namespace rows, and no other plugin-settings namespace; after a space import into a fresh instance, a value under an app-owned namespace read `null`. |
| Site backup and restore | Not yet confirmed; check on your own test instance. |
| Values already there | Plugin settings may already hold this key in an old form: in tests, values that Confluence 10.2.15 had stored through Bandana's `setValue` were also in plugin settings under namespace = context string and the same key, with their Java types (`Boolean`, `Integer`, `List`, `Set`, `Map`, `String`). When you change a value's form, treat a value of the old form as missing or use a new key: in a test on Confluence 10.2.15 a `HashSet` found there made a `(String)` cast throw `ClassCastException`. |
| Permissions | Not yet confirmed; check on your own test instance. |
| Written from a plugin upgrade task | Yes: in tests, apps' upgrade tasks wrote plugin settings on Confluence 10.2.15 and the values read back on 11.0.0; on 11.1.0 the global values of one app's task read back the same. |
| Read on Confluence 11 after the upgrade | A `String` written with `createGlobalSettings().put` on 10.2.15 was read back unchanged on 11.0.0 and 11.1.0. In tests, `Boolean`, `Integer`, `Long`, `List<String>`, `Set<String>`, `Map<String, String>` and `Properties` values written with `put` on 10.2.15, in the global namespace and in a namespace opened with `createSettingsForKey("<name>")`, were read back on 11.0.0 equal and with the same class. |

## Space properties

`SpacePropertyService`, one property per space and key.

| Topic | Space properties |
|---|---|
| Keys | A property is found by its space and its key only, so keys are unique per space, not per app. Prefix them. |
| Value types, size, key length | Not yet confirmed; check on your own test instance. |
| Space deletion and export | In tests on Confluence 10.2.15 and 11.0.0, a space property was deleted with its space, was in the space export, and was restored by a space import into a fresh instance. |
| Permissions | Not yet confirmed; check on your own test instance. |
| Written from a plugin upgrade task | Do not write space properties from an upgrade task: a caught failure there rolled back the upgrade pass in tests. The skill never generates such a write. |

## Active Objects

The app's own tables. The skill reports data that belongs in Active Objects and does not convert to it.

| Topic | Active Objects |
|---|---|
| Deletion and export | In tests on Confluence 10.2.15 and 11.0.0, an app's rows that carry a space key survived the deletion of that space and were not in the space export; they were in the site backup, and on 10.2.15 a site restore brought them back. |
| Size | Not yet confirmed; check on your own test instance. |
| Written from a plugin upgrade task | Do not call Active Objects from an upgrade task: a caught failure there rolled back the upgrade pass in tests. The skill never generates such a call. |

## User stores

| Topic | `UserPreferences` | SAL `UserSettingsService` |
|---|---|---|
| Value types | `String`, `Boolean` and `Long` (the interface's methods) | not yet confirmed; check on your own test instance |
| Namespace | none per app: every caller shares one key space per user; prefix the app's keys | not yet confirmed; check on your own test instance |
| Written from a plugin upgrade task | not generated by the skill | not generated by the skill |

Secrets: Confluence 10.2.15 offers apps no secret store in its public API. Confluence 11.1.0 exports
`com.atlassian.secrets.api.plugins`. Its use by a third-party app is not yet confirmed; check on your own test
instance.

## Release order

Publish this paragraph with every release that converts data, in the release notes and on the app's listing:

> Install the release that converts the app's data on Confluence 10.2 before you upgrade Confluence to 11. Atlassian's documentation says that data must be migrated before the upgrade, and that upgrades to 11.0 are supported from Confluence 10.2.13 or later. On Confluence 11 there is no Bandana API, and Atlassian's documentation says direct access to the Bandana database table is no longer possible.

Atlassian's pages give the order only for the product: upgrade to 11.0 from 10.2.13 or later, and finish data
migration before the upgrade. They do not say which app release to run on 10.2. The Universal Plugin Manager's
compatibility page tells administrators, for apps that are compatible only once both are updated, to "upgrade the
application and then the app", which is the wrong order for this migration. So you must publish the order yourself.
