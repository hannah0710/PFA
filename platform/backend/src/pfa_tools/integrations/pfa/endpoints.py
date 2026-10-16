"""biz.pfa.com hosts, headers and endpoints, shared by every tool.

Each report is a pair: a GET "Manage" / "SelectView" that returns the page's
default filter (and lists such as warehouses), and a POST "Paged" that takes
`pageInfo` + `filter` as JSON strings in a form body. Names were read from the
portal's own JS bundle (https://biz.pfa.com/assets/index-*.js and the view
chunks it loads).
"""

LOGIN_URL = "https://biz.pfa.com/login"
BIZ_HOST = "https://bizserv.pfa.com"

#: Request headers the SPA sends; the token goes under IDENTITY_KEY.
IDENTITY_KEY = "ide"
SERVICE = "YWGFX"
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
