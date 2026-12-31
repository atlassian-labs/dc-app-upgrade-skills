# Jira 12 Commons Collections mapping

## Exact API inventory

Use [api-inventory.tsv](api-inventory.tsv) for all declarations: **77 artifact
observations / 39 distinct changes** for **11.3.7 → 12.0.0**. The `artifact`
column distinguishes Jira API (15), Core (23) and WAR (39); repeated classes retain
their provenance. Both GreenHopper API/plugin pairs were scanned and yielded zero
matching public/protected declarations, not zero private CC3 usage.

Scope: accessible public/protected declarations, including nested owners, fields,
generic signatures and direct hierarchies. This is static evidence, not
runtime coverage of every member. For other versions, verify the app's relevant
used declarations against the actual producer artifacts; no full product scan
is required. Search by owner/member even without an explicit CC3 import.
Descriptors, generic signatures, fields and direct hierarchies are separate
contracts. Visibility/export observations do not establish supported extension
points or runtime behavior; review ambiguous overloads instead of guessing.

## Adaptation rules and exceptions

| Change | Required adaptation |
|---|---|
| CC3 `MultiMap` → CC4 `MultiValuedMap` (including `MapUtils.invertMap`) | Preserve key count with `keySet().size()`, missing-key behavior and grouped iteration via `asMap().entrySet()`; CC4 `size()` counts mappings. |
| CC3 maps, predicates and transformers | Follow exact target types/generics in the TSV; adapt producers, consumers, callbacks and overrides rather than globally replacing packages. |
| `PluginVelocityResourceLoader.init` / `commonInit` | `ExtendedProperties` → **`org.apache.velocity.util.ExtProperties`**, not CC4. |
| `ListEventTypes.getAssociatedWorkflows(EventType)` | **Jira's own `com.atlassian.jira.util.collect.MultiMap<String,ActionDescriptor,List<ActionDescriptor>>`**, not CC4 `MultiValuedMap`. |

Clean-rebuild changed API consumers against their authorized target SDK. An old
SDK in a different module does not prohibit an independently authorized update.
Do not hide calls, replace host implementations or use reflection to retain an
incompatible descriptor. Jira-specific code uses host CC4 **provided**; shared
product-neutral code uses **compile** (4.4 for the verified target). Never embed
CC4 in Jira. Follow [migration.md](migration.md) for dependency ownership,
behavioral checks, exceptional private CC3 and runtime verification.
