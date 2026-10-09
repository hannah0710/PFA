"""Every threshold a person may want to tune, in one place.

Defaults are the values the rules were written with, so a run on default
settings is exactly the CLI's run. The web UI edits these; the CLI uses the
defaults (or `~/.restock-advisor/settings.json` when present).

Each field carries a Chinese label and help text for the settings page, and a
range the form enforces. `build_rules` turns a Settings into rule instances.
"""

import json
from pathlib import Path
from typing import Optional

from pydantic import BaseModel, Field, model_validator

from pfa_tools.core.config import DATA_DIR

SETTINGS_PATH = DATA_DIR / "restock" / "settings.json"


def _f(default, label: str, help: str, ge=None, le=None, unit: str = "", group: str = ""):
    return Field(
        default,
        ge=ge,
        le=le,
        json_schema_extra={"label": label, "help": help, "unit": unit, "group": group},
    )


class Settings(BaseModel):
    # --- 需求拆分 ---------------------------------------------------------
    nj_share: float = _f(0.70, "美东需求占比", "全国需求里美东（NJ）占多少，美西 = 1 − 美东。", 0.05, 0.95, "", "需求拆分")
    min_region_daily_sales: float = _f(1.0, "地区日均不足多少不加锁货 / 调拨", "按上面的比例分到美东、美西后，过去 7 天日均销量不足这个数的地区，不建议锁货、转电商仓或异地调入（组合装按套算，口味款按整款算）。设为 0 则不限制。", 0, 100, "件/天", "需求拆分")

    # --- 转电商仓 R1 ------------------------------------------------------
    heller_cover_days: float = _f(14, "Heller 电商仓需覆盖天数", "Heller 电商仓现货 + 在途要够卖多少天，不够就从锁定库存转。", 1, 120, "天", "锁定库存转电商仓")
    ca_cover_days: float = _f(10, "CA 电商仓需覆盖天数", "CA 电商仓现货 + 在途要够卖多少天。", 1, 120, "天", "锁定库存转电商仓")

    # --- 锁货 R2 ----------------------------------------------------------
    lock_cover_days: int = _f(60, "锁货覆盖目标", "电商现货 + 在途 + 全部锁货要够卖多少天，不够就锁货。", 7, 365, "天", "锁货")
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
            raise ValueError("转电商仓 P0 天数不能大于 P1 天数")
        if self.lock_p0_days > self.lock_p1_days:
            raise ValueError("锁货 P0 天数不能大于 P1 天数")
        if self.release_keep_days >= self.release_trigger_days:
            raise ValueError("2b 保留天数必须小于触发天数")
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


def fields_by_group() -> list[tuple[str, list[tuple[str, dict]]]]:
    """[(group, [(field name, meta), ...]), ...] in declaration order."""
    groups: dict[str, list] = {}
    for name, info in Settings.model_fields.items():
        extra = dict(info.json_schema_extra or {})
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
