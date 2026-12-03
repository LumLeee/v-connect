import io
import json
import tempfile
import threading
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import SimpleTestCase, override_settings

from apps.feedback import sentiment
from apps.feedback.management.commands import prepare_sentiment_model as prepare


def row(truncated=False):
    return {"scores": {"positive": .8, "neutral": .15, "negative": .05}, "truncated": truncated}


class SentimentTests(SimpleTestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="v-connect-sentiment-")
        self.directory = Path(self.temporary.name) / "sentiment"
        self.directory.mkdir()
        self.write_assets(self.directory)
        self.hashes = {name: sentiment.file_sha256(self.directory / name) for name in sentiment.MODEL_FILES}
        self.hash_patch = patch.object(sentiment, "MODEL_FILE_HASHES", self.hashes)
        self.hash_patch.start()
        self.write_manifest()
        self.override = override_settings(
            MATCHING_AI_ENABLED=True, FEEDBACK_AI_ENABLED=True,
            FEEDBACK_SENTIMENT_ENGINE="onnx", FEEDBACK_SENTIMENT_MODEL_DIR=self.directory,
            FEEDBACK_SENTIMENT_THREADS=2, FEEDBACK_SENTIMENT_CACHE_SIZE=3,
            FEEDBACK_SENTIMENT_MAX_TEXTS=80, FEEDBACK_SENTIMENT_MAX_TEXT_CHARS=2000,
            FEEDBACK_SENTIMENT_MAX_TOKENS=256, FEEDBACK_SENTIMENT_TIMEOUT=2,
        )
        self.override.enable()
        sentiment.reset_sentiment_state()
        self.addCleanup(self.temporary.cleanup)
        self.addCleanup(self.hash_patch.stop)
        self.addCleanup(self.override.disable)
        self.addCleanup(sentiment.reset_sentiment_state)

    @staticmethod
    def write_assets(directory):
        for name in sentiment.MODEL_FILES:
            path = directory / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("test-asset", encoding="utf-8")
        (directory / "config.json").write_text(json.dumps({
            "model_type": "distilbert", "id2label": {"0": "positive", "1": "neutral", "2": "negative"},
        }), encoding="utf-8")

    def write_manifest(self):
        (self.directory / sentiment.MANIFEST_NAME).write_text(
            json.dumps(sentiment.model_manifest(self.directory)), encoding="utf-8")

    def unavailable(self, reason, texts=None):
        with self.assertRaises(sentiment.SentimentUnavailable) as caught:
            sentiment.classify_texts(["volunteer"] if texts is None else texts)
        self.assertEqual(caught.exception.reason, reason)
        self.assertEqual(str(caught.exception), reason)

    @staticmethod
    def fake_classifier():
        return SimpleNamespace(predict=Mock(side_effect=lambda texts: [row() for _ in texts]))

    def test_global_feedback_and_engine_switches_disable_before_reading_model(self):
        for setting in [
            {"MATCHING_AI_ENABLED": False}, {"FEEDBACK_AI_ENABLED": False},
            {"FEEDBACK_SENTIMENT_ENGINE": "embedding"},
        ]:
            with self.subTest(setting=setting), override_settings(**setting), patch.object(sentiment, "_generation") as generation:
                self.unavailable("disabled")
                generation.assert_not_called()

    def test_configuration_input_count_and_content_are_bounded(self):
        for changed in [
            {"FEEDBACK_SENTIMENT_THREADS": 0}, {"FEEDBACK_SENTIMENT_TIMEOUT": float("nan")},
            {"FEEDBACK_SENTIMENT_MAX_TEXTS": 81}, {"FEEDBACK_SENTIMENT_MAX_TEXT_CHARS": 2001},
            {"FEEDBACK_SENTIMENT_MAX_TOKENS": 257}, {"FEEDBACK_SENTIMENT_CACHE_SIZE": -1},
        ]:
            with self.subTest(changed=changed), override_settings(**changed):
                self.unavailable("configuration")
        for texts in [[], "text", [None], ["  "], ["x" * 2001]]:
            with self.subTest(texts_type=type(texts).__name__):
                self.unavailable("invalid_input", texts)
        self.unavailable("batch_too_large", ["text"] * 81)

    def test_missing_dependency_is_a_fixed_fallback(self):
        with patch.object(sentiment, "import_module", side_effect=ImportError("private path")):
            self.unavailable("dependencies_missing")

    def test_loader_uses_local_pinned_weights_cpu_two_threads_and_token_budget(self):
        options, tokenizer = SimpleNamespace(), Mock()
        session = SimpleNamespace(get_inputs=lambda: [
            SimpleNamespace(name="input_ids", type="tensor(int64)"),
            SimpleNamespace(name="attention_mask", type="tensor(int64)"),
        ])
        ort = SimpleNamespace(SessionOptions=Mock(return_value=options),
            ExecutionMode=SimpleNamespace(ORT_SEQUENTIAL="sequential"),
            InferenceSession=Mock(return_value=session))
        factory = SimpleNamespace(from_file=Mock(return_value=tokenizer))
        modules = {"numpy": Mock(), "onnxruntime": ort, "tokenizers": SimpleNamespace(Tokenizer=factory)}
        with patch.object(sentiment, "import_module", side_effect=lambda name: modules[name]):
            sentiment._create_classifier(self.directory, 2, 256)
        factory.from_file.assert_called_once_with(str(self.directory / "tokenizer.json"))
        tokenizer.enable_truncation.assert_called_once_with(max_length=256)
        tokenizer.enable_padding.assert_called_once_with(pad_id=0, pad_token="[PAD]")
        self.assertEqual(options.intra_op_num_threads, 2)
        self.assertEqual(options.inter_op_num_threads, 1)
        self.assertEqual(options.execution_mode, "sequential")
        ort.InferenceSession.assert_called_once_with(str(self.directory / sentiment.WEIGHTS_FILE),
            sess_options=options, providers=["CPUExecutionProvider"])

    def test_actual_softmax_uses_documented_label_order_and_reports_truncation(self):
        import numpy as np
        classifier = object.__new__(sentiment._OnnxClassifier)
        classifier.np = np
        classifier.tokenizer = SimpleNamespace(encode_batch=lambda texts: [
            SimpleNamespace(ids=[101, 102], attention_mask=[1, 1], overflowing=[]),
            SimpleNamespace(ids=[101, 102], attention_mask=[1, 1], overflowing=[object()]),
        ])
        classifier.session = SimpleNamespace(run=Mock(return_value=[np.array([[1000, 999, 998], [-2, 0, 2]])]))
        results = classifier.predict(["a", "b"])
        self.assertGreater(results[0]["scores"]["positive"], results[0]["scores"]["neutral"])
        self.assertGreater(results[1]["scores"]["negative"], results[1]["scores"]["neutral"])
        self.assertFalse(results[0]["truncated"])
        self.assertTrue(results[1]["truncated"])
        for result in results:
            self.assertAlmostEqual(sum(result["scores"].values()), 1)
        feed = classifier.session.run.call_args.args[1]
        self.assertEqual(feed["input_ids"].dtype, np.int64)

    def test_cache_deduplicates_preserves_order_normalizes_nfc_and_returns_copies(self):
        fake = self.fake_classifier()
        with patch.object(sentiment, "_create_classifier", return_value=fake) as loader:
            results = sentiment.classify_texts(["a", "b", "a"])
            results[0]["scores"]["positive"] = 0
            self.assertEqual(sentiment.classify_texts(["a"])[0]["scores"]["positive"], .8)
            sentiment.classify_texts(["e\u0301", "é"])
        self.assertEqual(fake.predict.call_args_list[0].args[0], ["a", "b"])
        self.assertEqual(fake.predict.call_args_list[1].args[0], ["é"])
        loader.assert_called_once_with(self.directory, 2, 256)

    def test_model_batches_are_limited_to_eight_and_committed_together(self):
        fake = self.fake_classifier()
        with patch.object(sentiment, "_create_classifier", return_value=fake):
            results = sentiment.classify_texts([f"text {i}" for i in range(18)])
        self.assertEqual(len(results), 18)
        self.assertEqual([len(call.args[0]) for call in fake.predict.call_args_list], [8, 8, 2])
        self.assertEqual(len(sentiment._engine.cache), 3)

    def test_lru_eviction_and_model_generation_invalidate_cache(self):
        fake = self.fake_classifier()
        with patch.object(sentiment, "_create_classifier", return_value=fake) as loader:
            sentiment.classify_texts(["a", "b", "c"])
            sentiment.classify_texts(["a"])
            sentiment.classify_texts(["d"])
            sentiment.classify_texts(["b"])
            self.assertEqual(fake.predict.call_count, 3)
            manifest_path = self.directory / sentiment.MANIFEST_NAME
            manifest_path.write_text(manifest_path.read_text() + "\n", encoding="utf-8")
            sentiment.classify_texts(["b"])
        self.assertEqual(loader.call_count, 2)

    def test_manifest_cannot_authorize_replacement_weights_or_wrong_revision(self):
        path = self.directory / sentiment.MANIFEST_NAME
        manifest = json.loads(path.read_text())
        manifest["revision"] = "main"
        path.write_text(json.dumps(manifest))
        self.unavailable("model_invalid")
        self.write_manifest()
        (self.directory / sentiment.WEIGHTS_FILE).write_text("tampered")
        self.unavailable("model_invalid")
        manifest = json.loads(path.read_text())
        manifest["files"][sentiment.WEIGHTS_FILE] = sentiment.file_sha256(self.directory / sentiment.WEIGHTS_FILE)
        path.write_text(json.dumps(manifest))
        self.unavailable("model_invalid")
        (self.directory / "tokenizer.json").unlink()
        self.unavailable("model_missing")

    def test_config_label_order_is_verified_in_addition_to_asset_hashes(self):
        path = self.directory / "config.json"
        path.write_text(json.dumps({"model_type": "distilbert", "id2label": {"0": "negative"}}))
        self.hashes["config.json"] = sentiment.file_sha256(path)
        with self.assertRaisesMessage(sentiment.SentimentUnavailable, "model_invalid"):
            sentiment.validate_assets(self.directory)

    def test_invalid_model_results_fail_whole_batch_without_caching_prefix(self):
        invalids = [[], [row()], [row(), {"scores": {"positive": 1}, "truncated": False}],
            [row(), {"scores": {"positive": float("nan"), "neutral": 0, "negative": 0}, "truncated": False}],
            [row(), {"scores": {"positive": .8, "neutral": .8, "negative": .1}, "truncated": False}],
            [row(), {"scores": row()["scores"], "truncated": "false"}]]
        for invalid in invalids:
            with self.subTest(invalid=repr(invalid)):
                sentiment.reset_sentiment_state()
                fake = SimpleNamespace(predict=Mock(side_effect=[invalid, [row(), row()]]))
                with patch.object(sentiment, "_create_classifier", return_value=fake):
                    self.unavailable("invalid_output", ["a", "b"])
                    self.assertEqual(len(sentiment._engine.cache), 0)
                    sentiment.classify_texts(["a", "b"])
                self.assertEqual(fake.predict.call_count, 2)

    def test_errors_do_not_expose_feedback_text_or_provider_details(self):
        fake = SimpleNamespace(predict=Mock(side_effect=RuntimeError("private user feedback and provider")))
        with patch.object(sentiment, "_create_classifier", return_value=fake):
            self.unavailable("inference_failed", ["private user feedback"])

    def test_timeout_keeps_busy_slot_without_queue_until_real_completion(self):
        started, release = threading.Event(), threading.Event()

        def slow(texts):
            started.set()
            release.wait(2)
            return [row() for _ in texts]

        fake = SimpleNamespace(predict=Mock(side_effect=slow))
        try:
            with override_settings(FEEDBACK_SENTIMENT_TIMEOUT=.03), patch.object(sentiment, "_create_classifier", return_value=fake):
                self.unavailable("timeout")
                self.assertTrue(started.is_set())
                self.unavailable("busy", ["another request"])
                self.assertEqual(fake.predict.call_count, 1)
                with self.assertRaises(RuntimeError):
                    sentiment.reset_sentiment_state()
                release.set()
                sentiment._job.result(timeout=1)
                sentiment.classify_texts(["volunteer"])
                self.assertEqual(fake.predict.call_count, 1)
        finally:
            release.set()
            if sentiment._job is not None:
                sentiment._job.result(timeout=2)

    def test_status_has_no_inference_side_effects_or_local_path(self):
        with patch.object(sentiment, "_create_classifier") as loader:
            status = sentiment.engine_status()
        loader.assert_not_called()
        self.assertEqual(status["status"], "not_loaded")
        self.assertNotIn(str(self.directory), repr(status))
        with patch.object(sentiment, "_create_classifier", return_value=self.fake_classifier()):
            sentiment.classify_texts(["a"])
        self.assertEqual(sentiment.engine_status()["status"], "ready")


class PrepareSentimentTests(SimpleTestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="v-connect-prepare-sentiment-")
        self.parent = Path(self.temporary.name)
        self.directory = self.parent / "sentiment"
        assets = self.parent / "test-assets"
        assets.mkdir()
        SentimentTests.write_assets(assets)
        hashes = {name: sentiment.file_sha256(assets / name) for name in sentiment.MODEL_FILES}
        self.hash_patch = patch.object(sentiment, "MODEL_FILE_HASHES", hashes)
        self.hash_patch.start()
        self.override = override_settings(FEEDBACK_SENTIMENT_MODEL_DIR=self.directory,
            FEEDBACK_SENTIMENT_THREADS=2, FEEDBACK_SENTIMENT_MAX_TOKENS=256)
        self.override.enable()
        self.addCleanup(self.temporary.cleanup)
        self.addCleanup(self.hash_patch.stop)
        self.addCleanup(self.override.disable)

    def run_prepare(self, **kwargs):
        output = io.StringIO()
        call_command(prepare.Command(), stdout=output, **kwargs)
        return output.getvalue()

    def test_download_is_explicit_pinned_and_never_uses_an_auth_token(self):
        with patch("huggingface_hub.hf_hub_download") as download:
            prepare._download_assets(self.directory)
        self.assertEqual(download.call_count, len(sentiment.MODEL_FILES))
        for call in download.call_args_list:
            self.assertEqual(call.kwargs["repo_id"], sentiment.MODEL_REPOSITORY)
            self.assertEqual(call.kwargs["revision"], sentiment.MODEL_REVISION)
            self.assertIs(call.kwargs["token"], False)
            self.assertIs(call.kwargs["local_files_only"], False)

    def test_stages_validates_and_atomically_publishes_ready_manifest(self):
        def self_test(directory, threads, max_tokens):
            sentiment.validate_assets(directory)
            self.assertFalse((directory / sentiment.MANIFEST_NAME).exists())
            self.assertFalse(self.directory.exists())
        with patch.object(prepare, "_download_assets", side_effect=SentimentTests.write_assets), patch.object(prepare, "_self_test", side_effect=self_test):
            output = self.run_prepare()
        self.assertIn("3 labels, CPU", output)
        self.assertEqual(sentiment.validate_local_model(self.directory)["revision"], sentiment.MODEL_REVISION)
        self.assertFalse(list(self.parent.glob(".sentiment.staging-*")))
        self.assertFalse((self.parent / ".sentiment.prepare.lock").exists())

    def test_existing_ready_model_self_tests_without_network(self):
        self.directory.mkdir()
        SentimentTests.write_assets(self.directory)
        (self.directory / sentiment.MANIFEST_NAME).write_text(json.dumps(sentiment.model_manifest(self.directory)))
        with patch.object(prepare, "_download_assets") as download, patch.object(prepare, "_self_test") as self_test:
            self.run_prepare()
        download.assert_not_called()
        self_test.assert_called_once_with(self.directory, 2, 256)

    def test_source_directory_reuses_only_verified_assets_without_network(self):
        source = self.parent / "test-assets"
        (source / "unrelated-data").write_text("not a model asset")
        with patch.object(prepare, "_download_assets") as download, patch.object(prepare, "_self_test"):
            self.run_prepare(source_dir=source)
        download.assert_not_called()
        sentiment.validate_local_model(self.directory)
        self.assertFalse((self.directory / "unrelated-data").exists())

    def test_failed_download_or_self_test_preserves_existing_model(self):
        self.directory.mkdir()
        SentimentTests.write_assets(self.directory)
        marker = self.directory / "previous"
        marker.write_text("preserve me")
        for failure in [RuntimeError("network secret"), sentiment.SentimentUnavailable("invalid_output")]:
            with self.subTest(failure=type(failure).__name__), patch.object(prepare, "_download_assets", side_effect=SentimentTests.write_assets), patch.object(prepare, "_self_test", side_effect=failure):
                with self.assertRaises(CommandError) as caught:
                    self.run_prepare(force=True)
                self.assertNotIn("network secret", str(caught.exception))
                self.assertEqual(marker.read_text(), "preserve me")
                self.assertFalse(list(self.parent.glob(".sentiment.staging-*")))

    def test_force_preserves_previous_directory_in_backup(self):
        self.directory.mkdir()
        SentimentTests.write_assets(self.directory)
        (self.directory / "previous").write_text("backup")
        with patch.object(prepare, "_download_assets", side_effect=SentimentTests.write_assets), patch.object(prepare, "_self_test"):
            output = self.run_prepare(force=True)
        self.assertIn("Previous files preserved", output)
        backups = list(self.parent.glob(".sentiment.backup-*"))
        self.assertEqual(len(backups), 1)
        self.assertEqual((backups[0] / "previous").read_text(), "backup")
        sentiment.validate_local_model(self.directory)

    def test_invalid_download_hash_cannot_be_published(self):
        def tampered(directory):
            SentimentTests.write_assets(directory)
            (directory / sentiment.WEIGHTS_FILE).write_text("different weights")
        with patch.object(prepare, "_download_assets", side_effect=tampered), patch.object(prepare, "_self_test"):
            with self.assertRaisesMessage(CommandError, "model_invalid"):
                self.run_prepare()
        self.assertFalse(self.directory.exists())

    def test_lock_and_unrelated_directories_are_never_overwritten(self):
        lock = self.parent / ".sentiment.prepare.lock"
        lock.write_text("existing-process")
        with patch.object(prepare, "_download_assets") as download:
            with self.assertRaisesMessage(CommandError, "Another sentiment model"):
                self.run_prepare()
        download.assert_not_called()
        self.assertEqual(lock.read_text(), "existing-process")
        lock.unlink()
        self.directory.mkdir()
        marker = self.directory / "unrelated-data"
        marker.write_text("preserve me")
        with self.assertRaisesMessage(CommandError, "contains unrelated files"):
            self.run_prepare(force=True)
        self.assertEqual(marker.read_text(), "preserve me")

    def test_cleanup_rejects_configured_model_and_external_paths(self):
        self.directory.mkdir()
        with self.assertRaises(CommandError):
            prepare._remove_staging(self.directory, self.parent)
        self.assertTrue(self.directory.exists())
