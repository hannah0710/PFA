# 接口需求：SKU 三档价格查询

## 背景

需要定期留档每个 SKU 的零售、批发、进口价格，用来比较价格变动。
目前只能人工登录门户后调用产品列表接口，登录有图形验证码，无法定时自动运行。
希望参照现有的 `/api/warehouse/cost`、`/api/warehouse/inventory`，增加一个用固定密钥调用的价格接口。

## 接口

- 地址：`POST https://bizserv.pfa.com/api/warehouse/price`
- 请求头：`Authorization: yunshu-api <token>`（与现有接口相同）
- 请求体：

```json
{ "skuList": ["10810", "09121"] }
```

`skuList` 为空或不传时，返回全部启用产品（约 4000 个；如需分页请加 `page` / `pageSize` 并返回 `total`）。

## 返回

每个 SKU 一条：

```json
{
  "sku": "89249",
  "currency": "$",
  "salePrice": 2.99,
  "prices": [
    { "customerCategoryType": 1, "casePrice": 2.5,  "innerPackPrice": 2.4, "piecePrice": 0, "suggestRetailPrice": 4.99, "updateTime": "2026-10-05T21:12:37+08:00", "operatorName": "..." },
    { "customerCategoryType": 2, "casePrice": 2.05, "innerPackPrice": 0,   "piecePrice": 0, "suggestRetailPrice": 0,    "updateTime": "2026-09-09T21:54:21+08:00", "operatorName": "..." },
    { "customerCategoryType": 3, "casePrice": 1.95, "innerPackPrice": 0,   "piecePrice": 0, "suggestRetailPrice": 0,    "updateTime": "2026-09-09T21:54:21+08:00", "operatorName": "..." }
  ]
}
```

- `customerCategoryType`：1 零售、2 批发、3 进口
- 查不到的 SKU 请在返回里明确标出，不要直接省略

## 数据来源

和门户「产品管理」列表接口 `/Products/ProductPaged` 每行的 `prices` 字段完全一致，不需要新的计算逻辑。
`operatorName` 在该列表里是空的，在 `/Products/ProductSalePriceSave` 的返回里有值；如果不方便可以不带。
