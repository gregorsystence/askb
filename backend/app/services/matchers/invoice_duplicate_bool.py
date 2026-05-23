"""Duplicate invoice / correction resolution heuristics."""
from __future__ import annotations

import hashlib
import re
import uuid
from datetime import datetime
from typing import Any

from app.services.matchers.invoice_bool import detect_invoice_correction
from app.services.matchers.types import Decision, InputContext

_AMBIGUOUS_GAP = 8


def normalize_invoice_nr(value: str | None) -> str:
    return re.sub(r"\s+", "", str(value or "").strip().lower())


def build_group_key(*, sender_type: str | None, sender_reference_id: str | None, invoice_nr: str | None) -> str | None:
    ref = str(sender_reference_id or "").strip()
    nr = normalize_invoice_nr(invoice_nr)
    if not ref or not nr:
        return None
    sender = str(sender_type or "").strip()
    raw = f"{sender}|{ref}|{nr}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _parse_received_at(value: Any) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value
    text = str(value).strip()
    if not text:
        return None
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None


def _content_diff_score(candidate: dict[str, Any], other: dict[str, Any]) -> float:
    score = 0.0
    for key in ("value_gross_euro", "value_net_euro", "invoice_date", "tax_id"):
        a = candidate.get(key)
        b = other.get(key)
        if a is not None and b is not None and str(a) != str(b):
            score += 15.0
    return score


def _recency_score(received_at: Any, group_received: list[Any]) -> float:
    dt = _parse_received_at(received_at)
    if dt is None:
        return 0.0
    parsed = [_parse_received_at(v) for v in group_received if _parse_received_at(v)]
    if not parsed:
        return 12.0
    newest = max(parsed)
    oldest = min(parsed)
    if newest == oldest:
        return 25.0 if dt == newest else 0.0
    ratio = (dt - oldest).total_seconds() / max((newest - oldest).total_seconds(), 1.0)
    return max(0.0, min(25.0, ratio * 25.0))


def score_candidate(candidate: dict[str, Any], *, peers: list[dict[str, Any]]) -> tuple[float, list[str]]:
    reasons: list[str] = []
    score = 0.0
    subject = str(candidate.get("subject") or candidate.get("subject_hint") or "")
    filename = str(candidate.get("attachment_filename") or candidate.get("filename") or "")
    text = str(candidate.get("text") or candidate.get("invoice_text") or "")
    is_corr, hits = detect_invoice_correction(subject=subject, filename=filename, text=text)
    if is_corr:
        score += 40.0
        reasons.append("correction_buzzword")

    group_received = [p.get("received_at") for p in peers] + [candidate.get("received_at")]
    recency = _recency_score(candidate.get("received_at"), group_received)
    score += recency
    if recency >= 20:
        reasons.append("recency_winner")

    for peer in peers:
        if peer.get("attachment_id") == candidate.get("attachment_id"):
            continue
        diff = _content_diff_score(candidate, peer)
        if diff > 0:
            score += min(diff, 15.0)
            reasons.append("content_diff")

    if candidate.get("outbound_correction_mail"):
        score += 20.0
        reasons.append("outbound_correction_mail")

    return score, reasons


def evaluate_duplicate_group(candidates: list[dict[str, Any]]) -> Decision:
    decision = Decision(doc_type_code="invoice_duplicate")
    if len(candidates) < 2:
        role = "final_candidate" if candidates else "ambiguous"
        decision.accepted_fields["invoice_resolution_role"] = role
        decision.accepted_fields["duplicate_group_id"] = str(uuid.uuid4())
        return decision

    group_key = build_group_key(
        sender_type=candidates[0].get("sender_type"),
        sender_reference_id=candidates[0].get("sender_reference_id"),
        invoice_nr=candidates[0].get("invoice_nr"),
    )
    if not group_key:
        decision.accepted_fields["invoice_resolution_role"] = "ambiguous"
        decision.blocking_reasons.append("missing_sender_ref_for_duplicate_group")
        return decision

    scored: list[tuple[float, dict[str, Any], list[str]]] = []
    for cand in candidates:
        peers = [c for c in candidates if c is not cand]
        score, reasons = score_candidate(cand, peers=peers)
        scored.append((score, cand, reasons))

    scored.sort(key=lambda row: row[0], reverse=True)
    top_score, top_cand, top_reasons = scored[0]
    second_score = scored[1][0] if len(scored) > 1 else -999.0
    gap = top_score - second_score
    role = "final_candidate" if gap >= _AMBIGUOUS_GAP or top_reasons else "ambiguous"
    if top_score <= 0 and not top_reasons:
        role = "ambiguous"

    decision.accepted_fields.update(
        {
            "duplicate_group_id": group_key,
            "invoice_resolution_role": role,
            "resolution_score": top_score,
            "resolution_reasons": top_reasons,
            "final_attachment_id": top_cand.get("attachment_id"),
            "candidate_scores": [
                {
                    "attachment_id": c.get("attachment_id"),
                    "score": s,
                    "reasons": r,
                }
                for s, c, r in scored
            ],
        }
    )
    is_corr, _ = detect_invoice_correction(
        subject=str(top_cand.get("subject") or ""),
        filename=str(top_cand.get("filename") or ""),
        text=str(top_cand.get("text") or ""),
    )
    if is_corr:
        decision.accepted_fields["is_correction"] = True
    decision.add_node("duplicate_resolution", role != "ambiguous", role, confidence=min(1.0, top_score / 100.0))
    return decision


def evaluate_single_candidate(ctx: InputContext) -> Decision:
    features = dict(ctx.extracted_features or {})
    candidates = list(features.get("duplicate_candidates") or [])
    if not candidates:
        candidates = [
            {
                "attachment_id": features.get("attachment_id"),
                "sender_type": features.get("sender_type"),
                "sender_reference_id": features.get("sender_reference_id"),
                "invoice_nr": features.get("invoice_nr") or ctx.extracted_features.get("invoice_nr"),
                "received_at": features.get("received_at"),
                "subject_hint": features.get("subject_hint"),
                "attachment_filename": ctx.attachment_filename,
                "text": ctx.text_german or ctx.text_original,
                "value_gross_euro": features.get("value_gross_euro"),
                "value_net_euro": features.get("value_net_euro"),
                "invoice_date": features.get("invoice_date"),
                "tax_id": features.get("tax_id"),
                "content_hash": features.get("content_hash"),
            }
        ]
    existing = list(features.get("existing_group_members") or [])
    all_candidates = candidates + existing
    if len(all_candidates) < 2:
        decision = Decision(doc_type_code=ctx.doc_type_code or "invoice")
        subject = str(features.get("subject_hint") or "")
        is_corr, hits = detect_invoice_correction(subject=subject, filename=ctx.attachment_filename, text=ctx.text_german or ctx.text_original)
        role = "final_candidate"
        if is_corr and existing:
            role = "final_candidate"
        decision.accepted_fields["invoice_resolution_role"] = role
        decision.accepted_fields["duplicate_group_id"] = build_group_key(
            sender_type=features.get("sender_type"),
            sender_reference_id=features.get("sender_reference_id"),
            invoice_nr=features.get("invoice_nr"),
        ) or str(uuid.uuid4())
        if is_corr:
            decision.accepted_fields["is_correction"] = True
        return decision
    return evaluate_duplicate_group(all_candidates)
