"""Text of label pages that are only a picture (UPS labels from TEMU are).

macOS's own text recognition (Vision), run through `osascript`, so nothing
needs installing. On other systems, or if it fails, those pages simply have
no text and are left for the user to match by hand.
"""

import json
import subprocess
import sys
import tempfile
from pathlib import Path

TIMEOUT_SECONDS = 120

# JavaScript for Automation: render each page with PDFKit at ~2400 px on its
# long side, recognise the text, print [{page, text}] as JSON (pages 1-based).
SCRIPT = r"""
ObjC.import('Foundation'); ObjC.import('AppKit'); ObjC.import('Quartz'); ObjC.import('Vision');
function run(argv) {
  const doc = $.PDFDocument.alloc.initWithURL($.NSURL.fileURLWithPath(argv[0]));
  const out = [];
  for (const n of argv.slice(1).map(Number)) {
    const page = doc.pageAtIndex(n - 1);
    const box = page.boundsForBox($.kPDFDisplayBoxMediaBox);
    const scale = Math.max(1, 2400 / Math.max(box.size.width, box.size.height));
    const img = page.thumbnailOfSizeForBox(
      $.NSMakeSize(box.size.width * scale, box.size.height * scale), $.kPDFDisplayBoxMediaBox);
    const cg = img.CGImageForProposedRectContextHints(null, $.NSGraphicsContext.currentContext, $.NSDictionary.dictionary);
    const req = $.VNRecognizeTextRequest.alloc.init;
    req.recognitionLevel = 0;
    req.usesLanguageCorrection = false;
    $.VNImageRequestHandler.alloc.initWithCGImageOptions(cg, $.NSDictionary.dictionary).performRequestsError($([req]), null);
    const lines = [];
    const res = req.results;
    for (let i = 0; i < res.count; i++) lines.push(res.objectAtIndex(i).topCandidates(1).objectAtIndex(0).string.js);
    out.push({page: n, text: lines.join('\n')});
  }
  return JSON.stringify(out);
}
"""


def available() -> bool:
    return sys.platform == "darwin"


def page_texts(pdf: bytes, pages: list[int]) -> dict[int, str]:
    """0-based page → recognised text. Empty when it can't be done."""
    if not pages or not available():
        return {}
    with tempfile.TemporaryDirectory() as tmp:
        pdf_path = Path(tmp) / "labels.pdf"
        script_path = Path(tmp) / "ocr.js"
        pdf_path.write_bytes(pdf)
        script_path.write_text(SCRIPT)
        try:
            done = subprocess.run(
                ["osascript", "-l", "JavaScript", str(script_path), str(pdf_path), *(str(p + 1) for p in pages)],
                capture_output=True, text=True, timeout=TIMEOUT_SECONDS,
            )
            rows = json.loads(done.stdout) if done.returncode == 0 else []
        except (OSError, subprocess.TimeoutExpired, ValueError):
            return {}
    return {int(r["page"]) - 1: str(r.get("text") or "") for r in rows}
