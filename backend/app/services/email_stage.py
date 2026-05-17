"""Stage-1 mailbox ingestion, classification and prematching."""
from __future__ import annotations

import hashlib
import json
import logging
import re
import shutil
import threading
import time
import unicodedata
from decimal import Decimal, InvalidOperation
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import UUID

import requests
from sqlalchemy import and_, bindparam, delete, func, or_, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models.contractor import Contractor
from app.models.customer import Customer
from app.models.customer_contact import CustomerContact
from app.models.document import Document, DocumentType
from app.models.documents_email import (
    DocumentsEmail,
    DocumentsEmailAttachment,
    DocumentsEmailFolder,
    DocumentsEmailMatch,
    DocumentsEmailThread,
)
from app.models.mail_stage import (
    MailStageActionEvent,
    MailStageAttachment,
    MailStageItem,
    MailStageMailboxState,
    MailStageRun,
)
from app.models.mail_storage import MailStorage, MailStorageAttachment
from app.models.mandant import Mandant
from app.models.mandant_contact import MandantContact
from app.models.subcontractor_invoice_entry import SubcontractorInvoiceEntry
from app.models.supplier import Supplier
from app.models._base import DocumentSource, DocumentStatus, OwnerKind, ReviewStatus
from app.services.graph_mail import GraphMailClient
from app.services.text_extraction import (
    detect_document_type_with_llm,
    extract_text_from_pdf_bytes,
    translate_to_german,
    vision_ocr_and_extract,
)
from app.services import document_invoices
from app.services.document_import import REQUIRED_CODES as SHAREPOINT_REQUIRED_DOC_CODES
from app.services.invoice_policy_engine import (
    evaluate_policy,
    load_learning_proposal,
)
from app.schemas.invoice_policy import InvoiceInputContext, InvoiceProposalSet

settings = get_settings()
logger = logging.getLogger(__name__)

ENTITY_KINDS = {"subunternehmer", "kunde", "mandant", "lieferant", "unknown"}
MATCHING_STATUSES = {"matched", "unmatched", "needs_review"}
RUN_STATUSES = {"queued", "running", "paused", "done", "failed", "cancelled"}
RUN_STALE_AFTER_SECONDS_DEFAULT = 90
ACTION_TYPES = {
    "link_entity",
    "create_subunternehmer",
    "create_kunde",
    "create_mandant",
    "create_lieferant",
    "create_kundenkontakt",
    "create_eingangsrechnung",
    "mark_mahnung",
    "mark_schein_processed",
    "upsert_document_metadata",
}

READY_CLASSIFICATIONS = {
    "subcontractor_timesheet",
    "customer_timesheet",
    "subcontractor_invoice",
    "supplier_invoice",
    "purchase_order",
    "contract",
    "a1",
    "first_aid_certificate",
    "trade_registration",
    "forklift_license",
    "welder_pass",
    "lift_platform_license",
    "insurance",
    "tax_certificate",
    "other_proof",
}

INVOICE_CLASSIFICATIONS = {
    "subcontractor_invoice",
    "supplier_invoice",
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

STORAGE_CONCEPT_GREEN = set(SHAREPOINT_REQUIRED_DOC_CODES + ["a1", "tax_certificate"])
STORAGE_CONCEPT_YELLOW = {
    "subcontractor_invoice",
    "supplier_invoice",
    "subcontractor_timesheet",
    "customer_timesheet",
    "purchase_order",
    "contract",
}

MATCHING_CHECK_KEYS = [
    "p1_exact_file_hash_match",
    "p2_ocr_doc_classification",
    "p3_sender_email_matches_subunternehmer",
    "p3_sender_email_matches_lieferant",
    "p3_token_match_supplier",
    "p3_token_match_subunternehmer",
    "p3_token_match_kunde",
    "p3_token_match_kundenkontakt",
]

LIVE_CHECK_TITLES = {
    "stage_lookup": "Stage-Abgleich",
    "attachment_fetch": "Anhang laden",
    "ocr": "OCR",
    "ocr_enrichment": "OCR-Enrichment",
    "doc_classification": "Dokument-Klassifizierung",
    "entity_match": "Entitäts-Matching",
    "persist": "Persistenz",
}
LIVE_CHECK_ORDER = [
    "stage_lookup",
    "attachment_fetch",
    "ocr",
    "ocr_enrichment",
    "doc_classification",
    "entity_match",
    "persist",
]
_RUN_LIVE_LOG: dict[str, dict[str, Any]] = {}
_RUN_LIVE_LOCK = threading.RLock()


def _has_manual_override(item: MailStageItem) -> bool:
    reasons = item.matching_reasons
    return isinstance(reasons, dict) and bool(reasons.get("manual_override"))


def _set_manual_override(item: MailStageItem) -> None:
    reasons = dict(item.matching_reasons or {})
    reasons["manual_override"] = True
    reasons["manual_override_at"] = datetime.now(UTC).isoformat()
    item.matching_reasons = reasons


def _normalize(value: str | None) -> str:
    if not value:
        return ""
    s = unicodedata.normalize("NFKD", value.strip().lower())
    s = "".join(ch for ch in s if not unicodedata.combining(ch))
    return re.sub(r"[^a-z0-9]+", "", s)


def _parse_dt(value: str | None) -> datetime | None:
    text = (value or "").strip()
    if not text:
        return None
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00"))
    except Exception:
        return None


def _derive_thread_key(*, conversation_id: str | None, internet_message_id: str | None, message_id: str) -> str:
    if conversation_id and str(conversation_id).strip():
        return str(conversation_id).strip()
    if internet_message_id and str(internet_message_id).strip():
        return str(internet_message_id).strip()
    return str(message_id).strip()


def _effective_doc_type_code(classification_type: str | None) -> str:
    raw = (classification_type or "").strip()
    if not raw:
        return "other"
    return CLASSIFICATION_TO_DOC_TYPE.get(raw, raw)


def _is_invoice_classification(classification_type: str | None) -> bool:
    return _effective_doc_type_code(classification_type) in INVOICE_CLASSIFICATIONS


def _storage_concept_status(doc_type_code: str | None) -> tuple[str, str]:
    code = (doc_type_code or "").strip()
    if not code:
        return "red", "kein Speicherkonzept"
    if code in STORAGE_CONCEPT_GREEN:
        return "green", "Speicherkonzept vorhanden"
    if code in STORAGE_CONCEPT_YELLOW:
        return "yellow", "Speicherkonzept im Aufbau"
    return "red", "kein Speicherkonzept"


def _classification_aliases(doc_type_code: str) -> set[str]:
    aliases = {doc_type_code}
    for legacy_key, mapped in CLASSIFICATION_TO_DOC_TYPE.items():
        if mapped == doc_type_code:
            aliases.add(legacy_key)
    return aliases


def _split_person_name(value: str | None) -> tuple[str | None, str | None]:
    text = (value or "").strip()
    if not text:
        return None, None
    parts = [p for p in re.split(r"\s+", text) if p]
    if len(parts) == 1:
        return parts[0], None
    return parts[-1], " ".join(parts[:-1])


def _proper_case_words(value: str | None) -> str | None:
    text = str(value or "").strip()
    if not text:
        return None
    parts = re.split(r"(\s+|[-/])", text)
    out: list[str] = []
    for part in parts:
        if not part:
            continue
        if re.fullmatch(r"\s+|[-/]", part):
            out.append(part)
            continue
        if part.isupper() or part.islower():
            out.append(part[:1].upper() + part[1:].lower() if len(part) > 1 else part.upper())
        else:
            out.append(part[:1].upper() + part[1:])
    return "".join(out)


def _sanitize_company_candidate(value: str | None) -> str | None:
    text = str(value or "").strip()
    if not text:
        return None
    text = text.replace("**", " ")
    text = re.sub(r"[\r\n\t]+", " ", text)
    text = re.sub(r"\s{2,}", " ", text).strip(" -:;,.")
    if not text:
        return None
    low = text.lower()
    if any(
        token in low
        for token in (
            "rechnungsnummer",
            "invoice no",
            "kwota",
            "warto",
            "summe",
            "razem",
            "seite ",
            "ist verpflichtet",
            "mehrwertsteuer",
            "finanzamt",
            "gesetzliche",
            "abzuführen",
            "odprowadzenia",
            "zahlungsart",
            "zahlungsbedingungen",
            "zahlungskonditionen",
            "zahlbar",
            "überweisung",
            "ueberweisung",
            "iban",
            "swift",
            "bic",
            "gemäß",
            "gemaess",
            "ustg",
            "13b",
            "reverse charge",
            "steuerschuldnerschaft",
        )
    ):
        return None
    if re.search(r"(€|eur|pln|zł|zl)\b", low):
        return None
    digit_count = sum(ch.isdigit() for ch in text)
    if digit_count > 0 and (digit_count / max(1, len(text))) > 0.25:
        return None
    return text[:255]


def _has_reverse_charge_hint(text: str | None) -> bool:
    low = str(text or "").lower()
    return bool(
        re.search(
            r"(§?\s*13\s*b|13b\s*ustg|reverse\s*charge|steuerschuldnerschaft|empfaenger\s+schuldet|recipient\s+liable)",
            low,
            flags=re.I,
        )
    )


def _normalize_invoice_prefill_strings(prefill: dict[str, Any]) -> dict[str, Any]:
    title_case_fields = {
        "sender_name",
        "sender_firstname",
        "sender_company",
        "sender_street",
        "sender_city",
        "sender_country",
        "recipient_name",
        "recipient_firstname",
        "recipient_company",
        "recipient_street",
        "recipient_city",
        "recipient_country",
    }
    out = dict(prefill or {})
    for key in title_case_fields:
        out[key] = _proper_case_words(out.get(key))
    out["sender_company"] = _sanitize_company_candidate(out.get("sender_company"))
    out["recipient_company"] = _sanitize_company_candidate(out.get("recipient_company"))
    if _sanitize_company_candidate(out.get("recipient_name")) is None and _has_reverse_charge_hint(out.get("recipient_name")):
        out["recipient_name"] = None
    if out.get("sender_email"):
        out["sender_email"] = str(out["sender_email"]).strip().lower()
    return out


def _extract_contact_fields_from_text(text: str | None, fallback_email: str | None = None) -> dict[str, Any]:
    blob = (text or "").strip()
    if not blob:
        return {"sender_email": fallback_email}
    email_match = re.search(r"[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}", blob, flags=re.I)
    plz_city_match = re.search(r"\b(\d{4,5})\s+([A-Za-zÄÖÜäöüß\-\s]{2,})", blob)
    street_match = re.search(r"([A-Za-zÄÖÜäöüß\-\s]{3,})\s+(\d+[a-zA-Z]?)", blob)
    company_line = None
    company_line_pattern = re.compile(
        r"(sp\.?\s*z\.?\s*o\.?\s*o\.?|gmbh|ug|ag|kg|ohg|e\.k\.|s\.?a\.?|s\.?r\.?l\.?|services?|technik|fotografie|budownictwo|firma)",
        flags=re.I,
    )
    for line in [ln.strip() for ln in re.split(r"[\r\n]+", blob) if ln.strip()]:
        if len(line) > 140:
            continue
        if re.search(r"(€|eur|pln|zł|zl)\b", line, flags=re.I):
            continue
        if re.search(r"(rechnungsnummer|invoice|faktura|kwota|wartość|wartosc|summe|razem)", line, flags=re.I):
            continue
        if company_line_pattern.search(line):
            company_line = line
            break
    return {
        "sender_email": (email_match.group(0).strip() if email_match else fallback_email),
        "sender_street": (street_match.group(1).strip() if street_match else None),
        "sender_hausnr": (street_match.group(2).strip() if street_match else None),
        "sender_plz": (plz_city_match.group(1).strip() if plz_city_match else None),
        "sender_city": (plz_city_match.group(2).strip() if plz_city_match else None),
        "sender_company": _sanitize_company_candidate(company_line),
    }


INVOICE_PREFILL_FIELDS = [
    "sender_name",
    "sender_firstname",
    "sender_company",
    "sender_street",
    "sender_hausnr",
    "sender_plz",
    "sender_city",
    "sender_country",
    "sender_email",
    "recipient_name",
    "recipient_firstname",
    "recipient_company",
    "recipient_street",
    "recipient_hausnr",
    "recipient_city",
    "recipient_plz",
    "recipient_country",
    "invoice_nr",
    "value_euro",
    "value_net_euro",
    "value_vat_euro",
    "value_gross_euro",
    "tax_exchange",
]

DOCUMENT_PREFILL_FIELDS = [
    "document_number",
    "issuer_name",
    "issue_date",
    "valid_from",
    "valid_until",
    "notes",
]

DOC_TYPE_EXTRACTION_PROMPTS: dict[str, str] = {
    "invoice": (
        "Extrahiere Rechnungsfelder als JSON. Keys: "
        "sender_name,sender_firstname,sender_company,sender_street,sender_hausnr,sender_plz,sender_city,sender_country,sender_email,"
        "recipient_name,recipient_firstname,recipient_company,recipient_street,recipient_hausnr,recipient_city,recipient_plz,recipient_country,"
        "invoice_nr,value_euro,value_net_euro,value_vat_euro,value_gross_euro,tax_exchange,tax_id,confidence_map,missing_required,validation_flags. "
        "Pflicht: Sprache erkennen, Rechnungsnummer und Steuernummer (NIP/USt-IdNr) priorisiert extrahieren. "
        "WICHTIG Betraege: value_euro/value_gross_euro ist IMMER der EUR-Gesamtbetrag (Brutto/Total/Amount Due). "
        "PLN-Betraege duerfen NICHT als value_euro/value_gross_euro ausgegeben werden. "
        "Wenn EUR und PLN gleichzeitig vorhanden sind, den EUR-Betrag fuer value_euro/value_gross_euro nehmen und PLN ignorieren. "
        "value_net_euro = Netto, value_vat_euro = USt/MwSt/VAT-Betrag. "
        "Wenn brutto/netto/ust nicht eindeutig, dann die unsicheren Felder auf null setzen. "
        "tax_exchange auf true setzen, wenn keine USt ausgewiesen ist oder Reverse-Charge/Steuerschuldnerschaft beim Empfaenger gilt, sonst false. "
        "sender_company und recipient_company duerfen KEINE Zahlungsbedingungen, Steuerhinweise oder Fliesstext enthalten "
        "(z.B. Zahlungsart, Zahlungsbedingungen, Ueberweisung, 'Ist verpflichtet ...'). "
        "Wenn kein klarer Firmenname vorhanden ist, sender_company/recipient_company auf null setzen. "
        "recipient_name ist NUR der Nachname einer Person, recipient_firstname ist der Vorname. "
        "Keine Firmennamen oder Steuertexte in recipient_name. "
        "Wenn §13b UStG / Reverse-Charge / Steuerschuldnerschaft erkannt wird: tax_exchange=true, "
        "value_vat_euro=0.00 und value_vat_percent=0.00. "
        "Erkenne europaeische Zahlen korrekt: Punkt oder Leerzeichen als Tausendertrenner, Komma als Dezimaltrenner. "
        "Beispiele: '6.289,00' => 6289.00, '1 234,56' => 1234.56, '289,00' => 289.00. "
        "Alle Betragsfelder immer als Zahl mit Punkt-Dezimaltrennzeichen und genau 2 Nachkommastellen liefern (z.B. 6289.00), sonst null. "
        "Wenn unsicher: null statt raten."
    ),
    "tax_certificate": (
        "Extrahiere Steuerbescheinigungsdaten als JSON. Keys: "
        "document_number,issuer_name,issue_date,valid_from,valid_until,tax_id,subject_name,subject_company,"
        "confidence_map,missing_required,validation_flags. "
        "Pflicht: tax_id und valid_until so praezise wie moeglich."
    ),
    "other_proof": (
        "Extrahiere Schein/Bescheinigungsdaten als JSON. Keys: "
        "document_number,issuer_name,issue_date,valid_from,valid_until,subject_name,subject_company,"
        "confidence_map,missing_required,validation_flags."
    ),
}

REQUIRED_FIELDS_BY_DOC_TYPE: dict[str, list[str]] = {
    "subcontractor_invoice": ["invoice_nr", "tax_id", "sender_country"],
    "supplier_invoice": ["invoice_nr", "tax_id", "sender_country"],
    "tax_certificate": ["tax_id", "valid_until", "issuer_name"],
}


def _normalize_document_meta(payload: dict[str, Any] | None) -> dict[str, Any]:
    data = dict(payload or {})
    out: dict[str, Any] = {}
    for key in DOCUMENT_PREFILL_FIELDS:
        value = data.get(key)
        if value is None:
            out[key] = None
            continue
        text_value = str(value).strip()
        out[key] = text_value or None
    return out


def _coerce_date(value: Any) -> date | None:
    text_value = str(value or "").strip()
    if not text_value:
        return None
    for fmt in ("%Y-%m-%d", "%d.%m.%Y", "%d/%m/%Y"):
        try:
            return datetime.strptime(text_value, fmt).date()
        except Exception:
            continue
    try:
        return date.fromisoformat(text_value)
    except Exception:
        return None


def _doc_prompt_group(doc_type_code: str | None) -> str:
    code = str(doc_type_code or "").strip()
    if code in INVOICE_CLASSIFICATIONS:
        return "invoice"
    if code == "tax_certificate":
        return "tax_certificate"
    return "other_proof"


def _validate_extracted_fields(*, doc_type_code: str | None, fields: dict[str, Any]) -> tuple[list[str], list[str]]:
    required = REQUIRED_FIELDS_BY_DOC_TYPE.get(str(doc_type_code or "").strip(), [])
    missing = [key for key in required if not str(fields.get(key) or "").strip()]
    flags: list[str] = []
    tax_id = str(fields.get("tax_id") or "").strip()
    if tax_id and not re.search(r"[A-Z]{0,2}\s*\d{8,14}", tax_id, flags=re.I):
        flags.append("tax_id_format_suspicious")
    invoice_nr = str(fields.get("invoice_nr") or "").strip()
    if invoice_nr and len(invoice_nr) < 3:
        flags.append("invoice_nr_too_short")
    return missing, flags


def _llm_extract_by_doc_type(
    *,
    text: str,
    attachment_name: str | None,
    doc_type_code: str | None,
    context: dict[str, Any] | None = None,
) -> dict[str, Any]:
    blob = _clean_invoice_text(text)
    if not blob or not settings.openai_api_key:
        return {"fields": {}, "confidence": {}, "missing_required": [], "validation_flags": [], "raw": None}
    group = _doc_prompt_group(doc_type_code)
    prompt = DOC_TYPE_EXTRACTION_PROMPTS.get(group) or DOC_TYPE_EXTRACTION_PROMPTS["other_proof"]
    context_json = json.dumps(context or {}, ensure_ascii=False)[:2000]
    try:
        resp = requests.post(
            "https://api.openai.com/v1/chat/completions",
            headers={
                "Authorization": f"Bearer {settings.openai_api_key}",
                "Content-Type": "application/json",
            },
            json={
                "model": settings.openai_model,
                "temperature": 0,
                "response_format": {"type": "json_object"},
                "messages": [
                    {"role": "system", "content": "Du bist ein praeziser Belegdaten-Extraktor mit striktem JSON-Output."},
                    {
                        "role": "user",
                        "content": (
                            f"Datei: {attachment_name or 'unknown'}\n"
                            f"Dokumenttyp: {doc_type_code or 'unknown'}\n"
                            f"Kontext: {context_json}\n"
                            f"{prompt}\n\nText:\n{blob[:12000]}"
                        ),
                    },
                ],
            },
            timeout=90,
        )
        if resp.status_code >= 400:
            return {"fields": {}, "confidence": {}, "missing_required": [], "validation_flags": [], "raw": {"error": f"openai_{resp.status_code}"}}
        parsed = json.loads(resp.json()["choices"][0]["message"]["content"])
    except Exception as exc:  # noqa: BLE001
        return {"fields": {}, "confidence": {}, "missing_required": [], "validation_flags": [], "raw": {"error": str(exc)[:200]}}

    fields = {str(k): v for k, v in (parsed.items() if isinstance(parsed, dict) else []) if k not in {"confidence_map", "missing_required", "validation_flags"}}
    confidence_raw = parsed.get("confidence_map") if isinstance(parsed, dict) else {}
    confidence: dict[str, float] = {}
    if isinstance(confidence_raw, dict):
        for key, value in confidence_raw.items():
            try:
                confidence[str(key)] = max(0.0, min(1.0, float(value)))
            except Exception:
                confidence[str(key)] = 0.0
    missing, extra_flags = _validate_extracted_fields(doc_type_code=doc_type_code, fields=fields)
    missing_required = list(parsed.get("missing_required") or []) if isinstance(parsed, dict) else []
    validation_flags = list(parsed.get("validation_flags") or []) if isinstance(parsed, dict) else []
    for key in missing:
        if key not in missing_required:
            missing_required.append(key)
    for flag in extra_flags:
        if flag not in validation_flags:
            validation_flags.append(flag)
    return {
        "fields": fields,
        "confidence": confidence,
        "missing_required": missing_required,
        "validation_flags": validation_flags,
        "raw": parsed,
    }


def build_attachment_document_preview(item: MailStageItem, attachment: MailStageAttachment) -> dict[str, Any]:
    del item
    features = dict(attachment.extracted_features or {})
    manual = dict(features.get("document_meta_manual") or {})
    typed_extract = features.get("typed_extraction") if isinstance(features.get("typed_extraction"), dict) else {}
    typed_fields = typed_extract.get("fields") if isinstance(typed_extract, dict) else {}
    prefill = {
        "document_number": manual.get("document_number") or (typed_fields.get("document_number") if isinstance(typed_fields, dict) else None) or features.get("document_number"),
        "issuer_name": manual.get("issuer_name") or (typed_fields.get("issuer_name") if isinstance(typed_fields, dict) else None) or features.get("issuer_name"),
        "issue_date": manual.get("issue_date") or (typed_fields.get("issue_date") if isinstance(typed_fields, dict) else None) or features.get("issue_date"),
        "valid_from": manual.get("valid_from") or (typed_fields.get("valid_from") if isinstance(typed_fields, dict) else None) or features.get("valid_from"),
        "valid_until": manual.get("valid_until") or (typed_fields.get("valid_until") if isinstance(typed_fields, dict) else None) or features.get("valid_until") or features.get("expiry_date"),
        "notes": manual.get("notes"),
    }
    normalized = _normalize_document_meta(prefill)
    fillable_fields = [key for key in DOCUMENT_PREFILL_FIELDS if str(normalized.get(key) or "").strip()]
    return {
        "prefill": normalized,
        "fillable_fields": fillable_fields,
        "fillable_count": len(fillable_fields),
        "fillable_total": len(DOCUMENT_PREFILL_FIELDS),
        "language_detected": features.get("language_detected"),
        "doc_type_confidence": features.get("doc_type_confidence"),
        "required_missing": list(typed_extract.get("missing_required") or features.get("required_missing") or []),
        "validation_flags": list(typed_extract.get("validation_flags") or features.get("validation_flags") or []),
    }


def _llm_invoice_second_pass(text: str, attachment_name: str | None = None) -> dict[str, Any]:
    out = _llm_extract_by_doc_type(
        text=text,
        attachment_name=attachment_name,
        doc_type_code="subcontractor_invoice",
    )
    fields = dict(out.get("fields") or {})
    normalized: dict[str, Any] = {}
    confidence = dict(out.get("confidence") or {})
    for key in INVOICE_PREFILL_FIELDS + ["tax_id"]:
        value = fields.get(key)
        if value in ("", "null"):
            value = None
        if key in {"value_euro", "value_net_euro", "value_vat_euro", "value_gross_euro"}:
            value = _normalize_value_euro(value)
        if key == "tax_exchange" and value is not None:
            value = bool(value)
        normalized[key] = value
        if key not in confidence:
            confidence[key] = 0.0
    return {
        "fields": normalized,
        "confidence": confidence,
        "missing_required": out.get("missing_required") or [],
        "validation_flags": out.get("validation_flags") or [],
        "raw": out.get("raw"),
    }


def _parse_euro_decimal(value: Any) -> Decimal | None:
    text = str(value or "").strip()
    if not text:
        return None
    cleaned = text.replace("\u00a0", " ")
    cleaned = re.sub(r"(?i)\b(eur|euro|pln|zl|zł)\b", "", cleaned)
    cleaned = cleaned.replace("€", "").replace("'", "").replace(" ", "")
    cleaned = re.sub(r"[^0-9,.\-]", "", cleaned)
    if not cleaned:
        return None

    # Handle mixed separators (e.g. 6.289,00 or 6,289.00)
    if "," in cleaned and "." in cleaned:
        last_comma = cleaned.rfind(",")
        last_dot = cleaned.rfind(".")
        if last_comma > last_dot:
            cleaned = cleaned.replace(".", "").replace(",", ".")
        else:
            cleaned = cleaned.replace(",", "")
    else:
        # Single separator: treat comma as decimal separator.
        cleaned = cleaned.replace(",", ".")

    try:
        return Decimal(cleaned)
    except InvalidOperation:
        return None


def _normalize_value_euro(value: Any) -> str | None:
    dec = _parse_euro_decimal(value)
    if dec is None:
        return None
    return f"{dec.quantize(Decimal('0.01'))}"


def _has_prefill_value(value: Any) -> bool:
    if isinstance(value, bool):
        return True
    if value is None:
        return False
    return str(value).strip() != ""


def _currency_hint_from_context(ctx: str) -> str | None:
    low = str(ctx or "").lower()
    if re.search(r"(€|\beur\b)", low):
        return "eur"
    if re.search(r"(\bpln\b|zł|\bzl\b)", low):
        return "pln"
    return None


def _currency_hint_around_amount(blob: str, start: int, end: int) -> str | None:
    window_start = max(0, start - 12)
    window_end = min(len(blob), end + 12)
    window = blob[window_start:window_end].lower()
    hits: list[tuple[int, str]] = []
    for match in re.finditer(r"(€|\beur\b|\bpln\b|zł|\bzl\b)", window):
        token = match.group(0)
        absolute_start = window_start + match.start()
        distance = min(abs(absolute_start - start), abs(absolute_start - end))
        if token in {"€", "eur"}:
            hits.append((distance, "eur"))
        else:
            hits.append((distance, "pln"))
    if not hits:
        return None
    hits.sort(key=lambda row: row[0])
    return hits[0][1]


def _extract_best_invoice_amount(text: str | None) -> str | None:
    blob = _clean_invoice_text(text)
    if not blob:
        return None

    # Capture common monetary formats (EU/US separators, optional currency suffix).
    amount_pattern = re.compile(r"(?<!\d)(\d{1,3}(?:[.\s']\d{3})*[.,]\d{2}|\d+[.,]\d{2})(?!\d)")
    keyword_total = (
        "brutto",
        "gesamt",
        "summe",
        "zu zahlen",
        "zahlbetrag",
        "amount due",
        "total due",
        "grand total",
        "kwota do zaplaty",
        "do zaplaty",
        "naleznosc",
        "wartosc brutto",
    )
    keyword_non_total = ("netto", "vat", "mwst", "tax", "podatek")

    candidates: list[tuple[int, Decimal, str, str | None]] = []
    for m in amount_pattern.finditer(blob):
        raw = m.group(1)
        dec = _parse_euro_decimal(raw)
        if dec is None:
            continue
        ctx = blob[max(0, m.start() - 40) : min(len(blob), m.end() + 40)].lower()
        currency_hint = _currency_hint_around_amount(blob, m.start(), m.end()) or _currency_hint_from_context(ctx)
        score = 0
        if any(k in ctx for k in keyword_total):
            score += 50
        if any(k in ctx for k in keyword_non_total):
            score -= 15
        if currency_hint == "eur":
            score += 40
        elif currency_hint == "pln":
            score -= 50
        # Prefer larger amounts when context is ambiguous.
        score += int(min(dec, Decimal("1000000")) / Decimal("1000"))
        candidates.append((score, dec, raw, currency_hint))

    if not candidates:
        return None

    candidates.sort(key=lambda row: (row[0], row[1], 1 if row[3] == "eur" else 0), reverse=True)
    best = candidates[0][1]
    return f"{best.quantize(Decimal('0.01'))}"


def _extract_invoice_amount_breakdown(text: str | None) -> dict[str, Any]:
    blob = _clean_invoice_text(text)
    if not blob:
        return {
            "gross": None,
            "net": None,
            "vat": None,
            "tax_exchange": True,
        }

    amount_pattern = re.compile(r"(?<!\d)(\d{1,3}(?:[.\s']\d{3})*[.,]\d{2}|\d+[.,]\d{2})(?!\d)")
    rows: list[tuple[Decimal, str, str | None]] = []
    for m in amount_pattern.finditer(blob):
        val = _parse_euro_decimal(m.group(1))
        if val is None:
            continue
        ctx = blob[max(0, m.start() - 45) : min(len(blob), m.end() + 45)].lower()
        hint = _currency_hint_around_amount(blob, m.start(), m.end()) or _currency_hint_from_context(ctx)
        rows.append((val, ctx, hint))

    gross: Decimal | None = None
    net: Decimal | None = None
    vat: Decimal | None = None
    vat_percent: Decimal | None = None
    has_reverse_charge = _has_reverse_charge_hint(blob)
    for val, ctx, currency_hint in rows:
        if currency_hint == "pln":
            continue
        if gross is None and any(k in ctx for k in ("brutto", "gesamt", "summe", "zu zahlen", "amount due", "kwota do zaplaty")):
            gross = val
        if net is None and "netto" in ctx:
            net = val
        if vat is None and any(k in ctx for k in ("mwst", "ust", "vat", "podatek")) and not _has_reverse_charge_hint(ctx):
            vat = val
        if vat_percent is None and any(k in ctx for k in ("mwst", "ust", "vat", "podatek")):
            pct_match = re.search(r"(\d{1,2}(?:[.,]\d{1,2})?)\s*%", ctx)
            if pct_match:
                vat_percent = _parse_euro_decimal(pct_match.group(1))

    if gross is None:
        gross_raw = _extract_best_invoice_amount(blob)
        gross = _parse_euro_decimal(gross_raw) if gross_raw else None

    if vat is None and gross is not None and net is not None:
        diff = gross - net
        if diff >= Decimal("0"):
            vat = diff.quantize(Decimal("0.01"))

    if net is None and gross is not None:
        # Domain rule: never invent a separate net amount; fallback is gross=net when net is missing.
        net = gross.quantize(Decimal("0.01"))
        vat = Decimal("0.00")

    # Reverse-charge invoices frequently contain tax-law text near the amount; never treat that as VAT amount.
    if has_reverse_charge and gross is not None:
        if net is None:
            net = gross.quantize(Decimal("0.01"))
        vat = Decimal("0.00")
        vat_percent = Decimal("0.00")

    tax_exchange = (vat is None) or (vat == Decimal("0"))
    return {
        "gross": f"{gross.quantize(Decimal('0.01'))}" if gross is not None else None,
        "net": f"{net.quantize(Decimal('0.01'))}" if net is not None else None,
        "vat": f"{vat.quantize(Decimal('0.01'))}" if vat is not None else None,
        "vat_percent": f"{vat_percent.quantize(Decimal('0.01'))}" if vat_percent is not None else None,
        "tax_exchange": bool(tax_exchange),
    }


def _extract_total_for_currency(text: str | None, currency: str) -> str | None:
    blob = _clean_invoice_text(text)
    if not blob:
        return None
    cur = str(currency or "").strip().lower()
    amount_pattern = re.compile(r"(?<!\d)(\d{1,3}(?:[.\s']\d{3})*[.,]\d{2}|\d+[.,]\d{2})(?!\d)")
    best: tuple[int, Decimal] | None = None
    for m in amount_pattern.finditer(blob):
        dec = _parse_euro_decimal(m.group(1))
        if dec is None:
            continue
        ctx = blob[max(0, m.start() - 45) : min(len(blob), m.end() + 45)].lower()
        hint = _currency_hint_around_amount(blob, m.start(), m.end()) or _currency_hint_from_context(ctx)
        if cur == "eur" and hint != "eur":
            continue
        if cur == "pln" and hint != "pln":
            continue
        score = 0
        if any(k in ctx for k in ("brutto", "gesamt", "summe", "zu zahlen", "amount due", "total due")):
            score += 40
        if any(k in ctx for k in ("netto", "vat", "mwst", "podatek")):
            score -= 10
        score += int(min(dec, Decimal("1000000")) / Decimal("1000"))
        if best is None or (score, dec) > best:
            best = (score, dec)
    if best is None:
        return None
    return f"{best[1].quantize(Decimal('0.01'))}"


def _field_validation_state(field: str, value: Any, source: str, confidence: float) -> str:
    text = str(value or "").strip()
    if not text:
        return "empty"
    if field.endswith("_email") and "@" not in text:
        return "invalid"
    if field in {"value_euro", "value_net_euro", "value_vat_euro", "value_gross_euro"}:
        if _parse_euro_decimal(text) is None:
            return "invalid"
    if field == "tax_exchange" and not isinstance(value, bool):
        return "invalid"
    if source == "llm" and confidence < 0.6:
        return "needs_review"
    return "filled"


def _clean_invoice_text(text: str | None) -> str:
    blob = str(text or "")
    blob = blob.replace("**", "")
    blob = re.sub(r"\r\n?", "\n", blob)
    return blob.strip()


def _parse_company_and_address(block: str | None) -> dict[str, str | None]:
    text = _clean_invoice_text(block)
    if not text:
        return {
            "company": None,
            "street": None,
            "hausnr": None,
            "plz": None,
            "city": None,
        }
    lines = [ln.strip(" -\t") for ln in text.split("\n") if ln.strip()]
    company = lines[0] if lines else None
    street = None
    hausnr = None
    plz = None
    city = None
    for ln in lines:
        plz_city_match = re.search(r"\b(\d{4,5})\s+([A-Za-zÄÖÜäöüß\-\s]{2,})", ln)
        if plz_city_match and not plz:
            plz = plz_city_match.group(1).strip()
            city = plz_city_match.group(2).strip()
        street_match = re.search(r"([A-Za-zÄÖÜäöüß\-\s]{3,})\s+(\d+[a-zA-Z]?)", ln)
        if street_match and not street:
            street = street_match.group(1).strip()
            hausnr = street_match.group(2).strip()
    return {
        "company": company,
        "street": street,
        "hausnr": hausnr,
        "plz": plz,
        "city": city,
    }


def _looks_person_name_line(value: str | None) -> bool:
    text = str(value or "").strip()
    if not text:
        return False
    if any(ch.isdigit() for ch in text):
        return False
    parts = [p for p in re.split(r"\s+", text) if p]
    if len(parts) < 2 or len(parts) > 4:
        return False
    blocked = ("gmbh", "sp.", "spolka", "ug", "ag", "service", "anlagenservice", "firma", "steuer", "rechnung")
    low = text.lower()
    if any(token in low for token in blocked):
        return False
    return True


def _looks_financial_institution(value: str | None) -> bool:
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


def _prefer_mandant_recipient_fields(item: MailStageItem, prefill: dict[str, Any]) -> dict[str, Any]:
    out = dict(prefill or {})
    if str(item.entity_kind or "").strip() != "mandant":
        return out
    mandant_label = str(item.prematch_label or "").strip()
    recipient_company = str(out.get("recipient_company") or "").strip()
    if mandant_label and (
        not recipient_company
        or recipient_company.lower() in {"anlagenservice", "service", "firma", "company"}
        or len(recipient_company) < 6
    ):
        out["recipient_company"] = mandant_label
    recipient_name = str(out.get("recipient_name") or "").strip()
    if recipient_name and (
        _sanitize_company_candidate(recipient_name) == _sanitize_company_candidate(out.get("recipient_company"))
        or not _looks_person_name_line(recipient_name)
    ):
        out["recipient_name"] = None
        out["recipient_firstname"] = None
    return out


def _extract_letterhead_party_fields(text: str | None) -> dict[str, Any]:
    blob = _clean_invoice_text(text)
    if not blob:
        return {}
    lines = [ln.strip() for ln in blob.split("\n")]
    if not lines:
        return {}

    recipient_block_lines: list[str] = []
    sender_block_lines: list[str] = []
    for idx, raw in enumerate(lines):
        low = str(raw or "").strip().lower()
        if not low:
            continue
        if re.fullmatch(r"(für|fuer|an)\s*:?", low):
            # Sender is typically above the "Für:" marker in classic letter format.
            sender_candidate = [ln.strip() for ln in lines[max(0, idx - 8):idx] if ln.strip()]
            if sender_candidate:
                sender_block_lines = sender_candidate[-6:]
            for nxt in lines[idx + 1: idx + 9]:
                v = str(nxt or "").strip()
                if not v:
                    if recipient_block_lines:
                        break
                    continue
                low_v = v.lower()
                if re.search(r"(datum|rechnung|invoice|steuer|ust|mwst|pos|menge|einzelpreis|gesamtpreis)\b", low_v):
                    break
                recipient_block_lines.append(v)
            break

    if not recipient_block_lines:
        return {}
    recipient_block = "\n".join(recipient_block_lines)
    sender_block = "\n".join(sender_block_lines) if sender_block_lines else None
    recipient = _parse_company_and_address(recipient_block)
    sender = _parse_company_and_address(sender_block)
    recipient_name = None
    recipient_firstname = None
    if len(recipient_block_lines) > 1 and _looks_person_name_line(recipient_block_lines[1]):
        recipient_name, recipient_firstname = _split_person_name(recipient_block_lines[1])
    return {
        "sender_company": sender.get("company"),
        "sender_street": sender.get("street"),
        "sender_hausnr": sender.get("hausnr"),
        "sender_plz": sender.get("plz"),
        "sender_city": sender.get("city"),
        "recipient_name": recipient_name,
        "recipient_firstname": recipient_firstname,
        "recipient_company": recipient.get("company"),
        "recipient_street": recipient.get("street"),
        "recipient_hausnr": recipient.get("hausnr"),
        "recipient_plz": recipient.get("plz"),
        "recipient_city": recipient.get("city"),
    }


def _extract_invoice_party_fields(text: str | None) -> dict[str, Any]:
    blob = _clean_invoice_text(text)
    if not blob:
        return {}
    stop_tokens = [
        "Auftraggeber",
        "Rechnungsempfänger",
        "Rechnungsempfaenger",
        "Leistungsempfänger",
        "Leistungsempfaenger",
        "Auftragnehmer",
        "Rechnungsteller",
        "Leistungserbringer",
        "Sprzedawca",
        "Nabywca",
        "Odbiorca",
        "Beschreibung",
        "Rechnungsbetrag",
        "Zahlungsform",
        "Zahlungsart",
        "Zahlungsbedingungen",
        "Überweisung",
        "Ueberweisung",
        "Gemäß",
        "Gemaess",
        "UStG",
        "§13b",
        "13b",
        "Steuerschuldnerschaft",
        "Reverse Charge",
        "IBAN",
        "SWIFT",
        "BIC",
        "Szczegoly",
        "Podsumowanie",
    ]
    stop_pattern = "|".join(re.escape(token) for token in stop_tokens)
    recipient_match = re.search(
        rf"(?:Auftraggeber|Rechnungsempfänger|Rechnungsempfaenger|Leistungsempfänger|Leistungsempfaenger|Nabywca|Odbiorca)\s*:?\s*(.+?)(?=(?:{stop_pattern})\s*:|$)",
        blob,
        flags=re.I | re.S,
    )
    sender_match = re.search(
        rf"(?:Auftragnehmer|Rechnungsteller|Leistungserbringer|Sprzedawca|Wystawca)\s*:?\s*(.+?)(?=(?:{stop_pattern})\s*:|$)",
        blob,
        flags=re.I | re.S,
    )
    recipient = _parse_company_and_address(recipient_match.group(1) if recipient_match else None)
    sender = _parse_company_and_address(sender_match.group(1) if sender_match else None)
    out = {
        "sender_company": sender.get("company"),
        "sender_street": sender.get("street"),
        "sender_hausnr": sender.get("hausnr"),
        "sender_plz": sender.get("plz"),
        "sender_city": sender.get("city"),
        "recipient_company": recipient.get("company"),
        "recipient_street": recipient.get("street"),
        "recipient_hausnr": recipient.get("hausnr"),
        "recipient_plz": recipient.get("plz"),
        "recipient_city": recipient.get("city"),
    }
    letterhead = _extract_letterhead_party_fields(blob)
    if letterhead:
        for key in (
            "sender_company",
            "sender_street",
            "sender_hausnr",
            "sender_plz",
            "sender_city",
            "recipient_company",
            "recipient_street",
            "recipient_hausnr",
            "recipient_plz",
            "recipient_city",
            "recipient_name",
            "recipient_firstname",
        ):
            if not _has_prefill_value(out.get(key)) and _has_prefill_value(letterhead.get(key)):
                out[key] = letterhead.get(key)
    return out


def _infer_invoice_sender_country(
    *,
    text: str | None,
    sender_email: str | None,
    sender_company: str | None,
    sender_city: str | None,
) -> str:
    blob = " ".join(
        [
            str(text or ""),
            str(sender_email or ""),
            str(sender_company or ""),
            str(sender_city or ""),
        ]
    ).lower()
    if re.search(r"\bpl\d{8,14}\b", blob, flags=re.I):
        return "Polen"
    if re.search(r"\b\d{2}-\d{3}\b", blob):
        return "Polen"
    if any(token in blob for token in (".pl", "polska", "poland", "nip", "regon", "warszawa", "wroclaw", "krakow", "poznan", "lodz", "slask")):
        return "Polen"
    return "Deutschland"


def build_attachment_invoice_preview(
    item: MailStageItem,
    attachment: MailStageAttachment,
    *,
    allow_llm_fallback: bool = True,
) -> dict[str, Any]:
    features = attachment.extracted_features or {}
    text_for_parsing = features.get("translation_text_de") or attachment.ocr_text or ""
    party_fields = _extract_invoice_party_fields(text_for_parsing)
    fallback_contact = _extract_contact_fields_from_text(text_for_parsing, fallback_email=item.sender_email)
    sender_name = (item.sender_name or "").strip() or (item.prematch_label or "").strip() or None
    _last_name, first_name = _split_person_name(sender_name)
    invoice_match = (
        re.search(r"\brechnung(?:\s*(?:nr\.?|nummer))?\s*[:#-]\s*([A-Z0-9][A-Z0-9\/.-]{2,})", text_for_parsing, flags=re.I)
        or re.search(r"\brechnungsnummer\s*[:#-]\s*([A-Z0-9][A-Z0-9\/.-]{2,})", text_for_parsing, flags=re.I)
        or re.search(r"\binvoice(?:\s*(?:no\.?|number|nr\.?))?\s*[:#-]\s*([A-Z0-9][A-Z0-9\/.-]{2,})", text_for_parsing, flags=re.I)
        or re.search(r"\bfaktura(?:\s*(?:nr\.?|numer))?\s*[:#-]\s*([A-Z0-9][A-Z0-9\/.-]{2,})", text_for_parsing, flags=re.I)
    )
    invoice_nr = features.get("invoice_no")
    if invoice_nr and ("nummer" in str(invoice_nr).lower() or not any(ch.isdigit() for ch in str(invoice_nr))):
        invoice_nr = None
    if not invoice_nr and invoice_match:
        candidate = str(invoice_match.group(1) or "").strip()
        if ("nummer" not in candidate.lower()) and any(ch.isdigit() for ch in candidate):
            invoice_nr = candidate
    sender_country = _infer_invoice_sender_country(
        text=text_for_parsing,
        sender_email=fallback_contact.get("sender_email") or item.sender_email,
        sender_company=party_fields.get("sender_company") or fallback_contact.get("sender_company"),
        sender_city=party_fields.get("sender_city") or fallback_contact.get("sender_city"),
    )
    prefill = {
        "sender_name": sender_name,
        "sender_firstname": first_name,
        "sender_company": party_fields.get("sender_company") or fallback_contact.get("sender_company"),
        "sender_street": party_fields.get("sender_street") or fallback_contact.get("sender_street"),
        "sender_hausnr": party_fields.get("sender_hausnr") or fallback_contact.get("sender_hausnr"),
        "sender_plz": party_fields.get("sender_plz") or fallback_contact.get("sender_plz"),
        "sender_city": party_fields.get("sender_city") or fallback_contact.get("sender_city"),
        "sender_country": sender_country,
        "sender_email": fallback_contact.get("sender_email"),
        "recipient_name": party_fields.get("recipient_name"),
        "recipient_firstname": party_fields.get("recipient_firstname"),
        "recipient_company": party_fields.get("recipient_company"),
        "recipient_street": party_fields.get("recipient_street"),
        "recipient_hausnr": party_fields.get("recipient_hausnr"),
        "recipient_city": party_fields.get("recipient_city"),
        "recipient_plz": party_fields.get("recipient_plz"),
        "recipient_country": "Deutschland" if party_fields.get("recipient_company") else None,
        "invoice_nr": invoice_nr,
        "value_euro": features.get("amount_hint"),
        "value_net_euro": features.get("amount_net_hint"),
        "value_vat_euro": features.get("amount_vat_hint"),
        "value_gross_euro": features.get("amount_gross_hint") or features.get("amount_hint"),
        "tax_exchange": features.get("tax_exchange_hint"),
    }
    eur_total = _extract_total_for_currency(text_for_parsing, "eur")
    if eur_total:
        prefill["value_euro"] = eur_total
        prefill["value_gross_euro"] = eur_total
    prefill = _normalize_invoice_prefill_strings(prefill)
    llm_pass = features.get("llm_second_pass")
    if not isinstance(llm_pass, dict) and allow_llm_fallback:
        llm_pass = _llm_invoice_second_pass(text_for_parsing, attachment.attachment_name)
    elif not isinstance(llm_pass, dict):
        llm_pass = {"fields": {}, "confidence": {}, "missing_required": [], "validation_flags": []}
    typed_extract = features.get("typed_extraction") if isinstance(features.get("typed_extraction"), dict) else {}
    typed_fields = typed_extract.get("fields") if isinstance(typed_extract, dict) else {}
    typed_confidence = typed_extract.get("confidence") if isinstance(typed_extract, dict) else {}
    llm_fields = llm_pass.get("fields") if isinstance(llm_pass, dict) else {}
    llm_confidence = llm_pass.get("confidence") if isinstance(llm_pass, dict) else {}
    field_meta: dict[str, dict[str, Any]] = {}
    merged_prefill: dict[str, Any] = {}
    for key in INVOICE_PREFILL_FIELDS:
        deterministic_value = prefill.get(key)
        llm_value = (
            (typed_fields or {}).get(key)
            if isinstance(typed_fields, dict) and _has_prefill_value((typed_fields or {}).get(key))
            else ((llm_fields or {}).get(key) if isinstance(llm_fields, dict) else None)
        )
        value = deterministic_value if _has_prefill_value(deterministic_value) else llm_value
        source = "auto" if _has_prefill_value(deterministic_value) else ("llm" if _has_prefill_value(llm_value) else "none")
        confidence = 0.82 if source == "auto" else float(
            (typed_confidence or {}).get(key) or (llm_confidence or {}).get(key) or 0.0
        )
        validation_state = _field_validation_state(key, value, source, confidence)
        merged_prefill[key] = value
        field_meta[key] = {
            "source": source,
            "confidence": round(confidence, 3),
            "validation_state": validation_state,
        }
    tax_id_value = None
    if isinstance(typed_fields, dict):
        tax_id_value = typed_fields.get("tax_id")
    if not tax_id_value and isinstance(llm_fields, dict):
        tax_id_value = llm_fields.get("tax_id")
    if str(tax_id_value or "").strip():
        merged_prefill["tax_id"] = tax_id_value
        field_meta["tax_id"] = {
            "source": "llm",
            "confidence": round(float((typed_confidence or {}).get("tax_id") or (llm_confidence or {}).get("tax_id") or 0.0), 3),
            "validation_state": _field_validation_state("tax_id", tax_id_value, "llm", 0.8),
        }
    prefill = _normalize_invoice_prefill_strings(merged_prefill)
    prefill = _prefer_mandant_recipient_fields(item, prefill)
    # recipient_name must be person last-name only; split full names into lastname/firstname.
    rec_name = str(prefill.get("recipient_name") or "").strip()
    rec_first = str(prefill.get("recipient_firstname") or "").strip()
    if rec_name:
        last, first = _split_person_name(rec_name)
        if first and not rec_first:
            prefill["recipient_firstname"] = first
            prefill["recipient_name"] = last
    eur_total_after_merge = _extract_total_for_currency(text_for_parsing, "eur")
    if eur_total_after_merge:
        prefill["value_euro"] = eur_total_after_merge
        if not _has_prefill_value(prefill.get("value_gross_euro")):
            prefill["value_gross_euro"] = eur_total_after_merge
    if prefill.get("value_gross_euro") and not prefill.get("value_euro"):
        prefill["value_euro"] = prefill.get("value_gross_euro")
    if prefill.get("value_gross_euro") and not _has_prefill_value(prefill.get("value_net_euro")):
        prefill["value_net_euro"] = prefill.get("value_gross_euro")
        if not _has_prefill_value(prefill.get("value_vat_euro")):
            prefill["value_vat_euro"] = "0.00"
        prefill["tax_exchange"] = True
    vat_dec = _parse_euro_decimal(prefill.get("value_vat_euro"))
    if prefill.get("tax_exchange") is None:
        prefill["tax_exchange"] = vat_dec is None or vat_dec == Decimal("0")
    if not _has_prefill_value(prefill.get("value_vat_percent")):
        vat_percent_hint = features.get("amount_vat_percent_hint")
        if vat_percent_hint is not None and str(vat_percent_hint).strip() != "":
            prefill["value_vat_percent"] = str(vat_percent_hint)
    if _has_reverse_charge_hint(text_for_parsing):
        prefill["tax_exchange"] = True
        total_for_tax_exchange = prefill.get("value_euro") or prefill.get("value_gross_euro")
        if _has_prefill_value(total_for_tax_exchange) and not _has_prefill_value(prefill.get("value_net_euro")):
            prefill["value_net_euro"] = total_for_tax_exchange
        prefill["value_vat_euro"] = "0.00"
        prefill["value_vat_percent"] = "0.00"
        for company_field in ("recipient_company", "sender_company"):
            sanitized = _sanitize_company_candidate(prefill.get(company_field))
            prefill[company_field] = sanitized
        if not _sanitize_company_candidate(prefill.get("recipient_name")):
            prefill["recipient_name"] = None
    required_missing = list(typed_extract.get("missing_required") or llm_pass.get("missing_required") or [])
    validation_flags = list(typed_extract.get("validation_flags") or llm_pass.get("validation_flags") or [])
    # Hard plausibility: VAT amount must never equal invoice total.
    vat_dec_final = _parse_euro_decimal(prefill.get("value_vat_euro"))
    total_dec_final = _parse_euro_decimal(prefill.get("value_euro") or prefill.get("value_gross_euro"))
    if vat_dec_final is not None and total_dec_final is not None and vat_dec_final == total_dec_final:
        if bool(prefill.get("tax_exchange")):
            prefill["value_vat_euro"] = "0.00"
            prefill["value_vat_percent"] = "0.00"
        else:
            prefill["value_vat_euro"] = None
            validation_flags.append("vat_equals_total_implausible")
    recipient_company_text = str(prefill.get("recipient_company") or "").strip()
    recipient_name_text = str(prefill.get("recipient_name") or "").strip()
    if recipient_company_text and _sanitize_company_candidate(recipient_company_text) is None:
        validation_flags.append("recipient_company_implausible")
        prefill["recipient_company"] = None
    if recipient_name_text and not _looks_person_name_line(recipient_name_text):
        if _sanitize_company_candidate(recipient_name_text) is None:
            validation_flags.append("recipient_name_implausible")
            prefill["recipient_name"] = None
    # Final deterministic contract: LLM is proposal only, policy decides.
    policy_contract = evaluate_policy(
        context=InvoiceInputContext(
            attachment_id=str(attachment.id),
            stage_item_id=str(item.id),
            sender_email=item.sender_email,
            text_original=features.get("invoices_text_original") or attachment.ocr_text,
            text_german=features.get("invoice_text_german") or features.get("translation_text_de"),
            language_detected=features.get("language_detected"),
        ),
        proposals=InvoiceProposalSet(
            deterministic=dict(prefill),
            learned=dict(features.get("learning_proposal") or {}),
            llm=dict(llm_fields or {}),
            typed_llm=dict(typed_fields or {}),
        ),
    )
    prefill = _normalize_invoice_prefill_strings(dict(policy_contract.final_fields or {}))
    for field in policy_contract.rejected_fields.keys():
        if field in field_meta:
            field_meta[field]["validation_state"] = "rejected"
            field_meta[field]["source"] = "policy_reject"
    required_missing = sorted(set(required_missing + list(policy_contract.required_missing or [])))
    validation_flags = sorted(set(validation_flags + list(policy_contract.validation_flags or [])))
    fillable_fields = [key for key in INVOICE_PREFILL_FIELDS if _has_prefill_value(prefill.get(key))]
    return {
        "prefill": prefill,
        "field_meta": field_meta,
        "fillable_fields": fillable_fields,
        "fillable_count": len(fillable_fields),
        "fillable_total": len(INVOICE_PREFILL_FIELDS),
        "language_detected": features.get("language_detected"),
        "doc_type_confidence": features.get("doc_type_confidence"),
        "required_missing": required_missing,
        "validation_flags": validation_flags,
        "finalize_contract": policy_contract.model_dump(),
    }


def _extract_signature(text: str | None) -> str | None:
    if not text:
        return None
    raw = str(text).strip()
    if not raw:
        return None
    markers = ["mit freundlichen", "best regards", "--", "pozdrawiam", "danke"]
    low = raw.lower()
    for marker in markers:
        idx = low.rfind(marker)
        if idx >= 0:
            sig = raw[idx:]
            return sig[:1200]
    if len(raw) > 300:
        return raw[-300:]
    return raw


def _extract_recipient_hints(text: str | None) -> list[str]:
    blob = (text or "").strip()
    if not blob:
        return []
    hints: list[str] = []
    for match in re.finditer(r"[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}", blob, flags=re.I):
        value = str(match.group(0) or "").strip().lower()
        if value and value not in hints:
            hints.append(value)
    return hints[:10]


def _resolve_identity_candidates(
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
    candidates: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()

    def _add_candidate(
        *,
        kind: str,
        entity_id: str | None,
        label: str | None,
        score: float,
        source: str,
        reason: str,
    ) -> None:
        entity_id_str = str(entity_id or "").strip()
        if not entity_id_str:
            return
        normalized_kind = str(kind or "").strip() or "unknown"
        key = (normalized_kind, entity_id_str)
        if key in seen:
            return
        seen.add(key)
        candidates.append(
            {
                "kind": normalized_kind,
                "entity_id": entity_id_str,
                "label": str(label or entity_id_str),
                "score": float(max(0.0, min(0.99, score))),
                "source": source,
                "reason": reason,
            }
        )

    sender_email_low = str(sender_email or "").strip().lower()
    if sender_email_low:
        contractor_hit = db.execute(
            select(Contractor)
            .where(
                func.lower(func.trim(Contractor.contractor_email)) == sender_email_low,
                Contractor.deleted_at.is_(None),
            )
            .order_by(Contractor.created_at.desc())
            .limit(1)
        ).scalar_one_or_none()
        if contractor_hit:
            _add_candidate(
                kind="subunternehmer",
                entity_id=str(contractor_hit.id),
                label=f"{contractor_hit.contractor_name} {contractor_hit.contractor_first_name or ''}".strip(),
                score=0.99,
                source="exact_email",
                reason="identity_exact_email_subunternehmer",
            )

        supplier_hit = db.execute(
            select(Supplier)
            .where(
                func.lower(func.trim(Supplier.email)) == sender_email_low,
                Supplier.deleted_at.is_(None),
            )
            .order_by(Supplier.created_at.desc())
            .limit(1)
        ).scalar_one_or_none()
        if supplier_hit:
            _add_candidate(
                kind="lieferant",
                entity_id=str(supplier_hit.id),
                label=supplier_hit.name,
                score=0.99,
                source="exact_email",
                reason="identity_exact_email_lieferant",
            )

        contact_hit = db.execute(
            select(CustomerContact)
            .where(
                func.lower(func.trim(CustomerContact.email)) == sender_email_low,
                CustomerContact.deleted_at.is_(None),
            )
            .order_by(CustomerContact.created_at.desc())
            .limit(1)
        ).scalar_one_or_none()
        if contact_hit and contact_hit.customer_id:
            _add_candidate(
                kind="kunde",
                entity_id=str(contact_hit.customer_id),
                label=f"{contact_hit.last_name}, {contact_hit.first_name or ''}".strip(", "),
                score=0.99,
                source="exact_email",
                reason="identity_exact_email_kundenkontakt",
            )

        mandant_contact_hit = db.execute(
            select(MandantContact)
            .where(
                func.lower(func.trim(MandantContact.email)) == sender_email_low,
                MandantContact.deleted_at.is_(None),
            )
            .order_by(MandantContact.created_at.desc())
            .limit(1)
        ).scalar_one_or_none()
        if mandant_contact_hit and mandant_contact_hit.mandant_id:
            _add_candidate(
                kind="mandant",
                entity_id=str(mandant_contact_hit.mandant_id),
                label=f"{mandant_contact_hit.last_name}, {mandant_contact_hit.first_name or ''}".strip(", "),
                score=0.99,
                source="exact_email",
                reason="identity_exact_email_mandant_kontakt",
            )

    tokens = [
        _normalize(sender_email),
        _normalize(sender_name),
        _normalize(subject),
        _normalize(body_preview),
        _normalize(signature_text),
        _normalize(" ".join(attachment_names)),
        _normalize(" ".join(recipient_hints or [])),
    ]
    token_blob = " ".join(t for t in tokens if t)
    if token_blob:
        contractor_rows = db.execute(select(Contractor).where(Contractor.deleted_at.is_(None))).scalars().all()
        supplier_rows = db.execute(select(Supplier).where(Supplier.deleted_at.is_(None))).scalars().all()
        customer_rows = db.execute(select(Customer).where(Customer.deleted_at.is_(None))).scalars().all()
        customer_contact_rows = db.execute(
            select(CustomerContact).where(CustomerContact.deleted_at.is_(None))
        ).scalars().all()
        mandant_rows = db.execute(select(Mandant).where(Mandant.deleted_at.is_(None))).scalars().all()
        mandant_contact_rows = db.execute(
            select(MandantContact).where(MandantContact.deleted_at.is_(None))
        ).scalars().all()

        for c in contractor_rows:
            for key in (_normalize(c.contractor_name), _normalize(c.contractor_first_name), _normalize(c.contractor_email)):
                if key and key in token_blob:
                    _add_candidate(
                        kind="subunternehmer",
                        entity_id=str(c.id),
                        label=f"{c.contractor_name} {c.contractor_first_name or ''}".strip(),
                        score=0.82,
                        source="token",
                        reason="identity_token_subunternehmer",
                    )
                    break
        for s in supplier_rows:
            for key in (_normalize(s.name), _normalize(s.name_normalized), _normalize(s.email)):
                if key and key in token_blob:
                    _add_candidate(
                        kind="lieferant",
                        entity_id=str(s.id),
                        label=s.name,
                        score=0.8,
                        source="token",
                        reason="identity_token_lieferant",
                    )
                    break
        for c in customer_rows:
            for key in (_normalize(c.company_name), _normalize(c.company_name_normalized)):
                if key and key in token_blob:
                    _add_candidate(
                        kind="kunde",
                        entity_id=str(c.id),
                        label=c.company_name,
                        score=0.79,
                        source="token",
                        reason="identity_token_kunde",
                    )
                    break
        for cc in customer_contact_rows:
            for key in (_normalize(cc.email), _normalize(cc.last_name), _normalize(cc.first_name)):
                if key and key in token_blob and cc.customer_id:
                    _add_candidate(
                        kind="kunde",
                        entity_id=str(cc.customer_id),
                        label=f"{cc.last_name}, {cc.first_name or ''}".strip(", "),
                        score=0.78,
                        source="token",
                        reason="identity_token_kundenkontakt",
                    )
                    break
        for m in mandant_rows:
            for key in (_normalize(m.company_name), _normalize(m.company_name_normalized)):
                if key and key in token_blob:
                    _add_candidate(
                        kind="mandant",
                        entity_id=str(m.id),
                        label=m.company_name,
                        score=0.8,
                        source="token",
                        reason="identity_token_mandant",
                    )
                    break
        for mc in mandant_contact_rows:
            for key in (_normalize(mc.email), _normalize(mc.last_name), _normalize(mc.first_name)):
                if key and key in token_blob and mc.mandant_id:
                    _add_candidate(
                        kind="mandant",
                        entity_id=str(mc.mandant_id),
                        label=f"{mc.last_name}, {mc.first_name or ''}".strip(", "),
                        score=0.79,
                        source="token",
                        reason="identity_token_mandant_kontakt",
                    )
                    break

    return sorted(candidates, key=lambda h: (2 if h["source"] == "exact_email" else 1, float(h["score"])), reverse=True)


def _choose_identity_candidate(candidates: list[dict[str, Any]]) -> tuple[dict[str, Any] | None, bool]:
    if not candidates:
        return None, False
    exact = [c for c in candidates if c.get("source") == "exact_email"]
    exact_mandant = [c for c in exact if str(c.get("kind") or "") == "mandant"]
    if exact_mandant:
        exact_mandant.sort(key=lambda c: float(c.get("score") or 0.0), reverse=True)
        return exact_mandant[0], False
    if exact:
        unique_exact = {(str(c.get("kind")), str(c.get("entity_id"))) for c in exact}
        if len(unique_exact) > 1:
            return None, True
        return exact[0], False

    best = candidates[0]
    mandant_candidates = [c for c in candidates if str(c.get("kind") or "") == "mandant"]
    if mandant_candidates:
        mandant_candidates.sort(key=lambda c: float(c.get("score") or 0.0), reverse=True)
        top_mandant = mandant_candidates[0]
        if float(top_mandant.get("score") or 0.0) >= float(best.get("score") or 0.0) - 0.05:
            return top_mandant, False
    if len(candidates) > 1:
        second = candidates[1]
        if abs(float(best.get("score") or 0.0) - float(second.get("score") or 0.0)) < 0.08:
            if str(best.get("entity_id")) != str(second.get("entity_id")):
                return None, True
    return best, False


def _apply_identity_first_resolution(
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
    candidates = _resolve_identity_candidates(
        db,
        sender_email=sender_email,
        sender_name=sender_name,
        subject=subject,
        body_preview=body_preview,
        signature_text=signature_text,
        attachment_names=attachment_names,
        recipient_hints=recipient_hints,
    )
    best, has_conflict = _choose_identity_candidate(candidates)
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
        if selected_kind == "subunternehmer" and _looks_financial_institution(selected_label):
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
        item.matching_quality = _quality_from_score(item.matching_score)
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


def _classify_message(subject: str | None, sender: str | None, attachment_names: list[str]) -> str:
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


def _document_type_codes_for_classification(db: Session) -> list[str]:
    rows = db.execute(
        select(DocumentType.code)
        .where(DocumentType.deleted_at.is_(None))
        .order_by(DocumentType.created_at.desc())
    ).scalars().all()
    out: list[str] = []
    for code in rows:
        normalized = _effective_doc_type_code(str(code or "").strip())
        if normalized and normalized not in out:
            out.append(normalized)
    return out


def _ensure_document_type_seed_row(
    db: Session,
    *,
    code: str,
    label_de: str,
    has_expiry: bool,
    is_mandatory_default: bool = False,
) -> bool:
    existing = db.execute(
        select(DocumentType.id)
        .where(DocumentType.code == code)
        .order_by(DocumentType.created_at.desc())
        .limit(1)
    ).scalar_one_or_none()
    if existing:
        return False
    db.add(
        DocumentType(
            code=code,
            label_de=label_de,
            file_format="PDF",
            has_expiry=has_expiry,
            is_mandatory_default=is_mandatory_default,
        )
    )
    db.flush()
    return True


def _ensure_runtime_document_types(db: Session) -> None:
    created = _ensure_document_type_seed_row(
        db,
        code="tax_certificate",
        label_de="Steuerbescheinigung",
        has_expiry=True,
        is_mandatory_default=False,
    )
    if created:
        logger.info("runtime-document-types: inserted missing core rows")


def _resolve_message_classification(
    db: Session,
    *,
    subject: str | None,
    sender_email: str | None,
    sender_name: str | None,
    body_preview: str | None,
    attachment_names: list[str],
    locked_entity_kind: str | None = None,
) -> tuple[str, str]:
    invoice_terms = any(k in (f"{subject or ''} {' '.join(attachment_names)}").lower() for k in ("rechnung", "invoice", "faktura", "fv/"))
    if invoice_terms and locked_entity_kind == "subunternehmer":
        return "subcontractor_invoice", "identity_locked:subunternehmer"
    if invoice_terms and locked_entity_kind == "lieferant":
        return "supplier_invoice", "identity_locked:lieferant"

    heuristic = _effective_doc_type_code(_classify_message(subject, sender_email, attachment_names))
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
    allowed_codes = _document_type_codes_for_classification(db)
    type_detect = detect_document_type_with_llm(
        text=llm_text[:14000],
        filename=attachment_names[0] if attachment_names else None,
        sender_email=sender_email,
        sender_name=sender_name,
        subject_hint=subject,
        body_hint=body_preview,
        allowed_codes=allowed_codes,
    )
    llm_code = _effective_doc_type_code(type_detect.get("document_type_code"))
    llm_conf = float(type_detect.get("confidence") or 0.0)
    if llm_code and llm_code not in {"other"} and llm_conf >= 0.35:
        return llm_code, f"llm:{llm_conf:.2f}"

    # Avoid falling back to pure "other" for attachment mails.
    return ("other_proof" if heuristic == "other" else heuristic), "fallback"


def _invoice_priority_hint(subject: str | None, sender: str | None) -> int:
    hay = " ".join([subject or "", sender or ""]).lower()
    score = 0
    if any(token in hay for token in ("rechnung", "invoice", "faktura", "vat", "ust")):
        score += 5
    if ".pl" in hay:
        score += 2
    return score


def _entity_from_classification(classification: str) -> str:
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


def _quality_from_score(score: float | None) -> str | None:
    if score is None:
        return None
    if score >= 0.85:
        return "green"
    if score >= 0.55:
        return "yellow"
    return "red"


def _store_bytes(mailbox: str, message_id: str, file_name: str, data: bytes) -> str:
    root = Path(settings.documents_storage_root).parent / "raw" / "email"
    root.mkdir(parents=True, exist_ok=True)
    sub = root / _normalize(mailbox) / _normalize(message_id)
    sub.mkdir(parents=True, exist_ok=True)
    safe_name = re.sub(r"[^a-zA-Z0-9_.-]+", "_", file_name or "attachment.bin")
    target = sub / safe_name
    target.write_bytes(data)
    return str(target)


def _safe_storage_name(value: str | None, fallback: str) -> str:
    safe = re.sub(r"[^a-zA-Z0-9_.-]+", "_", str(value or "").strip())
    return safe or fallback


def _committed_mail_attachment_path(item: MailStageItem, attachment: MailStageAttachment) -> Path:
    root = Path(settings.documents_storage_root).parent / "committed" / "documents"
    owner_kind = _normalize(item.entity_kind or "unknown") or "unknown"
    owner_ref = _normalize(item.prematch_entity_id or item.prematch_label or "unassigned") or "unassigned"
    doc_type = _normalize(_effective_doc_type_code(item.classification_type) or "other") or "other"
    year = str(datetime.now(UTC).year)
    target_dir = root / owner_kind / owner_ref / doc_type / year
    target_dir.mkdir(parents=True, exist_ok=True)
    stem = _safe_storage_name(attachment.attachment_name, "attachment.bin")
    file_name = f"{attachment.file_hash[:12]}_{stem}"
    return target_dir / file_name


def _incoming_invoice_document_path(item: MailStageItem, attachment: MailStageAttachment) -> Path:
    root = Path(settings.documents_storage_root).parent / "rechnungseingang"
    root.mkdir(parents=True, exist_ok=True)
    owner_kind = _normalize(item.entity_kind or "unknown") or "unknown"
    owner_ref = _normalize(item.prematch_entity_id or item.prematch_label or "unassigned") or "unassigned"
    year = str(datetime.now(UTC).year)
    target_dir = root / owner_kind / owner_ref / year
    target_dir.mkdir(parents=True, exist_ok=True)
    stem = _safe_storage_name(attachment.attachment_name, "invoice.bin")
    file_name = f"{attachment.file_hash[:12]}_{stem}"
    return target_dir / file_name


def _file_hash(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _attachment_row_count(db: Session, *, item_id: UUID) -> int:
    return int(
        db.execute(
            select(func.count(MailStageAttachment.id)).where(
                MailStageAttachment.mail_stage_item_id == item_id,
                MailStageAttachment.deleted_at.is_(None),
            )
        ).scalar_one()
        or 0
    )


def _attachment_ocr_counters(db: Session, *, item_id: UUID) -> dict[str, int]:
    rows = db.execute(
        select(MailStageAttachment.ocr_status, func.count(MailStageAttachment.id))
        .where(
            MailStageAttachment.mail_stage_item_id == item_id,
            MailStageAttachment.deleted_at.is_(None),
        )
        .group_by(MailStageAttachment.ocr_status)
    ).all()
    by_status = {str(status or "queued"): int(count) for status, count in rows}
    total = int(sum(by_status.values()))
    done = int(by_status.get("done") or 0)
    failed = int(by_status.get("failed") or 0)
    processing = int(by_status.get("processing") or 0)
    queued = int(by_status.get("queued") or 0)
    return {
        "total": total,
        "done": done,
        "failed": failed,
        "processing": processing,
        "queued": queued,
        "ready": 1 if (total > 0 and done == total and failed == 0) else 0,
    }


def _ingest_stage_item_attachments(
    db: Session,
    *,
    client: GraphMailClient,
    item: MailStageItem,
    attachment_meta: list[Any] | None = None,
) -> dict[str, int]:
    meta_rows = attachment_meta if attachment_meta is not None else client.list_attachments(item.mailbox, item.message_id)
    existing_hashes = set(
        db.execute(
            select(MailStageAttachment.file_hash).where(
                MailStageAttachment.mail_stage_item_id == item.id,
                MailStageAttachment.deleted_at.is_(None),
            )
        ).scalars().all()
    )
    downloaded = 0
    failed = 0
    skipped_inline = 0
    skipped_non_file = 0
    skipped_duplicate = 0

    for meta in meta_rows:
        if getattr(meta, "is_inline", False):
            skipped_inline += 1
            continue
        if getattr(meta, "odata_type", None) and str(meta.odata_type).lower() != "#microsoft.graph.fileattachment":
            skipped_non_file += 1
            continue

        try:
            payload = client.download_file_attachment_bytes(item.mailbox, item.message_id, meta.id)
        except Exception as exc:  # noqa: BLE001
            failed += 1
            logger.warning(
                "mail-stage attachment download failed mailbox=%s message_id=%s attachment_id=%s name=%s reason=%s",
                item.mailbox,
                item.message_id,
                getattr(meta, "id", None),
                getattr(meta, "name", None),
                str(exc)[:240],
            )
            continue

        sha = _file_hash(payload)
        if sha in existing_hashes:
            skipped_duplicate += 1
            continue

        storage_path = _store_bytes(item.mailbox, item.message_id, meta.name, payload)
        existing_doc = db.execute(
            select(Document.id)
            .where(
                Document.content_hash == sha,
                Document.deleted_at.is_(None),
            )
            .order_by(Document.created_at.desc())
            .limit(1)
        ).scalar_one_or_none()
        duplicate_stage = db.execute(
            select(MailStageAttachment.id)
            .where(
                MailStageAttachment.file_hash == sha,
                MailStageAttachment.mail_stage_item_id != item.id,
                MailStageAttachment.deleted_at.is_(None),
            )
            .order_by(MailStageAttachment.created_at.desc())
            .limit(1)
        ).scalar_one_or_none()

        hash_seen_before_count = int(
            db.execute(
                select(func.count(MailStageAttachment.id)).where(
                    MailStageAttachment.file_hash == sha,
                    MailStageAttachment.deleted_at.is_(None),
                )
            ).scalar_one()
            or 0
        )
        dedupe_scope = "new"
        if existing_doc:
            dedupe_scope = "documents_table"
        elif duplicate_stage:
            dedupe_scope = "cross_item"

        db.add(
            MailStageAttachment(
                mail_stage_item_id=item.id,
                attachment_name=meta.name or "attachment.bin",
                mime_type=meta.content_type,
                size_bytes=meta.size,
                file_hash=sha,
                storage_path=storage_path,
                ocr_text=None,
                ocr_status="queued",
                text_is_empty=False,
                extracted_features={
                    "dedupe_scope": dedupe_scope,
                    "hash_seen_before_count": hash_seen_before_count,
                },
                extracted_classification=None,
                existing_document_id=str(existing_doc) if existing_doc else None,
                is_duplicate=bool(existing_doc or duplicate_stage),
            )
        )
        existing_hashes.add(sha)
        downloaded += 1

    item.attachment_count = len(existing_hashes)
    item.has_attachments = item.attachment_count > 0
    if item.attachment_count == 0 and meta_rows:
        logger.warning(
            "mail-stage item has graph attachment metadata but no persisted files mailbox=%s message_id=%s",
            item.mailbox,
            item.message_id,
        )

    return {
        "listed": len(meta_rows),
        "stored": downloaded,
        "failed": failed,
        "skipped_inline": skipped_inline,
        "skipped_non_file": skipped_non_file,
        "skipped_duplicate": skipped_duplicate,
    }


def _folder_path_map(client: GraphMailClient, mailbox: str) -> dict[str, str]:
    folders = client.list_mail_folders(mailbox)
    by_id = {f.id: f for f in folders if f.id}
    cache: dict[str, str] = {}

    def resolve(folder_id: str | None) -> str:
        if not folder_id:
            return ""
        if folder_id in cache:
            return cache[folder_id]
        node = by_id.get(folder_id)
        if not node:
            cache[folder_id] = ""
            return ""
        parent_path = resolve(node.parent_folder_id)
        cur = node.display_name or folder_id
        path = f"{parent_path}/{cur}" if parent_path else cur
        cache[folder_id] = path
        return path

    for folder_id in by_id:
        resolve(folder_id)
    return cache


def _allowed_folder_scope(
    client: GraphMailClient,
    mailbox: str,
) -> tuple[list[str], dict[str, str]]:
    path_map = _folder_path_map(client, mailbox)
    allow_mode = (settings.ms_graph_mail_folder_scope_mode or "allowlist").strip().lower()
    allowed_names = {_normalize(name) for name in settings.ms_graph_mail_folder_allowlist_names}

    if allow_mode != "allowlist" or not allowed_names:
        ids = [folder_id for folder_id in path_map if folder_id]
        return ids, path_map

    allowed_ids: list[str] = []
    for folder_id, folder_path in path_map.items():
        if not folder_id:
            continue
        path_parts = [part for part in (folder_path or "").split("/") if part]
        normalized_parts = {_normalize(part) for part in path_parts}
        if normalized_parts.intersection(allowed_names):
            allowed_ids.append(folder_id)
    return allowed_ids, path_map


def _parse_received(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(UTC)
    except ValueError:
        return None


def get_or_create_mailbox_state(db: Session, *, mailbox: str) -> MailStageMailboxState:
    row = db.execute(
        select(MailStageMailboxState)
        .where(MailStageMailboxState.mailbox == mailbox)
        .order_by(MailStageMailboxState.created_at.desc())
        .limit(1)
    ).scalar_one_or_none()
    if row:
        return row
    row = MailStageMailboxState(mailbox=mailbox)
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


def _prematch_entity(
    db: Session,
    *,
    entity_kind: str,
    sender_email: str | None,
    subject: str | None,
    body_preview: str | None,
    attachment_names: list[str],
    signature_text: str | None,
    recipient_hints: list[str] | None = None,
) -> tuple[str | None, str | None, float | None, str | None, str]:
    tokens = [
        _normalize(sender_email),
        _normalize(subject),
        _normalize(body_preview),
        _normalize(" ".join(attachment_names)),
        _normalize(signature_text),
        _normalize(" ".join(recipient_hints or [])),
    ]
    token_blob = " ".join(t for t in tokens if t)

    if entity_kind == "subunternehmer":
        rows = db.execute(select(Contractor).where(Contractor.deleted_at.is_(None))).scalars().all()
        best = None
        score = 0.0
        for c in rows:
            keys = [_normalize(c.contractor_name), _normalize(c.contractor_first_name), _normalize(c.contractor_email)]
            local = 0.0
            for k in keys:
                if k and k in token_blob:
                    local += 0.35
            if local > score:
                best = c
                score = min(local, 0.99)
        if best and score >= 0.35:
            return str(best.id), f"{best.contractor_name} {best.contractor_first_name or ''}".strip(), score, "sql-name-email-token-match", "matched"
        return None, None, None, "no_subunternehmer_match", "unmatched"

    if entity_kind == "kunde":
        rows = db.execute(select(Customer).where(Customer.deleted_at.is_(None))).scalars().all()
        best = None
        score = 0.0
        for c in rows:
            keys = [_normalize(c.company_name), _normalize(c.company_name_normalized)]
            local = 0.0
            for k in keys:
                if k and k in token_blob:
                    local += 0.45
            if local > score:
                best = c
                score = min(local, 0.99)
        if best and score >= 0.45:
            return str(best.id), best.company_name, score, "sql-company-token-match", "matched"
        return None, None, None, "no_kunde_match", "unmatched"

    if entity_kind == "mandant":
        rows = db.execute(select(Mandant).where(Mandant.deleted_at.is_(None))).scalars().all()
        best = None
        score = 0.0
        for m in rows:
            keys = [_normalize(m.company_name), _normalize(m.company_name_normalized)]
            local = 0.0
            for k in keys:
                if k and k in token_blob:
                    local += 0.45
            if local > score:
                best = m
                score = min(local, 0.99)
        if best and score >= 0.45:
            return str(best.id), best.company_name, score, "sql-mandant-token-match", "matched"
        return None, None, None, "no_mandant_match", "unmatched"

    if entity_kind == "lieferant":
        rows = db.execute(select(Supplier).where(Supplier.deleted_at.is_(None))).scalars().all()
        best = None
        score = 0.0
        for s in rows:
            keys = [_normalize(s.name), _normalize(s.name_normalized), _normalize(s.email)]
            local = 0.0
            for k in keys:
                if k and k in token_blob:
                    local += 0.4
            if local > score:
                best = s
                score = min(local, 0.99)
        if best and score >= 0.4:
            return str(best.id), best.name, score, "sql-supplier-token-match", "matched"
        return None, None, None, "no_lieferant_match", "unmatched"

    return None, None, None, "entity_kind_unknown", "needs_review"


def preflight_mailbox(mailbox: str) -> dict[str, Any]:
    client = GraphMailClient()
    client.preflight(mailbox)
    return {"ok": True, "mailbox": mailbox, "detail": "Mailbox erreichbar und berechtigt"}


def run_mailbox_live_read_test(mailbox: str, *, top: int = 25) -> dict[str, Any]:
    started = time.perf_counter()
    client = GraphMailClient()
    folder_ids = client.resolve_allowed_folder_ids(mailbox)
    if not folder_ids:
        return {
            "mailbox": mailbox,
            "folder_id": None,
            "folder_path": None,
            "top": int(top),
            "duration_ms": int((time.perf_counter() - started) * 1000),
            "messages_read": 0,
            "with_attachments": 0,
        }
    folder_id = folder_ids[0]
    page = client.list_folder_messages_page(mailbox, folder_id=folder_id, top=min(max(int(top), 1), 100))
    messages = list(page.messages or [])
    with_attachments = sum(1 for msg in messages if bool(getattr(msg, "has_attachments", False)))
    duration_ms = int((time.perf_counter() - started) * 1000)
    return {
        "mailbox": mailbox,
        "folder_id": folder_id,
        "folder_path": None,
        "top": int(top),
        "duration_ms": duration_ms,
        "messages_read": len(messages),
        "with_attachments": with_attachments,
    }


def _ensure_run_live_state(*, run_id: UUID, mailbox: str, started_at: datetime | None = None) -> dict[str, Any]:
    key = str(run_id)
    with _RUN_LIVE_LOCK:
        state = _RUN_LIVE_LOG.get(key)
        if state is None:
            now = datetime.now(UTC)
            state = {
                "run_id": key,
                "mailbox": mailbox,
                "started_at": started_at or now,
                "first_mail_latency_ms": None,
                "last_event_at": now,
                "phase_reason": "starting_ingest",
                "currently_processing_message_id": None,
                "messages": {},
                "messages_read": 0,
            }
            _RUN_LIVE_LOG[key] = state
        return state


def _live_phase_reason(*, run_id: UUID, mailbox: str, reason: str) -> None:
    state = _ensure_run_live_state(run_id=run_id, mailbox=mailbox)
    with _RUN_LIVE_LOCK:
        state["phase_reason"] = reason
        state["last_event_at"] = datetime.now(UTC)


def _live_finish_run(*, run_id: UUID, mailbox: str, reason: str) -> None:
    state = _ensure_run_live_state(run_id=run_id, mailbox=mailbox)
    with _RUN_LIVE_LOCK:
        state["phase_reason"] = reason
        state["currently_processing_message_id"] = None
        state["last_event_at"] = datetime.now(UTC)


def _live_mail_upsert(
    *,
    run_id: UUID,
    mailbox: str,
    message_id: str,
    subject: str | None,
    sender: str | None,
    received_at: str | None,
    mail_state: str,
    in_stage: bool | None = None,
    stage_item_id: str | None = None,
    stage_match_reason: str | None = None,
) -> None:
    state = _ensure_run_live_state(run_id=run_id, mailbox=mailbox)
    now = datetime.now(UTC)
    with _RUN_LIVE_LOCK:
        messages = state["messages"]
        mail_row = messages.get(message_id) or {
            "message_id": message_id,
            "subject": subject,
            "sender": sender,
            "received_at": received_at,
            "mail_state": "pending",
            "last_step_at": now,
            "in_stage": None,
            "stage_item_id": None,
            "stage_match_reason": None,
            "checks": [
                {
                    "name": check_name,
                    "title": LIVE_CHECK_TITLES.get(check_name, check_name),
                    "status": "pending",
                    "percent": 0,
                    "detail": None,
                }
                for check_name in LIVE_CHECK_ORDER
            ],
        }
        mail_row["subject"] = subject
        mail_row["sender"] = sender
        mail_row["received_at"] = received_at
        mail_row["mail_state"] = mail_state
        mail_row["last_step_at"] = now
        if in_stage is not None:
            mail_row["in_stage"] = bool(in_stage)
        if stage_item_id is not None:
            mail_row["stage_item_id"] = stage_item_id
        if stage_match_reason is not None:
            mail_row["stage_match_reason"] = stage_match_reason
        messages[message_id] = mail_row
        state["last_event_at"] = now
        state["currently_processing_message_id"] = message_id
        state["messages_read"] = len(messages)
        if state.get("first_mail_latency_ms") is None and state.get("started_at"):
            state["first_mail_latency_ms"] = int((now - state["started_at"]).total_seconds() * 1000)


def _live_mail_check_update(
    *,
    run_id: UUID,
    mailbox: str,
    message_id: str,
    check_name: str,
    status: str,
    percent: int,
    detail: str | None = None,
) -> None:
    state = _ensure_run_live_state(run_id=run_id, mailbox=mailbox)
    now = datetime.now(UTC)
    with _RUN_LIVE_LOCK:
        row = state["messages"].get(message_id)
        if row is None:
            return
        checks = row.get("checks") or []
        for check in checks:
            if check.get("name") == check_name:
                check["status"] = status
                check["percent"] = max(0, min(100, int(percent)))
                check["detail"] = detail
                break
        row["last_step_at"] = now
        state["last_event_at"] = now
        state["currently_processing_message_id"] = message_id


def create_stage_run(db: Session, *, mailbox: str, mode: str = "full") -> MailStageRun:
    run = MailStageRun(mailbox=mailbox, status="queued", mode=mode)
    db.add(run)
    db.commit()
    db.refresh(run)
    _ensure_run_live_state(run_id=run.id, mailbox=mailbox, started_at=run.created_at)
    return run


def reset_staged_items_for_mailbox(db: Session, *, mailbox: str) -> int:
    staged_rows = db.execute(
        select(MailStageItem.id).where(
            MailStageItem.mailbox == mailbox,
            MailStageItem.deleted_at.is_(None),
            MailStageItem.processing_state == "staged",
        )
    ).all()
    staged_ids = [row[0] for row in staged_rows]
    if staged_ids:
        db.execute(
            delete(MailStageAttachment).where(
                MailStageAttachment.mail_stage_item_id.in_(staged_ids),
            )
        )
        db.execute(
            delete(MailStageItem).where(
                MailStageItem.id.in_(staged_ids),
            )
        )
    # Clean up historical soft-deleted rows as well, they block new inserts
    # due uq_mail_stage_items_mailbox_message.
    soft_deleted_rows = db.execute(
        select(MailStageItem.id).where(
            MailStageItem.mailbox == mailbox,
            MailStageItem.deleted_at.is_not(None),
        )
    ).all()
    soft_deleted_ids = [row[0] for row in soft_deleted_rows]
    if soft_deleted_ids:
        db.execute(
            delete(MailStageAttachment).where(
                MailStageAttachment.mail_stage_item_id.in_(soft_deleted_ids),
            )
        )
        db.execute(
            delete(MailStageItem).where(
                MailStageItem.id.in_(soft_deleted_ids),
            )
        )
    db.commit()
    return len(staged_ids)


def get_stage_run(db: Session, run_id: UUID) -> MailStageRun:
    run = db.get(MailStageRun, run_id)
    if not run or run.deleted_at is not None:
        raise ValueError("Stage run not found")
    return run


def _run_stale_info(run: MailStageRun, *, stale_after_seconds: int) -> tuple[bool, int]:
    if run.status != "running":
        return False, 0
    now = datetime.now(UTC)
    ref = run.updated_at or run.started_at or run.created_at
    if ref is None:
        return False, 0
    age_seconds = int(max(0.0, (now - ref).total_seconds()))
    return age_seconds >= max(30, int(stale_after_seconds)), age_seconds


def list_running_runs(
    db: Session,
    *,
    mailbox: str | None = None,
) -> list[MailStageRun]:
    stmt = select(MailStageRun).where(
        MailStageRun.deleted_at.is_(None),
        MailStageRun.status == "running",
    )
    if mailbox:
        stmt = stmt.where(MailStageRun.mailbox == mailbox)
    return db.execute(stmt.order_by(MailStageRun.created_at.asc())).scalars().all()


def get_latest_running_run(
    db: Session,
    *,
    mailbox: str | None = None,
) -> MailStageRun | None:
    rows = list_running_runs(db, mailbox=mailbox)
    if not rows:
        return None
    return rows[-1]


def cancel_running_runs(
    db: Session,
    *,
    mailbox: str | None = None,
    stale_only: bool = True,
    stale_after_seconds: int = RUN_STALE_AFTER_SECONDS_DEFAULT,
    reason: str = "stale_no_progress",
) -> dict[str, Any]:
    rows = list_running_runs(db, mailbox=mailbox)
    cancelled: list[str] = []
    for run in rows:
        is_stale, _ = _run_stale_info(run, stale_after_seconds=stale_after_seconds)
        if stale_only and not is_stale:
            continue
        run.status = "cancelled"
        run.finished_at = datetime.now(UTC)
        run.last_error = reason
        cancelled.append(str(run.id))
    if cancelled:
        db.commit()
    return {
        "ok": True,
        "stale_only": stale_only,
        "running_before": len(rows),
        "cancelled": len(cancelled),
        "cancelled_run_ids": cancelled,
    }


def build_run_live_log(*, run_id: UUID) -> dict[str, Any]:
    key = str(run_id)
    with _RUN_LIVE_LOCK:
        state = _RUN_LIVE_LOG.get(key)
        if state is None:
            return {
                "run_id": run_id,
                "mailbox": "",
                "started_at": None,
                "last_event_at": None,
                "elapsed_ms": 0,
                "first_mail_latency_ms": None,
                "mails_read": 0,
                "mails_per_second": 0.0,
                "currently_processing_message_id": None,
                "phase_reason": None,
                "items": [],
            }
        items = list(state["messages"].values())
        current_msg_id = state.get("currently_processing_message_id")
        items.sort(
            key=lambda row: (
                0 if row.get("message_id") == current_msg_id else 1,
                -int((row.get("last_step_at") or datetime.now(UTC)).timestamp()),
            )
        )
        start = state.get("started_at")
        last_event = state.get("last_event_at")
        elapsed_ms = int((last_event - start).total_seconds() * 1000) if start and last_event else 0
        mails_read = int(state.get("messages_read") or 0)
        mails_per_second = round((mails_read / max(1.0, elapsed_ms / 1000.0)), 3) if elapsed_ms > 0 else 0.0
        out_items: list[dict[str, Any]] = []
        for row in items:
            checks = row.get("checks") or []
            checks_done = sum(1 for c in checks if c.get("status") == "done")
            checks_total = len(checks)
            matching_percent = int((checks_done / checks_total) * 100) if checks_total else 0
            out_items.append(
                {
                    "message_id": row.get("message_id"),
                    "subject": row.get("subject"),
                    "sender": row.get("sender"),
                    "received_at": row.get("received_at"),
                    "mail_state": row.get("mail_state") or "pending",
                    "last_step_at": row.get("last_step_at"),
                    "in_stage": row.get("in_stage"),
                    "stage_item_id": row.get("stage_item_id"),
                    "stage_match_reason": row.get("stage_match_reason"),
                    "checks_done": checks_done,
                    "checks_total": checks_total,
                    "matching_percent": matching_percent,
                    "checks": checks,
                }
            )
        return {
            "run_id": run_id,
            "mailbox": state.get("mailbox") or "",
            "started_at": start,
            "last_event_at": last_event,
            "elapsed_ms": elapsed_ms,
            "first_mail_latency_ms": state.get("first_mail_latency_ms"),
            "mails_read": mails_read,
            "mails_per_second": mails_per_second,
            "currently_processing_message_id": current_msg_id,
            "phase_reason": state.get("phase_reason"),
            "items": out_items,
        }


def build_run_progress(db: Session, *, run_id: UUID) -> dict[str, Any]:
    run = get_stage_run(db, run_id)
    live = build_run_live_log(run_id=run_id)
    stale_after_seconds = RUN_STALE_AFTER_SECONDS_DEFAULT
    is_stale, stale_for_seconds = _run_stale_info(run, stale_after_seconds=stale_after_seconds)
    item_counts_rows = db.execute(
        select(MailStageItem.processing_state, func.count(MailStageItem.id))
        .where(
            MailStageItem.run_id == run.id,
            MailStageItem.deleted_at.is_(None),
        )
        .group_by(MailStageItem.processing_state)
    ).all()
    item_counts: dict[str, int] = {str(k): int(v) for k, v in item_counts_rows}
    total_items = int(sum(item_counts.values()))

    attachment_counts_rows = db.execute(
        select(MailStageAttachment.ocr_status, func.count(MailStageAttachment.id))
        .join(MailStageItem, MailStageAttachment.mail_stage_item_id == MailStageItem.id)
        .where(
            MailStageItem.run_id == run.id,
            MailStageItem.deleted_at.is_(None),
            MailStageAttachment.deleted_at.is_(None),
        )
        .group_by(MailStageAttachment.ocr_status)
    ).all()
    attachment_counts: dict[str, int] = {str(k): int(v) for k, v in attachment_counts_rows}
    attachment_total = int(sum(attachment_counts.values()))
    attachment_done = int(attachment_counts.get("done") or 0)
    attachment_failed = int(attachment_counts.get("failed") or 0)

    matched = int(
        db.execute(
            select(func.count(MailStageItem.id)).where(
                MailStageItem.run_id == run.id,
                MailStageItem.deleted_at.is_(None),
                MailStageItem.matching_status == "matched",
            )
        ).scalar_one()
        or 0
    )
    needs_review = int(
        db.execute(
            select(func.count(MailStageItem.id)).where(
                MailStageItem.run_id == run.id,
                MailStageItem.deleted_at.is_(None),
                MailStageItem.matching_status == "needs_review",
            )
        ).scalar_one()
        or 0
    )
    unmatched = int(
        db.execute(
            select(func.count(MailStageItem.id)).where(
                MailStageItem.run_id == run.id,
                MailStageItem.deleted_at.is_(None),
                MailStageItem.matching_status == "unmatched",
            )
        ).scalar_one()
        or 0
    )

    persisted = int((item_counts.get("matched_confirmed") or 0) + (item_counts.get("committed") or 0))
    upserted = int((run.total_inserted or 0) + (run.total_already_present or 0))
    discovery_total = int(max(run.total_messages_with_attachments or 0, upserted))
    current_phase = "queued"
    phase_reason = live.get("phase_reason")
    if run.status == "running":
        if run.processed_folders < run.total_folders:
            current_phase = "ingest"
            phase_reason = "reading_mailbox_folders_and_messages"
        elif attachment_total > 0 and attachment_done < attachment_total:
            current_phase = "ocr"
            phase_reason = "attachment_ocr_in_progress"
        elif matched + needs_review + unmatched > 0:
            current_phase = "matching"
            phase_reason = "matching_entities_and_documents"
        else:
            current_phase = "persist"
            phase_reason = "persisting_stage_and_archive"
        if is_stale:
            phase_reason = "stale_no_progress"
    elif run.status in {"done", "failed", "cancelled", "paused"}:
        current_phase = run.status
        phase_reason = run.last_error

    phases = {
        "discovery": {
            "processed": int(run.total_messages_seen or 0),
            "total": int(run.total_messages_seen or 0),
            "failed": int(run.total_failed or 0),
            "remaining": 0,
        },
        "upsert": {
            "processed": upserted,
            "total": discovery_total,
            "failed": int(run.total_failed or 0),
            "remaining": max(0, discovery_total - upserted),
        },
        "ocr": {
            "processed": attachment_done,
            "total": attachment_total,
            "failed": attachment_failed,
            "remaining": max(0, attachment_total - attachment_done - attachment_failed),
        },
        "matching": {
            "processed": matched + needs_review + unmatched,
            "total": total_items,
            "failed": 0,
            "remaining": max(0, total_items - (matched + needs_review + unmatched)),
        },
        "persist": {
            "processed": persisted,
            "total": total_items,
            "failed": 0,
            "remaining": max(0, total_items - persisted),
        },
    }
    return {
        "run_id": run.id,
        "mailbox": run.mailbox,
        "status": run.status,
        "current_phase": current_phase,
        "phase_reason": phase_reason,
        "last_progress_at": live.get("last_event_at") or run.updated_at,
        "is_stale": is_stale,
        "stale_for_seconds": stale_for_seconds,
        "phases": phases,
        "counters": {
            "messages_seen": int(run.total_messages_seen or 0),
            "messages_with_attachments": int(run.total_messages_with_attachments or 0),
            "inserted": int(run.total_inserted or 0),
            "already_present": int(run.total_already_present or 0),
            "failed": int(run.total_failed or 0),
            "folders_processed": int(run.processed_folders or 0),
            "folders_total": int(run.total_folders or 0),
        },
        "item_counts": item_counts,
        "attachment_counts": attachment_counts,
    }


def update_run_status(db: Session, *, run_id: UUID, status: str) -> MailStageRun:
    if status not in RUN_STATUSES:
        raise ValueError("Unsupported run status")
    run = get_stage_run(db, run_id)
    run.status = status
    if status == "running" and run.started_at is None:
        run.started_at = datetime.now(UTC)
    if status == "running":
        run.last_error = None
    if status in {"done", "failed", "cancelled"}:
        run.finished_at = datetime.now(UTC)
    db.commit()
    db.refresh(run)
    return run


def run_stage_ingestion_full(db: Session, *, run_id: UUID, top: int = 100) -> MailStageRun:
    max_messages = max(1, min(int(top), 200))
    page_size = max(1, min(max_messages, 50))
    run = get_stage_run(db, run_id)
    if run.status in {"done", "cancelled"}:
        return run
    run.status = "running"
    run.started_at = run.started_at or datetime.now(UTC)
    db.commit()
    _ensure_runtime_document_types(db)
    db.commit()
    _ensure_run_live_state(run_id=run.id, mailbox=run.mailbox, started_at=run.started_at)
    _live_phase_reason(run_id=run.id, mailbox=run.mailbox, reason="starting_ingest")

    client = GraphMailClient()
    mailbox_state = get_or_create_mailbox_state(db, mailbox=run.mailbox)
    mailbox_state.last_run_started_at = datetime.now(UTC)
    mailbox_state.last_run_status = "running"
    db.commit()

    delta_since = None
    if run.mode in {"delta", "cron"}:
        delta_since = _parse_received(mailbox_state.last_seen_received_at)

    _live_phase_reason(run_id=run.id, mailbox=run.mailbox, reason="resolving_allowed_folders")
    allowed_folder_ids, folder_paths = _allowed_folder_scope(client, run.mailbox)
    if not allowed_folder_ids:
        run.status = "failed"
        run.last_error = "No folders matched configured allowlist scope"
        run.finished_at = datetime.now(UTC)
        db.commit()
        db.refresh(run)
        _live_finish_run(run_id=run.id, mailbox=run.mailbox, reason="failed_no_allowed_folders")
        return run
    run.total_folders = len(allowed_folder_ids)
    db.commit()

    try:
        start_idx = 0
        if run.current_folder_id and run.current_folder_id in allowed_folder_ids:
            start_idx = allowed_folder_ids.index(run.current_folder_id)

        for idx in range(start_idx, len(allowed_folder_ids)):
            if int(run.total_messages_seen or 0) >= max_messages:
                break
            if int(run.total_messages_with_attachments or 0) >= max_messages:
                break
            run = get_stage_run(db, run_id)
            if run.status in {"paused", "cancelled"}:
                _live_finish_run(run_id=run.id, mailbox=run.mailbox, reason=f"run_{run.status}")
                return run

            folder_id = allowed_folder_ids[idx]
            folder_path = folder_paths.get(folder_id) or folder_id
            run.current_folder_id = folder_id
            run.current_folder_name = folder_path.split("/")[-1] if folder_path else folder_id
            db.commit()

            next_link = run.next_link if run.current_folder_id == folder_id else None
            while True:
                if int(run.total_messages_seen or 0) >= max_messages:
                    break
                if int(run.total_messages_with_attachments or 0) >= max_messages:
                    break
                run = get_stage_run(db, run_id)
                if run.status in {"paused", "cancelled"}:
                    _live_finish_run(run_id=run.id, mailbox=run.mailbox, reason=f"run_{run.status}")
                    return run

                _live_phase_reason(run_id=run.id, mailbox=run.mailbox, reason=f"reading_folder:{folder_path}")
                page = client.list_folder_messages_page(
                    run.mailbox,
                    folder_id=folder_id,
                    top=page_size,
                    next_link=next_link,
                )
                page_messages = list(page.messages or [])
                page_messages.sort(
                    key=lambda msg: (
                        _invoice_priority_hint(msg.subject, msg.sender_email or msg.sender_name),
                        (_parse_received(msg.received_at).timestamp() if _parse_received(msg.received_at) else 0),
                    ),
                    reverse=True,
                )
                if not page_messages and not next_link:
                    break

                for msg in page_messages:
                    if int(run.total_messages_seen or 0) >= max_messages:
                        run.next_link = None
                        run.current_folder_id = None
                        run.current_folder_name = None
                        _live_phase_reason(
                            run_id=run.id,
                            mailbox=run.mailbox,
                            reason=f"batch_limit_seen_reached:{max_messages}",
                        )
                        next_link = None
                        break
                    msg_received_dt = _parse_received(msg.received_at)
                    if delta_since and msg_received_dt and msg_received_dt <= delta_since:
                        continue
                    run.total_messages_seen += 1
                    _live_mail_upsert(
                        run_id=run.id,
                        mailbox=run.mailbox,
                        message_id=msg.id,
                        subject=msg.subject,
                        sender=msg.sender_email or msg.sender_name,
                        received_at=msg.received_at,
                        mail_state="email_read",
                    )
                    if msg.received_at:
                        run.last_message_received_at = msg.received_at
                    if not msg.has_attachments:
                        _live_mail_check_update(
                            run_id=run.id,
                            mailbox=run.mailbox,
                            message_id=msg.id,
                            check_name="attachment_fetch",
                            status="skipped",
                            percent=100,
                            detail="mail_has_no_attachments",
                        )
                        _live_mail_upsert(
                            run_id=run.id,
                            mailbox=run.mailbox,
                            message_id=msg.id,
                            subject=msg.subject,
                            sender=msg.sender_email or msg.sender_name,
                            received_at=msg.received_at,
                            mail_state="ignored_no_attachments",
                        )
                        continue
                    if int(run.total_messages_with_attachments or 0) >= max_messages:
                        run.next_link = None
                        run.current_folder_id = None
                        run.current_folder_name = None
                        _live_phase_reason(
                            run_id=run.id,
                            mailbox=run.mailbox,
                            reason=f"batch_limit_reached:{max_messages}",
                        )
                        next_link = None
                        break
                    run.total_messages_with_attachments += 1

                    try:
                        _live_mail_check_update(
                            run_id=run.id,
                            mailbox=run.mailbox,
                            message_id=msg.id,
                            check_name="stage_lookup",
                            status="running",
                            percent=15,
                            detail="checking_stage_by_mailbox_and_message_id",
                        )
                        existing = db.execute(
                            select(MailStageItem)
                            .where(
                                MailStageItem.mailbox == run.mailbox,
                                MailStageItem.message_id == msg.id,
                                MailStageItem.deleted_at.is_(None),
                            )
                            .order_by(MailStageItem.created_at.desc())
                            .limit(1)
                        ).scalar_one_or_none()
                        _live_mail_upsert(
                            run_id=run.id,
                            mailbox=run.mailbox,
                            message_id=msg.id,
                            subject=msg.subject,
                            sender=msg.sender_email or msg.sender_name,
                            received_at=msg.received_at,
                            mail_state="stage_checked",
                            in_stage=bool(existing),
                            stage_item_id=str(existing.id) if existing else None,
                            stage_match_reason="already_in_stage" if existing else "new_stage_item",
                        )
                        _live_mail_check_update(
                            run_id=run.id,
                            mailbox=run.mailbox,
                            message_id=msg.id,
                            check_name="stage_lookup",
                            status="done",
                            percent=100,
                            detail="already_in_stage" if existing else "new_stage_item",
                        )
                        _live_mail_check_update(
                            run_id=run.id,
                            mailbox=run.mailbox,
                            message_id=msg.id,
                            check_name="attachment_fetch",
                            status="running",
                            percent=30,
                            detail="loading_attachments_from_graph",
                        )
                        raw_attachment_meta = client.list_attachments(run.mailbox, msg.id)
                        non_inline_attachment_meta = [a for a in raw_attachment_meta if not a.is_inline]
                        _live_mail_check_update(
                            run_id=run.id,
                            mailbox=run.mailbox,
                            message_id=msg.id,
                            check_name="attachment_fetch",
                            status="done",
                            percent=100,
                            detail=f"attachments_loaded:{len(non_inline_attachment_meta)}",
                        )
                        already_archived = _is_already_archived_mailbox_message(
                            db,
                            mailbox=run.mailbox,
                            message_id=msg.id,
                        )
                        if existing and existing.processing_state != "staged":
                            existing.run_id = run.id
                            existing.source_folder_id = folder_id
                            existing.source_folder_path = folder_path
                            existing.source_folder_name = folder_path.split("/")[-1] if folder_path else folder_id
                            existing.graph_parent_folder_id = msg.parent_folder_id or folder_id
                            existing.subject = msg.subject
                            existing.sender_name = msg.sender_name
                            existing.sender_email = msg.sender_email
                            existing.received_at = msg.received_at
                            existing.sent_at = msg.sent_at
                            existing.body_preview = msg.body_preview
                            run.total_already_present += 1
                            _live_mail_upsert(
                                run_id=run.id,
                                mailbox=run.mailbox,
                                message_id=msg.id,
                                subject=msg.subject,
                                sender=msg.sender_email or msg.sender_name,
                                received_at=msg.received_at,
                                mail_state="skipped_already_processed",
                                in_stage=False,
                                stage_item_id=str(existing.id),
                                stage_match_reason=f"processing_state:{existing.processing_state}",
                            )
                            _live_mail_check_update(
                                run_id=run.id,
                                mailbox=run.mailbox,
                                message_id=msg.id,
                                check_name="doc_classification",
                                status="skipped",
                                percent=100,
                                detail=f"skipped_already_processed:{existing.processing_state}",
                            )
                            _live_mail_check_update(
                                run_id=run.id,
                                mailbox=run.mailbox,
                                message_id=msg.id,
                                check_name="entity_match",
                                status="skipped",
                                percent=100,
                                detail=f"skipped_already_processed:{existing.processing_state}",
                            )
                            continue
                        if existing and existing.processing_state == "staged" and already_archived:
                            existing.processing_state = "discarded"
                            existing.matching_status = "duplicate"
                            run.total_already_present += 1
                            _live_mail_upsert(
                                run_id=run.id,
                                mailbox=run.mailbox,
                                message_id=msg.id,
                                subject=msg.subject,
                                sender=msg.sender_email or msg.sender_name,
                                received_at=msg.received_at,
                                mail_state="staged_duplicate_already_archived",
                                in_stage=False,
                                stage_item_id=str(existing.id),
                                stage_match_reason="already_in_archive",
                            )
                            _live_mail_check_update(
                                run_id=run.id,
                                mailbox=run.mailbox,
                                message_id=msg.id,
                                check_name="doc_classification",
                                status="skipped",
                                percent=100,
                                detail="staged_duplicate_already_archived",
                            )
                            _live_mail_check_update(
                                run_id=run.id,
                                mailbox=run.mailbox,
                                message_id=msg.id,
                                check_name="entity_match",
                                status="skipped",
                                percent=100,
                                detail="staged_duplicate_already_archived",
                            )
                            continue
                        if not existing and already_archived:
                            run.total_already_present += 1
                            _live_mail_upsert(
                                run_id=run.id,
                                mailbox=run.mailbox,
                                message_id=msg.id,
                                subject=msg.subject,
                                sender=msg.sender_email or msg.sender_name,
                                received_at=msg.received_at,
                                mail_state="skipped_already_archived",
                                in_stage=False,
                                stage_match_reason="already_in_archive",
                            )
                            _live_mail_check_update(
                                run_id=run.id,
                                mailbox=run.mailbox,
                                message_id=msg.id,
                                check_name="doc_classification",
                                status="skipped",
                                percent=100,
                                detail="skipped_already_archived",
                            )
                            _live_mail_check_update(
                                run_id=run.id,
                                mailbox=run.mailbox,
                                message_id=msg.id,
                                check_name="entity_match",
                                status="skipped",
                                percent=100,
                                detail="skipped_already_archived",
                            )
                            continue
                        if existing:
                            existing.run_id = run.id
                            existing.source_folder_id = folder_id
                            existing.source_folder_path = folder_path
                            existing.source_folder_name = folder_path.split("/")[-1] if folder_path else folder_id
                            existing.graph_parent_folder_id = msg.parent_folder_id or folder_id
                            existing.subject = msg.subject
                            existing.sender_name = msg.sender_name
                            existing.sender_email = msg.sender_email
                            existing.received_at = msg.received_at
                            existing.sent_at = msg.sent_at
                            existing.body_preview = msg.body_preview
                            existing.signature_text = _extract_signature(msg.body_preview)
                            if _attachment_row_count(db, item_id=existing.id) == 0 and non_inline_attachment_meta:
                                repair_stats = _ingest_stage_item_attachments(
                                    db,
                                    client=client,
                                    item=existing,
                                    attachment_meta=raw_attachment_meta,
                                )
                                run.total_failed += int(repair_stats["failed"])
                            else:
                                persisted_count = _attachment_row_count(db, item_id=existing.id)
                                existing.attachment_count = persisted_count
                                existing.has_attachments = persisted_count > 0
                            if run.mode == "full" and existing.processing_state == "staged" and not _has_manual_override(existing):
                                # Clear stale prematch from prior runs before recomputing.
                                existing.prematch_entity_id = None
                                existing.prematch_label = None
                                existing.prematch_confidence = None
                                existing.prematch_reason = None
                                existing.matching_status = "unmatched"
                                existing.matching_score = None
                                existing.matching_quality = None
                                _live_mail_check_update(
                                    run_id=run.id,
                                    mailbox=run.mailbox,
                                    message_id=msg.id,
                                    check_name="doc_classification",
                                    status="running",
                                    percent=50,
                                    detail="recomputing_classification",
                                )
                                attachment_names = [a.name for a in non_inline_attachment_meta if a.name]
                                recipient_hints = _extract_recipient_hints(msg.body_preview)
                                identity_result = _apply_identity_first_resolution(
                                    db,
                                    item=existing,
                                    sender_email=msg.sender_email,
                                    sender_name=msg.sender_name,
                                    subject=msg.subject,
                                    body_preview=msg.body_preview,
                                    signature_text=existing.signature_text,
                                    attachment_names=attachment_names,
                                    recipient_hints=recipient_hints,
                                )
                                classification, cls_source = _resolve_message_classification(
                                    db,
                                    subject=msg.subject,
                                    sender_email=msg.sender_email,
                                    sender_name=msg.sender_name,
                                    body_preview=msg.body_preview,
                                    attachment_names=attachment_names,
                                    locked_entity_kind=identity_result.get("identity_kind"),
                                )
                                existing.classification_type = classification
                                if identity_result.get("state") != "resolved":
                                    existing.entity_kind = _entity_from_classification(classification)
                                _live_mail_check_update(
                                    run_id=run.id,
                                    mailbox=run.mailbox,
                                    message_id=msg.id,
                                    check_name="doc_classification",
                                    status="done",
                                    percent=100,
                                    detail=f"classification:{classification} ({cls_source})",
                                )
                                _live_mail_check_update(
                                    run_id=run.id,
                                    mailbox=run.mailbox,
                                    message_id=msg.id,
                                    check_name="entity_match",
                                    status="running",
                                    percent=60,
                                    detail="identity_first_resolution",
                                )
                                if identity_result.get("identity_kind") in {"subunternehmer", "lieferant"} and classification in {
                                    "subcontractor_invoice",
                                    "supplier_invoice",
                                }:
                                    classification = (
                                        "subcontractor_invoice"
                                        if identity_result.get("identity_kind") == "subunternehmer"
                                        else "supplier_invoice"
                                    )
                                    existing.classification_type = classification
                                reasons_payload = dict(existing.matching_reasons or {})
                                reasons_payload["classification_source"] = cls_source
                                existing.matching_reasons = reasons_payload
                                existing_attachments = list_stage_attachments(db, existing.id)
                                _live_mail_check_update(
                                    run_id=run.id,
                                    mailbox=run.mailbox,
                                    message_id=msg.id,
                                    check_name="ocr",
                                    status="running",
                                    percent=70,
                                    detail="analyzing_existing_attachments",
                                )
                                _live_mail_check_update(
                                    run_id=run.id,
                                    mailbox=run.mailbox,
                                    message_id=msg.id,
                                    check_name="ocr_enrichment",
                                    status="running",
                                    percent=70,
                                    detail="running_ocr_enrichment",
                                )
                                enrich_stats = _run_item_attachment_enrichment(db, item=existing, force=True)
                                _live_mail_check_update(
                                    run_id=run.id,
                                    mailbox=run.mailbox,
                                    message_id=msg.id,
                                    check_name="ocr",
                                    status="done",
                                    percent=100,
                                    detail=f"attachments_stored:{len(existing_attachments)}",
                                )
                                _live_mail_check_update(
                                    run_id=run.id,
                                    mailbox=run.mailbox,
                                    message_id=msg.id,
                                    check_name="ocr_enrichment",
                                    status="done" if enrich_stats["ready"] else "running",
                                    percent=100 if enrich_stats["ready"] else 85,
                                    detail=f"done={enrich_stats['done']}/{enrich_stats['total']} failed={enrich_stats['failed']}",
                                )
                                _recompute_item_matching(db, existing)
                                _live_mail_check_update(
                                    run_id=run.id,
                                    mailbox=run.mailbox,
                                    message_id=msg.id,
                                    check_name="entity_match",
                                    status="done",
                                    percent=100,
                                    detail=existing.prematch_reason or existing.matching_status,
                                )
                            elif run.mode == "full" and existing.processing_state == "staged" and _has_manual_override(existing):
                                _live_mail_check_update(
                                    run_id=run.id,
                                    mailbox=run.mailbox,
                                    message_id=msg.id,
                                    check_name="doc_classification",
                                    status="skipped",
                                    percent=100,
                                    detail="manual_override_locked",
                                )
                                _live_mail_check_update(
                                    run_id=run.id,
                                    mailbox=run.mailbox,
                                    message_id=msg.id,
                                    check_name="entity_match",
                                    status="skipped",
                                    percent=100,
                                    detail="manual_override_locked",
                                )
                            run.total_already_present += 1
                            _live_mail_upsert(
                                run_id=run.id,
                                mailbox=run.mailbox,
                                message_id=msg.id,
                                subject=msg.subject,
                                sender=msg.sender_email or msg.sender_name,
                                received_at=msg.received_at,
                                mail_state="already_in_stage",
                            )
                            continue

                        attachment_names = [a.name for a in non_inline_attachment_meta if a.name]
                        _live_mail_check_update(
                            run_id=run.id,
                            mailbox=run.mailbox,
                            message_id=msg.id,
                            check_name="doc_classification",
                            status="running",
                            percent=50,
                            detail="classifying_message",
                        )
                        classification, cls_source = _resolve_message_classification(
                            db,
                            subject=msg.subject,
                            sender_email=msg.sender_email,
                            sender_name=msg.sender_name,
                            body_preview=msg.body_preview,
                            attachment_names=attachment_names,
                            locked_entity_kind=None,
                        )
                        entity_kind = _entity_from_classification(classification)
                        _live_mail_check_update(
                            run_id=run.id,
                            mailbox=run.mailbox,
                            message_id=msg.id,
                            check_name="doc_classification",
                            status="done",
                            percent=100,
                            detail=f"classification:{classification} ({cls_source})",
                        )
                        signature = _extract_signature(msg.body_preview)
                        recipient_hints = _extract_recipient_hints(msg.body_preview)
                        _live_mail_check_update(
                            run_id=run.id,
                            mailbox=run.mailbox,
                            message_id=msg.id,
                            check_name="entity_match",
                            status="running",
                            percent=60,
                            detail="identity_first_resolution",
                        )
                        item_stub = MailStageItem(
                            mailbox=run.mailbox,
                            message_id=msg.id,
                            subject=msg.subject,
                            sender_name=msg.sender_name,
                            sender_email=msg.sender_email,
                            body_preview=msg.body_preview,
                            signature_text=signature,
                            classification_type=classification,
                            entity_kind=entity_kind,
                            matching_status="needs_review",
                        )
                        identity_result = _apply_identity_first_resolution(
                            db,
                            item=item_stub,
                            sender_email=msg.sender_email,
                            sender_name=msg.sender_name,
                            subject=msg.subject,
                            body_preview=msg.body_preview,
                            signature_text=signature,
                            attachment_names=attachment_names,
                            recipient_hints=recipient_hints,
                        )
                        if identity_result.get("identity_kind") in {"subunternehmer", "lieferant"} and classification in {
                            "subcontractor_invoice",
                            "supplier_invoice",
                        }:
                            classification = (
                                "subcontractor_invoice"
                                if identity_result.get("identity_kind") == "subunternehmer"
                                else "supplier_invoice"
                            )
                            cls_source = f"{cls_source}+identity_lock"
                        entity_kind = item_stub.entity_kind
                        prematch_entity_id = item_stub.prematch_entity_id
                        prematch_label = item_stub.prematch_label
                        prematch_confidence = item_stub.prematch_confidence
                        prematch_reason = item_stub.prematch_reason
                        matching_status = item_stub.matching_status
                        matching_reasons = item_stub.matching_reasons
                        matching_reasons = dict(matching_reasons or {})
                        matching_reasons["classification_source"] = cls_source
                        _live_mail_check_update(
                            run_id=run.id,
                            mailbox=run.mailbox,
                            message_id=msg.id,
                            check_name="entity_match",
                            status="done",
                            percent=100,
                            detail=prematch_reason or matching_status,
                        )

                        item = MailStageItem(
                            run_id=run.id,
                            mailbox=run.mailbox,
                            message_id=msg.id,
                            internet_message_id=msg.internet_message_id,
                            source_folder_id=folder_id,
                            source_folder_name=folder_path.split("/")[-1] if folder_path else folder_id,
                            source_folder_path=folder_path,
                            graph_parent_folder_id=msg.parent_folder_id or folder_id,
                            subject=msg.subject,
                            sender_name=msg.sender_name,
                            sender_email=msg.sender_email,
                            received_at=msg.received_at,
                            sent_at=msg.sent_at,
                            body_preview=msg.body_preview,
                            signature_text=signature,
                            classification_type=classification,
                            entity_kind=entity_kind,
                            prematch_entity_id=prematch_entity_id,
                            prematch_label=prematch_label,
                            prematch_confidence=prematch_confidence,
                            prematch_reason=prematch_reason,
                            matching_status=matching_status,
                            matching_score=prematch_confidence,
                            matching_quality=_quality_from_score(prematch_confidence),
                            matching_reasons=matching_reasons or {"initial_prematch_reason": prematch_reason},
                            has_attachments=False,
                            attachment_count=0,
                            processing_state="staged",
                        )
                        db.add(item)
                        db.flush()
                        _live_mail_check_update(
                            run_id=run.id,
                            mailbox=run.mailbox,
                            message_id=msg.id,
                            check_name="persist",
                            status="running",
                            percent=75,
                            detail="persisting_stage_item",
                        )

                        _live_mail_check_update(
                            run_id=run.id,
                            mailbox=run.mailbox,
                            message_id=msg.id,
                            check_name="ocr",
                            status="running",
                            percent=80,
                            detail="storing_attachment_payloads",
                        )
                        ingest_stats = _ingest_stage_item_attachments(
                            db,
                            client=client,
                            item=item,
                            attachment_meta=raw_attachment_meta,
                        )
                        _live_mail_check_update(
                            run_id=run.id,
                            mailbox=run.mailbox,
                            message_id=msg.id,
                            check_name="ocr",
                            status="done",
                            percent=100,
                            detail=f"attachments_stored:{int(ingest_stats['stored'])}",
                        )
                        _live_mail_check_update(
                            run_id=run.id,
                            mailbox=run.mailbox,
                            message_id=msg.id,
                            check_name="ocr_enrichment",
                            status="running",
                            percent=75,
                            detail="processing_attachment_ocr",
                        )
                        enrich_stats = _run_item_attachment_enrichment(db, item=item, force=False)
                        _live_mail_check_update(
                            run_id=run.id,
                            mailbox=run.mailbox,
                            message_id=msg.id,
                            check_name="ocr_enrichment",
                            status="done" if enrich_stats["ready"] else "running",
                            percent=100 if enrich_stats["ready"] else 85,
                            detail=f"done={enrich_stats['done']}/{enrich_stats['total']} failed={enrich_stats['failed']}",
                        )
                        run.total_failed += int(ingest_stats["failed"])

                        run.total_inserted += 1
                        _live_mail_check_update(
                            run_id=run.id,
                            mailbox=run.mailbox,
                            message_id=msg.id,
                            check_name="persist",
                            status="done",
                            percent=100,
                            detail=f"stage_item_id:{item.id}",
                        )
                        _live_mail_upsert(
                            run_id=run.id,
                            mailbox=run.mailbox,
                            message_id=msg.id,
                            subject=msg.subject,
                            sender=msg.sender_email or msg.sender_name,
                            received_at=msg.received_at,
                            mail_state="ready_for_review" if enrich_stats["ready"] else "ocr_processing",
                            in_stage=True,
                            stage_item_id=str(item.id),
                            stage_match_reason=(
                                "new_stage_item_ocr_ready" if enrich_stats["ready"] else "new_stage_item_waiting_ocr"
                            ),
                        )
                    except IntegrityError:
                        db.rollback()
                        run = get_stage_run(db, run_id)
                        run.total_messages_seen += 1
                        run.total_messages_with_attachments += 1
                        run.total_already_present += 1
                        _live_mail_upsert(
                            run_id=run.id,
                            mailbox=run.mailbox,
                            message_id=msg.id,
                            subject=msg.subject,
                            sender=msg.sender_email or msg.sender_name,
                            received_at=msg.received_at,
                            mail_state="already_in_stage",
                        )
                        db.commit()
                    except Exception as exc:  # noqa: BLE001
                        db.rollback()
                        run = get_stage_run(db, run_id)
                        run.total_messages_seen += 1
                        run.total_messages_with_attachments += 1
                        run.total_failed += 1
                        run.last_error = str(exc)[:2000]
                        _live_mail_upsert(
                            run_id=run.id,
                            mailbox=run.mailbox,
                            message_id=msg.id,
                            subject=msg.subject,
                            sender=msg.sender_email or msg.sender_name,
                            received_at=msg.received_at,
                            mail_state="failed",
                        )
                        for check_name in LIVE_CHECK_ORDER:
                            _live_mail_check_update(
                                run_id=run.id,
                                mailbox=run.mailbox,
                                message_id=msg.id,
                                check_name=check_name,
                                status="failed",
                                percent=100 if check_name in {"stage_lookup", "attachment_fetch"} else 0,
                                detail=str(exc)[:300],
                            )
                        db.commit()
                    else:
                        db.commit()

                next_link = page.next_link
                if int(run.total_messages_seen or 0) >= max_messages:
                    next_link = None
                if int(run.total_messages_with_attachments or 0) >= max_messages:
                    next_link = None
                run.next_link = next_link
                db.commit()
                if next_link:
                    continue
                break

            run.next_link = None
            run.processed_folders = max(run.processed_folders, idx + 1)
            db.commit()

        run.status = "done"
        run.finished_at = datetime.now(UTC)
        run.next_link = None
        if run.last_message_received_at:
            mailbox_state = get_or_create_mailbox_state(db, mailbox=run.mailbox)
            previous_dt = _parse_received(mailbox_state.last_seen_received_at)
            current_dt = _parse_received(run.last_message_received_at)
            if current_dt and (not previous_dt or current_dt > previous_dt):
                mailbox_state.last_seen_received_at = run.last_message_received_at
            mailbox_state.last_run_finished_at = datetime.now(UTC)
            mailbox_state.last_run_status = "done"
            mailbox_state.last_run_error = None
            if mailbox_state.cron_enabled:
                mailbox_state.next_run_at = datetime.now(UTC) + timedelta(minutes=max(1, mailbox_state.cron_interval_minutes))
        db.commit()
        db.refresh(run)
        _live_finish_run(run_id=run.id, mailbox=run.mailbox, reason="done")
        return run
    except Exception as exc:  # noqa: BLE001
        run = get_stage_run(db, run_id)
        run.status = "failed"
        run.last_error = str(exc)[:2000]
        run.finished_at = datetime.now(UTC)
        mailbox_state = get_or_create_mailbox_state(db, mailbox=run.mailbox)
        mailbox_state.last_run_finished_at = datetime.now(UTC)
        mailbox_state.last_run_status = "failed"
        mailbox_state.last_run_error = str(exc)[:2000]
        db.commit()
        db.refresh(run)
        _live_finish_run(run_id=run.id, mailbox=run.mailbox, reason="failed")
        return run


def scan_mailbox_stage1(db: Session, *, mailbox: str, folder: str = "inbox", top: int = 50) -> dict[str, Any]:
    del folder
    run = create_stage_run(db, mailbox=mailbox, mode="compat")
    run = run_stage_ingestion_full(db, run_id=run.id, top=top)
    return {
        "scanned": run.total_messages_with_attachments,
        "inserted": run.total_inserted,
        "skipped_existing_messages": run.total_already_present,
        "mailbox": run.mailbox,
    }


def build_reconciliation(db: Session, *, mailbox: str, top: int = 200) -> dict[str, Any]:
    client = GraphMailClient()
    allowed_folder_ids, folder_paths = _allowed_folder_scope(client, mailbox)
    graph_total_messages = 0
    graph_messages_with_attachments = 0
    for folder_id in allowed_folder_ids:
        next_link = None
        while True:
            page = client.list_folder_messages_page(
                mailbox,
                folder_id=folder_id,
                top=top,
                next_link=next_link,
            )
            graph_total_messages += len(page.messages)
            graph_messages_with_attachments += sum(1 for m in page.messages if m.has_attachments)
            next_link = page.next_link
            if not next_link:
                break

    stage_total_items = (
        db.execute(
            select(func.count(MailStageItem.id)).where(
                MailStageItem.mailbox == mailbox,
                MailStageItem.deleted_at.is_(None),
                MailStageItem.source_folder_id.in_(allowed_folder_ids) if allowed_folder_ids else True,
            )
        ).scalar_one()
        or 0
    )
    stage_total_attachments = (
        db.execute(
            select(func.count(MailStageAttachment.id))
            .join(MailStageItem, MailStageAttachment.mail_stage_item_id == MailStageItem.id)
            .where(
                MailStageItem.mailbox == mailbox,
                MailStageItem.deleted_at.is_(None),
                MailStageAttachment.deleted_at.is_(None),
                MailStageItem.source_folder_id.in_(allowed_folder_ids) if allowed_folder_ids else True,
            )
        ).scalar_one()
        or 0
    )
    duplicate_stage_attachments = (
        db.execute(
            select(func.count(MailStageAttachment.id)).where(
                MailStageAttachment.deleted_at.is_(None),
                MailStageAttachment.is_duplicate.is_(True),
            )
        ).scalar_one()
        or 0
    )

    return {
        "mailbox": mailbox,
        "graph_total_messages": graph_total_messages,
        "graph_messages_with_attachments": graph_messages_with_attachments,
        "stage_total_items": int(stage_total_items),
        "stage_total_attachments": int(stage_total_attachments),
        "missing_messages_with_attachments": max(0, graph_messages_with_attachments - int(stage_total_items)),
        "duplicate_stage_attachments": int(duplicate_stage_attachments),
        "scope_folder_ids": allowed_folder_ids,
        "scope_folder_paths": [folder_paths.get(fid, fid) for fid in allowed_folder_ids],
    }


def list_stage_items(
    db: Session,
    *,
    q: str | None = None,
    classification_type: str | None = None,
    entity_kind: str | None = None,
    matching_status: str | None = None,
    source_folder_id: str | None = None,
    run_id: UUID | None = None,
    include_processed: bool = False,
    limit: int = 200,
    offset: int = 0,
) -> list[MailStageItem]:
    stmt = select(MailStageItem).where(MailStageItem.deleted_at.is_(None))
    if not include_processed:
        stmt = stmt.where(MailStageItem.processing_state == "staged")
    # Do not apply mailbox allowlist to already staged records.
    # The allowlist is for ingestion scope; the review list must show all staged items.
    if classification_type:
        normalized = _effective_doc_type_code(classification_type)
        aliases = _classification_aliases(normalized)
        stmt = stmt.where(MailStageItem.classification_type.in_(aliases))
    if entity_kind:
        stmt = stmt.where(MailStageItem.entity_kind == entity_kind)
    if matching_status:
        stmt = stmt.where(MailStageItem.matching_status == matching_status)
    if source_folder_id:
        stmt = stmt.where(MailStageItem.source_folder_id == source_folder_id)
    if run_id:
        stmt = stmt.where(MailStageItem.run_id == run_id)
    if q and q.strip():
        needle = f"%{q.strip()}%"
        stmt = stmt.where(
            or_(
                MailStageItem.subject.ilike(needle),
                MailStageItem.sender_name.ilike(needle),
                MailStageItem.sender_email.ilike(needle),
                MailStageItem.body_preview.ilike(needle),
                MailStageItem.prematch_label.ilike(needle),
                MailStageItem.source_folder_name.ilike(needle),
            )
        )
    stmt = stmt.order_by(MailStageItem.created_at.desc()).offset(max(0, offset)).limit(max(1, min(limit, 1000)))
    rows = db.execute(stmt).scalars().all()
    item_ids = [row.id for row in rows]
    attachment_rows: list[tuple[UUID, str]] = []
    attachment_entities_by_item: dict[UUID, list[MailStageAttachment]] = {}
    if item_ids:
        attachment_rows = db.execute(
            select(MailStageAttachment.mail_stage_item_id, MailStageAttachment.ocr_status).where(
                MailStageAttachment.mail_stage_item_id.in_(item_ids),
                MailStageAttachment.deleted_at.is_(None),
            )
        ).all()
        attachment_entities = db.execute(
            select(MailStageAttachment).where(
                MailStageAttachment.mail_stage_item_id.in_(item_ids),
                MailStageAttachment.deleted_at.is_(None),
            )
        ).scalars().all()
        for att in attachment_entities:
            attachment_entities_by_item.setdefault(att.mail_stage_item_id, []).append(att)
    attachment_status_by_item: dict[UUID, list[str]] = {}
    for item_id, ocr_status in attachment_rows:
        attachment_status_by_item.setdefault(item_id, []).append(str(ocr_status or "queued"))

    latest_events_by_item: dict[UUID, MailStageActionEvent] = {}
    if item_ids:
        event_rows = db.execute(
            select(MailStageActionEvent)
            .where(MailStageActionEvent.mail_stage_item_id.in_(item_ids))
            .order_by(MailStageActionEvent.created_at.desc())
        ).scalars().all()
        for ev in event_rows:
            if ev.mail_stage_item_id not in latest_events_by_item:
                latest_events_by_item[ev.mail_stage_item_id] = ev
    run_status_by_id: dict[UUID, dict[str, Any]] = {}
    run_ids = [row.run_id for row in rows if row.run_id]
    if run_ids:
        run_rows = db.execute(
            select(MailStageRun).where(MailStageRun.id.in_(run_ids))
        ).scalars().all()
        for run in run_rows:
            is_stale, stale_for_seconds = _run_stale_info(
                run,
                stale_after_seconds=RUN_STALE_AFTER_SECONDS_DEFAULT,
            )
            run_status_by_id[run.id] = {
                "status": run.status,
                "is_stale": is_stale,
                "stale_for_seconds": stale_for_seconds,
            }

    codes = {_effective_doc_type_code(row.classification_type) for row in rows}
    type_rows = db.execute(
        select(DocumentType).where(
            DocumentType.code.in_(codes),
        )
    ).scalars().all()
    label_by_code = {str(r.code): r.label_de for r in type_rows}
    doc_type_id_by_code = {str(r.code): r.id for r in type_rows}
    target_by_code: dict[str, str] = {}
    try:
        target_rows = db.execute(
            text(
                "SELECT code::text AS code, COALESCE(storage_target_table, 'documents') AS storage_target_table "
                "FROM document_types WHERE code::text = ANY(:codes)"
            ).bindparams(bindparam("codes", expanding=True)),
            {"codes": list(codes) or ["other"]},
        ).all()
        target_by_code = {str(code): str(target or "documents") for code, target in target_rows}
    except Exception:
        target_by_code = {}
    for row in rows:
        code = _effective_doc_type_code(row.classification_type)
        row.classification_type = code
        row.classification_label_de = label_by_code.get(code) or code
        row.classification_target_table = target_by_code.get(code) or (
            "documents_invoices" if code in INVOICE_CLASSIFICATIONS else "documents"
        )
        status, label = _storage_concept_status(code)
        row.storage_concept_status = status
        row.storage_concept_label = label
        row.existing_document_id_for_type = None
        row.existing_document_valid_until = None
        owner_id_raw = (row.prematch_entity_id or "").strip()
        owner_id = UUID(owner_id_raw) if re.fullmatch(r"[0-9a-fA-F-]{36}", owner_id_raw) else None
        owner_kind = (
            OwnerKind.supplier.value
            if row.entity_kind == "lieferant"
            else (OwnerKind.customer.value if row.entity_kind in {"kunde", "mandant"} else OwnerKind.contractor.value)
        )
        doc_type_id = doc_type_id_by_code.get(code)
        if owner_id and doc_type_id:
            existing_entity_doc = db.execute(
                select(Document)
                .where(
                    Document.deleted_at.is_(None),
                    Document.owner_kind == owner_kind,
                    Document.owner_id == owner_id,
                    Document.document_type_id == doc_type_id,
                )
                .order_by(Document.valid_until.desc().nullslast(), Document.created_at.desc())
                .limit(1)
            ).scalar_one_or_none()
            if existing_entity_doc is not None:
                row.existing_document_id_for_type = str(existing_entity_doc.id)
                row.existing_document_valid_until = (
                    existing_entity_doc.valid_until.isoformat() if existing_entity_doc.valid_until else None
                )
        att_statuses = attachment_status_by_item.get(row.id, [])
        attachments_total = len(att_statuses)
        attachments_done = sum(1 for s in att_statuses if s == "done")
        attachments_failed = sum(1 for s in att_statuses if s == "failed")
        row.ocr_done_count = attachments_done
        row.ocr_failed_count = attachments_failed
        row.ocr_total_count = attachments_total
        latest_event = latest_events_by_item.get(row.id)
        run_state = run_status_by_id.get(row.run_id) if row.run_id else None
        check_hits = 0
        total_checks = len(MATCHING_CHECK_KEYS)
        reasons_list = []
        if isinstance(row.matching_reasons, dict):
            maybe_reasons = row.matching_reasons.get("reasons")
            if isinstance(maybe_reasons, list):
                reasons_list = [str(x or "") for x in maybe_reasons]
        row.identity_source = (
            str(row.matching_reasons.get("identity_source"))
            if isinstance(row.matching_reasons, dict) and row.matching_reasons.get("identity_source") is not None
            else None
        )
        row.identity_conflict = bool(
            row.matching_reasons.get("identity_conflict")
            if isinstance(row.matching_reasons, dict)
            else False
        )
        row.classification_source = (
            str(row.matching_reasons.get("classification_source"))
            if isinstance(row.matching_reasons, dict) and row.matching_reasons.get("classification_source") is not None
            else None
        )
        for check_key in MATCHING_CHECK_KEYS:
            if any(reason.startswith(check_key) for reason in reasons_list):
                check_hits += 1
        row.ocr_ready = attachments_total > 0 and attachments_done == attachments_total and attachments_failed == 0
        row.invoice_fillable_count = 0
        row.invoice_fillable_total = len(INVOICE_PREFILL_FIELDS)
        row.document_fillable_count = 0
        row.document_fillable_total = len(DOCUMENT_PREFILL_FIELDS)
        for att in attachment_entities_by_item.get(row.id, []):
            invoice_preview = build_attachment_invoice_preview(row, att, allow_llm_fallback=False)
            document_preview = build_attachment_document_preview(row, att)
            row.invoice_fillable_count = max(row.invoice_fillable_count, int(invoice_preview.get("fillable_count") or 0))
            row.invoice_fillable_total = max(row.invoice_fillable_total, int(invoice_preview.get("fillable_total") or 0))
            row.document_fillable_count = max(row.document_fillable_count, int(document_preview.get("fillable_count") or 0))
            row.document_fillable_total = max(row.document_fillable_total, int(document_preview.get("fillable_total") or 0))
        row.stage_timeline = [
            {
                "stage": "RunWorker",
                "status": (
                    "stale"
                    if run_state and run_state.get("is_stale")
                    else (run_state.get("status") if run_state else "n/a")
                ),
                "detail": (
                    f"stale_for={run_state.get('stale_for_seconds')}s"
                    if run_state and run_state.get("is_stale")
                    else (f"run_status={run_state.get('status')}" if run_state else "run_missing")
                ),
            },
            {"stage": "EmailRead", "status": "done", "detail": "Mail in Stage erfasst"},
            {
                "stage": "AttachmentRead",
                "status": "done" if row.attachment_count > 0 else "pending",
                "detail": f"{int(row.attachment_count or 0)} Anhänge",
            },
            {
                "stage": "OCR",
                "status": (
                    "done"
                    if attachments_total > 0 and attachments_done == attachments_total
                    else ("failed" if attachments_failed > 0 else "processing")
                ),
                "detail": f"done={attachments_done} failed={attachments_failed} total={attachments_total}",
            },
            {
                "stage": "MatchEntities",
                "status": row.matching_status,
                "detail": f"score={row.matching_score if row.matching_score is not None else 'n/a'}",
            },
            {
                "stage": "MatchChecks",
                "status": "done" if check_hits > 0 else "pending",
                "detail": f"{check_hits}/{total_checks} checks erreicht",
            },
            {
                "stage": "Persisted",
                "status": "done" if row.processing_state in {"matched_confirmed", "committed"} else "pending",
                "detail": row.processing_state,
            },
            {
                "stage": "LastAction",
                "status": latest_event.result_status if latest_event else "n/a",
                "detail": latest_event.action_type if latest_event else "none",
            },
        ]
    return rows


def update_stage_item(db: Session, *, item_id: UUID, patch: dict[str, Any]) -> MailStageItem:
    item = db.get(MailStageItem, item_id)
    if not item or item.deleted_at is not None:
        raise ValueError("Stage item not found")

    if "classification_type" in patch and patch.get("classification_type") is not None:
        v = str(patch["classification_type"]).strip()
        exists = db.execute(
            select(DocumentType.id)
            .where(
                DocumentType.code == v,
            )
            .order_by(DocumentType.created_at.desc())
            .limit(1)
        ).scalar_one_or_none()
        if not exists:
            raise ValueError("Unsupported classification_type (must be document_types.code)")
        item.classification_type = v
    if "entity_kind" in patch and patch.get("entity_kind") is not None:
        v = str(patch["entity_kind"]).strip()
        if v not in ENTITY_KINDS:
            raise ValueError("Unsupported entity_kind")
        item.entity_kind = v
    if "prematch_entity_id" in patch:
        item.prematch_entity_id = str(patch["prematch_entity_id"]).strip() or None
    if "prematch_label" in patch:
        item.prematch_label = str(patch["prematch_label"]).strip() or None
    if "prematch_confidence" in patch and patch.get("prematch_confidence") is not None:
        item.prematch_confidence = float(patch["prematch_confidence"])
    if "prematch_reason" in patch and patch.get("prematch_reason") is not None:
        item.prematch_reason = str(patch["prematch_reason"]).strip() or None
    if "matching_status" in patch and patch.get("matching_status") is not None:
        v = str(patch["matching_status"]).strip()
        if v not in MATCHING_STATUSES:
            raise ValueError("Unsupported matching_status")
        item.matching_status = v

    if "prematch_entity_id" in patch and "matching_status" not in patch:
        # Manual select in the entity dropdown must immediately become commit-ready.
        if item.prematch_entity_id:
            score = (
                float(item.prematch_confidence)
                if item.prematch_confidence is not None
                else 1.0
            )
            item.prematch_confidence = score
            item.matching_status = "matched"
            item.matching_score = score
            item.matching_quality = _quality_from_score(score)
            item.prematch_reason = "manual_entity_selected"
        else:
            item.matching_status = "unmatched"
            item.matching_score = None
            item.matching_quality = None
            item.prematch_reason = "manual_entity_cleared"

    if any(
        key in patch
        for key in ("classification_type", "entity_kind", "prematch_entity_id", "prematch_label", "matching_status")
    ):
        _set_manual_override(item)

    db.commit()
    db.refresh(item)
    return item


def _resolve_document_ids_by_hash(db: Session, hashes: list[str]) -> dict[str, UUID]:
    normalized = [str(h or "").strip() for h in hashes if str(h or "").strip()]
    if not normalized:
        return {}
    rows = db.execute(
        select(Document.content_hash, Document.id, Document.file_path)
        .where(
            Document.content_hash.in_(normalized),
            Document.deleted_at.is_(None),
        )
        .order_by(Document.created_at.desc())
    ).all()
    by_hash_any: dict[str, UUID] = {}
    by_hash_local_file: dict[str, UUID] = {}
    for content_hash, doc_id, file_path in rows:
        key = str(content_hash or "").strip()
        if not key:
            continue
        if key not in by_hash_any:
            by_hash_any[key] = doc_id
        if key not in by_hash_local_file and str(file_path or "").strip():
            try:
                if Path(str(file_path)).exists():
                    by_hash_local_file[key] = doc_id
            except Exception:
                pass
    out: dict[str, UUID] = {}
    for key in normalized:
        doc_id = by_hash_local_file.get(key) or by_hash_any.get(key)
        if doc_id:
            out[key] = doc_id
    return out


def _hydrate_attachment_document_links(db: Session, attachments: list[MailStageAttachment]) -> None:
    hash_to_doc_id = _resolve_document_ids_by_hash(db, [str(att.file_hash or "") for att in attachments])
    for att in attachments:
        key = str(att.file_hash or "").strip()
        doc_id = hash_to_doc_id.get(key)
        doc_id_str = str(doc_id) if doc_id else None
        if att.existing_document_id != doc_id_str:
            att.existing_document_id = doc_id_str
        if doc_id and not att.is_duplicate:
            att.is_duplicate = True


def list_stage_attachments(db: Session, item_id: UUID) -> list[MailStageAttachment]:
    rows = db.execute(
        select(MailStageAttachment)
        .where(
            MailStageAttachment.mail_stage_item_id == item_id,
            MailStageAttachment.deleted_at.is_(None),
        )
        .order_by(MailStageAttachment.created_at.desc())
    ).scalars().all()
    _hydrate_attachment_document_links(db, rows)
    return rows


def _extract_attachment_features(
    *,
    attachment_name: str | None,
    ocr_text: str | None,
    translation_text_de: str | None = None,
    sender_email: str | None = None,
    sender_name: str | None = None,
    subject_hint: str | None = None,
    body_hint: str | None = None,
    learning_proposal: dict[str, Any] | None = None,
) -> dict[str, Any]:
    text = (translation_text_de or ocr_text or "").strip()
    text_original = (ocr_text or "").strip()
    name = (attachment_name or "").strip()
    text_low = text.lower()
    name_low = name.lower()
    invoice_no = None
    invoice_match = (
        re.search(r"\brechnung(?:\s*(?:nr\.?|nummer))?\s*[:#-]\s*([A-Z0-9][A-Z0-9\/.-]{2,})", text, flags=re.I)
        or re.search(r"\brechnungsnummer\s*[:#-]\s*([A-Z0-9][A-Z0-9\/.-]{2,})", text, flags=re.I)
        or re.search(r"\binvoice(?:\s*(?:no\.?|number|nr\.?))?\s*[:#-]\s*([A-Z0-9][A-Z0-9\/.-]{2,})", text, flags=re.I)
        or re.search(r"\bfaktura(?:\s*(?:nr\.?|numer))?\s*[:#-]\s*([A-Z0-9][A-Z0-9\/.-]{2,})", text, flags=re.I)
    )
    if invoice_match:
        candidate = str(invoice_match.group(1) or "").strip()
        if candidate.lower() not in {"nummer", "nr", "no"} and ("nummer" not in candidate.lower()) and any(ch.isdigit() for ch in candidate):
            invoice_no = candidate
    amounts = _extract_invoice_amount_breakdown(text)
    supplier_hint = any(token in f"{name_low} {text_low}" for token in ("microsoft", "hosting", "lizenz", "license"))
    sub_hint = any(token in f"{name_low} {text_low}" for token in ("subunternehmer", "stundenzettel", "a1", "godziny"))
    if any(token in f"{name_low} {text_low}" for token in ("vertrag", "contract", "rahmenvertrag")):
        cls = "contract"
    elif "mahnung" in text_low or "zahlungserinnerung" in text_low:
        cls = "other_proof"
    elif any(token in f"{name_low} {text_low}" for token in ("rechnung", "invoice", "faktura")):
        cls = "subcontractor_invoice" if sub_hint else "supplier_invoice"
    elif any(token in f"{name_low} {text_low}" for token in ("stundenzettel", "timesheet", "godziny")):
        cls = "subcontractor_timesheet"
    else:
        cls = "other"
    out = {
        "invoice_no": invoice_no,
        "amount_hint": amounts.get("gross"),
        "amount_gross_hint": amounts.get("gross"),
        "amount_net_hint": amounts.get("net"),
        "amount_vat_hint": amounts.get("vat"),
        "amount_vat_percent_hint": amounts.get("vat_percent"),
        "tax_exchange_hint": bool(amounts.get("tax_exchange")),
        "supplier_hint": supplier_hint,
        "subunternehmer_hint": sub_hint,
        "text_length": len(text),
        "classification_hint": cls,
        "invoices_text_original": text_original or None,
        "invoice_text_german": (translation_text_de or "").strip() or None,
        "learning_proposal": dict(learning_proposal or {}),
    }
    allowed_codes = sorted(set(CLASSIFICATION_TO_DOC_TYPE.values()) | set(CLASSIFICATION_TO_DOC_TYPE.keys()))
    type_detect = detect_document_type_with_llm(
        text=text,
        filename=attachment_name,
        sender_email=sender_email,
        sender_name=sender_name,
        subject_hint=subject_hint,
        body_hint=body_hint,
        allowed_codes=allowed_codes,
    )
    llm_doc_type = str(type_detect.get("document_type_code") or "").strip()
    if llm_doc_type:
        out["classification_hint"] = llm_doc_type
    out["language_detected"] = type_detect.get("language_detected")
    out["language_label"] = type_detect.get("language_label")
    out["doc_type_confidence"] = float(type_detect.get("confidence") or 0.0)
    out["doc_type_alternatives"] = list(type_detect.get("alternatives") or [])
    out["doc_type_reasoning_short"] = type_detect.get("reasoning_short")
    out["type_detection_raw"] = type_detect.get("raw")
    typed_extract = _llm_extract_by_doc_type(
        text=text,
        attachment_name=attachment_name,
        doc_type_code=out.get("classification_hint"),
        context={
            "sender_email": sender_email,
            "sender_name": sender_name,
            "subject_hint": subject_hint,
            "body_hint": (body_hint or "")[:600],
        },
    )
    out["typed_extraction"] = typed_extract
    out["required_missing"] = list(typed_extract.get("missing_required") or [])
    out["validation_flags"] = list(typed_extract.get("validation_flags") or [])
    return out


def _attachment_analysis_payload(att: MailStageAttachment) -> dict[str, Any]:
    features = att.extracted_features or {}
    typed_extract = features.get("typed_extraction") if isinstance(features.get("typed_extraction"), dict) else {}
    reasons = []
    if att.existing_document_id:
        reasons.append("existing_document_hash_match")
    if att.extracted_classification:
        reasons.append(f"classification_hint:{att.extracted_classification}")
    if att.text_is_empty:
        reasons.append("text_empty")
    return {
        "attachment_id": str(att.id),
        "ocr_status": att.ocr_status,
        "ocr_text": att.ocr_text,
        "translation_text_de": features.get("translation_text_de"),
        "pipeline_state": features.get("pipeline_state") or {},
        "classification_hint": att.extracted_classification,
        "confidence": float(features.get("classification_confidence") or (0.99 if att.existing_document_id else 0.35)),
        "reasons": reasons,
        "flags": list(features.get("analysis_flags") or []),
        "required_missing": list(typed_extract.get("missing_required") or []),
        "validation_flags": list(typed_extract.get("validation_flags") or []),
    }


def _mark_attachment_broken(att: MailStageAttachment, *, reason: str) -> None:
    att.ocr_status = "failed"
    features = att.extracted_features or {}
    flags = list(features.get("analysis_flags") or [])
    if reason not in flags:
        flags.append(reason)
    features["analysis_flags"] = flags[-20:]
    att.extracted_features = features


def _repair_missing_attachment_file(db: Session, *, item: MailStageItem, att: MailStageAttachment) -> bool:
    try:
        current = Path(att.storage_path)
        if current.exists():
            return True
        # Priority: if file hash already exists locally in documents, reuse path instead of downloading again.
        local_doc = db.execute(
            select(Document)
            .where(
                Document.content_hash == att.file_hash,
                Document.deleted_at.is_(None),
                Document.file_path.is_not(None),
            )
            .order_by(Document.created_at.desc())
        ).scalars().all()
        for doc in local_doc:
            candidate = Path(str(doc.file_path))
            if candidate.exists():
                att.storage_path = str(candidate)
                att.existing_document_id = str(doc.id)
                att.is_duplicate = True
                features = att.extracted_features or {}
                flags = list(features.get("analysis_flags") or [])
                flags.append("file_reused_from_local_hash")
                features["analysis_flags"] = flags[-20:]
                att.extracted_features = features
                return True
        client = GraphMailClient()
        meta_rows = client.list_attachments(item.mailbox, item.message_id)
        for meta in meta_rows:
            if getattr(meta, "is_inline", False):
                continue
            if getattr(meta, "odata_type", None) and str(meta.odata_type).lower() != "#microsoft.graph.fileattachment":
                continue
            payload = client.download_file_attachment_bytes(item.mailbox, item.message_id, meta.id)
            if _file_hash(payload) != att.file_hash:
                continue
            repaired_path = _store_bytes(item.mailbox, item.message_id, meta.name or att.attachment_name, payload)
            att.storage_path = repaired_path
            features = att.extracted_features or {}
            flags = list(features.get("analysis_flags") or [])
            flags.append("file_repaired_from_graph")
            features["analysis_flags"] = flags[-20:]
            att.extracted_features = features
            return True
    except Exception:
        return False
    return False


def _load_cached_text_payload(
    db: Session,
    *,
    item: MailStageItem,
    att: MailStageAttachment,
) -> tuple[str | None, str | None, str | None]:
    # 1) Current attachment cached payload.
    own_features = dict(att.extracted_features or {})
    own_text = str(own_features.get("invoices_text_original") or att.ocr_text or "").strip()
    own_de = str(own_features.get("invoice_text_german") or own_features.get("translation_text_de") or "").strip()
    if own_text:
        return own_text[:20000], (own_de[:20000] or None), "attachment_self"

    # 2) Same message + same file hash (message-id/hash scoped cache).
    same_message_rows = db.execute(
        select(MailStageAttachment)
        .join(MailStageItem, MailStageAttachment.mail_stage_item_id == MailStageItem.id)
        .where(
            MailStageAttachment.deleted_at.is_(None),
            MailStageItem.deleted_at.is_(None),
            MailStageItem.message_id == item.message_id,
            MailStageItem.mailbox == item.mailbox,
            MailStageAttachment.file_hash == att.file_hash,
            MailStageAttachment.id != att.id,
            MailStageAttachment.ocr_status == "done",
        )
        .order_by(MailStageAttachment.updated_at.desc())
        .limit(1)
    ).scalar_one_or_none()
    if same_message_rows is not None:
        features = dict(same_message_rows.extracted_features or {})
        txt = str(features.get("invoices_text_original") or same_message_rows.ocr_text or "").strip()
        de = str(features.get("invoice_text_german") or features.get("translation_text_de") or "").strip()
        if txt:
            return txt[:20000], (de[:20000] or None), "message_hash_cache"

    # 3) Global document hash cache from committed documents.
    doc = db.execute(
        select(Document)
        .where(
            Document.content_hash == att.file_hash,
            Document.deleted_at.is_(None),
        )
        .order_by(Document.created_at.desc())
        .limit(1)
    ).scalar_one_or_none()
    if doc is not None:
        txt = str(doc.ocr_text or "").strip()
        de = str(doc.translation_text_de or "").strip()
        if txt:
            return txt[:20000], (de[:20000] or None), "document_hash_cache"

    return None, None, None


def _analyze_attachment(
    db: Session,
    *,
    item: MailStageItem,
    att: MailStageAttachment,
    force: bool = False,
    preloaded_text: str | None = None,
    preloaded_translation_de: str | None = None,
    preload_source: str | None = None,
) -> dict[str, Any]:
    needs_processing = force or att.ocr_status in {"queued", "failed"} or att.text_is_empty or not (att.ocr_text or "").strip()
    if not needs_processing and att.ocr_status == "done":
        return _attachment_analysis_payload(att)

    att.ocr_status = "processing"
    db.flush()

    flags: list[str] = []
    extracted_text: str | None = None
    translation_text_de: str | None = None
    try:
        # Stage-1 cache first: message/hash and global document hash.
        if preloaded_text and str(preloaded_text).strip():
            extracted_text = str(preloaded_text).strip()[:20000]
            translation_text_de = str(preloaded_translation_de or "").strip()[:20000] or None
            if preload_source:
                flags.append(f"cache_hit:{preload_source}")
        else:
            cached_text, cached_de, cache_source = _load_cached_text_payload(db, item=item, att=att)
            if cached_text:
                extracted_text = cached_text
                translation_text_de = cached_de
                if cache_source:
                    flags.append(f"cache_hit:{cache_source}")

        source_path = Path(att.storage_path)
        if not extracted_text and not source_path.exists():
            repaired = _repair_missing_attachment_file(db, item=item, att=att)
            db.flush()
            if not repaired:
                _mark_attachment_broken(att, reason="file_missing_broken")
                db.flush()
                raise FileNotFoundError("attachment_file_missing")
        if not extracted_text:
            payload = Path(att.storage_path).read_bytes()
            name_low = (att.attachment_name or "").lower()
            mime_low = (att.mime_type or "").lower()
            likely_invoice_doc = (
                any(token in name_low for token in ("rechnung", "invoice", "faktura", "fv"))
                or _effective_doc_type_code(item.classification_type) in INVOICE_CLASSIFICATIONS
            )
            if name_low.endswith(".pdf") or "pdf" in mime_low:
                extracted_text = (extract_text_from_pdf_bytes(payload) or "")[:20000]
                # If PDF has no embedded text, run vision OCR path (scanned/image PDFs).
                if not (extracted_text or "").strip():
                    if likely_invoice_doc:
                        vision = vision_ocr_and_extract(
                            payload,
                            att.attachment_name or "attachment.pdf",
                            contractor_hint=item.prematch_label or item.sender_name,
                        )
                        extracted_text = (vision.ocr_text_polish or "")[:20000]
                        translation_text_de = (vision.translation_de or "")[:20000] or None
                        if vision.used_fallback:
                            flags.append("vision_fallback_used")
                        if vision.error:
                            flags.append(f"vision_error:{str(vision.error)[:80]}")
                    else:
                        flags.append("pdf_no_textlayer_skip_vision_non_invoice")
            elif name_low.endswith((".png", ".jpg", ".jpeg", ".gif", ".webp")) or mime_low.startswith("image/"):
                flags.append("image_ocr_not_configured")
            elif name_low.endswith((".xls", ".xlsx")):
                flags.append("xls_preview_requires_secure_download")
            else:
                flags.append("binary_preview_only")

        if extracted_text and extracted_text.strip() and not translation_text_de:
            translation_text_de = translate_to_german(extracted_text)
        text_is_empty = len((extracted_text or "").strip()) < 20
        learning_proposal = load_learning_proposal(
            db,
            sender_type=item.entity_kind,
            sender_reference_id=item.prematch_entity_id,
            sender_email=item.sender_email,
            text_original=extracted_text,
        )
        features = _extract_attachment_features(
            attachment_name=att.attachment_name,
            ocr_text=extracted_text,
            translation_text_de=translation_text_de,
            sender_email=item.sender_email,
            sender_name=item.sender_name,
            subject_hint=item.subject,
            body_hint=item.body_preview,
            learning_proposal=learning_proposal,
        )
        features["translation_text_de"] = translation_text_de
        features["invoices_text_original"] = extracted_text
        features["invoice_text_german"] = translation_text_de
        # Always run a second-pass LLM extraction for invoice field control/completeness.
        features["llm_second_pass"] = _llm_invoice_second_pass(translation_text_de or extracted_text or "", att.attachment_name)
        features["pipeline_state"] = {
            "overall_percent": 100 if not text_is_empty else 70,
            "current_step": "policy_validation" if not text_is_empty else "ocr",
            "stages": {
                "ocr": {"status": "done", "percent": 100, "done_count": 1, "total_count": 1, "error_count": 0},
                "heuristic_matching": {"status": "done", "percent": 100, "done_count": 1, "total_count": 1, "error_count": 0},
                "db_crosscheck": {"status": "done", "percent": 100 if learning_proposal else 0, "done_count": 1 if learning_proposal else 0, "total_count": 1, "error_count": 0},
                "llm_proposal": {"status": "done", "percent": 100, "done_count": 1, "total_count": 1, "error_count": 0},
                "policy_validation": {"status": "done", "percent": 100, "done_count": 1, "total_count": 1, "error_count": 0},
                "finalize": {"status": "done", "percent": 100, "done_count": 1, "total_count": 1, "error_count": 0},
            },
            "blocking_reasons": [],
        }
        features["classification_confidence"] = 0.99 if att.existing_document_id else (0.72 if features.get("classification_hint") else 0.35)
        features["analysis_flags"] = flags + (["text_empty"] if text_is_empty else [])

        att.ocr_text = extracted_text or None
        att.text_is_empty = text_is_empty
        att.extracted_features = features
        att.extracted_classification = features.get("classification_hint")
        att.ocr_status = "done"
        _recompute_item_matching(db, item)
        db.flush()
        return _attachment_analysis_payload(att)
    except Exception as exc:  # noqa: BLE001
        _mark_attachment_broken(att, reason=f"analyze_failed:{str(exc)[:120]}")
        db.flush()
        raise


def _run_item_attachment_enrichment(
    db: Session,
    *,
    item: MailStageItem,
    force: bool,
) -> dict[str, int]:
    rows = list_stage_attachments(db, item_id=item.id)
    processed = 0
    failed = 0
    for att in rows:
        try:
            _analyze_attachment(db, item=item, att=att, force=force)
            processed += 1
        except Exception:
            failed += 1
    counts = _attachment_ocr_counters(db, item_id=item.id)
    return {
        "processed": processed,
        "failed": failed,
        "total": counts["total"],
        "done": counts["done"],
        "ready": counts["ready"],
    }


def analyze_stage_attachment(db: Session, *, attachment_id: UUID, force: bool = False) -> dict[str, Any]:
    att = db.get(MailStageAttachment, attachment_id)
    if not att or att.deleted_at is not None:
        raise ValueError("Attachment not found")
    item = db.get(MailStageItem, att.mail_stage_item_id)
    if not item or item.deleted_at is not None:
        raise ValueError("Stage item not found")
    payload = _analyze_attachment(db, item=item, att=att, force=force)
    db.commit()
    return payload


def run_bulk_reclassification(
    db: Session,
    *,
    limit: int = 300,
    only_staged: bool = True,
    full_scan: bool = True,
) -> dict[str, Any]:
    started_at = datetime.now(UTC)
    stmt = (
        select(MailStageAttachment, MailStageItem)
        .join(MailStageItem, MailStageAttachment.mail_stage_item_id == MailStageItem.id)
        .where(
            MailStageAttachment.deleted_at.is_(None),
            MailStageItem.deleted_at.is_(None),
        )
        .order_by(MailStageAttachment.created_at.asc())
        .limit(max(1, min(limit, 1000)))
    )
    if not full_scan:
        stmt = stmt.where(
            or_(
                MailStageAttachment.ocr_status.in_(["queued", "failed"]),
                MailStageAttachment.ocr_text.is_(None),
                MailStageAttachment.text_is_empty.is_(True),
            )
        )
    if only_staged:
        stmt = stmt.where(MailStageItem.processing_state == "staged")
    rows = db.execute(stmt).all()
    processed = 0
    failed = 0
    failed_attachment_ids: list[str] = []
    chunk_size = 25
    chunk_processed = 0
    for att, item in rows:
        try:
            _analyze_attachment(db, item=item, att=att, force=full_scan)
            processed += 1
            chunk_processed += 1
        except Exception:
            failed += 1
            failed_attachment_ids.append(str(att.id))
        if chunk_processed >= chunk_size:
            db.commit()
            chunk_processed = 0
    if full_scan:
        touched_item_ids = {item.id for _, item in rows}
        for item_id in touched_item_ids:
            item = db.get(MailStageItem, item_id)
            if item is None or item.deleted_at is not None:
                continue
            _recompute_item_matching(db, item)
            chunk_processed += 1
            if chunk_processed >= chunk_size:
                db.commit()
                chunk_processed = 0
    db.commit()

    remaining_stmt = (
        select(func.count(MailStageAttachment.id))
        .join(MailStageItem, MailStageAttachment.mail_stage_item_id == MailStageItem.id)
        .where(
            MailStageAttachment.deleted_at.is_(None),
            MailStageItem.deleted_at.is_(None),
            or_(
                MailStageAttachment.ocr_status.in_(["queued", "failed"]),
                MailStageAttachment.ocr_text.is_(None),
                MailStageAttachment.text_is_empty.is_(True),
            ),
        )
    )
    if only_staged:
        remaining_stmt = remaining_stmt.where(MailStageItem.processing_state == "staged")
    remaining = int(db.execute(remaining_stmt).scalar_one() or 0)
    elapsed_ms = int((datetime.now(UTC) - started_at).total_seconds() * 1000)
    return {
        "ok": True,
        "processed": processed,
        "failed": failed,
        "remaining": remaining,
        "failed_attachment_ids": failed_attachment_ids[:100],
        "telemetry": {
            "rows_scanned": len(rows),
            "chunk_size": chunk_size,
            "elapsed_ms": elapsed_ms,
            "full_scan": bool(full_scan),
            "only_staged": bool(only_staged),
        },
    }


def soft_reset_stage_items(
    db: Session,
    *,
    include_archived: bool = True,
    requeue_ocr_failed: bool = True,
) -> dict[str, Any]:
    item_stmt = select(MailStageItem).where(MailStageItem.deleted_at.is_(None))
    if include_archived:
        item_stmt = item_stmt.where(MailStageItem.processing_state.in_(["staged", "matched_confirmed", "committed"]))
    else:
        item_stmt = item_stmt.where(MailStageItem.processing_state == "staged")
    rows = db.execute(item_stmt).scalars().all()
    reset_items = 0
    requeued_attachments = 0
    broken_attachments = 0
    for item in rows:
        item.processing_state = "staged"
        item.committed_at = None
        item.matching_status = "needs_review"
        item.matching_score = None
        item.matching_quality = None
        item.matching_reasons = {"reasons": ["soft_reset_recompute_pending"]}
        reset_items += 1
        attachments = list_stage_attachments(db, item.id)
        for att in attachments:
            file_ok = Path(att.storage_path).exists()
            if not file_ok:
                repaired = _repair_missing_attachment_file(db, item=item, att=att)
                file_ok = repaired
                if not file_ok:
                    _mark_attachment_broken(att, reason="file_missing_broken")
                    broken_attachments += 1
            if requeue_ocr_failed and (att.ocr_status in {"failed", "processing"} or not file_ok):
                att.ocr_status = "queued"
                requeued_attachments += 1
    db.commit()
    return {
        "ok": True,
        "reset_items": reset_items,
        "requeued_attachments": requeued_attachments,
        "broken_attachments": broken_attachments,
    }


def build_stage_tracking(db: Session) -> dict[str, Any]:
    total_stage = int(
        db.execute(
            select(func.count(MailStageItem.id)).where(
                MailStageItem.deleted_at.is_(None),
                MailStageItem.processing_state == "staged",
            )
        ).scalar_one()
        or 0
    )
    total_archived = int(
        db.execute(
            select(func.count(MailStageItem.id)).where(
                MailStageItem.deleted_at.is_(None),
                MailStageItem.processing_state.in_(["matched_confirmed", "committed"]),
            )
        ).scalar_one()
        or 0
    )
    ocr_failed = int(
        db.execute(
            select(func.count(MailStageAttachment.id)).where(
                MailStageAttachment.deleted_at.is_(None),
                MailStageAttachment.ocr_status == "failed",
            )
        ).scalar_one()
        or 0
    )
    missing_files = 0
    broken_samples: list[str] = []
    rows = db.execute(
        select(MailStageAttachment.id, MailStageAttachment.storage_path)
        .where(MailStageAttachment.deleted_at.is_(None))
        .limit(1500)
    ).all()
    for att_id, storage_path in rows:
        if not storage_path or Path(str(storage_path)).exists():
            continue
        missing_files += 1
        if len(broken_samples) < 20:
            broken_samples.append(str(att_id))
    running_runs_rows = list_running_runs(db)
    stale_running_runs = 0
    for run in running_runs_rows:
        is_stale, _ = _run_stale_info(run, stale_after_seconds=RUN_STALE_AFTER_SECONDS_DEFAULT)
        if is_stale:
            stale_running_runs += 1

    matching_checks = {key: 0 for key in MATCHING_CHECK_KEYS}
    matching_rows = db.execute(
        select(MailStageItem.matching_reasons).where(
            MailStageItem.deleted_at.is_(None),
            MailStageItem.processing_state == "staged",
        )
    ).scalars().all()
    for reasons in matching_rows:
        if not isinstance(reasons, dict):
            continue
        reason_list = reasons.get("reasons")
        if not isinstance(reason_list, list):
            continue
        for raw_reason in reason_list:
            reason = str(raw_reason or "")
            for key in MATCHING_CHECK_KEYS:
                if reason.startswith(key):
                    matching_checks[key] += 1
    return {
        "total_stage": total_stage,
        "total_archived": total_archived,
        "ocr_failed": ocr_failed,
        "missing_files": missing_files,
        "running_runs": len(running_runs_rows),
        "stale_running_runs": stale_running_runs,
        "running_run_ids": [str(r.id) for r in running_runs_rows],
        "matching_checks": matching_checks,
        "broken_attachment_ids_sample": broken_samples,
    }


def get_timesheet_domain_concept() -> dict[str, Any]:
    return {
        "domain_table_proposal": "documents_timesheets",
        "scope": "stundenzettel getrennt von rechnungen/vertraegen",
        "core_fields": [
            "document_id",
            "timesheet_type",
            "owner_kind",
            "owner_id",
            "work_period_from",
            "work_period_to",
            "hours_total",
            "status",
            "source_kind",
            "validation_flags",
        ],
        "status_flow": ["imported", "ocr_done", "validated", "approved", "handover_billing"],
        "xls_strategy": {
            "ingest": "secure_download_with_parsing_worker",
            "preview": "read_only_first_rows",
            "fallback": "download_only_if_preview_fails",
        },
    }


def _build_message_text(item: MailStageItem, attachments: list[MailStageAttachment]) -> str | None:
    parts: list[str] = []
    if item.body_preview:
        parts.append(str(item.body_preview).strip())
    if item.signature_text:
        parts.append(str(item.signature_text).strip())
    attachment_texts = [str(a.ocr_text).strip() for a in attachments if a.ocr_text and str(a.ocr_text).strip()]
    if attachment_texts:
        parts.append("\n\n--- attachment OCR/text ---\n\n".join(attachment_texts))
    merged = "\n\n".join([p for p in parts if p])
    return merged or None


def _build_takeover_suggestion(item: MailStageItem, attachments: list[MailStageAttachment]) -> dict[str, Any]:
    message_text = _build_message_text(item, attachments) or ""
    contact = _extract_contact_fields_from_text(message_text, fallback_email=item.sender_email)
    sender_name = (item.sender_name or "").strip() or (item.prematch_label or "").strip() or None
    last_name, first_name = _split_person_name(sender_name)
    best_invoice_preview: dict[str, Any] = {}
    amount_hint = None
    amount_net_hint = None
    amount_vat_hint = None
    amount_vat_percent_hint = None
    amount_gross_hint = None
    tax_exchange_hint = None
    invoice_no_hint = None
    for att in attachments:
        preview = build_attachment_invoice_preview(item, att)
        prefill = preview.get("prefill") or {}
        if not best_invoice_preview or int(preview.get("fillable_count") or 0) > int(best_invoice_preview.get("fillable_count") or 0):
            best_invoice_preview = preview
        features = att.extracted_features or {}
        if not amount_hint and features.get("amount_hint"):
            amount_hint = features.get("amount_hint")
        if not amount_net_hint and features.get("amount_net_hint"):
            amount_net_hint = features.get("amount_net_hint")
        if not amount_vat_hint and features.get("amount_vat_hint"):
            amount_vat_hint = features.get("amount_vat_hint")
        if not amount_gross_hint and features.get("amount_gross_hint"):
            amount_gross_hint = features.get("amount_gross_hint")
        if not amount_vat_percent_hint and features.get("amount_vat_percent_hint"):
            amount_vat_percent_hint = features.get("amount_vat_percent_hint")
        if tax_exchange_hint is None and features.get("tax_exchange_hint") is not None:
            tax_exchange_hint = bool(features.get("tax_exchange_hint"))
        feature_invoice = str(features.get("invoice_no") or "").strip()
        if (
            not invoice_no_hint
            and feature_invoice
            and ("nummer" not in feature_invoice.lower())
            and any(ch.isdigit() for ch in feature_invoice)
        ):
            invoice_no_hint = feature_invoice
        if not amount_hint and prefill.get("value_euro"):
            amount_hint = prefill.get("value_euro")
        if not amount_gross_hint and prefill.get("value_gross_euro"):
            amount_gross_hint = prefill.get("value_gross_euro")
        if not amount_net_hint and prefill.get("value_net_euro"):
            amount_net_hint = prefill.get("value_net_euro")
        if not amount_vat_hint and prefill.get("value_vat_euro"):
            amount_vat_hint = prefill.get("value_vat_euro")
        if tax_exchange_hint is None and prefill.get("tax_exchange") is not None:
            tax_exchange_hint = bool(prefill.get("tax_exchange"))
        if not invoice_no_hint and prefill.get("invoice_nr"):
            invoice_no_hint = prefill.get("invoice_nr")
    best_prefill = best_invoice_preview.get("prefill") or {}
    canonical_total = amount_hint or amount_gross_hint or best_prefill.get("value_euro")
    gross_candidate = amount_gross_hint or best_prefill.get("value_gross_euro")
    gross_out = gross_candidate
    gross_dec = _parse_euro_decimal(gross_candidate)
    total_dec = _parse_euro_decimal(canonical_total)
    if gross_dec is not None and total_dec is not None and gross_dec == total_dec:
        gross_out = None
    return {
        "sender_name": sender_name,
        "sender_firstname": first_name,
        "sender_company": best_prefill.get("sender_company") or contact.get("sender_company"),
        "sender_street": best_prefill.get("sender_street") or contact.get("sender_street"),
        "sender_hausnr": best_prefill.get("sender_hausnr") or contact.get("sender_hausnr"),
        "sender_plz": best_prefill.get("sender_plz") or contact.get("sender_plz"),
        "sender_city": best_prefill.get("sender_city") or contact.get("sender_city"),
        "sender_country": best_prefill.get("sender_country") or "Deutschland",
        "sender_email": contact.get("sender_email"),
        "recipient_name": best_prefill.get("recipient_name"),
        "recipient_firstname": best_prefill.get("recipient_firstname"),
        "recipient_company": best_prefill.get("recipient_company"),
        "recipient_street": best_prefill.get("recipient_street"),
        "recipient_hausnr": best_prefill.get("recipient_hausnr"),
        "recipient_city": best_prefill.get("recipient_city"),
        "recipient_plz": best_prefill.get("recipient_plz"),
        "recipient_country": best_prefill.get("recipient_country"),
        "invoice_nr": invoice_no_hint,
        "value_euro": canonical_total,
        "value_net_euro": amount_net_hint or best_prefill.get("value_net_euro"),
        "value_vat_euro": amount_vat_hint or best_prefill.get("value_vat_euro"),
        "value_vat_percent": amount_vat_percent_hint or best_prefill.get("value_vat_percent"),
        "value_gross_euro": gross_out,
        "tax_exchange": (
            tax_exchange_hint
            if tax_exchange_hint is not None
            else bool(best_prefill.get("tax_exchange"))
            if best_prefill.get("tax_exchange") is not None
            else not bool(amount_vat_hint or best_prefill.get("value_vat_euro"))
        ),
    }


def _upsert_documents_email_projection(
    db: Session,
    *,
    item: MailStageItem,
    storage: MailStorage,
    attachments: list[MailStageAttachment],
) -> None:
    folder_path = (item.source_folder_path or item.source_folder_name or storage.message_folder or "Inbox").strip() or "Inbox"
    folder_id = (
        (item.source_folder_id or item.graph_parent_folder_id or "").strip()
        or f"legacy:{hashlib.md5(f'{item.mailbox}:{folder_path}'.encode('utf-8')).hexdigest()}"
    )
    message_date = _parse_dt(item.received_at) or _parse_dt(item.sent_at) or item.committed_at or datetime.now(UTC)
    direction = "sent" if (item.sender_email or "").strip().lower() == (item.mailbox or "").strip().lower() else "received"
    thread_key = _derive_thread_key(
        conversation_id=None,
        internet_message_id=item.internet_message_id,
        message_id=item.message_id,
    )

    row = db.execute(
        select(DocumentsEmail).where(
            DocumentsEmail.mailbox == item.mailbox,
            DocumentsEmail.message_id_o365 == item.message_id,
            DocumentsEmail.deleted_at.is_(None),
        )
    ).scalar_one_or_none()
    if row is None:
        row = DocumentsEmail(
            mailbox=item.mailbox,
            message_id_o365=item.message_id,
        )
        db.add(row)
        db.flush()

    row.internet_message_id = item.internet_message_id
    row.thread_key = thread_key
    row.folder_id_o365 = folder_id
    row.folder_path = folder_path
    row.direction = direction
    row.sender_email = item.sender_email
    row.sender_name = item.sender_name
    row.subject = item.subject
    row.subject_normalized = (item.subject or "").strip().lower() or None
    row.body_text = _build_message_text(item, attachments)
    row.message_date = message_date
    row.received_at = _parse_dt(item.received_at)
    row.sent_at = _parse_dt(item.sent_at)
    row.has_attachments = bool(attachments)
    row.classification_type = item.classification_type
    row.entity_kind = item.entity_kind
    row.matching_score = item.matching_score
    row.processing_state = "committed"
    row.mandant_id = (
        UUID(item.prematch_entity_id)
        if item.entity_kind == "mandant" and item.prematch_entity_id and re.fullmatch(r"[0-9a-fA-F-]{36}", item.prematch_entity_id)
        else None
    )
    row.mandant_contact_id = None
    row.classification_snapshot_json = {
        "matching_reasons": item.matching_reasons,
        "matching_quality": item.matching_quality,
        "prematch": {
            "entity_kind": item.entity_kind,
            "entity_id": item.prematch_entity_id,
            "label": item.prematch_label,
            "confidence": item.prematch_confidence,
            "reason": item.prematch_reason,
        },
    }
    row.source_storage_id = storage.id
    db.flush()

    existing_hashes = set(
        db.execute(
            select(DocumentsEmailAttachment.file_hash).where(
                DocumentsEmailAttachment.email_id == row.id,
                DocumentsEmailAttachment.deleted_at.is_(None),
            )
        ).scalars().all()
    )
    for att in attachments:
        if att.file_hash in existing_hashes:
            continue
        document_id = None
        existing_doc = (att.existing_document_id or "").strip()
        if re.fullmatch(r"[0-9a-fA-F-]{36}", existing_doc):
            document_id = UUID(existing_doc)
        db.add(
            DocumentsEmailAttachment(
                email_id=row.id,
                attachment_name=att.attachment_name,
                mime_type=att.mime_type,
                size_bytes=att.size_bytes,
                file_hash=att.file_hash,
                document_id=document_id,
            )
        )

    existing_matches = db.execute(
        select(DocumentsEmailMatch).where(
            DocumentsEmailMatch.email_id == row.id,
            DocumentsEmailMatch.deleted_at.is_(None),
        )
    ).scalars().all()
    for existing in existing_matches:
        existing.deleted_at = datetime.now(UTC)
    if item.entity_kind and item.entity_kind != "unknown":
        db.add(
            DocumentsEmailMatch(
                email_id=row.id,
                entity_type=item.entity_kind,
                entity_id=item.prematch_entity_id,
                confidence=item.prematch_confidence or item.matching_score,
                reason=item.prematch_reason,
                is_primary=True,
            )
        )

    folder_row = db.execute(
        select(DocumentsEmailFolder).where(
            DocumentsEmailFolder.mailbox == row.mailbox,
            DocumentsEmailFolder.folder_id_o365 == folder_id,
            DocumentsEmailFolder.deleted_at.is_(None),
        )
    ).scalar_one_or_none()
    if folder_row is None:
        folder_row = DocumentsEmailFolder(
            mailbox=row.mailbox,
            folder_id_o365=folder_id,
            parent_folder_id_o365=None,
            display_name=folder_path.split("/")[-1] or "Inbox",
            relative_path=folder_path,
            depth=max(0, len([p for p in folder_path.split("/") if p]) - 1),
            is_selectable=True,
        )
        db.add(folder_row)

    folder_counts = db.execute(
        select(
            func.count(DocumentsEmail.id),
            func.max(DocumentsEmail.message_date),
        ).where(
            DocumentsEmail.deleted_at.is_(None),
            DocumentsEmail.mailbox == row.mailbox,
            DocumentsEmail.folder_id_o365 == folder_id,
            DocumentsEmail.processing_state.in_(["matched_confirmed", "committed"]),
        )
    ).one()
    folder_row.message_count = int(folder_counts[0] or 0)
    folder_row.latest_message_date = folder_counts[1]

    thread_row = db.execute(
        select(DocumentsEmailThread).where(
            DocumentsEmailThread.mailbox == row.mailbox,
            DocumentsEmailThread.thread_key == thread_key,
            DocumentsEmailThread.deleted_at.is_(None),
        )
    ).scalar_one_or_none()
    if thread_row is None:
        thread_row = DocumentsEmailThread(
            mailbox=row.mailbox,
            thread_key=thread_key,
        )
        db.add(thread_row)

    thread_counts = db.execute(
        select(
            func.count(DocumentsEmail.id),
            func.max(DocumentsEmail.message_date),
            func.min(DocumentsEmail.subject_normalized),
        ).where(
            DocumentsEmail.deleted_at.is_(None),
            DocumentsEmail.mailbox == row.mailbox,
            DocumentsEmail.thread_key == thread_key,
            DocumentsEmail.processing_state.in_(["matched_confirmed", "committed"]),
        )
    ).one()
    thread_row.message_count = int(thread_counts[0] or 0)
    thread_row.last_message_date = thread_counts[1]
    thread_row.subject_normalized = thread_counts[2]
    thread_row.participants_json = {"senders": [row.sender_email] if row.sender_email else []}


def _persist_stage_item_to_storage(db: Session, *, item: MailStageItem) -> MailStorage:
    attachments = db.execute(
        select(MailStageAttachment).where(
            MailStageAttachment.mail_stage_item_id == item.id,
            MailStageAttachment.deleted_at.is_(None),
        )
    ).scalars().all()

    committed_paths: dict[str, str] = {}
    for att in attachments:
        source_path = Path(att.storage_path)
        target_path = _committed_mail_attachment_path(item, att)
        try:
            if source_path.exists():
                shutil.copy2(source_path, target_path)
                committed_paths[str(att.id)] = str(target_path)
            else:
                committed_paths[str(att.id)] = att.storage_path
        except Exception:
            committed_paths[str(att.id)] = att.storage_path

    attachment_json = [
        {
            "name": a.attachment_name,
            "mime_type": a.mime_type,
            "size_bytes": a.size_bytes,
            "file_hash": a.file_hash,
            "existing_document_id": a.existing_document_id,
            "is_duplicate": a.is_duplicate,
            "raw_storage_path": a.storage_path,
            "committed_storage_path": committed_paths.get(str(a.id), a.storage_path),
        }
        for a in attachments
    ]

    storage = db.execute(
        select(MailStorage)
        .where(
            MailStorage.message_mailbox == item.mailbox,
            MailStorage.message_id_o365 == item.message_id,
            MailStorage.deleted_at.is_(None),
        )
        .order_by(MailStorage.created_at.desc())
        .limit(1)
    ).scalar_one_or_none()

    if storage is None:
        storage = MailStorage(
            id_intern=str(item.id),
            message_id_o365=item.message_id,
            internet_message_id=item.internet_message_id,
            message_folder=item.source_folder_name,
            message_sender_email=item.sender_email,
            message_sender_name=item.sender_name,
            message_empfaenger_email=None,
            message_subject=item.subject,
            message_text=_build_message_text(item, attachments),
            message_mailbox=item.mailbox,
            message_attachments_json={"attachments": attachment_json},
            message_send_date=item.sent_at,
            message_received_date=item.received_at,
            message_classified_date=datetime.now(UTC),
            classification_type=item.classification_type,
            entity_kind=item.entity_kind,
            matching_score=item.matching_score,
            matching_quality=item.matching_quality,
            matching_reasons_json=item.matching_reasons,
            processing_state="committed",
            committed_at=item.committed_at,
            source_stage_item_id=item.id,
        )
        db.add(storage)
        db.flush()
    else:
        storage.message_folder = item.source_folder_name
        storage.message_sender_email = item.sender_email
        storage.message_sender_name = item.sender_name
        storage.message_subject = item.subject
        storage.message_text = _build_message_text(item, attachments)
        storage.message_attachments_json = {"attachments": attachment_json}
        storage.message_send_date = item.sent_at
        storage.message_received_date = item.received_at
        storage.message_classified_date = datetime.now(UTC)
        storage.classification_type = item.classification_type
        storage.entity_kind = item.entity_kind
        storage.matching_score = item.matching_score
        storage.matching_quality = item.matching_quality
        storage.matching_reasons_json = item.matching_reasons
        storage.processing_state = "committed"
        storage.committed_at = item.committed_at
        storage.source_stage_item_id = item.id
        db.flush()

    existing_hashes = set(
        db.execute(
            select(MailStorageAttachment.file_hash).where(
                MailStorageAttachment.mail_storage_id == storage.id,
                MailStorageAttachment.deleted_at.is_(None),
            )
        ).scalars().all()
    )

    for att in attachments:
        if att.file_hash in existing_hashes:
            continue
        db.add(
            MailStorageAttachment(
                mail_storage_id=storage.id,
                attachment_name=att.attachment_name,
                mime_type=att.mime_type,
                size_bytes=att.size_bytes,
                file_hash=att.file_hash,
                storage_path=committed_paths.get(str(att.id), att.storage_path),
                ocr_text=att.ocr_text,
                ocr_status=att.ocr_status,
                text_is_empty=att.text_is_empty,
                extracted_features_json=att.extracted_features,
                existing_document_id=att.existing_document_id,
                is_duplicate=att.is_duplicate,
            )
        )
    db.flush()
    _upsert_documents_email_projection(db, item=item, storage=storage, attachments=attachments)
    _sync_invoice_documents_from_stage_item(db, item=item, attachments=attachments)
    _sync_non_invoice_documents_from_stage_item(db, item=item, attachments=attachments)
    return storage


def _resolve_document_type_id(db: Session, code: str) -> UUID | None:
    row = db.execute(
        select(DocumentType.id)
        .where(DocumentType.code == code)
        .order_by(DocumentType.created_at.desc())
        .limit(1)
    ).scalar_one_or_none()
    return row


def _sync_invoice_documents_from_stage_item(
    db: Session,
    *,
    item: MailStageItem,
    attachments: list[MailStageAttachment],
) -> None:
    effective_code = _effective_doc_type_code(item.classification_type)
    if effective_code not in INVOICE_CLASSIFICATIONS:
        return
    doc_type_code = CLASSIFICATION_TO_DOC_TYPE.get(item.classification_type) or effective_code
    if not doc_type_code:
        return
    doc_type_id = _resolve_document_type_id(db, doc_type_code)
    if not doc_type_id:
        return
    suggestion = _build_takeover_suggestion(item, attachments)
    sender_type = (
        "lieferant"
        if item.entity_kind == "lieferant"
        else ("mandant" if item.entity_kind == "mandant" else ("kunde" if item.entity_kind == "kunde" else "subunternehmer"))
    )
    sender_reference_id = (
        item.prematch_entity_id
        if item.prematch_entity_id and re.fullmatch(r"[0-9a-fA-F-]{36}", item.prematch_entity_id)
        else None
    )
    for att in attachments:
        existing_doc = db.execute(
            select(Document)
            .where(
                Document.content_hash == att.file_hash,
                Document.deleted_at.is_(None),
            )
            .order_by(Document.created_at.desc())
            .limit(1)
        ).scalar_one_or_none()
        if existing_doc is None:
            file_path = Path(att.storage_path)
            if not file_path.exists():
                continue
            target_path = _incoming_invoice_document_path(item, att)
            shutil.copy2(file_path, target_path)
            existing_doc = Document(
                document_type_id=doc_type_id,
                file_path=str(target_path),
                original_filename=att.attachment_name,
                mime_type=att.mime_type or "application/octet-stream",
                size_bytes=att.size_bytes,
                source=DocumentSource.email.value,
                owner_kind=OwnerKind.supplier.value if item.entity_kind == "lieferant" else OwnerKind.contractor.value,
                owner_id=UUID(item.prematch_entity_id) if item.prematch_entity_id and re.fullmatch(r"[0-9a-fA-F-]{36}", item.prematch_entity_id) else None,
                reference_no=suggestion.get("invoice_nr"),
                content_hash=att.file_hash,
                ocr_text=att.ocr_text,
                translation_text_de=(att.extracted_features or {}).get("invoice_text_german")
                or (att.extracted_features or {}).get("translation_text_de"),
                review_status=ReviewStatus.classified.value,
                status=DocumentStatus.assigned.value,
                notes=f"mail_stage_item={item.id}",
            )
            db.add(existing_doc)
            db.flush()
        else:
            source_path = Path(att.storage_path)
            incoming_root = str((Path(settings.documents_storage_root).parent / "rechnungseingang").resolve())
            current_path = Path(existing_doc.file_path)
            current_incoming = str(current_path.resolve()).startswith(incoming_root) if current_path.exists() else False
            if source_path.exists() and not current_incoming:
                target_path = _incoming_invoice_document_path(item, att)
                shutil.copy2(source_path, target_path)
                existing_doc.file_path = str(target_path)
        default_payload = {
            "_fill_only_missing": True,
            "sender_type": sender_type,
            "sender_reference_id": sender_reference_id,
            "mandant_id": (
                item.prematch_entity_id
                if item.entity_kind == "mandant" and sender_reference_id
                else None
            ),
            "mandant_contact_id": None,
            "invoice_type": "incoming",
            "paid_status": "open",
            "classification_status": "not_finalized",
            "invoice_nr": suggestion.get("invoice_nr"),
            "value_euro": suggestion.get("value_euro"),
            "value_net_euro": suggestion.get("value_net_euro"),
            "value_vat_euro": suggestion.get("value_vat_euro"),
            "value_vat_percent": suggestion.get("value_vat_percent"),
            "value_gross_euro": suggestion.get("value_gross_euro"),
            "tax_exchange": suggestion.get("tax_exchange"),
            "sender_name": suggestion.get("sender_name"),
            "sender_firstname": suggestion.get("sender_firstname"),
            "sender_company": suggestion.get("sender_company"),
            "sender_street": suggestion.get("sender_street"),
            "sender_hausnr": suggestion.get("sender_hausnr"),
            "sender_plz": suggestion.get("sender_plz"),
            "sender_city": suggestion.get("sender_city"),
            "sender_country": suggestion.get("sender_country"),
            "sender_email": suggestion.get("sender_email"),
            "recipient_name": suggestion.get("recipient_name"),
            "recipient_firstname": suggestion.get("recipient_firstname"),
            "recipient_company": suggestion.get("recipient_company"),
            "recipient_street": suggestion.get("recipient_street"),
            "recipient_hausnr": suggestion.get("recipient_hausnr"),
            "recipient_city": suggestion.get("recipient_city"),
            "recipient_plz": suggestion.get("recipient_plz"),
            "recipient_country": suggestion.get("recipient_country"),
            "invoices_text_original": (att.extracted_features or {}).get("invoices_text_original") or att.ocr_text,
            "invoice_text_german": (att.extracted_features or {}).get("invoice_text_german")
            or (att.extracted_features or {}).get("translation_text_de"),
            "policy_decision_version": "invoice-policy-v1",
        }
        document_invoices.upsert_invoice_by_document_id(
            db,
            document_id=existing_doc.id,
            payload=default_payload,
            source_stage_item_id=item.id,
        )


def _sync_non_invoice_documents_from_stage_item(
    db: Session,
    *,
    item: MailStageItem,
    attachments: list[MailStageAttachment],
) -> None:
    effective_code = _effective_doc_type_code(item.classification_type)
    if effective_code in INVOICE_CLASSIFICATIONS:
        return
    doc_type_code = CLASSIFICATION_TO_DOC_TYPE.get(item.classification_type) or effective_code
    if not doc_type_code:
        return
    doc_type_id = _resolve_document_type_id(db, doc_type_code)
    if not doc_type_id:
        return

    owner_kind = (
        OwnerKind.supplier.value
        if item.entity_kind == "lieferant"
        else (OwnerKind.customer.value if item.entity_kind in {"kunde", "mandant"} else OwnerKind.contractor.value)
    )
    owner_id = UUID(item.prematch_entity_id) if item.prematch_entity_id and re.fullmatch(r"[0-9a-fA-F-]{36}", item.prematch_entity_id) else None

    for att in attachments:
        features = dict(att.extracted_features or {})
        meta = _normalize_document_meta(features.get("document_meta_manual") or {})
        valid_from = _coerce_date(meta.get("valid_from") or meta.get("issue_date"))
        valid_until = _coerce_date(meta.get("valid_until"))
        reference_no = str(meta.get("document_number") or "").strip() or None
        notes = str(meta.get("notes") or "").strip() or None

        existing_doc = db.execute(
            select(Document)
            .where(
                Document.content_hash == att.file_hash,
                Document.deleted_at.is_(None),
            )
            .order_by(Document.created_at.desc())
            .limit(1)
        ).scalar_one_or_none()
        if existing_doc is None:
            file_path = Path(att.storage_path)
            if not file_path.exists():
                continue
            existing_doc = Document(
                document_type_id=doc_type_id,
                file_path=str(file_path),
                original_filename=att.attachment_name,
                mime_type=att.mime_type or "application/octet-stream",
                size_bytes=att.size_bytes,
                source=DocumentSource.email.value,
                owner_kind=owner_kind,
                owner_id=owner_id,
                valid_from=valid_from,
                valid_until=valid_until,
                reference_no=reference_no,
                content_hash=att.file_hash,
                ocr_text=att.ocr_text,
                review_status=ReviewStatus.classified.value,
                status=DocumentStatus.assigned.value,
                notes=f"mail_stage_item={item.id}; {notes}" if notes else f"mail_stage_item={item.id}",
            )
            db.add(existing_doc)
            db.flush()
        else:
            existing_doc.document_type_id = doc_type_id
            existing_doc.owner_kind = owner_kind
            existing_doc.owner_id = owner_id
            if valid_from:
                existing_doc.valid_from = valid_from
            if valid_until:
                existing_doc.valid_until = valid_until
            if reference_no:
                existing_doc.reference_no = reference_no
            if notes:
                existing_doc.notes = notes


def _recompute_item_matching(db: Session, item: MailStageItem) -> None:
    if _has_manual_override(item):
        # Respect explicit user selection from Stage table edits.
        return
    attachments = list_stage_attachments(db, item.id)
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
    if feature_classes:
        best_class = max(set(feature_classes), key=feature_classes.count)
        normalized_best_class = _effective_doc_type_code(best_class)
        current_code = _effective_doc_type_code(item.classification_type)
        if current_code in {"other", "other_proof", "subcontractor_invoice", "supplier_invoice"}:
            item.classification_type = normalized_best_class
        confidence = max(confidence, 0.9)
        reasons.append(f"p2_ocr_doc_classification:{normalized_best_class}")
        priority_hits.append("ocr_doc_classification")

    # Priority 3: deterministic identity-first matching.
    identity_result = _apply_identity_first_resolution(
        db,
        item=item,
        sender_email=item.sender_email,
        sender_name=item.sender_name,
        subject=item.subject,
        body_preview=item.body_preview,
        signature_text=item.signature_text,
        attachment_names=[str(a.attachment_name or "") for a in attachments],
        recipient_hints=_extract_recipient_hints(item.body_preview),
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

    item.matching_score = round(min(max(confidence, 0.0), 0.99), 3)
    item.matching_quality = _quality_from_score(item.matching_score)
    merged_reasons = dict(item.matching_reasons or {})
    merged_reasons.update(
        {
        "priority_order": ["document_hash", "ocr_doc_classification", "entity_signal"],
        "priority_hits": priority_hits,
        "hash_match_count": hash_matches,
        "reasons": reasons,
        }
    )
    merged_reasons["classification_source"] = (
        "ocr_attachment"
        if feature_classes
        else ("heuristic_or_llm" if item.classification_type else "unknown")
    )
    item.matching_reasons = merged_reasons

    if item.prematch_entity_id and item.matching_score >= 0.85:
        item.matching_status = "matched"
    elif identity_result.get("state") == "conflict":
        item.matching_status = "needs_review"
    elif item.matching_score >= 0.55:
        item.matching_status = "needs_review"
    else:
        item.matching_status = "unmatched"


def process_pending_attachment_enrichment(
    db: Session,
    *,
    mailbox: str | None = None,
    limit: int = 200,
) -> dict[str, Any]:
    stmt = (
        select(MailStageAttachment, MailStageItem)
        .join(MailStageItem, MailStageAttachment.mail_stage_item_id == MailStageItem.id)
        .where(
            MailStageAttachment.deleted_at.is_(None),
            MailStageItem.deleted_at.is_(None),
            MailStageAttachment.ocr_status.in_(["queued", "failed"]),
        )
        .order_by(MailStageAttachment.created_at.asc())
        .limit(max(1, min(limit, 2000)))
    )
    if mailbox:
        stmt = stmt.where(MailStageItem.mailbox == mailbox)

    rows = db.execute(stmt).all()
    processed = 0
    failed = 0
    deferred_vision = 0
    processed_fast = 0
    staged_text_cache: dict[str, tuple[str, str | None]] = {}
    fast_rows: list[tuple[MailStageAttachment, MailStageItem, str | None, str | None, str | None]] = []
    slow_rows: list[tuple[MailStageAttachment, MailStageItem]] = []

    for att, item in rows:
        preloaded_text: str | None = None
        preloaded_de: str | None = None
        preload_source: str | None = None
        cache_key = str(att.file_hash or "").strip()
        cached = staged_text_cache.get(cache_key)
        if cached:
            preloaded_text, preloaded_de = cached
            preload_source = "batch_hash_cache"
        else:
            cached_text, cached_de, cache_src = _load_cached_text_payload(db, item=item, att=att)
            if cached_text:
                preloaded_text = cached_text
                preloaded_de = cached_de
                preload_source = cache_src
        if preloaded_text:
            fast_rows.append((att, item, preloaded_text, preloaded_de, preload_source))
            continue

        name_low = (att.attachment_name or "").lower()
        mime_low = (att.mime_type or "").lower()
        if name_low.endswith(".pdf") or "pdf" in mime_low:
            try:
                p = Path(att.storage_path)
                if p.exists():
                    quick_text = (extract_text_from_pdf_bytes(p.read_bytes()) or "").strip()
                    if quick_text:
                        fast_rows.append((att, item, quick_text[:20000], None, "pdf_textlayer_quick"))
                        continue
            except Exception:
                pass
        slow_rows.append((att, item))

    # Fast pass first (text already available/cached/text-layer).
    for att, item, preloaded_text, preloaded_de, preload_source in fast_rows:
        try:
            _analyze_attachment(
                db,
                item=item,
                att=att,
                force=False,
                preloaded_text=preloaded_text,
                preloaded_translation_de=preloaded_de,
                preload_source=preload_source,
            )
            after_text = str(att.ocr_text or "").strip()
            key = str(att.file_hash or "").strip()
            if key and after_text:
                after_features = dict(att.extracted_features or {})
                after_de = str(
                    after_features.get("invoice_text_german")
                    or after_features.get("translation_text_de")
                    or ""
                ).strip() or None
                staged_text_cache[key] = (after_text[:20000], after_de[:20000] if after_de else None)
            processed += 1
            processed_fast += 1
        except Exception:
            att.ocr_status = "failed"
            failed += 1
        db.commit()

    # Slow path (no text-layer/cached text) is capped per batch to avoid UI freeze perception.
    slow_budget = 1
    for att, item in slow_rows[:slow_budget]:
        try:
            _analyze_attachment(db, item=item, att=att, force=False)
            processed += 1
        except Exception:
            att.ocr_status = "failed"
            failed += 1
        db.commit()
    deferred_vision = max(0, len(slow_rows) - slow_budget)

    remaining = (
        db.execute(
            select(func.count(MailStageAttachment.id)).where(
                MailStageAttachment.deleted_at.is_(None),
                MailStageAttachment.ocr_status.in_(["queued", "failed"]),
            )
        ).scalar_one()
        or 0
    )
    return {
        "processed": processed,
        "processed_fast": processed_fast,
        "failed": failed,
        "remaining": int(remaining),
        "deferred_vision": int(deferred_vision),
    }


def repair_stage_items_missing_attachments(
    db: Session,
    *,
    mailbox: str | None = None,
    limit: int = 200,
) -> dict[str, Any]:
    stmt = (
        select(MailStageItem)
        .where(
            MailStageItem.deleted_at.is_(None),
            MailStageItem.attachment_count > 0,
        )
        .order_by(MailStageItem.created_at.desc())
        .limit(max(1, min(limit, 2000)))
    )
    if mailbox:
        stmt = stmt.where(MailStageItem.mailbox == mailbox)

    rows = db.execute(stmt).scalars().all()
    client = GraphMailClient()
    checked = 0
    repaired = 0
    failed_items = 0
    failed_attachment_downloads = 0
    failed_item_ids: list[str] = []
    for item in rows:
        checked += 1
        if _attachment_row_count(db, item_id=item.id) > 0:
            continue
        try:
            meta_rows = client.list_attachments(item.mailbox, item.message_id)
            stats = _ingest_stage_item_attachments(
                db,
                client=client,
                item=item,
                attachment_meta=meta_rows,
            )
            failed_attachment_downloads += int(stats["failed"])
            if int(stats["stored"]) > 0:
                repaired += 1
            db.commit()
        except Exception as exc:  # noqa: BLE001
            failed_items += 1
            failed_item_ids.append(str(item.id))
            logger.warning(
                "mail-stage attachment repair failed item_id=%s mailbox=%s message_id=%s reason=%s",
                str(item.id),
                item.mailbox,
                item.message_id,
                str(exc)[:240],
            )
            db.rollback()
    return {
        "checked": checked,
        "repaired": repaired,
        "failed_items": failed_items,
        "failed_attachment_downloads": failed_attachment_downloads,
        "failed_item_ids": failed_item_ids,
    }


def _score_hits(token_blob: str, candidates: list[tuple[str, str, str]]) -> list[dict[str, Any]]:
    hits: list[dict[str, Any]] = []
    for entity_id, label, key_blob in candidates:
        score = 0.0
        reasons: list[str] = []
        for key in [k for k in key_blob.split(" ") if k]:
            if key and key in token_blob:
                score += 0.35
                reasons.append(f"token:{key[:32]}")
        if score <= 0:
            continue
        hits.append(
            {
                "entity_id": entity_id,
                "label": label,
                "confidence": min(score, 0.99),
                "reason": ", ".join(reasons[:4]) or "token-match",
            }
        )
    hits.sort(key=lambda x: x["confidence"], reverse=True)
    return hits[:8]


def build_stage_item_research(db: Session, *, item_id: UUID) -> dict[str, Any]:
    item = db.get(MailStageItem, item_id)
    if not item or item.deleted_at is not None:
        raise ValueError("Stage item not found")

    attachments = list_stage_attachments(db, item.id)
    token_blob = " ".join(
        [
            _normalize(item.sender_email),
            _normalize(item.sender_name),
            _normalize(item.subject),
            _normalize(item.body_preview),
        ]
    )
    token_blob = token_blob.strip()

    contractor_candidates = [
        (
            str(c.id),
            f"{c.contractor_name} {c.contractor_first_name or ''}".strip(),
            " ".join([_normalize(c.contractor_name), _normalize(c.contractor_first_name), _normalize(c.contractor_email)]),
        )
        for c in db.execute(select(Contractor).where(Contractor.deleted_at.is_(None))).scalars().all()
    ]
    customer_candidates = [
        (
            str(c.id),
            c.company_name,
            " ".join([_normalize(c.company_name), _normalize(c.company_name_normalized)]),
        )
        for c in db.execute(select(Customer).where(Customer.deleted_at.is_(None))).scalars().all()
    ]
    contact_candidates = [
        (
            str(cc.id),
            f"{cc.last_name}, {cc.first_name or ''}".strip(", "),
            " ".join([_normalize(cc.first_name), _normalize(cc.last_name), _normalize(cc.email), _normalize(cc.position)]),
        )
        for cc in db.execute(select(CustomerContact).where(CustomerContact.deleted_at.is_(None))).scalars().all()
    ]
    mandant_candidates = [
        (
            str(m.id),
            m.company_name,
            " ".join([_normalize(m.company_name), _normalize(m.company_name_normalized)]),
        )
        for m in db.execute(select(Mandant).where(Mandant.deleted_at.is_(None))).scalars().all()
    ]
    mandant_contact_candidates = [
        (
            str(mc.id),
            f"{mc.last_name}, {mc.first_name or ''}".strip(", "),
            " ".join([_normalize(mc.first_name), _normalize(mc.last_name), _normalize(mc.email), _normalize(mc.position)]),
        )
        for mc in db.execute(select(MandantContact).where(MandantContact.deleted_at.is_(None))).scalars().all()
    ]
    supplier_candidates = [
        (
            str(s.id),
            s.name,
            " ".join([_normalize(s.name), _normalize(s.name_normalized), _normalize(s.email)]),
        )
        for s in db.execute(select(Supplier).where(Supplier.deleted_at.is_(None))).scalars().all()
    ]

    hash_hits: list[dict[str, Any]] = []
    hash_to_doc_id = _resolve_document_ids_by_hash(
        db,
        [str(att.file_hash or "") for att in attachments],
    )
    for att in attachments:
        doc_id = hash_to_doc_id.get(str(att.file_hash or "").strip())
        doc_id_str = str(doc_id) if doc_id else None
        if att.existing_document_id != doc_id_str:
            att.existing_document_id = doc_id_str
        if doc_id and not att.is_duplicate:
            att.is_duplicate = True
        hash_hits.append(
            {
                "attachment_id": str(att.id),
                "attachment_name": att.attachment_name,
                "file_hash": att.file_hash,
                "existing_document_id": doc_id_str or att.existing_document_id,
                "confidence": 0.99 if doc_id else 0.0,
                "reason": "exact_file_hash_match" if doc_id else "no_hash_match",
            }
        )

    takeover_suggestion = _build_takeover_suggestion(item, attachments)
    invoice_candidate = {
        "invoice_nr": takeover_suggestion.get("invoice_nr"),
        "value_euro": takeover_suggestion.get("value_euro"),
        "value_net_euro": takeover_suggestion.get("value_net_euro"),
        "value_vat_euro": takeover_suggestion.get("value_vat_euro"),
        "value_gross_euro": takeover_suggestion.get("value_gross_euro"),
        "tax_exchange": takeover_suggestion.get("tax_exchange"),
        "sender_email": takeover_suggestion.get("sender_email"),
        "sender_company": takeover_suggestion.get("sender_company"),
    }

    return {
        "item_id": str(item.id),
        "best": {
            "subunternehmer": _score_hits(token_blob, contractor_candidates)[:3],
            "kunde": _score_hits(token_blob, customer_candidates)[:3],
            "kundenkontakt": _score_hits(token_blob, contact_candidates)[:3],
            "mandant": _score_hits(token_blob, mandant_candidates)[:3],
            "mandantkontakt": _score_hits(token_blob, mandant_contact_candidates)[:3],
            "lieferant": _score_hits(token_blob, supplier_candidates)[:3],
            "documents_by_hash": [h for h in hash_hits if h["existing_document_id"]],
        },
        "alternatives": {
            "subunternehmer": _score_hits(token_blob, contractor_candidates)[3:8],
            "kunde": _score_hits(token_blob, customer_candidates)[3:8],
            "kundenkontakt": _score_hits(token_blob, contact_candidates)[3:8],
            "mandant": _score_hits(token_blob, mandant_candidates)[3:8],
            "mandantkontakt": _score_hits(token_blob, mandant_contact_candidates)[3:8],
            "lieferant": _score_hits(token_blob, supplier_candidates)[3:8],
            "documents_by_hash": [h for h in hash_hits if not h["existing_document_id"]],
        },
        "takeover_suggestion": takeover_suggestion,
        "invoice_candidate": invoice_candidate,
    }


def _normalize_company_name(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", _normalize(value)).strip("_")


def _create_action_event(
    db: Session,
    *,
    item_id: UUID,
    action_type: str,
    status: str,
    message: str,
    payload: dict[str, Any] | None,
) -> MailStageActionEvent:
    event = MailStageActionEvent(
        mail_stage_item_id=item_id,
        action_type=action_type,
        result_status=status,
        message=message[:2000],
        payload=payload or {},
    )
    db.add(event)
    return event


def list_stage_action_events(db: Session, *, item_id: UUID) -> list[MailStageActionEvent]:
    return db.execute(
        select(MailStageActionEvent)
        .where(MailStageActionEvent.mail_stage_item_id == item_id)
        .order_by(MailStageActionEvent.created_at.desc())
    ).scalars().all()


def apply_stage_item_action(
    db: Session,
    *,
    item_id: UUID,
    action_type: str,
    payload: dict[str, Any] | None,
    auto_commit: bool = True,
) -> tuple[MailStageItem, MailStageActionEvent]:
    if action_type not in ACTION_TYPES:
        raise ValueError("Unsupported action_type")
    item = db.get(MailStageItem, item_id)
    if not item or item.deleted_at is not None:
        raise ValueError("Stage item not found")
    data = payload or {}
    message = "ok"

    if action_type == "link_entity":
        entity_id = str(data.get("entity_id") or "").strip()
        entity_kind = str(data.get("entity_kind") or item.entity_kind).strip()
        if not entity_id:
            raise ValueError("entity_id required for link_entity")
        item.entity_kind = entity_kind or item.entity_kind
        item.prematch_entity_id = entity_id
        item.prematch_label = str(data.get("label") or item.prematch_label or entity_id)[:255]
        item.matching_status = "matched"
        message = "entity linked"

    elif action_type == "create_subunternehmer":
        last_name = str(data.get("contractor_name") or "").strip()
        if not last_name:
            raise ValueError("contractor_name required")
        first_name = str(data.get("contractor_first_name") or "").strip() or None
        contractor = Contractor(
            contractor_name=last_name[:255],
            contractor_first_name=first_name[:255] if first_name else None,
            contractor_name_normalized=_normalize_company_name(f"{last_name}_{first_name or ''}")[:255],
            contractor_email=str(data.get("contractor_email") or item.sender_email or "").strip() or None,
            contractor_phone=str(data.get("contractor_phone") or "").strip() or None,
            contractor_street=str(data.get("contractor_street") or "").strip() or None,
            contractor_house_number=str(data.get("contractor_house_number") or "").strip() or None,
            contractor_postal_code=str(data.get("contractor_postal_code") or "").strip() or None,
            contractor_city=str(data.get("contractor_city") or "").strip() or None,
            contractor_country=str(data.get("contractor_country") or "Deutschland").strip() or "Deutschland",
        )
        db.add(contractor)
        db.flush()
        item.entity_kind = "subunternehmer"
        item.prematch_entity_id = str(contractor.id)
        item.prematch_label = f"{contractor.contractor_name} {contractor.contractor_first_name or ''}".strip()
        item.matching_status = "matched"
        message = "subunternehmer created and linked"

    elif action_type == "create_kunde":
        company_name = str(data.get("company_name") or "").strip()
        if not company_name:
            raise ValueError("company_name required")
        customer = Customer(
            company_name=company_name[:255],
            company_name_normalized=_normalize_company_name(company_name)[:255],
            street=str(data.get("street") or "").strip() or None,
            house_number=str(data.get("house_number") or "").strip() or None,
            postal_code=str(data.get("postal_code") or "").strip() or None,
            city=str(data.get("city") or "").strip() or None,
            country=str(data.get("country") or "Deutschland").strip() or "Deutschland",
            status="active",
            notes=str(data.get("notes") or "").strip() or None,
        )
        db.add(customer)
        db.flush()
        item.entity_kind = "kunde"
        item.prematch_entity_id = str(customer.id)
        item.prematch_label = customer.company_name
        item.matching_status = "matched"
        message = "kunde created and linked"

    elif action_type == "create_mandant":
        company_name = str(data.get("company_name") or data.get("name") or "").strip()
        if not company_name:
            raise ValueError("company_name required")
        mandant = Mandant(
            company_name=company_name[:255],
            company_name_normalized=_normalize_company_name(company_name)[:255],
            street=str(data.get("street") or data.get("sender_street") or "").strip() or None,
            house_number=str(data.get("house_number") or data.get("sender_hausnr") or "").strip() or None,
            postal_code=str(data.get("postal_code") or data.get("sender_plz") or "").strip() or None,
            city=str(data.get("city") or data.get("sender_city") or "").strip() or None,
            country=str(data.get("country") or data.get("sender_country") or "Deutschland").strip() or "Deutschland",
            status="active",
            notes="created_from_mail_stage_mandant",
        )
        db.add(mandant)
        db.flush()
        item.entity_kind = "mandant"
        item.prematch_entity_id = str(mandant.id)
        item.prematch_label = mandant.company_name
        item.matching_status = "matched"
        message = "mandant created and linked"

    elif action_type == "create_lieferant":
        supplier_name = str(data.get("name") or "").strip()
        if not supplier_name:
            raise ValueError("name required")
        first_name = str(data.get("first_name") or data.get("senderfirstname") or data.get("sender_firstname") or "").strip() or None
        street = str(data.get("street") or data.get("senderstreet") or data.get("sender_street") or "").strip() or None
        house_number = str(data.get("house_number") or data.get("senderhausnr") or data.get("sender_hausnr") or "").strip() or None
        postal_code = str(data.get("postal_code") or data.get("senderplz") or data.get("sender_plz") or "").strip() or None
        city = str(data.get("city") or data.get("sendercity") or data.get("sender_city") or "").strip() or None
        country = str(data.get("country") or data.get("sendercountry") or data.get("sender_country") or "Deutschland").strip() or "Deutschland"
        phone = str(data.get("phone") or data.get("senderphone") or "").strip() or None
        tax_id = str(data.get("tax_id") or "").strip() or None
        supplier = Supplier(
            name=supplier_name[:255],
            name_normalized=_normalize_company_name(supplier_name)[:255],
            first_name=first_name[:255] if first_name else None,
            email=str(data.get("email") or item.sender_email or "").strip() or None,
            phone=phone[:64] if phone else None,
            street=street,
            house_number=house_number[:32] if house_number else None,
            postal_code=postal_code[:32] if postal_code else None,
            city=city[:128] if city else None,
            country=country[:128] if country else None,
            tax_id=tax_id[:64] if tax_id else None,
            status="active",
            notes=str(data.get("notes") or "").strip() or None,
        )
        db.add(supplier)
        db.flush()
        item.entity_kind = "lieferant"
        item.prematch_entity_id = str(supplier.id)
        item.prematch_label = supplier.name
        item.matching_status = "matched"
        message = "lieferant created and linked"

    elif action_type == "create_kundenkontakt":
        customer_id = str(data.get("customer_id") or item.prematch_entity_id or "").strip()
        last_name = str(data.get("last_name") or "").strip()
        if not customer_id or not last_name:
            raise ValueError("customer_id and last_name required")
        customer = db.get(Customer, UUID(customer_id))
        if not customer or customer.deleted_at is not None:
            raise ValueError("customer_id invalid")
        contact = CustomerContact(
            customer_id=UUID(customer_id),
            first_name=str(data.get("first_name") or "").strip() or None,
            last_name=last_name[:255],
            email=str(data.get("email") or item.sender_email or "").strip() or None,
            phone=str(data.get("phone") or "").strip() or None,
            position=str(data.get("position") or "").strip() or None,
            notes=str(data.get("notes") or "").strip() or None,
            active=True,
        )
        db.add(contact)
        db.flush()
        item.entity_kind = "kunde"
        item.prematch_entity_id = str(customer.id)
        item.prematch_label = customer.company_name
        item.matching_status = "matched"
        message = "kundenkontakt created and customer linked"

    elif action_type == "create_eingangsrechnung":
        contractor_id = data.get("contractor_id") or item.prematch_entity_id
        inv = SubcontractorInvoiceEntry(
            contractor_id=UUID(str(contractor_id)) if contractor_id else None,
            invoice_no=str(data.get("invoice_no") or "").strip() or None,
            currency=str(data.get("currency") or "EUR")[:3],
            line_amount=float(data.get("line_amount")) if data.get("line_amount") is not None else None,
            source_document_id=UUID(str(data.get("source_document_id"))) if data.get("source_document_id") else None,
        )
        db.add(inv)
        item.classification_type = "subcontractor_invoice"
        item.matching_status = "matched" if contractor_id else item.matching_status
        message = "eingangsrechnung entry created"

    elif action_type == "mark_mahnung":
        item.classification_type = "mahnung"
        item.matching_status = "needs_review"
        message = "mahnung workflow status marked"

    elif action_type == "mark_schein_processed":
        item.classification_type = "other_proof"
        item.matching_status = "matched" if item.prematch_entity_id else "needs_review"
        message = "schein processed marker updated"

    elif action_type == "upsert_document_metadata":
        attachment_id_raw = str(data.get("attachment_id") or "").strip()
        if not re.fullmatch(r"[0-9a-fA-F-]{36}", attachment_id_raw):
            raise ValueError("attachment_id required")
        attachment = db.get(MailStageAttachment, UUID(attachment_id_raw))
        if not attachment or attachment.deleted_at is not None or attachment.mail_stage_item_id != item.id:
            raise ValueError("attachment not found for item")
        features = dict(attachment.extracted_features or {})
        features["document_meta_manual"] = _normalize_document_meta(data)
        attachment.extracted_features = features
        attachment.extracted_classification = item.classification_type
        item.matching_status = "matched" if item.prematch_entity_id else item.matching_status
        message = "document metadata updated"

    event = _create_action_event(
        db,
        item_id=item.id,
        action_type=action_type,
        status="ok",
        message=message,
        payload=data,
    )
    if auto_commit:
        db.commit()
        db.refresh(item)
        db.refresh(event)
    else:
        db.flush()
    return item, event


def _validate_confirmable(
    db: Session,
    item: MailStageItem,
    *,
    only_ready: bool,
    min_matching_score: float | None,
    allow_manual_without_ocr: bool = False,
) -> None:
    if item.processing_state != "staged":
        raise ValueError("item_not_staged")
    if only_ready and _effective_doc_type_code(item.classification_type) not in READY_CLASSIFICATIONS:
        raise ValueError("classification_not_ready")
    effective_code = _effective_doc_type_code(item.classification_type)
    if not allow_manual_without_ocr and effective_code not in {"other", "other_proof"}:
        missing_ocr = db.execute(
            select(func.count(MailStageAttachment.id)).where(
                MailStageAttachment.mail_stage_item_id == item.id,
                MailStageAttachment.deleted_at.is_(None),
                or_(
                    MailStageAttachment.ocr_status != "done",
                    MailStageAttachment.ocr_text.is_(None),
                ),
            )
        ).scalar_one()
        if int(missing_ocr or 0) > 0:
            raise ValueError("ocr_not_ready")
    if not item.prematch_entity_id:
        raise ValueError("prematch_entity_missing")
    if min_matching_score is not None:
        required = float(min_matching_score)
        actual = float(item.matching_score or 0.0)
        if actual < required:
            raise ValueError(f"matching_score_below_threshold:actual={actual:.4f},required={required:.4f}")
    attachments = db.execute(
        select(MailStageAttachment).where(
            MailStageAttachment.mail_stage_item_id == item.id,
            MailStageAttachment.deleted_at.is_(None),
        )
    ).scalars().all()
    for att in attachments:
        features = dict(att.extracted_features or {})
        missing = [str(x) for x in list(features.get("required_missing") or [])]
        # Re-validate missing fields against current prefill to avoid stale
        # required_missing values blocking confirms after manual/form updates.
        if effective_code in INVOICE_CLASSIFICATIONS and missing:
            preview = build_attachment_invoice_preview(item, att)
            prefill = dict(preview.get("prefill") or {})
            filtered_missing: list[str] = []
            for field in missing:
                if field == "sender_company":
                    # Not a hard blocker for invoice classification confirm.
                    continue
                value = prefill.get(field)
                if value is not None and str(value).strip():
                    continue
                filtered_missing.append(field)
            missing = filtered_missing
        flags = [str(x) for x in list(features.get("validation_flags") or [])]
        if effective_code in INVOICE_CLASSIFICATIONS:
            preview = build_attachment_invoice_preview(item, att)
            preview_flags = [str(x) for x in list(preview.get("validation_flags") or [])]
            for flag in preview_flags:
                if flag not in flags:
                    flags.append(flag)
            finalize_contract = preview.get("finalize_contract") if isinstance(preview.get("finalize_contract"), dict) else {}
            blocking = [str(x) for x in list(finalize_contract.get("blocking_reasons") or [])]
            contract_missing = [str(x) for x in list(finalize_contract.get("required_missing") or [])]
            for field in contract_missing:
                if field not in missing:
                    missing.append(field)
            if blocking and "policy_blocking_reasons" not in flags:
                flags.append("policy_blocking_reasons")
        if only_ready and missing:
            raise ValueError(f"classification_required_fields_missing:{','.join(missing[:8])}")
        if only_ready and any(("suspicious" in flag) or ("implausible" in flag) for flag in flags):
            raise ValueError(f"classification_validation_flags:{','.join(flags[:8])}")


def _is_already_archived_mailbox_message(db: Session, *, mailbox: str, message_id: str) -> bool:
    in_documents_email = db.execute(
        select(DocumentsEmail.id).where(
            DocumentsEmail.mailbox == mailbox,
            DocumentsEmail.message_id_o365 == message_id,
            DocumentsEmail.deleted_at.is_(None),
            DocumentsEmail.processing_state.in_(["matched_confirmed", "committed"]),
        )
    ).scalar_one_or_none()
    if in_documents_email is not None:
        return True
    in_storage = db.execute(
        select(MailStorage.id).where(
            MailStorage.message_mailbox == mailbox,
            MailStorage.message_id_o365 == message_id,
            MailStorage.deleted_at.is_(None),
            MailStorage.processing_state.in_(["matched_confirmed", "committed"]),
        )
    ).scalar_one_or_none()
    return in_storage is not None


def _is_already_archived_message(db: Session, *, item: MailStageItem) -> bool:
    return _is_already_archived_mailbox_message(
        db,
        mailbox=item.mailbox,
        message_id=item.message_id,
    )


def _commit_stage_item_strict(
    db: Session,
    *,
    item: MailStageItem,
    only_ready: bool,
    min_matching_score: float | None,
    allow_manual_without_ocr: bool,
) -> tuple[MailStageItem, MailStageActionEvent, bool]:
    _validate_confirmable(
        db,
        item,
        only_ready=only_ready,
        min_matching_score=min_matching_score,
        allow_manual_without_ocr=allow_manual_without_ocr,
    )
    item, event = apply_stage_item_action(
        db,
        item_id=item.id,
        action_type="link_entity",
        payload={
            "entity_id": item.prematch_entity_id,
            "entity_kind": item.entity_kind,
            "label": item.prematch_label,
        },
        auto_commit=False,
    )
    item.processing_state = "committed"
    item.committed_at = datetime.now(UTC)

    skipped_archived = _is_already_archived_message(db, item=item)
    if skipped_archived:
        event = _create_action_event(
            db,
            item_id=item.id,
            action_type="archive_guard_skip",
            status="skipped",
            message="stage item already exists in archive projection",
            payload={
                "mailbox": item.mailbox,
                "message_id": item.message_id,
                "reason": "already_archived",
            },
        )
    else:
        _persist_stage_item_to_storage(db, item=item)
    return item, event, skipped_archived


def confirm_stage_item(
    db: Session,
    *,
    item_id: UUID,
    only_ready: bool = True,
    min_matching_score: float | None = None,
    allow_manual_without_ocr: bool = False,
) -> tuple[MailStageItem, MailStageActionEvent]:
    item = db.get(MailStageItem, item_id)
    if not item or item.deleted_at is not None:
        raise ValueError("Stage item not found")
    item, event, _ = _commit_stage_item_strict(
        db,
        item=item,
        only_ready=only_ready,
        min_matching_score=min_matching_score,
        allow_manual_without_ocr=allow_manual_without_ocr,
    )
    db.commit()
    db.refresh(item)
    db.refresh(event)
    return item, event


def batch_confirm_stage_items(
    db: Session,
    *,
    item_ids: list[UUID],
    batch_size: int = 50,
    only_ready: bool = True,
    min_matching_score: float | None = None,
    allow_manual_without_ocr: bool = False,
) -> dict[str, Any]:
    ids = [UUID(str(i)) for i in item_ids]
    if not ids:
        return {
            "total_requested": 0,
            "total_processed": 0,
            "total_failed": 0,
            "total_skipped": 0,
            "chunks": [],
        }

    chunks: list[dict[str, Any]] = []
    total_processed = 0
    total_failed = 0
    total_skipped = 0
    step = max(1, min(batch_size, 100))
    for batch_index, start in enumerate(range(0, len(ids), step), start=1):
        sub_ids = ids[start : start + step]
        rows = db.execute(
            select(MailStageItem).where(
                MailStageItem.id.in_(sub_ids),
                MailStageItem.deleted_at.is_(None),
            )
        ).scalars().all()
        rows_by_id = {row.id: row for row in rows}
        processed = 0
        failed = 0
        skipped = 0
        failed_item_ids: list[str] = []
        skipped_item_ids: list[str] = []
        failed_reasons: dict[str, str] = {}

        for sub_id in sub_ids:
            row = rows_by_id.get(sub_id)
            if row is None:
                failed += 1
                sub_id_str = str(sub_id)
                failed_item_ids.append(sub_id_str)
                failed_reasons[sub_id_str] = "stage_item_not_found"
                continue
            try:
                _, _, skipped_archived = _commit_stage_item_strict(
                    db,
                    item=row,
                    only_ready=only_ready,
                    min_matching_score=min_matching_score,
                    allow_manual_without_ocr=allow_manual_without_ocr,
                )
                if skipped_archived:
                    skipped += 1
                    skipped_item_ids.append(str(row.id))
                else:
                    processed += 1
            except ValueError as exc:
                if str(exc) == "item_not_staged":
                    skipped += 1
                    skipped_item_ids.append(str(row.id))
                    continue
                failed += 1
                row_id_str = str(row.id)
                failed_item_ids.append(row_id_str)
                failed_reasons[row_id_str] = str(exc)
        db.commit()
        chunks.append(
            {
                "batch_index": batch_index,
                "requested": len(sub_ids),
                "processed": processed,
                "failed": failed,
                "failed_item_ids": failed_item_ids,
                "failed_reasons": failed_reasons,
                "skipped_item_ids": skipped_item_ids,
            }
        )
        total_processed += processed
        total_failed += failed
        total_skipped += skipped

    return {
        "total_requested": len(ids),
        "total_processed": int(total_processed),
        "total_failed": int(total_failed),
        "total_skipped": int(total_skipped),
        "chunks": chunks,
    }


def batch_commit_stage_items(
    db: Session,
    *,
    item_ids: list[UUID],
    batch_size: int = 50,
    only_ready: bool = True,
) -> dict[str, Any]:
    out = batch_confirm_stage_items(
        db,
        item_ids=item_ids,
        batch_size=batch_size,
        only_ready=only_ready,
        min_matching_score=None,
        allow_manual_without_ocr=False,
    )
    chunks = [
        {
            "batch_index": chunk.get("batch_index", 0),
            "requested": chunk.get("requested", 0),
            "processed": chunk.get("processed", 0),
            "failed": chunk.get("failed", 0),
            "failed_item_ids": chunk.get("failed_item_ids", []),
            "failed_reasons": chunk.get("failed_reasons", {}),
        }
        for chunk in out.get("chunks", [])
    ]
    remaining = (
        db.execute(
            select(func.count(MailStageItem.id)).where(
                MailStageItem.deleted_at.is_(None),
                MailStageItem.processing_state == "staged",
            )
        ).scalar_one()
        or 0
    )
    return {
        "total_requested": int(out.get("total_requested", 0)),
        "total_processed": int(out.get("total_processed", 0)),
        "total_failed": int(out.get("total_failed", 0)),
        "remaining": int(remaining),
        "chunks": chunks,
    }


def list_mail_archive(
    db: Session,
    *,
    q: str | None = None,
    classification_type: str | None = None,
    entity_kind: str | None = None,
    processing_state: str | None = None,
    run_id: UUID | None = None,
    limit: int = 200,
) -> list[MailStorage]:
    stmt = select(MailStorage).where(MailStorage.deleted_at.is_(None))
    if run_id:
        stage_item_ids = db.execute(
            select(MailStageItem.id).where(
                MailStageItem.deleted_at.is_(None),
                MailStageItem.run_id == run_id,
                MailStageItem.processing_state.in_(["matched_confirmed", "committed"]),
            )
        ).scalars().all()
        if not stage_item_ids:
            return []
        stmt = stmt.where(MailStorage.source_stage_item_id.in_(stage_item_ids))
    if classification_type:
        normalized = _effective_doc_type_code(classification_type)
        aliases = _classification_aliases(normalized)
        stmt = stmt.where(MailStorage.classification_type.in_(aliases))
    if entity_kind:
        stmt = stmt.where(MailStorage.entity_kind == entity_kind)
    if processing_state:
        stmt = stmt.where(MailStorage.processing_state == processing_state)
    if q and q.strip():
        needle = f"%{q.strip()}%"
        stmt = stmt.where(
            or_(
                MailStorage.message_subject.ilike(needle),
                MailStorage.message_sender_name.ilike(needle),
                MailStorage.message_sender_email.ilike(needle),
                MailStorage.message_text.ilike(needle),
            )
        )
    stmt = stmt.order_by(MailStorage.created_at.desc()).limit(max(1, min(limit, 1000)))
    return db.execute(stmt).scalars().all()


def list_mailbox_folders(
    db: Session,
    *,
    mailbox: str | None = None,
) -> list[DocumentsEmailFolder]:
    stmt = select(DocumentsEmailFolder).where(DocumentsEmailFolder.deleted_at.is_(None))
    if mailbox:
        stmt = stmt.where(DocumentsEmailFolder.mailbox == mailbox)
    stmt = stmt.order_by(DocumentsEmailFolder.relative_path.asc())
    return db.execute(stmt).scalars().all()


def list_mailbox_messages(
    db: Session,
    *,
    mailbox: str | None = None,
    folder_id: str | None = None,
    q: str | None = None,
    classification_type: str | None = None,
    entity_kind: str | None = None,
    date_from: datetime | None = None,
    date_to: datetime | None = None,
    limit: int = 200,
    offset: int = 0,
) -> list[DocumentsEmail]:
    stmt = select(DocumentsEmail).where(
        DocumentsEmail.deleted_at.is_(None),
        DocumentsEmail.processing_state.in_(["matched_confirmed", "committed"]),
    )
    if mailbox:
        stmt = stmt.where(DocumentsEmail.mailbox == mailbox)
    if folder_id:
        stmt = stmt.where(DocumentsEmail.folder_id_o365 == folder_id)
    if classification_type:
        normalized = _effective_doc_type_code(classification_type)
        aliases = _classification_aliases(normalized)
        stmt = stmt.where(DocumentsEmail.classification_type.in_(aliases))
    if entity_kind:
        stmt = stmt.where(DocumentsEmail.entity_kind == entity_kind)
    if date_from:
        stmt = stmt.where(DocumentsEmail.message_date >= date_from)
    if date_to:
        stmt = stmt.where(DocumentsEmail.message_date <= date_to)
    if q and q.strip():
        needle = f"%{q.strip()}%"
        stmt = stmt.where(
            or_(
                DocumentsEmail.subject.ilike(needle),
                DocumentsEmail.sender_name.ilike(needle),
                DocumentsEmail.sender_email.ilike(needle),
                DocumentsEmail.body_text.ilike(needle),
            )
        )
    stmt = stmt.order_by(DocumentsEmail.message_date.desc(), DocumentsEmail.created_at.desc())
    stmt = stmt.limit(max(1, min(limit, 1000))).offset(max(0, int(offset)))
    return db.execute(stmt).scalars().all()


def list_mailbox_threads(
    db: Session,
    *,
    mailbox: str | None = None,
    folder_id: str | None = None,
    q: str | None = None,
    classification_type: str | None = None,
    entity_kind: str | None = None,
    limit: int = 200,
) -> list[DocumentsEmailThread]:
    sub = select(DocumentsEmail.thread_key).where(
        DocumentsEmail.deleted_at.is_(None),
        DocumentsEmail.processing_state.in_(["matched_confirmed", "committed"]),
    )
    if mailbox:
        sub = sub.where(DocumentsEmail.mailbox == mailbox)
    if folder_id:
        sub = sub.where(DocumentsEmail.folder_id_o365 == folder_id)
    if classification_type:
        normalized = _effective_doc_type_code(classification_type)
        aliases = _classification_aliases(normalized)
        sub = sub.where(DocumentsEmail.classification_type.in_(aliases))
    if entity_kind:
        sub = sub.where(DocumentsEmail.entity_kind == entity_kind)
    if q and q.strip():
        needle = f"%{q.strip()}%"
        sub = sub.where(
            or_(
                DocumentsEmail.subject.ilike(needle),
                DocumentsEmail.sender_name.ilike(needle),
                DocumentsEmail.sender_email.ilike(needle),
                DocumentsEmail.body_text.ilike(needle),
            )
        )
    sub = sub.distinct()

    stmt = select(DocumentsEmailThread).where(
        DocumentsEmailThread.deleted_at.is_(None),
        DocumentsEmailThread.thread_key.in_(sub),
    )
    if mailbox:
        stmt = stmt.where(DocumentsEmailThread.mailbox == mailbox)
    stmt = stmt.order_by(DocumentsEmailThread.last_message_date.desc(), DocumentsEmailThread.created_at.desc())
    stmt = stmt.limit(max(1, min(limit, 1000)))
    return db.execute(stmt).scalars().all()


def get_mailbox_thread_detail(
    db: Session,
    *,
    thread_key: str,
    mailbox: str | None = None,
) -> tuple[DocumentsEmailThread, list[DocumentsEmail]]:
    thread_stmt = select(DocumentsEmailThread).where(
        DocumentsEmailThread.deleted_at.is_(None),
        DocumentsEmailThread.thread_key == thread_key,
    )
    if mailbox:
        thread_stmt = thread_stmt.where(DocumentsEmailThread.mailbox == mailbox)
    thread = db.execute(thread_stmt).scalar_one_or_none()
    if not thread:
        raise ValueError("thread_not_found")
    msg_stmt = select(DocumentsEmail).where(
        DocumentsEmail.deleted_at.is_(None),
        DocumentsEmail.thread_key == thread.thread_key,
        DocumentsEmail.processing_state.in_(["matched_confirmed", "committed"]),
    )
    if mailbox:
        msg_stmt = msg_stmt.where(DocumentsEmail.mailbox == mailbox)
    messages = db.execute(
        msg_stmt.order_by(DocumentsEmail.message_date.asc(), DocumentsEmail.created_at.asc())
    ).scalars().all()
    return thread, messages


def upsert_invoice_for_stage_attachment(
    db: Session,
    *,
    attachment_id: UUID,
    payload: dict[str, Any],
) -> dict[str, Any]:
    att = db.get(MailStageAttachment, attachment_id)
    if not att or att.deleted_at is not None:
        raise ValueError("Attachment not found")
    item = db.get(MailStageItem, att.mail_stage_item_id)
    if not item or item.deleted_at is not None:
        raise ValueError("Stage item not found")
    doc = db.execute(
        select(Document)
        .where(
            Document.content_hash == att.file_hash,
            Document.deleted_at.is_(None),
        )
        .order_by(Document.created_at.desc())
        .limit(1)
    ).scalar_one_or_none()
    if doc is None:
        effective_code = _effective_doc_type_code(item.classification_type)
        if effective_code not in INVOICE_CLASSIFICATIONS:
            raise ValueError("Attachment is not classified as invoice")
        doc_type_code = CLASSIFICATION_TO_DOC_TYPE.get(item.classification_type) or effective_code
        doc_type_id = _resolve_document_type_id(db, doc_type_code or "")
        if not doc_type_id:
            raise ValueError("Invoice document type missing")
        file_path = Path(att.storage_path)
        if not file_path.exists():
            raise ValueError("Attachment file missing")
        doc = Document(
            document_type_id=doc_type_id,
            file_path=str(file_path),
            original_filename=att.attachment_name,
            mime_type=att.mime_type or "application/octet-stream",
            size_bytes=att.size_bytes,
            source=DocumentSource.email.value,
            owner_kind=OwnerKind.supplier.value if item.entity_kind == "lieferant" else OwnerKind.contractor.value,
            owner_id=UUID(item.prematch_entity_id) if item.prematch_entity_id and re.fullmatch(r"[0-9a-fA-F-]{36}", item.prematch_entity_id) else None,
            content_hash=att.file_hash,
            ocr_text=att.ocr_text,
            translation_text_de=(att.extracted_features or {}).get("invoice_text_german")
            or (att.extracted_features or {}).get("translation_text_de"),
            review_status=ReviewStatus.classified.value,
            status=DocumentStatus.assigned.value,
            notes=f"mail_stage_item={item.id}",
        )
        db.add(doc)
        db.flush()
    else:
        if not doc.ocr_text and att.ocr_text:
            doc.ocr_text = att.ocr_text
        if not doc.translation_text_de:
            doc.translation_text_de = (att.extracted_features or {}).get("invoice_text_german") or (
                att.extracted_features or {}
            ).get("translation_text_de")
    payload = dict(payload or {})
    if not payload.get("invoices_text_original"):
        payload["invoices_text_original"] = (att.extracted_features or {}).get("invoices_text_original") or att.ocr_text
    if not payload.get("invoice_text_german"):
        payload["invoice_text_german"] = (att.extracted_features or {}).get("invoice_text_german") or (
            att.extracted_features or {}
        ).get("translation_text_de")
    if "policy_decision_version" not in payload:
        payload["policy_decision_version"] = "invoice-policy-v1"
    invoice_row = document_invoices.upsert_invoice_by_document_id(
        db,
        document_id=doc.id,
        payload=payload,
        source_stage_item_id=item.id,
    )
    return {
        "document_id": str(doc.id),
        "invoice_id": str(invoice_row.id),
    }


def get_cron_state(db: Session, *, mailbox: str) -> MailStageMailboxState:
    return get_or_create_mailbox_state(db, mailbox=mailbox)


def patch_cron_state(
    db: Session,
    *,
    mailbox: str,
    cron_enabled: bool | None = None,
    cron_interval_minutes: int | None = None,
    next_run_at: datetime | None = None,
) -> MailStageMailboxState:
    row = get_or_create_mailbox_state(db, mailbox=mailbox)
    if cron_enabled is not None:
        row.cron_enabled = bool(cron_enabled)
    if cron_interval_minutes is not None:
        row.cron_interval_minutes = max(1, min(int(cron_interval_minutes), 1440))
    if next_run_at is not None:
        row.next_run_at = next_run_at
    elif row.cron_enabled and row.next_run_at is None:
        row.next_run_at = datetime.now(UTC) + timedelta(minutes=row.cron_interval_minutes)
    db.commit()
    db.refresh(row)
    return row


def build_stage_kpis(db: Session) -> dict[str, Any]:
    total_open = (
        db.execute(
            select(func.count(MailStageItem.id)).where(
                MailStageItem.deleted_at.is_(None),
                MailStageItem.processing_state == "staged",
            )
        ).scalar_one()
        or 0
    )
    total_committed = (
        db.execute(
            select(func.count(MailStageItem.id)).where(
                MailStageItem.deleted_at.is_(None),
                MailStageItem.processing_state == "committed",
            )
        ).scalar_one()
        or 0
    )
    total_discarded = (
        db.execute(
            select(func.count(MailStageItem.id)).where(
                MailStageItem.deleted_at.is_(None),
                MailStageItem.processing_state == "discarded",
            )
        ).scalar_one()
        or 0
    )
    sonstiges_count = (
        db.execute(
            select(func.count(MailStageItem.id)).where(
                MailStageItem.deleted_at.is_(None),
                MailStageItem.processing_state == "staged",
                MailStageItem.classification_type == "other",
            )
        ).scalar_one()
        or 0
    )
    matched_count = (
        db.execute(
            select(func.count(MailStageItem.id)).where(
                MailStageItem.deleted_at.is_(None),
                MailStageItem.matching_status == "matched",
            )
        ).scalar_one()
        or 0
    )
    review_count = (
        db.execute(
            select(func.count(MailStageItem.id)).where(
                MailStageItem.deleted_at.is_(None),
                MailStageItem.matching_status == "needs_review",
            )
        ).scalar_one()
        or 0
    )
    denominator = max(1, int(total_open + total_committed + total_discarded))
    return {
        "total_open": int(total_open),
        "total_committed": int(total_committed),
        "total_discarded": int(total_discarded),
        "sonstiges_count": int(sonstiges_count),
        "auto_match_rate": round(float(matched_count) / denominator, 4),
        "review_rate": round(float(review_count) / denominator, 4),
    }
