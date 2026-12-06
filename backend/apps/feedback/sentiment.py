"""Bounded, offline CPU sentiment classification with pinned local ONNX assets.

Only ``prepare_sentiment_model`` downloads files. Scores are model outputs, not
calibrated probabilities of correctness. The application decides when to abstain.
"""
import hashlib
import json
import math
import threading
import unicodedata
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeout
from dataclasses import dataclass
from importlib import import_module
from pathlib import Path

from django.conf import settings

MODEL_NAME = "lxyuan/distilbert-base-multilingual-cased-sentiments-student"
MODEL_REPOSITORY = "Xenova/distilbert-base-multilingual-cased-sentiments-student"
MODEL_REVISION = "9d9ac661fd7b0b48535a1fc99b20ae6947629e65"
MODEL_LICENSE = "apache-2.0"
METHOD = "distilled_sentiment"
MANIFEST_NAME = "sentiment-manifest.json"
WEIGHTS_FILE = "onnx/model_quantized.onnx"
LABELS = ("positive", "neutral", "negative")
MODEL_FILE_HASHES = {
    "config.json": "89c0158e3725d30d852258638c64057228ff93d676f2c3e22ac20025a89653c7",
    "tokenizer.json": "a4a4fa4b10a2a40361529954532f10257fda53cb22177554a862bcc661b7e4d8",
    "tokenizer_config.json": "98732e4b2ce5619be1756f51eb32fd7fe56fd4060843fbd900cbe23cbce664c9",
    "special_tokens_map.json": "5d5b662e421ea9fac075174bb0688ee0d9431699900b90662acd44b2a350503a",
    WEIGHTS_FILE: "9570fdd726d952dbaf559ba0b9f38a523554f08a8038d62d9263a90dcbb3cd3e",
}
MODEL_FILES = tuple(MODEL_FILE_HASHES)


class SentimentUnavailable(Exception):
    """A fixed reason code, never feedback text or a dependency error."""

    def __init__(self, reason):
        self.reason = reason
        super().__init__(reason)


@dataclass(frozen=True)
class _Configuration:
    directory: Path
    threads: int
    cache_size: int
    max_texts: int
    max_text_chars: int
    max_tokens: int
    timeout: float


def _configuration():
    if (not getattr(settings, "MATCHING_AI_ENABLED", True)
            or not getattr(settings, "FEEDBACK_AI_ENABLED", True)
            or getattr(settings, "FEEDBACK_SENTIMENT_ENGINE", "embedding") != "onnx"):
        raise SentimentUnavailable("disabled")
    try:
        config = _Configuration(
            directory=Path(getattr(settings, "FEEDBACK_SENTIMENT_MODEL_DIR",
                settings.BASE_DIR / ".models" / "sentiment")).resolve(),
            threads=int(getattr(settings, "FEEDBACK_SENTIMENT_THREADS", 2)),
            cache_size=int(getattr(settings, "FEEDBACK_SENTIMENT_CACHE_SIZE", 512)),
            max_texts=int(getattr(settings, "FEEDBACK_SENTIMENT_MAX_TEXTS", 80)),
            max_text_chars=int(getattr(settings, "FEEDBACK_SENTIMENT_MAX_TEXT_CHARS", 2000)),
            max_tokens=int(getattr(settings, "FEEDBACK_SENTIMENT_MAX_TOKENS", 256)),
            timeout=float(getattr(settings, "FEEDBACK_SENTIMENT_TIMEOUT", 10)),
        )
        if (not 1 <= config.threads <= 16 or not 0 <= config.cache_size <= 2048
                or not 1 <= config.max_texts <= 80 or not 1 <= config.max_text_chars <= 2000
                or not 8 <= config.max_tokens <= 256 or not math.isfinite(config.timeout)
                or not 0 < config.timeout <= 60):
            raise ValueError
        return config
    except (TypeError, ValueError, OSError):
        raise SentimentUnavailable("configuration") from None


def file_sha256(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def validate_assets(directory):
    """The manifest cannot authorize arbitrary replacements of the pinned model."""
    directory = Path(directory)
    try:
        if any(file_sha256(directory / name) != expected
                for name, expected in MODEL_FILE_HASHES.items()):
            raise ValueError
        config = json.loads((directory / "config.json").read_text(encoding="utf-8"))
        if (config.get("model_type") != "distilbert"
                or config.get("id2label") != {str(i): label for i, label in enumerate(LABELS)}):
            raise ValueError
    except FileNotFoundError:
        raise SentimentUnavailable("model_missing") from None
    except (OSError, TypeError, ValueError, AttributeError):
        raise SentimentUnavailable("model_invalid") from None


def model_manifest(directory):
    validate_assets(directory)
    return {
        "format": 1, "model": MODEL_NAME, "repository": MODEL_REPOSITORY,
        "revision": MODEL_REVISION, "license": MODEL_LICENSE,
        "labels": list(LABELS), "files": dict(MODEL_FILE_HASHES),
    }


def validate_local_model(directory):
    try:
        manifest = json.loads((Path(directory) / MANIFEST_NAME).read_text(encoding="utf-8"))
        if (manifest.get("format") != 1 or manifest.get("model") != MODEL_NAME
                or manifest.get("repository") != MODEL_REPOSITORY
                or manifest.get("revision") != MODEL_REVISION
                or manifest.get("license") != MODEL_LICENSE
                or manifest.get("labels") != list(LABELS)
                or manifest.get("files") != MODEL_FILE_HASHES):
            raise ValueError
        validate_assets(directory)
        return manifest
    except FileNotFoundError:
        raise SentimentUnavailable("model_missing") from None
    except SentimentUnavailable:
        raise
    except (OSError, TypeError, ValueError, AttributeError):
        raise SentimentUnavailable("model_invalid") from None


def _generation(config):
    try:
        return tuple((name, (stat := (config.directory / name).stat()).st_mtime_ns, stat.st_size)
                     for name in (MANIFEST_NAME, *MODEL_FILES))
    except FileNotFoundError:
        raise SentimentUnavailable("model_missing") from None
    except OSError:
        raise SentimentUnavailable("model_invalid") from None


class _OnnxClassifier:
    def __init__(self, directory, threads, max_tokens):
        try:
            self.np = import_module("numpy")
            ort = import_module("onnxruntime")
            tokenizer_class = import_module("tokenizers").Tokenizer
        except (ImportError, OSError):
            raise SentimentUnavailable("dependencies_missing") from None
        self.tokenizer = tokenizer_class.from_file(str(Path(directory) / "tokenizer.json"))
        self.tokenizer.enable_truncation(max_length=max_tokens)
        self.tokenizer.enable_padding(pad_id=0, pad_token="[PAD]")
        options = ort.SessionOptions()
        options.intra_op_num_threads = threads
        options.inter_op_num_threads = 1
        options.execution_mode = ort.ExecutionMode.ORT_SEQUENTIAL
        self.session = ort.InferenceSession(str(Path(directory) / WEIGHTS_FILE),
            sess_options=options, providers=["CPUExecutionProvider"])
        inputs = self.session.get_inputs()
        if ({item.name for item in inputs} != {"input_ids", "attention_mask"}
                or any(item.type != "tensor(int64)" for item in inputs)):
            raise SentimentUnavailable("model_invalid")

    def predict(self, texts):
        np = self.np
        encodings = self.tokenizer.encode_batch(texts)
        if len(encodings) != len(texts):
            raise SentimentUnavailable("invalid_output")
        feed = {
            "input_ids": np.asarray([encoding.ids for encoding in encodings], dtype=np.int64),
            "attention_mask": np.asarray([encoding.attention_mask for encoding in encodings], dtype=np.int64),
        }
        outputs = self.session.run(None, feed)
        if len(outputs) != 1:
            raise SentimentUnavailable("invalid_output")
        logits = np.asarray(outputs[0], dtype=np.float64)
        if logits.shape != (len(texts), 3) or not np.isfinite(logits).all():
            raise SentimentUnavailable("invalid_output")
        exponentials = np.exp(logits - logits.max(axis=1, keepdims=True))
        scores = exponentials / exponentials.sum(axis=1, keepdims=True)
        return [{"scores": dict(zip(LABELS, map(float, row))),
                 "truncated": bool(encoding.overflowing)}
                for row, encoding in zip(scores, encodings)]


def _create_classifier(directory, threads, max_tokens):
    return _OnnxClassifier(directory, threads, max_tokens)


def validated_rows(rows, count):
    try:
        if not isinstance(rows, (list, tuple)) or len(rows) != count:
            raise ValueError
        result = []
        for row in rows:
            scores = row["scores"]
            values = tuple(float(scores[label]) for label in LABELS)
            if (set(scores) != set(LABELS) or not isinstance(row["truncated"], bool)
                    or not all(math.isfinite(value) and 0 <= value <= 1 for value in values)
                    or abs(sum(values) - 1) > 1e-6):
                raise ValueError
            result.append((values, row["truncated"]))
        return result
    except (TypeError, KeyError, ValueError, OverflowError):
        raise SentimentUnavailable("invalid_output") from None


class _Engine:
    def __init__(self, config, generation):
        self.config, self.generation = config, generation
        self.classifier = None
        self.cache = OrderedDict()
        self.cache_lock = threading.Lock()

    def cached(self, texts):
        with self.cache_lock:
            found = {}
            for text in texts:
                if text in self.cache:
                    found[text] = self.cache[text]
                    self.cache.move_to_end(text)
            return found

    def classify(self, texts):
        try:
            if self.classifier is None:
                validate_local_model(self.config.directory)
                self.classifier = _create_classifier(self.config.directory, self.config.threads, self.config.max_tokens)
            rows = []
            for start in range(0, len(texts), 8):
                batch = texts[start:start + 8]
                rows.extend(validated_rows(self.classifier.predict(batch), len(batch)))
            encoded = dict(zip(texts, rows))
            # A timed-out job keeps its slot and commits only a complete batch.
            with self.cache_lock:
                for text, row in encoded.items():
                    self.cache[text] = row
                    self.cache.move_to_end(text)
                while len(self.cache) > self.config.cache_size:
                    self.cache.popitem(last=False)
            return encoded
        except SentimentUnavailable:
            raise
        except Exception:
            raise SentimentUnavailable("inference_failed") from None


_state_lock = threading.Lock()
_executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="feedback-sentiment")
_engine = None
_job = None


def classify_texts(texts):
    """Ordered model scores; at most one job per process with no queued jobs."""
    global _engine, _job
    config = _configuration()
    if not isinstance(texts, (list, tuple)) or not texts:
        raise SentimentUnavailable("invalid_input")
    if len(texts) > config.max_texts:
        raise SentimentUnavailable("batch_too_large")
    if any(not isinstance(text, str) or not text.strip() or len(text) > config.max_text_chars for text in texts):
        raise SentimentUnavailable("invalid_input")
    texts = [unicodedata.normalize("NFC", text) for text in texts]
    generation = _generation(config)
    unique = list(dict.fromkeys(texts))
    with _state_lock:
        if _engine is None or _engine.config != config or _engine.generation != generation:
            if _job is not None and not _job.done():
                raise SentimentUnavailable("busy")
            _engine = _Engine(config, generation)
        engine = _engine
        cached = engine.cached(unique)
        missing = [text for text in unique if text not in cached]
        if missing:
            if _job is not None and not _job.done():
                raise SentimentUnavailable("busy")
            _job = _executor.submit(engine.classify, missing)
            job = _job
    if missing:
        try:
            cached.update(job.result(timeout=config.timeout))
        except FutureTimeout:
            raise SentimentUnavailable("timeout") from None
    return [{"scores": dict(zip(LABELS, cached[text][0])), "truncated": cached[text][1]} for text in texts]


def engine_status():
    """Readiness metadata without importing inference libraries or loading weights."""
    result = {"engine": "onnx", "model": MODEL_NAME, "repository": MODEL_REPOSITORY,
              "revision": MODEL_REVISION, "method": METHOD}
    try:
        config = _configuration()
        generation = _generation(config)
        with _state_lock:
            ready = (_engine is not None and _engine.config == config
                     and _engine.generation == generation and _engine.classifier is not None)
        return {**result, "status": "ready" if ready else "not_loaded", "reason": None}
    except SentimentUnavailable as exc:
        return {**result, "status": "unavailable", "reason": exc.reason}


def reset_sentiment_state():
    global _engine, _job
    with _state_lock:
        if _job is not None and not _job.done():
            raise RuntimeError("Cannot reset a running sentiment job.")
        _engine = None
        _job = None
