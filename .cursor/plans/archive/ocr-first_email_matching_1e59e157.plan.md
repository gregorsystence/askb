---
name: OCR-first Email Matching
overview: Build an OCR-first, attachment-centric staging pipeline with confidence-based matching, supplier/subcontractor differentiation, commit semantics for open worklists, and dedicated final storage (mail_storage) including message_text.
todos:
  - id: add-supplier-invoice-class
    content: Neue Klassifizierung eingangsrechnung_lieferant in Backend + Frontend ergänzen
    status: completed
  - id: build-async-ocr-pipeline
    content: Asynchrone OCR/Textleer-Erkennung und Feature-Extraktion pro Attachment einführen
    status: completed
  - id: implement-score-color-system
    content: Matching-Score mit Reason-Codes berechnen und rot/gelb/grün in UI darstellen
    status: completed
  - id: add-stage-commit-state
    content: Commit-Semantik für Stage-Items (processing_state/committed_at + API/UI) umsetzen
    status: completed
  - id: create-mail-storage-schema
    content: Separate Zieltabellen mail_storage + mail_storage_attachments (inkl. message_text) anlegen und indizieren
    status: completed
  - id: wire-commit-to-mail-storage
    content: Commit-Flow erweitert persistiert klassifizierte Mails aus Stage in mail_storage
    status: completed
  - id: add-batch-commit-flow
    content: Batch-Commit (kleine Pakete) mit Fortschritt/Retry für stabile Verarbeitung implementieren
    status: completed
  - id: add-delta-watermark
    content: Delta-Ingestion mit Watermark für Cron-Betrieb implementieren
    status: completed
  - id: add-classification-nav-entry
    content: Navigation unter Dokumente um separaten Punkt Klassifizierung erweitern
    status: completed
  - id: define-kpi-feedback-loop
    content: KPIs und Korrektur-Feedbackpfad für Reduktion von sonstiges und Qualitätssteigerung ergänzen
    status: completed
isProject: false
---

# OCR-First Email Staging + 98% Matching Path

## Zielbild
- E-Mail ist nur Transportkanal; die Verarbeitung ist dokument-/anhangszentriert.
- Pro Anhang: Textlesbarkeit prüfen, OCR/Extraktion erzwingen wenn no-text, dann Klassifizierung + Entity-Matching mit Score.
- Doppelerfassung vermeiden primär über `file_hash`, sekundär über Dokumentmerkmale.
- Visualisierte Matching-Qualität (rot/gelb/grün) + klare Commit-Semantik (verarbeitete Stage-Items künftig aus Scan-Ergebnisliste ausschließen).
- Finale Persistenz für klassifizierte/übernommene Mails in `mail_storage` inklusive `message_text`.

## Aktueller Stand (Code-Basis)
- Stage-Daten liegen in [`/root/askb/backend/app/models/mail_stage.py`](/root/askb/backend/app/models/mail_stage.py) (`mail_stage_items`, `mail_stage_attachments`), inkl. `classification_type`, `prematch_*`, `matching_status`, `file_hash`, `existing_document_id`.
- Ingestion verarbeitet nur Mails mit Anhängen in [`/root/askb/backend/app/services/email_stage.py`](/root/askb/backend/app/services/email_stage.py).
- Klassifizierung ist derzeit keyword-basiert und erzeugt oft `sonstiges` (gleiche Datei).
- Frontend-Selects sind in [`/root/askb/frontend/src/pages/EmailImportWizardPage.jsx`](/root/askb/frontend/src/pages/EmailImportWizardPage.jsx) definiert, `eingangsrechnung_lieferant` fehlt.

## Umsetzungsplan

### 1) Klassifizierungsmodell erweitern (Supplier-Invoice ergänzen)
- Neue Klasse `eingangsrechnung_lieferant` backend+frontend ergänzen:
  - [`/root/askb/backend/app/services/email_stage.py`](/root/askb/backend/app/services/email_stage.py)
  - [`/root/askb/backend/app/schemas/email_stage.py`](/root/askb/backend/app/schemas/email_stage.py)
  - [`/root/askb/frontend/src/pages/EmailImportWizardPage.jsx`](/root/askb/frontend/src/pages/EmailImportWizardPage.jsx)
- Regelupdate: bei Rechnungssignalen nicht mehr pauschal `sonstiges`, sondern Supplier/Subunternehmer-Kandidat prüfen.

### 1b) Finale Storage-Struktur ergänzen (`mail_storage`)
- Neue Zieltabelle `mail_storage` für klassifizierte/committete Mails mit Kernfeldern:
  - `id_intern`
  - `message_id_o365`
  - `internet_message_id`
  - `message_folder`
  - `message_sender_email`
  - `message_sender_name`
  - `message_empfaenger_email`
  - `message_subject`
  - `message_text`
  - `message_mailbox`
  - `message_attachments_json`
  - `message_send_date`
  - `message_received_date`
  - `message_classified_date`
  - `classification_type`, `entity_kind`, `matching_score`, `matching_quality`, `matching_reasons_json`
- Ergänzende Attachment-Zieltabelle `mail_storage_attachments` für robustes Hash-/OCR-Matching:
  - `mail_storage_id`, `attachment_name`, `mime_type`, `size_bytes`, `file_hash`, `storage_path`
  - `ocr_text`, `ocr_status`, `text_is_empty`, `extracted_features_json`, `existing_document_id`, `is_duplicate`
- Schlüssel/Indizes:
  - Unique `(message_mailbox, message_id_o365)`
  - Indexe auf `file_hash`, `message_received_date`, `classification_type`, `matching_quality`
- Betroffene Dateien:
  - [`/root/askb/backend/app/models`](/root/askb/backend/app/models)
  - [`/root/askb/backend/alembic/versions`](/root/askb/backend/alembic/versions)
  - [`/root/askb/backend/app/services/email_stage.py`](/root/askb/backend/app/services/email_stage.py)

### 2) OCR-first Attachment-Pipeline (asynchron, wie gewünscht)
- Nach Ingestion einen asynchronen Worker-Schritt für Attachments einführen:
  - Prüfen: PDF textlesbar? falls leer/zu wenig Text -> OCR erzwingen.
  - Extrahieren: strukturierte Dokumentmerkmale (z. B. Rechnungsnummer, Datum, Betrag, USt-ID, Firmenname).
- Persistieren der Merkmale pro Attachment (neues JSON-Feld in `mail_stage_attachments` oder dedizierte Feature-Tabelle).
- Betroffene Dateien:
  - [`/root/askb/backend/app/services/email_stage.py`](/root/askb/backend/app/services/email_stage.py)
  - [`/root/askb/backend/app/models/mail_stage.py`](/root/askb/backend/app/models/mail_stage.py)
  - neue Alembic-Migration unter [`/root/askb/backend/alembic/versions`](/root/askb/backend/alembic/versions)

### 3) Scoring-Engine (rot/gelb/grün) für Prematching
- Score aus gewichteten Signalen berechnen:
  - `file_hash` exact match (höchste Gewichtung)
  - Sender-E-Mail zu Subunternehmer/Lieferant/Kunde
  - Domain-Match
  - OCR-Text-/Dokumentmerkmale gegen Stammdaten
  - Historie früherer bestätigter Matches
- Farblogik im UI:
  - grün: hoch
  - gelb: mittel
  - rot: niedrig
- Anzeige in Stage-Liste + Expand, inkl. "warum" (Reason-Codes).
- Betroffene Dateien:
  - [`/root/askb/backend/app/services/email_stage.py`](/root/askb/backend/app/services/email_stage.py)
  - [`/root/askb/backend/app/schemas/email_stage.py`](/root/askb/backend/app/schemas/email_stage.py)
  - [`/root/askb/frontend/src/pages/EmailImportWizardPage.jsx`](/root/askb/frontend/src/pages/EmailImportWizardPage.jsx)

### 4) Commit-Semantik für Stage-Items (future scans sauber)
- Neues Feld auf Stage-Item-Ebene: z. B. `processing_state` (`staged`, `committed`, `discarded`) + `committed_at`.
- Commit-Endpoint für ausgewählte/klassifizierte Stage-Items:
  - schreibt Audit-Event
  - setzt `processing_state=committed`
  - bei zukünftigen Läufen standardmäßig nicht mehr als offene Arbeitsliste anzeigen.
  - schreibt zusätzlich den finalen Datensatz nach `mail_storage` inkl. `message_text`
- Batch-Commit einführen (kleine, steuerbare Pakete, z. B. 20-100 Items je Batch):
  - serverseitiges Chunking mit Transaktion pro Batch
  - Teilfehler als `partial_success` inkl. Fehlersammlung
  - Retry nur für fehlgeschlagene Items
  - Fortschrittsanzeige im UI (`total`, `processed`, `failed`, `remaining`)
- Wichtig: Rohdaten bleiben erhalten (Nachvollziehbarkeit), nur Arbeitsqueue wird entlastet.
- Betroffene Dateien:
  - [`/root/askb/backend/app/models/mail_stage.py`](/root/askb/backend/app/models/mail_stage.py)
  - [`/root/askb/backend/app/services/email_stage.py`](/root/askb/backend/app/services/email_stage.py)
  - [`/root/askb/backend/app/api/routes/mail_stage.py`](/root/askb/backend/app/api/routes/mail_stage.py)
  - [`/root/askb/frontend/src/lib/api.js`](/root/askb/frontend/src/lib/api.js)
  - [`/root/askb/frontend/src/pages/EmailImportWizardPage.jsx`](/root/askb/frontend/src/pages/EmailImportWizardPage.jsx)

### 5) Cron-/Delta-Strategie für dauerhaften Betrieb
- Ingestion-Watermark einführen (`last_seen_received_at` je Mailbox/Scope), um nur neue Mails seit letzter erfolgreicher Verarbeitung zu holen.
- Idempotenz bleibt über `(mailbox,message_id)` und `file_hash` erhalten.
- Reconciliation um "neu seit Watermark" erweitern.
- Cron-fähigen Betrieb als Systemfunktion vorbereiten:
  - Scheduler-Config (Intervall, letzte Laufzeit, nächster Lauf, letzter Status)
  - Dry-Run/Live-Run Umschaltung
  - Sperrmechanismus gegen parallele Läufe
  - Monitoring-Endpunkt für Health + letzte Verarbeitungskennzahlen

### 6) UI/Navigationsstruktur für operative Arbeit
- Unter `Dokumente` einen separaten Navigationspunkt `Klassifizierung` ergänzen.
- `Klassifizierung`-Seite als Arbeitsqueue für:
  - offene Stage-Items (nicht committed)
  - Score/Farbstatus
  - Batch-Commit Steuerung
  - Drilldown in Anhang/OCR/Matching-Gründe
- Ziel: Import/Scan von operativer Dokumentenklassifizierung trennen.

### 7) Quality Loop Richtung 98%
- KPI-Metriken erfassen:
  - Anteil `sonstiges`
  - Auto-Match-Rate
  - Manuelle Korrekturrate je Klasse
- Korrekturen aus UI als Lernsignal persistieren (regelbasierte Priorisierung zuerst, später optional Modell).
- Zielkorridor:
  - `sonstiges` < 10%
  - High-confidence Vorschläge > 90%
  - Netto-Matchingqualität mit manueller Validierung > 98%

## Architekturfluss
```mermaid
flowchart TD
  inboxScan[InboxScanAllowlist] --> stageItems[MailStageItems]
  stageItems --> attachmentQueue[AttachmentOcrQueue]
  attachmentQueue --> docFeatures[AttachmentDocFeatures]
  docFeatures --> scoreEngine[MatchingScoreEngine]
  scoreEngine --> colorUi[ScoreColorUi]
  scoreEngine --> takeoverActions[ClassificationActions]
  takeoverActions --> commitState[StageProcessingStateCommitted]
  commitState --> mailStorage[MailStorageWithMessageText]
  mailStorage --> mailStorageAttachments[MailStorageAttachmentsByFileHash]
  commitState --> nextDeltaRun[NextDeltaRunExcludesCommitted]
```

## Abnahmekriterien
- `eingangsrechnung_lieferant` ist in Backend-Validierung + UI-Select vorhanden.
- `mail_storage` enthält `message_text` für alle committeten klassifizierten Mails.
- `mail_storage_attachments` enthält `file_hash` und OCR/Extraktionsfelder.
- OCR/Textleer-Erkennung läuft pro Attachment asynchron und ist sichtbar im Stage-Status.
- Score + Farbfeld (rot/gelb/grün) wird pro Item angezeigt, inkl. Begründung.
- Commit setzt Stage-Status und entfernt verarbeitete Einträge aus der offenen Arbeitsliste.
- Batch-Commit verarbeitet große Mengen stabil in kleinen Paketen mit Fortschrittsanzeige und Retry.
- Delta-Run holt nur neue Mails seit Watermark; Duplikate bleiben ausgeschlossen.
- In der Seiten-Navigation existiert unter `Dokumente` der Punkt `Klassifizierung`.