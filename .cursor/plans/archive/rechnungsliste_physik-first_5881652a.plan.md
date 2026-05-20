---
name: Rechnungsliste Physik-First
overview: "Projektweiter DB-Pfad-Resolver (file_path + Dateiname + is_file), Bereinigung aller verstreuten ID-/Hash-Fallbacks, DB-Migration Bestandsdaten, dann Lösch-Flow (db_only vs full mit Mail HARD-delete). Superseded by rechnungsliste_migration_v2.plan.md."
todos:
  - id: plan-location-rule
    content: ".cursor/rules/askb-plan-location.mdc anlegen + AGENTS.md Verweis (Plan bereits im Repo)"
    status: completed
  - id: file-resolver-module
    content: "Neues Modul document_file_resolver.py: ResolvedFile, resolve_invoice/document/mailbox, build_file_response — einzige SoT"
    status: completed
  - id: inventory-api-documents
    content: "documents.py: get_invoice_file + get_document_file + _serialize_document_invoice über Resolver; legacy_document_file_path entfernen nach Migration"
    status: completed
  - id: inventory-mailbox-file
    content: "email_stage.resolve_mailbox_attachment_file: Hash-/document_id-Ketten durch Resolver ersetzen"
    status: partial
  - id: inventory-stage-attachment
    content: "mail_stage.py attachment_file + _resolve_local_file_by_hash: auf Resolver umstellen oder delegieren"
    status: partial
  - id: remove-frontend-fallbacks
    content: "mailboxAttachmentApi, DocumentsInvoicesPage, SubunternehmerPage: keine document_id-Fallbacks mehr — nur kanonische /file-Endpoints"
    status: partial
  - id: migrate-db-audit
    content: "invoice_file_audit_report.py ausführen — Baseline file_exists pro Zeile dokumentieren"
    status: completed
  - id: migrate-db-invoices
    content: "backfill_invoice_file_paths.py --apply: file_path, new_filename, original_filename, content_hash für alle aktiven Rechnungen"
    status: completed
  - id: migrate-db-documents
    content: "backfill_document_file_paths.py --apply: new_filename + fehlende Pfade reporten/fixen für Scheine"
    status: partial
  - id: migrate-db-verify-gate
    content: "Nach Backfill: Audit erneut — Ziel 100% file_exists wo PDF auf Disk; erst dann Strict-Mode aktivieren"
    status: completed
  - id: strict-resolver-mode
    content: "Resolver allow_legacy=false: nur noch row.file_path (Invoice/Document), kein document_id-/hash-Fallback in Produktionspfaden"
    status: completed
  - id: commit-path-write
    content: "email_stage Commit-Pfad: bei Invoice-Commit immer documents_invoices.file_path + Filenames schreiben (kein decoupled ohne Pfad)"
    status: completed
  - id: delete-mode-full
    content: "mode=full: Invoice soft-delete + documents_emails HARD-delete + PDF unlink; db_only beibehalten"
    status: completed
  - id: ui-status-delete
    content: "DocumentsInvoicesPage: file_exists-Badge, Viewer ohne Vorcheck, Buttons Aus Liste / Komplett löschen"
    status: completed
  - id: api-js-mode
    content: "api.js deleteInvoiceById: mode db_only|full"
    status: completed
isProject: false
---

# Rechnungsliste: Physik-First + projektweiter Datei-Resolver (archiviert)

**Status:** Superseded by [`rechnungsliste_migration_v2.plan.md`](../rechnungsliste_migration_v2.plan.md) — V2 schloss Verify-Gate, Mail-Crossref-Migration und Commit-Audit ab.

Siehe Archiv-Original für vollständige Ist-Analyse und Phasenplan.
