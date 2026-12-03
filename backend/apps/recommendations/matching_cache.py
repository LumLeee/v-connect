"""Durable matching vectors, with content fingerprints and bounded inference.

Only hashes, vectors and source keys are stored. Inference runs outside database
locks. A generation check prevents a slow job from publishing over a later edit.
"""
import hashlib
import json
import math
import time
from dataclasses import dataclass

from django.conf import settings
from django.db import transaction
from django.db.models import F
from django.utils import timezone

from . import embeddings
from .content import PREPROCESSING_VERSION, activity_text, profile_text
from .models import MatchingEmbedding

DB_BATCH_SIZE = 500


@dataclass(frozen=True)
class Source:
    kind: str
    pk: object | None
    text: str


def _chunks(items, size):
    for offset in range(0, len(items), size):
        yield items[offset:offset + size]


def _fingerprint(text, config):
    specification = [embeddings.MODEL_NAME, embeddings.MODEL_REPOSITORY,
                     embeddings.MODEL_REVISION, embeddings.EMBEDDING_DIMENSIONS,
                     PREPROCESSING_VERSION, config.max_text_chars, text]
    return hashlib.sha256(json.dumps(specification, ensure_ascii=False,
                                     separators=(',', ':')).encode('utf-8')).hexdigest()


def _source_key(source):
    return source.kind, str(source.pk)


def _model(kind):
    from apps.accounts.models import VolunteerProfile
    from apps.activities.models import Activity
    return VolunteerProfile if kind == 'profile' else Activity


def source_queryset(kind):
    """The worker and request refresh use the same canonical source fields."""
    if kind == 'profile':
        return _model(kind).objects.prefetch_related('skills')
    return _model(kind).objects.prefetch_related('required_skills')


def sources_from_queryset(kind, queryset):
    formatter = profile_text if kind == 'profile' else activity_text
    return [Source(kind, instance.pk, formatter(instance)) for instance in queryset]


def _current_texts(sources, *, lock=False):
    current = {}
    for kind in ('profile', 'activity'):
        ids = [source.pk for source in sources if source.kind == kind]
        for batch in _chunks(ids, DB_BATCH_SIZE):
            queryset = source_queryset(kind).filter(pk__in=batch).order_by('pk')
            if lock:
                queryset = queryset.select_for_update()
            for source in sources_from_queryset(kind, queryset):
                current[_source_key(source)] = source.text
    return current


def invalidate_sources(kind, ids, *, using='default'):
    """Persist invalidation in the caller's transaction; never run inference."""
    ids = list(dict.fromkeys(ids))
    if not ids:
        return
    manager = MatchingEmbedding.objects.using(using)
    for batch in _chunks(ids, DB_BATCH_SIZE):
        # Keep save hooks cheap: create dirty placeholders only for extant sources.
        extant = list(_model(kind).objects.using(using).filter(pk__in=batch).values_list('pk', flat=True))
        manager.bulk_create([MatchingEmbedding(**{f'{kind}_id': pk}) for pk in extant],
                            ignore_conflicts=True, batch_size=DB_BATCH_SIZE)
        manager.filter(**{f'{kind}_id__in': extant}).update(
            dirty=True, vector=[], fingerprint='',
            generation=F('generation') + 1, updated_at=timezone.now(),
        )


def _rows(sources, *, lock=False):
    result = {}
    for kind in ('profile', 'activity'):
        ids = [source.pk for source in sources if source.kind == kind]
        for batch in _chunks(ids, DB_BATCH_SIZE):
            queryset = MatchingEmbedding.objects.filter(**{f'{kind}_id__in': batch}).order_by('pk')
            if lock:
                queryset = queryset.select_for_update()
            for row in queryset:
                result[(kind, str(getattr(row, f'{kind}_id')))] = row
    return result


def _invalidate_changed(sources, current):
    changed = [source for source in sources if current.get(_source_key(source)) != source.text]
    for kind in ('profile', 'activity'):
        invalidate_sources(kind, [source.pk for source in changed if source.kind == kind])
    return bool(changed)


def _normalized(vectors, count):
    try:
        return embeddings.normalized_vectors(vectors, count)
    except embeddings.EmbeddingUnavailable:
        raise embeddings.EmbeddingUnavailable('invalid_vectors') from None


def pending_sources(limit):
    """Find dirty/missing/configuration-stale rows, including bulk-update edits.

    Scan in bounded database pages without loading all descriptions at once.
    Empty profile content has no useful semantic vector and is skipped.
    """
    config = embeddings._configuration()
    selected = []
    for kind in ('profile', 'activity'):
        queryset = source_queryset(kind).order_by('pk')
        page = []
        for source in sources_from_queryset_iterator(kind, queryset):
            if source.text.strip():
                page.append(source)
            if len(page) >= DB_BATCH_SIZE:
                rows = _rows(page)
                selected.extend(source for source in page if _pending(source, rows, config))
                page = []
                if len(selected) >= limit:
                    return selected[:limit]
        rows = _rows(page)
        selected.extend(source for source in page if _pending(source, rows, config))
        if len(selected) >= limit:
            return selected[:limit]
    return selected[:limit]


def sources_from_queryset_iterator(kind, queryset):
    formatter = profile_text if kind == 'profile' else activity_text
    for instance in queryset.iterator(chunk_size=DB_BATCH_SIZE):
        yield Source(kind, instance.pk, formatter(instance))


def _pending(source, rows, config):
    row = rows.get(_source_key(source))
    if row is None or row.dirty or row.fingerprint != _fingerprint(source.text, config):
        return True
    try:
        embeddings.normalized_vectors([row.vector], 1)
        return False
    except embeddings.EmbeddingUnavailable:
        return True


def _publish_ready(persisted, snapshots, known_vectors):
    """CAS-publish complete validated batches; never hold locks during inference."""
    if not persisted:
        return
    stale = False
    with transaction.atomic():
        # Source locks precede cache locks, as they do in normal save hooks.
        current = _current_texts(persisted, lock=True)
        stale = _invalidate_changed(persisted, current)
        rows = _rows(persisted, lock=True)
        if not stale:
            for key, snapshot in snapshots.items():
                row = rows.get(key)
                if row is None or row.generation != snapshot[1] or row.fingerprint != snapshot[2]:
                    stale = True
                    break
        if not stale:
            ready = []
            for key, snapshot in snapshots.items():
                row = rows[key]
                if not snapshot[3] and snapshot[2] in known_vectors:
                    row.vector = list(known_vectors[snapshot[2]])
                    row.dirty = False
                    row.updated_at = timezone.now()
                    ready.append(row)
                    snapshots[key] = (*snapshot[:3], True)
            MatchingEmbedding.objects.bulk_update(ready, ['vector', 'dirty', 'updated_at'],
                                                   batch_size=DB_BATCH_SIZE)
    if stale:
        raise embeddings.EmbeddingUnavailable('source_changed')


def vectors_for_sources(sources, *, embedder):
    """Return normalized vectors in order, processing arbitrary lists in batches.

    A failed batch never publishes partial vectors; prior complete batches remain
    reusable, while the caller must fall back for the entire ranking response.
    Unsaved sources support tests and pure matching callers
    without requiring a database and still obey the inference batch limit.
    """
    started = time.monotonic()
    config = embeddings._configuration()
    try:
        request_timeout = float(getattr(settings, 'MATCHING_AI_REQUEST_TIMEOUT', 20))
        if not math.isfinite(request_timeout) or not 0 < request_timeout <= 120:
            raise ValueError
    except (TypeError, ValueError, OverflowError):
        raise embeddings.EmbeddingUnavailable('configuration') from None

    def check_budget():
        if time.monotonic() - started >= request_timeout:
            raise embeddings.EmbeddingUnavailable('timeout')

    sources = list(sources)
    if not sources:
        return []
    if any(source.kind not in ('profile', 'activity') or not isinstance(source.text, str)
           or not source.text.strip() or len(source.text) > config.max_text_chars for source in sources):
        raise embeddings.EmbeddingUnavailable('invalid_input')
    durable = {}
    for source in sources:
        if source.pk is not None:
            key = _source_key(source)
            if key in durable and durable[key].text != source.text:
                raise embeddings.EmbeddingUnavailable('source_changed')
            durable[key] = source
    persisted = list(durable.values())
    if persisted and _invalidate_changed(persisted, _current_texts(persisted)):
        raise embeddings.EmbeddingUnavailable('source_changed')
    fingerprints = {source.text: _fingerprint(source.text, config) for source in sources}
    snapshots = {}
    known_vectors = {}
    if persisted:
        MatchingEmbedding.objects.bulk_create(
            [MatchingEmbedding(**{f'{source.kind}_id': source.pk}) for source in persisted],
            ignore_conflicts=True, batch_size=DB_BATCH_SIZE,
        )
        # Publish a desired hash before leaving the transaction to compute it.
        with transaction.atomic():
            rows = _rows(persisted, lock=True)
            changed_rows = []
            for key, source in durable.items():
                row = rows.get(key)
                if row is None:
                    raise embeddings.EmbeddingUnavailable('source_changed')
                expected = fingerprints[source.text]
                valid = False
                if not row.dirty and row.fingerprint == expected:
                    try:
                        known_vectors[expected] = embeddings.normalized_vectors([row.vector], 1)[0]
                        valid = True
                    except embeddings.EmbeddingUnavailable:
                        pass
                if not valid and (not row.dirty or row.fingerprint != expected):
                    row.dirty = True
                    row.fingerprint = expected
                    row.generation += 1
                    row.updated_at = timezone.now()
                    changed_rows.append(row)
                snapshots[key] = (row.pk, row.generation, expected, valid)
            MatchingEmbedding.objects.bulk_update(changed_rows,
                ['dirty', 'fingerprint', 'generation', 'updated_at'], batch_size=DB_BATCH_SIZE)
    unique_texts = list(dict.fromkeys(source.text for source in sources))
    missing = [text for text in unique_texts if fingerprints[text] not in known_vectors]
    # Also populate a missing source that shares content with a valid cached row.
    _publish_ready(persisted, snapshots, known_vectors)
    check_budget()
    for batch in _chunks(missing, config.max_texts):
        check_budget()
        vectors = _normalized(embedder(batch), len(batch))
        known_vectors.update((fingerprints[text], vector) for text, vector in zip(batch, vectors))
        _publish_ready(persisted, snapshots, known_vectors)
        check_budget()
    return [list(known_vectors[fingerprints[source.text]]) for source in sources]
