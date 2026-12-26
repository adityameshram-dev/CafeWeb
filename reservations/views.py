from datetime import datetime, timedelta

from django.db import connection
from rest_framework import viewsets
from rest_framework.decorators import action
from rest_framework.permissions import AllowAny, IsAdminUser
from rest_framework.response import Response
from rest_framework.views import APIView

from core.models import CafeSettings

from .models import CafeTable, Reservation
from .serializers import CafeTableSerializer, ReservationCreateSerializer, ReservationSerializer
from .services import (
    ReservationError,
    _run_with_write_lock,
    create_reservation,
    find_available_tables,
    has_table_conflict,
    update_reservation_status,
    validate_booking_window,
)


def _error_response(exc: ReservationError) -> Response:
    return Response(
        {"detail": exc.message, "code": exc.code},
        status=exc.http_status,
    )


class AvailabilityAPIView(APIView):
    permission_classes = (AllowAny,)

    def get(self, request):
        try:
            booking_date = datetime.strptime(request.query_params.get("date", ""), "%Y-%m-%d").date()
            booking_time = datetime.strptime(request.query_params.get("time", ""), "%H:%M").time()
            guests = int(request.query_params.get("guests", 0))
        except (TypeError, ValueError):
            return Response(
                {"detail": "Provide valid date (YYYY-MM-DD), time (HH:MM), and guests."},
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

    def post(self, request):
        serializer = ReservationCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = dict(serializer.validated_data)
        body_key = data.pop("idempotency_key", None)
        idempotency_key = request.headers.get("Idempotency-Key") or body_key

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
        body_key = data.pop("idempotency_key", None)
        idempotency_key = request.headers.get("Idempotency-Key") or body_key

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
        validated = serializer.validated_data

        def _do_update():
            if connection.vendor != "sqlite":
                table_ids = sorted({instance.table_id, validated.get("table", instance.table).pk})
                list(
                    CafeTable.objects.select_for_update()
                    .filter(pk__in=table_ids)
                    .order_by("id")
                )
            current = Reservation.objects.select_related("table").get(pk=instance.pk)
            new_status = validated.get("status", current.status)
            new_table = validated.get("table", current.table)
            new_date = validated.get("booking_date", current.booking_date)
            new_time = validated.get("booking_time", current.booking_time)
            new_end_time = current.end_time
            if "booking_time" in validated and new_time != current.booking_time:
                cafe = CafeSettings.load()
                end_dt = datetime.combine(new_date, new_time) + timedelta(
                    minutes=cafe.reservation_duration_minutes
                )
                if end_dt.date() != new_date:
                    raise ReservationError(
                        "Bookings cannot extend past midnight.",
                        code="midnight_overflow",
                        http_status=400,
                    )
                new_end_time = end_dt.time()

            scheduling_changed = (
                new_status != current.status
                or new_table.pk != current.table_id
                or new_date != current.booking_date
                or new_time != current.booking_time
            )
            if new_status in Reservation.BLOCKING_STATUSES and scheduling_changed:
                if has_table_conflict(
                    new_table.pk,
                    new_date,
                    new_time,
                    new_end_time,
                    exclude_reservation_id=current.pk,
                ):
                    raise ReservationError(
                        "Cannot update reservation because the table has an overlapping booking.",
                        code="conflict",
                        http_status=409,
                    )

            for attr, value in validated.items():
                setattr(current, attr, value)
            current.end_time = new_end_time
            current.save()
            return current

        try:
            updated = _run_with_write_lock(_do_update)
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
