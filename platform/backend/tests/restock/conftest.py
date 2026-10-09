import json
from pathlib import Path

import pytest

FIXTURE = Path(__file__).parent / "fixtures" / "rows.json"


@pytest.fixture(scope="session")
def raw_rows() -> list[dict]:
    """Real API rows, trimmed from a live pull on 2026-09-13."""
    return json.loads(FIXTURE.read_text(encoding="utf-8"))["rows"]


@pytest.fixture(scope="session")
def raw_row_by_sku(raw_rows) -> dict[str, dict]:
    return {row["productNumber"]: row for row in raw_rows}
