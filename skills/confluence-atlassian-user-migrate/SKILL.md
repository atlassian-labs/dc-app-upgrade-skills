---
name: confluence-atlassian-user-migrate
description: Move a Confluence Data Center app off the atlassian-user packages that Confluence 11 no longer exports to apps (com.atlassian.user.util, .util.migration, .configuration, .cache, .security.authentication, .properties), so that one jar built against Confluence 10.2 imports none of them. Use when app code, descriptors, build files, the built manifest or a Confluence 11 failure name one of these packages. Rewrites app use of the removed utility, cache, query-parser and authentication classes and exceptions, and reports the rest for review. Keeps Credential; reports PropertySet use for confluence-propertyset-migrate.
metadata:
  version: 0.1.0
---

# Confluence atlassian-user migration

## Scope

- Checked against the class files of Confluence 11.0.0 and 11.1.0. Their public API no longer lists
  `com.atlassian.user.util` (with `.util.migration`), `.configuration` (with `.configuration.util` and
  `.configuration.xml`), `.cache`, `.security.authentication` or `.properties`. Confluence 10.2.15 lists all of these
  packages. These are the **removed packages** below.
- Confluence 11.0.0 and 11.1.0 still export `com.atlassian.user`, `com.atlassian.user.repository`,
  `com.atlassian.user.search.*` and `com.atlassian.user.security.password`.
- Rewritten: `FileUtils`, `Assert`, `Base64Encoder`, `ClassLoaderUtils`, `EnumerationAdaptor`, `GenericCacheWrapper`
  and `CacheFactoryAware` (with the Velocity allowlist entries that name them), `DefaultEntityQueryParser.init`,
  `Authenticator` and `RepositoryAccessor` (an `Authenticator` injected from the product, a `repositoryAccessor` lookup
  in a class that Spring constructs, app `Authenticator` classes, app-built `DefaultRepositoryAccessor`; container
  lookups elsewhere are reported, not rewritten), and app use of `InvalidPasswordException` and
  `EntityAuthenticationException` (catches, constructions, type tests, subclasses, JAX-RS exception mappers). Details
  are in [references/mappings.md](references/mappings.md). `Credential` is kept.
- Some classes of the removed packages are still on the Confluence 11 compile classpath (all of atlassian-user 3.0.3
  in 11.0.0; in 11.1.0 `Assert`, `ClassLoaderUtils`, `Base64Encoder`, `ConfigurationException`, `Authenticator`,
  `InvalidPasswordException` and `EntityAuthenticationException`), so a successful compile against the target does not
  show that the migration is done. The source scan and the built manifest do.
- Not in scope: `PropertySetFactory`, `ConfluenceUserPropertySetFactory`, `DebugLoggingPropertySet`,
  `UserAccessor.getPropertySet` and the OpenSymphony or `com.atlassian.core.propertyset` packages. Report them and
  point to the separate PropertySet migration; never change that code or its data.
  `com.atlassian.confluence.user.persistence.dao.hibernate` belongs to the separate Confluence DAO migration.
  Confluence 9.x, Cloud and Jira are out of scope.
- Honour the caller's module scope, phase and protected paths. Never commit or push.

## Runs without questions

The skill never waits for an answer. Every decision in [references/mappings.md](references/mappings.md) either has a
recommended option, which you apply and list under "Applied with the recommended option (review)", or
says to leave the code unchanged, which you do and list under "Not changed". An answer the caller or the user gives
before the run replaces the recommended option; record its source. An option you choose yourself instead is a
deviation from the skill: record its source as `agent` and give the reason.

## Inputs

The module or modules (one plugin module per run, and any of its dependency modules to migrate with it; given
several plugin modules, run the skill once for each), the build command and profiles, protected paths, whether test
sources may change (default: yes, where they refer to a rewritten site; record the answer or the default), and the
evidence directory (default `.migration-state/evidence/confluence-atlassian-user/<artifactId>/`).

## Detect

1. Build the module unchanged against Confluence 10.2.x (with other given modules: from the reactor root with
   `-pl <plugin module> -am`; step 1 of [references/migration.md](references/migration.md)).
2. Search from each given module's directory, without version control, installed skill directories (`.agents`, `.claude`,
   `.rovodev`, `.rovo`) or the evidence directory (exclude it too if it is elsewhere in the module). The last filter
   drops only the build output at the module root, with or without the leading `./` that some grep versions print:

   ```bash
   # A: removed packages, in code, descriptors and build files
   grep -rnE --exclude-dir=node_modules --exclude-dir=.git --exclude-dir=.migration-state \
     --exclude-dir=.agents --exclude-dir=.claude --exclude-dir=.rovodev --exclude-dir=.rovo \
     --include='*.java' --include='*.kt' --include='*.groovy' --include='*.xml' --include='*.vm' \
     --include='*.bnd' --include='MANIFEST.MF' --include='*.gradle' --include='*.kts' \
     'com\.atlassian\.user\.(properties|util|configuration|cache|security\.authentication)([^A-Za-z0-9_]|$)' . \
     | grep -vE '^(\./)?(target|build|out|bin)/'
   # B: wildcards over atlassian-user in OSGi instructions (pom.xml, *.bnd, MANIFEST.MF, Gradle files)
   grep -rnE --exclude-dir=node_modules --exclude-dir=.git --exclude-dir=.migration-state \
     --exclude-dir=.agents --exclude-dir=.claude --exclude-dir=.rovodev --exclude-dir=.rovo \
     --include='pom.xml' --include='*.bnd' --include='MANIFEST.MF' --include='*.gradle' --include='*.kts' \
     'com\.atlassian\.user(\.\*|\*)' . \
     | grep -vE '^(\./)?(target|build|out|bin)/'
   # C: PropertySet use (report only, for the separate PropertySet migration)
   grep -rnE --exclude-dir=node_modules --exclude-dir=.git --exclude-dir=.migration-state \
     --exclude-dir=.agents --exclude-dir=.claude --exclude-dir=.rovodev --exclude-dir=.rovo \
     --include='*.java' --include='*.kt' --include='*.groovy' --include='*.xml' \
     'com\.opensymphony\.module\.propertyset|com\.atlassian\.core\.propertyset|ConfluenceUserPropertySetFactory|DebugLoggingPropertySet|getPropertySet[[:space:]]*\(' . \
     | grep -vE '^(\./)?(target|build|out|bin)/'
   # D: removed packages and the removed bean name in resource files of any type (add the other resource
   #    directories that the build declares; a missing directory gives exit status 2 and no hit)
   grep -rnIE \
     'com\.atlassian\.user\.(properties|util|configuration|cache|security\.authentication)([^A-Za-z0-9_]|$)|(^|[^A-Za-z0-9_])repositoryAccessor([^A-Za-z0-9_]|$)' \
     src/main/resources src/test/resources 2>/dev/null
   # E: the removed bean name as a string in code
   grep -rnE --exclude-dir=node_modules --exclude-dir=.git --exclude-dir=.migration-state \
     --exclude-dir=.agents --exclude-dir=.claude --exclude-dir=.rovodev --exclude-dir=.rovo \
     --include='*.java' --include='*.kt' --include='*.groovy' '["'"'"']repositoryAccessor["'"'"']' . \
     | grep -vE '^(\./)?(target|build|out|bin)/'
   # F: methods of exported atlassian-user classes that call OpenSymphony in Confluence 11.0.0 (not in 11.1.0)
   grep -rnE --exclude-dir=node_modules --exclude-dir=.git --exclude-dir=.migration-state \
     --exclude-dir=.agents --exclude-dir=.claude --exclude-dir=.rovodev --exclude-dir=.rovo \
     --include='*.java' --include='*.kt' --include='*.groovy' 'DefaultEntityQueryParser|extractSearchResultName' . \
     | grep -vE '^(\./)?(target|build|out|bin)/'
   # G: the same calls in the classes that the step-1 build compiled, which name each call's declared receiver class,
   #    also where the receiver is declared in another file (Gradle: build/classes in place of the two directories)
   find target/classes target/test-classes -name '*.class' -exec javap -v -p {} + 2>/dev/null \
     | awk '/^Classfile /{c=$2} /DefaultEntityQueryParser\.init:|PagerUtils\.extractSearchResultName:/{print c}' | sort -u
   ```

   Write the `--exclude-dir` flags inline in each command, as shown; never put them in an unquoted shell variable:
   zsh does not split it, so the exclusions silently do nothing.

   If `grep` is a shell function that skips files `.gitignore` lists (as it is in some Claude Code shells), run the
   searches with `command grep`. A use that several searches find is one hit; two uses on one line are two.

   Names in strings. Check the files to trace: each file with a hit; the code that reads a line search D found
   (search the given modules for that resource's file name and key); and, for each hit that is a constant, a field
   initialiser or a method's return value, and each value that the code reading a search D line returns or passes to
   another method, the files that use it (search the given modules for the constant's or field's name, or the
   method's callers), and so on from there. In those files, check every class load (`Class.forName`,
   `ClassLoader.loadClass`, `ClassLoaderUtils.loadClass`, `MethodHandles.Lookup.findClass`), bean lookup by name
   (`ContainerManager.getComponent`, `getContainerContext().getComponent`, `LazyComponentReference`, SAL
   `ComponentLocator.getComponent`, Spring `getBean`) and reflective method lookup (`getMethod`, `getDeclaredMethod`,
   `MethodHandles.Lookup.find*`) whose name argument is not a literal. Follow the argument back through constants,
   fields, method parameters (at every caller in the given modules) and bundled resources (`Properties`,
   `ResourceBundle`, `@Value`, a JSON or YAML file read from the classpath). A value that names a removed class or
   package, or the `repositoryAccessor` bean, makes that site a hit, with the value's file:line in its Hits row. A
   value read from outside the given modules (stored data, a request, a system property, the environment) or built at
   run time is not followed: write "names read at run time from <source> were not checked" in that site's Hits row;
   it does not change the site's kind. A search D line takes the kind of the site that reads it; one outside a
   descriptor or Spring XML that no code of the given modules reads is `not a use`.

   A hit on an import line stands for every use, in that file, of what it imports: the simple class name for a type
   import, the member name for a static import, every class of the package for a wildcard import. Search that file for
   those names and make each use a hit of its own; the import line is not classified by itself, unless the file has
   no code use of it (its own row in mappings.md). The kind depends on the method and its arguments:
   `Base64Encoder.encode` is `mechanical`, `decode(byte[])` is `guided`, the six-argument `decode` is `unchanged`.
   Outside a file with such an import, a bare class name is not a hit. When the app has a JAX-RS exception mapper of
   `InvalidPasswordException`, step 8 of [its unit](references/mappings.md#invalidpasswordexception-in-app-code) has
   one more search, for the calls it wraps. In each file that search F lists, and in the source file of each class that
   search G lists (for `A$B`, the file of `A`), every call of `init` on a `DefaultEntityQueryParser` or an app subclass
   of it (also on a field, getter or parameter declared in another file; `super.init`, a method reference and a
   reflective call too; for an app subclass, also search the given modules for its name and add
   `|<its simple name>\.init:`, with no `/` and no package, to the pattern of search G) and every call of
   `PagerUtils.extractSearchResultName` is a hit; a search F line with no such call is not a hit. A class that search G
   lists with no source file in the given modules is `unchanged` (the row of a library class embedded in the jar).
3. Read the `Import-Package` and `DynamicImport-Package` headers of the built jar
   (the command in step 6 of [references/migration.md](references/migration.md)). Each removed package they name
   is a Hits row of the type `manifest`.
4. Classify every hit with [references/mappings.md](references/mappings.md#classify-a-hit): `mechanical`, `guided`,
   `unchanged`, `propertyset`, or `not a use` (a comment, `com.atlassian.user.security.password`, a member of a still
   exported package other than the calls of searches F and G, a search D line that no code reads). Hits in test sources
   are listed but do not set the status, except as the test rule in
   [references/mappings.md](references/mappings.md#classify-a-hit) says; in the report's Hits table their kind is
   `test`, a comment in a test included.

## Statuses

Exactly one, the first that applies:

| Status | When |
|---|---|
| `BUILD_FAILED` | The unchanged module does not build against 10.2.x (`baseline`); the build against 10.2.x fails after the edits (`tests` when only tests fail); the target compile fails at a line this run changed (not a JDK error, see step 4 of [references/migration.md](references/migration.md)); or the built jar still imports a removed package that no reported item explains (step 6 of [references/migration.md](references/migration.md)). |
| `NEEDS_PROPERTYSET_MIGRATION` | A `propertyset` hit exists. It is left unchanged; every other hit is handled as for the statuses below. |
| `REPORT_ONLY` | At least one `unchanged` hit in main code, descriptors or build files, or a removed package in the built manifest that a reported `unchanged` item explains. The other hits are still migrated. |
| `MIGRATED_WITH_REVIEW` | Every hit was rewritten, at least one with a recommended option that the report lists for review. |
| `MIGRATED` | Every hit was rewritten mechanically. |
| `NOTHING_TO_MIGRATE` | No hit other than `not a use` and test hits, in main code, descriptors, build files or the built manifest. Nothing is edited. |

## Stop rules

- Stop with `BUILD_FAILED` (`baseline`) when Detect step 1 fails, and with `NOTHING_TO_MIGRATE` when step 4 leaves
  no hit other than `not a use` and test hits: edit nothing, run no further build, and write the report from
  [references/outcome-template.md](references/outcome-template.md). For a caller that collects the report arrays,
  fill them as step 8 of [references/migration.md](references/migration.md) says: at the `baseline` stop the failed
  build is the only blocker; at `NOTHING_TO_MIGRATE`, each test hit left is a skipped candidate, and `blockers` is
  empty unless a search or the manifest read could not run. This binds the skill only: a build that the caller runs
  after the stop is not a result of this skill; do not report it as one.
- Never change `Credential`, `PasswordEncryptor`, `DefaultPasswordEncryptor` or
  `UserAccessor.createUser(User, Credential)`. Never write password hashing or password checks of your own.
- Never change PropertySet code, its component imports or its data.
- Never change the plugin key, the Java release, or the Confluence version in the build files. Passing the version
  on the command line ([references/migration.md](references/migration.md) steps 1 and 4) is allowed unless the
  caller's rules forbid overriding the Confluence version for build validation; record it.
- Never add a removed package to `Import-Package` or `DynamicImport-Package`, and never bundle atlassian-user.
- Leave an `Authenticator` looked up in the product's container (`ContainerManager.getComponent`, any name or
  type) and a `repositoryAccessor` lookup in a class that Spring does not construct exactly as they are, and report
  them `unchanged` ([references/mappings.md](references/mappings.md#unchanged-report-with-this-note)). Never replace
  such a lookup with a lookup of another bean (`userAccessor`, `groupManager`, ...), even though it would run.
- Never delete a literal `Import-Package` entry for a removed package (such as
  `com.atlassian.user.configuration;resolution:=optional`) while any `unchanged` or `propertyset` hit in that package
  is left: without it the build writes a mandatory import, and Confluence 11 refuses to start the whole plugin
  (`missing requirement osgi.wiring.package=...`).
- After the edits, stop at the first failed build against 10.2.x and report it; do not try other rewrites.

Otherwise load [references/migration.md](references/migration.md) and follow its steps in order.

## Reply

Last, at every stop and after step 8 of migration.md, reply as
[references/outcome-template.md](references/outcome-template.md#reply) says: the outcome sentence (the report's
`Outcome:` line without `Outcome: `) first, then that section's sentence shapes, one report row per line, then the
summary line. This skill runs no jar: never call the result ready, and write no sentence about what any jar does or
would do on a Confluence version.
