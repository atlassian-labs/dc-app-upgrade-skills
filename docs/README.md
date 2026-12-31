# Developer guides

One guide per migration skill, written for developers. The skills in
[`../skills`](../skills) are instructions for AI agents; these pages explain the
same migrations so you can do them by hand or understand what a skill does.

Each guide covers how to tell whether your code is affected, what to prepare,
the migration steps with before and after examples, how to verify the result,
common failures, and how the matching skill works.

## Start here

| Guide | What it covers |
|---|---|
| [`migrate-dc-app`](migrate-dc-app.md) | Orchestrates a Data Center app migration: assesses your modules, proposes the applicable skills and applies approved changes in dependency order. |

## Java and platform upgrades

| Guide | What it covers |
|---|---|
| [`java-25-readiness`](java-25-readiness.md) | Java 25 readiness blockers in plugins and libraries. |
| [`spring7-jakarta11-migrate`](spring7-jakarta11-migrate.md) | Spring 5/6 and `javax` to Spring 7 and Jakarta EE 11. |
| [`httpclient-to-5-migrate`](httpclient-to-5-migrate.md) | HttpClient 3 and 4 to HttpClient 5. |
| [`jackson-3-migrate`](jackson-3-migrate.md) | Jackson 2 to Jackson 3. |
| [`commons-lang-migrate`](commons-lang-migrate.md) | Move off the repackaged `gzipfilter` Commons Lang namespace. |
| [`joda-migrate`](joda-migrate.md) | Migrate Jira 12 and Confluence 11 date APIs and app-owned Joda-Time usage to Java time. |
| [`confluence-bandana-migrate`](confluence-bandana-migrate.md) | Move a Confluence app's Bandana data to supported stores, converting it on Confluence 10.2 before the upgrade to 11. |
| [`confluence-dao-migrate`](confluence-dao-migrate.md) | Move a Confluence app off the persistence DAOs that Confluence 11 removes, onto public managers that Confluence 10.2 and 11 both provide. |
| [`confluence-page-manager-migrate`](confluence-page-manager-migrate.md) | Move a Confluence app off the `PageManager`, `CommentManager` and `ContentEntityManager` methods that Confluence 11 removes, keeping one jar that builds against Confluence 10.2. |
| [`confluence-atlassian-user-migrate`](confluence-atlassian-user-migrate.md) | Move a Confluence app off the atlassian-user packages that Confluence 11 no longer exports, so one jar built against Confluence 10.2 imports none of them. |
| [`jira-collections4-migrate`](jira-collections4-migrate.md) | Migrate Jira 12 API calls and app-owned Commons Collections 3 code, including shared modules, to Commons Collections 4. |
| [`jira-lucene-migrate`](jira-lucene-migrate.md) | Find and migrate a Jira app's own Lucene code from the Lucene 7 of Jira 11 to the Lucene 10 of Jira 12. |
| [`confluence-darkfeatures-migrate`](confluence-darkfeatures-migrate.md) | Replace the dark-feature and core-feature APIs that Confluence 11 removes, and report per-user usages. |
| [`confluence-propertyset-migrate`](confluence-propertyset-migrate.md) | Move a Confluence app's user, content and space properties off OpenSymphony PropertySet, converting stored values on Confluence 10.2 before the upgrade to 11. |
| [`confluence-wiki-conversion-migrate`](confluence-wiki-conversion-migrate.md) | Move a Confluence app's wiki and XHTML conversions off the removed `ConfluenceWysiwygConverter` methods, keeping the page context and the output each use needs. |
| [`jira12-api-migrate`](jira12-api-migrate.md) | Find uses of changed Jira 12 API in your app; fix custom field indexers, Crowd event listeners, `JiraUrl` objects and replaced constructors. |

## Platform APIs and packaging

| Guide | What it covers |
|---|---|
| [`analytics-api-migrate`](analytics-api-migrate.md) | Move off the analytics API, which Platform 9 holds internal. |
| [`crowd-internal-api-migrate`](crowd-internal-api-migrate.md) | Move off internal Crowd packages onto the public Crowd API. |
| [`serviceloader-bootdelegation-readiness`](serviceloader-bootdelegation-readiness.md) | Assess JAXP, JAXB and `ServiceLoader` discovery that relies on boot delegation. |
| [`check-public-api-readiness`](check-public-api-readiness.md) | Check imported packages against the target product's public API. |
| [`confluence-xstream-wrapper-migrate`](confluence-xstream-wrapper-migrate.md) | Move a Confluence app off Confluence's XStream wrapper onto a serializer the app owns. |
| [`bundle-platform-dependencies`](bundle-platform-dependencies.md) | Discover and bundle platform libraries your app uses but does not ship. |
| [`transformerless-plugin-conversion`](transformerless-plugin-conversion.md) | Convert a plugin that needs AMPS runtime transformation into a transformerless OSGi plugin. |

## Frontend

| Guide | What it covers |
|---|---|
| [`react19-upgrade`](react19-upgrade.md) | Upgrade to React 19. |
| [`typescript-6-upgrade`](typescript-6-upgrade.md) | Migrate TypeScript 5.x projects to TypeScript 6. |
| [`upgrade-to-jquery-4`](upgrade-to-jquery-4.md) | Detect and migrate jQuery 4 incompatibilities. |
| [`atlaskit-upgrade`](atlaskit-upgrade.md) | Upgrade `@atlaskit` packages and migrate legacy buttons. |
| [`compiled-react-setup`](compiled-react-setup.md) | Verify and fix `@compiled/react` bundler and Babel setup. |
