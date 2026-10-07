"""Compare the watched price between two archived runs."""

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import Optional

from price_watch.store import SkuPrice

_QUANTUM = Decimal("0.0001")


def normalize(price: Optional[float]) -> Optional[Decimal]:
    """A price as a 4-place Decimal; missing and zero both mean "not set".

    The portal stores an unset tier price as 0, and a product with no price
    rows at all has none — the two are the same thing to a reader.
    """
    if price is None:
        return None
    value = Decimal(str(price)).quantize(_QUANTUM, rounding=ROUND_HALF_UP)
    return value if value > 0 else None


@dataclass
class Change:
    sku: SkuPrice  # the newer run's view of the product
    old: Optional[Decimal]
    new: Optional[Decimal]

    @property
    def delta(self) -> Optional[Decimal]:
        if self.old is None or self.new is None:
            return None
        return self.new - self.old

    @property
    def pct(self) -> Optional[float]:
        if self.old is None or self.new is None:
            return None
        return float((self.new - self.old) / self.old)


@dataclass
class Diff:
    changed: list[Change] = field(default_factory=list)    # priced both times, differs
    newly_set: list[Change] = field(default_factory=list)  # had no price, now has one
    cleared: list[Change] = field(default_factory=list)    # had a price, now has none
    added: list[SkuPrice] = field(default_factory=list)    # SKU absent from the older run
    removed: list[SkuPrice] = field(default_factory=list)  # SKU absent from the newer run

    @property
    def is_empty(self) -> bool:
        return not (
            self.changed or self.newly_set or self.cleared or self.added or self.removed
        )


def diff_runs(old: dict[str, SkuPrice], new: dict[str, SkuPrice]) -> Diff:
    result = Diff()

    for sku, current in new.items():
        before = old.get(sku)
        if before is None:
            result.added.append(current)
            continue

        old_price, new_price = normalize(before.price), normalize(current.price)
        if old_price == new_price:
            continue
        change = Change(sku=current, old=old_price, new=new_price)
        if old_price is None:
            result.newly_set.append(change)
        elif new_price is None:
            result.cleared.append(change)
        else:
            result.changed.append(change)

    result.removed = [item for sku, item in old.items() if sku not in new]

    result.changed.sort(key=lambda c: (-abs(c.pct or 0), c.sku.sku))
    result.newly_set.sort(key=lambda c: c.sku.sku)
    result.cleared.sort(key=lambda c: c.sku.sku)
    result.added.sort(key=lambda s: s.sku)
    result.removed.sort(key=lambda s: s.sku)
    return result


def recently_updated(
    run: dict[str, SkuPrice], now: datetime, days: int
) -> list[SkuPrice]:
    """Priced SKUs whose price row was edited within `days`, newest first.

    Used on the first run, when there is no earlier snapshot: the portal's own
    updateTime still says which prices moved lately, just not from what.
    """
    cutoff = now - timedelta(days=days)
    recent: list[tuple[datetime, SkuPrice]] = []
    for item in run.values():
        if normalize(item.price) is None or not item.update_time:
            continue
        try:
            edited = datetime.fromisoformat(item.update_time)
        except ValueError:
            continue
        if edited.tzinfo is None:
            edited = edited.replace(tzinfo=now.tzinfo)
        if edited >= cutoff:
            recent.append((edited, item))
    recent.sort(key=lambda pair: (pair[0], pair[1].sku), reverse=True)
    return [item for _, item in recent]
