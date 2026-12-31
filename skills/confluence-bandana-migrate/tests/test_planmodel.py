"""Plan-side data classes: decisions.json parsing, plan.json loading and the JSON shape."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

import support  # noqa: F401

from bandana import catalog, model, planmodel

import plan_fixtures as pf


class DecisionsFileTests(unittest.TestCase):
    def test_flat_entries(self):
        answers = planmodel.decisions_from_json({
            'value-format@global:_GLOBAL/com.example.teamboard.layout': {
                'answer': 'app-codec', 'encode': 'com.example.teamboard.BoardLayout#toText',
                'decode': 'com.example.teamboard.BoardLayout#parse', 'source': 'user', 'revision': 'abcdefgh',
                'note': 'ignored'},
            'release-mode@module': {'answer': 'bridge', 'source': 'caller'},
        })
        layout = answers['value-format@global:_GLOBAL/com.example.teamboard.layout']
        self.assertEqual(layout.answer, 'app-codec')
        self.assertEqual(layout.source, 'user')
        self.assertEqual(layout.params, {'encode': 'com.example.teamboard.BoardLayout#toText',
                                         'decode': 'com.example.teamboard.BoardLayout#parse'})
        self.assertEqual(layout.revision, 'abcdefgh')
        self.assertEqual(answers['release-mode@module'].params, {})
        again = planmodel.decisions_from_json(planmodel.decisions_to_json(answers))
        self.assertEqual(again, answers)

    def test_malformed(self):
        for data in ([], {'no-at-sign': {'answer': 'x', 'source': 'user'}}, {'a@module': 'x'},
                     {'a@module': {'source': 'user'}}):
            with self.assertRaises(model.UsageError):
                planmodel.decisions_from_json(data)


class PlanFileTests(unittest.TestCase):
    def test_load_plan_and_keys(self):
        plan = pf.sample_plan('global-string')
        with tempfile.TemporaryDirectory(prefix='bandana-test-') as temp:
            path = Path(temp) / 'plan.json'
            model.write_json(path, model.to_json(plan))
            text = path.read_text(encoding='utf-8')
            loaded = planmodel.load_plan(path)
        data = json.loads(text)
        self.assertEqual(list(data)[:4], ['schema', 'revision', 'toolVersion', 'module'])
        self.assertEqual(data['schema'], catalog.PLAN_SCHEMA)
        for key in ('statusReasons', 'releaseMode', 'invalidAnswers', 'fileHashes', 'sourceOnly', 'jarScanned'):
            self.assertIn(key, data)
        self.assertIn('className', data['task'])
        self.assertIn('coveredByTask', data['sites'][0])
        self.assertTrue(text.endswith('\n'))
        self.assertEqual(model.to_json(loaded), data)

    def test_wrong_schema(self):
        with tempfile.TemporaryDirectory(prefix='bandana-test-') as temp:
            path = Path(temp) / 'plan.json'
            path.write_text(json.dumps({'schema': catalog.SCAN_SCHEMA}), encoding='utf-8')
            with self.assertRaises(model.UsageError):
                planmodel.load_plan(path)
            with self.assertRaises(model.UsageError):
                planmodel.load_plan(Path(temp) / 'missing.json')

    def test_helper_result(self):
        result = planmodel.helper_result('generate', 'refused', refusals=[planmodel.Refusal('held', 'detail')])
        data = model.to_json(result)
        self.assertEqual(data['schema'], catalog.HELPER_SCHEMA)
        self.assertEqual(data['refusals'][0], {'code': 'held', 'detail': 'detail', 'site': None, 'decision': None,
                                               'file': None})


if __name__ == '__main__':
    unittest.main()
