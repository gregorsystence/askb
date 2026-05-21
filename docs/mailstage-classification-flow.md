# Mail-Stage Classification Flow

This document describes how ASKB classifies stage mails and attachments, which modules own each step, and known performance hotspots.

## Orchestrator

Primary entry: `backend/app/services/email_stage.py` → `_ingest_single_mail_into_stage()`.

```mermaid
flowchart TD
    ingest["_ingest_single_mail_into_stage"] --> attach["_ingest_stage_item_attachments"]
    attach --> features["_extract_attachment_features"]
    features --> heuristic["email_bool.classify_mail_heuristic"]
    features --> llmClassify["text_extraction.detect_document_type_with_llm"]
    features --> llmExtract["_llm_extract_by_doc_type"]
    ingest --> identity["email_bool.apply_identity_first_resolution"]
    identity --> ric["resolve_identity_candidates"]
    ingest --> mailClass["resolve_message_classification"]
    mailClass --> newsletter["looks_email_newsletter incl. sender_email"]
    ingest --> enrich["_run_item_attachment_enrichment"]
    enrich --> analyze["_analyze_attachment per attachment"]
    ingest --> recompute["_recompute_item_matching once per mail"]
    analyze --> route["matchers/route.evaluate_for_doctype"]
    route --> bools["invoice_bool / subscheine_bool / ..."]
    commit["batch_commit / _commit_stage_item_strict"] --> syncCustomer["_sync_customer_documents_from_stage_item"]
    commit --> syncDocs["_sync_non_invoice_documents_from_stage_item"]
```

## Module ownership

| Module | Responsibility |
|--------|----------------|
| `email_stage.py` | Graph fetch, attachment persist, OCR, feature extraction wrapper, enrichment, commit routing, invoice preview |
| `email_bool.py` | Identity resolution, mail-level heuristics, newsletter/OOO, matching recompute |
| `matchers/route.py` | Routes doc-type code to `*_bool.evaluate()` |
| `*_bool.py` | Deterministic field extraction (`Decision` contract) |
| `text_extraction.py` | LLM classify + vision OCR + translation |
| `ocr_fallback.py` | Text-first gate for vision |

## Mail-level classification (no attachments)

Order in `resolve_no_attachment_classification()`:

1. Out-of-office heuristic
2. **Newsletter heuristic** (subject + body + **sender_email**) — before identity lock
3. Identity lock → `emailcustomers` / `emailsuppliers` / `emailcontractors`
4. LLM fallback
5. Default `emailcustomers`

Buzzwords for newsletter live in `document_value_buzzwords.field_key = email_newsletter`.

## Attachment classification

Per attachment in `_extract_attachment_features()`:

1. `classify_mail_heuristic()` (terms from subject/body/filename)
2. `detect_document_type_with_llm()` if heuristic is `other`
3. `_arbitrate_attachment_classification()`
4. `_llm_extract_by_doc_type()` for typed fields

Bool modules run later in invoice/document preview via `evaluate_for_doctype()`.

## Entity / doc-type guard

- `document_types.allowed_entity_kinds` (PostgreSQL array) defines which entity kinds may use a doc type.
- Stage-1 UI and Mailbox filter selects client-side.
- Backend validates on patch/commit via `_assert_classification_allowed_for_entity()`.

## Storage routing on commit

Resolved via `document_types.storage_data_table` (+ legacy `storage_target_table`).

Special case: when base table is `documents` and entity is `kunde` / `kundenkontakt` / `mandant`, commit routes to **`documents_customer`** instead of generic `documents`.

## Performance budget (typical)

| Step | 1 attachment | 3 attachments |
|------|--------------|---------------|
| Identity full-table scans (before cache) | 9 tables × 2–3 calls | 9 × (2 + 3) |
| LLM HTTP (worst case) | 2–4 calls | 6–12 calls |
| Ingest dedupe DB queries | 4 | 12 |

### Quick wins implemented

1. **Identity index cache** per SQLAlchemy session (`email_bool._IDENTITY_RECORDS_CACHE`)
2. **Document type list cache** per session (`email_bool._DOC_TYPE_CODES_CACHE`)
3. **Mandant universe cache** per session (`email_stage._MANDANT_UNIVERSE_CACHE`)
4. **Recompute matching once per mail** after enrichment loop (not per attachment)
5. **Ingest analysis_checkpoint** set at attachment persist to skip duplicate analyze when fingerprint matches

### Future (Phase C)

- Batch hash dedupe queries on ingest
- Indexed identity lookup by email/domain instead of full-table scan
- Defer `_llm_extract_by_doc_type` until Bool confidence is low
