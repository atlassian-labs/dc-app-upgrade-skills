# Jira date API mappings

Use [api-inventory.tsv](api-inventory.tsv) to identify affected APIs across Jira
Core, Software and bundled plugins. `before` describes Jira **11.3.7** declarations;
`after` lists the Jira 12 declarations; earlier Jira 12 milestones did not ship all
of them. Check `12.0.0` for availability in **Jira 12.0.0** and inspect the exact
target's API and package exports before applying a mapping.

## Read the inventory

Read UTF-8 TSV with a tab-delimited reader; signatures contain commas.

- `artifact`, `owner`: producer and declaring type (`$` denotes nested types).
- `before`, `after`: exact `javap -protected -s` declarations. Empty `after`
  means removal, **not** a known replacement.
- `kind`: `binary` changes the JVM descriptor; `generic` changes generic types
  with unchanged erasure; `class-generic` changes a class's generic contract;
  `class-access` narrows class visibility; `removed` has no matching target declaration.
- `access`: `exported-both` means the package appears in both raw bundle exports;
  `not-exported-both` means at least one lacks it; `verify-dmz` requires the host's
  public-package inclusion/exclusion checks. None certifies a supported extension
  point. Report internal/unavailable APIs for review rather than introducing new
  dependencies on them.
- `12.0.0`: `available` means `after` exists in an accessible declaring type;
  `unchanged-joda` means `before` still exists, so do not apply the later mapping;
  `inaccessible` means the declaring class lost public/protected visibility;
  `removed` means the class or the member is absent. The latter two require
  developer review, not automatic replacement. `available` does not certify
  exports or API support. On a target older than 12.0.0, inspect its actual
  declarations: Jira 12 milestones such as `12.0.0-m0215` still exposed Joda in
  many Software APIs that 12.0.0 has moved to `java.time`.

For every matched owner, trace calls, field references, constructors, casts,
overrides and callback implementations. A consumer need not import Joda directly.

## Resolve the producer

Maven coordinates use `groupId:artifactId:version:type`:

- `com.atlassian.jira:jira-api:VERSION:jar` — Core API.
- `com.atlassian.jira:atlassian-jira-webapp:VERSION:war` — Core classes and bundled
  plugins. `jira-core` inventory rows come from `WEB-INF/classes`.
- `com.atlassian.jira.plugins:jira-greenhopper-plugin:VERSION:jar` — full Software
  producer; inspecting only `jira-greenhopper-api` misses additional declarations.
- `com.atlassian.jira.plugins:jira-development-status-api:VERSION:jar` and
  `com.atlassian.jira.plugins:jira-development-integration-plugin:VERSION:jar` —
  Smart Commit and Development Status producers.

Use the selected distribution/application POM to resolve actual plugin versions;
independent bundled plugins need not share Jira's version. Do not substitute
latest for a missing target. Inspect bytecode, generics, exports and the actual
compile classpath; rebuild each affected consumer against its target producer.

## Preserve behavior

- Follow each target declaration, not a global `DateTime` replacement. Core
  date boundaries, Sprint and changed Development Status members use
  `OffsetDateTime`; other signatures must be checked independently.
- In 12.0.0, Software APIs such as `WorkingDaysConfig`, `IssueStatusHistoryCallback`,
  `DateUtils` and `DayIterator` use `java.time` (`LocalDate`, `ZonedDateTime`,
  `ZoneId`) rather than `OffsetDateTime`. Apply the exact `after` declaration;
  do not invent replacements for rows that are `removed` or `inaccessible`.
  Review packaging and host/consumer classloader compatibility separately.
- Generic-only changes can link and fail later at a compiler-inserted cast.
  Test nonempty containers; update overrides only when their target changed.
- Attachment timestamps require null, precision and JSON checks. A string getter
  is not an automatic replacement for a typed getter. Signature evidence does
  not validate attachment, importer, iCal or other complete workflows.
- For older uses of `Dates.ReadableInstantSerializer`, inspect the actual source
  and target APIs before considering `Dates.OffsetDateTimeSerializer`.
  `Dates.DateTimeSerializer` handles `java.util.Date`, not Joda; do not rename it
  by simple-name similarity.
- Removed declarations need a separately confirmed replacement. Changes involving
  other libraries (for example Jackson) require their own migration assessment.
- REST and persisted-data contracts are separate from Java declarations; load
  [software-contracts.md](software-contracts.md) when relevant.

For example, retain the host parser and rebuild against the target API:

```java
// Before
long millis = Dates.fromISODateTimeString(text).getMillis();
// After
long millis = Dates.fromISODateTimeString(text).toInstant().toEpochMilli();
```

Do not substitute a JDK parser, reflection or private Joda merely to avoid the
compile-SDK change. Preserve the host's grammar, errors and intended offset;
the same instant need not produce identical text across Jira versions.

`Dates.ISO_DATE_TIME_PARSER` and `Dates.ISO_DATE_TIME_PRINTER` keep their names
and are `java.time.format.DateTimeFormatter` fields in Jira 12. Joda's formatter
methods (`parseDateTime`, `parseMillis`, `print`) do not exist on that type:

```java
// Before
long millis = Dates.ISO_DATE_TIME_PARSER.parseDateTime(text).getMillis();
String printed = Dates.ISO_DATE_TIME_PRINTER.print(millis);
// After
long millis = OffsetDateTime.parse(text, Dates.ISO_DATE_TIME_PARSER).toInstant().toEpochMilli();
String printed = Dates.ISO_DATE_TIME_PRINTER.format(Instant.ofEpochMilli(millis).atZone(ZoneId.systemDefault()));
```

The printer's pattern has date, time and offset fields: give it an
`OffsetDateTime` or `ZonedDateTime`. A bare `Instant` compiles and fails when
called, with `UnsupportedTemporalTypeException: Unsupported field: Year`.
`ZoneId.systemDefault()` is the zone that Joda's `print(long)` used; where the
old code printed a `DateTime`, format the migrated value with its own offset.
`ISO_DATE_TIME_PARSER.parse(text)` returns a `TemporalAccessor`, which has no
`toInstant()`: parse through `OffsetDateTime.parse(text, formatter)`.

For app-owned types, use `Instant` for timeline identity, `OffsetDateTime` for
numeric offsets, `ZonedDateTime` for regional rules and local types for calendar
fields. Preserve epoch units, interval bounds, immutable-result reassignment and
formatter grammar. Calendar amounts and elapsed durations are not interchangeable.
Follow [migration.md](../migration.md) for the procedure and verification.
