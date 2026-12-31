# Jira 12 API mapping

## Exact inventory

[api-inventory.tsv](api-inventory.tsv) holds every row with full JVM descriptors:
**98 changes for 11.3.7 → 12.0.0**. Every owner is a class an app could import
on the baseline. The rows are a selection from a comparison of the class files
of both versions, and each named replacement was checked to exist in the version
the hint names.

| Column | Meaning |
|---|---|
| `route` | `target-sdk-only`: the repair compiles only against the Jira 12 SDK. `both-sdks`: it also compiles against Jira 11. `no-replacement`: the class or member is gone and Jira 12 has no replacement for it, so there is no repair. |
| `before_descriptor`, `after_descriptor` | The member's JVM descriptor on each version, in the form `javap -s` prints. The same descriptor in both cells marks a source-only change: see [`PagerFilter`](#pagerfilter). |
| `hint` | The repair, or what to review when there is none. |
| `receivers` | Other Jira types through which a removed member was reachable. A call compiled against such a subtype names the subtype, not the declaring class. |

Scope: accessible public and protected declarations, compared between the class
files of Jira 11.3.7 and Jira 12.0.0. Left out on purpose: abstract methods
added to interfaces that an app consumes but does not implement
(`IndexAccessor.updateSchemaLazily`, `JiraKeyUtils.KeyMatcher.getProjectKeyPattern`
and `getIssueKeyPattern`) and members of types marked `@Internal`. The
constructor rows are a selection as well: implementation classes that Jira
creates itself, such as `DefaultVoteService`, changed their only constructor
too and have no row. A row is not proof that a class is a supported extension
point. For another target, verify the members the app actually uses against
that target's artifacts; a full product scan is not a prerequisite.

## Constructors

The 19 classes of `constructor-replacement` are under `com.atlassian.jira`. Each
had exactly one public constructor on 11.3.7 and has exactly one on 12.0.0; no
overload is retained, so the legacy `super(...)` or `new` call has no descriptor
to link against. The inventory has both constructors as `before_descriptor` and
`after_descriptor`, and names the difference in `change`.

New parameter types:

| Type | Qualified name | Notes |
|---|---|---|
| `PageBuilderService` | `com.atlassian.webresource.api.assembler.PageBuilderService` | Importable on both versions. Thirteen actions add it; `UserPickerBrowser` takes it in place of `JiraWebResourceManager`. |
| `ProjectManager` | `com.atlassian.jira.project.ProjectManager` | Inserted in the middle of `UserPickerBrowser` and `UserPickerFilter`. |
| `WatcherService` | `com.atlassian.jira.bc.issue.watcher.WatcherService` | Inserted in `ManageWatchers`; takes the place of `WatcherManager` in `VoteOrWatchIssue`. |
| `NonceService` | `com.atlassian.security.csp.api.internal.NonceService` | An `internal` package. **Review** how the target offers it to apps before extending `CommentTabPanel`. |
| `ApplicationProperties` | `com.atlassian.jira.config.properties.ApplicationProperties` | Jira's own interface in `jira-api`, on both versions; not the SAL type of the same simple name. Appended to `URLCFType`. |

## Adaptation rules and exceptions

| Case | Required adaptation |
|---|---|
| `GroupPickerBrowser` | A subclass with no explicit constructor, or one that calls `super()`, needs a constructor that takes `PageBuilderService`. |
| `CommentTabPanel` | **Review**, as above. Leave it unchanged and report it when the service cannot be obtained in a supported way. |

Follow [migration.md](migration.md) for the adaptation steps, the build change,
injection and verification.

## JiraUrl

On 11.3.7 `com.atlassian.jira.util.http.JiraUrl` extends
`org.apache.commons.httpclient.HttpURL` and adds a public constructor
`JiraUrl(String)` and `setQuery(List<NameValuePair>)`. On 12.0.0 it extends no
class, has no accessible constructor and keeps its two static methods,
`constructBaseUrl` and `extractActionFromURL`, with the same signatures. Jira 12
does not ship Commons HttpClient 3, so every member a `JiraUrl` object inherited
is gone with the supertype. `java.net.URI` reads a URL and
`com.atlassian.jira.util.UrlBuilder` builds one; both exist on both versions.

| On a `JiraUrl` object | Replacement | Difference |
|---|---|---|
| `new JiraUrl(text)` | `new URI(text)`; `new UrlBuilder(text)` to add parameters | See Construction below. |
| `getHost()` | `uri.getHost()` | `java.net.URI` returns `null` for a host name it does not accept, such as one with an underscore. |
| `getPort()` | `uri.getPort() == -1 ? 80 : uri.getPort()` | `JiraUrl` returned 80 where the text names no port; `java.net.URI` returns -1. |
| `getPath()` | `uri.getRawPath()` | Both return the path as written; `uri.getPath()` decodes escapes. `JiraUrl` returned `/` for a URL with a host and no path; `java.net.URI` returns an empty string. |
| `getQuery()` | `uri.getRawQuery()` | Both return the query as written; `uri.getQuery()` decodes escapes. `JiraUrl` turned `+` into a space and returned `null` for an empty query (`/p?`); `java.net.URI` returns an empty string. Both return `null` for a URL without a `?`. |
| `toString()`, `getEscapedURI()` | `uri.toString()`, `builder.asUrlString()` | `JiraUrl` escaped the text it was given (`%` became `%25`, a space `%20`), wrote the scheme in lower case and left out user info, a fragment and an empty query or port. The replacements return the text as written. |
| `setQuery(pairs)` | `builder.addParameter(name, value)` for each pair | See Query parameters below. |
| `URIException` in `throws` or `catch` | `URISyntaxException`, thrown by `new URI(text)` | `URIException` was an `IOException`; `URISyntaxException` is not. The accessors above and the methods of `UrlBuilder` declare no checked exception. |

Anything else is a **Review** item: another inherited member (`getURI()`,
`getScheme()`, `getFragment()`, `getEscapedPath()`, a setter), a `JiraUrl` object
passed, returned or stored as an `org.apache.commons.httpclient.URI` or
`HttpURL`, and an app class that extends `JiraUrl`. Report it with the member
and where it is used; do not guess a replacement.

Construction. `JiraUrl` read its text as not yet escaped: it accepted a space
and took `%20` as three literal characters. It accepted `http` or no scheme and
threw `URIException` for any other, `https` included, and for `null`.
`new URI(text)` reads the text as already escaped, accepts any scheme and
escapes nothing: a space raises the checked `URISyntaxException`
(`URI.create(text)` raises `IllegalArgumentException`) and `null` raises
`NullPointerException`. The constructors of `java.net.URI` that take the
components separately are the ones that escape, and they always turn `%` into
`%25`. Use `new URI(text)` where the text is a well-formed URL, such as a
configured base URL. The URL of a request is not always one: Jira has Tomcat
accept `|`, `{`, `}`, `^` and other characters unescaped, which `JiraUrl` read
and `new URI(text)` rejects. Where the text comes from a request, or the code
or its tests show that it can hold unescaped characters or be `null`, or that
the exception rejected other schemes, report the call as **Review**.

Query parameters. `setQuery` replaced the whole query, and an empty or `null`
list removed it; `UrlBuilder` keeps a query that its base text already has and
appends to it. `UrlBuilder` neither checks nor escapes the base text, and
parameters added to a base with a fragment land after the fragment: pass the URL
without query and fragment where the old query must go. The two encode
differently: `setQuery` wrote a space as `%20` and left `!`, `~`, `'`, `(` and
`)` as they are, `addParameter` writes `+` and percent-encodes those five; a form
decoder reads the same names and values from both. `setQuery` encoded in UTF-8;
`new UrlBuilder(base)` uses the character encoding Jira is configured with, and
`new UrlBuilder(base, "UTF-8", false)` names it. A `null` value threw
`IllegalArgumentException` in `setQuery` and becomes an empty value in
`addParameter`; a blank name was accepted by `setQuery` and throws
`IllegalArgumentException` in `addParameter`. `NameValuePair` is an HttpClient 3
type: keep the names and values in the app's own variables or collection.

## PagerFilter

`PagerFilter.getUnlimitedFilter()` has the same descriptor on both versions, so
a built app keeps linking. Its declaration changed from the raw `PagerFilter` to
`<T> PagerFilter<T>`, and against the Jira 12 SDK a call chained to the result
infers `PagerFilter<Object>`:

| Source | Against the Jira 12 SDK |
|---|---|
| `PagerFilter.getUnlimitedFilter().getCurrentPage(issues)` with a `List<Issue>` | `incompatible types: List<Issue> cannot be converted to List<Object>` |
| `.getPages(issues)` or `.generatePages(issues)` chained the same way with a `Collection<Issue>` | `no suitable method found for getPages(Collection<Issue>)` |
| The result cast to a typed filter, `(PagerFilter<Issue>) PagerFilter.getUnlimitedFilter()`, wherever the cast stands | `incompatible types: PagerFilter<Object> cannot be converted to PagerFilter<Issue>` |
| A `var` variable that holds the result, then passed, returned or assigned where a `PagerFilter<Issue>` is expected | `incompatible types: PagerFilter<Object> cannot be converted to PagerFilter<Issue>` |
| The result, without such a cast, passed as an argument, returned, assigned to a variable or field of a declared type, or followed by a call that takes no typed list or collection (`getMax()`) | Compiles unchanged; not a finding. |

Name the element type: assign the result to a `PagerFilter<Issue>` variable and
call the method on it, or write `PagerFilter.<Issue>getUnlimitedFilter()`. Both
forms compile against the Jira 11 SDK too. A `var` variable does not help: it
infers `PagerFilter<Object>` as well, and a call on it fails like the chained
one. Remove a cast to a typed filter; where a call follows the cast or the cast
initializes a `var` variable, write `PagerFilter.<Issue>getUnlimitedFilter()`
in its place.
