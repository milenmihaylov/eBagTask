# eBag task: product catalog service

A small Django service for an e-commerce catalog. It stores products and categories in PostgreSQL and exposes them through a REST API (Django REST Framework) and the Django admin. Anyone can read; only staff users can create, change or delete. The search endpoint from `task_requirements.md` is the next step and is not part of this version yet.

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

Migrations are not run automatically when the container starts. `seed_catalog` loads 50 demo products with images in 16 categories; it is safe to run again.

Then open:

- http://localhost:8000/api/ for the browsable API
- http://localhost:8000/admin/ for the admin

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
| `/api/auth/token/` | `POST` | anyone with a username and password |

Lists are paginated: `?page=2` and `?page_size=50` (20 by default, 100 at most). The response has `count`, `next`, `previous` and `results`.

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

## Tests

```bash
docker compose exec web python manage.py test
```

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
- **How eBag does search.** eBag's storefront search is served by Algolia, a hosted search engine that the browser calls directly, with page-number pagination and facets on brand, origin and category. For this task the search will run in PostgreSQL through the Django ORM, which is the right size for the scope. At production scale a dedicated search engine is the path.

## Known limits

- Image uploads have no size limit.
- The container runs Django's development server. A real deployment would add gunicorn, collected static files, a non-root user and password validators (they are switched off here so short demo passwords work).
- Django serves uploaded media itself only when `DEBUG` is on. Production would use object storage or a web server.
- Replacing a product's image leaves the old file behind.
- All seed products are in stock, because every one was available in the source data. To demo an out-of-stock product, untick one in the admin.
- The container runs as root, so files it creates in the project folder (`media/`) are owned by root on Linux. Remove them with `docker compose exec web rm -rf media`.

## Future work

- **Search and filtering** of products by name or SKU, price range and category. This is the next step, with unit tests.
- **Soft delete through `PATCH`.** Deactivate a product with `PATCH /api/products/{id}/` and `{"is_active": false}`, reactivate with `true`. To make the flag a real soft delete, anonymous reads would hide inactive products (404 on detail) and search would exclude them by default. A dedicated endpoint becomes right once deactivating has side effects or needs a different permission.
- **SKU unique among active products only,** with a partial unique index: `UniqueConstraint(fields=["sku"], condition=Q(is_active=True))`. The database enforces it, so two concurrent creates cannot race.
- API versioning, slugs, object storage for media, throttling, and a dedicated search engine at scale.
