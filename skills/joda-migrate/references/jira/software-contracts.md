# Jira Software behavior and wire boundaries

Use this checklist when assessing Sprint and working-days consumers. Confirm each
contract on the selected Jira version before changing payloads or persisted data;
the `12.0.0` availability in [api-mapping.md](api-mapping.md) covers Java declarations,
not endpoint behavior. Compilation and signature checks do not verify REST or
persisted-data compatibility.

## Boundary-specific types and behavior

- In 12.0.0, Core `Dates`, Sprint and the changed Development Status APIs use
  `OffsetDateTime`. `WorkingDaysConfig`, `IssueStatusHistoryCallback`, `DateUtils`
  and `DayIterator` use other `java.time` types (`LocalDate`, `ZonedDateTime`,
  `ZoneId`); follow each declaration rather than one replacement type.
- Preserve nullability explicitly; do not call `toInstant()` on a nullable result.
  Preserve both the instant and numeric offset when converting to `OffsetDateTime`.
  It does not retain a region ID; preserve that separately if future rules matter.
- Compare sprint timestamps as instants, not just local fields or offset equality.
  Preserve calendar-day semantics across DST; do not flatten a day into 24 hours.
- Smart Commit JSON remains `timestamp`, not a newly invented `commitTimestamp`.
  The documented missing source-commit date fallback is current time; do not
  remove it accidentally when changing Java types.
- Keep Core `Dates` formatting (`uuuu-MM-dd'T'HH:mm:ss.SSSZ`) separate from Sprint
  formatting (`uuuu-MM-dd'T'HH:mm:ss.SSSXXX`). The output offset spelling differs.

## Sprint REST requests: stricter grammar, unchanged public Java entrypoints

Inspect all language clients producing `startDate` / `endDate` for create,
full update and partial update at `/rest/agile/1.0/sprint[/{sprintId}]`. Inspect
`SprintBeanTransformer` and `SprintCreateBean` / `SprintBean` at this boundary.
A private parser can change without a public method-descriptor change; inspect
request handling separately. Do not apply these rules to Core `Dates`, attachments,
version-date requests or every parser in the app.

The target request contract is:

```text
uuuu-MM-dd'T'HH:mm:ss[.fraction](Z | +HH:MM | -HH:MM | +HHMM | -HHMM)
```

- Full calendar date, uppercase `T`, hours/minutes/**seconds**, explicit offset.
- Optional dot plus 1–9 fractional digits; truncate to milliseconds, including
  pre-epoch values. Preserve the supplied instant and offset.
- Offset hours/minutes within -18:00 through +18:00. No offset seconds, bracketed
  region, fractional offset or implicit server timezone.
- Strict calendar/time validation: reject impossible dates, leap seconds,
  `24:00:00`, whitespace, trailing content, empty or overlong fractions.
- `null` remains optional subject to existing business validation. Full-update
  omitted/null clearing and partial-update omitted-field retention differ; do
  not treat all omitted/null dates as now or overwrite them unconditionally.
- Invalid dates follow the existing validation/HTTP-400 path. Verify actual status
  and response bodies; do not change app-facing error handling accidentally.

### Repair client payloads without shifting time

| Legacy input/use | Required decision/change |
|---|---|
| `2024-02-29`, `2024-02`, `2024` | Expand intended missing date/time fields using the previous effective zone; do not blindly append UTC |
| `2024-W01`, `2024-060` | Convert ISO week / ordinal date to calendar date, then supply intended time/offset |
| `2024-02-29T12:30:45` | Resolve local time in the intended region including DST, then emit offset |
| `2024-02-29T12Z`, `...T12:30Z` | Supply seconds and other missing fields explicitly |
| `...T12.5Z`, `...T12:30.5Z` | Expand fractional hours/minutes, not milliseconds |
| `...T12:30:45,123Z` | Use a dot for the seconds fraction |
| Offset `+02` | Emit `+02:00` or `+0200` |
| Offset `+02:00:30` | Convert the instant to a supported offset; removing `:30` shifts the instant |
| Lowercase `t` / `z` | Emit uppercase separators |
| `OffsetDateTime.toString()` | Use a formatter always emitting seconds; the default may omit zero seconds |
| `ZonedDateTime.toString()` | Explicitly format offset without bracketed region ID |

Do not label every rejected input newly incompatible. Test offsets beyond the
JDK range, fractional offset seconds, impossible dates and other malformed forms
through the actual legacy path, not only Joda parsing in isolation.

A suitable producer when the application zone is explicit:

```java
DateTimeFormatter wire = DateTimeFormatter.ofPattern(
        "uuuu-MM-dd'T'HH:mm:ss.SSSXXX", Locale.ROOT);
String text = wire.format(instant.atZone(applicationZone).toOffsetDateTime());
```

Sprint response output uses exactly three millisecond digits, UTC `Z` or numeric
colon offsets. For example `2024-02-29T12:30:45.123456789+0200` becomes
`2024-02-29T12:30:45.123+02:00`. Preserve existing JSON field names.

## Working-days: requests are not stored-configuration migration

The documented existing internal endpoints
`/rest/greenhopper/1.0/rapidviewconfig/workingdays/nonworkingday/add` and
`.../remove` accept `iso8601Date` as full **date-only `yyyy-MM-dd`**. Do not send
Sprint timestamps, reduced/week/ordinal dates, time or offset. Audit existing
consumers; this is not advice to introduce new dependency on an internal endpoint.

Existing persisted non-working-day strings use a compatibility reader: covered
reduced/calendar, ordinal and ISO-week forms are not automatically rewritten.
Do not mass-normalize stored data merely because new request validation is strict.
Persisted aliases `EST`, `MST`, `HST`, `ROC` retain documented regional mappings
(`ROC` → `Asia/Taipei`); unknown IDs reject rather than silently becoming GMT.
Do not promise identical historical timezone database rules across Joda and JDK.

Working-days `/rates` and `/period` omitted query dates retain current-server-time
fallback at millisecond precision. Do not synthesize dates to hide an assumed NPE.

## Verification checklist

Exercise outgoing payloads and actual target endpoints with UTC, positive/negative
and compact offsets, zero seconds, fractions, pre-epoch dates, invalid inputs,
null/full/partial updates, DST and date-order/state rules. Test upgraded boards
with existing non-working days and aliases, not only freshly created configuration.
Test nonempty generic containers and host invocations of app callbacks/subclasses.
Separate evidence for API signatures, Java behavior, wire contracts and actual
OSGi/runtime integration; report any untested boundary explicitly.
