"""Metric and fixture guards for the independent opt-in diagnostic benchmark."""
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unicodedata
import unittest

from evaluate_feedback_ai import argument_parser, classifier_manifest, dataset_role, evaluate, flag_metrics, require_engine, sentiment_metrics


class FeedbackEvaluationTests(unittest.TestCase):
    def test_historical_and_new_dataset_roles_are_not_misrepresented(self):
        self.assertIn('not an independent test', dataset_role({'version': '2026-11-09-v2-independent-holdout'}))
        self.assertIn('Diagnostic only', dataset_role({'version': 1}))
        self.assertEqual(dataset_role({'version': 3, 'evaluation_role': 'Frozen synthetic holdout, not human annotations.'}),
                         'Frozen synthetic holdout, not human annotations.')
        self.assertEqual(dataset_role({'version': 3, 'provenance': {'evaluation_role': 'Independently authored synthetic examples.'}}),
                         'Independently authored synthetic examples.')

    def test_new_holdout_is_fixed_balanced_synthetic_and_not_recycled(self):
        root = Path(__file__).resolve().parent.parent
        path = root / 'document' / 'AI_PHAN_HOI_DANH_GIA_V3.json'
        self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(),
                         '43fa05496019cdaab53442e4056ef2e2bd0cb61675419e281dab0387e13b3cf4')
        fixture = json.loads(path.read_text(encoding='utf-8'))
        rows = [*fixture['cases'], *fixture['diagnostics']]
        self.assertEqual(len(rows), 72)
        self.assertEqual(len({row['id'] for row in rows}), 72)
        self.assertFalse(fixture['provenance']['contains_real_people_or_contact_details'])
        self.assertTrue(any('human' in item.lower() for item in fixture['limitations']))
        for label in ('positive', 'neutral', 'negative', 'uncertain'):
            self.assertEqual(sum(row['expected_sentiment'] == label for row in fixture['cases']), 12)
        old_contents = set()
        for name in ('AI_PHAN_HOI_DANH_GIA.json', 'AI_PHAN_HOI_DANH_GIA_V2.json'):
            old = json.loads((root / 'document' / name).read_text(encoding='utf-8'))
            old_contents.update(row['content'] for row in [*old['cases'], *old['diagnostics']])
        self.assertFalse(old_contents & {row['content'] for row in rows})

    def test_v4_splits_are_frozen_balanced_synthetic_and_disjoint_from_older_data(self):
        root = Path(__file__).resolve().parent.parent / 'document'
        hashes = {
            'AI_PHAN_HOI_PHAT_TRIEN_V4.json': 'abb0e01253eb6af08696d771da75529705f97b082d287a56cbed3facf1b84b82',
            'AI_PHAN_HOI_DANH_GIA_V4.json': '04f46aac11b8d91c87bd2b47732d50b7346b3b1311a7e60f26612190285bac16',
        }
        def normalized(value):
            return ' '.join(unicodedata.normalize('NFC', value).casefold().split())
        previous_texts = set()
        for name in ('AI_PHAN_HOI_DANH_GIA.json', 'AI_PHAN_HOI_DANH_GIA_V2.json', 'AI_PHAN_HOI_DANH_GIA_V3.json'):
            fixture = json.loads((root / name).read_text(encoding='utf-8'))
            previous_texts.update(normalized(row['content']) for row in [*fixture['cases'], *fixture['diagnostics']])
        new_ids = set()
        for name, digest in hashes.items():
            raw = (root / name).read_bytes()
            self.assertEqual(hashlib.sha256(raw).hexdigest(), digest)
            fixture = json.loads(raw)
            self.assertEqual(len(fixture['cases']), 60)
            self.assertEqual(len(fixture['diagnostics']), 20)
            for label in ('positive', 'neutral', 'negative', 'uncertain'):
                self.assertEqual(sum(row['expected_sentiment'] == label for row in fixture['cases']), 15)
            rows = [*fixture['cases'], *fixture['diagnostics']]
            ids = {row['id'] for row in rows}
            texts = {normalized(row['content']) for row in rows}
            self.assertEqual(len(ids), 80)
            self.assertEqual(len(texts), 80)
            self.assertFalse(new_ids & ids)
            self.assertFalse(previous_texts & texts)
            new_ids.update(ids)
            previous_texts.update(texts)
            provenance = fixture['provenance']
            self.assertEqual(provenance['human_rater_count'], 0)
            self.assertEqual(provenance['author_count'], 1)
            self.assertEqual(provenance['author_type'], 'AI agent')
            self.assertIn('synthetic', provenance['origin'].lower())
            self.assertFalse(provenance['contains_production_data'])
            self.assertFalse(provenance['contains_real_people_or_contact_details'])
            self.assertTrue(provenance['authored_without_classifier_source_or_predictions'])
            self.assertTrue(provenance['frozen_before_model_evaluation'])
            self.assertTrue(any('ground truth' in note for note in fixture['limitations']))
            expected_role = 'development' if 'PHAT_TRIEN' in name else 'holdout'
            self.assertIn(expected_role, dataset_role(fixture))
            for flag in ('spam', 'incident'):
                self.assertEqual(sum(flag in row['expected_flags'] for row in fixture['diagnostics']), 6)
            self.assertEqual(sum(not row['expected_flags'] for row in fixture['diagnostics']), 8)
            for row in rows:
                self.assertEqual(row['expected_spam'], 'spam' in row['expected_flags'])
                self.assertEqual(row['expected_incident'], 'incident' in row['expected_flags'])
                self.assertNotIn('email', row)
                self.assertNotIn('volunteer_name', row)

    def test_manifest_covers_production_routing_and_sentiment_model_code(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            parent = root / 'backend' / 'apps' / 'feedback'
            parent.mkdir(parents=True)
            (parent / 'ai.py').write_bytes(b'wrapper-v1')
            (parent / 'sentiment.py').write_bytes(b'inference-v1')
            before = classifier_manifest(root)
            self.assertEqual(set(before['files']), {'backend/apps/feedback/ai.py', 'backend/apps/feedback/sentiment.py'})
            self.assertEqual(before['files']['backend/apps/feedback/ai.py'], hashlib.sha256(b'wrapper-v1').hexdigest())
            (parent / 'sentiment.py').write_bytes(b'inference-v2')
            after = classifier_manifest(root)
            self.assertNotEqual(before['sha256'], after['sha256'])
            self.assertEqual(before['files']['backend/apps/feedback/ai.py'], after['files']['backend/apps/feedback/ai.py'])

    def test_engine_option_is_explicit_and_default_dataset_is_v4_holdout(self):
        parser = argument_parser()
        default = parser.parse_args([])
        self.assertIsNone(default.engine)
        self.assertEqual(default.dataset.name, 'AI_PHAN_HOI_DANH_GIA_V4.json')
        for engine in ('embedding', 'onnx'):
            self.assertEqual(parser.parse_args(['--engine', engine]).engine, engine)

    def test_onnx_evaluation_rejects_fallback_or_missing_sentiment_model(self):
        active = {'sentiment_model': {'status': 'active'}}
        require_engine(active, 'onnx')
        for report in [{}, {'sentiment_model': None}, {'sentiment_model': {'status': 'fallback'}},
                       {'sentiment_model': {'status': 'disabled'}}, {'sentiment_model': {'status': 'not_loaded'}}]:
            with self.subTest(report=report):
                with self.assertRaisesRegex(RuntimeError, 'ONNX sentiment model was not active'):
                    require_engine(report, 'onnx')
                require_engine(report, 'embedding')

    def test_abstentions_stay_in_exact_accuracy_and_coverage(self):
        rows = [
            {'expected_sentiment': 'positive', 'predicted_sentiment': 'positive'},
            {'expected_sentiment': 'negative', 'predicted_sentiment': 'uncertain'},
            {'expected_sentiment': 'uncertain', 'predicted_sentiment': 'uncertain'},
        ]
        result = sentiment_metrics(rows)
        self.assertEqual(result['exact_accuracy_including_uncertain'], 2 / 3)
        self.assertEqual(result['abstentions'], 2)
        self.assertEqual(result['known_label_coverage'], .5)
        self.assertEqual(result['known_label_answered_accuracy'], 1)
        self.assertEqual(result['per_class']['negative']['f1'], 0)
        self.assertIsNone(result['per_class']['neutral']['f1'])

    def test_flags_count_false_positives_and_misses_separately(self):
        result = flag_metrics([
            {'expected_flags': ['incident'], 'predicted_flags': []},
            {'expected_flags': [], 'predicted_flags': ['incident']},
            {'expected_flags': ['spam'], 'predicted_flags': ['spam']},
        ])
        self.assertEqual(result['incident']['false_positive'], 1)
        self.assertEqual(result['incident']['false_negative'], 1)
        self.assertEqual(result['incident']['precision'], 0)
        self.assertEqual(result['spam']['precision'], 1)
        self.assertEqual(result['spam']['recall'], 1)

    def test_provider_receives_only_text_and_preserves_alignment(self):
        data = {'version': 1, 'provenance': 'synthetic', 'limitations': [], 'cases': [
            {'id': 'one', 'content': 'Vui', 'rating': 1, 'expected_sentiment': 'positive', 'expected_flags': []}],
            'diagnostics': [{'id': 'two', 'content': 'Sự cố', 'rating': 5, 'expected_flags': ['incident']}]}
        calls = []
        def classify(texts):
            calls.append(texts)
            return {'ai': {'status': 'active', 'model': 'test'}, 'items': [
                {'sentiment': {'key': 'positive', 'similarity': .6, 'margin': .1}, 'flags': []},
                {'sentiment': {'key': 'negative'}, 'flags': [{'key': 'safety_review', 'source': 'rules', 'ai_supported': True}]}]}
        report = evaluate(data, classify)
        self.assertEqual(calls, [['Vui', 'Sự cố']])
        self.assertEqual(report['sentiment']['exact_accuracy_including_uncertain'], 1)
        self.assertEqual(report['review_flags_diagnostics_only']['incident']['true_positive'], 1)
        self.assertEqual(report['review_flags_by_origin']['rules']['incident']['true_positive'], 1)
        self.assertEqual(report['review_flags_by_origin']['ai']['incident']['true_positive'], 0)
        self.assertEqual(report['diagnostics'][0]['ai_supported_rule_flags'], ['incident'])
        self.assertEqual(report['cases'][0]['similarity'], .6)

    def test_partial_unavailable_or_unknown_results_are_not_quality_scores(self):
        data = {'version': 1, 'provenance': '', 'limitations': [], 'cases': [
            {'id': 'one', 'content': 'text', 'expected_sentiment': 'neutral'}]}
        values = [
            ({'ai': {'status': 'fallback', 'reason': 'timeout'}}, RuntimeError),
            ({'ai': {'status': 'active'}, 'truncated': True}, ValueError),
            ({'ai': {'status': 'active'}, 'items': []}, ValueError),
            ({'ai': {'status': 'active'}, 'items': [{'sentiment': {'key': 'made-up'}}]}, ValueError),
            ({'ai': {'status': 'active'}, 'items': [{'sentiment': {'key': 'neutral'}, 'flags': [{'key': None}]}]}, ValueError),
        ]
        for value, expected in values:
            with self.subTest(value=value), self.assertRaises(expected):
                evaluate(data, lambda texts: value)

    def test_sentiment_origin_classifier_scores_and_policy_are_preserved(self):
        data = {'version': 'test', 'provenance': 'synthetic', 'limitations': [], 'cases': [
            {'id': 'one', 'content': 'Mẫu kiểm tra', 'expected_sentiment': 'positive'}],
            'diagnostics': [{'id': 'two', 'content': 'Mẫu chẩn đoán', 'expected_flags': []}]}
        sentiment = {'key': 'positive', 'source': 'onnx_sentiment', 'model_score': .88, 'model_margin': .42,
                     'model': 'server-model', 'revision': 'fixed-revision', 'model_label': 'positive'}
        policy = {'version': 'test-frozen-policy', 'minimum_score': .6}
        model = {'status': 'active', 'model': 'server-model', 'revision': 'fixed-revision'}
        report = evaluate(data, lambda texts: {'ai': {'status': 'active'}, 'policy': policy,
                          'sentiment_model': model, 'items': [{'sentiment': sentiment}, {'sentiment': sentiment}]})
        self.assertEqual(report['policy'], policy)
        self.assertEqual(report['sentiment_model'], model)
        for row in [*report['cases'], *report['diagnostics']]:
            self.assertEqual(row['sentiment'], sentiment)
            self.assertEqual(row['sentiment_source'], 'onnx_sentiment')
            self.assertEqual(row['model_score'], .88)
            self.assertEqual(row['model_margin'], .42)
            self.assertEqual(row['model'], 'server-model')
            self.assertEqual(row['revision'], 'fixed-revision')

    def test_fixture_is_fixed_synthetic_and_covers_negation_without_rating_leak(self):
        root = Path(__file__).resolve().parent.parent
        fixture = json.loads((root / 'document' / 'AI_PHAN_HOI_DANH_GIA.json').read_text(encoding='utf-8'))
        cases = fixture['cases']
        self.assertEqual(len(cases), 20)
        self.assertEqual(len(fixture['diagnostics']), 8)
        self.assertEqual(len({case['id'] for case in cases}), 20)
        self.assertEqual({case['expected_sentiment'] for case in cases}, {'positive', 'neutral', 'negative', 'uncertain'})
        self.assertTrue(any(case['rating'] == 1 and case['expected_sentiment'] == 'positive' for case in cases))
        self.assertTrue(any(case['rating'] == 5 and case['expected_sentiment'] == 'negative' for case in cases))
        self.assertTrue(any('Không có tai nạn' in case['content'] and case['expected_flags'] == [] for case in fixture['diagnostics']))
        for case in [*cases, *fixture['diagnostics']]:
            self.assertNotIn('volunteer_name', case)
            self.assertNotIn('email', case)
        holdout = json.loads((root / 'document' / 'AI_PHAN_HOI_DANH_GIA_V2.json').read_text(encoding='utf-8'))
        self.assertEqual(len(holdout['cases']), 20)
        self.assertEqual(len(holdout['diagnostics']), 8)
        self.assertFalse({case['content'] for case in cases} & {case['content'] for case in holdout['cases']})


if __name__ == '__main__':
    unittest.main()
