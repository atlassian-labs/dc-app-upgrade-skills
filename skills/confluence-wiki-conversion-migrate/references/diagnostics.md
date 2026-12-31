# Failure diagnosis

Signatures from Confluence 10.2.15 and 11.1.0. Classify the earliest relevant
cause, and separate observed runtime behavior from source-only evidence.

| Signature | Interpretation and next action |
|---|---|
| `NoSuchMethodError: 'java.lang.String com.atlassian.confluence.pages.wysiwyg.ConfluenceWysiwygConverter.convertWikiMarkupToXHtml(com.atlassian.confluence.core.ContentEntityObject, java.lang.String)'` (or the `(String, String)` overload) | A wiki conversion compiled against Confluence 10. Classify the site and apply [migration.md](migration.md). |
| `NoSuchMethodError: … ConfluenceWysiwygConverter.convertXHtmlToWikiMarkup(com.atlassian.confluence.core.ContentEntityObject, java.lang.String)` | A reverse conversion. Use `WysiwygConverter#convertXHtmlToWikiMarkup(String)` if the input is legacy editor HTML; otherwise report the site. |
| `NoSuchMethodError: … ConfluenceWysiwygConverter.convertToPreview(…)` | A preview. Use `convertWikiToView` with the preview output type. |
| The plugin does not start on Confluence 11: an unsatisfied service reference or a Spring Scanner timeout for `ConfluenceWysiwygConverter` | The app imports the converter, which Confluence 11 no longer registers as a plugin service. Remove the import and use the replacement services. |
| A converted page link renders as a broken-link placeholder (`A spaceKey and title are both required to render a page`) | The conversion has no page context. Pass `DefaultConversionContext(page.toPageContext())`. |
| `ServiceException: java.lang.UnsupportedOperationException: Cannot convert from wiki to view` | `ContentBodyConversionService` was asked for WIKI to VIEW. Use `XhtmlContent#convertWikiToView`, or convert to STORAGE. |
| `ComponentNotFoundException: … No bean named 'contentBodyConversionService'` | The bean is `apiContentBodyService`; better, import the `ContentBodyConversionService` service. |
| A test expects `wysiwyg-macro`, `linktype` or `wikidestination` | The test asserts the legacy editor format; see migration step 5. |

The `NoSuchMethodError` calls fail only when first reached. A successful install
does not show the app is clear: inspect bytecode with `javap -c` or exercise each
path.

Record exact versions, source locations, descriptors, sanitized errors and
commands. A clean compile or plugin enablement alone does not prove compatibility.
