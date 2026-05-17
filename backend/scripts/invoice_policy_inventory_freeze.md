# Invoice Policy Inventory Freeze (T01)

## Current write paths (invoice-relevant)

- `app/services/email_stage.py`
  - `_analyze_attachment` writes OCR/translation/features to `MailStageAttachment`.
  - `build_attachment_invoice_preview` builds prefill and now emits `finalize_contract`.
  - `_sync_invoice_documents_from_stage_item` persists invoice defaults via `document_invoices.upsert_invoice_by_document_id`.
  - `upsert_invoice_for_stage_attachment` manual invoice updates for staged attachment.
- `app/services/document_invoices.py`
  - `upsert_invoice_by_document_id` is the canonical persistence write for `documents_invoices`.
  - `seed_invoice_row_if_document_is_invoice` seed path for invoice row creation.

## Current validation gates

- `app/services/email_stage.py::_validate_confirmable`
  - blocks on OCR readiness, required missing, validation flags and now policy blocking reasons.
- `app/services/document_invoices.py::_validate_invoice_fields_for_finalize`
  - finalize-specific field validations.

## Current status sources

- Attachment: `ocr_status`, `analysis_flags`, `translation_text_de`, `pipeline_state`.
- Item: `matching_status`, `matching_score`, `processing_state`, counters.
- Run: `mail_stage_runs` counters and live progress endpoints.

## Frozen target interfaces for this cut

- `documents_invoices` must include:
  - `invoices_text_original`
  - `invoice_text_german`
  - `policy_contract`
  - `policy_decision_version`
- `mail-stage` attachment responses must include:
  - `invoices_text_original`
  - `invoice_text_german`
  - `pipeline_state`

