"""Doc-type modular Bool/Heuristik matchers.

mailstage-master-konsolidiert Doc-Type-Module Policy
-----------------------------------------------------

Every document type has its own deterministic Boolean/heuristic module that
evaluates an :class:`InputContext` and returns a typed :class:`Decision`.

Modules:
    - :mod:`app.services.matchers.invoice_bool`        : invoices (+ amount breakdown)
    - :mod:`app.services.matchers.order_bool`         : purchase orders / Bestellungen
    - :mod:`app.services.matchers.subscheine_bool`     : passes, certificates, A1, tax cert
    - :mod:`app.services.matchers.timesheet_bool`      : timesheets / Stundenzettel
    - :mod:`app.services.matchers.generic_doc_bool`    : default for other types

Start endpoints:
    - Mail classification: ``email_bool.evaluate_mail``
    - Doc-type fields: ``route.evaluate_for_doctype``
    - Commit: ``commit_route.commit_for_doctype``

Contract:
    Each module exposes ``evaluate(input_context) -> Decision``.
    LLM is only allowed as a confidence-based fallback inside the module and
    its output MUST be re-validated by the same Bool chain before becoming
    final.

Routing:
    Use :func:`app.services.matchers.route.evaluate_for_doctype` to dispatch
    to the matching module.
"""
from __future__ import annotations

from app.services.matchers.types import Decision, DecisionNode, InputContext, MailContext, MailDecision
from app.services.matchers.route import evaluate_for_doctype
from app.services.matchers.email_bool import evaluate_mail, effective_doc_type_code

__all__ = [
    "Decision",
    "DecisionNode",
    "InputContext",
    "MailContext",
    "MailDecision",
    "evaluate_for_doctype",
    "evaluate_mail",
    "effective_doc_type_code",
]
