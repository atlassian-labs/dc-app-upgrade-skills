# Joda failure diagnosis

Signatures below are sanitized examples. Diagnose the earliest cause, not a
later REST 404, disabled-plugin message or initialization cascade.

| Evidence | Meaning / action |
|---|---|
| Missing Maven dependency version for `joda-time:joda-time` | Inspect inherited management and actual consumers. Do not conclude that the app no longer needs the dependency because the POM cannot load |
| Compiler cannot access `org.joda.time.DateTime` | An owned expression or a stale producer signature still needs Joda. Inspect resolved API and old overloads before deleting dependencies |
| `cannot access DateTime` with `class file for org.joda.time.DateTime not found`, at a call to a member that has no Joda parameter, return or field type, such as Confluence 10 `DateRangeQuery.Builder.fromDate(Date)` | A same-named overload in the compile SDK is Joda-typed. Keep Joda on the compile classpath only, at `provided` scope, until the compile SDK no longer has that overload. If the member itself takes, returns or is a Joda type, as Jira 11 `Dates.fromISODateTimeString` does, it is an API boundary: adapt the call and rebuild against the target API, as in the row above and the `NoSuchMethodError` rows below |
| `cannot find symbol getMillis()` on an `OffsetDateTime` | The API changed and consumers still use Joda operations. Adapt them with preserved units/meaning |
| OSGi unresolved `org.joda.time` import | Built bundle needs a provider the selected host does not export. Migrate owned code or verify a justified private legacy dependency; presence in the WAR is insufficient |
| `NoClassDefFoundError: org/joda/time/DateTime` | Execution reached a missing class. Optional imports can delay an enablement problem until invocation. Inspect first initialization cause and dependency ownership |
| `NoSuchMethodError: 'org.joda.time.DateTime com.atlassian.jira.rest.Dates.fromISODateTimeString(java.lang.String)'` | Old consumer expects the old return-type descriptor. Adapt and rebuild against the target API; bundling Joda cannot add that descriptor |
| `NoSuchFieldError` mentioning `Dates.ISO_DATE_TIME_PARSER` and a Joda formatter | Field name survives but its JVM type changed. Recompile and adapt formatter use; a field lookup by name alone misses this incompatibility |
| `UnsupportedTemporalTypeException: Unsupported field: Year` at a call on Jira 12 `Dates.ISO_DATE_TIME_PRINTER` | The migrated code formats a bare `Instant`, which compiles. The printer needs date, time and offset fields: format an `OffsetDateTime` or `ZonedDateTime`, as the [Jira mapping](jira/api-mapping.md) shows |
| `NoSuchMethodError` or `NoSuchFieldError` for a member with no counterpart in the target, such as a Joda overload of Confluence `DateRangeQuery.Builder` or `Time.DATE_TIME_FORMATTER` | The member was removed. Use the replacement the product's mapping names, a surviving member or app-owned code; where it names none, confirm one separately. Private Joda cannot bring the member back |
| `AbstractMethodError` when the host invokes a callback/override | The app implementation still has an old descriptor even if its class loaded. Adapt implemented interfaces/protected overrides and rebuild against the owning producer |
| `ClassCastException` from Java `LocalDate` to Joda `LocalDate` after a collection getter | Generic `Signature` changed while the erased descriptor still links. Update element types, casts, loops, comparators and generated bridges; test nonempty containers |
| Sprint REST rejects formerly accepted dates with validation/400 | Check full calendar date, seconds, explicit offset and client serializer against [software-contracts.md](jira/software-contracts.md). Do not generalize this grammar to Core `Dates` or working-days |
| `LinkageError: loader constraint violation` involving private Joda | Different classloaders own nominally identical types crossing a host/shared API. Keep legacy classes private and migrate the boundary, not the host's exports |
| Unresolved `org.joda.convert` after private bundling | Inspect the actual legacy dependency/converter requirements and target export evidence. Do not infer one product's Joda-Convert policy from the other's or add it unconditionally |

## Behaviour regressions after a successful build

- `DateTimeParseException` is not an `IllegalArgumentException`. Trace old catches,
  framework mappings and validation fallbacks; preserve the error response.
- Default `SMART` resolution can normalize an invalid calendar date. Specify
  the contract's resolver policy rather than globally choosing strict or lenient.
- A successful local parse may discard an offset. Compare instants and stored
  outputs, not only success or local fields.
- Different fractions, `Z`/numeric offset spelling or seconds instead of
  milliseconds can break persisted/REST consumers despite equal dates.
- A DST gap may be shifted by Java where legacy construction rejected it. An
  overlap can choose a different offset. Test local inputs under the actual zone.

## Evidence and partial completion

Record exact target/API/dependency versions, source locations, sanitized earliest
errors, actual commands and results. Separate compile, package wiring, binary
linkage, behaviour and product runtime evidence. JVM-only tests do not verify OSGi.

If the caller forbids the new compile SDK, every host boundary whose replacement
exists only in that SDK remains unresolved.
List each one's location, old/target signatures and required target rebuild as remaining
work. Honor `on_blocker: stop` or equivalent; do not silently report a complete
migration. A caller delegating runtime tests is different: report that verification
as deferred to its owner, not a code-migration blocker by itself.
