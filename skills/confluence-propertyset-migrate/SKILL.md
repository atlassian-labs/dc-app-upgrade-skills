---
name: confluence-propertyset-migrate
description: Migrate Confluence Data Center apps to Confluence 11 after the removal of OpenSymphony PropertySet (com.opensymphony.module.propertyset), ConfluencePropertySetManager, UserAccessor.getPropertySet(ConfluenceUser) and ConfluenceUserPropertySetFactory. Select for executable use of those types, of the propertySetManager or propertySetFactory beans, of com.atlassian.user.properties or com.atlassian.core.propertyset, or NoClassDefFoundError/NoSuchMethodError naming them. Move user properties to UserPreferences, content and space properties to ContentPropertyService and SpacePropertyService, convert stored values that those stores cannot read with an upgrade task that runs on Confluence 10.2, and replace app-local OpenSymphony use.
metadata:
  version: 0.1.0
---

# Confluence 11 PropertySet migration

Behavior- and data-preserving migration in the app owner's repository. Target
**Confluence 11 only**. Honor the caller's assess/apply/verify phase, module scope
and Maven profiles. Never commit, push or widen scope implicitly.

Confluence 11 removes the package `com.opensymphony.module.propertyset`, the
class `com.atlassian.confluence.core.ConfluencePropertySetManager` (and its
`DefaultPropertySetManager`), the method `UserAccessor#getPropertySet(ConfluenceUser)`
and the class `com.atlassian.confluence.user.ConfluenceUserPropertySetFactory`.
Its data stays in the database, but no API reads it. Confluence 10 already hands
apps read-only property sets: every `set…` and `remove` call throws
`UnsupportedOperationException` there, so PropertySet writes are already broken.
Every replacement exists in Confluence 10.2, so one jar built against 10.2 runs on
both; do not bump the SDK.

- **User properties** move to `UserAccessor#getUserPreferences(ConfluenceUser)`.
  It reads and writes the same rows, so a String, Text, Boolean, Long or Int value
  needs a code change only. Any other stored type needs a data migration.
- **Content and space properties** move to `ContentPropertyService` and
  `SpacePropertyService`, a different store: the stored values need a data
  migration, which must run while the app still runs on Confluence 10.2.
- **App-local OpenSymphony use** (a memory, map or XML property set that holds no
  Confluence data) is replaced with plain Java or a library the app bundles.

Replacements, value types and limits: [api-mapping.md](references/api-mapping.md).

## Discover before editing

1. Resolve the exact target (11.0.0 or later) and the compile-time Confluence API
   from POMs and the caller's profiles. A runtime version property is not a
   compiler dependency.
2. Inspect in-scope JVM source (Java, Kotlin, Groovy, Scala), test sources,
   Velocity/JSP templates, `atlassian-plugin.xml`, Spring XML, POMs, bnd files and
   the built manifest. Search:

   ```bash
   grep -rnE --exclude-dir=target --exclude-dir=node_modules --exclude-dir=.git \
     'com[.]opensymphony[.]module[.]propertyset|ConfluencePropertySetManager|DefaultPropertySetManager|ConfluenceUserPropertySetFactory|getPropertySet[[:space:]]*[(]|propertySetManager|propertySetFactory|PropertySetFactory|DebugLoggingPropertySet|com[.]atlassian[.]user[.]properties|com[.]atlassian[.]core[.]propertyset|opensymphony[^<]*propertyset' .
   ```

   Resolve symbols: a `getPropertySet` on an app type is not a finding. A hit needs
   no import (injected fields, inferred types, `ContainerManager` and
   `ComponentLocator` lookups, mocks).
3. Classify each site (rules in [api-mapping.md](references/api-mapping.md#classify-each-site)):
   `user` (a `UserAccessor`, `ConfluenceUserPropertySetFactory` or
   `propertySetFactory` property set of a user), `content` or `space` (a
   `ConfluencePropertySetManager` property set of a page, blog post, comment,
   custom content or a space's `SpaceDescription`), `app-local` (an OpenSymphony
   property set the app creates itself), or `unknown`.
4. For each `user`, `content` and `space` site, record every key and the value
   type of each getter and setter call (`getString`, `getText`, `getBoolean`,
   `getLong`, `getInt`, `getDate`, `getDouble`, `getObject`, `getData`, `getXML`,
   `getProperties`), and whether keys are computed or enumerated (`getKeys`).
   Record how the app can enumerate the owners whose stored data must move: its
   users (all users), and its content or spaces (an app index, label, custom
   content type or CQL query). Without such an enumeration the data migration
   cannot be written: ask the developer.
5. Inspect shared libraries and embedded modules that the plugin ships, and the
   built artifact (`javap -c`, `META-INF/MANIFEST.MF` `Import-Package`). Note a
   bundled `opensymphony:propertyset` jar: its classes are the app's own and not a
   finding unless they reach Confluence data. Failed discovery, an unresolved POM
   or an unreadable module is not a clean scan.
6. Classify supplied failures with [diagnostics.md](references/diagnostics.md).

Write evidence to the caller's requested location, otherwise
`.migration-state/evidence/confluence-propertyset/discovery.md`: target and
compile API, one row per site (file, line, class, owner kind, keys, value types,
planned action), the owner enumeration for each stored type, packaging and
descriptor hits, gaps. No credentials or customer data.

## Decide

- **applicable:** at least one executable `user`, `content`, `space`, `app-local`
  or `unknown` site, or a descriptor, Spring XML or `Import-Package` entry for the
  removed types or beans.
- **already-compatible:** only the replacements are used, and no removed type,
  bean or package remains in source, descriptors or the built artifact.
- **not-applicable:** complete inspection finds no relevant use. Prove the scan
  ran: record how many source files it searched, treat zero files, or empty
  output from a command whose guard or success marker did not print, as a failed
  scan, and cross-check with a second method (for example `grep -r` and a file
  listing) before concluding.
- **uncertain/blocked:** scope, target, an `unknown` site, a stored type without
  a defined conversion, or an owner enumeration that the developer has not
  supplied. Ask; do not guess.

Stop on assessment-only requests or when nothing actionable remains. Otherwise
load [migration.md](references/migration.md) and apply it.
