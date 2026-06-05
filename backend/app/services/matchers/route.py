"""Doc-type module router.

Dispatches an :class:`InputContext` to the matching doc-type Bool module
according to the normalized ``document_type_code``.
"""
from __future__ import annotations

from typing import Any

from app.services.doc_type_registry import normalize_doc_type_code, resolve_matcher_code
from app.services.matchers.types import Decision, InputContext

# Doc-type codes routed to invoice_bool (canonical invoice flow).
_INVOICE_ATTACHMENT_CODES = {
    "invoice_attachment",
    "rechnungsanhang",
}

_INVOICE_CODES = {
    "supplier_invoice",
    "subcontractor_invoice",
    "ausgangsrechnung",
    "invoice",
    "rechnung",
    "faktura",
}

# Doc-type codes routed to subscheine_bool (passes/certificates/A1/tax cert).
_SUBSCHEINE_CODES = {
    "a1_certificate",
    "stapler_certificate",
    "lift_certificate",
    "welder_certificate",
    "insurance_certificate",
    "tax_certificate",
    "subschein",
    "certificate",
    "pass",
    "nachweis",
}

# Doc-type codes routed to timesheet_bool.
_TIMESHEET_CODES = {
    "timesheet",
    "stundenzettel",
    "stundennachweis",
    "subcontractor_timesheet",
    "customer_timesheet",
    "internal_timesheet",
}

_CONTRACT_CODES = {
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

_ORDER_CODES = {
    "purchase_order",
}

_BANK_STATEMENT_CODES = {
    "bank_statement",
}

_ADDITIONAL_DOC_CODES = {
    "order_attachment",
    "contract_attachment",
    "construction_plan",
}


def evaluate_for_doctype(ctx: InputContext, *, db: Any = None) -> Decision:
    code = resolve_matcher_code(normalize_doc_type_code(ctx.doc_type_code))
    if code in _INVOICE_ATTACHMENT_CODES or normalize_doc_type_code(ctx.doc_type_code) == "invoice_attachment":
        from app.services.matchers import invoice_attachment_bool

        return invoice_attachment_bool.evaluate(ctx, db=db)
    if code in _INVOICE_CODES:
        from app.services.matchers import invoice_bool

        return invoice_bool.evaluate(ctx, db=db)
    if code in _SUBSCHEINE_CODES or normalize_doc_type_code(ctx.doc_type_code) in {
        "a1",
        "first_aid_certificate",
        "insurance",
        "forklift_license",
        "lift_platform_license",
        "welder_pass",
        "tax_certificate",
        "other_proof",
    }:
        from app.services.matchers import subscheine_bool

        routed = InputContext(
            doc_type_code=code or resolve_matcher_code(ctx.doc_type_code),
            text_original=ctx.text_original,
            text_german=ctx.text_german,
            attachment_filename=ctx.attachment_filename,
            sender_email=ctx.sender_email,
            prematch_entity_kind=ctx.prematch_entity_kind,
            prematch_entity_id=ctx.prematch_entity_id,
            extracted_features=ctx.extracted_features,
            existing_documents_index=ctx.existing_documents_index,
        )
        return subscheine_bool.evaluate(routed)
    if code in _TIMESHEET_CODES:
        from app.services.matchers import timesheet_bool

        return timesheet_bool.evaluate(ctx, db=db)
    if code in _CONTRACT_CODES:
        from app.services.matchers import contract_bool

        return contract_bool.evaluate(ctx, db=db)
    if code in _ORDER_CODES:
        from app.services.matchers import order_bool

        return order_bool.evaluate(ctx, db=db)
    if code in _BANK_STATEMENT_CODES or normalize_doc_type_code(ctx.doc_type_code) == "bank_statement":
        from app.services.matchers import bank_statement_bool

        return bank_statement_bool.evaluate(ctx, db=db)
    if code in _ADDITIONAL_DOC_CODES:
        from app.services.matchers import bool_additional_documents_files

        return bool_additional_documents_files.evaluate(ctx)
    from app.services.matchers import generic_doc_bool

    return generic_doc_bool.evaluate(ctx)


def evaluate_payment_for_context(ctx, db):
    """Symmetry entry for payment matching (delegates to payment_bool)."""
    from app.services.matchers.payment_bool import PaymentContext, evaluate_payment

    if isinstance(ctx, PaymentContext):
        return evaluate_payment(ctx, db)
    return evaluate_payment(PaymentContext(**ctx), db)


__all__ = ["evaluate_for_doctype", "evaluate_payment_for_context"]
