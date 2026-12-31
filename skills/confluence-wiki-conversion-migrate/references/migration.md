# Behavior-preserving migration procedure

Use [mappings.md](mappings.md) for the replacements, output formats and services.
Do all edits yourself inside the approved scope; no other capability or its
artifacts are prerequisites. Keep the app's public names, REST and serialized
shapes, and existing tests' expected answers, except where an answer asserted legacy
editor markup (step 5). Do not bump the Confluence SDK: every replacement exists in
Confluence 10.2.

## 1. Keep the page context

Every wiki conversion resolves links, attachments and macros against a page
context. Carry over exactly the context the removed call used:

| Removed call | Context |
|---|---|
| `convertWikiMarkupToXHtml(ceo, wiki)` | `ceo.toPageContext()`; `new PageContext()` when `ceo` may be null |
| `convertWikiMarkupToXHtml(wiki, pageId)` | the entity the app already resolves for that id, or `contentEntityManager.getById(Long.parseLong(pageId))`, as the removed overload did: the id may name any content (a comment or custom content too), which `PageManager#getById` does not return. Keep the old `NumberFormatException` for a bad id, and `new PageContext()` when no entity has that id |
| the remaining 3-argument overloads | the same, or `new PageContext(spaceKey)` when the entity is null |
| `convertToPreview(…, pageId, spaceKey, …)` | the context of `contentEntityManager.getById(Long.parseLong(pageId))`, or `new PageContext(spaceKey)` when it is null |

Wrap it in `new DefaultConversionContext(context)`. A conversion without the page's
space renders a title-only link as broken.

## 2. Rewrite each site by its classification

```java
// Before: shown to the user
String html = confluenceWysiwygConverter.convertWikiMarkupToXHtml(page, wiki);

// After
List<RuntimeException> errors = new ArrayList<>();
String html = xhtmlContent.convertWikiToView(wiki, new DefaultConversionContext(page.toPageContext()), errors);
errors.forEach(error -> log.warn("Wiki rendering problem for content {}", page.getId(), error));
```

- `view`: `XhtmlContent#convertWikiToView`, as above. Handle or declare the checked
  `XMLStreamException` and `XhtmlException` the way the method already handles
  checked failures; do not swallow them silently.
- `storage`: `XhtmlContent#convertWikiToStorage` or `ContentBodyConversionService`
  WIKI to STORAGE ([mappings](mappings.md#wiki-stored-as-content)). Use the one the
  class already depends on; otherwise `XhtmlContent`. Write the body in the space
  of the context page, or use the target content's context.
- `editor`: `WysiwygConverter#convertWikiMarkupToXHtml(context, wiki)`, which keeps
  the legacy markup byte for byte.
- `reverse`: `WysiwygConverter#convertXHtmlToWikiMarkup(xhtml)`; drop the entity.
- `preview`: [Preview](mappings.md#preview).
- `storage-to-wiki`: do not edit; report as `BLOCKED` with the redesign options in
  [mappings.md](mappings.md#storage-format-or-view-html-to-wiki).
- `unknown`: do not edit; ask the developer what the result is used for, then
  classify the site again. It may well be `view` or `storage` with a consumer the
  scan cannot see, so do not offer the redesign options.

Also migrate calls to the overloads that remain on `ConfluenceWysiwygConverter`:
Confluence 11 no longer offers the converter as a plugin service.

## 3. Replace the converter dependency

- Remove the `ConfluenceWysiwygConverter` field, constructor or setter parameter,
  `@ComponentImport`, `<component-import>`, `<osgi:reference>` and
  `ContainerManager`/`ComponentLocator` lookup of `confluenceWysiwygConverter`.
- Add the replacement service the same way the class gets other host services
  ([injection](mappings.md#injection-and-packaging)). Add only the services the
  rewritten sites use.
- Update mocks and test wiring for the new dependency.

## 4. Descriptors and packaging

Remove descriptor and Spring XML entries for `confluenceWysiwygConverter` and
`ConfluenceWysiwygConverter`. Keep the generated `Import-Package`; an explicit
instruction needs `com.atlassian.confluence.xhtml.api`,
`com.atlassian.confluence.content.render.xhtml` and, for `WysiwygConverter`,
`com.atlassian.renderer.wysiwyg`, all exported by Confluence 10.2 and 11.

## 5. Tests

Keep tests' expectations about the content (text, links, macros). A test that
asserted the legacy editor wrappers (`wysiwyg-macro`, `linktype`,
`wikidestination`) on a `view` or `storage` site asserts the old format: change it
to the new format's equivalent and list it in the evidence. Do not weaken other
assertions.

## 6. Verify

Report each kind of check separately; none replaces the others.

1. **Build:** clean build of each changed module against the compile API in use.
2. **Absence:** after the clean build, run
   `bash <this skill>/scripts/check-absence.sh <module-dir>` for each changed
   module. It disassembles `target/classes` and `target/test-classes`, and
   searches descriptors, Spring XML and the Spring Scanner index. Only
   `ABSENCE CHECK PASSED` with exit 0 is clean.
   - `REMOVED API STILL REFERENCED`: finish steps 2 to 4, rebuild, rerun.
   - `ABSENCE CHECK FAILED`: the scan did not complete (no classes, test sources
     without `target/test-classes`, no JDK `javap` (set `JAVAP`), an unreadable
     class file, a failed resource search). Fix the cause and rerun.

   Embedded JARs (`META-INF/lib/*.jar`) are not scanned: check them by hand.
3. **Behavior:** run the app's existing tests. Where the app has a runtime test
   harness, convert wiki markup with formatting, a link by title alone and a macro
   for a page in a space, on Confluence 11: the result must keep the text, resolve
   the link to the page in the context page's space, and keep the macro. A call
   that only links, or plain text, proves nothing.
4. **Runtime:** a successful plugin install is not evidence. If no Confluence 11
   run is possible, say the runtime check is deferred; do not claim it passed.

## Evidence and limits

Record exact target and compile API, each changed file and API, the
classification and page context of each site, changed test expectations, reported
sites, commands run and outcomes (including the absence check's marker line).
Missing runtime validation stays deferred, not passed. This skill does not
introduce a report format; use the caller's.
