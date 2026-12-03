from django.utils.decorators import method_decorator
from django.views.decorators.cache import never_cache
from rest_framework import serializers
from rest_framework.permissions import BasePermission, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.profile_serializers import StrictFieldsMixin
from .models import FeedbackSentimentReview
from .review_labels import save_review, serialize_review


class IsFeedbackReviewer(BasePermission):
    def has_permission(self, request, view):
        return request.user.is_authenticated and request.user.role in ('organizer', 'admin')


class SentimentReviewSerializer(StrictFieldsMixin, serializers.Serializer):
    review_token = serializers.CharField(max_length=8000, trim_whitespace=False)
    label = serializers.ChoiceField(choices=FeedbackSentimentReview.Label.choices)
    request_id = serializers.UUIDField()


@method_decorator(never_cache, name='dispatch')
class FeedbackSentimentReviewView(APIView):
    permission_classes = [IsAuthenticated, IsFeedbackReviewer]

    def post(self, request, pk):
        serializer = SentimentReviewSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        review, created = save_review(request.user, pk, serializer.validated_data)
        return Response(serialize_review(review), status=201 if created else 200)
