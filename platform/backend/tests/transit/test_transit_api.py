from fastapi.testclient import TestClient
from transit_helpers import AS_OF, box, days, hit, line, snapshot

from pfa_tools.api.main import create_app
from pfa_tools.tools.transit import runs


def _client(tmp_path):
    return TestClient(create_app(frontend=tmp_path / "no-build"))


def test_result_and_export(tmp_path):
    client = _client(tmp_path)
    run_id = runs.save(snapshot([
        box(AS_OF, lines=[line("A", 100, locked=40)], orders=[hit("9", ship=days(-1))]),
        box(days(-10)),
        box(days(3), warehouse="Ethel"),
        box(days(3), warehouse="Agent"),  # not a warehouse in scope
    ]))
    r = client.get("/api/transit/result", params={"run": run_id}).json()
    assert r["run"]["id"] == run_id
    s = r["summary"]
    assert (s["on_water"], s["arriving_soon"], s["issues"]) == (3, 3, {"late": 1, "stuck": 0, "orders": 1, "moved": 0})
    assert r["warehouses"] == ["Ethel", "Vernon 2640"]
    late, today = r["containers"][:2]  # by arrival: the late one first
    assert "late" in late["issues"] and today["lines"][0]["item"] == "A" and today["locked"] == 40
    assert {c["warehouse"] for c in r["calendar"]} == {"Ethel", "Vernon 2640"}

    x = client.get("/api/transit/export", params={"run": run_id})
    assert x.status_code == 200 and x.content[:2] == b"PK"


def test_settings_round_trip_and_validation(tmp_path):
    client = _client(tmp_path)
    assert client.get("/api/transit/settings").json()["current"]["default_capacity"] == [3, 3, 3, 3, 3, 0, 0]
    saved = client.put("/api/transit/settings", json={"capacity": {"Ethel": [4, 4, 4, 4, 4, 1, 0]}}).json()
    assert saved["current"]["capacity"] == {"Ethel": [4, 4, 4, 4, 4, 1, 0]}
    assert client.put("/api/transit/settings", json={"default_capacity": [1, 2]}).status_code == 422
    assert client.post("/api/transit/settings/reset").json()["current"]["capacity"] == {}
    groups = [g["group"] for g in client.get("/api/transit/meta").json()["settings_groups"]]
    assert groups == ["范围", "卸柜能力", "异常", "调仓", "拉数"]


def test_missing_run(tmp_path):
    client = _client(tmp_path)
    assert client.get("/api/transit/result", params={"run": "19990101-000000"}).status_code == 404
    assert client.get("/api/transit/result", params={"run": "../x"}).status_code == 404
