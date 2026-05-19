---
name: mailstage-textfirst-50mail-test
overview: Stabilisierung der Mail-Stage für strikten Textlayer-First-Flow (Hash/Textcache vor OCR), plus einmaliger 50-Mail-Testreport mit klarer Auswertungslogik und UX-Verbesserung für Batch-Transparenz.
todos:
  - id: tf-worker-strict-order
    content: Worker strikt in Fast-Path (Text/Cache) und Slow-Path (Vision) trennen; Fast vollständig zuerst
    status: completed
  - id: tf-hash-reuse-hardening
    content: Hash-basierten lokalen Dateireuse vor Download/OCR in allen relevanten Pfaden erzwingen
    status: completed
  - id: tf-script-50mail-report
    content: Einmaliges 50-Mail-Testscript mit detaillierter JSON+Text-Auswertung erstellen
    status: completed
  - id: tf-ui-ocr-queue-panel
    content: OCR-Queue-Statusblock im EmailImportWizard aus runProgress-Daten ergänzen
    status: completed
  - id: tf-validate-and-document
    content: Testlauf durchführen, Ergebnisse dokumentieren und Stop-Kriterien gegenprüfen
    status: completed
isProject: false
---

# Mail-Stage Text-First Stabilisierung + 50-Mail Test

## Ziel

- Verbindlich: **Textlayer-First** (Hash- und Textcache zuerst, OCR/Vision nur für echte No-Text-Fälle).
- Einmaliger, reproduzierbarer **50-Mail-Testlauf** per Script mit detaillierter Auswertung.
- UX-seitig klarer OCR-Queue-Überblick, ohne bestehende Abläufe zu brechen.

## Ist-Befund (aus Code-Review)

- Dedupe/Hash ist vorhanden, verhindert aber OCR nicht immer früh genug in allen Pfaden: [`/root/askb/backend/app/services/email_stage.py`](/root/askb/backend/app/services/email_stage.py).
- Run-Progress liefert bereits `attachment_counts`, wird im UI aber nicht genutzt: [`/root/askb/backend/app/schemas/email_stage.py`](/root/askb/backend/app/schemas/email_stage.py), [`/root/askb/frontend/src/pages/EmailImportWizardPage.jsx`](/root/askb/frontend/src/pages/EmailImportWizardPage.jsx).
- OCR-Queue-Stau ist möglich, wenn langsame Vision-Fälle den Worker dominieren.

```mermaid
flowchart TD
  ingest[IngestAttachments] --> hashCheck[HashAndMessageCacheCheck]
  hashCheck -->|cacheHit| textReady[UseCachedText]
  hashCheck -->|noCache| pdfTextCheck[ExtractPdfTextLayer]
  pdfTextCheck -->|textFound| textReady
  pdfTextCheck -->|noText| visionQueue[VisionOcrQueue]
  textReady --> classify[ClassifyAndPrefill]
  visionQueue --> classify
  classify --> persist[PersistFeaturesAndCounters]
  persist --> report[Batch50Report]
```

## Umsetzungsschritte

### 1) Text-First strikt im Worker durchziehen

- In [`/root/askb/backend/app/services/email_stage.py`](/root/askb/backend/app/services/email_stage.py):
  - Queue-Aufbereitung in zwei klare Klassen:
    - **Fast path**: `message_id + file_hash` cache hit, `document.content_hash` cache hit, PDF-Textlayer vorhanden.
    - **Slow path**: nur echte No-Text-Fälle -> Vision.
  - Sicherstellen, dass bei Fast-Path **kein Vision/OCR-Aufruf** erfolgt.
  - Vision-Fälle strikt ans Ende; Fast-Path vorziehen und vollständig abarbeiten.

### 2) Hash-Reuse konsequent vor Download/OCR

- In [`/root/askb/backend/app/services/email_stage.py`](/root/askb/backend/app/services/email_stage.py) und [`/root/askb/backend/app/api/routes/mail_stage.py`](/root/askb/backend/app/api/routes/mail_stage.py):
  - Bei Dateireparatur/Preview zuerst lokales Hash-Match auf existierendem Pfad.
  - Nur wenn lokal nichts vorhanden ist: Download/Graph-Reparatur.

### 3) Einmaliger 50-Mail-Test als Script

- Neues Script unter [`/root/askb/backend/scripts/`](/root/askb/backend/scripts/) (einmaliger Test, kein API-Endpoint):
  - Input: `top=50`, optional mailbox/folder.
  - Reportausgabe (JSON + menschenlesbar):
    - Gesamtanhänge
    - PDF mit Textlayer (`extract_text_from_pdf_bytes` > 0)
    - OCR/Vision erforderlich
    - Hash-Cache-Hits (message/hash + document/hash)
    - Prozentwerte je Kategorie
    - Laufzeit je Phase
    - Top-Fehler/Blocker

### 4) OCR-Batch-Transparenz im Frontend

- In [`/root/askb/frontend/src/pages/EmailImportWizardPage.jsx`](/root/askb/frontend/src/pages/EmailImportWizardPage.jsx):
  - Separaten OCR-Queue-Block aus bestehenden `runProgress`-Daten ergänzen:
    - queued / processing / done / failed
    - aktuell bearbeitete Message
    - zugeordnete Entität aus Tabellenkontext
  - Fehler-/Statusprotokoll als append-only Textbereich beibehalten.

### 5) Professionelle UX-Regel (für dieses System)

- Stage-Liste bleibt für Nutzerarbeit **oben-nach-unten** stabil.
- OCR-Worker-Order ist davon getrennt und intern text-first optimiert.
- Vision-last im Worker ist sinnvoll; UI sollte den Queue-Status transparent anzeigen statt die Stage-Reihenfolge künstlich umzubauen.

## Validierungskriterien

- 50-Mail-Testreport liegt vor und zeigt nachvollziehbare Prozentwerte.
- Anteil “queued mit vorhandenem Textlayer” sinkt nach Lauf deutlich.
- Keine unnötigen Vision-Läufe bei Textlayer-PDFs.
- Lokale Dokumentanzeige funktioniert bei Hash-Treffern ohne erneuten Download.
- UI zeigt OCR-Queue-Status klar und fortlaufend.

## Betroffene Dateien

- Backend:
  - [`/root/askb/backend/app/services/email_stage.py`](/root/askb/backend/app/services/email_stage.py)
  - [`/root/askb/backend/app/api/routes/mail_stage.py`](/root/askb/backend/app/api/routes/mail_stage.py)
  - [`/root/askb/backend/app/services/text_extraction.py`](/root/askb/backend/app/services/text_extraction.py)
  - [`/root/askb/backend/scripts/`](/root/askb/backend/scripts/)
- Frontend:
  - [`/root/askb/frontend/src/pages/EmailImportWizardPage.jsx`](/root/askb/frontend/src/pages/EmailImportWizardPage.jsx)