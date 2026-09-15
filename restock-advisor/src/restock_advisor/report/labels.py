"""Chinese names for the operations the rules recommend.

Whoever executes these in the ERP works in Chinese, and reading an action off the
English columns takes three of them (action + source warehouse + which pool). One
label says the whole thing.

Each label is composed from its parts rather than written out nine times, so a
new warehouse or pool needs one entry here rather than three, and the pieces
can't drift apart.
"""

from typing import Optional

from restock_advisor.models import Decision
from restock_advisor.rules.lock_cover import ACTION as LOCK_STOCK
from restock_advisor.rules.lock_cover import (
    BLOCKED_NOTHING_LOCKABLE,
    POOL_EXPECTED,
    POOL_ON_HAND,
)
from restock_advisor.rules.lock_cover import BLOCKED_BELOW_FLOOR as _LOCK_BELOW_FLOOR
from restock_advisor.rules.retail_cover import ACTION as REPLENISH_RETAIL
from restock_advisor.rules.retail_cover import BLOCKED_NO_LOCK
from restock_advisor.rules.retail_cover import BLOCKED_BELOW_FLOOR as _RETAIL_BELOW_FLOOR

SITE_ZH = {
    "CA": "洛杉矶",
    "NJ(Ethel)": "Ethel",
    "NJ(Heller)": "Heller",
}

#: Locking stock that is in the building vs. locking an incoming shipment.
POOL_ZH = {
    POOL_ON_HAND: "现货锁定",
    POOL_EXPECTED: "期货锁定",
}

#: Moving stock that is already locked into the e-commerce pool.
TRANSFER_ZH = "锁定库存转电商仓"

#: Why R1/R2 found a real gap but produced no decision — same two English
#: strings from each rule collapse to the same Chinese text; the Attention
#: sheet shows this next to the gap so a reader knows whether to chase
#: procurement (nothing there at all) or just note it (there's something, the
#: move is just too small to bother with today).
BLOCKED_REASON_ZH = {
    BLOCKED_NO_LOCK: "批发仓没有已锁现货可调",
    BLOCKED_NOTHING_LOCKABLE: "批发仓没有可锁库存（现货+期货）",
    _RETAIL_BELOW_FLOOR: "有货源，但可执行量低于最小操作量",
    _LOCK_BELOW_FLOOR: "有货源，但可执行量低于最小操作量",
}


def blocked_reason_zh(reason: Optional[str]) -> str:
    if not reason:
        return ""
    return BLOCKED_REASON_ZH.get(reason, reason)


def chinese_action(decision: Decision) -> str:
    """The operation's Chinese name, or "" when the combination isn't mapped.

    A blank cell is visible and safe; a guessed label would be acted on.
    """
    site = SITE_ZH.get(decision.from_warehouse or "")
    if not site:
        return ""

    if decision.action == REPLENISH_RETAIL:
        return f"{site}{TRANSFER_ZH}"

    if decision.action == LOCK_STOCK:
        pool = POOL_ZH.get(decision.source_pool or "")
        return f"{site}{pool}" if pool else ""

    return ""
