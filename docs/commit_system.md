# Mail-Stage Commit System

Human reference for `.cursor/rules/mailstage-commit-system.mdc`.

## Commit flow

```mermaid
flowchart TD
  enrich["Step 7 enrichments approved"]
  plan["FormModule.build_submit_plan"]
  route["commit_for_doctype"]
  invoice["commit_invoice_document"]
  schein["commit_subscheine_document"]
  delete["Hard delete stage rows"]
  enrich --> plan --> route
  route --> invoice
  route --> schein
  invoice --> delete
  schein --> delete
```

## Functions

| Step | Function | File |
|------|----------|------|
| Route | `commit_for_doctype` | `commit_route.py` ~24 |
| Invoice | `commit_invoice_document` | `commit_invoice.py` |
| Scheine | `commit_subscheine_document` | `commit_subscheine.py` |
| Batch (target) | `execute_commit_bundle` | `forms/orchestrator.py` |
| Stage delegate | `_sync_invoice_documents_from_stage_item` | `email_stage.py` |

## doc_type → storage → handler

| Family | storage_data_table | Handler |
|--------|-------------------|---------|
| Invoices | `documents_invoices` | `commit_invoice_document` |
| Subscheine / certs | `documents` | `commit_subscheine_document` |
| Unsupported | — | `CommitResult(status=unsupported)` — BL-04 |

Routing source of truth: `document_types.storage_data_table`.

## Gate BL-01

`_commit_gate` (`commit_invoice.py` ~26–58):

- Commit when `finalize_contract_complete` and no `blocking_reasons`
- Preview exposes: `commit_eligible`, `blocking_reasons`, `edge_case_report`, `missing_for_100_percent`

## Batch commit sequence

**Frontend:** `EmailImportWizardPage.jsx` `runSequentialCommit` (~1279):

1. `patchItem` per row (persist inline edits)
2. `commitBatch` with stage item ids
3. Dismiss committed rows from session list

**Backend:** `batch_commit_stage_items` → `_commit_stage_item_strict` → (target) `execute_commit_bundle`

## Blocker references

See BL-01…BL-04 in [classification_fallback_inventory.md](./classification_fallback_inventory.md).
