---
name: Fix Email Attachment Viewer
overview: Restore reliable attachment availability in stage storage and switch the email attachment viewer to a true foreground modal, matching the expected SharePoint-like workflow.
todos:
  - id: fix-stage-attachment-persistence
    content: Ingestion auf tatsächlich persistierte Anhänge ausrichten (count/has_attachments + Fehlerprotokoll) in email_stage.py
    status: completed
  - id: add-stage-attachment-backfill
    content: Repair-/Backfill-Flow für bestehende Stage-Items mit fehlenden Attachment-Rows ergänzen (Service + API-Route)
    status: completed
  - id: convert-email-viewer-to-modal
    content: Attachment-Viewer in EmailImportWizardPage.jsx auf Foreground-Modal umbauen
    status: completed
  - id: fix-attachment-empty-loading-states
    content: Leere- und Ladezustände im Attachment-Bereich sauber trennen
    status: completed
  - id: verify-end-to-end-attachments-viewer
    content: "E2E verifizieren: Stage-Storage, Attachment-Liste, Modal-Viewer, Download-Fehlerdarstellung"
    status: completed
isProject: false
---

# Fix E-Mail-Anhänge + Foreground-Viewer

## Problemursache (verifiziert)
- **Backend-Mismatch:** Ingestion zählt Anhänge über Graph-Metadaten, aber speichert nur erfolgreich heruntergeladene Datei-Bytes. Ergebnis: `attachment_count > 0`, aber `mail_stage_attachments` leer → UI zeigt „Keine Anhänge gefunden“.
- **Frontend-UX-Mismatch:** Viewer ist derzeit als normaler Block unterhalb der Tabelle gerendert (inkl. `scrollIntoView` auf den unteren Bereich), nicht als Foreground-Popup.

## Umsetzungsplan

### 1) Attachment-Persistenz in Stage robust machen
- In [`/root/askb/backend/app/services/email_stage.py`](/root/askb/backend/app/services/email_stage.py) die Ingestion so korrigieren, dass `attachment_count` nur **tatsächlich persistierte** Anhänge widerspiegelt.
- Nicht herunterladbare Attachment-Typen (`contentBytes` fehlt / non-fileAttachment) explizit behandeln und als Fehlergrund protokollieren statt still zu „skippen“.
- `has_attachments` konsistent aus den gespeicherten Rows ableiten.

### 2) Bestehende fehlerhafte Stage-Daten reparieren (Backfill)
- In [`/root/askb/backend/app/services/email_stage.py`](/root/askb/backend/app/services/email_stage.py) eine gezielte Repair-/Backfill-Funktion ergänzen für Items mit `attachment_count > 0` und 0 gespeicherten Attachments.
- API-Trigger in [`/root/askb/backend/app/api/routes/mail_stage.py`](/root/askb/backend/app/api/routes/mail_stage.py) ergänzen (admin/manual Repair-Run), damit bestehende Einträge ohne Neuimport korrigierbar sind.

### 3) Foreground-Viewer statt Inline-Block
- In [`/root/askb/frontend/src/pages/EmailImportWizardPage.jsx`](/root/askb/frontend/src/pages/EmailImportWizardPage.jsx) den Viewer in ein echtes Overlay/Modal (`fixed inset-0`, Backdrop, z-index, Close) umbauen.
- Attachment-Liste kann inline bleiben, aber „Dokument ansehen“ öffnet immer den Foreground-Viewer direkt über der Liste.
- Optionales Verhalten aus SharePoint-Import adaptieren (Escape schließen, Click-Outside schließen).

### 4) Leere-/Ladezustände korrekt trennen
- In [`/root/askb/frontend/src/pages/EmailImportWizardPage.jsx`](/root/askb/frontend/src/pages/EmailImportWizardPage.jsx) „Keine Anhänge gefunden“ nur bei **`isSuccess && length===0`** anzeigen.
- Während Fetch stattdessen klaren Ladezustand rendern, damit kein falscher Empty-State erscheint.

### 5) API-/Datei-Checks für Viewer stabilisieren
- In [`/root/askb/frontend/src/lib/api.js`](/root/askb/frontend/src/lib/api.js) und der Viewer-Logik prüfen, dass immer die korrekte Attachment-ID für Blob-Download/URL verwendet wird.
- Fehlermeldung bei fehlender Datei (`404 attachment file missing`) im Modal nutzerverständlich anzeigen.

### 6) Verifikation
- Backend: Items mit Anhängen neu scannen + Repair-Run ausführen, prüfen dass `mail_stage_attachments` befüllt und `file_hash`/`storage_path` vorhanden.
- Frontend: Klick auf „Anhänge“ und „Dokument ansehen“ öffnet Foreground-Viewer sofort sichtbar über der Tabelle.
- Regression: bestehender SharePoint-Import-Viewer bleibt unverändert funktionsfähig.

## Abnahme
- Kein Fall mehr mit `attachment_count > 0` und leerer Attachment-Liste ohne erklärten Fehlerzustand.
- Foreground-Popup-Viewer öffnet zuverlässig über der E-Mail-Liste.
- PDF/Bild-Vorschau und Download funktionieren aus dem Modal heraus.