"""Shared types for doc-type matcher modules."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Optional


@dataclass(slots=True)
class InputContext:
    """Inputs given to a doc-type matcher module.

    Attributes:
        doc_type_code: normalized document_type_code (e.g. ``supplier_invoice``)
        text_original: raw extracted text from the document
        text_german: PL->DE translated text if available (otherwise None)
        ocr_status: ``"done"`` / ``"failed"`` / ``"queued"`` / ``"processing"``
        attachment_filename: source filename of the attachment, if known
        mime_type: document MIME type
        sender_email: source mail sender, if known (for entity context)
        recipient_email: target mailbox / recipient, if known
        prematch_entity_kind: identity-first match kind, if any
        prematch_entity_id: identity-first match id, if any
        extracted_features: vendor-specific features dict from prior stage
        existing_documents_index: optional set/list of (entity, ref) tuples
            used for duplicate / replacement checks (caller provides)
    """

    doc_type_code: str
    text_original: str = ""
    text_german: Optional[str] = None
    ocr_status: str = "queued"
    attachment_filename: Optional[str] = None
    mime_type: Optional[str] = None
    sender_email: Optional[str] = None
    recipient_email: Optional[str] = None
    prematch_entity_kind: Optional[str] = None
    prematch_entity_id: Optional[str] = None
    extracted_features: dict[str, Any] = field(default_factory=dict)
    existing_documents_index: list[dict[str, Any]] = field(default_factory=list)


@dataclass(slots=True)
class DecisionNode:
    """Result of a single Boolean knot inside a doc-type matcher chain."""

    name: str
    value: bool
    reason_code: str
    confidence: float = 0.0
    detail: Optional[str] = None


@dataclass(slots=True)
class Decision:
    """Typed decision returned by a doc-type matcher module.

    Fields:
        doc_type_code: doc-type code the decision is bound to
        accepted_fields: fields the matcher commits as final
        rejected_fields: candidate values that were rejected (with reason)
        rejection_reasons: per-field reason codes for rejection
        blocking_reasons: hard reasons preventing commit (must be resolved
            by the user)
        validation_flags: soft validation flags (warnings)
        required_missing: list of mandatory fields still missing
        nodes: chain of Boolean decision nodes (for explainability)
        llm_used: True if an LLM fallback was invoked inside the chain
        llm_revalidated: True if LLM output was re-validated by the chain
    """

    doc_type_code: str
    accepted_fields: dict[str, Any] = field(default_factory=dict)
    rejected_fields: dict[str, Any] = field(default_factory=dict)
    rejection_reasons: dict[str, list[str]] = field(default_factory=dict)
    blocking_reasons: list[str] = field(default_factory=list)
    validation_flags: list[str] = field(default_factory=list)
    required_missing: list[str] = field(default_factory=list)
    nodes: list[DecisionNode] = field(default_factory=list)
    llm_used: bool = False
    llm_revalidated: bool = False

    def add_node(
        self,
        name: str,
        value: bool,
        reason_code: str,
        confidence: float = 0.0,
        detail: Optional[str] = None,
    ) -> None:
        self.nodes.append(
            DecisionNode(
                name=name,
                value=value,
                reason_code=reason_code,
                confidence=confidence,
                detail=detail,
            )
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "doc_type_code": self.doc_type_code,
            "accepted_fields": dict(self.accepted_fields),
            "rejected_fields": dict(self.rejected_fields),
            "rejection_reasons": {k: list(v) for k, v in self.rejection_reasons.items()},
            "blocking_reasons": list(self.blocking_reasons),
            "validation_flags": list(self.validation_flags),
            "required_missing": list(self.required_missing),
            "nodes": [
                {
                    "name": n.name,
                    "value": n.value,
                    "reason_code": n.reason_code,
                    "confidence": n.confidence,
                    "detail": n.detail,
                }
                for n in self.nodes
            ],
            "llm_used": bool(self.llm_used),
            "llm_revalidated": bool(self.llm_revalidated),
        }


@dataclass(slots=True)
class MailContext:
    subject: str | None = None
    sender_email: str | None = None
    sender_name: str | None = None
    body_preview: str | None = None
    attachment_names: list[str] = field(default_factory=list)
    signature_text: str | None = None
    locked_entity_kind: str | None = None


@dataclass(slots=True)
class MailDecision:
    classification_type: str | None = None
    classification_reason: str | None = None
    entity_kind: str | None = None
    prematch_entity_id: str | None = None
    prematch_label: str | None = None
    prematch_confidence: float | None = None
    prematch_reason: str | None = None
    matching_status: str | None = None
    matching_score: float | None = None
    matching_quality: str | None = None
    matching_reasons: dict[str, Any] = field(default_factory=dict)
