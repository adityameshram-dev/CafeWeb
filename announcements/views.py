from django.utils import timezone
from rest_framework import viewsets
from rest_framework.decorators import action
from rest_framework.permissions import AllowAny, IsAdminUser
from rest_framework.response import Response

from .models import Announcement
from .serializers import AnnouncementSerializer


class PublicAnnouncementViewSet(viewsets.ReadOnlyModelViewSet):
    serializer_class = AnnouncementSerializer
    permission_classes = (AllowAny,)
    queryset = Announcement.objects.all()

    def get_queryset(self):
        now = timezone.now()
        return super().get_queryset().filter(is_active=True, publish_at__lte=now, expiry_at__gt=now)

    @action(detail=False, methods=["get"])
    def active(self, request):
        now = timezone.now()
        queryset = Announcement.objects.filter(is_active=True, publish_at__lte=now, expiry_at__gt=now)
        page = self.paginate_queryset(queryset)
        serializer = self.get_serializer(page or queryset, many=True)
        return self.get_paginated_response(serializer.data) if page is not None else Response(serializer.data)


class AdminAnnouncementViewSet(viewsets.ModelViewSet):
    serializer_class = AnnouncementSerializer
    permission_classes = (IsAdminUser,)
    queryset = Announcement.objects.all()
