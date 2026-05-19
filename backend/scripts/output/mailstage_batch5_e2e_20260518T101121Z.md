# Mail-Stage Batch-5 E2E

- generated_at: `2026-05-18T10:11:22.089051+00:00`
- selected_count: `0`
- total_processed: `0`
- total_failed: `0`
- total_requested: `0`
- remaining: `None`
- batch_error: `(psycopg.errors.InFailedSqlTransaction) current transaction is aborted, commands ignored until end of transaction block
[SQL: SELECT count(mail_stage_items.id) AS count_1 
FROM mail_stage_items 
WHERE mail_stage_items.deleted_at IS NULL AND mail_stage_items.processing_state = %(processing_state_1)s::VARCHAR]
[parameters: {'processing_state_1': 'staged'}]
(Background on this error at: https://sqlalche.me/e/20/2j85)`
- ok: `False`
