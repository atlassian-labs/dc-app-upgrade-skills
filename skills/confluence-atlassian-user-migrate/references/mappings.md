# Mappings and gotchas

Load this file to classify hits and to rewrite them. Each row gives the kind. `mechanical`: apply it. `guided`: apply
the recommended option and list the site for review with the review note. `unchanged`: leave the code as it is and
report it with the note. Every replacement below exists in Confluence 10.2.15, 11.0.0 and 11.1.0 in a package all
three export to apps, is in the JDK, or is an app-local class from [helpers.md](helpers.md) or this file. "Both
versions" below means 10.2.15 and 11.0.0. The product classes and Spring contexts those statements rest on
(`UserAccessor`, the embedded Crowd atlassian-user classes, `atlassianUserContext.xml`, atlassian-core, the
velocity-allowlist and plugin-system libraries) have the same bytecode in 11.1.0. A result of the skill's own tests
names the versions it was seen on.

## Classify a hit

Take the first rule that matches:

1. `not a use`: the hit is only in a comment or Javadoc; it names `com.atlassian.user.security.password`; it is a
   `getPropertySet(` call whose receiver is neither `UserAccessor` nor `PropertySetFactory`; or it is a line that
   search D found, outside a descriptor or Spring XML, that no code of the given modules reads.
2. `propertyset`: `com.atlassian.user.properties` in any form (an unused import too),
   `ConfluenceUserPropertySetFactory`, `UserAccessor.getPropertySet`, `com.opensymphony.module.propertyset`,
   `com.atlassian.core.propertyset`, `DebugLoggingPropertySet`, and any component import of `PropertySetFactory`.
   Leave it unchanged. The report points to the separate PropertySet migration.
3. `unchanged`: the file is in a protected path; the file is Kotlin, Groovy or a Velocity template; the hit is made
   only by a string (a string literal, or a value that the name trace of [SKILL.md](../SKILL.md#detect) resolved to a
   removed class, a removed package or the `repositoryAccessor` bean) and is not a site of the
   [`RepositoryAccessor` unit](#repositoryaccessor-to-injected-components) (a hit that an import makes, Detect step 2,
   is not made only by a string: it keeps the kind of its row below, whatever its name argument, unless it is a site
   of that unit; nor is an entry of a descriptor or Spring XML: it takes the kind of its unit or row below, and a
   `<velocity-allowlist>` entry the kind that [Build files and descriptors](#build-files-and-descriptors) gives it); an app class extends or implements a removed class
   (except `InvalidPasswordException` and `EntityAuthenticationException`:
   [their own steps](#invalidpasswordexception-in-app-code); `GenericCacheWrapper` and `CacheFactoryAware`:
   [their unit](#genericcachewrapper-and-cachefactoryaware); `Authenticator`:
   [its unit](#app-classes-that-implement-authenticator)); the hit is
   `FileUtils.copy` in a module built for Java 8 or older ("needs Java 9"); the removed
   package comes from a class that no given module compiles from its own sources (step 6 of
   [migration.md](migration.md)); or the hit matches no row below (note: "Matches no row in this skill; a supported
   replacement may exist; review by hand.").
4. Otherwise the kind of its row below.

Hits in test sources: change them where they refer to a rewritten site (a changed constructor, a mocked
`Authenticator`, a mock of a removed class, an `InvalidPasswordException` that a mock throws into a rewritten catch,
a test site of the [`InvalidPasswordException` unit](#invalidpasswordexception-in-app-code), rewritten by its step 7,
or of the `EntityAuthenticationException` unit of its step 9, or of the
[app `Authenticator` unit](#app-classes-that-implement-authenticator)),
unless the caller forbids test changes; then leave the main-code site unchanged as well and report both. List every
other test hit under "Not changed"; it does not set the status.

## Mechanical

| Removed API | Replacement | Note for the report |
|---|---|---|
| An import from a removed package with no code use in its file | Delete the import. | Unused import. |
| `FileUtils.copy(in, out)`, `copy(in, out, bufferSize)` | `in.transferTo(out)`; where the `int` result is used, `(int) in.transferTo(out)` | Neither closes a stream. |
| `FileUtils.shutdownStream(InputStream)`, `shutdownStream(OutputStream)` | `LegacyFileUtils.closeQuietly(c)` ([helpers.md](helpers.md)) | Ignores null and a failed close, as before. Try-with-resources is not the same: it reports a failed close. |
| `FileUtils.copyFile(src, dst)` | `com.atlassian.core.util.FileUtils.copyFile(src, dst)`; pass `dst.getAbsoluteFile()` unless `dst` is built from a non-null parent or an absolute path | The atlassian-core method fails with a `NullPointerException` when `dst` has no parent. With a directory as `src`, it creates an empty `dst` before failing, where the old method failed first. It logs an error when the copy fails. |
| `FileUtils.deleteDir(dir)` | `com.atlassian.core.util.FileUtils.deleteDir(dir)` | Same algorithm: it still returns false and deletes nothing for a symlink, a path under a symlinked parent (on macOS `/var` and `/tmp` are symlinks), or a path with `.` or `..` segments. A `Files.walk`-based delete acts differently. |
| `FileUtils.deleteFilesBeginningWith(dir, prefix)` | `LegacyFileUtils.deleteFilesBeginningWith(dir, prefix)` | Same messages and exceptions. |
| `FileUtils.copyIntoTemporaryFile(content, prefix)` | `LegacyFileUtils.copyIntoTemporaryFile(content, prefix)` | The first argument is the text to write, not a path. Declares `IOException` only (the old method also declared `Exception`). |
| `FileUtils.getInputStreamTextContent(is)` | `LegacyFileUtils.getInputStreamTextContent(is)` | Logs a read failure through `java.util.logging`; switch to the app's logger if it has one. |
| `Assert.notNull`, `isTrue`, `isInstanceOf` (both) | the app-local `Assert` ([helpers.md](helpers.md)); change the import only | Same signatures, return values and messages; always `IllegalArgumentException`. Never `Objects.requireNonNull`, which throws `NullPointerException`. |
| `Base64Encoder.encode(data)`; `Base64Encoder::encode` | `LegacyBase64.encode(data)` ([helpers.md](helpers.md)); `LegacyBase64::encode` | Same output as `java.util.Base64.getEncoder().encode(data)`, and like the old method it throws `IllegalArgumentException` ("output length was not the expected") for an empty array, where the JDK encoder alone returns an empty array. |
| `ClassLoaderUtils.loadClass`, `getResource`, `getResources`, `getResourceAsStream` with a class literal or `getClass()` as the second argument | `com.atlassian.core.util.ClassLoaderUtils`, same method | Same lookup order. On a thread with no context class loader, the old method failed with `NullPointerException`; the new one goes on to the next class loader. Never `SomeClass.class.getResourceAsStream(name)`: it resolves the name relative to the class's package and skips the thread context class loader. |
| `EnumerationAdaptor`: `new EnumerationAdaptor<>(e)`, `EnumerationAdaptor::new`, a declared type | the app-local `EnumerationAdaptor` ([helpers.md](helpers.md)); change the import only | Same constructor and methods: a null `e` throws `IllegalArgumentException` ("enumeration") and `remove()` throws `UnsupportedOperationException`, as before. Not `e.asIterator()`: a null `e` then throws `NullPointerException`, `remove()` has the message "remove", and on `Collections.emptyEnumeration()` (also what `keys()` and `elements()` of an empty `Hashtable` return) `remove()` throws `IllegalStateException`. |

Imports: where a file used `com.atlassian.user.util.FileUtils` for both kinds of method, import
`com.atlassian.core.util.FileUtils` for `copyFile` and `deleteDir`, and the helper for the rest. If the file already
imports another class named `FileUtils`, write `com.atlassian.core.util.FileUtils` in full at the call. Rewrite static
imports the same way (`import static com.atlassian.user.util.FileUtils.shutdownStream;` becomes a static import of
`closeQuietly`). Do not use `copy`, `shutdownStream` or `getInputStreamTextContent` of
`com.atlassian.core.util.FileUtils`: they are deprecated in Confluence 10.2.15, 11.0.0 and 11.1.0.

## Guided: apply the recommended option and list it for review

| Removed API | Recommended option (apply it) | Review note | Other option |
|---|---|---|---|
| `Base64Encoder.decode(data)` | `LegacyBase64.decode(data)` ([helpers.md](helpers.md)) | Like the old decoder, it skips line breaks, other bytes up to a space and bytes over 127, and decodes each group of four on its own, so several padded encodings joined together still decode. It differs only where the old decoder garbled or failed: a group with `=` before another character (old: extra zero bytes; now `IllegalArgumentException`), and the type and message of some exceptions. | `getMimeDecoder()` only when the caller says every value is one encoding: it rejects data after a `=` pad, accepts missing padding and ignores invalid characters. |
| `ClassLoaderUtils` method whose second argument is or can be null | `com.atlassian.core.util.ClassLoaderUtils`, same method; for a literal `null`, the calling class literal | `loadClass(name, null)` does not compile against atlassian-core, which also has `loadClass(String, ClassLoader)`. With a null class, the atlassian-core `loadClass` fails at once with `NullPointerException`; the old one used the class only as the last fallback. | `(Class<?>) null`: compiles, fails that way. |
| `GenericCacheWrapper<K, V>` and `com.atlassian.user.cache.CacheFactoryAware`: every site that names them, and every descriptor entry that names them | [GenericCacheWrapper and CacheFactoryAware](#genericcachewrapper-and-cachefactoryaware) | The app-local copy declares the same method signatures as atlassian-user 3.0.3 and, for `GenericCacheWrapper`, the same bodies; only the type name differs, and code or data that reads it gets the copy's name. Where the unit renames allowlist entries, they name the copy's methods. The skill's own tests ran both copies, with the allowlist entries renamed, on Confluence 10.2.15 and 11.0.0, and the `GenericCacheWrapper` copy without allowlist entries on 11.1.0; this app's sites were not run. | For `GenericCacheWrapper`, `com.atlassian.cache.Cache<K, V>` directly (`new GenericCacheWrapper<K, V>(cache)` becomes `cache`; `(Cache<K, V>) cache` for a raw `Cache`, `(Cache<K, V>) (Cache) cache` for other type arguments), only when no descriptor entry names the class and no object of it reaches a template or code that reads its class: it changes the object's class, and no test on a running product covers it. |
| `ClassLoaderUtils.printClassLoader()`, `printClassLoader(ClassLoader)` | delete the call | It only printed the class-loader chain to `System.out`. | none |
| `DefaultEntityQueryParser.init(map)` on a parser that the same method creates with `new DefaultEntityQueryParser(repository, userManager, groupManager)`, where `map` is a local `HashMap` of that method that nothing else reads and that gets exactly the keys `"userManager"`, `"groupManager"` and `"repository"` (or the `Configuration` constants `USERMANAGER`, `GROUPMANAGER`, `REPOSITORY`), each with the value passed to the constructor for it (the same variable, parameter or field, not assigned in between) | Delete the `init` call, the map and its `put` calls. Then, in the `try` around the call, delete each catch clause (or multi-catch alternative) that nothing left in the body can throw, and a `try` left with nothing to catch, as step 2 of [RepositoryAccessor to injected components](#repositoryaccessor-to-injected-components) says; quote the deleted lines. Delete a `ConfigurationException` clause (or multi-catch alternative) of that `try` also when the body still calls something that declares `EntityException`, unless the body still calls an app method of the given modules that declares `ConfigurationException` (then the `ConfigurationException` row applies to it), or still reaches, directly or through app methods of the given modules, a site that names `com.atlassian.user.configuration` or the OSUser implementation and that another row leaves `unchanged`, such as a configuration loader or a `new ConfigurationException` (then leave the clause as it is). The map, its `put` calls, the `Configuration` constants they use and the deleted catch clauses are part of this site: their Hits rows take its kind, and they have no row of their own in the other tables | On Confluence 11.0.0, the skill's own tests saw `init` fail with `NoClassDefFoundError: com/opensymphony/util/TextUtils` (the same jar passed on 10.2.15): `init` calls atlassian-user's `InitializationCheck`, which needs OpenSymphony `oscore`, and the 11.0.0 webapp does not ship it. On 11.1.0 the unchanged call worked in those tests: its atlassian-user no longer calls OpenSymphony there, so the deletion is needed for 11.0.0 only and keeps the same result on 11.1.0. In atlassian-user 3.0.3 the three-argument constructor (its only one) sets every field that `init` sets, and `init` threw `ConfigurationException` only for a missing key, so with all three keys the deleted clause never ran. Only atlassian-user's configuration loaders and `init` throw `ConfigurationException` (atlassian-user 3.0.3), so with `init` gone, and no such site left in the `try`, a clause around other calls never ran either. The skill's own tests ran the deletion on Confluence 10.2.15, 11.0.0 and 11.1.0; this app's call was not run. | none |
| `catch (ConfigurationException e)` around a call of an app method of the given modules that declares it, when no later clause of its `try` catches `EntityException` or a subclass of it; `throws ConfigurationException` in the app's own methods | `com.atlassian.user.EntityException` in its place | `ConfigurationException` extends `EntityException`, so this compiles. The catch now also catches other `EntityException`s from the same `try`. | none |
| `catch (InvalidPasswordException e)` (or a multi-catch alternative) whose `try` calls `alterPassword` of `UserAccessor` or `com.atlassian.user.UserManager`, or `createUser` of `com.atlassian.user.UserManager`, directly or through app methods of the given modules that pass the exception on (each declares `EntityException`, `Exception` or `Throwable`, not `InvalidPasswordException`). No app method the `try` reaches constructs an `InvalidPasswordException` or an app subclass of it (a clause whose `try` reaches one goes to step 3 of the [unit](#invalidpasswordexception-in-app-code), which applies this row's action as well), and no main-code class of the given modules implements `UserAccessor` or `UserManager` | Leave the call. Delete the clause (from a multi-catch, only that alternative) and move its body (from a multi-catch, a copy) into the first later clause that catches `EntityException`, `Exception` or `Throwable`: `if (v.getCause() instanceof com.atlassian.crowd.exception.InvalidCredentialException) { <moved body> } else { <old body of that clause> }`, where `v` is that clause's variable (rename the moved body's variable to it; for `Exception` or `Throwable`, also test `v instanceof EntityException` and cast where the moved body needs that type). With no such clause, add `catch (EntityException e) { if (<same test on e>) { <moved body> } else { throw e; } }` as the last clause. | In the Confluence source of both versions, only `UserManager.createUser` and `UserManager.alterPassword` throw `InvalidPasswordException`, always wrapping the Crowd `InvalidCredentialException`, and `UserAccessor.alterPassword` passes it on unchanged; in the skill's own tests, a blank password through `UserAccessor.alterPassword` gave it on both versions. `com.atlassian.crowd.exception` is exported on both versions and on the compile classpath through the `confluence` dependency. A test whose mock throws it needs the cause: `new InvalidPasswordException(message, new InvalidCredentialException(message))`. | none |
| An app class that extends `InvalidPasswordException`; `new InvalidPasswordException(...)`; `instanceof`, a cast, a class literal, a declared type or a `throws` clause naming `InvalidPasswordException`; a catch of it whose `try` reaches a construction of such an app class; an app `ExceptionMapper` of it; every site naming `EntityAuthenticationException` that Authenticator step 3 does not delete | [InvalidPasswordException in app code](#invalidpasswordexception-in-app-code) | The app class (or the stand-in that the app now throws in place of the removed type) is a checked `EntityException` and no longer the removed type. Step 1 checked that no overriding or implementing method, no type argument of an outside type (other than the app's own exception mapper) and no exported package passes it out of the given modules (not methods a framework calls by annotation, or lambdas). Code that reads the exception's class or class name now gets the app class. With a mapper, list every wrapped call (step 8). The type tests and the wrap of step 8 take an `EntityException` whose cause is an `InvalidCredentialException` as the rejection: in the Confluence source of both versions, the product puts that exception directly inside an `EntityException` only as an `InvalidPasswordException`, and step 1 checked that the app does not either. A test or stub that throws `InvalidPasswordException` without that cause now takes the other branch. Quote the old lines. | none |
| `Authenticator` injected into a component and its `authenticate(user, password)` and `getRepository()` calls | [Authenticator to UserAccessor](#authenticator-to-useraccessor) | Both versions delegate `UserAccessor.authenticate` to the same authenticator the app used. In the source of both versions, that authenticator's `getRepository()` and `UserManager.getIdentifier()` return the same `repositoryIdentifier` bean. Deleting the catch clauses changes no behaviour (step 3 below). The call runs inside the transaction of `UserAccessor`; no difference is expected, but no test on a running product confirms it. | none |
| An app class or interface that implements or extends `Authenticator`, and every site of the given modules that names `Authenticator` | [App classes that implement Authenticator](#app-classes-that-implement-authenticator) | `AppAuthenticator` declares the same two methods as `Authenticator`, and `ProductAuthenticator` answers them with `UserAccessor.authenticate` and `UserManager.getIdentifier()`, which give the product authenticator's results on both versions. The skill's own tests ran this unit's calls on Confluence 10.2.15 and 11.0.0, with lock data that an app stored under the repository key on 10.2.15 found on 11.0.0; this app's sites were not run. Quote the old lines. | none |
| `RepositoryAccessor` or the `repositoryAccessor` bean looked up in the product's container (step 1 there) by a class that Spring constructs, and the getter calls on it. In any other class (static methods of a utility class, a class created with `new`) every site is `unchanged`; never replace the lookup with another bean's lookup | [RepositoryAccessor to injected components](#repositoryaccessor-to-injected-components) | For the injection: Confluence 11.0.0 and 11.1.0 define no `repositoryAccessor` bean. For a getter call: the note of its row in step 3 there. Quote the old lines. | none |
| A `DefaultRepositoryAccessor` that app code or the plugin's Spring XML creates and fills, and every class that receives it | [App-built DefaultRepositoryAccessor](#app-built-defaultrepositoryaccessor) | Each getter returned what its setter got, so each receiver now gets that bean itself. The skill's own tests ran this unit with a `FactoryBean` on Confluence 10.2.15 and 11.0.0, not the `@Bean` method or Spring XML `<bean>` forms; this app's sites were not run. Quote the old lines. | none |

### Authenticator to UserAccessor

`com.atlassian.confluence.user.UserAccessor.authenticate(String, String)` returns `boolean` and declares no checked
exception on both versions. Both versions delegate it to the same authenticator the app used.

1. Injection. When an app class or interface of the given modules implements or extends `Authenticator`, every
   `Authenticator` site of the given modules belongs to
   [App classes that implement Authenticator](#app-classes-that-implement-authenticator), not to this section.
   Otherwise, where `Authenticator` comes in through `@ComponentImport` (constructor, `@Inject` or `@Autowired`
   injection) or `<osgi:reference interface="...Authenticator">` in Spring XML, inject
   `com.atlassian.confluence.user.UserAccessor` instead into each class of the unit that calls `authenticate`, and
   `com.atlassian.user.UserManager` into each that calls `getRepository()` (both into one that calls both); reuse one
   the class already has, and keep one bean per type. An `<osgi:reference>` of `Authenticator` takes `UserAccessor`
   when a class of the unit calls `authenticate` on what it provides, otherwise `UserManager`; a class that also needs
   the other type gets it injected the way the class gets its other product components. Delete a `@Qualifier` or `@Named` on the replaced parameter or field that
   names the old import's value; when other code or XML of the given modules names that value too, the unit is
   `unchanged` ("Authenticator unit not migrated: <value> is also named at <file:line>"). Where it comes in through a
   `<component-import>` in `atlassian-plugin.xml`, the unit is `unchanged` ("Authenticator unit not migrated: imported
   through <component-import>"), unless the second bullet below says that element makes no bean.

   One bean per type. In the skill's own runs, on 10.2.15 as on 11.0.0, a plugin whose Spring context held two
   `UserAccessor` beans under different names (an `<osgi:reference>` beside a Spring Scanner `@ComponentImport`) was
   DISABLED: constructor injection by type found two beans. So make every `@ComponentImport` edit of the run first,
   then the Spring XML edits. Before each edit that adds, rewrites or deletes an import of a product type, find every
   provider of that type in the main code and resources of the given modules as they are at that point, with the
   imports this run already added: a `@ComponentImport` of it on any class (in the jar built at Detect step 1,
   `META-INF/plugin-components/imports` lists one line per type and name as they were before the run), and an
   `<osgi:reference>` or `<bean>` of it in any Spring XML. Its bean name is the `@ComponentImport` value, else the
   type's simple name with a lower-case first letter (`userAccessor`); the `id` of an `<osgi:reference>` or `<bean>`.
   The scanner gives a value-less import its type's full class name instead when an import line that sorts before it
   already holds the short name: with value-less imports of `com.atlassian.user.UserManager` and SAL's
   `com.atlassian.sal.api.user.UserManager`, the SAL bean is `userManager` and the other is
   `com.atlassian.user.UserManager`.
   - The unit is `unchanged` ("bean name <name> is taken by <type>") when the name it would point at or add is also
     held by a bean of another type in the plugin, or is the short name of a value-less `@ComponentImport` of another
     type with the same simple name.
   - The unit is `unchanged` ("<type> comes in through <component-import>") when a `<component-import>` in
     `atlassian-plugin.xml` imports the type and the jar built at Detect step 1 has no `Atlassian-Plugin-Key`
     manifest header. This skill does not rely on such an element: on 10.2.15 whether one makes a bean depends on the
     plugin's manifest, and on 11.0.0 it is not checked. With that header the element makes no bean: it is no
     provider, it gets nothing to any class, and [Build files and descriptors](#build-files-and-descriptors) says what
     to do with it.
   - Spring XML element: when a provider exists, delete the element and point everything that named it (`ref`,
     `<constructor-arg ref>`, `<property ref>`, `depends-on`, `<alias name>`, and a `@Qualifier`, `@Named`,
     `@Resource(name = ...)` or `getBean` name) at the provider's bean name; a `getBean` that reads the element's id
     through an `<alias>` keeps its name, and the `<alias name>` is pointed at the provider. Change the interface in
     place only when there is no provider of the type.
   - `@ComponentImport`: where the component lacks a type that this step injects, add a `@ComponentImport` of it in
     place of the `Authenticator`, with the same value as the module's other `@ComponentImport` of the type if they
     have one (the scanner makes one bean per type and value). When a provider of the type is a Spring XML element,
     the unit is `unchanged` ("Authenticator unit not migrated: <type> already comes in through <element>").

   The injection point and every class that receives its
   `Authenticator` (also through another constructor) are one unit: rewrite it only when all of those classes are
   rewritten in this run; otherwise the whole unit is `unchanged` ("consumer not migrated"). A lookup in the
   plugin's own Spring context (`getBean` of a `BeanFactory` or `ApplicationContext`) whose name, after the name trace
   of [SKILL.md](../SKILL.md#detect) Detect step 2 and any `<alias>` elements, is the bean name of the injection point
   is such a class: its type argument or cast becomes the type the injection point now takes, and its name is handled
   as the Spring XML element bullet above says. **Not part of this unit:** any other way of getting an `Authenticator` (a lookup in the product's container such as
   `ContainerManager.getComponent("authenticator", ...)`, a
   lookup whose name the trace does not resolve, `new DefaultAuthenticator(...)`) is `unchanged`.
2. Calls. `authenticator.authenticate(u, p)` becomes `userAccessor.authenticate(u, p)`, and
   `authenticator.getRepository()` becomes `userManager.getIdentifier()` on the injected
   `com.atlassian.user.UserManager`; never `getRepository(entity)`, which returns null for a user that the repository
   does not hold. A read of the removed field that is not a call (for example
   `authenticator != null`) reads the reused `UserAccessor` instead; it belongs to that component's review item and
   is not a hit or item of its own.
3. Catch clauses of every `try` around a rewritten call. Delete the clauses (or multi-catch alternatives) for
   `EntityAuthenticationException` and `InvalidPasswordException` (when the `try` also makes a call that the
   `catch (InvalidPasswordException e)` row above covers, apply that row to this clause instead; when it reaches app
   code that constructs `InvalidPasswordException` or an app subclass of it, apply step 3 of
   [InvalidPasswordException in app code](#invalidpasswordexception-in-app-code) instead; when it reaches app code
   that constructs `EntityAuthenticationException` or an app subclass of it, keep the clause: it is a site of that
   section's step 9). Delete a `catch (EntityException e)` clause too,
   unless another call in the same `try` body still declares `EntityException` or a subtype; `javac` rejects a catch
   of a checked exception that the body cannot throw. If a `try` without resources is left with no catch and no
   `finally`, replace it with its body. Do not move a deleted catch body to the `false` branch: it never ran, because
   the product authenticator never throws `EntityException` on 10.2.15, 11.0.0 or 11.1.0. It returns false for a wrong
   password and an unknown user (observed on 10.2.15 and 11.0.0) and for an inactive or expired user; a directory failure
   is an unchecked Crowd `OperationFailedException`, which neither the old catch nor `UserAccessor` handles (both from
   the product source). Put the deleted lines in the review item, and keep this split there: which results were
   observed on both versions and which come from the product source.
4. Leave `throws EntityException` on the app's own methods as it is.

### App classes that implement Authenticator

`Authenticator` declares only `authenticate(String, String) throws EntityException` and `getRepository()`. In the source
of both versions, the product's `authenticator` bean and the delegate of its `userManager` bean are built with the same
`repositoryIdentifier` bean (key `embeddedCrowd`), and `UserManager.getIdentifier()` returns it.

1. The unit: every main-code and test site of the given modules that names `Authenticator` (the uses an import stands
   for, `implements` and `extends`, declared types, type arguments, casts, class literals) and every descriptor or
   Spring XML entry that names it, when an app class or interface of the given modules implements or extends it (an
   anonymous class too). Rewrite it only when all of these hold; otherwise every site of the unit is `unchanged`
   ("Authenticator unit not migrated: <the condition that failed>"):
   - every site is in a Java source, a descriptor or Spring XML of the given modules, outside a protected path, and no
     string names the type (a literal, or a value that the name trace resolved);
   - no package that the `Export-Package` header of the jar built at Detect step 1 names holds a site;
   - no object of the unit leaves the given modules: no `<osgi:service>` or `@ExportAsService` publishes one, no
     method that implements or overrides a method of an outside type other than `Authenticator` takes or returns one,
     no site passes one to an outside method or constructor whose parameter is declared as `Authenticator` or another
     type of a removed package (such as `DefaultRepositoryAccessor.setAuthenticator`), except in code that
     [App-built DefaultRepositoryAccessor](#app-built-defaultrepositoryaccessor) deletes in this run, and no call
     registers one as an OSGi service. A parameter declared `Object` or a type variable does not count
     (`Objects.requireNonNull`, Mockito `mock`, `when` and `verify`, JUnit asserts, a logger);
   - every `Authenticator` that comes into the unit from outside it is the product's, through `@ComponentImport` or an
     `<osgi:reference>` (step 3), or a `<component-import>` that makes no bean; not a lookup in the product's container,
     a `getAuthenticator()` of the product's `RepositoryAccessor`, `DefaultAuthenticator` or another library's class.
2. Add two types once, to a module that every module with a site holds or depends on (with none, the unit is
   `unchanged`: "Authenticator unit not migrated: no module that every module with a site holds or depends on"), in
   the package of a class there that implements `Authenticator`. Call them `AppAuthenticator` and
   `ProductAuthenticator`, or take other unused names; give them that package's `package` line, and list them under
   "Helpers added":

   ```java
   public interface AppAuthenticator {
       boolean authenticate(String username, String password) throws com.atlassian.user.EntityException;
       com.atlassian.user.repository.RepositoryIdentifier getRepository();
   }
   ```

   ```java
   public class ProductAuthenticator implements AppAuthenticator {
       private final com.atlassian.confluence.user.UserAccessor userAccessor;
       private final com.atlassian.user.UserManager userManager;
       public ProductAuthenticator(com.atlassian.confluence.user.UserAccessor userAccessor,
                                   com.atlassian.user.UserManager userManager) {
           this.userAccessor = userAccessor;
           this.userManager = userManager;
       }
       public boolean authenticate(String username, String password) {
           return userAccessor.authenticate(username, password);
       }
       public com.atlassian.user.repository.RepositoryIdentifier getRepository() {
           return userManager.getIdentifier();
       }
   }
   ```

3. At every site, write the copy's name in place of `Authenticator`: change the import (delete it in the copy's own
   package; a wildcard import of the removed package gets an import of the copy), a fully qualified name, `implements`
   and `extends`, declared types, type arguments, casts and class literals (also in `getBean(name, Authenticator.class)`
   and in a test's mock). Keep `@Override`, `throws` clauses and every catch clause: the copy declares the same methods
   and `throws`. Change nothing else, except where the product's `Authenticator` comes in:
   - an `<osgi:reference>` of `Authenticator` becomes
     `<bean id="<its id>" class="<package of the copy>.ProductAuthenticator">` with
     `<constructor-arg ref="<UserAccessor bean>"/>` and `<constructor-arg ref="<UserManager bean>"/>`: the bean names
     of the providers of `com.atlassian.confluence.user.UserAccessor` and `com.atlassian.user.UserManager`, found,
     named and added as "One bean per type" in step 1 of [Authenticator to UserAccessor](#authenticator-to-useraccessor)
     says, with its stops. Every `ref`, `<alias>` and `getBean` that named the old id keeps it;
   - a `@ComponentImport` of `Authenticator` on a constructor parameter of a scanner class (on a field, the unit is
     `unchanged`: "Authenticator unit not migrated: field injection of Authenticator"): replace it with
     `@ComponentImport` parameters of those two types (reuse ones the class has; values and stops as "One bean per type"
     says), assign `new ProductAuthenticator(<the UserAccessor>, <the UserManager>)` where the old one was assigned, and
     delete a `@Qualifier` or `@Named` on it that names the old import's value. When other code or XML of the given
     modules names that value too, the unit is `unchanged` ("Authenticator unit not migrated: <value> is also named at
     <file:line>");
   - a `<component-import>` of `Authenticator` that makes no bean is deleted as
     [Build files and descriptors](#build-files-and-descriptors) says.

   In each `try` around a call of `authenticate` on the copy, a clause for `EntityAuthenticationException` or
   `InvalidPasswordException` is handled as step 3 of [Authenticator to UserAccessor](#authenticator-to-useraccessor)
   says for a rewritten call; a `catch (EntityException e)` stays. Tests change by the same steps.
4. Report one review row per file of the unit with its sites; a descriptor entry is a row of the build-files table.

### App-built DefaultRepositoryAccessor

In atlassian-user 3.0.3, `DefaultRepositoryAccessor` only keeps what each setter got and returns it from the matching
getter (`setRepository` for `getIdentifier()`), or null when that setter was not called.

1. The unit, per accessor: the code that creates it (`new DefaultRepositoryAccessor()` in app code, also in a
   `FactoryBean` or a `@Bean` method, or a `<bean class="com.atlassian.user.configuration.DefaultRepositoryAccessor">`
   in the plugin's Spring XML) with its setter calls or `<property>` elements, the bean definition or field that holds
   it, and every class that receives it (by type, `@Qualifier`, `ref`, a `getBean` name or that field), with every
   getter call on it. Rewrite it only when all of these hold; otherwise every site of the unit is `unchanged`
   ("RepositoryAccessor unit not migrated: <the condition that failed>"):
   - every receiver is a main-code class of the given modules that Spring constructs, as step 1 of
     [RepositoryAccessor to injected components](#repositoryaccessor-to-injected-components) says, or the class that
     creates the accessor, and no package that the `Export-Package` header of the jar built at Detect step 1 names
     holds one;
   - no receiver passes the accessor on, except to another receiver;
   - each setter's argument other than `setRepository`'s is a bean of the plugin's Spring context (a `ref`, or a
     constructor parameter or field that a `ref`, an `<osgi:reference>` or a `@ComponentImport` filled);
     `setRepository`'s argument counts only through the `getIdentifier()` bullet of step 2;
   - no `setPropertySetFactory` or `setPasswordEncryptor` call or `<property>` fills the accessor, and no receiver
     calls `getPropertySetFactory()` or `getPasswordEncryptor()` (when this stops the unit, a `getPropertySetFactory()`
     call of it is `propertyset`);
   - each getter call has a new call in step 2.
2. In each receiver, replace the parameter or field that held the accessor with one for each bean that its getter
   calls need, and each call as follows:
   - `getUserManager()`, `getGroupManager()`, `getAuthenticator()`, `getEntityQueryParser()`: the bean given to the
     matching setter, with the rest of the call chain kept. When that bean is the product's `Authenticator` (through
     `@ComponentImport` or an `<osgi:reference>`, in a module that [App classes that implement
     Authenticator](#app-classes-that-implement-authenticator) does not cover), `getAuthenticator().authenticate(u, p)`
     becomes `userAccessor.authenticate(u, p)`, as its row in step 3 of
     [RepositoryAccessor to injected components](#repositoryaccessor-to-injected-components) says, and
     `getAuthenticator().getRepository()` becomes `getIdentifier()` of the injected `com.atlassian.user.UserManager`;
     any other use of that `getAuthenticator()` matches no step;
   - `getIdentifier()`: when `setRepository` got the product's identifier, as the `getIdentifier()` row in that step 3
     says; when it got a bean of the plugin's Spring context (for example a
     `<bean class="com.atlassian.user.repository.DefaultRepositoryIdentifier">` of the app), that bean, typed as
     `com.atlassian.user.repository.RepositoryIdentifier`, as for the getters above; otherwise (no `setRepository`, or
     another value) it matches no step;
   - any other getter matches no step.

   Inject each bean the way the receiver gets its other beans: in Spring XML, a `ref` to the bean's name; in a scanner
   class, a constructor parameter with `@ComponentImport` (with the module's value, as "One bean per type" says) for a
   product bean that a `@ComponentImport` provides, and with `@Qualifier("<bean name>")` and no `@ComponentImport` for
   a bean of the plugin's Spring XML. Reuse a parameter or field that the receiver already has for the same bean.
3. Delete the code that created the accessor (the `FactoryBean` class, the `@Bean` method, the `<bean>` element) and
   the bean definition that held it, once nothing names them; quote the deleted lines in the review row. Deleted code
   counts as rewritten for the other units whose sites it held. Report one review row per receiver and one for the
   deleted code.

### RepositoryAccessor to injected components

In the Confluence 10.2.15 source the product's only `RepositoryAccessor` is the `repositoryAccessor` bean, which is not
marked available to plugins. Its getters return the beans `userManager`, `groupManager`, `authenticator`,
`propertySetFactory` and `entityQueryParser`. Confluence 11.0.0 and 11.1.0 have no `repositoryAccessor` bean, so no
lookup of it finds one: `ContainerManager.getComponent` by that name throws `ComponentNotFoundException` (observed on
both), whatever type
the code asks for. The bean name is a use even where no class of a removed package is named.

1. The unit, per main-code class of the given modules: every lookup in the product's container by which the class
   gets the bean, and every getter call on what it got. The 10.2.15 source does not mark the bean available to
   plugins, so these are the only lookups that this skill takes to have reached it:
   - by name, where the name is the literal `"repositoryAccessor"`, a constant that holds it, or a value that the name
     trace of [SKILL.md](../SKILL.md#detect) Detect step 2 resolves to it, whatever the type argument or cast:
     `ContainerManager.getComponent(name)` or `getComponent(name, type)`,
     `ContainerManager.getInstance().getContainerContext().getComponent(name)`, `new LazyComponentReference(name)`,
     SAL `ComponentLocator.getComponent(type, name)`;
   - by type: SAL `ComponentLocator.getComponent(RepositoryAccessor.class)`;
   - by reflection: a class load whose name resolves to `com.atlassian.user.configuration.RepositoryAccessor`, or the
     class of what one of the lookups above returned (`getClass()`), with a method lookup (`getMethod`,
     `getDeclaredMethod`, `MethodHandles.Lookup.findVirtual`) and call whose method name resolves to a getter in step
     3: that call is a call of that getter. The chain (class load, bean lookup, method lookup and call) is one site;
     the `ClassLoaderUtils` rows do not apply to a load that it deletes.

   A constant, field initialiser or returned value, in any file, that holds a name of such a lookup or chain and that
   no other code of the given modules uses is part of that site: its Hits row takes the site's kind, and it has no row
   of its own in the other tables (the site's row names it). One that other code uses too is classified by itself.

   Any other way of getting a `RepositoryAccessor` or the bean is not part of the unit and is `unchanged` (its row
   under "Unchanged" below): `@ComponentImport`, `@Autowired`, `@Inject` or `@Resource` of `RepositoryAccessor`,
   `<component-import>` (except one that [Build files and descriptors](#build-files-and-descriptors) deletes) or
   `<osgi:reference>` of it, Spring `getBean`, `@Qualifier`, `@Named` or `@Resource(name = ...)`
   with the bean's name, a descriptor or Spring XML element that names the bean, and an app class that implements
   `RepositoryAccessor`. A `DefaultRepositoryAccessor` that the app creates is
   [its own unit](#app-built-defaultrepositoryaccessor).

   Rewrite a class's unit only when Spring constructs the class (spring-scanner `@Component` or `@Named`, a
   `<component>` element, or a bean in the plugin's Spring XML), the module already imports product components in one
   of the ways of step 2, and every getter call of the unit has a new call in step 3. Otherwise every site of that
   class's unit is `unchanged` ("RepositoryAccessor unit not migrated: <the condition that failed>"), except a
   `getPropertySetFactory()` call, which is `propertyset`.
2. Injection. Add what step 3 names as constructor parameters, the way the module already imports product
   components: `@ComponentImport` parameters (Atlassian Spring Scanner) or an `<osgi:reference>` in Spring XML;
   reuse one that the class already has. Keep one bean per type, as step 1 of
   [Authenticator to UserAccessor](#authenticator-to-useraccessor) defines providers, their names, the order of edits
   and the two `unchanged` cases for a taken name and a `<component-import>`: where the given modules already provide
   the type, use that provider (in Spring XML, a `ref` to its bean name; with `@ComponentImport`, the same value as
   its other `@ComponentImport`), and add an import only where they have none. For a scanner class, a provider in
   Spring XML makes the unit `unchanged` ("RepositoryAccessor unit not migrated: <type> already comes in through
   <element>"). With no
   constructor, add one, annotated as the module's other injected constructors are (for example `@Autowired`). Delete
   the lookup and what only it used: its field, a lazy getter, a name constant, the resource keys it read and the code
   that read them; delete a resource file left with no keys once no code names it. Then, in each `try` whose body lost
   code: delete a catch clause (or multi-catch alternative) of a checked exception other than `Exception` and
   `Throwable` that nothing left in the body can throw, that is, no call or `throw` left in it declares or throws that
   exception, a subclass or a superclass of it (`ReflectiveOperationException` and its subclasses from the class
   load, method lookup and call; `IOException` from the resource read); `javac` rejects a catch of a checked exception
   that the body cannot throw, and a `Class.forName` left in the body still needs the catch of
   `ReflectiveOperationException` around it. If a `try` is left with no resources, no catch and no `finally`, replace it with its
   body. Quote the deleted lines in the review row. Leave `throws` clauses as they are: `javac` accepts a declared
   exception that the method does not throw.
3. Getter calls:

   | Old call | New call | Review note |
   |---|---|---|
   | `getGroupManager()` | the injected `com.atlassian.user.GroupManager` | The getter returned the `groupManager` bean, which Confluence offers to apps as `GroupManager` on both versions: the same object. The skill's own tests ran this replacement on Confluence 10.2.15 and 11.0.0; this app's call was not run. |
   | `getUserManager()` | the injected `com.atlassian.user.UserManager` | The getter returned the `userManager` bean, which Confluence offers to apps as `UserManager` on both versions. The skill's own tests did not run this replacement. |
   | `getEntityQueryParser().findUsers(q)`, `.findGroups(q)` | `userAccessor.findUsers(q)`, `userAccessor.findGroups(q)`, with the injected `com.atlassian.confluence.user.UserAccessor` | On both versions `UserAccessor` passes the query to the same `entityQueryParser` bean and returns its result. The search now runs inside the transaction of `UserAccessor`; no difference is expected, but no test confirms it. The skill's own tests ran this replacement on Confluence 10.2.15 and 11.0.0; this app's call was not run. |
   | any other use of `getEntityQueryParser()`: the `QueryContext` forms, the parser kept or passed on | the injected `com.atlassian.user.search.query.EntityQueryParser` | The same `entityQueryParser` bean, offered to apps on both versions. Not `UserAccessor.findUsers(q, context)`: it ignores the context, where the parser returns null when the context does not hold its repository. The skill's own tests did not run this replacement. |
   | `getAuthenticator().authenticate(u, p)` | `userAccessor.authenticate(u, p)`; its catch clauses as step 3 of [Authenticator to UserAccessor](#authenticator-to-useraccessor) says | Both versions delegate `UserAccessor.authenticate` to the `authenticator` bean. The skill's own tests did not run it through `RepositoryAccessor`. |
   | `getIdentifier()`, when the identifier is the product's: the product's `repositoryAccessor` here; in an [app-built accessor](#app-built-defaultrepositoryaccessor), a `setRepository` argument that is `getIdentifier()` of the product's `UserManager`, or `getRepository()` of the product's `Authenticator`, of a `ProductAuthenticator`, or of an app `Authenticator` whose `getRepository()` only returns that of a delegate that is one of these | `getIdentifier()` of the injected `com.atlassian.user.UserManager`; never `getRepository(entity)`, which returns null for a user that the repository does not hold | In the source of both versions, `UserManager.getIdentifier()` returns the `repositoryIdentifier` bean that the product's `authenticator` (and, on 10.2.15, its `repositoryAccessor`) holds: the same object. The skill's own tests ran it on Confluence 10.2.15 and 11.0.0 (key `embeddedCrowd`), and lock data that an app stored under that key on 10.2.15 was found on 11.0.0; this app's call was not run. |
   | `getPropertySetFactory()`, a `getIdentifier()` that the row above does not cover (in an app-built accessor, step 2 there maps an identifier bean of the app), any other use of `getAuthenticator()`, a `RepositoryAccessor` passed to or returned from another class | none | The class's unit is left as it is (step 1). |

4. Tests change as the rule for hits in test sources says (a changed constructor, a mocked lookup).

### GenericCacheWrapper and CacheFactoryAware

`GenericCacheWrapper<K, V>` only delegates `getName`, `getKeys`, `get`, `put`, `remove` and `removeAll` to a
`com.atlassian.cache.Cache`, and `CacheFactoryAware` declares only `setCacheFactory(com.atlassian.cache.CacheFactory)`;
both versions export `com.atlassian.cache`. The Confluence source of both versions names neither type, and in
atlassian-user only the OSUser configuration loader calls `setCacheFactory`, on the OSUser providers it creates.

1. The unit, per type: every main-code and test site of the given modules that names it (the uses an import stands
   for, `extends` or `implements`, declared types, type arguments, `new`, `instanceof`, casts, class literals) and
   every descriptor or Spring XML entry that names it. Rewrite it only when all of these hold; otherwise every site of
   the unit is `unchanged` ("<type> unit not migrated: <the condition that failed>"):
   - every site is in a Java source, a descriptor or Spring XML of the given modules, outside a protected path, and no
     string names the type (a literal, or a value that the name trace resolved);
   - no package that the `Export-Package` header of the jar built at Detect step 1 names holds a site;
   - for `CacheFactoryAware`, no class that implements it implements an OSUser provider interface
     (`com.opensymphony.user.provider`).
2. Add the copy once, to a module that every module with a site holds or depends on (with none, the unit is
   `unchanged`: "<type> unit not migrated: no module that every module with a site holds or depends on"), in the package of a class there that names the type. Call the class `LegacyCacheWrapper` and keep the
   name `CacheFactoryAware` for the interface, or take another unused name; give it that package's `package` line, and
   list it under "Helpers added":

   ```java
   @SuppressWarnings({"unchecked", "rawtypes"})
   public class LegacyCacheWrapper<K, V> {
       private final com.atlassian.cache.Cache cache;
       public LegacyCacheWrapper(com.atlassian.cache.Cache cache) { this.cache = cache; }
       public String getName() { return cache.getName(); }
       public java.util.Collection<K> getKeys() { return cache.getKeys(); }
       public V get(K key) { return (V) cache.get(key); }
       public void put(K key, V value) { cache.put(key, value); }
       public void remove(K key) { cache.remove(key); }
       public void removeAll() { cache.removeAll(); }
   }
   ```

   ```java
   public interface CacheFactoryAware {
       void setCacheFactory(com.atlassian.cache.CacheFactory cacheFactory);
   }
   ```

3. At every site, write the copy's name in place of the removed type: change the import (delete it in the copy's own
   package; a wildcard import of the removed package gets an import of the copy) and a fully qualified name. In a
   descriptor entry, replace only the class name and keep the method name and parameter types:
   `<method>com.atlassian.user.util.GenericCacheWrapper#get(java.lang.Object)</method>` becomes
   `<method><package of the copy>.LegacyCacheWrapper#get(java.lang.Object)</method>`. Change nothing else.
4. Report one review row per file of the unit with its sites; a descriptor entry is a row of the build-files table,
   and a test site a row under "Changed".

### InvalidPasswordException in app code

In the Confluence source of both versions, the product catches `InvalidPasswordException` only around its own
`alterPassword` calls and tests for it nowhere else. In that source, `UserAccessor.createUser(User, Credential)` reports a refused
password as an unchecked `com.atlassian.core.exception.InfrastructureException` whose cause is the
`InvalidPasswordException`, so no catch of `InvalidPasswordException` received it there, only a test on the cause
chain; the test in step 4 finds it there too.

1. The unit. Every main-code and test site of the given modules that names `InvalidPasswordException`, with every
   app class that extends it (directly or through another app class) and every app exception mapper of it (step 8),
   is one unit; with a mapper, every call that step 8 wraps is a site of the unit too. Below, an app subclass is such
   an app class or the stand-in of step 2, and a construction of one includes a main-code
   `new InvalidPasswordException(...)`, which step 2 turns into one, and a call that step 8 wraps. A catch clause or
   alternative whose `try` reaches no construction of an app subclass, and that the `catch (InvalidPasswordException e)` row
   above or step 3 of [Authenticator to UserAccessor](#authenticator-to-useraccessor) handles, is not part of the
   unit, and neither is a test site that throws `InvalidPasswordException` only into such clauses: it changes as the
   rule for hits in test sources above says. Rewrite the unit only when all of these hold; otherwise every site of the unit is `unchanged`
   ("InvalidPasswordException unit not migrated: <the condition that failed>"):
   - no method that reaches a construction of an app subclass and declares the subclass or a supertype of it in
     `throws` implements or overrides a method of a type from outside the given modules, and the
     `Export-Package` header of the jar built at Detect step 1 names no package that holds such a method or subclass;
   - no type argument of a type from outside the given modules names `InvalidPasswordException` or an app subclass,
     and no method that implements or overrides a method of a type from outside the given modules has a parameter or
     return type that names one, except in an exception mapper that step 8 rewrites;
   - no main-code class implements `UserAccessor` or `com.atlassian.user.UserManager`;
   - main code puts no `com.atlassian.crowd.exception.InvalidCredentialException` directly inside an
     `EntityException` (of any class other than an app subclass), as a constructor argument or through `initCause`;
   - every main-code site of the unit matches one of steps 2 to 8 (a string literal, a Kotlin or Groovy source or a
     protected path does not).
2. Superclass and stand-in. When main code constructs `InvalidPasswordException` itself, or the unit has an
   exception mapper (step 8), add one class, the stand-in, to a module that every module with a site of the unit
   holds or depends on (with none, the unit matches no step), in the package of a class there that names
   `InvalidPasswordException` (with none there, of a class there that holds a call step 8 wraps). Call it
   `AppInvalidPasswordException` (or another unused name) and list it under "Helpers added":

   ```java
   public class AppInvalidPasswordException extends com.atlassian.user.EntityException {
       private static final long serialVersionUID = 1L;
       public AppInvalidPasswordException() { }
       public AppInvalidPasswordException(String message) { super(message); }
       public AppInvalidPasswordException(Throwable cause) { super(cause); }
       public AppInvalidPasswordException(String message, Throwable cause) { super(message, cause); }
   }
   ```

   `new InvalidPasswordException(<args>)` becomes `new <stand-in>(<args>)`, with the same message and cause.
   `extends InvalidPasswordException` becomes `extends <stand-in>` when the unit has one, otherwise
   `extends com.atlassian.user.EntityException`. Both declare the constructors `()`, `(String)`, `(Throwable)` and
   `(String, Throwable)`, each passing its arguments to the same `EntityException` constructor, and
   `InvalidPasswordException` declares nothing else, so the class compiles as it is. Every catch of
   `EntityException`, `Exception` or `Throwable` still catches it.
3. Catches. For each catch clause or multi-catch alternative of `InvalidPasswordException` whose `try` reaches a
   construction of an app subclass, name in its place the app subclasses the `try` can throw that no earlier clause
   of the same `try` catches (one alternative each, leaving out one that extends another). When the `try` also calls
   what the `catch (InvalidPasswordException e)` row above covers, apply that row's action as well; for a clause kept
   here, move a copy of its body, and the clause that receives it comes after this one. With no subclass left to
   name, that row's action alone handles the clause or alternative when the `try` calls what it covers; otherwise
   delete it (an earlier clause already catches every app subclass it could receive). Any other catch of
   `InvalidPasswordException` in the unit matches no step.
4. Type tests. Add one method to an app class of a module that holds or depends on every app subclass, and that
   every module with a type test holds or depends on (with no such module, the type tests match no step); list it
   under "Helpers added" in the report:
   `public static boolean isRejectedPassword(Throwable t) { return t instanceof <app subclass> || (t instanceof com.atlassian.user.EntityException && t.getCause() instanceof com.atlassian.crowd.exception.InvalidCredentialException); }`
   (one `t instanceof <app subclass> ||` term for each app subclass; with none, only the part in parentheses).
   - `x instanceof InvalidPasswordException` becomes `isRejectedPassword(x)`; for a pattern variable `v`, write
     `((EntityException) x)` for a use of `v` in the same expression, and declare `EntityException v =
     (EntityException) x;` where `v` was in scope: at the start of the branch, or after the statement for a negated
     test that leaves the method.
   - `InvalidPasswordException.class.isInstance(x)` becomes `isRejectedPassword(x)`, and
     `InvalidPasswordException.class.cast(x)` becomes `(EntityException) x`; as method references,
     `<that class>::isRejectedPassword` and `EntityException.class::cast`. Each tests `x` alone, as before.
   - A class literal `InvalidPasswordException.class` passed to an app method of the given modules that uses its
     `Class` argument only to find the first exception of that type in a cause chain: replace the call with that
     walk, `for (Throwable t = x; t != null; t = t.getCause())`, stopping at the first `t` for which
     `isRejectedPassword(t)` holds, typed `EntityException`. Any other use of the class literal matches no step.
   - A cast to `InvalidPasswordException` becomes a cast to `EntityException`.

   Not `t instanceof EntityException` alone, which also matches a duplicate user and other directory failures, and
   not `getCause()` of the outer exception alone: through `UserAccessor.createUser`, the `InvalidCredentialException`
   is one level deeper.
5. Declared types. A local variable, field, parameter, return type or type argument of `InvalidPasswordException`
   becomes `com.atlassian.user.EntityException`.
6. `throws InvalidPasswordException` on an app method becomes the app subclasses the method can throw; delete it
   when the method can throw none. A method that can throw the product's exception through that clause (it rethrows
   one that it caught or cast) matches no step.
7. Tests. A test site of the unit changes by the same steps, except for these. A mock or stub that throws
   `InvalidPasswordException` keeps it and gives it the cause, as the row above says, when the mocked method is a
   product method or its `throws` clause, after step 6, names `EntityException`, `Exception` or `Throwable`.
   Otherwise (an app method whose `throws` step 6 changed) it throws the first app subclass that clause names instead,
   with a constructor the subclass declares; when the clause names none, the test site matches no step, and the unit
   is `unchanged` as for a main-code site. An expected-exception
   class literal (`assertThrows`, `expected =`) for code that now throws an app subclass names that subclass. A test
   `new InvalidPasswordException(<args>)` that no mock or stub throws becomes `new <stand-in>(<args>)`; with no
   stand-in, only the product creates the exception, so the test keeps it and gives it the cause, as a mock does.
8. Exception mappers. An app class of the given modules whose `jakarta.ws.rs.ext.ExceptionMapper` type argument is
   `InvalidPasswordException` (in its `implements` clause, or through an app superclass or interface whose type
   argument fills it) is part of the unit. JAX-RS gives a thrown exception to the mapper of its nearest superclass, so
   that mapper received the app's own exception and the product's rejection. Keep both:
   - the type argument that fills `ExceptionMapper`'s `T`, and the parameter of `toResponse`, become the stand-in.
     So does a parameter or return type naming `InvalidPasswordException` in a method of the mapper class that
     overrides or implements an app method declared with the type variable that the stand-in now fills (step 5 gives
     the others `EntityException`). Never `EntityException` for the type argument: that mapper would then be the
     nearest one for every `EntityException` with no nearer mapper, and the app may already have one;
   - wrap every main-code call, in the given modules, of `alterPassword` of `UserAccessor` or
     `com.atlassian.user.UserManager`, or of `createUser` of `UserManager` (in the Confluence source of both versions,
     only these pass the product's rejection to an app as an `EntityException`), so that the rejection reaches the
     mapper as the stand-in, with the same message and cause:

     ```java
     try {
         <the statement that holds the call>
     } catch (com.atlassian.user.EntityException e) {
         if (e.getCause() instanceof com.atlassian.crowd.exception.InvalidCredentialException) {
             throw new <stand-in>(e.getMessage(), e.getCause());
         }
         throw e;
     }
     ```

     Declare a variable that the statement declares and later code uses before the `try`, with its type written out
     (not `var`; `com.atlassian.user.User` for `createUser`), and assign it inside. A wrapped call is a site of the
     unit and a construction of the stand-in (step 1), and no longer a call that the
     `catch (InvalidPasswordException e)` row covers. The calls are often in files with no hit, so, only when the unit has
     a mapper, find them in every given module with this search (write the `--exclude-dir` flags inline as shown,
     never in an unquoted shell variable, which zsh does not split), and keep the main-code calls whose receiver is a `UserAccessor` or a
     `UserManager` (not `UserAccessor.createUser`):

     ```bash
     grep -rnE --exclude-dir=node_modules --exclude-dir=.git --exclude-dir=.migration-state \
       --exclude-dir=.agents --exclude-dir=.claude --exclude-dir=.rovodev --exclude-dir=.rovo \
       --include='*.java' --include='*.kt' --include='*.groovy' \
       '(alterPassword|createUser)[[:space:]]*\(' . \
       | grep -vE '^(\./)?(target|build|out|bin)/'
     ```

     Each wrapped call is a Hits row (kind `guided`) and a row under "Applied with the recommended option (review)",
     and its file is a changed file, though the searches of Detect do not find it.

   A product rejection from code outside the given modules is not wrapped; say so in the review item. A mapper whose
   type argument is a type variable or a wildcard, and a handler that a framework picks by a class named elsewhere (a
   class literal in an annotation, a class name in a descriptor or configuration file), match no step.
9. `EntityAuthenticationException`. Its sites in the given modules that Authenticator step 3 does not delete, with
   every app class that extends it and every app exception mapper of it, are a unit of their own. Nothing in the
   Confluence source of either version names it, and in atlassian-user only `DefaultAuthenticator` and the OSUser
   authenticator throw it, so in that unit only app code creates it, unless the app still gets an `Authenticator`
   another way. Rewrite the unit when the conditions of step 1 hold for it (read `EntityAuthenticationException` for
   `InvalidPasswordException`; the `UserAccessor`, `UserManager` and `InvalidCredentialException` conditions do not
   apply) and no `Authenticator` site of the given modules is left `unchanged`; otherwise every site of the unit is
   `unchanged` ("EntityAuthenticationException unit not migrated: <the condition that failed>"). Add a stand-in for it
   as in step 2, named `AppEntityAuthenticationException`, and write the stand-in's name in place of
   `EntityAuthenticationException` at every site of the unit, tests included: constructions, `extends`, catches,
   type tests, casts, class literals, declared types, type arguments, the mapper of step 8 and `throws`. No call is
   wrapped for it.

## Unchanged: report with this note

| Removed API | Note for the report |
|---|---|
| `Base64Encoder.decode(byte[], int, byte, byte, byte, byte)` | Low-level decoder with no public equivalent; rewrite the caller to `java.util.Base64`. |
| `LDAPUtils`, `LDAPConfigurationBuilder`, `LDAPConnectionPoolUtils`, `RPCUtils` | No public replacement. |
| `com.atlassian.user.util.migration.*` | No public replacement. |
| A `GenericCacheWrapper` or `CacheFactoryAware` unit that a condition of its step 1 or 2 stops | Once the condition is met, add the app-local copy and name it at every site and descriptor entry in the same change, as [their unit](#genericcachewrapper-and-cachefactoryaware) says. |
| `DefaultEntityQueryParser.init(...)` that [its row](#guided-apply-the-recommended-option-and-list-it-for-review) does not cover (a parser or map from elsewhere, other keys or values, an app subclass, `super.init`, a method reference, a reflective call), with the catch clauses of its `try`; `PagerUtils.extractSearchResultName(...)` | Both call OpenSymphony `com.opensymphony.util.TextUtils` (atlassian-user 3.0.3), which the Confluence 11.0.0 webapp does not ship; the skill's own tests saw `init` fail there with `NoClassDefFoundError`. In Confluence 11.1.0 neither calls it (its atlassian-user 11.1.0, read from the class files). For `init`: create the parser with the three-argument constructor and the values `init` would read, and delete the call. For `extractSearchResultName`: write its few lines (atlassian-user 3.0.3 source) in app code, with `TextUtils.stringSet(dn)` written as `dn != null && !dn.isEmpty()` and the app's own logger in place of its log4j `Category`. |
| `com.atlassian.user.configuration.*` outside the `RepositoryAccessor` units and the `init` and `ConfigurationException` rows (`DelegationAccessor`, `Configuration`, the XML parsers, an app class that implements `RepositoryAccessor`) | No public replacement for the type. |
| A `RepositoryAccessor` or the `repositoryAccessor` bean got another way than step 1 of [its unit](#repositoryaccessor-to-injected-components) lists (by type or by name in the plugin's own Spring context, an OSGi import, a descriptor or Spring XML element) | The Confluence 10.2.15 source does not mark the `repositoryAccessor` bean available to plugins, so the skill does not take this site to have got it; find where its `RepositoryAccessor` comes from. If it is the product's bean, inject what each getter returned, as [its section](#repositoryaccessor-to-injected-components) says. |
| A `RepositoryAccessor` unit that its step 1 or 2 stops, or an [app-built accessor](#app-built-defaultrepositoryaccessor) unit that its step 1 stops | Once the failed condition is met, inject what each getter returned, as its section says; `getPropertySetFactory()` is for the separate PropertySet migration; `getIdentifier()` of the product's identifier becomes `UserManager.getIdentifier()`; for an identifier the app made, keep that identifier object and give it to each receiver itself, not through an accessor (`com.atlassian.user.repository` is exported on both versions). |
| An app class that extends or implements a removed class | No mechanical rewrite; move its callers to the replacement by hand. |
| An `Authenticator` unit that its step 1 stops | Once the failed condition is met, inject `UserAccessor` (and `com.atlassian.user.UserManager` where `getRepository()` is called) and rewrite the calls, as [its section](#authenticator-to-useraccessor) says. |
| An app `Authenticator` unit that its step 1, 2 or 3 stops; `DefaultAuthenticator`; an `Authenticator` looked up in the product's container or by a name that the trace did not resolve | `UserAccessor.authenticate` checks a password and `com.atlassian.user.UserManager.getIdentifier()` returns the product's repository identifier; for a stopped unit, apply [its section](#app-classes-that-implement-authenticator) once the failed condition is met. `getRepository()` of an `Authenticator` that is not the product's returns that object's own repository. |
| An `InvalidPasswordException` or `EntityAuthenticationException` unit that a condition of its step 1 or 9 stops | The removed type has no exported equivalent. A class of the app that extends `com.atlassian.user.EntityException` can take its place, as steps 2 to 9 of "InvalidPasswordException in app code" do, once the failed condition is met; change every site of the unit in the same change. Where the condition is about code outside the given modules (an overriding or implementing method, an outside type argument, an exported package), this skill did not read that code: check by hand what it catches, tests or maps before you change the unit. |
| A string literal naming a removed class | Reflection or a bean name; the source scan cannot rewrite it safely. |
| A Kotlin, Groovy or Velocity source | Apply the Java mapping by hand. |
| A removed package imported by a library class embedded in the jar | Upgrade or replace the library. |
| `com.atlassian.user.*` or `com.atlassian.user*` in `DynamicImport-Package` | Remove it once nothing loads a removed package by reflection. |

## Build files and descriptors

- A `<velocity-allowlist>` entry that names a class of a removed package (`<method>`, `<class>`) or a removed package
  (`<package>`). An entry that names `GenericCacheWrapper` or `CacheFactoryAware` is a site of
  [their unit](#genericcachewrapper-and-cachefactoryaware) and takes its kind. Any other such entry, and one of such a
  unit left `unchanged`, is `unchanged`:
  - `<method>`, such as `<method>com.atlassian.user.util.<class>#<method>(<parameter types>)</method>`: the product
    loads the entry's class through the app's own bundle, and in the skill's own tests, on 10.2.15 as on 11.0.0, it
    disabled the whole `<velocity-allowlist>` module when the bundle no longer imported that class's package
    ("Change this entry and the class it names in the same change"). The build computes the bundle's imports from its
    classes, not from the descriptor. So when no other class of the jar keeps naming that package (a main-code hit in
    it, in Java, Kotlin or Groovy and not made only by a string, that another rule leaves `unchanged` or
    `propertyset`, or an embedded library class, keeps it, and that row explains the import), every hit in the package is `unchanged` too, a literal `Import-Package` entry for it
    included ("<file:line> names this package; rewriting the package's uses can drop it from the bundle's imports").
  - `<class>`: in the velocity-allowlist code of both versions, the product reads `<class>` entries only from an app
    whose vendor name starts with "Atlassian"; for such an app, treat it as a `<method>` entry. For any other app it
    skips them, so the entry loads no class and freezes no other hit ("In the velocity-allowlist code of both versions,
    `<class>` entries are read only from an app whose vendor name starts with "Atlassian" (read from the code, not
    run); remove this entry, or name the class that replaced it.").
  - `<package>`: in that code, a `<package>` entry loads no class and allows only classes of the app's own bundle, so
    an entry that names a removed package allows no class of it and freezes no other hit ("In the velocity-allowlist
    code of both versions, a `<package>` entry allows only classes of the app's own bundle (read from the code, not
    run); remove this entry.").

  The searches do not follow objects into templates: a template that reaches a rewritten object through its context,
  with no entry that names its class, is not found.
- A literal `Import-Package` or `DynamicImport-Package` entry that names a removed package (for example
  `com.atlassian.user.util;resolution:=optional`): remove the entry (`mechanical`) when no `unchanged` or
  `propertyset` hit in that package is left. Otherwise keep it and report it (`unchanged`, unless rule 2 applies):
  removing it while a class still uses the package turns the optional import into a mandatory one, and Confluence 11
  then refuses to start the whole plugin. The
  build keeps a literal entry even when no class uses the package, so the code edits alone do not remove it.
- A wildcard such as `com.atlassian.user.*` in `Import-Package`: leave it. Its row is `not a use` while the built
  manifest (Detect step 3, then `manifest-after.txt`) shows no removed package, otherwise `unchanged`, with the
  packages that step 6 of [migration.md](migration.md) traced to other rows; it explains none by itself. A bare `*`
  (the bnd default) names no atlassian-user package: it is not an entry of the report's build-files table (with no
  other entry, that table is "None.").
- A `<component-import>` in `atlassian-plugin.xml` whose `interface` is a class of a removed package, when the jar built
  at Detect step 1 has an `Atlassian-Plugin-Key` manifest header: delete the element (`mechanical`; "With that header
  the 10.2.15 plugin system does not transform the plugin and the element's module creates no bean, and 11.0.0 and
  11.1.0 have no `<component-import>` module type (read from the jars, not run)."). It is no provider and no way of getting the
  type for any unit. Without the header, the element is `unchanged` and stops the units that import its type. Leave
  a `skipManifestValidation` setting in the build as it is.
- Never add `DynamicImport-Package` or an optional import to make a removed package go away. With an optional entry
  the app is enabled on Confluence 11.0.0 and 11.1.0, and the first call into the package fails with `NoClassDefFoundError`.

## Gotchas

1. **Plugin keys that hide the failure.** The Confluence 11.0.0 and 11.1.0 plugin system treats an app as internal when its plugin
   key (or, without one, its bundle symbolic name) starts with `com.atlassian` or `com.riadalabs`, or is a bundled
   plugin key; such an app is not refused the hidden packages. This comes from the bundled plugin-system code and was
   not observed in a test. Migrate such an app anyway, never change its key, and add the plugin-key sentence of
   [outcome-template.md](outcome-template.md) under "Verification".
2. **Class names collide.** `FileUtils`, `Assert` and `ClassLoaderUtils` also exist in commons-io, Spring,
   atlassian-core and many apps. Match on the package.
3. **`copyFile` is not `Files.copy`.** `Files.copy` does not create missing parent directories and refuses an existing
   target without `REPLACE_EXISTING`; the old and the atlassian-core `copyFile` create the parents and overwrite.
4. **Charset.** `copyIntoTemporaryFile` and `getInputStreamTextContent` use the platform charset. The helpers keep
   `FileWriter`, which writes `?` for an unencodable character; `Files.writeString` throws instead.
