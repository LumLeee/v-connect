"""Transactional invalidation only; model inference belongs to the worker."""
from django.db.models.signals import m2m_changed, post_save, pre_delete, pre_save
from django.dispatch import receiver

from apps.accounts.models import VolunteerProfile
from apps.activities.models import Activity
from apps.core.models import Skill

from .matching_cache import invalidate_sources


@receiver(pre_save, sender=VolunteerProfile, dispatch_uid='matching_profile_before_save')
@receiver(pre_save, sender=Activity, dispatch_uid='matching_activity_before_save')
def before_source_save(sender, instance, using, update_fields=None, raw=False, **kwargs):
    if raw:
        return
    relevant = {'interests'} if sender is VolunteerProfile else {'title', 'description'}
    instance._matching_content_changed = instance._state.adding
    if update_fields is not None and not relevant.intersection(update_fields):
        return
    if not instance._state.adding:
        previous = sender.objects.using(using).filter(pk=instance.pk).values(*relevant).first()
        instance._matching_content_changed = previous is None or any(
            previous[field] != getattr(instance, field) for field in relevant
        )


@receiver(post_save, sender=VolunteerProfile, dispatch_uid='matching_profile_saved')
@receiver(post_save, sender=Activity, dispatch_uid='matching_activity_saved')
def source_saved(sender, instance, using, raw=False, **kwargs):
    if not raw and getattr(instance, '_matching_content_changed', False):
        invalidate_sources('profile' if sender is VolunteerProfile else 'activity',
                           [instance.pk], using=using)


@receiver(m2m_changed, sender=VolunteerProfile.skills.through, dispatch_uid='matching_profile_skills')
@receiver(m2m_changed, sender=Activity.required_skills.through, dispatch_uid='matching_activity_skills')
def skills_changed(sender, instance, action, reverse, pk_set, using, **kwargs):
    kind = 'profile' if sender is VolunteerProfile.skills.through else 'activity'
    if action not in ('post_add', 'post_remove', 'pre_clear'):
        return
    if reverse:
        relation = instance.volunteer_profiles if kind == 'profile' else instance.activities
        ids = relation.using(using).values_list('pk', flat=True) if action == 'pre_clear' else pk_set
    else:
        ids = [instance.pk]
    invalidate_sources(kind, ids or [], using=using)


def _invalidate_skill(instance, using):
    invalidate_sources('profile', instance.volunteer_profiles.using(using).values_list('pk', flat=True), using=using)
    invalidate_sources('activity', instance.activities.using(using).values_list('pk', flat=True), using=using)


@receiver(pre_save, sender=Skill, dispatch_uid='matching_skill_before_save')
def before_skill_save(sender, instance, using, update_fields=None, raw=False, **kwargs):
    instance._matching_name_changed = False
    if raw or instance._state.adding or (update_fields is not None and 'name' not in update_fields):
        return
    previous = sender.objects.using(using).filter(pk=instance.pk).values_list('name', flat=True).first()
    instance._matching_name_changed = previous != instance.name


@receiver(post_save, sender=Skill, dispatch_uid='matching_skill_saved')
def skill_saved(sender, instance, using, raw=False, **kwargs):
    if not raw and getattr(instance, '_matching_name_changed', False):
        _invalidate_skill(instance, using)


@receiver(pre_delete, sender=Skill, dispatch_uid='matching_skill_deleted')
def skill_deleted(sender, instance, using, **kwargs):
    _invalidate_skill(instance, using)
