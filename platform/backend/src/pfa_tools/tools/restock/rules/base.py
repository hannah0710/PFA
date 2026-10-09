"""The contract a playbook rule implements."""

from typing import Optional, Protocol, Sequence, runtime_checkable

from pydantic import BaseModel

from pfa_tools.tools.restock.models import Decision, ProductRow


class RuleContext(BaseModel):
    """Everything a rule may need beyond the product in front of it."""

    #: Warehouse names present in this pull, in report order.
    warehouses: list[str] = []
    #: Every product in the ranked set, so a rule can compare across SKUs.
    products: list[ProductRow] = []
    #: Rank by last-7-day sales, 1-based, keyed by product_id.
    ranks: dict[str, int] = {}
    #: Incoming shipments per `f"{product_id}|{warehouse}"`, when a run looked
    #: them up. Absent keys mean "not fetched", which a rule must treat as
    #: unknown rather than as "no shipments".
    expected_arrivals: dict[str, list] = {}
    #: Unconfirmed wholesale order quantity (DC Temu excluded) per
    #: `f"{product_id}|{region}"`, when a run looked it up. None means "not
    #: looked up" — release rule 2a can't be checked and doesn't fire.
    uncommitted_wholesale: Optional[dict[str, float]] = None


@runtime_checkable
class Rule(Protocol):
    """A single playbook rule.

    `rule_id` is what lands in the output next to the decision, so make it
    traceable back to the playbook section it came from.
    """

    rule_id: str
    priority: int

    def evaluate(
        self, product: ProductRow, context: RuleContext
    ) -> Optional[Sequence[Decision]]:
        """Return decisions for this product, or None when the rule is silent."""
