"""Image ingestion: UPI screenshots and paper receipts.

Primary path: SIE extract with the GLM-OCR model (zai-org/GLM-OCR),
the same two-model pattern as Superlinked's official Serverless demo
(OCR -> GLiNER fields). Fallback: a sidecar .txt next to the image,
labelled `local-text-adapter` in every result — the fallback never
pretends to be OCR.
"""

from __future__ import annotations

import base64
from pathlib import Path

OCR_MODEL = "zai-org/GLM-OCR"


def ocr_image(image_path: str | Path, sie=None) -> dict:
    """Return {text, ocr_backend, model} for an image file."""
    if not image_path:
        # e.g. a WhatsApp media ID whose fetch is not configured:
        # labelled unavailable, never invented text.
        return {"text": "", "ocr_backend": "unavailable", "model": None}
    path = Path(image_path)
    if sie is not None:
        text = sie.ocr_image(path)
        if text and text.strip():
            return {"text": text, "ocr_backend": "sie", "model": OCR_MODEL}
    sidecar = path.with_suffix(".txt")
    if sidecar.exists():
        return {"text": sidecar.read_text(encoding="utf-8"),
                "ocr_backend": "local-text-adapter", "model": None}
    return {"text": "", "ocr_backend": "unavailable", "model": None}


def image_to_base64(path: str | Path) -> tuple[str, str]:
    p = Path(path)
    fmt = p.suffix.lower().lstrip(".") or "png"
    if fmt == "jpg":
        fmt = "jpeg"
    return base64.b64encode(p.read_bytes()).decode("ascii"), fmt
