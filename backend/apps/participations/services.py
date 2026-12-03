from django.db import transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from apps.activities.models import Activity
from apps.accounts.models import User
from apps.activities.time_policy import registration_open, attendance_open
from apps.reports.models import AuditEvent
from apps.notifications.services import notify
from .models import Attendance, Participation
from .schedule_conflicts import acknowledge_schedule_conflicts


def require_open(activity):
    if not registration_open(activity):
        raise ValidationError('Hoạt động không còn mở đăng ký, hủy đăng ký hoặc xét duyệt.')


def require_space(activity):
    if activity.participations.filter(status='approved').count() >= activity.capacity:
        raise ValidationError('Hoạt động đã đủ số lượng người được duyệt.')


@transaction.atomic
def register(activity_id, volunteer):
    # All mutations lock the activity first, including capacity edits/cancellation.
    activity = get_object_or_404(Activity.objects.select_for_update(), pk=activity_id, published_at__isnull=False)
    require_open(activity)
    if not activity.organizer.is_active:
        raise ValidationError('Nhà tổ chức không còn hoạt động; hiện không thể đăng ký tham gia.')
    entry = Participation.objects.filter(activity=activity, volunteer=volunteer).first()
    if entry and not (entry.status == 'cancelled' and entry.cancellation_reason == 'volunteer'):
        raise ValidationError('Bạn đã đăng ký hoặc bị từ chối; không thể gửi thêm đơn cho hoạt động này.')
    require_space(activity)
    if entry is None:
        entry = Participation(activity=activity, volunteer=volunteer)
    entry.status = 'pending'
    entry.cancellation_reason = ''
    entry.reviewed_by = None
    entry.reviewed_at = None
    entry.registered_at = timezone.now()
    entry.registered_starts_at = activity.starts_at
    entry.registered_ends_at = activity.ends_at
    entry.registered_address = activity.address
    entry.save()
    notify(activity.organizer, 'registration', 'Có đơn đăng ký mới',
           f'{volunteer.full_name} đăng ký tham gia “{activity.title}”.', activity,
           href=f'/nha-to-chuc/hoat-dong/{activity.pk}/dang-ky')
    return entry


@transaction.atomic
def cancel(activity_id, volunteer):
    activity = get_object_or_404(Activity.objects.select_for_update(), pk=activity_id, published_at__isnull=False)
    require_open(activity)
    entry = get_object_or_404(Participation, activity=activity, volunteer=volunteer)
    if entry.status not in ['pending', 'approved']:
        raise ValidationError('Chỉ hủy được đơn chờ duyệt hoặc đã được duyệt.')
    entry.status = 'cancelled'
    entry.cancellation_reason = 'volunteer'
    entry.save(update_fields=['status', 'cancellation_reason', 'updated_at'])
    notify(activity.organizer, 'registration_cancelled', 'Tình nguyện viên hủy đăng ký',
           f'{volunteer.full_name} đã hủy đăng ký “{activity.title}”.', activity,
           href=f'/nha-to-chuc/hoat-dong/{activity.pk}/dang-ky')
    return entry


@transaction.atomic
def review(activity_id, entry_id, organizer, target, schedule_confirmation=''):
    activity = get_object_or_404(Activity.objects.select_for_update(), pk=activity_id, organizer=organizer)
    require_open(activity)
    entry = get_object_or_404(Participation.objects.select_related('volunteer'), pk=entry_id, activity=activity)
    if target not in ['approved', 'rejected'] or entry.status != 'pending':
        raise ValidationError('Chỉ xét duyệt đơn đang chờ duyệt.')
    if target == 'approved':
        # Serialize commitments across different activities for this volunteer.
        entry.volunteer = User.objects.select_for_update().get(pk=entry.volunteer_id)
        if not entry.volunteer.is_active or entry.volunteer.role != 'volunteer':
            raise ValidationError('Tài khoản tình nguyện viên không còn khả dụng.')
        require_space(activity)
        conflict_count = acknowledge_schedule_conflicts(
            activity, entry.volunteer, f'review:{entry.pk}', schedule_confirmation)
    entry.status = target
    entry.reviewed_by = organizer
    entry.reviewed_at = timezone.now()
    entry.save(update_fields=['status', 'reviewed_by', 'reviewed_at', 'updated_at'])
    AuditEvent.objects.create(actor=organizer, subject=entry.volunteer, activity=activity, object_id=entry.pk,
                              action='review_approved' if target == 'approved' else 'review_rejected',
                              before={'status': 'pending'}, after={'status': target, **(
                                  {'schedule_conflict_acknowledged': True, 'schedule_conflict_count': conflict_count}
                                  if target == 'approved' and conflict_count else {})})
    notify(entry.volunteer, 'review_' + target, 'Kết quả xét duyệt đăng ký',
           f'Đơn đăng ký “{activity.title}” đã được duyệt.' if target == 'approved'
           else f'Đơn đăng ký “{activity.title}” đã bị từ chối.', activity)
    return entry


@transaction.atomic
def confirm_attendance(activity_id, entry_id, organizer):
    # Share the activity lock with cancellation and participation mutations.
    activity = get_object_or_404(Activity.objects.select_for_update(), pk=activity_id, organizer=organizer)
    entry = get_object_or_404(Participation, pk=entry_id, activity=activity)
    now = timezone.now()
    if not attendance_open(activity, now):
        raise ValidationError('Chỉ điểm danh từ giờ bắt đầu đến giờ kết thúc khi hoạt động còn công khai.')
    if entry.status != 'approved':
        raise ValidationError('Chỉ điểm danh người đã được duyệt và chưa hủy đăng ký.')
    return record_attendance(activity, entry, organizer, 'manual')


def record_attendance(activity, entry, actor, method):
    # Call only while holding the activity lock in an atomic transaction.
    # Manual and self check-in share this path and keep the first evidence.
    attendance, created = Attendance.objects.get_or_create(participation=entry, defaults={'confirmed_by': actor, 'method': method})
    if created:
        notify(entry.volunteer, 'attendance', 'Đã xác nhận điểm danh',
               f'Bạn đã được xác nhận có mặt tại “{activity.title}”.', activity,
               href='/tinh-nguyen-vien/lich-su')
        AuditEvent.objects.create(actor=actor, subject=entry.volunteer, activity=activity,
                                  object_id=attendance.pk, action='attendance_confirmed',
                                  before={'attended': False}, after={'attended': True, 'method': method})
    return attendance, created
