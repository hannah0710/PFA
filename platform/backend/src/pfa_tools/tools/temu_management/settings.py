"""Settings for the replenishment / transfer suggestions.

Saved to ~/.pfa-tools/temu_management/settings.json.
"""

from pydantic import BaseModel, Field, field_validator

from pfa_tools.core.config import tool_dir
from pfa_tools.core.i18n import tr

GROUPS_EN = {"表格同步": "Sheet sync", "数据来源": "Data sources", "补货": "Replenishment", "装箱": "Packing", "拉数": "Pulling",
             "面单": "Labels", "分仓": "Warehouses"}


def _f(default, label: str, help: str, group: str, ge=None, le=None, unit: str = "", en: tuple[str, str] = ("", "")):
    return Field(default, ge=ge, le=le, json_schema_extra={
        "label": label, "help": help, "group": group, "unit": unit,
        "label_en": en[0], "help_en": en[1], "group_en": GROUPS_EN.get(group, group),
    })


SHEET_URL = "https://docs.google.com/spreadsheets/d/1I2cXKnXZo1RkzgjK9Mp_Kle897u-Xkv7Kif2pUHvM1c/edit"


class Settings(BaseModel):
    sheet_url: str = _f(
        SHEET_URL, "Temu 选品表（Google Sheet）", "SKU 和 listing 从这张表读取，只读。表格需设为“知道链接的任何人可查看”。", "数据来源",
        en=("Temu catalog (Google Sheet)", "SKUs and listings are read from this sheet, read only. It must be shared 'anyone with the link can view'."),
    )
    summary_gid: str = _f(
        "0", "Summary 标签页 gid", "SKU 所在的标签页：打开该页时网址里 #gid= 后面的数字。", "数据来源",
        en=("Summary tab gid", "The tab with the SKUs: the number after #gid= in its URL."),
    )
    listing_gid: str = _f(
        "1289497084", "Listing 标签页 gid", "listing 所在的标签页：打开该页时网址里 #gid= 后面的数字。", "数据来源",
        en=("Listing tab gid", "The tab with the listings: the number after #gid= in its URL."),
    )
    images_gid: str = _f(
        "1271225217", "图片标签页 gid", "SKU 单元格带图片链接的标签页（Product Info）。留空就只用 my168 的商品图。", "数据来源",
        en=("Picture tab gid", "The tab whose SKU cells link to the SKU's picture (Product Info). Leave empty to use my168's pictures only."),
    )
    order_days: int = _f(
        45, "读取最近几天的 my168 订单", "每次拉取读这么多天内创建的订单（已读过且已发货的订单不再重读）。", "数据来源", 7, 365, "天",
        en=("my168 orders to read", "Each pull reads orders created within this many days (orders already read and shipped are not re-read)."),
    )
    specs_url: str = _f(
        "", "尺寸重量写回表格：Apps Script 网址", "表格里“Listing Specs”标签页是尺寸重量的唯一来源。按设置页的步骤部署 Apps Script，把网页应用网址贴在这里。留空 = 只存本机。", "表格同步",
        en=("Sizes & weights to the sheet: Apps Script URL", "The sheet's 'Listing Specs' tab is the one source of truth for sizes and weights. Deploy the Apps Script (steps on this page) and paste its web app URL here. Empty = this computer only."),
    )
    specs_token: str = _f(
        "", "Apps Script 密钥", "和脚本里 TOKEN 一样的那串字。每个用这个工具的人都填同一个。", "表格同步",
        en=("Apps Script secret", "The same string as TOKEN in the script. Everyone using the tool enters the same one."),
    )
    user_name: str = _f(
        "", "你的名字", "写进表格的“Updated by”和修改记录，方便知道是谁改的。", "表格同步",
        en=("Your name", "Written to the sheet's 'Updated by' and change log, so it's clear who changed what."),
    )
    demand_window: int = _f(
        30, "按几天的销量算", "7 或 30：用 my168 上近 7 天还是近 30 天的 Temu 订单，按发货仓分别算每天要发多少件。", "补货", 7, 30, "天",
        en=("Sales window for demand", "7 or 30: daily demand per shipping warehouse from the last 7 or 30 days of Temu orders on my168."),
    )
    target_days: int = _f(
        30, "电商库存目标天数", "每个区域的电商（零售）库存 + 在途补到够卖这么多天。", "补货", 1, 180, "天",
        en=("Retail stock target", "Top each region's retail (e-commerce) stock plus incoming up to this many days of sales."),
    )
    low_days: int = _f(
        14, "低于几天就要补", "电商库存 + 在途不够卖这么多天时，提示补货或调拨。", "补货", 0, 180, "天",
        en=("Replenish below", "When retail stock plus incoming covers fewer days than this, suggest replenishing or a transfer."),
    )
    min_retail_pcs: int = _f(
        0, "每个区域最少电商库存", "在售 listing 用到的 SKU，每个区域电商库存至少留这么多件（没有销量时也提示）。0 = 只按销量算。", "补货", 0, 100000, "件",
        en=("Minimum retail stock per region", "SKUs used by a live listing keep at least this many retail pcs in each region, even without sales. 0 = by sales only."),
    )
    whole_cases: bool = _f(
        True, "按整箱建议", "批发转电商、跨区调拨的数量向上取整到整箱（不超过可用数）。", "补货",
        en=("Suggest whole cases", "Round wholesale-to-retail and cross-region quantities up to whole cases (never beyond what is available)."),
    )
    dim_divisor: int = _f(
        139, "体积重除数", "体积重 = 长 × 宽 × 高（英寸）÷ 这个数。UPS / FedEx 是 139，USPS 是 166。", "装箱", 100, 400, "",
        en=("Dimensional weight divisor", "Dimensional weight = L × W × H (in) ÷ this. 139 for UPS / FedEx, 166 for USPS."),
    )
    padding_in: float = _f(
        0.0, "外箱每边加多少", "外箱比套装叠起来的尺寸每个方向多出的英寸（纸箱壁厚、填充）。", "装箱", 0, 12, "in",
        en=("Outer box allowance", "Inches added to each dimension of the stacked sets (carton walls, filler)."),
    )
    box_weight_lb: float = _f(
        0.0, "外箱自重", "每个包裹的纸箱和填充物重量。", "装箱", 0, 50, "lb",
        en=("Box weight", "Weight of the carton and filler per parcel."),
    )
    max_length_in: float = _f(
        108.0, "最长边上限", "单个包裹最长边不能超过。", "装箱", 1, 200, "in",
        en=("Longest side limit", "A parcel's longest side may not exceed this."),
    )
    max_length_girth_in: float = _f(
        165.0, "长 + 周长上限", "长 + 2 ×（宽 + 高）不能超过。", "装箱", 1, 400, "in",
        en=("Length + girth limit", "Length + 2 × (width + height) may not exceed this."),
    )
    max_weight_lb: float = _f(
        150.0, "单包重量上限", "单个包裹实重不能超过，超过就拆成多个包裹。", "装箱", 1, 500, "lb",
        en=("Parcel weight limit", "A parcel's actual weight may not exceed this; beyond it the sets are split into more parcels."),
    )
    concurrency: int = _f(
        6, "拉数并发", "同时发出的请求数，5–8 比较稳。", "拉数", 1, 10, "个",
        en=("Pull concurrency", "Requests sent at once; 5–8 is steady."),
    )

    shop_name: str = _f(
        "Temu_TopBrand4Less_BayArea", "my168 店铺名",
        "订单导入模板的 Shop Name，必须和 my168「My Shops」里的名字一模一样。", "面单",
        en=("my168 shop name", "The order template's Shop Name; must match the name under my168 \"My Shops\" exactly."),
    )
    label_buffer_cm: float = _f(
        3.0, "面单尺寸每边加", "按 listing 真实尺寸算出 N 套的叠法后，每条边再加这么多，作为买面单的尺寸。", "面单", 0, 20, "cm",
        en=("Label size: add to each side", "Added to every side of the N sets' stack (from the listings' real sizes) for the label."),
    )
    label_weight_threshold_g: int = _f(
        1000, "重量分档线", "货重低于它加「轻件 buffer」，否则加「重件 buffer」。", "面单", 0, 50000, "g",
        en=("Weight tier at", "Goods lighter than this get the light buffer, else the heavy buffer."),
    )
    label_weight_light_g: int = _f(50, "轻件重量 buffer", "", "面单", 0, 2000, "g", en=("Light weight buffer", ""))
    label_weight_heavy_g: int = _f(100, "重件重量 buffer", "", "面单", 0, 2000, "g", en=("Heavy weight buffer", ""))
    label_inch_step: float = _f(
        0.1, "面单英寸取整", "面单长宽高向上取整到这个步长（1 = 整英寸）。", "面单", 0.01, 1, "in",
        en=("Label inch step", "Label sides are rounded up to this step (1 = whole inches)."),
    )
    label_oz_step: float = _f(
        1.0, "面单盎司取整", "面单重量向上取整到这个步长（1 = 整盎司，面单按整数 lb + 整数 oz 填）。", "面单", 0.01, 16, "oz",
        en=("Label ounce step", "The label weight is rounded up to this step (1 = whole ounces: labels take whole lb + whole oz)."),
    )
    warehouses: str = _f(
        "NJ(Heller)=40.52,-74.39; CA=34.00,-118.22", "发货仓及坐标",
        "名字=纬度,经度，用分号隔开，名字和 my168 的仓库名一致。仓库可发 = 电商可用 + 批发可用；只有一个仓够就发它，几个仓都够就选离收件州最近的。", "分仓",
        en=("Warehouses and locations", "name=lat,lon separated by semicolons; names as in my168. A warehouse can ship "
            "its retail + wholesale available; if only one has enough it ships, if several do the nearest to the recipient's state."),
    )

    @field_validator("warehouses")
    @classmethod
    def _check_wh(cls, value: str) -> str:
        parse_warehouses(value)
        return value

    def warehouse_points(self) -> dict[str, tuple[float, float]]:
        return parse_warehouses(self.warehouses)

    @field_validator("demand_window")
    @classmethod
    def _window(cls, value: int) -> int:
        if value not in (7, 30):
            raise ValueError(tr("只能是 7 或 30", "Must be 7 or 30"))
        return value

    @property
    def specs_on(self) -> bool:
        return bool(self.specs_url.strip() and self.specs_token.strip())

    @property
    def limits(self):
        from pfa_tools.tools.temu_management.packing import Limits

        return Limits(dim_divisor=self.dim_divisor, padding_in=self.padding_in, box_weight_lb=self.box_weight_lb,
                      max_length_in=self.max_length_in, max_length_girth_in=self.max_length_girth_in,
                      max_weight_lb=self.max_weight_lb)

    @field_validator("summary_gid", "listing_gid", "images_gid")
    @classmethod
    def _gid(cls, value: str, info) -> str:
        value = str(value).strip()
        if info.field_name == "images_gid" and value == "":
            return value
        if not value.isdigit():
            raise ValueError(tr("gid 应该是数字", "A gid is a number"))
        return value


def parse_warehouses(text: str) -> dict[str, tuple[float, float]]:
    out: dict[str, tuple[float, float]] = {}
    for part in text.split(";"):
        if not part.strip():
            continue
        try:
            name, coords = part.split("=", 1)
            lat, lon = (float(x) for x in coords.split(","))
        except ValueError:
            raise ValueError(tr(f"看不懂「{part.strip()}」，格式是 名字=纬度,经度",
                                f"Can't read \"{part.strip()}\"; the format is name=lat,lon"))
        out[name.strip()] = (lat, lon)
    if not out:
        raise ValueError(tr("至少要有一个仓库", "At least one warehouse is needed"))
    return out


def fields_by_group() -> list[tuple[str, list[tuple[str, dict]]]]:
    groups: dict[str, list] = {}
    for name, info in Settings.model_fields.items():
        extra = dict(info.json_schema_extra or {})
        groups.setdefault(extra.get("group", ""), []).append((name, extra))
    return list(groups.items())


def _path():
    return tool_dir("temu_management") / "settings.json"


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
