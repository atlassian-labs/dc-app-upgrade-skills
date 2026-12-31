# Confluence date API mappings

Use [api-inventory.tsv](api-inventory.tsv) to identify affected APIs across the
Confluence core and its bundled plugins. `before` describes Confluence **10.2.15**
declarations and `after` their counterparts in Confluence **11.1.0**. Inspect the
exact target's API and package visibility before applying a mapping.

## What changes for an app

- Confluence 10 ships Joda-Time for itself and its bundled plugins: the system
  bundle exports `org.joda.*`, but an app is not allowed to import it. Confluence
  11 has no Joda-Time in `WEB-INF/lib` and no such export. Neither version
  provides `org.joda.convert`.
- App-owned Joda therefore runs only from a copy the app embeds, on both
  versions; an app that imports `org.joda.time` as a mandatory package does not
  resolve. Prefer `java.time`; a private copy stays the exception described in
  [migration.md](../migration.md).
- A Joda value the app creates cannot cross the Confluence API on either
  version. With a private copy, Confluence 10 fails on a loader constraint,
  because the host's Joda class is a different class, and Confluence 11 fails
  with `NoSuchMethodError` or `NoSuchFieldError`. There is usually no working
  Confluence 10 behavior to compare with: take the intended behavior from the
  code, its tests and the Joda semantics below.

## Read the inventory

Read UTF-8 TSV with a tab-delimited reader; signatures contain commas.

- `artifact`, `owner`: Maven artifactId of the JAR that declares the type, and
  the declaring type (`$` denotes nested types).
- `before`, `after`: `javap -protected -s` declarations, with nested types
  written `Outer.Inner` where `javap` prints `Outer$Inner`. Empty `after` means
  removal, **not** a known replacement.
- `kind`: `binary` changes the JVM descriptor; `generic` changes generic types
  with unchanged erasure; `removed` has no matching target declaration.
- `access`: `exported-both` means the package is in the bundled plugin's
  `Export-Package` in both versions; `not-exported-both` means at least one lacks
  it; `verify-dmz` marks classes of the product itself (JARs in `WEB-INF/lib`).
  None certifies a supported extension point. Report internal/unavailable APIs
  for review rather than introducing new dependencies on them.
- `11.1.0`: `available` means `after` exists in an accessible declaring type;
  `removed` means the member, or its whole class, is gone. Two rows differ from
  11.0.0: Team Calendars' `AbstractBuildInformationManager` is gone, and
  `BuildInformationManager.getBuildDate()` is now a `default` method (still
  `ZonedDateTime`). On another target, inspect its actual declarations.

For every matched owner, trace calls, field references, constructors, casts,
overrides and callback implementations. A consumer need not import Joda directly.

## Resolve the producer and its visibility

Maven coordinates use `groupId:artifactId:version:type`:

- `com.atlassian.confluence:confluence:VERSION:jar` — core API.
- `com.atlassian.confluence:confluence-webapp:VERSION:war` — the distribution;
  bundled plugins are in `WEB-INF/atlassian-bundled-plugins`.
- `com.atlassian.confluence.extra.team-calendars:team-calendars:VERSION:jar` —
  Team Calendars; it embeds `team-calendars-api`.
- `com.atlassian.querylang:confluence-cql-plugin:VERSION:jar` — CQL; it embeds
  `atlassian-query-lang-spi`.
- `confluence-search` (`com.atlassian.confluence.plugins.search`), and
  `confluence-email-gateway` and `confluence-inline-tasks`
  (`com.atlassian.confluence.plugins`) — the other plugins with importable rows.

Bundled plugins and the artifacts they embed have their own versions: Team
Calendars is 20.2.17 in Confluence 10.2.15 and 21.1.100 in 11.1.0, and
`atlassian-query-lang-spi` is 6.1.0 and 6.1.1. Compile against the embedded
artifact itself. Use the selected distribution/application POM to resolve
versions; do not substitute latest for a missing target.

Two lists in the core JAR decide what an app can import. `package-exports.yaml`
is what the system bundle exports. `public-api.yaml` is what a third-party app
may import: a package has to match its `includes` and none of its `excludes`,
and the list also filters what Confluence's own bundled plugins export. Read
both from the exact target: `exported-both` alone does not make a package
importable. In 10.2.15, 11.0.0 and 11.1.0 an app can import these inventory packages:
`com.atlassian.confluence.search.v2.query`,
`com.atlassian.confluence.content.render.xhtml.model.time`,
`com.atlassian.confluence.extra.calendar3`,
`com.atlassian.confluence.plugins.emailgateway.api`,
`com.atlassian.confluence.plugins.search.api.model`,
`com.atlassian.confluence.plugins.tasklist`, `com.atlassian.querylang.fields`
and `com.atlassian.querylang.literals`.

## Compile against Confluence 10 or 11

The four removed members of the `confluence` artifact
(`DateRangeQuery.Builder.fromDate(DateTime)`, `toDate(DateTime)`,
`interval(Interval)` and `Time.DATE_TIME_FORMATTER`) have replacements that need
nothing from the Confluence 11 API: Confluence 10 already declares the `Date`
overloads, and the formatter becomes app-owned `java.time` code. The repaired
call compiles against either SDK and runs on both versions. Migrate them even
when the caller pins the old SDK.

A module that calls the builder's `fromDate(Date)` or `toDate(Date)` while it
compiles against Confluence 10 needs `joda-time` on its compile classpath:
`javac` reads the types of the Joda overloads to select the `Date` one, and
otherwise stops with `class file for org.joda.time.DateTime not found`. Maven
does not pass the dependency on from the Confluence artifact, so declare it at
`provided` scope, in the version that release ships (2.12.5 for 10.2.15), if it
is absent. Do not embed it, and drop it once the compile SDK is Confluence 11.

The public constructors `DateRangeQuery(Date, Date, boolean, boolean,
DateRangeQueryType)` and `DateRangeQuery(Date, Date, boolean, boolean, String)`
have no Joda-typed overload in either version. A call moved to the matching one
compiles without Joda; prefer it when the module would otherwise keep the
dependency only for compilation.

A check that runs these calls outside Confluence needs `commons-lang3` and
`slf4j-api` beside the Confluence core JAR on its classpath:
`DateRangeQueryType` and the query's `equals`, `hashCode` and `expand` load
classes that use them. If such a check still cannot be set up, report it as
deferred to runtime validation, not as a migration blocker.

`binary` and `generic` rows keep their member names and need the producer's
Confluence 11 API to compile.

## Preserve behavior

- **Search date ranges.** `fromDate(DateTime)` and `toDate(DateTime)` treated a
  null argument as an open bound: keep it null and guard the conversion, because
  `Date.from(null)` throws. `interval` set both bounds, included the start and
  excluded the end. State both flags when replacing it: `build()` throws
  `NullPointerException` unless `includeFrom` and `includeTo` have both been
  set. A Joda `Interval` also rejected an end before its start and read a null
  bound as now: keep that rejection unless the surrounding code rules the case
  out, and do not turn a null bound into an open one.
- **Storage dates.** `Time.DATE_TIME_FORMATTER` was a Joda formatter for
  `yyyy-MM-dd` and has no replacement field; `Time.STORAGE_DATE_FORMAT` remains
  only as that pattern string. Build an app-owned `java.time` formatter with
  `uuuu-MM-dd` (Joda `y` is the proleptic year, Java `y` the year of era) and
  carry over the zone of the old call: a Joda formatter without a zone printed
  a millisecond value in the JVM default zone, a `DateTime` in its own zone and
  a Joda `Instant` in UTC, and a `java.time` formatter needs `withZone` to
  print an `Instant`. For the same local date the pattern prints the same text
  up to the year 9999; from the year 10000 it adds a `+` that Joda did not
  print, which `appendValue(ChronoField.YEAR, 4, 19, SignStyle.NORMAL)` avoids.
  In a region zone the two libraries can also resolve an instant to different
  dates, because Joda bundles its own zone rules. The pattern does not parse
  like the Joda formatter, which also accepted one-digit months and days and
  years of other lengths, and rejected a day such as `2026-02-30` that Java's
  default resolver moves to the end of the month.
- **Search plugin.** `SearchQueryParameters.getInterval()` and its builder's
  `fromDate(DateTime)` and `toDate(DateTime)` are removed without a replacement;
  only `lastModified(DateRangeEnum)` remains.
- **CQL.** `DateTimePrecision` and `DateLiteralHelper.toDateTimeString` use
  `LocalDateTime`, which has no zone: establish the zone the legacy value meant
  before converting. `DateLiteralHelper.toDateTime` returns a `Period` for year,
  month, week and day units and a `Duration` for hours and minutes.
- **Team Calendars.** `DateTime` becomes `ZonedDateTime` and `DateTimeZone`
  becomes `ZoneId`. `JodaIcal4jDateTimeConverter` and `JodaIcal4jTimeZoneMapper`
  are replaced by `Ical4jDateTimeConverter` and `Ical4jTimeZoneMapper`, whose
  methods are renamed (`toZonedDateTime`, `toZoneId`). Members that take or
  return the replaced types changed with them and have no rows, because their
  declarations do not name Joda.
- **Other bundled plugins.** `TaskReportParametersManager.DATE_FORMAT` changes
  its pattern as well as its type, from `dd-MM-yyyy` to `d-M-yyyy`. The email
  gateway's `getStagingDate()` and `clearExpiredEmailThreads` use
  `java.time.Instant`.
- **Generic-only changes** link and then fail at a compiler-inserted cast, as
  with the Team Calendars time-zone maps. Test nonempty containers.
- Any other removed declaration needs a separately confirmed replacement.
  Changes involving other libraries (for example Jackson) require their own
  migration assessment.

For example, replace the interval overload with both bounds and its flags, and
the formatter field with an app-owned formatter in the same zone:

```java
// Before
DateRangeQuery query = DateRangeQuery.newDateRangeQuery(DateRangeQueryType.MODIFIED)
        .interval(new Interval(start, end))
        .build();
String day = Time.DATE_TIME_FORMATTER.withZoneUTC().print(epochMillis);
// After: start and end are non-null java.time.Instant values, start not after end
DateRangeQuery query = DateRangeQuery.newDateRangeQuery(DateRangeQueryType.MODIFIED)
        .fromDate(Date.from(start))
        .toDate(Date.from(end))
        .includeFrom(true)
        .includeTo(false)
        .build();
String day = DateTimeFormatter.ofPattern("uuuu-MM-dd").withZone(ZoneOffset.UTC)
        .format(Instant.ofEpochMilli(epochMillis));
```

Compiled against Confluence 10, this builder form needs `joda-time` at `provided`
scope. `new DateRangeQuery(Date.from(start), Date.from(end), true, false,
DateRangeQueryType.MODIFIED)` builds an equal query without it.

Follow [migration.md](../migration.md) for the procedure and verification.
