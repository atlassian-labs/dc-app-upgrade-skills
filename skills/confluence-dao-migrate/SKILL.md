---
name: confluence-dao-migrate
description: Move a Confluence Data Center app off the persistence DAOs that Confluence 11 removes from the plugin API (CustomContentDao, ContentEntityObjectDao, LabelDao, NotificationDao, AttachmentDao, BlogPostDao, PageDao, SpacePermissionDao, HibernateSpacePermissionDao, SpaceDao, UpdateAttachmentsOnFileSystemException and the Hibernate DAO classes beside them) onto the public managers that Confluence 10.2 and 11 both provide. Select when app code, descriptors, Spring XML or the POM name a com.atlassian.confluence.*.persistence package, when code looks a DAO up by bean name (spaceDao, pageDao, spacePermissionDao, hibernateAttachmentDao and others), or when a Confluence 11 compile failure names one of these types. Rewrites the calls that have a replacement on both versions, changes the wiring to inject the manager, and reports every call it leaves.
metadata:
  version: 0.1.0
---

# Confluence DAO migration

## Scope

- Confluence 11.0.0 removes the DAO types above from the plugin API. The interfaces moved to
  `com.atlassian.confluence.internal.*` and `com.atlassian.confluence.impl.*`, which Confluence does not export to plugins
  on 10.2.15, 11.0.0 or 11.1.0, so there is no import to move: the app has to call a public manager instead.
- On 10.2.15 only `CustomContentDao` could be injected as a host component. The other DAOs were reached by bean name
  (`ContainerManager.getComponent("spaceDao")` and similar). On 11.0.0 and 11.1.0 most of those bean names still exist, with
  internal types; the file-system, database and factory attachment beans are gone.
- The managers this skill maps to (`SpaceManager`, `PageManager`, `ContentEntityManager`, `CustomContentManager`,
  `LabelManager`, `NotificationManager`, `AttachmentManager`, `SpacePermissionManager`) are host components in public
  packages on both versions.
- "Both versions" means 10.2.15 and 11.0.0, as in [references/mappings.md](references/mappings.md); the signatures,
  deprecations, removed types and bean names were re-checked on 11.1.0, the compile target.
- No data migration: these DAOs read and write Confluence's own tables, never app-owned data.
- Out of scope: Confluence 9.x and earlier, Cloud. Hits in `com.atlassian.confluence.content.render.xhtml.migration`
  belong to the separate wiki conversion migration; report them and change nothing. `PageManager` members that
  Confluence 11 removes belong to the separate PageManager migration; this skill never maps a call to them.
- Honour the caller's module scope, Maven profiles and protected paths. Edit tests only where tests already exist and
  the caller allows test changes (default: not allowed). Never commit or push.

## Non-interactive use

This skill never waits for an answer. Every row in [references/mappings.md](references/mappings.md) is mechanical
(`M`, apply it), guided (`G`, apply its single recommended option only when the row's precondition holds) or report-only
(`R`, never change it). Apply a recommended option and record it in the report under "Applied by recommended option".
Leave everything else unchanged and report it. A caller or developer answer that differs from the recommended option
replaces it; record its source. Do not choose an option yourself; if you do, record its source as `agent (deviation)`.

## Inputs

The module (default: the repository root), the caller's protected paths, whether test changes are allowed
(default: no), and the evidence directory (default `.migration-state/evidence/confluence-dao-migrate/<module>/`). Put
`scan.txt`, `rescan.txt`, the build logs, `imports.txt` and `report.md` there.

## Statuses

Exactly one, decided in this order:

| Status | Meaning |
|---|---|
| `BLOCKED` | There were `M` or `G` hits and the baseline build against 10.2.15 failed or could not run (nothing edited); or the migrated tree does not build against 10.2.15 or the build could not run, or a test that passed in the baseline fails there; or the compile against 11.1.0 fails at a line this run changed or finds a removed DAO type in changed code; or the rescan, manifest or diff check of [migration.md Verify](references/migration.md#verify) does not pass or could not run. |
| `REPORT_ONLY` | At least one hit was left unchanged (an `R` row, a `G` row whose precondition failed, a stop rule, protected or test code). Other hits may have been migrated. The app still uses removed API. |
| `MIGRATED_NEEDS_REVIEW` | Every hit was changed, and at least one by a `G` recommended option or another recorded option. |
| `MIGRATED` | Every hit was changed by `M` rows only. |
| `NOT_AFFECTED` | No hit. Nothing edited. |

Rewrites to a deprecated manager method (marked `D` in the mappings) do not change the status; list each one.

## Steps

1. **Scan.** Run the searches in [Detect](#detect) and keep `scan.txt`.
2. **Classify.** Read every file with a hit, and every file that reaches a DAO through a hit class (a getter, field or
   Kotlin property that hands the DAO out). Count uses: each call on a DAO, each DAO lookup or injection, each `catch`
   or `throws` clause naming a removed exception and each class literal of one, each read of a constant of a removed type (row CN), and each
   `Import-Package` entry; import statements follow their uses
   and are not counted on their own. Every injection point counts once (each constructor, setter or `@Bean`-method
   parameter and each field typed as the DAO, also one filled only from a lookup or a parameter, also in tests:
   `mock(<Dao>.class)`, `@Mock`); stubs and `verify` calls on a mock are not counted. A bean-name string that reaches a
   lookup, directly, through a constant or through a constructor parameter (`super(..)`), is a hit: follow it to the
   lookup. A match inside a comment, or a bean-name string that never reaches a lookup, is not a hit; list it under
   "Not counted". Give each use its row ID from [references/mappings.md](references/mappings.md) and its kind (`M`,
   `G`, `R`). A use with no row, a `G` use whose precondition does not hold, and a use whose result, after
   [migration.md Types](references/migration.md#types) rules 1-3 (an SD-2 value wrapped in `Math.toIntExact` stays
   `M`), would still need a retype that stop rule 4 does not allow are `R`. Classify each lookup or injection (W-1 to W-6)
   before its calls; a lookup in static code is `R` unless W-1's accessor case holds. Then group the uses by DAO object (one
   lookup, field or parameter, with every member typed as the DAO that passes it on): when one use on an object is
   `R`, or stop rule 4 forbids retyping a member it passes through, every use on it, the lookup or injection included,
   is `R`.
3. **Stop or continue.** No hit: `NOT_AFFECTED`. Only `R` hits: `REPORT_ONLY`. In both cases edit nothing, write the
   report (step 6) and stop. The summary line and every Verification row say `not run: nothing to change`; builds the
   caller ran itself go only in the report's "Caller checks" line. Do not skip steps 1-2: the edit list comes only
   from the classified uses in `scan.txt`.
4. **Baseline build.** Build the module against Confluence 10.2.15 before any edit, with the caller's build command or
   Maven (`mvn -B clean package -Dmaven.test.failure.ignore=true -Dconfluence.version=10.2.15` when the POM takes its
   version from that property; otherwise the POM's own 10.2.x version, and say which). Keep the log and the names of
   any failing tests. If the build fails or cannot run, or the POM pins a version below 10.2 with no version property,
   the status is `BLOCKED`: edit nothing, report the hits and the first build errors, and stop.
5. **Migrate and verify.** Load [references/migration.md](references/migration.md) and follow it: edit, compile
   against 11.1.0 (JDK 25) where the build allows, build against 10.2.15 last with the unit tests, then rescan and check
   that jar's manifest and the diff.
6. **Report and reply.** Write `report.md` from the template in
   [references/migration.md](references/migration.md#report). Its first line is the summary line:
   `confluence-dao-migrate: <STATUS> | hits <n> | changed <n> | recommended <n> | left <n> | build 10.2.15 <PASS|FAIL|not run|not run: nothing to change> | compile 11.1.0 <PASS|FAIL|FAIL outside scope|not run|not run: nothing to change>`
   (`changed` counts every hit this run edited, recommended options included.) Its `Outcome:` line is this sentence,
   with the two results copied from the summary line:
   `Outcome: <STATUS>; this skill's build against 10.2.15 <result>; this skill's compile against 11.1.0 <result>; no jar was run on a Confluence site.`
   Start the reply with that sentence, then the summary line. With several modules, write one sentence per module,
   prefixed `<module>: `, in the order they ran. When a caller such as `migrate-dc-app` collects the result or needs
   a machine-readable reply (for example one JSON object), return this skill's lines to it and let it format the
   reply. Then write this skill's results in these shapes, one per report entry that applies; a request for a short
   summary drops none of them:
   - `Report: <path of this skill's report.md>`; a file the caller asked for: `Report (<caller>): <path>`
   - `Changed files: <paths>`, or `Changed: none.` when this run changed no file
   - `Not counted: <file:line or entry>: <reason>` (a comment or bean-name string, a kept type or `Import-Package`
     entry of a package that stays on 11.1.0, bundled code not scanned)
   - `Unit tests: not run (no test sources)` when the module has none
   - `Developer decision: <file:line> (<row>): <what to decide>`, for an `R` item whose row or note names a decision
   - `<file:line>: <old call> -> <new call> (<row>)` (Changed)
   - `<file:line>: <row> recommended option (review): <the option>; <what behaves differently>` (Applied by
     recommended option; a caller's or developer's answer, or an agent deviation: `(<source>)` in place of `(review)`)
   - `<file:line>: <manager method> is deprecated (<row>)` (Deprecated targets used)
   - `<file:line>: left unchanged (<row>): <reason>` and `<class> still refers to <type>; it does not compile against
     Confluence 11.1.0.` (Left unchanged)
   - `Blocked: <file:line or check>: <first error>` (Blocked)
   - `Behaviour to review: <bullet or row>: <how the new call differs from the old one, as the bullet or row says>`
   - `<file:line>: belongs to the separate <wiki conversion, PageManager, user API or transformed-plugin> migration`
   - `<check>: <result>` for what this run built, compiled, tested, rescanned and read in the manifest
     (`Build against 10.2.15: PASS, release level 17.`; add "with unit tests", also to a baseline row, only when the module has tests)
   - `Installing the jar on Confluence 10.2.15 and 11.1.0 and checking <feature> is left to the developer.`

   This skill runs no jar. Do not say what a jar does or would do on a Confluence version, or that the app is ready or
   not ready; installing the jar and checking the features is left to the developer. Describe a changed call by what
   the code now does ("the null check takes the path the catch took"), never by a value an endpoint or a jar returns at run time. Never state that bundled or compiled classes do or do not use a
   package unless `javap` shows it, and give no advice on `Import-Package` entries that no row of this skill covers.

## Detect

Search production and test code, descriptors, Spring XML, POMs and bnd files. Skip build output, version control and the
folders the skill catalog is installed in. Save the block as `<evidence>/scan.sh` and run
`bash <evidence>/scan.sh > <evidence>/scan.txt` from the module root; rescan with
`bash <evidence>/scan.sh > <evidence>/rescan.txt`, so `scan.txt` keeps the hits the report counts. Any other search you
run (step 2, a check) also writes its `--include` and `--exclude-dir` flags inline and quoted in the command, never in
an unquoted shell variable: zsh does not split it, so the exclusions silently do nothing.

```bash
# S1: removed types and packages (mapped in references/mappings.md or report-only)
echo "## S1"
grep -rnE --include='*.java' --include='*.kt' --include='*.groovy' --include='*.scala' --include='*.xml' --include='*.bnd' --include='MANIFEST.MF' \
 --exclude-dir=target --exclude-dir=.git --exclude-dir=node_modules --exclude-dir=.migration-state --exclude-dir=.agents --exclude-dir=.claude --exclude-dir=.rovodev --exclude-dir=.rovo \
 -e 'com\.atlassian\.confluence\.(content\.persistence\.(CustomContentDao|hibernate\.PluginContentHibernate(Dao|Interceptor))|core\.persistence\.(ContentEntityObjectDao|hibernate\.(HibernateObjectDao|ConfluenceHibernateObjectDao|VersionedHibernateObjectDao|HibernateAnyTypeDao|HibernateVersionHistoryDao|CachingVersionHistoryDao|ContentPermissionHibernateDao|HibernateSearchableDao|ConfigurableMappingResources|ContentTypeEnumUserType|SessionFactoryWrapper|SessionHelper|InstantType|CompositeInterceptor|CustomClobType))|labels\.persistence\.dao\.(LabelDao|hibernate)|mail\.notification\.persistence|pages\.persistence\.dao\.(AttachmentDao|BlogPostDao|PageDao|AbstractPageDao|AttachmentDaoFactory|AttachmentDataDao|FileSystemAttachmentDataDao|TransactionalAttachmentDataDao|NonTransactionalAttachmentDataDao|LegacyAttachmentDataDaoSupport|AbstractAttachmentCopier|GeneralAttachmentCopier|bulk\.attachment\.delete|hibernate|filesystem\.UpdateAttachmentsOnFileSystemException)|security\.persistence\.dao\.(SpacePermissionDao|hibernate\.(HibernateSpacePermissionDao|AliasedKey|CryptographicKeyType|HibernateContentPermissionSetDao|KeyTransferBean|legacy))|spaces\.persistence\.dao)\b' \
 -e 'com\.atlassian\.confluence\.content\.persistence(\.\*|[^.A-Za-z0-9_]|$)' .

# S2: other removed or internal persistence types (always report-only, row OT)
echo "## S2"
grep -rnE --include='*.java' --include='*.kt' --include='*.groovy' --include='*.scala' --include='*.xml' --include='*.bnd' --include='MANIFEST.MF' \
 --exclude-dir=target --exclude-dir=.git --exclude-dir=node_modules --exclude-dir=.migration-state --exclude-dir=.agents --exclude-dir=.claude --exclude-dir=.rovodev --exclude-dir=.rovo \
 -e 'com\.atlassian\.confluence\.(links\.persistence\.dao\.(LinkDao|TitleContentMappingDao|hibernate\.HibernateLinkDao|hibernate\.HibernateTitleContentMappingDao)|pages\.templates\.persistence\.dao\.(PageTemplateDao|hibernate\.HibernatePageTemplateDao)|plugin\.persistence\.(PluginDataDao|PluginDataWithoutBinary|hibernate\.HibernatePluginDataDao)|user\.persistence\.dao\.(PersonalInformationDao|hibernate\.(HibernateConfluenceUserDao|HibernatePersonalInformationDao|UserKeyGenerator5|UserKeyUserType|ConfluenceHexUserKeyGenerator))|pages\.attachments\.(DelegatingAttachmentDao|ImageDetailsDao|DefaultImageDetailsDao|AbstractDelegatingAttachmentDao)|pages\.ancestors\.(AncestorsDao|DefaultAncestorsDao)|setup\.settings\.DefaultGlobalDescriptionDao|labels\.DefaultLabelManager|pages\.DefaultAttachmentManager|dmz\.pages\.AttachmentManagerInternal|content\.render\.xhtml\.migration\.(ContentDao|DefaultContentDao))\b' \
 -e '\bcom\.atlassian\.hibernate\b' -e '\.(getAttachmentDao|getCopier)\(' .

# S3: DAO lookups by bean name (row W-1)
echo "## S3"
grep -rnE --include='*.java' --include='*.kt' --include='*.groovy' --include='*.scala' --include='*.xml' --include='*.bnd' --include='MANIFEST.MF' \
 --exclude-dir=target --exclude-dir=.git --exclude-dir=node_modules --exclude-dir=.migration-state --exclude-dir=.agents --exclude-dir=.claude --exclude-dir=.rovodev --exclude-dir=.rovo \
 -e "[\"'](spaceDao|pageDao|blogPostDao|labelDao|notificationDao|contentEntityObjectDao|spacePermissionDao|customContentDao|hibernateAttachmentDao|hibernateFileSystemAttachmentDao|hibernateDatabaseAttachmentDao|attachmentDaoFactory)[\"']" \
 -e '<value>[[:space:]]*(spaceDao|pageDao|blogPostDao|labelDao|notificationDao|contentEntityObjectDao|spacePermissionDao|customContentDao|hibernateAttachmentDao|hibernateFileSystemAttachmentDao|hibernateDatabaseAttachmentDao|attachmentDaoFactory)[[:space:]]*(<|$)' .

# S4: wildcard imports of packages that still exist on 11.1.0, then the removed simple names in those files
echo "## S4"
grep -rlE --include='*.java' --include='*.kt' --include='*.groovy' --include='*.scala' --include='*.xml' --include='*.bnd' --include='MANIFEST.MF' \
 --exclude-dir=target --exclude-dir=.git --exclude-dir=node_modules --exclude-dir=.migration-state --exclude-dir=.agents --exclude-dir=.claude --exclude-dir=.rovodev --exclude-dir=.rovo \
 '^[[:space:]]*import[[:space:]]+com\.atlassian\.confluence\.(core\.persistence|core\.persistence\.hibernate|content\.persistence\.hibernate|labels\.persistence\.dao|pages\.persistence\.dao|pages\.persistence\.dao\.filesystem|security\.persistence\.dao|security\.persistence\.dao\.hibernate)\.\*' . \
 | while read -r f; do grep -nwE 'ContentEntityObjectDao|HibernateObjectDao|ConfluenceHibernateObjectDao|VersionedHibernateObjectDao|HibernateAnyTypeDao|HibernateVersionHistoryDao|CachingVersionHistoryDao|ContentPermissionHibernateDao|HibernateSearchableDao|ConfigurableMappingResources|ContentTypeEnumUserType|SessionFactoryWrapper|SessionHelper|InstantType|CompositeInterceptor|CustomClobType|PluginContentHibernateDao|PluginContentHibernateInterceptor|LabelDao|HibernateLabelDao|NamespaceUserType|AttachmentDao|BlogPostDao|PageDao|AbstractPageDao|AttachmentDaoFactory|AttachmentDataDao|FileSystemAttachmentDataDao|TransactionalAttachmentDataDao|NonTransactionalAttachmentDataDao|LegacyAttachmentDataDaoSupport|AbstractAttachmentCopier|GeneralAttachmentCopier|UpdateAttachmentsOnFileSystemException|SpacePermissionDao|HibernateSpacePermissionDao|AliasedKey|CryptographicKeyType|HibernateContentPermissionSetDao|KeyTransferBean' "$f" | sed "s|^|$f:|"; done
```

- The searches match fully qualified names, so an app's own class called `NoteDao` or `PageDao` is not a hit. In S4, a
  simple name counts only if the file does not declare it or import it from another package.
- Packages that still exist on 11.1.0 (`pages.persistence.dao`, `labels.persistence.dao`, `security.persistence.dao`,
  `core.persistence`, `content.persistence.hibernate`) keep other public types such as `CommentDao`,
  `LabelSearchResult` and `HibernateContentQueryFactory`; an import of those is not a hit.
- Code inside bundled libraries (`META-INF/lib` jars of the plugin jar, shaded classes) is not searched; list it under
  "Not counted" as not scanned.
- When reading a file, record each call made on a DAO (method name and argument types), each lookup or injection of
  a DAO, each read of a constant of a removed type (`LabelDao.UNLIMITED`, also through a static import), and each
  `catch` of `UpdateAttachmentsOnFileSystemException` or `AttachmentDataNotFoundException`.

## Stop rules

Never:

1. add an import of `com.atlassian.confluence.internal`, `.impl` or `.dmz`, or follow deprecation text that points there;
2. map a call to a method that is not in [references/mappings.md](references/mappings.md);
3. widen a `catch` to `ConfluenceEventPropagatingException`;
4. change the type of a field, a method result or parameter, or a serialised type to fit a replacement's result type
   (leave the call and report it), or change a signature that code outside the scanned modules (or test code, when test
   changes are not allowed) calls, overrides or implements. Allowed: the constructor parameter that Wiring adds to an
   injected class, a helper or a base class under the W-1 case that holds; a manager parameter that the Wiring bullet
   "A manager that a row's option adds" adds to an app method or constructor of code that is not injected, and the user
   parameter that the SP-3 worker option adds to the constructor of a task class, only under the conditions below; and
   retyping a member typed as the removed DAO when every declaration, override, implementer
   and caller of it is in the scanned modules, its package is not exported (the check in mappings.md W-1, static
   accessor) and, when test changes are not allowed, no test code refers to it
   ([migration.md Wiring](references/migration.md#wiring)); under the same conditions, for CC-4 option (2) only,
   changing the result and parameter types of the app methods and
   functional-interface methods (with their lambdas, method references and test fakes) that carry the result, or a list
   built from its rows, to the code that tests for more rows, so that they carry the `PageResponse`;
5. work around the permission check of a space-permission write: no internal API, no user other than the one whose own
   request the app checked for that right (SP-3/SP-4 worker option only);
6. change the Confluence version, scope or packaging of a product dependency in the POM, or bundle product classes;
7. write a sentence about what any jar does, would do or fails to do on a Confluence version, or call the app ready
   in any form: this skill runs no jar. Use the sentence shapes of step 6; quote a check the caller ran only by its
   result and the lines it lists (package, class, status), never by its sentences about what a jar does on a version, under "Caller
   checks".
8. replace a DAO lookup with a lookup of a manager (`ContainerManager.getComponent("spaceManager", ..)` or any other
   by-name or static lookup): W-1 only injects. A DAO looked up in a static method that is not a W-1 accessor (for
   example a `public static` method that looks the DAO up and calls it) is `R`, and so is every call on it (step 2),
   even when each call has an `M` row: leave that file unchanged and report it.
