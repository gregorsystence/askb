# Stage Hard Reset + Safe Requeue + Restart (No-Mail-Loss Guard)

## Scope Declaration
- **Allowed:**
  - [backend/app/services/email_stage.py](/root/askb/backend/app/services/email_stage.py)
  - [backend/app/api/routes/mail_stage.py](/root/askb/backend/app/api/routes/mail_stage.py)
  - Runtime operations for ASKB backend + stage/worker process restarts
- **Blocked:** unrelated feature files/routes, shared high-blast frontend paths.
- **Mailbox scope:** default mailbox only (`kai@askb.eu`).

## Core Safety Principle (Hard Guardrail)
- No mail may be dropped between Stage reset and `mail_to_classify`.
- We treat `mail_to_classify.message_id_o365` set equality as the primary retention contract.
- Any mismatch (missing IDs) is a hard stop before restart/re-run.

## Execution Plan
1. **Preflight snapshot (authoritative baseline)**
   - Capture and persist:
     - Count + ID set of `mail_to_classify` for mailbox (`message_id_o365`, `status`).
     - Count of Stage runtime rows (`mail_stage_items`, `mail_stage_attachments`).
     - `GET /mail-stage/queue/stats` and `GET /mail-stage/queue/reconciliation`.
   - Build `baseline_queue_ids` and keep it for post-reset diff.

2. **Hard reset Stage runtime only**
   - Hard-delete runtime rows for mailbox:
     - `mail_stage_attachments`
     - `mail_stage_items`
   - Do **not** touch committed document tables.
   - Do **not** touch `mail_to_classify` payload rows except status normalization.

3. **Queue preservation + strict diff check**
   - Normalize queue statuses to processable (`pending`) where needed.
   - Re-read queue IDs as `post_reset_queue_ids`.
   - Enforce:
     - `missing_ids = baseline_queue_ids - post_reset_queue_ids`
     - Must be empty, otherwise stop.
   - Report counts by status after normalization.

4. **Optional stale-lock cleanup**
   - Apply existing staging lock reset behavior for mailbox (`status='staging' -> 'pending'`) if required.
   - Re-check queue reconciliation after cleanup.

5. **Restart backend + worker (targeted only)**
   - Restart ASKB backend and stage/worker processes only.
   - No broad kill patterns.
   - Verify readiness/health and that queue endpoints respond.

6. **Post-restart acceptance run**
   - Start fresh run (`/mail-stage/runs/start`).
   - Verify Stage-1 repopulates from queue mail-by-mail.
   - Verify queue drains as processing advances.
   - Re-check no dropped IDs relative to `baseline_queue_ids` except explicitly processed transitions.

## Acceptance Criteria
- Stage runtime is empty immediately after reset.
- `mail_to_classify` retains all baseline message IDs (no `missing_ids`).
- Backend + worker restart cleanly.
- New run repopulates Stage from queue without stale stuck states.

## Stop Criteria (Mandatory)
- If any `baseline_queue_ids` are missing post-reset: stop immediately and recover queue before continuing.
- If queue reconciliation reports unresolved hard mismatch after reset: stop before restart.

## Rollback/Safety
- Use preflight baseline artifact to restore queue rows/status if mismatch occurs.
- Restart step is allowed only after passing the ID-set equality check.
