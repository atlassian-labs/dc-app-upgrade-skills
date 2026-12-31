package com.atlassian.dc.p9enablement.migrate;

import org.junit.jupiter.api.Test;

import java.util.List;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertTrue;

class BundleDependencyModelTest {
    @Test
    void preservesCatalogOrderAndCoversEverySupportedFamily() {
        assertEquals(List.of(
                "commons-io", "commons-codec", "commons-text", "org-json", "jsoup", "jdom2", "rome",
                "commons-validator", "commons-pool2", "atlassian-util-concurrent", "xerces-xalan",
                "commons-collections3", "gson", "net-oauth", "jtidy", "jcip-annotations", "velocity-tools",
                "xstream"),
                List.copyOf(BundleDependencyModel.families().keySet()));

        assertDependency("commons-io", "commons-io:commons-io", "org/apache/commons/io/");
        assertDependency("commons-codec", "commons-codec:commons-codec", "org/apache/commons/codec/");
        assertDependency("commons-text", "org.apache.commons:commons-text", "org/apache/commons/text/");
        assertDependency("org-json", "org.json:json", "org/json/");
        assertDependency("jsoup", "org.jsoup:jsoup", "org/jsoup/");
        assertDependency("jdom2", "org.jdom:jdom2", "org/jdom2/");
        assertDependency("rome", "com.rometools:rome", "com/rometools/rome/");
        assertDependency("commons-validator", "commons-validator:commons-validator", "org/apache/commons/validator/");
        assertDependency("commons-pool2", "org.apache.commons:commons-pool2", "org/apache/commons/pool2/");
        assertDependency("atlassian-util-concurrent", "io.atlassian.util.concurrent:atlassian-util-concurrent",
                "io/atlassian/util/concurrent/");
        BundleDependencyModel.DependencySpec xerces = BundleDependencyModel.family("xerces-xalan").dependencies().get(0);
        assertEquals("xerces:xercesImpl", xerces.coordinate());
        assertEquals(List.of("org/apache/xerces/", "org/apache/xml/serialize/", "org/apache/wml/"),
                BundleDependencyModel.classPrefixes(xerces));
        assertDependency("commons-collections3", "commons-collections:commons-collections", "org/apache/commons/collections/");
        assertDependency("gson", "com.google.code.gson:gson", "com/google/gson/");
        assertDependency("net-oauth", "net.oauth.core:oauth", "net/oauth/");
        assertDependency("jtidy", "jtidy:jtidy", "org/w3c/tidy/");
        assertDependency("jcip-annotations", "net.jcip:jcip-annotations", "net/jcip/annotations/");
        assertDependency("velocity-tools", "velocity-tools:velocity-tools-generic", "org/apache/velocity/tools/generic/");
        assertDependency("xstream", "com.thoughtworks.xstream:xstream", "com/thoughtworks/xstream/");
    }

    @Test
    void bundlesXStreamWithItsPullParserAndKeepsAlternativeDriversOptional() {
        List<String> references = List.of(
                "com.thoughtworks.xstream.XStream", "com.thoughtworks.xstream.io.xml.DomDriver");

        assertEquals(List.of("com.thoughtworks.xstream:xstream", "io.github.x-stream:mxparser", "xmlpull:xmlpull",
                        "xpp3:xpp3_min"),
                coordinates(BundleDependencyModel.specsFor("xstream", references)));
        assertEquals(List.of("com.thoughtworks.xstream", "io.github.xstream.mxparser", "org.xmlpull.v1",
                        "org.xmlpull.mxp1"),
                BundleDependencyModel.bundledPackages("xstream", references));
        List<String> optional = BundleDependencyModel.optionalPackages("xstream", references);
        assertTrue(optional.containsAll(List.of(
                "org.joda.time.*", "org.jdom2.*", "org.dom4j.*", "javax.xml.bind.*", "net.sf.cglib.*", "sun.misc")));
        assertTrue(optional.containsAll(List.of("com.ibm.xml.xlxp.*", "com.sun.xml.internal.stream.*")));
        assertFalse(optional.contains("org.xmlpull.v1.*"));
        assertFalse(optional.contains("org.xmlpull.mxp1.*"));
        assertTrue(BundleDependencyModel.unsupportedPackagePrefixes("xstream").isEmpty());
    }

    @Test
    void addsJaxenOnlyWhenJdomXPathIsUsed() {
        assertEquals(List.of("org.jdom:jdom2"), coordinates(
                BundleDependencyModel.specsFor("jdom2", List.of("org.jdom2.Element"))));
        assertEquals(List.of("org.jdom:jdom2", "jaxen:jaxen"), coordinates(
                BundleDependencyModel.specsFor("jdom2", List.of("org.jdom2.xpath.XPathFactory"))));
        assertEquals(List.of("org.jaxen.*"), BundleDependencyModel.optionalPackages(
                "jdom2", List.of("org.jdom2.Element")));
        assertEquals(List.of("org.jdom.*", "org.dom4j.*", "nu.xom.*"), BundleDependencyModel.optionalPackages(
                "jdom2", List.of("org.jdom2.xpath.XPathFactory")));

        assertEquals(List.of("org.jdom.*", "org.dom4j.*", "nu.xom.*"), BundleDependencyModel.optionalPackages(
                "rome", List.of("com.rometools.rome.feed.synd.SyndFeed", "org.jdom2.xpath.XPathFactory")));
    }

    @Test
    void alwaysIncludesRomeCompanionsAndUsesJaxenOnlyForOptionalXPath() {
        assertEquals(List.of("com.rometools:rome", "com.rometools:rome-utils", "org.jdom:jdom2"), coordinates(
                BundleDependencyModel.specsFor("rome", List.of("com.rometools.rome.feed.synd.SyndFeed"))));

        List<BundleDependencyModel.DependencySpec> romeArtifacts = BundleDependencyModel.specsFor("rome", List.of()).stream()
                .filter(specification -> specification.coordinate().equals("com.rometools:rome")
                        || specification.coordinate().equals("com.rometools:rome-utils")).toList();
        assertEquals(2, romeArtifacts.size());
        assertTrue(romeArtifacts.stream()
                .allMatch(specification -> specification.exclusions().stream()
                        .anyMatch(exclusion -> exclusion.coordinate().equals("org.slf4j:slf4j-api"))));

        assertEquals(List.of("com.rometools.rome", "com.rometools.utils", "org.jdom2"),
                BundleDependencyModel.bundledPackages("rome", List.of("com.rometools.rome.feed.synd.SyndFeed")));
        assertEquals(List.of("org.jaxen.*"), BundleDependencyModel.optionalPackages(
                "rome", List.of("com.rometools.rome.feed.synd.SyndFeed")));
    }

    @Test
    void distinguishesValidatorRoutinesFromXmlRules() {
        BundleDependencyModel.DependencySpec routines = BundleDependencyModel.specsFor(
                "commons-validator", List.of("org.apache.commons.validator.routines.EmailValidator")).get(0);
        assertEquals(1, BundleDependencyModel.specsFor(
                "commons-validator", List.of("org.apache.commons.validator.routines.EmailValidator")).size());
        assertEquals(4, routines.exclusions().size());
        assertEquals(5, BundleDependencyModel.specsFor(
                "commons-validator", List.of("org.apache.commons.validator.Field")).size());
        assertEquals(List.of(
                "org.apache.commons.digester.*", "org.apache.commons.beanutils.*",
                "org.apache.commons.collections.*", "org.apache.commons.logging.*"),
                BundleDependencyModel.optionalPackages("commons-validator",
                        List.of("org.apache.commons.validator.routines.EmailValidator")));
    }

    @Test
    void selectsSupportedXercesArtifactsAndReportsHtmlAsUnsupported() {
        assertEquals(List.of(), BundleDependencyModel.specsFor(
                "xerces-xalan", List.of("org.apache.html.dom.HTMLDocumentImpl")));
        assertEquals(List.of("org.apache.html.dom"), BundleDependencyModel.unsupportedPackagePrefixes("xerces-xalan"));
        assertEquals(List.of("xerces:xercesImpl"), coordinates(BundleDependencyModel.specsFor(
                "xerces-xalan", List.of("org.apache.xml.serialize.OutputFormat"))));
        assertEquals(List.of("xalan:xalan", "xalan:serializer"), coordinates(BundleDependencyModel.specsFor(
                "xerces-xalan", List.of("org.apache.xml.res.XSLTProcessor"))));
        assertFalse(BundleDependencyModel.specsFor(
                "xerces-xalan", List.of("org.apache.xml.resolver.Catalog")).stream()
                .anyMatch(specification -> specification.coordinate().equals("xalan:xalan")));
        assertEquals(List.of("org.apache.xml.resolver*", "sun.io"), BundleDependencyModel.optionalPackages(
                "xerces-xalan", List.of("org.apache.xerces.parsers.DOMParser")));
    }

    @Test
    void modelsArtifactExclusionsAndJtidyOptionalAntPackages() {
        BundleDependencyModel.DependencySpec xerces = BundleDependencyModel.family("xerces-xalan").dependencies().get(0);
        assertEquals(List.of("javax/xml/", "org/xml/sax/", "org/w3c/dom/Document.class", "org/w3c/dom/Node.class"),
                BundleDependencyModel.forbiddenPrefixes(xerces));
        assertEquals(List.of("org.apache.tools.ant.*"), BundleDependencyModel.optionalPackages(
                "jtidy", List.of("org.w3c.tidy.Tidy")));
        assertTrue(BundleDependencyModel.classPrefixes(
                BundleDependencyModel.family("gson").dependencies().get(0)).get(0).startsWith("com/google/gson/"));
        assertEquals(List.of("com.google.errorprone.annotations.*"), BundleDependencyModel.optionalPackages(
                "gson", List.of("com.google.gson.Gson")));
        assertEquals(List.of("com.google.re2j.*", "org.jspecify.annotations.*"),
                BundleDependencyModel.optionalPackages("jsoup", List.of("org.jsoup.Jsoup")));
    }

    @Test
    void blocksJsoupRe2jUsageButAllowsOrdinaryJsoup() {
        for (String reference : List.of("org.jsoup.helper.Re2jRegex", "com.google.re2j.Pattern")) {
            BundleDependencyModel.FamilyAssessment assessment = BundleDependencyModel.assess(
                    "jsoup", List.of("org.jsoup.Jsoup", reference));

            assertTrue(assessment.dependencies().isEmpty());
            assertTrue(assessment.unsupported().isEmpty());
            assertEquals(List.of(
                    "jsoup re2j selector usage requires confirming and bundling its compatible re2j dependency"),
                    assessment.unresolved());
        }

        BundleDependencyModel.FamilyAssessment ordinary = BundleDependencyModel.assess(
                "jsoup", List.of("org.jsoup.Jsoup"));

        assertEquals(List.of("org.jsoup:jsoup"), coordinates(ordinary.dependencies()));
        assertEquals(List.of("org.jsoup.Jsoup"), ordinary.supportedReferences());
        assertTrue(ordinary.unresolved().isEmpty());
    }

    @Test
    void reportsUnsupportedHtmlWithoutBlockingSupportedXml() {
        for (List<String> supported : List.of(List.<String>of(), List.of("org.apache.xerces.parsers.DOMParser"))) {
            List<String> references = java.util.stream.Stream.concat(
                    supported.stream(), java.util.stream.Stream.of("org.apache.html.dom.HTMLDocumentImpl")).toList();
            BundleDependencyModel.FamilyAssessment assessment = BundleDependencyModel.assess("xerces-xalan", references);

            assertEquals(supported, assessment.supportedReferences());
            assertEquals(supported.isEmpty() ? List.of() : List.of("xerces:xercesImpl"),
                    coordinates(assessment.dependencies()));
            assertTrue(assessment.unresolved().isEmpty());
            assertEquals(List.of(new BundleDependencyModel.UnsupportedUsage("xerces", "xercesImpl",
                    "unsupported: org.apache.html.dom usage has no supported bundling repair")), assessment.unsupported());
        }
    }

    @Test
    void blocksUnverifiedPool2CglibPathsInsteadOfHidingTheirImports() {
        for (String reference : List.of("org.apache.commons.pool2.proxy.CglibProxyHandler",
                "org.apache.commons.pool2.proxy.CglibProxySource",
                "org.apache.commons.pool2.proxy.*", "net.sf.cglib.proxy.Enhancer")) {
            List<String> references = List.of("org.apache.commons.pool2.impl.GenericObjectPool", reference);
            var assessment = BundleDependencyModel.assess("commons-pool2", references);
            assertTrue(assessment.dependencies().isEmpty(), reference);
            assertEquals(1, assessment.unresolved().size(), reference);
            assertTrue(BundleDependencyModel.optionalPackages("commons-pool2", references).isEmpty(), reference);
        }
        var jdkProxy = BundleDependencyModel.assess("commons-pool2",
                List.of("org.apache.commons.pool2.proxy.JdkProxySource"));
        assertTrue(jdkProxy.unresolved().isEmpty());
        assertEquals(1, jdkProxy.dependencies().size());
    }

    @Test
    void supportsOrdinaryPool2WithOnlyTheUnusedCglibImportOptional() {
        List<String> references = List.of("org.apache.commons.pool2.impl.GenericObjectPool",
                "org.apache.commons.pool2.PooledObjectFactory", "org.apache.commons.pool2.KeyedObjectPool");
        var assessment = BundleDependencyModel.assess("commons-pool2", references);
        assertEquals(List.of("org.apache.commons:commons-pool2"), coordinates(assessment.dependencies()));
        assertTrue(assessment.unresolved().isEmpty());
        assertEquals(List.of("net.sf.cglib.proxy.*"),
                BundleDependencyModel.optionalPackages("commons-pool2", references));
        assertEquals(List.of("org.apache.commons.pool2"),
                BundleDependencyModel.bundledPackages("commons-pool2", references));
        assertEquals("2.12.1", assessment.dependencies().getFirst().version());
    }

    @Test
    void bundlesUtilConcurrentWithOnlyItsAnnotationImportsOptional() {
        List<String> references = List.of("io.atlassian.util.concurrent.LazyReference",
                "io.atlassian.util.concurrent.atomic.AtomicReference");
        var assessment = BundleDependencyModel.assess("atlassian-util-concurrent", references);
        assertEquals(List.of("io.atlassian.util.concurrent:atlassian-util-concurrent"),
                coordinates(assessment.dependencies()));
        assertEquals("5.0.4", assessment.dependencies().getFirst().version());
        assertTrue(assessment.unresolved().isEmpty());
        assertEquals(List.of("javax.annotation.*", "net.jcip.annotations.*"),
                BundleDependencyModel.optionalPackages("atlassian-util-concurrent", references));
        assertEquals(List.of("io.atlassian.util.concurrent"),
                BundleDependencyModel.bundledPackages("atlassian-util-concurrent", references));
    }

    @Test
    void bundlesJcipAnnotationsAloneWithoutOptionalImports() {
        List<String> references = List.of("net.jcip.annotations.GuardedBy", "net.jcip.annotations.ThreadSafe");
        var assessment = BundleDependencyModel.assess("jcip-annotations", references);
        assertEquals(List.of("net.jcip:jcip-annotations"), coordinates(assessment.dependencies()));
        assertEquals("1.0", assessment.dependencies().getFirst().version());
        assertTrue(assessment.unresolved().isEmpty());
        assertTrue(BundleDependencyModel.optionalPackages("jcip-annotations", references).isEmpty());
        assertEquals(List.of("net.jcip.annotations"),
                BundleDependencyModel.bundledPackages("jcip-annotations", references));
    }

    @Test
    void bundlesVelocityToolsWithCommonsLangOnlyWhenTheEscapeToolIsInReach() {
        List<String> sorting = List.of("org.apache.velocity.tools.generic.SortTool");
        var assessment = BundleDependencyModel.assess("velocity-tools", sorting);
        assertEquals(List.of("velocity-tools:velocity-tools-generic"), coordinates(assessment.dependencies()));
        assertEquals("1.4", assessment.dependencies().getFirst().version());
        assertTrue(assessment.unresolved().isEmpty());
        assertEquals(List.of("org.apache.velocity.tools.generic"),
                BundleDependencyModel.bundledPackages("velocity-tools", sorting));
        // Hidden by Jira and not bundled for this usage, so a pinned Import-Package must not require them.
        assertEquals(List.of("org.apache.commons.beanutils.*", "org.apache.commons.lang.*"),
                BundleDependencyModel.optionalPackages("velocity-tools", sorting));

        // A wildcard import can reach EscapeTool without naming it.
        for (String reference : List.of("org.apache.velocity.tools.generic.EscapeTool",
                "org.apache.velocity.tools.generic.*")) {
            var escaping = BundleDependencyModel.specsFor("velocity-tools", List.of(reference));
            assertEquals(List.of("velocity-tools:velocity-tools-generic", "commons-lang:commons-lang"),
                    coordinates(escaping), reference);
            assertEquals("2.6", escaping.getLast().version(), reference);
            assertEquals(List.of("org.apache.velocity.tools.generic", "org.apache.commons.lang"),
                    BundleDependencyModel.bundledPackages("velocity-tools", List.of(reference)), reference);
            // Commons Lang 2 is bundled here, so only the BeanUtils import is left to relax.
            assertEquals(List.of("org.apache.commons.beanutils.*"),
                    BundleDependencyModel.optionalPackages("velocity-tools", List.of(reference)), reference);
        }
    }

    @Test
    void doesNotPlanDependenciesWithoutObservedUsage() {
        for (String family : BundleDependencyModel.families().keySet()) {
            BundleDependencyModel.FamilyAssessment assessment = BundleDependencyModel.assess(family, List.of());
            assertTrue(assessment.dependencies().isEmpty());
            assertTrue(assessment.unsupported().isEmpty());
            assertTrue(assessment.unresolved().isEmpty());
        }
    }

    private static void assertDependency(String familyId, String coordinate, String prefix) {
        BundleDependencyModel.DependencySpec dependency = BundleDependencyModel.family(familyId).dependencies().get(0);
        assertEquals(coordinate, dependency.coordinate());
        assertEquals(List.of(prefix), BundleDependencyModel.classPrefixes(dependency));
    }

    private static List<String> coordinates(List<BundleDependencyModel.DependencySpec> specifications) {
        return specifications.stream().map(BundleDependencyModel.DependencySpec::coordinate).toList();
    }
}
