---
skill: confluence-wiki-conversion-migrate
skill-sha256: 8d58500fe0cd
---

# Migrate Confluence apps off the removed wiki conversion methods

Confluence 11 removes four methods of `ConfluenceWysiwygConverter`:
`convertWikiMarkupToXHtml(ContentEntityObject, String)`,
`convertWikiMarkupToXHtml(String, String)`,
`convertXHtmlToWikiMarkup(ContentEntityObject, String)` and `convertToPreview`. An app
compiled against Confluence 10 still builds and installs, then fails with
`NoSuchMethodError` the first time one of these calls runs. Confluence 11 also no
longer offers the converter as a plugin service, so an app that imports it does not
start, even if it calls only the methods that remain. This page shows how to find the
calls, move each to a supported API without losing its page context, and verify the
result. The last section describes the skill.

## Is my code affected?

```bash
grep -rnE --exclude-dir=target --exclude-dir=node_modules --exclude-dir=.git \
  'ConfluenceWysiwygConverter|confluenceWysiwygConverter|convertWikiMarkupToXHtml|convertXHtmlToWikiMarkup|convertToPreview|pages[.]wysiwyg' .
```

Check `atlassian-plugin.xml`, Spring XML and the Spring Scanner index too: a
`<component-import>`, `<osgi:reference>` or `@ComponentImport` of
`ConfluenceWysiwygConverter` cannot be satisfied on Confluence 11. A method of the same
name on `com.atlassian.renderer.wysiwyg.WysiwygConverter` is not affected.

## What changes

| Removed | What the app does with it | Replacement |
|---|---|---|
| `convertWikiMarkupToXHtml(page, wiki)` or `(wiki, pageId)` | shows the HTML to users | `XhtmlContent#convertWikiToView(wiki, new DefaultConversionContext(page.toPageContext()), errors)` |
| the same | saves it as a content body | `XhtmlContent#convertWikiToStorage(…)`, or `ContentBodyConversionService` WIKI to STORAGE |
| the same | parses the legacy editor markup itself | `WysiwygConverter#convertWikiMarkupToXHtml(page.toPageContext(), wiki)` |
| `convertXHtmlToWikiMarkup(page, xhtml)` | turns legacy editor HTML back into wiki | `WysiwygConverter#convertXHtmlToWikiMarkup(xhtml)` |
| the same | turns storage format or view HTML into wiki | no supported API: redesign |
| `convertToPreview(wiki, pageId, spaceKey, mode)` | shows a preview | `convertWikiToView` with the preview output type |

Two facts shape the migration:

- **The removed methods returned legacy editor HTML.** That is the markup of the old
  rich-text editor (`wysiwyg-macro` wrappers, `linktype` attributes on links), not what
  Confluence shows on a page and not what it stores. Choose the replacement by what your
  code does with the result; only code that parses the legacy markup needs the exact
  old output.
- **The page context decides links and macros.** A link by title alone (`[Release
  notes]`) resolves in the space of the page you convert for. Without that context it
  renders as a broken link.

## Before you start

- Target Confluence 11.0.0 or later. Keep compiling against Confluence 10.2: every
  replacement exists there, so one release runs on both.
- For each call, know what happens to the result and which page or space it belongs to.

## Migrate

### Wiki shown as HTML

```java
// Before
String html = confluenceWysiwygConverter.convertWikiMarkupToXHtml(page, wiki);

// After
List<RuntimeException> errors = new ArrayList<>();
String html = xhtmlContent.convertWikiToView(wiki, new DefaultConversionContext(page.toPageContext()), errors);
```

Macros now render as on a page view. `convertWikiToView` throws the checked
`XMLStreamException` and `XhtmlException`, and reports rendering problems in `errors`
while still returning HTML: log them.

### Wiki stored as content

```java
// Before
String body = confluenceWysiwygConverter.convertWikiMarkupToXHtml(wiki, Long.toString(page.getId()));

// After
String body = xhtmlContent.convertWikiToStorage(wiki, new DefaultConversionContext(page.toPageContext()), errors);
```

`ContentBodyConversionService.convert(body, ContentRepresentation.STORAGE)` of a `WIKI`
body for the page gives the same storage format. It cannot convert wiki to view. A link
by title is stored without a space key, so it resolves in the space of the content that
holds the body.

### Editor XHTML back to wiki, and legacy editor HTML

```java
// Before
String wiki = confluenceWysiwygConverter.convertXHtmlToWikiMarkup(page, xhtml);

// After
String wiki = wysiwygConverter.convertXHtmlToWikiMarkup(xhtml);
```

`com.atlassian.renderer.wysiwyg.WysiwygConverter` is the converter the removed methods
called; the page was never used. Its `convertWikiMarkupToXHtml(page.toPageContext(),
wiki)` gives the old wiki output byte for byte, for code that needs it.

There is no supported conversion from storage format or view HTML to wiki. If your app
does that, keep the wiki markup as your source and convert it forward when needed, or
store and edit storage format directly.

### Preview

```java
PageContext context = page != null ? page.toPageContext() : new PageContext(spaceKey);
context.setOutputType(RenderContextOutputType.PREVIEW);
String html = xhtmlContent.convertWikiToView(wiki, new DefaultConversionContext(context), errors);
```

For `richtext` mode, convert the input with `wysiwygConverter.convertXHtmlToWikiMarkup`
first.

### Dependencies

Remove every `ConfluenceWysiwygConverter` field, constructor parameter,
`@ComponentImport`, `<component-import>`, `<osgi:reference>` and lookup, including those
for the methods that remain, and import `XhtmlContent` (bean `xhtmlContent`),
`ContentBodyConversionService` (bean `apiContentBodyService`) or `WysiwygConverter`
(bean `wysiwygConverter`) instead. Tests that asserted the legacy editor markup on HTML
that users see now assert the view or storage equivalent.

## Verify

1. Clean-build the module against Confluence 10.2.
2. Check the built classes, descriptors and Spring XML for leftover references:
   `bash <skill-directory>/scripts/check-absence.sh <module>`
   must print `ABSENCE CHECK PASSED` (`<skill-directory>` is the installed `confluence-wiki-conversion-migrate` skill
   folder).
3. On Confluence 11, and on 10.2 for the same jar, convert wiki markup with formatting,
   a link by title alone and a macro for a page: the result keeps the text, links to the
   page in its space and keeps the macro.

## Troubleshooting

| Symptom | Cause |
|---|---|
| `NoSuchMethodError: … ConfluenceWysiwygConverter.convertWikiMarkupToXHtml(…)` | A wiki conversion that was not migrated. |
| `NoSuchMethodError: … convertXHtmlToWikiMarkup(…ContentEntityObject…)` or `… convertToPreview(…)` | A reverse conversion or preview that was not migrated. |
| The app does not start on Confluence 11 | It still imports `ConfluenceWysiwygConverter`, which is no longer a plugin service. |
| A link renders as a broken-link placeholder | The conversion has no page context. |
| `Cannot convert from wiki to view` | `ContentBodyConversionService` was asked for view; use `XhtmlContent`. |

## The `confluence-wiki-conversion-migrate` skill

The skill automates the steps above in your repository.

- **Detection.** It searches source, tests, templates, descriptors, Spring XML and the
  built classes for the converter, its bean and the removed method names, resolves each
  hit, and classifies each call by what the app does with the result. It records each
  import of the converter.
- **Evidence.** It writes its discovery to
  `.migration-state/evidence/confluence-wiki-conversion/discovery.md` unless you name
  another location.
- **Changes.** It rewrites each call to the replacement for its use, keeping the page
  context, replaces the converter dependency, and updates tests that asserted the legacy
  editor markup. It asks before guessing: an unknown use, or a conversion of storage
  format to wiki, stops it.
- **Verification.** It clean-builds each changed module, runs
  `scripts/check-absence.sh`, which disassembles main and test classes and searches
  descriptors, Spring XML and the Spring Scanner index, and runs your tests. A runtime
  check it cannot run is reported as deferred.
