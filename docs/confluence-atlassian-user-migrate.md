---
skill: confluence-atlassian-user-migrate
skill-sha256: 6e34aaf7b73d
---

# Move off the atlassian-user packages Confluence 11 no longer exports

The public API of Confluence 11.0.0 and 11.1.0 no longer lists `com.atlassian.user.util` (with `.util.migration`),
`.configuration` (with `.configuration.util` and `.configuration.xml`), `.cache`, `.security.authentication` and
`.properties`. Confluence 10.2.15 lists them all. An app whose built jar imports one of these packages needs to move to
a supported API. Most uses have a direct replacement in the JDK, in `com.atlassian.core.util`, or in `UserAccessor` that
all three versions export, so one jar built against Confluence 10.2 can stop importing them. "Both versions" below means
10.2.15 and 11.0.0; the product classes those statements rest on have the same bytecode in 11.1.0, and each test result
names the versions it was seen on. This guide covers the manual migration. The [last section](#use-the-skill) describes
the `confluence-atlassian-user-migrate` skill.

## Is my code affected?

Search from the module directory (version control, installed skill directories, the skill's evidence directory and
the build output at the module root left out):

```bash
grep -rnE --exclude-dir=node_modules --exclude-dir=.git --exclude-dir=.migration-state \
  --exclude-dir=.agents --exclude-dir=.claude --exclude-dir=.rovodev --exclude-dir=.rovo \
  --include='*.java' --include='*.kt' --include='*.groovy' --include='*.xml' --include='*.vm' \
  --include='*.bnd' --include='MANIFEST.MF' --include='*.gradle' --include='*.kts' \
  'com\.atlassian\.user\.(properties|util|configuration|cache|security\.authentication)([^A-Za-z0-9_]|$)' . \
  | grep -vE '^(\./)?(target|build|out|bin)/'
```

If your `grep` is a shell function that skips files `.gitignore` lists, run it as `command grep`. Then read the
built jar's imports (the command is under [Verify](#verify)). Your code is affected if either shows one
of the packages above outside a comment.

Names in strings do not show up in the jar's imports. Also search your resource files of any type, and your code, for
the package names and for the bean name `repositoryAccessor`:

```bash
grep -rnIE 'com\.atlassian\.user\.(properties|util|configuration|cache|security\.authentication)([^A-Za-z0-9_]|$)|(^|[^A-Za-z0-9_])repositoryAccessor([^A-Za-z0-9_]|$)' \
  src/main/resources src/test/resources
grep -rnE --include='*.java' --include='*.kt' --include='*.groovy' '["'"'"']repositoryAccessor["'"'"']' src
```

Where your code loads a class, looks up a bean or finds a method by a name that is not a literal (a constant, a
property, a value from a resource file), follow the name to where it is set. Where a hit is a constant, a field or a
returned value, also look at the code that uses it, which may be in a file with no hit.

In Confluence 11.0.0, two methods of still exported classes call OpenSymphony `com.opensymphony.util.TextUtils`,
which its webapp does not ship: `DefaultEntityQueryParser.init(HashMap)` and `PagerUtils.extractSearchResultName`.
In 11.1.0 neither calls it any more. They do not show in the jar's imports either. Search for them (see [Cases that need your judgment](#cases-that-need-your-judgment)):

```bash
grep -rnE --include='*.java' --include='*.kt' --include='*.groovy' 'DefaultEntityQueryParser|extractSearchResultName' src
```

A call on a field, getter or parameter declared in another file (for example `parser.init(args)` in a subclass of the
class that declares `parser`) does not name the type in its own file. After a build, the compiled classes name the
declared class of every call; this lists each class that calls one of the two methods:

```bash
find target/classes target/test-classes -name '*.class' -exec javap -v -p {} + 2>/dev/null \
  | awk '/^Classfile /{c=$2} /DefaultEntityQueryParser\.init:|PagerUtils\.extractSearchResultName:/{print c}' | sort -u
```

If a class of yours extends `DefaultEntityQueryParser`, add `|<YourClass>\.init:` (the simple name, with no `/`) to
the awk pattern: a call on a variable of your class names your class, not `DefaultEntityQueryParser`.

Search by package, not by class name: `FileUtils`, `Assert` and `ClassLoaderUtils` also exist in commons-io, Spring,
atlassian-core and many apps.

Not affected, and to be left as it is:

- `com.atlassian.user`, `com.atlassian.user.repository`, `com.atlassian.user.search.*` and
  `com.atlassian.user.security.password` stay exported (apart from the two methods above). Keep `Credential`, `PasswordEncryptor` and
  `UserAccessor.createUser(User, Credential)`.
- A successful compile against Confluence 11 says nothing either way: classes of the hidden packages are still on its
  compile classpath (all of atlassian-user 3.0.3 in 11.0.0; in 11.1.0 `Assert`, `ClassLoaderUtils`, `Base64Encoder`,
  `ConfigurationException`, `Authenticator`, `InvalidPasswordException` and `EntityAuthenticationException`).

Separate migrations: `PropertySetFactory` (`com.atlassian.user.properties`), `ConfluenceUserPropertySetFactory`,
`DebugLoggingPropertySet`, `UserAccessor.getPropertySet`, and the OpenSymphony and `com.atlassian.core.propertyset`
packages need the separate PropertySet migration. This
guide does not change them. `com.atlassian.confluence.user.persistence.dao.hibernate` belongs to the separate
Confluence DAO migration.

## Before you start

- Build the module against Confluence 10.2.x as it is, and keep the built jar's imports for comparison.
- Do not change the plugin key, the Java release, or the Confluence version in your build files. Pass the version on
  the command line where the build takes it from a property.
- If your plugin key starts with `com.atlassian` or `com.riadalabs`, or matches a bundled plugin key, the Confluence
  11.0.0 and 11.1.0 plugin-system code treats the app as internal and does not refuse it the hidden packages (read from the code,
  not observed in a test). Migrate anyway.

## Migrate

### 1. Replace the mechanical uses

| Before | After |
|---|---|
| `FileUtils.copy(in, out)`, `copy(in, out, size)` | `in.transferTo(out)`; `(int) in.transferTo(out)` where the count is used |
| `FileUtils.shutdownStream(s)` | an app-local `closeQuietly(Closeable)` that ignores null and a failed close |
| `FileUtils.copyFile(src, dst)` | `com.atlassian.core.util.FileUtils.copyFile(src, dst)`; pass `dst.getAbsoluteFile()` when `dst` may have no parent |
| `FileUtils.deleteDir(dir)` | `com.atlassian.core.util.FileUtils.deleteDir(dir)` |
| `FileUtils.deleteFilesBeginningWith`, `copyIntoTemporaryFile`, `getInputStreamTextContent` | app-local copies with the same results (they declare only `IOException` and log through `java.util.logging`) |
| `Assert.notNull`, `isTrue`, `isInstanceOf` | an app-local `Assert` with the same signatures, return values and messages |
| `Base64Encoder.encode(data)` | an app-local `encode(data)` that throws `IllegalArgumentException` for an empty array, as the old method did, and otherwise returns `java.util.Base64.getEncoder().encode(data)` (the JDK encoder alone returns an empty array) |
| `ClassLoaderUtils.loadClass`, `getResource`, `getResources`, `getResourceAsStream` | the same method of `com.atlassian.core.util.ClassLoaderUtils` |
| `EnumerationAdaptor` | an app-local `EnumerationAdaptor` with the same constructor and methods (not `e.asIterator()`, which throws `NullPointerException` for a null enumeration and differs in `remove()`) |

`transferTo` needs Java 9 or later; for an older Java release, keep those uses and plan them by
hand. For example:

```java
// Before
import com.atlassian.user.util.FileUtils;
FileUtils.copyFile(source, target);
FileUtils.shutdownStream(in);

// After
import com.atlassian.core.util.FileUtils;
import com.example.app.compat.LegacyFileUtils;
FileUtils.copyFile(source, target.getAbsoluteFile());
LegacyFileUtils.closeQuietly(in);
```

The skill's `references/helpers.md` has the app-local `Assert`, `EnumerationAdaptor`, `LegacyFileUtils` and `LegacyBase64` classes, which
use only the JDK.

Watch for these traps:

- `Files.copy` is not `copyFile`: it does not create missing parent directories and refuses an existing target
  without `REPLACE_EXISTING`.
- `Objects.requireNonNull` is not `Assert.notNull`: it throws `NullPointerException`, not
  `IllegalArgumentException`. A `void` helper breaks callers that use the return value.
- `SomeClass.class.getResourceAsStream(name)` is not `ClassLoaderUtils.getResourceAsStream`: it resolves the name
  relative to the class's package and skips the thread context class loader.
- Do not use `copy`, `shutdownStream` or `getInputStreamTextContent` of `com.atlassian.core.util.FileUtils`; they are
  deprecated.
- `copyIntoTemporaryFile(content, prefix)` takes the text to write as its first argument, not a path. Keep
  `FileWriter`: `Files.writeString` throws for a character the platform charset cannot encode, where `FileWriter`
  writes `?`.
- `deleteDir` refuses a symlink, a path under a symlinked parent and a path with `.` or `..` segments, before and
  after the migration. On macOS `/var` and `/tmp` are symlinks.

### 2. Replace `Authenticator` with `UserAccessor`

Inject `com.atlassian.confluence.user.UserAccessor` instead of `Authenticator` (reuse one the component already has)
and call `userAccessor.authenticate(user, password)`. It returns `boolean` and declares no checked exception, so
remove the catch clauses for `EntityAuthenticationException` and `InvalidPasswordException` (unless the same `try`
also changes a password: see step 3), and the `catch (EntityException e)` clause too unless another call in the same
`try` still throws it.

```java
// Before
try {
    return authenticator.authenticate(user, password);
} catch (EntityAuthenticationException e) {
    return false;
}

// After
return userAccessor.authenticate(user, password);
```

If a `try` without resources is left with no catch and no `finally`, keep only its body, as above. Deleting the catch clauses changes no
behaviour: the product authenticator never throws `EntityException` on 10.2.15, 11.0.0 or 11.1.0. It returns false for a wrong
password and an unknown user (observed on 10.2.15 and 11.0.0) and for an inactive or expired user, and a directory failure
is an unchecked Crowd `OperationFailedException` that neither the old catch nor `UserAccessor` handles (both read from
the product source). So do not move the old catch body to the `false` branch.

Where the code also calls `authenticator.getRepository()`, inject `com.atlassian.user.UserManager` and call
`userManager.getIdentifier()`: in the source of both versions, the product's authenticator and user manager hold the
same `repositoryIdentifier` bean (key `embeddedCrowd`, name `Embedded Crowd`), and in the skill's tests data stored
under that key on 10.2.15 was found on 11.0.0. Do not use `userManager.getRepository(user)`: it returns null for a
user the repository does not hold.

If a class of yours implements `Authenticator` (for example a wrapper that counts failures around the product's
authenticator), and nothing outside your app receives it, copy the interface into your app (`AppAuthenticator`, with
the same two methods and `throws`) and write the copy's name wherever your code names `Authenticator`, tests
included. Where the product's authenticator came in, use a small class of yours, `ProductAuthenticator`, that
implements the copy with `userAccessor.authenticate(user, password)` and `userManager.getIdentifier()`: in Spring XML,
a `<bean>` with the old `<osgi:reference>`'s id, so every `ref`, `<alias>` and `getBean` that named it still finds it.

Change an `<osgi:reference>` of `Authenticator` in Spring XML the same way, but only together with every class that
receives that `Authenticator`. Keep one `UserAccessor` bean in the plugin: in the skill's tests, a plugin with two
`UserAccessor` beans under different names (an `<osgi:reference>` beside `@ComponentImport UserAccessor`) was disabled
on 10.2.15 and 11.0.0. So make the `@ComponentImport` changes first. Then, when a class has `@ComponentImport
UserAccessor` (bean name `userAccessor`, or the annotation's value), or another `<osgi:reference>` or `<bean>` already
provides it, delete the `Authenticator` element and point its references at that bean; change the element's interface
only when nothing provides `UserAccessor`. Check the bean name first: the Spring Scanner names a `@ComponentImport`
without a value after the type's simple name, but gives it the full class name when another imported type has the
same simple name and sorts first (beside SAL's `com.atlassian.sal.api.user.UserManager`, an import of
`com.atlassian.user.UserManager` is named `com.atlassian.user.UserManager`), and the name must not already belong
to a bean of another type. The skill leaves such a case, a scanner class whose `UserAccessor` only Spring XML provides,
and an `Authenticator` or a type imported through `<component-import>` in `atlassian-plugin.xml` as they are, unless
the jar's manifest has an `Atlassian-Plugin-Key` header: then the 10.2.15 plugin system does not transform the plugin,
the `<component-import>` creates no bean, AMPS 9.12.6 refuses the element unless manifest validation is skipped, and
11.0.0 and 11.1.0 have no such module type (read from the jars, not run), so delete a `<component-import>` of a hidden type.
The same holds for every component you inject in step 4.

### 3. Replace `InvalidPasswordException` and `EntityAuthenticationException`

Keep `alterPassword` (of `UserAccessor` or `com.atlassian.user.UserManager`) and `UserManager.createUser`. In the
Confluence source of both versions, only those `UserManager` methods throw `InvalidPasswordException`, and always
with a Crowd `InvalidCredentialException` as its cause; `UserAccessor.alterPassword` passes it on. So test the cause
in the `EntityException` clause, which keeps your branch for a rejected password and drops the hidden package. The
same holds when the `try` reaches these calls through methods of yours that pass the exception on: they declare
`EntityException`, `Exception` or `Throwable`, not `InvalidPasswordException`, and none of them creates one.

```java
// Before
} catch (InvalidPasswordException e) {
    return "invalid";
} catch (EntityException e) {
    return "error";
}

// After
} catch (EntityException e) {
    if (e.getCause() instanceof com.atlassian.crowd.exception.InvalidCredentialException) {
        return "invalid";
    }
    return "error";
}
```

When the first later clause catches `Exception` or `Throwable` instead, put the test there:
`e instanceof EntityException && e.getCause() instanceof com.atlassian.crowd.exception.InvalidCredentialException`
(cast `e` where your code needs an `EntityException`). Do not add a separate `EntityException` clause before it: an
exception rethrown from one catch clause skips the clauses after it. With no later clause for `EntityException`,
`Exception` or `Throwable`, add as the last clause a `catch (EntityException e)` that rethrows other exceptions
(`throw e;`). A unit test that throws the exception from a mock needs the cause:
`new InvalidPasswordException(message, new InvalidCredentialException(message))`. `com.atlassian.crowd.exception` is
exported on both versions.

If a class of yours extends `InvalidPasswordException`, make it extend `com.atlassian.user.EntityException`: it has
the same four constructors, and `InvalidPasswordException` adds nothing else. Do this only when no code outside your
app receives your class. The skill checks what it can see: no method that can throw your class implements or
overrides a method of a type from outside your app, no type from outside your app takes it as a type argument (other
than your own JAX-RS exception mapper, below), your bundle does not export its package, and no class of yours
implements `UserAccessor` or `UserManager`. It does not check methods a framework calls by annotation, or lambdas.
Your code must also not put a Crowd `InvalidCredentialException` inside an `EntityException` of its own (other than
the class that takes the place of `InvalidPasswordException`, below), or the test below takes it for a rejected
password. Change every place that names `InvalidPasswordException` in the same change:

- a catch whose `try` throws your class catches your class, unless an earlier clause already does; when the same
  `try` also changes a password or calls `UserManager.createUser`, add the cause test above for the product's
  rejection, after it;
- `instanceof InvalidPasswordException` and `InvalidPasswordException.class.isInstance(x)` become a test of that one
  exception for your class or for an `EntityException` whose cause is an `InvalidCredentialException`; a class literal
  used to find it in a cause chain becomes the same test applied to each exception of the chain:
  `UserAccessor.createUser` reports a refused password as an `InfrastructureException` whose cause is the
  `InvalidPasswordException`;
- a cast or another declared type becomes `EntityException`, and `throws InvalidPasswordException` names your class.

```java
// Before
public class PasswordRuleException extends InvalidPasswordException { ... }

// After
public class PasswordRuleException extends EntityException { ... }

static boolean isRejectedPassword(Throwable t) {
    return t instanceof PasswordRuleException
        || (t instanceof EntityException && t.getCause() instanceof InvalidCredentialException);
}
```

Do not test for `EntityException` alone: a duplicate user and other directory failures are `EntityException`s too.

Where your code creates an `InvalidPasswordException` itself, add a class of your own on `EntityException` with the
same four constructors, create that instead, and make your subclasses of `InvalidPasswordException` extend it. If a
JAX-RS `ExceptionMapper<InvalidPasswordException>` of yours turns these exceptions into responses, type it on your
class, not on `EntityException`: JAX-RS gives an exception to the mapper of its nearest superclass, so a mapper of
`EntityException` would also receive every other `EntityException`. That mapper also received the product's
rejection, so wrap each call of `alterPassword` and of `UserManager.createUser` (search for them: they are often in
files that import nothing from a removed package); the new exception has the product's message and cause:

```java
try {
    userAccessor.alterPassword(user, newPassword);
} catch (EntityException e) {
    if (e.getCause() instanceof InvalidCredentialException) {
        throw new AppInvalidPasswordException(e.getMessage(), e.getCause());
    }
    throw e;
}
```

Put your class where every module with such a call can see it. A method that reaches a wrapped call can now throw
your class, so the checks above apply to it too. If your mapper extends a base mapper of yours and overrides a method
that the base declares with its type variable, that override takes your class as well, or it no longer overrides.

Do the same for `EntityAuthenticationException`, without the wrap: nothing in Confluence throws it to your code once
you call `UserAccessor.authenticate` (step 2), so a class of your own can take its place at every site, your mapper
included. Code that reads the exception's class name sees your class.

### 4. Replace `RepositoryAccessor` with the components it returned

In Confluence 10.2.15 the product's `RepositoryAccessor` is the `repositoryAccessor` bean, which the product does not
mark available to apps; an app gets it from the product's container (`ContainerManager.getComponent`,
`getContainerContext().getComponent`, `LazyComponentReference` or SAL `ComponentLocator`). Confluence 11.0.0 and 11.1.0 have no
such bean, so no lookup of it finds one, also with a name read from a properties file or a constant:
`ContainerManager.getComponent` throws `ComponentNotFoundException`, even where the class still loads. Inject what
each getter returned instead, into the component's constructor, and delete the lookup:

| Getter | Inject and call |
|---|---|
| `getGroupManager()` | `com.atlassian.user.GroupManager` (the same bean) |
| `getUserManager()` | `com.atlassian.user.UserManager` (the same bean) |
| `getEntityQueryParser().findUsers(q)`, `.findGroups(q)` | `UserAccessor.findUsers(q)`, `findGroups(q)`: the same parser bean on both versions |
| `getEntityQueryParser()`, other uses (the `QueryContext` forms) | `com.atlassian.user.search.query.EntityQueryParser`; `UserAccessor.findUsers(q, context)` ignores the context, where the parser returns null when the context does not hold its repository |
| `getAuthenticator().authenticate(u, p)` | `UserAccessor.authenticate(u, p)` (step 2) |
| `getPropertySetFactory()` | the separate PropertySet migration |
| `getIdentifier()` | `com.atlassian.user.UserManager.getIdentifier()`: on 10.2.15 the product's accessor holds the same `repositoryIdentifier` bean |

```java
// Before
RepositoryAccessor accessor = ContainerManager.getComponent("repositoryAccessor", RepositoryAccessor.class);
return accessor.getGroupManager().getGroups(user);

// After (constructor: @ComponentImport GroupManager groupManager)
return groupManager.getGroups(user);
```

If the lookup is reflective (the class name, bean name and method name come from a properties file), replace the
whole chain the same way and delete the entries it read. Then delete a catch of `ReflectiveOperationException` or
`IOException` that only the deleted chain could throw: `javac` rejects a catch of a checked exception that the `try`
body cannot throw. A `throws` clause can stay.

A `RepositoryAccessor` that comes in by `@ComponentImport`, `@Autowired`, `<component-import>`, `<osgi:reference>`,
`getBean` or `@Qualifier` in your plugin's own Spring context is not covered by this step: the product does not mark
the bean available to apps, so such a site may get a `RepositoryAccessor` that your app defines. Find where it comes
from before you change it; the skill leaves such a site as it is.

If your app builds its own `DefaultRepositoryAccessor` (with `new` in a `FactoryBean` or `@Bean` method, or as a
`<bean>` in Spring XML), each getter only returns what its setter got. Inject that bean into each class that used the
accessor instead (in a Spring Scanner class, `@ComponentImport` for a product component and `@Qualifier("<bean id>")`
for a bean of your Spring XML), call it directly, and delete the factory. `getAuthenticator()` returns the bean given
to `setAuthenticator`, which may be your own wrapper: keep calling that bean, not `UserAccessor`. When it is the
product's `Authenticator`, call `UserAccessor.authenticate` and `UserManager.getIdentifier()` in place of its two
methods. Map `getIdentifier()` to `UserManager.getIdentifier()` when `setRepository` got the product's identifier
(directly or through your wrapper's delegate). When your app made the identifier, keep that identifier object
(`com.atlassian.user.repository` is exported on both versions) and inject it directly; the accessor still goes. The
skill leaves an accessor that is given a `PropertySetFactory` or `PasswordEncryptor` as it is.

### 5. Build files

Remove a literal `Import-Package` or `DynamicImport-Package` entry that names one of the packages once no code needs
it; the build keeps a literal entry even when no class uses the package. Do not add an optional import or
`DynamicImport-Package` to make a package go away: with an optional import the app is enabled on Confluence 11, and
the first call into the package fails with `NoClassDefFoundError`.

A `<velocity-allowlist>` `<method>` entry that names a class of the hidden packages needs your bundle to import that
package, but the build computes the imports from your classes, not from the descriptor. Change such an entry together
with the code (as for `GenericCacheWrapper` below); for any other class, leave that package's uses as they are until
you can, unless other code of yours still names the package. `<class>` and `<package>` entries are read only from an
app whose vendor name starts with "Atlassian", and a `<package>` entry allows only your own bundle's classes (read
from the code, not run): for any other app such an entry that names a hidden class or package has no effect, and you
can remove it.

### Cases that need your judgment

- `Base64Encoder.decode(data)`: use the app-local `LegacyBase64.decode(data)`. Like the old decoder, it skips line
  breaks and decodes each group of four on its own, so several padded encodings joined together (for example, chunks
  encoded one by one) still decode. `Base64.getMimeDecoder()` rejects data after a `=` pad and ignores invalid
  characters; use it only when every value is one encoding. `Base64.getDecoder()` also rejects line breaks.
- `GenericCacheWrapper<K, V>` and `CacheFactoryAware`: copy each into your app (a class with the same six methods
  that delegate to a `com.atlassian.cache.Cache`; an interface with `setCacheFactory(CacheFactory)`), point every use
  at the copy, and rename every `<velocity-allowlist>` entry that names the old class to the copy, with the same
  method and parameter types. Change them all in one go: the product loads an allowlisted class through your bundle,
  and when it cannot load one it disables the whole allowlist module, on Confluence 10.2.15 too. Using `Cache`
  directly changes the class your templates see. Inside Confluence, only atlassian-user's OSUser configuration
  loader calls `setCacheFactory`, on the OSUser providers it creates.
- `ClassLoaderUtils` with a null calling class: `loadClass(name, null)` does not compile against atlassian-core, which
  also has `loadClass(String, ClassLoader)`; pass the calling class literal. With a `Class` variable that can be null,
  the atlassian-core `loadClass` fails at once with `NullPointerException`.
- A class of yours that extends `FileUtils`, `Assert` or `EnumerationAdaptor`: there is no
  mechanical rewrite; move its callers to the replacement.
- `printClassLoader()`: it only printed to `System.out`; delete the call.
- `DefaultEntityQueryParser.init(map)`: on Confluence 11.0.0 it fails with `NoClassDefFoundError:
  com/opensymphony/util/TextUtils`; on 11.1.0 it works unchanged (observed in a test). The three-argument constructor already sets everything `init` sets, so create
  the parser with the values the map held and delete the `init` call, the map and the `catch (ConfigurationException e)`
  around it (`init` threw it only for a missing key). Delete that catch also when other calls in the `try` throw
  `EntityException`: only atlassian-user's configuration loaders and `init` throw `ConfigurationException`, so the
  catch no longer runs, and a `catch (EntityException e)` in its place would also catch what the other calls throw.
  Keep it if the `try` still reaches one of those loaders or a `new ConfigurationException` of yours: they have no
  replacement.
  Around your own methods that declare `ConfigurationException`, and in their `throws` clauses, use
  `com.atlassian.user.EntityException` in its place.
- `PagerUtils.extractSearchResultName`: in 11.0.0 it calls `TextUtils` too, in 11.1.0 it does not (read from the code;
  not run on Confluence); write
  its few lines in your own code, with `TextUtils.stringSet(dn)` written as `dn != null && !dn.isEmpty()` and your own
  logger in place of its log4j `Category`.
- No public replacement: `LDAPUtils`, `LDAPConfigurationBuilder`, `LDAPConnectionPoolUtils`, `RPCUtils`,
  `util.migration`, the low-level `Base64Encoder.decode(byte[], int, ...)`, an `Authenticator` implementation of
  yours that code outside your app receives, and the other `com.atlassian.user.configuration` types
  (`DelegationAccessor`, `Configuration`, the XML parsers, a class of yours that implements `RepositoryAccessor`).

## Verify

1. Build against Confluence 10.2.x with your tests. It must pass.
2. Compile against your target Confluence 11 version on JDK 25 without editing the build, for example
   `mvn -B clean compile -Dconfluence.version=11.1.0`. The Confluence 11 classes are Java 25 class files; keep your
   Java release setting. A pass shows that the rewrites use APIs present in the target, not that the migration is
   done. Skip this check where your build rules forbid overriding the Confluence version.
3. Build against 10.2.x again and read the built jar's imports. No output is the passing result, or only packages
   that code you chose to keep (or the PropertySet code) still uses:

   ```bash
   unzip -p target/<artifact>.jar META-INF/MANIFEST.MF \
     | tr -d '\r' | sed -e ':a' -e '$!N;s/\n //;ta' -e 'P;D' \
     | grep -E '^(Import-Package|DynamicImport-Package):' \
     | grep -oE 'com\.atlassian\.user\.(properties|util|configuration|cache|security\.authentication)([.][A-Za-z0-9_.]*)?|com\.atlassian\.user\.?\*'
   ```

4. Run the search from [Is my code affected?](#is-my-code-affected) again. Only comments and cases you chose to keep
   may remain.
5. Install the jar on Confluence 10.2.15 and your target version, check that the app is enabled, and exercise each changed feature.
   These replacements were checked against the APIs of both versions but not run on Confluence:
   `ClassLoaderUtils` with a null calling class, and its `loadClass`, `getResource`
   and `getResources`; deleting `printClassLoader`; the `ConfigurationException` catch around your own methods; `Authenticator` injected
   through an `<osgi:reference>` when nothing else provides `UserAccessor`, or deleted in favour of another `<osgi:reference>` or `<bean>` of it; in place of `RepositoryAccessor` getters, `UserManager`,
   `EntityQueryParser` and `UserAccessor.authenticate`, and any injection other than `@ComponentImport`; and, for `InvalidPasswordException`, the
   rewrite around `UserManager.createUser`, through methods of yours and in the `Exception` or `Throwable` form, and
   the `instanceof` and cast changes for a class of yours, a base mapper whose overridden method takes your class, and
   a wrapped call in another module than the mapper. What was run: an `<osgi:reference>` of `Authenticator` deleted in favour of an existing
   `@ComponentImport UserAccessor`; the app-local `EnumerationAdaptor`; a later
   `EntityException` clause and an added rethrowing clause around `UserAccessor.alterPassword`, a class of yours moved
   to `EntityException`, its catch in a multi-catch around `UserAccessor.createUser`, a cause-chain walk, and classes
   of yours created in place of both exceptions, with your JAX-RS mappers and `throws` clauses typed on them, a mapper
   parameter declared as `EntityException`, and the wrap around `UserAccessor.alterPassword`; and, in place of a
   `repositoryAccessor` lookup by name (also one driven by a properties file), `@ComponentImport UserAccessor` for the
   one-argument find calls and `@ComponentImport GroupManager`; app copies of `GenericCacheWrapper` and
   `CacheFactoryAware` with the allowlist entries renamed; deleting `DefaultEntityQueryParser.init`; and a class of yours
   that implements `Authenticator` moved to an app copy with `ProductAuthenticator` (in place of an `<osgi:reference>`
   and of a `@ComponentImport`, also read through `getBean` and an `<alias>`), `UserManager.getIdentifier()` in place of
   `getRepository()` and `getIdentifier()`, an app-built `DefaultRepositoryAccessor` `FactoryBean` replaced by the beans it
   held, and a `<component-import>` deleted from a plugin with `Atlassian-Plugin-Key`. Not run: an app-built
   `DefaultRepositoryAccessor` made in a `@Bean` method or as a Spring XML `<bean>`. These behaviours change: the atlassian-core
   `copyFile` creates an empty target before failing on a directory source; the atlassian-core `ClassLoaderUtils` goes
   on to the next class loader on a thread with no context class loader; `LegacyBase64` throws
   `IllegalArgumentException` for a group of four with `=` before another character, where the old decoder returned
   extra zero bytes; the helper logs through `java.util.logging`. `UserAccessor.authenticate` runs in the transaction of
   `UserAccessor`; no difference is expected, but that is not confirmed by a test.

## Troubleshooting

| Symptom | Cause and fix |
|---|---|
| On Confluence 11.0.0 (observed there) the app is not enabled (it stays `ENABLING`), and the log has `Package com.atlassian.user.util is internal and is not available for export to plugin <key>` and `missing requirement ... osgi.wiring.package=com.atlassian.user.util` | The jar still imports a hidden package. The log names only the first one; read all of them with Verify step 3. |
| `javac` on the Confluence 11 compile: `bad class file ... class file has wrong version 69.0` | The JDK is older than 25. Run the compile on JDK 25; it is not an error in the rewrite. |
| The built jar still imports a hidden package though the search is clean | A class in the jar still refers to it, for example a class of an embedded library. Unpack the jar and the jars inside it, and `grep -rla 'com/atlassian/user/util'` (with the package found) to find the class. |
| `javac`: exception `ReflectiveOperationException` (or `IOException`) is never thrown in body of corresponding try statement | The reflective `RepositoryAccessor` lookup or its resource read is gone. Delete that catch clause (step 4). |
| `javac`: exception `EntityException` is never thrown in body of corresponding try statement | The `try` now calls only `UserAccessor.authenticate`. Delete that catch clause (step 2). |
| The Confluence 11 compile fails in PropertySet code | That code needs the separate PropertySet migration. |
| The Confluence 11 compile passes but the app is still affected | Classes of the hidden packages are still on the Confluence 11 compile classpath. Check the built jar's imports (Verify step 3). |
| `deleteDir` returns false and deletes nothing | The path is a symlink, is under a symlinked parent, or is not normalised. Pass a canonical path. |

## Use the skill

Ask your agent to "move this Confluence app off the hidden atlassian-user packages". The
`confluence-atlassian-user-migrate` skill runs without asking questions, once per plugin module.

It builds the module unchanged against Confluence 10.2.x, runs the searches above (plus one for wildcard OSGi
instructions and one for PropertySet use), follows names in strings to where they are set, and reads the built jar's
imports. It sorts every hit into one of five
kinds: rewritten mechanically, rewritten with a recommended option for you to review, left unchanged and listed,
left for the separate PropertySet migration, or not a use (a comment, for example). It also lists each hidden package
the built jar imports.

It rewrites Java sources and build files as in the Migrate section, adds the app-local helper classes it needs, and
changes test sources that refer to a rewritten site unless you forbid test changes. Kotlin, Groovy and Velocity
sources, string references (other than to the `repositoryAccessor` bean), embedded libraries and protected paths
are listed, not changed. It never touches
`Credential`, PropertySet code, the plugin key, the Confluence version or the Java release.

It then compiles against the target Confluence 11 version where you and your build allow it, builds against 10.2.x with your tests, checks
the built jar's imports and searches again. It writes `report.md` to `.migration-state/evidence/confluence-atlassian-user/<artifactId>/`
unless you name another place, with one status: `MIGRATED`, `MIGRATED_WITH_REVIEW`, `REPORT_ONLY`,
`NEEDS_PROPERTYSET_MIGRATION`, `NOTHING_TO_MIGRATE` or `BUILD_FAILED`. The report lists every change, every
recommended option it took, and everything it left alone. For a caller that collects skipped candidates and
blockers, each site it left is a skipped candidate with its reason. Only a failed build, a compile error at a line it
changed, an import that nothing in the report explains, or a search or manifest check that could not run or found a
hit it did not account for is a blocker. The sites left are never blockers, so a `REPORT_ONLY` or
`NEEDS_PROPERTYSET_MIGRATION` result still says what is left in its status and report.

It leaves to you: the reviewed choices, every case it did not rewrite, the PropertySet code, and the test
on a running Confluence 10.2.15 and your target version.
