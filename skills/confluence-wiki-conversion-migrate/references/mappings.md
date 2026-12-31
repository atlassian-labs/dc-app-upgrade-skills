# Wiki and XHTML conversion mappings

`ConfluenceWysiwygConverter` is
`com.atlassian.confluence.pages.wysiwyg.ConfluenceWysiwygConverter`; `CEO` is
`com.atlassian.confluence.core.ContentEntityObject`. Every replacement below exists in
Confluence 10.2.15 and 11.1.0 (read from both jars and exercised on both runtimes),
so the migrated app keeps compiling against Confluence 10.2.

## What Confluence 11 removes

| Removed (interface and `DefaultConfluenceWysiwygConverter`) | JVM descriptor |
|---|---|
| `convertWikiMarkupToXHtml(CEO, String wiki)` | `convertWikiMarkupToXHtml:(Lcom/atlassian/confluence/core/ContentEntityObject;Ljava/lang/String;)Ljava/lang/String;` |
| `convertWikiMarkupToXHtml(String wiki, String pageId)` | `convertWikiMarkupToXHtml:(Ljava/lang/String;Ljava/lang/String;)Ljava/lang/String;` |
| `convertXHtmlToWikiMarkup(CEO, String xhtml)` | `convertXHtmlToWikiMarkup:(Lcom/atlassian/confluence/core/ContentEntityObject;Ljava/lang/String;)Ljava/lang/String;` |
| `convertToPreview(String content, String pageId, String spaceKey, String mode)` | `convertToPreview:(Ljava/lang/String;Ljava/lang/String;Ljava/lang/String;Ljava/lang/String;)Ljava/lang/String;` |
| `DefaultConfluenceWysiwygConverter#setWikiStyleRenderer` | implementation only |

The interface keeps `convertWikiMarkupToXHtml(CEO, String spaceKey, String wiki)`,
`convertWikiMarkupToXHtml(String wiki, String pageId, String spaceKey)` and
`convertXHtmlToWikiMarkup(String xhtml, String pageId)`, and its package stays
public. But Confluence 11 no longer declares the `confluenceWysiwygConverter` bean
`plugin:available`: on 11.1.0 the OSGi registry holds no
`ConfluenceWysiwygConverter` service (10.2.15: one). A `@ComponentImport`,
`<component-import>` or `<osgi:reference>` of it cannot be satisfied, so the app
does not start. Migrate the remaining overloads too.

## What the removed methods did

Read from the Confluence 10.2.15 bytecode:

| Removed | Equivalent call |
|---|---|
| `convertWikiMarkupToXHtml(ceo, wiki)` | `wysiwygConverter.convertWikiMarkupToXHtml(ceo != null ? new PageContext(ceo) : new PageContext((String) null), wiki)` |
| `convertWikiMarkupToXHtml(wiki, pageId)` | the same, with `ceo = contentEntityManager.getById(Long.parseLong(pageId))` |
| `convertXHtmlToWikiMarkup(ceo, xhtml)` | `wysiwygConverter.convertXHtmlToWikiMarkup(xhtml)`; the entity is ignored |
| `convertToPreview(content, pageId, spaceKey, mode)` | if `mode` is `richtext`, `content` is first converted from XHTML to wiki; then `wikiStyleRenderer.convertWikiToXHtml(context, wiki)` with the page's context (or `new PageContext(spaceKey)` when the page is null) and output type `preview` |

`wysiwygConverter` is `com.atlassian.renderer.wysiwyg.WysiwygConverter`, the
`wysiwygConverter` bean, which stays a plugin service in a public package on
Confluence 11.1.0. Observed on 10.2.15, the removed wiki methods and the renderer
call return byte-identical output.

## Output formats

The removed wiki methods return **legacy editor HTML**, not view HTML and not
storage format. For `*Release notes* for [Target page]` and a `{noformat}`
macro (the removed methods observed on 10.2.15, the replacements on 10.2.15 and
11.1.0):

| API | Link | Macro |
|---|---|---|
| removed `convertWikiMarkupToXHtml` / `WysiwygConverter#convertWikiMarkupToXHtml` | `<a href="/confluence/spaces/KEY/pages/<id>/Target+page" linktype="raw" wikidestination=…>` | `<div class="wysiwyg-macro" macroname="noformat" …>` around the rendered panel |
| `XhtmlContent#convertWikiToView` | `<a href="/confluence/spaces/KEY/pages/<id>/Target+page">` | `<div class="preformatted panel conf-macro output-block" data-macro-name="noformat" …>` |
| `XhtmlContent#convertWikiToStorage`, `ContentBodyConversionService` WIKI to STORAGE | `<ac:link><ri:page ri:content-title="Target page" /></ac:link>` | `<ac:structured-macro ac:name="noformat">…` |
| removed `convertToPreview` (markup mode) | `<a href="…" title="Target page">` | the rendered panel, no wrapper |

`convertWikiToView` without a page context rendered the link as a broken-link
placeholder (`A spaceKey and title are both required to render a page`). Always pass
the context of the page the wiki belongs to.

## Classify each site

| Class | Signal | Replacement |
|---|---|---|
| `view` | the HTML is returned to a browser: a REST or servlet response, a Velocity or Soy template, a macro's output, a web panel, an email body | [Wiki shown as HTML](#wiki-shown-as-html) |
| `storage` | the HTML becomes a content body: `setBodyAsString`, `BodyContent`, `ContentService` create or update, a draft or template body | [Wiki stored as content](#wiki-stored-as-content) |
| `editor` | the app's own editor or script parses the legacy editor attributes (`wysiwyg-macro`, `macroname`, `linktype`, `wikidestination`) | [Legacy editor HTML](#legacy-editor-html) |
| `reverse` | `convertXHtmlToWikiMarkup` of HTML that the app produced as legacy editor HTML | [Editor XHTML back to wiki](#editor-xhtml-back-to-wiki) |
| `preview` | `convertToPreview` | [Preview](#preview) |
| `storage-to-wiki` | `convertXHtmlToWikiMarkup` of storage format, view HTML or a page body | no supported API; [report](#storage-format-or-view-html-to-wiki) |
| `unknown` | the result leaves the code under inspection without a visible consumer | ask; do not guess |

## Wiki shown as HTML

```java
List<RuntimeException> errors = new ArrayList<>();
String html = xhtmlContent.convertWikiToView(wiki, new DefaultConversionContext(page.toPageContext()), errors);
```

`com.atlassian.confluence.xhtml.api.XhtmlContent`,
`com.atlassian.confluence.content.render.xhtml.DefaultConversionContext`. It throws
the checked `XMLStreamException` and `XhtmlException`; the removed method did not.
Macros render through their own plugins, so the HTML loses the legacy editor
wrappers and may require the page's web resources, as on a normal page view.
Rendering problems go into `errors`, and the HTML is still returned: log them where
the app logs, and keep returning the HTML.

## Wiki stored as content

Either service gives the same storage format (observed):

```java
// XhtmlContent
String storage = xhtmlContent.convertWikiToStorage(wiki, new DefaultConversionContext(page.toPageContext()), errors);

// ContentBodyConversionService (com.atlassian.confluence.api.service.content)
ContentBody body = (ContentBody) ContentBody.contentBodyBuilder()
        .content(Content.buildReference(ContentId.of(page.getId())))
        .representation(ContentRepresentation.WIKI)
        .value(wiki)
        .build();
String storage = contentBodyConversionService.convert(body, ContentRepresentation.STORAGE).getValue();
```

A link by title is stored relative to the content that holds it (no
`ri:space-key`): store the body in the space of the context page, or pass a context
whose space is that of the content being written. `ContentBodyConversionService`
cannot convert WIKI to VIEW (`UnsupportedOperationException: Cannot convert from
wiki to view`, observed on both runtimes); use `XhtmlContent` for HTML. Saving the
legacy editor HTML as a body was never storage format: report such code as a bug the
migration fixes.

## Legacy editor HTML

Only where the app needs the exact legacy editor markup:

```java
String editorHtml = wysiwygConverter.convertWikiMarkupToXHtml(page.toPageContext(), wiki);
```

This is the call the removed method made; the output is identical. Prefer
`convertWikiToView` or storage format unless the app's own code parses the
legacy attributes.

## Editor XHTML back to wiki

```java
String wiki = wysiwygConverter.convertXHtmlToWikiMarkup(xhtml);
```

The removed method ignored the entity, so drop the argument. Observed output on
both runtimes: `*Release notes* for [Target page|/display/KEY/Target+page]`.

## Preview

| `mode` | Replacement |
|---|---|
| any value but `richtext` (wiki markup) | `convertWikiToView(content, new DefaultConversionContext(context), errors)` with `context = page != null ? page.toPageContext() : new PageContext(spaceKey)` and `context.setOutputType(RenderContextOutputType.PREVIEW)` |
| `richtext` | first `wysiwygConverter.convertXHtmlToWikiMarkup(content)`, then the same |

`com.atlassian.renderer.RenderContextOutputType.PREVIEW` is `"preview"`. The
preview gains the view's macro markup (`conf-macro`, `data-macro-name`).

## Storage format or view HTML to wiki

Confluence 10.2 and 11 have no supported conversion from storage format or view
HTML to wiki markup. `ContentBodyConversionService` converts only to STORAGE,
EDITOR and the view formats; `WysiwygConverter#convertXHtmlToWikiMarkup` reads legacy
editor HTML and does not understand `ac:` and `ri:` elements. Report the site as
`BLOCKED`, with the redesign options for the developer: keep the wiki markup as the
app's source and convert it forward when needed, or store and edit storage format
directly. Do not write an app-local storage-to-wiki converter without that decision.

## Injection and packaging

| Service | Bean (for `ContainerManager`) | Plugin service interface |
|---|---|---|
| `XhtmlContent` | `xhtmlContent` | `com.atlassian.confluence.xhtml.api.XhtmlContent` |
| `ContentBodyConversionService` | `apiContentBodyService` | `com.atlassian.confluence.api.service.content.ContentBodyConversionService` |
| `WysiwygConverter` | `wysiwygConverter` | `com.atlassian.renderer.wysiwyg.WysiwygConverter` |

Inject the service as the app injects other host services: a constructor parameter
with `@ComponentImport` (Spring Scanner), a `<component-import>` or an
`<osgi:reference>`. Use `ContainerManager.getComponent` only where the class already
looks services up that way. Each is registered as a plugin service on 10.2.15 and
11.1.0 (observed). Their packages (`com.atlassian.confluence.xhtml.api`,
`com.atlassian.confluence.content.render.xhtml`, `com.atlassian.confluence.api.*`,
`com.atlassian.renderer.*`) are on the public package list of both versions; the
generated `Import-Package` needs no manual entry.
