---
name: Rechnungsliste Migration V2
overview: "Migration-first Sanierung: Bestehende 12 Rechnungen physikalisch verknüpfen, Mail-Querreferenz über message_id_o365/source_email_id, kaputte Fälle selektiv purgen, Commit-Pipeline und Löschlogik härten (SharePoint nie löschen), Strict-Mode erst nach Verify-Gate."
todos:
  - id: p0-ui-api-audit
    content: "Phase 0: API file_exists vs UI Badge für ASKB Anlagenservice abgleichen; ggf. Frontend-Cache-Fix"
    status: completed
  - id: p1-schema-migration
    content: "Alembic 0046: documents_invoices.source_email_id + mailbox + message_id_o365; Tabelle mail_commit_audit"
    status: completed
  - id: p2-migrate-script
    content: "Script migrate_invoice_email_crossref.py: recover → mail-link → purge unrecoverable; source_stage_item_id NULL"
    status: completed
  - id: p2-orphan-cleanup
    content: rechnungseingang/ Orphans ohne DB-Ref löschen (committed/ nur reporten)
    status: completed
  - id: p3-commit-email-invoice
    content: "Commit: source_email_id/mailbox/message_id_o365 auf Invoice; documents_emails vollständig; kein source_stage_item_id mehr"
    status: completed
  - id: p3-commit-audit-log
    content: mail_commit_audit Snapshot vor Stage-HARD-delete; Verify-Script für Stage-Leerstand nach Commit
    status: completed
  - id: p4-sharepoint-guard
    content: "delete_invoice: expliziter SharePoint-Nicht-Löschen-Guard + Response-Meta sharepoint_preserved"
    status: completed
  - id: p5-verify-gate
    content: Verify G1–G5 ausführen; Report in backend/scripts/reports/
    status: completed
  - id: p6-plan-hygiene
    content: V1-Todos aktualisieren/archivieren; V2-Plan finalisieren
    status: completed
isProject: false
---

# Rechnungsliste Migration V2 — Gesamtplan (abgeschlossen)

> Supersedes [rechnungsliste_physik-first (V1)](archive/rechnungsliste_physik-first_5881652a.plan.md)

## Ergebnis (2026-05-19)

| Gate | Status |
|------|--------|
| G1 file_exists | 12/12 OK |
| G2 source_email_id | 12/12 (inkl. Stage-Projection-Fallback für 6/03/2026) |
| G3 source_stage_item_id | 0 auf aktiven Invoices |
| G4 rechnungseingang orphans | 0 (6 gelöscht) |
| G5 committed orphans | 23 report-only |

**Artefakte:** `backend/scripts/migrate_invoice_email_crossref.py`, `backend/scripts/verify_rechnungsliste_gates.py`, Reports unter `backend/scripts/reports/`.

**Schema:** Alembic `0046_invoice_email_crossref_and_commit_audit.py`.

**Commit-Pipeline:** `_upsert_documents_email_projection` → `_sync_invoice_documents_from_stage_item(email_row)` → `_write_mail_commit_audit` → stage hard-delete.

**Delete:** `delete_invoice(mode=full)` setzt `sharepoint_preserved: true`, kein SharePoint-API-Delete.
