"""The local web UI: `./restock web`.

Runs on the user's own machine. Pages read a day's raw/ folder, compute it under
the current settings (cached until the data, settings or boss list change),
and render. "拉取最新数据" logs in exactly like the CLI — a Chrome window opens
on this machine — in a background thread the page polls.
"""

import io
import json
import tempfile
import threading
from collections import Counter
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Optional

from urllib.parse import urlencode

from fastapi import FastAPI, Form, Query, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from pydantic import ValidationError

from restock_advisor import boss, config, pipeline, same_product, settings as settings_mod
from restock_advisor.report.html import _attention_views, _fmt, _tier
from restock_advisor.report.labels import (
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
from restock_advisor.rules.priority import P0, P1, RANK, priority_for_decision
from restock_advisor.settings import Settings
from restock_advisor.products import display_code
from restock_advisor.wash import thumbnail_url

HERE = Path(__file__).parent

TABS = [
    ("transfer", "锁定库存转电商仓", "REPLENISH_RETAIL"),
    ("lock", "锁货", "LOCK_STOCK"),
    ("release", "锁定库存释放", "RELEASE_LOCK"),
    ("cross", "异地调拨", "CROSS_REGION_TRANSFER"),
]
ACTION_TAB = {action: key for key, _, action in TABS}

#: Warehouse filter on 操作清单 — the warehouse the operation is carried out at
#: (where the stock moves / is locked / is released from).
WAREHOUSES = [("NJ(Ethel)", "Ethel"), ("NJ(Heller)", "Heller"), ("CA", "洛杉矶")]

VERDICT_ZH = {
    "dc temu": "DC Temu 已剔除",
    "overdue": "逾期太久已剔除",
    "low price": "价格过低已剔除",
    "counted": "计入",
    "counted, price unknown": "计入（价格未知）",
}

DETAIL_LABELS = {
    "cover_days": "当前覆盖天数",
    "required_days": "目标天数",
    "daily_demand": "区域日需求（件/天）",
    "available": "现有（件）",
    "required": "需要（件）",
    "shortfall": "缺口（件）",
    "need_cases": "缺口（箱）",
    "unfilled": "仍未补上（件）",
    "source_available": "来源可用（件）",
    "arrival_days": "期货几天后到",
    "stockout_gap_days": "断货天数",
}


@dataclass
class FetchJob:
    state: str = "idle"  # idle | login | running | done | error
    messages: list[str] = field(default_factory=list)
    date: Optional[str] = None
    lock: threading.Lock = field(default_factory=threading.Lock)

    def log(self, message: str) -> None:
        with self.lock:
            self.messages.append(message)

    def snapshot(self) -> dict:
        with self.lock:
            return {"state": self.state, "messages": list(self.messages), "date": self.date}


@dataclass
class View:
    """Everything a page shows for one day."""

    day: str
    result: pipeline.RunResult
    decisions: list  # system decisions with the boss's list merged in
    boss_text: str
    boss_parsed: boss.Parsed
    settings_source: str  # "当前参数" or "当时的参数快照"


def create_app(out_dir: Path = config.OUT_DIR, settings_path: Optional[Path] = None) -> FastAPI:
    app = FastAPI(title="Restock Advisor")
    templates = Jinja2Templates(directory=str(HERE / "templates"))
    templates.env.globals.update(
        fmt=_fmt, tier=_tier, tabs=TABS, verdict_zh=VERDICT_ZH, differs=_differs
    )
    app.mount("/static", StaticFiles(directory=str(HERE / "static")), name="static")

    cache: dict[tuple, View] = {}
    job = FetchJob()

    # --- data ---------------------------------------------------------------

    def days() -> list[str]:
        if not out_dir.exists():
            return []
        return sorted(
            (d.name for d in out_dir.glob("????-??-??") if (d / "raw" / "rows.json").exists()),
            reverse=True,
        )

    def current_settings() -> Settings:
        return settings_mod.load(settings_path)

    def day_settings(day: str) -> tuple[Settings, str]:
        snap = out_dir / day / "settings.json"
        if snap.exists():
            try:
                return Settings.model_validate_json(snap.read_text(encoding="utf-8")), "当时的参数快照"
            except ValidationError:
                pass
        return current_settings(), "当前参数"

    def boss_path(day: str) -> Path:
        return out_dir / day / "boss.txt"

    def view(day: str) -> View:
        raw_dir = out_dir / day / "raw"
        s, source = day_settings(day)
        boss_text = boss_path(day).read_text(encoding="utf-8") if boss_path(day).exists() else ""
        key = (
            day,
            s.model_dump_json(),
            (raw_dir / "rows.json").stat().st_mtime,
            boss_text,
        )
        if key not in cache:
            result = pipeline.compute(pipeline.load(raw_dir), s)
            parsed = boss.parse(boss_text)
            ranks = {p.product_id: i for i, p in enumerate(result.ranked, start=1)}
            merged = boss.merge(result.decisions, parsed, result.ranked, ranks)
            cache.clear()
            cache[key] = View(day, result, merged, boss_text, parsed, source)
        return cache[key]

    def pick_day(d: Optional[str]) -> Optional[str]:
        available = days()
        if d in available:
            return d
        return available[0] if available else None

    def page(request: Request, name: str, **ctx):
        return templates.TemplateResponse(
            request, name, {"days": days(), "job": job.snapshot(), **ctx}
        )

    # --- shaping rows for templates ------------------------------------------

    def product_map(v: View) -> dict:
        return {p.product_id: p for p in v.result.ranked}

    def decision_rows(v: View) -> list[dict]:
        products = product_map(v)
        index = v.result.priority_index
        rows = []
        for d in v.decisions:
            p = products.get(d.product_id)
            tier = d.priority or priority_for_decision(d, index)
            rows.append(
                {
                    "d": d,
                    "tab": ACTION_TAB.get(d.action, "transfer"),
                    "tier": tier,
                    "zh": chinese_action(d) or d.action,
                    "thumb": thumbnail_url(p.image_path) if p else None,
                    "name": p.name if p else "",
                    "status": status_zh(p) if p else "",
                    "basis": basis_zh(p) if p else "",
                    "listing": listing_alert_zh(d),
                    "details": [
                        (DETAIL_LABELS.get(k, k), _num(v_)) for k, v_ in d.details.items()
                        if k in DETAIL_LABELS
                    ],
                }
            )
        rows.sort(key=lambda r: (RANK.get(r["tier"], 9), -(r["d"].quantity or 0)))
        return rows

    def summary(v: View, rows: list[dict], wh: Optional[set] = None) -> dict:
        if wh:
            rows = [r for r in rows if r["d"].from_warehouse in wh]
        by_tab = {}
        for key, label, _ in TABS:
            mine = [r for r in rows if r["tab"] == key]
            by_tab[key] = {
                "label": label,
                "count": len(mine),
                "cases": sum(r["d"].quantity_cases or 0 for r in mine),
                "pcs": sum(r["d"].quantity or 0 for r in mine),
                "urgent": sum(1 for r in mine if r["tier"] in (P0, P1)),
            }
        hints = Counter(hint_type_zh(h) for h in v.result.hints)
        return {
            "tabs": by_tab,
            "p0": sum(1 for r in rows if r["tier"] == P0),
            "p1": sum(1 for r in rows if r["tier"] == P1),
            "hints": dict(hints),
            "listing": len(v.result.listing),
            "attention": sum(
                int(rp.transfer_needs_attention) + int(rp.lock_needs_attention)
                for rp in v.result.priorities
            ),
            "boss": sum(1 for r in rows if r["d"].source != boss.SOURCE_SYSTEM),
        }

    # --- pages --------------------------------------------------------------

    @app.get("/", response_class=HTMLResponse)
    def overview(request: Request, d: Optional[str] = None):
        day = pick_day(d)
        if day is None:
            return page(request, "empty.html")
        v = view(day)
        rows = decision_rows(v)
        return page(request, "overview.html", day=day, v=v, s=summary(v, rows))

    @app.get("/actions", response_class=HTMLResponse)
    def actions(request: Request, d: Optional[str] = None,
                tab: list[str] = Query(default=[]), all: int = 0, only_boss: int = 0,
                wh: list[str] = Query(default=[])):
        day = pick_day(d)
        if day is None:
            return page(request, "empty.html")
        v = view(day)
        rows = decision_rows(v)
        # Both filters are multi-select; empty = everything. Canonical order,
        # unknown values dropped.
        tabs_on = [key for key, _, _ in TABS if key in set(tab)]
        whs_on = [code for code, _ in WAREHOUSES if code in set(wh)]
        s = summary(v, rows, set(whs_on))
        shown = rows
        if tabs_on:
            shown = [r for r in shown if r["tab"] in tabs_on]
        if whs_on:
            shown = [r for r in shown if r["d"].from_warehouse in whs_on]
        if only_boss:
            shown = [r for r in shown if r["d"].source != boss.SOURCE_SYSTEM]
        hidden = 0
        if not all:
            urgent = [r for r in shown if r["tier"] in (P0, P1)]
            hidden = len(shown) - len(urgent)
            shown = urgent
        url = _url_builder(day, all, only_boss, tabs_on, whs_on)
        known = dict(WAREHOUSES)
        return page(request, "actions.html", day=day, v=v, s=s, rows=shown,
                    code=lambda sku: display_code(sku, v.result.codes),
                    all=all, only_boss=only_boss, hidden=hidden, url=url,
                    picked_names="、".join(known[c] for c in whs_on),
                    tab_pills=_pills(url, "tab", "全部操作",
                                     [(k, label, s["tabs"][k]["count"]) for k, label, _ in TABS], tabs_on),
                    wh_pills=_pills(url, "wh", "全部仓库",
                                    [(c, n, None) for c, n in WAREHOUSES], whs_on))

    @app.post("/boss", response_class=HTMLResponse)
    def boss_input(request: Request, d: str = Form(...), text: str = Form(""),
                   op: str = Form("preview")):
        day = pick_day(d)
        if op == "apply":
            boss_path(day).write_text(text, encoding="utf-8")
            return RedirectResponse(f"/actions?d={day}&only_boss=1&all=1", status_code=303)
        if op == "clear":
            boss_path(day).unlink(missing_ok=True)
            return RedirectResponse(f"/actions?d={day}", status_code=303)
        v = view(day)
        parsed = boss.parse(text)
        preview = boss.merge(v.result.decisions, parsed, v.result.ranked)
        boss_rows = [x for x in preview if x.source != boss.SOURCE_SYSTEM]
        return page(request, "boss_preview.html", day=day, text=text, parsed=parsed,
                    code=lambda sku: display_code(sku, v.result.codes),
                    boss_rows=boss_rows, op_zh=boss.OPERATION_ZH)

    @app.get("/attention", response_class=HTMLResponse)
    def attention(request: Request, d: Optional[str] = None, kind: str = ""):
        day = pick_day(d)
        if day is None:
            return page(request, "empty.html")
        v = view(day)
        descriptions = {p.product_id: p.name for p in v.result.ranked}
        gaps = _attention_views(v.result.priorities, descriptions, cross_region_notes_zh(v.decisions))
        hints = [
            {"type": hint_type_zh(h), "sku": display_code(h.sku, v.result.codes), "name": descriptions.get(h.product_id, ""),
             "region": hint_region_zh(h), "rank": h.sales_rank, "text": hint_text_zh(h)}
            for h in v.result.hints
        ]
        listing = [
            {"sku": display_code(a.sku, v.result.codes), "name": descriptions.get(a.product_id, ""), "region": a.region,
             "rank": a.sales_rank, "text": listing_alert_text_zh(a)}
            for a in v.result.listing
        ]
        kinds = Counter(h["type"] for h in hints)
        if listing:
            kinds["直播间 listing 调整"] = len(listing)
        if gaps:
            kinds["缺口无法解决（PX / 无货可调）"] = len(gaps)
        return page(request, "attention.html", day=day, v=v, gaps=gaps, hints=hints,
                    code=lambda sku: display_code(sku, v.result.codes),
                    listing=listing, kinds=kinds, kind=kind)

    @app.get("/settings", response_class=HTMLResponse)
    def settings_page(request: Request, d: Optional[str] = None):
        return page(request, "settings.html", day=pick_day(d), current=current_settings(),
                    default=Settings(), groups=settings_mod.fields_by_group(), draft=None,
                    errors=[], diff=None, lists=_lists())

    @app.post("/settings", response_class=HTMLResponse)
    async def settings_submit(request: Request):
        form = await request.form()
        op = form.get("op", "trial")
        day = pick_day(form.get("d"))
        if op == "reset":
            settings_mod.save(Settings(), settings_path)
            if day:
                settings_mod.snapshot(Settings(), out_dir / day)
            return RedirectResponse(f"/settings?d={day or ''}&saved=1", status_code=303)
        values = {k: v for k, v in form.items() if k in Settings.model_fields}
        try:
            draft = Settings(**values)
        except ValidationError as exc:
            return page(request, "settings.html", day=day, current=current_settings(),
                        default=Settings(), groups=settings_mod.fields_by_group(),
                        draft=values, errors=[e["msg"] for e in exc.errors()], diff=None,
                        lists=_lists())
        if op == "save":
            settings_mod.save(draft, settings_path)
            if day:
                settings_mod.snapshot(draft, out_dir / day)
            return RedirectResponse(f"/?d={day or ''}", status_code=303)
        diff = None
        if day:
            raw = pipeline.load(out_dir / day / "raw")
            diff = _diff(pipeline.compute(raw, day_settings(day)[0]), pipeline.compute(raw, draft))
        return page(request, "settings.html", day=day, current=current_settings(),
                    default=Settings(), groups=settings_mod.fields_by_group(),
                    draft=draft.model_dump(), errors=[], diff=diff, lists=_lists())

    @app.post("/recompute")
    def recompute(d: str = Form(...)):
        day = pick_day(d)
        settings_mod.snapshot(current_settings(), out_dir / day)
        cache.clear()
        return RedirectResponse(f"/?d={day}", status_code=303)

    @app.get("/history", response_class=HTMLResponse)
    def history(request: Request):
        rows = []
        for day in days():
            snap = out_dir / day / "settings.json"
            rows.append({
                "day": day,
                "snapshot": snap.exists(),
                "boss": (out_dir / day / "boss.txt").exists(),
            })
        return page(request, "history.html", rows=rows)

    @app.get("/export")
    def export(d: Optional[str] = None):
        from restock_advisor.report.workbook import write_workbook

        day = pick_day(d)
        v = view(day)
        r = v.result
        with tempfile.TemporaryDirectory() as tmp:
            path = write_workbook(
                Path(tmp) / "decisions.xlsx", r.ranked, r.warehouses, v.decisions,
                r.manifest(), r.priorities, r.listing, r.hints,
            )
            data = path.read_bytes()
        return Response(
            data,
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition": f'attachment; filename="restock-{day}.xlsx"'},
        )

    # --- fetch --------------------------------------------------------------

    @app.post("/fetch")
    def start_fetch():
        with job.lock:
            if job.state in ("login", "running"):
                return JSONResponse({"ok": False, "message": "已经在拉取中"})
            job.state, job.messages, job.date = "login", ["正在打开登录窗口，请在弹出的 Chrome 里登录…"], None
        threading.Thread(target=_run_fetch, daemon=True).start()
        return JSONResponse({"ok": True})

    @app.get("/fetch/status")
    def fetch_status():
        return JSONResponse(job.snapshot())

    def _run_fetch():
        from restock_advisor.auth import LoginAborted, get_token

        today = date.today().isoformat()
        try:
            token = get_token()
            with job.lock:
                job.state = "running"
            job.log("已登录。")
            s = current_settings()
            pipeline.fetch(out_dir / today / "raw", token, s, log=job.log)
            settings_mod.snapshot(s, out_dir / today)
            cache.clear()
            with job.lock:
                job.state, job.date = "done", today
            job.log("完成。")
        except LoginAborted as exc:
            with job.lock:
                job.state = "error"
            job.log(str(exc))
        except Exception as exc:  # surfaced on the page, not swallowed
            with job.lock:
                job.state = "error"
            job.log(f"拉取失败：{exc}")

    return app


def _url_builder(day, all_, only_boss, tabs_on, whs_on):
    """url(**changes) → an /actions link keeping every other filter as is.
    `tab` and `wh` are lists (repeated query keys)."""
    def url(**changes) -> str:
        scalars = {"d": day, "all": all_, "only_boss": only_boss}
        scalars.update({k: v for k, v in changes.items() if k not in ("tab", "wh")})
        pairs = list(scalars.items())
        pairs += [("tab", t) for t in changes.get("tab", tabs_on)]
        pairs += [("wh", w) for w in changes.get("wh", whs_on)]
        return "/actions?" + urlencode(pairs)
    return url


def _pills(url, key: str, all_label: str, options, chosen: list[str]) -> list[dict]:
    """Toggle pills for a multi-select filter: clicking one adds or removes it;
    the 全部 pill clears the selection."""
    pills = [{"name": all_label, "on": not chosen, "href": url(**{key: []}), "n": None}]
    for value, name, count in options:
        on = value in chosen
        toggled = [c for c in chosen if c != value] if on else chosen + [value]
        pills.append({"name": name, "on": on, "href": url(**{key: toggled}), "n": count})
    return pills


def _differs(value, default) -> bool:
    """Whether a settings-form value is off its default — numerically, so a
    submitted "14.0" isn't flagged against 14."""
    try:
        return float(value) != float(default)
    except (TypeError, ValueError):
        return str(value).strip() != str(default).strip()


def _num(value) -> str:
    if isinstance(value, float) and not value.is_integer():
        return f"{value:,.1f}"
    return f"{value:,.0f}" if isinstance(value, (int, float)) else str(value)


def _lists() -> list[tuple[str, str]]:
    return [
        ("同款合并", "；".join(" = ".join(g) for g in same_product.GROUPS)),
        ("排除的分类", "Jewelry（饰品）"),
        ("电商专用前缀（不释放）", "OL"),
        ("DC Temu 客户 code", config.DC_TEMU_CUSTOMER_CODE),
        ("仓库 → 地区", "；".join(f"{k} → {'美东' if v == 'NJ' else '美西'}" for k, v in config.ORDER_WAREHOUSE_REGION.items())),
    ]


def _diff(before: pipeline.RunResult, after: pipeline.RunResult) -> list[dict]:
    """Per operation: count and pcs before vs after, and SKUs that appear or
    disappear."""
    out = []
    for key, label, action in TABS:
        b = [d for d in before.decisions if d.action == action]
        a = [d for d in after.decisions if d.action == action]
        bs = {display_code(d.sku, before.codes) for d in b}
        as_ = {display_code(d.sku, after.codes) for d in a}
        out.append({
            "label": label,
            "count": (len(b), len(a)),
            "pcs": (sum(d.quantity or 0 for d in b), sum(d.quantity or 0 for d in a)),
            "added": sorted(as_ - bs)[:30],
            "removed": sorted(bs - as_)[:30],
        })
    return out
