"""Simple load harness for invoice policy evaluation on 1000 samples."""
from __future__ import annotations

import time

from app.schemas.invoice_policy import InvoiceInputContext, InvoiceProposalSet
from app.services.invoice_policy_engine import evaluate_policy


def run(samples: int = 1000) -> dict[str, float]:
    started = time.perf_counter()
    logic_violations = 0
    auto_finalized = 0
    for idx in range(samples):
        contract = evaluate_policy(
            context=InvoiceInputContext(
                text_original="Faktura VAT",
                text_german="Rechnung EUR Gesamtbetrag",
                sender_email="test@example.com",
            ),
            proposals=InvoiceProposalSet(
                deterministic={
                    "invoice_nr": f"INV-{idx:04d}",
                    "value_gross_euro": "1000.00",
                    "value_vat_euro": "0.00",
                    "value_vat_percent": "0.00",
                    "tax_exchange": True,
                    "sender_company": "Przyklad Sp. z o.o.",
                    "recipient_company": "ASKB",
                }
            ),
        )
        if contract.blocking_reasons:
            logic_violations += 1
        else:
            auto_finalized += 1
    elapsed = time.perf_counter() - started
    return {
        "samples": float(samples),
        "elapsed_seconds": elapsed,
        "p95_stub_ms": (elapsed / max(samples, 1)) * 1000.0,
        "logic_violation_rate": logic_violations / max(samples, 1),
        "auto_finalize_rate": auto_finalized / max(samples, 1),
    }


if __name__ == "__main__":
    print(run())

