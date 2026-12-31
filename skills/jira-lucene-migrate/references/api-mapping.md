# Lucene 7.3.1 to 10.3.1 mapping

Verified against the class files of the Lucene that Jira 11.3.7 (7.3.1) and
Jira 12.0.0 (10.3.1) export. It is not a list of every Lucene change:
Lucene's own migration guides for versions 8, 9 and 10 have the rest. For a
class or member that is not listed, compare it in the JARs of both versions
(`javap -protected -s`). `javap` prints declared members only: a method that
moved to a supertype looks removed and still links, and an inherited method is
printed for neither version, so compare the supertype that declares it. Recheck
for later targets.

## Migrated

[migration.md](migration.md) has a section for each group. The replacement
classes are `StoredFields` in `org.apache.lucene.index`, `ByteBuffersDirectory`
in `org.apache.lucene.store`, `TotalHits`, `TopScoreDocCollectorManager`,
`TopFieldCollectorManager`, `ScoreMode` and `Scorable` in
`org.apache.lucene.search`, and `EnglishAnalyzer` in
`org.apache.lucene.analysis.en`.

| Group | Lucene 7 | Lucene 10 | What a repair that only compiles gets wrong |
|---|---|---|---|
| `stored-fields` | `IndexSearcher.doc(...)`, `IndexReader.document(...)`, `StoredFieldVisitor.stringField(FieldInfo, byte[])` | `storedFields().document(...)` on the searcher or reader, `stringField(FieldInfo, String)` | A `StoredFields` serves only the thread that took it. The old `stringField` compiles without `@Override` and is never called. |
| `ram-directory` | `new RAMDirectory()`, `new RAMDirectory(lockFactory)` | `new ByteBuffersDirectory()`, `new ByteBuffersDirectory(lockFactory)` | `close()` declares `IOException`. |
| `total-hits` | `long total = topDocs.totalHits` | `searcher.count(query)`, or `totalHits.value()` of a search with `new TopScoreDocCollectorManager(n, Integer.MAX_VALUE)` | `totalHits.value()` of a plain `search(query, n)` is a lower bound above 1,000 hits. |
| `collector` | `needsScores()`, `setScorer(Scorer)` | `scoreMode()`, `setScorer(Scorable)` | The old methods compile without `@Override` and are never called. A cast of the `Scorable` to `Scorer` fails for some searches only. |
| `boolean-clause` | `clause.getQuery()`, `clause.getOccur()` | `clause.query()`, `clause.occur()` | |
| `analysis-standard-filter` | `StandardFilter`, `StandardFilterFactory` | deleted from the chain; it passed tokens through | |
| `analysis-stop-words` | `new StandardAnalyzer()`, `StandardAnalyzer.STOP_WORDS_SET` and `ENGLISH_STOP_WORDS_SET`, `StopAnalyzer.ENGLISH_STOP_WORDS_SET`, `new StopAnalyzer()` | `new StandardAnalyzer(EnglishAnalyzer.ENGLISH_STOP_WORDS_SET)`, that field, `new StopAnalyzer(EnglishAnalyzer.ENGLISH_STOP_WORDS_SET)` | `new StandardAnalyzer()` still compiles and links, and no longer removes English stop words. |

## Report-only

Most replacements exist only in Lucene 10. Some uses still link from old
bytecode and no longer do what they did, among them scores, a `nextOrd()` loop
and `TopDocs.merge` without the flag. The clause limit counts differently for
every query.

| Group | Lucene 7 | Lucene 10 |
|---|---|---|
| Term vectors | `IndexReader.getTermVectors(docId)`, `getTermVector(docId, field)` | `reader.termVectors()`, then `get(docId)` or `get(docId, field)`; like `StoredFields`, use it in the thread that took it. |
| `TopDocs`, `TopFieldDocs` | Constructors with a maximum score, `getMaxScore()`, `TopDocs.merge` | The constructors take a `TotalHits` and no maximum score. For the maximum score run `searcher.search(query, 1)` and read the score of its first hit. `merge` no longer takes the flag that set shard indices and never sets `shardIndex`, also where it was called without the flag: set it on every `ScoreDoc` before merging. |
| Top-hits collectors | `TopScoreDocCollector.create`, `TopFieldCollector.create` | `new TopScoreDocCollectorManager(n, totalHitsThreshold)` or `new TopFieldCollectorManager(sort, n, totalHitsThreshold)` through `searcher.search(query, manager)`, which returns the `TopDocs`; hits of a sorted search have the score `NaN` until `TopFieldCollector.populateScores(scoreDocs, searcher, query)`. |
| Counting and time limits | `TotalHitCountCollector` as a `SimpleCollector`, `TimeLimitingCollector` | `searcher.count(query)` for a plain count. `searcher.setTimeout(queryTimeout)`, which returns the hits found so far instead of throwing: check `searcher.timedOut()`. |
| Clause limit | `BooleanQuery.setMaxClauseCount`, `BooleanQuery.TooManyClauses` | Static `IndexSearcher.setMaxClauseCount(int)` and `getMaxClauseCount()`, `IndexSearcher.TooManyClauses`. The limit counts every leaf clause of a query, nested ones included, so a query built from several boolean queries that each stayed under the limit can be rejected when it is searched. |
| Sorting | `Sort.setSort`, `search` and `searchAfter` with the `doMaxScore` flag | A new `Sort`; the `doDocScores` flag only. `new Sort(sortField)` only needs a rebuild. See "Index data" in migration.md for a sort key that differs from the indexed value. |
| Field comparators | `FieldComparatorSource.newComparator(String, int, int, boolean)`, the numeric comparators | `newComparator(String, int, Pruning, boolean)` (`Pruning.NONE` keeps every document); a `LeafFieldComparator` receives a `Scorable`; the numeric comparators are in `org.apache.lucene.search.comparators`. |
| Custom `Query` | `createWeight(IndexSearcher, boolean, float)`, `rewrite(IndexReader)`, `createNormalizedWeight(query, needsScores)` | A `Query` implements `visit(QueryVisitor)`, `createWeight(IndexSearcher, ScoreMode, float)` and, when it rewrites, `rewrite(IndexSearcher)`. `searcher.createWeight(searcher.rewrite(query), scoreMode, 1f)`. |
| Custom `Weight`, `Scorer` | `Weight.scorer` and `extractTerms` in a subclass | A `Weight` implements `scorerSupplier(LeafReaderContext)`; `scorer` and `bulkScorer` are final and terms are collected by a `QueryVisitor`. A `Scorer` no longer holds its `Weight` and implements `getMaxScore(int)`. |
| Other `IndexSearcher` members | Constructors with an `ExecutorService`, `getSimilarity(boolean)`, `termStatistics` with a `TermContext`, the protected `search(List<LeafReaderContext>, Weight, Collector)` | An `Executor` (a rebuild is enough when an `ExecutorService` is passed), `getSimilarity()`, `termStatistics` with the document frequency and total term frequency, `search(LeafReaderContextPartition[], Weight, Collector)`. |
| Terms access | `MultiFields.getTerms(reader, field)`, `MultiFields.getLiveDocs`, `getMergedFieldInfos`, `getIndexedFields`, `TermContext`, a `TermsEnum` subclass | `MultiTerms.getTerms(reader, field)`, `MultiBits.getLiveDocs`, the two methods on `FieldInfos`, `TermStates`; extend `BaseTermsEnum` to keep the old defaults. |
| Multi-term queries | `setRewriteMethod`, automaton and regular-expression classes with a state limit | The rewrite method as a constructor argument, as in `new PrefixQuery(term, rewriteMethod)` or `new WildcardQuery(term, determinizeWorkLimit, rewriteMethod)`; a work limit, and no determinizing on their own. |
| Span queries | `org.apache.lucene.search.spans.*`, `SpanBoostQuery` | `org.apache.lucene.queries.spans.*` in the `lucene-queries` artifact; a `BoostQuery` around the span query. |
| `Similarity`, `Explanation` | `computeWeight` and `simScorer`, `Explanation.getValue()` | `scorer(float, CollectionStatistics, TermStatistics...)` and `SimScorer.score(float, long)` with the frequency and the norm; `getValue()` returns a `Number` and `Explanation.match` takes one. |
| Scores | `ScoreDoc.score`, a score threshold | The default BM25 similarity no longer multiplies by (k1 + 1). On a field with norms a text clause scores 2.2 times lower with default settings, and hits ranked by text relevance alone keep their order. The order can change where a query adds a fixed score to some hits (a `ConstantScoreQuery`, a prefix, wildcard or range clause) or a field is indexed without norms. Review thresholds, comparisons with a stored score and scores shown to users. |
| Doc values | `SortedSetDocValues.nextOrd()` until `NO_MORE_ORDS`, `SortedDocValues.binaryValue()`, `DocValuesFieldExistsQuery`, `NormsFieldExistsQuery` | Call `nextOrd()` exactly `docValueCount()` times for the current document: it no longer returns `NO_MORE_ORDS`, so the old loop reads on past the document and fails or never ends. `lookupOrd(ordValue())`. `new FieldExistsQuery(field)`. |
| `IndexWriter` | `numDocs()`, `maxDoc()`, `TieredMergePolicy.setMaxMergeAtOnceExplicit`, `setReclaimDeletesWeight`, a custom `MergePolicy` or `MergeScheduler` | `getDocStats().numDocs` and `getDocStats().maxDoc`; `setDeletesPctAllowed` is the knob for deleted documents; new abstract methods. |
| Readers | A custom `LeafReader` or `CompositeReader` | New abstract methods, among them `storedFields()` and `termVectors()`; a subclass of `FilterLeafReader` inherits them. |
| `Directory`, `IOContext` | `SimpleFSDirectory`, `IOContext.READ` and the `IOContext` constructors, `openChecksumInput` with a context, `RAMFile`, `RAMInputStream`, `RAMOutputStream`, a custom `Directory` | `FSDirectory.open(path)` or `new NIOFSDirectory(path)`; `IOContext.DEFAULT` (`IOContext` is an interface); `openChecksumInput` takes only the file name; `ByteBuffersDataOutput` and `ByteBuffersDataInput` hold bytes in memory; new abstract methods. |
| Documents and fields | A field that carries a `TokenStream` next to a value, point and document classes that moved | No longer possible; `org.apache.lucene.sandbox.document` and `org.apache.lucene.misc.document`. `new Field(name, String, type)` only needs a rebuild. |
| Query parsers | `CharStream`, `FastCharStream`, `setMaxDeterminizedStates` | `org.apache.lucene.queryparser.charstream`; `setDeterminizeWorkLimit`. The classic `QueryParser` keeps its public constructor and `parse`; parsed queries change with the analyzer. |
| Relocated analysis classes | `Classic*` and `UAX29URLEmail*`, the factory base classes, `ResourceLoader`, `new ClasspathResourceLoader()` | `org.apache.lucene.analysis.classic`, `org.apache.lucene.analysis.email`, `org.apache.lucene.analysis`, `org.apache.lucene.util`; a `Class` or `ClassLoader` argument. Rename `META-INF/services` files of custom factories to the new class names; such a factory needs a `public static final String NAME` and a public no-argument constructor. |
| Other analysis | `LowerCaseTokenizer`, an overridden `TokenStreamComponents.setReader`, `SnowballFilter` with a stemmer class, stemmer and normalizer helper classes | A `LetterTokenizer` followed by a `LowerCaseFilter`; `TokenStreamComponents` is final and takes a `Consumer<Reader>`; name the stemmer, as in `new SnowballFilter(stream, "English")`, because Jira does not export the stemmer classes; the matching filter. |
| `Version`, `Constants` | `Version.LUCENE_7_*` and older, `Constants` fields about the Java runtime | `Version.LATEST` unless a specific version is meant; system properties. |
| Queries module | `CustomScoreQuery`, `BoostedQuery`, `BoostingQuery` | `FunctionScoreQuery` with a `DoubleValuesSource`, which Lucene 7 has as well. |
| Codecs, low-level utilities and other internals | Any | Lucene does not keep these classes stable between major versions and no mapping is recorded: read the target class, or move the code to a public entry point. |

## Jira classes with Lucene types

Verified against `jira-api`, `jira-core` and `jira-lucene-dmz` of Jira 11.3.7
and 12.0.0. The first row is **migrated**: [migration.md](migration.md)
has the section `jira-query-mapper`. The other rows are **report-only**: none of
their classes is `@PublicApi` or `@PublicSpi`, and Jira marks the last two
`@Internal`. Where a cell names nothing in its place, this mapping records no
replacement: report the use without one.

A Jira class that extends a Lucene type and is not listed here follows the
tables above where it changed with that type: a use is migrated or report-only
as the table that lists the member says. `UnmanagedIndexSearcher` follows
`IndexSearcher` this way and `StringSortComparatorSource` follows
`FieldComparatorSource`. For a sort on Jira's index, Atlassian's Search API
upgrade guide names the `FieldSort` types of `com.atlassian.jira.search`
(`NaturalFieldSort`, `ValueLoaderFieldSort`, `ScoreComputedFieldSort`) in place
of comparator sources; they are in `jira-api` of both versions. Moving to them
is a change of its own: report it, do not make it here.

| Jira class | Jira 11.3.7 | Jira 12.0.0 |
|---|---|---|
| `LuceneQueryMapper` in `com.atlassian.jira.search.lucene` | `map(Q)` and `map(Q, MappingContext)`, both default methods; the second calls the first | Only `map(Q, MappingContext)`, abstract. A mapper that overrides `map(Q)` alone fails with `AbstractMethodError` when Jira maps a query of its type, and a call of `map(Q)` fails with `NoSuchMethodError`. |
| `DocumentIssueImpl` in `com.atlassian.jira.issue` | Two constructors whose first parameter is an `org.apache.lucene.document.Document` | Gone. One constructor is left, as it was: nine parameters, the first a `com.atlassian.jira.search.Document`, the last an `IssueFieldsLoadMetricsCollector`. `jira-api` has nothing that turns a Lucene `Document` into that type. |
| `QueryTermMetrics` in `com.atlassian.jira.issue.search.metrics` | A constructor and `collectQuery`, each taking an `org.apache.lucene.search.Query` | Gone. The constructor that takes a `com.atlassian.jira.search.Query` is left, as it was. |
| `TermOrdValComparator` in `com.atlassian.jira.issue.search.parameters.lucene.sort` | A `LeafFieldComparator`; constructors `(int, String)` and `(int, String, boolean)`; `compareBottom`, `compareTop`, `copy`, `setBottom`, `setScorer(Scorer)` | No longer a `LeafFieldComparator`: `getLeafComparator(LeafReaderContext)` returns the object that has those five methods, `setScorer` with a `Scorable`. One constructor, `(int, String, boolean, boolean, Pruning)`. |
| `NamedQueryCollector` in `com.atlassian.jira.search.lucene` | `needsScores()` | `scoreMode()`, as in `collector` above. An override of `needsScores()` in a subclass is never called. |
| `DocIdSetQuery` in `com.atlassian.jira.search.lucene.query` | `createWeight(IndexSearcher, boolean, float)` | `createWeight(IndexSearcher, ScoreMode, float)`, as in "Custom `Query`" above. An override of the old method in a subclass is never called. |
| `DisabledQueryTimeout` in `com.atlassian.jira.search.lucene.timeout` | `isTimeoutEnabled()` | Gone, as in Lucene's `QueryTimeout`. `INSTANCE` and `shouldExit()` are left. |
| `LuceneCommentIterator` in `com.atlassian.jira.issue.comments.util` | The class | Gone. |
| `DocValuesReaderCache` in `com.atlassian.jira.issue.search` | The class | Gone. |
| `LongComparator` in `com.atlassian.jira.issue.search.parameters.lucene.sort` | The class, a numeric comparator of Lucene 7 | Gone. "Field comparators" above says where Lucene 10 has its numeric comparators. |
| `UserHistoryFieldComparatorSource` and its nested `UserHistoryFieldComparator`, same package | The classes | Gone. Atlassian's Search API upgrade guide names `ScoreComputedFieldSort` for this sort. |
| `MemoryDirectoryFactory` in `com.atlassian.jira.sharing.index` | The class; it returned a new `RAMDirectory` | Gone. |
| `ConstantScorePrefixQuery` in `com.atlassian.jira.util.lucene` | The class; `build(term)` returned a `PrefixQuery` with `MultiTermQuery.CONSTANT_SCORE_REWRITE` | Gone, and its package with it. "Multi-term queries" above has the constructor that takes the rewrite method. |
| `LongSortComparatorSource` in `com.atlassian.jira.issue.search.parameters.lucene.sort` | The class, a `FieldComparatorSource` | Gone. Atlassian's Search API upgrade guide names `NaturalFieldSort` for this sort. |
| `JiraLuceneFieldFinder`, same package, in `jira-lucene-dmz` | `getMatches(IndexReader, String)` and `getUniqueMatches(IndexReader, String)` | Gone. `getInstance()` and `getTermValuesForField(IndexReader, String)` are left. |
