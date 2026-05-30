"""Mail-Stage matching data contract: frozen Abgleich vs writable Entscheidung.

P1 UNION + hydration lives under ``matching_reasons.abgleich`` (write-once per probe
fingerprint). Matching/classification decisions live under ``matching_reasons.entscheidung``.
Pipeline telemetry lives under ``matching_reasons.entscheidung.pipeline``.
"""
from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.orm import Session

from app.models.mail_stage import MailStageItem

ABLEICH_VERSION = 1

# Keys that belong to the frozen comparison layer (probe + P1 UNION snapshot).
ABLEICH_KEYS = frozenset(
    {
        "version",
        "captured_at",
        "probe_fingerprint",
        "probe_emails",
        "counterparty_emails",
        "counterparty_probe_rule",
        "recipient_addresses",
        "mail_direction",
        "identity_candidates",
    }
)

# Writable decision keys (excluding nested pipeline).
ENTSCHEIDUNG_SCALAR_KEYS = frozenset(
    {
        "prematch_contact_id",
        "prematch_contact_label",
        "prematch_contact_inherited_from_entity",
        "mandant_contact_id",
        "other_contact_id",
        "manual_override",
        "manual_contact_override",
        "manual_override_at",
        "identity_source",
        "identity_selected_kind",
        "identity_conflict",
        "identity_parent_entity_id",
        "identity_p1_override",
        "identity_disambiguation_applied",
        "identity_resolution_version",
        "matchtype",
        "commit_eligible",
        "contact_create_suggested",
        "matching_not_relevant",
        "suggested_entity_kind",
        "suggested_entity_id",
        "suggested_entity_label",
        "suggested_contact_label",
        "enrichment_forms",
        "subject_contact_first_name",
        "subject_contact_last_name",
        "mail_classification",
        "mail_classification_label",
        "mail_classification_manual",
        "mail_classification_entity_lock",
        "mail_level_invoice_lock",
        "invoice_mandant_id",
        "invoice_mandant_label",
        "batch_invoice_forward",
        "batch_invoice_forward_reasons",
    }
)

PIPELINE_KEYS = frozenset(
    {
        "priority_order",
        "priority_hits",
        "hash_match_count",
        "finalize_contract_hits",
        "learning_drift_hits",
        "reasons",
        "recipient_addresses",
        "counterparty_emails",
        "mail_direction",
        "email_first_cache",
        "classification_source",
        "classification_sources",
        "attachment_class_conflict",
        "attachment_class_distribution",
    }
)

CONTACT_KINDS = frozenset(
    {
        "mandantkontakt",
        "kundenkontakt",
        "subunternehmerkontakt",
        "lieferantenkontakt",
        "finanzamtkontakt",
    }
)

CONTACT_PARENT_MAP = {
    "subunternehmerkontakt": "subunternehmer",
    "kundenkontakt": "kunde",
    "lieferantenkontakt": "lieferant",
    "mandantkontakt": "mandant",
    "finanzamtkontakt": "mandant",
}


def probe_fingerprint(probe_emails: list[str] | None) -> str:
    normalized = sorted({str(e or "").strip().lower() for e in (probe_emails or []) if str(e or "").strip()})
    payload = json.dumps(normalized, ensure_ascii=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _split_legacy_flat(raw: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    abgleich: dict[str, Any] = {}
    entscheidung: dict[str, Any] = {}
    pipeline: dict[str, Any] = {}
    for key, value in raw.items():
        if key in ABLEICH_KEYS:
            abgleich[key] = value
        elif key in PIPELINE_KEYS:
            pipeline[key] = value
        elif key == "pipeline" and isinstance(value, dict):
            pipeline.update(value)
        elif key in {"abgleich", "entscheidung"}:
            continue
        else:
            entscheidung[key] = value
    return abgleich, entscheidung, pipeline


def normalize_matching_reasons(raw: dict[str, Any] | None) -> dict[str, Any]:
    """Ensure nested contract; migrate legacy flat keys on read."""
    if not raw:
        return {"abgleich": {}, "entscheidung": {}}
    if isinstance(raw.get("abgleich"), dict) or isinstance(raw.get("entscheidung"), dict):
        root = dict(raw)
        abgleich = dict(root.get("abgleich") or {})
        entscheidung = dict(root.get("entscheidung") or {})
        legacy_abgleich, legacy_entscheidung, legacy_pipeline = _split_legacy_flat(
            {k: v for k, v in root.items() if k not in {"abgleich", "entscheidung"}}
        )
        for key, value in legacy_abgleich.items():
            abgleich.setdefault(key, value)
        for key, value in legacy_entscheidung.items():
            entscheidung.setdefault(key, value)
        pipeline = dict(entscheidung.get("pipeline") or {})
        for key, value in legacy_pipeline.items():
            pipeline.setdefault(key, value)
        if pipeline:
            entscheidung["pipeline"] = pipeline
        return {"abgleich": abgleich, "entscheidung": entscheidung}
    abgleich, entscheidung, pipeline = _split_legacy_flat(dict(raw))
    if pipeline:
        entscheidung["pipeline"] = pipeline
    return {"abgleich": abgleich, "entscheidung": entscheidung}


def _get_root(item: MailStageItem) -> dict[str, Any]:
    return normalize_matching_reasons(dict(getattr(item, "matching_reasons", None) or {}))


def _persist_root(item: MailStageItem, root: dict[str, Any]) -> None:
    item.matching_reasons = normalize_matching_reasons(root)


def read_abgleich(item: MailStageItem) -> dict[str, Any]:
    return dict(_get_root(item).get("abgleich") or {})


def read_entscheidung(item: MailStageItem) -> dict[str, Any]:
    entscheidung = dict(_get_root(item).get("entscheidung") or {})
    entscheidung.pop("pipeline", None)
    return entscheidung


def read_pipeline(item: MailStageItem) -> dict[str, Any]:
    entscheidung = dict(_get_root(item).get("entscheidung") or {})
    return dict(entscheidung.get("pipeline") or {})


def read_identity_candidates(item: MailStageItem) -> list[dict[str, Any]]:
    return list(read_abgleich(item).get("identity_candidates") or [])


def read_legacy_flat(item: MailStageItem) -> dict[str, Any]:
    """Merged flat view for transitional readers."""
    root = _get_root(item)
    abgleich = dict(root.get("abgleich") or {})
    entscheidung = dict(root.get("entscheidung") or {})
    pipeline = dict(entscheidung.pop("pipeline", None) or {})
    flat: dict[str, Any] = {}
    flat.update(abgleich)
    flat.update(entscheidung)
    flat.update(pipeline)
    return flat


def serialize_abgleich_candidates(candidates: list[dict[str, Any]], *, limit: int = 8) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for row in candidates[:limit]:
        basis = dict(row.get("identity_match_basis") or {})
        out.append(
            {
                "kind": str(row.get("kind") or ""),
                "entity_id": str(row.get("entity_id") or ""),
                "label": str(row.get("label") or ""),
                "score": float(row.get("score") or 0.0),
                "source": str(row.get("source") or row.get("matchtype") or ""),
                "reason": str(row.get("reason") or ""),
                "parent_entity_id": str(row.get("parent_entity_id") or "") or None,
                "parent_entity_kind": str(row.get("parent_entity_kind") or "") or None,
                "source_table": str(row.get("source_table") or "") or None,
                "identity_match_basis": basis or None,
            }
        )
    return out


def ensure_abgleich_snapshot(
    item: MailStageItem,
    *,
    probe_emails: list[str],
    counterparty_emails: list[str] | None = None,
    counterparty_probe_rule: str | None = None,
    recipient_addresses: list[str] | None = None,
    mail_direction: str | None = None,
    identity_candidates: list[dict[str, Any]] | None = None,
    force: bool = False,
) -> bool:
    """Write frozen abgleich layer only when probe fingerprint is new (or force)."""
    probe_list = [str(e or "").strip().lower() for e in (probe_emails or []) if str(e or "").strip()]
    fingerprint = probe_fingerprint(probe_list)
    root = _get_root(item)
    abgleich = dict(root.get("abgleich") or {})
    existing_fp = str(abgleich.get("probe_fingerprint") or "").strip()
    if not force and existing_fp and existing_fp == fingerprint and abgleich.get("identity_candidates") is not None:
        ctx_changed = False
        if counterparty_emails is not None and list(abgleich.get("counterparty_emails") or []) != list(counterparty_emails):
            ctx_changed = True
        if recipient_addresses is not None and list(abgleich.get("recipient_addresses") or []) != list(recipient_addresses):
            ctx_changed = True
        if mail_direction and str(abgleich.get("mail_direction") or "") != str(mail_direction):
            ctx_changed = True
        if counterparty_probe_rule and str(abgleich.get("counterparty_probe_rule") or "") != str(counterparty_probe_rule):
            ctx_changed = True
        if not ctx_changed:
            return False
    abgleich["version"] = ABLEICH_VERSION
    abgleich["captured_at"] = datetime.now(UTC).isoformat()
    abgleich["probe_fingerprint"] = fingerprint
    abgleich["probe_emails"] = probe_list
    if counterparty_emails is not None:
        abgleich["counterparty_emails"] = list(counterparty_emails)
    if counterparty_probe_rule is not None:
        abgleich["counterparty_probe_rule"] = str(counterparty_probe_rule)
    if recipient_addresses is not None:
        abgleich["recipient_addresses"] = list(recipient_addresses)
    if mail_direction is not None:
        abgleich["mail_direction"] = str(mail_direction)
    if identity_candidates is not None:
        abgleich["identity_candidates"] = serialize_abgleich_candidates(identity_candidates)
    root["abgleich"] = abgleich
    _persist_root(item, root)
    return True


def write_entscheidung(item: MailStageItem, patch: dict[str, Any], *, merge: bool = True) -> None:
    """Patch writable decision layer only."""
    if not patch:
        return
    root = _get_root(item)
    entscheidung = dict(root.get("entscheidung") or {})
    pipeline = dict(entscheidung.get("pipeline") or {})
    scalar_patch = {k: v for k, v in patch.items() if k != "pipeline"}
    if merge:
        entscheidung.update(scalar_patch)
    else:
        entscheidung = dict(scalar_patch)
        entscheidung["pipeline"] = pipeline
    if "pipeline" in patch and isinstance(patch.get("pipeline"), dict):
        if merge:
            pipeline.update(dict(patch["pipeline"]))
        else:
            pipeline = dict(patch["pipeline"])
        entscheidung["pipeline"] = pipeline
    elif pipeline:
        entscheidung["pipeline"] = pipeline
    root["entscheidung"] = entscheidung
    _persist_root(item, root)


def write_pipeline(item: MailStageItem, patch: dict[str, Any], *, merge: bool = True) -> None:
    write_entscheidung(item, {"pipeline": patch}, merge=merge)


def clear_entscheidung_keys(item: MailStageItem, keys: list[str]) -> None:
    root = _get_root(item)
    entscheidung = dict(root.get("entscheidung") or {})
    pipeline = dict(entscheidung.get("pipeline") or {})
    for key in keys:
        entscheidung.pop(key, None)
    if pipeline:
        entscheidung["pipeline"] = pipeline
    root["entscheidung"] = entscheidung
    _persist_root(item, root)


def has_manual_contact_override(item: MailStageItem) -> bool:
    return bool(read_entscheidung(item).get("manual_contact_override"))


def has_manual_entity_override(item: MailStageItem) -> bool:
    return bool(read_entscheidung(item).get("manual_override"))


def set_manual_entity_override(item: MailStageItem) -> None:
    write_entscheidung(
        item,
        {
            "manual_override": True,
            "manual_override_at": datetime.now(UTC).isoformat(),
        },
    )


def set_manual_contact_override(item: MailStageItem) -> None:
    write_entscheidung(item, {"manual_contact_override": True})


def clear_manual_entity_override(item: MailStageItem) -> None:
    clear_entscheidung_keys(item, ["manual_override", "manual_override_at"])


def pick_contact_from_abgleich(
    item: MailStageItem,
    *,
    entity_kind: str,
    entity_id: str,
) -> dict[str, Any] | None:
    """Pick exact-email contact candidate for matched firm entity from frozen abgleich."""
    prematch_entity_id = str(entity_id or "").strip()
    kind = str(entity_kind or "").strip()
    if not prematch_entity_id or kind in {"", "unknown"}:
        return None
    expected_contact_kind = {
        "kunde": "kundenkontakt",
        "lieferant": "lieferantenkontakt",
        "subunternehmer": "subunternehmerkontakt",
        "mandant": "mandantkontakt",
    }.get(kind)
    exact_contacts = [
        row
        for row in read_identity_candidates(item)
        if str(row.get("source") or "") == "exact_email"
        and str(row.get("kind") or "") in CONTACT_KINDS
    ]
    if not exact_contacts:
        return None
    best = None
    for row in exact_contacts:
        row_kind = str(row.get("kind") or "")
        if kind == "mandant" and row_kind in {"mandantkontakt", "finanzamtkontakt"}:
            pass
        elif expected_contact_kind and row_kind != expected_contact_kind:
            continue
        parent_id = str(row.get("parent_entity_id") or "").strip()
        if parent_id and parent_id == prematch_entity_id:
            best = row
            break
    if best is None and len(exact_contacts) == 1:
        only = exact_contacts[0]
        parent_id = str(only.get("parent_entity_id") or "").strip()
        if not parent_id or parent_id == prematch_entity_id:
            best = only
    return best


def apply_contact_pick_from_abgleich(
    item: MailStageItem,
    contact: dict[str, Any],
    *,
    merge: bool = True,
) -> None:
    contact_id = str(contact.get("entity_id") or "")
    contact_label = str(contact.get("label") or "").strip() or None
    contact_kind = str(contact.get("kind") or "")
    patch: dict[str, Any] = {
        "prematch_contact_id": contact_id,
        "prematch_contact_label": contact_label,
        "prematch_contact_inherited_from_entity": False,
        "identity_selected_kind": contact_kind or read_entscheidung(item).get("identity_selected_kind"),
    }
    if contact_kind == "mandantkontakt" and contact_id:
        patch["mandant_contact_id"] = contact_id
    existing_source = str(read_entscheidung(item).get("identity_source") or "").strip()
    if not existing_source:
        patch["identity_source"] = str(contact.get("source") or "exact_email")
    write_entscheidung(item, patch, merge=merge)


def compose_matching_reasons_for_api(
    db: Session,
    *,
    item: MailStageItem,
    mail_preview: dict[str, Any] | None = None,
    attachments: list[Any] | None = None,
) -> dict[str, Any]:
    """Read-only composed view for API/live-log — never persist this blob."""
    from app.services.email_stage import _document_type_label_de
    from app.services.mail_stage_matching import _invoice_mandant_from_cached_preview

    composed = read_legacy_flat(item)
    # Read-time normalization: legacy runs persisted a synthetic firm-as-contact
    # (prematch_contact_id == prematch_entity_id). Drop it so the live-log shows a real
    # contact person or nothing — symmetric for every entity kind. Never persisted here.
    _entity_id = str(getattr(item, "prematch_entity_id", "") or "").strip()
    if _entity_id and str(composed.get("prematch_contact_id") or "").strip() == _entity_id:
        composed.pop("prematch_contact_id", None)
        composed.pop("prematch_contact_label", None)
        if str(composed.get("mandant_contact_id") or "").strip() == _entity_id:
            composed.pop("mandant_contact_id", None)
    preview = dict(mail_preview or getattr(item, "mail_matching_preview", None) or {})
    preview_contact_id = str(preview.get("prematch_contact_id") or "").strip()
    preview_contact_label = str(preview.get("prematch_contact_label") or "").strip() or None
    if preview_contact_id and not str(composed.get("prematch_contact_id") or "").strip():
        composed["prematch_contact_id"] = preview_contact_id
    if preview_contact_label and not str(composed.get("prematch_contact_label") or "").strip():
        composed["prematch_contact_label"] = preview_contact_label
    entity_kind = str(getattr(item, "entity_kind", "") or "").strip()
    if entity_kind == "mandant" and preview_contact_id and not str(composed.get("mandant_contact_id") or "").strip():
        composed["mandant_contact_id"] = preview_contact_id

    mail_class = str(preview.get("mail_classification") or composed.get("mail_classification") or getattr(item, "classification_type", "") or "").strip()
    entity_locked = bool(composed.get("mail_classification_entity_lock"))
    existing_mail = str(composed.get("mail_classification") or "").strip()
    if entity_locked and existing_mail:
        mail_class = existing_mail
    if mail_class:
        composed["mail_classification"] = mail_class
        composed["mail_classification_label"] = _document_type_label_de(db, code=mail_class)

    att_list = list(attachments or [])
    for att in att_list:
        features = dict(getattr(att, "extracted_features", None) or {})
        cached = dict(features.get("invoice_preview_cached") or {})
        mandant_id, mandant_label, _status = _invoice_mandant_from_cached_preview(cached)
        if mandant_id:
            composed["invoice_mandant_id"] = mandant_id
            if mandant_label:
                composed["invoice_mandant_label"] = mandant_label
            break
        if mandant_label:
            composed["invoice_mandant_label"] = mandant_label
            break

    # Expose nested layers for frontend merge protection.
    composed["abgleich"] = read_abgleich(item)
    _entscheidung = dict(_get_root(item).get("entscheidung") or {})
    if _entity_id and str(_entscheidung.get("prematch_contact_id") or "").strip() == _entity_id:
        _entscheidung.pop("prematch_contact_id", None)
        _entscheidung.pop("prematch_contact_label", None)
        _entscheidung.pop("prematch_contact_inherited_from_entity", None)
    composed["entscheidung"] = _entscheidung
    return composed
