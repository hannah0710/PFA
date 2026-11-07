"""biz.pfa.com hosts, headers and endpoints, shared by every tool.

Each report is a pair: a GET "Manage" / "SelectView" that returns the page's
default filter (and lists such as warehouses), and a POST "Paged" that takes
`pageInfo` + `filter` as JSON strings in a form body. Names were read from the
portal's own JS bundle (https://biz.pfa.com/assets/index-*.js and the view
chunks it loads).
"""

LOGIN_URL = "https://biz.pfa.com/login"
BIZ_HOST = "https://bizserv.pfa.com"
#: wms.pfa.com's API: same login token, but the "service" header is WMS_SERVICE.
WMS_HOST = "https://wmsserv.pfa.com"

#: Request headers the SPA sends; the token goes under IDENTITY_KEY.
IDENTITY_KEY = "ide"
SERVICE = "YWGFX"
WMS_SERVICE = "WMS"
LANG_EN = "83713766-C9E0-4B3C-BD6D-0808836ADC45_en"

LOGIN_TIMEOUT_SECONDS = 300

#: Product master (biz.pfa.com/product/manage).
PRODUCT_MANAGE = f"{BIZ_HOST}/Products/ProductManage"
PRODUCT_PAGED = f"{BIZ_HOST}/Products/ProductPaged"

#: Stock popup on sale-stock: its model carries the default order-lock filter
#: and the (corp, warehouse) list. /src/views/stock/StockSelectView.vue —
#: the page only ever opens it for one product, and without a productId the
#: server fails ("Object reference not set to an instance of an object").
STOCK_SELECT_VIEW = f"{BIZ_HOST}/Stocks/StockSelectView"
#: Customer order lines holding stock: number, quantityTotal, quantityLock,
#: quantityExpectedLock, expectedDate, customer, rep.
ORDER_LOCK_PAGED = f"{BIZ_HOST}/Orders/OrderLockPaged"

#: One order with its lines (`subs`), each line's per-warehouse `stocks`.
ORDER_DETAILS = f"{BIZ_HOST}/Orders/OrderDetails"

#: In-transit containers one order line is locked on.
#: /src/views/order/OrderLockedExpectedSubSelectView.vue — fields
#: stockExpectedDate, transportLockedQuantity, transportOrderNo (loading
#: order, e.g. 2026United-155), transportContainerNo, transportOrderNumber
#: (shipment, e.g. CQ20260908037005), transportStatus / transportType.
ORDER_EXPECTED_SUB_SELECT_VIEW = f"{BIZ_HOST}/Orders/OrderExpectedSubSelectView"
ORDER_EXPECTED_SUB_PAGED = f"{BIZ_HOST}/Orders/OrderExpectedSubPaged"

#: In-transit stock for one product: /src/views/stock/StockExpectedView.vue —
#: deliveryDate, quantityExpected, quantityExpectedLock, containerNumber,
#: orderNumber (loading order), transportOrderNumber. `expectedType` must be
#: set: 1 = all in transit (not yet overdue), -1 = expected date passed;
#: 0 (the default) returns nothing.
STOCK_EXPECTED_SELECT_VIEW = f"{BIZ_HOST}/Stocks/StockExpectedSelectView"
STOCK_EXPECTED_PAGED = f"{BIZ_HOST}/Stocks/StockExpectedPaged"

#: Order statuses.
ORDER_WAIT_AUDITING = 10
ORDER_CONFIRMED = 16
ORDER_ABNORMAL = 17
ORDER_PREPARING = 20

EXPECTED_IN_TRANSIT = 1
EXPECTED_OVERDUE = -1

#: Transport orders (运输单) — biz.pfa.com/transport-order/manage
#: (/src/views/transport-order/Manage.vue). One row per shipment: systemNumber
#: (CQ…), containerNumber, bak (装柜单号 / note), departureDate,
#: deliveryDate / expectedDate (ETA), arrivedDate, status, type, toWarehouseId,
#: destinationName, totalCasesQuantity / totalPiecesQuantity (+ …Received),
#: receiveAbnormal. Filter: statuses, type, deliveryDateBegin/End, keyword …
TRANSPORT_ORDER_MANAGE = f"{BIZ_HOST}/TransportOrders/TransportOrderManage"
TRANSPORT_ORDER_PAGED = f"{BIZ_HOST}/TransportOrders/TransportOrderPaged"
#: One transport order's lines (POST {id}) — what the manage grid expands to.
TRANSPORT_ORDER_SUB_SELECT = f"{BIZ_HOST}/TransportOrders/TransportOrderSubSelect"
#: Every transport order's lines at once (/transport-order/sub-query):
#: transportOrderId, systemNumber, productId, quantityTotal, quantityReceived …
TRANSPORT_ORDER_SUB_QUERY = f"{BIZ_HOST}/TransportOrders/TransportOrderSubQuery"
TRANSPORT_ORDER_SUB_PAGED = f"{BIZ_HOST}/TransportOrders/TransportOrderSubPaged"

#: transportOrderStatus / transportOrderType, from the portal's enums.
TRANSPORT_CANCELED = -10
TRANSPORT_WAIT = 10
TRANSPORT_LOADING = 15
TRANSPORT_IN_TRANSIT = 20
TRANSPORT_RECEIVING = 25
TRANSPORT_ARRIVED = 30
TRANSPORT_TYPE_OVERSEAS = 2

#: A record's change log — the "Trace" popup on the transport-order grid
#: (/src/components/OperationTooltip.vue). POST id + sourceType; rows:
#: operationTime (+08:00), operatorName, description (in the request's
#: language, e.g. "Transportation Target Warehouse Change" / 运输目标仓库变更).
OPERATION_INFO_SELECT = f"{BIZ_HOST}/OperationInfos/OperationInfoSelect"
OPERATION_SOURCE_TRANSPORT = 9  # enums.operationSourceType.transportOrder

#: Sales orders (biz.pfa.com/order/manage, "Wholesale → Sales Order";
#: /src/views/order/Manage.vue). OrderManage's model carries the default
#: filter and the status / payment enums; OrderPaged takes `corpId`, so a
#: login under another company can list PFA.com's orders. Rows carry
#: isPfaOrder ("PFA Order": placed at pfa.com checkout), isPlatform
#: ("From PFA"), customerQuoteNumber (CQ…, the sales quotation it came
#: from), createTime, expectedDate (ship date), requirePayDate, deliveryTime
#: (completed), paidAmount, invoiceStatus.
ORDER_MANAGE = f"{BIZ_HOST}/Orders/OrderManage"
ORDER_PAGED = f"{BIZ_HOST}/Orders/OrderPaged"
ORDER_COMPLETED = 40
ORDER_CANCELED = 0
ORDER_UNPAID_TIMEOUT = -5  # "Cancelled (Unpaid Timeout)"
ORDER_REJECTED = 5
ORDER_NOT_SUBMITTED = -1
OPERATION_SOURCE_SALE_ORDER = 1  # enums.operationSourceType.saleOrder

#: Payments collected on sales orders (/invoice-receive-sales/collection-query):
#: one row per collection or refund — targetNumber (the order number), action
#: (10 Collect / Refund), paymentTypeName (Stripe, Check, Wire …), amount,
#: payTime, statusName. Only answers under the order's own company (1005
#: "Do not have permission" from another), hence the company switch below.
INVOICE_COLLECTION_QUERY = f"{BIZ_HOST}/InvoiceReceives/InvoiceReceiveCollectionQueryForSales"
INVOICE_COLLECTION_PAGED = f"{BIZ_HOST}/InvoiceReceives/InvoiceReceiveCollectionPagedForSales"

#: The logged-in user's companies (`corps`: key + name) and current one
#: (`corpName`).
HOME_INDEX = f"{BIZ_HOST}/Home/Index"
#: Switch the login's company: POST corpId → a new token in value.identity.
#: The old token stops working, and the account's current company changes in
#: every other session too (the person's own Chrome) — switch back after.
CHANGE_LOGIN_CORP = "https://baseserv.pfa.com/Home/ChangeLoginCorp"

# --- wms.pfa.com: outbound (SO) orders ----------------------------------------

#: Wholesale outbound orders' page model (its filter). Its rows only answer
#: with a warehouseId (the default all-zero id lists nothing); corpId picks
#: the owning company, so MY TRADING's orders read from a MY SALES login.
#: `externalNumber` is a substring match on the biz order number ("@93482"
#: for an order a company fulfils for PFA.com).
WMS_SO_MANAGE = f"{WMS_HOST}/SOOrders/SOOrderWholesaleManage"
WMS_SO_PAGED = f"{WMS_HOST}/SOOrders/SOOrderPaged"
#: GET ?id= → {soOrder}. Its allocateSubs carry each line's createTime
#: (allocated), pickTime and shippedTime. The order's own deliveryTime is
#: rewritten when the biz order is edited later, the lines' shippedTime isn't.
WMS_SO_DETAILS = f"{WMS_HOST}/SOOrders/SOOrderDetails"
WMS_SO_CANCELED = 0
WMS_SO_SHIPPED = 160
