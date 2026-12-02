"""SIE (Superlinked Inference Engine) client — the event-required path.

Serverless pattern (from the Superlinked cookbook/docs): one
`SIEClient`, model named per call — `encode` for embeddings, `score`
for reranking, `extract` for structured fields. Auth via env:
`SIE_API_KEY` (SIE Serverless, https://api.superlinked.com — the
event's $20 credits) or `SIE_BASE_URL` (self-hosted SIE server).

Until a key/endpoint is configured, construction raises and the agent
runs its clearly-labelled local fallback. SIE usage is never faked:
every result records the backend that actually ran.
"""

from __future__ import annotations

import math
import os

ENCODE_MODEL = "BAAI/bge-m3"  # confirmed served on SIE Serverless (official demo video, 1 Dec 2026)
RERANK_MODEL = "BAAI/bge-reranker-v2-m3"  # multilingual reranker (SIE docs/demo 2 Dec 2026)
EXTRACT_MODEL = "urchade/gliner_multi-v2.1"
EXTRACT_LABELS = ["person", "money", "date", "flat number", "payment reference"]


def sigmoid(x: float) -> float:
    """Monotonic (0, 1) normalisation for cross-encoder logits."""
    if x == float("-inf"):
        return 0.0
    if x == float("inf"):
        return 1.0
    return 1.0 / (1.0 + math.exp(-x))


class SieClient:
    backend = "sie"

    def __init__(self) -> None:
        # Per-capability outcomes so callers can label honestly:
        # None = not attempted yet, True = SIE returned data,
        # False = attempted and failed/empty.
        self.capabilities: dict[str, bool | None] = {
            "encode": None, "rerank": None, "extract": None, "ocr": None}
        self.last_extract_status: str | None = None  # "ok" | "error"
        self.last_error: str | None = None
        if not (os.environ.get("SIE_API_KEY") or os.environ.get("SIE_BASE_URL")):
            raise RuntimeError("SIE not configured: set SIE_API_KEY or SIE_BASE_URL")
        try:
            from sie_sdk import SIEClient
            try:
                from sie_sdk import Item
            except ImportError:
                from sie_sdk.types import Item
        except Exception as exc:
            raise RuntimeError(f"sie-sdk not importable: {exc}") from exc
        self._Item = Item
        kwargs = {}
        if os.environ.get("SIE_API_KEY"):
            kwargs["api_key"] = os.environ["SIE_API_KEY"]
            kwargs["base_url"] = os.environ.get(
                "SIE_BASE_URL", "https://api.superlinked.com")
        elif os.environ.get("SIE_BASE_URL"):
            kwargs["base_url"] = os.environ["SIE_BASE_URL"]
        self._client = SIEClient(**kwargs)
        # Probe so encode failures surface at startup, not mid-demo —
        # but a failed probe degrades that capability only; extract/OCR
        # may still work, and callers relabel honestly either way.
        try:
            self.embed(["probe"])
        except Exception as exc:
            self.capabilities["encode"] = False
            self.last_error = type(exc).__name__

    @staticmethod
    def _to_list(vec) -> list[float]:
        return vec.tolist() if hasattr(vec, "tolist") else [float(v) for v in vec]

    def embed(self, texts: list[str]) -> list[list[float]]:
        try:
            items = [self._Item(text=t) for t in texts]
            results = self._client.encode(ENCODE_MODEL, items)
            if not isinstance(results, list):
                results = [results]
            vectors = [self._to_list(r["dense"]) for r in results]
        except Exception as exc:
            self.capabilities["encode"] = False
            self.last_error = type(exc).__name__
            raise
        self.capabilities["encode"] = bool(vectors)
        return vectors

    def rerank(self, query: str, candidates: list[str]) -> list[float] | None:
        """Cross-encoder scores aligned to candidates; None on failure."""
        try:
            items = [self._Item(text=c) for c in candidates]
            result = self._client.score(
                RERANK_MODEL, self._Item(text=query), items)
            scores = [float("-inf")] * len(candidates)
            for entry in result["scores"]:
                scores[entry["rank"]] = float(entry["score"])
            self.capabilities["rerank"] = True
            return scores
        except Exception as exc:
            self.capabilities["rerank"] = False
            self.last_error = type(exc).__name__
            return None

    def ocr_image(self, image_path) -> str:
        """GLM-OCR via SIE extract; '' on failure (caller falls back)."""
        try:
            from .ocr import OCR_MODEL
            from pathlib import Path
            p = Path(image_path)
            fmt = p.suffix.lower().lstrip(".") or "png"
            if fmt == "jpg":
                fmt = "jpeg"
            # Verified shape (official SIE demo): raw bytes + format.
            item = self._Item(images=[{"data": p.read_bytes(), "format": fmt}])
            result = self._client.extract(OCR_MODEL, item, labels=[])
            if isinstance(result, dict):
                if result.get("text"):
                    self.capabilities["ocr"] = True
                    return str(result["text"])
                parts = [str(e.get("text") or e.get("value") or "")
                         for e in result.get("entities", [])]
                text = "\n".join(p for p in parts if p)
                self.capabilities["ocr"] = bool(text)
                return text
            self.capabilities["ocr"] = bool(result)
            return str(result)
        except Exception as exc:
            self.capabilities["ocr"] = False
            self.last_error = type(exc).__name__
            return ""

    def extract_entities(self, text: str) -> dict:
        """GLiNER entities; {} on failure OR genuinely empty.

        `last_extract_status` distinguishes the two so callers can
        label 'empty' (SIE ran, found nothing) vs 'fallback' (error).
        """
        try:
            result = self._client.extract(
                EXTRACT_MODEL, self._Item(text=text), labels=EXTRACT_LABELS,
                options={"threshold": 0.3})
            found: dict[str, list[str]] = {}
            for ent in result.get("entities", []):
                label = ent.get("label") or ent.get("type") or "entity"
                value = ent.get("text") or ent.get("value") or ""
                if value:
                    found.setdefault(label, []).append(value)
            self.last_extract_status = "ok"
            self.capabilities["extract"] = bool(found)
            return found
        except Exception as exc:
            self.last_extract_status = "error"
            self.capabilities["extract"] = False
            self.last_error = type(exc).__name__
            return {}


def cosine(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    return dot / (na * nb) if na and nb else 0.0


def make_sie_client() -> SieClient | None:
    """SIE client when configured and reachable; None otherwise."""
    try:
        return SieClient()
    except Exception:
        return None
