from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Barrier
from unittest.mock import patch

from django.core import signing
from django.core.cache import cache
from django.db import connections
from django.test import TransactionTestCase, override_settings
from rest_framework.test import APITestCase

from apps.accounts.models import User, VolunteerProfile
from apps.activities.models import Activity
from apps.notifications.models import Notification
from apps.reports.models import AuditEvent
from .. import invitations, services
from ..models import Invitation, Participation
from ..schedule_conflicts import ScheduleConflict, TOKEN_SALT
from .test_api import fixtures


def another_activity(activity, **overrides):
    values = dict(organizer=activity.organizer, title='Hoạt động riêng khác', description='Không được lộ',
                  address='Địa điểm riêng', starts_at=activity.starts_at, ends_at=activity.ends_at,
                  capacity=10, status='published', published_at=activity.published_at)
    values.update(overrides)
    return Activity.objects.create(**values)


def approved(activity, volunteer):
    return Participation.objects.create(activity=activity, volunteer=volunteer, status='approved',
                                        registered_starts_at=activity.starts_at,
                                        registered_ends_at=activity.ends_at, registered_address=activity.address)


@override_settings(ACTIVITY_TIME_CHECKS_ENABLED=True)
class ScheduleConflictTests(APITestCase):
    def setUp(self):
        cache.clear()
        self.owner, self.one, self.two, self.activity = fixtures()
        self.other_owner = User.objects.create_user('private.org@example.invalid', role='organizer', full_name='Tổ chức riêng')
        self.other = another_activity(self.activity, organizer=self.other_owner)
        approved(self.other, self.one)
        self.entry = services.register(self.activity.pk, self.one)
        self.url = f'/api/v1/organizer/activities/{self.activity.pk}/applicants/{self.entry.pk}/review/'
        self.client.force_login(self.owner)

    def review(self, **extra):
        return self.client.post(self.url, {'status': 'approved', **extra}, format='json')

    def test_warning_requires_acknowledgement_and_does_not_leak_other_activity(self):
        notifications = Notification.objects.count()
        response = self.review()
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.data['error']['code'], 'schedule_conflict')
        details = response.data['error']['details']
        self.assertEqual(details['conflict_count'], 1)
        self.entry.refresh_from_db()
        self.assertEqual(self.entry.status, 'pending')
        self.assertEqual(Notification.objects.count(), notifications)
        self.assertFalse(AuditEvent.objects.filter(action='review_approved').exists())
        for private in [self.other.title, self.other.address, str(self.other.pk), str(self.other_owner.pk),
                        self.other_owner.email, str(self.one.pk)]:
            self.assertNotIn(private, str(response.data))
        self.assertEqual(len(signing.loads(details['confirmation_token'], salt=TOKEN_SALT)), 64)
        result = self.review(schedule_confirmation=details['confirmation_token'])
        self.assertEqual(result.status_code, 200)
        self.entry.refresh_from_db()
        self.assertEqual(self.entry.status, 'approved')
        after = AuditEvent.objects.get(action='review_approved').after
        self.assertTrue(after['schedule_conflict_acknowledged'])
        self.assertEqual(after['schedule_conflict_count'], 1)
        self.assertNotIn('confirmation_token', str(after))

    def test_stale_forged_and_expired_tokens_warn_again(self):
        token = self.review().data['error']['details']['confirmation_token']
        for invalid in ['yes', token + 'x']:
            self.assertEqual(self.review(schedule_confirmation=invalid).status_code, 409)
        with patch('django.core.signing.time.time', return_value=9999999999):
            self.assertEqual(self.review(schedule_confirmation=token).status_code, 409)
        self.other.ends_at += timedelta(minutes=1)
        self.other.save(update_fields=['ends_at'])
        response = self.review(schedule_confirmation=token)
        self.assertEqual(response.status_code, 409)
        token = response.data['error']['details']['confirmation_token']
        self.activity.starts_at += timedelta(minutes=1)
        self.activity.save(update_fields=['starts_at'])
        self.assertEqual(self.review(schedule_confirmation=token).status_code, 409)

    def test_new_conflict_requires_fresh_acknowledgement(self):
        token = self.review().data['error']['details']['confirmation_token']
        approved(another_activity(self.activity), self.one)
        response = self.review(schedule_confirmation=token)
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.data['error']['details']['conflict_count'], 2)

    def test_no_warning_for_adjacent_or_nonactive_commitments(self):
        for status in ['pending', 'rejected', 'cancelled']:
            Participation.objects.filter(activity=self.other).update(status=status)
            self.assertEqual(services.review(self.activity.pk, self.entry.pk, self.owner, 'approved').status, 'approved')
            Participation.objects.filter(pk=self.entry.pk).update(status='pending')
        Participation.objects.filter(activity=self.other).update(status='approved')
        for status in ['draft', 'completed', 'cancelled']:
            Activity.objects.filter(pk=self.other.pk).update(status=status)
            self.assertEqual(services.review(self.activity.pk, self.entry.pk, self.owner, 'approved').status, 'approved')
            Participation.objects.filter(pk=self.entry.pk).update(status='pending')
        Activity.objects.filter(pk=self.other.pk).update(status='published', starts_at=self.activity.ends_at,
                                                         ends_at=self.activity.ends_at + timedelta(hours=1))
        self.assertEqual(self.review().status_code, 200)

    def test_demo_mode_keeps_advisory_warning_and_rejection_needs_no_acknowledgement(self):
        with override_settings(ACTIVITY_TIME_CHECKS_ENABLED=False):
            response = self.review()
            self.assertEqual(response.status_code, 409)
            self.assertEqual(self.review(schedule_confirmation=response.data['error']['details']['confirmation_token']).status_code, 200)
        Participation.objects.filter(pk=self.entry.pk).update(status='pending')
        self.assertEqual(self.client.post(self.url, {'status': 'rejected'}, format='json').status_code, 200)

    def test_acknowledgement_does_not_bypass_permissions_capacity_or_deadline(self):
        token = self.review().data['error']['details']['confirmation_token']
        self.client.force_login(self.other_owner)
        self.assertEqual(self.review(schedule_confirmation=token).status_code, 404)
        self.client.force_login(self.two)
        self.assertEqual(self.review(schedule_confirmation=token).status_code, 403)
        self.client.force_login(self.owner)
        approved(self.activity, self.two)
        self.assertEqual(self.review(schedule_confirmation=token).status_code, 400)
        Participation.objects.filter(activity=self.activity, volunteer=self.two).delete()
        with patch('apps.participations.services.timezone.now', return_value=self.activity.starts_at):
            self.assertEqual(self.review(schedule_confirmation=token).status_code, 400)

    def test_invitation_warns_then_accepts_and_replay_is_idempotent(self):
        VolunteerProfile.objects.create(user=self.one, matching_visible=True)
        invitation = invitations.send(self.activity.pk, self.owner, self.one.pk)[0]
        self.client.force_login(self.one)
        url = f'/api/v1/invitations/{invitation.pk}/respond/'
        response = self.client.post(url, {'status': 'accepted'}, format='json')
        self.assertEqual(response.status_code, 409)
        invitation.refresh_from_db()
        self.assertEqual(invitation.status, 'pending')
        self.entry.refresh_from_db()
        self.assertEqual(self.entry.status, 'pending')
        token = response.data['error']['details']['confirmation_token']
        # A token for a review decision cannot authorize an invitation acceptance.
        self.client.force_login(self.owner)
        review_token = self.review().data['error']['details']['confirmation_token']
        self.client.force_login(self.one)
        self.assertEqual(self.client.post(url, {'status': 'accepted', 'schedule_confirmation': review_token}, format='json').status_code, 409)
        self.assertEqual(self.client.post(url, {'status': 'accepted', 'schedule_confirmation': token}, format='json').status_code, 200)
        self.assertEqual(self.client.post(url, {'status': 'accepted'}, format='json').status_code, 200)
        self.assertEqual(AuditEvent.objects.filter(action='invitation_accepted').count(), 1)
        self.assertTrue(AuditEvent.objects.get(action='review_approved').after['schedule_conflict_acknowledged'])

    def test_invitation_decline_does_not_warn_or_create_registration(self):
        VolunteerProfile.objects.create(user=self.one, matching_visible=True)
        invitation = invitations.send(self.activity.pk, self.owner, self.one.pk)[0]
        invitations.respond(invitation.pk, self.one, 'declined')
        self.entry.refresh_from_db()
        self.assertEqual(self.entry.status, 'pending')
        self.assertFalse(AuditEvent.objects.filter(action='review_approved').exists())


@override_settings(ACTIVITY_TIME_CHECKS_ENABLED=True)
class ConcurrentScheduleConflictTests(TransactionTestCase):
    def test_parallel_review_and_acceptance_warn_before_second_commitment(self):
        owner, volunteer, _, activity = fixtures()
        other = another_activity(activity)
        pending = services.register(activity.pk, volunteer)
        VolunteerProfile.objects.create(user=volunteer, matching_visible=True)
        invitation = invitations.send(other.pk, owner, volunteer.pk)[0]
        barrier = Barrier(2)

        def decide(kind):
            connections.close_all()
            try:
                barrier.wait(timeout=10)
                try:
                    if kind == 'review':
                        services.review(activity.pk, pending.pk, owner, 'approved')
                    else:
                        invitations.respond(invitation.pk, volunteer, 'accepted')
                    return 'approved'
                except ScheduleConflict:
                    return 'warning'
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(decide, ['review', 'invitation']))
        self.assertCountEqual(results, ['approved', 'warning'])
        self.assertEqual(Participation.objects.filter(volunteer=volunteer, status='approved').count(), 1)
