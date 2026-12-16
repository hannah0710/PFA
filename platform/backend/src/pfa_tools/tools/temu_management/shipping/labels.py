"""The merged label PDF from TEMU: which page belongs to which order.

Each page's text is searched for the batch's tracking numbers (spaces
removed — carriers print them in groups). Pages that are only a picture
(TEMU's UPS labels) are read with macOS text recognition first.
"""

import io
import re

from pypdf import PdfReader, PdfWriter

from . import ocr

# Fewer characters than this and the page is taken to be a picture.
MIN_TEXT = 20


def _squash(text: str) -> str:
    return re.sub(r"\s+", "", text or "").upper()


def page_texts(pdf: bytes) -> list[str]:
    reader = PdfReader(io.BytesIO(pdf))
    texts = [_squash(p.extract_text() or "") for p in reader.pages]
    pictures = [i for i, t in enumerate(texts) if len(t) < MIN_TEXT]
    for i, text in ocr.page_texts(pdf, pictures).items():
        texts[i] += _squash(text)
    return texts


def match(pdf: bytes, tracking: dict[str, str]) -> tuple[dict[str, list[int]], list[int]]:
    """tracking: order id → tracking number. Returns order id → its pages,
    and the pages no tracking number was found on."""
    texts = page_texts(pdf)
    found: dict[str, list[int]] = {}
    used: set[int] = set()
    for order_id, number in tracking.items():
        key = _squash(number)
        if not key:
            continue
        pages = [i for i, t in enumerate(texts) if key in t]
        if pages:
            found[order_id] = pages
            used.update(pages)
    return found, [i for i in range(len(texts)) if i not in used]


def pages_pdf(pdf: bytes, pages: list[int]) -> bytes:
    """A new PDF of just these pages, in this order."""
    reader = PdfReader(io.BytesIO(pdf))
    writer = PdfWriter()
    for i in pages:
        writer.add_page(reader.pages[i])
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


def page_count(pdf: bytes) -> int:
    return len(PdfReader(io.BytesIO(pdf)).pages)
