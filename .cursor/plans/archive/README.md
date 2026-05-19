# Mailstage Plan Archive (read-only)

This directory mirrors the older Mailimporter / Mailstage planning documents
from `/root/.cursor/plans/`. The files are kept here as immutable historical
reference for the current consolidated master plan.

> Source of truth: `/root/.cursor/plans/mailstage_master_konsolidiert_22cba298.plan.md`
> (project copy is intentionally not duplicated; the master plan is owned by
> the user-level plans directory).

Files in this archive MUST NOT be edited. They reflect the decisions, dead
ends, and contradictions that the consolidated master plan resolved. The
file permissions are `r--r--r--` to make accidental edits visible.

## Archived plans (Mailstage scope)

The following plans were mirrored on 2026-05-18 as part of Sprint "Anhang A":

- detailplan_rechnungen_pruefen_ablage_korrigieren_ui_stabilisieren
- dokumente_e-mail_liste_+_typen_sync
- email-staging_recovery_+_querpfade
- fix_email_attachment_viewer
- identity-first_mail_matching
- inbox_import_scope+staging
- inbox_klassifizierung_+_invoice_domain
- inline-rechnungsklassifizierung_im_wizard
- invoice-policy-architecture-cut
- kundenkontakte-email-step1
- kundenkontakte-mailstage1
- mail-stage_tiefenfix_gesamtplan
- mail_stage_cleanup_v2
- mailbox_verlaeufe_v2
- mailklassifizierung_doctype_sync
- mailstage-100pct-backlog
- mailstage-code-defect-deepfix
- mailstage-email-first-pipeline
- mailstage-hardfix-stability
- mailstage-master-refactor
- mailstage-multi-attachment-stability
- mailstage-rebaseline-execution
- mailstage-sot-dashboard-mandants
- mailstage-storage-hardening
- mailstage-textfirst-50mail-test
- ocr-first_email_matching
- rechnungs-ablage_und_klassifizierungsfluss_sauber_trennen
- rechnungsliste_master-detail
- scheine-sharepoint-email-step1
- stage+invoice_stabilisierung
- stage-one_ablauf_exakt_nach_vorgabe_umsetzen
- stage-one_soft_reset_reload
- stage-ux-recovery-refactor
- stage1-fragment-cleanup
- stage1-full-list-linear-reclass
- stage1-invoice-gap-fixes
- stage_async_mailbox_recovery (v1)
- stage_async_mailbox_recovery_v2
- stage_full_ingestion_and_ui_(finalized)
- stage_ingest_live_log_fix
- supplier-stage-hotfixes

## How the master plan supersedes them

The consolidated master plan resolves all of the following recurrent
contradictions found in this archive:

- Stage-1 membership: **SoT = documents_email exclusion only**
  (deprecates run_id / processing_state / ready_only as membership inputs).
- Storage path for invoices: **`rechnungseingang/{lieferant|subunternehmer}/`**
  with filename `yyyymmdd_{name}[_firstname]_{doc_type}.pdf`.
- LLM role: **fallback only, revalidated by Bool-chain** (no direct override).
- Boolean evaluation: **single chain per doc type** under
  `backend/app/services/matchers/*_bool.py`.
- Masterdata gaps: **inline workspace capture with rejoin**, no separate
  side-flow.
- Dynamic fields: **DTO split** under
  `backend/app/schemas/classification_dtos.py`; no monolithic dict payloads.
