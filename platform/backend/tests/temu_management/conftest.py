import pytest

from pfa_tools.tools.temu_management.shipping import ocr


@pytest.fixture(autouse=True)
def no_real_ocr(monkeypatch):
    """Tests never run macOS text recognition; a test that wants it fakes it."""
    monkeypatch.setattr(ocr, "page_texts", lambda pdf, pages: {})
