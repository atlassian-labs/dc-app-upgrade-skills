---
skill: joda-migrate
skill-sha256: 30f6557869ce
---

# Migrate Jira and Confluence date APIs and Joda-Time to Java time

Jira 12 date API changes require adapting and recompiling callers, while withdrawal
of host Joda exports also affects app-owned code. These are separate problems;
privately adding a Joda dependency cannot restore an old Jira method or field
signature. Confluence 11 removes Joda-Time and the Joda-typed members of its date
APIs; [Confluence 11](#confluence-11) covers what differs there. The last section
describes the corresponding migration skill.

## Is my code affected?

```bash
rg -n 'org\.joda\.time|joda-time|fromISODateTimeString|asISODateTimeString|ISO_DATE_TIME_(PARSER|PRINTER)|com\.atlassian\.greenhopper|com\.atlassian\.jira\.plugin\.devstatus|/rest/agile/1\.0/sprint|workingdays' .
rg -n 'org\.joda\.time|joda-time|DateRangeQuery|DATE_TIME_FORMATTER|com\.atlassian\.querylang|com\.atlassian\.confluence\.extra\.calendar3|com\.atlassian\.confluence\.plugins\.(search\.api|emailgateway\.api|tasklist)' .   # Confluence
mvn help:effective-pom
mvn dependency:tree
```

Resolve each hit to its real runtime use. Inspect embedded libraries, generated
adapters, serializer/reflection configuration and built manifests too. Test-only
Joda and comments are not themselves host reliance. Check attachment API callers
as well: creation timestamps and getters can use changed Java time types.

Include Sprint/builders, Smart Commits, workflow events, chart/history callbacks,
working-days models and utility consumers. Inspect inherited/protected methods,
implementations, nested serializer registrations and generic element types even
when there is no direct Joda import. Scan outgoing Sprint/working-days payloads in
non-JVM clients too. A REST parser change need not change public Java signatures.
Use the [API inventory](../skills/joda-migrate/references/jira/api-inventory.tsv)
to identify affected Core, Software and bundled-plugin APIs. Check the availability
status and the exact target API before applying a replacement; the
[mapping reference](../skills/joda-migrate/references/jira/api-mapping.md) explains
the statuses and migration constraints. Confluence has its own
[inventory](../skills/joda-migrate/references/confluence/api-inventory.tsv) and
[mapping reference](../skills/joda-migrate/references/confluence/api-mapping.md).

You can skip when a complete inspection finds no affected use, or the app already
uses the exact target's API and any retained private legacy dependency has verified
packaging and contracts. Failure to load the POM is not a clean dependency scan.

## Before you start

Choose the exact Jira 12 target and confirm access to its API and distribution.
Inspect both public package inclusions and exclusions; a Joda JAR in the product
does not prove that plugins can import it. Milestone behaviour can differ.
Inspect the actual Software producers (`jira-greenhopper-api`, the full
`jira-greenhopper-plugin`, `jira-development-status-api` and
`jira-development-integration-plugin`) and their exports too. `jira-api` plus the
base WAR is not all Jira Software. Derive producer versions from the selected
application/distribution; missing Software evidence is a coverage gap, not a clean
result. Public/protected code in exported packages is not automatically a supported
extension point; do not introduce new internal-API dependence.

For Confluence, choose the exact Confluence 11 target. The producers are the core
API artifact and the bundled plugins the app calls, each with its own version in
the selected distribution.

Authorize changes to the actual compile SDK/BOM and identify affected shared-module
consumers. A runtime-version change alone does not rebuild old API descriptors.
The new binary targets Jira 12; do not promise compatibility with Jira 11. If an
explicit restriction keeps the old SDK, a host call whose replacement exists only
in the new SDK cannot be migrated.

Record accepted date formats, serialized/persisted output, error responses, nulls,
locale, zone, clock and precision before editing. Keep independent fixed examples.

## Migrate

1. **Migrate owned operations by meaning.** Use `Instant` for timeline points,
   `OffsetDateTime` for numeric offsets, `ZonedDateTime` for regional rules and local
   types for calendar fields. Do not globally replace every Joda `DateTime` with
   one Java type. Preserve elapsed versus calendar arithmetic and interval bounds.
2. **Adapt changed Jira APIs and rebuild.** Inspect exact signatures, parameters
   and consumers, including formatter fields. For example:

   ```java
   // Before: old Jira API
   long millis = Dates.fromISODateTimeString(text).getMillis();
   // After: compile against the target Jira API
   long millis = Dates.fromISODateTimeString(text).toInstant().toEpochMilli();
   ```

   The formatter fields `Dates.ISO_DATE_TIME_PARSER` and
   `Dates.ISO_DATE_TIME_PRINTER` keep their names and are
   `java.time.format.DateTimeFormatter` fields in Jira 12:

   ```java
   // Before
   long millis = Dates.ISO_DATE_TIME_PARSER.parseDateTime(text).getMillis();
   String printed = Dates.ISO_DATE_TIME_PRINTER.print(millis);
   // After
   long millis = OffsetDateTime.parse(text, Dates.ISO_DATE_TIME_PARSER).toInstant().toEpochMilli();
   String printed = Dates.ISO_DATE_TIME_PRINTER.format(Instant.ofEpochMilli(millis).atZone(ZoneId.systemDefault()));
   ```

   Give the printer an `OffsetDateTime` or `ZonedDateTime`: a bare `Instant`
   compiles and fails when called. `ZoneId.systemDefault()` is the zone that
   Joda's `print(long)` used.

   Keep the host parser's contract; do not substitute a JDK parser solely to avoid
   changing the SDK. Update the relevant Software dependencies as well as the
   Core SDK and clean rebuild every consumer against its intended producer.
   Changed Sprint/Development Status boundaries use `OffsetDateTime`; other
   Software APIs use `LocalDate`, `ZonedDateTime` or `ZoneId` in 12.0.0. Follow
   the inventory rather than introducing unshipped replacements. Generic-only changes can still cause
   runtime casts; test nonempty containers and affected overrides.
   Audit nested serializer names against the actual
   source version; do not rename surviving `java.util.Date` serializers.
3. **Preserve parsing and error behaviour.** Revalidate grammar, formatter dialect,
   locale, resolver policy, fractions and offsets. `DateTimeParseException` is not
   an `IllegalArgumentException`: adapt narrow catches or translate at the stable
   public boundary. Do not silently change invalid-input fallback or HTTP responses.
4. **Preserve time meaning.** Keep null/default-zone rules, milliseconds versus
   seconds, fractional precision and persisted formats. Test DST gaps/overlaps,
   leap dates and calendar-day versus elapsed-hour arithmetic. Java immutable
   adjustments need reassignment; `Period.getDays()` is a component, not total days.
5. **Remove only unused runtime Joda dependencies.** Audit direct/transitive paths
   and generated adapters first; justified historical test dependencies can remain.
   For an unavoidable legacy dependency, privately embed its reviewed dependencies
   using the existing packaging model. Keep private types away from exported Java
   interfaces, OSGi services and host callbacks. Verify actual bundle contents and
   invocation; assess any Joda-Convert need separately, not by another product's policy.

If the SDK is explicitly pinned old, independently safe owned-code work may be
partial. Finish by authorizing the target SDK/BOM, adapting remaining host calls,
clean rebuilding all consumers, removing newly unused dependencies and performing
all checks below. Do not deploy the partial artifact as a completed migration.

### Jira Software wire and persisted data

Outgoing Sprint `startDate`/`endDate` must contain full calendar dates, time with
seconds and explicit offsets (`Z`, `+HH:MM`, `+HHMM`), with optional 1–9 fractional
digits truncated to milliseconds. Resolve old offsetless inputs in the intended
region; do not merely append `Z`. Use an explicit formatter such as
`uuuu-MM-dd'T'HH:mm:ss.SSSXXX` rather than `toString()`, which can omit zero seconds
or add a region ID. Keep null/omitted values and full/partial-update semantics.
Do not apply this grammar to Core `Dates`, attachments or working-days.

Working-days add/remove requests require date-only `yyyy-MM-dd`; existing stored
board strings use a separate compatibility reader. Do not automatically rewrite
persisted dates or timezone aliases. Preserve documented omitted-date fallbacks
and Smart Commit JSON's `timestamp` property. The
[Software contract reference](../skills/joda-migrate/references/jira/software-contracts.md)
provides accepted/rejected forms, conversion examples and existing-data checks.

### Confluence 11

Confluence 10 ships Joda-Time but does not let apps import it, and Confluence 11
no longer ships it. An app's own Joda code therefore runs only from a copy the app
embeds, and an app that imports `org.joda.time` as a mandatory package does not
resolve on either version. Prefer Java time as in step 1.

A Joda value your app creates cannot cross the Confluence API on either version:
on Confluence 10 the product's Joda classes and those in the app's copy are
different classes, and Confluence 11 has no Joda-typed members left. Use the
[Confluence inventory](../skills/joda-migrate/references/confluence/api-inventory.tsv)
to find such calls. In the core API they are three overloads of
`DateRangeQuery.Builder` and the `Time.DATE_TIME_FORMATTER` field. Their
replacements work on Confluence 10 as well, so the repaired call compiles against
either version:

```java
// Before: Joda overload, removed in Confluence 11
DateRangeQuery query = DateRangeQuery.newDateRangeQuery(DateRangeQueryType.MODIFIED)
        .interval(new Interval(start, end))
        .build();
// After: start and end are java.time.Instant, start not after end
DateRangeQuery query = DateRangeQuery.newDateRangeQuery(DateRangeQueryType.MODIFIED)
        .fromDate(Date.from(start))
        .toDate(Date.from(end))
        .includeFrom(true)
        .includeTo(false)
        .build();
```

The interval overload included its start and excluded its end, and `build()`
throws unless both flags have been set, so set both. `fromDate(DateTime)` and
`toDate(DateTime)` accepted null as an open bound: keep such a bound null.
`Time.DATE_TIME_FORMATTER` has no replacement field: build your own Java time
formatter with the pattern `uuuu-MM-dd` and the zone the old call used. Up to
the year 9999 it prints a date as the Joda formatter did, but it parses
differently; the
[Confluence mapping](../skills/joda-migrate/references/confluence/api-mapping.md)
lists the differences.

While the module still compiles against Confluence 10 and calls the builder's
`fromDate` or `toDate`, keep `joda-time` on the compile classpath at `provided`
scope: the compiler reads the Joda overloads to choose the `Date` one. Do not
embed or import the library for this. The public constructor
`DateRangeQuery(Date, Date, boolean, boolean, DateRangeQueryType)` has no Joda
overload, so a call moved to it compiles without the library.

Most changed members of bundled plugins, such as those of CQL, keep their names
and take Java time types: update the dependency that declares them to the version
in the Confluence 11 distribution and rebuild. A member the inventory marks
`removed` needs a replacement confirmed in that plugin's Confluence 11 API first.
Check that the package is one an app may import: it has to be in the `includes`
list of `public-api.yaml` in the Confluence core JAR and not in its `excludes`.

## Verify

```bash
mvn clean verify
mvn dependency:tree
```

Use your app's relevant modules/profiles and confirm the resolved **compile** API.
Inspect the built JAR's unfolded imports/exports, nested JARs and classpath. Remaining
Joda must have a justified owner, not an unresolved mandatory host import.

Check fixed historic input/output and error cases through the app's actual parsers,
serializers and feature paths. Include null, malformed/calendar-invalid input,
units, fractions, user/default zones, DST and persisted read-back where relevant.
On the exact Jira or Confluence target test enablement and feature invocation,
including Jira attachment workflows if changed, and inspect logs. A build,
dependency tree or flat JVM test does not establish product wiring or end-to-end
compatibility.

## Troubleshooting

| Symptom | Cause or next step |
|---|---|
| Missing Joda class or unresolved import | Owned code/embedded legacy dependency still relies on a withdrawn export; inspect real packaging and target exclusions |
| Old `Dates` method or field fails despite private Joda | JVM descriptor changed; adapt consumers and rebuild against the actual target API |
| `UnsupportedTemporalTypeException: Unsupported field: Year` from `Dates.ISO_DATE_TIME_PRINTER` | The code formats a bare `Instant`; format an `OffsetDateTime` or `ZonedDateTime` |
| `ClassCastException` after a collection getter | Generic element type changed despite identical erased descriptor; update casts/loops and test nonempty values |
| `AbstractMethodError` from a host callback | Old app implementation does not implement the target descriptor; update overrides and rebuild |
| Sprint requests now fail validation | Inspect seconds, explicit offset, strict grammar and serialization; do not weaken all app date parsers |
| Loader-constraint violation | Private Joda crossed a shared Java/classloader boundary; migrate the boundary and retain private ownership |
| Invalid input now escapes error handling | Java date exception hierarchy differs; preserve the old validation/domain response deliberately |
| Parse succeeds but persisted value differs | Check offset loss, SMART normalization, epoch units and precision |
| Required SDK change forbidden | Migration is incomplete; obtain authority and rebuild before claiming deployment readiness |
| Confluence: `class file for org.joda.time.DateTime not found` at a call that passes a `Date` | The Confluence 10 API still declares the Joda overload; keep `joda-time` at `provided` scope for compilation, or compile against Confluence 11 |
| Confluence: `NoSuchMethodError` for a `DateRangeQuery.Builder` method that takes a Joda type | The overload was removed; call the `Date` overload and set the inclusion flags |
| Confluence: loader-constraint violation on Confluence 10 with embedded Joda | The app's Joda class is not the host's; no Joda value can cross the API, so migrate the call |
| Confluence: the plugin does not resolve, with an unresolved `org.joda.time` package requirement | The import is mandatory and neither version offers the package to apps; migrate the code or embed the legacy dependency privately |

## Use the skill

Ask: “Use `joda-migrate` for this module and this exact Jira 12 or Confluence 11
target. Assess first, then migrate approved findings while preserving date
behaviour.” Supply Maven profiles, shared-module scope and authority for
compile-SDK changes.

The skill inspects executable code/configuration, dependency ownership, old/target
signatures and packaging. It records applicable, already-compatible, not-applicable
or uncertain/blocked findings and stops when nothing needs migration. Evidence
normally goes to `.migration-state/evidence/<product>-joda/discovery.md`
(`jira-joda` or `confluence-joda`); results use
the requested report path/schema, otherwise `result.md` beside it.

It adapts verified owned operations and host APIs, with private bundling only for a
justified legacy dependency. It reports build, behaviour, packaging and product
checks separately. The developer owns unresolved contract decisions, out-of-scope
consumers and explicitly deferred runtime tests. A partial result under an old SDK
is not a fully migrated plugin.

Compile-SDK authority can be scoped to named modules or to a module-specific
product API version property. The skill then rebuilds only that scope against the
target. Elsewhere it migrates only the host calls whose replacement compiles
against that module's own SDK and reports the rest as `unsupported`.
