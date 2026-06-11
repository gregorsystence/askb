"""Unified attachment classification after text gate (Phase B)."""
from __future__ import annotations

import re
from typing import Any

from sqlalchemy.orm import Session

from app.services.doc_type_registry import is_subscheine_code, normalize_doc_type_code, resolve_matcher_code
from app.services.matchers.bool_additional_documents_files import _is_construction_plan, _extract_plan_meta
from app.services.matchers.classification_validate import validate_classification_candidate
from app.services.matchers.doc_type_buzzwords import (
    build_classification_text_blob,
    match_doc_type_from_buzzwords,
)
from app.services.matchers.email_bool import classify_mail_heuristic_with_shadow
from app.services.matchers.route import evaluate_for_doctype
from app.services.matchers.types import Decision, InputContext


def _decision_to_doc_type(decision: Decision, fallback: str | None) -> str | None:
    cert_type = decision.accepted_fields.get("cert_type")
    if cert_type:
        return normalize_doc_type_code(str(cert_type))
    routed = normalize_doc_type_code(decision.doc_type_code or "")
    if routed and routed not in {"other", "other_proof", "subschein"}:
        return routed
    return normalize_doc_type_code(fallback or "") or None


def classify_attachment_after_text(
    *,
    db: Session | None,
    subject: str | None,
    sender: str | None,
    body_hint: str | None,
    attachment_name: str | None,
    text_original: str | None,
    text_german: str | None,
) -> dict[str, Any]:
    """Classify attachment using evaluate_for_doctype once document text is available."""
    text = (text_german or text_original or "").strip()
    name = (attachment_name or "").strip()
    document_blob = " ".join(x for x in [text_original or "", text_german or ""] if x).strip()[:8000]
    classification_body = " ".join(x for x in [body_hint, document_blob] if x).strip() or None
    # Attachment doc-type: document text (+ translation) and filename only — not mail subject.
    attachment_classification_blob = build_classification_text_blob(
        document_text=document_blob or None,
        attachment_names=[name] if name else [],
    )
    mail_classification_blob = build_classification_text_blob(
        subject=subject,
        body_preview=body_hint,
        document_text=document_blob or None,
        attachment_names=[name] if name else [],
    )

    invoice_attachment_name = bool(re.search(r"anhang.*rg[-_]?nr|anhang_rg", name, re.IGNORECASE))
    invoice_attachment_text = bool(re.search(r"anhang\s+zur\s+rechnung", document_blob, re.IGNORECASE))
    if invoice_attachment_name or invoice_attachment_text:
        return {
            "classification_hint": "invoice_attachment",
            "classification_source": "filename_or_text_invoice_attachment",
            "matcher_decision": None,
            "buzzword_hits": ["invoice_attachment"],
            "validation_reasons": [],
        }

    # Construction-plan pre-check: bypass subject-driven mail heuristic (e.g. "AW: Bestellung")
    # that would otherwise override the plan classification with purchase_order.
    _plan_text_lower = (text_german or text_original or "").lower()
    _plan_fname_lower = name.lower()
    if _is_construction_plan(_plan_text_lower, _plan_fname_lower):
        _plan_meta = _extract_plan_meta(text_german or text_original or "")
        _plan_decision = Decision(doc_type_code="construction_plan")
        _plan_decision.accepted_fields["document_type_code"] = "construction_plan"
        if _plan_meta:
            _plan_decision.accepted_fields["document_meta_manual"] = _plan_meta
        return {
            "classification_hint": "construction_plan",
            "classification_source": "content_precheck_construction_plan",
            "matcher_decision": _plan_decision,
            "buzzword_hits": ["construction_plan_content_gate"],
            "validation_reasons": [],
        }

    if db is not None:
        mail_heuristic = classify_mail_heuristic_with_shadow(
            db,
            subject=subject,
            sender=sender,
            body_preview=classification_body,
            attachment_names=[name] if name else [],
            document_text=document_blob or None,
        )
    else:
        from app.services.matchers.email_bool import classify_mail_heuristic

        mail_heuristic = classify_mail_heuristic(
            subject,
            sender,
            classification_body,
            [name] if name else [],
            document_text=document_blob or None,
            db=db,
        )

    buzzword_code, buzzword_hits = match_doc_type_from_buzzwords(db, attachment_classification_blob)

    if not text:
        if buzzword_code:
            validated, validation_reasons = validate_classification_candidate(
                buzzword_code,
                text=attachment_classification_blob,
                matched_terms=buzzword_hits or None,
                db=db,
            )
            if validated:
                return {
                    "classification_hint": validated,
                    "classification_source": "buzzword_db+mail_context",
                    "matcher_decision": None,
                    "buzzword_hits": buzzword_hits,
                    "validation_reasons": validation_reasons,
                    "classification_hint_heuristic": mail_heuristic,
                }
        return {
            "classification_hint": buzzword_code or mail_heuristic,
            "classification_source": "buzzword_db+mail_heuristic_no_text" if buzzword_code else "mail_heuristic_no_text",
            "matcher_decision": None,
            "buzzword_hits": buzzword_hits,
            "validation_reasons": [],
            "classification_hint_heuristic": mail_heuristic,
        }

    initial_code = buzzword_code or mail_heuristic
    initial_code, validation_reasons = validate_classification_candidate(
        initial_code,
        text=attachment_classification_blob,
        matched_terms=buzzword_hits or None,
        db=db,
    )
    if not initial_code:
        initial_code = mail_heuristic

    route_code = resolve_matcher_code(initial_code) or initial_code
    if is_subscheine_code(initial_code) and route_code not in {
        "a1_certificate",
        "stapler_certificate",
        "lift_certificate",
        "welder_certificate",
        "insurance_certificate",
        "tax_certificate",
        "first_aid_certificate",
    }:
        route_code = "other_proof"

    decision = evaluate_for_doctype(
        InputContext(
            doc_type_code=route_code,
            text_original=text_original or text,
            text_german=text_german or None,
            attachment_filename=name or None,
            sender_email=sender,
        ),
        db=db,
    )
    final_code = _decision_to_doc_type(decision, initial_code) or initial_code or mail_heuristic
    final_code, counter_reasons = validate_classification_candidate(
        final_code,
        text=attachment_classification_blob,
        matched_terms=buzzword_hits or None,
        db=db,
    )
    validation_reasons.extend(counter_reasons)
    if not final_code:
        final_code = mail_heuristic

    source = "evaluate_for_doctype"
    if buzzword_code and final_code == buzzword_code:
        source = "buzzword_db+evaluate_for_doctype"
    elif final_code == mail_heuristic:
        source = "mail_heuristic_fallback"

    return {
        "classification_hint": final_code,
        "classification_source": source,
        "matcher_decision": decision,
        "buzzword_hits": buzzword_hits,
        "validation_reasons": validation_reasons,
        "classification_hint_heuristic": mail_heuristic,
    }


__all__ = ["classify_attachment_after_text"]
