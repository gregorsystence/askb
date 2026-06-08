"""Symmetrical commit router for document-type persistence."""
from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from app.services.doc_type_registry import STORAGE_OTHER, is_subscheine_code, normalize_doc_type_code, normalize_storage_table, resolve_storage_data_table
from app.services.matchers.commit_types import CommitResult, CommitScope, CommitTarget
from app.services.matchers.types import Decision

_INVOICE_CODES = frozenset(
    {
        "supplier_invoice",
        "subcontractor_invoice",
        "ausgangsrechnung",
        "invoice",
        "rechnung",
        "faktura",
    }
)

_TIMESHEET_CODES = frozenset(
    {
        "subcontractor_timesheet",
        "customer_timesheet",
        "timesheet",
        "stundenzettel",
    }
)

_ORDER_CODES = frozenset(
    {
        "purchase_order",
        "order",
        "bestellung",
        "order_attachment",
    }
)

_CONTRACT_CODES = frozenset(
    {
        "contract",
        "werkvertrag",
        "rahmenvertrag",
        "nda",
        "contract_amendment",
        "equipmentliste",
        "ehs_terms",
        "agb_subcontractor",
        "workpackage",
    }
)


def commit_for_doctype(
    db: Session,
    *,
    doc_type_code: str,
    decision: Decision | None,
    target: CommitTarget,
    user_fields: dict[str, Any] | None = None,
) -> CommitResult:
    """Route commit persistence to the doc-type-specific handler."""
    from app.services.matchers.commit_invoice import commit_invoice_document
    from app.services.matchers.commit_subscheine import commit_subscheine_document
    from app.services.matchers.commit_document_other import commit_document_other

    code = normalize_doc_type_code(doc_type_code)
    if code in _ORDER_CODES:
        from app.services.matchers.commit_order import commit_order_document

        return commit_order_document(
            db,
            doc_type_code=code,
            decision=decision,
            target=target,
            user_fields=user_fields,
        )
    if code in _CONTRACT_CODES:
        from app.services.matchers.commit_contract import commit_contract_document

        return commit_contract_document(
            db,
            doc_type_code=code,
            decision=decision,
            target=target,
            user_fields=user_fields,
        )
    if normalize_storage_table(resolve_storage_data_table(db, code)) == STORAGE_OTHER:
        return commit_document_other(
            db,
            doc_type_code=code,
            decision=decision,
            target=target,
            user_fields=user_fields,
        )
    if code in _INVOICE_CODES:
        return commit_invoice_document(
            db,
            doc_type_code=code,
            decision=decision,
            target=target,
            user_fields=user_fields,
        )
    if code in _TIMESHEET_CODES:
        from app.services.matchers.commit_timesheet import commit_timesheet_document

        return commit_timesheet_document(
            db,
            doc_type_code=code,
            decision=decision,
            target=target,
            user_fields=user_fields,
        )
    if is_subscheine_code(code) or code in {"other_proof", "su_scheine"}:
        effective = code
        manual_lock = bool((target.extra or {}).get("manual_doc_type_lock"))
        if (
            not manual_lock
            and decision
            and decision.accepted_fields.get("cert_type")
        ):
            cert_norm = normalize_doc_type_code(str(decision.accepted_fields["cert_type"]))
            if cert_norm and cert_norm not in {"other_proof", "su_scheine", "subschein"}:
                effective = cert_norm
        if effective in {"other_proof", "su_scheine", "subschein"}:
            effective = code if code not in {"other_proof", "su_scheine", "subschein"} else "other_proof"
        return commit_subscheine_document(
            db,
            doc_type_code=effective,
            decision=decision,
            target=target,
            user_fields=user_fields,
        )
    return CommitResult(status="unsupported", message=f"commit_not_implemented:{code}", skipped=True)


def commit_subscheine_document(
    db: Session,
    *,
    doc_type_code: str,
    decision: Decision | None,
    target: CommitTarget,
    user_fields: dict[str, Any] | None = None,
) -> CommitResult:
    """Backward-compatible re-export."""
    from app.services.matchers.commit_subscheine import commit_subscheine_document as _impl

    return _impl(
        db,
        doc_type_code=doc_type_code,
        decision=decision,
        target=target,
        user_fields=user_fields,
    )


__all__ = [
    "CommitResult",
    "CommitScope",
    "CommitTarget",
    "commit_for_doctype",
    "commit_subscheine_document",
]
