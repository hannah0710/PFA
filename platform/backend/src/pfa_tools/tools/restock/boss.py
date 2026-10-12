"""External ad-hoc requests (外部 adhoc 需求), merged over the system's decisions.

Requests arrive as plain text (from the boss, or anyone outside the tool), a header per warehouse + operation and a
line per SKU:

    Ethel仓释放
    89156 2400PC
    69341 120PC

    洛杉矶锁定库存转电商仓
    89579 30PC‼️

Merge rules (the external request wins):

* same SKU, same warehouse, same operation, different quantity → the boss's
  quantity, with the system's shown next to it;
* same SKU, same warehouse, opposite directions (release vs lock / transfer)
  → the system's decision is dropped, the boss's kept and flagged;
* only the boss asked → added;
* only the system proposed → kept as is.

Codes are matched as people write them: the wholesale (ERP) number first
(`24051-12` → retail 24051-B; `88873` → the whole 88873 flavour family), then
the retail SKU as written, then retail SKUs starting with it (`89156` →
`89156-A`, `87643` → `87643-6-COLOR_MIXING`). A code matching several unrelated
products is flagged rather than guessed. Every external line is P0; ‼️ only
adds "紧急" to the reason.
Quantities are pieces; for a bundle, singles — the same unit the system sizes
bundles in. A quantity that isn't whole cases is rounded down to whole cases
(the original is kept in the note).
"""

import difflib
import math
import re
from dataclasses import dataclass, field
from typing import Optional, Sequence

from pfa_tools.tools.restock.models import Decision, ProductRow
from pfa_tools.tools.restock.rules.lock_cover import ACTION as LOCK_STOCK
from pfa_tools.tools.restock.rules.release import ACTION as RELEASE_LOCK
from pfa_tools.tools.restock.rules.retail_cover import ACTION as REPLENISH_RETAIL

SOURCE_SYSTEM = "系统"
SOURCE_BOSS = "外部"
SOURCE_BOSS_EDIT = "外部修改"

#: Text → (warehouse as the report names it, its region).
_WAREHOUSES = [
    (re.compile(r"ethel", re.I), "NJ(Ethel)", "NJ"),
    (re.compile(r"heller", re.I), "NJ(Heller)", "NJ"),
    # "LA仓…" / "CA仓…": a letter can't touch it, a Chinese character can.
    (re.compile(r"洛杉矶|vernon|(?<![A-Za-z])(?:LA|CA)(?![A-Za-z])", re.I), "CA", "CA"),
]

#: Warehouse names as spelled right, for catching typos ("Helle", "Ethl").
_NAMES = {"ethel": ("NJ(Ethel)", "NJ"), "heller": ("NJ(Heller)", "NJ"), "vernon": ("CA", "CA")}


def _warehouse(line: str) -> Optional[tuple[str, str]]:
    """(warehouse, region) a header names — exactly, or by a near spelling."""
    exact = next(((w, r) for pat, w, r in _WAREHOUSES if pat.search(line)), None)
    if exact:
        return exact
    for word in re.findall(r"[A-Za-z]{3,}", line):
        close = difflib.get_close_matches(word.lower(), _NAMES, n=1, cutoff=0.75)
        if close:
            return _NAMES[close[0]]
    return None

#: Header operation text → (action, lock pool or None). Order matters: the
#: longest phrase first, so "锁定库存转电商仓" isn't read as a lock.
_OPERATIONS = [
    ("锁定库存转电商仓", REPLENISH_RETAIL, None),
    ("锁定库存调拨电商仓", REPLENISH_RETAIL, None),
    ("调拨到电商", REPLENISH_RETAIL, None),
    ("调拨电商仓", REPLENISH_RETAIL, None),
    ("调电商仓", REPLENISH_RETAIL, None),
    ("转电商仓", REPLENISH_RETAIL, None),
    ("转电商", REPLENISH_RETAIL, None),
    ("释放", RELEASE_LOCK, None),
    ("现货", LOCK_STOCK, "on-hand"),
    ("期货", LOCK_STOCK, "expected"),
]

#: "(期货)" / "（现货）" after a quantity — either bracket width, even mixed.
_POOL_NOTE = r"(?:[（(]\s*(期货|现货)\s*[)）])?"

_ITEM = re.compile(
    r"^\s*([A-Za-z]*\d[\w-]*)\s+([\d,]+(?:\.\d+)?)\s*(?:PCS?|件)?\s*"
    + _POOL_NOTE + r"\s*(‼️|‼|!!)?\s*" + _POOL_NOTE + r"\s*$",
    re.I,
)

#: What a line's (期货) / (现货) means under each operation's header.
_RELEASE_POOL = {"期货": "locked-expected", "现货": "locked-local"}
_LOCK_POOL = {"期货": "expected", "现货": "on-hand"}

#: Kind used to compare a boss line with a system decision.
KIND_RELEASE = "release"
KIND_LOCK_ON_HAND = "lock-on-hand"
KIND_LOCK_EXPECTED = "lock-expected"
KIND_TRANSFER = "transfer"

_ADDS = {KIND_LOCK_ON_HAND, KIND_LOCK_EXPECTED, KIND_TRANSFER}

OPERATION_ZH = {
    KIND_RELEASE: "锁定库存释放",
    KIND_LOCK_ON_HAND: "现货锁定",
    KIND_LOCK_EXPECTED: "期货锁定",
    KIND_TRANSFER: "锁定库存转电商仓",
}


@dataclass
class BossLine:
    line_no: int
    text: str
    warehouse: str
    region: str
    action: str
    pool: Optional[str]
    base: str
    quantity: float
    urgent: bool
    #: "期货" / "现货" written after the quantity, if any.
    pool_note: Optional[str] = None

    @property
    def kind(self) -> str:
        return _kind(self.action, self.pool)

    @property
    def operation_zh(self) -> str:
        label = OPERATION_ZH[self.kind]
        if self.action == RELEASE_LOCK and self.pool_note:
            label += f"（{self.pool_note}）"
        return label


@dataclass
class Parsed:
    lines: list[BossLine] = field(default_factory=list)
    #: (line number, text, why it wasn't understood)
    errors: list[tuple[int, str, str]] = field(default_factory=list)


def _kind(action: str, pool: Optional[str]) -> str:
    if action == RELEASE_LOCK:
        return KIND_RELEASE
    if action == REPLENISH_RETAIL:
        return KIND_TRANSFER
    return KIND_LOCK_ON_HAND if pool == "on-hand" else KIND_LOCK_EXPECTED


def base_of(sku: str) -> str:
    """'89156' from 89156-A, '88873' from '88873（4 口味，按 X 计）'."""
    return sku.split("（", 1)[0].split("-", 1)[0].strip().upper()


def parse(text: str) -> Parsed:
    out = Parsed()
    header: Optional[tuple] = None
    header_failed = False
    for no, raw in enumerate(text.splitlines(), start=1):
        line = raw.strip()
        if not line:
            continue
        item = _ITEM.match(line)
        if item:
            if header is None:
                why = "上面的标题行没识别出来" if header_failed else "前面没有「仓 + 操作」标题行"
                out.errors.append((no, raw, why))
                continue
            warehouse, region, action, pool = header
            note = item.group(3) or item.group(5)
            if note and action == RELEASE_LOCK:
                pool = _RELEASE_POOL[note]  # release expected / on-hand locks
            elif note and action == LOCK_STOCK:
                pool = _LOCK_POOL[note]  # the line's own pool wins over the header's
            out.lines.append(
                BossLine(
                    line_no=no,
                    text=raw,
                    warehouse=warehouse,
                    region=region,
                    action=action,
                    pool=pool,
                    base=item.group(1).upper(),
                    quantity=float(item.group(2).replace(",", "")),
                    urgent=bool(item.group(4)),
                    pool_note=note,
                )
            )
            continue
        wh = _warehouse(line)
        op = next(((a, p) for t, a, p in _OPERATIONS if t in line), None)
        if wh and op:
            header = (wh[0], wh[1], op[0], op[1])
            header_failed = False
        elif wh or op:
            header = None
            header_failed = True
            out.errors.append((no, raw, "没认出仓或操作（例：Ethel仓释放、洛杉矶锁定库存转电商仓）"))
        else:
            out.errors.append((no, raw, "既不是标题行，也不是「货号 数量PC」"))
    return out


def _decision_key(d: Decision) -> tuple[str, str, str]:
    return base_of(d.sku), d.from_warehouse or "", _kind(d.action, _pool(d))


def _pool(d: Decision) -> Optional[str]:
    if d.action != LOCK_STOCK:
        return None
    return "on-hand" if d.source_pool == "on-hand" else "expected"


def match(code: str, products: Sequence[ProductRow]) -> tuple[list[ProductRow], str]:
    """(products a written code refers to, problem or "").

    People write the wholesale (ERP) number — "24051-12" is retail 24051-B —
    so that is tried first, via the product master. Then the retail SKU as
    written, then retail SKUs starting with it ("89156" → 89156-A). Several
    products under one wholesale product are one flavour family; several
    unrelated ones are ambiguous and left for a person to write in full.
    """
    code = code.strip().upper()
    by_wholesale = [p for p in products if p.wholesale_number.strip().upper() == code]
    if by_wholesale:
        return by_wholesale, ""
    parts = lambda p: [x.strip().upper() for x in p.sku.split("+")]  # merged "A + B"
    exact = [p for p in products if code in parts(p)]
    if exact:
        return exact, ""
    prefixed = [p for p in products if any(x.startswith(code + "-") for x in parts(p))]
    if len({p.wholesale_product_id or p.product_id for p in prefixed}) > 1:
        names = "、".join(p.sku for p in prefixed[:5])
        return [], f"匹配到多个货号（{names}），请写批发货号或完整货号"
    return prefixed, ""


def _reason(line: BossLine, replaced: Sequence[Decision]) -> str:
    """"外部 adhoc 需求（紧急 ‼️）；外部需求统一 P0（系统 P2）"."""
    reason = "外部 adhoc 需求" + ("（紧急 ‼️）" if line.urgent else "")
    if line.action == RELEASE_LOCK and line.pool_note:
        reason += f"；释放{line.pool_note}锁定"
    system_tiers = sorted({d.priority or "P2" for d in replaced} - {"P0"})
    was = f"（系统 {'/'.join(system_tiers)}）" if system_tiers else ""
    return f"{reason}；外部需求统一 P0{was}"


def master_lookup(code: str, master: Optional[Sequence[dict]]) -> Optional[dict]:
    """The product-master row whose number is this code, if any."""
    code = code.strip().upper()
    return next((m for m in master or [] if str(m.get("number") or "").strip().upper() == code), None)


def _boss_decision(
    line: BossLine,
    products: Sequence[ProductRow],
    replaced: Sequence[Decision],
    conflicted: Sequence[Decision],
    master: Optional[Sequence[dict]] = None,
) -> Decision:
    matches, problem = match(line.base, products)
    lead = matches[0] if matches else None
    case = lead.case_pack if lead and lead.case_pack > 0 else None
    notes = []
    if problem:
        notes.append(problem)
    elif not matches:
        # Not on the restock report (no e-commerce row) — the product master
        # still knows the case pack.
        row = master_lookup(line.base, master)
        rate = float((row or {}).get("saleCaseRate") or 0)
        if rate > 0:
            case = rate
            notes.append(f"补货报表里没有这个商品，箱规按商品主数据（{rate:,.0f} 件/箱）")
        elif row is not None:
            notes.append("补货报表里没有这个商品，商品主数据里也没有箱规")
        else:
            notes.append("报表中无此商品")
    quantity = line.quantity
    cases = line.quantity / case if case else None
    if cases is not None and abs(cases - round(cases)) > 1e-9:
        # Not a whole number of cases: round down to whole cases.
        whole = math.floor(cases + 1e-9)
        quantity = whole * case
        if whole:
            notes.append(
                f"非整箱：{line.quantity:,.0f} 件 ÷ 箱规 {case:,.0f} = {cases:,.2f} 箱，"
                f"按 {whole} 箱 = {quantity:,.0f} 件"
            )
        else:
            notes.append(f"不足一箱：{line.quantity:,.0f} 件，箱规 {case:,.0f}，向下取整为 0")
        cases = whole
    if conflicted:
        notes.append("与系统建议相反：" + "、".join(sorted({OPERATION_ZH[_kind(d.action, _pool(d))] for d in conflicted})))
    system_qty = sum(d.quantity or 0 for d in replaced) if replaced else None
    if replaced and system_qty != quantity:
        notes.append(f"系统建议 {system_qty:,.0f} 件 → 外部需求 {quantity:,.0f} 件")

    if len(matches) > 1:
        sku = f"{line.base}（{len(matches)} 口味）"
    elif lead is not None:
        sku = lead.sku
    else:
        sku = line.base
    to = (
        ("NJ(Heller)" if line.region == "NJ" else "CA")
        if line.action == REPLENISH_RETAIL
        else line.region
    )
    return Decision(
        sku=sku,
        product_id=lead.product_id if lead else f"boss:{line.base}",
        action=line.action,
        quantity=quantity,
        quantity_cases=int(round(cases)) if cases is not None else None,
        from_warehouse=line.warehouse,
        to_warehouse=to,
        source_pool=line.pool,
        reason=_reason(line, replaced),
        rule_id="BOSS",
        priority="P0",  # every external request is P0
        source=SOURCE_BOSS_EDIT if replaced or conflicted else SOURCE_BOSS,
        system_quantity=system_qty,
        note="；".join(notes),
        sales_rank=lead.sales_rank if lead and hasattr(lead, "sales_rank") else None,
    )


def merge(
    decisions: Sequence[Decision],
    parsed: Parsed,
    products: Sequence[ProductRow],
    ranks: Optional[dict[str, int]] = None,
    master: Optional[Sequence[dict]] = None,
) -> list[Decision]:
    """System decisions with the boss's lines laid over them."""
    keep = list(decisions)
    out: list[Decision] = []
    for line in parsed.lines:
        ids = {p.product_id for p in match(line.base, products)[0]}
        same_place = [
            d for d in keep
            if d.product_id in ids and (d.from_warehouse or "") == line.warehouse
        ]
        replaced = [d for d in same_place if _decision_key(d)[2] == line.kind]
        opposite = _ADDS if line.kind == KIND_RELEASE else {KIND_RELEASE}
        conflicted = [d for d in same_place if _decision_key(d)[2] in opposite]
        gone = {id(d) for d in replaced + conflicted}
        keep = [d for d in keep if id(d) not in gone]
        decision = _boss_decision(line, products, replaced, conflicted, master)
        if ranks and decision.sales_rank is None:
            decision.sales_rank = ranks.get(decision.product_id)
        out.append(decision)
    return out + keep
