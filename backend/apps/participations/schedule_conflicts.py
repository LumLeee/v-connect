"""Require an explicit, short-lived acknowledgement of an overlapping commitment."""

import hashlib
import json

from django.core import signing
from rest_framework.exceptions import APIException

from .models import Participation


TOKEN_SALT = 'participations.schedule-conflict.v1'
TOKEN_MAX_AGE = 600


class ScheduleConflict(APIException):
    status_code = 409
    default_code = 'schedule_conflict'

    def __init__(self, count, fingerprint):
        # Only a count and an opaque digest leave the server. Another organizer's
        # activity title, ID, schedule and participants remain private.
        self.detail = {
            'message': 'Đã có lịch tham gia được duyệt trùng thời gian. Hãy kiểm tra trước khi tiếp tục.',
            'conflict_count': count,
            'confirmation_token': signing.dumps(fingerprint, salt=TOKEN_SALT),
        }


def acknowledge_schedule_conflicts(activity, volunteer, context, token=''):
    """Call under the activity lock, then the volunteer row lock.

    Both approval paths use the same volunteer lock so parallel decisions cannot
    each overlook the other. Other activity rows are deliberately not locked,
    avoiding opposite activity/volunteer lock order across these two paths.
    """
    conflicts = list(Participation.objects.filter(
        volunteer=volunteer, status='approved', activity__status='published',
        activity__published_at__isnull=False,
        activity__starts_at__lt=activity.ends_at,
        activity__ends_at__gt=activity.starts_at,
    ).exclude(activity=activity).order_by('activity_id').values_list(
        'activity_id', 'activity__starts_at', 'activity__ends_at',
    ))
    if not conflicts:
        return 0
    snapshot = [context, str(volunteer.pk), str(activity.pk), activity.starts_at.isoformat(),
                activity.ends_at.isoformat(),
                [[str(pk), start.isoformat(), end.isoformat()] for pk, start, end in conflicts]]
    fingerprint = hashlib.sha256(json.dumps(snapshot).encode()).hexdigest()
    if token:
        try:
            acknowledged = signing.loads(token, salt=TOKEN_SALT, max_age=TOKEN_MAX_AGE)
        except signing.BadSignature:
            acknowledged = None
        if acknowledged == fingerprint:
            return len(conflicts)
    raise ScheduleConflict(len(conflicts), fingerprint)
