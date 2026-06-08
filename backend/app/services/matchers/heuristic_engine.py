"""Unified heuristic engine: linear classification + field prefill orchestration."""
from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from typing import Any, Literal

from sqlalchemy.orm import Session

from app.services.doc_type_registry import is_subscheine_code, normalize_doc_type_code
from app.services.matchers.classify_attachment import classify_attachment_after_text
from app.services.matchers.types import Decision, InputContext

# Runtime metrics (Phase 6)
_llm_doc_type_invocations = 0
_llm_field_invocations = 0

LLM_CLASSIFY_CONFIDENCE_GATE = 0.75

INVOICE_DOC_TYPES = frozenset(
    {
        "supplier_invoice",
        "subcontractor_invoice",
        "invoice",
        "rechnung",
        "faktura",
    }
)

INVOICE_AUTO_FIELDS = frozenset(
    {
        "invoice_nr",
        "invoice_date",
        "tax_id",
        "value_net_euro",
        "value_vat_euro",
        "value_vat_percent",
        "value_gross_euro",
        "tax_exchange",
    }
)

DOCUMENT_AUTO_FIELDS = frozenset(
    {
        "document_number",
        "issuer_name",
        "issue_date",
        "valid_from",
        "valid_until",
        "notes",
    }
)

PARTY_FIELD_NAMES = frozenset(
    {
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
        "recipient_plz",
        "recipient_city",
        "recipient_country",
    }
)


def llm_invocation_stats() -> dict[str, int]:
    return {
        "llm_doc_type": _llm_doc_type_invocations,
        "llm_field": _llm_field_invocations,
    }


def reset_llm_invocation_stats() -> None:
    global _llm_doc_type_invocations, _llm_field_invocations
    _llm_doc_type_invocations = 0
    _llm_field_invocations = 0


def _record_llm_doc_type() -> None:
    global _llm_doc_type_invocations
    _llm_doc_type_invocations += 1


def _record_llm_field() -> None:
    global _llm_field_invocations
    _llm_field_invocations += 1


def _heuristic_confidence(classify_meta: dict[str, Any]) -> float:
    source = str(classify_meta.get("classification_source") or "")
    if "buzzword" in source:
        return 0.95
    if source == "evaluate_for_doctype":
        return 0.88
    if "invoice_attachment" in source:
        return 1.0
    hint = str(classify_meta.get("classification_hint") or "")
    if hint and hint not in {"other", "other_proof", ""}:
        return 0.82
    return 0.35


def _needs_llm_classify(*, heuristic_code: str, confidence: float) -> bool:
    code = normalize_doc_type_code(heuristic_code or "")
    if not code or code in {"other", "other_proof"}:
        return True
    return confidence < LLM_CLASSIFY_CONFIDENCE_GATE


def strip_party_from_extraction(payload: dict[str, Any] | None) -> dict[str, Any]:
    data = dict(payload or {})
    fields = dict(data.get("fields") or {})
    for key in list(fields.keys()):
        if key in PARTY_FIELD_NAMES:
            fields.pop(key, None)
    data["fields"] = fields
    return data


@dataclass(slots=True)
class ClassificationDecision:
    doc_type_code: str
    source: str
    confidence: float
    locked: bool
    validation_flags: list[str] = field(default_factory=list)
    validation_reasons: list[str] = field(default_factory=list)
    buzzword_hits: list[str] = field(default_factory=list)
    heuristic_code: str | None = None
    llm_proposal: str | None = None
    llm_confidence: float = 0.0
    arbitration_reason: str | None = None
    matcher_decision: Decision | None = None
    language_detected: str | None = None
    language_label: str | None = None


@dataclass(slots=True)
class PrefillResult:
    document_type_code: str
    prefill: dict[str, Any]
    field_meta: dict[str, dict[str, Any]]
    required_missing: list[str]
    validation_flags: list[str]
    classification_source: str
    cache_hit: bool = False
    fillable_count: int = 0
    fillable_total: int = 0


class ClassificationPipeline:
    """Linear classification: buzzwords → validate → bool → LLM fallback → arbitrate."""

    def run(
        self,
        *,
        db: Session | None,
        subject: str | None,
        sender: str | None,
        body_hint: str | None,
        attachment_name: str | None,
        text_original: str | None,
        text_german: str | None,
        entity_kind: str | None = None,
        mail_direction: str | None = None,
        mail_classification: str | None = None,
        llm_proposal: str | None = None,
        llm_confidence: float = 0.0,
        llm_alternatives: list[str] | None = None,
        llm_language: str | None = None,
        llm_language_label: str | None = None,
        skip_llm: bool = False,
    ) -> ClassificationDecision:
        from app.services.matchers.email_bool import arbitrate_attachment_classification

        text = (text_german or text_original or "").strip()
        document_blob = " ".join(x for x in [text_original or "", text] if x).strip()[:8000]
        classification_body = " ".join(x for x in [body_hint, document_blob] if x).strip() or None

        classify_meta = classify_attachment_after_text(
            db=db,
            subject=subject,
            sender=sender,
            body_hint=classification_body,
            attachment_name=attachment_name,
            text_original=text_original,
            text_german=text_german,
        )
        heuristic_code = str(classify_meta.get("classification_hint") or "other")
        confidence = _heuristic_confidence(classify_meta)
        validation_reasons = list(classify_meta.get("validation_reasons") or [])
        flags: list[str] = []

        llm_code = str(llm_proposal or "").strip()
        llm_conf = float(llm_confidence or 0.0)

        if not skip_llm and _needs_llm_classify(heuristic_code=heuristic_code, confidence=confidence):
            if not llm_code:
                flags.append("llm_classify_deferred_to_caller")
            else:
                _record_llm_doc_type()

        final_code, arbitration_reason, arbitration_flags = arbitrate_attachment_classification(
            subject=subject,
            sender=sender,
            attachment_names=[attachment_name] if attachment_name else [],
            document_text=document_blob or None,
            heuristic_code=heuristic_code,
            llm_code=llm_code if llm_code else None,
            llm_confidence=llm_conf,
            llm_alternatives=list(llm_alternatives or []),
            mail_direction=mail_direction,
            mail_classification=mail_classification,
            entity_kind=entity_kind,
        )
        flags.extend(arbitration_flags or [])

        if str(classify_meta.get("classification_hint") or "").strip() == "invoice_attachment":
            final_code = "invoice_attachment"
            arbitration_reason = "invoice_attachment_filename_or_text_locked"
            flags.append("invoice_attachment_locked")

        # Doc-type gate: validate the winning code against document_types.allowed_entity_kinds for
        # the matched entity. Remaps within the timesheet family (e.g. a customer-sent
        # Stundennachweis -> customer_timesheet) instead of leaving an unauthorized subtype.
        if db is not None and entity_kind and final_code != "invoice_attachment":
            from app.services.matchers.classification_validate import apply_allowed_entity_kind_gate

            gated_code, gate_reasons = apply_allowed_entity_kind_gate(
                db,
                final_code,
                entity_kind,
                document_text=str(text_original or ""),
            )
            if gate_reasons:
                flags.extend(gate_reasons)
            if gated_code:
                final_code = gated_code

        locked = str(final_code) == str(heuristic_code) and confidence >= LLM_CLASSIFY_CONFIDENCE_GATE
        if final_code in INVOICE_DOC_TYPES and heuristic_code in INVOICE_DOC_TYPES:
            locked = True

        matcher_decision = classify_meta.get("matcher_decision")
        source = "heuristic_primary" if final_code == heuristic_code else "llm_or_signal_arbitration"
        if str(classify_meta.get("classification_source") or "").startswith("buzzword"):
            source = str(classify_meta.get("classification_source") or source)

        return ClassificationDecision(
            doc_type_code=normalize_doc_type_code(final_code) or "other",
            source=source,
            confidence=max(confidence, llm_conf) if final_code == llm_code else confidence,
            locked=locked,
            validation_flags=flags,
            validation_reasons=validation_reasons,
            buzzword_hits=list(classify_meta.get("buzzword_hits") or []),
            heuristic_code=heuristic_code,
            llm_proposal=llm_code or None,
            llm_confidence=llm_conf,
            arbitration_reason=arbitration_reason,
            matcher_decision=matcher_decision if isinstance(matcher_decision, Decision) else None,
            language_detected=llm_language,
            language_label=llm_language_label,
        )


class FieldEngine:
    """Per-doc-type field extraction orchestration."""

    @staticmethod
    def auto_fields_for_doc_type(doc_type_code: str) -> frozenset[str]:
        code = normalize_doc_type_code(doc_type_code or "")
        if code in INVOICE_DOC_TYPES or code == "invoice_attachment":
            return INVOICE_AUTO_FIELDS
        if is_subscheine_code(code) or code in {"other_proof", "tax_certificate"}:
            return DOCUMENT_AUTO_FIELDS
        return DOCUMENT_AUTO_FIELDS

    @staticmethod
    def validate_decision(decision: Decision, *, doc_type_code: str) -> tuple[Decision, list[str]]:
        flags: list[str] = []
        code = normalize_doc_type_code(doc_type_code or decision.doc_type_code or "")
        accepted = dict(decision.accepted_fields or {})
        if code in INVOICE_DOC_TYPES:
            for party_key in PARTY_FIELD_NAMES:
                if party_key in accepted and party_key not in INVOICE_AUTO_FIELDS:
                    flags.append(f"party_field_in_bool_rejected:{party_key}")
                    accepted.pop(party_key, None)
        out = Decision(
            doc_type_code=decision.doc_type_code,
            accepted_fields=accepted,
            rejected_fields=dict(decision.rejected_fields or {}),
            rejection_reasons=dict(decision.rejection_reasons or {}),
            blocking_reasons=list(decision.blocking_reasons or []),
            validation_flags=list(decision.validation_flags or []) + flags,
            required_missing=list(decision.required_missing or []),
            nodes=list(decision.nodes or []),
            llm_used=decision.llm_used,
            llm_revalidated=decision.llm_revalidated,
        )
        return out, flags

    @staticmethod
    def filter_llm_fields(payload: dict[str, Any] | None, *, doc_type_code: str) -> dict[str, Any]:
        allowed = FieldEngine.auto_fields_for_doc_type(doc_type_code)
        data = dict(payload or {})
        fields = dict(data.get("fields") or {})
        filtered = {k: v for k, v in fields.items() if k in allowed}
        data["fields"] = filtered
        if filtered:
            _record_llm_field()
        return data


def _text_fingerprint(text: str | None) -> str:
    blob = str(text or "").strip()
    if not blob:
        return ""
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


class HeuristicEngine:
    """Top-level engine entry points for mail-stage and reclassify."""

    def __init__(self) -> None:
        self.classification = ClassificationPipeline()

    def run_attachment_classification(
        self,
        *,
        db: Session | None,
        subject: str | None,
        sender: str | None,
        body_hint: str | None,
        attachment_name: str | None,
        text_original: str | None,
        text_german: str | None,
        entity_kind: str | None = None,
        mail_direction: str | None = None,
        mail_classification: str | None = None,
        invoke_llm_classify: bool = True,
        allowed_codes: list[str] | None = None,
        sender_name: str | None = None,
        subject_hint: str | None = None,
    ) -> tuple[ClassificationDecision, dict[str, Any] | None]:
        """Returns classification decision and optional LLM type_detect payload."""
        classify_meta_preview = classify_attachment_after_text(
            db=db,
            subject=subject or subject_hint,
            sender=sender,
            body_hint=body_hint,
            attachment_name=attachment_name,
            text_original=text_original,
            text_german=text_german,
        )
        heuristic_code = str(classify_meta_preview.get("classification_hint") or "other")
        confidence = _heuristic_confidence(classify_meta_preview)

        type_detect: dict[str, Any] | None = None
        llm_code = ""
        llm_conf = 0.0
        llm_alts: list[str] = []
        llm_lang = None
        llm_lang_label = None

        if invoke_llm_classify and _needs_llm_classify(heuristic_code=heuristic_code, confidence=confidence):
            from app.services.text_extraction import detect_document_type_with_llm

            text = (text_german or text_original or "").strip()
            type_detect = detect_document_type_with_llm(
                text=text,
                filename=attachment_name,
                sender_email=sender,
                sender_name=sender_name,
                subject_hint=subject or subject_hint,
                body_hint=body_hint,
                allowed_codes=allowed_codes,
            )
            _record_llm_doc_type()
            llm_code = str(type_detect.get("document_type_code") or "").strip()
            llm_conf = float(type_detect.get("confidence") or 0.0)
            llm_alts = list(type_detect.get("alternatives") or [])
            llm_lang = type_detect.get("language_detected")
            llm_lang_label = type_detect.get("language_label")

        decision = self.classification.run(
            db=db,
            subject=subject or subject_hint,
            sender=sender,
            body_hint=body_hint,
            attachment_name=attachment_name,
            text_original=text_original,
            text_german=text_german,
            entity_kind=entity_kind,
            mail_direction=mail_direction,
            mail_classification=mail_classification,
            llm_proposal=llm_code or None,
            llm_confidence=llm_conf,
            llm_alternatives=llm_alts,
            llm_language=llm_lang,
            llm_language_label=llm_lang_label,
            skip_llm=not invoke_llm_classify,
        )
        return decision, type_detect

    def run_prefill(
        self,
        db: Session,
        *,
        scope: Literal["stage-attachment", "committed-document"],
        target_id: str,
        document_type_code: str,
        entity_kind: str | None = None,
        prematch_entity_id: str | None = None,
        prematch_label: str | None = None,
        prematch_contact_id: str | None = None,
        mail_classification: str | None = None,
        user_fields: dict[str, Any] | None = None,
        force_refresh: bool = False,
    ) -> PrefillResult:
        """Unified prefill — delegates to document_preview_engine (Email-Importer SoT)."""
        from uuid import UUID

        from app.services.document_preview_engine import DocumentPreviewRequest, run_document_preview

        del force_refresh
        result = run_document_preview(
            db,
            DocumentPreviewRequest(
                scope=scope,
                target_id=UUID(str(target_id)),
                document_type_code=document_type_code,
                entity_kind=entity_kind,
                prematch_entity_id=str(prematch_entity_id) if prematch_entity_id else None,
                prematch_label=prematch_label,
                prematch_contact_id=str(prematch_contact_id) if prematch_contact_id else None,
                mail_classification=mail_classification,
                user_fields=dict(user_fields or {}),
                allow_llm_fallback=False,
            ),
        )
        field_meta = dict(result.field_meta or {})
        if not field_meta:
            field_meta = {
                key: {
                    "source": "engine",
                    "confidence": 1.0,
                    "validation_state": "filled" if str(val or "").strip() else "empty",
                }
                for key, val in (result.prefill or {}).items()
            }
        return PrefillResult(
            document_type_code=str(result.document_type_code or document_type_code),
            prefill=dict(result.prefill or {}),
            field_meta=field_meta,
            required_missing=list(result.required_missing or []),
            validation_flags=list(result.validation_flags or []),
            classification_source=str(result.classification_source or "document_preview_engine"),
            cache_hit=False,
            fillable_count=int(result.fillable_count or 0),
            fillable_total=int(result.fillable_total or 0),
        )


__all__ = [
    "ClassificationDecision",
    "ClassificationPipeline",
    "FieldEngine",
    "HeuristicEngine",
    "PrefillResult",
    "INVOICE_AUTO_FIELDS",
    "DOCUMENT_AUTO_FIELDS",
    "PARTY_FIELD_NAMES",
    "LLM_CLASSIFY_CONFIDENCE_GATE",
    "llm_invocation_stats",
    "reset_llm_invocation_stats",
    "strip_party_from_extraction",
]
