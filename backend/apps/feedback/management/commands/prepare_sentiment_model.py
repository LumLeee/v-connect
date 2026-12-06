"""Explicit, pinned sentiment-model download, without reading application data."""
import json
import shutil
import uuid
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from apps.feedback.sentiment import (
    MANIFEST_NAME, MODEL_FILES, MODEL_REPOSITORY, MODEL_REVISION, WEIGHTS_FILE,
    SentimentUnavailable, _create_classifier, model_manifest, validate_assets,
    validate_local_model, validated_rows,
)


def _download_assets(directory):
    try:
        from huggingface_hub import hf_hub_download
    except ImportError:
        raise CommandError("Install backend requirements before preparing the sentiment model.") from None
    for filename in MODEL_FILES:
        hf_hub_download(repo_id=MODEL_REPOSITORY, revision=MODEL_REVISION,
            filename=filename, local_dir=str(directory), token=False,
            local_files_only=False, etag_timeout=20)


def _self_test(directory, threads, max_tokens):
    validate_assets(directory)
    classifier = _create_classifier(directory, threads, max_tokens)
    validated_rows(classifier.predict([
        "Hoạt động hữu ích và mọi người hỗ trợ nhiệt tình.",
        "The event was useful and the team was helpful.",
    ]), 2)


def _remove_staging(directory, parent):
    resolved, root = directory.resolve(), parent.resolve()
    if (resolved.parent != root or ".staging-" not in resolved.name
            or directory.is_symlink()):
        raise CommandError("Refusing to remove a path outside the sentiment staging directory.")
    if resolved.exists():
        shutil.rmtree(resolved)


class Command(BaseCommand):
    help = "Download and verify the pinned offline ONNX sentiment model (CPU, no database)."
    requires_system_checks = []

    def add_arguments(self, parser):
        parser.add_argument("--force", action="store_true",
            help="Replace an existing model only after staging and self-test; preserve its backup.")
        parser.add_argument("--source-dir", type=Path,
            help="Copy already-downloaded pinned assets from this directory without network access.")

    def handle(self, *args, **options):
        try:
            configured = Path(getattr(settings, "FEEDBACK_SENTIMENT_MODEL_DIR",
                settings.BASE_DIR / ".models" / "sentiment"))
            directory = configured.resolve()
            threads = int(getattr(settings, "FEEDBACK_SENTIMENT_THREADS", 2))
            max_tokens = int(getattr(settings, "FEEDBACK_SENTIMENT_MAX_TOKENS", 256))
            if (configured.is_symlink() or directory == directory.parent
                    or not 1 <= threads <= 16 or not 8 <= max_tokens <= 256):
                raise ValueError
        except (TypeError, ValueError, OSError):
            raise CommandError("Invalid sentiment model directory or resource configuration.") from None
        if directory.exists() and (not directory.is_dir() or (
                any(directory.iterdir()) and not (directory / MANIFEST_NAME).is_file()
                and not (directory / WEIGHTS_FILE).is_file())):
            raise CommandError("Configured model directory contains unrelated files; choose an empty model directory.")
        parent = directory.parent
        parent.mkdir(parents=True, exist_ok=True)
        lock = parent / f".{directory.name}.prepare.lock"
        try:
            lock_file = lock.open("x", encoding="utf-8")
        except FileExistsError:
            raise CommandError("Another sentiment model preparation is running; wait for it to finish.") from None
        staging = parent / f".{directory.name}.staging-{uuid.uuid4().hex}"
        try:
            with lock_file:
                lock_file.write(MODEL_REVISION)
            if not options["force"]:
                try:
                    validate_local_model(directory)
                    _self_test(directory, threads, max_tokens)
                    self.stdout.write(self.style.SUCCESS(f"Sentiment model is ready: {directory} (3 labels, CPU)."))
                    return
                except SentimentUnavailable:
                    pass
            staging.mkdir()
            source = options.get("source_dir")
            if source is not None:
                source = Path(source).resolve()
                validate_assets(source)
                self.stdout.write("Copying verified local sentiment assets...")
                for name in MODEL_FILES:
                    target = staging / name
                    target.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(source / name, target)
            else:
                self.stdout.write(f"Downloading {MODEL_REPOSITORY} at {MODEL_REVISION}...")
                _download_assets(staging)
            _self_test(staging, threads, max_tokens)
            (staging / MANIFEST_NAME).write_text(
                json.dumps(model_manifest(staging), indent=2) + "\n", encoding="utf-8")
            validate_local_model(staging)
            backup = None
            if directory.exists():
                backup = parent / f".{directory.name}.backup-{uuid.uuid4().hex}"
                directory.rename(backup)
            try:
                staging.rename(directory)
            except OSError:
                if backup is not None and not directory.exists():
                    backup.rename(directory)
                raise
            self.stdout.write(self.style.SUCCESS(f"Sentiment model is ready: {directory} (3 labels, CPU)."))
            if backup is not None:
                self.stdout.write(f"Previous files preserved at: {backup}")
        except CommandError:
            raise
        except SentimentUnavailable as exc:
            raise CommandError(f"Sentiment model self-test failed: {exc.reason}.") from None
        except Exception:
            raise CommandError("Could not prepare the sentiment model. Check the network and available disk space, then retry.") from None
        finally:
            if staging.exists():
                _remove_staging(staging, parent)
            lock.unlink(missing_ok=True)
