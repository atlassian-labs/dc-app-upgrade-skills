---
skill: jira-lucene-migrate
skill-sha256: 3b12141d0f7d
---

# Migrate a Jira app's own Lucene code to Lucene 10

Jira 12 exports Lucene 10.3.1 to apps where Jira 11 exported Lucene 7.3.1. Most
packages keep their names, so your app usually still starts, and each use of a
class or member that changed fails when it runs or quietly gives another result.
This page covers code in your app that uses `org.apache.lucene` classes itself,
and your `LuceneQueryMapper` classes.
The last section explains the corresponding skill.

## Is my code affected?

Search your source and configuration for Lucene:

```bash
git grep -n -E 'org\.apache\.lucene\.' -- '*.java' '*.kt' '*.groovy' '*.scala' '*.xml' '*.properties'
```

You can skip the migration when your app has no code on `org.apache.lucene`
classes and uses none of the Jira classes named below. Otherwise compare each
use with the
[mapping](../skills/jira-lucene-migrate/references/api-mapping.md) of the skill,
and list your classes that extend or implement a Lucene type. A build against
Jira 12 then names every use that no longer compiles. It does not name the uses
that compile and behave differently, such as `new StandardAnalyzer()` or a
method that used to override a Lucene method and has no `@Override`.

Search for `LuceneQueryMapper` as well, and for the other Jira classes in the
last table of the mapping: their signatures carry Lucene types and changed with
Lucene. Other Jira classes whose signatures changed are a separate migration.

## Before you start

- The migrated artifact supports Jira 12 and later, not Jira 11.
- Confirm which Lucene each module compiles against and where it comes from:
  transitively through `jira-core`, or from `org.apache.lucene` artifacts the
  module declares. Jira 12.0.0 ships Lucene 10.3.1; check the shipped
  `lucene-core` again for later versions.
- Build with a JDK 25 compiler. Lucene 10 class files need Java 21 or later.
- Keep the Lucene modules that Jira ships `provided` and imported from Jira. Do
  not bundle a private copy of them: Jira's API still exchanges Lucene objects
  with apps. Inside the plugin stays only what your app cannot import from
  Jira, at exactly the target's Lucene version and without an import of its
  packages: a Lucene module that Jira does not ship, such as the highlighter,
  and classes of the packages that Jira does not export
  (`org.apache.lucene.misc` and the Snowball stemmers in
  `org.tartarus.snowball`). Code that hands a Snowball stemmer class to
  `SnowballFilter` needs the whole `lucene-analysis-common` in the plugin
  instead, unless it changes to `new SnowballFilter(stream, "English")`.
- Write down what each affected use is for before you change it: whether a
  count is shown as the size of the whole result, which words must be
  searchable, what a collector counts. Keep the tests and examples that pin
  these answers.
- Find every index your app writes to disk. Lucene 10 cannot open an index
  written by Lucene 7.

## Migrate

1. **Compile against the target's Lucene.** Move the owning module's Jira SDK
   version to the target, or set its declared Lucene artifacts to the target's
   version and rename `lucene-analyzers-common` to `lucene-analysis-common`.

2. **Stored fields.**

   ```java
   // Before
   Document issue = searcher.doc(hit.doc);
   // After
   Document issue = searcher.storedFields().document(hit.doc);
   ```

   `reader.document(...)` becomes `reader.storedFields().document(...)`, on any
   reader type. Take one `StoredFields` before a loop and use it only in the
   thread that took it. A `StoredFieldVisitor` of your own has to override
   `stringField(FieldInfo, String)` instead of `stringField(FieldInfo, byte[])`,
   which Lucene 10 no longer calls.

3. **In-memory index.** `new RAMDirectory()` becomes `new ByteBuffersDirectory()`.
   Its `close()` declares `IOException`.

4. **Number of hits.** `topDocs.totalHits` is no longer a `long`, and a plain
   search counts exactly only up to 1,000 hits, or up to the page size where
   that is larger.

   ```java
   // Before
   long total = searcher.search(query, pageSize).totalHits;
   // After, exact
   long total = searcher.count(query);
   ```

   When you need the page of hits too, search with
   `new TopScoreDocCollectorManager(pageSize, Integer.MAX_VALUE)` and read
   `totalHits.value()` from that result. Unless the page size is a small
   constant, limit it to the size of the index the way `search(query, n)` does,
   with `Math.min(pageSize, Math.max(1, reader.maxDoc()))`: the collector
   managers reject `Integer.MAX_VALUE` and allocate room for the page they are
   asked for.

5. **Collectors.** Replace `needsScores()` with `scoreMode()`, returning
   `ScoreMode.COMPLETE_NO_SCORES` for `false` and `ScoreMode.COMPLETE` for
   `true`, and change `setScorer(Scorer)` to `setScorer(Scorable)`. A call to
   another collector's `needsScores()` becomes `scoreMode().needsScores()`.

6. **Boolean clauses.** `getQuery()` becomes `query()`, `getOccur()` becomes
   `occur()`.

7. **Analysis.** Delete `StandardFilter` from the chain. Give `StandardAnalyzer`
   the stop words it used to remove by default, for indexing and for queries:

   ```java
   // Before
   Analyzer analyzer = new StandardAnalyzer();
   // After
   Analyzer analyzer = new StandardAnalyzer(EnglishAnalyzer.ENGLISH_STOP_WORDS_SET);
   ```

8. **Everything else.** The
   [mapping](../skills/jira-lucene-migrate/references/api-mapping.md) has the
   replacement for the other groups of changes; codecs and other low-level
   classes have none. Its last table says what Jira 12 has for the other Jira
   classes: for some that are gone it records no replacement, and for a removed
   comparator source it names the `FieldSort` type of Jira's Search API.

9. **Index data.** Make the app rebuild every on-disk index it owns after the
   upgrade. Write each field with the same structures in every document, and
   give a sort key that differs from the indexed value a field name of its own.

10. **Query mappers.** A `LuceneQueryMapper` of your app has to implement
    `map(Q, MappingContext)`. Jira 12 no longer has `map(Q)`, and a mapper that
    overrides only that method fails when a search first uses its query type.

    ```java
    // Before
    @Override public Query map(SummaryWordQuery query) {
        return new TermQuery(new Term("summary", query.word()));
    }
    // After
    @Override public Query map(SummaryWordQuery query, MappingContext context) {
        return new TermQuery(new Term("summary", query.word()));
    }
    ```

    Keep the body; the context stays unused where the old method had no use
    for one. `MappingContext` is in `com.atlassian.jira.search.lucene`, like
    `LuceneQueryMapper`. The two-argument method exists from Jira 11.2 on, and
    the `lucene-query-mapper` module or `registerMapper` call that registers
    the mapper stays as it is. A call of the one-argument `map`, on a mapper or
    on `LuceneQueryMapperRegistry`, needs the context too: inside a mapper pass
    on the one you received. A mapper that already overrides the two-argument
    method only has to drop its `map(Q)`, or the `@Override` on that method
    where your own code still calls it.

These need judgment and should not be changed mechanically:

- A count read from `totalHits.value()` after a plain search. It compiles and is
  a lower bound above 1,000 hits; use it only where that is acceptable.
- Keeping every word instead of the old stop words. That changes what users
  find; if you want it, write `new StandardAnalyzer(CharArraySet.EMPTY_SET)` so
  the choice is explicit.
- `new RAMDirectory(directory, context)`, a subclass of `RAMDirectory`, and an
  override of `IndexSearcher.doc` or `IndexReader.document` with logic of its
  own: none has a one-line replacement.
- A collector that used `Scorer` methods other than `score()`, or that hands
  its scorer on to code that takes a `Scorer`. Lucene 10 hands a collector a
  `Scorable` that is often no `Scorer`, so a cast compiles and fails at run
  time: what receives the scorer has to take a `Scorable`.
- A method that an interface of your own declares with the old signature, such
  as `setScorer(Scorer)`. Add the method that Lucene 10 calls, keep the old one
  for the interface and let it pass its call on, then decide what the interface
  should declare.
- Moving a collector to a `CollectorManager`. `search(Query, Collector)` is
  deprecated and still works.
- A call of a mapper's one-argument `map` outside a mapper. Jira 12 needs a
  `MappingContext` there, and such code has none to pass on.

## Verify

```bash
mvn -pl <jira-module> -am verify -P<profiles>
jar tf <jira-module>/target/<plugin>.jar | grep -E 'org/apache/lucene/|org/tartarus/|(^|/)lucene-[^/]*\.jar$'
```

The build and tests pass against the target. The second command lists Lucene
JARs and classes inside the plugin: it shows nothing, or only what "Before you
start" keeps in the plugin, at the target's Lucene version. A hand-written
`Import-Package` imports the Lucene packages your code uses from Jira, keeps
none of them out with a `!` entry and gives none a version range that excludes
Lucene 10. Then compare answers on fixed examples: a count above 1,000, a
search for a stop word, the documents a collector saw, the query a mapper
returns. Install the plugin on the exact Jira target, rebuild its on-disk
indexes and use the features that search, with every query type that a mapper
of yours maps: such a mapper fails only when a search uses its query type. A
build alone is not evidence that searches return the same results.

## Troubleshooting

| Symptom | Cause or fix |
|---|---|
| The plugin does not start: `missing requirement` naming `org.apache.lucene.search.spans` | Lucene 10 no longer has the package and your bundle imports it without `resolution:=optional`. Move the code to `org.apache.lucene.queries.spans` and rebuild. |
| The plugin does not start: `missing requirement` naming a Lucene package together with a version | A version range on the import, written by hand in the POM, excludes Lucene 10. Widen or drop it. |
| The plugin does not start: `missing requirement` naming `org.apache.lucene.misc`, `org.tartarus.snowball` or a package of a Lucene module that Jira does not ship | Jira does not export the package. Carry those classes in the plugin and do not import the package. See "Before you start". |
| `NoClassDefFoundError` naming a Lucene class | The class is gone or moved in Lucene 10; the mapping names the new package for the classes it lists. |
| `NoClassDefFoundError` naming a class that Lucene 10 still has | Your bundle did not get the package: its import is optional and has a version range that excludes 10, a `!` entry of a hand-written `Import-Package` keeps it out, or Jira does not export it. |
| `NoSuchMethodError` or `NoSuchFieldError` naming a Lucene member | Code compiled against Lucene 7. Adapt it and rebuild against the target. |
| `AbstractMethodError` naming your class and `scoreMode()` | A collector written for Lucene 7. See step 5. |
| `AbstractMethodError` naming your class and `LuceneQueryMapper`, when a search uses your query type | A mapper that overrides only `map(Q)`. See step 10. |
| `NoSuchMethodError` naming `LuceneQueryMapper.map` or `LuceneQueryMapperRegistry.map` | A call of the one-argument `map`. See step 10. |
| `cannot access Record` in the build | The module compiles with the `release` option set to 8 or 11, and Lucene 10 has records in its API. Raise the module's release level. |
| `incompatible types: TotalHits cannot be converted to long` | See step 4; decide whether the count must be exact first. |
| `method does not override or implement a method from a supertype` | The Lucene method you overrode, or a mapper's `map(Q)`, is gone or has another signature. |
| `incompatible types: Scorable cannot be converted to Scorer` in the build, or `ClassCastException` naming `org.apache.lucene.search.Scorer` in a collector | Lucene 10 hands a collector a `Scorable` that is often no `Scorer`. Do not cast it: store it and pass it on as a `Scorable`. See step 5. |
| `IndexFormatTooOldException` | The index was written by Lucene 7 and has to be rebuilt. See step 9. |
| `IllegalArgumentException: Inconsistency of field data structures across documents` | A field name is written with different structures in different documents. Write it the same way everywhere. |
| A count is too low for results above 1,000 hits, often exactly 1,001 | `totalHits.value()` read after a plain search. See step 4. |
| A visitor of stored fields no longer sees string values | It overrides `stringField(FieldInfo, byte[])`. See step 2. |
| Searches for "the" or "a" start to match | Default stop words. See step 7. |
| `IndexSearcher$TooManyClauses` for a query that used to run | The clause limit now counts nested clauses. Reduce the query or raise `IndexSearcher.setMaxClauseCount`. |
| Lower scores, a score threshold filters differently | The default similarity scores text clauses lower, 2.2 times on a field with norms. |

## Use the skill

Ask: "Use `jira-lucene-migrate` to assess this Jira plugin's own Lucene code for
Jira 12, then apply the approved migration."

The skill first establishes which Lucene each module compiles against. It
searches source and configuration for Lucene uses, compares them with its
mapping, lists your classes under Lucene types and your query mappers, and
records what each affected use is for, where the app keeps an index on disk and
where Lucene objects cross to Jira. It decides between applicable, already
compatible, not applicable and uncertain or blocked, and stops when nothing
actionable remains.

It writes evidence to `.migration-state/evidence/jira-lucene/discovery.md` and
`verification.md` unless you request another location.

It migrates stored-field access, `RAMDirectory`, hit counts, collectors,
`BooleanClause` accessors, `StandardFilter`, default stop words and your
`LuceneQueryMapper` classes, and moves the owning module to the target's Lucene
when you authorize that. It then builds against the target, repeats its
searches, runs your tests and fixed examples and inspects the packaged plugin.

It leaves these to you: every other change in the mapping, which it reports
with the replacement the mapping records; a module whose remaining Lucene code
does not compile against the target, which it leaves unchanged and lists with
what holds it back; the cases above that need judgment; rebuilding index data;
and runtime checks it could not run, which it records as deferred.
