"""The local web UI, against a temporary out/ folder holding the fixture rows."""

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from restock_advisor.settings import Settings, load
from restock_advisor.web.app import create_app

BOSS = (Path(__file__).parent / "fixtures" / "boss_2026-10-07.txt").read_text()


@pytest.fixture
def client(tmp_path, raw_rows):
    raw = tmp_path / "out" / "2026-10-07" / "raw"
    raw.mkdir(parents=True)
    (raw / "rows.json").write_text(json.dumps({"total": len(raw_rows), "rows": raw_rows}))
    app = create_app(out_dir=tmp_path / "out", settings_path=tmp_path / "settings.json")
    return TestClient(app)


@pytest.mark.parametrize("path", ["/", "/actions", "/actions?tab=lock&all=1", "/attention",
                                  "/settings", "/history"])
def test_pages_render(client, path):
    r = client.get(path)
    assert r.status_code == 200
    assert "Restock Advisor" in r.text


def test_empty_out_folder_explains_what_to_do(tmp_path):
    c = TestClient(create_app(out_dir=tmp_path / "nothing", settings_path=tmp_path / "s.json"))
    assert "还没有数据" in c.get("/").text


def test_overview_shows_the_four_operations(client):
    text = client.get("/").text
    for label in ("锁定库存转电商仓", "锁货", "锁定库存释放", "异地调拨"):
        assert label in text


def test_trial_shows_a_diff_without_saving(client, tmp_path):
    form = Settings(lock_cover_days=30).model_dump()
    r = client.post("/settings", data={**{k: str(v) for k, v in form.items()}, "op": "trial", "d": "2026-10-07"})
    assert r.status_code == 200
    assert "试算结果" in r.text
    assert load(tmp_path / "settings.json") == Settings()


def test_save_persists_and_snapshots(client, tmp_path):
    form = Settings(lock_cover_days=45).model_dump()
    r = client.post("/settings", data={**{k: str(v) for k, v in form.items()}, "op": "save", "d": "2026-10-07"},
                    follow_redirects=False)
    assert r.status_code == 303
    assert load(tmp_path / "settings.json").lock_cover_days == 45
    snap = json.loads((tmp_path / "out" / "2026-10-07" / "settings.json").read_text())
    assert snap["lock_cover_days"] == 45


def test_invalid_settings_are_shown_not_saved(client, tmp_path):
    form = Settings().model_dump()
    form["transfer_p0_days"] = 20
    r = client.post("/settings", data={**{k: str(v) for k, v in form.items()}, "op": "save", "d": "2026-10-07"})
    assert "参数有误" in r.text
    assert load(tmp_path / "settings.json") == Settings()


def test_boss_preview_then_apply(client, tmp_path):
    r = client.post("/boss", data={"d": "2026-10-07", "text": BOSS, "op": "preview"})
    assert "识别出 37 条" in r.text
    r = client.post("/boss", data={"d": "2026-10-07", "text": BOSS, "op": "apply"}, follow_redirects=False)
    assert r.status_code == 303
    assert (tmp_path / "out" / "2026-10-07" / "boss.txt").read_text() == BOSS
    assert "外部" in client.get("/actions?only_boss=1&all=1&tab=transfer").text


def test_export_is_an_xlsx(client):
    r = client.get("/export")
    assert r.status_code == 200
    assert r.content[:2] == b"PK"


def test_warehouse_filter_keeps_only_that_warehouse(client):
    text = client.get("/actions?tab=transfer&all=1&wh=CA").text
    assert "CA → CA" in text
    assert "NJ(Ethel) →" not in text and "NJ(Heller) → NJ" not in text
    ethel = client.get("/actions?tab=transfer&all=1&wh=NJ(Ethel)").text
    assert "CA → CA" not in ethel


def test_several_warehouses_can_be_picked(client):
    both = client.get("/actions?tab=lock&all=1&wh=CA&wh=NJ(Ethel)").text
    assert "CA → CA" in both and "NJ(Ethel) → NJ" in both
    assert "只看从 Ethel、洛杉矶 出的操作" in both
    only_ca = client.get("/actions?tab=lock&all=1&wh=CA").text
    assert "NJ(Ethel) → NJ" not in only_ca


def test_pills_toggle_a_warehouse_in_and_out(client):
    text = client.get("/actions?tab=transfer&wh=CA").text
    # the 洛杉矶 pill (on) links back without CA; Ethel's link adds it alongside
    assert "wh=NJ%28Ethel%29&amp;wh=CA" in text or "wh=CA&amp;wh=NJ%28Ethel%29" in text


def test_unknown_warehouse_falls_back_to_all(client):
    assert client.get("/actions?wh=nowhere").status_code == 200


def test_several_operations_can_be_picked(client):
    both = client.get("/actions?all=1&tab=transfer&tab=lock").text
    assert "洛杉矶锁定库存转电商仓" in both and "现货锁定" in both
    one = client.get("/actions?all=1&tab=transfer").text
    assert "现货锁定" not in one


def test_no_operation_picked_shows_every_operation(client):
    text = client.get("/actions?all=1").text
    assert "锁定库存转电商仓" in text and "现货锁定" in text
