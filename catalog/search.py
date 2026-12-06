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
