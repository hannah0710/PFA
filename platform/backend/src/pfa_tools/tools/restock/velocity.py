"""Current selling rate: when the 7-day average stops being the right one.

The 7-day average lags a change. A product pulled from the live-stream keeps a
healthy average for a week while selling nothing; a new launch shows a low one
while selling fast. The report's last-1-day (`s1`) and last-2-days (`s2`,
cumulative) sales say what's happening now.

**Was the latest day recorded?** Judged once per pull, across every product:
if all of them have `s1 == s2`, or all have `s1 == 0`, the latest day hasn't
been entered — `s2` is then the latest real day (seen on Mondays, when the
weekend lands in one figure, and on 2026-09-20 when every `s1` read 0).

**Store-wide rhythm.** Recent days run hotter than the 7-day average across
the whole store — ~1.7–1.8x on a normal day (the week includes slow days), ~2.5x
on an unrecorded Monday (a weekend in one figure). Comparing a product's recent
rate to its own 7-day average without correcting for that flags most of the
catalog as surging. So each recent rate is divided by the same ratio taken over
the whole store first.

**Status**, in order, on the normalized rates:

  delisted  latest day ≈ 0 (≤ 10% of avg7) — and, when the latest day was
            recorded, the day before too: a product skipped on one day's
            stream isn't delisted. Demand 0: no locks or transfers, only a
            release hint.
  slowing   recent ≤ 50% of avg7. Demand = normalized recent rate.
  surging   recent ≥ 2× avg7 (new launch or ramp-up). Demand = normalized
            latest day, never below avg7.
  normal    otherwise. Demand = avg7.

Products that sold under five cases in 7 days aren't classified and stay
normal. A product that moves a case or two a week sells in lumps: whether that
one case lands inside the last two days or before them flips it between
"surging" and "delisted" (seen on 50000-A: one case all week, read as surging
one morning and delisted the next). At five cases a week, two days hold ~1.4
cases on average and one sale no longer decides the status.
"""

from dataclasses import dataclass
from typing import Optional, Sequence

from pfa_tools.tools.restock.models import ProductRow, Velocity

NORMAL = "normal"
DELISTED = "delisted"
SLOWING = "slowing"
SURGING = "surging"

BASIS_AVG7 = "avg7"
BASIS_RECENT = "recent"
BASIS_LAST_DAY = "last_day"
BASIS_NONE = "none"

DELISTED_RATIO = 0.10
SLOWING_RATIO = 0.50
SURGING_RATIO = 2.0

#: Below this many cases sold in 7 days, a product isn't classified — see the
#: module docstring.
MIN_WEEKLY_CASES = 5


@dataclass(frozen=True)
class Thresholds:
    """The status cut-offs, tunable from the settings page."""

    delisted: float = DELISTED_RATIO
    slowing: float = SLOWING_RATIO
    surging: float = SURGING_RATIO
    min_weekly_cases: float = MIN_WEEKLY_CASES


DEFAULT_THRESHOLDS = Thresholds()


@dataclass(frozen=True)
class DayMode:
    """How this pull's 1-day/2-day figures are read, and the store factors."""

    #: False when the latest day hasn't been entered yet — see module doc.
    latest_recorded: bool
    #: Store-wide latest day / store-wide 7-day average.
    last_day_factor: float
    #: Store-wide recent daily rate / store-wide 7-day average.
    recent_factor: float
    #: Store-wide day-before-latest / store-wide 7-day average. None when the
    #: latest day wasn't recorded (there's only one day to go on).
    prev_day_factor: Optional[float]


def _latest_recorded(products: Sequence[ProductRow]) -> bool:
    if not products:
        return True
    all_equal = all(p.sales_past_1d == p.sales_past_2d for p in products)
    all_zero = all(p.sales_past_1d == 0 for p in products)
    return not (all_equal or all_zero)


def _rates(product: ProductRow, recorded: bool) -> tuple[float, float, Optional[float]]:
    """(latest day, recent daily rate, day before latest) for one product."""
    if not recorded:
        return product.sales_past_2d, product.sales_past_2d, None
    return (
        product.sales_past_1d,
        product.sales_past_2d / 2,
        product.sales_past_2d - product.sales_past_1d,
    )


def _factor(numerator: float, denominator: float) -> float:
    # A store that sold nothing recently gives no rhythm to correct for.
    return numerator / denominator if numerator > 0 and denominator > 0 else 1.0


def day_mode(products: Sequence[ProductRow]) -> DayMode:
    recorded = _latest_recorded(products)
    store_avg7 = sum(p.avg_daily_7d for p in products)
    rates = [_rates(p, recorded) for p in products]
    return DayMode(
        latest_recorded=recorded,
        last_day_factor=_factor(sum(r[0] for r in rates), store_avg7),
        recent_factor=_factor(sum(r[1] for r in rates), store_avg7),
        prev_day_factor=(
            _factor(sum(r[2] for r in rates), store_avg7) if recorded else None
        ),
    )


def assess(product: ProductRow, mode: DayMode, t: Thresholds = DEFAULT_THRESHOLDS) -> Velocity:
    last_day, recent, prev_day = _rates(product, mode.latest_recorded)
    last_norm = last_day / mode.last_day_factor
    recent_norm = recent / mode.recent_factor
    avg7 = product.avg_daily_7d
    base = dict(
        last_day=last_day,
        recent=recent,
        last_day_norm=last_norm,
        recent_norm=recent_norm,
    )

    case = product.case_pack if product.case_pack > 0 else 1.0
    if not avg7 or product.sales_past_7d < t.min_weekly_cases * case:
        return Velocity(status=NORMAL, basis=BASIS_AVG7, demand_daily=avg7, **base)

    gone_today = last_norm <= t.delisted * avg7
    gone_before = (
        prev_day is None
        or prev_day / mode.prev_day_factor <= t.delisted * avg7
    )
    if gone_today and gone_before:
        return Velocity(status=DELISTED, basis=BASIS_NONE, demand_daily=0.0, **base)
    if recent_norm <= t.slowing * avg7:
        return Velocity(
            status=SLOWING, basis=BASIS_RECENT, demand_daily=recent_norm, **base
        )
    if recent_norm >= t.surging * avg7:
        # A surge never sizes demand *below* the 7-day average — a quiet
        # latest day after a big one isn't a reason to lock less than usual.
        return Velocity(
            status=SURGING,
            basis=BASIS_LAST_DAY,
            demand_daily=max(last_norm, avg7),
            **base,
        )
    return Velocity(status=NORMAL, basis=BASIS_AVG7, demand_daily=avg7, **base)


def apply(products: Sequence[ProductRow], t: Thresholds = DEFAULT_THRESHOLDS) -> DayMode:
    """Assess every product in place; returns how the pull was read."""
    mode = day_mode(products)
    for product in products:
        product.velocity = assess(product, mode, t)
    return mode


#: Sales fields compared run-to-run to catch a report that hasn't refreshed.
_SALES_FIELDS = (
    "quantitySalePast1",
    "quantitySalePast2",
    "quantitySalePast7",
    "quantitySalePast30",
)

#: Share of products with unchanged sales that reads as "not refreshed".
STALE_SHARE = 0.9


def stale_sales(rows: Sequence[dict], previous_rows: Sequence[dict]) -> tuple[int, int]:
    """(products whose sales figures are identical to the previous pull,
    products compared).

    Seen on 2026-10-07: pulled at 08:46, 365 of 384 products carried
    2026-10-06's sales unchanged — the page refreshed later that morning. Stock
    figures had moved, so only sales are compared. Products with no sales in
    either pull are left out: they'd match trivially.
    """
    def key(row: dict) -> tuple:
        return tuple(row.get(f) or 0 for f in _SALES_FIELDS)

    previous = {r.get("productNumber"): key(r) for r in previous_rows}
    same = compared = 0
    for row in rows:
        before = previous.get(row.get("productNumber"))
        if before is None:
            continue
        now = key(row)
        if not any(now) and not any(before):
            continue
        compared += 1
        same += now == before
    return same, compared


def looks_stale(same: int, compared: int, share: float = STALE_SHARE) -> bool:
    return compared > 0 and same / compared >= share
