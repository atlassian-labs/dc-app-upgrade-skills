---
name: jira12-api-migrate
description: Find and migrate a vendor-owned Maven app's uses of Jira API that Jira 12 changed and no library migration covers. Select when a Jira app moves to Jira 12, or when a build or linkage failure names a Jira constructor, method, field or class. Searches the app for every changed member in its inventory, repairs custom field indexers, Crowd event listeners, JiraUrl objects and replaced-constructor calls, and reports the other findings with the inventory's hint.
metadata:
  version: 0.1.0
---

# Jira 12 API migration

AI-guided migration in an ordinary app repository. Target **Jira 12**, producing
artifacts for Jira 12 and later, not a Jira 11-compatible binary. Honor the
caller's assess/apply/verify phase, module scope and Maven profiles. Never commit,
push or widen scope implicitly.

[api-inventory.tsv](references/api-inventory.tsv) lists Jira API that changed
between 11.3.7 and 12.0.0 without a library migration behind it: removed and
replaced constructors, methods, fields and classes that an app can import. Each
row has a `route` and a `hint`. The inventory is a selection, not every changed
member. In particular it leaves out Jira API that changed with a library
(Joda-Time, Commons Collections, Jackson, HttpClient, Lucene), which belongs to
that library's migration, and packages that Jira 12 still ships but no longer
exports to apps. The one exception is `JiraUrl`, which lost its HttpClient 3
supertype: a class can use it without naming an HttpClient type, so a search for
HttpClient's packages does not find it. Where you meet a change that is not in
the inventory, report it as out of scope; do not migrate it here.

This version **finds** every use of an inventory member in the app and
**migrates** four families:

- `custom-field-indexer`: subclasses of `BaseCustomFieldIndexer` that call a
  removed typed constructor or the removed `indexField` helper. The repair
  compiles against the Jira 11 and the Jira 12 SDK, so it is made where the
  code lives and no SDK changes.
- `crowd-events`: listeners and other code that name Crowd's removed singular
  `UserDeletedEvent`, `GroupMembershipCreatedEvent` or
  `GroupMembershipDeletedEvent`. The plural events that replace them exist in
  the Jira 11 SDK too, so this repair is also made in place.
- `jira-url`: code that creates a `com.atlassian.jira.util.http.JiraUrl` object
  or calls a member on one. Jira 12 keeps only the class's two static methods.
  The repair uses `java.net.URI` and Jira's `UrlBuilder`, which exist on both
  versions, so it is also made in place.
- `constructor-replacement`: `jira-core` classes whose only constructor Jira 12
  replaced. The repaired call compiles only against the Jira 12 SDK.

`pager-filter` is a source-only change, as is every row with the same descriptor
in both descriptor cells: nothing fails at run time, and only source that is
compiled against the Jira 12 SDK stops compiling. Repair such a finding in a
module that is compiled against the Jira 12 SDK, the one that the constructor
migration moves there included; in any other module report it with its hint.

Every other family is **report-only** in this version. Record each finding with
its hint and leave the code unchanged, even when the hint describes a small edit.
A reflective lookup of a removed member has no repair of its own: report it and
leave it unchanged. Return both kinds as skipped candidates with their reason,
and say that they stay open for the owner. They are not blockers of this
capability: it has no repair for them, and they do not hold back the repairs it
makes in place. For the constructor migration see Decide.

Every `no-replacement` row is in a report-only family: Jira 12 has no
replacement for it.

## Discover before editing

1. Confirm the exact target and each in-scope module's compile-time Jira SDK
   separately. The inventory is version-specific. For another target, read the
   members the app uses from the actual artifacts
   (`javap -cp jira-core-VERSION.jar -s -protected OWNER`). Unavailable artifacts
   mean incomplete inspection, not an unaffected app.
2. Resolve the absolute directory containing this `SKILL.md` to
   `resolved_skill_directory`. List the names to look for (every `owner` and
   every type in `receivers`, their packages, the listed instance methods) and
   search the in-scope modules for them:

   ```bash
   inventory="$resolved_skill_directory/references/api-inventory.tsv"
   names="${TMPDIR:-/tmp}/jira12-api-names.txt"
   tail -n +2 "$inventory" | cut -f4,11 | tr '\t ' '\n\n' | sed -e 's/[$].*//' -e '/^$/d' -e p -e 's/[.][^.]*$/.*/' | sort -u > "$names"
   printf '%s(\n' indexField optimize getIndexName recoverIndexFromBackup safeRecoverIndexFromBackup toOption isPreview canChangeOwner >> "$names"
   grep -rnFf "$names" --exclude-dir=target --include='*.java' --include='*.kt' --include='*.groovy' --include='*.scala' --include='*.xml' --include='*.vm' . > "$names.hits"
   wc -l "$names.hits"
   ```

   Name the in-scope module directories in place of `.` and add the file types
   the app uses: the search has to cover source, generated-source inputs,
   `atlassian-plugin.xml` (`webwork1` actions, tab panel modules), Spring XML,
   templates and class names passed to reflection. A `package.*` name matches a
   wildcard import; a `name(` matches a call in a file that names no listed
   class. Read the hits file in parts of at most 100 lines: a listing that the
   shell cuts is an incomplete search.
3. Turn hits into findings. The inventory's rows are long and a few cells alone
   exceed 500 characters: select columns and fold them, never print whole rows.
   For each class or method found, read its rows
   (`grep -F "NAME" "$inventory" | cut -f1,2,4,5,6,9,10 | fold -w 400`: `family`,
   `route`, `owner`, `kind`, `member`, `change`, `hint`) and the code that names
   it:
   - a `class` row: every use of the class;
   - a `constructor` or `method` row: a call that binds to `before_descriptor`.
     An app class that extends the owner chains to one of its constructors, an
     implicit `super()` included. Where both descriptors are equal, only the
     form of call that the `hint` names is a finding;
   - a `field` row: a use of that field;
   - a `supertype` row: for the Crowd events, decided in step 6. For `JiraUrl`,
     a `JiraUrl` object that is used through a member it inherited from
     HttpClient 3 (`getHost()`, `getPath()`, `toString()` and the like), or that
     is passed where an `org.apache.commons.httpclient.URI` or `HttpURL` is
     expected.

   A member is also reachable through a type in `receivers` and through app
   classes that extend the owner or such a type. Follow app-owned intermediate
   superclasses, whose subclasses name no Jira class. For a `package.*` hit,
   look in that file for the package's listed classes; for a `name(` hit,
   resolve the type the call is made on. Where the source does not show which
   overload a call binds to, compare the compiled call
   (`javap -c -p CLASS | tr ';' '\n'`) with the row
   (`cut -f7,8 | tr '\t;' '\n\n'`, one parameter per line). Comments and plain
   strings are not applicability.
4. Read explicit `Import-Package` instructions: `com.atlassian.jira.board`, its
   `model` and `store` subpackages, `com.atlassian.jira.util.performance` and
   `com.atlassian.plugin.osgi.factory.descriptor` lost all their classes and no
   longer exist on the target. Report an import of one of them with the hint of
   that package's rows and leave it unchanged.
5. For each `constructor-replacement` finding, resolve the constructor the class
   actually invokes and record how the object is created and where its
   constructor arguments come from: injection by Jira's action or module
   factory, a Spring context (annotations, XML, `component-import`), or app code
   calling `new`. The new argument needs the same source.
6. For each `crowd-events` finding, read the whole class: every handler it
   declares, what each does with the event, and whether the class also names an
   `AutoGroupMembership*` event. One handler for a removed event stops the
   registration of the whole listener on the target, including its handlers for
   other events. Find other uses of the removed class too: `instanceof`, casts,
   class literals, tests that construct the event. An `AutoGroupMembership*`
   event is a finding only in a class that also names a removed singular event;
   code that handles or publishes it alone is valid on both versions.
7. For each `jira-url` finding, record every member the code calls on the
   `JiraUrl` object, where the text of the URL comes from and where the object
   or its result goes. Follow app methods that return or take a `JiraUrl`: their
   callers can use the object in a file that does not name the class. A class
   that calls only the static `constructBaseUrl` or `extractActionFromURL` is
   not a finding.
8. Read the owning module's effective POM with the caller's profiles: the Jira
   SDK property and where it is set, the `jira-core` scope and the Java release
   level. Jira 12 class files need a JDK 25 compiler. To save the effective POM
   to a file, run `help:effective-pom` with an absolute `-Doutput` path: Maven
   resolves a relative one against the project's base directory, not the working
   directory. For a binary library the plugin embeds, search its unpacked class
   files for the same class names written with `/`; a use there is reported with
   the library's path, because it cannot be repaired by editing source here.

Write evidence to the caller's requested location, otherwise
`.migration-state/evidence/jira12-api/discovery.md`: scope; the searches run and
what they covered; each finding with file, owner, member, route and hint; for
constructors the invoked and target signature and the argument sources; for
Crowd listeners each handler and whether it received automatic membership
events; for `JiraUrl` objects the members used and the origin of the text; SDK
and Java level per module; per-finding decisions and uninspected areas. Keep
credentials and sensitive payloads out of reports.

## Decide

- **applicable:** the search finds a use of an inventory member, or a supplied
  failure names one.
- **already-compatible:** no finding remains, every constructor call uses the
  target constructor and its module compiles against the target SDK. A clean
  search of part of the app is not enough.
- **not-applicable:** complete inspection finds no use, or the caller requests a
  different product.
- **uncertain/blocked:** scope, target artifacts, the source of a new argument or
  SDK authority is unresolved. Ask rather than invent an argument or pass `null`.

For `constructor-replacement`, establish permission per owning module or
property; an old SDK version alone is not a prohibition. When the caller
authorizes an isolated module's SDK update, use it and repair the calls that
module owns; another module's pinned SDK must not cause those calls to be
skipped. Preserve unrelated SDK properties. Only genuinely prohibited calls, and
the calls of a module that would not compile against the Jira 12 SDK because of
a finding this skill does not edit, stay unchanged and are reported as
unresolved; follow the caller's blocker policy. Do not reach an old member
through reflection, delete the class or weaken a check to make the build pass.

Stop for assessment-only requests or when no actionable migration remains: with
report-only findings alone there is nothing to edit, only to report. Otherwise
load [migration.md](references/migration.md), then
[api-mapping.md](references/api-mapping.md). Report using the caller's existing
format.
