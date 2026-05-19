# Mailstage Binding Contract v1

This contract is mandatory for any change touching mail stage ingestion, classification, commit, or Stage-1 UI.

## Invariants

1. Persistence routing is resolved only from `document_types.storage_data_table` (migration fallback: `storage_target_table`).
2. Stage-1 membership is determined by `documents_email` commit projection, not by stage runtime tables.
3. Stage-1 list remains reload-stable by persisted run context until explicit reset/new run.
4. Invoice persistence is valid without mandatory `documents` base row.
5. Stage attachment file reads are local-stage-storage-first and fail explicitly if missing.
6. Batch status toggle is in top navigation, with status strip below navigation.
7. Current message id in batch strip is display-truncated to 25 chars.

## Mandatory checks before merge

- Run `python3 backend/scripts/check_mailstage_best_practice_guards.py`
- Run `python3 backend/scripts/mailstage_final_acceptance_report.py`
- Verify alembic single head and successful upgrade
- Verify Stage-1 reload keeps list stable for the last run id
- Verify invoice and non-invoice routing targets match `document_types`
