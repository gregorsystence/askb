# Mail-Stage Classification System

Human reference for `.cursor/rules/mailstage-classification-system.mdc`.

## Architecture flow

```mermaid
flowchart TD
  ingest["_ingest_single_mail_into_stage"]
  mailCls["resolve_message_classification"]
  identity["apply_identity_first_resolution"]
  enrich["_analyze_attachment"]
  engine["HeuristicEngine.run_attachment_classification"]
  cat["classify_attachment_after_text"]
  buzz["match_doc_type_from_buzzwords"]
  val["validate_classification_candidate"]
  eval["evaluate_for_doctype"]
  llm["detect_document_type_with_llm gated"]
  arb["arbitrate_attachment_classification"]
  boolMod["invoice_bool / subscheine_bool / ..."]
  ingest --> mailCls --> identity
  ingest --> enrich --> engine --> cat
  cat --> buzz --> val --> eval --> boolMod
  engine --> llm --> arb
```

## Pipeline Steps 1–6

1. **Mailread** — `_ingest_single_mail_into_stage`
2. **Textread** — text-first; OCR/Vision only when no text (`ocr_fallback.should_run_vision`)
3. **Classification** — mail + per-attachment; isolated multi-attachment
4. **Bool/Validation** — `classification_validate`, `classification_arbitrator`, LLM gate 0.75
5. **Edge cases** — `identity_fallback`
6. **UX/Prefill** — preview/forms; no commit

## Entry points

| Ebene | Funktion | Datei |
|-------|----------|-------|
| Mail classify | `resolve_message_classification` | `email_bool.py` ~2324 |
| Mail identity | `apply_identity_first_resolution` | `email_bool.py` |
| Attachment classify | `classify_attachment_after_text` | `classify_attachment.py` ~27 |
| Attachment pipeline | `HeuristicEngine.run_attachment_classification` | `heuristic_engine.py` |
| Field extract | `evaluate_for_doctype` | `route.py` |
| Reclassify | `run_reclassification` | `reclassify/orchestrator.py` |

## Matcher modules

| Modul | Hauptfunktionen |
|-------|-----------------|
| `email_bool.py` | `resolve_message_classification`, `apply_identity_first_resolution`, `arbitrate_attachment_classification`, `recompute_item_matching` |
| `invoice_bool.py` | `evaluate`, `resolve_invoice_parties`, `load_entity_master_prefill` |
| `invoice_attachment_bool.py` | `evaluate`, `extract_invoice_attachment_fields` |
| `subscheine_bool.py` | `evaluate`, `infer_subscheine_doc_type` |
| `timesheet_bool.py` | `evaluate` |
| `order_bool.py` | `evaluate` |
| `contract_bool.py` | `evaluate` |
| `bank_statement_bool.py` | `evaluate` |
| `generic_doc_bool.py` | `evaluate` (fallback only — FB-09) |
| `classification_arbitrator.py` | `arbitrate_doc_type_signals` |
| `classification_validate.py` | `validate_classification_candidate`, `pick_validated_doc_type` |
| `doc_type_buzzwords.py` | `match_doc_type_from_buzzwords` |
| `identity_fallback.py` | `run_identity_fallback`, `fallback_duplicate_email` |
| `heuristic_engine.py` | `ClassificationPipeline`, `FieldEngine` |

## API routes

| Route | Purpose |
|-------|---------|
| `GET /mail-stage/runs/{id}/live-log` | Stage-1 list feed |
| `GET /mail-stage/items/{id}/classification-bundle` | Detail/expand bundle |
| `PATCH /mail-stage/items/{id}` | Inline entity/prematch/classification |
| `PATCH /mail-stage/attachments/{id}` | Per-attachment doc type |
| `POST /mail-stage/attachments/{id}/analyze` | Manual OCR+classify |
| `POST /mail-stage/attachments/{id}/prefill` | On-select prefill |
| `POST /mail-stage/reclassification/run` | Bulk reclassify |
| `POST /api/v1/reclassify/preview` | Reclassify dialog |
| `POST /api/v1/reclassify/apply` | Reclassify apply |

## Fallback & blocker inventory

See [classification_fallback_inventory.md](./classification_fallback_inventory.md).

## Acceptance checklist (per mail)

- [ ] Text-first: no vision when text present
- [ ] Mail classification source logged (`classification_source`)
- [ ] Each attachment classified independently
- [ ] Mail vs attachment conflict flagged if types diverge
- [ ] LLM only when gate allows; bool re-validated
- [ ] Stage-1 row appears only after all live checks complete (BLOCK 0)
