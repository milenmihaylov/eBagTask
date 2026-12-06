from django.contrib.auth import get_user_model
from django.urls import reverse
from rest_framework import status
from rest_framework.test import APITestCase

from catalog.models import Category, Product


class CatalogAPITests(APITestCase):
    @classmethod
    def setUpTestData(cls):
        user_model = get_user_model()
        cls.admin = user_model.objects.create_user("admin", password="pw", is_staff=True)
        cls.customer = user_model.objects.create_user("customer", password="pw")

        cls.drinks = Category.objects.create(name="Drinks")
        cls.juices = Category.objects.create(name="Juices", parent=cls.drinks)
        cls.product = Product.objects.create(
            title="Apple juice",
            sku="SKU-1",
            price_in_cents=319,
            category=cls.juices,
        )

    def product_payload(self, **overrides):
        payload = {
            "sku": "SKU-2",
            "title": "Orange juice",
            "price": "12.99",
            "category": self.juices.pk,
        }
        payload.update(overrides)
        return payload

    # --- reading is public ---

    def test_anonymous_can_list_products(self):
        response = self.client.get(reverse("product-list"))

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["count"], 1)
        item = response.data["results"][0]
        self.assertEqual(item["sku"], "SKU-1")
        self.assertEqual(item["price"], "3.19")
        self.assertEqual(item["category_name"], "Juices")

    def test_anonymous_can_retrieve_product(self):
        response = self.client.get(reverse("product-detail", args=[self.product.pk]))

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["title"], "Apple juice")

    def test_product_list_query_count_does_not_grow_with_rows(self):
        other = Category.objects.create(name="Wine", parent=self.drinks)
        for number in range(5):
            Product.objects.create(
                title=f"Bottle {number}",
                sku=f"WINE-{number}",
                price_in_cents=1000,
                category=other,
            )

        # One COUNT for pagination, one SELECT joined to category.
        with self.assertNumQueries(2):
            response = self.client.get(reverse("product-list"))

        self.assertEqual(response.data["count"], 6)

    # --- writing needs a staff user ---

    def test_anonymous_cannot_create_product(self):
        response = self.client.post(reverse("product-list"), self.product_payload(), format="json")

        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)
        self.assertFalse(Product.objects.filter(sku="SKU-2").exists())

    def test_non_staff_user_cannot_create_product(self):
        self.client.force_authenticate(self.customer)

        response = self.client.post(reverse("product-list"), self.product_payload(), format="json")

        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_admin_creates_product_and_price_is_stored_in_cents(self):
        self.client.force_authenticate(self.admin)

        response = self.client.post(reverse("product-list"), self.product_payload(), format="json")

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertEqual(response.data["price"], "12.99")
        self.assertEqual(Product.objects.get(sku="SKU-2").price_in_cents, 1299)

    def test_duplicate_sku_is_rejected(self):
        self.client.force_authenticate(self.admin)

        response = self.client.post(
            reverse("product-list"), self.product_payload(sku="SKU-1"), format="json"
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("sku", response.data)

    def test_negative_price_is_rejected(self):
        self.client.force_authenticate(self.admin)

        response = self.client.post(
            reverse("product-list"), self.product_payload(price="-1.00"), format="json"
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("price", response.data)

    def test_admin_delete_removes_product(self):
        self.client.force_authenticate(self.admin)
        url = reverse("product-detail", args=[self.product.pk])

        response = self.client.delete(url)

        self.assertEqual(response.status_code, status.HTTP_204_NO_CONTENT)
        self.assertEqual(self.client.get(url).status_code, status.HTTP_404_NOT_FOUND)

    # --- Bulgarian text ---

    def test_bulgarian_fields_are_stored_and_returned(self):
        self.client.force_authenticate(self.admin)

        category = self.client.post(
            reverse("category-list"), {"name": "Tea", "name_bg": "Чай"}, format="json"
        )
        product = self.client.post(
            reverse("product-list"),
            self.product_payload(
                title_bg="Портокалов сок",
                description_bg="Сок от портокали.",
                category=category.data["id"],
            ),
            format="json",
        )

        self.assertEqual(category.status_code, status.HTTP_201_CREATED)
        self.assertEqual(category.data["name_bg"], "Чай")
        self.assertEqual(product.status_code, status.HTTP_201_CREATED)
        self.assertEqual(product.data["title_bg"], "Портокалов сок")
        self.assertEqual(product.data["description_bg"], "Сок от портокали.")
        self.assertEqual(product.data["category_name_bg"], "Чай")

    # --- category rules ---

    def test_category_cannot_become_its_own_descendant(self):
        self.client.force_authenticate(self.admin)

        response = self.client.patch(
            reverse("category-detail", args=[self.drinks.pk]),
            {"parent": self.juices.pk},
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("parent", response.data)

    def test_category_name_is_unique_across_levels(self):
        self.client.force_authenticate(self.admin)

        # "Juices" already exists as a child; a root with that name is refused too.
        response = self.client.post(reverse("category-list"), {"name": "Juices"}, format="json")

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("name", response.data)

    def test_deleting_category_in_use_returns_conflict(self):
        self.client.force_authenticate(self.admin)

        with_products = self.client.delete(reverse("category-detail", args=[self.juices.pk]))
        with_children = self.client.delete(reverse("category-detail", args=[self.drinks.pk]))

        self.assertEqual(with_products.status_code, status.HTTP_409_CONFLICT)
        self.assertEqual(with_children.status_code, status.HTTP_409_CONFLICT)
        self.assertEqual(Category.objects.count(), 2)
