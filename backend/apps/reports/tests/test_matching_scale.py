"""The matching list is ranked in full, while inference and persistence are batched."""
from datetime import timedelta
import json
from unittest.mock import patch

from django.core.cache import cache
from django.test import override_settings
from django.utils import timezone
from rest_framework.test import APITestCase

from apps.accounts.models import User, VolunteerProfile
from apps.activities.models import Activity
from apps.participations.models import Invitation, Participation
from apps.recommendations.embeddings import EmbeddingUnavailable, reset_embedding_state
from .test_matching_ai import vector


class MatchingScaleFixture:
    """Synthetic users have unusable passwords; no real account is read or changed."""

    @classmethod
    def setUpTestData(cls):
        cls.owner = User.objects.create_user('scale.owner@example.invalid', role='organizer', full_name='Tổ chức thử nghiệm')
        cls.volunteer = User.objects.create_user('scale.source@example.invalid', full_name='PRIVATE_SOURCE_NAME',
                                                 phone='PRIVATE_PHONE', bio='PRIVATE_BIO')
        cls.source = VolunteerProfile.objects.create(user=cls.volunteer,
            interests=['điện thoại', 'Tình nguyện viên nguồn'], matching_visible=False)
        users = [User(email=f'scale.{index}@example.invalid', full_name=f'Ứng viên {index:03}',
                      phone='PRIVATE_PHONE', bio='PRIVATE_BIO') for index in range(301)]
        for user in users:
            user.set_unusable_password()
        User.objects.bulk_create(users)
        profiles = [VolunteerProfile(user=user, matching_visible=True,
                    interests=['điện thoại', f'Hỗ trợ người lớn tuổi nhóm {index}'])
                    for index, user in enumerate(users)]
        profiles[-1].interests.append('Ưu tiên nổi bật')
        VolunteerProfile.objects.bulk_create(profiles)
        cls.best_volunteer_id = users[-1].pk
        now = timezone.now()
        activities = [Activity(organizer=cls.owner, title=f'Kết nối số nhóm {index:03}',
            description='Hướng dẫn người lớn tuổi sử dụng điện thoại và gọi video cho gia đình.',
            address='PRIVATE_ACTIVITY_ADDRESS', capacity=1000, status='published', published_at=now,
            starts_at=now + timedelta(days=3), ends_at=now + timedelta(days=3, hours=2))
            for index in range(301)]
        activities[-1].title += ' Ưu tiên nổi bật'
        Activity.objects.bulk_create(activities)
        cls.activity = activities[-1]

    @staticmethod
    def synthetic_vectors(texts):
        # The source and deliberately best item point in the same direction.
        return [vector() if 'Ưu tiên nổi bật' in text or 'Tình nguyện viên nguồn' in text
                else vector(.675) for text in texts]

    def organizer_url(self, **query):
        suffix = '&'.join(f'{key}={value}' for key, value in query.items())
        return f'/api/v1/organizer/activities/{self.activity.pk}/matching/?{suffix}'

    def activities_url(self, **query):
        suffix = '&'.join(f'{key}={value}' for key, value in query.items())
        return f'/api/v1/matching/activities/?{suffix}'

    def assert_active(self, response, count=301):
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['ai']['status'], 'active')
        self.assertEqual(response.data['method'], 'hybrid_embeddings_v1')
        self.assertEqual(response.data['count'], count)
        self.assertIn('no-store', response['Cache-Control'])


@override_settings(MATCHING_AI_ENABLED=True, ACTIVITY_TIME_CHECKS_ENABLED=True,
                   MATCHING_AI_MIN_SIMILARITY=.35, MATCHING_AI_MAX_TEXTS=256)
class MatchingScaleAPITests(MatchingScaleFixture, APITestCase):
    def setUp(self):
        cache.clear()
        reset_embedding_state()

    def test_more_than_256_activities_rank_before_pagination_and_reuse_persisted_vectors(self):
        self.client.force_login(self.volunteer)
        with patch('apps.reports.matching.embed_texts', side_effect=self.synthetic_vectors) as inference:
            first = self.client.get(self.activities_url(page_size=1))
            self.assert_active(first)
            self.assertEqual(first.data['results'][0]['activity']['id'], str(self.activity.pk))
            sizes = [len(call.args[0]) for call in inference.call_args_list]
            self.assertGreater(sum(sizes), 256)
            self.assertTrue(all(0 < size <= 256 for size in sizes))
            sent = ' '.join(text for call in inference.call_args_list for text in call.args[0])
            self.assertNotIn('PRIVATE_', sent)
            self.assertNotIn('@example.invalid', sent)
            inference.reset_mock()
            second = self.client.get(self.activities_url(page_size=1))
            self.assert_active(second)
            self.assertEqual(second.data['results'], first.data['results'])
            inference.assert_not_called()
            reset_embedding_state()
            third = self.client.get(self.activities_url(page_size=1, page=2))
            self.assert_active(third)
            self.assertNotEqual(third.data['results'][0]['activity']['id'], str(self.activity.pk))
            inference.assert_not_called()
        self.assertFalse(Participation.objects.exists())
        self.assertFalse(Invitation.objects.exists())

    def test_more_than_256_profiles_rank_before_pagination_and_keep_authoritative_visibility(self):
        self.client.force_login(self.owner)
        # The source profile is not part of this organiser's candidate experiment.
        VolunteerProfile.objects.filter(pk=self.source.pk).update(matching_visible=False)
        with patch('apps.reports.matching.embed_texts', side_effect=self.synthetic_vectors) as inference:
            first = self.client.get(self.organizer_url(page_size=1))
            self.assert_active(first)
            self.assertEqual(first.data['results'][0]['volunteer']['id'], str(self.best_volunteer_id))
            sizes = [len(call.args[0]) for call in inference.call_args_list]
            self.assertEqual(sum(sizes), 302)
            self.assertTrue(all(0 < size <= 256 for size in sizes))
            inference.reset_mock()
            reset_embedding_state()
            second = self.client.get(self.organizer_url(page_size=1))
            self.assertEqual(second.data['results'], first.data['results'])
            inference.assert_not_called()
            VolunteerProfile.objects.filter(user_id=self.best_volunteer_id).update(matching_visible=False)
            third = self.client.get(self.organizer_url(page_size=100))
            self.assert_active(third, count=300)
            self.assertNotIn(str(self.best_volunteer_id), [item['volunteer']['id'] for item in third.data['results']])
            inference.assert_not_called()
            User.objects.filter(pk=self.best_volunteer_id).update(is_active=False)
            VolunteerProfile.objects.filter(user_id=self.best_volunteer_id).update(matching_visible=True)
            fourth = self.client.get(self.organizer_url(page_size=1))
            self.assert_active(fourth, count=300)
            inference.assert_not_called()
        for row in third.data['results']:
            self.assertEqual(set(row['volunteer']), {'id', 'full_name'})
            for field in ['email', 'phone', 'bio', 'embedding', 'vector', 'profile_text']:
                self.assertNotIn(field, row)

    def test_second_batch_failure_restores_rules_for_every_candidate(self):
        self.client.force_login(self.volunteer)
        calls = []

        def fail_second(texts):
            calls.append(texts)
            if len(calls) == 2:
                raise EmbeddingUnavailable('inference_failed')
            return self.synthetic_vectors(texts)

        with patch('apps.reports.matching.embed_texts', side_effect=fail_second):
            response = self.client.get(self.activities_url(page_size=100))
        self.assertEqual(len(calls), 2)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['ai']['status'], 'fallback')
        self.assertEqual(response.data['ai']['reason'], 'inference_failed')
        self.assertEqual(response.data['component_limits'], {'skills': 50, 'interests': 20, 'availability': 30})
        self.assertEqual(response.data['count'], 301)
        for row in response.data['results']:
            self.assertEqual(row['score'], 20)
            self.assertIsNone(row.get('semantic'))
            self.assertEqual(row['components'], {'skills': 0, 'interests': 20, 'availability': 0})
        # A subsequent successful request still uses a single scale for the list.
        with patch('apps.reports.matching.embed_texts', side_effect=self.synthetic_vectors):
            recovered = self.client.get(self.activities_url(page_size=100))
        self.assert_active(recovered)
        self.assertTrue(all(row['semantic'] is not None for row in recovered.data['results']))

    def test_warm_cache_does_not_bypass_ownership_or_publish_state(self):
        self.client.force_login(self.owner)
        with patch('apps.reports.matching.embed_texts', side_effect=self.synthetic_vectors) as inference:
            self.assert_active(self.client.get(self.organizer_url(page_size=1)))
            inference.reset_mock()
            self.client.force_login(self.volunteer)
            response = self.client.get(self.organizer_url(page_size=1))
            self.assertEqual(response.status_code, 403)
            self.client.force_login(self.owner)
            Activity.objects.filter(pk=self.activity.pk).update(status='draft')
            closed = self.client.get(self.organizer_url(page_size=1))
            self.assertEqual(closed.data['count'], 0)
            self.assertEqual(closed.data['ai']['status'], 'not_applicable')
            inference.assert_not_called()
        serialized = json.dumps(response.data)
        self.assertNotIn('PRIVATE_', serialized)
