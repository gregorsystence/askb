"""Email-level Bool/heuristic matcher for Stage-1 mail classification and identity."""
from __future__ import annotations

import re
import unicodedata
from collections import Counter
from typing import Any

from sqlalchemy import select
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
from app.services.matchers.doc_type_buzzwords import match_doc_type_from_buzzwords
from app.services.matchers.types import MailContext, MailDecision
from app.services.text_extraction import detect_document_type_with_llm

_IDENTITY_RECORDS_CACHE: dict[int, list[dict[str, Any]]] = {}
_DOC_TYPE_CODES_CACHE: dict[int, tuple[list[str], list[str]]] = {}


def clear_matcher_session_cache(db: Session | None = None) -> None:
    if db is None:
        _IDENTITY_RECORDS_CACHE.clear()
        _DOC_TYPE_CODES_CACHE.clear()
        return
    cache_key = id(db)
    _IDENTITY_RECORDS_CACHE.pop(cache_key, None)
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
) -> tuple[str, str, list[str]]:
    from app.services.matchers.classification_arbitrator import arbitrate_doc_type_signals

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
    )
    flags.extend(signal_reasons)
    if signal_code:
        flags.append(f"signal_arbitration:{signal_code}")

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

    picked, pick_reasons, pick_meta = pick_validated_doc_type(
        text=document_text,
        ordered_candidates=ordered_candidates,
    )
    flags.extend(pick_reasons)
    if picked:
        winner_source = str(pick_meta.get("winner_source") or "validated")
        return picked, f"validated_linear:{winner_source}", flags

    base = signal_code if signal_code else heuristic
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


def resolve_counterparty_emails(
    *,
    sender_email: str | None,
    recipient_hints: list[str] | None,
    mailbox: str | None = None,
    direction: str | None = None,
) -> list[str]:
    sender_low = str(sender_email or "").strip().lower()
    hints = [str(h or "").strip().lower() for h in (recipient_hints or []) if str(h or "").strip()]
    external_hints = [h for h in hints if not is_internal_mailbox_email(h, mailbox)]
    sent_like = str(direction or "").strip().lower() == "sent"
    if not sent_like and is_internal_mailbox_email(sender_low, mailbox):
        sent_like = True
    if sent_like:
        return external_hints[:10]
    if sender_low and not is_internal_mailbox_email(sender_low, mailbox):
        return [sender_low]
    return external_hints[:10]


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
        reasons = dict(item.matching_reasons or {})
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
    return {
        "direction": direction,
        "recipient_addresses": recipient_addresses,
        "counterparty_emails": counterparty_emails,
    }


def ensure_item_matching_context(
    db: Session,  # noqa: ARG001 — reserved for future masterdata enrichment
    item: MailStageItem,
    *,
    graph_client: Any | None = None,
    persist: bool = True,
) -> dict[str, Any]:
    """Ensure sent/received counterparty fields exist on ``item.matching_reasons``."""
    reasons = dict(item.matching_reasons or {})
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
    reasons["recipient_addresses"] = recipient_addresses
    reasons["mail_direction"] = direction
    reasons["counterparty_emails"] = counterparty_emails
    reasons["email_first_cache"] = email_first_cache
    if persist:
        item.matching_reasons = reasons
    return {
        "direction": direction,
        "recipient_addresses": recipient_addresses,
        "counterparty_emails": counterparty_emails,
        "email_first_cache": email_first_cache,
    }


def apply_entity_email_doc_type_lock(
    item: MailStageItem,
    *,
    has_attachments: bool | None = None,
    db: Session | None = None,
) -> None:
    """When identity resolves to lieferant/kunde/etc., lock email storage doc types accordingly."""
    from sqlalchemy.orm import object_session

    session = db or object_session(item)
    reasons = dict(item.matching_reasons or {})
    if reasons.get("manual_override"):
        return
    # With attachments, document/buzzword classification is authoritative.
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
    counterparty_emails: list[str] | None = None,
    allow_token_match: bool = True,
) -> list[dict[str, Any]]:
    scored: list[dict[str, Any]] = []
    normalized_blob = normalize_token(token_blob)
    sender_email_low = str(sender_email or "").strip().lower()
    counterparty_lows = [
        str(email or "").strip().lower()
        for email in (counterparty_emails or [])
        if str(email or "").strip()
    ]
    identity_emails = counterparty_lows or ([sender_email_low] if sender_email_low else [])
    primary_identity_email = identity_emails[0] if identity_emails else sender_email_low
    primary_domain = extract_email_domain(primary_identity_email)
    sender_domain = extract_email_domain(sender_email)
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
        domains = {str(d).strip().lower() for d in set(record.get("domains") or []) if str(d).strip()}
        domains = {domain for domain in domains if not is_generic_email_domain(domain)}
        domain_match = bool(
            primary_domain
            and not is_generic_email_domain(primary_domain)
            and any(sender_matches_domain_pattern(primary_domain, registered) for registered in domains)
        )
        require_domain_for_token = bool(record.get("require_domain_for_token"))
        pattern_rows = list(record.get("email_patterns") or [])
        pattern_hit: dict[str, Any] | None = None
        for prow in pattern_rows:
            mode = str(prow.get("match_mode") or "domain_suffix").strip().lower()
            pat = str(prow.get("pattern") or "").strip()
            probe_domain = primary_domain or sender_domain
            if mode == "domain_suffix" and sender_matches_domain_pattern(probe_domain, pat):
                pattern_hit = prow
                break
        source = "token"
        score = 0.0
        reason = str(record.get("reason_token") or "identity_token_match")
        matched_tokens: list[str] = []
        matched_identity_email: str | None = None
        for probe in identity_emails:
            if probe and probe in exact_emails:
                matched_identity_email = probe
                break
        if matched_identity_email:
            source = "exact_email"
            score = 0.99
            reason = str(record.get("reason_exact") or "identity_exact_email_match")
        elif any(
            probe
            and any(email_local_parts_near_match(probe, exact) for exact in exact_emails)
            for probe in identity_emails
        ):
            source = "exact_email"
            score = 0.93
            reason = str(record.get("reason_exact") or "identity_exact_email_match").replace(
                "identity_exact_email", "identity_near_email"
            )
            if reason == str(record.get("reason_exact") or "identity_exact_email_match"):
                reason = "identity_near_email_match"
        elif pattern_hit:
            source = "pattern"
            score = 0.88
            reason = str(pattern_hit.get("reason_code") or "identity_email_pattern_match")
        elif domain_match:
            source = "domain"
            score = float(record.get("domain_base_score") or 0.74)
            reason = str(record.get("reason_domain") or "identity_domain_match")
        elif allow_token_match:
            for key in list(record.get("keys") or []):
                normalized_key = normalize_token(key)
                # Skip ultra-short tokens (e.g. "bis" inside "bischoff") — they cause false SU hits.
                if not normalized_key or len(normalized_key) < 4:
                    continue
                if normalized_key in normalized_blob:
                    matched_tokens.append(normalized_key)
            if matched_tokens:
                if require_domain_for_token and not domain_match:
                    continue
                base_score = float(record.get("token_base_score") or 0.56)
                score = min(0.95, base_score + (0.08 * len(matched_tokens)))
                if domain_match:
                    score = min(0.97, score + 0.12)
                    reason = str(record.get("reason_domain_token") or record.get("reason_token") or "identity_domain_token_match")
            else:
                continue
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
                "parent_entity_id": str(record.get("parent_entity_id") or "").strip() or None,
                "parent_entity_kind": str(record.get("parent_entity_kind") or "").strip() or None,
            }
        )
    scored.sort(
        key=lambda row: (
            -(3 if row.get("source") == "exact_email" else 2 if row.get("source") == "pattern" else 1),
            -float(row.get("score") or 0.0),
            int(row.get("sort_rank") or 50),
            str(row.get("label") or "").lower(),
            str(row.get("entity_id") or ""),
        )
    )
    return scored


def _build_identity_entity_records(db: Session) -> list[dict[str, Any]]:
    contractor_rows = db.execute(select(Contractor).where(Contractor.deleted_at.is_(None))).scalars().all()
    contractor_contact_rows = db.execute(
        select(ContractorContact).where(ContractorContact.deleted_at.is_(None))
    ).scalars().all()
    supplier_rows = db.execute(select(Supplier).where(Supplier.deleted_at.is_(None))).scalars().all()
    customer_rows = db.execute(select(Customer).where(Customer.deleted_at.is_(None))).scalars().all()
    customer_contact_rows = db.execute(select(CustomerContact).where(CustomerContact.deleted_at.is_(None))).scalars().all()
    mandant_rows = db.execute(select(Mandant).where(Mandant.deleted_at.is_(None))).scalars().all()
    mandant_contact_rows = db.execute(select(MandantContact).where(MandantContact.deleted_at.is_(None))).scalars().all()
    supplier_contact_rows = db.execute(select(SupplierContact).where(SupplierContact.deleted_at.is_(None))).scalars().all()
    customer_by_id = {str(c.id): c for c in customer_rows if c.id is not None}
    mandant_by_id = {str(m.id): m for m in mandant_rows if m.id is not None}
    supplier_by_id = {str(s.id): s for s in supplier_rows if s.id is not None}
    contractor_by_id = {str(c.id): c for c in contractor_rows if c.id is not None}

    contractor_contact_domains: dict[str, set[str]] = {}
    for cc in contractor_contact_rows:
        if not cc.contractor_id:
            continue
        cid = str(cc.contractor_id)
        contractor_contact_domains.setdefault(cid, set())
        domain = extract_email_domain(cc.email)
        if domain:
            contractor_contact_domains[cid].add(domain)

    customer_contact_domains: dict[str, set[str]] = {}
    for cc in customer_contact_rows:
        if not cc.customer_id:
            continue
        cid = str(cc.customer_id)
        customer_contact_domains.setdefault(cid, set())
        domain = extract_email_domain(cc.email)
        if domain:
            customer_contact_domains[cid].add(domain)

    supplier_contact_domains: dict[str, set[str]] = {}
    for sc in supplier_contact_rows:
        if not sc.supplier_id:
            continue
        sid = str(sc.supplier_id)
        supplier_contact_domains.setdefault(sid, set())
        domain = extract_email_domain(sc.email)
        if domain:
            supplier_contact_domains[sid].add(domain)

    mandant_contact_domains: dict[str, set[str]] = {}
    for mc in mandant_contact_rows:
        if not mc.mandant_id:
            continue
        mid = str(mc.mandant_id)
        mandant_contact_domains.setdefault(mid, set())
        domain = extract_email_domain(mc.email)
        if domain:
            mandant_contact_domains[mid].add(domain)

    entity_email_map: dict[tuple[str, str], list[str]] = {}
    try:
        from app.models.entity_email import EntityEmail

        for row in db.execute(
            select(EntityEmail).where(
                EntityEmail.deleted_at.is_(None),
                EntityEmail.use_for_matching.is_(True),
            )
        ).scalars().all():
            key = (str(row.owner_kind or "").strip().lower(), str(row.owner_id))
            entity_email_map.setdefault(key, []).append(str(row.email or "").strip().lower())
    except Exception:
        entity_email_map = {}

    def _entity_emails(kind: str, entity_id: str) -> list[str]:
        return list(dict.fromkeys(entity_email_map.get((kind, entity_id), [])))

    records: list[dict[str, Any]] = []
    pattern_map = load_entity_email_patterns(db)
    for c in contractor_rows:
        exact_emails = [
            str(email or "").strip().lower()
            for email in [c.contractor_email, c.contractor_email_alt_1, c.contractor_email_alt_2]
            if str(email or "").strip()
        ]
        exact_emails = list(dict.fromkeys(exact_emails + _entity_emails("subunternehmer", str(c.id))))
        domains = collect_entity_domains(email_domain=None, emails=exact_emails)
        domains.update(contractor_contact_domains.get(str(c.id), set()))
        records.append(
            {
                "kind": "subunternehmer",
                "entity_id": str(c.id),
                "label": f"{c.contractor_name} {c.contractor_first_name or ''}".strip(),
                "keys": [c.contractor_name, c.contractor_first_name, c.contractor_company, *exact_emails],
                "exact_emails": exact_emails,
                "domains": domains,
                "reason_exact": "identity_exact_email_subunternehmer",
                "reason_token": "identity_token_subunternehmer",
                "token_base_score": 0.62,
                "sort_rank": 10,
            }
        )
    for cc in contractor_contact_rows:
        if not cc.contractor_id:
            continue
        parent = contractor_by_id.get(str(cc.contractor_id))
        contact_label = f"{cc.last_name or ''}, {cc.first_name or ''}".strip(", ")
        if parent and parent.contractor_name:
            contact_label = f"{contact_label} ({parent.contractor_name})".strip()
        records.append(
            {
                "kind": "subunternehmerkontakt",
                "entity_id": str(cc.id),
                "label": contact_label or str(cc.id),
                "keys": build_name_keys(cc.first_name, cc.last_name, extra=[cc.position]),
                "exact_emails": [str(cc.email or "").strip().lower()] if str(cc.email or "").strip() else [],
                "domains": collect_entity_domains(emails=[cc.email]),
                "reason_exact": "identity_exact_email_subunternehmerkontakt",
                "reason_token": "identity_token_subunternehmerkontakt",
                "reason_domain": "identity_domain_subunternehmerkontakt",
                "domain_base_score": 0.68,
                "token_base_score": 0.58,
                "sort_rank": 15,
                "parent_entity_id": str(cc.contractor_id),
                "parent_entity_kind": "subunternehmer",
            }
        )
        if cc.email and parent:
            contact_email = str(cc.email or "").strip().lower()
            records.append(
                {
                    "kind": "subunternehmer",
                    "entity_id": str(cc.contractor_id),
                    "label": f"{parent.contractor_name} {parent.contractor_first_name or ''}".strip(),
                    "keys": [parent.contractor_name, parent.contractor_first_name],
                    "exact_emails": [contact_email],
                    "reason_exact": "identity_accounting_contact_proxy",
                    "reason_token": "identity_accounting_contact_proxy",
                    "token_base_score": 0.64,
                    "sort_rank": 12,
                }
            )
    for s in supplier_rows:
        domains = collect_entity_domains(
            email_domain=getattr(s, "email_domain", None),
            emails=[s.email],
        )
        domains.update(supplier_contact_domains.get(str(s.id), set()))
        supplier_patterns = pattern_map.get(("lieferant", str(s.id)), [])
        for prow in supplier_patterns:
            pat = normalize_email_domain(str(prow.get("pattern") or ""))
            if pat:
                domains.add(pat)
        records.append(
            {
                "kind": "lieferant",
                "entity_id": str(s.id),
                "label": s.name,
                "keys": [s.name, s.name_normalized, s.email, getattr(s, "company", None)],
                "exact_emails": [s.email],
                "domains": domains,
                "email_patterns": supplier_patterns,
                "require_domain_for_token": True,
                "reason_exact": "identity_exact_email_lieferant",
                "reason_token": "identity_token_lieferant",
                "reason_domain": "identity_domain_lieferant",
                "token_base_score": 0.6,
                "domain_base_score": 0.74,
                "sort_rank": 20,
            }
        )
    for sc in supplier_contact_rows:
        if not sc.supplier_id:
            continue
        parent = supplier_by_id.get(str(sc.supplier_id))
        contact_label = f"{sc.last_name or ''}, {sc.first_name or ''}".strip(", ")
        if parent and parent.name:
            contact_label = f"{contact_label} ({parent.name})".strip()
        records.append(
            {
                "kind": "lieferantenkontakt",
                "entity_id": str(sc.id),
                "label": contact_label or str(sc.id),
                "keys": build_name_keys(sc.first_name, sc.last_name, extra=[sc.position]),
                "exact_emails": [sc.email],
                "domains": collect_entity_domains(emails=[sc.email]),
                "reason_exact": "identity_exact_email_lieferantenkontakt",
                "reason_token": "identity_token_lieferantenkontakt",
                "reason_domain": "identity_domain_lieferantenkontakt",
                "domain_base_score": 0.7,
                "token_base_score": 0.58,
                "sort_rank": 25,
                "parent_entity_id": str(sc.supplier_id),
                "parent_entity_kind": "lieferant",
            }
        )
    for c in customer_rows:
        domains = collect_entity_domains(
            email_domain=getattr(c, "customer_domain", None),
            emails=[],
        )
        domains.update(customer_contact_domains.get(str(c.id), set()))
        records.append(
            {
                "kind": "kunde",
                "entity_id": str(c.id),
                "label": c.company_name,
                "keys": [c.company_name, c.company_name_normalized],
                "exact_emails": [],
                "domains": domains,
                "require_domain_for_token": True,
                "reason_token": "identity_token_kunde",
                "reason_domain": "identity_domain_kunde",
                "token_base_score": 0.58,
                "domain_base_score": 0.72,
                "sort_rank": 30,
            }
        )
    for cc in customer_contact_rows:
        if not cc.customer_id:
            continue
        parent = customer_by_id.get(str(cc.customer_id))
        contact_label = f"{cc.last_name or ''}, {cc.first_name or ''}".strip(", ")
        if parent and parent.company_name:
            contact_label = f"{contact_label} ({parent.company_name})".strip()
        records.append(
            {
                "kind": "kundenkontakt",
                "entity_id": str(cc.id),
                "label": contact_label or str(cc.id),
                "keys": build_name_keys(cc.first_name, cc.last_name, extra=[cc.position]),
                "exact_emails": [cc.email],
                "domains": collect_entity_domains(emails=[cc.email]),
                "reason_exact": "identity_exact_email_kundenkontakt",
                "reason_token": "identity_token_kundenkontakt",
                "reason_domain": "identity_domain_kundenkontakt",
                "domain_base_score": 0.68,
                "token_base_score": 0.58,
                "sort_rank": 35,
                "parent_entity_id": str(cc.customer_id),
                "parent_entity_kind": "kunde",
            }
        )
    for m in mandant_rows:
        domains = collect_entity_domains(
            email_domain=getattr(m, "email_domain", None),
            emails=[],
        )
        domains.update(mandant_contact_domains.get(str(m.id), set()))
        exact_emails = _entity_emails("mandant", str(m.id))
        records.append(
            {
                "kind": "mandant",
                "entity_id": str(m.id),
                "label": m.company_name,
                "keys": [m.company_name, m.company_name_normalized, m.street, m.postal_code, m.city, m.country],
                "exact_emails": exact_emails,
                "domains": domains,
                "require_domain_for_token": True,
                "reason_token": "identity_token_mandant",
                "reason_domain": "identity_domain_mandant",
                "token_base_score": 0.6,
                "domain_base_score": 0.74,
                "sort_rank": 40,
            }
        )
    for mc in mandant_contact_rows:
        if not mc.mandant_id:
            continue
        parent = mandant_by_id.get(str(mc.mandant_id))
        contact_emails = [e for e in [mc.email, *(list(mc.email_aliases or []))] if str(e or "").strip()]
        records.append(
            {
                "kind": "mandantkontakt",
                "entity_id": str(mc.id),
                "parent_entity_id": str(mc.mandant_id),
                "parent_entity_kind": "mandant",
                "label": f"{mc.last_name}, {mc.first_name or ''}".strip(", "),
                "keys": build_name_keys(mc.first_name, mc.last_name, extra=[mc.position]),
                "exact_emails": contact_emails,
                "domains": collect_entity_domains(emails=contact_emails),
                "reason_exact": "identity_exact_email_mandant_kontakt",
                "reason_token": "identity_token_mandant_kontakt",
                "reason_domain": "identity_domain_mandant_kontakt",
                "domain_base_score": 0.7,
                "token_base_score": 0.56,
                "sort_rank": 45,
            }
        )

    return records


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
    cache_key = id(db)
    records = _IDENTITY_RECORDS_CACHE.get(cache_key)
    if records is None:
        records = _build_identity_entity_records(db)
        _IDENTITY_RECORDS_CACHE[cache_key] = records

    counterparty_emails = resolve_counterparty_emails(
        sender_email=sender_email,
        recipient_hints=recipient_hints,
        mailbox=mailbox,
        direction=direction,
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
        counterparty_emails=counterparty_emails,
        allow_token_match=bool(has_attachments),
    )
    if not has_attachments:
        exact_hits = [cand for cand in raw if str(cand.get("source") or "") == "exact_email"]
        if exact_hits:
            raw = exact_hits
        else:
            raw = [
                cand
                for cand in raw
                if str(cand.get("source") or "") in {"pattern", "domain"}
            ]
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
                "parent_entity_id": cand.get("parent_entity_id"),
                "parent_entity_kind": cand.get("parent_entity_kind"),
            }
    out = list(merged.values())
    out.sort(key=lambda row: (-(3 if row["source"] == "exact_email" else 2 if row["source"] == "pattern" else 1), -float(row["score"]), row["kind"], row["entity_id"]))
    return out


def _collapse_related_exact_email_candidates(exact: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Drop contact rows when the same email also exact-matches their parent entity."""
    if len(exact) <= 1:
        return exact
    kontakt_to_parent = {
        "subunternehmerkontakt": "subunternehmer",
        "lieferantenkontakt": "lieferant",
        "kundenkontakt": "kunde",
        "mandantkontakt": "mandant",
    }
    drop_ids: set[tuple[str, str]] = set()
    for kontakt in exact:
        kontakt_kind = str(kontakt.get("kind") or "")
        parent_kind = kontakt_to_parent.get(kontakt_kind)
        parent_id = str(kontakt.get("parent_entity_id") or "").strip()
        if not parent_kind or not parent_id:
            continue
        parent_hits = [
            row
            for row in exact
            if str(row.get("kind") or "") == parent_kind and str(row.get("entity_id") or "") == parent_id
        ]
        if len(parent_hits) == 1:
            drop_ids.add((kontakt_kind, str(kontakt.get("entity_id") or "")))
    if not drop_ids:
        return exact
    collapsed = [
        row
        for row in exact
        if (str(row.get("kind") or ""), str(row.get("entity_id") or "")) not in drop_ids
    ]
    return collapsed or exact


CUSTOMER_FACING_CLASSIFICATIONS = frozenset(
    {
        "purchase_order",
        "customer_timesheet",
        "contract",
        "emailcustomers",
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
        "emailcontractors",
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
    if best_match_count == 1 and len(scored) == 1:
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
            return best
        if best_kind == "kundenkontakt" and second_kind == "kunde" and str(best.get("parent_entity_id") or "") == second_id:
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
        subject_pick = _pick_subunternehmer_by_subject_name(
            candidates,
            subject=subject,
            attachment_names=list(attachment_names or []),
        )
        if subject_pick is not None:
            return subject_pick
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
) -> tuple[dict[str, Any] | None, bool]:
    if not candidates:
        return None, False
    exact = [c for c in candidates if c.get("source") == "exact_email"]
    if exact:
        exact = _collapse_related_exact_email_candidates(exact)
        unique_exact = {(str(c.get("kind")), str(c.get("entity_id"))) for c in exact}
        if len(unique_exact) > 1:
            resolved = _resolve_classification_identity_conflict(
                exact,
                classification_hint=classification_hint,
                subject=subject,
                attachment_names=list(attachment_names or []),
                invoice_entity_kind_hint=invoice_entity_kind_hint,
            )
            if resolved:
                return resolved, False
            invoice_pick = _resolve_invoice_duplicate_email_conflict(
                exact,
                subject=subject,
                attachment_names=list(attachment_names or []),
                invoice_entity_kind_hint=invoice_entity_kind_hint,
            )
            if invoice_pick:
                return invoice_pick, False
            return None, True
        exact.sort(key=lambda c: float(c.get("score") or 0.0), reverse=True)
        return exact[0], False

    best = candidates[0]
    if len(candidates) > 1:
        second = candidates[1]
        if abs(float(best.get("score") or 0.0) - float(second.get("score") or 0.0)) < 0.08:
            if str(best.get("entity_id")) != str(second.get("entity_id")):
                resolved = _resolve_classification_identity_conflict(
                    candidates,
                    classification_hint=classification_hint,
                    subject=subject,
                    attachment_names=list(attachment_names or []),
                    invoice_entity_kind_hint=invoice_entity_kind_hint,
                )
                if resolved:
                    return resolved, False
                return None, True
    return best, False


def _apply_identity_pick_to_stage_item(
    item: MailStageItem,
    best: dict[str, Any],
    candidates: list[dict[str, Any]],
    *,
    reasons: dict[str, Any] | None = None,
    reason_override: str | None = None,
) -> dict[str, Any]:
    reasons = dict(reasons if reasons is not None else dict(item.matching_reasons or {}))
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

    contact_parent_map = {
        "subunternehmerkontakt": ("subunternehmer", "identity_exact_email_subunternehmerkontakt"),
        "kundenkontakt": ("kunde", "identity_exact_email_kundenkontakt"),
        "lieferantenkontakt": ("lieferant", "identity_exact_email_lieferantenkontakt"),
        "mandantkontakt": ("mandant", "identity_exact_email_mandant_kontakt"),
    }
    if selected_kind == "mandantkontakt":
        reasons["mandant_contact_id"] = str(best.get("entity_id") or "")
    if selected_kind in contact_parent_map:
        reasons["prematch_contact_id"] = str(best.get("entity_id") or "")
        reasons["prematch_contact_label"] = str(best.get("label") or "").strip() or None
        parent_kind, _ = contact_parent_map[selected_kind]
        parent_id = str(best.get("parent_entity_id") or "").strip()
        if not parent_id:
            for rec in candidates:
                if str(rec.get("kind") or "") == parent_kind and str(rec.get("entity_id") or "").strip():
                    parent_id = str(rec.get("entity_id") or "").strip()
                    break
        item.entity_kind = parent_kind
        item.prematch_entity_id = parent_id or str(best.get("entity_id") or "").strip() or None
        if selected_kind == "mandantkontakt":
            item.prematch_label = str(best.get("label") or "").strip() or None
        else:
            parent_label = next(
                (
                    str(rec.get("label") or "").strip()
                    for rec in candidates
                    if str(rec.get("kind") or "") == parent_kind
                    and str(rec.get("entity_id") or "") == str(item.prematch_entity_id or "")
                ),
                "",
            )
            item.prematch_label = parent_label or str(best.get("label") or "").strip() or None
        if selected_kind == "subunternehmerkontakt" and item.prematch_entity_id:
            reasons["identity_parent_entity_id"] = str(item.prematch_entity_id)
    else:
        item.entity_kind = str(best.get("kind") or "unknown")
        item.prematch_entity_id = str(best.get("entity_id") or "").strip() or None
        item.prematch_label = str(best.get("label") or "").strip() or None
        if selected_kind == "subunternehmer" and item.prematch_entity_id:
            reasons["prematch_contact_id"] = str(item.prematch_entity_id)
            reasons["prematch_contact_label"] = str(item.prematch_label or "").strip() or None
            reasons["prematch_contact_inherited_from_entity"] = True
    item.prematch_confidence = score
    item.prematch_reason = reason_override or str(best.get("reason") or "identity_resolved")
    item.matching_status = "matched" if item.prematch_entity_id else "needs_review"
    item.matching_score = score if item.prematch_entity_id else None
    item.matching_quality = quality_from_score(item.matching_score)
    reasons["identity_source"] = str(best.get("source") or "unknown")
    reasons["identity_conflict"] = False
    reasons["identity_selected_kind"] = selected_kind
    item.matching_reasons = reasons
    return {
        "state": "resolved",
        "identity_kind": item.entity_kind,
        "confidence": score,
        "reason": item.prematch_reason,
    }


def resolve_staged_item_identity_for_commit(
    item: MailStageItem,
    *,
    attachment_names: list[str] | None = None,
) -> bool:
    """Resolve unknown/conflict identity from cached candidates using doc-type context."""
    kind = str(item.entity_kind or "").strip()
    if kind and kind != "unknown" and item.prematch_entity_id:
        return False
    reasons = dict(item.matching_reasons or {})
    cached = list(reasons.get("identity_candidates") or [])
    if not cached:
        return False
    classification = effective_doc_type_code(item.classification_type)
    picked = _resolve_classification_identity_conflict(
        cached,
        classification_hint=classification or None,
        subject=item.subject,
        attachment_names=list(attachment_names or []),
    )
    if picked is None:
        picked, has_conflict = choose_identity_candidate(
            cached,
            subject=item.subject,
            attachment_names=list(attachment_names or []),
            classification_hint=classification or None,
        )
        if has_conflict or picked is None:
            return False
    result = _apply_identity_pick_to_stage_item(
        item,
        picked,
        cached,
        reasons=reasons,
        reason_override="identity_commit_resolve",
    )
    return result.get("state") == "resolved"


def retry_identity_after_classification(
    item: MailStageItem,
    *,
    classification: str,
    attachment_names: list[str] | None = None,
) -> bool:
    """Re-run identity pick once document type is known (fixes pre-classification conflicts)."""
    kind = str(item.entity_kind or "").strip()
    if kind and kind != "unknown" and item.prematch_entity_id:
        return False
    reasons = dict(item.matching_reasons or {})
    if not reasons.get("identity_conflict") and kind not in {"", "unknown"}:
        return False
    cached = list(reasons.get("identity_candidates") or [])
    if not cached:
        return False
    previous_classification = item.classification_type
    item.classification_type = classification
    resolved = resolve_staged_item_identity_for_commit(item, attachment_names=list(attachment_names or []))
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
    classification_hint = effective_doc_type_code(getattr(item, "classification_type", None))
    best, has_conflict = choose_identity_candidate(
        candidates,
        subject=subject,
        attachment_names=attachment_names,
        invoice_entity_kind_hint=invoice_entity_kind_hint,
        classification_hint=classification_hint or None,
    )
    reasons = dict(item.matching_reasons or {})
    reasons["identity_candidates"] = [
        {
            "kind": str(c.get("kind") or ""),
            "entity_id": str(c.get("entity_id") or ""),
            "label": str(c.get("label") or ""),
            "score": float(c.get("score") or 0.0),
            "source": str(c.get("source") or ""),
            "parent_entity_id": str(c.get("parent_entity_id") or "") or None,
            "parent_entity_kind": str(c.get("parent_entity_kind") or "") or None,
        }
        for c in candidates[:8]
    ]
    reasons["counterparty_emails"] = resolve_counterparty_emails(
        sender_email=sender_email,
        recipient_hints=recipient_hints,
        mailbox=mailbox or getattr(item, "mailbox", None),
        direction=resolved_direction,
    )
    reasons["mail_direction"] = resolved_direction
    reasons["recipient_addresses"] = [
        str(h or "").strip().lower() for h in (recipient_hints or []) if str(h or "").strip()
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
        return _apply_identity_pick_to_stage_item(
            item,
            best,
            candidates,
            reasons=reasons,
        )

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
    document_text: str | None = None,
    db: Session | None = None,
) -> tuple[str | None, list[str]]:
    blob = " ".join(
        [subject or "", body_preview or "", document_text or "", " ".join(attachment_names or [])]
    ).lower()
    mail_blob = " ".join([subject or "", body_preview or "", " ".join(attachment_names or [])]).lower()
    invoice_priority_terms = ("rechnung", "invoice", "faktura", "faktura nr", "fv/", "fv ")
    invoice_mail_hits = [term for term in invoice_priority_terms if term in mail_blob]
    correction_terms = ("rechnungskorrektur", "korrekturrechnung", "gutschrift", "credit note")
    correction_hits = [term for term in correction_terms if term in blob]

    buzzword_code: str | None = None
    buzzword_hits: list[str] = []
    doc_blob = " ".join(x for x in [document_text or "", body_preview or ""] if x).strip()
    if db is not None and doc_blob:
        buzzword_code, buzzword_hits = match_doc_type_from_buzzwords(db, doc_blob)
        if buzzword_code:
            validated, _reasons = validate_classification_candidate(
                buzzword_code,
                text=doc_blob,
                matched_terms=buzzword_hits,
            )
            if validated:
                if invoice_mail_hits and validated in {"tax_certificate", "other_proof"}:
                    return "subcontractor_invoice", invoice_mail_hits
                return validated, buzzword_hits

    term_catalog: list[tuple[str, tuple[str, ...]]] = [
        ("a1", ("formular a1", "a1-bescheinigung", "a1 bescheinigung", "a1-formular", "formularz a1", "zaświadczenie a1", "zaswiadczenie a1", "certificate a1")),
        ("first_aid_certificate", ("ersthelfer", "first aid", "pierwsza pomoc", "pierwszej pomocy")),
        ("trade_registration", ("gewerbeanmeldung", "dzialalnosc gospodarcza", "trade registration")),
        (
            "tax_certificate",
            (
                "steuerbescheinigung",
                "steuerbescheid",
                "steuerschuldnerschaft",
                "freistellungsbescheinigung",
                "bescheinigung in steuersachen",
                "ust-id",
                "steuer-id",
                "finanzamt",
                "urzad skarbowy",
                "§13b",
                "§ 13b",
            ),
        ),
        ("insurance", ("versicherung", "insurance", "oc polisa", "polisa", "versicherungsbestätigung", "haftpflicht")),
        ("forklift_license", ("staplerschein", "forklift", "wozek widlowy", "gabelstapler")),
        ("lift_platform_license", ("hubarbeitsbühne", "hubarbeitsbuehne", "hebebühne", "hebebuehne", "arbeitsbühne", "arbeitsbuehne", "lift platform", "podest ruchomy")),
        ("welder_pass", ("schweisserpass", "schweißerpass", "schweisser", "schweißer", "spawacz", "welding certificate")),
        ("contract", ("vertrag", "verträge", "contract", "rahmenvertrag", "umowa")),
        ("customer_timesheet", ("customer timesheet", "timesheet customer", "kundenzeiten")),
        ("subcontractor_timesheet", ("stundenzettel", "timesheet", "godziny")),
        ("subcontractor_invoice", ("rechnung", "invoice", "faktura", "faktura nr", "fv/", "fv ", "rechnungskorrektur", "korrekturrechnung", "gutschrift", "credit note")),
        ("purchase_order", ("bestellung", "purchase order", "po-", "auftrag", "order number")),
        ("bank_statement", ("kontoauszug", "bank statement", "kontoumsätze", "kontoumsaetze")),
        ("order_attachment", ("anhang bestellung", "attachment order", "bestellung anhang")),
        ("contract_attachment", ("anhang vertrag", "attachment contract", "vertrag anhang")),
        ("construction_plan", ("baustellenplan", "bauplan", "construction plan")),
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
    validation_blob = doc_blob or blob
    if best_code and validation_blob:
        validated, _reasons = validate_classification_candidate(
            best_code,
            text=validation_blob,
            matched_terms=best_hits,
        )
        best_code = validated
    if invoice_mail_hits and best_code in {"tax_certificate", "other_proof"}:
        return "subcontractor_invoice", invoice_mail_hits + correction_hits
    if correction_hits and not best_code:
        return "subcontractor_invoice", correction_hits
    if correction_hits and best_code == "subcontractor_invoice":
        best_hits = list(dict.fromkeys(best_hits + correction_hits))
    return best_code, best_hits


def _classify_message_fallback(
    subject: str | None,
    sender: str | None,
    attachment_names: list[str],
    *,
    document_text: str | None = None,
) -> str:
    hay = " ".join([subject or "", sender or "", document_text or "", " ".join(attachment_names)]).lower()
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
    if any(
        k in hay
        for k in (
            "formular a1",
            "a1-bescheinigung",
            "a1 bescheinigung",
            "formularz a1",
            "zaświadczenie a1",
            "zaswiadczenie a1",
            "certificate a1",
        )
    ) or re.search(r"\ba1\b", hay):
        candidate = "a1"
        validated, _ = validate_classification_candidate(candidate, text=hay)
        if validated:
            return validated
    if any(k in hay for k in ("ersthelfer", "first aid", "pierwsza pomoc", "pierwszej pomocy")):
        return "first_aid_certificate"
    if any(k in hay for k in ("gewerbeanmeldung", "dzialalnosc gospodarcza", "trade registration")):
        return "trade_registration"
    if any(k in hay for k in ("rechnung", "invoice", "faktura", "fv/", "fv ")):
        if any(k in hay for k in ("subunternehmer", "su")):
            return "subcontractor_invoice"
        if is_polish_sender or any(k in hay for k in ("faktura", "sprzedawca", "nabywca", "nip", "rachunek")):
            return "subcontractor_invoice"
        return "supplier_invoice"
    if any(
        k in hay
        for k in (
            "steuerbescheinigung",
            "steuerbescheid",
            "steuerschuldnerschaft",
            "freistellungsbescheinigung",
            "bescheinigung in steuersachen",
            "umsatzsteuer-identifikationsnummer",
            "ust-id",
            "steuer-id",
            "identifikationsnummer aktiviert",
            "finanzamt",
            "urzad skarbowy",
            "§13b",
            "§ 13b",
        )
    ):
        return "tax_certificate"
    if any(k in hay for k in ("versicherung", "insurance", "oc polisa", "polisa")):
        return "insurance"
    if any(k in hay for k in ("staplerschein", "forklift", "wozek widlowy")):
        return "forklift_license"
    if any(k in hay for k in ("hubarbeitsbühne", "hubarbeitsbuehne", "hebebühne", "hebebuehne", "arbeitsbühne", "arbeitsbuehne", "lift platform", "podest ruchomy")):
        return "lift_platform_license"
    if any(k in hay for k in ("schweisserpass", "schweißerpass", "schweisser", "schweißer", "spawacz", "welding certificate")):
        return "welder_pass"
    if any(k in hay for k in ("vertrag", "verträge", "contract", "rahmenvertrag")):
        return "contract"
    if any(k in hay for k in ("stundenzettel", "timesheet", "hours", "godziny")):
        if any(k in hay for k in ("kunde", "customer")):
            return "customer_timesheet"
        return "subcontractor_timesheet"
    if any(k in hay for k in ("kontoauszug", "kontoumsätze", "kontoumsaetze", "bank statement")):
        return "bank_statement"
    if any(k in hay for k in ("bestellung", "purchase order", "po-", "auftrag")):
        return "purchase_order"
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
        code = _classify_message_fallback(subject, sender, attachment_names, document_text=document_text)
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
) -> bool:
    if looks_like_invoice_mail(subject=subject, body_preview=body_preview):
        return False
    sender_domain = extract_email_domain(str(sender_email or "").strip().lower()) or ""
    content_blob = " ".join([subject or "", body_preview or ""]).lower()
    if not content_blob.strip():
        return False

    if sender_domain and re.search(r"(?:^|[.@])newsletter\.", sender_domain, flags=re.I):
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
                locked_entity_kind = str(top.get("kind") or "").strip() or None
                if locked_entity_kind.endswith("kontakt"):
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
    if "emailcustomers" in allowed_codes:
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


def _detect_multi_su_scheine_attachments(attachment_names: list[str]) -> bool:
    if len(attachment_names or []) < 2:
        return False
    distinct: set[str] = set()
    for name in attachment_names or []:
        code, _ = _match_document_type_terms(
            subject=None,
            body_preview=None,
            attachment_names=[name],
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
    if locked_entity_kind == "subunternehmer" and _detect_multi_su_scheine_attachments(attachment_names):
        return "su_scheine", "multi_scheine_attachments"

    term_code, term_hits = _match_document_type_terms(
        subject=subject,
        body_preview=body_preview,
        attachment_names=attachment_names,
    )
    if term_code and term_code not in {"other", "other_proof"}:
        if term_code in SU_SCHEINE_CLASSIFICATION_CODES and locked_entity_kind == "subunternehmer" and len(attachment_names) >= 2:
            return "su_scheine", f"term_match_su_bundle:{','.join(term_hits[:3])}"
        if term_code == "subcontractor_invoice" and locked_entity_kind == "lieferant":
            return "supplier_invoice", f"term_match_identity_override:{','.join(term_hits[:3])}"
        if term_code == "subcontractor_invoice" and locked_entity_kind == "subunternehmer":
            return "subcontractor_invoice", f"term_match_identity_lock:{','.join(term_hits[:3])}"
        return term_code, f"term_match:{','.join(term_hits[:3])}"

    invoice_terms = any(
        k in (f"{subject or ''} {' '.join(attachment_names)}").lower()
        for k in ("rechnung", "invoice", "faktura", "fv/", "fv ", "faktura nr")
    )
    if invoice_terms and locked_entity_kind == "subunternehmer":
        return "subcontractor_invoice", "identity_locked:subunternehmer"
    if invoice_terms and locked_entity_kind == "lieferant":
        return "supplier_invoice", "identity_locked:lieferant"
    if invoice_terms:
        return "subcontractor_invoice", "mail_level_invoice_lock:subject_or_attachment"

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


def resolve_message_classification_with_shadow(
    db: Session,
    *,
    subject: str | None,
    sender_email: str | None,
    sender_name: str | None,
    body_preview: str | None,
    attachment_names: list[str],
    locked_entity_kind: str | None = None,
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
    if classification in {"customer_timesheet", "purchase_order"}:
        return "kunde"
    if classification == "bank_statement":
        return "mandant"
    if classification == "contract":
        return "kunde"
    return "unknown"


_INVOICE_TIMESHEET_CLASSIFICATIONS = INVOICE_CLASSIFICATIONS | {"subcontractor_timesheet"}


def apply_classification_entity_lock(
    item: MailStageItem,
    classification: str,
    *,
    identity_state: str | None,
) -> None:
    reasons = dict(item.matching_reasons or {})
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
    if locked_kind == "unknown":
        return
    if identity_state == "resolved" and classification in INVOICE_CLASSIFICATIONS:
        if locked_kind == "subunternehmer" and item.entity_kind in {"lieferant", "lieferantenkontakt", "unknown"}:
            item.entity_kind = locked_kind
            item.prematch_entity_id = None
            item.prematch_label = None
            item.prematch_confidence = None
            item.prematch_reason = "classification_entity_lock_override"
        elif locked_kind == "lieferant" and item.entity_kind in {"subunternehmer", "subunternehmerkontakt", "unknown"}:
            item.entity_kind = locked_kind
            item.prematch_entity_id = None
            item.prematch_label = None
            item.prematch_confidence = None
            item.prematch_reason = "classification_entity_lock_override"
        return


def remap_contact_prematch_for_classification(item: MailStageItem, classification: str) -> None:
    if item.entity_kind == "subunternehmerkontakt" and classification in {"subcontractor_invoice", "subcontractor_timesheet"}:
        reasons = dict(item.matching_reasons or {})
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


def recompute_item_matching(db: Session, item: MailStageItem) -> None:
    from app.services.email_stage import _has_manual_override, _refresh_attachment_classification_from_signals, list_stage_attachments

    ensure_item_matching_context(db, item, persist=True)
    if _has_manual_override(item):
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
                mail_invoice_locked = bool(dict(item.matching_reasons or {}).get("mail_level_invoice_lock"))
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
        recipient_hints=recipient_hints,
        mailbox=item.mailbox,
        direction=mail_direction,
        has_attachments=bool(attachments),
        invoice_entity_kind_hint=invoice_entity_kind_hint,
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

    classification_code = effective_doc_type_code(item.classification_type) or str(item.classification_type or "").strip()
    if identity_result.get("state") == "conflict" and classification_code:
        if retry_identity_after_classification(
            item,
            classification=classification_code,
            attachment_names=[str(a.attachment_name or "") for a in attachments],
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
    merged_reasons = dict(item.matching_reasons or {})
    merged_reasons.update(
        {
        "priority_order": ["document_hash", "ocr_doc_classification", "finalize_contract", "entity_signal"],
        "priority_hits": priority_hits,
        "hash_match_count": hash_matches,
        "finalize_contract_hits": finalize_complete_hits,
        "learning_drift_hits": learning_drift_hits,
        "reasons": reasons,
        "recipient_addresses": recipient_hints,
        "counterparty_emails": list(match_ctx.get("counterparty_emails") or []),
        "mail_direction": mail_direction,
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
    if batch_forward:
        merged_reasons["batch_invoice_forward"] = True
        merged_reasons["batch_invoice_forward_reasons"] = batch_reasons
        reasons.append("batch_invoice_forward")
        priority_hits.append("batch_invoice_forward")
        # Never wipe a resolved DB identity — batch-forward is informational only.
    if class_conflict_detail:
        merged_reasons["attachment_class_distribution"] = class_conflict_detail
    item.matching_reasons = merged_reasons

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


_CONTACT_INHERIT_ENTITY_KINDS = frozenset({"subunternehmer"})


def _resolve_prematch_contact(
    *,
    entity_kind: str,
    prematch_entity_id: Any,
    prematch_entity_label: str | None,
    reasons: dict[str, Any],
) -> tuple[str | None, str | None, bool]:
    contact_id = reasons.get("prematch_contact_id") or reasons.get("mandant_contact_id")
    contact_label = reasons.get("prematch_contact_label")
    inherited = bool(reasons.get("prematch_contact_inherited_from_entity"))
    if contact_id:
        return str(contact_id), contact_label, inherited
    if (
        entity_kind in _CONTACT_INHERIT_ENTITY_KINDS
        and str(prematch_entity_id or "").strip()
    ):
        return (
            str(prematch_entity_id),
            prematch_entity_label,
            True,
        )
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

    entity_kind = str(getattr(item, "entity_kind", "") or "")
    prematch_entity_id = getattr(item, "prematch_entity_id", None)
    reasons = dict(getattr(item, "matching_reasons", None) or {})
    prematch_contact_id, prematch_contact_label, contact_inherited = _resolve_prematch_contact(
        entity_kind=entity_kind,
        prematch_entity_id=prematch_entity_id,
        prematch_entity_label=getattr(item, "prematch_label", None),
        reasons=reasons,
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
    contact_status = "match" if contact_ok else "pending"

    field_status = {
        "entity_kind": "match" if entity_ok else "no_match",
        "prematch_entity_id": "match" if prematch_entity_ok else "no_match",
        "prematch_contact_id": contact_status,
        "mail_classification": "match" if mail_class_ok else ("pending" if not classification else "no_match"),
    }
    if reasons.get("contact_create_suggested") and not contact_ok:
        field_status["prematch_contact_id"] = "no_match"
    if reasons.get("identity_conflict"):
        field_status["entity_kind"] = "no_match"
        field_status["prematch_entity_id"] = "no_match"

    match_gaps: list[str] = []
    if not entity_ok:
        match_gaps.append("entity_kind_missing")
    if not prematch_entity_ok:
        match_gaps.append("prematch_entity_missing")
    if reasons.get("contact_create_suggested"):
        match_gaps.append("contact_create_suggested")
    if reasons.get("identity_conflict"):
        match_gaps.append("identity_conflict")
    if reasons.get("batch_invoice_forward"):
        match_gaps.append("batch_invoice_forward")
    if not mail_class_ok and classification:
        match_gaps.append("mail_classification_invalid")
    elif not classification:
        match_gaps.append("mail_classification_missing")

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
        "contact_create_suggested": bool(reasons.get("contact_create_suggested")),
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
