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
The unit after the number decides what it counts: `PC` / `PCS` / `件` (or no
unit) are pieces — for a bundle, singles, the same unit the system sizes
bundles in; `CS` / `CASE(S)` / `箱` are cases, turned into pieces with the
product's case pack. A quantity that isn't whole cases is rounded down to
whole cases (the original is kept in the note).
"""

import difflib
import math
import re
from dataclasses import dataclass, field
from typing import Optional, Sequence

from pfa_tools.core.i18n import tr
from pfa_tools.tools.restock.models import Decision, ProductRow
from pfa_tools.tools.restock.rules.cross_region import ACTION as CROSS_REGION
from pfa_tools.tools.restock.rules.cross_region import lane_name
from pfa_tools.tools.restock.rules.lock_cover import ACTION as LOCK_STOCK
from pfa_tools.tools.restock.rules.release import ACTION as RELEASE_LOCK
from pfa_tools.tools.restock.rules.retail_cover import ACTION as REPLENISH_RETAIL

#: E-commerce warehouse stock sent back to the wholesale warehouse. The rules
#: never suggest it; it only comes from external requests.
RETURN_TO_WHOLESALE = "RETURN_TO_WHOLESALE"

SOURCE_SYSTEM = "系统"
SOURCE_BOSS = "外部"
SOURCE_BOSS_EDIT = "外部修改"
#: A decision's source is a stable value (compared, saved); this is its English.
SOURCE_EN = {SOURCE_SYSTEM: "System", SOURCE_BOSS: "External", SOURCE_BOSS_EDIT: "External (edited)"}


def source_name(source: str) -> str:
    """A decision's source in the request's language."""
    return tr(source, SOURCE_EN.get(source, source))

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
    # "Heller电商仓库存退回Heller批发仓", "电商仓退回批发仓", "退回批发": first,
    # so it isn't read as a transfer *to* e-commerce.
    ("退回", RETURN_TO_WHOLESALE, None),
    ("退仓", RETURN_TO_WHOLESALE, None),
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

_ITEM = re.compile(
    # The code: letters, digits and hyphens with at least one digit —
    # 89156, 24051-12, OL87121, ST-30203, 60393-4-COLOR_MIXING — then the
    # quantity and its unit (pieces or cases), then anything else the line
    # says (read by _tail).
    r"^\s*((?=[A-Za-z\d-]*\d)[A-Za-z\d][A-Za-z\d_-]*)\s+([\d,]+(?:\.\d+)?)\s*"
    r"(PCS?|件|CS|CASES?|箱)?(?![A-Za-z\d])(.*)$",
    re.I,
)
#: Units that mean cases; anything else (PC, PCS, 件, none) is pieces.
_CASE_UNITS = {"CS", "CASE", "CASES", "箱"}
UNIT_PC = "pc"
UNIT_CS = "cs"

_URGENT = re.compile(r"‼️|‼|!!")
_BRACKETS = "（）()【】[]"


def _tail(text: str) -> tuple[bool, Optional[str], str]:
    """(urgent, pool note, remark) from what follows the quantity.

    "‼️" marks it urgent; "(期货)" / "（现货）" (either bracket width, even
    mixed) is the lock pool; anything else — "（释放后立即锁定客户订单）" — is a
    remark kept with the line."""
    urgent = bool(_URGENT.search(text))
    rest = _URGENT.sub(" ", text)
    pool = None
    m = re.search(r"[（(【\[]\s*(期货|现货)\s*[)）】\]]", rest)
    if m:
        pool = m.group(1)
        rest = rest[: m.start()] + " " + rest[m.end():]
    remark = rest.strip().strip(_BRACKETS + " ，,;；:：").strip()
    if remark in ("期货", "现货") and pool is None:
        pool, remark = remark, ""
    return urgent, pool, remark

#: What a line's (期货) / (现货) means under each operation's header.
_RELEASE_POOL = {"期货": "locked-expected", "现货": "locked-local"}
_LOCK_POOL = {"期货": "expected", "现货": "on-hand"}

#: Kind used to compare a boss line with a system decision.
KIND_RELEASE = "release"
KIND_LOCK_ON_HAND = "lock-on-hand"
KIND_LOCK_EXPECTED = "lock-expected"
KIND_TRANSFER = "transfer"
KIND_CROSS = "cross"
KIND_RETURN = "return"

_ADDS = {KIND_LOCK_ON_HAND, KIND_LOCK_EXPECTED, KIND_TRANSFER}

OPERATION_ZH = {
    KIND_RELEASE: "锁定库存释放",
    KIND_LOCK_ON_HAND: "现货锁定",
    KIND_LOCK_EXPECTED: "期货锁定",
    KIND_TRANSFER: "锁定库存转电商仓",
    KIND_CROSS: "异地调拨",
    KIND_RETURN: "电商仓退回批发仓",
}

OPERATION_EN = {
    KIND_RELEASE: "Release lock",
    KIND_LOCK_ON_HAND: "Lock on hand",
    KIND_LOCK_EXPECTED: "Lock expected",
    KIND_TRANSFER: "Locked → e-com",
    KIND_CROSS: "Cross-region transfer",
    KIND_RETURN: "E-com → wholesale",
}
#: "期货" / "现货" as written on a line, in English.
POOL_NOTE_EN = {"期货": "expected", "现货": "on-hand"}


def operation(kind: str) -> str:
    """An operation's name in the request's language."""
    return tr(OPERATION_ZH[kind], OPERATION_EN[kind])


#: Kinds that undo each other at one warehouse — the system's is then dropped.
_OPPOSITE = {
    KIND_RELEASE: _ADDS,
    KIND_LOCK_ON_HAND: {KIND_RELEASE},
    KIND_LOCK_EXPECTED: {KIND_RELEASE},
    KIND_TRANSFER: {KIND_RELEASE, KIND_RETURN},
    KIND_RETURN: {KIND_TRANSFER},
    KIND_CROSS: set(),
}

#: Cross-region headers: 美西调美东 / 美东调美西, and the usual variants
#: (洛杉矶调美东, CA调NJ, 西调东, 美西转美东, 美东调拨到美西 …). A header
#: naming Ethel / Heller as the source uses that warehouse; plain 美东 stays
#: the region (NJ) and matches the system's transfer from either.
_WEST = r"(?:美西|洛杉矶|西|(?<![A-Za-z])(?:CA|LA)(?![A-Za-z]))"
_EAST = r"(?:美东|东|(?<![A-Za-z])NJ(?![A-Za-z])|ethel|heller)"
_VIA = r"\s*(?:仓)?\s*(?:调拨|调|转)\s*(?:到|往|去)?\s*"
_WEST_TO_EAST = re.compile(_WEST + _VIA + _EAST, re.I)
_EAST_TO_WEST = re.compile(_EAST + _VIA + _WEST, re.I)


def _cross_header(line: str) -> Optional[tuple]:
    """(warehouse, region, action, pool, to_region) for a cross-region header."""
    if _WEST_TO_EAST.search(line):
        return ("CA", "CA", CROSS_REGION, None, "NJ")
    m = _EAST_TO_WEST.search(line)
    if m:
        named = m.group(0).lower()
        warehouse = "NJ(Ethel)" if "ethel" in named else "NJ(Heller)" if "heller" in named else "NJ"
        return (warehouse, "NJ", CROSS_REGION, None, "CA")
    return None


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
    #: Destination region of a cross-region transfer.
    to_region: Optional[str] = None
    #: Whatever else the line says after the quantity, kept as its note.
    remark: str = ""
    #: What `quantity` counts: pieces (UNIT_PC) or cases (UNIT_CS).
    unit: str = UNIT_PC

    @property
    def kind(self) -> str:
        return _kind(self.action, self.pool)

    @property
    def operation_zh(self) -> str:
        """The operation in the request's language (Chinese by default)."""
        label = operation(self.kind)
        if self.action == CROSS_REGION:
            return lane_name("美西调美东" if self.to_region == "NJ" else "美东调美西")
        if self.action == RELEASE_LOCK and self.pool_note:
            label += tr(f"（{self.pool_note}）", f" ({POOL_NOTE_EN.get(self.pool_note, self.pool_note)})")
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
    if action == CROSS_REGION:
        return KIND_CROSS
    if action == RETURN_TO_WHOLESALE:
        return KIND_RETURN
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
                why = (tr("上面的标题行没识别出来", "The heading line above wasn't understood") if header_failed
                       else tr("前面没有「仓 + 操作」标题行", "No \"warehouse + operation\" heading line before it"))
                out.errors.append((no, raw, why))
                continue
            warehouse, region, action, pool, to_region = header
            urgent, note, remark = _tail(item.group(4) or "")
            unit = UNIT_CS if (item.group(3) or "").upper() in _CASE_UNITS else UNIT_PC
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
                    urgent=urgent,
                    pool_note=note,
                    to_region=to_region,
                    remark=remark,
                    unit=unit,
                )
            )
            continue
        cross = _cross_header(line)
        if cross:
            header = cross
            header_failed = False
            continue
        wh = _warehouse(line)
        op = next(((a, p) for t, a, p in _OPERATIONS if t in line), None)
        if wh and op:
            header = (wh[0], wh[1], op[0], op[1], None)
            header_failed = False
        elif wh or op:
            header = None
            header_failed = True
            out.errors.append((no, raw, tr(
                "没认出仓或操作（例：Ethel仓释放、洛杉矶锁定库存转电商仓、美西调美东）",
                "Warehouse or operation not recognised (e.g. Ethel仓释放, 洛杉矶锁定库存转电商仓, 美西调美东)",
            )))
        else:
            out.errors.append((no, raw, tr("既不是标题行，也不是「货号 数量PC / 数量CS」",
                                           "Neither a heading line nor \"code quantityPC / quantityCS\"")))
    return out


def _same_place(decided: str, written: str) -> bool:
    """A written region (美东 = "NJ") covers both of its warehouses."""
    return decided == written or (written == "NJ" and decided.startswith("NJ("))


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
        names = tr("、", ", ").join(p.sku for p in prefixed[:5])
        return [], tr(f"匹配到多个货号（{names}），请写批发货号或完整货号",
                      f"Matches several codes ({names}); write the wholesale code or the full code")
    return prefixed, ""


def _reason(line: BossLine, replaced: Sequence[Decision]) -> str:
    """"外部 adhoc 需求（紧急 ‼️）；外部需求统一 P0（系统 P2）"."""
    reason = tr("外部 adhoc 需求", "External ad-hoc request") + (tr("（紧急 ‼️）", " (urgent ‼️)") if line.urgent else "")
    if line.action == RELEASE_LOCK and line.pool_note:
        reason += tr(f"；释放{line.pool_note}锁定", f"; release {POOL_NOTE_EN.get(line.pool_note, line.pool_note)} locks")
    system_tiers = sorted({d.priority or "P2" for d in replaced} - {"P0"})
    was = tr(f"（系统 {'/'.join(system_tiers)}）", f" (system {'/'.join(system_tiers)})") if system_tiers else ""
    return reason + tr(f"；外部需求统一 P0{was}", f"; external requests are all P0{was}")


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
    notes = [tr("外部备注：", "External note: ") + line.remark] if line.remark else []
    if problem:
        notes.append(problem)
    elif not matches:
        # Not on the restock report (no e-commerce row) — the product master
        # still knows the case pack.
        row = master_lookup(line.base, master)
        rate = float((row or {}).get("saleCaseRate") or 0)
        if rate > 0:
            case = rate
            notes.append(tr(f"补货报表里没有这个商品，箱规按商品主数据（{rate:,.0f} 件/箱）",
                            f"Not on the restock report; case pack from the product master ({rate:,.0f} pcs/case)"))
        elif row is not None:
            notes.append(tr("补货报表里没有这个商品，商品主数据里也没有箱规",
                            "Not on the restock report, and the product master has no case pack"))
        else:
            notes.append(tr("报表中无此商品", "Not on the report"))
    quantity: Optional[float]
    if line.unit == UNIT_CS:
        # Written in cases: pieces come from the case pack.
        cases = line.quantity
        if abs(cases - round(cases)) > 1e-9:
            whole = math.floor(cases + 1e-9)
            notes.append(tr(f"非整箱：写的是 {cases:,.2f} 箱，按 {whole} 箱",
                            f"Not whole cases: {cases:,.2f} cases written; taking {whole} cases"))
            cases = whole
        if case:
            quantity = cases * case
            notes.append(tr(f"按箱写：{cases:,.0f} 箱 × 箱规 {case:,.0f} = {quantity:,.0f} 件",
                            f"Written in cases: {cases:,.0f} cases × case pack {case:,.0f} = {quantity:,.0f} pcs"))
        else:
            quantity = None
            notes.append(tr(f"按箱写（{cases:,.0f} 箱），但没有箱规，件数无法换算，请人工确认",
                            f"Written in cases ({cases:,.0f}) but no case pack is known; pieces can't be worked out — check by hand"))
    else:
        quantity = line.quantity
        cases = line.quantity / case if case else None
    if line.unit == UNIT_PC and cases is not None and abs(cases - round(cases)) > 1e-9:
        # Not a whole number of cases: round down to whole cases.
        whole = math.floor(cases + 1e-9)
        quantity = whole * case
        if whole:
            notes.append(tr(
                f"非整箱：{line.quantity:,.0f} 件 ÷ 箱规 {case:,.0f} = {cases:,.2f} 箱，按 {whole} 箱 = {quantity:,.0f} 件",
                f"Not whole cases: {line.quantity:,.0f} pcs ÷ case pack {case:,.0f} = {cases:,.2f} cases; "
                f"taking {whole} cases = {quantity:,.0f} pcs",
            ))
        else:
            notes.append(tr(f"不足一箱：{line.quantity:,.0f} 件，箱规 {case:,.0f}，向下取整为 0",
                            f"Under a case: {line.quantity:,.0f} pcs, case pack {case:,.0f}; rounded down to 0"))
        cases = whole
    if conflicted:
        notes.append(tr("与系统建议相反：", "Opposite to the system's suggestion: ")
                     + tr("、", ", ").join(sorted({operation(_kind(d.action, _pool(d))) for d in conflicted})))
    system_qty = sum(d.quantity or 0 for d in replaced) if replaced else None
    if replaced and quantity is not None and system_qty != quantity:
        notes.append(tr(f"系统建议 {system_qty:,.0f} 件 → 外部需求 {quantity:,.0f} 件",
                        f"System suggested {system_qty:,.0f} pcs → external request {quantity:,.0f} pcs"))

    if len(matches) > 1:
        sku = f"{line.base}（{len(matches)} 口味）"
    elif lead is not None:
        sku = lead.sku
    else:
        sku = line.base
    if line.action == CROSS_REGION:
        to = line.to_region
    elif line.action == RETURN_TO_WHOLESALE:
        to = line.warehouse  # back into the same site's wholesale stock
    elif line.action == REPLENISH_RETAIL:
        to = "NJ(Heller)" if line.region == "NJ" else "CA"
    else:
        to = line.region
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
        note=tr("；", "; ").join(notes),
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
            if d.product_id in ids and _same_place(d.from_warehouse or "", line.warehouse)
        ]
        replaced = [d for d in same_place if _decision_key(d)[2] == line.kind]
        opposite = _OPPOSITE.get(line.kind, set())
        conflicted = [d for d in same_place if _decision_key(d)[2] in opposite]
        gone = {id(d) for d in replaced + conflicted}
        keep = [d for d in keep if id(d) not in gone]
        decision = _boss_decision(line, products, replaced, conflicted, master)
        if ranks and decision.sales_rank is None:
            decision.sales_rank = ranks.get(decision.product_id)
        out.append(decision)
    return out + keep
