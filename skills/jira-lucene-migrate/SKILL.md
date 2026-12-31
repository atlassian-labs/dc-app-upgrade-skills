---
name: jira-lucene-migrate
description: Migrate a vendor-owned Jira app's own Lucene code to the Lucene that Jira 12 exports (10.3.1 instead of 7.3.1). Select when a Jira app moving to Jira 12 uses org.apache.lucene classes, or when a build or linkage failure names a Lucene class or member. Repairs stored-field access, RAMDirectory, hit counts, collectors, BooleanClause accessors, StandardFilter, default stop words and LuceneQueryMapper classes while preserving the app's answers, and reports other Lucene changes.
metadata:
  version: 0.1.0
---

# Jira 12 Lucene migration

AI-guided, behavior-preserving migration in an ordinary app repository; no
global replacement recipe. Target **Jira 12**, producing artifacts for Jira 12
and later, not a Jira 11-compatible binary. Honor the caller's
assess/apply/verify phase, module scope and Maven profiles. Never commit, push
or widen scope implicitly.

Jira exports Lucene to apps in both versions: 7.3.1 on Jira 11.3.7, 10.3.1 on
Jira 12.0.0. Most packages keep their names, so an app built for Jira 11
usually still resolves on Jira 12. What breaks is each use of a class or member
that Lucene 8, 9 or 10 removed or changed, and a few uses that still link and
give another result.

The skill covers an app's **own** code on `org.apache.lucene` classes: an index
the app keeps itself, its analyzers, queries and collectors. That code moves to
the Lucene 10 API, and Lucene keeps coming from Jira wherever Jira exports it.
It also covers the Jira classes whose signatures carry Lucene types and changed
with Lucene, among them the app's own `LuceneQueryMapper`. Other Jira classes
whose signatures changed, and moving code that works on Jira's index to Jira's
Search API, are separate work: report them, do not migrate them here.

[api-mapping.md](references/api-mapping.md) has the changes this skill knows, in
three tables. It **migrates** the first: stored-field access, `RAMDirectory`,
total hit counts, custom collectors, `BooleanClause` accessors, `StandardFilter`
and default stop words. The second is **report-only**: record each use with its
replacement and leave the code unchanged, even where the replacement is a small
edit. Return those uses as skipped candidates that stay open for the owner; they
are not blockers of this capability. The third has the Jira classes: migrate a
`LuceneQueryMapper` of the app, and treat the other rows as report-only.

## Discover before editing

1. Confirm the exact target and, for each in-scope module, which Lucene it
   compiles against and where that comes from: transitively through `jira-core`
   (then the module's Jira SDK version decides it), or from declared
   `org.apache.lucene` artifacts (version, scope and name). Read the target's
   Lucene version from the target distribution (`WEB-INF/lib/lucene-core-*.jar`)
   or from the resolved dependency tree of the target `jira-core`. The mapping
   is for 7.3.1 to 10.3.1; for another pair compare the members the app uses in
   the Lucene JARs of both versions (`javap -protected -s`). Unavailable
   artifacts mean incomplete inspection, not an unaffected app.
2. Search in-scope Java, Kotlin, Groovy and Scala source, generated-source
   inputs, descriptors and configuration for executable `org.apache.lucene.`
   usage, including reflection, analyzer and factory class names in
   configuration and `META-INF/services` files of analysis factories. Comments
   and plain strings are not applicability.
3. Match every use against the tables of the mapping. Search for the members
   by name as well: chained calls and inferred types name no Lucene class
   (`.totalHits`, `.doc(`, `.document(`, `getOccur()`, `new StandardAnalyzer()`).
   Search for the Jira classes of the third table by name too, and plugin
   descriptors for `lucene-query-mapper` modules: such a use need not name a
   Lucene class. A use that no table lists is report-only, without a recorded
   replacement, when it no longer compiles against or links to the target's
   Lucene: compare the member in both JARs as the mapping says.
4. List every app class that extends or implements a Lucene type, with the
   Lucene methods it overrides, and every `LuceneQueryMapper` of the app, with
   the `map` methods it declares. A class that extends a mapper of the app is a
   mapper too and need not name `LuceneQueryMapper`. A method whose signature
   the target no longer has still compiles when it carries no `@Override`, and
   is never called. `needsScores()`, `setScorer(Scorer)`,
   `stringField(FieldInfo, byte[])` and a mapper's `map(Q)` are the ones this
   skill repairs; any other such method is report-only, whether the mapping
   lists it or not.
5. For each use of the first table and each mapper read the code around it and
   record the contract the app relies on: which number a count feeds (a page of
   hits or the size of the whole result), which words are meant to be
   searchable, what a collector counts or scores, which thread reads stored
   fields, and which query a mapper returns. Inventory the tests and fixed
   examples that pin these answers.
6. Find every index the app writes to disk (`FSDirectory.open`, `MMapDirectory`,
   `NIOFSDirectory`, a directory under the Jira home) and how the app rebuilds
   it: Lucene 10 cannot open an index written by Lucene 7. For each field name
   record which structures the app writes (terms, points, doc values) and
   whether a sort key differs from the indexed value;
   [migration.md](references/migration.md) says why.
7. Record where Lucene objects cross to Jira (a `Query` handed to or returned
   from a Jira API, a `Collector` or `IndexSearcher` obtained from Jira) and
   which Lucene classes the plugin carries itself, in embedded JARs or on its
   `Bundle-ClassPath`.
8. Read the owning module's effective POM with the caller's profiles: the Jira
   SDK property and where it is set, Lucene declarations and the Java release
   level. Read the `Import-Package` instruction of the plugin that packages the
   module; for a library module that a plugin embeds, that is the plugin's POM,
   and outside the caller's scope it is reported, not edited. A use inside an
   embedded binary dependency cannot be repaired by editing source here.

Diagnose a supplied build or runtime failure with
[diagnostics.md](references/diagnostics.md).

Write evidence to the caller's requested location, otherwise
`.migration-state/evidence/jira-lucene/discovery.md`: scope; the Lucene version
and its source per module; each use with file, group and replacement; the
contract behind each use of a migrated group; index locations and how they are
rebuilt; Jira boundaries and carried Lucene classes; per-use decisions and
uninspected areas. Keep credentials and sensitive payloads out of reports.

## Decide

- **applicable:** the search finds a use that the mapping lists or that step 3
  or 4 found report-only, a supplied failure names a Lucene class or member,
  or step 8 found an `Import-Package` entry that keeps the bundle from
  resolving or from getting a Lucene package it uses.
- **already-compatible:** no such use remains, the module compiles against the
  target's Lucene, the recorded contracts are verified and step 8 found no
  such `Import-Package` entry. A clean search or a build alone is not enough.
- **not-applicable:** complete inspection finds no use of `org.apache.lucene`
  or of a Jira class of the third table in vendor-owned code, or the caller
  requests a different product.
- **uncertain/blocked:** scope, target artifacts, SDK authority or the contract
  behind a use is unresolved. Ask rather than pick a replacement that only
  compiles.

The repaired code of most groups exists only in Lucene 10, so its module has to
compile against the target's Lucene. Establish permission per owning module or
property; an old SDK version alone is not a prohibition. When the caller
authorizes an isolated module's SDK update, use it and repair the code that
module owns; another module's pinned SDK must not cause that code to be skipped.
Preserve unrelated SDK properties. Only genuinely prohibited code stays
unchanged and is reported as unresolved; follow the caller's blocker policy. Do
not reach an old member through reflection, delete the code or weaken a check to
make the build pass.

Stop for assessment-only requests or when no actionable migration remains: with
report-only uses alone there is nothing to edit, only to report. Otherwise load
[migration.md](references/migration.md). Report using the caller's existing
format.
