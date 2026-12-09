"""Ledger matching: messy tenant references -> ledger entry, with evidence.

Scoring (deterministic core):
  flat exact match            +0.50
  flat number (wing unknown)  +0.40
  name/alias token match      +0.30 (first name only +0.20)
  amount equals balance due   +0.10
  known payment reference     +0.30
Accept at >= 0.60 with a clear margin over the runner-up; otherwise
the agent asks instead of guessing.

When SIE is configured, tenant profiles and the case text are embedded
with SIE `encode`, cosine-ranked, and the shortlist is reranked with
SIE `score`; the semantic score blends into the same confidence. The
matching backend is labelled per capability — `sie-encode+rerank`,
`sie-encode` (rerank unavailable), or `local-fallback` — so a partial
SIE failure degrades the label honestly instead of claiming full SIE.
"""

from __future__ import annotations

import math
import re

from .sie import SieClient, cosine

ACCEPT_THRESHOLD = 0.60
AMBIGUITY_MARGIN = 0.15


def _tokens(text: str) -> set[str]:
    return set(re.findall(r"[a-z0-9\u0900-\u097F]+", text.lower()))


def _flat_score(record_flat: str | None, tenant_flat: str) -> tuple[float, str | None]:
    if not record_flat:
        return 0.0, None
    if record_flat.upper() == tenant_flat.upper():
        return 0.50, f"flat {tenant_flat} exact"
    if record_flat.isdigit() and tenant_flat.split("-")[-1] == record_flat:
        return 0.40, f"flat number {record_flat} matches {tenant_flat}"
    return 0.0, None


def _name_score(record: dict, tenant: dict) -> tuple[float, str | None]:
    """Best name evidence across the full name and every alias.

    Scores every name and keeps the best: an early alias's first-name
    hit (0.20) must not shadow a later alias's full-token match
    (0.30) — e.g. Ramesh's "204 wale" alias in the voice-note case.
    Ties keep the earliest name, so the full name beats an alias.
    """
    text_tokens = _tokens(record["raw_text"])
    best: tuple[float, str | None] = (0.0, None)
    for name in [tenant["name"]] + tenant.get("aliases", []):
        name_tokens = _tokens(name)
        if name_tokens and name_tokens <= text_tokens:
            candidate = (0.30, f"name/alias '{name}' in message")
        else:
            first = name.split()[0].lower() if name.split() else ""
            candidate = ((0.20, f"first name '{first}' in message")
                         if first and first in text_tokens
                         and len(first) > 2 else (0.0, None))
        if candidate[0] > best[0]:
            best = candidate
    return best


def match_tenant(record: dict, ledger: dict,
                 sie: SieClient | None = None) -> dict:
    """Return {status: matched|ask, tenant_id, confidence, evidence, candidates}."""
    tenants = ledger["tenants"]
    if not tenants:
        # No ledger entries to match against: ask, never crash on
        # scored[0] (an empty ledger must not take the webhook down).
        return {
            "status": "ask",
            "tenant_id": None,
            "confidence": 0.0,
            "evidence": ["no tenants in ledger"],
            "candidates": [],
            "matching_backend": "local-fallback",
            "rerank_status": "not_attempted",
            "sie_error": None,
        }
    semantic: dict[str, float] = {}
    backend = "local-fallback"
    rerank_status = "not_attempted"
    sie_error: str | None = None
    if sie is not None:
        try:
            profiles = [
                f"{t['name']} {' '.join(t.get('aliases', []))} flat {t['flat']}"
                for t in tenants
            ]
            vectors = sie.embed(profiles + [record["raw_text"]])
            if len(vectors) != len(profiles) + 1:
                raise ValueError(
                    f"SIE encode returned {len(vectors)} vectors for "
                    f"{len(profiles) + 1} inputs")
            query_vec, profile_vecs = vectors[-1], vectors[:-1]
            rerank_scores = sie.rerank(record["raw_text"], profiles)
            if rerank_scores is not None and (
                    len(rerank_scores) != len(profiles)
                    or any(not isinstance(s, (int, float))
                           or not math.isfinite(s)
                           or not 0.0 <= s <= 1.0
                           for s in rerank_scores)):
                # Incomplete/invalid rerank (missing or duplicate
                # candidates upstream surface as a short or malformed
                # score list): discard it whole — no candidate is
                # silently scored 0 — and label encode-only.
                rerank_scores = None
                rerank_status = "invalid_fallback"
            elif rerank_scores is not None:
                rerank_status = "applied"
            else:
                rerank_status = "unavailable"
            for idx, (tenant, vec) in enumerate(zip(tenants, profile_vecs)):
                sim = cosine(query_vec, vec)
                if rerank_scores is not None:
                    # sie.rerank returns scores already in [0, 1]
                    # (probabilities as-is, logits sigmoid-normalised).
                    sim = 0.5 * sim + 0.5 * rerank_scores[idx]
                semantic[tenant["tenant_id"]] = round(sim, 4)
            backend = ("sie-encode+rerank" if rerank_scores is not None
                       else "sie-encode")
        except Exception as exc:  # degrade honestly, never claim SIE
            semantic, backend = {}, "local-fallback"
            rerank_status = "unavailable"
            sie_error = type(exc).__name__

    scored = []
    for tenant in tenants:
        evidence = []
        score, why = _flat_score(record.get("flat"), tenant["flat"])
        if why:
            evidence.append(why)
        name_score, why = _name_score(record, tenant)
        score += name_score
        if why:
            evidence.append(why)
        # Amount evidence compares against what the tenant actually owes
        # (balance incl. carried partials/fees), not just rent+maintenance.
        balance = tenant.get("balance_due_inr")
        monthly = tenant["rent_inr"] + tenant["maintenance_inr"]
        if record.get("amount_inr") is not None and balance \
                and record["amount_inr"] == balance:
            score += 0.10
            evidence.append(f"amount ₹{balance} equals balance due")
        elif record.get("amount_inr") == monthly:
            score += 0.10
            evidence.append(f"amount ₹{monthly} equals monthly due "
                            "(rent + maintenance)")
        known_refs = {p.get("reference") for p in tenant.get("payments", [])}
        if record.get("reference") and record["reference"] in known_refs:
            # A UTR is unique per payment — a recorded reference identifies
            # the tenant conclusively (and flags a likely duplicate).
            score += 0.30
            evidence.append("reference already on this tenant's ledger")
        if tenant["tenant_id"] in semantic:
            score += 0.20 * semantic[tenant["tenant_id"]]
            evidence.append(f"SIE semantic similarity {semantic[tenant['tenant_id']]}")
        scored.append({
            "tenant_id": tenant["tenant_id"],
            "name": tenant["name"],
            "flat": tenant["flat"],
            "confidence": round(min(score, 1.0), 4),
            "evidence": evidence,
        })

    scored.sort(key=lambda s: -s["confidence"])
    top = scored[0]
    runner = scored[1] if len(scored) > 1 else {"confidence": 0.0}
    ambiguous = (top["confidence"] - runner["confidence"]) < AMBIGUITY_MARGIN
    if top["confidence"] >= ACCEPT_THRESHOLD and not ambiguous:
        return {
            "status": "matched",
            "tenant_id": top["tenant_id"],
            "confidence": top["confidence"],
            "evidence": top["evidence"],
            "candidates": scored[:3],
            "matching_backend": backend,
            "rerank_status": rerank_status,
            "sie_error": sie_error,
        }
    reason = ("ambiguous: two tenants score within "
              f"{AMBIGUITY_MARGIN}") if ambiguous and top["confidence"] >= ACCEPT_THRESHOLD \
        else f"confidence {top['confidence']} below {ACCEPT_THRESHOLD}"
    return {
        "status": "ask",
        "tenant_id": None,
        "confidence": top["confidence"],
        "evidence": [reason],
        "candidates": scored[:3],
        "matching_backend": backend,
        "rerank_status": rerank_status,
        "sie_error": sie_error,
    }
