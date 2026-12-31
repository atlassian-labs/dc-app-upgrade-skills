# Replace the Confluence XStream wrapper with an app-owned serializer

Read this after discovery finds `applicable` call sites. The goal is a serializer
that reads the XML the wrapper wrote, refuses the types it refused, and depends
on nothing Confluence 11 removed.

## What the wrapper did

`ConfluenceXStreamManager.getPluginXStream(ClassLoader)` returned a new
serializer on every call, built from:

- XStream with `PureJavaReflectionProvider`, which instantiates types through
  a no-argument constructor, and the class loader passed in;
- `BlocklistRestrictedXStream` from `blocklist-xstream-adapter`, which refuses
  types on Atlassian's deserialization blocklist;
- XStream's default security plus an allowlist: Confluence's own types, the
  `xstream.allowlist.extra` system property, and the `<type>` entries of every
  enabled `xstream-security` module (`<regex>` and `<wildcard>` were ignored);
- a converter for `java.util.concurrent.atomic.AtomicReference` and aliases for
  two Confluence settings classes;
- no alias for app types, so stored XML uses fully qualified class names.

Keep the reflection provider, class loader and (absent) aliases unchanged, or
existing data stops reading.

## 1. Add the dependencies

Declare the Blocklist adapter at compile scope so it is inside the plugin; no
Confluence 11 build ships it. Leave `serialblocklist` at `provided` scope when
the target ships it and exports `com.atlassian.security.serialblocklist` to
plugins, as Confluence 11.1.0 does with version 5.0.2; otherwise ship it at
compile scope and embed it too. Use the versions the build's dependency
management supplies; when it supplies none, use the `serialblocklist` version of
the target for both artifacts.

The adapter must load on every Java runtime the artifact supports. Version
5.0.2 is compiled for Java 25, the Confluence 11 runtime, and was validated
with XStream 1.4.21 although its POM names Atlassian's XStream fork. If the
caller requires the same artifact to keep running on an older Java runtime, do
not pick another adapter version on your own: report the call sites as
`blocked`, name the constraint and the adapter version, and stop before
editing.

```xml
<dependency>
    <groupId>com.atlassian.security.serialblocklist</groupId>
    <artifactId>blocklist-xstream-adapter</artifactId>
    <version>5.0.2</version>
</dependency>
<dependency>
    <groupId>com.atlassian.security.serialblocklist</groupId>
    <artifactId>serialblocklist</artifactId>
    <version>5.0.2</version>
    <scope>provided</scope>
</dependency>
```

If the AMPS configuration pins `Embedded-Dependencies` (or uses
`Embed-Dependency`), add the `blocklist-xstream-adapter` artifact ID to that
comma-separated list. Leave an unpinned configuration alone.

The app also needs `com.thoughtworks.xstream:xstream` on its compile classpath.
If it is not declared, declare it with the version the app was built against
(1.4.21 for Confluence 10.2). Shipping XStream and its pull parser inside the
plugin is packaging work owned by
[bundle-platform-dependencies](../../bundle-platform-dependencies/SKILL.md)
(the `xstream` family); see [Hand over packaging](#5-hand-over-packaging).

If the adapter cannot be resolved from the build's repositories, stop and
report it as a blocker. Do not replace it with an unrestricted `XStream`. When
the caller owns the build, check the configured repositories or the local Maven
cache read-only and report resolution as deferred.

## 2. Build the serializer in the app

Replace each `getPluginXStream` call with an instance the app constructs. Pass
the same class loader the call site passed to the wrapper. Select the driver
explicitly: the no-argument drivers discover a parser through
`META-INF/services`, which resolves differently inside a plugin.

```java
// before
final ConfluenceXStreamManager manager = ...;   // injected, or ContainerManager.getComponent("xStreamManager")
final ConfluenceXStream xstream = manager.getPluginXStream(MyClass.class.getClassLoader());

// after
final XStream xstream = new BlocklistRestrictedXStream(new PureJavaReflectionProvider(),
        new MXParserDriver(), new ClassLoaderReference(MyClass.class.getClassLoader()));
xstream.allowTypes(new String[] {
        "com.example.app.BannerSettings",
        "com.example.app.BannerSettings$Audience"});
```

Imports: `com.atlassian.security.serialblocklist.xstream.BlocklistRestrictedXStream`,
`com.thoughtworks.xstream.XStream`,
`com.thoughtworks.xstream.converters.reflection.PureJavaReflectionProvider`,
`com.thoughtworks.xstream.core.ClassLoaderReference`,
`com.thoughtworks.xstream.io.xml.MXParserDriver`.

When several call sites share a configuration, put the construction in one
factory method in the app and call it from each site. Keep one instance per
call, as the wrapper did, whenever a call site configures what it receives
(`alias`, `registerConverter`, `allowTypes`): a shared instance would leak that
configuration into the other sites and change their XML. Share a single
instance only when no call site configures it after construction. XStream calls
an instance thread-safe only once it is created and configured, so configure a
kept instance completely before its first use.

| Wrapper usage | Replacement |
|---|---|
| `ConfluenceXStream.toXML(Object)`, `toXML(Object, Writer)`, `fromXML(String)`, `fromXML(Reader)` | The same methods on `XStream` |
| `ConfluenceXStreamInternal.alias`, `registerConverter(Converter, Integer)`, `allowTypes` | `XStream.alias`, `registerConverter(Converter, int)`, `allowTypes` |
| `ConfluenceXStreamInternal.getXStream()` | No replacement. It returns the wrapper's XStream 1.1-compatible instance, which writes and reads a format a 1.4 instance cannot read. Report as `unsupported` and leave the call site unchanged |
| `ConfluenceXStreamInternal.setUpDefaultSecurity()` | Remove; the constructor applies XStream's default security |
| `ConfluenceXStreamManager.getConfluenceXStream()` | One app-wide instance, built once with the same construction and held for the app's lifetime (see below) |
| `ConfluenceXStreamManager.resetXStream()` | Remove; there is no shared host instance left to reset |
| `registerConverter(new com.atlassian.confluence.setup.xstream.AtomicReferenceConverter(mapper), priority)` | `registerConverter(new com.thoughtworks.xstream.converters.extended.AtomicReferenceConverter(mapper), priority)`, with the same mapper and priority |
| `publish(new XStreamStateChangeEvent(...))`, a listener method for that event, `ResetXStreamPluginListener` | Remove (see below) |

`getConfluenceXStream()` returned one object, built on first use and rebuilt
only by `resetXStream()`, which ran on plugin install, uninstall and
`XStreamStateChangeEvent`. A registration the app made on it through a
`ConfluenceXStreamInternal` cast held for every later call until then. Build
the app-wide instance with every alias, converter and allowed type the app
registered on the shared instance, before its first use. A new instance per
call would lose them: an aliased root element changes and a type allowed only
that way is refused. The shared instance resolved classes through Confluence's
class loader and carried what other plugins registered; when the stored XML
needs either, the call site is `unsupported`.

Delete every `publish(new XStreamStateChangeEvent(...))` and every listener
method for that event. Then each object still passed to
`EventPublisher.register` must keep at least one `@EventListener` method, or
the publisher throws `IllegalArgumentException`. Delete a listener class that
did nothing else, with its registration.

Remove what only served the wrapper: the injected or looked-up
`ConfluenceXStreamManager`, its constructor parameter and field, a
`@ComponentImport`, `<component-import>` or Spring `osgi:reference` for it, and
the
`com.atlassian.confluence.setup.xstream` imports. Update tests that mocked the
manager to use the app's serializer, and comments or Javadoc that the change
makes false.

Keep a converter registration the app made itself; only the class of
Confluence's `AtomicReferenceConverter` changes, as in the table. Deleting that
registration changes the written XML (`class="string"` instead of
`class="java.lang.String"`). Add an alias the wrapper supplied (`settings`,
`colourScheme`) only when the app's stored data contains it.

## 3. Move the allowlist into code

Allow exactly the types the migrated call sites could deserialize before:

- the `<type>` entries of the app's own `xstream-security` modules that these
  call sites read. Leave out a type that only values stored through
  `BandanaManager` hold; Confluence, not the app, reads those;
- types the code passed to `ConfluenceXStreamInternal.allowTypes`;
- every other non-default class the stored XML holds. The wrapper also allowed
  about 165 JDK, library and Atlassian classes by name, for example
  `org.apache.commons.lang3.mutable.MutableBoolean` or `java.net.InetAddress`;
  the app's instance allows XStream's defaults and its own list only.

Use the names as declared (`Outer$Inner` for nested classes). Do not port
`<regex>` or `<wildcard>` entries, which the wrapper ignored, and do not widen
the list with wildcards, packages or type hierarchies to make a read succeed.
If stored data needs a JDK or library type from Confluence's built-in list, or
a type from `xstream.allowlist.extra` or `xstream.whitelist.extra`, name that
type explicitly and report it. Stored XML that holds Confluence classes is
`unsupported`: the plugin cannot load them through its own class loader.

On Confluence 10 an instance the code created before the app's module was
enabled, for example in a component constructor, refused the module's types.
The migrated instance allows them. Report that as a behaviour difference.

`BlocklistRestrictedXStream.allowTypes` throws `IllegalArgumentException` for a
blocklisted type. Treat that as a finding about the stored data, not something
to work around.

Then delete an `<xstream-security>` module only when every type it lists is
now allowed by the app's serializer and no value stored through `BandanaManager`
needs it. Confluence 11 ignores the module. Keep it when the caller requires the
same artifact to keep running on Confluence 10, where Confluence still consults
it whenever Confluence itself deserializes the app's types. Keep a module, or
the entries, that another step or skill still relies on. Report the decision
for each module.

## 4. Remove the wrapper from the build

- Delete an explicit `com.atlassian.confluence:confluence-xstream` dependency.
- Delete any `Import-Package` clause for `com.atlassian.confluence.setup.xstream`.
  A literal clause is written to the manifest even when nothing uses the
  package.
- Do not add `com.atlassian.security.serialblocklist.xstream` to
  `Import-Package`: the adapter is inside the plugin.

## 5. Hand over packaging

The app now uses XStream directly. The plugin must contain XStream and a pull
parser, and must keep XStream's alternative-driver imports optional, or the
bundle does not resolve on Confluence 11.

- Orchestrated run with `bundle-platform-dependencies` in the roster: do not
  hand-edit XStream packaging in this step, and do not defer that skill. The
  orchestrator assesses it again after this step's edits, which make it
  applicable, and runs it next in the same run.
- Orchestrated run without it: report `bundle-platform-dependencies` as required
  follow-up for this module. Do not hand-edit XStream packaging in this step.
- Standalone, with that skill installed: run its discovery after the source
  change and apply the `xstream` family.
- Standalone, without it: set `xstream` to compile scope, add
  `io.github.x-stream:mxparser` 1.2.2, `xmlpull:xmlpull` 1.1.3.1 and
  `xpp3:xpp3_min` 1.1.4c, list them in a pinned embedding instruction, and mark
  these imports `resolution:=optional`: `com.bea.xml.stream.*`,
  `com.ctc.wstx.*`, `com.ibm.xml.xlxp.*`, `com.sun.xml.internal.stream.*`,
  `javax.activation.*`, `javax.swing.*`, `javax.xml.bind.*`, `net.sf.cglib.*`,
  `nu.xom.*`, `org.codehaus.jettison.*`, `org.dom4j.*`, `org.jdom.*`,
  `org.jdom2.*`, `org.joda.time.*`, `org.kxml2.*`, `sun.misc`.

## Verify

```bash
# no wrapper reference may remain in production code, descriptors or build files
grep -rnE 'com\.atlassian\.confluence\.setup\.xstream|ConfluenceXStream(Manager|Internal)?\b|xStreamManager|XStreamStateChangeEvent|ResetXStreamPluginListener|XStreamSecurityModuleDescriptor|confluenceXStream\b|confluence-xstream' \
    --include='*.java' --include='*.kt' --include='*.scala' --include='*.groovy' --include='*.xml' . \
    | grep -vE '/(target|node_modules)/'
```

Matches in comments and strings are not usage and may stay, and so may the
`unsupported` call sites the report names. A remaining `xstream-security`
module is expected when the caller requires Confluence 10 support or the
module serves Bandana-stored values. Compile the changed modules with the caller's build command,
then re-open the changed files and check the diff.

On the built plugin, when the build is in scope:

```bash
unzip -l "$PLUGIN_JAR" | grep -E 'serialblocklist/xstream/BlocklistRestrictedXStream.class|com/thoughtworks/xstream/XStream.class'
unzip -p "$PLUGIN_JAR" META-INF/MANIFEST.MF | tr -d '\r\n ' | grep -oE 'com\.atlassian\.(confluence\.setup\.xstream|security\.serialblocklist)[a-z.]*' | sort -u
# every XStream alternative-driver import must carry resolution:=optional; a match
# without it means packaging was hand-edited: apply the bundling step of section 5 instead
unzip -p "$PLUGIN_JAR" META-INF/MANIFEST.MF | tr -d '\r\n ' | grep -oE '(com\.bea\.xml\.stream|com\.ctc\.wstx|org\.codehaus\.jettison|nu\.xom|org\.dom4j|org\.kxml2)[^,]*' | grep -v 'resolution:=optional'
```

Both classes must be listed once packaging is complete. The manifest must not
name `com.atlassian.confluence.setup.xstream`; it names
`com.atlassian.security.serialblocklist` when `serialblocklist` is left to the
product. That import is mandatory: if the plugin then fails to resolve on the
target, the target does not export the package and `serialblocklist` has to be
shipped with the plugin instead.

Compilation and artifact contents are not runtime evidence. On the exact
Confluence target, read data stored through the wrapper before the upgrade,
write and read new data, and confirm that a type outside the allowlist is
refused with `ForbiddenClassException`. If the caller owns the runtime check,
report it as `deferred` with its owner and reason.

Review these differences with the caller, and list them in the report:

- **No fallback.** The wrapper logged a failed read and retried it with its
  1.1-compatible instance. The app's instance does not, so a failed read now
  throws the first instance's exception; code that catches specific XStream
  exceptions needs a look.
- **Block list.** The target's Blocklist refuses more types than Confluence
  10.2.15's 3.0.10 did. XML stored on 10.2 that holds a newly blocked type
  stops reading, and `allowTypes` on such a type throws.
- **Tests.** `serialblocklist` declares `slf4j-api` as `provided`, so tests
  that build the serializer can fail with `NoClassDefFoundError:
  org/slf4j/LoggerFactory` until the test classpath has it.

On Confluence 11 a call site that registers a converter fails before it reaches
the wrapper: `NoClassDefFoundError` names
`com/thoughtworks/xstream/converters/Converter`, or
`com/thoughtworks/xstream/mapper/Mapper` for Confluence's
`AtomicReferenceConverter`. Both belong to this migration, not to packaging
alone.

## Report

For each call site: location, the wrapper method replaced, the class loader
kept, the types allowed and where they came from. List allowlist entries that
were not ported, the `xstream-security` decision and its reason, dependency and
embedding changes, `unsupported` usages left untouched, and the checks actually
run. State the XStream packaging follow-up and whether it was applied.

When producing an orchestrated consolidated report, follow the
[report adapter contract](../../migrate-dc-app/references/contracts.md#consolidated-report-adapter):
put each replaced API in `migrated_apis`, and unsupported usages, unported
allowlist entries and deferred runtime checks in `skipped_candidates`.

Do not commit, push, open a pull request, or modify files outside the approved
scope.
