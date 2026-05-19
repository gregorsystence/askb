---
name: Inbox Klassifizierung + Invoice Domain
overview: Konzept- und Umsetzungsplan für stärkere Klassifizierung, Move von gematchten E-Mails in eine E-Mail-Liste, neue Rechnungs-Fachdomain `documents_invoices` und übernehmbare Stammdaten-/Viewer-Formulare in der Inbox-Klassifizierung.
todos: []
isProject: false
---

# Inbox Klassifizierung + Invoice Domain Plan

## Zielbild

- Gematchte/übernommene E-Mails sollen aus der Klassifizierungsliste verschwinden und in eine eigene E-Mail-Liste (Archiv/Arbeitsliste) wechseln.
- Klassifizierung soll deutlich stärker werden (Mailtext, Signatur, OCR, Absender-/Empfängerfelder) und übernehmbare Stammdatenvorschläge anzeigen.
- Rechnungen erhalten eine eigene Fachdomain-Tabelle `documents_invoices` (Hybrid-Modell), während `documents` als Datei-/Viewer-Anker bestehen bleibt.

## Architekturentscheidung (festgelegt)

- Verbindlich: **Hybrid-Modell**
  - `documents` bleibt zentrale Dateiablage/Viewer-Referenz.
  - Neue Tabelle `documents_invoices` für Rechnungs-Fachdaten.
  - Verknüpfung: `documents_invoices.document_id -> documents.id` (1:1 für Rechnungsdokumente).

## Geplanter Scope

- Freigegeben durch Auswahl: Rechnungs-Domain-Backend.
- Für vollständige Zielerreichung im gleichen Paket werden zusätzlich eingeplant (als erforderlicher Scope):
  - `[frontend/src/pages/EmailImportWizardPage.jsx](frontend/src/pages/EmailImportWizardPage.jsx)`
  - `[frontend/src/lib/api.js](frontend/src/lib/api.js)`
  - `[backend/app/api/routes/mail_stage.py](backend/app/api/routes/mail_stage.py)`
  - `[backend/app/services/email_stage.py](backend/app/services/email_stage.py)`
  - `[backend/app/schemas/email_stage.py](backend/app/schemas/email_stage.py)`
  - `[backend/app/models/mail_storage.py](backend/app/models/mail_storage.py)`
  - plus neue Invoice-Domain-Dateien (Model/Migration/Service/Route)

## 1) E-Mail-Liste statt Klassifizierungsliste (Move-Flow)

- Status-/Zustandsmodell in Mail-Stage präzisieren:
  - `staged` = in Klassifizierungsliste sichtbar.
  - `matched_confirmed`/`committed` = nicht mehr in Klassifizierungsliste, stattdessen E-Mail-Liste.
- Klassifizierungsliste-Query (`/mail-stage/items`) standardmäßig nur `processing_state=staged`.
- Beim Confirm/Batch-Confirm:
  - Entity-Link validieren,
  - strukturierte Klassifizierungsdaten persistieren,
  - in Zieltabelle für E-Mail-Liste schreiben/updaten,
  - aus Stage-Liste ausblenden.
- E-Mail-Liste-Endpoint ergänzen (Mail-Archiv inkl. Filter nach Klasse/Entität/Rechnungsstatus).

## 2) Neue Fachdomain `documents_invoices`

Neue Tabelle (MVP nach deiner Vorgabe, SQLA + Alembic):

- `id`
- `document_id` (FK auf `documents.id`, unique)
- `sender_type` (`lieferant|subunternehmer|mandant`)
- `invoice_type` (`incoming|outgoing`)
- `paid_status`
- `value_euro`
- `invoice_date`
- `invoice_nr`
- Senderfelder: `sender_name`, `sender_firstname`, `sender_company`, `sender_street`, `sender_hausnr`, `sender_plz`, `sender_city`, `sender_country`, `sender_email`
- Empfängerfelder: `recipient_name`, `recipient_firstname`, `recipient_company`, `recipient_street`, `recipient_hausnr`, `recipient_plz`, `recipient_city`, `recipient_country`

Umsetzungsschritte:

- Neues Model + Migration.
- Service für Upsert aus Klassifizierung/Viewer.
- API-Route für Lesen/Schreiben von Invoice-Metadaten.
- Bei `document_type` Rechnung automatische Anlage/Verknüpfung in `documents_invoices`.

## 3) Mehr Intelligenz in Klassifizierung/Matching

Erweiterung der Extraktion in Mail-Stage:

- Quellen kombinieren:
  - `subject`, `body_preview`, `signature_text`, `ocr_text` der Attachments, bestehende Stammdatenbanken (Supplier/Contractor/Customer/Mandant).
- Strukturierte Kontakt-/Adress-Extraktion:
  - Name, Firma, Straße, Hausnr, PLZ, Ort, Land, E-Mail, optional Telefon/NIP.
- Matching-Scoring mit nachvollziehbaren `reasons`:
  - exakte E-Mail-Treffer,
  - Firmen-/Namensnähe,
  - Rechnungsindikatoren (invoice_nr, Betrag, Datum),
  - Dokumenthash-Hits.
- Übernahmevorschläge für `create_subunternehmer|create_lieferant|create_kunde|create_mandant` als editierbare Felder bereitstellen.

## 4) UI-Konzept: Zeilenformular + Viewer-Klassifizierungsformular

In Inbox-Klassifizierung (`EmailImportWizardPage`):

- Pro Zeile bei `Create Lieferant` (analog SharePoint-Ansatz) ein Formular/Drawer:
  - Prefill aus extrahierten Daten,
  - editierbar vor Speichern,
  - Duplikatprüfung + Option „bestehenden Datensatz verknüpfen“.
- Gleicher Mechanismus für `Subunternehmer`, `Kunde`, `Mandant`.
- Im Dokument-Viewer zusätzliche Klassifizierungsspalte/Form:
  - Rechnungsfelder editierbar,
  - „Übernehmen“ schreibt in `documents_invoices` + aktualisiert Matching-Kontext.

## 5) Datenfluss

```mermaid
flowchart TD
  stageList[StageListStaged] --> confirmFlow[ConfirmOrBatchConfirm]
  confirmFlow --> extractStruct[ExtractStructuredFields]
  extractStruct --> entityLink[LinkOrCreateEntity]
  entityLink --> saveMail[UpsertMailStorageEntry]
  saveMail --> invoiceUpsert[UpsertDocumentsInvoicesWhenInvoice]
  invoiceUpsert --> archiveList[EmailArchiveList]
```

## 6) Pakete (reviewbar)

- Paket A: Invoice-Domain Backend
  - Modell, Migration, Service, API, Tests.
- Paket B: Move-Flow Stage -> E-Mail-Liste
  - Confirm/Batch-Confirm + Archivliste + Sichtbarkeitsregeln.
- Paket C: Inbox-UI Formulare + Viewer-Klassifizierungsformular
  - Create-Lieferant/Subunternehmer/Kunde/Mandant mit übernehmbaren Feldern.
- Paket D: Klassifizierungsintelligenz
  - Extract/Score-Verbesserungen, Gründe/Transparenz, Feintuning.

## 7) Abnahmekriterien

- Gematchte/übernommene E-Mails verschwinden aus der Klassifizierungsliste und erscheinen in E-Mail-Liste.
- `documents_invoices` ist produktiv nutzbar und mit `documents` verknüpft.
- Für `Create Lieferant` (und analog weitere Entitäten) gibt es ein editierbares Übernahmeformular.
- Viewer enthält Klassifizierungsspalte mit übernehmbaren Formularfeldern.
- Matching nutzt Mailtext + OCR + bestehende Stammdatentabellen und liefert nachvollziehbare Gründe.