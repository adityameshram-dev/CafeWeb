from datetime import datetime, timedelta

from django.db import OperationalError, transaction
from django.utils import timezone
from rest_framework import status, viewsets
from rest_framework.decorators import action
from rest_framework.permissions import AllowAny, IsAdminUser
from rest_framework.response import Response
from rest_framework.views import APIView

from core.models import CafeSettings

from .models import CafeTable, Reservation
from .serializers import CafeTableSerializer, ReservationCreateSerializer, ReservationSerializer


def overlaps(start, end, existing_start, existing_end):
    return start < existing_end and end > existing_start


class AvailabilityAPIView(APIView):
    permission_classes = (AllowAny,)

    def get(self, request):
        try:
            booking_date = datetime.strptime(request.query_params.get("date", ""), "%Y-%m-%d").date()
            booking_time = datetime.strptime(request.query_params.get("time", ""), "%H:%M").time()
            guests = int(request.query_params.get("guests", 0))
        except (TypeError, ValueError):
            return Response({"detail": "Provide valid date (YYYY-MM-DD), time (HH:MM), and guests."}, status=400)

        cafe = CafeSettings.load()
        if not cafe.is_open:
            return Response({"detail": "The cafe is currently closed."}, status=400)
        if booking_date < timezone.localdate():
            return Response({"detail": "Past-date reservations are not allowed."}, status=400)
        if booking_time < cafe.opening_time or (datetime.combine(booking_date, booking_time) + timedelta(minutes=cafe.reservation_duration_minutes)).time() > cafe.closing_time:
            return Response({"detail": "Selected time must fall within cafe opening hours."}, status=400)

        end = (datetime.combine(booking_date, booking_time) + timedelta(minutes=cafe.reservation_duration_minutes)).time()
        available = []
        for table in CafeTable.objects.filter(is_active=True, capacity__gte=guests).order_by("capacity", "table_number"):
            conflict = Reservation.objects.filter(
                table=table,
                booking_date=booking_date,
                status__in=[Reservation.Status.PENDING, Reservation.Status.CONFIRMED],
            )
            if not any(overlaps(booking_time, end, item.booking_time, item.end_time) for item in conflict):
                available.append(CafeTableSerializer(table).data)
        return Response({"date": booking_date, "time": booking_time, "end_time": end, "tables": available})


class ReservationCreateAPIView(APIView):
    permission_classes = (AllowAny,)

    def post(self, request):
        serializer = ReservationCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        cafe = CafeSettings.load()

        if not cafe.is_open:
            return Response({"detail": "The cafe is currently not accepting reservations."}, status=400)
        if data["booking_date"] < timezone.localdate():
            return Response({"detail": "Past-date reservations are not allowed."}, status=400)
        if data["booking_time"] < cafe.opening_time:
            return Response({"detail": "Booking is outside cafe opening hours."}, status=400)
        end_datetime = datetime.combine(data["booking_date"], data["booking_time"]) + timedelta(minutes=cafe.reservation_duration_minutes)
        end_time = end_datetime.time()
        if end_time > cafe.closing_time:
            return Response({"detail": "Booking must finish within cafe opening hours."}, status=400)

        try:
            with transaction.atomic():
                tables = list(
                    CafeTable.objects.select_for_update()
                    .filter(is_active=True, capacity__gte=data["number_of_guests"])
                    .order_by("capacity", "table_number")
                )
                table = None
                for candidate in tables:
                    conflicts = Reservation.objects.filter(
                        table=candidate,
                        booking_date=data["booking_date"],
                        status__in=[Reservation.Status.PENDING, Reservation.Status.CONFIRMED],
                    )
                    if not any(overlaps(data["booking_time"], end_time, item.booking_time, item.end_time) for item in conflicts):
                        table = candidate
                        break
                if table is None:
                    return Response({"detail": "No table is available for the selected date and time."}, status=409)
                reservation = Reservation.objects.create(
                    table=table,
                    end_time=end_time,
                    **data,
                )
        except OperationalError:
            return Response({"detail": "The booking system is busy. Please retry."}, status=503)

        return Response(
            ReservationSerializer(reservation).data,
            status=201,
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

    @action(detail=True, methods=["post"])
    def status(self, request, pk=None):
        reservation = self.get_object()
        new_status = request.data.get("status")
        allowed = {choice.value for choice in Reservation.Status}
        if new_status not in allowed:
            return Response({"detail": "Invalid reservation status."}, status=400)
        reservation.status = new_status
        reservation.save(update_fields=("status", "updated_at"))
        return Response(ReservationSerializer(reservation).data)
