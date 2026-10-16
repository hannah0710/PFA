"""raw API responses → Snapshot, with rows shaped like the real ones."""

from pfa_tools.integrations.pfa.parse import container_no, loading_key
from pfa_tools.tools.transit.models import Container
from pfa_tools.tools.transit.scope import in_scope
from pfa_tools.tools.transit.sources import live

ROW = {
    "id": "c1", "systemNumber": "CQ20261015037002", "orderNumber": "2026MT-208", "containerNumber": "TCKU7180883",
    "bak": "TRANSLINK-CMA 顺远", "status": 20, "statusName": "In Transit", "type": 2,
    "toWarehouseId": "w1", "toWarehouseName": "Vernon 2640", "toCorpId": "k1", "toCorpName": "MY TRADING INC",
    "originName": "YIWU", "destinationName": "Los Angeles",
    "departureDate": "2026-10-16T00:00:00.000+08:00", "deliveryDate": "2026-11-18T00:00:00.000+08:00",
    "arrivedDate": None, "quantity": 87198.0, "totalVolume": 68.6, "receiveAbnormal": False,
    "packageValue": {"caseQuantity": 65710},
}
SUB = {
    "productId": "p1", "number": "60122", "name": "马桶清洁剂", "englishName": "Toilet Gel 1.6oz",
    "quantity": 41, "quantityTotal": 984, "quantityReceived": 0, "quantityLock": 984, "rate": 24, "orderNumber": "11607",
}
SUB_VIRTUAL = {**SUB, "quantity": 0, "quantityVirtual": 10, "quantityTotal": 240, "quantityLock": 0, "orderNumber": "11608"}
TEMP = {"productId": "00000000-0000-0000-0000-000000000000", "number": "", "name": "LA中性笔", "quantity": 1,
        "quantityTotal": 1, "quantityLock": 0, "rate": 1}
LOCK = {"id": "o1", "number": "44383", "customerName": "DC Temu", "corpName": "United Scents LLC",
        "externalCorpName": "MY SALES LLC", "expectedDate": "2026-11-18T16:00:00.000+08:00",
        "quantityExpectedLock": 984}
EXPECTED = {"orderNumber": "44383", "productNumber": "60122", "transportOrderId": "c1", "transportLockedQuantity": 984,
            "orderExpectedDate": "2026-11-18T16:00:00.000+08:00"}


def test_build_containers_lines_and_orders():
    raw = {
        "as_of": "2026-10-15", "pulled_at": "2026-10-15T09:00:00-07:00",
        "transport_orders": [ROW], "subs": {"c1": [SUB, TEMP, SUB_VIRTUAL]},
        "product_locks": {"w1|p1": [LOCK]}, "expected_subs": {"o1|p1": [EXPECTED]},
        "details": {"o1": {"customerName": "DC Temu", "expectedDate": "2026-11-18T16:00:00.000+08:00",
                           "cancelDate": "2026-11-25T00:00:00.000+08:00"}},
        "requests": 7,
    }
    c = live.build(raw).containers[0]
    assert (c.key, c.loading_order, c.note, c.warehouse, str(c.eta), c.cases) == (
        "TCKU7180883", "2026MT-208", "TRANSLINK-CMA 顺远", "Vernon 2640", "2026-11-18", 65710)
    assert [(l.item, l.name, l.cases, l.pieces, l.locked, l.customer_order) for l in c.lines] == [
        ("60122", "Toilet Gel 1.6oz", 51, 1224, 984, "11607, 11608"), ("", "LA中性笔", 1, 1, 0, "")]
    assert c.lines[1].product_id == "" and c.sku_count == 2 and c.locked == 984
    o = c.orders[0]
    assert (o.corp, o.external_corp) == ("United Scents LLC", "MY SALES LLC")
    assert (o.order_number, o.customer, str(o.ship_date), str(o.cancel_date), o.quantity) == (
        "44383", "DC Temu", "2026-11-18", "2026-11-25", 984)


def test_build_from_list_only():
    snap = live.build({"transport_orders": [ROW], "as_of": "2026-10-15"})
    assert snap.containers[0].lines == [] and snap.containers[0].pieces == 87198


def test_key_falls_back_to_loading_order_then_shipment():
    assert Container(id="1", container="tcku7180883 ").key == "TCKU7180883"
    assert Container(id="1", loading_order="2026United-155").key == "UNITED-155"
    assert Container(id="1", shipment="CQ1").key == "CQ1"
    assert loading_key("26MT-171") == "MT-171" and container_no("x CSGU6408156 y") == "CSGU6408156"


def test_scope_keeps_unassigned_bound_for_the_same_ports():
    mine = Container(id="1", warehouse="Vernon 2640", destination="Los Angeles")
    other = Container(id="2", warehouse="Agent", destination="Sydney")
    unassigned_la = Container(id="3", destination="Los Angeles")
    unassigned_yiwu = Container(id="4", destination="YIWU")
    kept = in_scope([mine, other, unassigned_la, unassigned_yiwu], ["vernon 2640"])
    assert [c.id for c in kept] == ["1", "3"]
    assert len(in_scope([mine, other], [])) == 2
