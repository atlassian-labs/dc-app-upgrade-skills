---
name: confluence-wiki-conversion-migrate
description: Migrate Confluence Data Center apps to Confluence 11 after the removal of the ConfluenceWysiwygConverter wiki and XHTML conversion methods (convertWikiMarkupToXHtml(ContentEntityObject, String), convertWikiMarkupToXHtml(String, String), convertXHtmlToWikiMarkup(ContentEntityObject, String), convertToPreview) and of the converter's plugin service. Select for executable use of com.atlassian.confluence.pages.wysiwyg.ConfluenceWysiwygConverter or DefaultConfluenceWysiwygConverter, the confluenceWysiwygConverter bean, or a NoSuchMethodError or unsatisfied service naming them. Move wiki rendered for display to XhtmlContent#convertWikiToView, wiki stored as content to storage format, and editor XHTML back to wiki to the renderer's WysiwygConverter, keeping the page context.
metadata:
  version: 0.1.0
---

# Confluence 11 wiki and XHTML conversion migration

Behavior-preserving migration in the app owner's repository. Target **Confluence
11 only**. Honor the caller's assess/apply/verify phase, module scope and Maven
profiles. Never commit, push or widen scope implicitly.

Confluence 11 removes four methods of
`com.atlassian.confluence.pages.wysiwyg.ConfluenceWysiwygConverter` and its
`DefaultConfluenceWysiwygConverter`:

- `convertWikiMarkupToXHtml(ContentEntityObject, String)`
- `convertWikiMarkupToXHtml(String, String)` (wiki, page id)
- `convertXHtmlToWikiMarkup(ContentEntityObject, String)`
- `convertToPreview(String, String, String, String)`

It also stops exporting the `confluenceWysiwygConverter` bean as a plugin
service, so an app that imports the converter fails on Confluence 11 even if it
calls only the overloads that remain. Every replacement exists in Confluence
10.2, so one jar built against 10.2 runs on both; do not bump the SDK. The
output of the removed wiki methods is legacy editor HTML, so the replacement
depends on what the app does with it. Replacements, output formats and observed
behavior: [mappings.md](references/mappings.md).

Report, and do not change, uses of the site-migration classes that Confluence
11.1.0 removes from `com.atlassian.confluence.content.render.xhtml.migration`
(`ContentDao`, `DefaultContentDao`, `DefaultSiteMigrator`, `SiteMigratorFactory`,
`PageTemplateSiteMigrator`, `MigrationPageTemplateDao`,
`LatestVersionXhtmlContentWorkSource`,
`WikiMarkupContentEntityObjectMigrationWorkSource`): they are Confluence's own
wiki-to-XHTML site migration, with no replacement for apps. Confluence 9.x, Cloud
and Jira targets are out of scope.

## Discover before editing

1. Resolve the exact target (11.0.0 or later) and the compile-time Confluence API
   from POMs and the caller's profiles. A runtime version property is not a
   compiler dependency.
2. Inspect in-scope JVM source (Java, Kotlin, Groovy, Scala), test sources,
   Velocity templates, `atlassian-plugin.xml`, Spring XML and the Spring Scanner
   index. Search:

   ```bash
   grep -rnE --exclude-dir=target --exclude-dir=node_modules --exclude-dir=.git \
     'ConfluenceWysiwygConverter|confluenceWysiwygConverter|convertWikiMarkupToXHtml|convertXHtmlToWikiMarkup|convertToPreview|pages[.]wysiwyg' .
   ```

   Resolve symbols: a method of the same name on an app type, or on
   `com.atlassian.renderer.wysiwyg.WysiwygConverter`, is not a finding. A hit
   needs no import (injected fields, inferred types, `ContainerManager` and
   `ComponentLocator` lookups, mocks).
3. Classify each call site by what the app does with the result, using the rules
   in [mappings.md](references/mappings.md#classify-each-site): `view` (wiki
   shown to a user as HTML), `storage` (wiki saved as a page, blog post, comment
   or other content body), `editor` (legacy editor HTML that the app's own
   editor or script parses), `reverse` (editor XHTML back to wiki), `preview`,
   `storage-to-wiki` (storage format or view HTML that the app turns into wiki),
   or `unknown`. Record the page context each site uses: the content entity, the
   page id or the space key.
4. Record each import of the converter: a `@ComponentImport` field or
   constructor parameter, a `<component-import>`, an `<osgi:reference>`, or a
   lookup of the `confluenceWysiwygConverter` bean. These fail on Confluence 11
   whatever method is called.
5. Inspect shared libraries and embedded modules that the plugin ships, and the
   built classes (`javap -c`). Failed discovery, an unresolved POM or an
   unreadable module is not a clean scan.
6. Classify supplied failures with [diagnostics.md](references/diagnostics.md).

Write evidence to the caller's requested location, otherwise
`.migration-state/evidence/confluence-wiki-conversion/discovery.md`: target and
compile API, one row per site (file, line, method, classification, page
context, planned replacement), each converter import, gaps. No credentials or
customer data.

## Decide

- **applicable:** at least one executable call to `ConfluenceWysiwygConverter`
  or `DefaultConfluenceWysiwygConverter` (removed or remaining overload), or an
  import of the converter or its bean.
- **already-compatible:** only the replacements are used, and no converter type
  or bean remains in source, descriptors or built classes.
- **not-applicable:** complete inspection finds no relevant use. Prove the scan
  ran: record how many source files it searched, treat zero files, or empty
  output from a command whose guard or success marker did not print, as a failed
  scan, and cross-check with a second method (for example `grep -r` and a file
  listing) before concluding.
- **uncertain/blocked:** scope, target, an `unknown` site, or a
  `storage-to-wiki` site, which has no supported replacement and needs the
  developer's redesign decision. Ask; do not guess.

Stop on assessment-only requests or when nothing actionable remains. Otherwise
load [migration.md](references/migration.md) and apply it.
