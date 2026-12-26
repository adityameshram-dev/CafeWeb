from django.urls import path
from rest_framework.routers import DefaultRouter

from .views import AdminAnnouncementViewSet, PublicAnnouncementViewSet

router = DefaultRouter()
router.register("", PublicAnnouncementViewSet, basename="public-announcements")

urlpatterns = router.urls + [
    path("admin/announcements/", AdminAnnouncementViewSet.as_view({"get": "list", "post": "create"})),
    path("admin/announcements/<int:pk>/", AdminAnnouncementViewSet.as_view({"get": "retrieve", "put": "update", "patch": "partial_update", "delete": "destroy"})),
]
