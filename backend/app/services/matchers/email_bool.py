"""Email-level Bool/heuristic matcher for Stage-1 mail classification and identity."""
from __future__ import annotations

import re
import unicodedata
from collections import Counter
from typing import Any
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.contractor import Contractor
from app.models.contractor_contact import ContractorContact
from app.models.customer import Customer
from app.models.customer_contact import CustomerContact
from app.models.document import DocumentType
from app.models.document_value_buzzword import DocumentValueBuzzword
from app.models.mail_stage import MailStageItem
from app.models.mandant import Mandant
from app.models.mandant_contact import MandantContact
from app.models.supplier import Supplier
from app.models.supplier_contact import SupplierContact
from app.services.matchers.classification_validate import (
    infer_classification_from_text,
    pick_validated_doc_type,
    validate_classification_candidate,
)
from app.services.mail_stage_matching_contract import (
    apply_contact_pick_from_abgleich,
    clear_entscheidung_keys,
    ensure_abgleich_snapshot,
    has_manual_contact_override,
    pick_contact_from_abgleich,
    read_abgleich,
    read_identity_candidates,
    read_legacy_flat,
    read_entscheidung,
    write_entscheidung,
    write_pipeline,
)
from app.services.matchers.doc_type_buzzwords import (
    build_classification_text_blob,
    match_doc_type_from_buzzwords,
    match_doc_type_scored,
)
from app.services.matchers.types import MailContext, MailDecision
from app.services.text_extraction import detect_document_type_with_llm

_IDENTITY_RESOLUTION_VERSION = 4
_DOC_TYPE_CODES_CACHE: dict[int, tuple[list[str], list[str]]] = {}


def clear_matcher_session_cache(db: Session | None = None) -> None:
    if db is None:
        _DOC_TYPE_CODES_CACHE.clear()
        return
    cache_key = id(db)
    _DOC_TYPE_CODES_CACHE.pop(cache_key, None)


INVOICE_CLASSIFICATIONS = {
    "subcontractor_invoice",
    "supplier_invoice",
    "ausgangsrechnung",
}

ENTITY_KIND_TO_EMAIL_DOC_TYPE = {
    "subunternehmer": "emailcontractors",
    "subunternehmerkontakt": "emailcontractors",
    "lieferant": "emailsuppliers",
    "lieferantenkontakt": "emailsuppliers",
    "kunde": "emailcustomers",
    "kundenkontakt": "emailcustomers",
    "mandant": "emailcustomers",
    "mandantkontakt": "emailteam",
}

EMAIL_STORAGE_DOC_TYPES = frozenset(
    {
        "emailcustomers",
        "emailsuppliers",
        "emailcontractors",
        "emailteam",
        "emailnewsletter",
        "abwesenheitsnotiz",
    }
)

SENDER_DRIVEN_EMAIL_DOC_TYPES = frozenset({"emailnewsletter", "abwesenheitsnotiz"})

CLASSIFICATION_TO_DOC_TYPE = {
    "subcontractor_invoice": "subcontractor_invoice",
    "supplier_invoice": "supplier_invoice",
    "ausgangsrechnung": "ausgangsrechnung",
    "invoice_attachment": "invoice_attachment",
    "subcontractor_timesheet": "subcontractor_timesheet",
    "customer_timesheet": "customer_timesheet",
    "purchase_order": "purchase_order",
    "order_attachment": "order_attachment",
    "contract_attachment": "contract_attachment",
    "construction_plan": "construction_plan",
    "bank_statement": "bank_statement",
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
    for src, dst in {"ł": "l", "ø": "o", "æ": "ae", "œ": "oe", "ß": "ss"}.items():
        s = s.replace(src, dst)
    return re.sub(r"[^a-z0-9]+", "", s)


def extract_email_domain(email: str | None) -> str | None:
    raw = str(email or "").strip().lower()
    if not raw or "@" not in raw:
        return None
    domain = raw.rsplit("@", 1)[-1].strip()
    return domain or None


GENERIC_EMAIL_DOMAINS = frozenset(
    {
        "gmail.com",
        "googlemail.com",
        "gmx.de",
        "gmx.net",
        "web.de",
        "yahoo.com",
        "yahoo.de",
        "hotmail.com",
        "outlook.com",
        "outlook.de",
        "icloud.com",
        "t-online.de",
        "live.com",
        "aol.com",
        "mail.de",
        "proton.me",
        "protonmail.com",
        "wp.pl",
    }
)


def is_generic_email_domain(domain: str | None) -> bool:
    normalized = normalize_email_domain(domain)
    if not normalized:
        return False
    return normalized in GENERIC_EMAIL_DOMAINS


def _levenshtein_distance(left: str, right: str) -> int:
    if left == right:
        return 0
    if not left:
        return len(right)
    if not right:
        return len(left)
    prev = list(range(len(right) + 1))
    for i, left_char in enumerate(left, start=1):
        curr = [i]
        for j, right_char in enumerate(right, start=1):
            cost = 0 if left_char == right_char else 1
            curr.append(min(prev[j] + 1, curr[j - 1] + 1, prev[j - 1] + cost))
        prev = curr
    return prev[-1]


def email_local_parts_near_match(left: str | None, right: str | None, *, max_distance: int = 1) -> bool:
    left_raw = str(left or "").strip().lower()
    right_raw = str(right or "").strip().lower()
    if not left_raw or not right_raw or "@" not in left_raw or "@" not in right_raw:
        return False
    left_local, left_domain = left_raw.split("@", 1)
    right_local, right_domain = right_raw.split("@", 1)
    if left_domain != right_domain or left_local == right_local:
        return False
    if min(len(left_local), len(right_local)) < 6:
        return False
    return _levenshtein_distance(left_local, right_local) <= max_distance


def normalize_email_domain(value: str | None) -> str | None:
    raw = str(value or "").strip().lower()
    if not raw:
        return None
    if raw.startswith("@"):
        raw = raw[1:]
    return raw or None


def email_domain_suffixes(domain: str | None) -> set[str]:
    """All domain suffixes with at least one dot, e.g. a.b.example.com -> {a.b.example.com, b.example.com, example.com}."""
    normalized = normalize_email_domain(domain)
    if not normalized:
        return set()
    parts = [part for part in normalized.split(".") if part]
    if len(parts) < 2:
        return {normalized}
    suffixes = set()
    for idx in range(0, len(parts) - 1):
        suffix = ".".join(parts[idx:])
        if "." in suffix:
            suffixes.add(suffix)
    return suffixes or {normalized}


def email_domains_match(probe_domain: str | None, registered_domain: str | None) -> bool:
    probe = normalize_email_domain(probe_domain)
    registered = normalize_email_domain(registered_domain)
    if not probe or not registered:
        return False
    if probe == registered:
        return True
    if probe.endswith(f".{registered}") or registered.endswith(f".{probe}"):
        return True
    return bool(email_domain_suffixes(probe) & email_domain_suffixes(registered))


def sender_matches_domain_pattern(sender_domain: str | None, pattern: str | None) -> bool:
    return email_domains_match(sender_domain, pattern)


def load_entity_email_patterns(db: Session) -> dict[tuple[str, str], list[dict[str, Any]]]:
    from app.models.entity_email_match_pattern import EntityEmailMatchPattern

    rows = db.execute(
        select(EntityEmailMatchPattern).where(
            EntityEmailMatchPattern.deleted_at.is_(None),
            EntityEmailMatchPattern.active.is_(True),
        )
    ).scalars().all()
    grouped: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for row in rows:
        key = (str(row.entity_kind or "").strip(), str(row.entity_id))
        grouped.setdefault(key, []).append(
            {
                "pattern": str(row.pattern or "").strip().lower(),
                "match_mode": str(row.match_mode or "domain_suffix"),
                "priority": int(row.priority or 100),
                "reason_code": str(row.reason_code or "identity_email_pattern_match"),
            }
        )
    for key in grouped:
        grouped[key].sort(key=lambda item: (int(item.get("priority") or 100), str(item.get("pattern") or "")))
    return grouped


def build_name_keys(
    first_name: str | None,
    last_name: str | None,
    *,
    extra: list[str | None] | None = None,
) -> list[str]:
    keys: list[str] = []
    fn = str(first_name or "").strip()
    ln = str(last_name or "").strip()
    if fn and ln:
        keys.extend([f"{fn} {ln}", f"{ln} {fn}", f"{ln}, {fn}"])
    elif fn:
        keys.append(fn)
    elif ln:
        keys.append(ln)
    for item in extra or []:
        value = str(item or "").strip()
        if value:
            keys.append(value)
    return keys


def collect_entity_domains(
    *,
    email_domain: str | None = None,
    emails: list[str | None] | None = None,
) -> set[str]:
    domains: set[str] = set()
    normalized = normalize_email_domain(email_domain)
    if normalized:
        domains.add(normalized)
    for email in emails or []:
        domain = extract_email_domain(email)
        if domain:
            domains.add(domain)
    return domains


def effective_doc_type_code(classification_type: str | None) -> str:
    raw = (classification_type or "").strip()
    if not raw:
        return "other"
    if raw.startswith("DocumentTypeCode."):
        raw = raw.split(".", 1)[1].strip()
    return CLASSIFICATION_TO_DOC_TYPE.get(raw, raw)


def same_classification_family(left: str | None, right: str | None) -> bool:
    return effective_doc_type_code(left) == effective_doc_type_code(right)


def _validation_blob(
    *,
    subject: str | None,
    document_text: str | None,
    attachment_names: list[str] | None,
) -> str:
    """Match classify_attachment_after_text: filename + subject must participate in validation."""
    return " ".join(
        part
        for part in (
            str(subject or "").strip(),
            str(document_text or "").strip(),
            " ".join(str(name or "").strip() for name in (attachment_names or []) if str(name or "").strip()),
        )
        if part
    ).strip()


def arbitrate_attachment_classification(
    *,
    subject: str | None = None,
    sender: str | None = None,
    attachment_names: list[str] | None = None,
    document_text: str | None = None,
    heuristic_code: str | None,
    llm_code: str | None,
    llm_confidence: float = 0.0,
    llm_alternatives: list[str] | None = None,
    mail_direction: str | None = None,
    mail_classification: str | None = None,
    entity_kind: str | None = None,
) -> tuple[str, str, list[str]]:
    from app.services.matchers.classification_arbitrator import arbitrate_doc_type_signals
    from app.services.matchers.classification_validate import _looks_like_invoice_document

    heuristic = effective_doc_type_code(heuristic_code)
    llm = effective_doc_type_code(llm_code)
    flags: list[str] = []

    signal_code, signal_reasons = arbitrate_doc_type_signals(
        subject=subject,
        sender=sender,
        attachment_names=attachment_names,
        document_text=document_text,
        heuristic_code=heuristic,
        mail_direction=mail_direction,
        entity_kind=entity_kind,
    )
    flags.extend(signal_reasons)
    if signal_code:
        flags.append(f"signal_arbitration:{signal_code}")

    mail_invoice_locked = str(mail_classification or "").strip().lower() == "email_rechnungen"
    schein_heuristic_codes = {
        "tax_certificate",
        "a1",
        "welder_pass",
        "forklift_license",
        "lift_platform_license",
        "insurance",
        "first_aid_certificate",
        "trade_registration",
        "other_proof",
        "subschein",
        "su_scheine",
    }
    if mail_invoice_locked and heuristic in schein_heuristic_codes:
        from app.services.matchers.classification_validate import _has_strong_schein_doc_marker
        blob = " ".join(
            str(part or "").strip()
            for part in (subject, sender, document_text, " ".join(attachment_names or []))
            if str(part or "").strip()
        ).lower()
        # A document with strong schein-specific content must not be overridden
        # by an invoice bucket derived purely from the email subject.
        _doc_has_strong_schein = _has_strong_schein_doc_marker(str(document_text or ""), heuristic)
        if signal_code in INVOICE_CLASSIFICATIONS and not _doc_has_strong_schein:
            flags.append("mail_invoice_lock_overrides_schein_heuristic")
            return signal_code, "mail_invoice_lock_overrides_schein_heuristic", flags
        if llm in INVOICE_CLASSIFICATIONS and llm_confidence >= 0.55 and not _doc_has_strong_schein:
            flags.append("mail_invoice_lock_llm_invoice")
            return llm, "mail_invoice_lock_llm_invoice", flags
        if _looks_like_invoice_document(blob) and not _doc_has_strong_schein:
            winner = (
                "subcontractor_invoice"
                if "subunternehmer" in blob or "faktura" in blob or ".pl" in str(sender or "").lower()
                else "supplier_invoice"
            )
            flags.append("mail_invoice_lock_invoice_document")
            return winner, "mail_invoice_lock_invoice_document", flags

    subject_low = str(subject or "").lower()
    subject_invoice_hint = any(token in subject_low for token in ("rechnung", "invoice", "faktura", "abrechnung"))
    schein_heuristic = heuristic in {
        "tax_certificate",
        "a1",
        "welder_pass",
        "forklift_license",
        "lift_platform_license",
        "insurance",
        "first_aid_certificate",
        "trade_registration",
        "other_proof",
        "subschein",
    }
    if (
        schein_heuristic
        and llm in INVOICE_CLASSIFICATIONS
        and llm_confidence >= 0.75
        and (subject_invoice_hint or signal_code in INVOICE_CLASSIFICATIONS)
    ):
        from app.services.matchers.classification_validate import _has_strong_schein_doc_marker
        if not _has_strong_schein_doc_marker(str(document_text or ""), heuristic):
            winner = signal_code if signal_code in INVOICE_CLASSIFICATIONS else llm
            flags.append("invoice_subject_overrides_schein_heuristic")
            return winner, "invoice_subject_overrides_schein_heuristic", flags

    ordered_candidates: list[tuple[str | None, str, float | None]] = []
    if signal_code:
        ordered_candidates.append((signal_code, "signal", 1.0))
    if heuristic:
        ordered_candidates.append((heuristic, "heuristic", 1.0))
    if llm:
        ordered_candidates.append((llm, "llm", llm_confidence))
    seen_codes = {effective_doc_type_code(code) for code, _, _ in ordered_candidates if code}
    for alt in llm_alternatives or []:
        alt_code = effective_doc_type_code(alt)
        if not alt_code or alt_code in seen_codes:
            continue
        ordered_candidates.append((alt_code, "llm_alternative", llm_confidence * 0.9))
        seen_codes.add(alt_code)

    validation_blob = _validation_blob(
        subject=subject,
        document_text=document_text,
        attachment_names=attachment_names,
    )
    picked, pick_reasons, pick_meta = pick_validated_doc_type(
        text=validation_blob,
        ordered_candidates=ordered_candidates,
    )
    flags.extend(pick_reasons)
    if picked:
        winner_source = str(pick_meta.get("winner_source") or "validated")
        return picked, f"validated_linear:{winner_source}", flags

    base = signal_code if signal_code else heuristic
    if base:
        base_validated, base_reasons = validate_classification_candidate(base, text=validation_blob)
        if not base_validated:
            flags.extend(base_reasons)
            flags.append("base_candidate_rejected_after_validation")
            base = "other"
    if not llm or llm == "other":
        return base, "signal_or_heuristic_primary_no_llm_signal", flags
    if base in {"other", "other_proof"}:
        if llm_confidence >= 0.55:
            flags.append("llm_proposal_accepted_other_fallback")
            return llm, f"llm_proposal_fallback:{llm_confidence:.2f}", flags
        flags.append("llm_proposal_rejected_low_confidence")
        return base, f"heuristic_primary_llm_low_conf:{llm_confidence:.2f}", flags
    if same_classification_family(base, llm):
        flags.append("llm_proposal_same_family")
        return base, "heuristic_primary_same_family", flags
    if (
        llm in INVOICE_CLASSIFICATIONS
        and llm_confidence >= 0.88
        and base not in INVOICE_CLASSIFICATIONS
        and (signal_code in INVOICE_CLASSIFICATIONS or llm_confidence >= 0.92)
    ):
        flags.append("llm_proposal_accepted_invoice_override")
        return llm, f"llm_proposal_invoice_override:{llm_confidence:.2f}", flags
    if llm_confidence >= 0.92:
        flags.append("llm_proposal_rejected_conflict_high_conf")
    else:
        flags.append("llm_proposal_rejected_conflict")
    return base, f"heuristic_primary_conflict_with_llm:{llm_confidence:.2f}", flags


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


INTERNAL_MAIL_DOMAINS = frozenset({"askb.eu"})


def is_internal_mailbox_email(email: str | None, mailbox: str | None = None) -> bool:
    low = str(email or "").strip().lower()
    if not low or "@" not in low:
        return False
    mb = str(mailbox or "").strip().lower()
    if mb and low == mb:
        return True
    domain = extract_email_domain(low)
    return domain in INTERNAL_MAIL_DOMAINS


def merge_recipient_address_hints(
    *,
    graph_to_recipients: list[str] | None = None,
    body_recipient_hints: list[str] | None = None,
) -> list[str]:
    out: list[str] = []
    for source in (graph_to_recipients or [], body_recipient_hints or []):
        for addr in source:
            low = str(addr or "").strip().lower()
            if low and low not in out:
                out.append(low)
    return out[:20]


def infer_mail_direction(
    *,
    source_folder_path: str | None,
    source_folder_name: str | None,
    sender_email: str | None,
    mailbox: str | None,
) -> str:
    folder = str(source_folder_path or source_folder_name or "").lower()
    if "sent items" in folder or "gesendet" in folder or "postausgang" in folder or "/sent/" in folder:
        return "sent"
    sender = str(sender_email or "").strip().lower()
    mb = str(mailbox or "").strip().lower()
    if sender and mb and sender == mb:
        return "sent"
    return "received"


def counterparty_probe_rule(
    *,
    sender_email: str | None,
    recipient_hints: list[str] | None,
    mailbox: str | None = None,
    direction: str | None = None,
) -> str:
    """Diagnostic rule tag persisted on matching_reasons.counterparty_probe_rule."""
    dir_norm = str(direction or "").strip().lower()
    sender_low = str(sender_email or "").strip().lower()
    hints = [str(h or "").strip().lower() for h in (recipient_hints or []) if str(h or "").strip()]
    external_recipients = [h for h in hints if not is_internal_mailbox_email(h, mailbox)]
    external_sender = sender_low if sender_low and not is_internal_mailbox_email(sender_low, mailbox) else None

    if dir_norm == "sent":
        return "sent_recipients"
    if dir_norm == "received":
        if external_sender:
            return "received_sender"
        if external_recipients:
            return "received_sender_fallback_recipients"
        return "received_sender"
    return "legacy_internal_external"


def resolve_counterparty_emails(
    *,
    sender_email: str | None,
    recipient_hints: list[str] | None,
    mailbox: str | None = None,
    direction: str | None = None,
) -> list[str]:
    """Counterparty probe list for P1 exact-email matching.

    Top switch: ``sent`` → external recipients; ``received`` → external sender.
    Internal addresses are never probed. Unknown direction falls back to legacy
    internal/external heuristics for backward compatibility.
    """
    sender_low = str(sender_email or "").strip().lower()
    hints = [str(h or "").strip().lower() for h in (recipient_hints or []) if str(h or "").strip()]
    dir_norm = str(direction or "").strip().lower()
    external_recipients = [h for h in hints if not is_internal_mailbox_email(h, mailbox)]
    external_sender = sender_low if sender_low and not is_internal_mailbox_email(sender_low, mailbox) else None

    if dir_norm == "sent":
        primary = external_recipients[:10] if external_recipients else [h for h in hints if h][:10]
        pool = list(primary)
        for addr in external_recipients:
            if addr not in pool:
                pool.append(addr)
    elif dir_norm == "received":
        if external_sender:
            primary = [external_sender]
            pool = list(primary)
        elif external_recipients:
            primary = external_recipients[:10]
            pool = list(primary)
        else:
            primary = []
            pool = []
    else:
        sender_is_internal = is_internal_mailbox_email(sender_low, mailbox)
        if sender_is_internal:
            primary = external_recipients[:10] if external_recipients else hints[:10]
        elif external_sender:
            primary = [external_sender]
        elif external_recipients:
            primary = external_recipients[:10]
        else:
            primary = hints[:10]
        pool = [
            *primary,
            *([external_sender] if external_sender else []),
            *external_recipients,
            *[h for h in hints if not is_internal_mailbox_email(h, mailbox)],
        ]

    if not pool:
        pool = hints[:10]

    seen: set[str] = set()
    ordered: list[str] = []
    for raw in pool:
        if raw and raw not in seen:
            seen.add(raw)
            ordered.append(raw)
    return ordered[:10]


def resolve_matching_context(
    item: MailStageItem | None = None,
    *,
    sender_email: str | None = None,
    body_preview: str | None = None,
    mailbox: str | None = None,
    source_folder_path: str | None = None,
    source_folder_name: str | None = None,
    graph_recipients: list[str] | None = None,
    matching_reasons: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Unified counterparty contract: direction, Graph/body recipients, counterparty emails."""
    reasons = dict(matching_reasons or {})
    if item is not None:
        reasons = dict(getattr(item, "matching_reasons", None) or {})
        sender_email = sender_email if sender_email is not None else item.sender_email
        body_preview = body_preview if body_preview is not None else item.body_preview
        mailbox = mailbox if mailbox is not None else item.mailbox
        source_folder_path = source_folder_path or getattr(item, "source_folder_path", None)
        source_folder_name = source_folder_name or getattr(item, "source_folder_name", None)

    cached = dict(reasons.get("email_first_cache") or {})
    recipient_addresses = list(
        reasons.get("recipient_addresses")
        or cached.get("recipient_addresses")
        or cached.get("recipient_hints")
        or []
    )
    if graph_recipients:
        body_hints = extract_recipient_hints(body_preview)
        recipient_addresses = merge_recipient_address_hints(
            graph_to_recipients=graph_recipients,
            body_recipient_hints=body_hints,
        )
    elif not recipient_addresses:
        recipient_addresses = extract_recipient_hints(body_preview)

    direction = str(reasons.get("mail_direction") or "").strip().lower() or infer_mail_direction(
        source_folder_path=source_folder_path,
        source_folder_name=source_folder_name,
        sender_email=sender_email,
        mailbox=mailbox,
    )
    counterparty_emails = resolve_counterparty_emails(
        sender_email=sender_email,
        recipient_hints=recipient_addresses,
        mailbox=mailbox,
        direction=direction,
    )
    probe_rule = counterparty_probe_rule(
        sender_email=sender_email,
        recipient_hints=recipient_addresses,
        mailbox=mailbox,
        direction=direction,
    )
    return {
        "direction": direction,
        "recipient_addresses": recipient_addresses,
        "counterparty_emails": counterparty_emails,
        "counterparty_probe_rule": probe_rule,
        "identity_source": str(reasons.get("identity_source") or "").strip().lower() or None,
        "mail_classification": str(reasons.get("mail_classification") or "").strip() or None,
    }


def ensure_item_matching_context(
    db: Session,  # noqa: ARG001 — reserved for future masterdata enrichment
    item: MailStageItem,
    *,
    graph_client: Any | None = None,
    persist: bool = True,
) -> dict[str, Any]:
    """Ensure sent/received counterparty fields exist on ``item.matching_reasons``."""
    reasons = dict(getattr(item, "matching_reasons", None) or {})
    match_ctx = resolve_matching_context(item=item, mailbox=item.mailbox)
    recipient_addresses = list(match_ctx.get("recipient_addresses") or [])
    direction = str(match_ctx.get("direction") or "received")
    counterparty_emails = list(match_ctx.get("counterparty_emails") or [])

    message_id = str(getattr(item, "message_id", None) or "").strip()
    mailbox = str(getattr(item, "mailbox", None) or "").strip()
    if direction == "sent" and not recipient_addresses and message_id and mailbox:
        try:
            from app.services.graph_mail import GraphMailClient

            client = graph_client or GraphMailClient()
            msg = client.get_message(mailbox, message_id)
            graph_recipients = list(getattr(msg, "to_recipients", None) or [])
            if graph_recipients:
                body_hints = extract_recipient_hints(item.body_preview)
                recipient_addresses = merge_recipient_address_hints(
                    graph_to_recipients=graph_recipients,
                    body_recipient_hints=body_hints,
                )
                direction = infer_mail_direction(
                    source_folder_path=getattr(item, "source_folder_path", None),
                    source_folder_name=getattr(item, "source_folder_name", None),
                    sender_email=item.sender_email,
                    mailbox=mailbox,
                )
                counterparty_emails = resolve_counterparty_emails(
                    sender_email=item.sender_email,
                    recipient_hints=recipient_addresses,
                    mailbox=mailbox,
                    direction=direction,
                )
        except Exception:
            pass

    if not counterparty_emails:
        counterparty_emails = resolve_counterparty_emails(
            sender_email=item.sender_email,
            recipient_hints=recipient_addresses,
            mailbox=item.mailbox,
            direction=direction,
        )

    from app.services.email_stage import list_stage_attachments

    attachments = list_stage_attachments(db, item.id)
    email_first_cache = build_email_first_stage_cache(
        sender_email=item.sender_email,
        sender_name=item.sender_name,
        subject=item.subject,
        body_preview=item.body_preview,
        attachment_names=[str(a.attachment_name or "") for a in attachments],
        recipient_hints=recipient_addresses,
    )
    ensure_abgleich_snapshot(
        item,
        probe_emails=counterparty_emails,
        counterparty_emails=counterparty_emails,
        counterparty_probe_rule=str(match_ctx.get("counterparty_probe_rule") or "")
        or counterparty_probe_rule(
            sender_email=item.sender_email,
            recipient_hints=recipient_addresses,
            mailbox=item.mailbox,
            direction=direction,
        ),
        recipient_addresses=recipient_addresses,
        mail_direction=direction,
    )
    write_pipeline(item, {"email_first_cache": email_first_cache})
    write_entscheidung(item, {"identity_resolution_version": _IDENTITY_RESOLUTION_VERSION})
    ensure_entity_derived_contact(db, item)
    return {
        "direction": direction,
        "recipient_addresses": recipient_addresses,
        "counterparty_emails": counterparty_emails,
        "email_first_cache": email_first_cache,
    }


def sync_entity_email_doc_type_for_kind(
    item: MailStageItem,
    *,
    has_attachments: bool | None = None,
    db: Session | None = None,
    force: bool = False,
) -> None:
    """Sync mail storage classification to resolved entity kind (incl. manual entity patch)."""
    from sqlalchemy.orm import object_session

    session = db or object_session(item)
    reasons = read_legacy_flat(item)
    if reasons.get("manual_override") and not force:
        return
    if has_attachments:
        return
    kind = str(item.entity_kind or "").strip()
    identity_kind = str(reasons.get("identity_selected_kind") or kind).strip()
    mapped = ENTITY_KIND_TO_EMAIL_DOC_TYPE.get(identity_kind) or ENTITY_KIND_TO_EMAIL_DOC_TYPE.get(kind)
    if identity_kind == "mandant" and reasons.get("mandant_contact_id") and has_attachments is False:
        mapped = "emailteam"
    if not mapped:
        return
    current = effective_doc_type_code(item.classification_type)
    if current in SENDER_DRIVEN_EMAIL_DOC_TYPES:
        return
    if looks_email_newsletter(
        subject=item.subject,
        body_preview=item.body_preview,
        sender_email=item.sender_email,
        db=session,
    ):
        return
    if current != mapped:
        item.classification_type = mapped
        write_entscheidung(item, {"mail_classification": mapped})


def sync_mail_classification_from_entity(
    item: MailStageItem,
    *,
    db: Session | None = None,  # noqa: ARG001 — reserved for future masterdata checks
    force: bool = False,
) -> None:
    """Entity kind is authoritative for mail storage bucket (emailcontractors, etc.)."""
    del db
    reasons = read_legacy_flat(item)
    if not force and (reasons.get("manual_override") or reasons.get("mail_classification_manual")):
        return
    kind = str(item.entity_kind or "").strip()
    identity_kind = str(reasons.get("identity_selected_kind") or kind).strip()
    mapped = ENTITY_KIND_TO_EMAIL_DOC_TYPE.get(identity_kind) or ENTITY_KIND_TO_EMAIL_DOC_TYPE.get(kind)
    if identity_kind == "mandant" and reasons.get("mandant_contact_id"):
        mapped = "emailteam"
    if not mapped:
        return
    identity_resolved = bool(item.prematch_entity_id) and (
        str(item.matching_status or "") in {"matched", "needs_review"}
        or str(reasons.get("identity_source") or "") == "exact_email"
    )
    if not identity_resolved:
        return
    current_mail = str(reasons.get("mail_classification") or "").strip()
    if current_mail != mapped:
        write_entscheidung(
            item,
            {
                "mail_classification": mapped,
                "mail_classification_entity_lock": True,
            },
        )


def apply_entity_email_doc_type_lock(
    item: MailStageItem,
    *,
    has_attachments: bool | None = None,
    db: Session | None = None,
) -> None:
    """When identity resolves to lieferant/kunde/subunternehmer, lock mail storage doc types accordingly."""
    from sqlalchemy.orm import object_session

    session = db or object_session(item)
    reasons = dict(getattr(item, "matching_reasons", None) or {})
    if reasons.get("manual_override"):
        return
    sync_mail_classification_from_entity(item, db=session)
    reasons = dict(getattr(item, "matching_reasons", None) or {})
    # With attachments, attachment doc-type stays on item.classification_type; mail bucket is separate.
    if has_attachments:
        return
    current = effective_doc_type_code(item.classification_type)
    if current in SENDER_DRIVEN_EMAIL_DOC_TYPES:
        return
    if looks_email_newsletter(
        subject=item.subject,
        body_preview=item.body_preview,
        sender_email=item.sender_email,
        db=session,
    ):
        item.classification_type = "emailnewsletter"
        return
    kind = str(item.entity_kind or "").strip()
    identity_kind = str(reasons.get("identity_selected_kind") or kind).strip()
    mapped = ENTITY_KIND_TO_EMAIL_DOC_TYPE.get(identity_kind) or ENTITY_KIND_TO_EMAIL_DOC_TYPE.get(kind)
    if identity_kind == "mandant" and reasons.get("mandant_contact_id") and has_attachments is False:
        mapped = "emailteam"
    if not mapped:
        return
    if current in EMAIL_STORAGE_DOC_TYPES and current != mapped:
        item.classification_type = mapped
        reasons["mail_classification"] = mapped
        item.matching_reasons = reasons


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



P1_CONTACT_KINDS = frozenset(
    {"kundenkontakt", "subunternehmerkontakt", "lieferantenkontakt", "mandantkontakt", "finanzamtkontakt"}
)

MANDANT_CONTACT_KINDS = frozenset({"mandantkontakt", "finanzamtkontakt"})


def _p1_entity_family_key(row: dict[str, Any]) -> tuple[str, str]:
    kind = str(row.get("kind") or "")
    if kind in P1_CONTACT_KINDS:
        return (
            str(row.get("parent_entity_kind") or kind),
            str(row.get("parent_entity_id") or row.get("entity_id") or ""),
        )
    if kind == "other_contact":
        return ("other_contact", str(row.get("entity_id") or ""))
    return (kind, str(row.get("entity_id") or ""))


def pick_p1_identity_candidate(
    candidates: list[dict[str, Any]],
) -> tuple[dict[str, Any] | None, bool]:
    """Pick one P1 exact-email hit. Domain fallback is handled only in apply_identity_first_resolution."""
    exact = [c for c in candidates if str(c.get("source") or "") == "exact_email"]
    if not exact:
        return (None, False)
    families: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for row in exact:
        key = _p1_entity_family_key(row)
        if not key[1]:
            continue
        families.setdefault(key, []).append(row)
    if not families:
        return None, False
    if len(families) > 1:
        # other_contact is an auxiliary catch-all identity. If we have exactly one concrete
        # entity family plus one/many other_contact families, prefer the concrete family and do
        # not escalate to conflict. This prevents valid mandant/finanzamt matches from being
        # dropped to unknown just because an additional other_contact hit exists.
        non_other = [rows for (kind, _id), rows in families.items() if kind != "other_contact"]
        if len(non_other) == 1:
            family = non_other[0]
            contact = next((row for row in family if str(row.get("kind") or "") in P1_CONTACT_KINDS), None)
            if contact:
                return contact, False
            return family[0], False
        return None, True
    family = next(iter(families.values()))
    contact = next((row for row in family if str(row.get("kind") or "") in P1_CONTACT_KINDS), None)
    if contact:
        return contact, False
    return family[0], False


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
    mailbox: str | None = None,
    direction: str | None = None,
    has_attachments: bool = True,
) -> list[dict[str, Any]]:
    _ = (sender_name, subject, body_preview, signature_text, attachment_names, has_attachments)
    counterparty_emails = resolve_counterparty_emails(
        sender_email=sender_email,
        recipient_hints=recipient_hints,
        mailbox=mailbox,
        direction=direction,
    )
    from app.services.matchers.identity_email_lookup import lookup_identity_candidates_by_emails

    return lookup_identity_candidates_by_emails(db, counterparty_emails)


def _identity_probe_params(
    *,
    sender_email: str | None,
    sender_name: str | None,
    subject: str | None,
    body_preview: str | None,
    signature_text: str | None,
    attachment_names: list[str],
    recipient_hints: list[str] | None,
    mailbox: str | None,
    direction: str | None,
) -> dict[str, Any]:
    counterparty_emails = resolve_counterparty_emails(
        sender_email=sender_email,
        recipient_hints=recipient_hints,
        mailbox=mailbox,
        direction=direction,
    )
    probe_email = counterparty_emails[0] if counterparty_emails else str(sender_email or "").strip().lower() or None
    return {
        "counterparty_emails": counterparty_emails,
        "probe_email": probe_email,
        "sender_email": sender_email,
        "sender_name": sender_name,
        "subject": subject,
        "body_preview": body_preview,
        "signature_text": signature_text,
        "attachment_names": attachment_names,
        "recipient_hints": recipient_hints,
        "mailbox": mailbox,
        "direction": direction,
    }


def _serialize_identity_candidates(candidates: list[dict[str, Any]]) -> list[dict[str, Any]]:
    from app.services.mail_stage_matching_contract import serialize_abgleich_candidates

    return serialize_abgleich_candidates(candidates)


def _flush_decision_reasons(item: MailStageItem, reasons: dict[str, Any]) -> None:
    """Persist only decision-layer keys from a legacy flat reasons dict."""
    from app.services.mail_stage_matching_contract import ABLEICH_KEYS, PIPELINE_KEYS

    patch = {
        key: value
        for key, value in dict(reasons or {}).items()
        if key not in ABLEICH_KEYS
        and key not in PIPELINE_KEYS
        and key not in {"abgleich", "entscheidung", "pipeline", "identity_candidates", "identity_match_basis"}
    }
    if patch:
        write_entscheidung(item, patch)


def _apply_fallback_review_state(
    item: MailStageItem,
    *,
    fallback_result: Any,
    reasons: dict[str, Any],
) -> dict[str, Any]:
    from app.services.matchers.identity_fallback import IdentityFallbackResult

    result: IdentityFallbackResult = fallback_result
    item.entity_kind = "unknown"
    item.prematch_entity_id = None
    item.prematch_label = None
    item.prematch_confidence = None
    item.prematch_reason = result.reason
    item.matching_status = "needs_review"
    item.matching_score = None
    item.matching_quality = None
    abgleich = read_abgleich(item)
    probe_emails = list(abgleich.get("probe_emails") or abgleich.get("counterparty_emails") or [])
    if result.candidates:
        ensure_abgleich_snapshot(
            item,
            probe_emails=probe_emails or ["fallback"],
            identity_candidates=list(result.candidates or []),
            force=bool(probe_emails),
        )
    patch: dict[str, Any] = {
        "identity_source": "fallback",
        "identity_conflict": False,
        "matchtype": result.matchtype,
        "commit_eligible": result.commit_eligible,
        "contact_create_suggested": result.contact_create_suggested,
        "enrichment_forms": list(result.enrichment_forms or []),
    }
    if result.suggested_entity_kind:
        patch["suggested_entity_kind"] = result.suggested_entity_kind
    if result.suggested_entity_id:
        patch["suggested_entity_id"] = result.suggested_entity_id
    if result.suggested_entity_label:
        patch["suggested_entity_label"] = result.suggested_entity_label
    if result.suggested_contact_label:
        patch["suggested_contact_label"] = result.suggested_contact_label
    write_entscheidung(item, patch)
    return {
        "state": "review",
        "identity_kind": None,
        "confidence": None,
        "reason": result.reason,
    }


def _apply_newsletter_not_relevant(
    item: MailStageItem,
    *,
    reasons: dict[str, Any],
    candidates: list[dict[str, Any]],
) -> dict[str, Any]:
    item.entity_kind = "unknown"
    item.prematch_entity_id = None
    item.prematch_label = None
    item.prematch_confidence = None
    item.prematch_reason = "newsletter_not_relevant"
    item.matching_status = "not_relevant"
    item.matching_score = None
    item.matching_quality = None
    if not str(item.classification_type or "").strip():
        item.classification_type = "emailnewsletter"
    reasons["matching_not_relevant"] = True
    ensure_abgleich_snapshot(
        item,
        probe_emails=list(read_abgleich(item).get("counterparty_emails") or []),
        identity_candidates=candidates,
        force=False,
    )
    write_entscheidung(
        item,
        {
            "identity_source": "newsletter",
            "identity_conflict": False,
            "matchtype": "newsletter",
            "commit_eligible": False,
            "matching_not_relevant": True,
        },
    )
    return {
        "state": "not_relevant",
        "identity_kind": None,
        "confidence": None,
        "reason": item.prematch_reason,
    }

CUSTOMER_FACING_CLASSIFICATIONS = frozenset(
    {
        "purchase_order",
        "customer_timesheet",
        "contract",
        "construction_plan",
        "bestellung_kunde",
        "stundenabrechnung_kunde",
        "order_attachment",
        "contract_attachment",
    }
)

CONTRACTOR_FACING_CLASSIFICATIONS = frozenset(
    {
        "subcontractor_invoice",
        "subcontractor_timesheet",
        "eingangsrechnung_subunternehmer",
        "stundenzettel_subunternehmer",
        "su_scheine",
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
)


def _pick_subunternehmer_by_subject_name(
    candidates: list[dict[str, Any]],
    *,
    subject: str | None,
    attachment_names: list[str] | None = None,
) -> dict[str, Any] | None:
    """Prefer SU when subject/attachment name contains the contractor name tokens."""
    blob = normalize_token(f"{subject or ''} {' '.join(attachment_names or [])}")
    if len(blob) < 4:
        return None
    su_rows = [c for c in candidates if str(c.get("kind") or "") == "subunternehmer"]
    if not su_rows:
        return None
    scored: list[tuple[int, float, dict[str, Any]]] = []
    for row in su_rows:
        label = str(row.get("label") or "")
        parts = re.split(r"[\s,()]+", label)
        tokens = [normalize_token(part) for part in parts if len(normalize_token(part)) >= 4]
        if not tokens:
            continue
        matched = sum(1 for token in tokens if token in blob)
        if matched <= 0:
            continue
        scored.append((matched, float(row.get("score") or 0.0), row))
    if not scored:
        return None
    scored.sort(key=lambda entry: (-entry[0], -entry[1], str(entry[2].get("label") or "").lower()))
    best_match_count, _, best_row = scored[0]
    if best_match_count >= 2:
        return best_row
    if len(scored) >= 2 and best_match_count > scored[1][0]:
        return best_row
    return None

SUPPLIER_FACING_CLASSIFICATIONS = frozenset(
    {
        "supplier_invoice",
        "emailsuppliers",
        "eingangsrechnung_lieferant",
    }
)


def _resolve_invoice_duplicate_email_conflict(
    exact: list[dict[str, Any]],
    *,
    subject: str | None,
    attachment_names: list[str],
    invoice_entity_kind_hint: str | None = None,
) -> dict[str, Any] | None:
    """When one sender email exists in multiple master tables, use invoice doc-type hint."""
    if len(exact) < 2:
        return None
    blob = f"{subject or ''} {' '.join(attachment_names or [])}".lower()
    if not any(token in blob for token in ("rechnung", "invoice", "faktura", "fv/", "korrektur", "gutschrift")):
        return None
    supplier_rows = [row for row in exact if str(row.get("kind") or "") in {"lieferant", "lieferantenkontakt"}]
    su_rows = [row for row in exact if str(row.get("kind") or "") in {"subunternehmer", "subunternehmerkontakt"}]
    if not supplier_rows or not su_rows:
        return None
    hint = str(invoice_entity_kind_hint or "").strip().lower()
    if hint == "lieferant" and supplier_rows:
        supplier_rows.sort(key=lambda row: float(row.get("score") or 0.0), reverse=True)
        return supplier_rows[0]
    if hint == "subunternehmer" and su_rows:
        su_rows.sort(key=lambda row: float(row.get("score") or 0.0), reverse=True)
        return su_rows[0]
    return None


def _resolve_classification_identity_conflict(
    candidates: list[dict[str, Any]],
    *,
    classification_hint: str | None = None,
    subject: str | None = None,
    attachment_names: list[str] | None = None,
    invoice_entity_kind_hint: str | None = None,
) -> dict[str, Any] | None:
    """Break ambiguous identity ties using document-type context."""
    if not candidates:
        return None

    kontakt_rows = [c for c in candidates if str(c.get("kind") or "") == "kundenkontakt"]
    if len(kontakt_rows) >= 2:
        parent_ids = {str(c.get("parent_entity_id") or "").strip() for c in kontakt_rows}
        parent_ids.discard("")
        if len(parent_ids) == 1:
            parent_id = next(iter(parent_ids))
            parent_row = next(
                (
                    c
                    for c in candidates
                    if str(c.get("kind") or "") == "kunde" and str(c.get("entity_id") or "") == parent_id
                ),
                None,
            )
            if parent_row is not None:
                return parent_row
            kontakt_rows.sort(key=lambda row: float(row.get("score") or 0.0), reverse=True)
            return kontakt_rows[0]

    if len(candidates) >= 2:
        best = candidates[0]
        second = candidates[1]
        best_kind = str(best.get("kind") or "")
        second_kind = str(second.get("kind") or "")
        best_id = str(best.get("entity_id") or "")
        second_id = str(second.get("entity_id") or "")
        if best_kind == "kunde" and second_kind == "kundenkontakt" and str(second.get("parent_entity_id") or "") == best_id:
            if str(second.get("source") or "") == "exact_email" and str(best.get("source") or "") != "exact_email":
                return second
            return best
        if best_kind == "kundenkontakt" and second_kind == "kunde" and str(best.get("parent_entity_id") or "") == second_id:
            if str(best.get("source") or "") == "exact_email" and str(second.get("source") or "") != "exact_email":
                return best
            return second

    hint = effective_doc_type_code(classification_hint or "")
    supplier_rows = [c for c in candidates if str(c.get("kind") or "") == "lieferant"]
    su_rows = [c for c in candidates if str(c.get("kind") or "") == "subunternehmer"]
    if supplier_rows and su_rows:
        invoice_pick = _resolve_invoice_duplicate_email_conflict(
            [c for c in candidates if c.get("source") == "exact_email"] or candidates,
            subject=subject,
            attachment_names=list(attachment_names or []),
            invoice_entity_kind_hint=(
                "lieferant"
                if hint in SUPPLIER_FACING_CLASSIFICATIONS
                else "subunternehmer"
                if hint in CONTRACTOR_FACING_CLASSIFICATIONS
                else invoice_entity_kind_hint
            ),
        )
        if invoice_pick:
            return invoice_pick

    if hint in CUSTOMER_FACING_CLASSIFICATIONS:
        for kind in ("kunde", "kundenkontakt", "mandant"):
            rows = [c for c in candidates if str(c.get("kind") or "") == kind]
            if rows:
                rows.sort(key=lambda row: float(row.get("score") or 0.0), reverse=True)
                return rows[0]
    if hint in CONTRACTOR_FACING_CLASSIFICATIONS:
        for kind in ("subunternehmer", "subunternehmerkontakt"):
            rows = [c for c in candidates if str(c.get("kind") or "") == kind]
            if rows:
                rows.sort(key=lambda row: float(row.get("score") or 0.0), reverse=True)
                return rows[0]
    if hint in SUPPLIER_FACING_CLASSIFICATIONS:
        for kind in ("lieferant", "lieferantenkontakt"):
            rows = [c for c in candidates if str(c.get("kind") or "") == kind]
            if rows:
                rows.sort(key=lambda row: float(row.get("score") or 0.0), reverse=True)
                return rows[0]

    exact = [c for c in candidates if c.get("source") == "exact_email"]
    if exact:
        return _resolve_invoice_duplicate_email_conflict(
            exact,
            subject=subject,
            attachment_names=list(attachment_names or []),
            invoice_entity_kind_hint=invoice_entity_kind_hint,
        )
    return None


def choose_identity_candidate(
    candidates: list[dict[str, Any]],
    *,
    subject: str | None = None,
    attachment_names: list[str] | None = None,
    invoice_entity_kind_hint: str | None = None,
    classification_hint: str | None = None,
    db: Session | None = None,
    probe_email: str | None = None,
    body_preview: str | None = None,
    attachment_texts: list[str] | None = None,
) -> tuple[dict[str, Any] | None, bool]:
    if not candidates:
        return None, False
    exact = [c for c in candidates if str(c.get("source") or "") == "exact_email"]
    if exact:
        best, has_conflict = pick_p1_identity_candidate(exact)
        if has_conflict:
            if db is not None:
                from app.services.matchers.identity_fallback import (
                    detect_duplicate_email_bindings,
                    disambiguate_shared_contact_bindings,
                )

                if detect_duplicate_email_bindings(exact):
                    disambig = disambiguate_shared_contact_bindings(
                        db,
                        bindings=exact,
                        probe_email=probe_email,
                        subject=subject,
                        body_preview=body_preview,
                        attachment_names=list(attachment_names or []),
                        attachment_texts=list(attachment_texts or []),
                        classification_hint=classification_hint,
                    )
                    if disambig.apply_eligible and disambig.winner:
                        return disambig.winner, False
            resolved = _resolve_classification_identity_conflict(
                exact,
                classification_hint=classification_hint,
                subject=subject,
                attachment_names=list(attachment_names or []),
                invoice_entity_kind_hint=invoice_entity_kind_hint,
            )
            if resolved:
                return resolved, False
        return best, has_conflict
    resolved = _resolve_classification_identity_conflict(
        candidates,
        classification_hint=classification_hint,
        subject=subject,
        attachment_names=list(attachment_names or []),
        invoice_entity_kind_hint=invoice_entity_kind_hint,
    )
    if resolved:
        return resolved, False
    if len(candidates) > 1:
        return None, True
    return candidates[0], False


def _apply_identity_pick_to_stage_item(
    db: Session,
    item: MailStageItem,
    best: dict[str, Any],
    candidates: list[dict[str, Any]],
    *,
    reasons: dict[str, Any] | None = None,
    reason_override: str | None = None,
) -> dict[str, Any]:
    reasons = dict(reasons if reasons is not None else read_legacy_flat(item))
    preserve_contact = has_manual_contact_override(item)
    preserved_contact = read_entscheidung(item) if preserve_contact else {}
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
        write_entscheidung(
            item,
            {
                "identity_source": "implausible_candidate",
                "identity_conflict": True,
                "identity_selected_kind": selected_kind,
            },
        )
        return {"state": "conflict", "identity_kind": None, "confidence": None, "reason": item.prematch_reason}

    contact_parent_map = {
        "subunternehmerkontakt": ("subunternehmer", "identity_exact_email_subunternehmerkontakt"),
        "kundenkontakt": ("kunde", "identity_exact_email_kundenkontakt"),
        "lieferantenkontakt": ("lieferant", "identity_exact_email_lieferantenkontakt"),
        "mandantkontakt": ("mandant", "identity_exact_email_mandant_kontakt"),
        "finanzamtkontakt": ("mandant", "identity_exact_email_finanzamtkontakt"),
    }
    if selected_kind == "mandantkontakt":
        reasons["mandant_contact_id"] = str(best.get("entity_id") or "")
    if selected_kind == "other_contact":
        item.entity_kind = "unknown"
        item.prematch_entity_id = None
        item.prematch_label = str(best.get("label") or "").strip() or None
        reasons["other_contact_id"] = str(best.get("entity_id") or "")
        reasons["matchtype"] = "other_contact"
        reasons["commit_eligible"] = False
    elif selected_kind in contact_parent_map:
        if not preserve_contact:
            reasons["prematch_contact_id"] = str(best.get("entity_id") or "")
            reasons["prematch_contact_label"] = str(best.get("label") or "").strip() or None
        parent_kind, _ = contact_parent_map[selected_kind]
        basis = dict(best.get("identity_match_basis") or {})
        entity = dict(basis.get("entity") or {})
        parent_id = str(best.get("parent_entity_id") or entity.get("id") or "").strip()
        item.entity_kind = parent_kind
        item.prematch_entity_id = parent_id or str(best.get("entity_id") or "").strip() or None
        if parent_kind == "mandant":
            item.prematch_label = str(entity.get("company_name") or best.get("label") or "").strip() or None
        elif parent_kind == "kunde":
            item.prematch_label = str(entity.get("company_name") or best.get("label") or "").strip() or None
        elif parent_kind == "lieferant":
            item.prematch_label = str(entity.get("name") or best.get("label") or "").strip() or None
        elif parent_kind == "subunternehmer":
            item.prematch_label = (
                f"{entity.get('contractor_name') or ''} {entity.get('contractor_first_name') or ''}".strip()
                or str(best.get("label") or "").strip()
                or None
            )
        else:
            item.prematch_label = str(best.get("label") or "").strip() or None
        if selected_kind == "subunternehmerkontakt" and item.prematch_entity_id:
            reasons["identity_parent_entity_id"] = str(item.prematch_entity_id)
    else:
        item.entity_kind = str(best.get("kind") or "unknown")
        item.prematch_entity_id = str(best.get("entity_id") or "").strip() or None
        item.prematch_label = str(best.get("label") or "").strip() or None
        if not has_manual_contact_override(item):
            clear_entscheidung_keys(
                item,
                ["prematch_contact_id", "prematch_contact_label", "mandant_contact_id"],
            )
            write_entscheidung(item, {"prematch_contact_inherited_from_entity": False})
        if selected_kind == "subunternehmer" and item.prematch_entity_id:
            reasons["identity_parent_entity_id"] = str(item.prematch_entity_id)
    _flush_decision_reasons(item, reasons)
    ensure_entity_derived_contact(db, item)
    reasons = read_legacy_flat(item)
    subject_first = str(reasons.get("subject_contact_first_name") or "").strip() or None
    subject_last = str(reasons.get("subject_contact_last_name") or "").strip() or None
    contact_match_kind = str(item.entity_kind or "").strip()
    if (subject_first or subject_last) and contact_match_kind in {"subunternehmer", "lieferant", "kunde", "mandant"}:
        entity_id = str(item.prematch_entity_id or "").strip()
        if entity_id and not has_manual_contact_override(item):
            from app.services.matchers.identity_fallback import _contact_name_match

            # Entity-agnostic real-contact resolution: resolve the named person from the
            # matched entity's real contact table (kunde/lieferant/mandant/subunternehmer
            # symmetric), inline in the same recompute that sets the entity.
            contact_hit = _contact_name_match(
                db,
                entity_kind=contact_match_kind,
                entity_id=entity_id,
                first_name=subject_first,
                last_name=subject_last,
            )
            if contact_hit:
                write_entscheidung(
                    item,
                    {
                        "prematch_contact_id": str(contact_hit.get("entity_id") or ""),
                        "prematch_contact_label": str(contact_hit.get("label") or "").strip() or None,
                        "prematch_contact_inherited_from_entity": False,
                    },
                )
    if (
        selected_kind not in contact_parent_map
        and selected_kind != "other_contact"
        and not has_manual_contact_override(item)
    ):
        contact = pick_contact_from_abgleich(
            item,
            entity_kind=str(item.entity_kind or ""),
            entity_id=str(item.prematch_entity_id or ""),
        )
        if contact:
            apply_contact_pick_from_abgleich(item, contact)
    item.prematch_confidence = score
    item.prematch_reason = reason_override or str(best.get("reason") or "identity_resolved")
    item.matching_status = "matched" if item.prematch_entity_id else "needs_review"
    item.matching_score = score if item.prematch_entity_id else None
    item.matching_quality = quality_from_score(item.matching_score)
    write_entscheidung(
        item,
        {
            "identity_source": str(best.get("source") or "unknown"),
            "identity_conflict": False,
            "contact_create_suggested": False,
            "identity_selected_kind": selected_kind,
            "matchtype": reasons.get("matchtype") or "p1_exact",
            "commit_eligible": reasons.get("commit_eligible", True),
            "identity_resolution_version": _IDENTITY_RESOLUTION_VERSION,
        },
    )
    if preserve_contact:
        write_entscheidung(
            item,
            {
                key: preserved_contact.get(key)
                for key in (
                    "prematch_contact_id",
                    "prematch_contact_label",
                    "mandant_contact_id",
                    "prematch_contact_inherited_from_entity",
                    "manual_contact_override",
                )
                if preserved_contact.get(key) is not None or key == "manual_contact_override"
            },
        )
    return {
        "state": "resolved",
        "identity_kind": item.entity_kind,
        "confidence": score,
        "reason": item.prematch_reason,
    }


def _maybe_apply_subject_entity_on_conflict(
    db: Session,
    *,
    subject: str | None,
    attachment_names: list[str],
    classification_hint: str | None,
    probe_email: str | None,
) -> dict[str, Any] | None:
    """Apply subject-named entity when shared-email P1 conflict is otherwise unresolved."""
    hint = effective_doc_type_code(classification_hint or "")
    if hint not in _INVOICE_TIMESHEET_CLASSIFICATIONS and hint != "supplier_invoice":
        return None
    subject_pick = resolve_subject_pattern_prematch(
        db,
        subject=subject,
        attachment_names=list(attachment_names or []),
        classification=hint,
    )
    if not subject_pick:
        return None
    matched_tokens = int(subject_pick.get("matched_tokens") or 0)
    portal_email = _is_accounting_portal_email(probe_email)
    if portal_email and matched_tokens < 1:
        return None
    if not portal_email and matched_tokens < 2:
        return None
    label = str(subject_pick.get("label") or "").strip()
    first_name = last_name = None
    subject_match = re.search(r"\bod\s+(\S+)\s+(\S+)", str(subject or ""), re.IGNORECASE)
    if subject_match:
        first_name = subject_match.group(1)
        last_name = subject_match.group(2)
    return {
        "kind": str(subject_pick.get("entity_kind") or "subunternehmer"),
        "entity_id": str(subject_pick.get("entity_id") or "").strip(),
        "label": label,
        "score": float(subject_pick.get("score") or 0.65),
        "source": "subject_pattern",
        "reason": "identity_subject_override_shared_contact_conflict",
        "parent_entity_id": None,
        "parent_entity_kind": None,
        "subject_first_name": first_name,
        "subject_last_name": last_name,
    }


def _try_resolve_shared_contact_conflict(
    db: Session,
    *,
    candidates: list[dict[str, Any]],
    probe_email: str | None,
    sender_name: str | None = None,
    subject: str | None,
    body_preview: str | None,
    attachment_names: list[str],
    attachment_texts: list[str] | None,
    classification_hint: str | None,
) -> tuple[dict[str, Any] | None, dict[str, Any]]:
    """Return (winner_candidate, extra_reasons) when shared-contact conflict can be applied."""
    from app.services.matchers.identity_fallback import (
        detect_duplicate_email_bindings,
        disambiguate_shared_contact_bindings,
    )

    exact = [c for c in candidates if str(c.get("source") or "") == "exact_email"] or candidates
    if not detect_duplicate_email_bindings(exact):
        return None, {}

    disambig = disambiguate_shared_contact_bindings(
        db,
        bindings=exact,
        probe_email=probe_email,
        sender_email=probe_email,
        sender_name=sender_name,
        subject=subject,
        body_preview=body_preview,
        attachment_names=list(attachment_names or []),
        attachment_texts=list(attachment_texts or []),
        classification_hint=classification_hint,
    )
    extra: dict[str, Any] = {
        "identity_disambiguation_scores": list(disambig.scored or [])[:8],
    }
    if disambig.apply_eligible and disambig.winner:
        extra["matchtype"] = "shared_contact_disambiguation"
        extra["identity_disambiguation_applied"] = True
        extra["identity_disambiguation_tokens"] = list(disambig.matched_tokens or [])
        return disambig.winner, extra

    subject_override = _maybe_apply_subject_entity_on_conflict(
        db,
        subject=subject,
        attachment_names=list(attachment_names or []),
        classification_hint=classification_hint,
        probe_email=probe_email,
    )
    if subject_override:
        extra["matchtype"] = "subject_pattern"
        extra["identity_disambiguation_applied"] = True
        extra["identity_p1_override"] = str(subject_override.get("reason") or "subject_pattern")
        if subject_override.get("subject_first_name") or subject_override.get("subject_last_name"):
            extra["subject_contact_first_name"] = subject_override.get("subject_first_name")
            extra["subject_contact_last_name"] = subject_override.get("subject_last_name")
        return subject_override, extra

    if disambig.winner:
        extra["identity_disambiguation_suggestion"] = {
            "entity_kind": str(
                disambig.winner.get("parent_entity_kind") or disambig.winner.get("kind") or "unknown"
            ),
            "entity_id": str(
                disambig.winner.get("parent_entity_id") or disambig.winner.get("entity_id") or ""
            )
            or None,
            "label": str(disambig.winner.get("label") or "") or None,
            "confidence": disambig.confidence,
        }
    return None, extra


def _identity_classification_hint(
    item: MailStageItem,
    *,
    attachment_codes: list[str] | None = None,
) -> str | None:
    """Document-type hint for identity — mail storage buckets must not drive entity pick."""
    for raw in attachment_codes or []:
        code = effective_doc_type_code(str(raw or "").strip())
        if code and code not in EMAIL_STORAGE_DOC_TYPES and code not in {"other", "other_proof"}:
            return code
    mail_code = effective_doc_type_code(getattr(item, "classification_type", None))
    if mail_code in EMAIL_STORAGE_DOC_TYPES:
        return None
    return mail_code or None


def reapply_empty_identity_if_exact_email(
    db: Session,
    item: MailStageItem,
    *,
    attachment_names: list[str] | None = None,
    attachment_texts: list[str] | None = None,
    attachment_classifications: list[str] | None = None,
) -> bool:
    """Re-apply P1 when stage row lost identity_candidates but sender has exact_email match."""
    from app.services.email_stage import _clear_orphan_manual_override, _has_blocking_manual_override

    _clear_orphan_manual_override(item)
    if _has_blocking_manual_override(item):
        return False
    if has_manual_contact_override(item):
        return False
    reasons = read_legacy_flat(item)
    kind = str(item.entity_kind or "").strip()
    if kind and kind != "unknown" and item.prematch_entity_id:
        return False
    stored_candidates = read_identity_candidates(item)
    if stored_candidates and item.prematch_entity_id:
        return False
    match_ctx = resolve_matching_context(item=item, mailbox=item.mailbox)
    probe_emails = list(match_ctx.get("counterparty_emails") or [])
    if not probe_emails:
        return False
    candidates = resolve_identity_candidates(
        db,
        sender_email=item.sender_email,
        sender_name=item.sender_name,
        subject=item.subject,
        body_preview=item.body_preview,
        signature_text=item.signature_text,
        attachment_names=list(attachment_names or []),
        recipient_hints=list(reasons.get("recipient_addresses") or []),
        mailbox=item.mailbox,
        direction=str(reasons.get("mail_direction") or match_ctx.get("direction") or "") or None,
        has_attachments=bool(attachment_names),
    )
    exact_hits = [
        row
        for row in candidates
        if str(row.get("matchtype") or row.get("source") or "") == "exact_email"
    ]
    if not exact_hits:
        return False
    result = apply_identity_first_resolution(
        db,
        item=item,
        sender_email=item.sender_email,
        sender_name=item.sender_name,
        subject=item.subject,
        body_preview=item.body_preview,
        signature_text=item.signature_text,
        attachment_names=list(attachment_names or []),
        attachment_texts=list(attachment_texts or []),
        attachment_classifications=list(attachment_classifications or []),
        recipient_hints=list(reasons.get("recipient_addresses") or []),
        mailbox=item.mailbox,
        direction=str(reasons.get("mail_direction") or "") or None,
        has_attachments=bool(attachment_names),
    )
    return result.get("state") == "resolved"


def reapply_missing_prematch_contact_if_exact_email(
    db: Session,
    item: MailStageItem,
    *,
    attachment_names: list[str] | None = None,
) -> bool:
    """Fill prematch_contact_id when entity/parent is matched but contact row was lost."""
    reasons = read_legacy_flat(item)
    if has_manual_contact_override(item):
        return False
    if str(reasons.get("prematch_contact_id") or reasons.get("mandant_contact_id") or "").strip():
        return False
    prematch_entity_id = str(item.prematch_entity_id or "").strip()
    entity_kind = str(item.entity_kind or "").strip()
    if not prematch_entity_id or entity_kind in {"", "unknown"}:
        return False

    match_ctx = resolve_matching_context(item=item, mailbox=item.mailbox)
    abgleich = read_abgleich(item)
    probe_emails = list(abgleich.get("counterparty_emails") or match_ctx.get("counterparty_emails") or [])
    for probe in probe_emails:
        direct = _lookup_firm_entity_contact_by_email(
            db,
            entity_kind=entity_kind,
            firm_entity_id=prematch_entity_id,
            probe_email=probe,
        )
        if direct:
            write_entscheidung(
                item,
                {
                    "prematch_contact_id": direct["contact_id"],
                    "prematch_contact_label": direct["contact_label"],
                    "prematch_contact_inherited_from_entity": False,
                    "identity_selected_kind": direct.get("contact_kind")
                    or str(read_entscheidung(item).get("identity_selected_kind") or ""),
                    **(
                        {"mandant_contact_id": direct["contact_id"]}
                        if direct.get("contact_kind") == "mandantkontakt"
                        else {}
                    ),
                    **(
                        {"identity_source": "exact_email"}
                        if not str(read_entscheidung(item).get("identity_source") or "").strip()
                        else {}
                    ),
                },
            )
            return True

    if not probe_emails:
        return False
    candidates = read_identity_candidates(item)
    if not candidates:
        candidates = resolve_identity_candidates(
            db,
            sender_email=item.sender_email,
            sender_name=item.sender_name,
            subject=item.subject,
            body_preview=item.body_preview,
            signature_text=item.signature_text,
            attachment_names=list(attachment_names or []),
            recipient_hints=list(
                abgleich.get("recipient_addresses")
                or reasons.get("recipient_addresses")
                or match_ctx.get("recipient_addresses")
                or []
            ),
            mailbox=item.mailbox,
            direction=str(
                abgleich.get("mail_direction")
                or reasons.get("mail_direction")
                or match_ctx.get("direction")
                or ""
            )
            or None,
            has_attachments=bool(attachment_names),
        )
        ensure_abgleich_snapshot(
            item,
            probe_emails=probe_emails,
            identity_candidates=candidates,
        )
    contact = pick_contact_from_abgleich(
        item,
        entity_kind=entity_kind,
        entity_id=prematch_entity_id,
    )
    if contact is None:
        contact_parent_map = {
            "kunde": "kundenkontakt",
            "lieferant": "lieferantenkontakt",
            "subunternehmer": "subunternehmerkontakt",
            "mandant": "mandantkontakt",
        }
        expected_contact_kind = contact_parent_map.get(entity_kind)
        exact_contacts = [
            row
            for row in candidates
            if str(row.get("source") or "") == "exact_email"
            and str(row.get("kind") or "") in set(contact_parent_map.values()) | {"finanzamtkontakt"}
        ]
        if not exact_contacts:
            return False
        best = None
        for row in exact_contacts:
            row_kind = str(row.get("kind") or "")
            if entity_kind == "mandant" and row_kind in MANDANT_CONTACT_KINDS:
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
        contact = best
    if contact is None:
        # Single-contact fallback: if the entity has exactly one active contact
        # of the right kind, auto-inherit it even without an email match.
        # Only triggers when COUNT == 1 (never ambiguous auto-selection).
        single = _get_single_entity_contact(db, entity_kind=entity_kind, entity_id=prematch_entity_id)
        if single:
            write_entscheidung(
                item,
                {
                    "prematch_contact_id": single["contact_id"],
                    "prematch_contact_label": single["contact_label"],
                    "prematch_contact_inherited_from_entity": True,
                    "identity_selected_kind": single["contact_kind"],
                },
            )
            return True
        return False
    apply_contact_pick_from_abgleich(item, contact)
    return True


def _lookup_firm_entity_contact_by_email(
    db: Session,
    *,
    entity_kind: str,
    firm_entity_id: str,
    probe_email: str,
) -> dict[str, str] | None:
    """Resolve kontakt row for matched firm entity + probe email (kunde/lieferant/...)."""
    from uuid import UUID

    from app.models.contractor_contact import ContractorContact
    from app.models.customer_contact import CustomerContact
    from app.models.mandant_contact import MandantContact
    from app.models.supplier_contact import SupplierContact

    probe = str(probe_email or "").strip().lower()
    if not probe:
        return None
    try:
        firm_uuid = UUID(str(firm_entity_id))
    except (ValueError, TypeError):
        return None

    kind = str(entity_kind or "").strip()
    row = None
    contact_kind = ""
    parent_label = ""

    if kind == "kunde":
        row = db.execute(
            select(CustomerContact).where(
                CustomerContact.customer_id == firm_uuid,
                CustomerContact.deleted_at.is_(None),
                CustomerContact.active.is_(True),
                func.lower(CustomerContact.email) == probe,
            ).limit(1)
        ).scalar_one_or_none()
        contact_kind = "kundenkontakt"
        if row is not None:
            from app.models.customer import Customer

            parent = db.get(Customer, firm_uuid)
            parent_label = str(parent.company_name or "") if parent else ""
        else:
            # Fallback: check entity_emails for the customer firm.
            # This covers cases where the firm email is stored in entity_emails
            # rather than in a CustomerContact row.
            from app.models.entity_email import EntityEmail

            ee_row = db.execute(
                select(EntityEmail).where(
                    EntityEmail.owner_kind == "kunde",
                    EntityEmail.owner_id == firm_uuid,
                    EntityEmail.deleted_at.is_(None),
                    func.lower(EntityEmail.email) == probe,
                ).limit(1)
            ).scalar_one_or_none()
            if ee_row is not None:
                # Also try to find any CustomerContact linked to this firm to
                # use as a representative contact (first active contact).
                fallback_contact = db.execute(
                    select(CustomerContact).where(
                        CustomerContact.customer_id == firm_uuid,
                        CustomerContact.deleted_at.is_(None),
                        CustomerContact.active.is_(True),
                    ).limit(1)
                ).scalar_one_or_none()
                if fallback_contact is not None:
                    row = fallback_contact
                    contact_kind = "kundenkontakt"
                    from app.models.customer import Customer

                    parent = db.get(Customer, firm_uuid)
                    parent_label = str(parent.company_name or "") if parent else ""
    elif kind == "lieferant":
        row = db.execute(
            select(SupplierContact).where(
                SupplierContact.supplier_id == firm_uuid,
                SupplierContact.deleted_at.is_(None),
                SupplierContact.active.is_(True),
                func.lower(SupplierContact.email) == probe,
            ).limit(1)
        ).scalar_one_or_none()
        contact_kind = "lieferantenkontakt"
        if row is not None:
            from app.models.supplier import Supplier

            parent = db.get(Supplier, firm_uuid)
            parent_label = str(parent.name or "") if parent else ""
    elif kind == "mandant":
        from app.models.finanzen import FinanzamtContact
        from app.models.mandant import Mandant

        row = db.execute(
            select(MandantContact).where(
                MandantContact.mandant_id == firm_uuid,
                MandantContact.deleted_at.is_(None),
                MandantContact.active.is_(True),
                func.lower(MandantContact.email) == probe,
            ).limit(1)
        ).scalar_one_or_none()
        contact_kind = "mandantkontakt"
        if row is None:
            row = db.execute(
                select(FinanzamtContact)
                .join(Finanzamt, Finanzamt.id == FinanzamtContact.finanzamt_id)
                .where(
                    Finanzamt.mandant_id == firm_uuid,
                    Finanzamt.deleted_at.is_(None),
                    FinanzamtContact.deleted_at.is_(None),
                    FinanzamtContact.active.is_(True),
                    func.lower(FinanzamtContact.email) == probe,
                )
                .limit(1)
            ).scalar_one_or_none()
            contact_kind = "finanzamtkontakt"
        parent = db.get(Mandant, firm_uuid)
        parent_label = str(parent.company_name or "") if parent else ""
    elif kind == "subunternehmer":
        row = db.execute(
            select(ContractorContact).where(
                ContractorContact.contractor_id == firm_uuid,
                ContractorContact.deleted_at.is_(None),
                ContractorContact.active.is_(True),
                func.lower(ContractorContact.email) == probe,
            ).limit(1)
        ).scalar_one_or_none()
        contact_kind = "subunternehmerkontakt"
        if row is not None:
            from app.models.contractor import Contractor

            parent = db.get(Contractor, firm_uuid)
            if parent:
                parent_label = f"{parent.contractor_name or ''} {parent.contractor_first_name or ''}".strip()

    if row is None:
        return None
    if contact_kind == "finanzamtkontakt":
        office_name = ""
        finanzamt_id = getattr(row, "finanzamt_id", None)
        if finanzamt_id is not None:
            from app.models.finanzen import Finanzamt

            office = db.get(Finanzamt, finanzamt_id)
            office_name = str(office.name or "") if office else ""
        label = _entity_person_contact_label(
            first_name=str(getattr(row, "first_name", "") or "") or None,
            last_name=str(getattr(row, "last_name", "") or "") or None,
            parent_label=office_name or parent_label or None,
        )
    else:
        label = _entity_person_contact_label(
            first_name=str(getattr(row, "first_name", "") or "") or None,
            last_name=str(getattr(row, "last_name", "") or "") or None,
            parent_label=parent_label or None,
        )
    return {
        "contact_id": str(row.id),
        "contact_label": label or str(row.id),
        "contact_kind": contact_kind,
    }


def _get_single_entity_contact(
    db: Session,
    *,
    entity_kind: str,
    entity_id: str,
) -> dict[str, str] | None:
    """Return the contact dict if the entity has exactly one active contact, else None.

    Only returns a result when COUNT == 1 so auto-selection is never ambiguous.
    Symmetric across all entity kinds (subunternehmer, kunde, lieferant, mandant).
    """
    from uuid import UUID

    from app.models.contractor_contact import ContractorContact
    from app.models.customer_contact import CustomerContact
    from app.models.mandant_contact import MandantContact
    from app.models.supplier_contact import SupplierContact

    try:
        firm_uuid = UUID(str(entity_id))
    except (ValueError, TypeError):
        return None

    kind = str(entity_kind or "").strip()
    model: type | None = None
    fk_col: str = ""
    contact_kind: str = ""

    if kind == "subunternehmer":
        model, fk_col, contact_kind = ContractorContact, "contractor_id", "subunternehmerkontakt"
    elif kind == "kunde":
        model, fk_col, contact_kind = CustomerContact, "customer_id", "kundenkontakt"
    elif kind == "lieferant":
        model, fk_col, contact_kind = SupplierContact, "supplier_id", "lieferantenkontakt"
    elif kind == "mandant":
        model, fk_col, contact_kind = MandantContact, "mandant_id", "mandantkontakt"
    else:
        return None

    fk_filter = getattr(model, fk_col) == firm_uuid
    rows = db.execute(
        select(model).where(
            fk_filter,
            model.deleted_at.is_(None),
            model.active.is_(True),
        ).limit(2)
    ).scalars().all()

    if len(rows) != 1:
        return None

    row = rows[0]
    parent_label = ""
    if kind == "subunternehmer":
        from app.models.contractor import Contractor

        parent = db.get(Contractor, firm_uuid)
        if parent:
            parent_label = f"{parent.contractor_name or ''} {parent.contractor_first_name or ''}".strip()
    elif kind == "kunde":
        from app.models.customer import Customer

        parent = db.get(Customer, firm_uuid)
        parent_label = str(parent.company_name or "") if parent else ""
    elif kind == "lieferant":
        from app.models.supplier import Supplier

        parent = db.get(Supplier, firm_uuid)
        parent_label = str(parent.name or "") if parent else ""
    elif kind == "mandant":
        from app.models.mandant import Mandant

        parent = db.get(Mandant, firm_uuid)
        parent_label = str(parent.company_name or "") if parent else ""

    label = _entity_person_contact_label(
        first_name=str(getattr(row, "first_name", "") or "") or None,
        last_name=str(getattr(row, "last_name", "") or "") or None,
        parent_label=parent_label or None,
    )
    return {
        "contact_id": str(row.id),
        "contact_label": label or str(row.id),
        "contact_kind": contact_kind,
    }


def resolve_staged_item_identity_for_commit(
    db: Session,
    item: MailStageItem,
    *,
    attachment_names: list[str] | None = None,
    attachment_texts: list[str] | None = None,
    attachment_classifications: list[str] | None = None,
) -> bool:
    """Re-run P1 identity resolution at commit time (never stale cache)."""
    from app.services.email_stage import _clear_orphan_manual_override, _has_blocking_manual_override

    _clear_orphan_manual_override(item)
    reasons = dict(getattr(item, "matching_reasons", None) or {})
    if _has_blocking_manual_override(item):
        return False
    kind = str(item.entity_kind or "").strip()
    if kind and kind != "unknown" and item.prematch_entity_id:
        return False
    reapply_empty_identity_if_exact_email(
        db,
        item,
        attachment_names=list(attachment_names or []),
        attachment_texts=list(attachment_texts or []),
        attachment_classifications=list(attachment_classifications or []),
    )
    kind = str(item.entity_kind or "").strip()
    if kind and kind != "unknown" and item.prematch_entity_id:
        return False
    reasons = dict(getattr(item, "matching_reasons", None) or {})
    recipient_hints = list(reasons.get("recipient_addresses") or [])
    result = apply_identity_first_resolution(
        db,
        item=item,
        sender_email=item.sender_email,
        sender_name=item.sender_name,
        subject=item.subject,
        body_preview=item.body_preview,
        signature_text=item.signature_text,
        attachment_names=list(attachment_names or []),
        attachment_texts=list(attachment_texts or []),
        attachment_classifications=list(attachment_classifications or []),
        recipient_hints=recipient_hints,
        mailbox=item.mailbox,
        direction=str(reasons.get("mail_direction") or "") or None,
        has_attachments=bool(attachment_names),
    )
    return result.get("state") == "resolved"


def retry_identity_after_classification(
    db: Session,
    item: MailStageItem,
    *,
    classification: str,
    attachment_names: list[str] | None = None,
    attachment_texts: list[str] | None = None,
) -> bool:
    """Re-run identity pick once document type is known (fixes pre-classification conflicts)."""
    kind = str(item.entity_kind or "").strip()
    if kind and kind != "unknown" and item.prematch_entity_id:
        return False
    reasons = dict(getattr(item, "matching_reasons", None) or {})
    if not reasons.get("identity_conflict") and kind not in {"", "unknown"}:
        return False
    previous_classification = item.classification_type
    item.classification_type = classification
    resolved = resolve_staged_item_identity_for_commit(
        db,
        item,
        attachment_names=list(attachment_names or []),
        attachment_texts=list(attachment_texts or []),
    )
    if not resolved:
        item.classification_type = previous_classification
    return resolved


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
    attachment_texts: list[str] | None = None,
    attachment_classifications: list[str] | None = None,
    recipient_hints: list[str] | None = None,
    mailbox: str | None = None,
    direction: str | None = None,
    has_attachments: bool | None = None,
    invoice_entity_kind_hint: str | None = None,
) -> dict[str, Any]:
    resolved_direction = direction or infer_mail_direction(
        source_folder_path=getattr(item, "source_folder_path", None),
        source_folder_name=getattr(item, "source_folder_name", None),
        sender_email=sender_email,
        mailbox=mailbox or getattr(item, "mailbox", None),
    )
    attachment_present = bool(has_attachments) if has_attachments is not None else bool(attachment_names)
    probe_ctx = _identity_probe_params(
        sender_email=sender_email,
        sender_name=sender_name,
        subject=subject,
        body_preview=body_preview,
        signature_text=signature_text,
        attachment_names=attachment_names,
        recipient_hints=recipient_hints,
        mailbox=mailbox or getattr(item, "mailbox", None),
        direction=resolved_direction,
    )
    counterparty_emails = list(probe_ctx.get("counterparty_emails") or [])
    probe_email = str(probe_ctx.get("probe_email") or "").strip().lower()
    candidates = resolve_identity_candidates(
        db,
        sender_email=sender_email,
        sender_name=sender_name,
        subject=subject,
        body_preview=body_preview,
        signature_text=signature_text,
        attachment_names=attachment_names,
        recipient_hints=recipient_hints,
        mailbox=mailbox or getattr(item, "mailbox", None),
        direction=resolved_direction,
        has_attachments=attachment_present,
    )
    invoice_entity_kind_hint = str(invoice_entity_kind_hint or "").strip() or None
    classification_hint = _identity_classification_hint(
        item,
        attachment_codes=list(attachment_classifications or []),
    )
    ensure_abgleich_snapshot(
        item,
        probe_emails=counterparty_emails,
        counterparty_emails=counterparty_emails,
        counterparty_probe_rule=counterparty_probe_rule(
            sender_email=sender_email,
            recipient_hints=recipient_hints,
            mailbox=mailbox or getattr(item, "mailbox", None),
            direction=resolved_direction,
        ),
        recipient_addresses=[
            str(h or "").strip().lower() for h in (recipient_hints or []) if str(h or "").strip()
        ],
        mail_direction=resolved_direction,
        identity_candidates=candidates,
    )
    reasons = read_legacy_flat(item)
    write_entscheidung(item, {"identity_resolution_version": _IDENTITY_RESOLUTION_VERSION})

    existing_reasons = read_legacy_flat(item)
    if (
        str(item.matching_status or "") == "matched"
        and item.prematch_entity_id
        and existing_reasons.get("identity_disambiguation_applied")
        and not list(attachment_texts or [])
    ):
        return {
            "state": "resolved",
            "identity_kind": item.entity_kind,
            "confidence": float(item.prematch_confidence or 0.0),
            "reason": str(item.prematch_reason or "identity_disambiguation_preserved"),
        }

    if candidates:
        best, has_conflict = pick_p1_identity_candidate(candidates)
        if not has_conflict and best:
            override = _maybe_override_p1_with_subject_entity(
                db,
                best=best,
                subject=subject,
                attachment_names=list(attachment_names or []),
                classification_hint=classification_hint,
                probe_email=probe_email,
            )
            if override:
                best = override
                reasons["identity_p1_override"] = str(override.get("reason") or "subject_pattern")
                if override.get("subject_first_name") or override.get("subject_last_name"):
                    reasons["subject_contact_first_name"] = override.get("subject_first_name")
                    reasons["subject_contact_last_name"] = override.get("subject_last_name")
            if str(best.get("kind") or "") != "other_contact":
                return _apply_identity_pick_to_stage_item(
                    db,
                    item,
                    best,
                    candidates,
                    reasons=reasons,
                )
            from app.services.matchers.identity_fallback import IdentityFallbackResult

            return _apply_fallback_review_state(
                item,
                fallback_result=IdentityFallbackResult(
                    candidates=candidates,
                    matchtype="other_contact",
                    needs_review=True,
                    contact_create_suggested=False,
                    enrichment_forms=[],
                    commit_eligible=False,
                    suggested_entity_id=str(best.get("entity_id") or "") or None,
                    suggested_entity_label=str(best.get("label") or "") or None,
                    reason=str(best.get("reason") or "identity_email_lookup_other_contact"),
                ),
                reasons=reasons,
            )
        if has_conflict:
            winner, conflict_extra = _try_resolve_shared_contact_conflict(
                db,
                candidates=candidates,
                probe_email=probe_email,
                sender_name=sender_name,
                subject=subject,
                body_preview=body_preview,
                attachment_names=list(attachment_names or []),
                attachment_texts=list(attachment_texts or []),
                classification_hint=classification_hint,
            )
            reasons.update(conflict_extra)
            if winner:
                return _apply_identity_pick_to_stage_item(
                    db,
                    item,
                    winner,
                    candidates,
                    reasons=reasons,
                    reason_override=str(
                        winner.get("reason") or "identity_shared_contact_disambiguation"
                    ),
                )

            item.entity_kind = "unknown"
            item.prematch_entity_id = None
            item.prematch_label = None
            item.prematch_confidence = None
            item.prematch_reason = "identity_conflict_multiple_hits"
            item.matching_status = "needs_review"
            item.matching_score = None
            item.matching_quality = None
            decision_patch = {
                "identity_source": "conflict",
                "identity_conflict": True,
                "matchtype": reasons.get("matchtype") or "p1_conflict",
                "commit_eligible": False,
            }
            from app.services.matchers.identity_fallback import fallback_duplicate_email

            dup_hint = fallback_duplicate_email(
                db,
                probe_email=probe_email,
                classification=classification_hint,
                subject=subject,
                body_preview=body_preview,
                attachment_names=list(attachment_names or []),
                attachment_texts=list(attachment_texts or []),
            )
            if dup_hint:
                decision_patch["suggested_entity_kind"] = dup_hint.suggested_entity_kind
                decision_patch["suggested_entity_id"] = dup_hint.suggested_entity_id
                decision_patch["suggested_entity_label"] = dup_hint.suggested_entity_label
                decision_patch["suggested_contact_label"] = dup_hint.suggested_contact_label
                decision_patch["contact_create_suggested"] = dup_hint.contact_create_suggested
                decision_patch["enrichment_forms"] = list(dup_hint.enrichment_forms or [])
                if dup_hint.suggested_entity_id and dup_hint.suggested_entity_kind:
                    decision_patch["identity_conflict_suggestion"] = {
                        "entity_kind": dup_hint.suggested_entity_kind,
                        "entity_id": dup_hint.suggested_entity_id,
                        "label": dup_hint.suggested_entity_label,
                        "matchtype": dup_hint.matchtype,
                    }
            write_entscheidung(item, decision_patch)
            return {"state": "conflict", "identity_kind": None, "confidence": None, "reason": item.prematch_reason}

    from app.services.matchers.identity_fallback import run_identity_fallback

    if looks_email_newsletter(
        subject=subject,
        body_preview=body_preview,
        sender_email=probe_email or sender_email,
        db=db,
    ):
        from app.services.matchers.identity_fallback import (
            domain_identity_apply_pick,
            resolve_domain_identity_candidates,
        )

        domain_only = resolve_domain_identity_candidates(
            db,
            probe_emails=list(probe_ctx.get("counterparty_emails") or []),
        )
        domain_pick = domain_identity_apply_pick(domain_only)
        if domain_pick:
            ensure_abgleich_snapshot(
                item,
                probe_emails=list(probe_ctx.get("counterparty_emails") or []),
                identity_candidates=domain_only,
                force=True,
            )
            return _apply_identity_pick_to_stage_item(
                db,
                item,
                domain_pick,
                domain_only,
                reasons=reasons,
                reason_override=str(domain_pick.get("reason") or "identity_domain_match"),
            )
        return _apply_newsletter_not_relevant(item, reasons=reasons, candidates=candidates)

    fallback = run_identity_fallback(
        db,
        probe_email=probe_email,
        sender_name=sender_name,
        subject=subject,
        body_preview=body_preview,
        signature_text=signature_text,
        attachment_names=attachment_names,
        classification=classification_hint,
    )
    if fallback:
        from app.services.matchers.identity_fallback import domain_identity_apply_pick

        apply_pick = domain_identity_apply_pick(list(fallback.candidates or []))
        apply_kind = str(apply_pick.get("kind") or "") if apply_pick else ""
        from app.services.matchers.identity_fallback import PARENT_ENTITY_KINDS

        if apply_pick and apply_kind in PARENT_ENTITY_KINDS:
            write_entscheidung(item, {"matchtype": "domain_single_hit"})
            return _apply_identity_pick_to_stage_item(
                db,
                item,
                apply_pick,
                list(fallback.candidates or []),
                reasons=reasons,
                reason_override=str(apply_pick.get("reason") or "identity_domain_match"),
            )
        if (
            str(fallback.matchtype or "") == "subject_pattern"
            and fallback.commit_eligible
            and fallback.candidates
        ):
            write_entscheidung(item, {"matchtype": "subject_pattern"})
            return _apply_identity_pick_to_stage_item(
                db,
                item,
                fallback.candidates[0],
                list(fallback.candidates or []),
                reasons=reasons,
                reason_override=str(fallback.candidates[0].get("reason") or "identity_fallback_subject_pattern"),
            )
        return _apply_fallback_review_state(item, fallback_result=fallback, reasons=reasons)

    item.entity_kind = "unknown"
    item.prematch_entity_id = None
    item.prematch_label = None
    item.prematch_confidence = None
    item.prematch_reason = "identity_not_found"
    item.matching_status = "needs_review"
    item.matching_score = None
    item.matching_quality = None
    write_entscheidung(
        item,
        {
            "identity_source": "none",
            "identity_conflict": False,
            "matchtype": "unknown",
            "commit_eligible": False,
        },
    )
    return {"state": "none", "identity_kind": None, "confidence": None, "reason": item.prematch_reason}


def _match_document_type_terms(
    *,
    subject: str | None,
    body_preview: str | None,
    attachment_names: list[str],
    document_text: str | None = None,
    db: Session | None = None,
    identity_match_basis: dict[str, Any] | None = None,
    sender: str | None = None,
    mail_direction: str | None = None,
) -> tuple[str | None, list[str]]:
    classification_blob = build_classification_text_blob(
        subject=subject,
        body_preview=body_preview,
        document_text=document_text,
        attachment_names=attachment_names,
        identity_match_basis=identity_match_basis,
    )
    if not classification_blob or db is None:
        return None, []

    from app.services.matchers.classification_arbitrator import arbitrate_doc_type_signals

    ranked = match_doc_type_scored(db, classification_blob.lower())
    validated_candidates: list[tuple[str, float, list[str]]] = []
    for code, score, hits in ranked:
        validated, _reasons = validate_classification_candidate(
            code,
            text=classification_blob,
            matched_terms=hits,
        )
        if validated:
            validated_candidates.append((validated, score, hits))

    if not validated_candidates:
        arb_code, _arb_reasons = arbitrate_doc_type_signals(
            subject=subject,
            sender=sender,
            attachment_names=attachment_names,
            document_text=document_text or classification_blob,
            heuristic_code=None,
            mail_direction=mail_direction,
        )
        if arb_code:
            validated, _ = validate_classification_candidate(arb_code, text=classification_blob)
            if validated:
                return validated, []
        return None, []

    if len(validated_candidates) == 1:
        code, _score, hits = validated_candidates[0]
        return code, hits

    best_code, best_score, best_hits = validated_candidates[0]
    if len(validated_candidates) > 1:
        second_score = validated_candidates[1][1]
        if best_score > second_score and (best_score >= second_score * 1.25 or best_score - second_score >= 50):
            return best_code, best_hits
        if best_score == second_score:
            attachment_specific = [
                entry
                for entry in validated_candidates
                if str(entry[0]).endswith("_attachment") and entry[1] == best_score
            ]
            if attachment_specific:
                code, _, hits = attachment_specific[0]
                return code, hits

    arb_code, _ = arbitrate_doc_type_signals(
        subject=subject,
        sender=sender,
        attachment_names=attachment_names,
        document_text=document_text or classification_blob,
        heuristic_code=validated_candidates[0][0],
        mail_direction=mail_direction,
    )
    if arb_code:
        arb_eff = effective_doc_type_code(arb_code)
        for code, _score, hits in validated_candidates:
            if effective_doc_type_code(code) == arb_eff:
                validated, _ = validate_classification_candidate(
                    code,
                    text=classification_blob,
                    matched_terms=hits,
                )
                if validated:
                    return validated, hits
        validated, _ = validate_classification_candidate(arb_code, text=classification_blob)
        if validated:
            return validated, []

    best_code, _best_score, best_hits = validated_candidates[0]
    return best_code, best_hits


def _classify_message_fallback(
    subject: str | None,
    sender: str | None,
    attachment_names: list[str],
    *,
    document_text: str | None = None,
    db: Session | None = None,
) -> str:
    hay = build_classification_text_blob(
        subject=subject,
        body_preview=None,
        document_text=document_text,
        attachment_names=attachment_names,
    )
    if sender:
        hay = f"{hay} {sender}".strip() if hay else str(sender).strip()
    if db is not None and hay:
        ranked = match_doc_type_scored(db, hay.lower())
        for code, _score, hits in ranked:
            validated, _ = validate_classification_candidate(code, text=hay, matched_terms=hits)
            if validated:
                return validated
        from app.services.matchers.rule_engine import apply_matching_rules

        rule_result = apply_matching_rules(
            db,
            context={
                "subject": subject or "",
                "sender_email": sender or "",
                "attachment_names": list(attachment_names or []),
                "document_text": document_text or "",
                "body_preview": "",
                "scope": "mail_fallback",
            },
        )
        if rule_result and rule_result.get("doc_type_code"):
            code = str(rule_result["doc_type_code"]).strip()
            validated, _ = validate_classification_candidate(code, text=hay)
            if validated:
                return validated
    inferred = infer_classification_from_text(hay)
    if inferred:
        return inferred
    return "other"


def classify_mail_heuristic(
    subject: str | None,
    sender: str | None,
    body_preview: str | None,
    attachment_names: list[str],
    *,
    document_text: str | None = None,
    db: Session | None = None,
) -> str:
    term_code, term_hits = _match_document_type_terms(
        subject=subject,
        body_preview=body_preview,
        attachment_names=attachment_names,
        document_text=document_text,
        db=db,
    )
    if term_code and term_code not in {"other", "other_proof"}:
        code = term_code
    else:
        code = _classify_message_fallback(
            subject,
            sender,
            attachment_names,
            document_text=document_text,
            db=db,
        )
    validation_blob = " ".join(x for x in [document_text or "", body_preview or ""] if x).strip()
    if validation_blob:
        validated, _reasons = validate_classification_candidate(
            code,
            text=validation_blob,
            matched_terms=term_hits or None,
        )
        if validated:
            return validated
        inferred = infer_classification_from_text(validation_blob)
        if inferred:
            return inferred
    return code or "other"


def classify_mail_heuristic_with_shadow(
    db: Session,
    *,
    subject: str | None,
    sender: str | None,
    body_preview: str | None,
    attachment_names: list[str],
    document_text: str | None = None,
) -> str:
    """Legacy classify + HM-07 shadow log (legacy authoritative)."""
    from app.services.matchers.rule_engine_shadow import apply_matching_rules_shadow

    legacy = classify_mail_heuristic(
        subject,
        sender,
        body_preview,
        attachment_names,
        document_text=document_text,
        db=db,
    )
    context = {
        "subject": subject or "",
        "sender_email": sender or "",
        "body_preview": body_preview or "",
        "attachment_names": attachment_names,
        "scope": "mail",
    }
    apply_matching_rules_shadow(
        db,
        context=context,
        legacy_decision={"doc_type_code": legacy},
    )
    return legacy


def build_email_first_stage_cache(
    *,
    sender_email: str | None,
    sender_name: str | None,
    subject: str | None,
    body_preview: str | None,
    attachment_names: list[str] | None,
    recipient_hints: list[str] | None,
    db: Session | None = None,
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
        db=db,
    )
    return {
        "sender": {
            "email": str(sender_email or "").strip().lower() or None,
            "name": str(sender_name or "").strip() or None,
        },
        "recipient_hints": recipient_hints[:10],
        "recipient_addresses": recipient_hints[:10],
        "doc_type_terms": {
            "code": term_code,
            "hits": term_hits[:8],
            "reason_code": "doc_type_term_match" if term_code else "doc_type_term_no_match",
        },
        "token_blob": token_blob[:4000],
    }


def document_type_codes_for_classification(db: Session) -> list[str]:
    classification, _email = _cached_document_type_code_lists(db)
    return classification


def document_type_codes_for_email_storage(db: Session) -> list[str]:
    _classification, email = _cached_document_type_code_lists(db)
    return email


def _cached_document_type_code_lists(db: Session) -> tuple[list[str], list[str]]:
    cache_key = id(db)
    cached = _DOC_TYPE_CODES_CACHE.get(cache_key)
    if cached is not None:
        return cached
    rows = db.execute(
        select(DocumentType.code, DocumentType.storage_data_table, DocumentType.storage_target_table)
        .where(DocumentType.deleted_at.is_(None))
        .order_by(DocumentType.created_at.desc())
    ).all()
    classification: list[str] = []
    email_storage: list[str] = []
    for code, storage_data_table, storage_target_table in rows:
        normalized = effective_doc_type_code(str(code or "").strip())
        if not normalized:
            continue
        if normalized not in classification:
            classification.append(normalized)
        storage = str(storage_data_table or storage_target_table or "").strip().lower()
        if storage == "documents_email" and normalized not in email_storage:
            email_storage.append(normalized)
    result = (classification, email_storage)
    _DOC_TYPE_CODES_CACHE[cache_key] = result
    return result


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


def _default_newsletter_tokens() -> tuple[str, ...]:
    return (
        "newsletter",
        "unsubscribe",
        "abmelden",
        "abbestellen",
        "austragen",
        "mailing list",
        "email preferences",
    )


def _load_newsletter_tokens(db: Session | None) -> list[tuple[str, bool]]:
    if db is None:
        return [(token, False) for token in _default_newsletter_tokens()]
    rows = db.execute(
        select(
            DocumentValueBuzzword.pattern,
            DocumentValueBuzzword.is_regex,
        )
        .where(
            DocumentValueBuzzword.deleted_at.is_(None),
            DocumentValueBuzzword.field_key == "email_newsletter",
            DocumentValueBuzzword.is_active.is_(True),
        )
        .order_by(DocumentValueBuzzword.priority.desc(), DocumentValueBuzzword.created_at.asc())
    ).all()
    if not rows:
        return [(token, False) for token in _default_newsletter_tokens()]
    merged: list[tuple[str, bool]] = []
    seen: set[str] = set()
    for pattern, is_regex in rows:
        pat = str(pattern or "").strip()
        if not pat:
            continue
        key = pat.lower()
        if key in seen:
            continue
        seen.add(key)
        merged.append((pat, bool(is_regex)))
    for token in _default_newsletter_tokens():
        key = token.lower()
        if key in seen:
            continue
        seen.add(key)
        merged.append((token, False))
    return merged


_INVOICE_MAIL_SUBJECT_PATTERN = re.compile(
    r"(?:rechnung|invoice|faktura)(?:\s+(?:nr\.?|nummer|number))?\s*[:#\-/]?\s*(?:fv\s*)?[0-9]{1,4}[./-][0-9]",
    re.IGNORECASE,
)


def looks_like_invoice_mail(
    *,
    subject: str | None = None,
    body_preview: str | None = None,
    attachment_names: list[str] | None = None,
) -> bool:
    """Strong invoice-mail signals (e.g. Fakturownia noreply subjects) beat newsletter heuristics."""
    blob = " ".join(
        [
            subject or "",
            body_preview or "",
            " ".join(attachment_names or []),
        ]
    ).lower()
    if not blob.strip():
        return False
    if _INVOICE_MAIL_SUBJECT_PATTERN.search(blob):
        return True
    has_invoice_word = any(token in blob for token in ("rechnung", "invoice", "faktura"))
    if not has_invoice_word:
        return False
    return any(
        token in blob
        for token in (
            "sprzedawca",
            "nabywca",
            "faktura nr",
            "faktura numer",
            "rechnungsnummer",
            "invoice number",
            "fv ",
            "fv/",
        )
    )


def looks_email_newsletter(
    *,
    subject: str | None,
    body_preview: str | None,
    sender_email: str | None = None,
    db: Session | None = None,
    list_unsubscribe: str | None = None,
) -> bool:
    if looks_like_invoice_mail(subject=subject, body_preview=body_preview):
        return False
    sender_low = str(sender_email or "").strip().lower()
    if sender_low.startswith("mailer-daemon@") or "mailer-daemon" in sender_low:
        return True
    sender_domain = extract_email_domain(sender_low) or ""
    content_blob = " ".join([subject or "", body_preview or ""]).lower()
    if not content_blob.strip() and not list_unsubscribe:
        return False

    if sender_domain and re.search(r"(?:^|[.@])newsletter\.", sender_domain, flags=re.I):
        return True

    if list_unsubscribe and str(list_unsubscribe).strip():
        return True

    promo_terms = (
        "unsubscribe",
        "abbestellen",
        "abmelden",
        "infomail",
        "newsletter",
        "werbung",
        "angebote",
        "angebot ",
        "no longer wish to receive",
        "email preferences",
        "list-unsubscribe",
    )
    if any(term in content_blob for term in promo_terms):
        return True

    url_count = len(re.findall(r"https?://", content_blob))
    if url_count >= 4 and any(term in content_blob for term in ("newsletter", "unsubscribe", "abbestellen", "angebot")):
        return True

    for pattern, is_regex in _load_newsletter_tokens(db):
        pat = str(pattern or "").strip()
        if not pat:
            continue
        pat_low = pat.lower()
        if is_regex:
            try:
                if re.search(pat, content_blob, flags=re.I):
                    return True
            except re.error:
                continue
            continue
        if pat_low in content_blob:
            return True
    return False


def _resolve_newsletter_classification_if_applicable(
    db: Session,
    *,
    subject: str | None,
    sender_email: str | None,
    body_preview: str | None,
) -> tuple[str, str] | None:
    if not looks_email_newsletter(
        subject=subject,
        body_preview=body_preview,
        sender_email=sender_email,
        db=db,
    ):
        return None
    allowed_codes = document_type_codes_for_email_storage(db)
    if "emailnewsletter" in allowed_codes:
        return "emailnewsletter", "newsletter_sender_heuristic"
    return None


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
    if looks_like_invoice_mail(subject=subject, body_preview=body_preview):
        if locked_entity_kind == "lieferant":
            return "supplier_invoice", "invoice_mail_subject_no_attachment:lieferant"
        if locked_entity_kind == "subunternehmer":
            return "subcontractor_invoice", "invoice_mail_subject_no_attachment:subunternehmer"
        return "subcontractor_invoice", "invoice_mail_subject_no_attachment"

    allowed_codes = document_type_codes_for_email_storage(db)

    if looks_out_of_office(subject=subject, body_preview=body_preview, sender_name=sender_name):
        if "abwesenheitsnotiz" in allowed_codes:
            return "abwesenheitsnotiz", "no_attachment_ooo_heuristic"

    newsletter = _resolve_newsletter_classification_if_applicable(
        db,
        subject=subject,
        sender_email=sender_email,
        body_preview=body_preview,
    )
    if newsletter:
        return newsletter

    buzz_text = "\n".join([str(subject or "").strip(), str(body_preview or "").strip()]).strip()
    if buzz_text:
        buzz_code, buzz_terms = match_doc_type_from_buzzwords(db, buzz_text)
        if buzz_code:
            validated, _buzz_reasons = validate_classification_candidate(
                buzz_code,
                text=buzz_text,
                matched_terms=buzz_terms,
            )
            if validated:
                entity_hint = str(locked_entity_kind or "").strip()
                if validated in {"subcontractor_timesheet", "customer_timesheet"}:
                    if entity_hint.startswith("mandant") or entity_hint in {"kunde", "kundenkontakt"}:
                        validated = "customer_timesheet"
                    elif entity_hint.startswith("subunternehmer") or entity_hint == "subunternehmer":
                        validated = "subcontractor_timesheet"
                    if "email_stundenabrechnung" in allowed_codes:
                        return "email_stundenabrechnung", f"no_attachment_buzzwords:{validated}"
                email_bucket = {
                    "subcontractor_invoice": "email_rechnungen",
                    "supplier_invoice": "email_rechnungen",
                    "purchase_order": "email_bestellungen",
                    "contract": "email_organisation",
                    "bank_statement": "email_organisation",
                }.get(validated)
                if email_bucket and email_bucket in allowed_codes:
                    return email_bucket, f"no_attachment_buzzwords:{validated}"

    if not locked_entity_kind and str(sender_email or "").strip():
        probed = resolve_identity_candidates(
            db,
            sender_email=sender_email,
            sender_name=sender_name,
            subject=subject,
            body_preview=body_preview,
            signature_text=None,
            attachment_names=[],
            recipient_hints=[],
            mailbox=None,
            direction="received",
            has_attachments=False,
        )
        if probed:
            top = probed[0]
            if float(top.get("score") or 0.0) >= 0.85:
                top_kind = str(top.get("kind") or "").strip() or None
                if top_kind == "mandantkontakt" and "emailteam" in allowed_codes:
                    return "emailteam", "no_attachment_mandant_kontakt"
                locked_entity_kind = top_kind
                if locked_entity_kind and locked_entity_kind.endswith("kontakt"):
                    parent_kind = str(top.get("parent_entity_kind") or "").strip()
                    if parent_kind:
                        locked_entity_kind = parent_kind

    mapped = ENTITY_KIND_TO_EMAIL_DOC_TYPE.get(str(locked_entity_kind or "").strip())
    if locked_entity_kind == "mandantkontakt" and "emailteam" in allowed_codes:
        return "emailteam", "no_attachment_mandant_kontakt"
    if mapped and mapped in allowed_codes:
        return mapped, f"no_attachment_identity:{locked_entity_kind}"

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
        allowed_codes=allowed_codes or ["abwesenheitsnotiz", "emailnewsletter", "emailcustomers", "emailteam"],
    )
    llm_code = effective_doc_type_code(type_detect.get("document_type_code"))
    llm_conf = float(type_detect.get("confidence") or 0.0)
    if llm_code and llm_code in allowed_codes and llm_conf >= 0.35:
        return llm_code, f"no_attachment_llm:{llm_conf:.2f}"

    if mapped and mapped in allowed_codes:
        return mapped, f"no_attachment_identity_fallback:{locked_entity_kind}"
    if "emailcustomers" in allowed_codes and locked_entity_kind not in {
        "subunternehmer",
        "subunternehmerkontakt",
        "lieferant",
        "lieferantenkontakt",
    }:
        return "emailcustomers", "no_attachment_fallback"
    if allowed_codes:
        return allowed_codes[0], "no_attachment_fallback_first_email_type"
    return "abwesenheitsnotiz", "no_attachment_fallback_default"


SU_SCHEINE_CLASSIFICATION_CODES = {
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


_INVOICE_BATCH_ATTACHMENT_MARKERS = ("rg-nr", "rgnr", "rechnung", "faktura", "fv/", "fs/", "fr ", "invoice")
_BATCH_FORWARD_BODY_MARKERS = ("anbei", "rechnungen kw", "zubezahlenden rechnungen", "im anhang", "rechnungen kw")


def detect_batch_invoice_forward(
    *,
    mail_direction: str | None,
    sender_email: str | None,
    subject: str | None = None,
    body_preview: str | None = None,
    attachment_names: list[str] | None = None,
    identity_candidates: list[dict[str, Any]] | None = None,
) -> tuple[bool, list[str]]:
    """Detect internal batch-forward of multiple subcontractor invoices (envelope ≠ document parties)."""
    names = [str(n or "").strip() for n in (attachment_names or []) if str(n or "").strip()]
    if len(names) < 2:
        return False, []
    reasons: list[str] = []
    direction = str(mail_direction or "").strip().lower()
    sender = str(sender_email or "").strip().lower()
    internal_sender = is_internal_mailbox_email(sender)
    invoice_like = sum(
        1 for name in names if any(marker in name.lower() for marker in _INVOICE_BATCH_ATTACHMENT_MARKERS)
    )
    if invoice_like < 2:
        return False, []

    filename_keys: set[str] = set()
    for name in names:
        stem = name.rsplit(".", 1)[0]
        parts = [p for p in stem.replace("-", "_").split("_") if p]
        if len(parts) >= 2 and any(token in stem.lower() for token in ("rg", "rechnung", "faktura", "fv", "fs")):
            filename_keys.add(f"{parts[0].lower()}_{parts[1].lower()}")

    su_entity_ids = {
        str(row.get("entity_id") or "").strip()
        for row in (identity_candidates or [])
        if str(row.get("kind") or "") == "subunternehmer" and str(row.get("entity_id") or "").strip()
    }

    body_blob = f"{subject or ''} {body_preview or ''}".lower()
    forward_body = any(marker in body_blob for marker in _BATCH_FORWARD_BODY_MARKERS)

    batch = False
    if direction == "sent" and internal_sender and invoice_like >= 2:
        reasons.append("batch_forward_sent_internal")
        batch = True
    # Same supplier with multiple invoice numbers (e.g. Faktura 52 + 53) is not batch-forward.
    if len(filename_keys) >= 2 and (
        len(su_entity_ids) >= 2 or (direction == "sent" and internal_sender)
    ):
        reasons.append("batch_forward_multi_su_filenames")
        batch = True
    if len(su_entity_ids) >= 2:
        reasons.append("batch_forward_multi_su_identity_candidates")
        batch = True
    if forward_body and internal_sender and invoice_like >= 2:
        reasons.append("batch_forward_body_signal")
        batch = True
    return batch, reasons


def _detect_multi_su_scheine_attachments(
    attachment_names: list[str],
    *,
    db: Session | None = None,
) -> bool:
    if len(attachment_names or []) < 2:
        return False
    distinct: set[str] = set()
    for name in attachment_names or []:
        code, _ = _match_document_type_terms(
            subject=None,
            body_preview=None,
            attachment_names=[name],
            db=db,
        )
        effective = effective_doc_type_code(code or "")
        if effective in SU_SCHEINE_CLASSIFICATION_CODES:
            distinct.add(effective)
    return len(distinct) >= 2


def resolve_message_classification(
    db: Session,
    *,
    subject: str | None,
    sender_email: str | None,
    sender_name: str | None,
    body_preview: str | None,
    attachment_names: list[str],
    locked_entity_kind: str | None = None,
    document_text: str | None = None,
    identity_match_basis: dict[str, Any] | None = None,
    mail_direction: str | None = None,
) -> tuple[str, str]:
    if not attachment_names:
        invoice_mail = looks_like_invoice_mail(
            subject=subject,
            body_preview=body_preview,
            attachment_names=attachment_names,
        )
        if not invoice_mail:
            newsletter = _resolve_newsletter_classification_if_applicable(
                db,
                subject=subject,
                sender_email=sender_email,
                body_preview=body_preview,
            )
            if newsletter:
                return newsletter
        if invoice_mail:
            if locked_entity_kind == "lieferant":
                return "supplier_invoice", "invoice_mail_subject_identity:lieferant"
            if locked_entity_kind == "subunternehmer":
                return "subcontractor_invoice", "invoice_mail_subject_identity:subunternehmer"
            return "subcontractor_invoice", "invoice_mail_subject_no_attachment"
        return resolve_no_attachment_classification(
            db,
            subject=subject,
            sender_email=sender_email,
            sender_name=sender_name,
            body_preview=body_preview,
            locked_entity_kind=locked_entity_kind,
        )

    # Attachment present: document term/buzzword path only — never newsletter-by-sender.
    if locked_entity_kind == "subunternehmer" and _detect_multi_su_scheine_attachments(attachment_names, db=db):
        return "su_scheine", "multi_scheine_attachments"

    term_code, term_hits = _match_document_type_terms(
        subject=subject,
        body_preview=body_preview,
        attachment_names=attachment_names,
        document_text=document_text,
        db=db,
        identity_match_basis=identity_match_basis,
        sender=sender_email,
        mail_direction=mail_direction,
    )
    if term_code and term_code not in {"other", "other_proof"}:
        if term_code in SU_SCHEINE_CLASSIFICATION_CODES and locked_entity_kind == "subunternehmer" and len(attachment_names) >= 2:
            return "su_scheine", f"term_match_su_bundle:{','.join(term_hits[:3])}"
        if term_code == "subcontractor_invoice" and locked_entity_kind == "lieferant":
            return "supplier_invoice", f"term_match_identity_override:{','.join(term_hits[:3])}"
        if term_code == "subcontractor_invoice" and locked_entity_kind == "subunternehmer":
            return "subcontractor_invoice", f"term_match_identity_lock:{','.join(term_hits[:3])}"
        return term_code, f"buzzword_match:{','.join(term_hits[:3])}"

    from app.services.matchers.classification_arbitrator import arbitrate_doc_type_signals

    arb_code, arb_reasons = arbitrate_doc_type_signals(
        subject=subject,
        sender=sender_email,
        attachment_names=attachment_names,
        document_text=document_text or body_preview,
        heuristic_code=term_code,
        mail_direction=mail_direction,
    )
    if arb_code:
        validated, _ = validate_classification_candidate(
            arb_code,
            text=build_classification_text_blob(
                subject=subject,
                body_preview=body_preview,
                document_text=document_text,
                attachment_names=attachment_names,
                identity_match_basis=identity_match_basis,
            ),
        )
        if validated:
            if validated == "subcontractor_invoice" and locked_entity_kind == "lieferant":
                return "supplier_invoice", f"signal_arbitration_identity_override:{','.join(arb_reasons[:2])}"
            if validated in INVOICE_CLASSIFICATIONS and locked_entity_kind == "subunternehmer":
                return "subcontractor_invoice", f"signal_arbitration_identity_lock:{','.join(arb_reasons[:2])}"
            return validated, f"signal_arbitration:{','.join(arb_reasons[:2])}"

    heuristic = effective_doc_type_code(
        _classify_message_fallback(
            subject,
            sender_email,
            attachment_names,
            document_text=document_text or body_preview,
            db=db,
        )
    )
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


def resolve_message_classification_with_shadow(
    db: Session,
    *,
    subject: str | None,
    sender_email: str | None,
    sender_name: str | None,
    body_preview: str | None,
    attachment_names: list[str],
    locked_entity_kind: str | None = None,
    document_text: str | None = None,
    identity_match_basis: dict[str, Any] | None = None,
    mail_direction: str | None = None,
) -> tuple[str, str]:
    """Legacy resolve_message_classification + HM-07 shadow log (legacy authoritative)."""
    from app.services.matchers.rule_engine_shadow import apply_matching_rules_shadow

    legacy_code, legacy_source = resolve_message_classification(
        db,
        subject=subject,
        sender_email=sender_email,
        sender_name=sender_name,
        body_preview=body_preview,
        attachment_names=attachment_names,
        locked_entity_kind=locked_entity_kind,
        document_text=document_text,
        identity_match_basis=identity_match_basis,
        mail_direction=mail_direction,
    )
    context = {
        "subject": subject or "",
        "sender_email": sender_email or "",
        "body_preview": body_preview or "",
        "attachment_names": list(attachment_names or []),
        "locked_entity_kind": locked_entity_kind or "",
        "scope": "mail",
    }
    apply_matching_rules_shadow(
        db,
        context=context,
        legacy_decision={"doc_type_code": legacy_code, "source": legacy_source},
    )
    return legacy_code, legacy_source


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
        return "lieferant"
    if classification == "customer_timesheet":
        return "kunde"
    if classification == "purchase_order":
        return "kunde"
    if classification == "bank_statement":
        return "mandant"
    if classification == "contract":
        return "kunde"
    return "unknown"


def purchase_order_entity_kind_from_item_text(
    item: MailStageItem,
    db: Session | None = None,
    *,
    attachment_texts: list[str] | None = None,
) -> str:
    from app.services.matchers.order_buzzwords import (
        order_incoming_markers,
        order_outgoing_markers,
        order_su_header_markers,
        order_su_signals,
    )

    parts = [
        str(getattr(item, "subject", None) or ""),
        str(getattr(item, "body_text", None) or ""),
        str(getattr(item, "body_preview", None) or ""),
    ]
    if attachment_texts:
        parts.extend(str(t or "") for t in attachment_texts if str(t or "").strip())
    text = " ".join(parts).lower()
    # Outgoing Bestellung (ASKB -> Subunternehmer): strong outgoing markers + ASKB issuer.
    outgoing_hits = sum(1 for marker in order_outgoing_markers(db) if marker in text)
    issuer = ("askb anlagenservice" in text) or ("info@askb.eu" in text)
    if outgoing_hits >= 2 and issuer:
        return "subunternehmer"
    # Incoming Bestellung (Kunde -> ASKB): incoming markers anchor the customer counterparty.
    if any(marker in text for marker in order_incoming_markers(db)):
        return "kunde"
    # Legacy SU fallbacks (do not let incoming layout markers force subunternehmer above).
    signals = order_su_signals(db)
    if any(token in text for token in signals):
        return "subunternehmer"
    markers = order_su_header_markers(db)
    if sum(1 for marker in markers if marker in text) >= 2:
        return "subunternehmer"
    return "kunde"


# ASKB self-tokens (own mandant); mirrors the order issuer markers, not a vendor hardcode.
_CONTRACT_ASKB_SELF_TOKENS = ("askb", "anlagenservice kai bischoff", "info@askb.eu")
_CONTRACT_AG_BLOCK_PATTERN = re.compile(
    r"zwischen\s+(.{0,220}?)\s+(?:nachfolgend\s+)?(?:„)?auftraggeber",
    re.IGNORECASE | re.DOTALL,
)

# Contract umbrella codes (SU-Scheine principle): all route to documents_contracts.
CONTRACT_CLASSIFICATIONS = {
    "contract",
    "werkvertrag",
    "rahmenvertrag",
    "nda",
    "contract_amendment",
    "equipmentliste",
    "ehs_terms",
    "agb_subcontractor",
    "workpackage",
    "contract_attachment",
}


def contract_entity_kind_from_item_text(
    item: MailStageItem,
    db: Session | None = None,
    *,
    attachment_texts: list[str] | None = None,
) -> str:
    """Direction-aware bucket guess for a contract.

    ASKB as Auftraggeber (AG) -> counterparty is a Subunternehmer (contractors
    bucket). Otherwise ASKB is the Auftragnehmer and the counterparty is a Kunde
    (customers bucket). Authoritative party resolution happens in contract_parties.
    """
    from app.services.matchers.contract_buzzwords import rahmenvertrag_su_markers

    parts = [
        str(getattr(item, "subject", None) or ""),
        str(getattr(item, "body_text", None) or ""),
        str(getattr(item, "body_preview", None) or ""),
    ]
    if attachment_texts:
        parts.extend(str(t or "") for t in attachment_texts if str(t or "").strip())
    text = " ".join(parts).lower()
    # ASKB-issued Subunternehmer-Rahmenvertrag/Werkvertrag templates.
    if any(marker in text for marker in rahmenvertrag_su_markers(db)):
        return "subunternehmer"
    if "rahmenvertrag" in text and "subunternehmer" in text:
        return "subunternehmer"
    # Structural AG detection: who is named as Auftraggeber? If it is ASKB itself,
    # the counterparty is a subcontractor; otherwise the counterparty is the customer.
    block_match = _CONTRACT_AG_BLOCK_PATTERN.search(text)
    ag_block = block_match.group(1) if block_match else text[:300]
    if any(token in ag_block for token in _CONTRACT_ASKB_SELF_TOKENS):
        return "subunternehmer"
    return "kunde"


_INVOICE_TIMESHEET_CLASSIFICATIONS = INVOICE_CLASSIFICATIONS | {"subcontractor_timesheet"}


def apply_classification_entity_lock(
    item: MailStageItem,
    classification: str,
    *,
    identity_state: str | None,
    db: Session | None = None,
    attachment_texts: list[str] | None = None,
) -> None:
    reasons = dict(getattr(item, "matching_reasons", None) or {})
    if reasons.get("manual_override"):
        return
    if identity_state == "resolved" and item.prematch_entity_id:
        # Resolved DB identity must never be wiped by OCR doc-type entity guess.
        return
    identity_source = str(reasons.get("identity_source") or "").strip().lower()
    if identity_state == "resolved" and identity_source == "exact_email":
        # Exact DB email match (Prio-3 identity) must not be overridden by OCR doc-type guess.
        return
    locked_kind = entity_from_classification(classification)
    if classification in CONTRACT_CLASSIFICATIONS:
        locked_kind = contract_entity_kind_from_item_text(item, db, attachment_texts=attachment_texts)
    elif classification == "purchase_order":
        locked_kind = purchase_order_entity_kind_from_item_text(item, db, attachment_texts=attachment_texts)
    if locked_kind == "unknown":
        return
    if identity_state in {"none", None} and str(item.entity_kind or "unknown") in {"unknown", ""}:
        item.entity_kind = locked_kind
        item.prematch_reason = "classification_entity_lock"


def remap_contact_prematch_for_classification(item: MailStageItem, classification: str) -> None:
    if item.entity_kind == "subunternehmerkontakt" and classification in {"subcontractor_invoice", "subcontractor_timesheet"}:
        reasons = dict(getattr(item, "matching_reasons", None) or {})
        parent_id = str(reasons.get("identity_parent_entity_id") or "").strip()
        if not parent_id:
            from app.models.contractor_contact import ContractorContact as _CC

            session = object_session(item)
            if session and item.prematch_entity_id:
                cc = session.get(_CC, item.prematch_entity_id)
                if cc and cc.contractor_id:
                    parent_id = str(cc.contractor_id)
        if parent_id:
            item.entity_kind = "subunternehmer"
            item.prematch_entity_id = parent_id
            item.prematch_reason = "identity_accounting_contact_proxy"
            if item.prematch_confidence is not None:
                item.prematch_confidence = min(float(item.prematch_confidence), 0.88)
    if item.entity_kind == "lieferantenkontakt" and classification == "supplier_invoice":
        from app.models.supplier_contact import SupplierContact as _SC

        session = object_session(item)
        if session and item.prematch_entity_id:
            sc = session.get(_SC, item.prematch_entity_id)
            if sc and sc.supplier_id:
                item.entity_kind = "lieferant"
                item.prematch_entity_id = str(sc.supplier_id)
                item.prematch_reason = "identity_supplier_contact_proxy"
    if item.entity_kind == "kundenkontakt" and classification in {"customer_invoice", "customer_timesheet"}:
        from app.models.customer_contact import CustomerContact as _CuC

        session = object_session(item)
        if session and item.prematch_entity_id:
            cuc = session.get(_CuC, item.prematch_entity_id)
            if cuc and cuc.customer_id:
                item.entity_kind = "kunde"
                item.prematch_entity_id = str(cuc.customer_id)
                item.prematch_reason = "identity_customer_contact_proxy"


_ACCOUNTING_PORTAL_EMAIL_MARKERS = (
    "no-reply@",
    "noreply@",
    "subiekt",
    "biuro",
    "rachunkow",
    "faktura@",
)


def _is_accounting_portal_email(email: str | None) -> bool:
    probe = str(email or "").strip().lower()
    if not probe:
        return False
    return any(marker in probe for marker in _ACCOUNTING_PORTAL_EMAIL_MARKERS)


def _p1_entity_id(row: dict[str, Any]) -> str:
    kind = str(row.get("kind") or "")
    if kind in P1_CONTACT_KINDS:
        return str(row.get("parent_entity_id") or row.get("entity_id") or "").strip()
    return str(row.get("entity_id") or "").strip()


def _maybe_override_p1_with_subject_entity(
    db: Session,
    *,
    best: dict[str, Any],
    subject: str | None,
    attachment_names: list[str],
    classification_hint: str | None,
    probe_email: str | None,
) -> dict[str, Any] | None:
    """Buchhaltungsportal: shared sender email must not beat invoice/subject-named SU."""
    hint = effective_doc_type_code(classification_hint or "")
    if hint not in _INVOICE_TIMESHEET_CLASSIFICATIONS and hint != "supplier_invoice":
        return None
    p1_kind = str(best.get("kind") or "")
    if p1_kind not in {"subunternehmer", "subunternehmerkontakt", "lieferant", "lieferantenkontakt"}:
        return None
    subject_pick = resolve_subject_pattern_prematch(
        db,
        subject=subject,
        attachment_names=list(attachment_names or []),
        classification=hint,
    )
    if not subject_pick:
        return None
    current_id = _p1_entity_id(best)
    picked_id = str(subject_pick.get("entity_id") or "").strip()
    if not picked_id or picked_id == current_id:
        return None
    matched_tokens = int(subject_pick.get("matched_tokens") or 0)
    portal_email = _is_accounting_portal_email(probe_email)
    if not portal_email and matched_tokens < 2:
        return None
    if portal_email and matched_tokens < 1:
        return None
    label = str(subject_pick.get("label") or "").strip()
    first_name = last_name = None
    subject_match = re.search(r"\bod\s+(\S+)\s+(\S+)", str(subject or ""), re.IGNORECASE)
    if subject_match:
        first_name = subject_match.group(1)
        last_name = subject_match.group(2)
    return {
        "kind": str(subject_pick.get("entity_kind") or "subunternehmer"),
        "entity_id": picked_id,
        "label": label,
        "score": float(subject_pick.get("score") or 0.65),
        "source": "subject_pattern",
        "reason": "identity_subject_override_accounting_email",
        "parent_entity_id": None,
        "parent_entity_kind": None,
        "subject_first_name": first_name,
        "subject_last_name": last_name,
    }


def resolve_subject_pattern_prematch(
    db: Session,
    *,
    subject: str | None,
    attachment_names: list[str],
    classification: str,
) -> dict[str, Any] | None:
    if classification not in _INVOICE_TIMESHEET_CLASSIFICATIONS:
        return None
    blob = build_matching_token_blob(
        sender_email=None,
        sender_name=None,
        subject=subject,
        body_preview=None,
        signature_text=None,
        attachment_names=attachment_names,
    )
    normalized_blob = normalize_token(blob)
    if not normalized_blob:
        return None

    candidates: list[dict[str, Any]] = []
    if classification in {"subcontractor_invoice", "subcontractor_timesheet"}:
        rows = db.execute(select(Contractor).where(Contractor.deleted_at.is_(None))).scalars().all()
        entity_kind = "subunternehmer"
        for row in rows:
            keys = [row.contractor_name, row.contractor_first_name]
            candidates.append({"entity_id": str(row.id), "label": row.contractor_name, "keys": keys, "kind": entity_kind})
    elif classification == "supplier_invoice":
        rows = db.execute(select(Supplier).where(Supplier.deleted_at.is_(None))).scalars().all()
        entity_kind = "lieferant"
        for row in rows:
            keys = [row.name, row.name_normalized]
            candidates.append({"entity_id": str(row.id), "label": row.name, "keys": keys, "kind": entity_kind})
    else:
        return None

    scored: list[dict[str, Any]] = []
    for cand in candidates:
        matched = 0
        for key in cand.get("keys") or []:
            token = normalize_token(str(key or ""))
            if len(token) >= 4 and token in normalized_blob:
                matched += 1
        if matched <= 0:
            continue
        score = min(0.65, 0.42 + (0.08 * matched))
        scored.append({**cand, "score": score, "matched_tokens": matched})

    if not scored:
        return None
    scored.sort(key=lambda row: (-float(row["score"]), str(row.get("label") or "").lower()))
    best = scored[0]
    ambiguous = len(scored) > 1 and abs(float(scored[0]["score"]) - float(scored[1]["score"])) < 0.06
    if ambiguous and str(scored[0]["entity_id"]) != str(scored[1]["entity_id"]):
        return {
            "entity_kind": best["kind"],
            "entity_id": best["entity_id"],
            "label": best["label"],
            "score": float(best["score"]),
            "reason": "subject_pattern_ambiguous",
            "needs_review": True,
        }
    return {
        "entity_kind": best["kind"],
        "entity_id": best["entity_id"],
        "label": best["label"],
        "score": float(best["score"]),
        "reason": "subject_pattern_prematch",
        "needs_review": float(best["score"]) < 0.55,
        "matched_tokens": int(best.get("matched_tokens") or 0),
    }


def apply_post_classification_matching(
    db: Session,
    *,
    item: MailStageItem,
    classification: str,
    identity_result: dict[str, Any],
    subject: str | None,
    attachment_names: list[str],
    body_preview: str | None = None,
    attachment_texts: list[str] | None = None,
    batch_forward: bool = False,
) -> bool:
    if batch_forward or dict(item.matching_reasons or {}).get("batch_invoice_forward"):
        return False
    apply_classification_entity_lock(
        item,
        classification,
        identity_state=str(identity_result.get("state") or ""),
        db=db,
        attachment_texts=attachment_texts,
    )
    remap_contact_prematch_for_classification(item, classification)
    # Post-classification edge resolver disabled: batch matching must stay deterministic
    # and must not override manual or primary identity resolution.
    return False


def quality_from_score(score: float | None) -> str | None:
    if score is None:
        return None
    if score >= 0.85:
        return "green"
    if score >= 0.55:
        return "yellow"
    return "red"


def _try_resolve_contractor_from_invoice_context(
    db: Session,
    item: MailStageItem,
    attachments: list,
    identity_result: dict,
    reasons: list,
) -> None:
    """Wenn entity_kind=lieferant, aber Betreff oder Dateiname einen bekannten
    Subunternehmer (Vor- + Nachname) enthält, wird die Entität auf diesen
    Subunternehmer umgeschrieben — noch vor dem p2c_invoice_identity_lock.
    Damit erzeugt der bestehende Lock korrekt 'subcontractor_invoice'.

    Nur additive Änderungen, kein H0-Frozen-Code berührt.
    """
    subject_blob = str(item.subject or "").lower()
    filename_blob = " ".join(
        str(a.attachment_name or "").lower() for a in attachments
    )
    search_blob = f"{subject_blob} {filename_blob}"

    contractors = db.execute(
        select(
            Contractor.id,
            Contractor.contractor_name,
            Contractor.contractor_first_name,
        ).where(Contractor.deleted_at.is_(None))
    ).all()

    for c_id, last_name, first_name in contractors:
        last_n = str(last_name or "").strip().lower()
        first_n = str(first_name or "").strip().lower()
        if not last_n:
            continue
        # Vollständiger Name (Vor + Nach) erforderlich um False-Positives zu vermeiden
        if first_n:
            if last_n in search_blob and first_n in search_blob:
                item.entity_kind = "subunternehmer"
                item.prematch_entity_id = str(c_id)
                identity_result["identity_kind"] = "subunternehmer"
                identity_result["state"] = "resolved"
                reasons.append(
                    f"contractor_name_in_invoice_context:{last_name}_{first_name}"
                )
                return
        else:
            # Nur Nachname: nur wenn eindeutig (mind. 5 Zeichen, ganzes Wort)
            if len(last_n) >= 5 and re.search(
                r'\b' + re.escape(last_n) + r'\b', search_blob
            ):
                item.entity_kind = "subunternehmer"
                item.prematch_entity_id = str(c_id)
                identity_result["identity_kind"] = "subunternehmer"
                identity_result["state"] = "resolved"
                reasons.append(
                    f"contractor_lastname_in_invoice_context:{last_name}"
                )
                return


def recompute_item_matching(db: Session, item: MailStageItem) -> None:
    from app.services.email_stage import (
        _clear_orphan_manual_override,
        _has_blocking_manual_override,
        _refresh_attachment_classification_from_signals,
        list_stage_attachments,
    )

    ensure_item_matching_context(db, item, persist=True)
    _clear_orphan_manual_override(item)
    if _has_blocking_manual_override(item):
        # Respect explicit user selection from Stage table edits.
        return
    attachments = list_stage_attachments(db, item.id)
    match_ctx = resolve_matching_context(item, mailbox=item.mailbox)
    recipient_hints = list(match_ctx.get("recipient_addresses") or [])
    mail_direction = str(match_ctx.get("direction") or "received")
    for attachment in attachments:
        _refresh_attachment_classification_from_signals(
            item,
            attachment,
            mail_direction=mail_direction,
        )
    email_first_cache = build_email_first_stage_cache(
        sender_email=item.sender_email,
        sender_name=item.sender_name,
        subject=item.subject,
        body_preview=item.body_preview,
        attachment_names=[str(a.attachment_name or "") for a in attachments],
        recipient_hints=recipient_hints,
    )
    batch_forward, batch_reasons = detect_batch_invoice_forward(
        mail_direction=mail_direction,
        sender_email=item.sender_email,
        subject=item.subject,
        body_preview=item.body_preview,
        attachment_names=[str(a.attachment_name or "") for a in attachments],
        identity_candidates=list(email_first_cache.get("identity_candidates") or []),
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
                mail_invoice_locked = bool(dict(item.matching_reasons or {}).get("mail_level_invoice_lock")) or (
                    str(dict(item.matching_reasons or {}).get("mail_classification") or "").strip()
                    == "email_rechnungen"
                )
                if current_code in {"other", "other_proof"}:
                    item.classification_type = normalized_best_class
                    confidence = max(confidence, 0.9)
                    reasons.append(f"p2_ocr_doc_classification:{normalized_best_class}")
                    priority_hits.append("ocr_doc_classification")
                elif normalized_best_class != current_code:
                    confidence = max(confidence, 0.6)
                    reasons.append(f"p2_ocr_doc_classification_blocked:{normalized_best_class}")
                    if mail_invoice_locked or current_code in INVOICE_CLASSIFICATIONS:
                        class_conflict = True
                        class_conflict_detail = class_conflict_detail or {
                            str(current_code): 1,
                            str(normalized_best_class): 1,
                        }
                    priority_hits.append("ocr_doc_classification_blocked")
                else:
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

    invoice_entity_kind_hint: str | None = None
    if feature_classes:
        ocr_class = effective_doc_type_code(feature_classes[0])
        if ocr_class == "supplier_invoice":
            invoice_entity_kind_hint = "lieferant"
        elif ocr_class == "subcontractor_invoice":
            invoice_entity_kind_hint = "subunternehmer"
    attachment_texts = [
        str(a.ocr_text).strip()
        for a in attachments
        if a.ocr_text and str(a.ocr_text).strip()
    ]
    prior_matched = (
        str(item.matching_status or "") == "matched"
        and bool(item.prematch_entity_id)
        and bool(dict(item.matching_reasons or {}).get("identity_disambiguation_applied"))
    )
    prior_entity_kind = item.entity_kind
    prior_entity_id = item.prematch_entity_id
    prior_label = item.prematch_label
    prior_confidence = item.prematch_confidence
    prior_reason = item.prematch_reason
    prior_matching_reasons = dict(item.matching_reasons or {})
    # Priority 3: deterministic identity-first matching (all master/contact tables).
    identity_result = apply_identity_first_resolution(
        db,
        item=item,
        sender_email=item.sender_email,
        sender_name=item.sender_name,
        subject=item.subject,
        body_preview=item.body_preview,
        signature_text=item.signature_text,
        attachment_names=[str(a.attachment_name or "") for a in attachments],
        attachment_texts=attachment_texts,
        recipient_hints=recipient_hints,
        mailbox=item.mailbox,
        direction=mail_direction,
        has_attachments=bool(attachments),
        invoice_entity_kind_hint=invoice_entity_kind_hint,
    )
    if (
        prior_matched
        and identity_result.get("state") == "conflict"
        and not attachment_texts
    ):
        item.entity_kind = prior_entity_kind
        item.prematch_entity_id = prior_entity_id
        item.prematch_label = prior_label
        item.prematch_confidence = prior_confidence
        item.prematch_reason = prior_reason
        item.matching_status = "matched"
        item.matching_score = prior_confidence
        item.matching_quality = quality_from_score(prior_confidence)
        item.matching_reasons = prior_matching_reasons
        identity_result = {
            "state": "resolved",
            "identity_kind": prior_entity_kind,
            "confidence": float(prior_confidence or 0.0),
            "reason": str(prior_reason or "identity_disambiguation_preserved"),
        }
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

    classification_code = effective_doc_type_code(item.classification_type) or str(item.classification_type or "").strip()
    if identity_result.get("state") == "conflict" and classification_code:
        if retry_identity_after_classification(
            db,
            item,
            classification=classification_code,
            attachment_names=[str(a.attachment_name or "") for a in attachments],
            attachment_texts=attachment_texts,
        ):
            identity_result = {
                "state": "resolved",
                "identity_kind": item.entity_kind,
                "confidence": float(item.prematch_confidence or 0.0),
                "reason": str(item.prematch_reason or "identity_post_classification_resolve"),
            }
            confidence = max(confidence, float(identity_result.get("confidence") or 0.0))
            reasons.append("identity_post_classification_resolve")
            priority_hits.append("entity_signal")

    # Allgemeine Subunternehmer-Erkennung: wenn Lieferant-Entität matcht, aber
    # Betreff/Dateiname einen bekannten Subunternehmer nennt → Entität korrigieren.
    if (
        not batch_forward
        and identity_result.get("identity_kind") == "lieferant"
        and effective_doc_type_code(item.classification_type) in INVOICE_CLASSIFICATIONS
    ):
        _try_resolve_contractor_from_invoice_context(
            db, item, attachments, identity_result, reasons
        )

    # Identity wins over OCR for invoice subtype + entity before post-classification lock runs.
    if (
        not batch_forward
        and identity_result.get("state") == "resolved"
        and identity_result.get("identity_kind") in {"subunternehmer", "lieferant"}
    ):
        current_code = effective_doc_type_code(item.classification_type)
        if current_code in INVOICE_CLASSIFICATIONS or current_code in {"other", "other_proof", ""}:
            item.classification_type = (
                "subcontractor_invoice"
                if identity_result.get("identity_kind") == "subunternehmer"
                else "supplier_invoice"
            )
            reasons.append(f"p2c_invoice_identity_lock:{identity_result.get('identity_kind')}")

    if not classification_code:
        classification_code = effective_doc_type_code(item.classification_type) or str(item.classification_type or "").strip()
    post_classification_applied = False
    if classification_code:
        post_classification_applied = apply_post_classification_matching(
            db,
            item=item,
            classification=classification_code,
            identity_result=identity_result,
            subject=item.subject,
            attachment_names=[str(a.attachment_name or "") for a in attachments],
            body_preview=item.body_preview,
            batch_forward=batch_forward,
        )
        if post_classification_applied and item.prematch_confidence is not None:
            confidence = max(confidence, float(item.prematch_confidence))
            reasons.append(str(item.prematch_reason or "post_classification_prematch"))
            priority_hits.append("entity_signal")

    apply_entity_email_doc_type_lock(item, has_attachments=bool(attachments))

    item.matching_score = round(min(max(confidence, 0.0), 0.99), 3)
    item.matching_quality = quality_from_score(item.matching_score)
    pipeline_patch = {
        "priority_order": ["document_hash", "ocr_doc_classification", "finalize_contract", "entity_signal"],
        "priority_hits": priority_hits,
        "hash_match_count": hash_matches,
        "finalize_contract_hits": finalize_complete_hits,
        "learning_drift_hits": learning_drift_hits,
        "reasons": reasons,
        "recipient_addresses": recipient_hints,
        "counterparty_emails": list(match_ctx.get("counterparty_emails") or []),
        "mail_direction": mail_direction,
        "email_first_cache": email_first_cache,
        "classification_source": (
            attachment_class_sources[0]
            if attachment_class_sources
            else ("ocr_attachment" if feature_classes else ("heuristic_or_llm" if item.classification_type else "unknown"))
        ),
        "classification_sources": (
            sorted(set(attachment_class_sources))
            if attachment_class_sources
            else [("heuristic_or_llm" if item.classification_type else "unknown")]
        ),
        "attachment_class_conflict": class_conflict,
    }
    if batch_forward:
        write_entscheidung(
            item,
            {
                "batch_invoice_forward": True,
                "batch_invoice_forward_reasons": batch_reasons,
            },
        )
        reasons.append("batch_invoice_forward")
        priority_hits.append("batch_invoice_forward")
    if class_conflict_detail:
        pipeline_patch["attachment_class_distribution"] = class_conflict_detail
    write_pipeline(item, pipeline_patch)
    ensure_abgleich_snapshot(
        item,
        probe_emails=list(match_ctx.get("counterparty_emails") or []),
        counterparty_emails=list(match_ctx.get("counterparty_emails") or []),
        recipient_addresses=recipient_hints,
        mail_direction=mail_direction,
    )

    identity_resolved = identity_result.get("state") == "resolved" or post_classification_applied
    if post_classification_applied and item.prematch_entity_id:
        item.matching_score = round(min(max(confidence, 0.0), 0.99), 3)
        item.matching_quality = quality_from_score(item.matching_score)
    elif item.prematch_entity_id and (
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

    reapply_missing_prematch_contact_if_exact_email(
        db,
        item,
        attachment_names=[str(a.attachment_name or "") for a in attachments if str(a.attachment_name or "").strip()],
    )


def evaluate_mail(ctx: MailContext, db: Session, item: MailStageItem) -> MailDecision:
    match_ctx = resolve_matching_context(item, mailbox=item.mailbox)
    recipient_hints = list(match_ctx.get("recipient_addresses") or [])
    apply_identity_first_resolution(
        db,
        item=item,
        sender_email=ctx.sender_email,
        sender_name=ctx.sender_name,
        subject=ctx.subject,
        body_preview=ctx.body_preview,
        signature_text=ctx.signature_text,
        attachment_names=list(ctx.attachment_names or []),
        recipient_hints=recipient_hints,
        mailbox=item.mailbox,
        direction=str(match_ctx.get("direction") or "received"),
        has_attachments=bool(ctx.attachment_names),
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


def _prematch_contact_type(entity_kind: str | None) -> str | None:
    kind = str(entity_kind or "").strip().lower()
    mapping = {
        "subunternehmer": "subunternehmerkontakt",
        "lieferant": "lieferantenkontakt",
        "mandant": "mandantenkontakt",
        "kunde": "kundenkontakt",
    }
    return mapping.get(kind)


_CONTACT_INHERIT_ENTITY_KINDS = frozenset({"subunternehmer", "lieferant"})


def _entity_person_contact_label(
    *,
    first_name: str | None,
    last_name: str | None,
    parent_label: str | None = None,
) -> str:
    last = str(last_name or "").strip()
    first = str(first_name or "").strip()
    if not last and not first:
        return ""
    person = f"{last}, {first}".strip(", ")
    parent = str(parent_label or "").strip()
    return f"{person} ({parent})".strip() if parent else person


def entity_derived_contact_from_master(
    db: Session,
    *,
    entity_kind: str,
    entity_id: str,
) -> dict[str, str] | None:
    """Build synthetic prematch contact from entity master person fields when no contact row exists."""
    kind = str(entity_kind or "").strip()
    eid = str(entity_id or "").strip()
    if not kind or not eid:
        return None
    try:
        entity_uuid = UUID(eid)
    except ValueError:
        return None

    if kind == "lieferant":
        row = db.get(Supplier, entity_uuid)
        if row is None:
            return None
        first = str(row.first_name or "").strip()
        last = str(row.name or "").strip()
        if not first and not last:
            return None
        parent = str(row.company or "").strip() or last
        label = _entity_person_contact_label(first_name=first, last_name=last, parent_label=parent)
        return {
            "contact_id": eid,
            "contact_label": label,
            "first_name": first,
            "last_name": last,
        }

    if kind == "subunternehmer":
        row = db.get(Contractor, entity_uuid)
        if row is None:
            return None
        first = str(row.contractor_first_name or "").strip()
        last = str(row.contractor_name or "").strip()
        if not first and not last:
            return None
        parent = str(row.contractor_company or "").strip() or last
        label = _entity_person_contact_label(first_name=first, last_name=last, parent_label=parent)
        return {
            "contact_id": eid,
            "contact_label": label,
            "first_name": first,
            "last_name": last,
        }

    return None


def ensure_entity_derived_contact(db: Session, item: MailStageItem) -> bool:
    """Attempt to auto-fill prematch_contact when entity is known but contact is absent.

    Delegates to reapply_missing_prematch_contact_if_exact_email which now includes a
    single-contact fallback: if the entity has exactly one active contact person the
    contact is auto-inherited without requiring an email match.
    """
    reasons = dict(getattr(item, "matching_reasons", None) or {})
    if reasons.get("prematch_contact_id"):
        return False
    entity_kind = str(item.entity_kind or "").strip()
    if not entity_kind or entity_kind == "unknown" or not item.prematch_entity_id:
        return False
    return reapply_missing_prematch_contact_if_exact_email(db, item)


def _resolve_prematch_contact(
    *,
    entity_kind: str,
    prematch_entity_id: Any,
    prematch_entity_label: str | None,
    reasons: dict[str, Any],
    db: Session | None = None,
) -> tuple[str | None, str | None, bool]:
    # Real-contact-only, entity-agnostic: the live preview shows the contact that was
    # actually resolved (exact-email or subject-name match) and persisted in entscheidung,
    # or nothing. No synthetic firm-as-contact inheritance (removed kunde/subunternehmer
    # asymmetry). Symmetric for every entity kind.
    contact_id = reasons.get("prematch_contact_id") or reasons.get("mandant_contact_id")
    contact_label = reasons.get("prematch_contact_label")
    inherited = bool(reasons.get("prematch_contact_inherited_from_entity"))
    # Read-time normalization of legacy residue: older runs persisted a synthetic
    # firm-as-contact (contact_id == entity_id, inherited_from_entity). Drop it so the
    # preview shows a real contact person or nothing — symmetric for every kind. We never
    # write this here, only neutralize it on read.
    if contact_id and str(contact_id).strip() == str(prematch_entity_id or "").strip():
        return None, None, False
    if contact_id:
        return str(contact_id), contact_label, inherited
    return None, contact_label, False


def coerce_mail_storage_classification(
    db: Session,
    code: str | None,
    *,
    source: str = "",
) -> tuple[str, str]:
    """Map any classification to a documents_email-routed code for mail-level display."""
    from app.services.doc_type_registry import resolve_storage_data_table

    normalized = effective_doc_type_code(str(code or "").strip())
    if not normalized:
        return "other_proof", source or "empty"
    table = resolve_storage_data_table(db, normalized)
    if table == "documents_email":
        return normalized, source or "email_storage"
    bucket_map = {
        "subcontractor_invoice": "email_rechnungen",
        "supplier_invoice": "email_rechnungen",
        "subcontractor_timesheet": "email_stundenabrechnung",
        "customer_timesheet": "email_stundenabrechnung",
        "purchase_order": "email_bestellungen",
        "contract": "email_organisation",
        "bank_statement": "email_organisation",
    }
    mapped = bucket_map.get(normalized)
    if mapped:
        return mapped, f"{source}+mail_bucket:{mapped}" if source else f"mail_bucket:{mapped}"
    allowed = document_type_codes_for_email_storage(db)
    if allowed:
        return allowed[0], f"{source}+email_fallback:{allowed[0]}" if source else f"email_fallback:{allowed[0]}"
    return normalized, source or "unmapped"


def build_mail_matching_preview(db: Session, *, item: Any) -> dict[str, Any]:
    """Build mail-level 4-stage matching row with per-field traffic-light status."""
    from app.services.doc_type_registry import resolve_storage_data_table

    sync_mail_classification_from_entity(item, db=db)
    entity_kind = str(getattr(item, "entity_kind", "") or "")
    prematch_entity_id = getattr(item, "prematch_entity_id", None)
    reasons = read_legacy_flat(item)
    prematch_contact_id, prematch_contact_label, contact_inherited = _resolve_prematch_contact(
        entity_kind=entity_kind,
        prematch_entity_id=prematch_entity_id,
        prematch_entity_label=getattr(item, "prematch_label", None),
        reasons=reasons,
        db=db,
    )
    classification = str(reasons.get("mail_classification") or getattr(item, "classification_type", "") or "")
    target_table = resolve_storage_data_table(db, classification) if classification else None
    mail_class_ok = target_table == "documents_email" if classification else False
    if classification and not mail_class_ok:
        coerced, _coerce_source = coerce_mail_storage_classification(db, classification)
        if coerced and coerced != classification:
            classification = coerced
            target_table = resolve_storage_data_table(db, classification)
            mail_class_ok = target_table == "documents_email"
    if classification and not mail_class_ok:
        mail_class_ok = classification.startswith("email") or classification in {
            "emailnewsletter",
            "emailcustomers",
            "emailsuppliers",
            "emailcontractors",
            "emailteam",
            "abwesenheitsnotiz",
            "email_stundenabrechnung",
            "email_rechnungen",
            "email_bestellungen",
            "email_organisation",
        }

    entity_ok = entity_kind not in {"", "unknown"}
    prematch_entity_ok = bool(str(prematch_entity_id or "").strip())
    contact_ok = bool(str(prematch_contact_id or "").strip())
    matching_status = str(getattr(item, "matching_status", "") or "")
    entity_resolved = (
        entity_ok
        and prematch_entity_ok
        and matching_status == "matched"
    )
    contact_status = "match" if contact_ok else "pending"
    effective_identity_conflict = bool(reasons.get("identity_conflict")) and not entity_resolved
    effective_contact_suggested = bool(reasons.get("contact_create_suggested")) and not contact_ok

    field_status = {
        "entity_kind": "match" if entity_ok else "no_match",
        "prematch_entity_id": "match" if prematch_entity_ok else "no_match",
        "prematch_contact_id": contact_status,
        "mail_classification": "match" if mail_class_ok else ("pending" if not classification else "no_match"),
    }
    if effective_contact_suggested:
        field_status["prematch_contact_id"] = "no_match"
    if effective_identity_conflict:
        field_status["entity_kind"] = "no_match"
        field_status["prematch_entity_id"] = "no_match"
    elif entity_resolved:
        field_status["entity_kind"] = "match"
        field_status["prematch_entity_id"] = "match"
        if contact_ok:
            field_status["prematch_contact_id"] = "match"

    classification_entity_mismatch = False
    if entity_ok and classification:
        from sqlalchemy import select

        allowed_row = db.execute(
            select(DocumentType.allowed_entity_kinds).where(DocumentType.code == classification).limit(1)
        ).scalar_one_or_none()
        allowed = list(allowed_row or [])
        if allowed and entity_kind not in allowed:
            classification_entity_mismatch = True

    if (
        entity_ok
        and prematch_entity_ok
        and contact_ok
        and classification
        and mail_class_ok
        and not classification_entity_mismatch
    ):
        field_status = {
            "entity_kind": "match",
            "prematch_entity_id": "match",
            "prematch_contact_id": "match",
            "mail_classification": "match",
        }
        effective_identity_conflict = False
        effective_contact_suggested = False

    match_gaps: list[str] = []
    if not entity_ok:
        match_gaps.append("entity_kind_missing")
    if not prematch_entity_ok:
        match_gaps.append("prematch_entity_missing")
    if effective_contact_suggested:
        match_gaps.append("contact_create_suggested")
    if effective_identity_conflict:
        match_gaps.append("identity_conflict")
    if classification_entity_mismatch:
        match_gaps.append("classification_entity_mismatch")
    if reasons.get("batch_invoice_forward"):
        match_gaps.append("batch_invoice_forward")
    if not mail_class_ok and classification:
        match_gaps.append("mail_classification_invalid")
    elif not classification:
        match_gaps.append("mail_classification_missing")
    # Emit a specific gap code when no contact is linked but no create-suggestion was
    # generated either (e.g. entity exists but has zero contact records).
    if not contact_ok and not effective_contact_suggested:
        match_gaps.append("contact_missing")

    if str(getattr(item, "matching_status", "") or "") == "not_relevant" or reasons.get("matching_not_relevant"):
        from app.services.mail_stage_matching import _doc_type_label_de

        mail_class_ok = classification == "emailnewsletter" or mail_class_ok
        return {
            "entity_kind": entity_kind or None,
            "prematch_entity_id": str(prematch_entity_id) if prematch_entity_id else None,
            "prematch_entity_label": getattr(item, "prematch_label", None),
            "prematch_contact_id": str(prematch_contact_id) if prematch_contact_id else None,
            "prematch_contact_label": prematch_contact_label,
            "prematch_contact_inherited_from_entity": contact_inherited,
            "prematch_contact_type": _prematch_contact_type(entity_kind),
            "mail_classification": classification or None,
            "mail_classification_label": _doc_type_label_de(db, classification) if classification else None,
            "mail_classification_target_table": target_table,
            "field_status": {
                "entity_kind": "pending",
                "prematch_entity_id": "pending",
                "prematch_contact_id": "pending",
                "mail_classification": "match" if mail_class_ok else ("pending" if not classification else "no_match"),
            },
            "match_gaps": [] if mail_class_ok else (["mail_classification_missing"] if not classification else []),
            "contact_create_suggested": False,
            "matchtype": reasons.get("matchtype") or "newsletter",
            "enrichment_forms": list(reasons.get("enrichment_forms") or []),
            "commit_eligible": bool(reasons.get("commit_eligible", False)),
            "matching_not_relevant": True,
        }

    from app.services.mail_stage_matching import _doc_type_label_de

    mail_class_label = _doc_type_label_de(db, classification) if classification else None

    return {
        "entity_kind": entity_kind or None,
        "prematch_entity_id": str(prematch_entity_id) if prematch_entity_id else None,
        "prematch_entity_label": getattr(item, "prematch_label", None),
        "prematch_contact_id": str(prematch_contact_id) if prematch_contact_id else None,
        "prematch_contact_label": prematch_contact_label,
        "prematch_contact_inherited_from_entity": contact_inherited,
        "prematch_contact_type": _prematch_contact_type(entity_kind),
        "mail_classification": classification or None,
        "mail_classification_label": mail_class_label,
        "mail_classification_target_table": target_table,
        "field_status": field_status,
        "match_gaps": match_gaps,
        "contact_create_suggested": effective_contact_suggested,
        "classification_entity_mismatch": classification_entity_mismatch,
        "matchtype": reasons.get("matchtype"),
        "enrichment_forms": list(reasons.get("enrichment_forms") or []),
        "commit_eligible": bool(
            entity_ok
            and prematch_entity_ok
            and contact_ok
            and mail_class_ok
            and not effective_identity_conflict
            and not effective_contact_suggested
            and not classification_entity_mismatch
        ),
        "suggested_entity_kind": reasons.get("suggested_entity_kind"),
        "suggested_entity_id": reasons.get("suggested_entity_id"),
        "suggested_entity_label": reasons.get("suggested_entity_label"),
        "suggested_contact_label": reasons.get("suggested_contact_label"),
    }


def build_document_matching_summary(
    db: Session,
    *,
    item: MailStageItem,
    attachments: list[Any],
) -> dict[str, Any]:
    """Aggregate attachment-level matching for the document matching bar."""
    from app.services.mail_stage_matching import build_attachment_matching_preview

    if not attachments:
        return {"percent": 100, "field_status": {}, "match_gaps": [], "attachment_count": 0}
    previews = [
        build_attachment_matching_preview(db, item=item, attachment=att)
        for att in attachments
    ]
    keys = ["entity_kind", "prematch_entity_id", "prematch_contact_id", "document_classification"]
    if any(
        "invoice_recipient_mandant_id" in dict(preview.get("field_status") or {})
        for preview in previews
    ):
        keys.append("invoice_recipient_mandant_id")
    scores: list[float] = []
    gaps: list[str] = []
    for preview in previews:
        fs = dict(preview.get("field_status") or {})
        for key in keys:
            st = str(fs.get(key) or "pending").lower()
            if st == "match":
                scores.append(1.0)
            elif st == "pending" and key == "prematch_contact_id":
                scores.append(0.5)
            else:
                scores.append(0.0)
                if st == "no_match":
                    gaps.append(f"attachment:{preview.get('attachment_id')}:{key}")
    percent = int(round((sum(scores) / max(1, len(scores))) * 100))
    return {
        "percent": percent,
        "field_status": previews[0].get("field_status") if len(previews) == 1 else {},
        "match_gaps": gaps,
        "attachment_count": len(attachments),
    }
