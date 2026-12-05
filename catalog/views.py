from django.db.models import ProtectedError
from rest_framework import viewsets

from .exceptions import Conflict
from .models import Category, Product
from .serializers import CategorySerializer, ProductSerializer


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
