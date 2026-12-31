# Behavior-preserving migration procedure

## Establish scope and contracts

Record the exact target Jira, each module's compile-time Lucene and where it
comes from, active Maven profiles and the uses found. For every use of a
migrated group record the contract the app relies on and how it is checked: the
answer for a fixed example, an existing test, a number shown to users.

Preserve app-owned public names and signatures, REST and serialized shapes, and
existing expected answers. A method that overrides a Lucene method or a mapper's
`map` has that type's signature and follows it. A library migration does not authorize a change in
what a search finds, counts or shows. Ask before changing a behavior
intentionally.

A module compiles against one Lucene. Migrate a module only when the code this
procedure leaves unrepaired compiles against the target as it is: the
report-only uses, and the cases below that are marked review-required. Apart
from what its passage says to change, a review-required case stays as it is and
is returned as a skipped candidate, with the decision it leaves to the owner.
Only a build against the target tells what compiles: `new Sort(sortField)` does
unchanged, a loop that compares with `SortedSetDocValues.NO_MORE_ORDS` does not.
If unrepaired code still fails to compile after the migrated groups are
repaired, restore the whole module to the state it had before this procedure,
SDK included, and return its uses as skipped candidates with their replacements;
say which of them hold the module back.

## Compile against the target's Lucene

Perform these changes yourself within approved scope; no other capability or its
artifacts are prerequisites.

| Where Lucene comes from | Required action |
|---|---|
| Transitively through `jira-core` | Set the module's Jira SDK property to the target once the caller authorizes it. Use the property that the `jira-core` version already refers to and change only its value. Do not rename it and do not add a property with another name, even when the caller calls it by another name. Where it is inherited and its definition may not be changed, override it in the module's POM. Lucene follows. Leave other modules' SDK properties alone. |
| Declared `org.apache.lucene` artifacts | Set them to the version the target ships, `provided` for a module that the target ships. Rename `lucene-analyzers-common` to `lucene-analysis-common` (every `lucene-analyzers-*` artifact became `lucene-analysis-*`). |

Jira 12.0.0 ships Lucene **10.3.1** in eight modules: `lucene-core`,
`lucene-analysis-common`, `lucene-facet`, `lucene-join`, `lucene-misc`,
`lucene-queries`, `lucene-queryparser` and `lucene-sandbox`. Recheck
for later targets; read both from the target, do not infer them. Verify the
effective dependency tree: exactly one Lucene version on the compile class path.

A Lucene module that the target ships is a `provided` library whose packages the
bundle imports from Jira. Do not embed it and do not keep the old version
privately: Lucene objects that reach Jira, or come from it, have to be instances
of Jira's classes. Inside the plugin stays only what it cannot import from Jira,
at exactly the target's Lucene version:

- a Lucene module that the target does not ship, such as the highlighter, the
  memory index, suggest or an extra analyzer;
- classes of the three packages that Jira ships and does not export, on 11.3.7
  and 12.0.0 alike: `org.apache.lucene.misc` (`HighFreqTerms`,
  `SweetSpotSimilarity`, `TermStats`), `org.tartarus.snowball` and
  `org.tartarus.snowball.ext` (the Snowball stemmer classes). Code that hands a
  stemmer class to Lucene's `SnowballFilter` needs the whole
  `lucene-analysis-common` in the plugin: the two Snowball packages alone fail
  beside Jira's `SnowballFilter` with a loader constraint violation.

Leave a generated `Import-Package` alone. In a hand-written one:

- widen or drop a version range on Lucene packages that excludes the target
  version. With it the bundle does not resolve or, where the import is
  optional, resolves without Lucene and fails with `NoClassDefFoundError` on
  first use;
- remove an entry that names a package Lucene 10 no longer has, such as
  `org.apache.lucene.search.spans` or an old codec package. One that is not
  optional keeps the bundle from resolving;
- remove an entry that keeps Lucene packages out, such as
  `!org.apache.lucene.*`, once the plugin no longer carries those classes, and
  add the Lucene packages the repaired code now uses (for example
  `org.apache.lucene.analysis.en`) where no wildcard entry covers them;
- never list a package that the plugin carries itself, or one of the three
  packages that Jira does not export.

Lucene 10 class files are Java 21, and the Jira 12 SDK needs a JDK 25 compiler.
A build that fails with `class file has wrong version` is a JDK selection, not a
finding of this migration. A module that sets the compiler's `release` option
to 8 or 11 fails with `cannot access Record` at the first `BooleanClause` or
`TotalHits`, which are records in Lucene 10: raise that module's release level
together with its SDK property and report it.

## Repair the migrated groups

Change only the uses found, what the compiler then requires around them, and
what the section of their group says follows them.

A method that overrode a Lucene method which is gone compiles against the
target when it carries no `@Override`, or when an interface of the app declares
it as well, and Lucene never calls it. The compiler does not name these:
compare each method that discovery listed for an app class under a Lucene type
with the target class.

Where code that this procedure may not change depends on an old signature (an
interface of the app declares the method, or code outside the module calls or
overrides it), keep the old method beside the new one, let it pass its call on,
and return the case as review-required with what depends on it:

```java
@Override public void setScorer(Scorable scorer) { this.scorer = scorer; }       // Lucene 10 calls this
@Override public void setScorer(Scorer scorer) { setScorer((Scorable) scorer); } // kept for the app's interface
```

The kept method carries `@Override` only where a supertype, such as the app's
interface, still declares it. Apart from that, do not remove an `@Override` to
make a method compile.

### `stored-fields`

```java
// Before
Document issue = searcher.doc(hit.doc);
Document partial = reader.document(docId, fieldsToLoad);
// After
Document issue = searcher.storedFields().document(hit.doc);
StoredFields storedFields = reader.storedFields();
Document partial = storedFields.document(docId, fieldsToLoad);
```

One `StoredFields` serves many documents: take it once before a loop. It is not
thread-safe, so take it in the thread that reads and never keep it in a field of
an object that several threads use. `document(docId, visitor)` moves the same
way, also where the call names a reader subtype such as `DirectoryReader`.

Lucene 10 hands a stored string to `stringField(FieldInfo, String)`. A visitor
of the app that still overrides `stringField(FieldInfo, byte[])` compiles
without `@Override`, and the stored strings never reach it:

```java
// Before
@Override public void stringField(FieldInfo fieldInfo, byte[] value) {
    title = new String(value, StandardCharsets.UTF_8);
}
// After
@Override public void stringField(FieldInfo fieldInfo, String value) {
    title = value;
}
```

Lucene decodes the same UTF-8 bytes, so the string is the one the old code
built. Where the code used the bytes themselves, take them from
`value.getBytes(StandardCharsets.UTF_8)`.

An app subclass of `IndexSearcher` or of a reader that overrode `doc` or
`document` with logic of its own has no mechanical repair: Lucene no longer has
the method, and a call moved to `storedFields()` reads the stored fields without
that logic. Search every module of the app for such an override before repairing
a call that can reach it; a method that only passes the call on, to `super` or
to `storedFields()`, does not count. Do not repair a call that can reach one:
return it as review-required with what the override does.

### `ram-directory`

```java
// Before
Directory directory = new RAMDirectory();
// After
Directory directory = new ByteBuffersDirectory();
```

`ByteBuffersDirectory.close()` declares `IOException`; handle it where
`RAMDirectory.close()` was called on a variable of that type.
`new RAMDirectory(lockFactory)` becomes `new ByteBuffersDirectory(lockFactory)`.
Repair only these two constructors mechanically.
`new RAMDirectory(fsDirectory, context)` also loaded an existing index, a
subclass of `RAMDirectory` cannot extend the final replacement, and
`ramBytesUsed()` has no counterpart: return these as review-required.

### `total-hits`

`topDocs.totalHits` was the exact number of matches. In Lucene 10 it is a
`TotalHits`, and `search(query, n)` counts exactly only up to 1,000 hits, or up
to `n` where `n` is larger; above that `value()` is a lower bound, 1,001 at the
least, and `relation()` says so. Decide from the recorded contract what the
number is for.

```java
// Before
TopDocs page = searcher.search(query, pageSize);
long total = page.totalHits;
// After, when only the number is used
long total = searcher.count(query);
// After, when the page is used as well: one pass that counts every hit
int size = Math.min(pageSize, Math.max(1, searcher.getIndexReader().maxDoc()));
TopDocs page = searcher.search(query, new TopScoreDocCollectorManager(size, Integer.MAX_VALUE));
long total = page.totalHits.value();
```

A page that is loaded and never read counts as only the number being used. For
a sorted search use `new TopFieldCollectorManager(sort, size,
Integer.MAX_VALUE)` the same way. The line that computes `size` is the limit
that `search(query, n)` applies itself. The collector managers do not limit the
page to the size of the index: they reject `Integer.MAX_VALUE`, a common way to
ask for all hits, with `IllegalArgumentException`, and allocate room for the
page they are asked for. A page size that is a small constant can be passed as
it is. `searcher.count(query)` after a `search(query, pageSize)` is also correct
where the page is used, and runs the query twice.

Never replace the old value with `totalHits.value()` alone: it compiles, and
for a result above 1,000 hits it can report a smaller number, often exactly
1,001. Use it on a plain `search(query, n)` only where the code checks
`relation()` or the owner confirms that a lower bound is acceptable, for example
for "more than 1,000 results". A test for emptiness can use
`page.scoreDocs.length == 0`. Code that assigns to `totalHits` is
review-required.

### `collector`

```java
// Before
final class MatchCounter extends SimpleCollector {
    @Override public void collect(int doc) { matches++; }
    @Override public void setScorer(Scorer scorer) { this.scorer = scorer; }
    @Override public boolean needsScores() { return false; }
}
// After
final class MatchCounter extends SimpleCollector {
    @Override public void collect(int doc) { matches++; }
    @Override public void setScorer(Scorable scorer) { this.scorer = scorer; }
    @Override public ScoreMode scoreMode() { return ScoreMode.COMPLETE_NO_SCORES; }
}
```

Return `ScoreMode.COMPLETE_NO_SCORES` where `needsScores()` returned `false`
and `ScoreMode.COMPLETE` where it returned `true`; both still visit every match.
Where it computed its answer, keep the condition and choose between the two. A
call to the `needsScores()` of another collector, as in a wrapper, becomes
`delegate.scoreMode().needsScores()`. Remove the old `needsScores()` and
`setScorer(Scorer)`, unless they are kept as "Repair the migrated groups"
describes.

Change the type of a stored scorer from `Scorer` to `Scorable` and keep its
`score()` calls. `Scorable` has no `docID()`: use the `doc` passed to
`collect`. Lucene 10 hands a collector a `Scorable` that is often no `Scorer`.
A cast to `Scorer` compiles and fails with `ClassCastException` for some
searches and not for others (a term query fails at once where the collector
needs scores, a match-all query only on a larger index), so do not write one,
and do not take a passing test for proof. A private method, or a method, field
or collection that nothing else uses, takes a `Scorable` like the collector. A
collector that called other `Scorer` methods, or whose scorer goes on as a
`Scorer` to code that the repair may not change, is review-required: name what
has to take a `Scorable` instead. While that code does not compile, the module
is not migrated.

`IndexSearcher.search(Query, Collector)` still exists and is deprecated. Keep
the call: moving to a `CollectorManager` changes how many collector instances
exist and is not part of this repair.

### `boolean-clause`

```java
// Before
clause.getOccur(); clause.getQuery();
// After
clause.occur(); clause.query();
```

### `analysis-standard-filter`

```java
// Before
TokenStream result = new StandardFilter(source);
result = new LowerCaseFilter(result);
// After
TokenStream result = new LowerCaseFilter(source);
```

`StandardFilter` passed tokens through unchanged, so removing it keeps the
terms. Remove a `StandardFilterFactory`, or a filter named `standard` in a
configured analysis chain, the same way.

### `analysis-stop-words`

`new StandardAnalyzer()` removed English stop words in Lucene 7 and removes
nothing in Lucene 10. Nothing fails: a search for "the" starts to match, counts
change and parsed queries gain clauses.

```java
// Before
Analyzer analyzer = new StandardAnalyzer();
// After: the same words are indexed and searched as before
Analyzer analyzer = new StandardAnalyzer(EnglishAnalyzer.ENGLISH_STOP_WORDS_SET);
```

Change every `new StandardAnalyzer()` that analyzes the same field, at index
time and at query time, including the analyzer given to a `QueryParser`.
`EnglishAnalyzer` is in `lucene-analysis-common`; add that artifact as
`provided` when the module declares Lucene artifacts itself. The removed
constants `StandardAnalyzer.STOP_WORDS_SET`, `StandardAnalyzer.ENGLISH_STOP_WORDS_SET`
and `StopAnalyzer.ENGLISH_STOP_WORDS_SET` become the same field, and
`new StopAnalyzer()` becomes `new StopAnalyzer(EnglishAnalyzer.ENGLISH_STOP_WORDS_SET)`.
Keeping every word is a product decision, not a repair: only when the owner asks
for it, write `new StandardAnalyzer(CharArraySet.EMPTY_SET)`, which states the
choice.

### `jira-query-mapper`

A `LuceneQueryMapper` of the app turns a query type of the app into the Lucene
query that Jira runs. Jira calls `map(Q, MappingContext)` in both versions. In
Jira 11.3.7 that is a default method which calls `map(Q)`; Jira 12 has only
`map(Q, MappingContext)`, and it is abstract. A mapper that overrides `map(Q)`
alone is registered on Jira 12 without an error and fails with
`AbstractMethodError` when Jira first maps a query of its type.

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

Move the body as it is; the context stays unused where the old method had no
use for one. Give the new parameter a name that the body does not use.
`MappingContext` is in `com.atlassian.jira.search.lucene`. The two-argument
method exists from Jira 11.2 on, so a mapper can be repaired in a module whose
SDK may not move. Lucene classes in the body follow their own groups.

A mapper that already has a `map(Q, MappingContext)` of the app, its own or a
superclass's, has nothing to move, and a call of `map(Q)` in that method stays.
Keep its `map(Q)`, without `@Override` where no class of the app above it
declares that method. Where the two-argument method calls the interface's
default, `LuceneQueryMapper.super.map(query, context)`, replace that call with
`map(query)`: Jira 12 has no such default.

Change every call of the one-argument `map` in the same step, except a call
that names a class which keeps its `map(Q)`. On Jira 12 neither the interface
nor `LuceneQueryMapperRegistry` has that method, and the call fails with
`NoSuchMethodError`. Inside a mapper's `map(Q, MappingContext)` pass the context
on, as in `wordMapper.map(subQuery, context)`.

A call outside a mapper, as in a test, has no context to pass on. Where it names
the mapper's own class, keep `map(Q)` with its body and without `@Override`, add
a `map(Q, MappingContext)` that calls it, and return the call as
review-required. A call on a variable of the interface type or on the registry
cannot be kept: return it as review-required, and while it is there, the module
is not migrated.

Below another mapper class of the app, an override of `map(Q)` follows its
superclass. Where this repair moves the superclass's `map(Q)`, move the override
the same way: left alone without `@Override`, it compiles against the target
and is never called. Where the superclass's `map(Q, MappingContext)` calls
`map(Q)`, the override is still called: leave it, and declare `map(Q)` in the
superclass if it has none. An override outside the module cannot be moved: give
its superclass the kept form above, which still calls it, and return it as
review-required.

How the mapper is registered, by a `lucene-query-mapper` module or a call to
`registerMapper`, does not change.

## Index data

Lucene 10 opens only indexes written by Lucene 9 or later. An index the app
wrote on Jira 11 fails to open on Jira 12 with `IndexFormatTooOldException`,
whatever the code looks like. An index in memory or in a temporary directory
needs nothing. For every other on-disk index check whether the app already
rebuilds it when it cannot be opened: it detects the failure, deletes the
directory and reindexes from its source of truth, or it uses a directory name
that changes with the version. Do not add or change code that deletes index
data. Return each such index as review-required, with its location and whether
a rebuild path exists: where there is none, the upgrade needs one and this
migration does not add it. Changing the stop-word set or the analysis chain of
an index also requires a rebuild.

Two rules about fields have no compile-time or link-time signal. Return each
place that breaks one as review-required, with the field name:

- Every document has to write a field name with the same structures. Lucene 7
  accepted a field with doc values in one document and without in another;
  Lucene 10 rejects the second document with `IllegalArgumentException`.
- A sort skips documents with the help of the indexed terms or points of the
  sort field, and assumes that they hold the same values, in the same numeric
  width, as its doc values. Where an app stores a different sort key under the
  same name, a sorted search can return the wrong top hits without any error,
  or fail once it has seen more hits than it counts exactly (1,000 by default).
  Which of these happens depends on the data, so tests on small data can keep
  passing. The sort key needs a field name of its own.

## Verify and report

1. Clean-build each migrated module with the caller's profiles against the
   target's Lucene. Fix what the compiler reports inside the migrated groups; an
   error in code this procedure does not repair means the module is not
   eligible, as described above.
2. Repeat the discovery searches on the new source. No old form of a migrated
   group may remain, except where this procedure keeps it or marks the case
   review-required, and every remaining report-only use must already have been
   returned as a skipped candidate.
3. Run the app's tests and the fixed examples recorded during discovery. Compare
   answers, not only success: counts above 1,000, a search for a stop word, the
   documents a collector saw, the query a mapper returns. Do not change an
   expected answer to agree with new code.
4. Inspect the packaged plugin. Lucene classes inside it, in `org/apache/lucene`
   or `org/tartarus` or in a nested `lucene-*.jar`, may be only what "Compile
   against the target's Lucene" keeps in the plugin, each at exactly the
   target's Lucene version. Its `Import-Package` imports every Lucene package
   the code uses from Jira, keeps none of them out with a `!` entry, lists none
   that the plugin carries itself, that Lucene 10 no longer has or that Jira
   does not export, and gives none a version range that excludes the target.
5. Exercise the migrated features on the exact Jira target, including a rebuild
   of each on-disk index and a search with each query type that a mapper of the
   app maps. If runtime checks belong to the caller, record them as deferred to
   that owner; compilation and a clean search are not runtime proof.
6. In the caller's existing report format list changed files, each use with its
   old and new form, the contract it preserves and how that was checked, passed,
   failed and deferred checks, modules left unchanged with the uses that hold
   them back, and every skipped candidate, review-required cases included, with
   its replacement or the decision it needs.

Without a requested report path, place the verification narrative beside
discovery as `.migration-state/evidence/jira-lucene/verification.md`. Generate
all prerequisites from the app and the selected target.
