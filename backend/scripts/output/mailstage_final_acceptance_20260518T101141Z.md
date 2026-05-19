# Mail-Stage Final Acceptance Report

- generated_at: `2026-05-18T10:11:41.621958+00:00`
- acceptance_gate: `False`

## Batch-5 Sample Check
- sample_size: `1`
- ok_all: `False`
- batch5_run_ok: `False`
- batch5_run_error: `(psycopg.errors.InFailedSqlTransaction) current transaction is aborted, commands ignored until end of transaction block
[SQL: SELECT count(mail_stage_items.id) AS count_1 
FROM mail_stage_items 
WHERE mail_stage_items.deleted_at IS NULL AND mail_stage_items.processing_state = %(processing_state_1)s::VARCHAR]
[parameters: {'processing_state_1': 'staged'}]
(Background on this error at: https://sqlalche.me/e/20/2j85)`

## SharePoint Observability
- counts: `{"pending": 1, "failed": 0, "done": 0}`
- retry_due: `1`

## Stage Exclusion
- committed_rows_in_stage_table: `9`
