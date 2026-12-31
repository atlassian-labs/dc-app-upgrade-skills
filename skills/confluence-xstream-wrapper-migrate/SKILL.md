---
name: confluence-xstream-wrapper-migrate
description: Move a Confluence Data Center app off Confluence's XStream wrapper onto a serializer the app owns. Use when a Confluence app targets Confluence 11 or later and references com.atlassian.confluence.setup.xstream (ConfluenceXStreamManager, ConfluenceXStream, ConfluenceXStreamInternal), the xStreamManager bean, or XStreamStateChangeEvent. An xstream-security plugin module on its own does not select this skill.
---

# Move off the Confluence XStream wrapper

Confluence 11 removes `com.atlassian.confluence.setup.xstream`, the host `xStreamManager` bean and the `xstream-security` module type, and no longer ships XStream. An app that obtains its serializer from Confluence fails with a `LinkageError` on first use. The replacement is an XStream instance the app builds, secures and ships itself. Apps that only build their own `XStream` need packaging, not this skill; that belongs to `bundle-platform-dependencies`.

## Scope

Confluence plugin production code and the modules it embeds. Resolve the target Confluence version from caller context and ask when it is missing. The wrapper still exists before Confluence 11: for an earlier target report `not-applicable` for that target and stop. Migrate for the target alone unless the caller states that the same artifact must keep supporting an earlier Confluence version; record that constraint when given. The SDK version a module compiles against is not such a statement.

## Applicability

The app is in scope when its main source, descriptors or build files:

- import or name `com.atlassian.confluence.setup.xstream.ConfluenceXStreamManager`, `ConfluenceXStream`, `ConfluenceXStreamInternal` or `AtomicReferenceConverter`
- look up or inject the `xStreamManager` bean (`ContainerManager`, `ComponentLocator`, constructor injection, `@ComponentImport`, `<component-import>`, an `osgi:reference` in Spring XML)
- publish or listen for `com.atlassian.confluence.event.events.plugin.XStreamStateChangeEvent`, or name `ResetXStreamPluginListener` or `XStreamSecurityModuleDescriptor`; Confluence 11 removes these classes
- declare `com.atlassian.confluence:confluence-xstream`, or an `Import-Package` clause for `com.atlassian.confluence.setup.xstream`

Record an `<xstream-security>` module in a plugin descriptor too, but it does not put the app in scope by itself: Confluence also reads it when it deserializes values the app stored through `BandanaManager`.

## Detection

Run these commands in a shell from the module's root directory (in a multi-module build, from each in-scope module), as written. Do not replace them with another search tool, a file-pattern search or a path glob: such a search returns nothing when its pattern matches no files. Record each command and its output, or `no output`, in the evidence.

```bash
# wrapper types, the host bean and the removed event classes in application code and Spring/plugin XML
grep -rnE 'com\.atlassian\.confluence\.setup\.xstream|ConfluenceXStream(Manager|Internal)?\b|xStreamManager|XStreamStateChangeEvent|ResetXStreamPluginListener|XStreamSecurityModuleDescriptor|confluenceXStream\b' \
    --include='*.java' --include='*.kt' --include='*.scala' --include='*.groovy' --include='*.xml' . \
    | grep -vE '/(target|node_modules)/'

# system properties that changed what the wrapper read or allowed
grep -rnE 'xstream\.(11\.storage|allowlist\.extra|whitelist\.extra)' . | grep -vE '/(target|node_modules)/'

# the allowlist module, with the types it declares
grep -rn -A12 '<xstream-security' --include='*.xml' . | grep -vE '/(target|node_modules)/'

# build-level references
grep -rnE 'confluence-xstream|setup\.xstream|blocklist-xstream-adapter|serialblocklist' --include='pom.xml' .
```

No matches is a result only when the commands ran this way. Cross-check it before you report `not-applicable`: count the module's source files with `find . -path '*/src/main/*' -type f \( -name '*.java' -o -name '*.kt' -o -name '*.groovy' -o -name '*.scala' \) | grep -vE '/(target|node_modules)/' | wc -l`, and read the plugin descriptor and the build file. If the module has source files and its descriptor declares an `<xstream-security>` module or its build declares XStream, yet the searches found no use, they did not see the source: run them again from the module root before you conclude anything.

Classify test-only matches separately; they follow the production change. A match in a comment or string is not usage. Read each call site: what is serialized, where the XML is stored, and which class loader is passed.

## Evidence to record

For each call site: file and line, the wrapper method used (`getPluginXStream`, `getConfluenceXStream`, `resetXStream`, and any `ConfluenceXStreamInternal` call), the class loader argument, the types written or read, and where the XML is persisted. For the allowlist: every `<type>` entry, any `<regex>` or `<wildcard>` entry, and types allowed in code. Record whether XStream and the Blocklist adapter are already declared, and at which scope.

Statuses use the [`assess` result vocabulary](../migrate-dc-app/references/contracts.md):

- `applicable`: at least one `getPluginXStream` call; a `getConfluenceXStream()` call whose stored XML holds only the app's own types and JDK or library types the app can load; `resetXStream()`, the event classes, or wrapper-only build and wiring references. Identify the serialized types. List every method that reaches the wrapper through a shared helper as its own call site.
- `unsupported`: `ConfluenceXStreamInternal.getXStream()`, which returns the wrapper's XStream 1.1-compatible instance; reliance on `xstream.11.storage` or on data older than Confluence 7.10, which may be in the 1.1 format; stored XML that holds Confluence classes, or that relies on types, aliases or converters another plugin added to the shared instance; objects the app stores through `BandanaManager`, which Confluence serializes itself and which belong to the Bandana migration. Report what the app uses and why; do not invent a replacement. Other call sites in the same app stay `applicable`.
- `uncertain`: the serialized types or the stored data cannot be established from source, or the allowlist depends on `xstream.allowlist.extra` or `xstream.whitelist.extra`.
- `blocked`: the caller requires the artifact to keep running on a Java runtime older than the one the target's Blocklist adapter is compiled for. Name the constraint and the adapter version.
- `not-applicable`: no match after the searches above, run and cross-checked as Detection says, naming what was inspected and giving the commands with their output. An `xstream-security` module with no wrapper call site is inert on Confluence 11: report it and leave it in place.

After this migration the app references `com.thoughtworks.xstream` directly and must ship it: without XStream and its pull parser inside the plugin, the migrated plugin does not resolve on Confluence 11 (a run without bundling failed on a required import of `org.xmlpull.mxp1`). When `bundle-platform-dependencies` is in the caller's roster, it is part of this run, not a follow-up: assess it again after this step's edits (before them the app has no direct XStream use) and apply it before the run's verification on the target. Only when it is not in the roster, report it as required follow-up packaging for this module.

The serializer comes from `com.atlassian.security.serialblocklist:blocklist-xstream-adapter:5.0.2` (compile scope)
with `com.atlassian.security.serialblocklist:serialblocklist:5.0.2` (`provided`); use no other artifact for it. Before
you report it as unresolvable, run
`mvn dependency:get -Dartifact=com.atlassian.security.serialblocklist:blocklist-xstream-adapter:5.0.2` and quote its
output.

Stop without edits when nothing is `applicable`. Otherwise load [references/migration.md](references/migration.md) for the supported changes, verification and report.
