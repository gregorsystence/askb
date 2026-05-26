"""Payment stage matching contract: frozen Abgleich vs writable Entscheidung."""
from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from typing import Any

from app.models.finanzen import PaymentsStageItem

ABLEICH_VERSION = 1

ABLEICH_KEYS = frozenset(
    {
        "version",
        "captured_at",
        "text_fingerprint",
        "text_blob",
        "bb_external_id",
        "counterparty_name",
        "counterparty_iban",
        "purpose",
        "account_holder_name",
        "bank_candidates",
        "entity_candidates",
        "invoice_candidates",
    }
)

ENTSCHEIDUNG_SCALAR_KEYS = frozenset(
    {
        "entity_kind",
        "entity_id",
        "entity_label",
        "bank_account_id",
        "invoice_id",
        "invoice_nr_extracted",
        "invoice_match_confidence",
        "match_source",
        "match_score",
        "matching_status",
        "commit_eligible",
        "review_complete",
        "manual_override",
        "match_candidates",
        "suggested_bank_account",
        "field_signals",
        "blocking_reasons",
        "invoice_entity_conflict",
    }
)


def text_fingerprint(text_blob: str | None) -> str:
    normalized = str(text_blob or "").strip().lower()
    payload = json.dumps(normalized, ensure_ascii=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _split_legacy_flat(raw: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    abgleich: dict[str, Any] = {}
    entscheidung: dict[str, Any] = {}
    for key, value in raw.items():
        if key in ABLEICH_KEYS:
            abgleich[key] = value
        elif key in {"abgleich", "entscheidung"}:
            continue
        else:
            entscheidung[key] = value
    return abgleich, entscheidung


def normalize_matching_reasons(raw: dict[str, Any] | None) -> dict[str, Any]:
    if not raw:
        return {"abgleich": {}, "entscheidung": {}}
    if isinstance(raw.get("abgleich"), dict) or isinstance(raw.get("entscheidung"), dict):
        root = dict(raw)
        abgleich = dict(root.get("abgleich") or {})
        entscheidung = dict(root.get("entscheidung") or {})
        legacy_abgleich, legacy_entscheidung = _split_legacy_flat(
            {k: v for k, v in root.items() if k not in {"abgleich", "entscheidung"}}
        )
        for key, value in legacy_abgleich.items():
            abgleich.setdefault(key, value)
        for key, value in legacy_entscheidung.items():
            entscheidung.setdefault(key, value)
        return {"abgleich": abgleich, "entscheidung": entscheidung}
    abgleich, entscheidung = _split_legacy_flat(dict(raw))
    return {"abgleich": abgleich, "entscheidung": entscheidung}


def _get_root(item: PaymentsStageItem) -> dict[str, Any]:
    return normalize_matching_reasons(dict(getattr(item, "matching_reasons", None) or {}))


def _persist_root(item: PaymentsStageItem, root: dict[str, Any]) -> None:
    item.matching_reasons = normalize_matching_reasons(root)


def read_abgleich(item: PaymentsStageItem) -> dict[str, Any]:
    return dict(_get_root(item).get("abgleich") or {})


def read_entscheidung(item: PaymentsStageItem) -> dict[str, Any]:
    return dict(_get_root(item).get("entscheidung") or {})


def read_legacy_flat(item: PaymentsStageItem) -> dict[str, Any]:
    root = _get_root(item)
    flat: dict[str, Any] = {}
    flat.update(dict(root.get("abgleich") or {}))
    flat.update(dict(root.get("entscheidung") or {}))
    return flat


def ensure_abgleich_snapshot(
    item: PaymentsStageItem,
    *,
    text_blob: str,
    bb_external_id: str | None = None,
    counterparty_name: str | None = None,
    counterparty_iban: str | None = None,
    purpose: str | None = None,
    account_holder_name: str | None = None,
    bank_candidates: list[dict[str, Any]] | None = None,
    entity_candidates: list[dict[str, Any]] | None = None,
    invoice_candidates: list[dict[str, Any]] | None = None,
    force: bool = False,
) -> bool:
    fingerprint = text_fingerprint(text_blob)
    root = _get_root(item)
    abgleich = dict(root.get("abgleich") or {})
    existing_fp = str(abgleich.get("text_fingerprint") or "").strip()
    if (
        not force
        and existing_fp
        and existing_fp == fingerprint
        and abgleich.get("entity_candidates") is not None
    ):
        return False
    abgleich["version"] = ABLEICH_VERSION
    abgleich["captured_at"] = datetime.now(UTC).isoformat()
    abgleich["text_fingerprint"] = fingerprint
    abgleich["text_blob"] = text_blob
    if bb_external_id is not None:
        abgleich["bb_external_id"] = bb_external_id
    if counterparty_name is not None:
        abgleich["counterparty_name"] = counterparty_name
    if counterparty_iban is not None:
        abgleich["counterparty_iban"] = counterparty_iban
    if purpose is not None:
        abgleich["purpose"] = purpose
    if account_holder_name is not None:
        abgleich["account_holder_name"] = account_holder_name
    if bank_candidates is not None:
        abgleich["bank_candidates"] = bank_candidates[:12]
    if entity_candidates is not None:
        abgleich["entity_candidates"] = entity_candidates[:12]
    if invoice_candidates is not None:
        abgleich["invoice_candidates"] = invoice_candidates[:12]
    root["abgleich"] = abgleich
    _persist_root(item, root)
    return True


def write_entscheidung(item: PaymentsStageItem, patch: dict[str, Any], *, merge: bool = True) -> None:
    if not patch:
        return
    root = _get_root(item)
    entscheidung = dict(root.get("entscheidung") or {})
    if merge:
        entscheidung.update(patch)
    else:
        entscheidung = dict(patch)
    root["entscheidung"] = entscheidung
    _persist_root(item, root)


PAYMENT_MATCH_KEYS = frozenset({"entity_kind", "entity_id", "prematch_contact_id"})


def _percent_from_field_status(field_status: dict[str, str], keys: list[str], *, optional_keys: list[str] | None = None) -> int:
    optional = set(optional_keys or [])
    if not keys:
        return 0
    score = 0.0
    for key in keys:
        status = str(field_status.get(key) or "pending").lower()
        if status == "match":
            score += 1.0
        elif status == "pending" and key in optional:
            score += 0.5
    return round((score / len(keys)) * 100)


def build_payment_matching_preview(item: PaymentsStageItem) -> dict[str, Any]:
    """Build payment-level matching preview with per-field traffic-light status."""
    entity_kind = str(getattr(item, "entity_kind", "") or "").strip()
    entity_id = getattr(item, "entity_id", None)
    bank_account_id = getattr(item, "bank_account_id", None)
    invoice_id = getattr(item, "invoice_id", None)
    invoice_nr = str(getattr(item, "invoice_nr_extracted", "") or "").strip()
    matching_status = str(getattr(item, "matching_status", "") or "").strip()
    blocking = [str(x) for x in (getattr(item, "blocking_reasons", None) or [])]
    entscheidung = read_entscheidung(item)
    invoice_conflict = bool(entscheidung.get("invoice_entity_conflict"))
    prematch_contact_id = entscheidung.get("prematch_contact_id")
    contact_ok = bool(prematch_contact_id)
    contact_required = entity_kind in {"kunde", "lieferant", "mandant", "subunternehmer"}
    signals = dict(getattr(item, "field_signals", None) or {})
    invoice_signal = str(
        signals.get("invoice")
        or (signals.get("ampel", {}).get("invoice") if isinstance(signals.get("ampel"), dict) else None)
        or "",
    ).lower()

    entity_kind_ok = entity_kind not in {"", "unknown"}
    entity_id_ok = bool(entity_id)
    bank_ok = bool(bank_account_id)
    invoice_hint = bool(invoice_nr) or invoice_signal in {"match", "conflict", "pending"} or "invoice" in " ".join(blocking).lower()
    invoice_optional = not invoice_hint
    invoice_ok = bool(invoice_id) if not invoice_optional else True

    field_status: dict[str, str] = {
        "entity_kind": "match" if entity_kind_ok else "no_match",
        "entity_id": "match" if entity_id_ok else "pending",
        "prematch_contact_id": (
            "match" if contact_ok else ("pending" if contact_required and entity_id_ok else "none")
        ),
        "bank_account_id": "match" if bank_ok else ("pending" if item.suggested_bank_account else "no_match"),
        "invoice_id": "none" if invoice_optional else ("match" if invoice_ok else "pending"),
    }

    if invoice_conflict:
        field_status["invoice_id"] = "no_match"
        field_status["entity_id"] = "no_match"

    if matching_status == "matched" and entity_kind_ok and entity_id_ok and not invoice_conflict:
        field_status["entity_kind"] = "match"
        field_status["entity_id"] = "match"
    if bank_ok:
        field_status["bank_account_id"] = "match"
    if invoice_ok and not invoice_optional:
        field_status["invoice_id"] = "match"

    match_gaps: list[str] = []
    if not entity_kind_ok:
        match_gaps.append("entity_kind_missing")
    if not entity_id_ok:
        match_gaps.append("entity_missing")
    if contact_required and not contact_ok:
        match_gaps.append("prematch_contact_missing")
    if not bank_ok:
        match_gaps.append("bank_account_missing")
    if not invoice_optional and not invoice_ok:
        match_gaps.append("invoice_missing")
    if invoice_conflict:
        match_gaps.append("invoice_entity_conflict")
    for reason in blocking:
        if reason and reason not in match_gaps:
            match_gaps.append(reason)

    entity_keys = ["entity_kind", "entity_id"]
    contact_keys = ["prematch_contact_id"] if contact_required else []
    bank_keys = ["bank_account_id"]
    invoice_keys = ["invoice_id"] if not invoice_optional else []

    match_percent = _percent_from_field_status(
        field_status,
        list(PAYMENT_MATCH_KEYS),
        optional_keys=["invoice_id"] if invoice_optional else [],
    )
    entity_percent = _percent_from_field_status(field_status, entity_keys)
    contact_percent = _percent_from_field_status(field_status, contact_keys) if contact_keys else 100
    bank_percent = _percent_from_field_status(field_status, bank_keys)
    invoice_percent = _percent_from_field_status(field_status, invoice_keys) if invoice_keys else 100

    match_score = entscheidung.get("match_score")
    if match_score is None and isinstance(signals.get("entity_match"), dict):
        match_score = signals["entity_match"].get("score")

    return {
        "entity_kind": entity_kind or None,
        "entity_id": str(entity_id) if entity_id else None,
        "entity_label": entscheidung.get("entity_label"),
        "prematch_contact_id": str(prematch_contact_id) if prematch_contact_id else None,
        "prematch_contact_label": entscheidung.get("prematch_contact_label"),
        "prematch_contact_inherited_from_entity": bool(entscheidung.get("prematch_contact_inherited_from_entity")),
        "bank_account_id": str(bank_account_id) if bank_account_id else None,
        "invoice_id": str(invoice_id) if invoice_id else None,
        "invoice_nr_extracted": invoice_nr or None,
        "field_status": field_status,
        "match_gaps": match_gaps,
        "match_percent": match_percent,
        "entity_percent": entity_percent,
        "contact_percent": contact_percent,
        "bank_percent": bank_percent,
        "invoice_percent": invoice_percent,
        "match_score": float(match_score) if match_score is not None else None,
        "match_source": entscheidung.get("match_source"),
        "commit_eligible": bool(getattr(item, "commit_eligible", False)),
        "invoice_optional": invoice_optional,
    }


def compose_matching_reasons_for_api(item: PaymentsStageItem) -> dict[str, Any]:
    root = normalize_matching_reasons(dict(getattr(item, "matching_reasons", None) or {}))
    abgleich = dict(root.get("abgleich") or {})
    entscheidung = dict(root.get("entscheidung") or {})
    flat = {**abgleich, **entscheidung}
    flat["abgleich"] = abgleich
    flat["entscheidung"] = entscheidung
    if item.field_signals:
        flat["field_signals"] = item.field_signals
    if item.blocking_reasons:
        flat["blocking_reasons"] = item.blocking_reasons
    return flat
