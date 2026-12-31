---
name: joda-migrate
description: Diagnose and migrate Jira 12 or Confluence 11 Maven apps from Joda-Time to java.time, across the core product and its bundled plugins. Select for owned Joda use, changed Jira Dates, attachment, Sprint, Development Status or GreenHopper APIs, changed Confluence search date range, CQL or Team Calendars APIs, generic/callback incompatibility, or Sprint REST date payloads. Preserve contracts and rebuild against the selected producers.
metadata:
  version: 0.2.0
---

# Joda-Time migration for Jira 12 and Confluence 11

AI-guided, behaviour-preserving migration in the app owner's repository; no
blanket type-replacement recipe. Target **Jira 12 or Confluence 11 only**, with
the product and exact version supplied by the caller. Do not apply one product's
mappings to the other or promise binary compatibility with the previous major
version. Honor module scope, assess/apply/verify phase, Maven
profiles and explicit SDK constraints. Never commit, push or widen scope implicitly.

Prefer `java.time` for app-owned code, including in-scope embedded libraries.
Private Joda is an exception for an unavoidable legacy dependency, not a repair
for a changed or removed host method/field descriptor. Private types must not cross host
APIs, exported Java interfaces, OSGi services or callbacks. Existing bundling
capabilities need their own applicability check; do not assume they support Joda.

Each product has its own references. Load only the selected product's:

| Target | API mapping | Inventory |
|---|---|---|
| Jira 12 | [jira/api-mapping.md](references/jira/api-mapping.md) | [jira/api-inventory.tsv](references/jira/api-inventory.tsv) |
| Confluence 11 | [confluence/api-mapping.md](references/confluence/api-mapping.md) | [confluence/api-inventory.tsv](references/confluence/api-inventory.tsv) |

## Discover before editing

1. Resolve the exact target and **actual compile-time API** from POMs, effective
   configuration and caller profiles. A runtime version property is not a compiler
   dependency. An old declared SDK is not itself a prohibition on upgrading it;
   an explicit caller restriction is. Ask for authorization if changing a shared
   SDK/BOM would exceed scope.
2. Inspect in-scope JVM source, dependency declarations, generated adapters and
   embedded libraries. Search `org.joda.time`, `joda-time` and serializers; for
   Jira also `Dates`, Sprint, `com.atlassian.greenhopper` and
   `com.atlassian.jira.plugin.devstatus`; for Confluence also `DateRangeQuery`,
   `Time.DATE_TIME_FORMATTER`, `com.atlassian.querylang` and
   `com.atlassian.confluence.extra.calendar3`; and every relevant owner/member in
   the product's inventory. Check its availability column (`12.0.0` for Jira,
   `11.1.0` for Confluence)
   before applying a mapping. Trace calls, constructors, fields,
   generic arguments/casts, subclasses, overrides and callback implementations.
   No direct Joda import is required for an affected consumer. Resolve symbols;
   comments and same-named app classes alone are not findings. Trace executable
   configuration/reflection and separate test-only dependencies. For Jira, inspect REST
   clients in any language for Sprint dates and working-days payloads; Java
   signature scans cannot discover a changed HTTP input contract.
3. Establish old/target signatures including nested classes and protected members
   (`javap -protected -s`, and generic `Signature`/class declarations) from **each
   actual producer**. The core API artifact does not cover bundled plugins such
   as Team Calendars; for Jira, neither it nor the base WAR covers Jira Software.
   Use the product's API mapping for each producer's coordinates; derive
   plugin versions from the selected distribution/app POM, never substitute latest.
   Verify host public-package inclusions **and** exclusions and bundled-plugin
   `Export-Package`; presence in a JAR does not establish an accessible API or
   supported extension point. Resolve missing artifacts via configured repositories
   before declaring a blocker. Do not guess credentials or another product's
   snapshot. If relevant producer artifacts are unavailable, report incomplete
   coverage, not an unaffected app. Milestones can differ.
4. Inspect effective dependencies (`help:effective-pom`, `dependency:tree`) and
   the built artifact: folded manifest headers, imports/exports, embedded classes,
   nested JARs and `Bundle-ClassPath`. If a POM cannot load, inspect its parent/BOM
   first; failed discovery is not a clean scan. Plain libraries need consumer
   contracts, not invented AMPS configuration. Report out-of-scope consumers.
   Maven resolves a relative `-Doutput` or `-DoutputFile` against a POM's
   directory, not the shell's working directory, and `dependency:tree` writes its
   file once per module. Pass an absolute path, with `-DappendOutput=true` for
   `dependency:tree` in a reactor so that later modules do not overwrite it.
5. Inventory input/output contracts: accepted grammar, locale, nulls, default
   zone/clock, epoch units, precision, DST, calendar arithmetic, equality and
   persisted data. Trace error handlers too: `DateTimeParseException` is not an
   `IllegalArgumentException`. Identify fixed examples/tests before rewriting.
6. Classify the earliest relevant failure with
   [diagnostics.md](references/diagnostics.md). Distinguish observed product
   behaviour, API signatures, JVM-only evidence and unverified hypotheses.

Write evidence to the caller's requested location, otherwise
`.migration-state/evidence/<product>-joda/discovery.md` (`jira-joda` or
`confluence-joda`): module/source locations,
resolved versions, signatures, export/packaging evidence, behavioural contracts,
applicability and gaps. Do not copy credentials, signed URLs or customer payloads.

## Decide

- **applicable:** confirmed owned Joda usage or legacy dependency requiring
  remediation for the target, or an affected product date descriptor, generic,
  callback/override or Jira Software REST payload used by the app.
- **already-compatible:** relevant target signatures, generic/implementation and
  wire contracts satisfied, with no unjustified host reliance; retained private
  Joda has verified ownership, packaging and contracts.
- **not-applicable:** complete inspection finds no relevant runtime use.
- **uncertain/blocked:** missing scope, artifacts, contract intent or authority.
  Ask rather than guess. An uninspected dependency is not a clean result.

Stop on assessment-only requests or when nothing actionable remains. Otherwise
load [migration.md](references/migration.md) and the product's API mapping.
If the caller pins the old compile SDK, migrate host calls whose replacement, as
named by the product's mapping, compiles against that SDK. Leave the other
incompatible host calls unchanged and, when any remain,
report the required rebuild and incomplete outcome, not a successful full
migration. Safe independent work may proceed only under the caller's partial-work
and blocker policy. Do not hide an unresolved selected API finding as a clean skip.

Authority can be scoped to named modules or to a module-specific product API version
property. Inside that scope, affected host calls are applicable: change only that
dependency and migrate them with the rest. Outside it, migrate the calls whose
mapped replacement compiles against that module's own SDK and record each
remaining call as `unsupported`, with member and file, in the evidence and the
caller's skipped candidates.

Work from the app's source and resolved dependencies. Report build, semantics,
packaging and product runtime checks separately; honor caller-owned runtime
validation without treating that delegation itself as a migration blocker.
