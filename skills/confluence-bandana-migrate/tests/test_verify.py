"""verify: bridge and strict checks on synthetic jars shaped like the known good and failing designs."""

from __future__ import annotations

import copy
import tempfile
import unittest
from pathlib import Path

import support  # noqa: F401

from bandana import build, catalog, classify, jar, model, verify

import plan_fixtures as pf

GLOBAL = pf.context('global', expression='GLOBAL_CONTEXT')
SPACE = pf.context('space', expression='new ConfluenceBandanaContext(space)')
TITLE = pf.PACKAGE + '.title'
TASK = pf.PACKAGE + '.bandanamigration.BandanaMigrationTask'
READER = pf.PACKAGE + '.bandanamigration.LegacyBandanaReader'
VERSION_REF = 'com.atlassian.sal.api.ApplicationProperties#getVersion:()Ljava/lang/String;'
EXPORT = TASK + '#com.atlassian.sal.api.upgrade.PluginUpgradeTask'
READER_REFS = [catalog.BANDANA_MANAGER, catalog.BANDANA_CONTEXT, catalog.NO_PARENT_BANDANA_CONTEXT,
               catalog.CONFLUENCE_BANDANA_CONTEXT]


def optional_imports():
    return [model.ManifestImport(package=p, resolution='optional', raw=p + ';resolution:=optional')
            for p in catalog.BANDANA_ROOT_PACKAGES]


def mandatory_imports():
    return [model.ManifestImport(package=p, resolution='mandatory', raw=p) for p in catalog.BANDANA_ROOT_PACKAGES]


def task_class(**overrides):
    values = dict(start_loaded=True, start_loaded_by=['index:component'],
                  bandana_strings=[catalog.BANDANA_MANAGER], method_refs=[VERSION_REF],
                  athrow_methods=['doUpgrade'], class_refs=[READER, 'com.atlassian.sal.api.ApplicationProperties'],
                  signature_types=['com.atlassian.sal.api.pluginsettings.PluginSettingsFactory', READER])
    values.update(overrides)
    return pf.jar_class(TASK, **values)


def reader_class(**overrides):
    values = dict(bandana_refs=list(READER_REFS), class_refs=list(READER_REFS))
    values.update(overrides)
    return pf.jar_class(READER, **values)


def app_class(name=pf.BOARD_SETTINGS, **overrides):
    values = dict(start_loaded=True, start_loaded_by=['annotation:Component'],
                  class_refs=['com.atlassian.sal.api.pluginsettings.PluginSettingsFactory'])
    values.update(overrides)
    return pf.jar_class(name, **values)


def jar_scan(classes, *, imports=None, index=None, **facts):
    values = dict(bandana_imports=optional_imports() if imports is None else imports,
                  spring_index={'exports': [EXPORT]} if index is None else index)
    values.update(facts)
    return jar.JarScan(facts=pf.jar_facts(**values), classes=list(classes), findings=[], incomplete=[],
                       excluded_counts={})


def bridge_plan():
    plan = pf.sample_plan('global-string')
    assert plan.task is not None and plan.task.class_name == TASK
    return plan


def clean_rescan():
    reader_file = 'src/main/java/com/example/teamboard/bandanamigration/LegacyBandanaReader.java'
    return pf.scan_result([pf.read(READER, 30, GLOBAL, pf.key(TITLE), file=reader_file)])


def results(result):
    return {check.id: check.result for check in result.checks}


def failed(result):
    return sorted((c.id for c in result.checks if c.result == 'fail' and c.required), key=lambda i: int(i[1:]))


def generated_jar(**overrides):
    return jar_scan([task_class(), reader_class(), app_class()], **overrides)


class CalibrationTests(unittest.TestCase):
    """Synthetic equivalents of the reference shapes."""

    def run_verify(self, scan, mode='bridge', plan=None, rescan=None):
        return verify.verify(scan, plan or bridge_plan(), rescan or clean_rescan(), mode=mode)

    def test_generated_shape_passes_bridge_and_fails_strict(self):
        result = self.run_verify(generated_jar())
        self.assertEqual(result.verdict, 'PASS', failed(result))
        self.assertEqual([c.id for c in result.checks], list(catalog.CHECK_ORDER))
        self.assertEqual(results(result)['V12'], 'info')
        strict = self.run_verify(generated_jar(), mode='strict')
        self.assertEqual(strict.verdict, 'FAIL')
        self.assertIn('V1', failed(strict))
        self.assertIn('V6', failed(strict))
        self.assertIn('V14', failed(strict))

    def test_v1_unmigrated_app(self):
        scan = jar_scan([app_class(bandana_refs=[catalog.BANDANA_MANAGER])], imports=mandatory_imports(), index={})
        result = self.run_verify(scan)
        self.assertEqual(result.verdict, 'FAIL')
        self.assertIn('V1', failed(result))
        self.assertIn('V6', failed(result))

    def test_a1_injected_mandatory(self):
        scan = jar_scan([task_class(bandana_refs=[catalog.BANDANA_MANAGER]), app_class()],
                        imports=mandatory_imports())
        result = self.run_verify(scan)
        self.assertEqual(result.verdict, 'FAIL')
        self.assertIn('V1', failed(result))
        self.assertIn('V6', failed(result))

    def test_a2_injected_optional(self):
        scan = jar_scan([task_class(bandana_refs=[catalog.BANDANA_MANAGER],
                                    signature_types=[catalog.BANDANA_MANAGER]), app_class()])
        result = self.run_verify(scan)
        self.assertEqual(result.verdict, 'FAIL')
        self.assertIn('V1', failed(result))
        self.assertNotIn('V6', failed(result))
        started_reader = jar_scan([task_class(), reader_class(start_loaded=True, start_loaded_by=['descriptor']),
                                   app_class()])
        self.assertIn('V2', failed(self.run_verify(started_reader)))

    def test_a3_inline_calls(self):
        scan = jar_scan([task_class(bandana_refs=[catalog.BANDANA_MANAGER, catalog.BANDANA_CONTEXT]), app_class()])
        result = self.run_verify(scan)
        self.assertEqual(result.verdict, 'FAIL')
        self.assertIn('V1', failed(result))

    def test_reference_v2_fails_only_the_task_shape(self):
        scan = jar_scan([task_class(method_refs=[], athrow_methods=[]), reader_class(), app_class()])
        result = self.run_verify(scan)
        self.assertEqual(failed(result), ['V4'])

    def test_v2_without_task(self):
        plan = classify.build_plan(pf.sample_scan('global-string'))
        self.assertIsNone(plan.task)
        scan = jar_scan([app_class()], index={})
        strict = self.run_verify(scan, mode='strict', plan=plan, rescan=pf.scan_result([]))
        self.assertEqual(strict.verdict, 'FAIL')
        self.assertEqual(failed(strict), ['V6'])
        bridge = self.run_verify(scan, plan=plan, rescan=pf.scan_result([]))
        for check_id in ('V1', 'V2', 'V3', 'V4', 'V5'):
            self.assertIn(results(bridge)[check_id], ('pass', 'n/a'), check_id)

    def test_missing_import_fails_v6(self):
        result = self.run_verify(generated_jar(imports=[]))
        self.assertEqual(result.verdict, 'FAIL')
        self.assertEqual(failed(result), ['V6'])
        one = self.run_verify(generated_jar(imports=optional_imports()[:1]))
        self.assertEqual(failed(one), ['V6'])
        dynamic = self.run_verify(generated_jar(dynamic_imports=['com.atlassian.*']))
        self.assertEqual(failed(dynamic), ['V6'])

    def test_other_checks(self):
        cases = {
            'V3': jar_scan([task_class(), reader_class(), app_class(class_refs=[READER])]),
            'V5': jar_scan([task_class(), reader_class(), app_class(signature_types=[READER])]),
            'V7': jar_scan([task_class(), reader_class(), app_class(major=69)]),
            'V8': jar_scan([task_class(), reader_class(), app_class()], plugin_key=None),
            'V9': jar_scan([task_class(), reader_class(), app_class()], spring_xml_classes=[catalog.BANDANA_MANAGER]),
            'V10': jar_scan([task_class(), reader_class(), app_class(method_refs=[
                'com.atlassian.sal.api.pluginsettings.PluginSettingsFactory#createSettingsForNamespace:'
                '(Ljava/lang/String;)Lcom/atlassian/sal/api/pluginsettings/PluginSettings;'])]),
            'V11': jar_scan([task_class(), reader_class(), app_class(bandana_strings=['bandanaManager'])]),
            'V13': jar_scan([task_class(), reader_class(), app_class()], index={}),
        }
        for check_id, scan in cases.items():
            self.assertEqual(failed(self.run_verify(scan)), [check_id], check_id)
        internal = jar_scan([task_class(), reader_class(class_refs=READER_REFS + [
            'com.atlassian.bandana.DefaultBandanaManager']), app_class()])
        self.assertEqual(failed(self.run_verify(internal)), ['V11'])
        components = jar_scan([task_class(), reader_class(), app_class()], descriptor_modules={'component': 1})
        self.assertEqual(failed(self.run_verify(components)), ['V8'])

    def test_qualified_task_needs_the_qualifier_package(self):
        # the Spring Scanner task next to an ExtendedPluginSettingsFactory import carries @Qualifier: the built
        # manifest must import org.springframework.beans.factory.annotation (not optionally)
        plan = bridge_plan()
        self.assertEqual(plan.task.registration, 'spring-scanner')
        plan.task.extended_factory_imports = ['extendedPluginSettingsFactory']
        for header, outcome in (('', 'fail'), ('org.springframework.beans.factory.annotation', 'pass'),
                                ('org.springframework.beans.factory.annotation;resolution:=optional', 'fail'),
                                ('com.atlassian.sal.api.pluginsettings,org.springframework.beans.factory.annotation',
                                 'pass')):
            with self.subTest(header=header):
                scan = generated_jar()
                scan.import_entries = build.parse_import_package(header)
                result = verify.verify(scan, plan, clean_rescan(), mode='bridge')
                self.assertEqual(results(result)['V13'], outcome)
                if outcome == 'fail':
                    v13 = next(c for c in result.checks if c.id == 'V13')
                    self.assertEqual([o.get('entry') for o in v13.offenders],
                                     ['org.springframework.beans.factory.annotation'])
        # an unqualified task (no Extended import) needs no such import
        self.assertEqual(results(self.run_verify(generated_jar()))['V13'], 'pass')

    def test_xstream_module(self):
        scan = generated_jar(descriptor_modules={'xstream-security': 1})
        self.assertEqual(results(self.run_verify(scan))['V12'], 'info')
        self.assertIn('V12', failed(self.run_verify(scan, mode='strict')))

    def test_rescan_finding_outside_quarantine(self):
        rescan = pf.scan_result([pf.read(pf.BOARD_STORE, 9, GLOBAL, pf.key(TITLE))])
        self.assertEqual(failed(self.run_verify(generated_jar(), rescan=rescan)), ['V14'])
        test_only = pf.scan_result([pf.read(pf.BOARD_STORE, 9, GLOBAL, pf.key(TITLE), scope='test')])
        self.assertEqual(self.run_verify(generated_jar(), rescan=test_only).verdict, 'PASS')
        excluded = verify.verify(generated_jar(), bridge_plan(), rescan, mode='bridge', exclusions=[
            model.Exclusion(package=pf.PACKAGE, path=None, source='caller', codes=None)])
        self.assertEqual(excluded.verdict, 'PASS')
        self.assertIn(pf.PACKAGE, [e.package for e in excluded.excluded])


    def test_rescan_presence_check_in_the_task(self):
        # the task's presence check is a string naming the manager class; the rescan finds it as a reflective literal
        task_file = 'src/main/java/com/example/teamboard/bandanamigration/BandanaMigrationTask.java'
        rescan = pf.scan_result(clean_rescan().findings + [pf.finding(
            'acquire.reflective', TASK, 40, file=task_file, facts={'literal': catalog.BANDANA_MANAGER},
            upgrade_task=True)])
        self.assertEqual(self.run_verify(generated_jar(), rescan=rescan).verdict, 'PASS')
        self.assertIn('V14', failed(self.run_verify(generated_jar(), mode='strict', rescan=rescan)))
        other = pf.scan_result(clean_rescan().findings + [pf.finding(
            'acquire.reflective', TASK, 41, file=task_file, facts={'literal': 'bandanaManager'}, upgrade_task=True)])
        self.assertEqual(failed(self.run_verify(generated_jar(), rescan=other)), ['V14'])


class DataSiteTests(unittest.TestCase):
    """V15: a data site that no task copy covers keeps its reads and writes."""

    def plan(self):
        findings = [pf.read(pf.BOARD_SETTINGS, 10, GLOBAL, pf.key(TITLE)), pf.acquisition(pf.BOARD_SETTINGS, 4)]
        plan = classify.build_plan(pf.scan_result(findings))
        site = plan.site('global:_GLOBAL/' + TITLE)
        self.assertEqual((site.kind, site.covered_by_task), ('data', False))
        return plan

    def jar(self):
        return jar_scan([pf.jar_class(pf.BOARD_SETTINGS, bandana_refs=[catalog.BANDANA_MANAGER],
                                      class_refs=[catalog.BANDANA_MANAGER])], index={})

    def test_read_moved_without_conversion_fails(self):
        plan = self.plan()
        unchanged = pf.scan_result([pf.read(pf.BOARD_SETTINGS, 12, GLOBAL, pf.key(TITLE)),
                                    pf.acquisition(pf.BOARD_SETTINGS, 4)])
        self.assertEqual(results(verify.verify(self.jar(), plan, unchanged, mode='bridge'))['V15'], 'pass')
        # the read now goes to plugin settings with no conversion: the rescan no longer shows it
        moved = pf.scan_result([pf.acquisition(pf.BOARD_SETTINGS, 4)])
        result = verify.verify(self.jar(), plan, moved, mode='bridge')
        self.assertEqual(result.verdict, 'FAIL')
        self.assertIn('V15', failed(result))
        check = next(c for c in result.checks if c.id == 'V15')
        self.assertEqual(check.offenders, [{'site': 'global:_GLOBAL/' + TITLE, 'detail':
                                            'data site changed without a conversion: reads 0 of 1; no longer in '
                                            + pf.BOARD_SETTINGS}])
        # moved to another class: the same failure
        elsewhere = pf.scan_result([pf.read(pf.BOARD_STORE, 12, GLOBAL, pf.key(TITLE))])
        self.assertIn('V15', failed(verify.verify(self.jar(), plan, elsewhere, mode='bridge')))
        self.assertEqual(results(verify.verify(self.jar(), plan, moved, mode='strict'))['V15'], 'n/a')
        # a plan whose conversion package holds a reader of the site: the read moved there with its conversion
        with_reader = copy.deepcopy(plan)
        with_reader.quarantine = bridge_plan().quarantine
        self.assertIn(READER, with_reader.quarantine.classes)
        converted = pf.scan_result([pf.read(READER, 30, GLOBAL, pf.key(TITLE), file='src/main/java/com/example/'
                                            'teamboard/bandanamigration/LegacyBandanaReader.java')])
        self.assertEqual(results(verify.verify(self.jar(), with_reader, converted, mode='bridge'))['V15'], 'pass')

    def test_app_context_site_unchanged_passes(self):
        AppContextSite(self, serializer=False).check_unchanged()

    def test_serializer_context_site_unchanged_passes(self):
        AppContextSite(self, serializer=True).check_unchanged()

    def test_app_context_site_read_moved_fails(self):
        AppContextSite(self, serializer=False).check_moved()

    def test_serializer_context_site_read_moved_fails(self):
        AppContextSite(self, serializer=True).check_moved()

    def test_jar_linked_serializer_context_site(self):
        AppContextSite(self, serializer=True, jar_link=True).check_jar_link()

    def test_settings_manager_site_unchanged_passes(self):
        # a SettingsManager read and write of the same key: the site's reads and writes, which V15 must count
        site = 'settings-manager:_GLOBAL/' + catalog.settings_manager_key(pf.PACKAGE)
        board_key = pf.key(pf.PACKAGE)

        def findings(read_class=pf.BOARD_SETTINGS, write_class=pf.BOARD_SETTINGS):
            return [pf.finding('legacy.settings-manager', read_class, 10, k=board_key,
                               symbol='com.atlassian.confluence.setup.settings.SettingsManager#getPluginSettings',
                               facts={'method': 'getPluginSettings'}),
                    pf.finding('legacy.settings-manager', write_class, 14, k=board_key,
                               symbol='com.atlassian.confluence.setup.settings.SettingsManager#updatePluginSettings',
                               facts={'method': 'updatePluginSettings'})]

        plan = classify.build_plan(pf.scan_result(findings()))
        planned = plan.site(site)
        self.assertEqual((planned.kind, planned.covered_by_task), ('data', False))
        self.assertEqual((len(planned.reads), len(planned.writes)), (1, 1))

        def v15(rescan):
            return next(c for c in verify.verify(self.jar(), plan, pf.scan_result(rescan), mode='bridge').checks
                        if c.id == 'V15')

        check = v15(findings())
        self.assertEqual((check.result, check.offenders), ('pass', []))
        # the write is gone: one write short
        check = v15(findings()[:1])
        self.assertEqual(check.offenders, [{'site': site, 'detail': 'data site changed without a conversion: '
                                            'writes 0 of 1'}])
        # the read and the write moved to another class
        check = v15(findings(pf.BOARD_STORE, pf.BOARD_STORE))
        self.assertEqual(check.offenders, [{'site': site, 'detail': 'data site changed without a conversion: '
                                            'no longer in ' + pf.BOARD_SETTINGS}])

    def test_task_constructor_creating_a_bandana_class_fails_v4(self):
        scan = jar_scan([task_class(init_new_types=[READER]), reader_class(), app_class()])
        result = verify.verify(scan, bridge_plan(), clean_rescan(), mode='bridge')
        self.assertIn('V4', failed(result))
        check = next(c for c in result.checks if c.id == 'V4')
        self.assertIn('creates ' + READER + ' in its constructor', check.offenders[0]['detail'])


class AppContextSite:
    """A data site read through an app-defined context, held by its open decisions. The plan lists the context class
    (and, for a context that supplies a serializer, the serializer class) with the site's classes, though only the
    usage class reads the site."""

    LAYOUTS = pf.PACKAGE + '.layouts'
    KEY = pf.PACKAGE + '.board.layout'
    SERIALIZER = pf.PACKAGE + '.BoardLayoutSerializer'
    SITE = 'app-class:{}/{}'.format(LAYOUTS, KEY)

    # in the jar case, a serializer outside the context's package: only the context class's references link them
    JAR_SERIALIZER = pf.PACKAGE + '.codec.BoardLayoutSerializer'

    def __init__(self, test, *, serializer, jar_link=False):
        self.test = test
        self.serializer = serializer
        self.jar_link = jar_link
        if jar_link:
            self.SERIALIZER = self.JAR_SERIALIZER

    def scan(self, findings, *, linked=True):
        if not self.jar_link:
            return pf.scan_result(findings)
        refs = [self.SERIALIZER] if linked else []
        return pf.scan_result(findings, jars=[pf.jar_facts()],
                              jar_classes=[pf.jar_class(pf.LAYOUT_CONTEXT, class_refs=refs),
                                           pf.jar_class(self.SERIALIZER), pf.jar_class(pf.BOARD_STORE)])

    def findings(self, read_class=pf.BOARD_STORE, *, with_serializer=True):
        ctx = pf.context('app-class', self.LAYOUTS, expression='new BoardLayoutContext()', app_class=pf.LAYOUT_CONTEXT,
                         parent_null=True)
        context_key = {'kind': 'constant', 'value': self.LAYOUTS, 'prefix': None, 'length': len(self.LAYOUTS),
                       'expression': 'CONTEXT_KEY', 'userDerived': False}
        out = [pf.read(read_class, 20, ctx, pf.key(self.KEY), pf.LAYOUT if self.serializer else catalog.STRING),
               pf.acquisition(pf.BOARD_STORE, 4),
               pf.finding('type.context-impl', pf.LAYOUT_CONTEXT, 8, implements_bandana=True,
                          facts={'contextKey': context_key, 'parentNull': True,
                                 'serializerFactory': self.serializer})]
        if self.serializer:
            out.append(pf.finding('type.serializer-factory', pf.LAYOUT_CONTEXT, 9, implements_bandana=True))
            if with_serializer:
                out.append(pf.finding('type.serializer', self.SERIALIZER, 3, implements_bandana=True,
                                      facts={'usedDirectly': False,
                                             'codecCalls': {'serialize': [pf.LAYOUT + '#toText'],
                                                            'deserialize': [pf.LAYOUT + '#parse']}}))
        return out

    def plan(self):
        plan = classify.build_plan(self.scan(self.findings()))
        site = plan.site(self.SITE)
        self.test.assertEqual((site.kind, site.covered_by_task), ('data', False))
        wanted = [pf.BOARD_STORE, pf.LAYOUT_CONTEXT] + ([self.SERIALIZER] if self.serializer else [])
        self.test.assertEqual(sorted(site.classes), sorted(wanted))
        return plan

    def v15(self, plan, findings, mode='bridge', *, linked=True):
        jar = jar_scan([pf.jar_class(pf.BOARD_STORE, bandana_refs=[catalog.BANDANA_MANAGER],
                                     class_refs=[catalog.BANDANA_MANAGER])], index={})
        return next(c for c in verify.verify(jar, plan, self.scan(findings, linked=linked), mode=mode).checks
                    if c.id == 'V15')

    def check_jar_link(self):
        plan = self.plan()
        self.test.assertEqual(self.v15(plan, self.findings()).offenders, [])
        self.test.assertEqual(self.v15(plan, self.findings()).result, 'pass')
        # the serializer class is gone, or the context no longer refers to it
        for check in (self.v15(plan, self.findings(with_serializer=False)),
                      self.v15(plan, self.findings(), linked=False)):
            self.test.assertEqual(check.offenders, [{'site': self.SITE, 'detail': 'data site changed without a '
                                                     'conversion: no longer in ' + self.SERIALIZER}])
        # without jars the package link applies, and this serializer is in another package: the plan would not list it
        package_plan = classify.build_plan(pf.scan_result(self.findings()))
        self.test.assertNotIn(self.SERIALIZER, package_plan.site(self.SITE).classes)

    def check_unchanged(self):
        plan = self.plan()
        # the unchanged tree: the context and serializer classes hold no read, and need none
        check = self.v15(plan, self.findings())
        self.test.assertEqual((check.result, check.offenders), ('pass', []))
        self.test.assertEqual(self.v15(plan, self.findings(), mode='strict').result, 'n/a')

    def check_moved(self):
        plan = self.plan()
        # the read moved out of the usage class, into another class or into the context class: it moved without a
        # conversion
        for other in (pf.BOARD_SETTINGS, pf.LAYOUT_CONTEXT):
            check = self.v15(plan, self.findings(other))
            self.test.assertEqual(check.result, 'fail', other)
            self.test.assertEqual(check.offenders, [{'site': self.SITE, 'detail': 'data site changed without a '
                                                     'conversion: no longer in ' + pf.BOARD_STORE}])
        if self.serializer:
            # the serializer that reads the stored values is gone
            check = self.v15(plan, self.findings(with_serializer=False))
            self.test.assertEqual(check.offenders, [{'site': self.SITE, 'detail': 'data site changed without a '
                                                     'conversion: no longer in ' + self.SERIALIZER}])


class ResidueTests(unittest.TestCase):
    def residue_plan(self):
        findings = [pf.read(pf.BOARD_SETTINGS, 10, GLOBAL, pf.key(TITLE)),
                    pf.read(pf.BOARD_SETTINGS, 40, SPACE, pf.key('s.k')),
                    pf.acquisition(pf.BOARD_SETTINGS, 4)]
        with pf.holds(*pf.all_holds_except('default-key-prefix', 'default-release-mode')):
            plan = classify.build_plan(pf.scan_result(findings))
        self.assertEqual([r.class_name for r in plan.residue], [pf.BOARD_SETTINGS])
        return plan

    def rescan(self):
        return pf.scan_result([pf.read(pf.BOARD_SETTINGS, 40, SPACE, pf.key('s.k')),
                               pf.acquisition(pf.BOARD_SETTINGS, 4)])

    def residue_jar(self, *extra):
        settings = pf.jar_class(pf.BOARD_SETTINGS, bandana_refs=[catalog.BANDANA_MANAGER],
                                class_refs=[catalog.BANDANA_MANAGER])
        return jar_scan([task_class(), reader_class(), settings] + list(extra))

    def test_pass_with_residue(self):
        plan = self.residue_plan()
        result = verify.verify(self.residue_jar(), plan, self.rescan(), mode='bridge')
        self.assertEqual(result.verdict, 'PASS_WITH_RESIDUE', failed(result))
        self.assertEqual(results(result)['V1'], 'residue')
        self.assertEqual(results(result)['V14'], 'residue')
        self.assertEqual([r.class_name for r in result.residue], [pf.BOARD_SETTINGS])
        self.assertEqual(verify.require_pass_exit(result, None), 1)
        self.assertEqual(verify.require_pass_exit(result, plan), 0)
        other = copy.deepcopy(plan)
        other.residue = []
        self.assertEqual(verify.require_pass_exit(result, other), 1)
        strict = verify.verify(self.residue_jar(), plan, self.rescan(), mode='strict')
        self.assertEqual(strict.verdict, 'FAIL')

    def test_bean_naming_the_class_fails(self):
        plan = self.residue_plan()
        bean = app_class(pf.BOARD_STORE, signature_types=[pf.BOARD_SETTINGS])
        result = verify.verify(self.residue_jar(bean), plan, self.rescan(), mode='bridge')
        self.assertEqual(result.verdict, 'FAIL')
        self.assertIn('V1', failed(result))

    def test_start_loaded_residue_fails(self):
        plan = self.residue_plan()
        scan = self.residue_jar()
        for item in scan.classes:
            if item.name == pf.BOARD_SETTINGS:
                item.start_loaded = True
                item.start_loaded_by = ['annotation:Component']
        self.assertEqual(verify.verify(scan, plan, self.rescan(), mode='bridge').verdict, 'FAIL')

    def test_class_created_in_a_start_loaded_constructor_is_not_residue(self):
        # a start-loaded bean that creates the residue class in its constructor (kept in an Object field, so no
        # signature names it) loads it at start; on Confluence 11.0.0 that disabled the whole app
        plan = self.residue_plan()
        holder = app_class(pf.BOARD_STORE, init_new_types=[pf.BOARD_SETTINGS], class_refs=[pf.BOARD_SETTINGS])
        result = verify.verify(self.residue_jar(holder), plan, self.rescan(), mode='bridge')
        self.assertEqual(result.verdict, 'FAIL')
        self.assertEqual(results(result)['V1'], 'fail')
        self.assertEqual(jar.created_at_start(self.residue_jar(holder).classes), {pf.BOARD_SETTINGS})
        # created only inside a method, the class is not loaded at start
        later = app_class(pf.BOARD_STORE, class_refs=[pf.BOARD_SETTINGS])
        self.assertEqual(verify.verify(self.residue_jar(later), plan, self.rescan(), mode='bridge').verdict,
                         'PASS_WITH_RESIDUE')

    def test_new_finding_in_residue_class_fails(self):
        plan = self.residue_plan()
        rescan = pf.scan_result([pf.read(pf.BOARD_SETTINGS, 40, SPACE, pf.key('s.k')),
                                 pf.read(pf.BOARD_SETTINGS, 50, GLOBAL, pf.key('brand.new'))])
        result = verify.verify(self.residue_jar(), plan, rescan, mode='bridge')
        self.assertEqual(result.verdict, 'FAIL')

    def test_require_pass_exit_values(self):
        passed = verify.verify(generated_jar(), bridge_plan(), clean_rescan(), mode='bridge')
        self.assertEqual(verify.require_pass_exit(passed, None), 0)
        failing = verify.verify(generated_jar(imports=[]), bridge_plan(), clean_rescan(), mode='bridge')
        self.assertEqual(verify.require_pass_exit(failing, bridge_plan()), 1)

    def test_incomplete(self):
        scan = generated_jar()
        scan.incomplete.append(model.Incomplete(file='target/teamboard-1.0.0.jar!/x/Y.class', reason='bad-class-file'))
        self.assertFalse(verify.verify(scan, bridge_plan(), clean_rescan(), mode='bridge').complete)


class BuiltJarTests(unittest.TestCase):
    """The generated shape as real class files, read by the jar reader."""

    def test_built_jar_passes_bridge(self):
        import classfile_builder as cb
        task = cb.ClassFile(TASK.replace('.', '/'), interfaces=['com/atlassian/sal/api/upgrade/PluginUpgradeTask'])
        task.annotate('Lorg/springframework/stereotype/Component;')
        task.field('settings', 'Lcom/atlassian/sal/api/pluginsettings/PluginSettingsFactory;')
        task.string(catalog.BANDANA_MANAGER)
        task.method('doUpgrade', '()Ljava/util/Collection;', code=[
            ('aload_0',),
            ('invokeinterface', 'com/atlassian/sal/api/ApplicationProperties', 'getVersion', '()Ljava/lang/String;'),
            ('pop',),
            ('new', READER.replace('.', '/')),
            ('dup',),
            ('invokespecial', READER.replace('.', '/'), '<init>', '()V'),
            ('pop',),
            ('new', 'java/lang/IllegalStateException'),
            ('dup',),
            ('invokespecial', 'java/lang/IllegalStateException', '<init>', '()V'),
            ('athrow',),
        ])
        reader = cb.ClassFile(READER.replace('.', '/'), access=cb.ACC_FINAL | cb.ACC_SUPER)
        reader.field('bandana', 'Lcom/atlassian/bandana/BandanaManager;', access=cb.ACC_PRIVATE | cb.ACC_FINAL)
        reader.class_ref('com/atlassian/confluence/setup/bandana/NoParentBandanaContext')
        settings = cb.ClassFile(pf.BOARD_SETTINGS.replace('.', '/'))
        settings.annotate('Lorg/springframework/stereotype/Component;')
        manifest = {
            'Atlassian-Plugin-Key': pf.PLUGIN_KEY,
            'Import-Package': 'com.atlassian.bandana;resolution:=optional,'
                              'com.atlassian.confluence.setup.bandana;resolution:=optional,'
                              'com.atlassian.sal.api.upgrade',
        }
        entries = {TASK.replace('.', '/') + '.class': task, READER.replace('.', '/') + '.class': reader,
                   pf.BOARD_SETTINGS.replace('.', '/') + '.class': settings}
        entries.update(cb.spring_index(component=[TASK, pf.BOARD_SETTINGS], exports=[EXPORT]))
        with tempfile.TemporaryDirectory(prefix='bandana-test-') as temp:
            path = cb.make_jar(Path(temp) / 'teamboard.jar', entries, manifest=manifest)
            scan = jar.read_jar(path, 'teamboard.jar', [])
        result = verify.verify(scan, bridge_plan(), clean_rescan(), mode='bridge')
        self.assertTrue(result.complete)
        self.assertEqual(result.verdict, 'PASS', [(c.id, c.offenders) for c in result.checks if c.result == 'fail'])


if __name__ == '__main__':
    unittest.main()
