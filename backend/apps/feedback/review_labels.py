"""Signed analysis snapshots and append-only human labels, kept out of inference."""
import hashlib

from django.core import signing
from django.db import IntegrityError, transaction
from django.db.models import OuterRef, Subquery
from django.shortcuts import get_object_or_404
from rest_framework.exceptions import APIException, ValidationError

from apps.reports.models import AuditEvent
from . import services
from .models import Feedback, FeedbackSentimentReview

TOKEN_SALT = 'feedback.sentiment-review.v1'
TOKEN_MAX_AGE = 24 * 60 * 60
LABELS = dict(FeedbackSentimentReview.Label.choices)


class ReviewConflict(APIException):
    status_code = 409
    default_code = 'review_source_changed'
    default_detail = 'Phản hồi hoặc yêu cầu đã thay đổi. Hãy phân tích lại trước khi ghi nhận nhãn.'


def content_hash(entry):
    return hashlib.sha256(entry.content.encode('utf-8')).hexdigest()


def _metadata(result):
    # These fields come only from server inference, never from a submitted body.
    keys = ('status', 'reason', 'model', 'revision', 'model_revision', 'engine', 'classifier')
    ai = result.get('ai') or {}
    metadata = {'method': result.get('method'), 'review_rules_version': result.get('review_rules_version'),
                'ai': {key: ai[key] for key in keys if key in ai}}
    for key in ('sentiment_model', 'policy'):
        if key in result:
            metadata[key] = result[key]
    return metadata


def serialize_review(review):
    return {'id': str(review.pk), 'label': review.label, 'label_display': LABELS[review.label],
            'original_label': review.original_label, 'original_label_display': LABELS[review.original_label],
            'created_at': review.created_at.isoformat(), 'source': 'human', 'reviewer': 'self'}


def attach_review_data(result, entries, reviewer):
    """Add tokens only after permission checks and the inference source recheck."""
    source = {str(entry.id): entry for entry in entries}
    latest_id = FeedbackSentimentReview.objects.filter(feedback_id=OuterRef('feedback_id'), reviewer=reviewer).values('pk')[:1]
    previous = FeedbackSentimentReview.objects.filter(feedback_id__in=source, reviewer=reviewer, pk=Subquery(latest_id))
    latest = {}
    for review in previous:
        latest.setdefault(str(review.feedback_id), review)
    for row in result.get('entries', []):
        entry = source.get(str(row.get('feedback_id')))
        label = (row.get('sentiment') or {}).get('key')
        if entry is None or label not in LABELS:
            continue
        digest = content_hash(entry)
        payload = {'v': 1, 'actor': str(reviewer.pk), 'role': reviewer.role,
                   'feedback': str(entry.id), 'source_hash': digest, 'original_label': label,
                   'metadata': {**_metadata(result), 'sentiment': row['sentiment']}}
        row['review_token'] = signing.dumps(payload, salt=TOKEN_SALT, compress=True)
        prior = latest.get(str(entry.id))
        row['my_review'] = serialize_review(prior) if prior and prior.source_hash == digest else None
    return result


def _authorized_feedback(user, feedback_id):
    if user.role == 'admin':
        queryset = services.feedback_entries()
    elif user.role == 'organizer':
        queryset = services.visible_feedback().filter(attendance__participation__activity__organizer=user)
    else:
        # View permission normally handles this; the service also fails closed.
        from rest_framework.exceptions import PermissionDenied
        raise PermissionDenied()
    return get_object_or_404(queryset, pk=feedback_id)


@transaction.atomic
def save_review(user, feedback_id, data):
    # Lock the parent row before idempotency lookup, serializing concurrent saves.
    # Authorization is rechecked after this lock to honor concurrent moderation.
    get_object_or_404(Feedback.objects.select_for_update(), pk=feedback_id)
    entry = _authorized_feedback(user, feedback_id)
    try:
        payload = signing.loads(data['review_token'], salt=TOKEN_SALT, max_age=TOKEN_MAX_AGE)
    except signing.BadSignature:
        raise ValidationError({'review_token': 'Phiên đánh giá không hợp lệ hoặc đã hết hạn. Hãy phân tích lại.'})
    if (not isinstance(payload, dict) or payload.get('v') != 1 or payload.get('actor') != str(user.pk) or payload.get('role') != user.role
            or payload.get('feedback') != str(entry.pk)):
        raise ValidationError({'review_token': 'Phiên đánh giá không khớp tài khoản hoặc phản hồi.'})
    digest = content_hash(entry)
    if payload.get('source_hash') != digest:
        raise ReviewConflict()
    if payload.get('original_label') not in LABELS or not isinstance(payload.get('metadata'), dict):
        raise ValidationError({'review_token': 'Phiên đánh giá không hợp lệ.'})
    token_hash = hashlib.sha256(data['review_token'].encode('utf-8')).hexdigest()
    prior_request = FeedbackSentimentReview.objects.filter(reviewer=user, request_id=data['request_id']).first()
    if prior_request:
        if prior_request.feedback_id != entry.pk or prior_request.label != data['label'] or prior_request.token_hash != token_hash:
            raise ReviewConflict()
        return prior_request, False
    prior = FeedbackSentimentReview.objects.filter(feedback=entry, reviewer=user).first()
    try:
        with transaction.atomic():
            review = FeedbackSentimentReview.objects.create(
                feedback=entry, reviewer=user, request_id=data['request_id'], label=data['label'],
                original_label=payload['original_label'], original_metadata=payload['metadata'],
                source_hash=digest, token_hash=token_hash,
            )
    except IntegrityError:
        # A concurrent request for another feedback may reuse a client UUID.
        raise ReviewConflict()
    # Do not copy names, contact details, raw text, or model tokens into audit logs.
    AuditEvent.objects.create(actor=user, activity=entry.attendance.participation.activity,
                              object_id=entry.pk, action='feedback_sentiment_reviewed',
                              before={'label': prior.label if prior else None},
                              after={'label': review.label, 'original_label': review.original_label,
                                     'review_id': str(review.pk), 'source': 'human'})
    return review, True
