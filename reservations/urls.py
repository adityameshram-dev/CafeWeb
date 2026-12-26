from django.urls import path
from rest_framework.routers import DefaultRouter

from .views import (
    AdminReservationViewSet,
    AdminTableViewSet,
    AvailabilityAPIView,
    ReservationCreateAPIView,
)

router = DefaultRouter()
router.register("admin/tables", AdminTableViewSet, basename="admin-tables")
router.register("admin/reservations", AdminReservationViewSet, basename="admin-reservations")

urlpatterns = [
    path("availability/", AvailabilityAPIView.as_view()),
    path("", ReservationCreateAPIView.as_view()),
] + router.urls
