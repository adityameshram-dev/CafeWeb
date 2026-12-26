from django.urls import path
from rest_framework.routers import DefaultRouter

from .views import AdminOfferViewSet, PublicOfferViewSet

router = DefaultRouter()
router.register("", PublicOfferViewSet, basename="public-offers")

urlpatterns = router.urls + [
    path("admin/offers/", AdminOfferViewSet.as_view({"get": "list", "post": "create"})),
    path("admin/offers/<int:pk>/", AdminOfferViewSet.as_view({"get": "retrieve", "put": "update", "patch": "partial_update", "delete": "destroy"})),
]
