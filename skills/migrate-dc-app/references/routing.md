# Migration routing inventory

Use this inventory after reading only each available entrypoint's `name` and
`description`. Inspect concrete source, build, descriptor, and scanner
signals before loading a leaf skill. A framework or dependency being present
is an inspection signal, not proof that migration is required.

Apply [scope.md](scope.md) to every requested module. The scope column below
routes assessment; each leaf defines its supported edits and prerequisites.
Keep source, dependency, and runtime evidence distinct.

| Family and capability | Scope | Select when inspection finds | Skip or classify as already compatible when |
|---|---|---|---|
| Transformerless plugin conversion, `transformerless-plugin-conversion` | Plugins | An authoritative AMPS descriptor/configuration lacks either `Atlassian-Plugin-Key` or `Spring-Context`, establishing the legacy transformed-plugin path | Both headers are present, or the plugin already has `Atlassian-Plugin-Key`, its Spring XML under `META-INF/spring/`, and no legacy `<component>`/`<component-import>`/`<module-type>` declarations (`already-compatible` even without `Spring-Context`); ambiguous product/configuration is `uncertain`, not a clean skip |
| Repackaged Commons Lang, `commons-lang-migrate` | Plugins and libraries | Executable application Java imports or fully qualifies `com.atlassian.gzipfilter.org.apache.commons.lang` | Only comments, strings, tests, or protected expectations mention it |
| Confluence Bandana storage, `confluence-bandana-migrate` | Confluence 11 plugins and in-scope libraries | Executable code, a descriptor, Spring XML or built classes reference `com.atlassian.bandana` or `com.atlassian.confluence.setup.bandana`; the built manifest imports either package; executable code looks Bandana up by class name or the `bandanaManager` bean name; or a Confluence 11 failure names a Bandana class. An `<xstream-security>` module is an inspection signal only together with one of these | No such reference in source and in the scanned built jar; a bridge package that the skill's bridge verification accepts, while the app still ships a release for 10.2; Bamboo's `com.atlassian.bamboo.bandana`, Confluence Cloud and Jira targets are not this capability's; comments and prose do not count |
| Confluence PropertySet, `confluence-propertyset-migrate` | Confluence 11 plugins and in-scope libraries | Executable code, a descriptor, Spring XML, a build file or the built manifest references `com.opensymphony.module.propertyset`, `ConfluencePropertySetManager`, `ConfluenceUserPropertySetFactory`, `UserAccessor.getPropertySet(ConfluenceUser)`, the `propertySetManager` or `propertySetFactory` beans or `com.atlassian.user.properties`, or a Confluence 11 failure names them | No such use. An `opensymphony:propertyset` jar that the app bundles for its own data is not a signal; other products are out of scope |
| Confluence persistence DAOs, `confluence-dao-migrate` | Confluence 11 plugins and in-scope libraries | Main or test code, a descriptor, Spring XML, a POM, a bnd file or a manifest `Import-Package` names a persistence type that Confluence 11 removes or holds internal: the DAOs in `com.atlassian.confluence` `*.persistence` packages (for example `SpaceDao`, `PageDao`, `SpacePermissionDao`, `CustomContentDao`, `AttachmentDao`), the Hibernate classes beside them, `com.atlassian.hibernate`, or another internal type the skill lists (for example `AncestorsDao`, `ImageDetailsDao`, `DefaultLabelManager`, `AttachmentManagerInternal`), including calls to `getAttachmentDao()` or `getCopier(..)`; code looks a DAO up by bean name (`spaceDao`, `pageDao`, `spacePermissionDao`, `hibernateAttachmentDao` and others), directly or through a constant; or a Confluence 11 compile failure names one of these types. Uses with no replacement on both versions still select it; the skill reports them | No such reference; an app's own class with a DAO-like name, public types that stay in the same packages (for example `CommentDao`, `HibernateContentQueryFactory`), comments, and bean-name strings that never reach a lookup do not count; hits in `com.atlassian.confluence.content.render.xhtml.migration` belong to the separate wiki conversion migration and removed `PageManager` members are not this capability's; Confluence 9.x, Cloud and Jira targets are out of scope |
| Confluence 11 PageManager and CommentManager removals, `confluence-page-manager-migrate` | Confluence 11 plugins and in-scope libraries | Main or test code calls a `PageManager`, `CommentManager` or other `ContentEntityManager` member that Confluence 11 removes (`countCurrentPages`, `countDraftPages`, `countCurrentBlogs`, `countDraftBlogs`, `countPagesWithUnpublishedChanges`, `countBlogsWithUnpublishedChanges`, `getBlogPostCount`, `getPermissionPages`, `getUndefinedLinks`, `refreshPage`, `spaceHasBlogPosts`, `getPreviousVersionsOfPageWithTaskId`, `getRecentlyAddedEntities`, the three-argument `getPageComments` or `getRecentlyAddedBlogPosts`, or `ITERATE_ALL`); a template, script, reflective call, string or bundled class in the built jar names one on a manager or an object of unknown type; or a Confluence 11 compile error or `NoSuchMethodError` names one | No such call in source or in the built jar's classes; an app's own method of the same name, a call on a removed DAO (`PageDao`, `BlogPostDao`, `AbstractPageDao`, `ContentEntityObjectDao`), other Confluence 11 removals, Confluence 9.x, Confluence Cloud and Jira targets are not this capability's; comments and Javadoc do not count. An app that implements or wraps one of the managers, or uses `PageManagerInternal`, `CommentManagerInternal` or `ContentEntityManagerInternal`, is `BLOCKED` by the skill, not a clean skip |
| Confluence atlassian-user packages, `confluence-atlassian-user-migrate` | Confluence 11 plugins and in-scope libraries | Executable code, a descriptor, Spring XML, a Velocity template or a build file references `com.atlassian.user.util`, `.configuration`, `.cache`, `.security.authentication` or `.properties`, or a subpackage of one; the built manifest's `Import-Package` or `DynamicImport-Package` names one of them; `DynamicImport-Package` has a `com.atlassian.user` wildcard; or a Confluence 11 failure names one (for example `missing requirement ... osgi.wiring.package=com.atlassian.user.util`). An `Import-Package` wildcard over `com.atlassian.user` is a signal only together with one of these | No such reference outside comments and Javadoc in main code, descriptors, build files and the built manifest; test sources alone do not count; a passing Confluence 11 compile does not clear it, because classes of the hidden packages are still on that compile classpath (all of them in 11.0.0, some in 11.1.0); `com.atlassian.user`, `.repository`, `.search.*` and `.security.password` stay exported and are not a signal, nor is a bare class name such as `FileUtils` or `Assert`; PropertySet use with no hidden package belongs to the separate PropertySet migration and `com.atlassian.confluence.user.persistence.dao.hibernate` to the separate Confluence DAO migration; Confluence 9.x, Cloud and Jira targets are not this capability's |
| Joda-Time, `joda-migrate` | Jira 12 and Confluence 11 plugins and in-scope libraries | Executable Joda usage, legacy dependency reliance or a changed or removed product date API confirmed against the exact target; check compile-SDK authority | No relevant use, or target APIs and verified private dependency contracts already satisfy the target; do not apply one product's mappings to the other |
| Jira Commons Collections 4, `jira-collections4-migrate` | Jira 12 plugins and their in-scope shared libraries | Executable CC3 usage, a confirmed changed Jira API signature, or collection dependency/linkage failures; assess before bundling | No relevant usage, or verified host-owned CC4 and compatible API calls; other product plugins are out of scope and shared consumers may need separate packaging work |
| Confluence wiki and XHTML conversion, `confluence-wiki-conversion-migrate` | Confluence 11 plugins and in-scope libraries | Main or test code, a descriptor, Spring XML or built classes reference `com.atlassian.confluence.pages.wysiwyg.ConfluenceWysiwygConverter` or `DefaultConfluenceWysiwygConverter` (any overload, including the ones Confluence 11 keeps, because it no longer offers the converter as a plugin service), import it with `@ComponentImport`, `<component-import>` or `<osgi:reference>`, or look up the `confluenceWysiwygConverter` bean; code uses a site-migration class that Confluence 11.1.0 removes from `com.atlassian.confluence.content.render.xhtml.migration` (reported, not changed); or a Confluence 11 `NoSuchMethodError` names `convertWikiMarkupToXHtml`, `convertXHtmlToWikiMarkup` or `convertToPreview` | No such use; `com.atlassian.renderer.wysiwyg.WysiwygConverter`, `XhtmlContent` and `ContentBodyConversionService` are the replacements, not signals; an app's own method of the same name, comments and Javadoc do not count; Confluence 9.x, Cloud and Jira targets are out of scope |
| Confluence dark features, `confluence-darkfeatures-migrate` | Confluence 11 plugins and in-scope libraries | Executable use of `CoreFeaturesManager`, `DarkFeatures.isDarkFeatureEnabled(user, key)`, `DarkFeaturesManager.getDarkFeatures(user)`, `enableUserFeature`/`disableUserFeature` or the moved `DefaultDarkFeaturesManager`/`VacantDarkFeaturesManager`/`BuildNumberActivatedDarkFeatures` classes in vendor-owned code, or a linkage failure naming them | No such use; the replacements are already in place. Every per-user usage is reported, not converted silently; other products are out of scope |
| Jira Lucene 10, `jira-lucene-migrate` | Jira 12 plugins and in-scope libraries | Executable usage of `org.apache.lucene` or of a Jira class with Lucene types in vendor-owned code, or a build or linkage failure that names such a class or member; check compile-SDK authority | No such usage in vendor-owned code, or the leaf assessment finds it already compatible with the target's Lucene; Jira classes whose changed signatures carry no Lucene type are not this capability's |
| Jira 12 API, `jira12-api-migrate` | Jira 12 plugins and in-scope libraries | A search for the classes and methods of its inventory of changed Jira API finds a use of a listed member, or a build or linkage failure names such a member; check compile-SDK authority for replaced constructors | A complete search finds nothing; Jira API that changed with a library belongs to that library's capability, except `JiraUrl`, which this inventory lists |
| Confluence XStream wrapper, `confluence-xstream-wrapper-migrate` | Confluence plugins | A Confluence 11 or later target, and application code, descriptors or build files reference `com.atlassian.confluence.setup.xstream`, the `xStreamManager` bean, or `XStreamStateChangeEvent` | Another product, an earlier Confluence target, an `xstream-security` module with no wrapper call site, or only direct `com.thoughtworks.xstream` usage, whose packaging belongs to `bundle-platform-dependencies` |
| Platform dependency bundling, `bundle-platform-dependencies` | Plugins | Supported platform library usage; read the leaf entrypoint to assess product-specific applicability | Follow the leaf assessment; load execution references only when applicable |
| Spring/Jakarta, `spring7-jakarta11-migrate` | Plugins and libraries | Actionable legacy `javax.*` EE imports, versioned Spring XML XSD, `default-autowire="autodetect"`, Spring 7 removed API usage (e.g. `ListenableFuture`), a demonstrably incompatible existing authoritative `Import-Package`, or caller-authorized target container configuration | No actionable signal remains; generic Spring, OSGi, or AMPS presence alone is not enough |
| Jackson 3, `jackson-3-migrate` | Plugins and libraries | `com.fasterxml.jackson` dependencies/imports or Jackson 2 provider descriptors in application code | No Jackson 2 source or dependency signal |
| HttpClient 5, `httpclient-to-5-migrate` | Plugins and libraries | `org.apache.commons.httpclient` or `org.apache.http` imports/dependencies | No legacy namespace/dependency; all usage is already HttpClient 5 |
| Java 25, `java-25-readiness` | Plugins and libraries | Known runtime/build blocker such as old ByteBuddy, `java.security.manager=allow`, old Spotless/AMPS, or incompatible Kotlin/Scala toolchain; also a build that fails with `class file has wrong version 69.0` or `UnsupportedClassVersionError`, which is a JDK selection below 25 rather than a finding of the migration whose step hit it | Runtime-first checks find no known blocker; Java source alone is not enough, and a passing build does not clear a project-owned build plugin or dependency below the skill's version thresholds |
| Service discovery, `serviceloader-bootdelegation-readiness` | Plugins and libraries | A direct JAXP/JAXB factory call, one-argument `ServiceLoader.load`, a shipped `META-INF/services` provider, or evidence implicating a library-owned discovery path (for example relevant dependency source/bytecode/metadata or a runtime call trace) | No direct signal and no evidence-indicated indirect path after bounded inspection, or an evidence-backed no-change decision (runtime-check dispositions: [contracts](contracts.md#assess-result)) |
| Analytics API, `analytics-api-migrate` | Plugins and libraries | `com.atlassian.analytics.*`, `AnalyticsConfigService`, or `AnalyticsUploadService` in application code | No application use, or only public unrelated analytics APIs are used |
| Internal Crowd API, `crowd-internal-api-migrate` | Plugins and libraries | Main Java imports internal `com.atlassian.crowd` `common`, `crypto`, `dao`, `directory`, `model`, or `embedded.spi` packages | Usage is confined to public `crowd.embedded.api` and public Crowd artifacts, or tests |
| JNDI location hardening, no current migration capability | Plugins and libraries | Application code programmatically configures a mail-server or datasource JNDI location outside `java:`, `jdbc/`, or `mail/` | The app uses the product's already-configured mail or datasource, or every configured location has a compliant prefix; report an actionable signal as `unsupported` until a dedicated capability exists |
| Version pins shadowing the platform BOM, no current migration capability | Plugins and libraries | A project property or `dependencyManagement` entry pins an artifact the imported platform BOM also manages (for example an OAuth2, SAL or Atlassian library version left at its pre-Platform-9 value), so the BOM bump does not reach it | The pin matches the target BOM, or the BOM does not manage the artifact; report an actionable pin as `unsupported` with both versions |
| jQuery 4, `upgrade-to-jquery-4` | Frontend modules | Frontend jQuery sources/dependencies warrant the skill's own detection; apply only confirmed incompatible calls in scope. Raw scanner hits are candidates pending the skill's confirmation, not `applicable` evidence | No jQuery signal, or inspected usage is compatible *and* the declared `jquery` and `@types/jquery` are on the target product's jQuery major with an `@atlassian/aui` whose peer range admits it; generic references and supported deprecations do not justify edits |
| React 19, `react19-upgrade` | Frontend modules | React sources/dependencies warrant the skill's assessment; apply supported own-code findings or confirmed target dependency/peer mismatches, accounting for host versus package runtime ownership | No React signal, or source and target evidence support no changes; a clean source scan alone does not establish dependency readiness |
| Atlaskit, `atlaskit-upgrade` | Frontend modules | A package declares `@atlaskit/*` (the skill's own applicability check) and has an outdated `@atlaskit/*` package, a legacy or deprecated `@atlaskit/button` import, or a missing or unregistered theme exclusion plugin | No `@atlaskit/*` dependency, or the skill's checks find nothing actionable |
| Compiled React setup, `compiled-react-setup` | Frontend modules | A package depends on `@compiled/react` or `@atlaskit/*` (the skill's own applicability check) and its Compiled extraction, Babel scoping, or CSS registration is missing or incompatible | Compiled setup is already valid for the project build |
| TypeScript 6, `typescript-6-upgrade` | Frontend modules | An in-scope package declares, locks or installs TypeScript below 6, or the target frontend toolchain uses TypeScript APIs or configuration incompatible with TypeScript 6 | No TypeScript project, or every package already declares, locks and installs TypeScript 6 and its readiness check is clean |
| Public API readiness, `check-public-api-readiness` | Plugins | Assess imports against a new target product build, or investigate imports not covered by known families | Run the scan when the bundle and product distribution are available; otherwise record it as deferred, never clean |

If a concrete signal has no available capability, classify it as
`unsupported` and preserve it in `skipped_candidates`. Do not invent a
migration. If a scanner is unavailable or fails, classify the result as
`uncertain` or `blocked`, never as `not-applicable`.

An AI-guided skill is an available migration even without an executable recipe.
Apply its supported transformations directly; absence of a helper alone is not
an unsupported finding. Conversely, when a skill requires a guarded helper,
its failure is a blocker, not permission to recreate the recipe manually.

The catalog addresses the documented Platform 9 migration families. A request
for another target does not authorize applying this entire catalog: verify the
selected skill's target assumptions and report uncovered work. For frontend
compatibility claims, check the target's official Atlassian ecosystem guidance.

Availability is evaluated against the exact target product and version. A
package may be public on one product and internal on another, and a package
that remains resolvable can still be an internal API that needs attention.
Run `check-public-api-readiness` against the target product's own build when
that artifact is available; do not carry a clean result from another product
or milestone forward.

## JNDI configuration finding

The former guide's JNDI check has no source-transform capability. Platform 9
sanitizes locations used by `lookup`, `doLookup`, `lookupLink`, and `rename`:
`java:` (for example `java:comp/env/...`), `jdbc/`, and `mail/` are the allowed
prefixes. Custom names and `ldap:` or `rmi:` URLs can raise
`JndiIllegalArgumentException`. This was observed on the mail server path
(`SMTPMailServerImpl`); verify datasource enforcement for the exact target.

Inspect locations configured programmatically by the app and report a required
configuration change with evidence. Apps using the platform's already-configured
mail server or datasource are unaffected. Do not invent a bundling or
`Import-Package` fix, or silently replace a location without knowing its binding.

## Recommended order

Use this order unless preflight identifies a real dependency that changes it.
Backend and runtime work precede frontend work. Recheck applicability after
each completed step because one migration can supply or remove another
dependency (for example, ROME can supply JDOM 2).

1. `confluence-bandana-migrate` (Confluence 11 only)
2. `confluence-propertyset-migrate` (Confluence 11 only)
3. `confluence-dao-migrate` (Confluence 11 only)
4. `confluence-atlassian-user-migrate` (Confluence 11 only)
5. `java-25-readiness`
6. `confluence-page-manager-migrate` (Confluence 11 only)
7. `confluence-wiki-conversion-migrate` (Confluence 11 only)
8. `transformerless-plugin-conversion`
9. `commons-lang-migrate`
10. `joda-migrate` (Jira 12 and Confluence 11 only)
11. `jira-collections4-migrate` (Jira 12 only)
12. `jira-lucene-migrate` (Jira 12 only)
13. `jira12-api-migrate` (Jira 12 only)
14. `confluence-xstream-wrapper-migrate` (Confluence 11 only)
15. `confluence-darkfeatures-migrate` (Confluence 11 only)
16. `bundle-platform-dependencies`
17. `spring7-jakarta11-migrate`
18. `jackson-3-migrate`
19. `httpclient-to-5-migrate`
20. `serviceloader-bootdelegation-readiness`
21. `analytics-api-migrate`
22. `crowd-internal-api-migrate`
23. `upgrade-to-jquery-4`
24. `atlaskit-upgrade`
25. `compiled-react-setup`
26. `react19-upgrade`
27. `typescript-6-upgrade`
28. `check-public-api-readiness` (final audit)

`confluence-bandana-migrate` (Confluence 11 only) assesses the module as it
builds for Confluence 10.2: the release that converts Bandana data must compile
against Confluence 10.2 and target Java 21 bytecode. Run it before any step that
raises the bytecode target or compiles against Confluence 11. A plugin that
needs plugin transformation must be converted first: the skill reports
`transformerless-plugin-conversion` as a dependency, which then runs before it.

`confluence-propertyset-migrate` (Confluence 11 only) keeps the module building
against Confluence 10.2: its bridge release converts the app's PropertySet data
while the app still runs there. Run it before any step that raises the bytecode
target or compiles against Confluence 11. It registers its upgrade task the way the
plugin already registers components, so it does not wait for
`transformerless-plugin-conversion`.

`confluence-page-manager-migrate` (Confluence 11 only) keeps one jar for
Confluence 10.2 and 11: it builds the module against Confluence 10.2.15 with the
app's tests, compiles it against 11.1.0 on JDK 25 unless the caller's rules
forbid overriding the Confluence version, and stops as `BLOCKED` when the
10.2.15 build fails or the 11.1.0 compile runs but cannot compile. Run it after
`java-25-readiness`, which fixes a build that fails on JDK 25, and before any
step that moves the module onto Confluence 11 or Platform 9 APIs that
Confluence 10.2 lacks.

`confluence-wiki-conversion-migrate` (Confluence 11 only) keeps the module
building against Confluence 10.2: every replacement exists there, so one jar runs
on 10.2 and 11. It has no data migration and no dependency on another step; run
it with the other Confluence API migrations, before any step that moves the
module onto Confluence 11 or Platform 9 APIs that Confluence 10.2 lacks.

`confluence-atlassian-user-migrate` (Confluence 11 only) builds the migrated
module against Confluence 10.2 and keeps its Java release, so that one jar
built for Confluence 10.2 stops importing the hidden packages; it compiles
against the target Confluence 11 version only as a check, where the caller
allows it. Run it before any step that raises the bytecode target or moves the
build to Confluence 11. It handles `<component-import>` and Spring XML
`<osgi:reference>` wiring itself, rewriting or reporting it, so it does not
wait for `transformerless-plugin-conversion`.

A target BOM bump can leave POMs unresolvable (for example, once the BOM stops
managing Jackson 2). Bundling and transformerless conversion need a resolvable,
buildable module, so run the POM-swapping skills (`spring7-jakarta11-migrate`,
`jackson-3-migrate`, `httpclient-to-5-migrate`) before them in that case, and
record the reason in the plan.

`confluence-xstream-wrapper-migrate` replaces a host-provided serializer with
direct XStream usage, so it runs before `bundle-platform-dependencies`. When both
are selected, assess bundling again after the wrapper step's edits and run it in
the same run: before them the app has no direct XStream use, and without bundling
the migrated plugin does not resolve on Confluence 11.

Atlaskit packages declare React peer ranges, so `atlaskit-upgrade` and its
companion `compiled-react-setup` run before `react19-upgrade`; the React 19
assessment then sees the upgraded peers rather than ranges the Atlaskit upgrade
replaces.

The list is an ordering policy, not an unconditional execution list. Select
only capabilities in the caller's roster whose evidence is actionable for the
resolved target and approved scope.
