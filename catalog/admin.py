from django import forms
from django.contrib import admin
from django.utils.html import format_html

from .models import Category, Product


@admin.register(Category)
class CategoryAdmin(admin.ModelAdmin):
    list_display = ("name", "name_bg", "parent")
    list_select_related = ("parent",)
    search_fields = ("name", "name_bg")


class ProductAdminForm(forms.ModelForm):
    # Admins type a normal price; the model stores cents.
    price = forms.DecimalField(min_value=0, max_digits=9, decimal_places=2)

    class Meta:
        model = Product
        exclude = ["price_in_cents"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance.pk:
            self.initial["price"] = self.instance.price

    def save(self, commit=True):
        self.instance.price = self.cleaned_data["price"]
        return super().save(commit)


@admin.register(Product)
class ProductAdmin(admin.ModelAdmin):
    form = ProductAdminForm
    fields = (
        "title",
        "title_bg",
        "sku",
        "description",
        "description_bg",
        "category",
        "price",
        "image",
        "thumbnail",
        "in_stock",
        "is_active",
        "created_at",
        "updated_at",
    )
    readonly_fields = ("thumbnail", "created_at", "updated_at")
    list_display = (
        "thumbnail",
        "title",
        "sku",
        "price_display",
        "category",
        "in_stock",
        "is_active",
    )
    list_display_links = ("thumbnail", "title")
    list_select_related = ("category",)
    list_filter = ("is_active", "in_stock", "category")
    search_fields = ("title", "title_bg", "sku")

    @admin.display(description="Image")
    def thumbnail(self, obj):
        if not obj.image:
            return "-"
        return format_html('<img src="{}" alt="" style="height: 48px;">', obj.image.url)

    @admin.display(description="Price", ordering="price_in_cents")
    def price_display(self, obj):
        return obj.price
