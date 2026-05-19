---
name: mailstage-rebaseline-execution
overview: Rebaseline the Mail-Stage program against actual implemented code, then execute the remaining gaps in a strict order with acceptance gates for Stage-1 sync, invoice storage, SharePoint copy reliability, and batch-commit demo readiness.
todos:
  - id: phase-a-rebaseline-report
    content: Rebaseline-Report erzeugen (Schema, Pfade, Stage-1 Sync-Metrik)
    status: completed
  - id: phase-a-reset-verification
    content: User-Reset verifizieren (DB Counts, Storage-Zustand, Stage leer)
    status: completed
  - id: phase-b-stage1-sot-query
    content: Stage-1 Source-of-Truth Query final härten
    status: completed
  - id: phase-b-frontend-refetch-completion
    content: Frontend Refetch strikt an Completion-Barrier koppeln
    status: completed
  - id: phase-b-no-click-proof
    content: Nachweis kein UI-Klick als Trigger für Nachlauf
    status: completed
  - id: phase-c-invoice-date-rules
    content: Invoice-Date Rule-first Extraktion + Ambiguitätsauflösung abschließen
    status: completed
  - id: phase-c-invoice-date-backfill
    content: Backfill-Lauf für invoice_date mit Report abschließen
    status: completed
  - id: phase-d-sharepoint-copy-hardening
    content: SharePoint Jahresordner-Kopie idempotent und robust abschließen
    status: completed
  - id: phase-d-sharepoint-retry-observability
    content: Retry-Queue/Status-Endpunkte verifizieren und dokumentieren
    status: completed
  - id: phase-e-batch-5-e2e
    content: 5er Subunternehmer Batch E2E inkl. SharePoint-Kopie nachweisen
    status: completed
  - id: phase-e-final-acceptance-report
    content: Finalen Ist/Soll Abnahmebericht erstellen
    status: completed
isProject: false
---

# Mail-Stage Rebaseline Plan (Ist/Soll + Restarbeiten)

## Code-Abgleich: Was bereits umgesetzt ist

- **Invoice-Ablage + Dateiname**
  - Zielpfad für neue Rechnungen ist bereits auf `datastore/rechnungseingang/{lieferant|subunternehmer}` umgestellt in [`/root/askb/backend/app/services/email_stage.py`](/root/askb/backend/app/services/email_stage.py).
  - `new_filename` wurde ergänzt (Migration + Modell + API) in [`/root/askb/backend/alembic/versions/0038_docs_new_filename.py`](/root/askb/backend/alembic/versions/0038_docs_new_filename.py), [`/root/askb/backend/app/models/document.py`](/root/askb/backend/app/models/document.py), [`/root/askb/backend/app/api/routes/documents.py`](/root/askb/backend/app/api/routes/documents.py).
- **Email-First-Bausteine**
  - Email-First Cache und deterministischer Term-Matcher sind eingebaut in [`/root/askb/backend/app/services/email_stage.py`](/root/askb/backend/app/services/email_stage.py).
- **OCR-Fallback-Richtung**
  - Contract wurde in Richtung no-text-Fallback geschärft (Vision nur bei fehlendem Textsignal) in [`/root/askb/backend/app/services/email_stage.py`](/root/askb/backend/app/services/email_stage.py).
- **SharePoint-Kopie (Commit-non-blocking)**
  - Basis wurde implementiert: Statusfelder, Retry-Pfade, Endpunkte in [`/root/askb/backend/alembic/versions/0039_documents_sharepoint_copy_status.py`](/root/askb/backend/alembic/versions/0039_documents_sharepoint_copy_status.py), [`/root/askb/backend/app/services/sharepoint.py`](/root/askb/backend/app/services/sharepoint.py), [`/root/askb/backend/app/services/email_stage.py`](/root/askb/backend/app/services/email_stage.py), [`/root/askb/backend/app/api/routes/documents.py`](/root/askb/backend/app/api/routes/documents.py).
- **Stage-1 Frontend-Nachführung**
  - Done-Afterglow-Refetch und sichtbare Email-First Evidence sind bereits ergänzt in [`/root/askb/frontend/src/pages/EmailImportWizardPage.jsx`](/root/askb/frontend/src/pages/EmailImportWizardPage.jsx).

## Code-Abgleich: Was noch nicht sauber fertig ist

- **Header-Todo-Status im Plan**
  - Alte Plan-Status sind noch `pending` und nicht mit Ist-Code synchron (Transparenzproblem).
- **Stage-1 SoT-Absicherung End-to-End**
  - Trotz Verbesserungen fehlt ein vollständiger Abnahmebeweis für 50/50-Synchronität und „kein Klick nötig“-Invariante über längere Runs.
- **Reset-/Neustart-Nachweis**
  - User-seitiger Full-Reset ist als Voraussetzung definiert, aber strukturierter Verifikationslauf (DB+Datei+UI) als reproduzierbarer Report fehlt.
- **Invoice-Date Pflichtpfad**
  - Regel-/Ambiguitätsauflösung, Quality-Gates und Backfill müssen als kompletter, überprüfbarer Lauf abgeschlossen werden.
- **DTO-/Boolean-Tree Modularisierung**
  - Fundament ist da, aber die geplante vollständige Trennung (phase-klare DTOs + zentrale Decision-Achse) ist noch nicht vollständig hart durchgezogen.
- **Supporter-Demo-Gate**
  - Der verbindliche 5er-Batch-End-to-End-Nachweis fehlt noch als finaler Abnahmebericht.

## Rebaseline-Architektur für Restarbeiten

```mermaid
flowchart TD
  ingest[IngestRun] --> emailFirst[EmailFirstCacheAndTermMatch]
  emailFirst --> attachContract[AttachmentContractNoTextFallback]
  attachContract --> classReady[ClassifiedAndValidated]
  classReady --> stageWorklist[Stage1WorklistSoT]
  stageWorklist --> commitFlow[CommitFlow]
  commitFlow --> localStore[RechnungseingangStorage]
  commitFlow --> spCopy[SharePointYearCopyNonBlocking]
  spCopy --> retryQueue[RetryQueueAndStatus]
  commitFlow --> acceptance[BatchAcceptance5Invoices]
```

## Ausführungsreihenfolge (ab jetzt, ohne Plan-Änderung)

- **Phase A – Reproduzierbare Verifikation zuerst**
  - Einmaliger technischer Rebaseline-Report erzeugen:
    - DB-Schema/Migrationsstand,
    - Pfad-/Dateinamenverifikation,
    - Stage-1 Live-Run Synchronitätsmessung.
  - Bericht in [`/root/askb/backend/scripts/output/`](/root/askb/backend/scripts/output/) ablegen.

- **Phase B – Stage-1 Invarianten hart schließen**
  - Backend-SoT-Query + Frontend-Refetch final angleichen, bis folgende Invarianten stabil erfüllt sind:
    - nur fertig durchklassifizierte, nicht-committete Items,
    - Run-Ende -> vollständige Arbeitsliste,
    - kein UI-Klick als Fortschrittstrigger.
  - Ziel-Dateien: [`/root/askb/backend/app/services/email_stage.py`](/root/askb/backend/app/services/email_stage.py), [`/root/askb/frontend/src/pages/EmailImportWizardPage.jsx`](/root/askb/frontend/src/pages/EmailImportWizardPage.jsx), [`/root/askb/backend/app/api/routes/mail_stage.py`](/root/askb/backend/app/api/routes/mail_stage.py).

- **Phase C – Invoice-Date vollständig schließen**
  - Rule-first Extraktion + deterministische Ambiguitätsauflösung + Confidence/Reason-Codes + Backfill-Lauf abschließen.
  - Ziel-Dateien: [`/root/askb/backend/app/services/document_invoices.py`](/root/askb/backend/app/services/document_invoices.py), [`/root/askb/backend/app/services/email_stage.py`](/root/askb/backend/app/services/email_stage.py), [`/root/askb/backend/app/api/routes/documents.py`](/root/askb/backend/app/api/routes/documents.py).

- **Phase D – SharePoint Copy Reliability**
  - Jahresordner-Upload beim Commit gegen echten Ziel-Link finalisieren, Retry/Status-Diagnose härten, idempotentes Verhalten nachweisen.
  - Ziel-Dateien: [`/root/askb/backend/app/services/sharepoint.py`](/root/askb/backend/app/services/sharepoint.py), [`/root/askb/backend/app/services/email_stage.py`](/root/askb/backend/app/services/email_stage.py), [`/root/askb/backend/app/api/routes/documents.py`](/root/askb/backend/app/api/routes/documents.py), [`/root/askb/backend/app/models/document.py`](/root/askb/backend/app/models/document.py).

- **Phase E – Finaler Abnahmezyklus (Supporter-Demo)**
  - 5 Subunternehmer-Rechnungen vollständig durchlaufen:
    - Klassifikation,
    - Stage-1 Sichtbarkeit,
    - lokaler Speicherpfad,
    - invoice_date,
    - Batch-Commit,
    - SharePoint-Kopie,
    - Exclusion nach Commit.
  - Abschließenden Ist/Soll-Report erzeugen.

## To-do Liste (Status-Tracking, lesbar)

- [ ] **Phase A.1** Rebaseline-Report erzeugen (Schema, Pfade, Stage-1-Sync-Metrik)
- [ ] **Phase A.2** Reset-Verifikation durchführen (DB/Storage/Stage leer)
- [ ] **Phase B.1** Stage-1 Source-of-Truth Query final härten
- [ ] **Phase B.2** Frontend-Refetch final an Completion-Barrier koppeln
- [ ] **Phase B.3** No-Click-Abhängigkeit nachweisen (kein UI-Klick als Nachlauf-Trigger)
- [ ] **Phase C.1** Invoice-Date Regelpfad vollständig abschließen
- [ ] **Phase C.2** Invoice-Date Backfill inkl. Report abschließen
- [ ] **Phase D.1** SharePoint Commit-Kopie härten (Jahresordner, idempotent)
- [ ] **Phase D.2** Retry/Status-Observability abschließen
- [ ] **Phase E.1** 5er Batch E2E (Subunternehmer-Rechnungen) durchführen
- [ ] **Phase E.2** Finalen Ist/Soll-Abnahmebericht erstellen

## Abnahmekriterien (harte Definition)

- Stage-1 zeigt nur commit-bereite Fälle, keine bereits committeten.
- Run `done` erst nach sichtbarer Listen-Synchronität.
- Rechnungen landen unter `datastore/rechnungseingang/{lieferant|subunternehmer}` mit kanonischem Namen.
- `original_filename` und `new_filename` sind konsistent gefüllt.
- `invoice_date` ist gesetzt oder nachvollziehbar `needs_review` mit reason-code.
- SharePoint-Kopie erfolgt pro Commit in Jahresordner; Upload-Fehler blockiert Commit nicht; Retry funktioniert.
- 5er-Batch-Commit ist reproduzierbar erfolgreich.