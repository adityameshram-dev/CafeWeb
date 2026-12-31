from django.utils import timezone
from rest_framework import viewsets
from rest_framework.decorators import action
from rest_framework.permissions import AllowAny, IsAdminUser
from rest_framework.response import Response

from core.cache import get_active_announcements

from .models import Announcement
from .serializers import AnnouncementSerializer


class PublicAnnouncementViewSet(viewsets.ReadOnlyModelViewSet):
    serializer_class = AnnouncementSerializer
    permission_classes = (AllowAny,)
    queryset = Announcement.objects.all()

    def get_queryset(self):
        return Announcement.currently_active_qs()

    @action(detail=False, methods=["get"])
    def active(self, request):
        queryset = get_active_announcements()
        page = self.paginate_queryset(queryset)
        serializer = self.get_serializer(page if page is not None else queryset, many=True)
        return self.get_paginated_response(serializer.data) if page is not None else Response(serializer.data)


class AdminAnnouncementViewSet(viewsets.ModelViewSet):
    serializer_class = AnnouncementSerializer
    permission_classes = (IsAdminUser,)
    queryset = Announcement.objects.all()
