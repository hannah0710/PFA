"""Every setting a person may want to change, with labels for the settings page.

Saved to ~/.pfa-tools/fulfillment/settings.json; defaults are what the 10-08
manual run used.
"""

from typing import Literal

from pydantic import BaseModel, Field

from pfa_tools.core.config import tool_dir

SORT_SHIP_DATE = "ship_date"
SORT_BIG_CUSTOMER = "big_customer_cancel"


#: The groups' English names (each field's English is beside it, `en=`).
GROUPS_EN = {"订单范围": "Order scope", "提柜顺序": "Pickup order", "已到柜": "Arrived containers", "异常": "Anomalies",
             "拉数": "Pulling"}


def _f(default, label: str, help: str, group: str, ge=None, le=None, unit: str = "", choices=None,
       en: tuple[str, str] = ("", ""), choices_en=None):
    extra = {"label": label, "help": help, "group": group, "unit": unit,
             "label_en": en[0], "help_en": en[1], "group_en": GROUPS_EN.get(group, group)}
    if choices:
        extra["choices"] = choices
        extra["choices_en"] = choices_en
    return Field(default, ge=ge, le=le, json_schema_extra=extra)


class Settings(BaseModel):
    window_days: int = _f(30, "Ship Date 窗口", "只看预计发货日在今天之后这么多天以内的订单（已逾期的也算）。", "订单范围", 1, 120, "天",
                         en=("Ship Date window", "Only orders shipping within this many days from today (overdue ones too)."))
    excluded_customers: str = _f("DC Temu, MY TRADING INC", "排除客户", "这些客户的订单不算，逗号分隔，按客户名（DC Temu 另按客户 ID）。", "订单范围",
                                 en=("Excluded customers", "These customers' orders don't count; comma-separated, by customer name (DC Temu also by customer ID)."))
    include_intercomp: bool = _f(False, "包含 Inter-comp 订单", "客户是下面这些公司的订单（公司间调货）是否算在内。", "订单范围",
                                en=("Include Inter-comp orders", "Whether orders whose customer is one of the companies below (inter-company transfers) count."))
    intercomp_customers: str = _f("MY SALES LLC", "Inter-comp 客户", "逗号分隔。", "订单范围",
                                  en=("Inter-comp customers", "Comma-separated."))
    include_wait_audit: bool = _f(True, "包含待审核（Wait Auditing）订单", "Ship Date 在窗口内的待审核订单也算进来，结果里标「待审核」。未锁现货先分给已确认订单，剩下的再分给待审核订单。", "订单范围",
                                 en=("Include Wait Auditing orders", "Wait Auditing orders with a Ship Date in the window count too, marked \"Wait Auditing\". "
                                     "Unlocked stock goes to confirmed orders first, the rest to Wait Auditing ones."))
    wait_audit_big_customers_only: bool = _f(False, "待审核订单只算大客户", "打开后，待审核订单只算大客户名单里的客户（单子太多时用）。", "订单范围",
                                            en=("Wait Auditing: big customers only", "When on, only Wait Auditing orders from the big-customer list count (for when there are too many)."))
    wait_audit_max_overdue_days: int = _f(14, "待审核订单逾期超过多少天不算", "Ship Date 早于今天这么多天以上的待审核单，很可能不会再确认，不算。改大后要重新拉数才会多拉到。", "订单范围", 0, 365, "天",
                                         en=("Drop Wait Auditing orders overdue by", "Wait Auditing orders with a Ship Date this many days or more before today "
                                             "will likely never be confirmed and don't count. After raising it, pull again to get the extra orders."))
    big_customers: str = _f("Burlington, Five Below", "大客户", "逗号分隔；客户名包含其中任一个就算（Burlington Merchandising Corp 也算 Burlington）。", "提柜顺序",
                            en=("Big customers", "Comma-separated; a customer name containing any of them counts (Burlington Merchandising Corp counts as Burlington)."))
    pickup_sort: Literal["ship_date", "big_customer_cancel"] = _f(
        SORT_BIG_CUSTOMER, "提柜排序方式", "按大客户最早 Cancel Date，或按订单 Ship Date。", "提柜顺序",
        choices={SORT_BIG_CUSTOMER: "按大客户 Cancel Date", SORT_SHIP_DATE: "按 Ship Date"},
        en=("Pickup order by", "By the big customers' earliest Cancel Date, or by the orders' Ship Date."),
        choices_en={SORT_BIG_CUSTOMER: "Big customers' Cancel Date", SORT_SHIP_DATE: "Ship Date"},
    )
    eta_grace_days: int = _f(7, "没有清单时：ETA 在今天之后几天内也算已到", "系统 ETA 常比实际到港晚。没有粘贴已到柜清单时，ETA 已过、或在今天之后这么多天以内的柜都算已到。设为 0 则只认 ETA 已过的。", "已到柜", 0, 60, "天",
                            en=("Without a list: ETA up to N days ahead counts as arrived", "The system ETA often runs later than the real arrival. Without a pasted "
                                "arrived list, containers past ETA or due within this many days count as arrived. 0 counts only those past ETA."))
    stale_eta_days: int = _f(60, "异常在途：ETA 早于今天超过", "锁在这种在途记录上的订单行列为异常（例如 2025-05-06 的 DFSU6979899）。", "异常", 7, 730, "天",
                            en=("Stale in transit: ETA older than", "Order lines locked on such an in-transit record are listed as anomalies (e.g. DFSU6979899 of 2025-05-06)."))
    concurrency: int = _f(6, "拉数并发", "同时发出的请求数，5–8 比较稳。", "拉数", 1, 10, "个",
                          en=("Pull concurrency", "Requests sent at once; 5–8 is steady."))

    def names(self, field: str) -> list[str]:
        return [n.strip() for n in str(getattr(self, field)).split(",") if n.strip()]


def fields_by_group() -> list[tuple[str, list[tuple[str, dict]]]]:
    groups: dict[str, list] = {}
    for name, info in Settings.model_fields.items():
        extra = dict(info.json_schema_extra or {})
        groups.setdefault(extra.get("group", ""), []).append((name, extra))
    return list(groups.items())


def _path():
    return tool_dir("fulfillment") / "settings.json"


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
