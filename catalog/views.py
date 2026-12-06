from django.db.models import ProtectedError
from rest_framework import viewsets
from rest_framework.decorators import action

from .exceptions import Conflict
from .models import Category, Product
from .search import search_products
from .serializers import CategorySerializer, ProductSearchParamsSerializer, ProductSerializer


class CategoryViewSet(viewsets.ModelViewSet):
    """Categories. Reading is public; writing needs a staff user."""

    queryset = Category.objects.all()
    serializer_class = CategorySerializer

    def perform_destroy(self, instance):
        try:
            instance.delete()
        except ProtectedError as exc:
            raise Conflict(
                "This category still has products or subcategories. Move or delete them first."
            ) from exc


class ProductViewSet(viewsets.ModelViewSet):
    """Products. Reading is public; writing needs a staff user."""

    # select_related: the serializer reads category.name, so join it once
    # here and avoid one extra query per product.
    queryset = Product.objects.select_related("category")
    serializer_class = ProductSerializer

    @action(detail=False)
    def search(self, request):
        """Search products by q, min_price, max_price, category, in_stock and ordering."""
        # .dict() matters: given the raw QueryDict, DRF treats a missing
        # in_stock as False instead of "not asked".
        params = ProductSearchParamsSerializer(data=request.query_params.dict())
        params.is_valid(raise_exception=True)

        products = search_products(params.validated_data)
        page = self.paginate_queryset(products)
        return self.get_paginated_response(self.get_serializer(page, many=True).data)
