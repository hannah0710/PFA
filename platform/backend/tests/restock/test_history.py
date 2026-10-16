"""Every pull of a day is kept and logged, not just the last one."""

import gzip
import json

from pfa_tools.tools.restock import history


def test_archive_keeps_gzipped_copies_of_what_is_about_to_be_overwritten(tmp_path):
    day = tmp_path / "2026-10-12"
    raw = day / "raw"
    raw.mkdir(parents=True)
    (raw / "rows.json").write_text('{"rows": [1]}')
    (raw / "pending.json").write_text('{"orders": []}')
    where = history.archive(day, history.FULL, history.raw_files(raw) + [day / "settings.json"])
    folder = day / where
    assert sorted(p.name for p in folder.iterdir()) == ["pending.json.gz", "rows.json.gz"]
    assert json.loads(gzip.open(folder / "rows.json.gz").read()) == {"rows": [1]}


def test_two_archives_in_one_second_do_not_collide(tmp_path):
    day = tmp_path / "d"
    (day / "raw").mkdir(parents=True)
    f = day / "raw" / "pending.json"
    f.write_text("{}")
    a = history.archive(day, history.PENDING, [f])
    b = history.archive(day, history.PENDING, [f])
    assert a != b


def test_nothing_to_archive_is_nothing(tmp_path):
    assert history.archive(tmp_path, history.FULL, [tmp_path / "missing.json"]) is None


def test_log_appends_entries(tmp_path):
    history.log(tmp_path, history.FULL, rows=10)
    history.log(tmp_path, history.PENDING, pending_orders=3)
    got = history.entries(tmp_path)
    assert [(e["kind"], e.get("rows"), e.get("pending_orders")) for e in got] == [
        (history.FULL, 10, None), (history.PENDING, None, 3),
    ]
