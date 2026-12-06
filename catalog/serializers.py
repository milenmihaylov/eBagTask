from decimal import Decimal

from rest_framework import serializers

from .models import Category, Product
from .search import ORDERINGS


class CategorySerializer(serializers.ModelSerializer):
    class Meta:
        model = Category
        fields = ["id", "name", "name_bg", "parent", "created_at", "updated_at"]

    def validate_parent(self, parent):
        if self.instance is not None and self.instance.creates_cycle(parent):
            raise serializers.ValidationError("A category cannot be its own ancestor.")
        return parent


class ProductSerializer(serializers.ModelSerializer):
    # Read and written as a decimal string ("12.99"); stored as price_in_cents
    # through Product.price. Nine digits keeps the value inside the integer column.
    price = serializers.DecimalField(max_digits=9, decimal_places=2, min_value=Decimal("0"))
    category_name = serializers.CharField(source="category.name", read_only=True)
    category_name_bg = serializers.CharField(source="category.name_bg", read_only=True)

    class Meta:
        model = Product
        fields = [
            "id",
            "sku",
            "title",
            "title_bg",
            "description",
            "description_bg",
            "image",
            "price",
            "category",
            "category_name",
            "category_name_bg",
            "in_stock",
            "is_active",
            "created_at",
            "updated_at",
        ]


class ProductSearchParamsSerializer(serializers.Serializer):
    """Validates the query string of the product search endpoint."""

    q = serializers.CharField(required=False, allow_blank=True, max_length=100)
    min_price = serializers.DecimalField(
        required=False, max_digits=9, decimal_places=2, min_value=Decimal("0")
    )
    max_price = serializers.DecimalField(
        required=False, max_digits=9, decimal_places=2, min_value=Decimal("0")
    )
    category = serializers.PrimaryKeyRelatedField(required=False, queryset=Category.objects.all())
    in_stock = serializers.BooleanField(required=False)
    ordering = serializers.ChoiceField(required=False, choices=list(ORDERINGS))

    def validate(self, params):
        if (
            "min_price" in params
            and "max_price" in params
            and params["min_price"] > params["max_price"]
        ):
            raise serializers.ValidationError(
                {"min_price": "min_price cannot be greater than max_price."}
            )
        return params
