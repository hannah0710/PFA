"""Chinese names for the operations the rules recommend — and, when the page
asks for English (core.i18n), the same in English. Each `*_zh` helper words
its text in the request's language; Chinese is the default.

Whoever executes these in the ERP works in Chinese, and reading an action off the
English columns takes three of them (action + source warehouse + which pool). One
label says the whole thing.

Each label is composed from its parts rather than written out nine times, so a
new warehouse or pool needs one entry here rather than three, and the pieces
can't drift apart.
"""

from typing import Optional

from pfa_tools.core.i18n import tr
from pfa_tools.tools.restock.models import Decision
from pfa_tools.tools.restock.rules.lock_cover import ACTION as LOCK_STOCK
from pfa_tools.tools.restock.rules.lock_cover import (
    BLOCKED_NOTHING_LOCKABLE,
    POOL_EXPECTED,
    POOL_EXPECTED_LATE,
    POOL_ON_HAND,
    ListingAlert,
    stockout_date,
)
from pfa_tools.tools.restock import velocity
from pfa_tools.tools.restock.rules.cross_region import ACTION as CROSS_REGION
from pfa_tools.tools.restock.rules.cross_region import LANES, lane_name
from pfa_tools.tools.restock.rules.release import ACTION as RELEASE_LOCK
from pfa_tools.tools.restock.rules.release import (
    HINT_DATA,
    HINT_EXPECTED,
    HINT_DELISTED,
    HINT_PRODUCTION,
    ReleaseHint,
)
from pfa_tools.tools.restock.rules.retail_cover import ACTION as REPLENISH_RETAIL
from pfa_tools.tools.restock.rules.retail_cover import BLOCKED_NO_LOCK

SITE_ZH = {
    "CA": "洛杉矶",
    "NJ(Ethel)": "Ethel",
    "NJ(Heller)": "Heller",
}
SITE_EN = {"CA": "LA", "NJ(Ethel)": "Ethel", "NJ(Heller)": "Heller"}

#: Locking stock that is in the building vs. locking an incoming shipment.
POOL_ZH = {
    POOL_ON_HAND: "现货锁定",
    POOL_EXPECTED: "期货锁定",
    # Same ERP operation as an in-time shipment — the lateness is a warning
    # for the live-stream team (`listing_alert_zh`), not a different action.
    POOL_EXPECTED_LATE: "期货锁定",
}

POOL_EN = {POOL_ON_HAND: "lock on hand", POOL_EXPECTED: "lock expected", POOL_EXPECTED_LATE: "lock expected"}

#: Moving stock that is already locked into the e-commerce pool.
TRANSFER_ZH = "锁定库存转电商仓"
TRANSFER_EN = "locked → e-com"

#: Handing locked stock back to wholesale (R3).
RELEASE_ZH = "锁定库存释放"
RELEASE_EN = "release lock"

STATUS_ZH = {
    velocity.NORMAL: "正常",
    velocity.DELISTED: "疑似下架",
    velocity.SLOWING: "动销变慢",
    velocity.SURGING: "新品/放量",
}

BASIS_ZH = {
    velocity.BASIS_AVG7: "7日日均",
    velocity.BASIS_RECENT: "近两天日均",
    velocity.BASIS_LAST_DAY: "最近一天",
    velocity.BASIS_NONE: "不计需求",
}

STATUS_EN = {
    velocity.NORMAL: "Normal",
    velocity.DELISTED: "Maybe delisted",
    velocity.SLOWING: "Slowing",
    velocity.SURGING: "New / surging",
}
BASIS_EN = {
    velocity.BASIS_AVG7: "7-day avg",
    velocity.BASIS_RECENT: "2-day avg",
    velocity.BASIS_LAST_DAY: "Last day",
    velocity.BASIS_NONE: "No demand",
}


def status_zh(product) -> str:
    v = product.velocity
    return tr(STATUS_ZH.get(v.status, v.status), STATUS_EN.get(v.status, v.status)) if v else ""


def basis_zh(product) -> str:
    v = product.velocity
    return tr(BASIS_ZH.get(v.basis, v.basis), BASIS_EN.get(v.basis, v.basis)) if v else ""


REGION_ZH = {"NJ": "美东", "CA": "美西"}
REGION_EN = {"NJ": "East", "CA": "West"}


def _region(r: str) -> str:
    return tr(REGION_ZH.get(r, r), REGION_EN.get(r, r))


def region_zh(region: str) -> str:
    """'NJ+CA' → '美东、美西'; warehouse names pass through."""
    return tr("、", ", ").join(_region(r) for r in region.split("+"))


def hint_region_zh(hint: ReleaseHint) -> str:
    """A hint's region for display: regions in Chinese; a data-anomaly hint
    names a warehouse, shown as is."""
    if hint.kind in (HINT_DATA, HINT_EXPECTED):
        return hint.region  # a warehouse, not a region
    return region_zh(hint.region)


def hint_type_zh(hint: ReleaseHint) -> str:
    return {
        HINT_PRODUCTION: tr("增加生产单", "More production"),
        HINT_DELISTED: tr("疑似下架", "Maybe delisted"),
        HINT_DATA: tr("数据异常", "Data anomaly"),
        HINT_EXPECTED: tr("期货异常", "Expected-stock anomaly"),
    }.get(hint.kind, hint.kind)


def hint_text_zh(hint: ReleaseHint) -> str:
    if hint.kind == HINT_PRODUCTION:
        return tr(
            f"批发已无可售库存（现货+期货），已建议释放 {hint.suggested_release:,.0f} 件，请增加生产单",
            f"Wholesale has no saleable stock left (on hand + expected); {hint.suggested_release:,.0f} pcs "
            "already suggested for release. Add a production order",
        )
    if hint.kind == HINT_DELISTED:
        split = ""
        if len(hint.by_region) > 1:
            split = tr("（", " (") + tr("、", ", ").join(
                f"{_region(r)} {n:,.0f}" for r, n in hint.by_region
            ) + tr("）", ")")
        return tr(
            f"疑似下架，已锁定 {hint.locked:,.0f} 件{split}，建议释放 {hint.suggested_release:,.0f} 件（请确认后操作）",
            f"Maybe delisted: {hint.locked:,.0f} pcs locked{split}; suggest releasing "
            f"{hint.suggested_release:,.0f} pcs (confirm before acting)",
        )
    if hint.kind == HINT_EXPECTED:
        parts = []
        for order, delivered, overdue, status, unlocked in hint.shipments:
            when = tr(f"预计 {_md(delivered)} 到货", f"due {_md(delivered)}") if delivered else tr("无到货日期", "no arrival date")
            late = tr(f"，已逾期 {overdue:,.0f} 天", f", {overdue:,.0f} days overdue") if overdue else ""
            parts.append(tr(f"运单 {order} {when}{late}，状态 {status}，未锁 {unlocked:,.0f} 件",
                            f"Shipment {order} {when}{late}, status {status}, {unlocked:,.0f} pcs unlocked"))
        return tr("；", "; ").join(parts) + tr("。本次不参与锁定，请核对", ". Left out of locking this time; please check")
    if hint.kind == HINT_DATA:
        return tr(
            f"{hint.region} 期货锁定超过在途量 {hint.overlocked:,.0f} 件"
            f"（批发仓预期可售为 −{hint.overlocked:,.0f}），工具已按 0 计算；"
            "可能是货已到仓但锁未转到现货，请核对运输单",
            f"{hint.region}: expected-stock locks exceed what's in transit by {hint.overlocked:,.0f} pcs "
            f"(wholesale expected saleable is −{hint.overlocked:,.0f}); counted as 0. The stock may have "
            "arrived without the lock moving to on-hand; check the transport order",
        )
    return ""


def cross_region_notes_zh(decisions) -> dict[tuple[str, str], str]:
    """{(product_id, dest region): "已建议美东调美西 N 箱"} — for the Attention
    row of a destination that R2 couldn't help but R4 did."""
    cases: dict[tuple[str, str, str], int] = {}
    for d in decisions:
        if d.action == CROSS_REGION:
            key = (d.product_id, d.to_warehouse or "", _lane_label(d))
            cases[key] = cases.get(key, 0) + (d.quantity_cases or 0)
    return {
        (pid, region): tr(f"已建议{label} {n:,} 箱", f"suggested {label} {n:,} cases")
        for (pid, region, label), n in cases.items()
    }


def _lane_label(decision: Decision) -> str:
    lane = next((l for l in LANES if l.dest == decision.to_warehouse), None)
    return lane_name(lane.label) if lane else ""


#: E-commerce stock sent back to wholesale (external requests only; boss.py).
RETURN_TO_WHOLESALE = "RETURN_TO_WHOLESALE"


#: Why R1/R2 found a real gap but produced no decision — the Attention sheet
#: shows this next to the gap so a reader knows to chase procurement (nothing
#: there at all, or not even one whole case of it — there is no minimum-size
#: floor below that any more, see rules/retail_cover.py's module docstring).
BLOCKED_REASON_ZH = {
    BLOCKED_NO_LOCK: "批发仓没有已锁现货可调",
    BLOCKED_NOTHING_LOCKABLE: "批发仓没有可锁库存（现货+期货）",
}
BLOCKED_REASON_EN = {
    BLOCKED_NO_LOCK: "No locked stock in the wholesale warehouse to move",
    BLOCKED_NOTHING_LOCKABLE: "Nothing lockable in the wholesale warehouse (on hand + expected)",
}


def blocked_reason_zh(reason: Optional[str]) -> str:
    if not reason:
        return ""
    return tr(BLOCKED_REASON_ZH.get(reason, reason), BLOCKED_REASON_EN.get(reason, reason))


def px_reason_zh(cases: int) -> str:
    """Attention-sheet reason for a side that's viable but PX: real cases
    moved/locked, but not from `blocked_reason` — the source itself is too
    thin to matter even fully drained (see rules/priority.py). Takes the
    case count so the reader can see it wasn't nothing, just not enough."""
    moved = tr(f"已执行 {cases:,} 箱", f"{cases:,} cases done") if cases else tr("已执行部分库存", "part of the stock done")
    return tr(f"{moved}，但源头总量不足一周需求，即使全部提出/锁定也无济于事（PX）",
              f"{moved}, but the whole source is under a week of demand; moving or locking all of it won't help (PX)")


def _md(iso: str) -> str:
    """"2026-11-15" -> "11-15"; anything unparseable passes through."""
    return iso[5:10] if len(iso) >= 10 else iso


def listing_alert_zh(decision: Decision) -> str:
    """The live-stream warning for a lock on late expected stock, or "".

    E-commerce runs out before the shipment lands, so whoever runs the
    live-stream needs to pull or adjust the listing for that window.
    """
    if not decision.listing_risk:
        return ""
    gap = decision.details.get("stockout_gap_days")
    arrival = decision.arrival_date or ""
    if not arrival or gap is None:
        return tr("期货晚于现有覆盖到货，请调整直播间 listing",
                  "Expected stock lands after current cover runs out; adjust the live-stream listing")
    stockout = stockout_date(arrival, gap)
    return tr(f"期货 {_md(arrival)} 到货，预计 {_md(stockout)} 起断货约 {gap:,.0f} 天，请调整直播间 listing",
              f"Expected stock lands {_md(arrival)}; out of stock from {_md(stockout)} for about {gap:,.0f} days. "
              "Adjust the live-stream listing")


def listing_alert_text_zh(alert: ListingAlert) -> str:
    """Same warning, for one rolled-up `ListingAlert` row."""
    return tr(
        f"预计 {_md(alert.stockout_date)} 起断货约 {alert.stockout_gap_days:,.0f} 天，"
        f"期货 {_md(alert.arrival_date)} 到货，请调整直播间 listing",
        f"Out of stock from {_md(alert.stockout_date)} for about {alert.stockout_gap_days:,.0f} days; "
        f"expected stock lands {_md(alert.arrival_date)}. Adjust the live-stream listing",
    )


def chinese_action(decision: Decision) -> str:
    """The operation's Chinese name, or "" when the combination isn't mapped.

    A blank cell is visible and safe; a guessed label would be acted on.
    """
    if decision.action == CROSS_REGION:
        # A lane is named by its direction; an external request may give the
        # source only as a region (美东), with no warehouse.
        return _lane_label(decision)

    site = SITE_ZH.get(decision.from_warehouse or "")
    if not site:
        return ""
    site_en = SITE_EN.get(decision.from_warehouse or "", site)

    if decision.action == REPLENISH_RETAIL:
        return tr(f"{site}{TRANSFER_ZH}", f"{site_en} {TRANSFER_EN}")

    if decision.action == LOCK_STOCK:
        pool = POOL_ZH.get(decision.source_pool or "")
        return tr(f"{site}{pool}", f"{site_en} {POOL_EN[decision.source_pool]}") if pool else ""

    if decision.action == RELEASE_LOCK:
        return tr(f"{site}{RELEASE_ZH}", f"{site_en} {RELEASE_EN}")

    if decision.action == RETURN_TO_WHOLESALE:
        return tr(f"{site}电商仓退回批发仓", f"{site_en} e-com → wholesale")

    if decision.action == CROSS_REGION:
        return _lane_label(decision)

    return ""
