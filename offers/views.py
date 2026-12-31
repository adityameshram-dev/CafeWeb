from django.utils import timezone
from rest_framework import viewsets
from rest_framework.decorators import action
from rest_framework.permissions import AllowAny, IsAdminUser
from rest_framework.response import Response

from core.cache import get_active_offers

from .models import Offer
from .serializers import OfferSerializer


class PublicOfferViewSet(viewsets.ReadOnlyModelViewSet):
    serializer_class = OfferSerializer
    permission_classes = (AllowAny,)
    queryset = Offer.objects.all()
    search_fields = ("name", "description")

    def get_queryset(self):
        return Offer.currently_active_qs()

    @action(detail=False, methods=["get"])
    def active(self, request):
        if request.query_params.get("search") or request.query_params.get("ordering"):
            queryset = self.filter_queryset(Offer.currently_active_qs())
        else:
            queryset = get_active_offers()
        page = self.paginate_queryset(queryset)
        serializer = self.get_serializer(page if page is not None else queryset, many=True)
        return self.get_paginated_response(serializer.data) if page is not None else Response(serializer.data)

    @action(detail=True, methods=["post"])
    def validate(self, request, pk=None):
        offer = Offer.objects.filter(pk=pk).first()
        if offer is None:
            return Response({"detail": "Offer not found.", "code": "offer_not_found"}, status=404)
        if not offer.is_available_at():
            status = offer.get_lifecycle_status()
            return Response(
                {"detail": "Offer is not currently available.", "code": status},
                status=400,
            )
        return Response({"detail": "Offer is currently available.", "code": "available", "offer": self.get_serializer(offer).data})


class AdminOfferViewSet(viewsets.ModelViewSet):
    serializer_class = OfferSerializer
    permission_classes = (IsAdminUser,)
    queryset = Offer.objects.all()
    search_fields = ("name", "description")
