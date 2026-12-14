"""Packing several sets of one listing into parcels for the least billable
weight — what carriers charge a waybill by.

Each set is a box of the listing's L × W × H (inches) and weight. N sets are
stacked as an nx × ny × nz block (every set turned the same way, any of the
six turns); a block with spare slots is allowed (the last layer part-full).
For each block:

- outer size = block + `padding_in` on each dimension, each dimension rounded
  up to a whole inch (carriers measure that way);
- dimensional weight = L × W × H ÷ `dim_divisor` (139 for UPS / FedEx);
- actual weight = N × set weight + `box_weight_lb`;
- billable weight = the larger of the two, rounded up to a whole pound.

The best block has the lowest billable weight, then the smallest length +
girth, then the fewest spare slots. A parcel must fit the carrier limits
(longest side ≤ `max_length_in`, length + girth ≤ `max_length_girth_in`,
weight ≤ `max_weight_lb`); when N sets fit in no single parcel, they go in
the fewest parcels that fit, split as evenly as possible.

For comparison the result also gives the billable weight of shipping each set
on its own waybill.
"""

import math
from dataclasses import asdict, dataclass
from itertools import permutations
from typing import Optional


@dataclass(frozen=True)
class Limits:
    dim_divisor: float = 139.0
    padding_in: float = 0.0
    box_weight_lb: float = 0.0
    max_length_in: float = 108.0
    max_length_girth_in: float = 165.0
    max_weight_lb: float = 150.0
    #: Each outer side is rounded up to a multiple of this (inches). Carriers
    #: measure whole inches; a label bought with a buffer already in uses 0.1.
    step_in: float = 1.0


@dataclass
class Parcel:
    sets: int
    grid: tuple[int, int, int]          # how many sets along L, W, H of the parcel
    set_turned: tuple[float, float, float]  # the set's dimensions along the parcel's L, W, H
    length: float
    width: float
    height: float
    actual_lb: float
    dim_lb: float
    billable_lb: int
    spare_slots: int
    length_girth: float

    def as_dict(self) -> dict:
        return asdict(self)


def _round_up(x: float, step: float):
    if step == 1:
        return math.ceil(x - 1e-9)
    return round(math.ceil(x / step - 1e-9) * step, 4)


def _parcel(n: int, dims: tuple[float, float, float], grid: tuple[int, int, int], weight: float, lim: Limits) -> Parcel:
    outer = [_round_up(g * d + lim.padding_in, lim.step_in) for g, d in zip(grid, dims)]
    # Name the sides by size: L the longest.
    order = sorted(range(3), key=lambda i: -outer[i])
    l, w, h = (outer[i] for i in order)
    actual = n * weight + lim.box_weight_lb
    dim = l * w * h / lim.dim_divisor
    return Parcel(
        sets=n, grid=tuple(grid[i] for i in order), set_turned=tuple(dims[i] for i in order),
        length=l, width=w, height=h, actual_lb=round(actual, 3), dim_lb=round(dim, 2),
        billable_lb=math.ceil(max(actual, dim) - 1e-9), spare_slots=grid[0] * grid[1] * grid[2] - n,
        length_girth=round(l + 2 * (w + h), 4),
    )


def fits(p: Parcel, lim: Limits) -> bool:
    return p.length <= lim.max_length_in and p.length_girth <= lim.max_length_girth_in and p.actual_lb <= lim.max_weight_lb


def _key(p: Parcel):
    return (p.billable_lb, p.length_girth, p.spare_slots, p.length * p.width * p.height)


def options(n: int, size: tuple[float, float, float], weight: float, lim: Limits) -> list[Parcel]:
    """Every distinct block for n sets, best first."""
    seen: dict[tuple, Parcel] = {}
    for dims in set(permutations(size)):
        for nx in range(1, n + 1):
            for ny in range(1, math.ceil(n / nx) + 1):
                nz = math.ceil(n / (nx * ny))
                # Skip blocks with a whole empty layer along any axis.
                if (nx - 1) * ny * nz >= n or nx * (ny - 1) * nz >= n or nx * ny * (nz - 1) >= n:
                    continue
                p = _parcel(n, dims, (nx, ny, nz), weight, lim)
                k = (p.length, p.width, p.height)
                if k not in seen or _key(p) < _key(seen[k]):
                    seen[k] = p
    return sorted(seen.values(), key=_key)


def best(n: int, size: tuple[float, float, float], weight: float, lim: Limits) -> Optional[Parcel]:
    return next((p for p in options(n, size, weight, lim) if fits(p, lim)), None)


def plan(sets: int, size: tuple[float, float, float], weight: float, lim: Limits, alternatives: int = 4) -> dict:
    """The packing for `sets` sets of a listing of `size` (in) and `weight` (lb)."""
    if sets < 1:
        raise ValueError("sets must be at least 1")
    if any(d <= 0 for d in size) or weight < 0:
        raise ValueError("size must be positive")
    single = best(1, size, weight, lim)
    if single is None:
        raise ValueError("one set alone is over the carrier limits")

    parcels: list[Parcel] = []
    others: list[Parcel] = []
    whole = options(sets, size, weight, lim)
    one = next((p for p in whole if fits(p, lim)), None)
    if one is not None:
        parcels = [one]
        others = [p for p in whole if fits(p, lim) and p is not one][:alternatives]
    else:
        for k in range(2, sets + 1):
            split = [sets // k + (1 if i < sets % k else 0) for i in range(k)]
            got = [best(m, size, weight, lim) for m in split]
            if all(got):
                parcels = got  # type: ignore[assignment]
                break
    total = sum(p.billable_lb for p in parcels)
    separate = sets * single.billable_lb
    return {
        "sets": sets,
        "set_size": list(size),
        "set_weight_lb": weight,
        "parcels": [p.as_dict() for p in parcels],
        "alternatives": [p.as_dict() for p in others],
        "billable_lb": total,
        "actual_lb": round(sum(p.actual_lb for p in parcels), 3),
        "separately_billable_lb": separate,
        "single_set": single.as_dict(),
        "saved_lb": separate - total,
        "limits": asdict(lim),
    }
