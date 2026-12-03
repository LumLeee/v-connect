from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import patch

from django.test import SimpleTestCase, override_settings
from django.utils import timezone

from apps.feedback import ai, sentiment


def embedding_row(key="uncertain", flags=None):
    return {
        "sentiment": {"key": key, "source": "embedding", "model": ai.MODEL_NAME,
                      "revision": ai.MODEL_REVISION, "similarity": 56.4, "margin": 8.2},
        "topics": [{"key": "organization", "label": "Tổ chức và hướng dẫn"}],
        "flags": flags or [],
    }


def embedding_result(rows=None, status="active", truncated=False, reason=None):
    return {"ai": ai._metadata(status, reason), "items": deepcopy(rows or [embedding_row()]),
            "truncated": truncated}


def prediction(positive=.8, neutral=.15, negative=.05, truncated=False):
    return {"scores": {"positive": positive, "neutral": neutral, "negative": negative},
            "truncated": truncated}


@override_settings(FEEDBACK_AI_ENABLED=True, MATCHING_AI_ENABLED=True,
                   FEEDBACK_SENTIMENT_ENGINE="onnx", FEEDBACK_AI_MAX_ITEMS=40)
class SentimentPolicyTests(SimpleTestCase):
    def setUp(self):
        self.metadata = {"engine": "onnx", "status": "ready", "reason": None,
            "model": sentiment.MODEL_NAME, "revision": sentiment.MODEL_REVISION,
            "method": sentiment.METHOD}
        self.status_patch = patch.object(ai.sentiment_model, "engine_status", return_value=self.metadata)
        self.status = self.status_patch.start()
        self.addCleanup(self.status_patch.stop)

    def classify(self, rows, predictions, texts=None, truncated=False):
        source = embedding_result(rows, truncated=truncated)
        with patch.object(ai, "_classify_embedding_texts", return_value=source), patch.object(
                ai.sentiment_model, "classify_texts", return_value=predictions) as classify:
            result = ai.classify_feedback_texts(texts or [f"Nội dung {i}." for i in range(len(rows))])
        return result, classify

    def test_preserves_every_confident_embedding_label_and_its_provenance(self):
        rows = [embedding_row("positive"), embedding_row("neutral"), embedding_row("negative")]
        result, classify = self.classify(rows, [prediction(.05, .05, .9)] * 3)
        self.assertEqual(result["items"], rows)
        self.assertEqual(result["method"], "local_embedding_then_distilled_v1")
        self.assertEqual(result["ai"], ai._metadata("active"))
        self.assertEqual(result["sentiment_model"]["status"], "active")
        classify.assert_called_once_with(["Nội dung 0.", "Nội dung 1.", "Nội dung 2."])

    def test_resolves_uncertain_at_exact_policy_boundaries_with_dedicated_model_source(self):
        result, _ = self.classify([embedding_row()], [prediction(.5, .25, .25)])
        label = result["items"][0]["sentiment"]
        self.assertEqual(label["key"], "positive")
        self.assertEqual(label["source"], "sentiment_classifier")
        self.assertEqual(label["model"], sentiment.MODEL_NAME)
        self.assertEqual(label["revision"], sentiment.MODEL_REVISION)
        self.assertEqual(label["model_score"], .5)
        self.assertEqual(label["model_margin"], .25)
        self.assertEqual(result["policy"]["minimum_score"], .5)
        self.assertEqual(result["policy"]["minimum_margin"], .25)

    def test_confident_neutral_and_negative_are_supported_without_changing_topics_or_flags(self):
        flags = [{"key": "safety_review", "label": "Cần kiểm tra", "source": "rules", "ai_supported": False}]
        rows = [embedding_row(flags=flags), embedding_row()]
        result, _ = self.classify(rows, [prediction(.1, .8, .1), prediction(.05, .1, .85)])
        self.assertEqual([row["sentiment"]["key"] for row in result["items"]], ["neutral", "negative"])
        self.assertEqual(result["items"][0]["flags"], flags)
        self.assertEqual(result["items"][0]["topics"], rows[0]["topics"])
        self.assertFalse(result["items"][0]["flags"][0]["ai_supported"])

    def test_weak_low_margin_and_tied_scores_keep_embedding_abstention(self):
        rows = [embedding_row() for _ in range(3)]
        predictions = [prediction(.4, .35, .25), prediction(.5, .26, .24), prediction(.5, .5, 0)]
        result, _ = self.classify(rows, predictions)
        self.assertEqual(result["items"], rows)
        self.assertEqual(result["sentiment_model"]["status"], "active")
        self.assertTrue(all("model_score" not in row["sentiment"] for row in result["items"]))

    def test_token_truncation_keeps_existing_labels_and_reports_incomplete_coverage(self):
        rows = [embedding_row(), embedding_row("negative")]
        result, _ = self.classify(rows, [prediction(truncated=True), prediction(truncated=True)])
        self.assertEqual(result["items"], rows)
        self.assertTrue(result["truncated"])
        self.assertEqual(result["sentiment_model"]["status"], "active")

    def test_embedding_truncation_is_retained_after_classifier_success(self):
        result, _ = self.classify([embedding_row()], [prediction()], truncated=True)
        self.assertTrue(result["truncated"])
        self.assertEqual(result["items"][0]["sentiment"]["source"], "sentiment_classifier")

    def test_busy_timeout_and_private_errors_fall_back_without_erasing_embedding_work(self):
        flags = [{"key": "spam_review", "source": "rules", "label": "Cần kiểm tra"}]
        rows = [embedding_row("negative", flags=flags), embedding_row()]
        for error, reason in [
            (sentiment.SentimentUnavailable("busy"), "busy"),
            (sentiment.SentimentUnavailable("timeout"), "timeout"),
            (sentiment.SentimentUnavailable("private-path-or-comment"), "inference_failed"),
            (RuntimeError("private provider details"), "inference_failed"),
        ]:
            with self.subTest(reason=reason), patch.object(ai, "_classify_embedding_texts", return_value=embedding_result(rows)), patch.object(
                    ai.sentiment_model, "classify_texts", side_effect=error):
                result = ai.classify_feedback_texts(["a", "b"])
                self.assertEqual(result["items"], rows)
                self.assertEqual(result["method"], "local_embedding_prototypes_v1")
                self.assertEqual(result["sentiment_model"]["status"], "fallback")
                self.assertEqual(result["sentiment_model"]["reason"], reason)
                self.assertEqual(result["ai"], ai._metadata("active"))
                self.assertNotIn("private", repr(result))

    def test_invalid_output_fails_before_any_partial_label_replacement(self):
        rows = [embedding_row(), embedding_row()]
        invalid_outputs = [
            [prediction()],
            [prediction(), {"scores": {"positive": float("nan"), "neutral": .1, "negative": .1}, "truncated": False}],
            [prediction(), {"scores": {"positive": .8}, "truncated": False}],
            [prediction(), {"scores": {"positive": .8, "neutral": .15, "negative": .05}, "truncated": "false"}],
        ]
        for predictions in invalid_outputs:
            with self.subTest(predictions=repr(predictions)):
                result, _ = self.classify(rows, predictions)
                self.assertEqual(result["items"], rows)
                self.assertEqual(result["sentiment_model"]["reason"], "invalid_output")
                self.assertEqual(result["method"], "local_embedding_prototypes_v1")

    def test_inactive_embedding_does_not_run_classifier_or_claim_classifier_success(self):
        for status, reason in [("fallback", "busy"), ("disabled", "disabled"), ("not_applicable", None)]:
            with self.subTest(status=status), patch.object(ai, "_classify_embedding_texts", return_value=embedding_result(
                    status=status, reason=reason)), patch.object(ai.sentiment_model, "classify_texts") as classify:
                result = ai.classify_feedback_texts(["a"])
                classify.assert_not_called()
                self.assertEqual(result["ai"], ai._metadata(status, reason))
                self.assertEqual(result["method"], "manual_review_v1")
                self.assertNotEqual(result["sentiment_model"]["status"], "active")

    @override_settings(FEEDBACK_AI_ENABLED=False)
    def test_feedback_switch_disables_both_models_but_preserves_rule_cues(self):
        with patch.object(ai, "embed_texts") as embed, patch.object(ai.sentiment_model, "classify_texts") as classify:
            result = ai.classify_feedback_texts(["Mua ngay giảm giá tại https://example.invalid"])
        embed.assert_not_called()
        classify.assert_not_called()
        self.assertEqual(result["ai"]["status"], "disabled")
        self.assertEqual(result["items"][0]["flags"][0]["source"], "rules")

    @override_settings(FEEDBACK_SENTIMENT_ENGINE="embedding")
    def test_embedding_mode_never_queries_classifier_status_or_inference(self):
        rows = [embedding_row()]
        with patch.object(ai, "_classify_embedding_texts", return_value=embedding_result(rows)), patch.object(
                ai.sentiment_model, "classify_texts") as classify:
            result = ai.classify_feedback_texts(["a"])
        classify.assert_not_called()
        self.status.assert_not_called()
        self.assertNotIn("sentiment_model", result)
        self.assertEqual(result["method"], "local_embedding_prototypes_v1")

    @override_settings(FEEDBACK_AI_MAX_ITEMS=3)
    def test_analysis_includes_every_selected_entry_with_truthful_per_row_source(self):
        entries = [SimpleNamespace(id=str(i), content=f"Nhận xét {i}.", rating=i + 1,
                    created_at=timezone.now(), is_hidden=False) for i in range(4)]
        rows = [embedding_row("negative"), embedding_row(), embedding_row()]
        with patch.object(ai, "_classify_embedding_texts", return_value=embedding_result(rows)), patch.object(
                ai.sentiment_model, "classify_texts", return_value=[prediction(), prediction(), prediction(.4, .35, .25)]) as classify:
            result = ai.analyze_feedback_entries(entries, activity_id="activity", total_count=7)
        classify.assert_called_once_with([entry.content for entry in entries[:3]])
        self.assertEqual([item["feedback_id"] for item in result["entries"]], ["0", "1", "2"])
        self.assertEqual([item["content"] for item in result["entries"]], [entry.content for entry in entries[:3]])
        self.assertEqual([item["sentiment"]["source"] for item in result["entries"]],
                         ["embedding", "sentiment_classifier", "embedding"])
        self.assertEqual([item["sentiment"]["key"] for item in result["entries"]],
                         ["negative", "positive", "uncertain"])
        self.assertEqual([item["feedback_id"] for item in result["review_items"]], ["2"])
        self.assertEqual(sum(group["count"] for group in result["sentiments"]), 3)
        self.assertEqual(result["scope"]["analyzed_count"], 3)
        self.assertEqual(result["scope"]["feedback_count"], 7)
        self.assertTrue(result["scope"]["truncated"])
        self.assertEqual(result["method"], "local_embedding_then_distilled_v1")
