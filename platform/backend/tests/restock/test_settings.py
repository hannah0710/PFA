"""Tunable thresholds: defaults are the rules' own constants."""

import pytest
from pydantic import ValidationError

from pfa_tools.tools.restock import velocity
from pfa_tools.tools.restock.rules import cross_region, lock_cover, priority, release
from pfa_tools.tools.restock.settings import Settings, fields_by_group, load, save


def test_defaults_are_the_constants_the_rules_were_written_with():
    s = Settings()
    assert s.lock_cover_days == lock_cover.COVER_DAYS
    assert (s.transfer_p0_days, s.transfer_p1_days) == (priority.TRANSFER_P0_DAYS, priority.TRANSFER_P1_DAYS)
    assert (s.lock_p0_days, s.lock_p1_days) == (priority.LOCK_P0_DAYS, priority.LOCK_P1_DAYS)
    assert s.px_supply_days == priority.PX_SUPPLY_DAYS
    assert (s.delisted_ratio, s.slowing_ratio, s.surging_ratio) == (
        velocity.DELISTED_RATIO, velocity.SLOWING_RATIO, velocity.SURGING_RATIO)
    assert s.min_weekly_cases == velocity.MIN_WEEKLY_CASES
    assert s.release_wholesale_out_keep_days == release.WHOLESALE_OUT_KEEP_DAYS
    assert (s.release_trigger_days, s.release_keep_days) == (
        release.SLOWING_TRIGGER_DAYS, release.SLOWING_KEEP_DAYS)
    assert s.cross_top_n == cross_region.TOP_N
    assert s.stale_share == velocity.STALE_SHARE
    assert s.changed() == {}


def test_out_of_range_values_are_rejected():
    with pytest.raises(ValidationError):
        Settings(nj_share=1.5)
    with pytest.raises(ValidationError):
        Settings(lock_cover_days=0)


def test_inconsistent_values_are_rejected():
    with pytest.raises(ValidationError, match="P0"):
        Settings(transfer_p0_days=10, transfer_p1_days=7)
    with pytest.raises(ValidationError, match="保留天数"):
        Settings(release_keep_days=200, release_trigger_days=180)


def test_changed_lists_what_differs_from_default():
    assert Settings(lock_cover_days=30).changed() == {"lock_cover_days": (60, 30)}


def test_saved_settings_load_back(tmp_path):
    path = tmp_path / "settings.json"
    save(Settings(lock_cover_days=45), path)
    assert load(path).lock_cover_days == 45
    assert load(tmp_path / "missing.json") == Settings()


def test_every_field_has_a_label_and_a_group():
    for group, fields in fields_by_group():
        assert group
        for name, meta in fields:
            assert meta.get("label"), name
