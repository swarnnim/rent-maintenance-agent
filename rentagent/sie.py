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
import sys

ENCODE_MODEL = "BAAI/bge-m3"  # verified live on SIE Serverless, 2 Dec 2026
RERANK_MODEL = "Qwen/Qwen3-Reranker-0.6B"  # verified live 2 Dec 2026 (bge-reranker-v2-m3 is not in the Serverless catalog)
EXTRACT_MODEL = "urchade/gliner_multi-v2.1"
EXTRACT_LABELS = ["person", "money", "date", "flat number", "payment reference"]


def sigmoid(x: float) -> float:
    """Monotonic (0, 1) normalisation for cross-encoder logits.

    Numerically stable for extreme finite logits: the naive
    1/(1+exp(-x)) overflows math.exp for x << 0 (exp(1000) raises
    OverflowError), so the exponent is always of a non-positive
    number.
    """
    if x == float("-inf"):
        return 0.0
    if x == float("inf"):
        return 1.0
    if x >= 0:
        return 1.0 / (1.0 + math.exp(-x))
    exp_x = math.exp(x)
    return exp_x / (1.0 + exp_x)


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
            # Surface the degradation where an operator will see it
            # (stderr log + /health), not just in a silent attribute.
            print(f"SIE probe failed: {type(exc).__name__}: {exc} — "
                  "encode capability disabled; extract/OCR may still "
                  "work and results will label the fallback honestly",
                  file=sys.stderr, flush=True)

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
        """Scores in [0, 1] aligned to candidates; None on failure.

        The Serverless score response carries `item_id` ("item-<index>")
        plus a `rank` (sorted position) — alignment must use item_id,
        not rank. Qwen3-Reranker returns probabilities already in
        [0, 1]; logit-style models are sigmoid-normalised.
        """
        try:
            items = [self._Item(text=c) for c in candidates]
            result = self._client.score(
                RERANK_MODEL, self._Item(text=query), items)
            # Completeness validation: every candidate must be scored
            # exactly once. A missing candidate must not silently
            # score 0 and a duplicate must not silently overwrite —
            # an incomplete/duplicated rerank is discarded whole and
            # the caller falls back to encode-only, labelled as such.
            seen: set[int] = set()
            raw = [float("-inf")] * len(candidates)
            for entry in result["scores"]:
                idx = int(str(entry["item_id"]).rsplit("-", 1)[-1])
                if idx < 0 or idx >= len(candidates) or idx in seen:
                    raise ValueError(
                        f"rerank returned duplicate/out-of-range "
                        f"candidate index {idx}")
                seen.add(idx)
                raw[idx] = float(entry["score"])
            if seen != set(range(len(candidates))):
                raise ValueError(
                    f"rerank scored {len(seen)} of {len(candidates)} "
                    "candidates")
            finite = [s for s in raw if s != float("-inf")]
            if finite and all(0.0 <= s <= 1.0 for s in finite):
                scores = [s if s != float("-inf") else 0.0 for s in raw]
            else:
                scores = [sigmoid(s) for s in raw]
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
            # Verified live 2 Dec 2026: raw bytes + format; the OCR
            # text returns as entities[0] with label "markdown".
            item = self._Item(images=[{"data": p.read_bytes(), "format": fmt}])
            result = self._client.extract(OCR_MODEL, item)
            if isinstance(result, dict):
                if result.get("text"):
                    self.capabilities["ocr"] = True
                    return str(result["text"])
                parts = [str(e.get("text") or e.get("value") or "")
                         for e in result.get("entities", [])]
                text = "\n".join(p for p in parts if p)
                self.capabilities["ocr"] = bool(text)
                return text
            # A None result must become "" — str(None) == "None"
            # would be truthy and leak into the record as OCR text.
            text = "" if result is None else str(result)
            self.capabilities["ocr"] = bool(text.strip())
            return text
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
    except Exception as exc:
        # Startup diagnostics (no secret values): why SIE is off.
        key = os.environ.get("SIE_API_KEY") or ""
        print(f"SIE disabled: {type(exc).__name__}: {exc} "
              f"(SIE_API_KEY set={bool(key)} len={len(key)}, "
              f"SIE_BASE_URL set={bool(os.environ.get('SIE_BASE_URL'))})",
              flush=True)
        return None
