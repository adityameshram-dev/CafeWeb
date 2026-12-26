from rest_framework import viewsets
from rest_framework.decorators import action
from rest_framework.permissions import AllowAny, IsAdminUser
from rest_framework.response import Response

from .models import Category, MenuItem
from .serializers import CategorySerializer, MenuItemSerializer


class PublicCategoryViewSet(viewsets.ReadOnlyModelViewSet):
    serializer_class = CategorySerializer
    permission_classes = (AllowAny,)
    queryset = Category.objects.filter(is_active=True).order_by("display_order", "name")
    search_fields = ("name",)
    ordering_fields = ("name", "display_order")


class PublicMenuItemViewSet(viewsets.ReadOnlyModelViewSet):
    serializer_class = MenuItemSerializer
    permission_classes = (AllowAny,)
    queryset = MenuItem.objects.select_related("category").filter(is_available=True, category__is_active=True)
    search_fields = ("name", "description", "category__name")
    ordering_fields = ("name", "price")
    filterset_fields = ("category", "is_featured")

    @action(detail=False, methods=["get"])
    def featured(self, request):
        queryset = self.filter_queryset(
            self.get_queryset().filter(is_featured=True)
        )
        page = self.paginate_queryset(queryset)
        serializer = self.get_serializer(page or queryset, many=True)
        return self.get_paginated_response(serializer.data) if page is not None else Response(serializer.data)


class AdminCategoryViewSet(viewsets.ModelViewSet):
    serializer_class = CategorySerializer
    permission_classes = (IsAdminUser,)
    queryset = Category.objects.all().order_by("display_order", "name")
    search_fields = ("name",)


class AdminMenuItemViewSet(viewsets.ModelViewSet):
    serializer_class = MenuItemSerializer
    permission_classes = (IsAdminUser,)
    queryset = MenuItem.objects.select_related("category").all()
    search_fields = ("name", "description", "category__name")
    filterset_fields = ("category", "is_available", "is_featured")
