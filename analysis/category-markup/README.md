# 分品类加价率分析

为 pfa.com 的分品类定价策略（进口香水 / 百货 vs 本土日化）提供参考数据：从 biz.pfa.com 拉美国公司（MY SALES LLC、MY TRADING INC、MY SALES NY）的批发订单明细，按 **品类 × 产地** 和 **客户分层** 算实际成交加价率，再用 `policy.json` 里的 pfa.com 价目表重算过去 12 个月的订单，和客户实际付的价格对比。

## 重跑

```sh
./run.sh pull.py --probe          # 先探一下：每家公司 1 张单，检查字段
./run.sh pull.py                  # 全量：要在弹出的 Chrome 里登录（验证码）
./run.sh pull.py --run ~/.pfa-tools/pricing/runs/<时间>   # 断了接着拉
./run.sh pull.py --run ~/.pfa-tools/pricing/runs/<时间> --products-extra   # 补全其他公司和已停用商品的主数据
./run.sh analyze.py ~/.pfa-tools/pricing/runs/<时间> --policy policy.json
```

全量约 4 万张表头、3.5 万张明细（OrderDetails），6 线程约 35 分钟。数据写在 `~/.pfa-tools/pricing/runs/<时间>/raw/`：

- `orders.json`：OrderPaged 表头，2025-01-01 起，按公司 × 月查询
- `details/*.json`：每张单的 OrderDetails，只留分析用到的字段，每 500 张一个文件
- `products.json`：登录公司的商品主数据（只含启用的）
- `products_extra.json`：所有公司的商品、含已停用的（`--products-extra`）

结果写到 `out/`：

- `markup-analysis.xlsx`：各分组汇总、客户分层名单、两条参照线、同 SKU 配对、中小客户订单规模 / 下单来源 / 月度、竞争力指标、复购率、同比、pfa 价目表与模拟、品类映射、剔除记录
- `lines.csv`：窗口内全部明细行（含清仓与极端值，`flag` 列标出）
- `summary.json`：同样的数字，供撰写文档时取用

外部比价（手工采集，不由脚本生成）放在 `benchmark/`：

- `faire-local-chem-top25-2026-10-18.csv`：本土日化前 25 个 SKU 在 Faire 上的单件最低价（同款或同规格，按包装数折算），对比中小客户成交价与 pfa.com 建议价
- `import-gm-top25-2026-10-18.csv`：进口百货头部商品（垃圾袋、丁腈手套）在 Faire / Kole Imports 上的同类商品，按每只或每 100 只折算单价
- `deluxe-chem-2026-10-18.csv`：Deluxe Import Trading（deluxegm.com）上与我们重合的进口日化，含 Deluxe 从我们这里的进价
- `4sgm-chem-2026-10-18.csv`：4sgm.com 上与本土日化、进口日化可比的商品（按特价，同单位折算）
- `4sgm-brands-2026-10-18.csv`：其余全国性品牌（Dove、Tide、Listerine、Panasonic、Arm & Hammer 等）在 4sgm.com 上的同款或同品牌商品

## 口径

| 项 | 规则 |
|---|---|
| 主窗口 | 2025-10-16 至 2026-10-15（近 12 个月）；同比用 2025-01–09 对 2026-01–09 |
| 保留 | 状态 Confirmed / Abnormal / Preparing / Completed；贸易类型不是 Transfer / LockStock |
| 剔除 | DC Temu；客户为自家公司的订单（MY SALES / MY TRADING / United Scents / PFA，含 My Trading Florida）；单价或成本为 0 |
| 另列 | 低周转清单里的清仓 SKU；加价率 < −50% 或 > 300% 的行 |
| 售价 | `discountedPrice`，扣除表头折扣（按金额分摊）；数量扣除退货 |
| 成本 | 订单行上的落地成本 `costPrice` |
| 加价率 | 售价 / 成本 − 1（毛利率 = 1 − 成本 / 售价） |
| 品类 | 香水 = Perfume；日化 = Cleaning、Personal Care、Laundry、Oral Care、Candle & Air Freshen、Cosmetics、Medical；食品单列；其余已知品类都算百货 |
| 产地 | 主数据 `originName` 为 USA 算本土，其他算进口；主数据为空时用订单行的 `originCode` 推断 |
| 客户分层 | 大客户 = 近 12 个月销售额 Top10 + 客户分类 Chain Store / National Chain / Important；其他 = Employee；其余为中小客户（pfa.com 的目标客户） |

## policy.json

pfa.com 价目表，`--policy` 传入后输出模拟：

```json
{
 "msrpMargin": 0.35,
 "进口香水": {"base": 0.35, "tiers": [[5000, 0.02], [10000, 0.03]], "floor": 0.20},
 "进口日化": {"base": 0.39, "tiers": [[5000, 0.02], [10000, 0.03]], "floor": 0.22,
              "nationalBrand": {"base": 0.27, "floor": 0.15}}
}
```

| 字段 | 含义 |
|---|---|
| `base` | 基础加价率：标价 = 落地成本 × (1 + base) |
| `tiers` | 批量阶梯：`[订单金额下限, 价格折扣]`，按整单金额取最高一档 |
| `floor` | 促销底线加价率；MSRP 护栏压到底线以下时按底线定价，并列入「模拟-MSRP与底线冲突」 |
| `msrpMargin` | MSRP 护栏：成交价不高于 MSRP × (1 − msrpMargin) |
| `nationalBrand` | 单元内国际品牌的子档（目前只有进口日化用）：`{"base": 0.27, "floor": 0.15}`，没写的字段沿用单元本身的规则 |

国际品牌名单在 `national_brands.txt`（一行一个，按主数据 brandName 小写匹配）。价格透明的国际品牌实际加价率比自有品牌低得多（进口日化里 25% 对 37%），所以单独定价；名单改了重跑即可。

模拟假设数量不变，按单元 × 客户分层、单元 × 订单规模（中小客户）输出 pfa.com 价相对实付的中位数、贵 / 便宜 5% 以上的销售额占比、毛利变化。
