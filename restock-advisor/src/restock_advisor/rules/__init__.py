"""Playbook rules.

Importing this package registers every rule, so `engine.REGISTRY` is populated
by the time `engine.run()` is called.
"""

from restock_advisor.rules import engine
from restock_advisor.rules.retail_cover import (
    ACTION as REPLENISH_RETAIL,
    CoverTarget,
    RetailCoverRule,
)

engine.register(RetailCoverRule())

__all__ = ["engine", "CoverTarget", "RetailCoverRule", "REPLENISH_RETAIL"]
