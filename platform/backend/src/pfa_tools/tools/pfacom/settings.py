"""Every setting a person may want to change, with labels for the settings page.

Saved to ~/.pfa-tools/pfacom/settings.json.
"""

from datetime import date
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, Field, field_validator

from pfa_tools.core.config import tool_dir
from pfa_tools.core.i18n import tr


#: The groups' English names (each field's English is beside it, `en=`).
GROUPS_EN = {"范围": "Scope", "履约": "Fulfillment", "客户": "Customers", "拉数": "Pulling"}


def _f(default, label: str, help: str, group: str, ge=None, le=None, unit: str = "", en: tuple[str, str] = ("", "")):
    return Field(default, ge=ge, le=le, json_schema_extra={
        "label": label, "help": help, "group": group, "unit": unit,
        "label_en": en[0], "help_en": en[1], "group_en": GROUPS_EN.get(group, group),
    })


class Settings(BaseModel):
    launch_date: date = _f(
        date(2026, 8, 14), "试运营开始日",
        "看板默认从这天看起（第一张 pfa.com 网站订单是 2026-08-14）。更早的订单仍然拉取，用来判断新客 / 老客。", "范围",
        en=("Trial launch date", "The dashboard starts from this day by default (the first pfa.com web order was 2026-08-14). "
            "Earlier orders are still pulled, to tell new customers from returning ones."),
    )
    test_keywords: str = _f(
        "test", "测试客户关键词",
        "客户名包含其中任一个（不分大小写，逗号分隔）就算测试单，不计入任何指标，单独计数。", "范围",
        en=("Test customer keywords", "A customer name containing any of these (any case, comma-separated) marks a "
            "test order: left out of every number and counted on its own."),
    )
    excluded_customers: str = _f(
        "PFA Technology LLC", "另外排除的客户",
        "客户名包含其中任一个就不计入（逗号分隔），比如公司自己的内部单。留空不排除。", "范围",
        en=("Other excluded customers", "A customer name containing any of these (comma-separated) is left out, "
            "e.g. the company's own internal orders. Leave empty to exclude none."),
    )
    timezone: str = _f(
        "America/Los_Angeles", "按哪个时区算日期",
        "下单、付款、发货的时间换算到这个时区再分天。门户里只录了日期的付款记在美西零点，所以默认美西。", "范围",
        en=("Time zone for dates", "Order, payment and shipping times are converted to this zone before splitting "
            "into days. Payments entered in the portal with only a date sit at midnight US West, hence the default."),
    )
    ship_days_target: int = _f(
        3, "发货时效目标",
        "可发货（预付款的单付完款，其余的单审核或下单）起这么多天内发货完成，算准时。", "履约", 1, 30, "天",
        en=("Shipping time target", "Shipped within this many days of being ready (a prepaid order once paid, any "
            "other once audited or placed) counts as on time."),
    )
    backlog_days: int = _f(
        3, "待发货超过几天算积压",
        "已付款（或非预付已审核）还没发货完成的订单，从可发货起超过这么多天列入积压。", "履约", 1, 60, "天",
        en=("Backlog after", "A paid (or audited non-prepaid) order not yet shipped joins the backlog this many "
            "days after it was ready."),
    )
    repurchase_days: int = _f(
        60, "复购窗口",
        "首次完成订单后这么多天内再下单并完成，算复购。首单还不满这么多天的客户不计入复购率的分母。", "客户", 7, 365, "天",
        en=("Repurchase window", "Another order placed and completed within this many days of the first completed "
            "one counts as a repurchase. Customers whose first order is younger than this aren't in the rate's base."),
    )
    concurrency: int = _f(
        6, "拉数并发", "同时发出的请求数，5–8 比较稳。", "拉数", 1, 10, "个",
        en=("Pull concurrency", "Requests sent at once; 5–8 is steady."),
    )

    @field_validator("timezone")
    @classmethod
    def _check_tz(cls, value: str) -> str:
        try:
            ZoneInfo(value)
        except (ZoneInfoNotFoundError, ValueError):
            raise ValueError(tr("不认识这个时区，例如 America/Los_Angeles、America/New_York",
                                "Unknown time zone; e.g. America/Los_Angeles, America/New_York"))
        return value

    def _match(self, text: str, keywords: str) -> bool:
        name = (text or "").lower()
        return any(k.strip().lower() in name for k in keywords.split(",") if k.strip())

    def is_test(self, customer: str) -> bool:
        return self._match(customer, self.test_keywords)

    def is_excluded(self, customer: str) -> bool:
        return self._match(customer, self.excluded_customers)


def fields_by_group() -> list[tuple[str, list[tuple[str, dict]]]]:
    groups: dict[str, list] = {}
    for name, info in Settings.model_fields.items():
        extra = dict(info.json_schema_extra or {})
        groups.setdefault(extra.get("group", ""), []).append((name, extra))
    return list(groups.items())


def _path():
    return tool_dir("pfacom") / "settings.json"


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
