# Invoice Policy Big-Bang Cutover Runbook

## Deployment Order

1. Deploy backend code with `invoice_policy_engine` and API serializers.
2. Run alembic migration `0036_invoice_policy_contracts_and_learning`.
3. Run backfill:
   - `PYTHONPATH=backend python3 backend/scripts/backfill_invoice_text_columns.py`
4. Restart API workers.
5. Trigger one small staged run and validate attachment analyze payload includes `pipeline_state`.

## Smoke Checks

- `GET /mail-stage/items` still renders existing UI without schema errors.
- `GET /mail-stage/items/{item_id}/attachments` returns:
  - `invoices_text_original`
  - `invoice_text_german`
  - `pipeline_state`
- `PUT /documents-invoices/{document_id}` returns:
  - `policy_contract`
  - `policy_decision_version`
- Confirm reverse-charge invoice sets:
  - `tax_exchange=true`
  - `value_vat_euro=0`
  - `value_vat_percent=0`

## Rollback

1. Deploy previous backend image.
2. Keep new columns/table as inert data (safe rollback path).
3. Disable policy path via code rollback (old behavior restored).
4. Re-run smoke checks for legacy API contracts.

