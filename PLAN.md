# eBag task, step 1: Postgres, models, CRUD API, seed data

This plan is self-contained: an agent with no prior context can implement it from this file alone. Part A is the design and the reasons. Part B is the code for every file. Part C is the seed data. Part D is the order of work, the commit plan and verification.

---

# Part A. Design

## Context

Interview take-home: a Django service for products and categories (`task_requirements.md` in the repo root).
The repo today is a bare `django-admin startproject` scaffold: Django 6.1.4, Python 3.14.8 in `.venv`, SQLite, no apps, no DRF. Project package is `ebagtask/`; an empty `templates/` directory exists and stays.

This plan covers everything except the search endpoint, which is the next step and gets its own plan and the required unit tests.

Decisions the owner made: pip with pip-tools, Django's built-in `TestCase`, Session + Token auth, browsable API only (no Swagger), page-number pagination, plain `/api/` URLs with no version, real `DELETE`, two-level seed categories, category names unique across the whole table, no list filtering yet, seed data from an eBag search response, and a deliberately simple setup: `runserver` only, no gunicorn or whitenoise, no linter or formatter, no helper functions in settings. Git: seven small commits directly on `master`, no `Co-Authored-By` line, `PLAN.md` kept out of git, no push.

## How eBag does it (reference)

eBag's storefront search is not served by their own database: the browser calls **Algolia**, a hosted search engine, directly. From a captured response:

- **Pagination:** page-number style (`page` zero-based, `hitsPerPage`, `nbHits`, `nbPages`). Ours is the same type, one-based, with DRF's `count` / `next` / `previous` / `results`.
- **Filters:** facets on brand, country of origin and top-level category, plus a text query with highlighting.
- **Categories:** a hierarchy up to 4 levels deep; a product has one main category.

For this task the search will run in Postgres through the Django ORM, which is the right size for the scope. The README names a dedicated search engine as the path at production scale.

## Answers to the owner's questions

- **Title length:** `CharField(max_length=255)`. In Postgres the limit costs nothing in performance; it is purely validation.
- **Description:** `TextField(blank=True, null=True)`. `CharField` is `varchar(n)` with a length the database enforces; `TextField` is unbounded `text`. Same storage and speed in Postgres.
- **Image:** `ImageField` (needs Pillow), stored under `MEDIA_ROOT`. Django serves media only when `DEBUG` is on; production would use object storage or nginx.
- **Dropping a unique constraint later:** easy. One line in the model plus a generated migration, and Postgres drops it instantly. The hard direction is adding one to existing data, so starting strict is right.
- **`price_in_cents` integer:** exact, fast to compare and sum, simple range filters, same convention as payment providers. The costs: every boundary must convert, it assumes a 2-decimal currency, it cannot hold fractions of a cent, and it is less readable in raw SQL. `DecimalField` (Postgres `NUMERIC`) is also exact, so both are defensible.
- **`price` property:** `Decimal`, never `float`, with a getter and a setter so the API reads and writes `"12.99"`.
- **Slugs:** no. They serve SEO-friendly storefront URLs; this is a backend API and products already have a human-readable unique key (SKU).
- **`on_delete=PROTECT`:** refuse to delete a row while other rows point at it. `CASCADE` would silently wipe every product in a deleted category.
- **Why no API version prefix:** the owner prefers plain `/api/`. Versioning is listed as future work.

## Design decisions

| Topic | Decision |
|---|---|
| App name | `catalog` |
| Delete | `DELETE /api/products/{id}/` really deletes the row. A `post_delete` signal removes the image file after the transaction commits, since Django leaves files behind. |
| `is_active` | A stored flag, default true, that staff can set through `PATCH` or the admin. Nothing acts on it in this step: inactive products are still visible to everyone. |
| SKU | `CharField(max_length=64, unique=True)`. A string, because real SKUs have leading zeros (`036679`). |
| Price | Stored as `price_in_cents` (`PositiveIntegerField`, which also gives a `>= 0` check in Postgres). Exposed as `price`, a decimal string, capped at 9 digits so it cannot overflow the integer column. |
| Product.category | Required, `on_delete=PROTECT`. |
| Category.parent | Nullable, `on_delete=PROTECT`, `related_name="children"`. Plain parent link, no tree library. The model does not cap depth; the seed data uses two levels. |
| Category name | Unique across all categories, parent or child (`unique=True`, owner's call). The cost: two branches cannot both have a child called, say, "Other". |
| Category cycles | `Category.creates_cycle()` is used by both the serializer and the model's `clean()` (so the admin is covered). A database check also forbids a category being its own parent. |
| Category delete | Hard delete; blocked with 409 Conflict if it has products or children. |
| Timestamps | `created_at`, `updated_at` on both models. |
| Image upload | Optional and nullable, multipart. No size limit (owner's call). |
| Description | Optional and nullable (`blank=True, null=True`, owner's call). The API returns `null` when it is not set. |
| Pagination | Page-number on both list endpoints, 20 per page, up to 100 with `?page_size=`. Default ordering by `id` so pages are stable. |
| Permissions | One `IsAdminOrReadOnly` class, set as the DRF default: safe methods are public, everything else needs `is_staff`. |
| Auth | Token first, then Session. Token first makes an anonymous write return 401 (Session first would return 403). |
| URLs | Plain `/api/`. |
| Filtering | None in this step. The admin keeps its built-in search box and sidebar filters. |
| Price index | Not added now. It belongs with the search query that needs it. |
| Tooling | pip-tools for pinned dependencies and nothing else: no ruff, no `pyproject.toml`, no format hook (owner's call). |
| Postgres | `postgres:17-alpine`; driver `psycopg[binary]` 3. |
| Settings | Three plain `os.environ` lines, no helper functions and no settings library. `.env.example` committed, `.env` ignored. Password validators are commented out so short demo passwords work. |
| Container | Kept simple (owner's call): one image that runs Django's `runserver`. No gunicorn, whitenoise, `collectstatic`, non-root user or `EXPOSE`. Compose keeps a database healthcheck so `web` waits for Postgres. Migrations are run by hand, not on container start. The README says what production would add. |

## N+1 queries

The rule: a list endpoint runs a fixed number of queries, however many rows it returns.

- **Product list and detail:** the serializer shows the category's id and name, so the queryset uses `select_related("category")`. A product list costs 2 queries: the pagination `COUNT` and the page.
- **Category list:** `parent` is returned as an id, which is already a column on the row. The serializer is flat (no nested children), so there is nothing to prefetch.
- **Admin:** `list_select_related` on both lists; `__str__` returns only the name.
- **Category cycle check:** one query per ancestor level, on writes only.
- **Proof:** a test with `assertNumQueries(2)` on the product list.

## Future work (documented in the README, not built now)

- **Soft delete through `PATCH`:** deactivate with `PATCH /api/products/{id}/` and `{"is_active": false}`; reactivate with `true`. No `/deactivate/` endpoint, because `is_active` is an attribute of the product and `PATCH` is already admin-only, reversible and safe to repeat. A dedicated action becomes right once deactivating has side effects (carts, search index, audit) or needs a different permission. To turn the flag into soft delete: anonymous reads hide inactive products (404 on detail), search excludes them by default.
- **SKU unique among active products only:** `UniqueConstraint(fields=["sku"], condition=Q(is_active=True))`, a partial unique index. It enforces the rule in the database, with no race between two concurrent creates.
- Search and filtering (next step), API versioning, slugs, object storage for media, throttling, a dedicated search engine at scale.

---

# Part B. Code

Every file below is new unless marked "replace" or "edit". Paths are relative to the repo root `/home/milen/PycharmProjects/eBagTask`.

## B1. Dependencies and ignore files

### `requirements.in`

```
Django>=6.1,<6.2
djangorestframework>=3.18,<3.19
psycopg[binary]>=3.3,<3.4
Pillow
```

`requirements.txt` is generated by `pip-compile requirements.in` (see Part D) and committed. Do not write it by hand.

No linter or formatter is set up (owner's call): no ruff, no `pyproject.toml`, no Claude Code hook.

### `.claude/settings.json` (edit: add the `attribution` block, keep the rest)

The owner does not want a `Co-Authored-By` line on commits. An empty `commit` value switches it off. The file stays untracked, as it is today.

```json
{
  "permissions": {
    "allow": [
      "Bash(docker compose ps *)",
      "Bash(docker compose logs *)"
    ]
  },
  "attribution": {
    "commit": ""
  }
}
```

### `.gitignore` (edit: append)

```
media/
PLAN.md
```

### `.dockerignore`

```
.git
.venv
.idea
.claude
.env
__pycache__
*.pyc
media
PLAN.md
```

## B2. Configuration and Docker

### `.env.example`

```
# Copy to .env. These values are for local development only.
DJANGO_DEBUG=1
DJANGO_SECRET_KEY=django-insecure-local-dev-only-change-me
DJANGO_ALLOWED_HOSTS=localhost,127.0.0.1

POSTGRES_DB=ebag
POSTGRES_USER=ebag
POSTGRES_PASSWORD=ebag-local-dev

# Used when Django runs on your machine, outside Docker. POSTGRES_PORT is also
# the host port the database container is published on. Inside Docker the web
# container always reaches the "db" service on 5432.
POSTGRES_HOST=localhost
POSTGRES_PORT=5432
```

### `ebagtask/settings.py` (replace)

This is the final state. Part D builds this file and `ebagtask/urls.py` up over three commits, so that every commit leaves a project that starts.

```python
"""Django settings for the ebagtask project.

Deployment-specific values come from environment variables; see .env.example.
"""

import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent

SECRET_KEY = os.environ["DJANGO_SECRET_KEY"]
DEBUG = os.environ.get("DJANGO_DEBUG") == "1"
ALLOWED_HOSTS = os.environ.get("DJANGO_ALLOWED_HOSTS", "localhost,127.0.0.1").split(",")


INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "rest_framework",
    "rest_framework.authtoken",
    "catalog",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "ebagtask.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

WSGI_APPLICATION = "ebagtask.wsgi.application"


DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": os.environ.get("POSTGRES_DB", "ebag"),
        "USER": os.environ.get("POSTGRES_USER", "ebag"),
        "PASSWORD": os.environ.get("POSTGRES_PASSWORD", ""),
        "HOST": os.environ.get("POSTGRES_HOST", "localhost"),
        "PORT": os.environ.get("POSTGRES_PORT", "5432"),
    }
}


# Password validation is switched off to keep the demo simple: short admin
# passwords are accepted. Re-enable before any real deployment.
# AUTH_PASSWORD_VALIDATORS = [
#     {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
#     {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
#     {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
#     {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
# ]


LANGUAGE_CODE = "en-us"
TIME_ZONE = "UTC"
USE_I18N = True
USE_TZ = True


STATIC_URL = "static/"

# Uploaded product images. Django serves these itself only when DEBUG is on;
# in production they belong in object storage or behind a web server.
MEDIA_URL = "media/"
MEDIA_ROOT = BASE_DIR / "media"


REST_FRAMEWORK = {
    # Token first: an anonymous write then gets 401 with a WWW-Authenticate
    # header. With SessionAuthentication first it would be 403.
    "DEFAULT_AUTHENTICATION_CLASSES": [
        "rest_framework.authentication.TokenAuthentication",
        "rest_framework.authentication.SessionAuthentication",
    ],
    # Safe default: a new view is read-only for the public unless it says otherwise.
    "DEFAULT_PERMISSION_CLASSES": ["catalog.permissions.IsAdminOrReadOnly"],
    "DEFAULT_PAGINATION_CLASS": "catalog.pagination.DefaultPagination",
}
```

Notes:
- `SECRET_KEY` has no fallback in code: the app refuses to start without `DJANGO_SECRET_KEY`. `.env.example` supplies a dev value.
- The `MAILERS` block Django 6.1 generated is removed. The service sends no email, and Django 6.1 only warns about a missing `MAILERS` when mail is actually sent.

### `ebagtask/urls.py` (replace)

```python
from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.urls import include, path
from rest_framework.authtoken.views import obtain_auth_token

urlpatterns = [
    path("admin/", admin.site.urls),
    path("api/auth/token/", obtain_auth_token, name="api-token"),
    path("api/", include("catalog.urls")),
    # Login and logout views for the browsable API.
    path("api-auth/", include("rest_framework.urls")),
]

# static() returns an empty list unless DEBUG is on.
urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
```

### `Dockerfile`

```dockerfile
FROM python:3.14-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

CMD ["python", "manage.py", "runserver", "0.0.0.0:8000"]
```

`PYTHONUNBUFFERED` makes log lines show up in `docker compose logs` immediately; `PYTHONDONTWRITEBYTECODE` stops `__pycache__` folders appearing in the bind-mounted project.

### `docker-compose.yml`

```yaml
services:
  db:
    image: postgres:17-alpine
    env_file: .env
    volumes:
      - postgres_data:/var/lib/postgresql/data
    ports:
      - "127.0.0.1:${POSTGRES_PORT:-5432}:5432"
    # Lets "web" wait until Postgres really accepts connections.
    healthcheck:
      test: ["CMD-SHELL", "pg_isready -U $${POSTGRES_USER} -d $${POSTGRES_DB}"]
      interval: 5s
      timeout: 3s
      retries: 10

  web:
    build: .
    env_file: .env
    environment:
      POSTGRES_HOST: db
      POSTGRES_PORT: "5432"
    volumes:
      - .:/app
    ports:
      - "127.0.0.1:8000:8000"
    depends_on:
      db:
        condition: service_healthy

volumes:
  postgres_data:
```

- The web container runs the image's command, `runserver`. Migrations are not run on start; run `docker compose exec web python manage.py migrate` yourself.
- The healthcheck stays (owner's call after discussion). Plain `depends_on` only starts `db` first; it does not wait for Postgres to accept connections, and `runserver` can then hit a connection error on a cold first start and sit idle. With `condition: service_healthy`, `docker compose up` works first time. `$$` is how compose escapes `$`, so the variables are read inside the container.
- The container runs as root (no `user:` line, owner's call). On Linux that means files it creates inside the bind-mounted project are owned by root. Two places are affected: `media/` (git-ignored; remove it with `docker compose exec web rm -rf media` if needed) and any migration generated inside the container. To keep migration files owned by you, generate them with the host venv (see Part D, step 4).
- Uploaded media lands in `./media` on the host through the bind mount (git-ignored).

## B3. The `catalog` app

Create with `python manage.py startapp catalog`, then delete the generated `catalog/tests.py` and `catalog/views.py` stubs' contents in favour of the files below. `catalog/tests/` is a package (`catalog/tests/__init__.py` is empty).

### `catalog/apps.py` (replace)

```python
from django.apps import AppConfig


class CatalogConfig(AppConfig):
    name = "catalog"

    def ready(self):
        from . import signals  # imported for its side effect: registers the signal handlers
```

### `catalog/models.py` (replace)

```python
from decimal import ROUND_HALF_UP, Decimal

from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import F, Q

CENT = Decimal("0.01")


def to_cents(amount: Decimal) -> int:
    """Convert a decimal amount (12.99) to whole cents (1299)."""
    return int((Decimal(amount) * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


class Category(models.Model):
    # Unique across the whole table, whether the category is a parent or a child.
    name = models.CharField(max_length=255, unique=True)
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


class Product(models.Model):
    title = models.CharField(max_length=255)
    description = models.TextField(blank=True, null=True)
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

    def __str__(self):
        return f"{self.title} ({self.sku})"

    @property
    def price(self) -> Decimal:
        return (Decimal(self.price_in_cents) / 100).quantize(CENT)

    @price.setter
    def price(self, value: Decimal) -> None:
        self.price_in_cents = to_cents(value)
```

The `price` setter is what lets the serializer and the admin form write `price`: Django's `Model(**kwargs)` and DRF's `setattr` on update both accept a property that has a setter.

### `catalog/signals.py`

```python
from django.db import transaction
from django.db.models.signals import post_delete
from django.dispatch import receiver

from .models import Product


@receiver(post_delete, sender=Product)
def delete_product_image(sender, instance, **kwargs):
    """Remove the image file once the product row is really gone.

    Django does not delete files when a row is deleted. Waiting for the commit
    means a rolled-back delete does not leave a product without its image.
    """
    image = instance.image
    if image:
        transaction.on_commit(lambda: image.storage.delete(image.name))
```

### `catalog/permissions.py`

```python
from rest_framework.permissions import SAFE_METHODS, BasePermission


class IsAdminOrReadOnly(BasePermission):
    """Anyone may read; only staff users may create, update or delete."""

    def has_permission(self, request, view):
        if request.method in SAFE_METHODS:
            return True
        return bool(request.user and request.user.is_staff)
```

### `catalog/pagination.py`

```python
from rest_framework.pagination import PageNumberPagination


class DefaultPagination(PageNumberPagination):
    page_size = 20
    page_size_query_param = "page_size"
    max_page_size = 100
```

### `catalog/exceptions.py`

```python
from rest_framework import status
from rest_framework.exceptions import APIException


class Conflict(APIException):
    status_code = status.HTTP_409_CONFLICT
    default_detail = "The request conflicts with the current state of the resource."
    default_code = "conflict"
```

### `catalog/serializers.py`

```python
from decimal import Decimal

from rest_framework import serializers

from .models import Category, Product


class CategorySerializer(serializers.ModelSerializer):
    class Meta:
        model = Category
        fields = ["id", "name", "parent", "created_at", "updated_at"]

    def validate_parent(self, parent):
        if self.instance is not None and self.instance.creates_cycle(parent):
            raise serializers.ValidationError("A category cannot be its own ancestor.")
        return parent


class ProductSerializer(serializers.ModelSerializer):
    # Read and written as a decimal string ("12.99"); stored as price_in_cents
    # through Product.price. Nine digits keeps the value inside the integer column.
    price = serializers.DecimalField(max_digits=9, decimal_places=2, min_value=Decimal("0"))
    category_name = serializers.CharField(source="category.name", read_only=True)

    class Meta:
        model = Product
        fields = [
            "id",
            "sku",
            "title",
            "description",
            "image",
            "price",
            "category",
            "category_name",
            "in_stock",
            "is_active",
            "created_at",
            "updated_at",
        ]
```

Notes for the reviewer:
- The duplicate checks come for free: `unique=True` on `Product.sku` and `Category.name` makes DRF add a `UniqueValidator` to each, which returns 400.
- `parent` is optional and nullable in the API because the model field is `null=True, blank=True`; leaving it out creates a root category.

### `catalog/views.py` (replace)

```python
from django.db.models import ProtectedError
from rest_framework import viewsets

from .exceptions import Conflict
from .models import Category, Product
from .serializers import CategorySerializer, ProductSerializer


class CategoryViewSet(viewsets.ModelViewSet):
    """Categories. Reading is public; writing needs a staff user."""

    queryset = Category.objects.all()
    serializer_class = CategorySerializer

    def perform_destroy(self, instance):
        try:
            instance.delete()
        except ProtectedError as exc:
            raise Conflict(
                "This category still has products or subcategories. Move or delete them first."
            ) from exc


class ProductViewSet(viewsets.ModelViewSet):
    """Products. Reading is public; writing needs a staff user."""

    # select_related: the serializer reads category.name, so join it once
    # here and avoid one extra query per product.
    queryset = Product.objects.select_related("category")
    serializer_class = ProductSerializer
```

Permissions and pagination come from the `REST_FRAMEWORK` defaults in settings.

### `catalog/urls.py`

```python
from rest_framework.routers import DefaultRouter

from . import views

router = DefaultRouter()
router.register("categories", views.CategoryViewSet)
router.register("products", views.ProductViewSet)

urlpatterns = router.urls
```

The router derives the URL names `category-list`, `category-detail`, `product-list`, `product-detail`.

### `catalog/admin.py` (replace)

```python
from django import forms
from django.contrib import admin
from django.utils.html import format_html

from .models import Category, Product


@admin.register(Category)
class CategoryAdmin(admin.ModelAdmin):
    list_display = ("name", "parent")
    list_select_related = ("parent",)
    search_fields = ("name",)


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
        "sku",
        "description",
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
    search_fields = ("title", "sku")

    @admin.display(description="Image")
    def thumbnail(self, obj):
        if not obj.image:
            return "-"
        return format_html('<img src="{}" alt="" style="height: 48px;">', obj.image.url)

    @admin.display(description="Price", ordering="price_in_cents")
    def price_display(self, obj):
        return obj.price
```

### `catalog/migrations/0001_initial.py`

Generated with `python manage.py makemigrations catalog`. Do not write it by hand. Review that it contains both models, `unique=True` on the category name and on the SKU, and the check constraint.

## B4. Seed command

### `catalog/management/__init__.py` and `catalog/management/commands/__init__.py`

Both empty.

### `catalog/management/commands/seed_catalog.py`

```python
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
                    # Category names are unique, so the name alone is the key.
                    parent, _ = Category.objects.get_or_create(name=path[0])
                    categories[path], _ = Category.objects.get_or_create(
                        name=path[1], defaults={"parent": parent}
                    )

                # Keyed on SKU, so a second run updates the same row. is_active
                # is not in defaults: the seed never reactivates a product.
                product, was_created = Product.objects.update_or_create(
                    sku=item["sku"],
                    defaults={
                        "title": item["title"],
                        "description": item["description"],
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
```

### `catalog/seed_data/catalog.json`

See Part C.

### `catalog/seed_data/images/<sku>.jpg`

50 JPEG files downloaded once from the `image_url` values in `catalog.json` (see Part D, step 6) and committed. One URL was checked and returns `200 image/jpeg`, about 17 KB.

## B5. Tests

### `catalog/tests/__init__.py`

Empty.

### `catalog/tests/test_api.py`

```python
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
```

Twelve tests. They are smoke tests for this step; the search tests come with the search plan.

## B6. Docs

### `CLAUDE.md`

````markdown
# eBag task

Django 6.1 + Django REST Framework service for an e-commerce catalog (products and categories) on PostgreSQL. Interview take-home; requirements are in `task_requirements.md`.

## Commands

```bash
cp .env.example .env                                   # first time only
docker compose up --build                              # db + web on http://localhost:8000
docker compose exec web python manage.py migrate       # not run automatically
docker compose exec web python manage.py test          # run tests
docker compose exec web python manage.py seed_catalog  # load demo data (idempotent)
docker compose exec web python manage.py createsuperuser

# Generate migrations on the host, so the new file is owned by you and not by
# the container's root user (the database port is published on localhost):
set -a; . ./.env; set +a
.venv/bin/python manage.py makemigrations catalog
```

Dependencies: edit `requirements.in`, run `pip-compile requirements.in` (needs `pip install pip-tools`),
then `pip install -r requirements.txt`. Never edit `requirements.txt` by hand.

## Layout

- `ebagtask/` project settings and root URLs. Settings read environment variables only.
- `catalog/` the only app: models, serializers, views, admin, `seed_catalog` command, tests.
- `catalog/seed_data/` demo products (`catalog.json`) and their images.

## Conventions

- Money is stored as integer cents in `price_in_cents`; the API and admin use `price` (Decimal). Never use float for money.
- Reads are public; writes need a staff user (`catalog.permissions.IsAdminOrReadOnly`, the DRF default).
- List endpoints are paginated and must run a fixed number of queries: use `select_related` / `prefetch_related` and add an `assertNumQueries` test.
- Foreign keys use `on_delete=PROTECT`; a blocked delete returns 409 through `catalog.exceptions.Conflict`.
- Tests use Django's `TestCase` / DRF's `APITestCase`, not pytest.
- Keep it simple: this is a demo the owner must explain line by line. Do not add hardening, tooling, abstractions or dependencies that were not asked for; ask first.
- Host-side `manage.py` commands need the environment loaded first (`set -a; . ./.env; set +a`).
- Commit only when asked, and never push without being asked. Small commits, one concern each; stage files by path, never `git add -A`. No `Co-Authored-By` or other AI attribution lines.
- Never commit `.env`, `media/` or `PLAN.md`.
````

### `README.md`

Sections, in this order. Prose is written at implementation time; the facts are fixed here.

1. **What it is:** one paragraph.
2. **Run it:** `cp .env.example .env`, `docker compose up --build`, `docker compose exec web python manage.py migrate`, `docker compose exec web python manage.py createsuperuser`, `docker compose exec web python manage.py seed_catalog`. Then the URLs: `/api/`, `/admin/`.
3. **API:** table of endpoints (`/api/categories/`, `/api/categories/{id}/`, `/api/products/`, `/api/products/{id}/`, `/api/auth/token/`), who may call each, and curl examples: list products, get a token, create a product with JSON, upload an image with multipart `PATCH`, delete.
4. **Tests:** `docker compose exec web python manage.py test`.
5. **Design decisions:** the table from Part A, as prose bullets: price in cents, PROTECT and 409, category name uniqueness and cycle rule, pagination, N+1 rule, auth choice, how eBag does search (Algolia) versus this service.
6. **Known limits:** image uploads have no size limit; the container runs Django's development server, so a real deployment would add gunicorn, collected static files, a non-root user and password validators; media is served by Django only in debug; replacing a product's image leaves the old file behind; all seed products are in stock because the source data was.
7. **Future work:** the list from Part A.

---

# Part C. Seed data

### `catalog/seed_data/catalog.json`

Fifty products from one eBag search response (query "ябълки", page 3 of 6). Mapping: `product_code` to `sku`, `name_en` to `title`, `description_en` with HTML removed to `description`, `price_eur` to `price`, `is_available` to `in_stock`, the first two English category levels to `category`, `product_image_absolute_url` to `image_url`. Nothing else from the response is kept; in particular its personalisation block is not copied anywhere.

`image_url` records where each image came from and is used once by the download step. The seed command ignores it.

```json
{
  "source": "ebag.bg product search, English fields, prices in EUR",
  "products": [
    {"sku": "918510", "title": "Mousse Queen`s Apple, Strawberry, Carrot and Banana No Added Sugar", "description": "Mousse Queen`s Apple, Strawberry, Carrot and Banana No Added Sugar", "price": "1.22", "in_stock": true, "category": ["Drinks", "Juices and nectars"], "image_url": "https://ebag.bg/products/images/143925/200"},
    {"sku": "921242", "title": "Organic Puree Pureo Baby Apple, Pear and Avovado 6m+", "description": "Created from the finest organic ingredients, this smooth blend combines the juicy sweetness of apples, the natural sweetness of pears and the creamy texture of avocado. This nutrient-rich combination is full of vitamins, healthy fats and fibre that support your baby's brain development, heart health and digestive system. The innovative cold pasteurisation process (HPP) ensures that the vital vitamins and minerals, freshness and natural tastes of the ingredients are preserved during preservation, guaranteeing high-quality food for your baby.", "price": "3.37", "in_stock": true, "category": ["Organic", "Organic foods for children"], "image_url": "https://ebag.bg/products/images/186771/200"},
    {"sku": "116737", "title": "Puree Bebelan Milk Porridge Apples and Prunes with Buckwheat", "description": "For children after the fifth month. It contains gluten. It contains milk protein. No Added Sugar", "price": "1.25", "in_stock": true, "category": ["For the baby and child", "Food and drink"], "image_url": "https://ebag.bg/products/images/72711/200"},
    {"sku": "915845", "title": "Cold Pressed Juice Freshko Apple, Carrot and Beetroot 100%", "description": "Cold Pressed Juice Freshko Apple, Carrot and Beetroot", "price": "1.12", "in_stock": true, "category": ["Drinks", "Juices and nectars"], "image_url": "https://ebag.bg/products/images/137687/200"},
    {"sku": "992640", "title": "Round Banitsa Bella with Apple and Cinnamon", "description": "Round Banitsa Bella with Apple and Cinnamon", "price": "8.00", "in_stock": true, "category": ["Frozen products", "Pastries and baking desserts"], "image_url": "https://ebag.bg/products/images/194901/200"},
    {"sku": "991946", "title": "Cyder Aspall Pip&Wild Apple 4%", "description": "Aspall Pip&Wild, cider with natural and fresh taste for Aspall was created in 1728 by Clement Chevalier in Aspall, Suffolk, England. There are two flavours (apple and raspberry)", "price": "3.76", "in_stock": true, "category": ["Drinks", "Cider, cocktails and mixes"], "image_url": "https://ebag.bg/products/images/184610/200"},
    {"sku": "926741", "title": "Lemonade Raw Brani Apple, Elderberry and Agave Syrup", "description": "Fruit Lemonade", "price": "1.45", "in_stock": true, "category": ["Drinks", "Juices and nectars"], "image_url": "https://ebag.bg/products/images/190552/200"},
    {"sku": "918508", "title": "Mousse Queen`s Apple, Mango and Banana No Added Sugar", "description": "Mousse Queen`s Apple, Mango and Banana No Added Sugar", "price": "1.22", "in_stock": true, "category": ["Drinks", "Juices and nectars"], "image_url": "https://ebag.bg/products/images/143923/200"},
    {"sku": "916128", "title": "Organic Juice Slancho from Apple 4m+", "description": "Organic Juice Slancho from Apple 4m+", "price": "1.30", "in_stock": true, "category": ["Organic", "Organic foods for children"], "image_url": "https://ebag.bg/products/images/138205/200"},
    {"sku": "918509", "title": "Mousse Queen`s Apple, Banana, Orange and Passion Fruit No Added Sugar", "description": "Mousse Queen`s Apple, Banana, Orange and Passion Fruit No Added Sugar", "price": "1.22", "in_stock": true, "category": ["Drinks", "Juices and nectars"], "image_url": "https://ebag.bg/products/images/143924/200"},
    {"sku": "925242", "title": "Nectar Sonda Carrot and Apple 43%", "description": "Nectar Sonda Carrot and Apple 43%", "price": "1.78", "in_stock": true, "category": ["Drinks", "Juices and nectars"], "image_url": "https://ebag.bg/products/images/185777/200"},
    {"sku": "905441", "title": "Fruit Snack Plasmon Pouch Apple with Blueberry 6m+", "description": "Fruit Pouch Apple and Blueberry is a product indicated from 6 months of age, unless otherwise advised by the Pediatrician. Fruit snack blended with Italian Apple, pocket-sized and resealable package. Spremi e Gusta snacks are perfect for any occasion and always at hand! Spremi, Gusta e Ricilami has all the quality of a 100% fruit snack: - With Italian Apple, Made in Italy. Blueberry of EU origin - only fruit sugars, with Vitamin C - without flavors - without colorants and preservatives, as required by law. The innovative packaging is easy to use and to take with you for your child's out-of-home snacks and it is completely recyclable.", "price": "1.32", "in_stock": true, "category": ["For the baby and child", "Food and drink"], "image_url": "https://ebag.bg/products/images/136502/200"},
    {"sku": "922527", "title": "Smoothie Raw Brani Strawberry, Apple and Banana", "description": "Smoothie Raw Brani Strawberry, Apple and Banana", "price": "3.40", "in_stock": true, "category": ["Drinks", "Juices and nectars"], "image_url": "https://ebag.bg/products/images/186287/200"},
    {"sku": "916130", "title": "Organic Juice Slancho form Apple and Plums 4m+ Sugar Free", "description": "Organic Juice Slancho form Apple and Plums 4m+ Sugar Free", "price": "1.30", "in_stock": true, "category": ["Organic", "Organic foods for children"], "image_url": "https://ebag.bg/products/images/138207/200"},
    {"sku": "918731", "title": "Organic Fruit Snack Plasmon Apple and Strawberry 6m+", "description": "Organic baby food, fruit breakfast in a pouch of homogenized apples and strawberries. The product is recommended from the 6th month, unless the pediatrician has recommended otherwise. Sterilized product: We do not use colorings and preservatives, according to the law on children's food. No added salt or starch. Made in Italy. GLUTEN FREE. IT-BIO-007 Store in a dry place away from heat sources.", "price": "1.48", "in_stock": true, "category": ["Organic", "Organic foods for children"], "image_url": "https://ebag.bg/products/images/144395/200"},
    {"sku": "905443", "title": "Fruit Snack Plasmon Pouch Apple with Strawberry 12m+", "description": "Fruit Pouch Apple with Strawberry is a product indicated from 12 months of age, unless otherwise advised by the Pediatrician. Fruit snack with Italian fruit, pocket-sized and resealable package. Spremi e Gusta snacks are perfect for any occasion and always at hand! Spremi, Gusta e Ricilami has all the quality of a 100% fruit snack: - With Italian fruits, Made in Italy - only fruit sugars, with Vitamin C - without flavors - without colorants and preservatives, as required by law. The innovative packaging is easy to use and to take with you for your child's out-of-home snacks and it is completely recyclable.", "price": "1.32", "in_stock": true, "category": ["For the baby and child", "Food and drink"], "image_url": "https://ebag.bg/products/images/143978/200"},
    {"sku": "914588", "title": "Porridge Ganchev Milk Banana, Apple and Orange 6m+", "description": "Wheat milk porridge with banana, apple and orange for children over 6 months. A complete and easily digestible food with a pleasant fruity taste. The porridge contains 12 important vitamins and 3 minerals; it has a balanced composition tailored to the child's age and needs. It enriches the child's menu with valuable nutrients, provides varied nutrition and supports proper development and growth. Can be used as a complementary food alongside milk feeding. Contains no colourings, preservatives or flavourings. The salt content is due solely to naturally occurring sodium in the food. Ingredients: partially hydrolysed wheat flour (57%), skimmed milk powder (22%), sucrose, vegetable fats, fruit 4.3% (banana, apple, orange), minerals (calcium carbonate, iron pyrophosphate, zinc sulphate), vitamins (A, D, E, C, B1, B2, B6, B12, niacin, folic acid, pantothenic acid, biotin), natural flavourings, maltodextrin, flavouring.", "price": "2.35", "in_stock": true, "category": ["For the baby and child", "Food and drink"], "image_url": "https://ebag.bg/products/images/134077/200"},
    {"sku": "918732", "title": "Organic Fruit Snack Plasmon Apple, Carrot and Mango 6m+", "description": "Organic baby food, fruit breakfast in a pouch of homogenized apples, carrot and mango. The product is recommended from the 6th month, unless the pediatrician has recommended otherwise. Sterilized product: We do not use colorings and preservatives, according to the law on children's food. No added salt or starch. Made in Italy. GLUTEN FREE. IT-BIO-007 Store in a dry place away from heat sources.", "price": "1.48", "in_stock": true, "category": ["Organic", "Organic foods for children"], "image_url": "https://ebag.bg/products/images/144396/200"},
    {"sku": "909672", "title": "White Wine Trastena from Apples", "description": "White Wine Trastena from Apples", "price": "9.20", "in_stock": true, "category": ["Drinks", "Wine"], "image_url": "https://ebag.bg/products/images/123062/200"},
    {"sku": "992102", "title": "Fruit Snack Gerber Pouch Apple and Apricot", "description": "Gerber Natural for baby fruit snack in a convenient ready-to-use pouch. Apple and apricot. Ingredients: apple puree (90%), apricot puree (10%). Gluten-free. Contains naturally occurring sugars.", "price": "5.96", "in_stock": true, "category": ["For the baby and child", "Food and drink"], "image_url": "https://ebag.bg/products/images/185815/200"},
    {"sku": "991543", "title": "Fruit Snack Gerber Pouch Apple, Blueberry and Banana 6m+", "description": "Gerber Natural for baby fruit snack in a convenient ready-to-use pouch. Apple, blueberry and banana. Ingredients: apples (86%), blueberries (9%), banana (5%), vitamin C. Contains naturally occurring sugars.", "price": "3.72", "in_stock": true, "category": ["For the baby and child", "Food and drink"], "image_url": "https://ebag.bg/products/images/178623/200"},
    {"sku": "991542", "title": "Fruit Snack Gerber Pouch Apple, Plum and Carrot 6m+", "description": "Gerber Natural for baby fruit snack in a convenient ready-to-use pouch. Apple, plum and carrot. Ingredients: apples (70%), plums (20%), carrots (10%), vitamin C. Contains naturally occurring sugars.", "price": "3.72", "in_stock": true, "category": ["For the baby and child", "Food and drink"], "image_url": "https://ebag.bg/products/images/178622/200"},
    {"sku": "992103", "title": "Fruit Snack Gerber Pouch Apple, Carrot and Pumpkin", "description": "Gerber Natural for baby fruit snack in a convenient ready-to-use pouch. Apple, carrot and pumpkin. Ingredients: apple puree (80%), carrot puree (15%), pumpkin puree (5%), lemon juice concentrate. Gluten-free. Contains naturally occurring sugars.", "price": "5.96", "in_stock": true, "category": ["For the baby and child", "Food and drink"], "image_url": "https://ebag.bg/products/images/185816/200"},
    {"sku": "992101", "title": "Fruit Snack Gerber Pouch Apple and Peach 6m+", "description": "Gerber Natural for baby fruit snack in a convenient ready-to-use pouch. Apple and peach, from the 6th month. Ingredients: apples (70%), peaches (30%), vitamin C. Contains naturally occurring sugars.", "price": "3.72", "in_stock": true, "category": ["For the baby and child", "Food and drink"], "image_url": "https://ebag.bg/products/images/185814/200"},
    {"sku": "991544", "title": "Fruit Snack Gerber Pouch Apple and Wild Berries", "description": "Gerber Natural for baby fruit snack in a convenient ready-to-use pouch. Apple and forest fruits. Ingredients: apple puree (91%), blueberry puree (5%), blackberry puree (3%), raspberry puree (1%). Gluten-free. Contains naturally occurring sugars.", "price": "5.96", "in_stock": true, "category": ["For the baby and child", "Food and drink"], "image_url": "https://ebag.bg/products/images/178624/200"},
    {"sku": "929665", "title": "Organic Smoothie Hipp Pouch Fruit Peach, Apple and Banana with Oats", "description": "HiPP Smoothies are not intended to quench your child's thirst. Ideal as a mid-meal snack when combined with a slice of bread or as a dessert. The recommended maximum amount is 1-2 pouches per day. After opening, store in the refrigerator and consume within 24 hours. Offer your child fruits and vegetables cut into pieces. Important: Frequent and prolonged sucking directly from the pouch may cause tooth decay. Offer the puree under your supervision; it is preferable to use a spoon. Do not leave the fruit puree with the child for constant or frequent sucking. Ensure regular dental care. Do not allow the child to play with the pouch or the cap. Please make sure the packaging is not damaged. Packed in a protective atmosphere.", "price": "1.65", "in_stock": true, "category": ["Organic", "Organic foods for children"], "image_url": "https://ebag.bg/products/images/199088/200"},
    {"sku": "927533", "title": "Organic Dessert Hipp Bananas and Apples", "description": "Ideal as a dessert or added to baby porridge. From organic production. Gluten-free. No added sugar; contains naturally occurring sugars. Directions for use: Place the desired amount into a bowl. Store the remaining contents in the refrigerator and consume within 12 hours. Please make sure the packaging is not damaged. Packed in a protective atmosphere.", "price": "4.25", "in_stock": true, "category": ["Organic", "Organic foods for children"], "image_url": "https://ebag.bg/products/images/192545/200"},
    {"sku": "927529", "title": "Organic Dessert Hipp Pears and Apples", "description": "Ideal as a dessert or added to baby porridge. From organic production. Gluten-free. No added sugar; contains naturally occurring sugars. Directions for use: Place the desired amount into a bowl. Store the remaining contents in the refrigerator and consume within 12 hours. Please make sure the packaging is not damaged. Packed in a protective atmosphere.", "price": "4.25", "in_stock": true, "category": ["Organic", "Organic foods for children"], "image_url": "https://ebag.bg/products/images/192541/200"},
    {"sku": "901644", "title": "Organic Baby Biscuits Belkorn Biskids Apple No Added Sugar", "description": "Bio Biscuits Belkorn Biskids Kids Apple No Added Sugar", "price": "2.96", "in_stock": true, "category": ["Organic", "Organic foods for children"], "image_url": "https://ebag.bg/products/images/106553/200"},
    {"sku": "509846", "title": "Organic Fruit Snack Hipp Pouch Apple Banana and Biscuits", "description": "Organic apple, banana and biscuits breakfast. Ingredients: fruit* 95% (apples* 50%, bananas* 25%), water, ground BISCUITS* 6% (WHEAT flour*, WHEY* powder, BUTTER*, WHEAT* starch), lemon juice*, antioxidant. Contains gluten. *organic.", "price": "1.29", "in_stock": true, "category": ["Organic", "Organic foods for children"], "image_url": "https://ebag.bg/products/images/186434/200"},
    {"sku": "508304", "title": "Wet Towels Wet Hankies Green Apple Antibacterial", "description": "Wet Towels Wet Hankies Green Apple Antibacterial", "price": "1.55", "in_stock": true, "category": ["Cosmetics and personal care", "Body care"], "image_url": "https://ebag.bg/products/images/174617/200"},
    {"sku": "509571", "title": "Natural Juice Olympus Peach Mix 100%", "description": "Natural Juice Olympus Beetroot", "price": "3.42", "in_stock": true, "category": ["Drinks", "Juices and nectars"], "image_url": "https://ebag.bg/products/images/141829/200"},
    {"sku": "925146", "title": "Organic Crunchy Sticks Apple and Carrot", "description": "Organic Crunchy Sticks Apple and Carrot", "price": "1.95", "in_stock": true, "category": ["Organic", "Organic foods for children"], "image_url": "https://ebag.bg/products/images/185531/200"},
    {"sku": "145228", "title": "Organic Fruit Snack Hipp Pouch Apple, Strawberry, Banana", "description": "Organic fruit breakfast. Ingredients: fruit* 100% (apples* 60%, bananas* 20%, strawberries* 20%). Gluten-free. *organic.", "price": "1.45", "in_stock": true, "category": ["Organic", "Organic foods for children"], "image_url": "https://ebag.bg/products/images/186430/200"},
    {"sku": "931165", "title": "Simply Juice Cold-Pressed Apple Juice", "description": "100% cold-pressed apple juice. Ingredients: Apple juice 100%, antioxidant: ascorbic acid.", "price": "3.19", "in_stock": true, "category": ["Drinks", "Juices and nectars"], "image_url": "https://ebag.bg/products/images/206495/200"},
    {"sku": "922273", "title": "Fruit Snack Bebivita Pouch Strawberry, Apple and Pear", "description": "Bebivita fruit snack, ideal as a snack or dessert. Ingredients: finely pureed: apples 65%, pears 20%, strawberries 15%. Vitamin C.", "price": "0.85", "in_stock": true, "category": ["For the baby and child", "Food and drink"], "image_url": "https://ebag.bg/products/images/178638/200"},
    {"sku": "921249", "title": "Organic Puree Pureo Baby Plums, Apples and Buckwheat 6m+", "description": "Delight your baby with Pureo's plum, apple and buckwheat puree. Plums are known for their natural sweetness and rich fibre content, while apples add a pleasant hint of tartness and a wealth of vitamins and minerals. Blended with the grainy texture and earthy taste of buckwheat, this combination provides essential nutrients including fibre, antioxidants, potassium and vitamin C, vital for your baby's growth and development.", "price": "3.37", "in_stock": true, "category": ["Organic", "Organic foods for children"], "image_url": "https://ebag.bg/products/images/186775/200"},
    {"sku": "927858", "title": "Organic Baby Biscuits BioNino Apple 10m+", "description": "BioNino Apple Organic Biscuits, 10+m. Real taste of organic apples. 20% organic concentrated apple juice. 5% organic apple puree. Natural apple aroma. Natural sweetness. Balanced taste. No unnecessary additives. 100% BIO. Naturally delicious. No milk. No eggs. No GMO. Controlled production according to EU regulation 609/2013 for baby food. Certified by IT-BIO-014. The biscuits are recommended from the 10th month or according to the level of teething of the baby, unless the pediatrician has indicated otherwise. The biscuits are ready to eat, always under the supervision of an adult.", "price": "2.35", "in_stock": true, "category": ["Organic", "Organic foods for children"], "image_url": "https://ebag.bg/products/images/193255/200"},
    {"sku": "931164", "title": "Simply Juice Cold-Pressed Apple and Orange Juice", "description": "100% cold-pressed apple and orange juice. Ingredients: Apple juice 75%, orange juice 25%, antioxidant: ascorbic acid.", "price": "3.19", "in_stock": true, "category": ["Drinks", "Juices and nectars"], "image_url": "https://ebag.bg/products/images/206494/200"},
    {"sku": "036679", "title": "Bio Snack Little Angel Angelina Apple and Carrot Gluten free", "description": "Bio Snack Angelina Corn with Apple and Carrot 30 g", "price": "1.55", "in_stock": true, "category": ["Organic", "Organic foods for children"], "image_url": "https://ebag.bg/products/images/95250/200"},
    {"sku": "908068", "title": "Organic Fruit Snack Holle Pouch Apple, Mango and Coconut Demeter 8m+", "description": "Organic apple, mango and coconut. Ingredients: apple puree** 80%, mango puree** 12%, coconut milk* 8% (coconut extract, water). *organic. **Demeter (biodynamic). Gluten-free.", "price": "1.39", "in_stock": true, "category": ["Organic", "Organic foods for children"], "image_url": "https://ebag.bg/products/images/113111/200"},
    {"sku": "915844", "title": "Cold Pressed Juice Freshko Green Apple 100%", "description": "Cold Pressed Juice Freshko Green Apple", "price": "2.42", "in_stock": true, "category": ["Drinks", "Juices and nectars"], "image_url": "https://ebag.bg/products/images/137666/200"},
    {"sku": "401156", "title": "Oat Breakfast Vitalis Apple and Cinnamon", "description": "Oat Breakfast Vitalis Apple and Cinnamon 60 g", "price": "0.74", "in_stock": true, "category": ["Sweet and salty", "Breakfast cereals, cornflakes and muesli"], "image_url": "https://ebag.bg/products/images/127662/200"},
    {"sku": "917556", "title": "Fresh Juice Olympus Orange and Apple", "description": "Fresh juice APPLE-ORANGE", "price": "3.42", "in_stock": true, "category": ["Drinks", "Juices and nectars"], "image_url": "https://ebag.bg/products/images/141258/200"},
    {"sku": "931163", "title": "Simply Juice Cold-Pressed Apple and Carrot Juice", "description": "100% cold-pressed apple and carrot juice. Ingredients: Apple juice 75%, carrot juice 25%, antioxidant: ascorbic acid.", "price": "3.19", "in_stock": true, "category": ["Drinks", "Juices and nectars"], "image_url": "https://ebag.bg/products/images/206493/200"},
    {"sku": "604584", "title": "Organic Oat Granola Harmonica with Apples and Cinnamon", "description": "Organic Oat Granola Harmonica with Apples and Cinnamon", "price": "6.90", "in_stock": true, "category": ["Organic", "Organic breakfast cereals"], "image_url": "https://ebag.bg/products/images/208864/200"},
    {"sku": "907974", "title": "Organic Fruit Snack Holle Pouch Apple, Blueberry and Plum Demeter 6m+", "description": "Organic apple, blueberry and plum. Ingredients: apple** 75%, blueberries** 15%, plum** 10%. **Demeter (biodynamic). Gluten-free.", "price": "1.32", "in_stock": true, "category": ["Organic", "Organic foods for children"], "image_url": "https://ebag.bg/products/images/190231/200"},
    {"sku": "906974", "title": "Mousse Snack Tedi Pouch 100% Apple and Strawberry", "description": "Tedi 100% fruit mousse. Ingredients: puree of: banana (30%), apple (28%) and strawberry (27%), juices from concentrate of: apple (10%) and carrot (5%).", "price": "0.69", "in_stock": true, "category": ["For the baby and child", "Food and drink"], "image_url": "https://ebag.bg/products/images/111235/200"},
    {"sku": "911677", "title": "Black Tea Ahmad Fruit Selection - Apple, Strawberry, Peach and Passion Fruit, Lemon and Lime", "description": "Apple, Peach and Passion Fruit, Strawberry, Lemon and Lime. A selection of the best fruit teas. A harmony of aromas and fruit flavors that increase the quality of Ahmad Tea's black teas. Packaged in individual aluminum foil packages.", "price": "3.06", "in_stock": true, "category": ["Drinks", "Tea, cocoa and hot chocolate"], "image_url": "https://ebag.bg/products/images/154673/200"},
    {"sku": "922844", "title": "Organic Fruit Snack BioNino with Apple, Banana, Plums and Biscuits 6m+", "description": "Organic Fruit Breakfast BioNino with Apple, Banana, Plums and Biscuits 6m+", "price": "0.99", "in_stock": true, "category": ["Organic", "Organic foods for children"], "image_url": "https://ebag.bg/products/images/176590/200"}
  ]
}
```

Resulting category tree: 6 parents, 10 children. All 16 names are distinct, as the unique rule requires.

| Parent | Children | Products |
|---|---|---|
| Drinks | Juices and nectars (13), Cider, cocktails and mixes (1), Wine (1), Tea, cocoa and hot chocolate (1) | 16 |
| Organic | Organic foods for children (18), Organic breakfast cereals (1) | 19 |
| For the baby and child | Food and drink (12) | 12 |
| Frozen products | Pastries and baking desserts (1) | 1 |
| Cosmetics and personal care | Body care (1) | 1 |
| Sweet and salty | Breakfast cereals, cornflakes and muesli (1) | 1 |

Things to know about this data:
- Every product is in stock, because every one was available in the source. To demo an out-of-stock product, untick one in the admin.
- Source typos ("Avovado", "form Apple") and one mismatched description (SKU 509571) are kept as they are.
- SKU `036679` has a leading zero, which is why SKU is a string.
- For product 929665 the regular price (1.65) is used, not the promotional one.

---

# Part D. Order of work, commits and verification

## Rules for the implementing agent

- Keep it simple. The owner reviewed this plan line by line, removed every extra they did not need, and has to explain the code in an interview and extend it by hand. Do not add hardening, tooling, abstractions or dependencies that are not in this plan. If something seems missing, ask first.
- Do not add features beyond this plan (no filtering, no slugs, no versioning, no soft-delete behaviour).
- `settings.py` requires `DJANGO_SECRET_KEY`, so every `manage.py` command run on the host needs the environment loaded in the same shell command: `set -a; . ./.env; set +a; .venv/bin/python manage.py ...`. Commands run with `docker compose exec web` get it from `env_file`.
- If a step fails in a way this plan did not expect, stop and report it; do not work around it silently.
- The code in Part B was written without being run. The checks in each step are the proof; fix what they reveal and say what changed.

## Git rules (the owner asked for these commits)

- Commit directly on `master` (owner's choice). Do not create a branch.
- **Do not push.** The repo has a GitHub remote; pushing is the owner's step.
- Do not amend, rebase or force anything. If a problem shows up after its commit, fix it in a new small commit with a message that says what was wrong.
- **No `Co-Authored-By` line and no other AI attribution in commit messages.** This is the owner's explicit instruction and overrides any default the session suggests.
- Do not change git config; commits use the owner's existing identity.
- Stage files by path. Never use `git add -A`, `git add .` or `git commit -a`.
- Before each commit run `git status --short` and `git diff --staged --stat` and confirm only the files listed for that commit are staged.
- Never stage `.env`, `media/`, `PLAN.md`, `.claude/` or `.idea/`.
- Message format: an imperative subject line under about 70 characters, a blank line, then one to three lines saying why. Use the subjects given below; write the body from what was actually done.
- Run the step's check before committing, so each commit is a working state.

## Steps

### Step 0. Preparation (no commit)

- Edit `.claude/settings.json` to add the `attribution` block (B1).
- Confirm the starting point: `git status --short` shows exactly the staged rename of `requirements.md`, plus untracked `.claude/` and `PLAN.md`.

### Commit 1. `Rename requirements.md to task_requirements.md`

- The owner already staged this rename. Commit it alone, without staging anything else.
- Body: it frees the `requirements` name for the pip files.

### Commit 2. `Pin dependencies with pip-tools`

- Write `requirements.in`.
- `.venv/bin/pip install pip-tools` (this upgrades pip: pip-tools 7.7 needs pip 26.2.2+, the venv has 26.0.1).
- `.venv/bin/pip-compile requirements.in`, then `.venv/bin/pip install -r requirements.txt`.
- Append `media/` and `PLAN.md` to `.gitignore`.
- **Check:** `.venv/bin/python -c "import django, rest_framework, psycopg, PIL"` succeeds; `git status --short` no longer lists `PLAN.md`.
- **Files:** `requirements.in`, `requirements.txt`, `.gitignore`.

### Commit 3. `Run on PostgreSQL with Docker and env-based settings`

- Write `.env.example` and copy it to `.env`. Write `Dockerfile`, `docker-compose.yml`, `.dockerignore`.
- Write `ebagtask/settings.py` as in B2 **without** three things that arrive later: the `"rest_framework"`, `"rest_framework.authtoken"` and `"catalog"` entries in `INSTALLED_APPS`, and the whole `REST_FRAMEWORK` block.
- Write `ebagtask/urls.py` with only the admin route and the media line:
  ```python
  from django.conf import settings
  from django.conf.urls.static import static
  from django.contrib import admin
  from django.urls import path

  urlpatterns = [
      path("admin/", admin.site.urls),
  ]

  # static() returns an empty list unless DEBUG is on.
  urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
  ```
- **Check:** `docker compose up -d --build`; `docker compose exec web python manage.py migrate`; `docker compose exec web python manage.py check`; `curl -sI localhost:8000/admin/login/` returns 200.
- **Files:** `.env.example`, `Dockerfile`, `docker-compose.yml`, `.dockerignore`, `ebagtask/settings.py`, `ebagtask/urls.py`.

### Commit 4. `Add Category and Product models with admin`

- `set -a; . ./.env; set +a; .venv/bin/python manage.py startapp catalog`. Delete the generated `catalog/tests.py` and `catalog/views.py`.
- Write `catalog/apps.py`, `catalog/models.py`, `catalog/signals.py`, `catalog/admin.py` (B3).
- Add `"catalog"` to `INSTALLED_APPS`.
- Generate the migration on the host so the file is not owned by root: `set -a; . ./.env; set +a; .venv/bin/python manage.py makemigrations catalog`. Read it. Apply it with `docker compose exec web python manage.py migrate`.
- **Check:** `docker compose exec web python manage.py check`; `docker compose exec web python manage.py makemigrations --check --dry-run` reports no changes; create a superuser and confirm `/admin/` shows Categories and Products and that a product can be added with a decimal price.
- **Files:** `catalog/__init__.py`, `catalog/apps.py`, `catalog/models.py`, `catalog/signals.py`, `catalog/admin.py`, `catalog/migrations/__init__.py`, `catalog/migrations/0001_initial.py`, `ebagtask/settings.py`.

### Commit 5. `Add REST API for categories and products`

- Write `catalog/permissions.py`, `catalog/pagination.py`, `catalog/exceptions.py`, `catalog/serializers.py`, `catalog/views.py`, `catalog/urls.py` (B3) and `catalog/tests/__init__.py`, `catalog/tests/test_api.py` (B5).
- Bring `ebagtask/settings.py` to its final state: add `"rest_framework"` and `"rest_framework.authtoken"` to `INSTALLED_APPS` and add the `REST_FRAMEWORK` block.
- Bring `ebagtask/urls.py` to its final state (B2).
- `docker compose exec web python manage.py migrate` (creates the token table).
- **Check:** `docker compose exec web python manage.py test` runs 12 tests, all passing; `curl localhost:8000/api/products/` returns a paginated JSON response.
- **Files:** the eight new `catalog/` files above, `ebagtask/settings.py`, `ebagtask/urls.py`.

### Commit 6. `Add idempotent seed_catalog command with demo data`

- Write `catalog/management/__init__.py`, `catalog/management/commands/__init__.py`, `catalog/management/commands/seed_catalog.py` (B4) and `catalog/seed_data/catalog.json` (Part C).
- Download the images once, politely, from the host:
  ```bash
  mkdir -p catalog/seed_data/images
  jq -r '.products[] | "\(.sku) \(.image_url)"' catalog/seed_data/catalog.json |
  while read -r sku url; do
    curl -fsS -A "Mozilla/5.0" -o "catalog/seed_data/images/$sku.jpg" "$url" || echo "FAILED $sku"
    sleep 0.3
  done
  ```
  There must be 50 files and each must be a JPEG (`file catalog/seed_data/images/* | grep -vc JPEG` prints 0). If downloads are refused, stop and tell the owner; do not substitute placeholders.
- **Check:** `docker compose exec web python manage.py seed_catalog` twice. The first run reports 50 created and 50 images; the second 0 created, 50 updated, 0 images. The category count is 16 both times and `find media -type f | wc -l` stays at 50.
- **Files:** the three Python files, `catalog/seed_data/catalog.json`, `catalog/seed_data/images/` (50 files). Stage the images with `git add catalog/seed_data/images`.

### Commit 7. `Add README and CLAUDE.md`

- Write `README.md` and `CLAUDE.md` (B6).
- **Check:** every command in the README's "Run it" section was actually run in the steps above and works as written.
- **Files:** `README.md`, `CLAUDE.md`.

## Final verification (after commit 7)

1. `git log --oneline` shows the initial commit plus the seven above (plus any fix commits), none with a `Co-Authored-By` line; `git status --short` shows only untracked `.claude/`.
2. `git ls-files | grep -E '^(\.env|PLAN\.md|media/)'` prints nothing.
3. From a clean state (`docker compose down -v`, then `up --build`, `migrate`, `seed_catalog`), `curl localhost:8000/api/products/` returns `count: 50`, 20 results, a `next` link, decimal `price` strings and image URLs that load.
4. `curl "localhost:8000/api/products/?page=3&page_size=20"` returns the last 10.
5. Create a superuser and get a token from `POST /api/auth/token/`. An anonymous `POST /api/products/` returns 401; with the token it returns 201. `DELETE` returns 204, a following `GET` returns 404, and the image file is gone from `media/`.
6. `DELETE /api/categories/{id}/` on a category with products returns 409.
7. `/admin/` lists both models with thumbnails; the product form shows a decimal price field.
8. `createsuperuser` accepts a short password such as `admin`, confirming the validators are off.
9. Report to the owner: what was committed, anything that differed from this plan, and that nothing was pushed.
