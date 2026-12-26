from django.urls import path
from rest_framework.routers import DefaultRouter

from .views import (
    AdminReservationViewSet,
    AdminTableViewSet,
    AvailabilityAPIView,
    ReservationCancelAPIView,
    ReservationCreateAPIView,
)

router = DefaultRouter()
router.register("admin/tables", AdminTableViewSet, basename="admin-tables")
router.register("admin/reservations", AdminReservationViewSet, basename="admin-reservations")

urlpatterns = [
    path("availability/", AvailabilityAPIView.as_view()),
    path("cancel/", ReservationCancelAPIView.as_view(), name="api-reservation-cancel"),
    path("", ReservationCreateAPIView.as_view()),
] + router.urls
