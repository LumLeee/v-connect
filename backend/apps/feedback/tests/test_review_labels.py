import uuid
from unittest.mock import patch

from django.core import signing
from django.core.cache import cache
from django.test import override_settings
from rest_framework.test import APIClient, APITestCase

from apps.accounts.models import User
from apps.reports.models import AuditEvent
from ..models import Feedback, FeedbackSentimentReview
from ..review_labels import TOKEN_SALT, attach_review_data
from .test_api import fixtures
from .test_ai import prototype_vectors


def analysis(entries, **kwargs):
    return {'ai': {'status': 'active', 'model': 'test-server-model', 'revision': 'frozen-revision'},
            'method': 'test_classifier_v1', 'review_rules_version': 'rules-test',
            'sentiment_model': {'status': 'active', 'model': 'second-server-model', 'revision': 'second-frozen-revision'},
            'policy': {'version': 'frozen-server-policy', 'preserve_embedding_labels': True},
            'entries': [{'feedback_id': str(entry.id), 'content': entry.content,
                         'sentiment': {'key': 'positive', 'label': 'Tích cực', 'source': 'test_classifier'}} for entry in entries],
            'review_items': [], 'sentiments': [{'key': 'positive', 'count': len(entries)}]}


@override_settings(FEEDBACK_AI_ENABLED=False)
class FeedbackLabelReviewTests(APITestCase):
    def setUp(self):
        cache.clear()
        self.owner, self.one, self.two, self.admin, self.activity, records = fixtures()
        self.first = Feedback.objects.create(attendance=records[0], rating=5, content='Hỗ trợ rất chu đáo và ý nghĩa.')
        self.second = Feedback.objects.create(attendance=records[1], rating=1, content='Cần chuẩn bị thêm dụng cụ.')
        self.client = APIClient(enforce_csrf_checks=True)
        self.client.force_login(self.owner)
        self.url = f'/api/v1/feedback/{self.first.pk}/ai-review/'
        self.analysis_url = f'/api/v1/organizer/activities/{self.activity.pk}/feedback/ai-analysis/'
        self.token = self.token_for(self.first, self.owner)

    def token_for(self, entry, actor):
        result = attach_review_data(analysis([entry]), [entry], actor)
        return result['entries'][0]['review_token']

    def post(self, data=None, url=None):
        token = self.client.get('/api/v1/auth/csrf/').data['csrfToken']
        body = {'review_token': self.token, 'label': 'neutral', 'request_id': str(uuid.uuid4())} if data is None else data
        return self.client.post(url or self.url, body, format='json', HTTP_X_CSRFTOKEN=token)

    def test_append_only_preserves_feedback_model_suggestion_and_private_audit(self):
        original = Feedback.objects.values().get(pk=self.first.pk)
        first = self.post()
        self.assertEqual(first.status_code, 201)
        self.assertEqual(first.data['source'], 'human')
        self.assertEqual(first.data['original_label'], 'positive')
        review = FeedbackSentimentReview.objects.get()
        self.assertEqual(review.original_metadata['ai']['model'], 'test-server-model')
        self.assertEqual(review.original_metadata['ai']['revision'], 'frozen-revision')
        self.assertEqual(review.original_metadata['sentiment']['source'], 'test_classifier')
        self.assertEqual(review.original_metadata['sentiment_model']['revision'], 'second-frozen-revision')
        self.assertEqual(review.original_metadata['policy']['version'], 'frozen-server-policy')
        self.assertEqual(first.data['label_display'], 'Trung tính')
        self.assertEqual(self.post({'review_token': self.token, 'label': 'negative', 'request_id': str(uuid.uuid4())}).status_code, 201)
        self.assertEqual(FeedbackSentimentReview.objects.count(), 2)
        review.refresh_from_db()
        self.assertEqual(review.label, 'neutral')
        self.assertEqual(Feedback.objects.values().get(pk=self.first.pk), original)
        audit = AuditEvent.objects.filter(action='feedback_sentiment_reviewed')
        self.assertEqual(audit.count(), 2)
        raw = str(list(audit.values('before', 'after', 'reason')))
        for private in [self.first.content, self.one.email, self.one.full_name, self.token]:
            self.assertNotIn(private, raw)
        self.assertIn('no-store', first['Cache-Control'])

    def test_request_retries_are_idempotent_but_changed_or_reused_payload_conflicts(self):
        data = {'review_token': self.token, 'label': 'neutral', 'request_id': str(uuid.uuid4())}
        self.assertEqual(self.post(data).status_code, 201)
        self.assertEqual(self.post(data).status_code, 200)
        self.assertEqual(self.post({**data, 'label': 'negative'}).status_code, 409)
        second_url = f'/api/v1/feedback/{self.second.pk}/ai-review/'
        self.assertEqual(self.post({**data, 'review_token': self.token_for(self.second, self.owner)}, second_url).status_code, 409)
        self.assertEqual(FeedbackSentimentReview.objects.count(), 1)
        self.assertEqual(AuditEvent.objects.filter(action='feedback_sentiment_reviewed').count(), 1)

    def test_csrf_auth_role_and_visibility_are_enforced(self):
        self.assertEqual(self.client.post(self.url, {}, format='json').status_code, 403)
        for actor in [self.one, self.two]:
            self.client.force_login(actor)
            self.assertEqual(self.post().status_code, 403)
        other = User.objects.create_user('other.label@example.invalid', full_name='Khác', role='organizer')
        self.client.force_login(other)
        self.assertEqual(self.post().status_code, 404)
        self.client.force_login(self.owner)
        Feedback.objects.filter(pk=self.first.pk).update(is_hidden=True, hidden_by=self.admin, hidden_at=self.activity.ends_at, hidden_reason='Ẩn')
        self.assertEqual(self.post().status_code, 404)
        self.client.force_login(self.admin)
        admin_token = self.token_for(self.first, self.admin)
        self.assertEqual(self.post({'review_token': admin_token, 'label': 'neutral', 'request_id': str(uuid.uuid4())}).status_code, 201)
        self.client.logout()
        self.assertEqual(self.post().status_code, 401)

    def test_owner_must_still_have_a_completed_activity_and_approved_participation(self):
        self.activity.status = 'published'
        self.activity.save(update_fields=['status'])
        self.assertEqual(self.post().status_code, 404)
        self.activity.status = 'completed'
        self.activity.save(update_fields=['status'])
        registration = self.first.attendance.participation
        registration.status = 'cancelled'
        registration.save(update_fields=['status'])
        self.assertEqual(self.post().status_code, 404)

    def test_forged_extra_fields_invalid_labels_and_requests_are_rejected(self):
        data = {'review_token': self.token, 'label': 'neutral', 'request_id': str(uuid.uuid4())}
        invalid = [{**data, 'original_label': 'negative'}, {**data, 'model': 'forged'},
                   {**data, 'content': 'changed'}, {**data, 'rating': 1}, {**data, 'label': 'bad'},
                   {**data, 'request_id': 'bad'}, {**data, 'review_token': 'forged'}, {}, []]
        for body in invalid:
            with self.subTest(body=body):
                self.assertEqual(self.post(body).status_code, 400)
        self.assertFalse(FeedbackSentimentReview.objects.exists())

    def test_token_binds_feedback_actor_and_expiry(self):
        body = {'review_token': self.token, 'label': 'neutral', 'request_id': str(uuid.uuid4())}
        self.assertEqual(self.post(body, f'/api/v1/feedback/{self.second.pk}/ai-review/').status_code, 400)
        self.client.force_login(self.admin)
        self.assertEqual(self.post(body).status_code, 400)
        self.client.force_login(self.owner)
        with patch('django.core.signing.time.time', return_value=9_000_000_000):
            self.assertEqual(self.post(body).status_code, 400)
        self.assertFalse(FeedbackSentimentReview.objects.exists())

    def test_changed_source_rejected_and_old_annotation_not_shown_as_current(self):
        self.assertEqual(self.post().status_code, 201)
        self.first.content = 'Nội dung đã thay đổi'
        self.first.save(update_fields=['content'])
        self.assertEqual(self.post().status_code, 409)
        result = attach_review_data(analysis([self.first]), [self.first], self.owner)
        self.assertIsNone(result['entries'][0]['my_review'])
        self.assertEqual(FeedbackSentimentReview.objects.count(), 1)

    @patch('apps.feedback.ai_views.analyze_feedback_entries', side_effect=analysis)
    def test_analysis_tokens_include_unflagged_rows_and_latest_labels_are_per_reviewer(self, _):
        first = self.post()
        response = self.post({}, self.analysis_url)
        self.assertEqual(response.status_code, 200)
        rows = {row['feedback_id']: row for row in response.data['entries']}
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[str(self.first.pk)]['my_review']['id'], first.data['id'])
        self.assertIsNone(rows[str(self.second.pk)]['my_review'])
        self.assertTrue(all(row['review_token'] for row in rows.values()))
        self.assertEqual(response.data['sentiments'], [{'key': 'positive', 'count': 2}])
        self.client.force_login(self.admin)
        response = self.post({}, '/api/v1/admin/feedback/ai-analysis/')
        self.assertTrue(all(row['my_review'] is None for row in response.data['entries']))

    def test_original_suggestion_must_come_from_server_signature(self):
        payload = signing.loads(self.token, salt=TOKEN_SALT)
        self.assertEqual(payload['original_label'], 'positive')
        self.assertEqual(payload['metadata']['method'], 'test_classifier_v1')
        self.assertEqual(payload['metadata']['sentiment_model']['model'], 'second-server-model')
        self.assertEqual(payload['metadata']['policy']['preserve_embedding_labels'], True)
        self.assertNotIn(self.first.content, str(payload))
        self.assertNotIn(self.one.email, str(payload))
        self.assertEqual(self.post({'review_token': self.token, 'label': 'positive', 'request_id': str(uuid.uuid4())}).status_code, 201)
        self.assertEqual(FeedbackSentimentReview.objects.get().label, 'positive')

    @override_settings(FEEDBACK_AI_ENABLED=True, FEEDBACK_SENTIMENT_ENGINE='embedding',
                       MATCHING_AI_MAX_TEXTS=256, MATCHING_AI_MAX_TEXT_CHARS=2000)
    @patch('apps.feedback.ai.embed_texts', side_effect=prototype_vectors)
    def test_real_analysis_signs_all_selected_entries_and_restores_saved_human_label(self, embed):
        response = self.post({}, self.analysis_url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['ai']['status'], 'active')
        self.assertEqual(response.data['scope']['analyzed_count'], 2)
        rows = {row['feedback_id']: row for row in response.data['entries']}
        self.assertEqual(set(rows), {str(self.first.pk), str(self.second.pk)})
        self.assertTrue(all(row['review_token'] for row in rows.values()))
        original = rows[str(self.first.pk)]
        body = {'review_token': original['review_token'], 'label': 'neutral', 'request_id': str(uuid.uuid4())}
        saved = self.post(body)
        self.assertEqual(saved.status_code, 201)
        stored = FeedbackSentimentReview.objects.get()
        self.assertEqual(stored.original_label, original['sentiment']['key'])
        self.assertEqual(stored.original_metadata['sentiment'], original['sentiment'])
        for key in ('sentiment_model', 'policy'):
            if key in response.data:
                self.assertEqual(stored.original_metadata[key], response.data[key])
        after = self.post({}, self.analysis_url)
        self.assertEqual(after.status_code, 200)
        restored = {row['feedback_id']: row for row in after.data['entries']}
        self.assertEqual(restored[str(self.first.pk)]['my_review']['id'], saved.data['id'])
        self.assertEqual(restored[str(self.first.pk)]['my_review']['label_display'], 'Trung tính')
        self.assertIsNone(restored[str(self.second.pk)]['my_review'])
        self.assertEqual(after.data['sentiments'], response.data['sentiments'])
        self.first.refresh_from_db()
        self.assertEqual(self.first.rating, 5)
        self.assertEqual(self.first.content, 'Hỗ trợ rất chu đáo và ý nghĩa.')
        self.assertTrue(embed.called)

    def test_review_endpoint_has_no_edit_or_delete_operation(self):
        token = self.client.get('/api/v1/auth/csrf/').data['csrfToken']
        for method in [self.client.get, self.client.patch, self.client.delete]:
            self.assertEqual(method(self.url, HTTP_X_CSRFTOKEN=token).status_code, 405)
