"""Every setting a person may want to change, with labels for the settings page.

Saved to ~/.pfa-tools/transit/settings.json. Unloading capacity is per
warehouse and per weekday (Mon … Sun); a warehouse without its own row uses
`default_capacity`.
"""

from pydantic import BaseModel, Field, field_validator

from pfa_tools.core.config import tool_dir

WEEKDAYS = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"]


def _f(default, label: str, help: str, group: str, ge=None, le=None, unit: str = "", kind: str = ""):
    extra = {"label": label, "help": help, "group": group, "unit": unit}
    if kind:
        extra["kind"] = kind
    return Field(default, ge=ge, le=le, json_schema_extra=extra)


def _week(value: list[int]) -> list[int]:
    if len(value) != 7 or any(v < 0 or v > 50 for v in value):
        raise ValueError("每周 7 天，每天 0–50 个柜")
    return value


class Settings(BaseModel):
    warehouses: str = _f(
        "Vernon 2640, Ethel, Heller, Onderdonk", "只看这些仓",
        "逗号分隔的目的仓名（门户运输单上的 To Warehouse）；留空则看所有仓。还没指定仓、但目的港和这些仓一样的柜也会列出。", "范围",
    )
    default_capacity: list[int] = _f(
        [3, 3, 3, 3, 3, 0, 0], "默认每天能卸几个柜", "周一到周日。没单独设置的仓都用这一行。", "卸柜能力", unit="柜", kind="week",
    )
    capacity: dict[str, list[int]] = _f(
        {}, "各仓每天能卸几个柜", "按仓单独设置，周一到周日。", "卸柜能力", unit="柜", kind="week_by_warehouse",
    )
    eta_offset_days: int = _f(0, "ETA 到进仓要几天", "系统 ETA 到柜子真正送进仓之间的天数（清关、提柜、排车）。算到柜日 = ETA + 这么多天。", "卸柜能力", 0, 30, "天")
    horizon_days: int = _f(30, "日历看多少天", "到柜日历和卸柜压力从今天往后算这么多天。", "卸柜能力", 7, 120, "天")
    overdue_grace_days: int = _f(2, "ETA 过了几天算逾期", "In Transit 的柜，ETA（不加偏移）过了这么多天还没开始收货就算逾期。", "异常", 0, 30, "天")
    stale_days: int = _f(30, "ETA 过了多久算陈旧记录", "超过这个天数的逾期柜多半是已到但系统没收货，单独列为状态可疑。", "异常", 7, 365, "天")
    receiving_stuck_days: int = _f(3, "收货中超过几天算卡住", "Receiving 状态从到柜日起超过这么多天仍没收完。", "异常", 1, 30, "天")
    order_window_days: int = _f(3, "订单发货日前几天要到", "锁在柜上的订单：柜子的到柜日比订单 Ship Date 晚、或离 Ship Date 不到这么多天，就算影响订单。", "异常", 0, 30, "天")
    excluded_customers: str = _f(
        "DC Temu, MY TRADING INC", "订单检查排除客户",
        "这些客户的订单不算\"影响客户订单\"，逗号分隔，客户名包含其中任一个就排除（同履约建议的默认）。", "异常",
    )
    move_days: int = _f(30, "列出最近多少天的改仓", "门户运输单修改记录里\"目标仓库变更\"在这么多天以内的柜，列在调仓页。", "调仓", 1, 180, "天")
    check_orders: bool = _f(True, "拉数时检查锁柜订单", "逐个查柜上被锁的 SKU 属于哪些订单（多几百个请求）。关掉则拉得快，但不出\"影响客户订单\"。", "拉数")
    concurrency: int = _f(6, "拉数并发", "同时发出的请求数，5–8 比较稳。", "拉数", 1, 10, "个")

    @field_validator("default_capacity")
    @classmethod
    def _check_default(cls, value: list[int]) -> list[int]:
        return _week(value)

    @field_validator("capacity")
    @classmethod
    def _check_capacity(cls, value: dict[str, list[int]]) -> dict[str, list[int]]:
        return {k: _week(v) for k, v in value.items()}

    def excluded(self, customer: str) -> bool:
        name = customer.lower()
        return any(x.strip().lower() in name for x in self.excluded_customers.split(",") if x.strip())

    def warehouse_list(self) -> list[str]:
        return [n.strip() for n in self.warehouses.split(",") if n.strip()]

    def week(self, warehouse: str) -> list[int]:
        return self.capacity.get(warehouse) or self.default_capacity


def fields_by_group() -> list[tuple[str, list[tuple[str, dict]]]]:
    groups: dict[str, list] = {}
    for name, info in Settings.model_fields.items():
        extra = dict(info.json_schema_extra or {})
        groups.setdefault(extra.get("group", ""), []).append((name, extra))
    return list(groups.items())


def _path():
    return tool_dir("transit") / "settings.json"


def load() -> Settings:
    path = _path()
    if path.exists():
        return Settings.model_validate_json(path.read_text(encoding="utf-8"))
    return Settings()


def save(settings: Settings) -> None:
    _path().write_text(settings.model_dump_json(indent=2), encoding="utf-8")


def reset() -> Settings:
    path = _path()
    if path.exists():
        path.unlink()
    return Settings()
