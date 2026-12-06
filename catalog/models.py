from decimal import ROUND_HALF_UP, Decimal

from django.contrib.postgres.indexes import GinIndex, OpClass
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import F, Q
from django.db.models.functions import Upper

CENT = Decimal("0.01")


def to_cents(amount: Decimal) -> int:
    """Convert a decimal amount (12.99) to whole cents (1299)."""
    return int((Decimal(amount) * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


class Category(models.Model):
    # Unique across the whole table, whether the category is a parent or a child.
    name = models.CharField(max_length=255, unique=True)
    # Bulgarian name. Optional; uniqueness is enforced on the English name only.
    name_bg = models.CharField("name (Bulgarian)", max_length=255, blank=True)
    parent = models.ForeignKey(
        "self",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="children",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["id"]
        verbose_name_plural = "categories"
        constraints = [
            # A category cannot be its own parent. Longer loops (A -> B -> A)
            # cannot be written as a check constraint; creates_cycle() guards
            # those in code.
            models.CheckConstraint(
                condition=~Q(parent=F("id")),
                name="category_not_own_parent",
            ),
        ]

    def __str__(self):
        return self.name

    def clean(self):
        if self.pk and self.creates_cycle(self.parent):
            raise ValidationError({"parent": "A category cannot be its own ancestor."})

    def creates_cycle(self, new_parent: "Category | None") -> bool:
        """Return True if making `new_parent` this category's parent would form a loop."""
        node = new_parent
        while node is not None:
            if node.pk == self.pk:
                return True
            node = node.parent
        return False

    def subtree_ids(self) -> list[int]:
        """Ids of this category and every category below it. One query per level."""
        ids = [self.pk]
        level = [self.pk]
        while level:
            # exclude(): a loop in the data cannot make this run forever.
            level = list(
                Category.objects.filter(parent__in=level)
                .exclude(pk__in=ids)
                .values_list("pk", flat=True)
            )
            ids.extend(level)
        return ids


class Product(models.Model):
    title = models.CharField(max_length=255)
    title_bg = models.CharField("title (Bulgarian)", max_length=255, blank=True)
    description = models.TextField(blank=True, null=True)
    description_bg = models.TextField("description (Bulgarian)", blank=True, null=True)
    image = models.ImageField(upload_to="products/%Y/%m/", blank=True, null=True)
    sku = models.CharField("SKU", max_length=64, unique=True)
    # Money is stored as whole cents so arithmetic and comparisons are exact.
    # PositiveIntegerField also adds a ">= 0" check in PostgreSQL.
    price_in_cents = models.PositiveIntegerField()
    category = models.ForeignKey(Category, on_delete=models.PROTECT, related_name="products")
    # Stored only for now; see "Future work: soft delete" in the README.
    is_active = models.BooleanField(default=True)
    in_stock = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["id"]
        indexes = [
            # Price range filter of the search endpoint.
            models.Index(fields=["price_in_cents"], name="product_price_idx"),
            # Trigram indexes for the search. "Close to a word in the title"
            # reads the plain column...
            GinIndex(fields=["title"], opclasses=["gin_trgm_ops"], name="product_title_trgm"),
            GinIndex(fields=["title_bg"], opclasses=["gin_trgm_ops"], name="product_title_bg_trgm"),
            # ...while icontains compares upper-cased text, so it needs
            # indexes on the upper-cased columns.
            GinIndex(OpClass(Upper("title"), name="gin_trgm_ops"), name="product_title_upper_trgm"),
            GinIndex(
                OpClass(Upper("title_bg"), name="gin_trgm_ops"), name="product_title_bg_upper_trgm"
            ),
            GinIndex(OpClass(Upper("sku"), name="gin_trgm_ops"), name="product_sku_upper_trgm"),
        ]

    def __str__(self):
        return f"{self.title} ({self.sku})"

    @property
    def price(self) -> Decimal:
        return (Decimal(self.price_in_cents) / 100).quantize(CENT)

    @price.setter
    def price(self, value: Decimal) -> None:
        self.price_in_cents = to_cents(value)
