---
name: Dokumente E-Mail Liste + Typen Sync
overview: Umsetzung eines neuen Dokumente-E-Mail-Archivs mit eigenem Router-Link, dynamischer Dokumenttyp-Auswahl in der Klassifizierung aus der DB, Absicherung der Ersthelferbescheinigung sowie definierter Server-Neustart- und Smoke-Checks.
todos:
  - id: add-documents-emails-route
    content: Neue Dokumente-E-Mail-Seite und Navigation/Router-Eintrag unter `/dokumente/emails` umsetzen.
    status: cancelled
  - id: dynamic-document-types-select
    content: Klassifizierungs-UI auf DB-basierte document_types umstellen und Workflow-Klassen sauber trennen.
    status: cancelled
  - id: ensure-first-aid-type
    content: Ersthelferbescheinigung in Enum/Seed/Migration verifizieren und fehlende Teile ergänzen.
    status: cancelled
  - id: archive-visibility-rules
    content: Stage- vs Archiv-Sichtbarkeit für processing_state standardisieren und validieren.
    status: cancelled
  - id: row-click-auto-preview
    content: In der Klassifizierung bei Zeilenklick Anhänge und Preview automatisch anzeigen (ohne extra Anhang-Klick).
    status: completed
  - id: viewer-auto-ocr-translation
    content: Viewer soll OCR/Übersetzung automatisch anstoßen und Klassifizierungshinweise für Commit liefern.
    status: completed
  - id: contracts-doc-type-governance
    content: Dokumenttyp Verträge in Klassifizierung/Mapping/Commit-Flows explizit abbilden und verifizieren.
    status: completed
  - id: auto-ocr-on-empty-text
    content: Wenn kein extrahierbarer Text vorliegt, automatisch OCR triggern und Queue-Status in der Klassifizierungsliste anzeigen.
    status: completed
  - id: bulk-reclassification-run
    content: Batch-Neuklassifizierung für bestehende Stage-Dokumente (inkl. OCR/Übersetzung) als länger laufenden Job einplanen.
    status: completed
  - id: xls-viewer-download-strategy
    content: XLS/XLSX-Viewer- und Download-Strategie festlegen (Inline-Vorschau vs. gesicherter Download-Endpunkt).
    status: completed
  - id: timesheet-domain-concept
    content: Datenkonzept für Stundenzettel-Liste/Status/Erfassung als separates Domänenpaket definieren.
    status: completed
  - id: restart-and-smoke
    content: Migration, Seed, Restart und Health/Smoke-Checks nach Runbook durchführen.
    status: cancelled
isProject: false
---

# Dokumente E-Mail-Liste + Dokumenttyp-Sync Plan

## Ziel

- Neue Seite unter `Dokumente` für klassifizierte/archivierte E-Mails (`/dokumente/emails`).
- Klassifizierungs-Selects sollen DB-basierte Dokumenttypen abbilden statt statischer Liste.
- `Ersthelferbescheinigung` muss sicher in `document_types` vorhanden und im UI auswählbar sein.
- Nach Umsetzung definierter Restart + Smoke-Flow.

## Freigegebener Scope

- Geschützte Shared-Dateien explizit freigegeben:
  - [frontend/src/app/router.jsx](frontend/src/app/router.jsx)
  - [frontend/src/app/navigation.js](frontend/src/app/navigation.js)
- Feature-Dateien:
  - [frontend/src/pages/EmailImportWizardPage.jsx](frontend/src/pages/EmailImportWizardPage.jsx)
  - [frontend/src/lib/api.js](frontend/src/lib/api.js)
  - [backend/app/api/routes/mail_stage.py](backend/app/api/routes/mail_stage.py)
  - [backend/app/schemas/email_stage.py](backend/app/schemas/email_stage.py)
  - [backend/app/services/email_stage.py](backend/app/services/email_stage.py)
  - [backend/app/api/routes/documents.py](backend/app/api/routes/documents.py)
  - [backend/app/models/_base.py](backend/app/models/_base.py)
  - [backend/app/seed/seed.py](backend/app/seed/seed.py)
  - [backend/alembic/versions/0020_first_aid_certificate_enum.py](backend/alembic/versions/0020_first_aid_certificate_enum.py)

## Paket A — Dokumente-Route für E-Mails

- Neue Frontend-Seite `DocumentsEmailsPage` für archivierte/klassifizierte E-Mails.
- Route hinzufügen:
  - `path: 'dokumente/emails'` in [frontend/src/app/router.jsx](frontend/src/app/router.jsx).
- Navigation ergänzen in [frontend/src/app/navigation.js](frontend/src/app/navigation.js) unter Dokumente.
- Datenquelle der Seite: `GET /mail-stage/archive` via [frontend/src/lib/api.js](frontend/src/lib/api.js).
- Spalten: Datum, Absender, Betreff, Klassifizierung, Entität, Status, ggf. Rechnung-Metadaten-Hinweis.

## Paket B — Dokumenttyp-Select dynamisch aus DB

- In der Klassifizierung (`EmailImportWizardPage`) statische `CLASSIFICATION_OPTIONS` durch DB-getriebene Liste ergänzen/ersetzen.
- Quelle: `GET /documents/document-types`.
- Mapping-Regel:
  - bestehende Workflow-Klassen (z. B. `eingangsrechnung_*`, `mahnungseingang`) bleiben als Workflow-Ebene erhalten,
  - zusätzlicher Select `Dokumenttyp` zeigt DB-`document_types` (inkl. Ersthelfer).
- Bei Übernahme/Viewer-Formular wird `document_type_code` explizit gespeichert und in Invoice-/Dokument-Logik verwendet.

## Paket B2 — Verträge als expliziter Klassifizierungs-/Dokumenttyp

- `Verträge` als klarer Pfad im Klassifizierungs-Flow:
  - Prüfung, dass DB-Typ `contract` in UI-Selects sichtbar ist.
  - Mapping-Regeln ergänzen, damit Vertragsdokumente nicht in Rechnungs-/Stundenzettelpfade rutschen.
  - Commit-Ziel: bleibt in `documents` (wie von dir gewünscht), nicht in `documents_invoices`.

## Paket C — Ersthelferbescheinigung absichern

- Prüfen und fixieren, dass `first_aid_certificate` in allen Schichten konsistent ist:
  - Enum [backend/app/models/_base.py](backend/app/models/_base.py)
  - Seed [backend/app/seed/seed.py](backend/app/seed/seed.py)
  - Migration [backend/alembic/versions/0020_first_aid_certificate_enum.py](backend/alembic/versions/0020_first_aid_certificate_enum.py)
- Falls DB-Umgebung hinterherhinkt: `alembic upgrade head` + Seed-Run in Runbook.

## Paket D — Klassifizierungsliste und Sichtbarkeit

- Sicherstellen: bestätigte/übernommene E-Mails sind nicht mehr in Stage-Liste, sondern in Archiv-Liste.
- Endpoint-/UI-Filter standardisieren:
  - Stage-Seite zeigt nur `processing_state=staged` per Default.
  - Dokumente-E-Mail-Seite zeigt `matched_confirmed/committed`.
- Batch-Commit/Confirm UX klarziehen:
  - Nach erfolgreichem Commit/Confirm verschwindet der Eintrag sofort aus Stage.
  - Sichtbarer Hinweis auf den Übergang in Archivliste (`/dokumente/emails`).

## Paket E — Zeilenklick = Anhänge + Preview automatisch

- In [frontend/src/pages/EmailImportWizardPage.jsx](frontend/src/pages/EmailImportWizardPage.jsx):
  - Beim Klick auf eine Tabellenzeile wird der Row-Detailbereich geöffnet.
  - Anhänge für genau diese Zeile werden ohne separaten Anhang-Button geladen und angezeigt.
  - Für den ersten Anhang wird automatisch eine Preview initialisiert (PDF/IMG), damit kein zweiter Klick nötig ist.
  - Der bisherige Extra-Klick „Anhänge öffnen“ entfällt als Pflichtaktion.
- Performance/Sicherheit:
  - Lazy loading nur für die aktuell geöffnete Zeile.
  - Bei Zeilenwechsel Cleanup von Blob-URLs und Reset des Preview-States.
- Fallback:
  - Wenn keine Anhänge vorhanden sind, klare Empty-State-Meldung direkt im geöffneten Zeilenbereich.

## Paket F — Viewer Auto-OCR + Übersetzung + Klassifizierungshilfe

- Ziel in [frontend/src/pages/EmailImportWizardPage.jsx](frontend/src/pages/EmailImportWizardPage.jsx):
  - Beim Öffnen/Preview eines Attachments wird OCR-Verarbeitung automatisch angestoßen (falls noch nicht vorhanden/veraltet).
  - Viewer zeigt OCR-Originaltext + Übersetzung (DE) ohne manuelles Nachtriggern.
  - Darunter Klassifizierungsvorschlag (Dokumenttyp + Confidence + Gründe) als editierbare Übernahmefelder.
- Backend-Erweiterung in [backend/app/services/email_stage.py](backend/app/services/email_stage.py), [backend/app/api/routes/mail_stage.py](backend/app/api/routes/mail_stage.py), [backend/app/schemas/email_stage.py](backend/app/schemas/email_stage.py):
  - Endpoint: `POST /mail-stage/attachments/{id}/analyze` (idempotent, queued/processing/done).
  - Antwortmodell enthält: `ocr_status`, `ocr_text`, `translation_text_de`, `classification_hint`, `confidence`, `flags`.
  - Reuse vorhandener OCR-/Feature-Pipeline, aber pro Attachment direkt triggerbar aus dem Viewer.
- Betriebslogik für große Mengen (300+):
  - Auto-Analyze nur für aktuell geöffnete Preview + optionale Batch-Analyze für selektierte Rows.
  - Sichtbarer Status (`queued`, `processing`, `done`, `failed`) pro Attachment.
  - Retry-Button bei Fehlern.
- Commit-Blocker-Regel:
  - Für dokumenttyp-relevante Klassen darf Commit nur erfolgen, wenn OCR/Übersetzung mindestens `done` oder explizit „manuell bestätigen“ gesetzt ist.
  - Ziel: weniger Blind-Commit, trotzdem kein kompletter Workflow-Stopp.

## Paket G — Auto-OCR bei leerem Text + Re-Klassifizierung

- Trigger-Regel in der Klassifizierungsliste:
  - Wenn Attachment `text_is_empty=true` oder `ocr_text` fehlt, OCR automatisch einreihen.
  - Status sichtbar pro Zeile (`queued/processing/done/failed`).
- Länger laufender Gesamt-Run:
  - Backend-Job für „Bulk OCR + Reclassify“ über alle offenen Stage-Items.
  - Job ist resumable und liefert Fortschritt (processed/failed/remaining).
- Ergebnis:
  - Nach Joblauf automatische Aktualisierung von `classification_hint`, Matching-Reasons und Vorschlagsfeldern.

## Paket H — XLS/XLSX Vorschau + Download

- Aktuelle Einschränkung aufnehmen:
  - Für `other`-Dateien gibt es keinen echten Inline-Viewer; Browser öffnet Blob/Downloadverhalten abhängig vom MIME-Typ.
- Zielbild:
  - Für XLS/XLSX tabellarische Read-only Vorschau (erste Sheets/Zeilen) im Viewer.
  - Zusätzlich robuster Download-Button über expliziten Backend-Endpunkt mit Dateinamen (`Content-Disposition`), nicht nur Blob-URL.
- Fallback:
  - Wenn Parsing fehlschlägt, klare Meldung + Download weiterhin möglich.

## Paket I — Stundenzettel-Domain (Konzept + Vorbereitung)

- Vorgabe übernehmen:
  - Rechnungen und Verträge bleiben in `documents`/Invoice-Domain.
  - Stundenzettel erhalten eigene Behandlung mit eigenem Statuspfad und gehen nicht in Rechnungslisten auf.
- Konzept-Deliverable:
  - Entitätsvorschlag `documents_timesheets` (oder Anbindung an bestehende `customer_timesheet_entries` / `subcontractor_invoice_entries` je nach Datenherkunft).
  - Felder/Statuskette für Importquelle (PDF/XLS), Prüfung, Freigabe, Übergabe in Abrechnung.
  - Entscheidung, wie XLS-basierte Stundennachweise extrahiert und validiert werden.

## Server-Start / Restart Runbook

```mermaid
flowchart TD
  migrate[alembic upgrade head] --> seed[seed document_types/users]
  seed --> restart[restart_servers.py]
  restart --> health[health checks]
  health --> smoke[frontend + API smoke]
```

- Reihenfolge:
  1. Migrationen: `backend/.venv/bin/alembic upgrade head`
  2. Seed: `backend/.venv/bin/python -m app.seed.seed`
  3. Neustart: `python3 /root/askb/backend/restart_servers.py`
  4. Checks: `/health`, `/mail-stage/archive`, `/documents/document-types`, UI-Routen.

## Abnahmekriterien

- Menüpunkt unter Dokumente zeigt neue Seite `/dokumente/emails`.
- Seite listet klassifizierte/archivierte E-Mails stabil.
- Klassifizierung nutzt DB-Dokumenttypen sichtbar im Select.
- `Ersthelferbescheinigung` ist im Select verfügbar.
- Stage-Liste zeigt keine bereits bestätigten/archivierten E-Mails.
- In der Klassifizierung gilt: Zeile klicken zeigt Anhänge + Preview sofort, ohne zusätzlichen Klick auf Anhang-Button.
- Viewer zeigt automatisch OCR + Übersetzung + Klassifizierungshinweis pro Dokument oder klaren Processing-/Fehlerstatus.
- Für commit-relevante Dokumente ist ersichtlich, ob OCR/Übersetzung für belastbares Matching vorliegt.
- Dokumenttyp `contract` ist sichtbar und wird korrekt von Rechnungs-/Stundenzettelpfaden abgegrenzt.
- Leere/fehlende Texte triggern automatisch OCR; Bulk-Reklassifizierung kann für große Mengen gestartet werden.
- XLS/XLSX sind entweder inline vorschaufähig oder zuverlässig per gesichertem Download verfügbar.
- Stundenzettel-Datenkonzept ist als eigenes Paket spezifiziert und für Umsetzung vorbereitet.
- Restart-Runbook läuft ohne Fehler, Health + Smoke grün.