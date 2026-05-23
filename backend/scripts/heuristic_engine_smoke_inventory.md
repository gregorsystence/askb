# Heuristic Engine — Smoke Inventory

Run all: `cd backend && for f in scripts/smoke_*heuristic* scripts/smoke_*invoice* scripts/smoke_*classification* scripts/smoke_*reclassify* scripts/smoke_*order* scripts/smoke_*bank* scripts/smoke_*batch*; do [ -f "$f" ] && ./.venv/bin/python "$f" || true; done`

## Classification / Engine

| Script | Scope |
|--------|-------|
| `heuristic_engine_golden_matrix.py` | Golden-file text matrix per doc-type |
| `smoke_classification_arbitrator.py` | Signal arbitration |
| `smoke_invoice_direction_arbitrator.py` | Incoming/outgoing/batch direction |
| `smoke_anthez_systence_invoices.py` | Invoice vs tax_certificate |
| `smoke_batch_invoice_forward_irsb.py` | Multirechnung batch forward |
| `smoke_invoice_linear_default_prefill.py` | DB-party linear invoice prefill |

## Invoice / Field

| Script | Scope |
|--------|-------|
| `smoke_invoice_amount_extract.py` | Amount heuristics |
| `smoke_invoice_attachment_bool.py` | Invoice attachment bool |
| `smoke_invoice_correct_bool.py` | Invoice correction |
| `smoke_invoice_duplicate_bool.py` | Duplicate detection |
| `smoke_outgoing_invoice_parties.py` | Outgoing parties |
| `smoke_polish_gofin_party_extract.py` | Polish party extract |
| `smoke_fakturownia_invoice_mail.py` | Fakturownia mail |

## Other Doc-Types

| Script | Scope |
|--------|-------|
| `smoke_order_bool.py` | Purchase order |
| `smoke_bank_statement_bool.py` | Bank statement |
| `smoke_steuer_schuld_not_a1.py` | Steuerschuld not A1 |
| `smoke_lift_platform_no_expiry.py` | Lift platform |

## Reclassify / Stage

| Script | Scope |
|--------|-------|
| `smoke_reclassify_pipeline_single.py` | Reclassify single |
| `smoke_reclassify_pipeline_batch.py` | Reclassify batch |
| `smoke_stage1_classification_recovery.py` | Stage-1 recovery |

## Metrics (Phase 6)

| Script | Scope |
|--------|-------|
| `heuristic_engine_llm_metrics.py` | LLM call budget on golden matrix |
| `migrate_term_catalog_to_buzzwords.py` | term_catalog → document_value_buzzwords migration |

## Edge Cases (Phase 7)

| Script | Scope |
|--------|-------|
| `heuristic_engine_edgecases.py` | multirechnung, reverse charge, tax vs invoice, bilingual, no-attachment |

- Classification accuracy: golden matrix pass rate
- Field fill rate: invoice linear prefill smoke
- LLM calls/mail: `heuristic_engine.llm_invocation_stats()` (runtime counter)
