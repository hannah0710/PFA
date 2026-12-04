"""/api/restock — what the restock pages call.

A day's raw/ folder is computed under that day's settings snapshot (or the
current settings) with the external ad-hoc list merged in, and cached until
the data, settings or list change — the same as the old ./restock web.
"""

import tempfile
import threading
from collections import Counter
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Optional
from urllib.parse import quote

from fastapi import APIRouter, Body, HTTPException, Query
from fastapi.responses import Response
from pydantic import ValidationError

from pfa_tools.core import jobs
from pfa_tools.core.i18n import field, lang, tr
from pfa_tools.integrations.pfa.auth import tokens
from pfa_tools.integrations.pfa.client import PfaApiError
from pfa_tools.tools.restock import boss, config, pending, pipeline, release_orders, same_product
from pfa_tools.tools.restock import settings as settings_mod
from pfa_tools.tools.restock import history as pull_log  # `history` is the endpoint below
from pfa_tools.tools.restock.products import display_code
from pfa_tools.tools.restock.report.html import _attention_views
from pfa_tools.tools.restock.report.labels import (
    basis_zh,
    chinese_action,
    cross_region_notes_zh,
    hint_region_zh,
    hint_text_zh,
    hint_type_zh,
    listing_alert_text_zh,
    listing_alert_zh,
    status_zh,
)
from pfa_tools.tools.restock.rules.priority import P0, P1, RANK, priority_for_decision
from pfa_tools.tools.restock.settings import Settings
from pfa_tools.tools.restock.wash import thumbnail_url

router = APIRouter(prefix="/api/restock", tags=["restock"])
TOOL = "restock"

#: (key, Chinese, English, action) — the operation tabs on 操作清单.
TABS = [
    ("transfer", "锁定库存转电商仓", "Locked → e-com", "REPLENISH_RETAIL"),
    ("lock", "锁货", "Lock stock", "LOCK_STOCK"),
    ("release", "锁定库存释放", "Release locks", "RELEASE_LOCK"),
    ("cross", "异地调拨", "Cross-region", "CROSS_REGION_TRANSFER"),
    ("return", "电商仓退回批发仓", "E-com → wholesale", "RETURN_TO_WHOLESALE"),
]
ACTION_TAB = {action: key for key, _, _, action in TABS}


def tab_labels() -> dict[str, str]:
    """tab key → its label in the request's language."""
    return {key: tr(zh, en) for key, zh, en, _ in TABS}


#: Warehouse filter on 操作清单 — where the operation is carried out.
WAREHOUSES = [("NJ(Ethel)", "Ethel", "Ethel"), ("NJ(Heller)", "Heller", "Heller"), ("CA", "洛杉矶", "LA")]

VERDICT_ZH = {
    "dc temu": ("DC Temu 已剔除", "DC Temu, dropped"),
    "overdue": ("逾期太久已剔除", "Overdue too long, dropped"),
    "low price": ("价格过低已剔除", "Price too low, dropped"),
    "counted": ("计入", "Counted"),
    "counted, price unknown": ("计入（价格未知）", "Counted (price unknown)"),
}

DETAIL_LABELS = {
    "cover_days": ("当前覆盖天数", "Cover now (days)"),
    "required_days": ("目标天数", "Target (days)"),
    "daily_demand": ("区域日需求（件/天）", "Regional demand (pcs/day)"),
    "available": ("现有（件）", "Available (pcs)"),
    "required": ("需要（件）", "Required (pcs)"),
    "shortfall": ("缺口（件）", "Short (pcs)"),
    "need_cases": ("缺口（箱）", "Short (cases)"),
    "unfilled": ("仍未补上（件）", "Still short (pcs)"),
    "source_available": ("来源可用（件）", "Source available (pcs)"),
    "arrival_days": ("期货几天后到", "Expected stock lands in (days)"),
    "stockout_gap_days": ("断货天数", "Out-of-stock days"),
}


@dataclass
class View:
    """Everything a page shows for one day."""

    day: str
    result: pipeline.RunResult
    decisions: list  # system decisions with the external list merged in
    boss_text: str
    boss_parsed: boss.Parsed
    settings_source: str  # "当时的参数快照" or "当前参数"
    #: What the Wait Auditing online orders took off — system and external.
    pending: Optional["pending.Applied"] = None


_cache: dict[tuple, View] = {}
_cache_lock = threading.Lock()


# --- data -------------------------------------------------------------------------


def out_dir() -> Path:
    return config.OUT_DIR


def days() -> list[str]:
    root = out_dir()
    if not root.exists():
        return []
    return sorted(
        (d.name for d in root.glob("????-??-??") if (d / "raw" / "rows.json").exists()),
        reverse=True,
    )


def pick_day(d: Optional[str]) -> str:
    available = days()
    if d in available:
        return d
    if d:
        raise HTTPException(404, tr(f"没有 {d} 的数据", f"No data for {d}"))
    if not available:
        raise HTTPException(404, tr("还没有数据", "No data yet"))
    return available[0]


def day_settings(day: str) -> tuple[Settings, str]:
    snap = out_dir() / day / "settings.json"
    if snap.exists():
        try:
            return Settings.model_validate_json(snap.read_text(encoding="utf-8")), tr("当时的参数快照", "the settings snapshot of that day")
        except ValidationError:
            pass
    return settings_mod.load(), tr("当前参数", "the current settings")


def boss_path(day: str) -> Path:
    return out_dir() / day / "boss.txt"


def view(day: str) -> View:
    raw_dir = out_dir() / day / "raw"
    s, source = day_settings(day)
    text = boss_path(day).read_text(encoding="utf-8") if boss_path(day).exists() else ""
    mtimes = tuple(
        (raw_dir / f).stat().st_mtime if (raw_dir / f).exists() else 0
        for f in ("rows.json", pending.FILE, release_orders.FILE, "products.json")
    )
    # Notes and labels are worded in the request's language, so it's part of the key.
    key = (day, s.model_dump_json(), mtimes, text, lang())
    with _cache_lock:
        if key not in _cache:
            result = pipeline.compute(pipeline.load(raw_dir), s)
            parsed = boss.parse(text)
            ranks = {p.product_id: i for i, p in enumerate(result.ranked, start=1)}
            # External requests over the system's suggestions, then whatever
            # is already ordered and waiting approval comes off both.
            merged = boss.merge(result.before_pending, parsed, result.ranked, ranks, master=result.raw.master)
            merged, _ = result.cleared.drop(merged)  # external requests there get a note
            wholesale_of = dict(result.wholesale_of)
            for m in result.raw.master or []:
                wholesale_of[f"boss:{str(m.get('number') or '').strip().upper()}"] = m.get("id") or ""
            applied = pending.apply(merged, result.raw.pending, wholesale_of)
            applied.pulled_at = (result.raw.pending or {}).get("pulled_at")
            final = _with_release_orders(applied.decisions, raw_dir, result, wholesale_of)
            _cache.clear()
            _cache[key] = View(day, result, final, text, parsed, source, applied)
        return _cache[key]


def _with_release_orders(decisions: list, raw_dir: Path, result, wholesale_of: dict) -> list:
    """Each release with the lock stock orders it comes out of, in its note."""
    raw = release_orders.load(raw_dir)
    if raw is None:
        return decisions
    plans = release_orders.allocate(
        decisions, raw, wholesale_of, lambda d: display_code(d.sku, result.codes)
    )
    out = []
    for d in decisions:
        plan = plans.get(id(d))
        if plan is None:
            out.append(d)
            continue
        text = release_orders.describe(plan)
        out.append(d.model_copy(update={"note": tr("；", "; ").join(x for x in (d.note, text) if x)}))
    return out


def release_codes(v: View) -> list[str]:
    """The 货号 of every release on the day's list."""
    return sorted({display_code(d.sku, v.result.codes) for d in v.decisions if d.action == "RELEASE_LOCK"})


def _num(value) -> str:
    if isinstance(value, float) and not value.is_integer():
        return f"{value:,.1f}"
    return f"{value:,.0f}" if isinstance(value, (int, float)) else str(value)


def decision_rows(v: View) -> list[dict]:
    products = {p.product_id: p for p in v.result.ranked}
    # Codes an external request added that the report doesn't carry: the
    # product master still has a name for them.
    master_names = {
        str(m.get("number") or "").strip().upper(): m.get("name") or ""
        for m in v.result.raw.master or []
    }
    index = v.result.priority_index
    rows = []
    for d in v.decisions:
        p = products.get(d.product_id)
        tier = d.priority or priority_for_decision(d, index)
        rows.append({
            "code": display_code(d.sku, v.result.codes),
            "sku": d.sku,
            "product_id": d.product_id,
            "name": p.name if p else master_names.get(d.product_id.removeprefix("boss:"), ""),
            "thumb": thumbnail_url(p.image_path) if p else None,
            "status": status_zh(p) if p else "",
            "basis": basis_zh(p) if p else "",
            "action": d.action,
            "tab": ACTION_TAB.get(d.action, "transfer"),
            "zh": chinese_action(d) or d.action,
            "tier": tier,
            "sales_rank": d.sales_rank,
            "from": d.from_warehouse or "",
            "to": d.to_warehouse or "",
            "quantity": d.quantity,
            "system_quantity": d.system_quantity,
            "cases": d.quantity_cases,
            "source": d.source,
            "note": d.note,
            "listing": listing_alert_zh(d),
            "reason": d.reason,
            "details": [[tr(*DETAIL_LABELS[k]), _num(x)] for k, x in d.details.items() if k in DETAIL_LABELS],
        })
    rows.sort(key=lambda r: (RANK.get(r["tier"], 9), -(r["quantity"] or 0)))
    return rows


def summary(v: View, rows: list[dict]) -> dict:
    by_tab = {}
    labels = tab_labels()
    for key, _, _, _ in TABS:
        mine = [r for r in rows if r["tab"] == key]
        by_tab[key] = {
            "label": labels[key],
            "count": len(mine),
            "cases": sum(r["cases"] or 0 for r in mine),
            "pcs": sum(r["quantity"] or 0 for r in mine),
            "urgent": sum(1 for r in mine if r["tier"] in (P0, P1)),
        }
    return {
        "tabs": by_tab,
        "p0": sum(1 for r in rows if r["tier"] == P0),
        "p1": sum(1 for r in rows if r["tier"] == P1),
        "hints": dict(Counter(hint_type_zh(h) for h in v.result.hints)),
        "listing": len(v.result.listing),
        "attention": sum(
            int(rp.transfer_needs_attention) + int(rp.lock_needs_attention) for rp in v.result.priorities
        ),
        "boss": sum(1 for r in rows if r["source"] != boss.SOURCE_SYSTEM),
    }


# --- pages ------------------------------------------------------------------------


@router.get("/meta")
def meta() -> dict:
    running = jobs.running(TOOL)
    return {
        "days": days(),
        "tabs": [{"key": k, "label": label} for k, label in tab_labels().items()],
        "warehouses": [{"code": c, "name": tr(zh, en)} for c, zh, en in WAREHOUSES],
        "job": running.as_dict() if running else None,
        "logged_in": tokens.logged_in,
    }


@router.get("/overview")
def overview(d: Optional[str] = None) -> dict:
    day = pick_day(d)
    v = view(day)
    r = v.result
    return {
        "day": day,
        "products": len(r.ranked),
        "jewelry": r.jewelry,
        "latest_recorded": bool(r.day_mode.latest_recorded),
        "settings_source": v.settings_source,
        "stale": list(r.stale) if r.stale else None,
        "summary": summary(v, decision_rows(v)),
        "notes": list(r.notes),
        "pending": _pending_summary(v),
        "order_verdicts": [
            {"label": tr(*VERDICT_ZH[k]) if k in VERDICT_ZH else k, "count": n}
            for k, n in (r.order_verdicts or Counter()).most_common()
        ],
    }


@router.get("/actions")
def actions(d: Optional[str] = None) -> dict:
    day = pick_day(d)
    v = view(day)
    return {
        "day": day,
        "rows": decision_rows(v),
        "boss_text": v.boss_text,
        "boss_lines": len(v.boss_parsed.lines),
        "pending": _pending_summary(v),
        "release_orders": _release_summary(day),
    }


def _release_summary(day: str) -> dict:
    raw = release_orders.load(out_dir() / day / "raw")
    if raw is None:
        return {"pulled": False}
    return {
        "pulled": True, "pulled_at": raw.get("pulled_at"),
        "codes": len(raw.get("codes") or {}), "orders": len(raw.get("orders") or {}),
    }


def _pending_summary(v: View) -> dict:
    a = v.pending
    if a is None or v.result.raw.pending is None:
        return {"pulled": False}
    return {
        "pulled": True, "pulled_at": a.pulled_at, "orders": a.orders,
        "dropped": a.dropped, "reduced": a.reduced,
        "lines": [
            {
                "order": l.order, "trade": l.trade, "warehouse": l.warehouse,
                "item": l.item, "quantity": l.quantity, "deducted": l.deducted,
                "matched": [display_code(x, v.result.codes) for x in dict.fromkeys(l.matched)],
                "why": l.why,
            }
            for l in a.lines
        ],
    }


@router.post("/boss/preview")
def boss_preview(body: dict = Body(...)) -> dict:
    day = pick_day(body.get("d"))
    text = str(body.get("text") or "")
    v = view(day)
    parsed = boss.parse(text)
    merged = boss.merge(v.result.decisions, parsed, v.result.ranked, master=v.result.raw.master)
    external = [x for x in merged if x.source != boss.SOURCE_SYSTEM]
    lines = []
    for line, dec in zip(parsed.lines, external):
        lines.append({
            "line_no": line.line_no, "text": line.text, "warehouse": line.warehouse,
            "operation": line.operation_zh, "code": display_code(dec.sku, v.result.codes),
            "quantity": line.quantity if line.unit == boss.UNIT_PC else dec.quantity,
            "cases": dec.quantity_cases, "unit": line.unit, "urgent": line.urgent,
            "note": dec.note, "source": dec.source,
        })
    return {
        "day": day,
        "lines": lines,
        "errors": [{"line": no, "text": t, "why": why} for no, t, why in parsed.errors],
    }


@router.put("/boss")
def boss_apply(body: dict = Body(...)) -> dict:
    day = pick_day(body.get("d"))
    text = str(body.get("text") or "")
    path = boss_path(day)
    before = path.read_text(encoding="utf-8") if path.exists() else ""
    if text.strip() == before.strip():
        return {"day": day, "lines": len(boss.parse(text).lines)}
    replaced = pull_log.archive(out_dir() / day, pull_log.BOSS, [path])
    if text.strip():
        path.write_text(text, encoding="utf-8")
    else:
        path.unlink(missing_ok=True)
    lines = len(boss.parse(text).lines)
    pull_log.log(out_dir() / day, pull_log.BOSS, action="清除" if not text.strip() else "更新", lines=lines, replaced=replaced)
    return {"day": day, "lines": lines}


@router.get("/attention")
def attention(d: Optional[str] = None) -> dict:
    day = pick_day(d)
    v = view(day)
    codes = v.result.codes
    descriptions = {p.product_id: p.name for p in v.result.ranked}
    gaps = [
        {
            "code": display_code(a.sku, codes), "name": a.description, "region": a.region,
            "type": tr("转电商仓", "Transfer") if a.type == "Transfer" else tr("锁货", "Lock"), "tier": a.priority,
            "sales_rank": a.sales_rank, "gap": a.gap, "cover_days": a.cover_days, "reason": a.reason,
        }
        for a in _attention_views(v.result.priorities, descriptions, cross_region_notes_zh(v.decisions))
    ]
    hints = [
        {"type": hint_type_zh(h), "code": display_code(h.sku, codes), "name": descriptions.get(h.product_id, ""),
         "region": hint_region_zh(h), "sales_rank": h.sales_rank, "text": hint_text_zh(h)}
        for h in v.result.hints
    ]
    listing = [
        {"code": display_code(a.sku, codes), "name": descriptions.get(a.product_id, ""), "region": a.region,
         "sales_rank": a.sales_rank, "text": listing_alert_text_zh(a)}
        for a in v.result.listing
    ]
    return {"day": day, "hints": hints, "listing": listing, "gaps": gaps}


# --- settings ---------------------------------------------------------------------


def _lists() -> list[list[str]]:
    return [
        [tr("同款合并", "Same product merged"), tr("；", "; ").join(" = ".join(g) for g in same_product.GROUPS)],
        [tr("排除的分类", "Excluded category"), tr("Jewelry（饰品）", "Jewelry")],
        [tr("电商专用前缀（不释放）", "E-com-only prefix (never released)"), "OL"],
        [tr("DC Temu 客户 code", "DC Temu customer code"), config.DC_TEMU_CUSTOMER_CODE],
        [tr("仓库 → 地区", "Warehouse → region"), tr("；", "; ").join(
            f"{k} → " + (tr("美东", "East") if r == "NJ" else tr("美西", "West"))
            for k, r in config.ORDER_WAREHOUSE_REGION.items()
        )],
    ]


@router.get("/settings")
def get_settings() -> dict:
    return {
        "current": settings_mod.load().model_dump(),
        "defaults": Settings().model_dump(),
        "groups": [
            {"group": field(fields[0][1])["group"], "fields": [{"name": n, **field(meta)} for n, meta in fields]}
            for _, fields in settings_mod.fields_by_group()
        ],
        "lists": _lists(),
    }


def _validated(body: dict) -> Settings:
    values = {k: x for k, x in body.items() if k in Settings.model_fields}
    try:
        return Settings(**values)
    except ValidationError as exc:
        raise HTTPException(422, [e["msg"] for e in exc.errors()])


@router.put("/settings")
def save_settings(body: dict = Body(...), d: Optional[str] = None) -> dict:
    """Save, and apply to the day being looked at (its settings snapshot)."""
    s = _validated(body)
    settings_mod.save(s)
    if d in days():
        settings_mod.snapshot(s, out_dir() / d)
    return get_settings()


@router.post("/settings/reset")
def reset_settings(d: Optional[str] = None) -> dict:
    settings_mod.save(Settings())
    if d in days():
        settings_mod.snapshot(Settings(), out_dir() / d)
    return get_settings()


@router.post("/settings/trial")
def trial(body: dict = Body(...), d: Optional[str] = None) -> dict:
    """Per operation: count and pcs under the day's settings vs these, and the
    SKUs that appear or disappear."""
    draft = _validated(body)
    day = pick_day(d)
    raw = pipeline.load(out_dir() / day / "raw")
    before = pipeline.compute(raw, day_settings(day)[0])
    after = pipeline.compute(raw, draft)
    rows = []
    labels = tab_labels()
    for key, _, _, action in TABS:
        label = labels[key]
        b = [x for x in before.decisions if x.action == action]
        a = [x for x in after.decisions if x.action == action]
        bs = {display_code(x.sku, before.codes) for x in b}
        as_ = {display_code(x.sku, after.codes) for x in a}
        rows.append({
            "label": label,
            "count": [len(b), len(a)],
            "pcs": [sum(x.quantity or 0 for x in b), sum(x.quantity or 0 for x in a)],
            "added": sorted(as_ - bs)[:30],
            "removed": sorted(bs - as_)[:30],
        })
    return {"day": day, "rows": rows}


@router.post("/recompute")
def recompute(body: dict = Body(...)) -> dict:
    """Recompute a day under the current settings (replaces its snapshot)."""
    day = pick_day(body.get("d"))
    settings_mod.snapshot(settings_mod.load(), out_dir() / day)
    with _cache_lock:
        _cache.clear()
    return {"day": day}


@router.get("/history")
def history() -> list[dict]:
    return [
        {
            "day": day,
            "snapshot": (out_dir() / day / "settings.json").exists(),
            "boss": (out_dir() / day / "boss.txt").exists(),
            "pulls": pull_log.entries(out_dir() / day),
        }
        for day in days()
    ]


def filtered(v: View, wh: list[str], tab: list[str], all_: bool, only_boss: bool) -> list:
    """The decisions 操作清单 shows under these filters (same rules as the page)."""
    index = v.result.priority_index
    out = []
    for d in v.decisions:
        tier = d.priority or priority_for_decision(d, index)
        if wh and (d.from_warehouse or "") not in wh:
            continue
        if tab and ACTION_TAB.get(d.action, "transfer") not in tab:
            continue
        if only_boss and d.source == boss.SOURCE_SYSTEM:
            continue
        if not all_ and tier not in (P0, P1):
            continue
        out.append(d)
    return out


@router.get("/export")
def export(
    d: Optional[str] = None,
    scope: str = Query("all", pattern="^(all|filtered)$"),
    wh: list[str] = Query(default=[]),
    tab: list[str] = Query(default=[]),
    all: int = 0,
    only_boss: int = 0,
) -> Response:
    """The whole workbook, or (scope=filtered) just the list 操作清单 is
    showing: its Actions sheet, the filters used, and Run Info."""
    from openpyxl import load_workbook

    from pfa_tools.tools.restock.report.workbook import write_workbook

    day = pick_day(d)
    v = view(day)
    r = v.result
    decisions = v.decisions
    if scope == "filtered":
        decisions = filtered(v, wh, tab, bool(all), bool(only_boss))
    with tempfile.TemporaryDirectory() as tmp:
        path = write_workbook(
            Path(tmp) / "decisions.xlsx", r.ranked, r.warehouses, decisions,
            r.manifest(), r.priorities, r.listing, r.hints, codes=r.codes,
        )
        if scope == "filtered":
            book = load_workbook(path)
            for name in list(book.sheetnames):
                if name not in ("Actions", "Run Info"):
                    del book[name]
            info = book.create_sheet(tr("筛选条件", "Filters"), 1)
            wh_names = {c: tr(zh, en) for c, zh, en in WAREHOUSES}
            tab_names = tab_labels()
            sep = tr("、", ", ")
            for row in (
                (tr("数据日期", "Data date"), day),
                (tr("仓库", "Warehouse"), sep.join(wh_names.get(x, x) for x in wh) or tr("全部仓库", "All warehouses")),
                (tr("操作", "Operation"), sep.join(tab_names.get(x, x) for x in tab) or tr("全部操作", "All operations")),
                (tr("优先级", "Priority"), tr("全部", "All") if all else tr("只看 P0 / P1", "P0 / P1 only")),
                (tr("来源", "Source"), tr("只看外部需求", "External requests only") if only_boss else tr("全部来源", "All sources")),
                (tr("条数", "Rows"), len(decisions)),
            ):
                info.append(list(row))
            info.column_dimensions["A"].width = 12
            info.column_dimensions["B"].width = 40
            book.save(path)
        data = path.read_bytes()
    name = f"restock-{day}-" + tr("当前清单", "current-list") + ".xlsx" if scope == "filtered" else f"restock-{day}.xlsx"
    return Response(
        data,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(name)}"},
    )


# --- pull -------------------------------------------------------------------------


def _pull(job: jobs.Job) -> str:
    today = date.today().isoformat()
    job.progress(tr("登录（请在弹出的 Chrome 窗口里登录）", "Logging in (sign in in the Chrome window that opens)"))
    token = tokens.get()
    s = settings_mod.load()
    try:
        pipeline.fetch(out_dir() / today / "raw", token, s, log=lambda m: job.progress(m))
    except PfaApiError as exc:
        if exc.is_auth_error:
            tokens.forget()
            raise RuntimeError(tr("登录已失效，请重新拉取（会再弹出登录窗口）。", "The login expired; pull again (the login window opens again).")) from exc
        raise
    settings_mod.snapshot(s, out_dir() / today)
    with _cache_lock:
        _cache.clear()
    # Then the lock stock orders behind today's releases — on the same login.
    try:
        _pull_release_orders(today, job, keep_previous=False)
    except Exception as exc:  # the pull itself is saved; this can be redone from the page
        job.message = tr(f"释放订单没查到：{exc}", f"Release orders weren't looked up: {exc}")
    return today


def _pull_pending(day: str, job: jobs.Job) -> str:
    """Only the Wait Auditing online orders, for an already pulled day."""
    from pfa_tools.tools.restock.client import RestockClient

    job.progress(tr("登录（请在弹出的 Chrome 窗口里登录）", "Logging in (sign in in the Chrome window that opens)"))
    token = tokens.get()
    try:
        with RestockClient(token) as client:
            raw_dir = out_dir() / day / "raw"
            replaced = pull_log.archive(
                out_dir() / day, pull_log.PENDING, [raw_dir / pending.FILE, raw_dir / "products.json"]
            )
            got = pending.fetch(client, raw_dir, log=lambda m: job.progress(m))
            # Also the product master (case packs for codes the report lacks).
            pipeline._fetch_products(client, raw_dir, log=lambda m: job.progress(m))
            pull_log.log(out_dir() / day, pull_log.PENDING, pending_orders=len(got.get("orders") or []), replaced=replaced)
    except PfaApiError as exc:
        if exc.is_auth_error:
            tokens.forget()
            raise RuntimeError(tr("登录已失效，请重新刷新（会再弹出登录窗口）。", "The login expired; refresh again (the login window opens again).")) from exc
        raise
    with _cache_lock:
        _cache.clear()
    return day


def _pull_release_orders(day: str, job: jobs.Job, keep_previous: bool = True) -> str:
    """The lock stock orders behind every release on the day's list.

    `keep_previous`: archive the day's earlier lookup first (a full pull has
    already archived it with everything else)."""
    from pfa_tools.tools.restock.client import RestockClient

    codes = release_codes(view(day))
    job.progress(tr("登录（请在弹出的 Chrome 窗口里登录）", "Logging in (sign in in the Chrome window that opens)"))
    token = tokens.get()
    try:
        with RestockClient(token) as client:
            raw_dir = out_dir() / day / "raw"
            replaced = (
                pull_log.archive(out_dir() / day, pull_log.RELEASE_ORDERS, [raw_dir / release_orders.FILE])
                if keep_previous else None
            )
            got = release_orders.fetch(client, raw_dir, codes, log=lambda m: job.progress(m))
            pull_log.log(
                out_dir() / day, pull_log.RELEASE_ORDERS,
                codes=len(got.get("codes") or {}), orders=len(got.get("orders") or {}), replaced=replaced,
            )
    except PfaApiError as exc:
        if exc.is_auth_error:
            tokens.forget()
            raise RuntimeError(tr("登录已失效，请重新点一次（会再弹出登录窗口）。", "The login expired; click again (the login window opens again).")) from exc
        raise
    with _cache_lock:
        _cache.clear()
    return day


@router.post("/release-orders/fetch")
def fetch_release_orders(body: dict = Body(...)) -> dict:
    day = pick_day(body.get("d"))
    running = jobs.running(TOOL)
    if running:
        return running.as_dict()
    return jobs.start(TOOL, tr(f"查找 {day} 的释放订单", f"Find release orders for {day}"), lambda j: _pull_release_orders(day, j)).as_dict()


@router.post("/pending/fetch")
def fetch_pending(body: dict = Body(...)) -> dict:
    day = pick_day(body.get("d"))
    running = jobs.running(TOOL)
    if running:
        return running.as_dict()
    return jobs.start(TOOL, tr(f"刷新 {day} 的待审核订单", f"Refresh Wait Auditing orders for {day}"), lambda j: _pull_pending(day, j)).as_dict()


@router.post("/fetch")
def fetch() -> dict:
    running = jobs.running(TOOL)
    if running:
        return running.as_dict()
    return jobs.start(TOOL, tr("拉取补货数据", "Pull restock data"), _pull).as_dict()


@router.get("/jobs/{job_id}")
def job_status(job_id: str) -> dict:
    job = jobs.get(job_id)
    if job is None:
        raise HTTPException(404, tr("没有这个任务", "No such job"))
    return job.as_dict()
