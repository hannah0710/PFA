"""Playbook rules.

Importing this package registers every rule, so `engine.REGISTRY` is populated
by the time `engine.run()` is called.
"""

from restock_advisor.rules import engine
from restock_advisor.rules.lock_cover import LockCoverRule, LockRegion
from restock_advisor.rules.priority import (
    RegionPriority,
    assess_priorities,
    attention_rows,
    attention_tier_counts,
    decision_tier_counts,
    index_by_product_region,
    priority_for_decision,
)
from restock_advisor.rules.retail_cover import (
    ACTION as REPLENISH_RETAIL,
    CoverTarget,
    RetailCoverRule,
)

engine.register(RetailCoverRule())
engine.register(LockCoverRule())

__all__ = [
    "engine",
    "CoverTarget",
    "RetailCoverRule",
    "LockCoverRule",
    "LockRegion",
    "REPLENISH_RETAIL",
    "RegionPriority",
    "assess_priorities",
    "attention_rows",
    "attention_tier_counts",
    "decision_tier_counts",
    "index_by_product_region",
    "priority_for_decision",
]
