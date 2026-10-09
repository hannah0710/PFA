from datetime import date

from fastapi.testclient import TestClient
from helpers import AS_OF, line, lock, order, snapshot

from pfa_tools.api.main import create_app
from pfa_tools.tools.fulfillment import runs


def _client(tmp_path):
    return TestClient(create_app(frontend=tmp_path / "no-build"))


def _save_run():
    o1 = order("1", AS_OF, [line("x", 10, lock=10)], agent="41411")
    o2 = order("2", date(2026, 10, 9), [line("y", 10, lock=10, expected=10)], customer="Burlington",
               cancel=date(2026, 10, 13))
    return runs.save(snapshot([o1, o2], [lock("2", "y", 10, container="CSGU6408156", loading="2026United-155")]))


def test_result_arrived_list_and_exports(tmp_path):
    client = _client(tmp_path)
    run_id = _save_run()
    r = client.get("/api/fulfillment/result", params={"run": run_id}).json()
    assert (r["summary"]["A"], r["summary"]["C"]) == (1, 1)
    assert r["arrived"]["mode"] == "eta"

    put = client.put("/api/fulfillment/arrived", json={"warehouse": "Vernon 2640", "text": "United-155\n???"}).json()
    assert put["entries"] == 1 and put["errors"] == [{"line": 2, "text": "???"}]
    r = client.get("/api/fulfillment/result", params={"run": run_id}).json()
    assert r["arrived"]["mode"] == "list" and r["summary"]["ready"] == 1
    assert r["pickup"][0]["order_lines"] == ["Ship 10/09 / Cancel 10/13 2 Burlington"]

    for version in ("warehouse", "sales"):
        x = client.get("/api/fulfillment/export", params={"run": run_id, "version": version})
        assert x.status_code == 200 and x.content[:2] == b"PK"


def test_settings_round_trip_and_validation(tmp_path):
    client = _client(tmp_path)
    assert client.get("/api/fulfillment/settings").json()["current"]["window_days"] == 30
    saved = client.put("/api/fulfillment/settings", json={"window_days": 14}).json()
    assert saved["current"]["window_days"] == 14
    assert client.put("/api/fulfillment/settings", json={"window_days": 0}).status_code == 422
    assert client.post("/api/fulfillment/settings/reset").json()["current"]["window_days"] == 30


def test_unknown_warehouse_and_missing_run(tmp_path):
    client = _client(tmp_path)
    assert client.post("/api/fulfillment/fetch", json={"warehouse": "Nowhere"}).status_code == 400
    assert client.get("/api/fulfillment/result", params={"run": "Vernon_2640/19990101-000000"}).status_code == 404
    assert client.get("/api/health").json() == {"app": "PFA Tools"}
