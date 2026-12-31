# Failure diagnosis

Signatures from Confluence 10.2.15 and 11.1.0. Classify the earliest relevant
cause, and separate observed runtime behavior from source-only evidence.

| Signature | Interpretation and next action |
|---|---|
| `NoClassDefFoundError: com/opensymphony/module/propertyset/PropertySet` (or another class of the package) | Code compiled against Confluence 10 uses PropertySet; Confluence 11 no longer ships it. Classify the site and apply [migration.md](migration.md). Bundling the library brings back the types, not the data. |
| `NoSuchMethodError: ... UserAccessor.getPropertySet(Lcom/atlassian/confluence/user/ConfluenceUser;)...` | A user site. Use `getUserPreferences(user)`. |
| `NoClassDefFoundError: com/atlassian/confluence/core/ConfluencePropertySetManager` | A content or space site. Use `ContentPropertyService` or `SpacePropertyService`, and convert the stored values on 10.2. |
| `NoClassDefFoundError: com/atlassian/confluence/user/ConfluenceUserPropertySetFactory` | A user site that creates the factory itself. Use `getUserPreferences(user)`. |
| `NoClassDefFoundError: com/atlassian/user/properties/PropertySetFactory`, or an unsatisfied reference to `propertySetFactory` or `propertySetManager` | A field, `<component-import>` or `<osgi:reference>` still requests the removed bean or its package. Remove it, not only the call. |
| The bundle does not resolve on Confluence 11: `Unresolved constraint ... com.opensymphony.module.propertyset` | A mandatory `Import-Package` entry. Remove it; a bridge release's reader imports it with `resolution:=optional`. |
| `UnsupportedOperationException` from a `set…` or `remove` call on Confluence 10.2 | The property set is read-only on Confluence 10. The write was already broken; migrate it to the replacement. |
| A migrated user read returns empty for a value that exists on 10.2 | A type `UserPreferences` cannot read (Date, Double, Object, Data, XML, Properties), or a different user or key. Add the step 3 conversion, or check the owner and key. |
| A migrated content read returns empty on 11 | The value was never converted (the bridge release did not run on 10.2), the user may not view the content, or the key differs. Check the task's summary line and the run-as user. |
| `IllegalArgumentException` from `UserPreferences` | A key over 200 or a value over 100,000 characters. Report it; do not truncate. |
| `BadRequestException` or `PermissionException` from `ContentPropertyService` | A value that is not valid JSON, over 32,768 characters, or a user without edit permission on the content. |

The `NoClassDefFoundError` and `NoSuchMethodError` calls fail only when first
reached. A successful install does not show the app is clear: inspect bytecode
with `javap -c` or exercise each path.

Record exact versions, source locations, descriptors, sanitized errors and
commands. A clean compile or plugin enablement alone does not prove compatibility.
