from datetime import datetime

from rest_framework import viewsets
from rest_framework.decorators import action
from rest_framework.permissions import AllowAny, IsAdminUser
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from core.models import CafeSettings

from .models import CafeTable, Reservation
from .serializers import CafeTableSerializer, ReservationCreateSerializer, ReservationSerializer
from .services import (
    ReservationError,
    cancel_reservation_by_customer,
    create_reservation,
    find_available_tables,
    update_reservation,
    update_reservation_status,
    validate_booking_window,
)


def _error_response(exc: ReservationError) -> Response:
    return Response(
        {"detail": exc.message, "code": exc.code},
        status=exc.http_status,
    )


def _extract_idempotency_key(request, validated_data) -> str | None:
    header_key = (request.headers.get("Idempotency-Key") or "").strip()
    body_key = (validated_data.get("idempotency_key") or "").strip()
    return header_key or body_key or None


class AvailabilityAPIView(APIView):
    permission_classes = (AllowAny,)

    def get(self, request):
        try:
            booking_date = datetime.strptime(request.query_params.get("date", ""), "%Y-%m-%d").date()
            booking_time = datetime.strptime(request.query_params.get("time", ""), "%H:%M").time()
            guests = int(request.query_params.get("guests", 0))
            if not 1 <= guests <= 32767:
                raise ValueError("guests out of range")
        except (TypeError, ValueError):
            return Response(
                {"detail": "Provide valid date (YYYY-MM-DD), time (HH:MM), and guests (1-32767)."},
                status=400,
            )

        cafe = CafeSettings.load()
        try:
            end_time, _ = validate_booking_window(cafe, booking_date, booking_time, guests)
        except ReservationError as exc:
            return _error_response(exc)

        available_qs = find_available_tables(booking_date, booking_time, end_time, guests)
        return Response({
            "date": booking_date,
            "time": booking_time,
            "end_time": end_time,
            "tables": CafeTableSerializer(available_qs, many=True).data,
        })


class ReservationCreateAPIView(APIView):
    permission_classes = (AllowAny,)
    throttle_classes = (ScopedRateThrottle,)
    throttle_scope = "reservation_create"

    def post(self, request):
        serializer = ReservationCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = dict(serializer.validated_data)
        idempotency_key = _extract_idempotency_key(request, data)
        data.pop("idempotency_key", None)

        try:
            reservation, created = create_reservation(
                idempotency_key=idempotency_key,
                **data,
            )
        except ReservationError as exc:
            return _error_response(exc)

        return Response(
            ReservationSerializer(reservation).data,
            status=201 if created else 200,
        )


class ReservationCancelAPIView(APIView):
    permission_classes = (AllowAny,)
    throttle_classes = (ScopedRateThrottle,)
    throttle_scope = "booking_cancel"

    def post(self, request):
        if not isinstance(request.data, dict):
            return Response(
                {
                    "detail": "Provide a JSON object with reference and phone.",
                    "code": "invalid_payload",
                },
                status=400,
            )
        raw_reference = request.data.get("reference")
        raw_phone = request.data.get("phone")
        reference = raw_reference.strip() if isinstance(raw_reference, str) else ""
        phone = raw_phone.strip() if isinstance(raw_phone, str) else ""
        if not reference or not phone:
            return Response(
                {"detail": "Provide both booking reference and phone number."},
                status=400,
            )
        try:
            reservation, changed = cancel_reservation_by_customer(reference, phone)
        except ReservationError as exc:
            return _error_response(exc)
        return Response(
            {
                "reservation": ReservationSerializer(reservation).data,
                "cancelled": changed,
            },
            status=200,
        )


class AdminTableViewSet(viewsets.ModelViewSet):
    serializer_class = CafeTableSerializer
    permission_classes = (IsAdminUser,)
    queryset = CafeTable.objects.all()
    search_fields = ("table_number",)
    filterset_fields = ("is_active",)


class AdminReservationViewSet(viewsets.ModelViewSet):
    serializer_class = ReservationSerializer
    permission_classes = (IsAdminUser,)
    queryset = Reservation.objects.select_related("table").all()
    search_fields = ("booking_reference", "customer_name", "phone", "email")
    filterset_fields = ("status", "booking_date", "table")

    def create(self, request, *args, **kwargs):
        serializer = ReservationCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = dict(serializer.validated_data)
        idempotency_key = _extract_idempotency_key(request, data)
        data.pop("idempotency_key", None)

        try:
            reservation, created = create_reservation(
                idempotency_key=idempotency_key,
                **data,
            )
        except ReservationError as exc:
            return _error_response(exc)

        return Response(
            ReservationSerializer(reservation).data,
            status=201 if created else 200,
        )

    def update(self, request, *args, **kwargs):
        partial = kwargs.pop("partial", False)
        instance = self.get_object()
        serializer = self.get_serializer(instance, data=request.data, partial=partial)
        serializer.is_valid(raise_exception=True)

        try:
            updated = update_reservation(instance.pk, serializer.validated_data)
        except ReservationError as exc:
            return _error_response(exc)

        if getattr(instance, "_prefetched_objects_cache", None):
            instance._prefetched_objects_cache = {}
        return Response(self.get_serializer(updated).data)

    @action(detail=True, methods=["post"])
    def status(self, request, pk=None):
        reservation = self.get_object()
        new_status = request.data.get("status")
        try:
            updated, _ = update_reservation_status(reservation, new_status)
        except ReservationError as exc:
            return _error_response(exc)
        return Response(ReservationSerializer(updated).data)
