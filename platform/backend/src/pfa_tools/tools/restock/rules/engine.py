"""Runs the registered playbook rules over a ranked product set.

Rules register themselves when `pfa_tools.tools.restock.rules` is imported. With none
registered, `run()` returns nothing and the workbook's Actions sheet says so
rather than looking like an all-clear.
"""

from typing import Iterable, Sequence

from pfa_tools.tools.restock.models import Decision, ProductRow
from pfa_tools.tools.restock.rules.base import Rule, RuleContext

#: Populated by `pfa_tools.tools.restock.rules`. Order doesn't matter here; `run`
#: sorts by priority.
REGISTRY: list[Rule] = []


def register(rule: Rule) -> Rule:
    REGISTRY.append(rule)
    return rule


def build_context(
    products: Sequence[ProductRow],
    warehouses: Sequence[str],
    expected_arrivals: dict | None = None,
    uncommitted_wholesale: dict | None = None,
) -> RuleContext:
    return RuleContext(
        warehouses=list(warehouses),
        products=list(products),
        ranks={p.product_id: i for i, p in enumerate(products, start=1)},
        expected_arrivals=expected_arrivals or {},
        uncommitted_wholesale=uncommitted_wholesale,
    )


def run(
    products: Sequence[ProductRow],
    warehouses: Sequence[str],
    rules: Iterable[Rule] | None = None,
    expected_arrivals: dict | None = None,
    uncommitted_wholesale: dict | None = None,
) -> list[Decision]:
    """Apply every rule to every product, in priority order."""
    active = sorted(
        rules if rules is not None else REGISTRY, key=lambda r: r.priority
    )
    if not active:
        return []

    context = build_context(products, warehouses, expected_arrivals, uncommitted_wholesale)
    decisions: list[Decision] = []
    for rule in active:
        for product in products:
            produced = rule.evaluate(product, context)
            if produced:
                for decision in produced:
                    # A rule builds a Decision from what it evaluated, not from
                    # `context` — stamping the rank here (rather than asking
                    # every rule to do it) keeps that out of playbook logic.
                    decision.sales_rank = context.ranks.get(product.product_id)
                decisions.extend(produced)
    return decisions
