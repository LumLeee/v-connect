"""Versioned matching inputs; exclude identity, contact details and biography."""
from django.conf import settings

PREPROCESSING_VERSION = 'matching_text_v1'


def profile_text(profile):
    if not profile:
        return ''
    skills = sorted((skill.name for skill in profile.skills.all()), key=str.casefold)
    interests = [item.strip() for item in profile.interests if item.strip()]
    return '; '.join([*skills, *interests])[:settings.MATCHING_AI_MAX_TEXT_CHARS]


def activity_text(activity):
    skills = sorted((skill.name for skill in activity.required_skills.all()), key=str.casefold)
    return '; '.join([activity.title, *skills, activity.description])[:settings.MATCHING_AI_MAX_TEXT_CHARS]
