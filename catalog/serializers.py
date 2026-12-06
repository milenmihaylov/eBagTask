from decimal import Decimal

from rest_framework import serializers

from .models import Category, Product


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
