---
skill: confluence-xstream-wrapper-migrate
skill-sha256: c753aa0cbbc5
---

# Move off the Confluence XStream wrapper

Confluence 11 removes its XStream wrapper (`com.atlassian.confluence.setup.xstream`),
the host `xStreamManager` bean and the `xstream-security` plugin module, and no
longer ships XStream. An app that asked Confluence for its serializer fails
with a `LinkageError` the first time it serializes. This guide covers replacing
the wrapper by hand with a serializer the app builds, secures and ships. The
[last section](#use-the-skill) describes the
`confluence-xstream-wrapper-migrate` skill.

## Is my code affected?

You are affected if a Confluence app that targets Confluence 11 or later does
any of the following:

- imports `ConfluenceXStreamManager`, `ConfluenceXStream` or
  `ConfluenceXStreamInternal`
- looks up or injects the `xStreamManager` bean, including through a Spring
  `osgi:reference`
- publishes or listens for `XStreamStateChangeEvent`, or names
  `ResetXStreamPluginListener`, `XStreamSecurityModuleDescriptor` or
  Confluence's `AtomicReferenceConverter`
- declares `com.atlassian.confluence:confluence-xstream`, or an
  `Import-Package` clause for `com.atlassian.confluence.setup.xstream`

```bash
# wrapper types and the host bean in application code and Spring/plugin XML
grep -rnE 'com\.atlassian\.confluence\.setup\.xstream|ConfluenceXStream(Manager|Internal)?\b|xStreamManager|XStreamStateChangeEvent|ResetXStreamPluginListener|XStreamSecurityModuleDescriptor|confluenceXStream\b' \
    --include='*.java' --include='*.kt' --include='*.scala' --include='*.groovy' --include='*.xml' . \
    | grep -vE '/(target|node_modules)/'

# the allowlist module, with the types it declares
grep -rn -A12 '<xstream-security' --include='*.xml' . | grep -vE '/(target|node_modules)/'

# build-level references
grep -rnE 'confluence-xstream|setup\.xstream|blocklist-xstream-adapter|serialblocklist' --include='pom.xml' .
```

You can skip this migration if the app targets a Confluence version before 11,
where the wrapper still exists, or if it only builds its own `XStream`. The
second case needs packaging only; see `bundle-platform-dependencies`. An
`xstream-security` module without any wrapper call is ignored by Confluence 11
and needs no code change; Confluence 10 also reads it for values stored through
`BandanaManager`.

## Before you start

- Confirm the target Confluence version. The migrated artifact supports
  Confluence 11 and later, not Confluence 10: Blocklist adapter 5.0.2 is
  compiled for Java 25, the Confluence 11 runtime, and Confluence 10.2 runs on
  Java 21. If the same jar must still run on Confluence 10, the skill stops and
  reports it as blocked. One route for that case, seen working on Confluence
  10.2.15 and 11.0.0 but not yet run on 11.1.0, bundles adapter 3.0.10 (built
  for Java 17) and leaves `serialblocklist` at `provided` with an import
  without a version, so each Confluence version applies its own block list.
- List what each call site serializes, where the XML is stored, and which class
  loader it passes to `getPluginXStream`.
- Check that your build can resolve
  `com.atlassian.security.serialblocklist:blocklist-xstream-adapter`.
- These cases have no replacement here and need a decision of their own:
  `ConfluenceXStreamInternal.getXStream()`, which returns the wrapper's XStream
  1.1-compatible instance; data in the legacy format enabled by the
  `xstream.11.storage` system property; stored XML that holds Confluence
  classes, or relies on what another plugin registered on the shared
  serializer; and objects stored through `BandanaManager`, which Confluence
  serializes itself.

## Migrate

1. **Add the dependencies.** Ship the Blocklist adapter inside the plugin. Keep
   `serialblocklist` at `provided` scope when the target ships it and exports
   `com.atlassian.security.serialblocklist` to plugins, as Confluence 11.1.0
   does with version 5.0.2; otherwise ship it too. If your AMPS configuration
   pins `Embedded-Dependencies`, add `blocklist-xstream-adapter` to that
   comma-separated list. Adapter 5.0.2 was validated with XStream 1.4.21,
   although its POM names Atlassian's XStream fork.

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

   The app also needs `com.thoughtworks.xstream:xstream` on its compile
   classpath. Declare it with the version the app was built against (1.4.21 for
   Confluence 10.2) if it is missing.

2. **Build the serializer in the app.** Keep the reflection provider and pass
   the same class loader the call site gave the wrapper, so existing XML reads
   the same way. Select the driver explicitly.

   ```java
   // before
   final ConfluenceXStream xstream = manager.getPluginXStream(MyClass.class.getClassLoader());

   // after
   final XStream xstream = new BlocklistRestrictedXStream(new PureJavaReflectionProvider(),
           new MXParserDriver(), new ClassLoaderReference(MyClass.class.getClassLoader()));
   xstream.allowTypes(new String[] {
           "com.example.app.BannerSettings",
           "com.example.app.BannerSettings$Audience"});
   ```

   | Wrapper usage | Replacement |
   |---|---|
   | `ConfluenceXStream.toXML`, `fromXML` | The same methods on `XStream` |
   | `ConfluenceXStreamInternal.alias`, `registerConverter(Converter, Integer)`, `allowTypes` | `XStream.alias`, `registerConverter(Converter, int)`, `allowTypes` |
   | `ConfluenceXStreamInternal.getXStream()` | No replacement; a 1.4 instance cannot read the 1.1 format it wrote |
   | `ConfluenceXStreamInternal.setUpDefaultSecurity()` | Remove; the constructor applies XStream's default security |
   | `ConfluenceXStreamManager.getConfluenceXStream()` | One app-wide instance, built once with everything the app registered on the shared one |
   | `ConfluenceXStreamManager.resetXStream()`, `publish(new XStreamStateChangeEvent(...))`, listener methods for that event | Remove |
   | Confluence's `AtomicReferenceConverter` | XStream's `converters.extended.AtomicReferenceConverter`, same mapper and priority |

   Remove the injected or looked-up `ConfluenceXStreamManager` and its component
   import or `osgi:reference`. The wrapper returned a new serializer on every
   `getPluginXStream` call; keep one instance per call wherever a call site
   configures it (`alias`, `registerConverter`, `allowTypes`), and share an
   instance only when none does. An object you still pass to
   `EventPublisher.register` must keep at least one `@EventListener` method.

3. **Move the allowlist into code.** Allow exactly the `<type>` entries your
   migrated code reads, the types your code passed to `allowTypes`, and any
   other non-default class your stored XML holds: the wrapper also allowed
   about 165 JDK, library and Atlassian classes by name.
   Do not port `<regex>` or `<wildcard>` entries, which the wrapper ignored, and
   do not widen the list with wildcards or packages. Types that an
   administrator added through `xstream.allowlist.extra` are no longer applied;
   name them explicitly if your data needs them. The adapter refuses to allow a
   blocklisted type and throws `IllegalArgumentException`.

   Then delete the `<xstream-security>` module once your serializer allows
   every type it lists. Confluence 11 ignores it. Keep it, or the entries,
   while values stored through `BandanaManager` need them, or while the same
   artifact must still run on Confluence 10.

4. **Remove the wrapper from the build.** Delete an explicit
   `confluence-xstream` dependency and any `Import-Package` clause for
   `com.atlassian.confluence.setup.xstream`. A literal clause is written to the
   manifest even when nothing uses the package.

5. **Package XStream.** The app now uses XStream directly, so the plugin must
   contain XStream and a pull parser and keep XStream's alternative-driver
   imports optional. Follow the `bundle-platform-dependencies` guide (the
   `xstream` family).

## Verify

```bash
# no usage may remain; matches in comments and strings do not count
grep -rnE 'com\.atlassian\.confluence\.setup\.xstream|ConfluenceXStream(Manager|Internal)?\b|xStreamManager|XStreamStateChangeEvent|ResetXStreamPluginListener|XStreamSecurityModuleDescriptor|confluenceXStream\b|confluence-xstream' \
    --include='*.java' --include='*.kt' --include='*.scala' --include='*.groovy' --include='*.xml' . \
    | grep -vE '/(target|node_modules)/'

# both classes must be inside the built plugin
unzip -l "$PLUGIN_JAR" | grep -E 'serialblocklist/xstream/BlocklistRestrictedXStream.class|com/thoughtworks/xstream/XStream.class'

# the wrapper package must not be imported; serialblocklist is, when left to the product
unzip -p "$PLUGIN_JAR" META-INF/MANIFEST.MF | tr -d '\r\n ' | grep -oE 'com\.atlassian\.(confluence\.setup\.xstream|security\.serialblocklist)[a-z.]*' | sort -u
```

A clean build and a correct artifact are not runtime evidence. Install the
plugin on the exact Confluence target, read data stored through the wrapper
before the upgrade, write and read new data, and confirm that a type outside
the allowlist is refused with `ForbiddenClassException`.

## Troubleshooting

| Symptom | Cause or fix |
|---|---|
| `NoClassDefFoundError: com/atlassian/confluence/setup/xstream/...` | A wrapper reference remains; rerun the search above |
| `NoClassDefFoundError: com/thoughtworks/xstream/...` | XStream is not inside the plugin; package it with `bundle-platform-dependencies` |
| Plugin does not resolve after the change | A mandatory import of an XStream alternative driver, of `com.atlassian.confluence.setup.xstream`, or of `com.atlassian.security.serialblocklist` on a target that does not export it; make the first optional, delete the second, and ship `serialblocklist` with the plugin for the third |
| `UnsupportedClassVersionError` for a `serialblocklist` class | The adapter is compiled for a newer Java than the runtime; adapter 5.0.2 needs Java 25 |
| `ForbiddenClassException` for one of the app's own types | The type was not copied into `allowTypes`; nested classes use `Outer$Inner` |
| `IllegalArgumentException: ... is blocklisted and cannot be allowed` | The stored data needs a type on Atlassian's blocklist; change the stored model instead of working around it |
| `Cannot construct ... as it does not have a no-args constructor` | The pure-Java reflection provider needs a no-argument constructor, as it did through the wrapper |
| `NoClassDefFoundError: com/thoughtworks/xstream/converters/Converter` or `.../mapper/Mapper` before any wrapper call | A converter registration still targets the wrapper or Confluence's `AtomicReferenceConverter`; migrate that call site |
| Plugin `DISABLED` on Confluence 10 and 11 | A Spring `osgi:reference` to `ConfluenceXStreamManager` is left; remove it |
| `ConversionException` reading old data | The data is in the XStream 1.1 format; `getXStream()` or `xstream.11.storage` wrote it |
| `StreamException: Cannot create XmlPullParser` | A no-argument driver discovered a parser the plugin cannot load; pass `new MXParserDriver()` |

## Use the skill

Ask your agent to move your Confluence app off the Confluence XStream wrapper,
and give it the target Confluence version.

The skill first checks the target: before Confluence 11 it reports that the
migration does not apply. It migrates for that target alone unless you tell it
the same artifact must keep supporting an earlier Confluence version. It then searches application code, descriptors and
build files for the wrapper types, the `xStreamManager` bean, `xstream-security`
modules and related dependencies, and reads every call site to record what is
serialized, where it is stored and which class loader is used. It reports its
findings and stops when nothing can be migrated.

For `getPluginXStream` and `getConfluenceXStream` call sites it adds the
Blocklist adapter dependency and its embedding, builds the serializer in the
app as shown above, moves the allowlist into code, removes the wrapper lookup,
the reset call and event, its imports and its build references, and deletes an
`xstream-security` module whose types are now allowed in code, unless
Bandana-stored values or Confluence 10 support still need it. It verifies with the residual search, a compile, and
the artifact checks when the build is in scope.

It leaves these to you: `getXStream()`, the legacy `xstream.11.storage`
format, stored XML with Confluence classes and Bandana-stored objects, which it
reports without changing; a jar that must still run on Confluence 10, which it
reports as blocked; types that were only allowed through
`xstream.allowlist.extra`; packaging XStream, which it hands to
`bundle-platform-dependencies`; and the runtime check on your Confluence target.
