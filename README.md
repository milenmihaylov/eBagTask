# eBag task: product catalog service

A small Django service for an e-commerce catalog. It stores products and categories in PostgreSQL and exposes them through a REST API (Django REST Framework) and the Django admin. Products and categories carry English and Bulgarian text, and a search endpoint finds products by name or SKU and tolerates misspellings. Anyone can read; only staff users can create, change or delete.

## Run it

You need Docker with the compose plugin.

```bash
cp .env.example .env
docker compose up --build
```

In a second terminal:

```bash
docker compose exec web python manage.py migrate
docker compose exec web python manage.py createsuperuser
docker compose exec web python manage.py seed_catalog
```

Migrations are not run automatically when the container starts. `seed_catalog` loads 50 demo products with images in 16 categories, each with English and Bulgarian text; it is safe to run again.

Then open:

- http://localhost:8000/api/ for the browsable API
- http://localhost:8000/admin/ for the admin
- http://localhost:8000/search/ for a demo page that calls the search API

## API

| Endpoint | Methods | Who |
|---|---|---|
| `/api/categories/` | `GET` | anyone |
| `/api/categories/` | `POST` | staff |
| `/api/categories/{id}/` | `GET` | anyone |
| `/api/categories/{id}/` | `PUT`, `PATCH`, `DELETE` | staff |
| `/api/products/` | `GET` | anyone |
| `/api/products/` | `POST` | staff |
| `/api/products/{id}/` | `GET` | anyone |
| `/api/products/{id}/` | `PUT`, `PATCH`, `DELETE` | staff |
| `/api/products/search/` | `GET` | anyone |
| `/api/auth/token/` | `POST` | anyone with a username and password |

Lists are paginated: `?page=2` and `?page_size=50` (20 by default, 100 at most). The response has `count`, `next`, `previous` and `results`.

Products have `title` and `description` in English, and `title_bg` and `description_bg` in Bulgarian. Categories have `name` and `name_bg`. The Bulgarian fields are optional.

List products:

```bash
curl "http://localhost:8000/api/products/?page=1&page_size=5"
```

Get a token for a staff user:

```bash
curl -X POST http://localhost:8000/api/auth/token/ \
  -d "username=admin" -d "password=admin"
# {"token":"..."}
export TOKEN=...
```

Create a product with JSON. `price` is a decimal string and `category` is a category id:

```bash
curl -X POST http://localhost:8000/api/products/ \
  -H "Authorization: Token $TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"sku": "DEMO-1", "title": "Demo apple", "price": "1.99", "category": 2}'
```

Upload an image with a multipart `PATCH` (use the `id` from the response above):

```bash
curl -X PATCH http://localhost:8000/api/products/51/ \
  -H "Authorization: Token $TOKEN" \
  -F "image=@catalog/seed_data/images/918510.jpg"
```

Delete it:

```bash
curl -X DELETE http://localhost:8000/api/products/51/ \
  -H "Authorization: Token $TOKEN"
```

## Search

`GET /api/products/search/` finds products. Every parameter is optional, and they combine.

| Parameter | Value | Meaning |
|---|---|---|
| `q` | text, up to 100 characters | Every word must match a title or the SKU; misspellings of title words are tolerated |
| `min_price`, `max_price` | decimal, e.g. `2.50` | Inclusive price range |
| `category` | category id | Products in that category or any category below it |
| `in_stock` | `true` / `false` | |
| `ordering` | `price`, `-price`, `title`, `-title`, `title_bg`, `-title_bg`, `-created_at` | Default: closeness when `q` is given, otherwise `id` |
| `page`, `page_size` | as on the lists | |

A search word matches a product when any of these is true:

- it is part of the English or the Bulgarian title, ignoring case (`ябълк` finds "Ябълка", `appl` finds "Apple");
- it is part of the SKU;
- it is close enough to a whole word in either title (`ябалка` finds "Ябълка", `aple` finds "Apple").

Every word in `q` must match, and different words may match in different languages (`juice морков`). Results come closest first, so exact words are ahead of near misses.

A bad value returns 400 and names the parameter, for example when `min_price` is greater than `max_price`. Unknown parameters are ignored. The response has the same shape and product fields as the product list.

To try it without typing URLs, open http://localhost:8000/search/. It is a demo page with one field per parameter. It calls the endpoint and shows the request and the JSON response exactly as the API returns it. Empty fields are not sent. It is one HTML template with a little JavaScript, not a storefront.

The endpoint also has its own browsable API page at http://localhost:8000/api/products/search/?q=ябалка, linked from the products page under "Extra Actions".

A misspelled Bulgarian word:

```bash
curl -G http://localhost:8000/api/products/search/ \
  --data-urlencode "q=ябалка"
```

A word with a category and a price range. Category 1 is "Drinks" in the seed data, and its subcategories are included:

```bash
curl -G http://localhost:8000/api/products/search/ \
  --data-urlencode "q=сок" -d "category=1" -d "min_price=1" -d "max_price=2"
```

English works the same way; here the most expensive come first:

```bash
curl -G http://localhost:8000/api/products/search/ \
  --data-urlencode "q=juice" -d "ordering=-price" -d "page_size=3"
```

## Tests

```bash
docker compose exec web python manage.py test
```

The search tests are in `catalog/tests/test_search.py`: unit tests of `search_products()` and tests of the endpoint.

## Design decisions

- **Price in cents.** The database stores `price_in_cents` as an integer, so sums and comparisons are exact. The API and the admin read and write `price` as a decimal string such as `"12.99"`. Float is never used for money.
- **SKU is a string.** Real SKUs have leading zeros (`036679`). It is unique, and a duplicate returns 400.
- **Protected foreign keys.** A product's category and a category's parent both use `on_delete=PROTECT`, so deleting a category never silently deletes products. Deleting a category that still has products or subcategories returns 409 Conflict.
- **Category names are unique** across the whole table, parent or child. The cost is that two branches cannot both have a child called "Other". Dropping the rule later is a one-line change; adding it to existing data would be the hard direction.
- **No category loops.** A category cannot become its own ancestor. The serializer and the admin both use `Category.creates_cycle()`, and a database check forbids a category being its own parent.
- **Real delete.** `DELETE` removes the row, and a signal removes the product's image file after the transaction commits. `is_active` is stored but nothing acts on it yet.
- **Pagination.** Page-number pagination on both lists, ordered by `id` so pages are stable.
- **No N+1 queries.** A list endpoint runs a fixed number of queries however many rows it returns. The product list joins the category with `select_related` and costs two queries: the count and the page. A test asserts this.
- **Auth.** Token and session authentication. Token comes first so that an anonymous write gets 401; with session first it would be 403. Reads are public and writes need `is_staff`, through one permission class set as the DRF default.
- **Plain `/api/` URLs,** no version prefix, and no slugs: this is a backend API and products already have a readable unique key, the SKU.
- **Two languages in separate columns.** The existing columns hold the English text and the `_bg` columns the Bulgarian. The Bulgarian columns are optional, so a product can exist before it is translated.

### Search

- **Search runs in PostgreSQL.** eBag's storefront search is served by Algolia, a hosted search engine that the browser calls directly. This service does a small version of the same idea inside PostgreSQL with the `pg_trgm` extension. There is no extra service, nothing to keep in sync with the database, and the tests need only PostgreSQL.
- **Typos are handled by trigram similarity.** Two words are compared by their three-letter pieces, which gives a score from 0 to 1. It is language-neutral, so Cyrillic and Latin behave the same. Scores measured on the seed data:

  | Typed | Meant | Score |
  |---|---|---|
  | `яблка` (letter missing) | ябълка | 0.44 |
  | `ябалка` (wrong letter) | ябълка | 0.40 |
  | `портокъл` | портокал | 0.50 |
  | `ягуда`, `сог` (short words) | ягода, сок | 0.33 |
  | `aple`, `carot`, `juce` | apple, carrot, juice | 0.57, 0.63, 0.38 |
  | `морокв` (letters swapped) | морков | 0.27 |
  | `шоколад`, `chocolate` (not in any title) | | 0.08, 0.15 |

- **The threshold is 0.3, set in `settings.py`.** At 0.3 the single-typo cases above match and unrelated words do not. The indexed similarity operator reads the threshold from the database session, not from the query, so it is a connection option in `DATABASES`. PostgreSQL's own default is 0.5, which would miss most of the table above; a test checks that the connection reports 0.3.
- **Both titles are searched,** and the closer of the two counts for ordering. Descriptions are not searched.
- **A category filter includes its subcategories.** `Category.subtree_ids()` collects them with one query per level.
- **Indexes.** At 50 products PostgreSQL reads the whole table and ignores every index, because that is faster. They matter from the thousands up.

  | Index | Serves |
  |---|---|
  | B-tree on `price_in_cents` | the price range |
  | GIN trigram on `title` and on `title_bg` | "close to a word in the title" |
  | GIN trigram on `UPPER(title)`, `UPPER(title_bg)`, `UPPER(sku)` | "part of the title or SKU". Django's `icontains` compares upper-cased text, so the index must be on the upper-cased column |

  Every way a word can match is indexed. One unindexed alternative would make PostgreSQL read every row. The category filter uses the foreign key index that already existed. There is no index for `in_stock` (two values) or for ordering by title or date.
- **Two queries per search,** the count and the page, like the product list. A test asserts this.
- **One function holds the matching.** `search_products()` in `catalog/search.py` builds the queryset; the view only validates the parameters and paginates. It is the one place a search engine would later replace.

### Options considered and not chosen

- **Substring match only.** The simplest option, but it has no typo tolerance, and users misspell.
- **PostgreSQL full-text search.** PostgreSQL has no Bulgarian text search configuration, partial words find nothing, and SKUs fit it poorly.
- **Elasticsearch now.** It is the closest to Algolia and has a Bulgarian analyzer. It also adds a third container, an index to keep in sync with PostgreSQL, and tests that need it running. It stays a possible later step.
- **A hosted engine such as Algolia.** It is what eBag itself uses. A paid external service is out of place in a take-home task.
- **`django-filter`.** It would replace the hand-written parameter validation and the simple filters with library declarations, while the typo matching stays custom code either way. That is a new dependency for no new behaviour.
- **A transliterated Latin column.** It would let "yabalka" find "Ябълка". It was not built; separate English and Bulgarian columns cover the two real languages of the catalog.
- **A Bulgarian-only catalog.** Simpler, but the source data has both languages and the English text was already in use.
- **Category counts ("facets") in the response.** An Algolia feature, cut to keep the response and the scope small.
- **Scoring every product against a threshold constant in the code.** The threshold would sit next to the search code, but PostgreSQL cannot use an index for "score at least 0.3", so every search would read the whole table.
- **A GiST index with nearest-first ordering.** Good for "the ten closest names" on its own. It compares against the whole title and does not combine with the filters and several words.

### Search performance

Measured on the development machine with the seed repeated 2,000 times (100,050 products), searching for the misspelling "кънела", which matches 6,003 of them:

| | Time | How PostgreSQL ran it |
|---|---|---|
| With the trigram indexes | 80 ms | bitmap scans on all five trigram indexes |
| Without them | 415 ms | read every row, on three parallel processes |

The test data is repetitive and this is one machine, so read the numbers as an indication, not a guarantee. On the 50 demo products the same query takes under a millisecond without using any index.

## Known limits

- Image uploads have no size limit.
- The container runs Django's development server. A real deployment would add gunicorn, collected static files, a non-root user and password validators (they are switched off here so short demo passwords work).
- Django serves uploaded media itself only when `DEBUG` is on. Production would use object storage or a web server.
- Replacing a product's image leaves the old file behind.
- All seed products are in stock, because every one was available in the source data. To demo an out-of-stock product, untick one in the admin.
- The container runs as root, so files it creates in the project folder (`media/`) are owned by root on Linux. Remove them with `docker compose exec web rm -rf media`.
- Search misses some typos: letters swapped inside a word ("морокв"), and most typos in words of three letters or fewer.
- A near miss can be a different word: "банани" also returns "Баница", in last place.
- Bulgarian typed in Latin letters ("yabalka") does not match.
- Search has no grammar. Other forms of a word match only when they look alike ("ябълки" finds "Ябълка").
- Only titles and the SKU are searched, not descriptions, and search does not look at `is_active`.
- Search words shorter than three letters cannot use the trigram indexes.
- The five trigram indexes make product writes a little slower.
- `name_bg` is not unique; only the English category name is.
- Enabling `pg_trgm` needs a database user that may create extensions. The container's user can; on PostgreSQL 13 and later an ordinary database owner can too.

## Future work

- **Elasticsearch,** if the catalog or the traffic outgrows PostgreSQL. Its built-in Bulgarian analyzer understands word forms. It would replace `search_products()`.
- Highlighting the matched words, and hiding inactive products from search.
- **Soft delete through `PATCH`.** Deactivate a product with `PATCH /api/products/{id}/` and `{"is_active": false}`, reactivate with `true`. To make the flag a real soft delete, anonymous reads would hide inactive products (404 on detail) and search would exclude them by default. A dedicated endpoint becomes right once deactivating has side effects or needs a different permission.
- **SKU unique among active products only,** with a partial unique index: `UniqueConstraint(fields=["sku"], condition=Q(is_active=True))`. The database enforces it, so two concurrent creates cannot race.
- API versioning, slugs, object storage for media, and throttling.
