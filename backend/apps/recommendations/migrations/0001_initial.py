import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    initial = True
    dependencies = [
        ('accounts', '0006_volunteerprofile_matching_visible'),
        ('activities', '0003_activitymilestone'),
    ]
    operations = [migrations.CreateModel(
        name='MatchingEmbedding',
        fields=[
            ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
            ('fingerprint', models.CharField(blank=True, max_length=64)),
            ('vector', models.JSONField(default=list)),
            ('dirty', models.BooleanField(db_index=True, default=True)),
            ('generation', models.PositiveBigIntegerField(default=1)),
            ('updated_at', models.DateTimeField(auto_now=True)),
            ('activity', models.OneToOneField(blank=True, null=True, on_delete=django.db.models.deletion.CASCADE,
                                            related_name='matching_embedding', to='activities.activity')),
            ('profile', models.OneToOneField(blank=True, null=True, on_delete=django.db.models.deletion.CASCADE,
                                           related_name='matching_embedding', to='accounts.volunteerprofile')),
        ],
        options={'constraints': [models.CheckConstraint(
            condition=(models.Q(profile__isnull=False, activity__isnull=True)
                       | models.Q(profile__isnull=True, activity__isnull=False)),
            name='matching_embedding_one_source',
        )]},
    )]
