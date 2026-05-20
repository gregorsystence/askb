"""Email-level Bool/heuristic matcher for Stage-1 mail classification and identity."""
from __future__ import annotations

import re
import unicodedata
from collections import Counter
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.contractor import Contractor
from app.models.customer import Customer
from app.models.customer_contact import CustomerContact
from app.models.document import DocumentType
from app.models.mail_stage import MailStageItem
from app.models.mandant import Mandant
from app.models.mandant_contact import MandantContact
from app.models.supplier import Supplier
from app.models.supplier_contact import SupplierContact
from app.services.matchers.types import MailContext, MailDecision
from app.services.text_extraction import detect_document_type_with_llm

INVOICE_CLASSIFICATIONS = {
    "subcontractor_invoice",
    "supplier_invoice",
}

ENTITY_KIND_TO_EMAIL_DOC_TYPE = {
    "subunternehmer": "emailcontractors",
    "lieferant": "emailsuppliers",
    "kunde": "emailcustomers",
    "mandant": "emailcustomers",
}

CLASSIFICATION_TO_DOC_TYPE = {
    "subcontractor_invoice": "subcontractor_invoice",
    "supplier_invoice": "supplier_invoice",
    "subcontractor_timesheet": "subcontractor_timesheet",
    "customer_timesheet": "customer_timesheet",
    "purchase_order": "purchase_order",
    "contract": "contract",
    "other_proof": "other_proof",
    "other": "other",
    "eingangsrechnung_subunternehmer": "subcontractor_invoice",
    "eingangsrechnung_lieferant": "supplier_invoice",
    "stundenzettel_subunternehmer": "subcontractor_timesheet",
    "stundenabrechnung_kunde": "customer_timesheet",
    "bestellung_kunde": "purchase_order",
    "scheine_subunternehmer": "other_proof",
    "mahnungseingang": "mahnung",
    "sonstiges": "other",
}


def normalize_token(value: str | None) -> str:
    if not value:
        return ""
    s = unicodedata.normalize("NFKD", value.strip().lower())
    s = "".join(ch for ch in s if not unicodedata.combining(ch))
    return re.sub(r"[^a-z0-9]+", "", s)


def effective_doc_type_code(classification_type: str | None) -> str:
    raw = (classification_type or "").strip()
    if not raw:
        return "other"
    if raw.startswith("DocumentTypeCode."):
        raw = raw.split(".", 1)[1].strip()
    return CLASSIFICATION_TO_DOC_TYPE.get(raw, raw)


def same_classification_family(left: str | None, right: str | None) -> bool:
    return effective_doc_type_code(left) == effective_doc_type_code(right)


def arbitrate_attachment_classification(
    *,
    heuristic_code: str | None,
    llm_code: str | None,
    llm_confidence: float,
) -> tuple[str, str, list[str]]:
    heuristic = effective_doc_type_code(heuristic_code)
    llm = effective_doc_type_code(llm_code)
    flags: list[str] = []
    if not llm or llm == "other":
        return heuristic, "heuristic_primary_no_llm_signal", flags
    if heuristic in {"other", "other_proof"}:
        if llm_confidence >= 0.55:
            flags.append("llm_proposal_accepted_other_fallback")
            return llm, f"llm_proposal_fallback:{llm_confidence:.2f}", flags
        flags.append("llm_proposal_rejected_low_confidence")
        return heuristic, f"heuristic_primary_llm_low_conf:{llm_confidence:.2f}", flags
    if same_classification_family(heuristic, llm):
        flags.append("llm_proposal_same_family")
        return heuristic, "heuristic_primary_same_family", flags
    if llm_confidence >= 0.92:
        flags.append("llm_proposal_rejected_conflict_high_conf")
    else:
        flags.append("llm_proposal_rejected_conflict")
    return heuristic, f"heuristic_primary_conflict_with_llm:{llm_confidence:.2f}", flags


def looks_financial_institution(value: str | None) -> bool:
    low = str(value or "").strip().lower()
    if not low:
        return False
    return any(
        token in low
        for token in (
            "bank",
            "santander",
            "sparkasse",
            "volksbank",
            "raiffeisen",
            "credit",
            "leasing",
            "versicherung",
            "finance",
        )
    )


def extract_recipient_hints(text: str | None) -> list[str]:
    blob = (text or "").strip()
    if not blob:
        return []
    hints: list[str] = []
    for match in re.finditer(r"[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}", blob, flags=re.I):
        value = str(match.group(0) or "").strip().lower()
        if value and value not in hints:
            hints.append(value)
    return hints[:10]


def build_matching_token_blob(
    *,
    sender_email: str | None,
    sender_name: str | None,
    subject: str | None,
    body_preview: str | None,
    signature_text: str | None,
    attachment_names: list[str] | None = None,
    recipient_hints: list[str] | None = None,
    attachment_texts: list[str] | None = None,
) -> str:
    tokens = [
        normalize_token(sender_email),
        normalize_token(sender_name),
        normalize_token(subject),
        normalize_token(body_preview),
        normalize_token(signature_text),
        normalize_token(" ".join(attachment_names or [])),
        normalize_token(" ".join(recipient_hints or [])),
        normalize_token(" ".join(attachment_texts or [])),
    ]
    return " ".join(t for t in tokens if t).strip()


def score_entity_records(
    *,
    token_blob: str,
    sender_email: str | None,
    records: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    scored: list[dict[str, Any]] = []
    normalized_blob = normalize_token(token_blob)
    sender_email_low = str(sender_email or "").strip().lower()
    for record in records:
        entity_id = str(record.get("entity_id") or "").strip()
        if not entity_id:
            continue
        label = str(record.get("label") or entity_id).strip() or entity_id
        kind = str(record.get("kind") or "unknown").strip() or "unknown"
        exact_emails = {
            str(email or "").strip().lower()
            for email in list(record.get("exact_emails") or [])
            if str(email or "").strip()
        }
        source = "token"
        score = 0.0
        reason = str(record.get("reason_token") or "identity_token_match")
        matched_tokens: list[str] = []
        if sender_email_low and sender_email_low in exact_emails:
            source = "exact_email"
            score = 0.99
            reason = str(record.get("reason_exact") or "identity_exact_email_match")
        else:
            for key in list(record.get("keys") or []):
                normalized_key = normalize_token(key)
                if normalized_key and normalized_key in normalized_blob:
                    matched_tokens.append(normalized_key)
            if matched_tokens:
                base_score = float(record.get("token_base_score") or 0.56)
                score = min(0.95, base_score + (0.08 * len(matched_tokens)))
            else:
                continue
        scored.append(
            {
                "kind": kind,
                "entity_id": entity_id,
                "label": label,
                "score": round(float(max(0.0, min(0.99, score))), 3),
                "source": source,
                "reason": reason,
                "reasons": [f"token:{tok[:48]}" for tok in matched_tokens[:5]],
                "sort_rank": int(record.get("sort_rank") or 50),
            }
        )
    scored.sort(
        key=lambda row: (
            -(2 if row.get("source") == "exact_email" else 1),
            -float(row.get("score") or 0.0),
            int(row.get("sort_rank") or 50),
            str(row.get("label") or "").lower(),
            str(row.get("entity_id") or ""),
        )
    )
    return scored


def resolve_identity_candidates(
    db: Session,
    *,
    sender_email: str | None,
    sender_name: str | None,
    subject: str | None,
    body_preview: str | None,
    signature_text: str | None,
    attachment_names: list[str],
    recipient_hints: list[str] | None = None,
) -> list[dict[str, Any]]:
    contractor_rows = db.execute(select(Contractor).where(Contractor.deleted_at.is_(None))).scalars().all()
    supplier_rows = db.execute(select(Supplier).where(Supplier.deleted_at.is_(None))).scalars().all()
    customer_rows = db.execute(select(Customer).where(Customer.deleted_at.is_(None))).scalars().all()
    customer_contact_rows = db.execute(select(CustomerContact).where(CustomerContact.deleted_at.is_(None))).scalars().all()
    mandant_rows = db.execute(select(Mandant).where(Mandant.deleted_at.is_(None))).scalars().all()
    mandant_contact_rows = db.execute(select(MandantContact).where(MandantContact.deleted_at.is_(None))).scalars().all()
    supplier_contact_rows = db.execute(select(SupplierContact).where(SupplierContact.deleted_at.is_(None))).scalars().all()
    customer_by_id = {str(c.id): c for c in customer_rows if c.id is not None}
    mandant_by_id = {str(m.id): m for m in mandant_rows if m.id is not None}
    supplier_by_id = {str(s.id): s for s in supplier_rows if s.id is not None}

    records: list[dict[str, Any]] = []
    for c in contractor_rows:
        records.append(
            {
                "kind": "subunternehmer",
                "entity_id": str(c.id),
                "label": f"{c.contractor_name} {c.contractor_first_name or ''}".strip(),
                "keys": [c.contractor_name, c.contractor_first_name, c.contractor_email],
                "exact_emails": [c.contractor_email],
                "reason_exact": "identity_exact_email_subunternehmer",
                "reason_token": "identity_token_subunternehmer",
                "token_base_score": 0.62,
                "sort_rank": 10,
            }
        )
    for s in supplier_rows:
        records.append(
            {
                "kind": "lieferant",
                "entity_id": str(s.id),
                "label": s.name,
                "keys": [s.name, s.name_normalized, s.email, getattr(s, "company", None)],
                "exact_emails": [s.email],
                "reason_exact": "identity_exact_email_lieferant",
                "reason_token": "identity_token_lieferant",
                "token_base_score": 0.6,
                "sort_rank": 20,
            }
        )
    for sc in supplier_contact_rows:
        if not sc.supplier_id:
            continue
        parent = supplier_by_id.get(str(sc.supplier_id))
        records.append(
            {
                "kind": "lieferant",
                "entity_id": str(sc.supplier_id),
                "label": str(parent.name).strip() if parent and parent.name else f"{sc.last_name}, {sc.first_name or ''}".strip(", "),
                "keys": [sc.first_name, sc.last_name, sc.email, sc.position],
                "exact_emails": [sc.email],
                "reason_exact": "identity_exact_email_lieferant_kontakt",
                "reason_token": "identity_token_lieferant_kontakt",
                "token_base_score": 0.56,
                "sort_rank": 25,
            }
        )
    for c in customer_rows:
        records.append(
            {
                "kind": "kunde",
                "entity_id": str(c.id),
                "label": c.company_name,
                "keys": [c.company_name, c.company_name_normalized],
                "exact_emails": [],
                "reason_exact": "identity_exact_email_kunde",
                "reason_token": "identity_token_kunde",
                "token_base_score": 0.58,
                "sort_rank": 30,
            }
        )
    for cc in customer_contact_rows:
        if not cc.customer_id:
            continue
        parent = customer_by_id.get(str(cc.customer_id))
        records.append(
            {
                "kind": "kunde",
                "entity_id": str(cc.customer_id),
                "label": str(parent.company_name).strip() if parent and parent.company_name else f"{cc.last_name}, {cc.first_name or ''}".strip(", "),
                "keys": [cc.first_name, cc.last_name, cc.email, cc.position],
                "exact_emails": [cc.email],
                "reason_exact": "identity_exact_email_kundenkontakt",
                "reason_token": "identity_token_kundenkontakt",
                "token_base_score": 0.56,
                "sort_rank": 35,
            }
        )
    for m in mandant_rows:
        records.append(
            {
                "kind": "mandant",
                "entity_id": str(m.id),
                "label": m.company_name,
                "keys": [m.company_name, m.company_name_normalized, m.street, m.postal_code, m.city, m.country],
                "exact_emails": [],
                "reason_exact": "identity_exact_email_mandant",
                "reason_token": "identity_token_mandant",
                "token_base_score": 0.6,
                "sort_rank": 40,
            }
        )
    for mc in mandant_contact_rows:
        if not mc.mandant_id:
            continue
        parent = mandant_by_id.get(str(mc.mandant_id))
        records.append(
            {
                "kind": "mandant",
                "entity_id": str(mc.mandant_id),
                "label": str(parent.company_name).strip() if parent and parent.company_name else f"{mc.last_name}, {mc.first_name or ''}".strip(", "),
                "keys": [mc.first_name, mc.last_name, mc.email, mc.position],
                "exact_emails": [mc.email],
                "reason_exact": "identity_exact_email_mandant_kontakt",
                "reason_token": "identity_token_mandant_kontakt",
                "token_base_score": 0.56,
                "sort_rank": 45,
            }
        )

    token_blob = build_matching_token_blob(
        sender_email=sender_email,
        sender_name=sender_name,
        subject=subject,
        body_preview=body_preview,
        signature_text=signature_text,
        attachment_names=attachment_names,
        recipient_hints=recipient_hints,
    )
    raw = score_entity_records(
        token_blob=token_blob,
        sender_email=sender_email,
        records=records,
    )
    merged: dict[tuple[str, str], dict[str, Any]] = {}
    for cand in raw:
        key = (str(cand.get("kind") or "unknown"), str(cand.get("entity_id") or ""))
        current = merged.get(key)
        if current is None or float(cand.get("score") or 0.0) > float(current.get("score") or 0.0):
            merged[key] = {
                "kind": key[0],
                "entity_id": key[1],
                "label": str(cand.get("label") or key[1]),
                "score": float(cand.get("score") or 0.0),
                "source": str(cand.get("source") or "token"),
                "reason": str(cand.get("reason") or "identity_token_match"),
            }
    out = list(merged.values())
    out.sort(key=lambda row: (-(2 if row["source"] == "exact_email" else 1), -float(row["score"]), row["kind"], row["entity_id"]))
    return out


def choose_identity_candidate(candidates: list[dict[str, Any]]) -> tuple[dict[str, Any] | None, bool]:
    if not candidates:
        return None, False
    exact = [c for c in candidates if c.get("source") == "exact_email"]
    if exact:
        unique_exact = {(str(c.get("kind")), str(c.get("entity_id"))) for c in exact}
        if len(unique_exact) > 1:
            return None, True
        exact.sort(key=lambda c: float(c.get("score") or 0.0), reverse=True)
        return exact[0], False

    best = candidates[0]
    if len(candidates) > 1:
        second = candidates[1]
        if abs(float(best.get("score") or 0.0) - float(second.get("score") or 0.0)) < 0.08:
            if str(best.get("entity_id")) != str(second.get("entity_id")):
                return None, True
    return best, False


def apply_identity_first_resolution(
    db: Session,
    *,
    item: MailStageItem,
    sender_email: str | None,
    sender_name: str | None,
    subject: str | None,
    body_preview: str | None,
    signature_text: str | None,
    attachment_names: list[str],
    recipient_hints: list[str] | None = None,
) -> dict[str, Any]:
    candidates = resolve_identity_candidates(
        db,
        sender_email=sender_email,
        sender_name=sender_name,
        subject=subject,
        body_preview=body_preview,
        signature_text=signature_text,
        attachment_names=attachment_names,
        recipient_hints=recipient_hints,
    )
    best, has_conflict = choose_identity_candidate(candidates)
    reasons = dict(item.matching_reasons or {})
    reasons["identity_candidates"] = [
        {
            "kind": str(c.get("kind") or ""),
            "entity_id": str(c.get("entity_id") or ""),
            "score": float(c.get("score") or 0.0),
            "source": str(c.get("source") or ""),
        }
        for c in candidates[:5]
    ]

    if has_conflict:
        item.entity_kind = "unknown"
        item.prematch_entity_id = None
        item.prematch_label = None
        item.prematch_confidence = None
        item.prematch_reason = "identity_conflict_multiple_hits"
        item.matching_status = "needs_review"
        item.matching_score = None
        item.matching_quality = None
        reasons["identity_source"] = "conflict"
        reasons["identity_conflict"] = True
        item.matching_reasons = reasons
        return {"state": "conflict", "identity_kind": None, "confidence": None, "reason": item.prematch_reason}

    if best:
        score = float(best.get("score") or 0.0)
        selected_kind = str(best.get("kind") or "unknown")
        selected_label = str(best.get("label") or "")
        if selected_kind == "subunternehmer" and looks_financial_institution(selected_label):
            item.entity_kind = "unknown"
            item.prematch_entity_id = None
            item.prematch_label = None
            item.prematch_confidence = None
            item.prematch_reason = "identity_implausible_subunternehmer_financial_institution"
            item.matching_status = "needs_review"
            item.matching_score = None
            item.matching_quality = None
            reasons["identity_source"] = "implausible_candidate"
            reasons["identity_conflict"] = True
            reasons["identity_selected_kind"] = selected_kind
            item.matching_reasons = reasons
            return {"state": "conflict", "identity_kind": None, "confidence": None, "reason": item.prematch_reason}
        item.entity_kind = str(best.get("kind") or "unknown")
        item.prematch_entity_id = str(best.get("entity_id") or "").strip() or None
        item.prematch_label = str(best.get("label") or "").strip() or None
        item.prematch_confidence = score
        item.prematch_reason = str(best.get("reason") or "identity_resolved")
        item.matching_status = "matched" if item.prematch_entity_id else "needs_review"
        item.matching_score = score if item.prematch_entity_id else None
        item.matching_quality = quality_from_score(item.matching_score)
        reasons["identity_source"] = str(best.get("source") or "unknown")
        reasons["identity_conflict"] = False
        reasons["identity_selected_kind"] = item.entity_kind
        item.matching_reasons = reasons
        return {"state": "resolved", "identity_kind": item.entity_kind, "confidence": score, "reason": item.prematch_reason}

    item.entity_kind = "unknown"
    item.prematch_entity_id = None
    item.prematch_label = None
    item.prematch_confidence = None
    item.prematch_reason = "identity_not_found"
    item.matching_status = "needs_review"
    item.matching_score = None
    item.matching_quality = None
    reasons["identity_source"] = "none"
    reasons["identity_conflict"] = False
    item.matching_reasons = reasons
    return {"state": "none", "identity_kind": None, "confidence": None, "reason": item.prematch_reason}


def _match_document_type_terms(
    *,
    subject: str | None,
    body_preview: str | None,
    attachment_names: list[str],
) -> tuple[str | None, list[str]]:
    blob = " ".join([subject or "", body_preview or "", " ".join(attachment_names or [])]).lower()
    term_catalog: list[tuple[str, tuple[str, ...]]] = [
        ("a1", ("a1", "bescheinigung", "zaswiadczenie", "zaświadczenie", "certificate")),
        ("first_aid_certificate", ("ersthelfer", "first aid", "pierwsza pomoc", "pierwszej pomocy")),
        ("trade_registration", ("gewerbeanmeldung", "dzialalnosc gospodarcza", "trade registration")),
        (
            "tax_certificate",
            (
                "steuerbescheinigung",
                "steuerbescheid",
                "ust-id",
                "steuer-id",
                "finanzamt",
                "urzad skarbowy",
            ),
        ),
        ("insurance", ("versicherung", "insurance", "oc polisa", "polisa")),
        ("forklift_license", ("staplerschein", "forklift", "wozek widlowy")),
        ("lift_platform_license", ("hubarbeitsbühne", "lift platform", "podest ruchomy")),
        ("welder_pass", ("schweisser", "spawacz", "welder")),
        ("contract", ("vertrag", "verträge", "contract", "rahmenvertrag")),
        ("customer_timesheet", ("customer timesheet", "timesheet customer", "kundenzeiten")),
        ("subcontractor_timesheet", ("stundenzettel", "timesheet", "godziny")),
        ("subcontractor_invoice", ("rechnung", "invoice", "faktura", "fv/")),
    ]
    best_code: str | None = None
    best_hits: list[str] = []
    for code, terms in term_catalog:
        hits = [term for term in terms if term in blob]
        if not hits:
            continue
        if len(hits) > len(best_hits):
            best_code = code
            best_hits = hits
    return best_code, best_hits


def _classify_message_fallback(subject: str | None, sender: str | None, attachment_names: list[str]) -> str:
    hay = " ".join([subject or "", sender or "", " ".join(attachment_names)]).lower()
    sender_l = (sender or "").strip().lower()
    sender_domain = sender_l.split("@")[-1] if "@" in sender_l else sender_l
    polish_mail_domains = {
        "wp.pl",
        "onet.pl",
        "interia.pl",
        "o2.pl",
        "gazeta.pl",
        "op.pl",
        "tlen.pl",
        "vp.pl",
        "wp.eu",
    }
    is_polish_sender = bool(sender_domain.endswith(".pl") or sender_domain in polish_mail_domains)
    if "a1" in hay and any(k in hay for k in ("bescheinigung", "certificate", "zaświadczenie", "zaswiadczenie")):
        return "a1"
    if any(k in hay for k in ("ersthelfer", "first aid", "pierwsza pomoc", "pierwszej pomocy")):
        return "first_aid_certificate"
    if any(k in hay for k in ("gewerbeanmeldung", "dzialalnosc gospodarcza", "trade registration")):
        return "trade_registration"
    if any(
        k in hay
        for k in (
            "steuerbescheinigung",
            "steuerbescheid",
            "bescheinigung in steuersachen",
            "umsatzsteuer-identifikationsnummer",
            "ust-id",
            "steuer-id",
            "identifikationsnummer aktiviert",
            "finanzamt",
            "urzad skarbowy",
        )
    ):
        return "tax_certificate"
    if any(k in hay for k in ("versicherung", "insurance", "oc polisa", "polisa")):
        return "insurance"
    if any(k in hay for k in ("staplerschein", "forklift", "wozek widlowy")):
        return "forklift_license"
    if any(k in hay for k in ("hubarbeitsbühne", "lift platform", "podest ruchomy")):
        return "lift_platform_license"
    if any(k in hay for k in ("schweisser", "spawacz", "welder")):
        return "welder_pass"
    if any(k in hay for k in ("vertrag", "verträge", "contract", "rahmenvertrag")):
        return "contract"
    if any(k in hay for k in ("stundenzettel", "timesheet", "hours", "godziny")):
        if any(k in hay for k in ("kunde", "customer")):
            return "customer_timesheet"
        return "subcontractor_timesheet"
    if any(k in hay for k in ("rechnung", "invoice", "faktura", "fv/")):
        if any(k in hay for k in ("subunternehmer", "su")):
            return "subcontractor_invoice"
        # Strong subcontractor hints that occur frequently in Polish invoice mails.
        if is_polish_sender or any(k in hay for k in ("faktura", "sprzedawca", "nabywca", "nip", "rachunek")):
            return "subcontractor_invoice"
        return "supplier_invoice"
    if any(k in hay for k in ("bestellung", "purchase order", "po-")):
        return "purchase_order"
    if any(k in hay for k in ("schein", "a1", "versicherung", "steuerbescheinigung")):
        return "other_proof"
    return "other"


def classify_mail_heuristic(
    subject: str | None,
    sender: str | None,
    body_preview: str | None,
    attachment_names: list[str],
) -> str:
    term_code, _term_hits = _match_document_type_terms(
        subject=subject,
        body_preview=body_preview,
        attachment_names=attachment_names,
    )
    if term_code and term_code not in {"other", "other_proof"}:
        return term_code
    return _classify_message_fallback(subject, sender, attachment_names)


def build_email_first_stage_cache(
    *,
    sender_email: str | None,
    sender_name: str | None,
    subject: str | None,
    body_preview: str | None,
    attachment_names: list[str] | None,
    recipient_hints: list[str] | None,
) -> dict[str, Any]:
    attachment_names = [str(name or "") for name in (attachment_names or []) if str(name or "").strip()]
    recipient_hints = [str(h or "").strip().lower() for h in (recipient_hints or []) if str(h or "").strip()]
    token_blob = build_matching_token_blob(
        sender_email=sender_email,
        sender_name=sender_name,
        subject=subject,
        body_preview=body_preview,
        signature_text=None,
        attachment_names=attachment_names,
        recipient_hints=recipient_hints,
    )
    term_code, term_hits = _match_document_type_terms(
        subject=subject,
        body_preview=body_preview,
        attachment_names=attachment_names,
    )
    return {
        "sender": {
            "email": str(sender_email or "").strip().lower() or None,
            "name": str(sender_name or "").strip() or None,
        },
        "recipient_hints": recipient_hints[:10],
        "doc_type_terms": {
            "code": term_code,
            "hits": term_hits[:8],
            "reason_code": "doc_type_term_match" if term_code else "doc_type_term_no_match",
        },
        "token_blob": token_blob[:4000],
    }


def document_type_codes_for_classification(db: Session) -> list[str]:
    rows = db.execute(
        select(DocumentType.code)
        .where(DocumentType.deleted_at.is_(None))
        .order_by(DocumentType.created_at.desc())
    ).scalars().all()
    out: list[str] = []
    for code in rows:
        normalized = effective_doc_type_code(str(code or "").strip())
        if normalized and normalized not in out:
            out.append(normalized)
    return out


def document_type_codes_for_email_storage(db: Session) -> list[str]:
    rows = db.execute(
        select(DocumentType.code, DocumentType.storage_data_table, DocumentType.storage_target_table)
        .where(DocumentType.deleted_at.is_(None))
        .order_by(DocumentType.created_at.desc())
    ).all()
    out: list[str] = []
    for code, storage_data_table, storage_target_table in rows:
        storage = str(storage_data_table or storage_target_table or "").strip().lower()
        if storage != "documents_email":
            continue
        normalized = effective_doc_type_code(str(code or "").strip())
        if normalized and normalized not in out:
            out.append(normalized)
    return out


def looks_out_of_office(
    *,
    subject: str | None,
    body_preview: str | None,
    sender_name: str | None = None,
) -> bool:
    blob = " ".join([subject or "", body_preview or "", sender_name or ""]).lower()
    if not blob.strip():
        return False
    tokens = (
        "abwesenheitsnotiz",
        "out of office",
        "automatic reply",
        "automatische antwort",
        "auto reply",
        "autoreply",
        "abwesend",
        "nicht im büro",
        "nicht im buero",
        "away from the office",
        "currently away",
        "delivery status notification",
        "undeliverable",
        "mail delivery subsystem",
        "nicht erreichbar",
    )
    return any(token in blob for token in tokens)


def looks_email_newsletter(*, subject: str | None, body_preview: str | None) -> bool:
    blob = " ".join([subject or "", body_preview or ""]).lower()
    if not blob.strip():
        return False
    tokens = (
        "newsletter",
        "unsubscribe",
        "abmelden",
        "mailing list",
        "no-reply@",
        "noreply@",
        "marketing@",
        "email preferences",
    )
    return any(token in blob for token in tokens)


def resolve_no_attachment_classification(
    db: Session,
    *,
    subject: str | None,
    sender_email: str | None,
    sender_name: str | None,
    body_preview: str | None,
    locked_entity_kind: str | None = None,
) -> tuple[str, str]:
    """Classify attachment-less mails using only document_types routed to documents_email."""
    allowed_codes = document_type_codes_for_email_storage(db)

    if looks_out_of_office(subject=subject, body_preview=body_preview, sender_name=sender_name):
        if "abwesenheitsnotiz" in allowed_codes:
            return "abwesenheitsnotiz", "no_attachment_ooo_heuristic"

    mapped = ENTITY_KIND_TO_EMAIL_DOC_TYPE.get(str(locked_entity_kind or "").strip())
    if mapped and mapped in allowed_codes:
        return mapped, f"no_attachment_identity:{locked_entity_kind}"

    if looks_email_newsletter(subject=subject, body_preview=body_preview):
        if "emailnewsletter" in allowed_codes:
            return "emailnewsletter", "no_attachment_newsletter_heuristic"

    llm_text = "\n".join(
        [
            f"subject: {subject or ''}",
            f"sender_email: {sender_email or ''}",
            f"sender_name: {sender_name or ''}",
            f"body: {body_preview or ''}",
        ]
    ).strip()
    type_detect = detect_document_type_with_llm(
        text=llm_text[:14000],
        filename=None,
        sender_email=sender_email,
        sender_name=sender_name,
        subject_hint=subject,
        body_hint=body_preview,
        allowed_codes=allowed_codes or ["abwesenheitsnotiz", "emailnewsletter", "emailcustomers"],
    )
    llm_code = effective_doc_type_code(type_detect.get("document_type_code"))
    llm_conf = float(type_detect.get("confidence") or 0.0)
    if llm_code and llm_code in allowed_codes and llm_conf >= 0.35:
        return llm_code, f"no_attachment_llm:{llm_conf:.2f}"

    if mapped and mapped in allowed_codes:
        return mapped, f"no_attachment_identity_fallback:{locked_entity_kind}"
    if "emailcustomers" in allowed_codes:
        return "emailcustomers", "no_attachment_fallback"
    if allowed_codes:
        return allowed_codes[0], "no_attachment_fallback_first_email_type"
    return "abwesenheitsnotiz", "no_attachment_fallback_default"


def resolve_message_classification(
    db: Session,
    *,
    subject: str | None,
    sender_email: str | None,
    sender_name: str | None,
    body_preview: str | None,
    attachment_names: list[str],
    locked_entity_kind: str | None = None,
) -> tuple[str, str]:
    if not attachment_names:
        return resolve_no_attachment_classification(
            db,
            subject=subject,
            sender_email=sender_email,
            sender_name=sender_name,
            body_preview=body_preview,
            locked_entity_kind=locked_entity_kind,
        )

    term_code, term_hits = _match_document_type_terms(
        subject=subject,
        body_preview=body_preview,
        attachment_names=attachment_names,
    )
    if term_code and term_code not in {"other", "other_proof"}:
        if term_code == "subcontractor_invoice" and locked_entity_kind == "lieferant":
            return "supplier_invoice", f"term_match_identity_override:{','.join(term_hits[:3])}"
        if term_code == "subcontractor_invoice" and locked_entity_kind == "subunternehmer":
            return "subcontractor_invoice", f"term_match_identity_lock:{','.join(term_hits[:3])}"
        return term_code, f"term_match:{','.join(term_hits[:3])}"

    invoice_terms = any(k in (f"{subject or ''} {' '.join(attachment_names)}").lower() for k in ("rechnung", "invoice", "faktura", "fv/"))
    if invoice_terms and locked_entity_kind == "subunternehmer":
        return "subcontractor_invoice", "identity_locked:subunternehmer"
    if invoice_terms and locked_entity_kind == "lieferant":
        return "supplier_invoice", "identity_locked:lieferant"

    heuristic = effective_doc_type_code(_classify_message_fallback(subject, sender_email, attachment_names))
    if heuristic not in {"other", "other_proof"}:
        return heuristic, "heuristic"

    llm_text = "\n".join(
        [
            f"subject: {subject or ''}",
            f"sender_email: {sender_email or ''}",
            f"sender_name: {sender_name or ''}",
            f"attachments: {', '.join(attachment_names)}",
            f"body: {body_preview or ''}",
        ]
    ).strip()
    allowed_codes = document_type_codes_for_classification(db)
    type_detect = detect_document_type_with_llm(
        text=llm_text[:14000],
        filename=attachment_names[0] if attachment_names else None,
        sender_email=sender_email,
        sender_name=sender_name,
        subject_hint=subject,
        body_hint=body_preview,
        allowed_codes=allowed_codes,
    )
    llm_code = effective_doc_type_code(type_detect.get("document_type_code"))
    llm_conf = float(type_detect.get("confidence") or 0.0)
    if llm_code and llm_code not in {"other"} and llm_conf >= 0.35:
        return llm_code, f"llm:{llm_conf:.2f}"

    # Avoid falling back to pure "other" for attachment mails.
    return ("other_proof" if heuristic == "other" else heuristic), "fallback"


def invoice_priority_hint(subject: str | None, sender: str | None) -> int:
    hay = " ".join([subject or "", sender or ""]).lower()
    score = 0
    if any(token in hay for token in ("rechnung", "invoice", "faktura", "vat", "ust")):
        score += 5
    if ".pl" in hay:
        score += 2
    return score


def entity_from_classification(classification: str) -> str:
    if classification in {"subcontractor_timesheet", "subcontractor_invoice"}:
        return "subunternehmer"
    if classification == "supplier_invoice":
        # Do not pre-bias to supplier; require an explicit entity hit.
        return "unknown"
    if classification in {"customer_timesheet", "purchase_order"}:
        return "kunde"
    if classification == "contract":
        return "kunde"
    return "unknown"


def quality_from_score(score: float | None) -> str | None:
    if score is None:
        return None
    if score >= 0.85:
        return "green"
    if score >= 0.55:
        return "yellow"
    return "red"


def recompute_item_matching(db: Session, item: MailStageItem) -> None:
    from app.services.email_stage import _has_manual_override, list_stage_attachments

    if _has_manual_override(item):
        # Respect explicit user selection from Stage table edits.
        return
    attachments = list_stage_attachments(db, item.id)
    email_first_cache = build_email_first_stage_cache(
        sender_email=item.sender_email,
        sender_name=item.sender_name,
        subject=item.subject,
        body_preview=item.body_preview,
        attachment_names=[str(a.attachment_name or "") for a in attachments],
        recipient_hints=extract_recipient_hints(item.body_preview),
    )
    confidence = 0.0
    reasons: list[str] = []
    priority_hits: list[str] = []

    # Priority 1: exact document/hash match.
    hash_matches = sum(1 for a in attachments if a.existing_document_id)
    if hash_matches:
        confidence = max(confidence, 0.99)
        reasons.append("p1_exact_file_hash_match")
        priority_hits.append("document_hash")

    # Priority 2: OCR/feature-based document class.
    feature_classes = [a.extracted_classification for a in attachments if a.extracted_classification]
    attachment_class_sources = [
        str(dict(a.extracted_features or {}).get("classification_source") or "").strip()
        for a in attachments
        if str(dict(a.extracted_features or {}).get("classification_source") or "").strip()
    ]
    finalize_complete_hits = sum(
        1
        for a in attachments
        if bool(dict(dict(a.extracted_features or {}).get("invoice_preview_cached") or {}).get("finalize_contract_complete"))
    )
    learning_drift_hits = sum(
        1
        for a in attachments
        if "learning_drift_detected" in list(dict(a.extracted_features or {}).get("analysis_flags") or [])
    )
    class_conflict = False
    class_conflict_detail: dict[str, int] = {}
    if feature_classes:
        normalized_classes = [effective_doc_type_code(value) for value in feature_classes if effective_doc_type_code(value)]
        class_counter = Counter(normalized_classes)
        top_classes = class_counter.most_common(2)
        if len(top_classes) > 1:
            class_conflict = top_classes[0][1] == top_classes[1][1] or top_classes[1][1] > 0
        if top_classes:
            normalized_best_class = top_classes[0][0]
            current_code = effective_doc_type_code(item.classification_type)
            if class_conflict:
                class_conflict_detail = {str(code): int(count) for code, count in class_counter.items()}
                confidence = max(confidence, 0.6)
                reasons.append("p2_ocr_doc_classification_conflict")
                priority_hits.append("ocr_doc_classification_conflict")
            else:
                if current_code in {"other", "other_proof", "subcontractor_invoice", "supplier_invoice"}:
                    item.classification_type = normalized_best_class
                confidence = max(confidence, 0.9)
                reasons.append(f"p2_ocr_doc_classification:{normalized_best_class}")
                priority_hits.append("ocr_doc_classification")
    if finalize_complete_hits > 0:
        confidence = max(confidence, 0.88)
        reasons.append(f"p2b_finalize_contract_complete:{finalize_complete_hits}")
        priority_hits.append("finalize_contract")
    if learning_drift_hits > 0:
        confidence = max(confidence, 0.5)
        reasons.append(f"p2d_learning_drift_detected:{learning_drift_hits}")
        priority_hits.append("learning_drift")

    # Priority 3: deterministic identity-first matching.
    identity_result = apply_identity_first_resolution(
        db,
        item=item,
        sender_email=item.sender_email,
        sender_name=item.sender_name,
        subject=item.subject,
        body_preview=item.body_preview,
        signature_text=item.signature_text,
        attachment_names=[str(a.attachment_name or "") for a in attachments],
        recipient_hints=extract_recipient_hints(item.body_preview),
    )
    if identity_result.get("state") == "resolved":
        confidence = max(confidence, float(identity_result.get("confidence") or 0.0))
        reasons.append(str(identity_result.get("reason") or "identity_resolved"))
        priority_hits.append("entity_signal")
    elif identity_result.get("state") == "conflict":
        confidence = max(confidence, 0.45)
        reasons.append("identity_conflict_multiple_hits")
        priority_hits.append("entity_conflict")
    else:
        reasons.append("identity_not_found")
    # Hard identity-first lock for invoice subtype if entity kind is resolved.
    if identity_result.get("state") == "resolved" and identity_result.get("identity_kind") in {"subunternehmer", "lieferant"}:
        current_code = effective_doc_type_code(item.classification_type)
        if current_code in INVOICE_CLASSIFICATIONS:
            item.classification_type = (
                "subcontractor_invoice"
                if identity_result.get("identity_kind") == "subunternehmer"
                else "supplier_invoice"
            )
            reasons.append(f"p2c_invoice_identity_lock:{identity_result.get('identity_kind')}")

    item.matching_score = round(min(max(confidence, 0.0), 0.99), 3)
    item.matching_quality = quality_from_score(item.matching_score)
    merged_reasons = dict(item.matching_reasons or {})
    merged_reasons.update(
        {
        "priority_order": ["document_hash", "ocr_doc_classification", "finalize_contract", "entity_signal"],
        "priority_hits": priority_hits,
        "hash_match_count": hash_matches,
        "finalize_contract_hits": finalize_complete_hits,
        "learning_drift_hits": learning_drift_hits,
        "reasons": reasons,
        }
    )
    merged_reasons["email_first_cache"] = email_first_cache
    merged_reasons["classification_source"] = (
        attachment_class_sources[0]
        if attachment_class_sources
        else ("ocr_attachment" if feature_classes else ("heuristic_or_llm" if item.classification_type else "unknown"))
    )
    merged_reasons["classification_sources"] = (
        sorted(set(attachment_class_sources))
        if attachment_class_sources
        else [("heuristic_or_llm" if item.classification_type else "unknown")]
    )
    merged_reasons["attachment_class_conflict"] = class_conflict
    if class_conflict_detail:
        merged_reasons["attachment_class_distribution"] = class_conflict_detail
    item.matching_reasons = merged_reasons

    identity_resolved = identity_result.get("state") == "resolved"
    if item.prematch_entity_id and (
        item.matching_score >= 0.85
        or (identity_resolved and finalize_complete_hits > 0)
        or (identity_resolved and hash_matches > 0)
    ):
        item.matching_status = "matched"
        if learning_drift_hits > 0:
            item.matching_status = "needs_review"
    elif identity_result.get("state") == "conflict" or class_conflict:
        item.matching_status = "needs_review"
    elif item.matching_score >= 0.55:
        item.matching_status = "needs_review"
    else:
        item.matching_status = "unmatched"


def evaluate_mail(ctx: MailContext, db: Session, item: MailStageItem) -> MailDecision:
    apply_identity_first_resolution(
        db,
        item=item,
        sender_email=ctx.sender_email,
        sender_name=ctx.sender_name,
        subject=ctx.subject,
        body_preview=ctx.body_preview,
        signature_text=ctx.signature_text,
        attachment_names=list(ctx.attachment_names or []),
        recipient_hints=extract_recipient_hints(ctx.body_preview),
    )
    return MailDecision(
        classification_type=item.classification_type,
        classification_reason=None,
        entity_kind=item.entity_kind,
        prematch_entity_id=item.prematch_entity_id,
        prematch_label=item.prematch_label,
        prematch_confidence=item.prematch_confidence,
        prematch_reason=item.prematch_reason,
        matching_status=item.matching_status,
        matching_score=item.matching_score,
        matching_quality=item.matching_quality,
        matching_reasons=dict(item.matching_reasons or {}),
    )
