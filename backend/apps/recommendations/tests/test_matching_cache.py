import io
from datetime import timedelta
from unittest.mock import Mock, patch

from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import IntegrityError, transaction
from django.test import SimpleTestCase, TestCase, override_settings
from django.utils import timezone

from apps.accounts.models import AvailabilitySlot, User, VolunteerProfile
from apps.activities.models import Activity
from apps.core.models import Skill
from apps.recommendations import embeddings, matching_cache as service
from apps.recommendations.content import activity_text, profile_text
from apps.recommendations.models import MatchingEmbedding


def vector():
    return [3, 4, *([0] * 382)]


SETTINGS = dict(MATCHING_AI_ENABLED=True, MATCHING_AI_MODEL=embeddings.MODEL_NAME,
                MATCHING_AI_MAX_TEXTS=2, MATCHING_AI_MAX_TEXT_CHARS=2000,
                MATCHING_AI_REQUEST_TIMEOUT=20)


@override_settings(**SETTINGS)
class UnsavedSourcesTests(SimpleTestCase):
    def test_unsaved_sources_batch_deduplicate_and_preserve_order_without_database(self):
        encode = Mock(side_effect=lambda texts: [vector() for _ in texts])
        sources = [service.Source('profile', None, text) for text in ['a', 'b', 'a', 'c', 'd', 'e']]
        result = service.vectors_for_sources(sources, embedder=encode)
        self.assertEqual([call.args[0] for call in encode.call_args_list], [['a', 'b'], ['c', 'd'], ['e']])
        self.assertEqual(len(result), 6)
        self.assertEqual(result[0][:2], [.6, .8])
        result[0][0] = -1
        self.assertEqual(result[2][0], .6)

    def test_second_invalid_batch_does_not_return_partial_vectors(self):
        encode = Mock(side_effect=[[vector(), vector()], [[float('nan')] * 384]])
        with self.assertRaises(embeddings.EmbeddingUnavailable) as caught:
            service.vectors_for_sources([service.Source('profile', None, text) for text in ['a', 'b', 'c']],
                                        embedder=encode)
        self.assertEqual(caught.exception.reason, 'invalid_vectors')

    def test_soft_budget_stops_before_second_batch(self):
        encode = Mock(side_effect=lambda texts: [vector() for _ in texts])
        with patch.object(service.time, 'monotonic', side_effect=[0, 0, 0, 21]):
            with self.assertRaises(embeddings.EmbeddingUnavailable) as caught:
                service.vectors_for_sources([service.Source('profile', None, text) for text in ['a', 'b', 'c']],
                                            embedder=encode)
        self.assertEqual(caught.exception.reason, 'timeout')
        self.assertEqual(encode.call_count, 1)

    def test_configuration_is_checked_even_when_empty_or_unsaved(self):
        for changed in [dict(MATCHING_AI_REQUEST_TIMEOUT=float('nan')),
                        dict(MATCHING_AI_REQUEST_TIMEOUT=0), dict(MATCHING_AI_ENABLED=False)]:
            with self.subTest(changed=changed), override_settings(**changed):
                with self.assertRaises(embeddings.EmbeddingUnavailable):
                    service.vectors_for_sources([], embedder=Mock())


@override_settings(**SETTINGS)
class MatchingCacheTests(TestCase):
    def setUp(self):
        self.volunteer = User.objects.create(email='cache-volunteer@example.com', full_name='Volunteer')
        self.profile = VolunteerProfile.objects.create(user=self.volunteer, interests=['Helping children'])
        self.organizer = User.objects.create(email='cache-organizer@example.com', full_name='Organizer', role='organizer')
        now = timezone.now() + timedelta(days=2)
        self.activity = Activity.objects.create(organizer=self.organizer, title='Community kitchen',
            description='Prepare lunch together', address='Somewhere', starts_at=now,
            ends_at=now + timedelta(hours=2), capacity=10)
        self.encode = Mock(side_effect=lambda texts: [vector() for _ in texts])

    def sources(self):
        self.profile.refresh_from_db()
        self.activity.refresh_from_db()
        return [service.Source('profile', self.profile.pk, profile_text(self.profile)),
                service.Source('activity', self.activity.pk, activity_text(self.activity))]

    def warm(self):
        service.vectors_for_sources(self.sources(), embedder=self.encode)

    def row(self, kind='profile'):
        return MatchingEmbedding.objects.get(**{kind: self.profile if kind == 'profile' else self.activity})

    def test_reuses_durable_vectors_with_no_model_files_and_no_raw_text_storage(self):
        self.warm()
        no_inference = Mock(side_effect=AssertionError('must not infer'))
        with override_settings(MATCHING_AI_MODEL_DIR='missing-local-model'):
            output = service.vectors_for_sources(self.sources(), embedder=no_inference)
        no_inference.assert_not_called()
        self.assertEqual(output[0][:2], [.6, .8])
        self.assertFalse(self.row().dirty)
        self.assertNotIn('Helping children', str(self.row().__dict__))

    def test_deduplicates_same_source_and_content_across_distinct_sources(self):
        source = self.sources()[0]
        # A second source with identical text uses the first source's ready vector.
        service.vectors_for_sources([source, source], embedder=self.encode)
        self.assertEqual(self.encode.call_count, 1)
        other_user = User.objects.create(email='cache-other@example.com', full_name='Other')
        other = VolunteerProfile.objects.create(user=other_user, interests=self.profile.interests)
        no_inference = Mock(side_effect=AssertionError('duplicate inference'))
        service.vectors_for_sources([source, service.Source('profile', other.pk, profile_text(other))],
                                    embedder=no_inference)
        no_inference.assert_not_called()
        self.assertFalse(MatchingEmbedding.objects.get(profile=other).dirty)

    def test_save_marks_only_changed_content_and_keeps_identity_and_availability_out(self):
        self.warm()
        generation = self.row().generation
        self.profile.matching_visible = True
        self.profile.save(update_fields=['matching_visible'])
        self.volunteer.full_name = 'Changed identity'
        self.volunteer.save(update_fields=['full_name'])
        AvailabilitySlot.objects.create(profile=self.profile, weekday=1, starts_at='08:00', ends_at='10:00')
        self.assertEqual(self.row().generation, generation)
        self.assertFalse(self.row().dirty)
        self.profile.interests = ['Support elderly people']
        self.profile.save(update_fields=['interests'])
        self.assertTrue(self.row().dirty)
        self.assertGreater(self.row().generation, generation)
        self.assertFalse(self.row('activity').dirty)
        service.vectors_for_sources(self.sources(), embedder=self.encode)
        self.assertFalse(self.row().dirty)
        self.assertEqual(self.encode.call_args.args[0], ['Support elderly people'])

    def test_activity_noncontent_edits_do_not_invalidate_but_title_does(self):
        self.warm()
        generation = self.row('activity').generation
        self.activity.address = 'Different place'
        self.activity.save(update_fields=['address'])
        self.assertEqual(self.row('activity').generation, generation)
        self.activity.title = 'New title'
        self.activity.save(update_fields=['title'])
        self.assertTrue(self.row('activity').dirty)

    def test_removing_all_profile_content_clears_old_derived_data(self):
        self.warm()
        self.profile.interests = []
        self.profile.save(update_fields=['interests'])
        self.assertTrue(self.row().dirty)
        self.assertEqual(self.row().vector, [])
        self.assertEqual(self.row().fingerprint, '')
        self.assertNotIn(self.profile.pk, [source.pk for source in service.pending_sources(512)
                                          if source.kind == 'profile'])

    def test_transaction_rollback_restores_content_and_pending_state(self):
        self.warm()
        original = self.row().generation
        try:
            with transaction.atomic():
                self.profile.interests = ['Temporary edit']
                self.profile.save(update_fields=['interests'])
                self.assertTrue(self.row().dirty)
                raise ValueError('rollback')
        except ValueError:
            pass
        self.profile.refresh_from_db()
        self.assertEqual(self.profile.interests, ['Helping children'])
        self.assertFalse(self.row().dirty)
        self.assertEqual(self.row().generation, original)

    def test_profile_skill_forward_and_reverse_add_remove_clear_invalidate(self):
        skill = Skill.objects.create(slug='cache-profile', name='Teaching')
        actions = [lambda: self.profile.skills.add(skill),
                   lambda: skill.volunteer_profiles.remove(self.profile),
                   lambda: skill.volunteer_profiles.add(self.profile),
                   lambda: skill.volunteer_profiles.clear(),
                   lambda: self.profile.skills.add(skill), lambda: self.profile.skills.clear()]
        for action in actions:
            self.warm()
            action()
            self.assertTrue(self.row().dirty)

    def test_activity_skill_forward_reverse_and_rename_delete_invalidate(self):
        skill = Skill.objects.create(slug='cache-activity', name='Cooking')
        self.profile.skills.add(skill)
        actions = [lambda: self.activity.required_skills.add(skill),
                   lambda: skill.activities.remove(self.activity),
                   lambda: skill.activities.add(self.activity), lambda: skill.activities.clear(),
                   lambda: self.activity.required_skills.add(skill), lambda: self.activity.required_skills.clear()]
        for action in actions:
            self.warm()
            action()
            self.assertTrue(self.row('activity').dirty)
        self.activity.required_skills.add(skill)
        self.warm()
        skill.name = 'Food preparation'
        skill.save(update_fields=['name'])
        self.assertTrue(self.row().dirty)
        self.assertTrue(self.row('activity').dirty)
        self.warm()
        skill.delete()
        self.assertTrue(self.row().dirty)
        self.assertTrue(self.row('activity').dirty)

    def test_bulk_updates_and_stale_input_are_detected_before_warm_cache_return(self):
        self.warm()
        stale_sources = self.sources()
        VolunteerProfile.objects.filter(pk=self.profile.pk).update(interests=['Changed without signals'])
        with self.assertRaises(embeddings.EmbeddingUnavailable) as caught:
            service.vectors_for_sources(stale_sources, embedder=self.encode)
        self.assertEqual(caught.exception.reason, 'source_changed')
        self.assertTrue(self.row().dirty)
        service.vectors_for_sources(self.sources(), embedder=self.encode)
        self.assertEqual(self.encode.call_args.args[0], ['Changed without signals'])

    def test_inference_race_never_publishes_old_vector_after_source_change(self):
        source = self.sources()[0]
        def mutate_during_inference(texts):
            VolunteerProfile.objects.filter(pk=self.profile.pk).update(interests=['New during inference'])
            return [vector() for _ in texts]
        with self.assertRaises(embeddings.EmbeddingUnavailable) as caught:
            service.vectors_for_sources([source], embedder=mutate_during_inference)
        self.assertEqual(caught.exception.reason, 'source_changed')
        self.assertTrue(self.row().dirty)
        self.assertEqual(self.row().vector, [])
        service.vectors_for_sources(self.sources(), embedder=self.encode)
        self.assertFalse(self.row().dirty)

    def test_generation_race_blocks_old_job_even_if_content_changes_back(self):
        source = self.sources()[0]
        def invalidate_without_final_content_change(texts):
            service.invalidate_sources('profile', [self.profile.pk])
            return [vector() for _ in texts]
        with self.assertRaises(embeddings.EmbeddingUnavailable) as caught:
            service.vectors_for_sources([source], embedder=invalidate_without_final_content_change)
        self.assertEqual(caught.exception.reason, 'source_changed')
        self.assertTrue(self.row().dirty)
        self.assertEqual(self.row().vector, [])

    def test_invalid_cached_vector_and_preprocessing_change_recompute(self):
        self.warm()
        MatchingEmbedding.objects.filter(profile=self.profile).update(vector=[0] * 384)
        service.vectors_for_sources(self.sources(), embedder=self.encode)
        self.assertEqual(self.encode.call_args.args[0], ['Helping children'])
        with patch.object(service, 'PREPROCESSING_VERSION', 'test_new_preprocessing'):
            service.vectors_for_sources(self.sources(), embedder=self.encode)
        self.assertEqual(len(self.encode.call_args.args[0]), 2)

    def test_failed_later_batch_preserves_prior_complete_vectors_only(self):
        with override_settings(MATCHING_AI_MAX_TEXTS=1):
            encode = Mock(side_effect=[[vector()], embeddings.EmbeddingUnavailable('timeout')])
            with self.assertRaises(embeddings.EmbeddingUnavailable):
                service.vectors_for_sources(self.sources(), embedder=encode)
        self.assertFalse(self.row().dirty)
        self.assertTrue(self.row('activity').dirty)
        self.assertEqual(self.row('activity').vector, [])
        self.encode.reset_mock()
        service.vectors_for_sources(self.sources(), embedder=self.encode)
        self.assertEqual(self.encode.call_count, 1)
        self.assertEqual(self.encode.call_args.args[0], [activity_text(self.activity)])

    def test_exactly_one_source_constraint_and_cascade_delete(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            MatchingEmbedding.objects.create()
        with self.assertRaises(IntegrityError), transaction.atomic():
            MatchingEmbedding.objects.create(profile=self.profile, activity=self.activity)
        self.warm()
        self.profile.delete()
        self.assertEqual(MatchingEmbedding.objects.count(), 1)
        self.activity.delete()
        self.assertEqual(MatchingEmbedding.objects.count(), 0)

    def test_worker_backfills_missing_rows_then_updates_bulk_changes_and_limits(self):
        MatchingEmbedding.objects.all().delete()
        with patch.object(embeddings, 'embed_texts', self.encode):
            call_command('precompute_matching_embeddings', limit=1, batch_size=1, stdout=io.StringIO())
            self.assertEqual(MatchingEmbedding.objects.filter(dirty=False).count(), 1)
            call_command('precompute_matching_embeddings', stdout=io.StringIO())
            self.assertEqual(MatchingEmbedding.objects.filter(dirty=False).count(), 2)
            self.encode.reset_mock()
            call_command('precompute_matching_embeddings', stdout=io.StringIO())
            self.encode.assert_not_called()
            Activity.objects.filter(pk=self.activity.pk).update(description='Bulk updated description')
            call_command('precompute_matching_embeddings', stdout=io.StringIO())
            self.assertEqual(self.encode.call_count, 1)

    def test_worker_invalid_options_and_failed_batch_remain_pending(self):
        for options in [dict(batch_size=0), dict(batch_size=3), dict(limit=0), dict(interval=float('inf'))]:
            with self.subTest(options=options), self.assertRaises(CommandError):
                call_command('precompute_matching_embeddings', **options)
        output = io.StringIO()
        with patch.object(embeddings, 'embed_texts', side_effect=embeddings.EmbeddingUnavailable('model_missing')):
            call_command('precompute_matching_embeddings', stdout=output, stderr=output)
        self.assertIn('model_missing', output.getvalue())
        self.assertFalse(MatchingEmbedding.objects.filter(dirty=False).exists())

    def test_worker_loop_rechecks_sources_and_stops_cleanly(self):
        output = io.StringIO()
        with patch.object(embeddings, 'embed_texts', self.encode), patch(
            'apps.recommendations.management.commands.precompute_matching_embeddings.time.sleep',
            side_effect=KeyboardInterrupt,
        ) as sleep:
            call_command('precompute_matching_embeddings', loop=True, interval=30, stdout=output)
        sleep.assert_called_once_with(30)
        self.assertIn('worker stopped', output.getvalue())
