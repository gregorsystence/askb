"""Doc-type module router.

Dispatches an :class:`InputContext` to the matching doc-type Bool module
according to the normalized ``document_type_code``.
"""
from __future__ import annotations

from app.services.matchers.types import Decision, InputContext

# Doc-type codes routed to invoice_bool (canonical invoice flow).
_INVOICE_CODES = {
    "supplier_invoice",
    "subcontractor_invoice",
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
}


def evaluate_for_doctype(ctx: InputContext) -> Decision:
    code = str(ctx.doc_type_code or "").strip().lower()
    if code in _INVOICE_CODES:
        from app.services.matchers import invoice_bool

        return invoice_bool.evaluate(ctx)
    if code in _SUBSCHEINE_CODES:
        from app.services.matchers import subscheine_bool

        return subscheine_bool.evaluate(ctx)
    if code in _TIMESHEET_CODES:
        from app.services.matchers import timesheet_bool

        return timesheet_bool.evaluate(ctx)
    from app.services.matchers import generic_doc_bool

    return generic_doc_bool.evaluate(ctx)


__all__ = ["evaluate_for_doctype"]
