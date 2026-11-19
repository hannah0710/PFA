"""PFA.com order dashboard: raw rows shaped like the portal's → metrics."""

from datetime import date

from fastapi.testclient import TestClient

from pfa_tools.api.main import create_app
from pfa_tools.tools.pfacom import runs
from pfa_tools.tools.pfacom.compute import compute
from pfa_tools.tools.pfacom.settings import Settings
from pfa_tools.tools.pfacom.sources import live

STAFF = "susied"


def order(number, created, *, status=16, pfa=False, quote="", customer="Acme", cid=None, term="Prepaid",
          amount=100.0, delivered=None, ship=None, warehouse="Ethel", user="", contact=""):
    """An OrderPaged row. Times are Beijing, as the portal sends them."""
    return {
        "id": f"o{number}", "number": str(number), "customerId": cid or f"c-{customer}", "customerName": customer,
        "customerCode": "000001", "userName": user, "repName": "", "isPfaOrder": pfa, "isPlatform": pfa,
        "customerQuoteNumber": quote, "tradeTypeName": "External" if pfa else "Normal",
        "status": status, "statusName": str(status), "termTypeName": term, "transportTypeName": "Own Truck",
        "warehouseName": warehouse, "externalCorpName": "MY SALES LLC", "externalNumber": f"@{number}",
        "amount": amount, "grossProfitAmount": amount * 0.3, "freightCustomer": 10.0, "quantity": 24,
        "paidAmount": 0, "invoiceStatusName": "", "createTime": created, "expectedDate": ship,
        "requirePayDate": None, "deliveryTime": delivered,
        "billAddress": {"contacts": contact, "provinceCode": "NJ", "city": "Edison"},
    }


def log(*events):
    return [{"operationTime": t, "operatorName": who, "description": what} for t, who, what in events]


def pay(number, at, method="Stripe", amount=100.0, action="Collect", status="Success"):
    return {"targetNumber": str(number), "payTime": at, "paymentTypeName": method, "amount": amount,
            "actionName": action, "statusName": status}


def raw_of(orders, logs=None, collections=None, wms=None, pulled="2026-11-06T12:00:00-08:00"):
    return {"pulled_at": pulled, "as_of": pulled[:10], "orders": orders, "logs": logs or {},
            "collections": collections or [], "payments_read": True, "requests": 3, "warnings": [],
            "wms": wms or [], "wms_read": wms is not None}


def outbound(number, created, status, *lines):
    """A WMS outbound order (as the pull keeps it) for order `number`; lines
    are (allocated, picked, shipped)."""
    return {"id": f"so{number}", "number": f"SO{number}", "warehouseName": "Ethel", "externalNumber": f"@{number}",
            "status": status, "statusName": {70: "Picked", 160: "Shipped"}[status], "createTime": created,
            "lines": [{"createTime": a, "pickTime": p, "shippedTime": s} for a, p, s in lines]}


def created_log(o, who):
    return [(o["createTime"], who, "Create the order")]


def sample():
    rows, logs, pays = [], {}, []

    def add(row, *events, payments=()):
        rows.append(row)
        logs[row["id"]] = log(*created_log(row, row.pop("_creator")), *events)
        pays.extend(payments)

    # A self order, paid by Stripe at checkout, shipped two days later.
    a = order(1, "2026-10-01T03:00:00.000+08:00", status=40, pfa=True, customer="Shop A", user="Ann", contact="Ann",
              delivered="2026-10-03T03:00:00.000+08:00", ship="2026-10-05T00:00:00.000+08:00")
    a["_creator"] = "Ann"
    # Stripe's wall clock at UTC−7 labelled +08:00: 2026-09-30 12:05 PDT, five minutes after checkout.
    add(a, ("2026-10-03T03:00:00.000+08:00", "Auto Created", "Change the order status to 【Completed】"),
        ("2026-10-02T03:00:00.000+08:00", STAFF, "Change the order"),
        payments=[pay(1, "2026-09-30T12:05:00.000+08:00")])
    # A self order never paid: cancelled by the system after 48 h.
    b = order(2, "2026-10-02T03:00:00.000+08:00", status=-5, pfa=True, customer="Shop B", user="Bo", contact="Bo")
    b["_creator"] = "Bo"
    add(b, ("2026-10-04T03:00:00.000+08:00", "Auto Created", "Cancel the order"))
    # The customer cancels their own order.
    c = order(3, "2026-10-05T03:00:00.000+08:00", status=0, pfa=True, customer="Shop A", user="Ann", contact="Ann")
    c["_creator"] = "Ann"
    add(c, ("2026-10-05T04:00:00.000+08:00", "Ann", "Cancel the order"))
    # A sales quotation order, NET30, audited then shipped.
    d = order(4, "2026-10-06T03:00:00.000+08:00", status=40, quote="CQ100", customer="Shop C", term="NET30",
              delivered="2026-10-10T03:00:00.000+08:00", ship="2026-10-08T00:00:00.000+08:00", warehouse="Vernon 2640")
    d["_creator"] = STAFF
    add(d, ("2026-10-07T03:00:00.000+08:00", STAFF, "Audit the order"))
    # Staff placed it at checkout for the customer: sales-entered, not self.
    e = order(5, "2026-10-07T03:00:00.000+08:00", status=16, pfa=True, customer="Shop D")
    e["_creator"] = STAFF
    add(e)
    # Staff entered without a quotation; paid, waiting to ship for ten days.
    f = order(6, "2026-10-25T03:00:00.000+08:00", status=20, customer="Shop A")
    f["_creator"] = "王悠然"
    add(f, payments=[pay(6, "2026-10-26T15:00:00.000+08:00", method="Check")])
    # Shop A orders again and it ships: a repurchase. The check is entered
    # after it shipped.
    g = order(7, "2026-10-20T03:00:00.000+08:00", status=40, pfa=True, customer="Shop A", user="Ann", contact="Ann",
              delivered="2026-10-24T03:00:00.000+08:00")
    g["_creator"] = "Ann"
    add(g, ("2026-10-21T03:00:00.000+08:00", STAFF, "Audit the order"),
        payments=[pay(7, "2026-10-30T15:00:00.000+08:00", method="Check")])
    # A test customer and an order before launch.
    t = order(8, "2026-10-08T03:00:00.000+08:00", status=0, pfa=True, customer="ryan_test")
    t["_creator"] = "ryan"
    add(t)
    old = order(9, "2025-09-01T03:00:00.000+08:00", status=10, quote="CQ1", customer="Shop C")
    old["_creator"] = STAFF
    add(old)
    wms = [
        # #4 out of the warehouse half a day before the portal marked it completed.
        outbound(4, "2026-10-07T05:00:00.000+08:00", 160,
                 ("2026-10-08T03:00:00.000+08:00", "2026-10-08T15:00:00.000+08:00", "2026-10-09T15:00:00.000+08:00"),
                 ("2026-10-08T04:00:00.000+08:00", "2026-10-09T03:00:00.000+08:00", "2026-10-09T15:00:00.000+08:00")),
        outbound(6, "2026-10-27T03:00:00.000+08:00", 70,
                 ("2026-10-28T03:00:00.000+08:00", "2026-10-29T03:00:00.000+08:00", None)),
    ]
    return raw_of(rows, logs, pays, wms)


SETTINGS = Settings(launch_date=date(2026, 9, 1))


def result(**kw):
    return compute(live.build(sample()), SETTINGS, **kw)


def by_number(r, key="orders"):
    return {o["number"]: o for o in r[key]}


def test_channels_and_outcomes():
    r = result()
    o = by_number(r)
    assert {n: o[n]["channel"] for n in o} == {
        "1": "self", "2": "self", "3": "self", "4": "quote", "5": "staff", "6": "staff", "7": "self"}
    assert "8" not in o and "9" not in o  # a test customer; created before the range
    assert r["excluded"]["tests"] == 1
    assert (o["2"]["cancel_reason"], o["3"]["cancel_reason"]) == ("timeout", "customer")
    s = r["summary"]
    assert (s["orders"], s["completed"], s["canceled"], s["open"]) == (7, 3, 2, 2)
    assert s["completion_rate"] == 0.6
    assert s["by_channel"]["self"]["orders"] == 4 and s["sales_entered"] == 3
    assert s["self_share"] == round(4 / 7, 4)


def test_payment_time_lead_and_touch():
    o = by_number(result())
    # Stripe time read at UTC−7: paid 5 minutes after checkout (2026-09-30 12:00 PDT).
    assert (o["1"]["created_at"], o["1"]["paid_at"]) == ("2026-09-30T12:00", "2026-09-30T12:05")
    assert o["1"]["lead_days"] == round(2 - 5 / 1440, 2)
    assert o["1"]["touched_by"] == [STAFF]
    # NET30: ready once audited; out when the WMS shipped its last line.
    assert o["4"]["lead_days"] == 2.5
    assert (o["4"]["shipped_at"], o["4"]["wms_status"]) == ("2026-10-09T00:00", "Shipped")
    # Check entered after shipping: ready falls back to the audit.
    assert o["7"]["lead_days"] == 3.0


def test_partial_payment_is_not_paid():
    raw = sample()
    # #5 is Prepaid and open: store credit covers $40 of $100.
    raw["collections"].append(pay(5, "2026-10-08T03:00:00.000+08:00", method="Fund Balance", amount=40.0))
    r = compute(live.build(raw), SETTINGS)
    o = by_number(r)["5"]
    assert (o["paid"], o["partial"], o["collected"], o["ready_at"]) == (False, True, 40.0, None)
    assert "5" in [x["number"] for x in r["unpaid"]] and "5" not in [x["number"] for x in r["backlog"]]
    # The rest arrives later: paid, and ready from that payment.
    raw["collections"].append(pay(5, "2026-10-09T03:00:00.000+08:00", method="Check", amount=60.0))
    o = by_number(compute(live.build(raw), SETTINGS))["5"]
    assert (o["paid"], o["partial"], o["paid_at"]) == (True, False, o["ready_at"])
    assert o["paid_at"] == "2026-10-08T12:00"  # 10-09 03:00 Beijing in Pacific time


def test_fulfillment_and_lists():
    r = result()
    f = r["fulfillment"]
    assert f["orders"] == 3 and f["median"] == 2.5
    assert f["on_target"] == 1.0  # all within the default 3 days
    assert (f["ship_date_orders"], f["ship_date_met"]) == (2, 0.5)  # #4 shipped after its ship date
    assert sum(b["count"] for b in f["buckets"]) == 3
    assert [o["number"] for o in r["backlog"]] == ["6"]  # paid 10-26, still preparing on 11-06
    assert r["backlog"][0]["wms_status"] == "Picked" and r["backlog"][0]["shipped_at"] is None
    assert r["pipeline"] == [("Picked", 1)]
    assert [o["number"] for o in r["unpaid"]] == ["5"]
    assert r["stale_open"] == 1  # #9, open since before launch


def test_stages_add_up_to_the_lead():
    f = result()["fulfillment"]
    assert (f["from_wms"], f["staged"]) == (1, 1)
    # Audited 10-07 03:00 → released 05:00 → first line allocated 10-08 03:00
    # → last picked 10-09 03:00 → last shipped 15:00 (Beijing).
    stages = {s["key"]: s["mean"] for s in f["stages"]}
    assert stages == {"release": round(2 / 24, 2), "queue": round(22 / 24, 2), "pick": 1.0, "ship": 0.5}


def test_wms_pull_matches_and_reuses_shipped(monkeypatch):
    calls = []

    class Client:
        requests = 0

        def __init__(self, token, concurrency=6, service=""):
            assert service == "WMS"

        def __enter__(self):
            return self

        def __exit__(self, *a):
            pass

        def default_filter(self, url):
            return {"warehouseId": None}

        def paged(self, url, f, **kw):
            calls.append(f["warehouseId"])
            return [
                {"id": "s1", "externalNumber": "@1", "status": 160, "createTime": "2026-10-01"},
                {"id": "s2", "externalNumber": "@2", "status": 70, "createTime": "2026-10-02"},  # not out yet
                {"id": "s3", "externalNumber": "@99", "status": 160},  # not a PFA.com order
                {"id": "s4", "externalNumber": "@2", "status": 0},  # cancelled
                {"id": "s5", "externalNumber": "@3", "status": 160, "createTime": "2026-10-03"},
                {"id": "s6", "externalNumber": "@4", "status": 160, "createTime": "2026-10-04"},
            ]

        def get(self, url, id):
            return {"soOrder": {"allocateSubs": [{"createTime": "t", "pickTime": "p", "shippedTime": None}]}}

        def map(self, fn, items, progress=None):
            self.asked = [r["id"] for r in items]
            calls.append(self.asked)
            return [fn(r) for r in items]

    monkeypatch.setattr(live, "PfaClient", Client)
    monkeypatch.setattr(live, "WMS_DETAILS_PER_PULL", 1)
    raw = {"orders": [order(1, "2026-10-01T03:00:00+08:00"), order(2, "2026-10-02T03:00:00+08:00", warehouse="Nowhere"),
                      order(3, "2026-10-03T03:00:00+08:00"), order(4, "2026-10-04T03:00:00+08:00")],
           "warnings": [], "requests": 0}
    previous = {"wms": [{"id": "s1", "status": 160, "lines": [{"shippedTime": "old"}]}]}
    live._wms("tok", 6, raw, previous, live._noop)
    # Only known warehouses; s1's lines kept; s2 not shipped; one new detail a pull, newest first.
    assert calls == [live.WMS_WAREHOUSES["Ethel"][0], ["s6"]]
    assert [r["id"] for r in raw["wms"]] == ["s1", "s2", "s5", "s6"] and raw["wms_read"]
    lines = {r["id"]: r["lines"] for r in raw["wms"]}
    assert lines["s1"] == [{"shippedTime": "old"}] and lines["s2"] is None and lines["s5"] is None
    assert lines["s6"] == [{"createTime": "t", "pickTime": "p", "shippedTime": None}]
    assert "Nowhere" in raw["warnings"][0]


def test_wms_failure_only_warns(monkeypatch):
    import httpx

    class Client:
        def __init__(self, *a, **kw):
            raise httpx.RemoteProtocolError("Server disconnected")

    monkeypatch.setattr(live, "PfaClient", Client)
    raw = {"orders": [order(1, "2026-10-01T03:00:00+08:00")], "warnings": [], "requests": 0}
    live._wms("tok", 6, raw, None, live._noop)
    assert not raw["wms"] and not raw["wms_read"] and "仓库出库记录没有读到" in raw["warnings"][0]


class WmsClient:
    """A WMS whose list answers per warehouse id: rows, or an error to raise."""

    answers: dict = {}
    requests = 0

    def __init__(self, *a, **kw):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *a):
        pass

    def default_filter(self, url):
        return {}

    def paged(self, url, f, **kw):
        answer = self.answers[f["warehouseId"]]
        if isinstance(answer, Exception):
            raise answer
        return answer

    def map(self, fn, items, progress=None):
        return [{} for _ in items]


def test_wms_keeps_last_rows_for_a_warehouse_it_cant_read(monkeypatch):
    from pfa_tools.integrations.pfa.client import PfaApiError

    ethel, vernon = live.WMS_WAREHOUSES["Ethel"][0], live.WMS_WAREHOUSES["Vernon 2640"][0]
    WmsClient.answers = {ethel: PfaApiError(1005, "Do not have permission"),
                         vernon: [{"id": "new", "externalNumber": "@2", "status": 70, "warehouseName": "Vernon 2640"}]}
    monkeypatch.setattr(live, "PfaClient", WmsClient)
    raw = {"orders": [order(1, "2026-10-01T03:00:00+08:00"), order(2, "2026-10-02T03:00:00+08:00", warehouse="Vernon 2640")],
           "warnings": [], "requests": 0}
    previous = {"wms": [
        {"id": "old", "externalNumber": "@1", "status": 160, "warehouseName": "Ethel", "lines": [{"shippedTime": "x"}]},
        {"id": "stale", "externalNumber": "@2", "status": 50, "warehouseName": "Vernon 2640"},
    ]}
    live._wms("tok", 6, raw, previous, live._noop)
    assert {r["id"] for r in raw["wms"]} == {"new", "old"} and raw["wms_read"]  # Vernon's fresh rows replace its old ones
    assert next(r for r in raw["wms"] if r["id"] == "old")["lines"] == [{"shippedTime": "x"}]
    assert "Ethel" in raw["warnings"][0] and "沿用" in raw["warnings"][0]


def test_wms_empty_warehouse_counts_as_unread(monkeypatch):
    WmsClient.answers = {live.WMS_WAREHOUSES["Ethel"][0]: []}
    monkeypatch.setattr(live, "PfaClient", WmsClient)
    raw = {"orders": [order(1, "2026-10-01T03:00:00+08:00")], "warnings": [], "requests": 0}
    previous = {"wms": [{"id": "old", "externalNumber": "@1", "status": 160, "warehouseName": "Ethel"}]}
    live._wms("tok", 6, raw, previous, live._noop)
    assert [r["id"] for r in raw["wms"]] == ["old"] and not raw["wms_read"]


class SwitchClient:
    """A login whose Home/Index and company switches are scripted."""

    home: dict = {}
    refuse: set = set()
    switched: list = []
    requests = 0

    def __init__(self, token, concurrency=6):
        self.token = token

    def __enter__(self):
        return self

    def __exit__(self, *a):
        pass

    def get(self, url, **kw):
        return self.home

    def post(self, url, corpId):
        from pfa_tools.integrations.pfa.client import PfaApiError

        if corpId in self.refuse:
            raise PfaApiError(0, "This company is not bound to your account")
        self.switched.append((self.token, corpId))
        return {"value": {"identity": f"tok-{len(self.switched)}"}}


def fetch_with(monkeypatch, home, refuse=()):
    """fetch() with the steps recorded in order: (step, token)."""
    steps = []
    SwitchClient.home, SwitchClient.refuse, SwitchClient.switched = home, set(refuse), []
    monkeypatch.setattr(live, "PfaClient", SwitchClient)
    monkeypatch.setattr(live, "_pull", lambda client, raw, *a: steps.append(("orders", client.token)))
    monkeypatch.setattr(live, "_payments", lambda client, raw, *a: steps.append(("payments", client.token)))
    monkeypatch.setattr(live, "_wms", lambda token, *a: steps.append(("wms", token)))
    raw, token = live.fetch("tok-0")
    return raw, token, steps


def test_orders_and_wms_are_read_before_switching(monkeypatch):
    from pfa_tools.integrations.pfa.ids import CORP_PFACOM

    raw, token, steps = fetch_with(monkeypatch, {"corpName": "MY SALES LLC", "corps": [{"key": CORP_PFACOM}]})
    assert steps == [("orders", "tok-0"), ("wms", "tok-0"), ("payments", "tok-1")]
    assert token == "tok-2" and not raw.get("ended_on_pfacom") and not raw["warnings"]


def test_refused_switch_back_is_reported_and_keeps_the_wms(monkeypatch):
    from pfa_tools.integrations.pfa.ids import CORP_MS, CORP_PFACOM

    raw, token, steps = fetch_with(monkeypatch, {"corpName": "MY SALES LLC", "corps": [{"key": CORP_PFACOM}]}, [CORP_MS])
    assert ("wms", "tok-0") in steps  # read before the switch
    assert token == "tok-1" and raw["ended_on_pfacom"]
    assert "重新登录" in raw["warnings"][0]


def test_login_already_on_pfacom_stays_and_is_flagged(monkeypatch):
    raw, token, steps = fetch_with(monkeypatch, {"corpName": "PFA.com", "corps": []})
    assert steps == [("orders", "tok-0"), ("wms", "tok-0"), ("payments", "tok-0")]
    assert SwitchClient.switched == [] and raw["ended_on_pfacom"] and token == "tok-0"


def test_pull_signs_in_again_after_ending_on_pfacom(monkeypatch):
    from pfa_tools.tools.pfacom import service

    calls = []
    monkeypatch.setattr(service.runs, "latest", lambda: None)
    monkeypatch.setattr(service.tokens, "get", lambda: "tok")
    monkeypatch.setattr(service.tokens, "forget", lambda: calls.append("forget"))
    monkeypatch.setattr(service.tokens, "replace", lambda token: calls.append("replace"))
    monkeypatch.setattr(service.live, "fetch", lambda *a: ({**sample(), "ended_on_pfacom": True}, "stuck"))
    monkeypatch.setattr(service.runs, "save", lambda snapshot, raw: "saved")
    service.pull()
    assert calls == ["forget"]


def test_pull_finds_wms_details_in_an_older_run(monkeypatch):
    from pfa_tools.tools.pfacom import service

    seen = {}
    monkeypatch.setattr(service.runs, "latest", lambda: "new")
    monkeypatch.setattr(service.runs, "load_raw", lambda run_id: {"wms": []})
    monkeypatch.setattr(service.runs, "latest_wms", lambda: [{"id": "old"}])
    monkeypatch.setattr(service.tokens, "get", lambda: "tok")
    monkeypatch.setattr(service.tokens, "replace", lambda token: None)

    def fetch(token, concurrency, previous, progress):
        seen["wms"] = previous["wms"]
        return sample(), token

    monkeypatch.setattr(service.live, "fetch", fetch)
    monkeypatch.setattr(service.runs, "save", lambda snapshot, raw: "saved")
    assert service.pull() == "saved" and seen["wms"] == [{"id": "old"}]


def test_fetch_switches_back_to_a_company_missing_from_the_list(monkeypatch):
    from pfa_tools.integrations.pfa.ids import CORP_MS, CORP_PFACOM

    # Home/Index leaves out the company the login is on.
    fetch_with(monkeypatch, {"corpName": "MY SALES LLC", "corps": [{"key": CORP_PFACOM, "name": "PFA.com"}]})
    assert SwitchClient.switched == [("tok-0", CORP_PFACOM), ("tok-1", CORP_MS)]


def test_customers_and_repurchase():
    r = result()
    c = r["customers"]
    assert (c["active"], c["new"]) == (4, 3)  # Shop C ordered before the range
    assert c["with_completed"] == 2 and c["repeat"] == 1  # Shop A: #1 and #7
    # Cohort: first completed order in range and a whole window ago. Shop A's
    # (09-30) is 37 days back — too recent for 60 days, in for 30.
    assert (c["cohort"], c["repurchased"]) == (0, 0)
    c = compute(live.build(sample()), SETTINGS.model_copy(update={"repurchase_days": 30}))["customers"]
    assert (c["cohort"], c["repurchased"]) == (2, 1)  # Shop A (#7, 20 days after); Shop C (10-05) not
    rows = {x["customer"]: x for x in r["customer_rows"]}
    assert rows["Shop A"]["completed"] == 2 and rows["Shop A"]["repeat"]


def test_range_and_series():
    r = result(start=date(2026, 10, 1), end=date(2026, 10, 7))
    assert r["summary"]["orders"] == 4  # #2 … #5 (#1 is 09-30 in Pacific time)
    assert [d["day"] for d in r["series"]][:2] == [date(2026, 10, 1), date(2026, 10, 2)]
    assert sum(d["total"] for d in r["series"]) == 4
    assert r["weeks"][0]["day"] == date(2026, 9, 28)  # weeks start Monday


def test_previous_logs_reused_for_closed_orders():
    class Client:
        requests = 0

        def default_filter(self, url):
            return {}

        def paged(self, url, f, **kw):
            return [{"id": "a", "status": 40}, {"id": "b", "status": 16}]

        def map(self, fn, items, progress=None):
            self.asked = list(items)
            return [[] for _ in items]

    client = Client()
    raw = {"logs": {}, "warnings": []}
    previous = {"orders": [{"id": "a", "status": 40}, {"id": "b", "status": 16}], "logs": {"a": [1], "b": [2]}}
    live._pull(client, raw, previous, live._noop)
    assert client.asked == ["b"] and raw["logs"]["a"] == [1]


def test_api_result_export_settings(tmp_path):
    client = TestClient(create_app(frontend=tmp_path / "no-build"))
    run_id = runs.save(live.build(sample()), sample())
    client.put("/api/pfacom/settings", json={"launch_date": "2026-09-01"})
    r = client.get("/api/pfacom/result", params={"run": run_id}).json()
    assert r["run"]["id"] == run_id and r["summary"]["orders"] == 7
    r = client.get("/api/pfacom/result", params={"run": run_id, "start": "2026-10-01", "end": "2026-10-07"}).json()
    assert r["summary"]["orders"] == 4
    x = client.get("/api/pfacom/export", params={"run": run_id})
    assert x.status_code == 200 and x.content[:2] == b"PK"
    assert client.put("/api/pfacom/settings", json={"timezone": "Mars/Base"}).status_code == 422
    assert client.post("/api/pfacom/settings/reset").json()["current"]["launch_date"] == "2026-08-14"
    assert client.get("/api/pfacom/result", params={"run": "../x"}).status_code == 404
