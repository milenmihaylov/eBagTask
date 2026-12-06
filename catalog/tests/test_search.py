from decimal import Decimal

from django.db import connection
from django.test import TestCase
from django.urls import reverse
from rest_framework import status
from rest_framework.test import APITestCase

from catalog.models import Category, Product
from catalog.search import search_products

JUICE = "915844"
NECTAR = "925242"
WINE = "909672"
DESSERT = "927533"
BANITSA = "992640"


class CatalogFixture:
    """A small two-language catalog shared by the search tests."""

    @classmethod
    def setUpTestData(cls):
        cls.drinks = Category.objects.create(name="Drinks", name_bg="Напитки")
        cls.juices = Category.objects.create(
            name="Juices and nectars", name_bg="Сокове и нектар", parent=cls.drinks
        )
        cls.wine = Category.objects.create(name="Wine", name_bg="Вино", parent=cls.drinks)
        cls.organic = Category.objects.create(name="Organic", name_bg="Био")
        cls.frozen = Category.objects.create(name="Frozen products", name_bg="Замразени храни")

        rows = [
            # sku, title, title_bg, price in cents, category, in stock
            (
                JUICE,
                "Cold Pressed Juice Freshko Green Apple 100%",
                "Студено Пресован Сок Freshko Зелена Ябълка 100%",
                242,
                cls.juices,
                True,
            ),
            (NECTAR, "Nectar Sonda Carrot and Apple 43%", "Нектар Sonda Морков и Ябълка 43%", 178, cls.juices, True),
            (WINE, "White Wine Trastena from Apples", "Бяло Вино Trastena от Ябълки", 920, cls.wine, True),
            (
                DESSERT,
                "Organic Dessert Hipp Bananas and Apples",
                "Био Десерт Hipp Банани и Ябълки",
                425,
                cls.organic,
                False,
            ),
            (BANITSA, "Round Banitsa Bella with Cinnamon", "Вита Баница Белла с Канела", 800, cls.frozen, True),
        ]
        for sku, title, title_bg, cents, category, in_stock in rows:
            Product.objects.create(
                sku=sku,
                title=title,
                title_bg=title_bg,
                price_in_cents=cents,
                category=category,
                in_stock=in_stock,
            )


class SearchProductsTests(CatalogFixture, TestCase):
    def skus(self, **params):
        """SKUs of the products found, in the order they are returned."""
        return [product.sku for product in search_products(params)]

    # --- text ---

    def test_no_params_returns_everything_in_id_order(self):
        self.assertEqual(self.skus(), [JUICE, NECTAR, WINE, DESSERT, BANITSA])

    def test_q_is_case_insensitive_in_cyrillic(self):
        self.assertEqual(self.skus(q="СОК"), [JUICE])

    def test_q_is_case_insensitive_in_latin(self):
        self.assertEqual(self.skus(q="JUICE"), [JUICE])

    def test_q_matches_part_of_a_word(self):
        self.assertEqual(self.skus(q="морк"), [NECTAR])

    def test_q_matches_part_of_a_sku(self):
        self.assertEqual(self.skus(q="9096"), [WINE])

    def test_every_word_must_match_in_any_order(self):
        self.assertEqual(self.skus(q="сок ябълка"), [JUICE])
        self.assertEqual(self.skus(q="ябълка сок"), [JUICE])

    def test_words_may_match_in_different_languages(self):
        self.assertEqual(self.skus(q="juice ябълка"), [JUICE])

    def test_misspelled_bulgarian_word_still_matches(self):
        found = self.skus(q="ябалка")

        self.assertIn(JUICE, found)
        self.assertIn(NECTAR, found)

    def test_misspelled_english_word_still_matches(self):
        self.assertEqual(self.skus(q="aple")[:2], [JUICE, NECTAR])

    def test_other_word_form_matches_with_the_exact_word_first(self):
        # "Ябълки" is in two titles; "Ябълка" in the other two is only close.
        self.assertEqual(self.skus(q="ябълки"), [WINE, DESSERT, JUICE, NECTAR])

    def test_exact_word_ranks_first(self):
        self.assertEqual(self.skus(q="банани")[0], DESSERT)

    def test_unrelated_word_finds_nothing(self):
        self.assertEqual(self.skus(q="шоколад"), [])
        self.assertEqual(self.skus(q="chocolate"), [])

    # --- filters ---

    def test_min_price_is_inclusive(self):
        self.assertCountEqual(
            self.skus(min_price=Decimal("2.42")), [JUICE, WINE, DESSERT, BANITSA]
        )

    def test_max_price_is_inclusive(self):
        self.assertCountEqual(self.skus(max_price=Decimal("2.42")), [JUICE, NECTAR])

    def test_price_range(self):
        self.assertCountEqual(
            self.skus(min_price=Decimal("2"), max_price=Decimal("5")), [JUICE, DESSERT]
        )

    def test_leaf_category(self):
        self.assertCountEqual(self.skus(category=self.juices), [JUICE, NECTAR])

    def test_parent_category_includes_subcategories(self):
        self.assertCountEqual(self.skus(category=self.drinks), [JUICE, NECTAR, WINE])

    def test_in_stock_filter(self):
        self.assertCountEqual(self.skus(in_stock=True), [JUICE, NECTAR, WINE, BANITSA])
        self.assertEqual(self.skus(in_stock=False), [DESSERT])

    def test_filters_combine(self):
        found = self.skus(q="ябълка", category=self.drinks, max_price=Decimal("5"))

        self.assertCountEqual(found, [JUICE, NECTAR])

    # --- ordering ---

    def test_ordering_by_price(self):
        cheapest_first = [NECTAR, JUICE, DESSERT, BANITSA, WINE]

        self.assertEqual(self.skus(ordering="price"), cheapest_first)
        self.assertEqual(self.skus(ordering="-price"), cheapest_first[::-1])

    def test_ordering_overrides_closeness(self):
        self.assertEqual(
            self.skus(q="ябълки", ordering="price"), [NECTAR, JUICE, DESSERT, WINE]
        )

    # --- supporting pieces ---

    def test_subtree_ids_walks_every_level(self):
        apple_juices = Category.objects.create(name="Apple juices", parent=self.juices)

        self.assertCountEqual(
            self.drinks.subtree_ids(),
            [self.drinks.pk, self.juices.pk, self.wine.pk, apple_juices.pk],
        )
        self.assertEqual(self.wine.subtree_ids(), [self.wine.pk])

    def test_similarity_threshold_is_set_on_the_connection(self):
        # Without the option in settings.DATABASES PostgreSQL uses 0.5 and
        # misspelled words quietly stop matching.
        with connection.cursor() as cursor:
            cursor.execute("SHOW pg_trgm.strict_word_similarity_threshold")
            self.assertEqual(cursor.fetchone()[0], "0.3")


class ProductSearchAPITests(CatalogFixture, APITestCase):
    def search(self, **params):
        return self.client.get(reverse("product-search"), params)

    def test_anonymous_search_with_a_cyrillic_typo(self):
        response = self.search(q="ябалка")

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(list(response.data), ["count", "next", "previous", "results"])
        self.assertEqual(response.data["count"], 2)
        item = response.data["results"][0]
        self.assertEqual(item["sku"], JUICE)
        self.assertEqual(item["price"], "2.42")
        self.assertEqual(item["title_bg"], "Студено Пресован Сок Freshko Зелена Ябълка 100%")
        self.assertEqual(item["category_name"], "Juices and nectars")

    def test_filters_are_read_from_the_query_string(self):
        response = self.search(
            min_price="2", max_price="5", category=self.drinks.pk, in_stock="true"
        )

        self.assertEqual([item["sku"] for item in response.data["results"]], [JUICE])

    def test_pagination_keeps_the_query(self):
        response = self.search(q="ябълки", page_size=2)

        self.assertEqual(response.data["count"], 4)
        self.assertEqual(len(response.data["results"]), 2)
        self.assertIn("q=", response.data["next"])

    def test_invalid_values_return_400(self):
        cases = [
            ({"min_price": "abc"}, "min_price"),
            ({"min_price": "5", "max_price": "1"}, "min_price"),
            ({"category": "999999"}, "category"),
            ({"ordering": "weight"}, "ordering"),
            ({"in_stock": "maybe"}, "in_stock"),
        ]
        for params, field in cases:
            with self.subTest(params=params):
                response = self.search(**params)

                self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
                self.assertIn(field, response.data)

    def test_omitted_in_stock_is_not_treated_as_false(self):
        self.assertEqual(self.search().data["count"], 5)

    def test_query_count_is_fixed(self):
        # One COUNT for pagination, one SELECT joined to category.
        with self.assertNumQueries(2):
            response = self.search(q="ябълка")

        self.assertEqual(response.data["count"], 4)


class SearchPageTests(TestCase):
    def test_demo_page_has_the_search_form_and_points_at_the_api(self):
        response = self.client.get(reverse("search-page"))

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        for parameter in ["q", "min_price", "max_price", "category", "in_stock", "ordering"]:
            self.assertContains(response, f'name="{parameter}"')
        self.assertContains(response, reverse("product-search"))
