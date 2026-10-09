"""Ranking by sales velocity."""

from typing import Iterable, Optional

from pfa_tools.tools.restock.models import ProductRow


def rank_by_sales(products: Iterable[ProductRow]) -> list[ProductRow]:
    """Best sellers first, by last-7-day qty.

    The server already sorts on this field, but ties there fall in arbitrary
    order; sorting again on (7d, 30d, sku) makes a run reproducible and keeps
    ranking correct when rows came from somewhere else.
    """
    return sorted(
        products,
        key=lambda p: (-p.sales_past_7d, -p.sales_past_30d, p.sku),
    )


def top_n(products: Iterable[ProductRow], n: Optional[int]) -> list[ProductRow]:
    """The best `n` sellers, or every product when `n` is `None`."""
    return rank_by_sales(products)[:n]


def active_count(products: Iterable[ProductRow]) -> int:
    """How many of these actually sold anything in the last 7 days.

    Reported alongside the cutoff: a top-200 list can quietly include products
    with zero sales once the catalog runs out of sellers, and that shouldn't
    read as 200 active ones.
    """
    return sum(1 for p in products if p.sales_past_7d > 0)
