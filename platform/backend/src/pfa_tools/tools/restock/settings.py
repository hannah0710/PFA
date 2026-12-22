"""Every threshold a person may want to tune, in one place.

Defaults are the values the rules were written with, so a run on default
settings is exactly the CLI's run. The web UI edits these; the CLI uses the
defaults (or `~/.restock-advisor/settings.json` when present).

Each field carries a Chinese label and help text for the settings page (the
English is in `EN`), and a range the form enforces. `build_rules` turns a Settings into rule instances.
"""

import json
from pathlib import Path
from typing import Optional

from pydantic import BaseModel, Field, model_validator

from pfa_tools.core.config import DATA_DIR
from pfa_tools.core.i18n import tr

SETTINGS_PATH = DATA_DIR / "restock" / "settings.json"


#: The groups' English names (each field's English is in EN below).
GROUPS_EN = {
    "需求拆分": "Demand split", "锁定库存转电商仓": "Locked → e-com", "锁货": "Lock stock", "优先级": "Priority",
    "销售状态": "Sales status", "锁定库存释放": "Release locks", "异地调拨": "Cross-region", "数据检查": "Data checks",
}


def _f(default, label: str, help: str, ge=None, le=None, unit: str = "", group: str = ""):
    return Field(
        default,
        ge=ge,
        le=le,
        json_schema_extra={"label": label, "help": help, "unit": unit, "group": group,
                           "group_en": GROUPS_EN.get(group, group)},
    )


class Settings(BaseModel):
    # --- 需求拆分 ---------------------------------------------------------
    nj_share: float = _f(0.70, "美东需求占比", "全国需求里美东（NJ）占多少，美西 = 1 − 美东。", 0.05, 0.95, "", "需求拆分")
    min_region_daily_sales: float = _f(1.0, "地区日均不足多少不加锁货 / 调拨", "按上面的比例分到美东、美西后，过去 7 天日均销量不足这个数的地区，不建议锁货、转电商仓或异地调入（组合装按套算，口味款按整款算）。设为 0 则不限制。", 0, 100, "件/天", "需求拆分")

    # --- 转电商仓 R1 ------------------------------------------------------
    heller_cover_days: float = _f(14, "Heller 电商仓需覆盖天数", "Heller 电商仓现货 + 在途要够卖多少天，不够就从锁定库存转。", 1, 120, "天", "锁定库存转电商仓")
    ca_cover_days: float = _f(10, "CA 电商仓需覆盖天数", "CA 电商仓现货 + 在途要够卖多少天。", 1, 120, "天", "锁定库存转电商仓")

    # --- 锁货 R2 ----------------------------------------------------------
    lock_cover_days: int = _f(60, "锁货覆盖目标", "电商现货 + 在途 + 全部锁货要够卖多少天，不够就锁货。另外，期货锁定还没到货时，电商仓 + 已锁现货撑不到「电商仓需覆盖天数」，也会从批发现货补锁差额。", 7, 365, "天", "锁货")
    expected_max_overdue_days: int = _f(15, "期货逾期超过多少天不再锁", "预计到货日已过这么多天仍未到仓的期货（以及状态为 Receiving 的期货）不参与锁定，列入提示。", 0, 365, "天", "锁货")

    # --- 优先级 -----------------------------------------------------------
    transfer_p0_days: float = _f(3, "转电商仓 P0：覆盖少于", "电商仓覆盖天数低于这个值为 P0。", 0, 60, "天", "优先级")
    transfer_p1_days: float = _f(7, "转电商仓 P1：覆盖少于", "低于这个值为 P1，其余 P2。", 0, 120, "天", "优先级")
    lock_p0_days: float = _f(14, "锁货 P0：覆盖少于", "锁货覆盖天数低于这个值为 P0。", 0, 120, "天", "优先级")
    lock_p1_days: float = _f(30, "锁货 P1：覆盖少于", "低于这个值为 P1，其余 P2。", 0, 365, "天", "优先级")
    px_supply_days: float = _f(7, "PX：源头撑不过", "源头全部用上也撑不过这么多天的销量，判为 PX（转到需要关注）。", 0, 60, "天", "优先级")

    # --- 销售状态 ---------------------------------------------------------
    delisted_ratio: float = _f(0.10, "疑似下架：近期销量 ≤", "最近一天（已录入时连续两天）销量不超过 7 日日均的这个比例，判为疑似下架。", 0, 1, "× 7 日日均", "销售状态")
    slowing_ratio: float = _f(0.50, "动销变慢：近两天日均 ≤", "近两天日均不超过 7 日日均的这个比例，判为动销变慢。", 0, 1, "× 7 日日均", "销售状态")
    surging_ratio: float = _f(2.0, "新品 / 放量：近两天日均 ≥", "近两天日均达到 7 日日均的这个倍数，判为放量。", 1, 10, "× 7 日日均", "销售状态")
    min_weekly_cases: float = _f(5, "判断状态的最低周销量", "7 日销量不足这么多箱的商品不判状态，一律按 7 日日均。", 0, 100, "箱", "销售状态")

    # --- 释放 R3 ----------------------------------------------------------
    release_wholesale_out_keep_days: int = _f(45, "2a 批发断货：电商保留", "批发断货且有批发订单在等时，电商保留这么多天，超出部分释放。", 1, 365, "天", "锁定库存释放")
    order_max_overdue_days: int = _f(14, "2a 订单逾期超过多少天不算", "未确认订单的计划发货日早于今天这么多天以上，视为不会确认。", 0, 365, "天", "锁定库存释放")
    release_trigger_days: int = _f(180, "2b 压货触发", "锁货按 max(30 日, 7 日, 近两天) 日均能撑超过这么多天时释放。", 30, 730, "天", "锁定库存释放")
    release_keep_days: int = _f(120, "2b 压货保留", "2b 释放后保留这么多天。", 7, 730, "天", "锁定库存释放")

    # --- 异地调拨 R4 ------------------------------------------------------
    cross_top_n: int = _f(200, "只对销量前 N 名做异地调拨", "按 7 日销量排名（不含首饰）。", 1, 5000, "名", "异地调拨")
    east_west_dest_short_days: int = _f(30, "美东调美西：美西不足", "美西电商可用不足这么多天才考虑调。", 1, 365, "天", "异地调拨")
    east_west_source_keep_days: int = _f(120, "美东调美西：美东保留", "美东至少保留这么多天，超出部分才可调。", 1, 730, "天", "异地调拨")
    east_west_fill_days: int = _f(90, "美东调美西：补到", "美西补到这么多天的使用量。", 1, 365, "天", "异地调拨")
    east_west_origins: str = _f("India, Turkey", "美东调美西：适用产地", "英文产地名，逗号分隔。", None, None, "", "异地调拨")
    west_east_dest_short_days: int = _f(30, "美西调美东：美东不足", "美东电商可用不足这么多天才考虑调。", 1, 365, "天", "异地调拨")
    west_east_source_keep_days: int = _f(60, "美西调美东：美西保留", "美西至少保留这么多天，超出部分才可调。", 1, 730, "天", "异地调拨")
    west_east_fill_days: int = _f(60, "美西调美东：补到", "美东补到这么多天的使用量。", 1, 365, "天", "异地调拨")
    west_east_origins: str = _f("China", "美西调美东：适用产地", "英文产地名，逗号分隔。", None, None, "", "异地调拨")

    # --- 数据检查 ---------------------------------------------------------
    stale_share: float = _f(0.90, "判定销量未刷新", "和上一次拉取相比，销量完全相同的商品占比达到这个值时提示未刷新。", 0.5, 1, "", "数据检查")

    @model_validator(mode="after")
    def _consistent(self):
        if self.transfer_p0_days > self.transfer_p1_days:
            raise ValueError(tr("转电商仓 P0 天数不能大于 P1 天数", "Transfer P0 days can't exceed P1 days"))
        if self.lock_p0_days > self.lock_p1_days:
            raise ValueError(tr("锁货 P0 天数不能大于 P1 天数", "Lock P0 days can't exceed P1 days"))
        if self.release_keep_days >= self.release_trigger_days:
            raise ValueError(tr("2b 保留天数必须小于触发天数", "2b keep days must be under the trigger days"))
        return self

    @property
    def ca_share(self) -> float:
        return round(1 - self.nj_share, 6)

    def changed(self) -> dict[str, tuple]:
        """{field: (default, current)} for every field off its default."""
        default = Settings()
        return {
            name: (getattr(default, name), getattr(self, name))
            for name in type(self).model_fields
            if getattr(default, name) != getattr(self, name)
        }


#: Each field's (label, help) in English, for a page asked in English.
EN = {
    "nj_share": (
        "East share of demand",
        "How much of national demand is the East (NJ); West = 1 − East.",
    ),
    "min_region_daily_sales": (
        "No lock / transfer below regional daily sales",
        "After splitting by the share above, a region whose 7-day average daily sales is below this gets no lock, e-com transfer or cross-region transfer in (bundles count as sets, flavours as the whole style). 0 means no limit.",
    ),
    "heller_cover_days": (
        "Heller e-com cover days",
        "How many days of sales Heller e-com on hand + inbound should cover; short means transfer from locked stock.",
    ),
    "ca_cover_days": (
        "CA e-com cover days",
        "How many days of sales CA e-com on hand + inbound should cover.",
    ),
    "lock_cover_days": (
        "Lock cover target",
        "How many days of sales e-com on hand + inbound + all locks should cover; short means lock more. Also, while expected locks haven't landed, if e-com + on-hand locks fall short of the e-com cover days, the difference is locked from saleable stock.",
    ),
    "expected_max_overdue_days": (
        "Stop locking expected stock overdue by",
        "Expected stock this many days past its arrival date and not in the warehouse (and expected stock in Receiving) isn't locked; it goes to the hints.",
    ),
    "transfer_p0_days": (
        "Transfer P0: cover under",
        "E-com cover below this is P0.",
    ),
    "transfer_p1_days": (
        "Transfer P1: cover under",
        "Below this is P1; the rest P2.",
    ),
    "lock_p0_days": (
        "Lock P0: cover under",
        "Lock cover below this is P0.",
    ),
    "lock_p1_days": (
        "Lock P1: cover under",
        "Below this is P1; the rest P2.",
    ),
    "px_supply_days": (
        "PX: source lasts under",
        "If the whole source can't cover this many days of sales, it's PX (moved to Attention).",
    ),
    "delisted_ratio": (
        "Maybe delisted: recent sales ≤",
        "Last day's sales (two days running once recorded) at or under this share of the 7-day average means maybe delisted.",
    ),
    "slowing_ratio": (
        "Slowing: 2-day average ≤",
        "A 2-day average at or under this share of the 7-day average means slowing.",
    ),
    "surging_ratio": (
        "New / surging: 2-day average ≥",
        "A 2-day average at this multiple of the 7-day average or more means surging.",
    ),
    "min_weekly_cases": (
        "Minimum weekly sales for a status",
        "Products selling fewer cases than this in 7 days get no status and use the 7-day average.",
    ),
    "release_wholesale_out_keep_days": (
        "2a wholesale out: e-com keeps",
        "When wholesale is out with wholesale orders waiting, e-com keeps this many days; the rest is released.",
    ),
    "order_max_overdue_days": (
        "2a ignore orders overdue by",
        "Unconfirmed orders planned to ship this many days or more before today are taken as never confirming.",
    ),
    "release_trigger_days": (
        "2b overstock trigger",
        "Release when locks last more than this many days at max(30-day, 7-day, 2-day) average.",
    ),
    "release_keep_days": (
        "2b overstock keeps",
        "After a 2b release, keep this many days.",
    ),
    "cross_top_n": (
        "Cross-region for the top N sellers only",
        "By 7-day sales rank (jewelry excluded).",
    ),
    "east_west_dest_short_days": (
        "East → West: West short of",
        "Consider a transfer only when West e-com has less than this many days.",
    ),
    "east_west_source_keep_days": (
        "East → West: East keeps",
        "East keeps at least this many days; only the rest can move.",
    ),
    "east_west_fill_days": (
        "East → West: fill to",
        "Fill West up to this many days of use.",
    ),
    "east_west_origins": (
        "East → West: origins",
        "Origin names in English, comma-separated.",
    ),
    "west_east_dest_short_days": (
        "West → East: East short of",
        "Consider a transfer only when East e-com has less than this many days.",
    ),
    "west_east_source_keep_days": (
        "West → East: West keeps",
        "West keeps at least this many days; only the rest can move.",
    ),
    "west_east_fill_days": (
        "West → East: fill to",
        "Fill East up to this many days of use.",
    ),
    "west_east_origins": (
        "West → East: origins",
        "Origin names in English, comma-separated.",
    ),
    "stale_share": (
        "Sales not refreshed at",
        "Warn that sales weren't refreshed when this share of products have exactly the same sales as the previous pull.",
    ),
}

def fields_by_group() -> list[tuple[str, list[tuple[str, dict]]]]:
    """[(group, [(field name, meta), ...]), ...] in declaration order."""
    groups: dict[str, list] = {}
    for name, info in Settings.model_fields.items():
        extra = dict(info.json_schema_extra or {})
        extra["label_en"], extra["help_en"] = EN.get(name, ("", ""))
        groups.setdefault(extra.get("group", ""), []).append((name, extra))
    return list(groups.items())


def origins(text: str) -> frozenset:
    return frozenset(o.strip().lower() for o in text.split(",") if o.strip())


def load(path: Optional[Path] = None) -> Settings:
    path = path or SETTINGS_PATH
    if path.exists():
        return Settings.model_validate_json(path.read_text(encoding="utf-8"))
    return Settings()


def save(settings: Settings, path: Optional[Path] = None) -> Path:
    path = path or SETTINGS_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(settings.model_dump_json(indent=2), encoding="utf-8")
    return path


def snapshot(settings: Settings, run_dir: Path) -> None:
    """Freeze the settings a run was computed with, next to its data."""
    run_dir.mkdir(parents=True, exist_ok=True)
    (run_dir / "settings.json").write_text(
        json.dumps(settings.model_dump(), indent=2, ensure_ascii=False), encoding="utf-8"
    )
