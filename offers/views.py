from django.utils import timezone
from rest_framework import viewsets
from rest_framework.decorators import action
from rest_framework.permissions import AllowAny, IsAdminUser
from rest_framework.response import Response

from .models import Offer
from .serializers import OfferSerializer


class PublicOfferViewSet(viewsets.ReadOnlyModelViewSet):
    serializer_class = OfferSerializer
    permission_classes = (AllowAny,)
    queryset = Offer.objects.all()
    search_fields = ("name", "description")

    def get_queryset(self):
        today = timezone.localdate()
        return super().get_queryset().filter(is_active=True, start_date__lte=today, expiry_date__gte=today)

    @action(detail=False, methods=["get"])
    def active(self, request):
        today = timezone.localdate()
        queryset = Offer.objects.filter(is_active=True, start_date__lte=today, expiry_date__gte=today)
        page = self.paginate_queryset(queryset)
        serializer = self.get_serializer(page or queryset, many=True)
        return self.get_paginated_response(serializer.data) if page is not None else Response(serializer.data)


class AdminOfferViewSet(viewsets.ModelViewSet):
    serializer_class = OfferSerializer
    permission_classes = (IsAdminUser,)
    queryset = Offer.objects.all()
    search_fields = ("name", "description")
