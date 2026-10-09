"""Playbook rules.

Importing this package registers every rule, so `engine.REGISTRY` is populated
by the time `engine.run()` is called.
"""

from pfa_tools.tools.restock.rules import engine
from pfa_tools.tools.restock.rules.cross_region import CrossRegionRule
from pfa_tools.tools.restock.rules.lock_cover import LockCoverRule, LockRegion
from pfa_tools.tools.restock.rules.priority import (
    RegionPriority,
    assess_priorities,
    attention_rows,
    attention_tier_counts,
    decision_tier_counts,
    index_by_product_region,
    priority_for_decision,
)
from pfa_tools.tools.restock.rules.release import ReleaseRule
from pfa_tools.tools.restock.rules.retail_cover import (
    ACTION as REPLENISH_RETAIL,
    CoverTarget,
    RetailCoverRule,
)

engine.register(RetailCoverRule())
engine.register(LockCoverRule())
engine.register(ReleaseRule())
engine.register(CrossRegionRule())

__all__ = [
    "engine",
    "CoverTarget",
    "CrossRegionRule",
    "RetailCoverRule",
    "LockCoverRule",
    "LockRegion",
    "ReleaseRule",
    "REPLENISH_RETAIL",
    "RegionPriority",
    "assess_priorities",
    "attention_rows",
    "attention_tier_counts",
    "decision_tier_counts",
    "index_by_product_region",
    "priority_for_decision",
]
