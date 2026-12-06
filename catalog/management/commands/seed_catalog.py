import json
from decimal import Decimal
from pathlib import Path

from django.core.files import File
from django.core.management.base import BaseCommand
from django.db import transaction

from catalog.models import Category, Product, to_cents

SEED_DIR = Path(__file__).resolve().parents[2] / "seed_data"


class Command(BaseCommand):
    help = "Load the demo catalog. Idempotent: safe to run any number of times."

    def handle(self, *args, **options):
        items = json.loads((SEED_DIR / "catalog.json").read_text(encoding="utf-8"))["products"]

        created = updated = 0
        products = []
        categories = {}  # (parent name, child name) -> Category

        # One transaction: a failure halfway leaves no partial catalog.
        with transaction.atomic():
            for item in items:
                path = tuple(item["category"])
                if path not in categories:
                    parent_bg, child_bg = item["category_bg"]
                    # Category names are unique, so the English name alone is
                    # the key. An existing category keeps its parent.
                    parent, _ = Category.objects.update_or_create(
                        name=path[0], defaults={"name_bg": parent_bg}
                    )
                    categories[path], _ = Category.objects.update_or_create(
                        name=path[1],
                        defaults={"name_bg": child_bg},
                        create_defaults={"name_bg": child_bg, "parent": parent},
                    )

                # Keyed on SKU, so a second run updates the same row. is_active
                # is not in defaults: the seed never reactivates a product.
                product, was_created = Product.objects.update_or_create(
                    sku=item["sku"],
                    defaults={
                        "title": item["title"],
                        "title_bg": item["title_bg"],
                        "description": item["description"],
                        "description_bg": item["description_bg"],
                        "price_in_cents": to_cents(Decimal(item["price"])),
                        "in_stock": item["in_stock"],
                        "category": categories[path],
                    },
                )
                products.append(product)
                created += was_created
                updated += not was_created

        # Files are not transactional, so images are attached after the commit.
        images = sum(self.attach_image(product) for product in products)

        self.stdout.write(
            self.style.SUCCESS(
                f"Products: {created} created, {updated} updated. Images attached: {images}."
            )
        )

    def attach_image(self, product) -> bool:
        """Attach the seed image unless the product already has a stored one.

        Without this check every run would save another renamed copy of the file.
        """
        if product.image and product.image.storage.exists(product.image.name):
            return False

        matches = sorted((SEED_DIR / "images").glob(f"{product.sku}.*"))
        if not matches:
            self.stderr.write(f"No seed image for SKU {product.sku}; skipped.")
            return False

        with matches[0].open("rb") as handle:
            product.image.save(matches[0].name, File(handle), save=True)
        return True
