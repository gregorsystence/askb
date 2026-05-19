---
name: mailstage-master-refactor
overview: "Single authoritative master plan: full classification architecture refactor first, then operational hardening and acceptance. Replaces fragmented split between architecture and rebaseline plans."
todos:
  - id: p1-boolean-tree-orchestrator
    content: Boolean-Tree als zentrale Decision-Achse implementieren und verteilte Entscheidungslogik konsolidieren
    status: pending
  - id: p2-dto-split-and-modular-matchers
    content: DTO-Split + modulare Matcher + OCR-Fallback-Komponente umsetzen
    status: pending
  - id: p3-stage1-sot-hardening
    content: Stage-1 Worklist-SoT, Completion-Barrier und No-Click-Invariante finalisieren
    status: pending
  - id: p4-invoice-date-end-to-end
    content: Invoice-Date Regelpfad, Ambiguitätslogik und Backfill mit Report abschließen
    status: pending
  - id: p5-storage-sharepoint-hardening
    content: Lokale Ablage und SharePoint non-blocking Retry-Härtung final verifizieren
    status: pending
  - id: p6-e2e-acceptance-report
    content: 5er Batch E2E nachweisen und finalen Ist/Soll-Abnahmebericht erstellen
    status: pending
isProject: false
---

# Mail-Stage Masterplan (eine Wahrheit, Refactor zuerst)

## Hinweis

- Diese Datei bleibt als Kurz-Master erhalten.
- Die ausführliche, granulare Fassung mit Heuristik-Spezifikation und Ist/Soll-Abbildung liegt in:
  - `/root/askb/.cursor/plans/mailstage-master-refactor-detailed_heuristics.plan.md`

## Ziel
Der vollständige Klassifizierungs-Umbau ist der Hauptstrang. Operative Themen (Ablage, SharePoint, Batch-Abnahme) sind nachgelagerte Pflichtphasen und werden nicht mehr als Ersatz für Refactoring behandelt.

## Was bisher schief lief
- Der Rebaseline-Plan fokussierte vor allem auf operative Restarbeiten.
- Der große Architektur-Umbau war zwar im älteren Plan beschrieben, aber nicht mehr als führende Ausführungslinie dargestellt.
- Ergebnis: gefühlte Fragmentierung und falscher Fokus.

## Single Source of Truth (ab jetzt)
- Dieser Masterplan ist die einzige aktive Planquelle.
- Der frühere Architekturplan bleibt nur als Historie/Referenz.

## Autorisierter Scope (nur diese Dateien/Module)
- Backend Kernpipeline: [/root/askb/backend/app/services/email_stage.py](/root/askb/backend/app/services/email_stage.py)
- Invoice-Regeln: [/root/askb/backend/app/services/document_invoices.py](/root/askb/backend/app/services/document_invoices.py)
- Mail-Stage API: [/root/askb/backend/app/api/routes/mail_stage.py](/root/askb/backend/app/api/routes/mail_stage.py)
- Documents API: [/root/askb/backend/app/api/routes/documents.py](/root/askb/backend/app/api/routes/documents.py)
- Stage-Schemas: [/root/askb/backend/app/schemas/email_stage.py](/root/askb/backend/app/schemas/email_stage.py)
- Invoice-Model/Schema: [/root/askb/backend/app/models/document_invoice.py](/root/askb/backend/app/models/document_invoice.py)
- Document-Model: [/root/askb/backend/app/models/document.py](/root/askb/backend/app/models/document.py)
- SharePoint-Service: [/root/askb/backend/app/services/sharepoint.py](/root/askb/backend/app/services/sharepoint.py)
- Frontend Stage-Page: [/root/askb/frontend/src/pages/EmailImportWizardPage.jsx](/root/askb/frontend/src/pages/EmailImportWizardPage.jsx)
- Frontend API-Client: [/root/askb/frontend/src/lib/api.js](/root/askb/frontend/src/lib/api.js)
- Neue Matcher-Module: `backend/app/services/matchers/*`
- Neue OCR-Fallback-Komponente: `backend/app/services/ocr_fallback.py`

## Ausführungsphasen (verbindlich)

### Phase 1 - Architektur-Refactor Kern (Pflicht, zuerst)
- Zentralen Boolean-Tree-Orchestrator einführen (`evaluate_stage_item_tree`).
- Verteilte Entscheidungslogik aus `email_stage.py` in klaren Tree-Knoten bündeln.
- Knotenformat vereinheitlichen: `result(bool)`, `reason_code`, `confidence`, `next_state`.
- Seiteneffekte aus Knoten entfernen; Persistenz nur nach abgeschlossenem Tree.

### Phase 2 - Modulare Klassifizierung + DTO-Split
- DTO-Trennung einführen:
  - `EmailClassificationDTO`
  - `DocumentClassificationDTO`
  - `InvoiceClassificationDTO`
  - `CertificateClassificationDTO`
- Matcher aus Monolith extrahieren:
  - `invoice_matcher.py`
  - `certificate_matcher.py`
  - `timesheet_matcher.py`
- OCR strikt in `ocr_fallback.py` kapseln; nur bei `text_missing=true` aufrufen.

### Phase 3 - Stage-1 SoT ohne Klick-Abhängigkeit
- Eine dedizierte backend Worklist-SoT als einzige Listenquelle.
- Harte Sichtregel: nur fertig klassifizierte, nicht committete Fälle.
- Completion-Barrier: Run erst `done`, wenn Worklist vollständig synchronisiert.
- Frontend-Refetch auf Barrier koppeln; keine `expandedId`-Abhängigkeit.

### Phase 4 - Invoice-Date Pflichtpfad + Backfill
- `invoice_date` als High-Priority Rule-first Feld durchgängig erzwingen.
- Ambiguitätsauflösung deterministisch mit reason-codes.
- `needs_review` bei fehlend/unplausibel, aber kein harter Manual-Commit-Blocker.
- Backfill-Lauf für Bestandsdaten mit Report (`updated/skipped/ambiguous`).

### Phase 5 - Operative Härtung (nach Refactor)
- Canonical lokale Invoice-Ablage final verifizieren:
  - `/root/askb/datastore/rechnungseingang/{lieferant|subunternehmer}`
  - `new_filename` als finaler Name, `original_filename` unverändert.
- SharePoint-Kopie idempotent machen (Jahresordner, Retry, non-blocking Commit).
- Retry/Status-Endpunkte final absichern und dokumentieren.

### Phase 6 - E2E-Abnahme
- 5er Subunternehmer-Batch vollständig durchfahren.
- Nachweis je Fall: Klassifizierung, Stage-1 Sichtbarkeit, invoice_date, Commit, lokale Ablage, SharePoint-Kopie.
- Finaler Ist/Soll-Abnahmebericht als Abschlussartefakt.

## Verbindliche Gates (Stop/Go)
- Gate G1: Tree-Orchestrator + DTO-Split aktiv, Monolithpfade stillgelegt.
- Gate G2: Stage-1 Invarianten erfüllt (ready-only, no-click, done-after-sync).
- Gate G3: invoice_date Regelpfad + Backfill-Report abgeschlossen.
- Gate G4: SharePoint non-blocking + Retry nachweislich stabil.
- Gate G5: 5er E2E reproduzierbar erfolgreich.

## Abnahmekriterien
- Kein Abschluss ohne erfüllte Gates G1-G5.
- Keine Queränderungen außerhalb des freigegebenen Scopes.
- Keine Änderungen an geschützten High-Blast-Pfaden ohne explizite Freigabe.
