"""Private, disposable derived data; never exposed by a serializer."""
from django.db import models


class MatchingEmbedding(models.Model):
    profile = models.OneToOneField(
        'accounts.VolunteerProfile', on_delete=models.CASCADE,
        null=True, blank=True, related_name='matching_embedding',
    )
    activity = models.OneToOneField(
        'activities.Activity', on_delete=models.CASCADE,
        null=True, blank=True, related_name='matching_embedding',
    )
    fingerprint = models.CharField(max_length=64, blank=True)
    vector = models.JSONField(default=list)
    dirty = models.BooleanField(default=True, db_index=True)
    generation = models.PositiveBigIntegerField(default=1)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [models.CheckConstraint(
            condition=(models.Q(profile__isnull=False, activity__isnull=True)
                       | models.Q(profile__isnull=True, activity__isnull=False)),
            name='matching_embedding_one_source',
        )]
