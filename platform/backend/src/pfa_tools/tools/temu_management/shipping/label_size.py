"""The size and weight to buy an order's label with.

Each Temu SKU ID is a listing whose real, packed size and weight per set are
kept on the Listings page (inches, lb + oz). An order line of N sets is packed
the way the multi-set packing page packs it (`packing.best`: the block with
the lowest billable weight), then the label gets a buffer on top of those
real figures: `label_buffer_cm` on every side, and a tiered weight buffer
(light under `label_weight_threshold_g`, else heavy). Sides are rounded up to
`label_inch_step` inches, the weight to `label_oz_step` ounces.

An order with several listings packs each one's block (no buffer), joins the
blocks side by side along whichever axis keeps the parcel smallest, then adds
the buffers once.
"""

import math
from dataclasses import dataclass, replace
from itertools import permutations
from typing import Iterable, Optional

from pfa_tools.core.i18n import tr
from pfa_tools.tools.temu_management import packing
from pfa_tools.tools.temu_management.settings import Settings

CM_PER_IN = 2.54
G_PER_LB = 453.59237
OZ_PER_LB = 16

Box = tuple[float, float, float]


@dataclass(frozen=True)
class Item:
    """One order line: `sets` sets of a listing."""
    sku_id: str
    sets: int
    name: str = ""
    #: The listing's real size per set, inches (None: not entered).
    size: Optional[Box] = None
    #: The listing's real weight per set, lb (None: not entered).
    weight_lb: Optional[float] = None
    #: Per set from my168's piece weights, when the listing has none.
    fallback_weight_lb: Optional[float] = None


@dataclass(frozen=True)
class Label:
    length_in: float = 0
    width_in: float = 0
    height_in: float = 0
    weight_oz: float = 0
    problem: str = ""
    detail: str = ""


def round_up(value: float, step: float) -> float:
    # A hair under a step (float noise) doesn't round up a whole step.
    return round(math.ceil(value / step - 1e-9) * step, 4)


def lb_oz(weight_oz: float) -> tuple[int, float]:
    """45.4 oz → (2, 13.4): whole pounds and the ounces left over, as the
    label form takes them."""
    lb = int((weight_oz + 1e-9) // 16)
    oz = round(weight_oz - 16 * lb, 2)
    return lb, (int(oz) if oz == int(oz) else oz)


def lb_oz_text(weight_oz: float) -> str:
    lb, oz = lb_oz(weight_oz)
    return f"{lb} lb {oz} oz"


def weight_buffer_lb(goods_lb: float, s: Settings) -> float:
    grams = s.label_weight_light_g if goods_lb * G_PER_LB < s.label_weight_threshold_g else s.label_weight_heavy_g
    return grams / G_PER_LB


def join(boxes: Iterable[Box]) -> Box:
    """Blocks side by side, biggest first, each turned and placed along the
    axis that keeps the running box smallest (volume, then longest side)."""
    def key(b: Box):
        a, m, c = sorted(b, reverse=True)
        return (round(a * m * c, 6), a, m + c)

    ordered = sorted(boxes, key=lambda b: b[0] * b[1] * b[2], reverse=True)
    if not ordered:
        return (0.0, 0.0, 0.0)
    acc = ordered[0]
    for nxt in ordered[1:]:
        acc = min(
            (tuple(acc[i] + r[i] if i == axis else max(acc[i], r[i]) for i in range(3))
             for r in set(permutations(nxt)) for axis in range(3)),
            key=key,
        )
    return acc  # type: ignore[return-value]


def _fmt(box: Iterable[float]) -> str:
    return "×".join(f"{x:g}" for x in box)


def label(items: list[Item], s: Settings) -> Label:
    items = [i for i in items if i.sets > 0]
    if not items:
        return Label(problem=tr("没有要发的件", "Nothing to ship"))
    missing = [i.name or i.sku_id for i in items if not i.size or any(d is None or d <= 0 for d in i.size)]
    if missing:
        return Label(problem=tr(f"listing 缺尺寸：{', '.join(missing)} → 去「Listing 管理」填",
                                f"No size on the listing: {', '.join(missing)} → fill it in on Listings"))
    weights: list[float] = []
    notes: list[str] = []
    for i in items:
        w = i.weight_lb if i.weight_lb is not None else i.fallback_weight_lb
        if w is None or w <= 0:
            return Label(problem=tr(f"listing 缺重量：{i.name or i.sku_id} → 去「Listing 管理」填",
                                    f"No weight on the listing: {i.name or i.sku_id} → fill it in on Listings"))
        if i.weight_lb is None:
            notes.append(tr(f"{i.name or i.sku_id} 的重量取自 my168 单件重量", f"{i.name or i.sku_id}: weight from my168 pieces"))
        weights.append(w)

    goods_lb = sum(w * i.sets for w, i in zip(weights, items))
    buffer_in = s.label_buffer_cm / CM_PER_IN
    buffer_lb = weight_buffer_lb(goods_lb, s)
    base = s.limits

    if len(items) == 1:
        i, w = items[0], weights[0]
        lim = replace(base, padding_in=buffer_in, box_weight_lb=buffer_lb, step_in=s.label_inch_step)
        p = packing.best(i.sets, i.size, w, lim)  # type: ignore[arg-type]
        if p is None:
            return Label(problem=tr(f"{i.sets} 套装不进一个包裹（超过承运商限制），请手工拆包",
                                    f"{i.sets} sets don't fit one parcel (carrier limits); split by hand"))
        dims = (p.length, p.width, p.height)
        stack = [g * d for g, d in zip(p.grid, p.set_turned)]
        detail = (f"{i.name or i.sku_id} ×{i.sets}：{_fmt(p.grid)} 叠，{_fmt(round(x, 2) for x in stack)} in"
                  f" + {s.label_buffer_cm:g} cm/边")
    else:
        exact = replace(base, padding_in=0, box_weight_lb=0, step_in=0.001)
        blocks: list[Box] = []
        parts: list[str] = []
        for i, w in zip(items, weights):
            p = packing.best(i.sets, i.size, w, exact)  # type: ignore[arg-type]
            if p is None:
                return Label(problem=tr(f"{i.name or i.sku_id} ×{i.sets} 装不进一个包裹，请手工拆包",
                                        f"{i.name or i.sku_id} ×{i.sets} doesn't fit one parcel; split by hand"))
            blocks.append((p.length, p.width, p.height))
            parts.append(f"{i.name or i.sku_id} ×{i.sets} ({_fmt(p.grid)})")
        stack = join(blocks)
        dims = tuple(sorted((round_up(x + buffer_in, s.label_inch_step) for x in stack), reverse=True))
        l, w_, h = dims
        if l > base.max_length_in or l + 2 * (w_ + h) > base.max_length_girth_in or goods_lb + buffer_lb > base.max_weight_lb:
            return Label(problem=tr("几个 listing 拼起来超过承运商限制，请手工拆包",
                                    "The listings together exceed the carrier limits; split by hand"))
        detail = (tr("多个 listing 拼箱：", "Several listings: ") + " + ".join(parts)
                  + f" → {_fmt(round(x, 2) for x in sorted(stack, reverse=True))} in + {s.label_buffer_cm:g} cm/边")

    weight_oz = round_up((goods_lb + buffer_lb) * OZ_PER_LB, s.label_oz_step)
    goods = lb_oz_text(round(goods_lb * OZ_PER_LB, 1))
    detail += tr(f"；货重 {goods} + {buffer_lb * G_PER_LB:.0f} g", f"; goods {goods} + {buffer_lb * G_PER_LB:.0f} g")
    if notes:
        detail += "；" + "；".join(notes)
    return Label(length_in=dims[0], width_in=dims[1], height_in=dims[2], weight_oz=weight_oz, detail=detail)
