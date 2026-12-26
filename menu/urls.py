from django.urls import path
from rest_framework.routers import DefaultRouter

from .views import AdminCategoryViewSet, AdminMenuItemViewSet, PublicCategoryViewSet, PublicMenuItemViewSet

router = DefaultRouter()
router.register("categories", PublicCategoryViewSet, basename="public-categories")
router.register("items", PublicMenuItemViewSet, basename="public-menu-items")

urlpatterns = router.urls + [
    path("admin/categories/", AdminCategoryViewSet.as_view({"get": "list", "post": "create"})),
    path("admin/categories/<int:pk>/", AdminCategoryViewSet.as_view({"get": "retrieve", "put": "update", "patch": "partial_update", "delete": "destroy"})),
    path("admin/items/", AdminMenuItemViewSet.as_view({"get": "list", "post": "create"})),
    path("admin/items/<int:pk>/", AdminMenuItemViewSet.as_view({"get": "retrieve", "put": "update", "patch": "partial_update", "delete": "destroy"})),
]
