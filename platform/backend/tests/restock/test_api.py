"""/api/restock against a temporary data folder holding the fixture rows."""

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from pfa_tools.api.main import create_app
from pfa_tools.tools.restock import api as restock_api
from pfa_tools.tools.restock import config
from pfa_tools.tools.restock import settings as settings_mod
from pfa_tools.tools.restock.settings import Settings

BOSS = (Path(__file__).parent / "fixtures" / "boss_2026-10-07.txt").read_text()
DAY = "2026-10-07"


@pytest.fixture
def client(tmp_path, raw_rows, monkeypatch):
    raw = tmp_path / "restock" / DAY / "raw"
    raw.mkdir(parents=True)
    (raw / "rows.json").write_text(json.dumps({"total": len(raw_rows), "rows": raw_rows}))
    monkeypatch.setattr(config, "OUT_DIR", tmp_path / "restock")
    monkeypatch.setattr(settings_mod, "SETTINGS_PATH", tmp_path / "settings.json")
    restock_api._cache.clear()
    return TestClient(create_app(frontend=tmp_path / "no-build"))


def test_meta_and_overview(client):
    assert client.get("/api/restock/meta").json()["days"] == [DAY]
    o = client.get("/api/restock/overview").json()
    assert o["day"] == DAY and o["products"] > 0
    assert set(o["summary"]["tabs"]) == {"transfer", "lock", "release", "cross", "return"}


def test_actions_rows_carry_what_the_page_shows(client):
    rows = client.get("/api/restock/actions", params={"d": DAY}).json()["rows"]
    assert rows
    r = rows[0]
    for key in ("code", "name", "zh", "tier", "from", "to", "quantity", "cases", "source", "reason", "details", "tab"):
        assert key in r
    tiers = [x["tier"] for x in rows]
    order = {"P0": 0, "P1": 1, "P2": 2, "PX": 3}
    assert [order.get(t, 9) for t in tiers] == sorted(order.get(t, 9) for t in tiers)


def test_empty_data_folder_is_a_404(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "OUT_DIR", tmp_path / "nothing")
    c = TestClient(create_app(frontend=tmp_path / "no-build"))
    assert c.get("/api/restock/overview").status_code == 404


def test_trial_does_not_save(client, tmp_path):
    r = client.post("/api/restock/settings/trial", params={"d": DAY}, json=Settings(lock_cover_days=30).model_dump())
    assert r.status_code == 200 and len(r.json()["rows"]) == 5
    assert settings_mod.load() == Settings()


def test_save_persists_and_snapshots_the_day(client, tmp_path):
    r = client.put("/api/restock/settings", params={"d": DAY}, json=Settings(lock_cover_days=45).model_dump())
    assert r.json()["current"]["lock_cover_days"] == 45
    snap = json.loads((tmp_path / "restock" / DAY / "settings.json").read_text())
    assert snap["lock_cover_days"] == 45


def test_invalid_settings_are_rejected(client):
    bad = {**Settings().model_dump(), "lock_cover_days": 0}
    assert client.put("/api/restock/settings", json=bad).status_code == 422
    assert settings_mod.load() == Settings()


def test_external_list_preview_then_apply_then_clear(client, tmp_path):
    p = client.post("/api/restock/boss/preview", json={"d": DAY, "text": BOSS}).json()
    assert len(p["lines"]) == 37 and p["errors"] == []
    client.put("/api/restock/boss", json={"d": DAY, "text": BOSS})
    a = client.get("/api/restock/actions", params={"d": DAY}).json()
    assert a["boss_lines"] == 37
    assert any(r["source"] != "系统" for r in a["rows"])
    assert all(r["tier"] == "P0" for r in a["rows"] if r["source"] != "系统")
    client.put("/api/restock/boss", json={"d": DAY, "text": ""})
    assert not (tmp_path / "restock" / DAY / "boss.txt").exists()


def test_attention_history_export(client):
    att = client.get("/api/restock/attention").json()
    assert {"hints", "listing", "gaps"} <= set(att)
    assert client.get("/api/restock/history").json()[0]["day"] == DAY
    x = client.get("/api/restock/export", params={"d": DAY})
    assert x.status_code == 200 and x.content[:2] == b"PK"


def test_export_of_the_current_list_only(client):
    from io import BytesIO

    from openpyxl import load_workbook

    rows = client.get("/api/restock/actions", params={"d": DAY}).json()["rows"]
    want = [r for r in rows if r["from"] == "CA" and r["tab"] == "lock"]
    x = client.get("/api/restock/export", params={"d": DAY, "scope": "filtered", "wh": "CA", "tab": "lock", "all": 1})
    book = load_workbook(BytesIO(x.content))
    assert book.sheetnames == ["Actions", "筛选条件", "Run Info"]
    assert book["Actions"].max_row - 1 == len(want)
    assert dict(book["筛选条件"].iter_rows(values_only=True))["仓库"] == "洛杉矶"


def test_changing_the_external_list_keeps_the_old_one(client, tmp_path):
    day_dir = tmp_path / "restock" / DAY
    client.put("/api/restock/boss", json={"d": DAY, "text": BOSS})
    client.put("/api/restock/boss", json={"d": DAY, "text": BOSS})  # unchanged: no new entry
    client.put("/api/restock/boss", json={"d": DAY, "text": ""})
    pulls = client.get("/api/restock/history").json()[0]["pulls"]
    assert [(p["kind"], p["action"]) for p in pulls] == [("外部需求", "更新"), ("外部需求", "清除")]
    kept = [p for p in (day_dir / "history").iterdir()]
    assert len(kept) == 1 and (kept[0] / "boss.txt.gz").exists()
