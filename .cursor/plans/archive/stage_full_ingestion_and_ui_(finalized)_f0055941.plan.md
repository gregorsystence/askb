---
name: Stage Full Ingestion And UI (Finalized)
overview: "Implement all requested Stage-1 improvements in one focused release: lossless async full-ingestion, folder-aware staging, reconciliation proof, expandable detail rows, and usable attachment viewer."
todos:
  - id: backend-job-model-and-migration
    content: Run-/Job-Schema und Stage-Ordnerfelder per Migration + Modelle erweitern
    status: completed
  - id: backend-fullscan-async-engine
    content: Async Vollscan mit Pagination/Checkpoint/Retry und Idempotenz implementieren
    status: completed
  - id: backend-reconciliation-api
    content: Reconciliation-Endpunkt mit Graph-vs-Stage Countern und Delta erstellen
    status: completed
  - id: frontend-job-progress-and-filters
    content: UI auf Async-Job umstellen, Progress/Counters und Ordnerfilter anzeigen
    status: completed
  - id: frontend-expandable-row-details
    content: Aufklappbare Zeilen mit vollständigen Metadaten und Matching-Details bauen
    status: completed
  - id: frontend-attachment-viewer
    content: Inline-Viewer (PDF/Bild) + Fallback + Duplicate/Crosscheck-Panel integrieren
    status: completed
  - id: e2e-validation-report
    content: Vollscan-Endtest inkl. No-loss-Reconciliation und Ergebnisreport durchführen
    status: completed
isProject: false
---

# Stage Full Ingestion And UI (Finalized)

## Scope (Phase 1 = alles)
- Async Vollscan als Job mit Resume/Checkpoint bis gesamte Mailbox (Mails mit Anhängen) erfasst ist.
- Ordnerkontext je Mail persistieren (Folder-ID/Name/Pfad).
- Reconciliation/No-loss-Nachweis (Graph-Counts vs Stage-Counts).
- Aufklappbare Tabellenzeilen mit vollständigen Metadaten + Prematch/Match-Infos.
- Inline-Viewer (PDF/Bild) + Download-Fallback für andere Typen.

## Backend Changes
- **Ingestion Job Layer**
  - Neue Run-/Job-Entität für Mail-Import (`queued/running/paused/done/failed`) mit Checkpoint (`nextLink`), Countern und Fehlerzustand.
  - Endpunkte: `start`, `status`, `resume`, `pause`, `cancel`.
- **Full Scan Engine**
  - `GraphMailClient` um paginierte Iteration erweitern (sequentiell über alle Seiten, retry/backoff bei 429/5xx).
  - Idempotenz behalten via `mailbox + message_id` und Attachment-Hash.
- **Schema-Erweiterung Stage**
  - `mail_stage_items` um Ordnerfelder ergänzen: `source_folder_id`, `source_folder_name`, `source_folder_path`, optional `graph_parent_folder_id`.
  - Run-Referenz ergänzen (`run_id`) für nachvollziehbare Imports.
- **Reconciliation API**
  - Endpoint mit Summen und Delta:
    - Graph: `total_messages`, `messages_with_attachments`
    - Stage: `total_items`, `total_attachments`, `covered_range`
    - Delta: fehlend/überschneidend je Ordner/Zeitraum.

## Frontend Changes
- **Scan-Steuerung**
  - UI von `top:80` auf Job-Start umstellen (asynchron).
  - Fortschrittsanzeige: verarbeitet, neu, bereits vorhanden, fehlgeschlagen, ETA/letzte Aktivität.
- **List UX**
  - Zeilen-expand für vollständige Metadaten:
    - Message IDs, Ordner, Signatur, Klassifizierung, Match-Reason, Confidence, Erfassungszeit.
  - Filter ergänzen um Ordner und Run-ID.
- **Attachment Viewer**
  - Modal/Drawer mit:
    - Inline Renderer für PDF/Bild.
    - Fallback Download/Open-in-new-tab für andere MIME-Types.
    - Sichtbarer Duplikatstatus (`file_hash`, `existing_document_id`, `is_duplicate`).

## Data Integrity / No-Loss Controls
- Hard requirement: kein stilles Überspringen ohne Counter.
- Jede Seite schreibt Checkpoint + Counters transaktional.
- Re-run darf nie doppelt einfügen (nur `already_present` erhöhen).
- Abschlusszustand nur bei vollständig abgearbeiteter Pagination.

## Delivery Order
1. Migrationen + Job-Modell + Service-Grundgerüst.
2. Async Scan-Endpunkte + Graph-Pagination/Retry.
3. Reconciliation-Endpunkt + Validierungssummen.
4. Frontend Job-Progress + Expand-Details.
5. Attachment Viewer + Duplicate-Crosscheck UI.
6. End-to-end Testlauf auf voller Mailbox inkl. Reconciliation-Report.

## Betroffene Hauptdateien
- [`/root/askb/backend/app/services/graph_mail.py`](/root/askb/backend/app/services/graph_mail.py)
- [`/root/askb/backend/app/services/email_stage.py`](/root/askb/backend/app/services/email_stage.py)
- [`/root/askb/backend/app/api/routes/mail_stage.py`](/root/askb/backend/app/api/routes/mail_stage.py)
- [`/root/askb/backend/app/models/mail_stage.py`](/root/askb/backend/app/models/mail_stage.py)
- [`/root/askb/backend/alembic/versions/0015_mail_stage1_tables.py`](/root/askb/backend/alembic/versions/0015_mail_stage1_tables.py) (plus neue Migration)
- [`/root/askb/frontend/src/pages/EmailImportWizardPage.jsx`](/root/askb/frontend/src/pages/EmailImportWizardPage.jsx)
- [`/root/askb/frontend/src/lib/api.js`](/root/askb/frontend/src/lib/api.js)