# Apply and verify the DAO migration

Load this after the scan found at least one `M` or `G` hit and the baseline build against Confluence 10.2.15 passed
(SKILL.md steps 1-4); step 2 reads only [Types](#types), [Exceptions](#exceptions) and the Wiring bullets on members
typed as the DAO and on a manager that a row's option adds, to classify. Work in the caller's module scope. Row IDs
refer to [mappings.md](mappings.md). Never commit or push.

## Apply in this order

1. Apply each row as SKILL.md step 2 classified and grouped it: `M` always; `G` with the row's recommended option; `R`
   never. Do not change protected paths; change tests only where tests already exist and the caller allows it (default:
   not allowed).
2. Change the wiring ([Wiring](#wiring)) for each DAO object whose uses step 2 left `M` or `G`; a class may keep the
   lookup of an `R` object beside a new manager.
3. Fix the types and exceptions the new calls need ([Types](#types), [Exceptions](#exceptions)). If a use turns out `R`
   only now (Types rule 4, an AD-2 catch that uses its exception), undo the edits on its DAO object, restore its lookup
   and report every use on it `R`.
4. Remove imports of removed types that no code in the file uses any more, then the `Import-Package` entries of W-5.
   Where the module lists its `Import-Package` entries with no `*` entry (with or without attributes), add an entry for
   each package that a new call, type or import of this run uses and no entry matches: the manager's package (for
   example `com.atlassian.confluence.labels`), `com.atlassian.confluence.util` for LD-3,
   `com.atlassian.confluence.api.model.pagination` for LD-5 form (2), and any other. bnd imports only the packages an
   entry matches and does not warn about the others. No list, or a `*` entry: nothing to add.
5. Verify ([Verify](#verify)), write the report ([Report](#report)) and reply ([Reply](#reply)).

## Wiring

Replace the DAO with the manager that W-1 names, in the way the module already gets host components. If the class
already injects that manager (a constructor parameter or a field), reuse it: point the migrated calls at it and delete
the DAO lookup, field or parameter instead of adding a second one (in Kotlin a second property of the same name does not
compile). One manager serves several DAOs (`pageDao` and `blogPostDao` both become `PageManager`).

- **Spring Scanner** (the module depends on `atlassian-spring-scanner-annotation`, classes use `@ComponentImport`): add
  a constructor parameter annotated with
  `@com.atlassian.plugin.spring.scanner.annotation.imports.ComponentImport`, assign it to a `private final` field, and
  delete the lookup. Keep the constructor's existing `@Inject` or `@Autowired`. In Kotlin, annotate the primary
  constructor parameter: `class Resource @Inject constructor(@ComponentImport private val spaceManager: SpaceManager)`.
- **`<component-import>` in `atlassian-plugin.xml`**: add `<component-import key="<managerBeanName>" interface="<manager
  FQN>"/>` unless one exists, then the constructor parameter. Also report that `<component-import>` belongs to the
  transformed-plugin path; the `transformerless-plugin-conversion` skill covers it.
- **W-2, W-3**: change the interface in the existing declaration and the parameter type.
- **Spring Java config** (`@Configuration` classes with `@Bean` methods): W-6. The manager reaches a class through the
  `@Bean` method that creates it: retype that method's parameter (or add one in place of a call of the DAO `@Bean`
  method or a lookup in its body) and the constructor or setter parameter it is passed to. A REST resource with an
  `@Inject` constructor gets a constructor parameter of the manager type, filled from the `@Bean` method that returns
  the manager (add one with `importOsgiService(<Manager>.class)` when none exists; run on both versions with an
  existing one). A `@Bean` method parameter that names the DAO bean with `@Qualifier` gets the qualifier W-6 gives.
- **Members typed as the DAO** that pass it on (a field assigned only from a parameter, also a `protected` one in a
  base class; a getter or interface method that returns such a field or another member, default methods included; a
  constructor, setter or `@Bean`-method parameter) belong to the DAO object. Retype each to the manager with every
  override, implementer and caller, then apply the rows to the calls made through it. This needs all of them in the
  scanned modules, a package the plugin does not export (the check in mappings.md W-1, static accessor) and, when test
  changes are not allowed, no test code that refers to the member (stop rule 4); otherwise the DAO object is `R`. A
  field, property or method that is assigned from a lookup or contains one is replaced as above; never keep a lookup and
  retype its result. In tests, where allowed, mock the manager instead and change each stub or `verify` to the call the
  migrated code now makes. Add a stub for each call it makes that the old code did not, such as the `getById(id)` or
  `getSpace(id)` that a CC-2, CC-3 or CC-5 option adds (return a mock object for each id the test expects to exist, and
  null for one it treats as unknown), and delete stubs of calls it no longer makes.
- **Static accessor** (W-1 `G`): inject the manager into each class that uses the accessor, replace each
  `Accessor.dao()` call (or `get(SpaceDao.class)`) with the injected manager, delete each field that stored
  `Accessor::dao` (or a lambda calling it) and replace each call through that field with the manager. A
  `private static final` field whose initialiser uses the accessor becomes a `private final` instance field set in the
  constructor from the injected manager (`this.findSpace = spaceManager::getSpace;`). Then delete the accessor and its
  cache, the map entries of the migrated DAOs, the helper and bean-name constants nothing else uses, and the class when
  nothing is left in it. A null check on the accessor's result can stay; it now tests the injected manager. A by-name
  accessor that a call for a non-DAO bean still uses stays, with its cache; delete only its DAO calls.
- **Helper created with `new`** (W-1 `G`): add a parameter of each manager to the helper's constructors that the `new`
  calls use, assign it to a `private final` field, point the migrated calls at it, and delete the lookups, the DAO
  fields and the private methods or lazy fields that filled them. Inject the same manager into each creating class as
  above (for a `new` in a lambda, anonymous class or local class, the class it is written in; reuse one it already has)
  and pass it at each `new`; a helper that creates another helper passes on its own field. A `new` that was a field
  initialiser moves into each constructor that does not call `this(..)`, as its first statement after `super(..)`
  (`this.writer = new GrantWriter(spacePermissionManager);`) with the constructor's manager parameter (the manager
  field is not yet set there), and the field stays `final`. The helper's constructor
  parameters get no `@Qualifier` (not a Spring injection point).
- **Base class with the lookup** (W-1 base-class case): in the base class, replace the bean-name and DAO-class
  constructor parameters with one parameter of the type variable (of the manager, when the base class casts to one DAO
  type); where the base class fixes the bean name itself, add to each of its constructors (a base class with none gets
  one) one parameter of each manager W-1 names for the beans it looks up. Assign each to a `private final` field, read
  that field where the lookup or its cache was read, and delete the lookup, the cache and the fields of the removed
  parameters (an accessor it called: as the static accessor bullet says). In each subclass, bind the type variable to
  the manager W-1 names for the bean it passed (`extends DaoSupport<SpaceManager>`), inject that manager (or each
  manager the base class now takes) as above and pass it to `super(..)` in place of the name and class, or as the new
  argument (a subclass with no constructor gets one). An anonymous subclass passes the creating class's manager in its
  `new` (`new DaoSupport<SpaceManager>(spaceManager) { .. }`); one written as a field initialiser moves into each
  constructor, as the helper bullet says; a test subclass (test changes allowed) passes a fake or
  `null` manager to `super(..)` and drops its override of the DAO getter. Members typed by the type variable (a getter,
  the parameter of a `Function<? super D, ..>`) now have the manager type: apply the rows to the calls made through
  them.
- **XML factory bean** (W-1 XML factory case): delete the `<bean>` and give each consumer the manager as above; never
  point the `<bean>` at the manager's bean name or type, which makes a second bean of that type.
- **A manager that a row's option adds** (CC-2's `spaceManager.getSpace(id)`, in CC-2, CC-3, CC-4 and CC-5): inject it
  as above, or reuse one the class has. Where the call is in code that is not injected (an enum constant, static code,
  a lambda written there, or a class the plugin creates with `new`), add a parameter of the manager to the app method
  or constructor that holds the call, and pass it at each call or `new` from the caller's injected manager (or an app
  component that holds it), under stop rule 4's conditions for a member typed as the DAO (every override, implementer
  and caller of that method or constructor in the scanned modules, a package the plugin does not export, and no test
  code that refers to it when test changes are not allowed); otherwise the use is `R`, with every use on its DAO
  object.
- **`ContentEntityManager`**: `PageManager`, `CommentManager` and `CustomContentManager` extend it, so when the plugin
  also imports one of them, a by-type match finds two beans and the plugin is `DISABLED` on both versions (run).
  Annotate every `ContentEntityManager` Spring injection point (a constructor, setter or `@Bean`-method parameter, or a
  field Spring fills; not a class a `@Bean` method creates with `new`) this run adds or retypes, and any existing unqualified one in
  a plugin that now imports one of those three (a parameter whose qualifier W-6 sets or keeps keeps that one), with
  `@org.springframework.beans.factory.annotation.Qualifier("contentEntityManager")`, and import it under that bean
  name: the default for `@ComponentImport`, `key="contentEntityManager"` for `<component-import>`, a `@Bean` method
  named `contentEntityManager` in Java config. Java config exception: when W-6 kept a qualified DAO `@Bean` method under
  its name and `@Qualifier`, every parameter or field that reaches that bean (one that keeps its W-6 qualifier, one
  that took the DAO by type, one that replaces a direct call of the method) gets that bean's `@Qualifier` value instead,
  and adds no `contentEntityManager` method; an existing unqualified one that did not reach that bean still gets
  `@Qualifier("contentEntityManager")` and the `contentEntityManager` method above. Run with Spring Scanner and with Java config on both versions (the
  kept-qualifier form on `@Bean` method parameters only); not run with `<component-import>`.

```java
// Before (10.2 only)
SpaceDao spaceDao = (SpaceDao) ContainerManager.getComponent("spaceDao");
long total = spaceDao.findPageTotal(space);

// After (10.2.15 and 11.1.0)
@Inject
public TotalResource(@ComponentImport SpaceManager spaceManager) { this.spaceManager = spaceManager; }
long total = spaceManager.findPageTotal(space);
```

## Types

When a replacement returns a different type (SD-2 `findPageTotal` `long` instead of `int`, CC-3 and PD-6
`getDescendantIds` `Collection`, CC-4 and PD-4 `PageResponse`, LD-5 form (1) `PartialList`, SD-4 raw `List`, LD-1 and
LD-4 `List<? extends Labelable>`), apply the first rule that fits:

1. `long` where the DAO returned `int` (SD-2): if the value goes into a local variable, an inferred type, a response
   body or a comparison, change only the local declaration. Anywhere else (an `int` field, parameter, or the return value
   of a method, also one other classes call) wrap the call in `Math.toIntExact(..)` and keep every signature. The DAO
   returned `int`, so values it could return still fit.
2. Other types: if the result goes into a local variable, an inferred type, or straight into a response body or a
   comparison, change only the local declaration, or convert as the row says (`.iterator()`, `.getResults()`,
   `.getList()`).
3. A raw `List` that Kotlin or the compiler rejects: cast to the element type the DAO returned
   (`as List<Space>`, `(List<Space>)`).
4. Otherwise, when the result after the row's conversion still has another type and is stored in a field, returned from
   a method other classes call, or serialised as an object, stop rule 4 applies: SKILL.md step 2 classifies the use `R`.
   Exception: CC-4 option (2) keeps the `PageResponse` and changes the app methods that carry it (stop rule 4).

In every case, when code changes a migrated call's result in place (`add`, `remove`, `removeIf`, `sort`, `set`,
`clear`, `Collections.sort`, `remove()` through its iterator), itself or in code it passes the result to, copy it at the
call: `new ArrayList<>(<result>)` (Kotlin `.toMutableList()`), after the row's conversion
(`new ArrayList<>(response.getResults())`, for an iterator `new ArrayList<>(..).iterator()`). The copy holds the same
elements in the same order. `PageResponse.getResults()` (CC-4, PD-4), `PartialList.getList()` (LD-5) and
`getCurrentContentForLabelAndSpace` (LD-4) return lists that cannot be changed on either version, and `removeIf` and
`sort` on `getResults()` threw `UnsupportedOperationException` on both, also for an empty result (run); other manager
results were not checked, so copy them too.

### LD-5 page form

Mappings LD-5 form (2): add this method to the class that made the call (it injects `LabelManager` as Wiring says) and
call it with the call's prefix and request. It asks for one row past the limit, as the DAO did, in calls of at most 50
rows, and builds the response the DAO built (imports `com.atlassian.confluence.api.model.pagination.LimitedRequest`,
`PageResponse`, `PageResponseImpl`, `java.util.ArrayList`, `java.util.List`):

```java
private PageResponse<Label> prefixPage(String prefix, LimitedRequest request) {
    int wanted = request.getLimit() + 1;
    List<Label> rows = new ArrayList<>();
    int offset = request.getStart();
    while (rows.size() < wanted) {
        int chunk = Math.min(50, wanted - rows.size());
        List<Label> part = labelManager.findGlobalLabelsByNamePrefix(offset, chunk, prefix).getList();
        rows.addAll(part);
        offset += part.size();
        if (part.size() < chunk) {
            break;
        }
    }
    return PageResponseImpl.filteredResponse(request, rows, null);
}
```

### CC-4 forms

Mappings CC-4. `response` is the manager's `PageResponse<CustomContentEntityObject>` for `request`; imports from
`com.atlassian.confluence.api.model.pagination` (`Cursor`, `CustomContentCursor`, `PageResponseImpl`) and `java.util`.

```java
// (1) and (2): the rows in the DAO's order (the manager sorts them by id ascending in both directions)
List<CustomContentEntityObject> rows = new ArrayList<>(response.getResults());
if (request.getCursor().isReverse()) {
    rows.sort(Comparator.comparingLong(CustomContentEntityObject::getId).reversed());
}
// (1): rows.iterator() where the code iterated the DAO's result.
// (2): response.hasMore() for the row-count test, no drop, and for the next cursor:
Cursor next = request.getCursor().isReverse() ? response.getPrevCursor() : response.getNextCursor();

// (3): one read for a job's whole scan of one space, from the cursor `from` the scan started at
List<CustomContentEntityObject> all = new ArrayList<>();
for (CustomContentEntityObject c : customContentManager.findAllInSpace(space)) {
    if (c.isLatestVersion() && keys.contains(c.getPluginModuleKey()) && (from == null || from.isEmpty()
            || (from.isReverse() ? c.getId() < from.getContentId() : c.getId() > from.getContentId()))) {
        all.add(c);
    }
}
all.sort(from != null && from.isReverse() ? Comparator.comparingLong(CustomContentEntityObject::getId).reversed()
        : Comparator.comparingLong(CustomContentEntityObject::getId));
```

In (3), `from` is the `CustomContentCursor` the scan's first page read used (`getContentId()` is on
`CustomContentCursor`, not on `Cursor`). Where the app starts the scan with null and its own code puts a start cursor
in its place (such as an empty cursor of the scan's order), use that cursor; the form's null test keeps a null that
still reaches it from throwing, and reads it as a forward scan from the first row.

In (2), build or pass on the next cursor on `hasMore()` alone: where the code built it only when there were more rows,
test `hasMore()`, and drop any test that the page holds rows (`!rows.isEmpty()`, `size() > 0`, a last-row lookup); a
page loop ends only when `hasMore()` is false, never on an empty page (when the manager keeps no row, its cursors come
from the rows the DAO returned). Where the code needs a `CustomContentCursor`, cast `next` (the manager builds it with
`CustomContentCursor.createCursor`). In (3), keep the read and the use of its rows inside the transaction callback
the page reads ran in. A space that CC-2 loads as null gives no rows: in (2) return
`PageResponseImpl.empty(false, request)`, in (3) an empty list. A test fake that implemented a method (2) retyped (test changes allowed) returns what the manager builds from the rows
the fake returned before (up to the limit plus one, in the cursor's direction):

```java
return PageResponseImpl.filteredResponseWithCursor(request, new ArrayList<>(rows), null,
        (c, reverse) -> CustomContentCursor.createCursor(
                ((CustomContentCursor) request.getCursor()).getCustomContentType(), reverse, c.getId()),
        Comparator.comparing(CustomContentEntityObject::getId));
```

### SP-3 forms

Mappings SP-3 and SP-4 options. The guard is a new class of the app, in the package of the class that makes the
writes (`public` when a listener in another package reads it); it uses no Confluence type. Imports for the worker
option and the listener's test: `com.atlassian.confluence.user.AuthenticatedUserThreadLocal` and `ConfluenceUser`; for the
test also `com.atlassian.confluence.security.Permission` and `PermissionManager`, injected as Wiring says.

```java
/** Marks this app's own permission writes on the current thread. */
public final class OwnPermissionWrites {
    private static final ThreadLocal<Integer> DEPTH = new ThreadLocal<>();

    private OwnPermissionWrites() {
    }

    public static boolean active() {
        return DEPTH.get() != null;
    }

    public static void run(Runnable write) {
        Integer outer = DEPTH.get();
        DEPTH.set(outer == null ? 1 : outer + 1);
        try {
            write.run();
        } finally {
            if (outer == null) {
                DEPTH.remove();
            } else {
                DEPTH.set(outer);
            }
        }
    }
}

// Listener option: each migrated write, wherever it is
OwnPermissionWrites.run(() -> spacePermissionManager.savePermission(permission));
// and the first statement of each listener method of SP-3 (ii), or of the shared method it calls first
if (OwnPermissionWrites.active()) {
    return;
}
// a listener write to a space other than the one the event is for (mappings SP-3): test the right first
final ConfluenceUser user = AuthenticatedUserThreadLocal.get();
if (permissionManager.hasPermission(user, Permission.SET_PERMISSIONS, space)
        || permissionManager.hasPermission(user, Permission.ADMINISTER, PermissionManager.TARGET_APPLICATION)) {
    OwnPermissionWrites.run(() -> spacePermissionManager.savePermission(permission));
} else {
    log.warn("Permission write in {} skipped: the current user may not set permissions there", space.getKey());
}

// Worker option: on the request thread, after the app's check, where the work is handed over
final ConfluenceUser requester = AuthenticatedUserThreadLocal.get();
executor.submit(() -> AuthenticatedUserThreadLocal.asUser(requester, () -> {
    work();                      // the code that makes the writes
}));
// a task class: take `requester` as a constructor parameter into a private final field, and in run() or call():
final int[] result = new int[1];
AuthenticatedUserThreadLocal.asUser(requester, () -> {
    result[0] = work();          // a value goes out through a one-element array
});
return result[0];
```

Write the lambda passed to `asUser` as a block with no `return`: an expression lambda that yields a value picks the
`Callable` overload, which throws `Exception`. `asUser` restores the thread's previous user when the block ends or
throws, and the guard removes its entry when the outermost write ends or throws.

## Exceptions

- **AD-6 `UpdateAttachmentsOnFileSystemException`** (only where AD-6 is `M`): delete the `catch` clause, or remove the
  type from a multi-catch or a `throws` clause. If the `try` then has no `catch` and no `finally`, replace it with its
  body. Never catch `ConfluenceEventPropagatingException` instead: that also catches every other subclass. A class
  literal (AD-6, read only as `listed.isInstance(e)` or `listed.isAssignableFrom(e.getClass())`; the reverse,
  `e.getClass().isAssignableFrom(listed)`, also matches the exception's superclasses and stays): remove it from the
  list, set, array or annotation attribute (`List.of(A.class, X.class)` becomes `List.of(A.class)`), and never put the
  superclass in its place; where test changes are allowed, delete the test
  method whose only subject is the exception. Then delete the import once no code in the file uses it.
- **AD-2 `AttachmentDataNotFoundException`**: the manager does not throw it, so a Java `catch` for it with nothing else
  in the `try` that throws it does not compile. Move the catch body into a null check right after the call, and delete
  the catch (or remove the type from a multi-catch):

  ```java
  // Before
  try (InputStream in = attachmentDao.getAttachmentData(att)) { return in.readAllBytes().length; }
  catch (AttachmentDataNotFoundException e) { return -1; }

  // After
  InputStream data = attachmentManager.getAttachmentData(att);
  if (data == null) { return -1; }
  try (InputStream in = data) { return in.readAllBytes().length; }
  ```

  In Kotlin there is no compile error, but add the same null check and delete the catch. A catch for
  `AttachmentDataNotFoundException` whose body uses its exception object (rethrows it, wraps it, reads its message)
  makes the call `R` at step 2 (AD-2 Kind).

## Verify

Run every check in this order, also when only wiring changed, so the jar left in `target/` is the 10.2.15 build. For
each build, check that Maven resolved `com.atlassian.confluence:confluence` at the intended version (`mvn -B
dependency:list` with the same flags); if not, pass the property the POM really uses, or report the check `not run`
(for the 11.1.0 compile a deferred check; for the 10.2.15 build after edits, the status is `BLOCKED`). When the caller
does not allow `dependency:list`, write `not run: caller does not allow dependency:list` and any other sign you relied
on, marked as inferred.

1. **Compile against 11.1.0** where the build allows: the baseline command with `-DskipTests
   -Dconfluence.version=11.1.0` (and any profile the POM ties to that version), on JDK 25, because the 11.1.0 classes
   are Java 25 class files. Do not edit the POM for this. If only test code fails to compile, run it again with
   `-Dmaven.test.skip=true` and report main code and test code in separate rows. The summary line's `compile 11.1.0` is
   the main-code result; a test-code failure goes in its own row and under "Left unchanged" or "Blocked", as the results
   below decide. Results:
   - `PASS`: `BUILD SUCCESS`.
   - `FAIL outside scope`: every compiler or dependency error is outside this skill (another removed API, a
     dependency that does not resolve) or at a call the report lists as left unchanged. List the first errors.
   - `FAIL`: an error at a line this run changed, or a removed DAO type still referenced by changed code. The status is
     `BLOCKED`.
   - `not run`: the POM has no version property, the resolved version is not 11.1.0, or no JDK 25 is available
     (`class file has wrong version 69.0` means this; it is never `FAIL`, and no code changes for it). Say which.
2. **Build against 10.2.15**, last: the baseline command (tests run, failures do not stop the build), on the JDK and
   release level the POM already uses. Pass: `BUILD SUCCESS` and no test fails that passed in the baseline; such a test
   means `BLOCKED`. Tests that already failed in the baseline are only listed, in the baseline row. The plugin jar it
   leaves in `target/` is the one jar to install on both versions.
3. **Rescan**: `bash <evidence>/scan.sh > <evidence>/rescan.txt`, so `scan.txt` keeps the step-1 hits (a search you
   write yourself puts its `--include` and `--exclude-dir` flags inline and quoted, never in an unquoted shell
   variable, which zsh does not split). Pass: every remaining hit in `rescan.txt` is one the report lists as left
   unchanged.
4. **Manifest** of that jar. Name the plugin jar of the module that packages the plugin, not a `-sources`, `-tests`,
   `-javadoc` or `original-` jar:

   ```bash
   JAR='<module>/target/<artifactId>-<version>.jar'
   unzip -p "$JAR" META-INF/MANIFEST.MF | tr -d '\r' | sed -e ':a' -e '$!N;s/\n //;ta' -e 'P;D' \
     | grep '^Import-Package' | tr ',' '\n' > <evidence>/imports.txt
   grep -E 'com\.atlassian\.confluence\.(content\.persistence([;"]|$)|(mail\.notification\.persistence|spaces\.persistence\.dao|labels\.persistence\.dao\.hibernate|pages\.persistence\.dao\.hibernate|pages\.persistence\.dao\.bulk\.attachment\.delete|security\.persistence\.dao\.hibernate\.legacy)([.;"]|$))' <evidence>/imports.txt
   ```

   Pass: `imports.txt` is not empty and the last command prints nothing, except packages still used by code the report
   lists as left unchanged. These removed packages are empty on 11.1.0. Where Apply step 4 found a list with no `*`
   entry, also: for each package `P` that a new call, type or import of this run uses,
   `grep -E '(^| )P *(;|$)' <evidence>/imports.txt` (dots escaped) prints a line; if one prints nothing, add its entry
   and run checks 2-4 again. An empty `imports.txt` means a wrong path, no jar or no header: fix the path; it is never a
   pass.
5. **Diff.** Pass: the run added no import of `com.atlassian.confluence.internal`, `.impl` or `.dmz`
   (`git diff | grep -E '^\+.*com\.atlassian\.confluence\.(internal|impl|dmz)\.'` prints nothing), added no
   container lookup (`git diff | grep -E '^\+.*(ContainerManager|ComponentLocator)\.getComponent'` prints nothing;
   stop rule 8), and changed no
   file outside the hits, their wiring (qualifiers and deleted accessors included), the SP-3 guard class and the
   listeners and workers its options change, the `Import-Package` entries and the evidence directory.

When a build fails at a line this run changed, fix it within the rows and rebuild, at most twice. If it still fails,
leave the edits in the tree, set `BLOCKED`, and list the failing lines and edited files under "Blocked".

Not evidence: a passing build or compile does not show runtime behaviour. Events, permission checks, transactions and
plugin enablement on Confluence 10.2.15 and 11.1.0 are checked only by installing the jar, which this skill does not do.

## Report

Write `report.md` in the evidence directory with these headings, in this order. Keep every heading; write "None." under
an empty one. Compiler warnings are not entries and are not counted (`D` targets go under "Deprecated targets used").

```markdown
confluence-dao-migrate: <STATUS> | hits <n> | changed <n> | recommended <n> | left <n> | build 10.2.15 <..> | compile 11.1.0 <..>

# Confluence DAO migration report: <module>

Target: one jar built against Confluence 10.2.15 that also compiles against 11.1.0. Status: <STATUS> because <reason>.
Outcome: <STATUS>; this skill's build against 10.2.15 <result>; this skill's compile against 11.1.0 <result>; no jar was run on a Confluence site.

## Hits
| # | file:line | Removed API | Row | Kind | What happened |
|---|---|---|---|---|---|

Export check (W-1 accessor, helper or base class, stop rule 4): <the POM, .bnd or MANIFEST.MF entries read and the result; or "not needed">

## Changed
<file:line: old call -> new call (row); wiring and import edits>
Import-Package: <entries deleted and entries added, or "* or no entry: nothing to delete or add">

## Applied by recommended option (review)
<file:line: row, the option taken, its source (recommended, caller, developer or agent (deviation)), why the precondition holds, what behaves differently>

## Deprecated targets used
<file:line: manager method (row)>

## Left unchanged (report only)
<file:line: removed API, row, reason, candidate replacement if the row names one. One line per class that still refers
to a removed type: "This class still refers to <type>; it does not compile against Confluence 11.1.0.">

## Blocked
<failing lines and the edited files left in the tree; a 10.2.15 build, rescan, manifest or diff check that does not pass or could not run, with its first line; or None.>

## Behaviour to review
<the bullets of mappings.md "Behaviour that changes with every manager call" that apply, plus each row note that applies>

## Belongs to another migration
<wiki conversion, PageManager removals, user API, transformed-plugin wiring; or None.>

## Not counted
<comment and string matches that are not hits; bundled code not scanned (META-INF/lib jars, shading), or "no jar built:
bundled code not checked">

## Verification
| Check | Result | Ran? |
|---|---|---|
| Baseline build against 10.2.15 (before edits) | <result>; failing tests: <names, or none> (after a step 3 stop: not run: nothing to change) | |
| Compile against 11.1.0 (main code) | | |
| Compile against 11.1.0 (test code) | | |
| Build against 10.2.15 (release jar) | <result; "with unit tests" only when the module has tests> | |
| Resolved Confluence version (10.2.15 build, 11.1.0 compile) | | |
| Rescan | | |
| Manifest Import-Package (jar path) | | |
| Diff (no internal imports, no unrelated edits) | | |
| Install on Confluence 10.2.15 and 11.1.0 | not run by the skill (after a step 3 stop: not run: nothing to change) | no |

Caller checks: <builds, compiles or scans the caller ran itself, with results and the lines they list (package, class, status), not their sentences about what a jar does on a version; or None.>
```

The `Outcome:` line, word for word, is also the first line of the reply ([Reply](#reply)).

Map to the caller's arrays when it has them, in every array set the caller writes (each step's output and the final one):

- `migrated_apis`: one line per "Changed" and "Applied by recommended option" item, the latter marked
  `(recommended option)`, or `(agent deviation)` for that source; an item whose target is `D` also ends with
  `(deprecated target)`.
- `skipped_candidates`: `confluence-dao-migrate: <row>: <file:line>: <reason>` for every item left unchanged, with the
  reason that left it: a report-only row or a call with no replacement on both versions; a `G` row whose precondition
  does not hold; the stop rule that applies; a use that is `R` because another use on its DAO object is, or that Apply
  step 3 undid; a protected path; test code when test changes are not allowed; an `Import-Package` entry that code
  left unchanged still needs (W-5); a developer decision (`developer decision: <what to decide>`); in a `BLOCKED` run,
  each `M` or `G` hit it did not edit (`not edited: the run stopped BLOCKED`). Every item under "Belongs to another
  migration" also gets a line whose reason names that migration (`<row>` is its row ID, or `-` where no row applies;
  for `<component-import>`, the reason names the `transformerless-plugin-conversion` skill). Each class under "Left
  unchanged" also gets `confluence-dao-migrate: <type>: <class file>: still refers to <type>; does not compile against
  Confluence 11.1.0`. A compile against 11.1.0 that is `not run` (no version property, a resolved version other than
  11.1.0, no JDK 25, or the caller's policy) gets `confluence-dao-migrate: compile 11.1.0: -: not run: <reason>; left
  to <the caller or the developer>`, and every run that changed a file adds
  `confluence-dao-migrate: install: -: install on Confluence 10.2.15 and 11.1.0 deferred to the developer`.
  These items stay open for the developer; they are not blockers of this skill. "Not counted" items, checks that are
  `not run: nothing to change` and the status go in no array as lines of their own.
- `blockers`: only what stopped this run's work or a check it needs, which is what makes the status `BLOCKED`, each
  with its first error and the edited files left in the tree: the baseline build failed or could not run, or the POM
  pins a version below 10.2; after edits, the 10.2.15 build fails or could not run (also when Maven did not resolve the
  intended version), or a test that passed in the baseline fails; the 11.1.0 compile fails at a line this run changed
  or finds a removed DAO type in changed code; after edits, a rescan, manifest or diff check does not pass or could not
  run (a hit the report does not list as left, an `Import-Package` entry of a removed package that no code left
  unchanged uses, an empty `imports.txt` that cannot be fixed, an internal import, an unrelated edit). Never a line that
  only says that items remain unmigrated, never the class line of an item listed in `skipped_candidates`, and never a
  compile against 11.1.0 that ends `FAIL outside scope` (a `validation` result). An empty `blockers` does not mean the
  migration is complete: the status (`REPORT_ONLY` and the others), the class lines in `skipped_candidates` and the
  reply's lines on what was left say what remains.
- `validation`: the build, rescan, manifest, diff and 11.1.0 compile results as they ran.

## Reply

Follow SKILL.md step 6: the report's `Outcome:` line first, then the summary line, then this skill's results in the
shapes listed there. When a caller such as `migrate-dc-app` collects the result, return these lines and let it format
the reply. End with what is left to the developer: installing the jar on Confluence 10.2.15 and 11.1.0 and checking
the features that used the DAOs. No jar was run, so do not say what a jar does on a Confluence version or that the
app is ready. Never state that bundled or compiled classes do or do not use a package unless `javap` shows it, and
give no advice on `Import-Package` entries that no row of this skill covers.

