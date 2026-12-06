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
- `catalog/search.py` the product search: `search_products()` builds the queryset for `/api/products/search/`.
- `catalog/seed_data/` demo products (`catalog.json`) and their images.
- `templates/search.html` demo page at `/search/`: a form that calls the search API and shows its JSON. No build step, no framework.

## Conventions

- Money is stored as integer cents in `price_in_cents`; the API and admin use `price` (Decimal). Never use float for money.
- Reads are public; writes need a staff user (`catalog.permissions.IsAdminOrReadOnly`, the DRF default).
- List endpoints are paginated and must run a fixed number of queries: use `select_related` / `prefetch_related` and add an `assertNumQueries` test.
- Foreign keys use `on_delete=PROTECT`; a blocked delete returns 409 through `catalog.exceptions.Conflict`.
- Tests use Django's `TestCase` / DRF's `APITestCase`, not pytest.
- English text lives in `title`, `description` and `name`; Bulgarian in the `_bg` columns, which are optional.
- Search behaviour lives in `search_products()`. Every change to it needs a unit test in `catalog/tests/test_search.py`.
- The typo threshold is the `pg_trgm.strict_word_similarity_threshold` connection option in `settings.DATABASES`, not a constant in the code.
- Keep it simple: this is a demo the owner must explain line by line. Do not add hardening, tooling, abstractions or dependencies that were not asked for; ask first.
- Host-side `manage.py` commands need the environment loaded first (`set -a; . ./.env; set +a`).
- Commit only when asked, and never push without being asked. Small commits, one concern each; stage files by path, never `git add -A`. No `Co-Authored-By` or other AI attribution lines.
- Never commit `.env` or `media/`. The plan files (`PLAN.md`, `PLAN_SEARCH.md`) are tracked as a record of each step; do not edit a plan that has been implemented.
