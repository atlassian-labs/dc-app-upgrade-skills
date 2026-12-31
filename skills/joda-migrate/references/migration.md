# Behaviour-preserving Joda-Time migration

## 1. Establish authority and the contract

Record exact target, actual compile dependencies, module/consumer ownership,
caller profiles, supported products and whether an SDK/BOM update is authorized.
Use the selected product's API mapping ([Jira](jira/api-mapping.md),
[Confluence](confluence/api-mapping.md)) only for the named signatures; inspect other
producers rather than inventing replacements. Preserve public app method names,
serialized property names and storage schemas even if they mention Joda.

For each reachable use record old operation, inputs, output, exception behaviour,
zone/offset, clock, precision and proposed replacement. Include executable
configuration, generated adapters, transitive libraries and test scaffolding.
Freeze independent historic examples and assertions **before** editing. A round
trip where both ends changed does not prove compatibility. Do not change answers
or silently narrow supported input formats to make a new parser pass.

If a required SDK/BOM change is outside authority, ask. An old POM pin alone is
not a ban on updating it. If the caller explicitly requires the old SDK, leave
host API expressions whose replacement needs the target SDK untouched and record
each unresolved boundary. Migrate the ones whose mapped replacement compiles
against the old SDK, as for the removed Confluence core members. If a boundary
stays unresolved, safe owned-code work is possible only if partial work is
authorized. Follow the caller's blocker/stop policy; do not make a full-success
claim from a partial diff.

When authority is scoped to named modules or a module-specific product API version
property, point only that scope at the target API and migrate the host calls it
compiles. Leave other modules' SDKs unchanged, migrate those of their calls
whose mapped replacement compiles against the module's own SDK and record the
rest as `unsupported`, with member and file.

## 2. Migrate app-owned operations

Choose the smallest type expressing the existing meaning:

- `Instant`: timeline point; `OffsetDateTime`: numeric offset and local fields;
  `ZonedDateTime`: regional rules, DST or recurring wall-clock operations.
- Local types: date/time fields without a timeline identity. Do not invent a
  zone to convert them through an instant merely to change libraries.
- `Duration`: elapsed time; `Period`: calendar components; `ChronoUnit` for
  justified totals. `Period.getDays()` is not total days across months.
- `Date.from(instant)` / `date.toInstant()` at surviving `java.util.Date` APIs.
  A product's own same-named date class is not automatically a Joda type.

For a boundary documented to accept only ISO timestamps with explicit offsets:

```java
// Before
return DateTime.parse(text).getMillis();
// After: only after verifying the accepted grammar and error contract
try {
    return OffsetDateTime.parse(text).toInstant().toEpochMilli();
} catch (DateTimeParseException invalid) {
    throw new IllegalArgumentException("Invalid timestamp", invalid);
}
```

This example is **not** a universal replacement for `DateTime.parse`. If the app
accepted dates without times, offsets without colons, default zones or alternate
fractions, preserve those using explicit formatters/defaults and tests. Do not
restrict callers based on a single literal observed in source.

### Parsing, output and errors

- Audit accepted grammar, fallback order, missing fields and trailing text.
  Joda and Java patterns differ: year versus year-of-era/week-year, `y/u/Y`,
  `s/S`, `M/m`, offset letters and fraction widths need contract tests.
- Specify locale and resolver policy deliberately. Default `SMART` resolution
  may normalize invalid dates; lexical leniency and calendar leniency differ.
  No blanket strict/lenient choice is safe for all historical inputs.
- Keep fixed JSON/storage strings or numeric/array shapes, epoch units, offset
  spelling, fractional digits and persisted-data readability. `toString()` is
  not a replacement for a wire formatter merely because the result is ISO-like.
- `DateTimeParseException` extends `DateTimeException`, not
  `IllegalArgumentException`. Trace catches, serializers and framework mappings.
  Preserve null/empty fallback, domain exception or HTTP status/body where it is
  part of the app contract. Keep error-translation scope narrow and preserve the
  cause. Do not catch all runtime exceptions or replace invalid dates with now.
- Zone lookup and field/conversion failures may be other `DateTimeException`
  subclasses. Null and overflow are separate. Do not broaden old catch behaviour
  unintentionally; exception messages can contain sensitive input.
- Joda overflows silently outside the signed 64-bit epoch-millisecond range
  (around years -292275055 and 292278994) and returns wrapped values. That is
  not behaviour to preserve: when the replacement rejects such inputs through
  the operation's existing invalid-input contract, record the difference as a
  skipped candidate, not a blocker. Inputs inside that range still need parity.

### Clock, precision, zones and calendar behaviour

- Null handling is operation-specific: some Joda object constructors mean now,
  a null zone can mean default, and nullable range bounds can mean unbounded.
  Explicitly preserve each rule; no global null-to-now or null-to-zero rewrite.
- Preserve milliseconds versus seconds and deliberate truncation, including
  negative instants. Java `now()` can introduce nanoseconds. Use an injectable
  `Clock` for reproducible tests; Joda's global clock override does not control it.
  Retain monotonic timing for durations/metrics rather than wall-clock time.
- Preserve instant versus local fields when changing zones. A fixed offset does
  not identify future regional DST rules. Keep user/server default-zone policy;
  do not assume all legacy custom IDs are accepted by `ZoneId.of`.
- Java local-to-zone resolution may shift a nonexistent DST time where legacy
  construction rejected it. Inspect zone rules or use justified strict resolution.
  For overlaps preserve earlier/later/supplied-offset or rejection policy.
- Calendar `plusDays(1)` may span 23 or 25 hours; `plusHours(24)` is different.
  Test leap days, month/year end, all weekdays and week-year boundaries. Joda
  `withDayOfWeek` aligns within its ISO week, not always `previousOrSame`.
- Preserve range inclusion (Joda intervals start-inclusive/end-exclusive),
  negative rounding, threshold equality, component versus total units, immutable
  result reassignment, comparator/equality semantics and map keys. Timeline
  equality need not equal offset/zoned representation equality.
- Do not copy one product's API mappings or product-specific constraints into the
  other.
  Custom chronologies, human-readable period text and third-party converters need
  their own tested design, not a generic Java type rename.

## 3. Adapt product API boundaries and rebuild

A method's return type and a field's type are part of their JVM descriptors.
Even unchanged source names can fail with `NoSuchMethodError`/`NoSuchFieldError`.
Update parameters, return consumers and formatter calls according to the exact
API, then update the actual compile-time SDK/BOM **and relevant bundled-plugin producer
dependencies** in authorized scope and clean rebuild every consumer. Updating
the core API artifact alone does not update separately versioned plugins such as
GreenHopper, Development Status or Team Calendars. Merely changing
AMPS runtime is insufficient.

Read all relevant rows of the product's inventory ([Jira](jira/api-inventory.tsv),
[Confluence](confluence/api-inventory.tsv)), regardless of
producer. Adapt generic arguments, element casts and loops;
the erased member may still link. Update callback implementations, interface
methods, mocks and protected overrides so the host invokes the new descriptor.
Use each exact target type: `ZonedDateTime` and `LocalDate` are not interchangeable
with `OffsetDateTime`, and `TemporalAmount` does not promise a concrete subtype.
Include nested serializer registrations but do not rename surviving Date-based
adapters merely because their names contain `DateTime`.

```java
// Before, old Jira API
long millis = Dates.fromISODateTimeString(text).getMillis();
// After, target Jira API
long millis = Dates.fromISODateTimeString(text).toInstant().toEpochMilli();
```

Retain host parser/formatter contracts where the target still provides them; do
not bypass them with a handwritten parser to avoid upgrading the SDK. Do not
introduce reflection or cross-version shims: the migrated binary targets the new
major version, not the previous one. Jira attachment signatures require real
workflow/serialization tests beyond signature inspection.

When partial work is explicitly allowed under an old-SDK constraint, report:
which owned operations were repaired; which host calls remain unchanged; the
exact required producer version/signatures; and the manual completion steps
above. That artifact is **not deploy-ready** for those features. Keep required
migration blockers distinct from runtime checks delegated to another owner.

### Jira Software payloads and existing configuration

When Jira Software APIs or REST clients are present, load
[software-contracts.md](jira/software-contracts.md). Sprint `startDate`/`endDate` requests
require full dates, seconds and explicit offsets even if public Java entrypoints
retain their signatures. Fix outgoing clients (including non-JVM clients), preserve
the intended instant and use a formatter that cannot omit zero seconds. Do not
apply this grammar to Core `Dates` or working-days date-only requests.

Keep strict new working-days requests separate from compatibility reads of existing
board configuration. Do not rewrite persisted dates/zones as collateral migration.
Verify Smart Commit property names, optional/null/full/partial-update handling,
calendar-day arithmetic and documented fallback behavior on the actual target.

## 4. Remove dependency reliance or justify private legacy packaging

After source migration, inspect direct/transitive usage, adapters, configuration,
reflection and supported legacy paths before removing Joda dependencies/imports.
Do not remove test-only Joda needed to compare historical behaviour. If unchanged
old-API source still needs Joda to compile, keep its compile dependency with a
clear unresolved finding; removing it is not a successful migration.

When the compile SDK still declares a Joda-typed overload next to the replacement
the code now calls, the compiler needs Joda's types to resolve the call although
the called member has none. Confirm that case: the compiled class has no
`org/joda` reference. Then keep the dependency at `provided` scope, do not embed
it and record why it stays; it is not an unresolved finding. If no source needs
Joda to compile, remove the dependency. In both cases, once no class in the
bundle references Joda, remove the `org.joda.*` clauses from `Import-Package` and
confirm the built manifest imports no `org.joda` package.

An unavoidable legacy library may retain private Joda if upgrade/replacement is
not feasible within scope. Record the dependency, reachable path, alternatives
and why this exception is necessary. The skill handles this scoped work itself:

1. Select a version from the app's dependency/security policy or verified resolved
   management, not a hardcoded skill default. Plain libraries declare the consumer
   dependency contract; the packaging plugin owns private embedding.
2. Follow existing AMPS/bnd packaging. Verify the built artifact actually includes
   required classes/JARs and the correct `Bundle-ClassPath`; Maven compile scope
   alone is not proof. Audit any `org.joda.convert` requirement separately; one
   product's availability or removal says nothing about the other's.
3. Keep private Joda out of exported packages, public app interfaces, OSGi services,
   host callbacks and other shared Java boundaries. JSON/wire compatibility is a
   different contract from Java classloader identity.
4. Inspect unfolded imports/exports and reachable adapters. An exclusion and an
   optional import are different: do not make required imports optional or delete
   them to hide missing classes. Do not modify the product's public exports.
5. Invoke the real retained legacy path on the target. Private Joda can repair
   private library usage; it cannot resurrect changed or removed host method/field
   descriptors or make classes from two classloaders identical.

In-scope shared modules must be assessed with their consumers. Do not edit an
out-of-scope plugin or assume another product exports a library; report required
consumer work with its owner/path.

## 5. Verify and hand off

Run the smallest applicable module/reactor build with caller profiles, unit and
contract tests, then clean packaging and inspect the actual output. Ensure the
intended target API was used for repaired host calls, not a transitive baseline.
For a call repaired under a pinned old SDK, confirm with `javap -s` that the
target artifact declares the same descriptor.
Test plugin enablement **and** feature invocation on the exact target, unless the
caller explicitly delegates runtime validation. Inspect logs for primary failures.

Verify relevant null/invalid/blank values, historical formats, fixed serialized
output, units, fractional precision, leap dates, default/user zones, DST gaps and
overlaps, arithmetic/range boundaries and persisted read-back. Exercise actual
application parsers/catches/serializers, not only equivalent JDK snippets.

Record changed files and per-use mappings; commands and results; before/after
contracts; dependency/manifest evidence; private exceptions; out-of-scope consumers;
and unresolved or deferred work with owner/next action. Honor the caller's existing
report schema/path; otherwise write `.migration-state/evidence/<product>-joda/result.md`.
Do not equate unit tests, a flat JVM classpath, a source scan or a successful build
with product/OSGi validation, or a manual example with a skill-driven migration.
