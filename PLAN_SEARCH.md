# eBag task, step 2: Bulgarian fields and product search with typo tolerance

## Context

`task_requirements.md` asks for a "search" endpoint that finds products by name or SKU, within a price range, or under a category, with unit tests for the search. Step 1 (models, CRUD API, seed data) is on `master` and its plan, `PLAN.md`, stays exactly as it is. This plan is a separate file.

eBag's own storefront search is Algolia. This step builds a small version of the same idea inside PostgreSQL, with no new service and no new dependency. The site, its products and its users' queries are Bulgarian, so the catalog also gains Bulgarian text next to the English text, and search looks in both.

Decisions the owner made:

- Postgres on `master` now. Elasticsearch is a possible later branch and is not started until the owner says so.
- Typo tolerance is required, because users misspell.
- Full-text search is out.
- New columns hold the Bulgarian version: `title_bg` and `description_bg` on products, `name_bg` on categories. The existing columns keep the English text.
- The seed data carries both the English and the Bulgarian version of every product.
- The text matching is index-backed from the start: trigram (GIN) indexes, Postgres's similarity operators, and the threshold set in `settings.py`.
- No category count list ("facets") in the response.
- No `django-filter`, now or later.
- The README lists the options that were not chosen, and why.
- This plan is written to its own file in the repo once planning is finished.

Calls made while planning (change any of them freely):

- The Bulgarian columns are **optional** (`blank=True`), and `name_bg` is **not unique**. Existing API calls and the 12 existing tests keep working, and the local database does not need a reset. Uniqueness stays on the English `name`.
- No other columns are needed. In particular there is no transliterated Latin column: Bulgarian typed in Latin letters ("yabalka") stays a documented limit.
- Search looks at `title`, `title_bg` and `sku`. Descriptions are not searched.
- The product output also shows `category_name_bg`, next to the existing `category_name`.
- Filtering by a category includes its subcategories.
- An `in_stock` filter and an `ordering` parameter.
- `is_active` still does nothing, as decided in step 1.

## How it works

One search word matches a product when **any** of these is true:

1. the word is part of the English or the Bulgarian title, ignoring case (`ябълк` finds `Ябълка`, `appl` finds `Apple`);
2. the word is part of the SKU;
3. the word is close enough to a whole word in either title (`ябалка` finds `Ябълка`, `aple` finds `Apple`).

Every word in `q` must match, and different words may match in different languages. Results are ordered by closeness, so exact words come first and near misses last.

"Close enough" is Postgres trigram similarity (`pg_trgm`, function `strict_word_similarity`): two words are compared by their three-letter pieces, giving a score from 0 to 1. It is language-neutral, so Cyrillic and Latin behave the same. A local estimate over the 50 seed titles in both languages gave:

| Typed | Meant | Score |
|---|---|---|
| `яблка` (letter missing) | ябълка | 0.44 |
| `ябалка` (wrong letter) | ябълка | 0.40 |
| `ябълки` (other word form) | ябълка | 0.56 |
| `портокъл` | портокал | 0.50 |
| `ягуда`, `сог` (short words) | ягода, сок | 0.33 |
| `aple`, `carot` | apple, carrot | 0.57, 0.62 |
| `juce` | juice | 0.38 |
| `морокв`, `jiuce` (letters swapped) | морков, juice | 0.27, 0.20 |

Unrelated title words scored below 0.3, with a few exceptions that are different forms or look-alikes (`банани` against `баница` 0.40, `aple` against `apples` 0.33). The threshold is therefore **0.3**. These numbers are an estimate, not a Postgres result: the extension is not enabled yet. Commit 3 checks them against the real database before anything is built on them.

The threshold is set once, in `settings.py`, as a connection option. The indexed operator (`<<%`, Django's `trigram_strict_word_similar` lookup) reads it from the database session, not from the query; Postgres's own default would be 0.5. Checked while planning against the running database: a connection opened with that option reports 0.3 once `pg_trgm` is loaded.

### Indexes

At 50 products Postgres ignores every index and reads the whole table; they start to matter in the thousands. Already present from step 1: `category_id`, `parent_id`, and the unique `sku` and category `name` indexes. Added here:

| Index | Serves |
|---|---|
| B-tree on `price_in_cents` | the price range |
| GIN trigram on `title` and on `title_bg` | "close to a word in the title" (`<<%`) |
| GIN trigram on `UPPER(title)`, `UPPER(title_bg)`, `UPPER(sku)` | "part of the title or SKU": Django's `icontains` compares upper-cased text, so the index must be on the upper-cased column |

All five alternatives a word can match by are indexed; one unindexed alternative would force Postgres back to reading every row. No index for `in_stock` (two values) or for ordering by title or date.

## Endpoint

`GET /api/products/search/`, public like every other read.

| Parameter | Value | Meaning |
|---|---|---|
| `q` | text, up to 100 characters | Every word must match a title or the SKU; misspellings of title words are tolerated |
| `min_price`, `max_price` | decimal, e.g. `2.50` | Inclusive price range |
| `category` | category id | Products in that category or any category below it |
| `in_stock` | `true` / `false` | |
| `ordering` | `price`, `-price`, `title`, `-title`, `title_bg`, `-title_bg`, `-created_at` | Default: closeness when `q` is given, otherwise `id` |
| `page`, `page_size` | as on the list endpoints | |

- A bad value returns 400 with the parameter name: not a number, `min_price` greater than `max_price`, unknown category, unknown ordering, bad boolean.
- Unknown parameters are ignored.
- The response has the same paginated shape and the same product fields as `/api/products/`.

## Code

Everything below was written without being run. The tests and checks are the proof; fix what they reveal and say what changed.

### `catalog/models.py` (edit)

`Category`, after `name`:

```python
    # Bulgarian name. Optional; uniqueness is enforced on the English name only.
    name_bg = models.CharField("name (Bulgarian)", max_length=255, blank=True)
```

`Product`, after `title` and after `description`:

```python
    title_bg = models.CharField("title (Bulgarian)", max_length=255, blank=True)
    ...
    description_bg = models.TextField("description (Bulgarian)", blank=True, null=True)
```

`Category`, new method (commit 4):

```python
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
```

`Product.Meta` (commit 3), with `from django.contrib.postgres.indexes import GinIndex, OpClass` and `from django.db.models.functions import Upper`:

```python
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
            GinIndex(OpClass(Upper("title_bg"), name="gin_trgm_ops"), name="product_title_bg_upper_trgm"),
            GinIndex(OpClass(Upper("sku"), name="gin_trgm_ops"), name="product_sku_upper_trgm"),
        ]
```

### Migrations

- `0002_bulgarian_fields.py`: generated on the host with `makemigrations catalog --name bulgarian_fields`. Three `AddField` operations; existing rows get an empty Bulgarian title and name.
- `0003_search_support.py`: generated with `makemigrations catalog --name search_support` (it contains the six indexes), then add by hand, as the **first** operation, because the trigram indexes need the extension:

```python
from django.contrib.postgres.operations import TrigramExtension
...
    operations = [
        TrigramExtension(),
        migrations.AddIndex(...),   # generated, six of them
    ]
```

### `ebagtask/settings.py` (edit, commit 3)

Add `"django.contrib.postgres"` to `INSTALLED_APPS` before `"rest_framework"`; it provides the trigram lookup and the index classes. Add to `DATABASES["default"]`:

```python
        "OPTIONS": {
            # Search: how close a misspelled word must be to a word in a
            # product title, from 0 (anything) to 1 (identical). PostgreSQL's
            # pg_trgm reads this on every connection; its default is 0.5.
            "options": "-c pg_trgm.strict_word_similarity_threshold=0.3",
        },
```

### `catalog/serializers.py` (edit)

- `CategorySerializer.Meta.fields`: add `"name_bg"` after `"name"`.
- `ProductSerializer`: add `"title_bg"` after `"title"`, `"description_bg"` after `"description"`, and `"category_name_bg"` after `"category_name"`, with:

```python
    category_name_bg = serializers.CharField(source="category.name_bg", read_only=True)
```

- New, for the search endpoint (commit 5):

```python
from .search import ORDERINGS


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
```

### `catalog/admin.py` (edit)

- `CategoryAdmin`: `list_display = ("name", "name_bg", "parent")`, `search_fields = ("name", "name_bg")`.
- `ProductAdmin`: add `"title_bg"` after `"title"` and `"description_bg"` after `"description"` in `fields`; `search_fields = ("title", "title_bg", "sku")`.

### `catalog/search.py` (new)

```python
from django.contrib.postgres.search import TrigramStrictWordSimilarity
from django.db.models import Q
from django.db.models.functions import Greatest

from .models import Product, to_cents

# ordering parameter -> model field
ORDERINGS = {
    "price": "price_in_cents",
    "-price": "-price_in_cents",
    "title": "title",
    "-title": "-title",
    "title_bg": "title_bg",
    "-title_bg": "-title_bg",
    "-created_at": "-created_at",
}


def search_products(params):
    """Return the products matching the validated search parameters."""
    products = Product.objects.select_related("category")

    relevance = None
    for word in params.get("q", "").split():
        # A word matches if it is part of a title or the SKU, or is a near
        # miss of a word in a title. "Near" is the pg_trgm threshold set in
        # settings.DATABASES. Every word in q has to match.
        products = products.filter(
            Q(title__icontains=word)
            | Q(title_bg__icontains=word)
            | Q(sku__icontains=word)
            | Q(title__trigram_strict_word_similar=word)
            | Q(title_bg__trigram_strict_word_similar=word)
        )
        # Closeness to the better of the two titles, used for ordering.
        similarity = Greatest(
            TrigramStrictWordSimilarity(word, "title"),
            TrigramStrictWordSimilarity(word, "title_bg"),
        )
        relevance = similarity if relevance is None else relevance + similarity

    if "min_price" in params:
        products = products.filter(price_in_cents__gte=to_cents(params["min_price"]))
    if "max_price" in params:
        products = products.filter(price_in_cents__lte=to_cents(params["max_price"]))
    if "category" in params:
        products = products.filter(category__in=params["category"].subtree_ids())
    if "in_stock" in params:
        products = products.filter(in_stock=params["in_stock"])

    # "id" last keeps pages stable when the first key ties.
    if "ordering" in params:
        return products.order_by(ORDERINGS[params["ordering"]], "id")
    if relevance is not None:
        return products.annotate(relevance=relevance).order_by("-relevance", "id")
    return products.order_by("id")
```

This function is the one place a later Elasticsearch branch would replace.

### `catalog/views.py` (edit: add to `ProductViewSet`)

```python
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
```

Imports: `from rest_framework.decorators import action`, `from .search import search_products`, and `ProductSearchParamsSerializer`. The router serves it at `/api/products/search/` under the URL name `product-search`, ahead of the `{id}` route.

### Seed data

**`catalog/seed_data/catalog.json` (regenerate).** Same 50 products in the same order; the English values stay, and each product gains `title_bg`, `description_bg` (HTML removed) and `category_bg` (the two Bulgarian category levels). From the eBag response: `name_bg`, `description_bg`, `category_name_bg_lvl1`, `category_name_bg_lvl2`. Nothing else from the response is kept.

Checked while planning: all 50 SKUs and prices in the response match the current file, every product has a Bulgarian title and description, and the Bulgarian category names map one-to-one onto the 16 English ones.

The response is the owner's paste, stored in this project's earlier session file. Run this once from the scratchpad (not committed), then review the diff:

```python
import html, json, re

SESSION = "/home/milen/.claude/projects/-home-milen-PycharmProjects-eBagTask/7313b9ec-e96b-4918-bece-c63040a41553.jsonl"
TARGET = "/home/milen/PycharmProjects/eBagTask/catalog/seed_data/catalog.json"


def strings(node):
    if isinstance(node, dict):
        for value in node.values():
            yield from strings(value)
    elif isinstance(node, list):
        for value in node:
            yield from strings(value)
    elif isinstance(node, str):
        yield node


def clean(text):
    text = html.unescape(re.sub(r"<[^>]+>", " ", text or ""))
    return " ".join(text.split())


paste = None
with open(SESSION, encoding="utf-8") as lines:
    for line in lines:
        if "name_bg" in line and paste is None:
            paste = next((s for s in strings(json.loads(line)) if "name_bg" in s and len(s) > 500_000), None)
response, _ = json.JSONDecoder().raw_decode(paste[paste.find("{"):])
hits = response["results"][0]["hits"]

old = json.load(open(TARGET, encoding="utf-8"))["products"]
assert [h["product_code"] for h in hits] == [p["sku"] for p in old]
assert all(f'{h["price_eur"]:.2f}' == p["price"] for h, p in zip(hits, old))

rows = [
    {
        "sku": p["sku"],
        "title": p["title"],
        "title_bg": clean(h["name_bg"]),
        "description": p["description"],
        "description_bg": clean(h["description_bg"]),
        "price": p["price"],
        "in_stock": p["in_stock"],
        "category": p["category"],
        "category_bg": [h["category_name_bg_lvl1"], h["category_name_bg_lvl2"]],
        "image_url": p["image_url"],
    }
    for h, p in zip(hits, old)
]
with open(TARGET, "w", encoding="utf-8") as out:
    out.write('{\n  "source": "ebag.bg product search, English and Bulgarian fields, prices in EUR",\n  "products": [\n')
    out.write(",\n".join("    " + json.dumps(row, ensure_ascii=False) for row in rows))
    out.write("\n  ]\n}\n")
```

If the session file is gone, stop and ask the owner for the response; do not translate by hand.

**`catalog/management/commands/seed_catalog.py` (edit).** Categories are still keyed on the English name, and now also get their Bulgarian name on every run. An existing category keeps its parent, as before:

```python
                path = tuple(item["category"])
                if path not in categories:
                    parent_bg, child_bg = item["category_bg"]
                    # Category names are unique, so the English name alone is the key.
                    parent, _ = Category.objects.update_or_create(
                        name=path[0], defaults={"name_bg": parent_bg}
                    )
                    categories[path], _ = Category.objects.update_or_create(
                        name=path[1],
                        defaults={"name_bg": child_bg},
                        create_defaults={"name_bg": child_bg, "parent": parent},
                    )
```

Product `defaults` gain `"title_bg": item["title_bg"]` and `"description_bg": item["description_bg"]`. Images do not change.

## Tests

Plain Django `TestCase` / `APITestCase`, as in step 1.

### `catalog/tests/test_api.py` (edit: one new test, commit 1)

`test_bulgarian_fields_are_stored_and_returned`: as admin, create a category with `name_bg` and a product in it with `title_bg` and `description_bg`; the product response returns both and `category_name_bg`. A product created without them still returns 201 (already covered by the existing create test).

### `catalog/tests/test_search.py` (new)

Both classes build the same small catalog in `setUpTestData`, in this order. Categories: Drinks / Напитки (root), with children Juices and nectars / Сокове и нектар and Wine / Вино; Organic / Био (root); Frozen products / Замразени храни (root).

| SKU | `title` | `title_bg` | Price | Category | In stock |
|---|---|---|---|---|---|
| 915844 | Cold Pressed Juice Freshko Green Apple 100% | Студено Пресован Сок Freshko Зелена Ябълка 100% | 2.42 | Juices and nectars | yes |
| 925242 | Nectar Sonda Carrot and Apple 43% | Нектар Sonda Морков и Ябълка 43% | 1.78 | Juices and nectars | yes |
| 909672 | White Wine Trastena from Apples | Бяло Вино Trastena от Ябълки | 9.20 | Wine | yes |
| 927533 | Organic Dessert Hipp Bananas and Apples | Био Десерт Hipp Банани и Ябълки | 4.25 | Organic | no |
| 992640 | Round Banitsa Bella with Cinnamon | Вита Баница Белла с Канела | 8.00 | Frozen products | yes |

**`SearchProductsTests`** calls `search_products(params)` directly and compares SKUs.

| Test | Params | Expected SKUs |
|---|---|---|
| no params returns everything | `{}` | all five, in id order |
| case-insensitive in Cyrillic | `q="СОК"` | 915844 |
| case-insensitive in Latin | `q="JUICE"` | 915844 |
| part of a word | `q="морк"` | 925242 |
| part of a SKU | `q="9096"` | 909672 |
| every word must match, any order | `q="сок ябълка"`, `q="ябълка сок"` | 915844 |
| words may match in different languages | `q="juice ябълка"` | 915844 |
| misspelled Bulgarian word still matches | `q="ябалка"` | contains 915844 and 925242 |
| misspelled English word still matches | `q="aple"` | first two are 915844 and 925242 |
| other word form matches, exact word first | `q="ябълки"` | 909672, 927533, 915844, 925242 in that order |
| exact word ranks first | `q="банани"` | first is 927533 |
| unrelated word finds nothing | `q="шоколад"`, `q="chocolate"` | none |
| min price is inclusive | `min_price=2.42` | 915844, 909672, 927533, 992640 |
| max price is inclusive | `max_price=2.42` | 915844, 925242 |
| price range | `min_price=2, max_price=5` | 915844, 927533 |
| leaf category | `category=Juices and nectars` | 915844, 925242 |
| parent category includes subcategories | `category=Drinks` | 915844, 925242, 909672 |
| in stock / out of stock | `in_stock=True` / `False` | all but 927533 / 927533 |
| ordering by price, both ways | `ordering="price"` / `"-price"` | 925242, 915844, 927533, 992640, 909672 / reversed |
| ordering overrides closeness | `q="ябълки", ordering="price"` | 925242, 915844, 927533, 909672 |
| filters combine | `q="ябълка", category=Drinks, max_price=5` | 915844, 925242 |
| `subtree_ids` walks every level | a third level under Juices and nectars | Drinks returns all four ids |
| the threshold is set on the connection | `SHOW pg_trgm.strict_word_similarity_threshold` through `django.db.connection` | `"0.3"` |

The last test guards the setting: without it Postgres falls back to 0.5 and misspellings quietly stop matching.

**`ProductSearchAPITests`** goes through `reverse("product-search")`.

| Test | Request | Expected |
|---|---|---|
| anonymous search with a Cyrillic typo | `q=ябалка` | 200; `count` 2; keys `count`, `next`, `previous`, `results`; items have `sku`, `price`, `title_bg`, `category_name` |
| pagination keeps the query | `q=ябълки&page_size=2` | 2 results; `next` contains `q=` |
| invalid values return 400 | `min_price=abc`; `min_price=5&max_price=1`; `category=999999`; `ordering=weight`; `in_stock=maybe` | 400 with that parameter's name in the body |
| omitted `in_stock` is not treated as false | no params | `count` 5 |
| query count is fixed | `q=ябълка` | `assertNumQueries(2)`: count and page |

## Order of work and commits

Git rules are the same as step 1: commit directly on `master`, do not push, stage files by path, no `Co-Authored-By` or other attribution, never stage `.env`, `media/`, `PLAN.md`, `PLAN_SEARCH.md`, `.claude/` or `.idea/`, run the check before each commit. Host-side `manage.py` commands need `set -a; . ./.env; set +a` first. Nothing in this plan resets the local database.

### Commit 0. `Ignore the search plan file`

- Copy this plan to `PLAN_SEARCH.md` in the repo root. `PLAN.md` is not touched.
- Add `PLAN_SEARCH.md` to `.gitignore` and `.dockerignore`.
- **Check:** `git status --short` shows only the two ignore files as modified and untracked `.claude/`.
- **Files:** `.gitignore`, `.dockerignore`.

### Commit 1. `Add Bulgarian title, description and category name`

- Write `test_bulgarian_fields_are_stored_and_returned` first and run it: it must fail because the fields do not exist.
- Add the three model fields; generate `0002_bulgarian_fields.py` on the host; `migrate`; update both serializers and the admin; run until green.
- **Check:** all 13 tests pass; `makemigrations --check --dry-run` reports no changes; the admin product form shows the two Bulgarian fields.
- **Files:** `catalog/models.py`, `catalog/migrations/0002_bulgarian_fields.py`, `catalog/serializers.py`, `catalog/admin.py`, `catalog/tests/test_api.py`.

### Commit 2. `Seed Bulgarian text alongside English`

- Regenerate `catalog.json` with the script; edit `seed_catalog.py`.
- **Check:** `seed_catalog` reports 0 created, 50 updated, 0 images. Still 16 categories and 50 media files. `curl localhost:8000/api/products/` shows `title` in English and `title_bg`, `category_name_bg` in Bulgarian; every category has a `name_bg`. A second run reports the same.
- **Files:** `catalog/seed_data/catalog.json`, `catalog/management/commands/seed_catalog.py`.

### Commit 3. `Enable trigram matching and add search indexes`

- Edit `settings.py` (the app and the connection option). Add `indexes` to `Product.Meta`; generate `0003_search_support.py` on the host; add `TrigramExtension()` as its first operation; `migrate`.
- **Check:** `makemigrations --check --dry-run` reports no changes, and the existing tests still pass. Django's connection reports the threshold:
  ```bash
  docker compose exec web python manage.py shell -c "from django.db import connection; c = connection.cursor(); c.execute('SHOW pg_trgm.strict_word_similarity_threshold'); print(c.fetchone())"
  ```
  must print `('0.3',)`. If it does not, **stop and report**; do not fall back to another way of setting it without asking. Then confirm the estimate against real Postgres, on the seeded data:
  ```sql
  SELECT show_trgm('Ябълка');   -- must list Cyrillic pieces, not be empty
  SELECT w,
         round(max(greatest(strict_word_similarity(w, title), strict_word_similarity(w, title_bg)))::numeric, 2) AS best,
         count(*) FILTER (WHERE greatest(strict_word_similarity(w, title), strict_word_similarity(w, title_bg)) >= 0.3) AS hits
  FROM catalog_product,
       unnest(ARRAY['яблка','ябалка','ябълки','портокъл','ягуда','сог','aple','juce','carot','морокв','шоколад','chocolate']) AS w
  GROUP BY w ORDER BY w;
  ```
  Expected: the first nine score 0.3 or more; `морокв` falls below (a known limit); `шоколад` and `chocolate` have 0 hits. If the first nine do not all reach 0.3, or `show_trgm` is empty, **stop and show the owner the table**; do not tune the threshold silently.
- **Files:** `ebagtask/settings.py`, `catalog/models.py`, `catalog/migrations/0003_search_support.py`.

### Commit 4. `Add product search with typo tolerance`

- Write `SearchProductsTests` first and run it: it must fail because `catalog.search` does not exist.
- Write `catalog/search.py` and `Category.subtree_ids()`; run until green.
- **Check:** `docker compose exec web python manage.py test` passes, old tests included.
- **Files:** `catalog/search.py`, `catalog/models.py`, `catalog/tests/test_search.py`.

### Commit 5. `Expose search at /api/products/search/`

- Add `ProductSearchAPITests` first and run it: it must fail because `product-search` cannot be reversed.
- Add the params serializer and the `search` action; run until green.
- **Check:** the whole suite passes; `curl -G localhost:8000/api/products/search/ --data-urlencode "q=ябалка"` returns apple products, and so does `q=aple`.
- **Files:** `catalog/serializers.py`, `catalog/views.py`, `catalog/tests/test_search.py`.

### Commit 6. `Document Bulgarian fields and the search endpoint`

- `README.md`:
  - Remove the two "search is the next step" remarks.
  - Say that products and categories carry English and Bulgarian text (`title_bg`, `description_bg`, `name_bg`), that the Bulgarian fields are optional, and that the seed has both.
  - Add the endpoint to the API table, the parameter table from this plan, and three curl examples (a typo in Cyrillic, a price range with a category, an ordering).
  - Say how to try it in the browser: open `/api/products/search/?q=ябалка` and change the parameters in the address bar; the products page links to it under "Extra Actions". There is no search bar: this is an API, and a storefront would own that.
  - Design decisions: how a word matches, both titles searched, the 0.3 threshold, where it came from and why it is set in `settings.py`, and the index table from this plan with the reason for each index.
  - A new section, **Options considered and not chosen**, one short paragraph each with the reason:
    - *Substring match only*: simplest, but no typo tolerance, which is required.
    - *Postgres full-text search*: no Bulgarian configuration exists in Postgres, partial words find nothing, and SKUs fit it poorly.
    - *Elasticsearch now*: the closest to Algolia and it has a Bulgarian analyzer, but it adds a third container, an index to keep in sync with Postgres, and tests that need it running. Kept as a possible later branch.
    - *A hosted engine such as Algolia*: what eBag itself uses; a paid external service is out of place in a take-home.
    - *`django-filter`*: would replace the hand-written parameter validation and the simple filters with library declarations, while the typo matching stays custom code either way. A new dependency for no new behaviour.
    - *A transliterated Latin column*: would let "yabalka" find "Ябълка". Not built; separate English and Bulgarian columns cover the two real languages of the catalog.
    - *A Bulgarian-only catalog*: simpler, but the source data has both languages and the English text was already in use.
    - *Category counts ("facets")*: an Algolia feature, cut to keep the response and the scope small.
    - *Scoring every product with a threshold constant in the code*: the threshold would sit next to the search code, but Postgres cannot use an index for "score at least 0.3", so every search reads the whole table.
    - *A GiST index with nearest-first ordering (`<->`)*: good for "the ten closest names" on its own, but it compares against the whole title and does not combine with the filters and several words.
  - **Performance**: the two measured times from the check below, with and without the trigram indexes, and a note that the test data is the seed repeated, so the numbers are indicative.
  - Known limits: letters swapped inside a word and typos in words of three letters or fewer are often missed; words shorter than three letters cannot use the trigram indexes; a near miss can be a different word (`банани` also brings `Баница`, last); Bulgarian typed in Latin letters does not match; no grammar, word forms match only by resemblance; descriptions are not searched; `name_bg` is not unique; five extra indexes make product writes a little slower.
  - Future work: Elasticsearch, whose built-in Bulgarian analyzer handles word forms, replacing `search_products()`; highlighting; hiding inactive products.
- `CLAUDE.md`: one line under Layout for `catalog/search.py`; under Conventions: search behaviour lives in `search_products()` and every change to it needs a unit test in `catalog/tests/test_search.py`; English text lives in `title` / `description` / `name` and Bulgarian in the `_bg` columns; never commit `PLAN_SEARCH.md`.
- **Check:** each curl example in the README was run and returns what the text says.
- **Check, measuring speed:** time the search on 100,000 products, with the indexes and then without them, keeping nothing. The transaction is rolled back, so the catalog stays at 50 and the indexes come back. The word is a misspelling of "канела", which only 3 of the 50 seed products contain; an apple word would match almost every row and say nothing about the indexes.
  ```sql
  SET pg_trgm.strict_word_similarity_threshold = 0.3;
  BEGIN;
  INSERT INTO catalog_product (title, title_bg, description, description_bg, image, sku, price_in_cents, category_id, is_active, in_stock, created_at, updated_at)
  SELECT title, title_bg, description, description_bg, image, sku || '-' || n, price_in_cents, category_id, is_active, in_stock, now(), now()
  FROM catalog_product, generate_series(1, 2000) AS n;
  ANALYZE catalog_product;

  EXPLAIN ANALYZE
  SELECT id FROM catalog_product
  WHERE upper(title) LIKE upper('%кънела%') OR upper(title_bg) LIKE upper('%кънела%') OR upper(sku) LIKE upper('%кънела%')
     OR title %>> 'кънела' OR title_bg %>> 'кънела'
  ORDER BY greatest(strict_word_similarity('кънела', title), strict_word_similarity('кънела', title_bg)) DESC, id
  LIMIT 20;

  DROP INDEX product_title_trgm, product_title_bg_trgm, product_title_upper_trgm, product_title_bg_upper_trgm, product_sku_upper_trgm;
  -- run the same EXPLAIN ANALYZE again
  ROLLBACK;
  ```
  The first plan should show bitmap scans on the trigram indexes and the second a sequential scan. If the first plan does not use the indexes, report that instead of a speed-up. Put both execution times in the README as measured on this machine, not as a guarantee.
- **Files:** `README.md`, `CLAUDE.md`.

## Final verification

1. `docker compose exec web python manage.py test` passes: the 12 existing tests, the Bulgarian-fields test and the search tests.
2. `git log --oneline` shows the seven new commits with no attribution lines; `git status --short` shows only untracked `.claude/`; `PLAN.md` is unchanged and `PLAN_SEARCH.md` is untracked and ignored; nothing was pushed.
3. On the seeded catalog:
   - `q=ябалка` and `q=aple` both return apple products, and `q=ябълки` puts the titles containing "Ябълки" first.
   - `q=сок&max_price=2` returns only products priced up to 2.00 with "Сок" in the Bulgarian title.
   - `category=<id of Drinks>` returns the 16 products under its four subcategories.
   - `min_price=5&max_price=1` returns 400.
4. The browsable API at `http://localhost:8000/api/products/search/?q=ябълка` renders, and `/admin/` shows the Bulgarian fields.
5. Report to the owner: what was committed, the real similarity table from commit 3, the two measured search times and whether the indexes were used, and anything that differed from this plan.
