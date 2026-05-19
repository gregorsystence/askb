---
name: Mailklassifizierung DocType Sync
overview: Stellt die Mail-Klassifizierung auf `document_types` um, setzt Batch-Limit auf 100, priorisiert dokumentbasiertes Matching und ergänzt eine farbige Speicherkonzept-Anzeige pro Dokumenttyp.
todos:
  - id: doc-types-select-only
    content: Klassifizierungsselect vollständig auf DB-document_types umstellen.
    status: completed
  - id: matching-priority-doc-first
    content: Matching-Priorität auf Document-Hash/Bestand vor OCR/Entity-Logik fest verdrahten.
    status: completed
  - id: batch-max-100
    content: Batch-Limits in API und UI auf maximal 100 setzen.
    status: completed
  - id: storage-concept-color-badge
    content: Farbige Speicherkonzept-Badges pro Dokumenttyp in der Klassifizierungstabelle ergänzen.
    status: completed
  - id: smoke-verify-mail-classification
    content: Smoke-Checks für Select, Matching-Reasons, Batch-Limit und Badge-Anzeige durchführen.
    status: completed
isProject: false
---

# Mailklassifizierung mit DocumentTypes und Matching-Priorität

## Ziel

- `Klassifizierung` in der Mailliste nutzt ausschließlich `document_types` aus der DB.
- Matching priorisiert vorhandene Dokumenttreffer (Hash/Bestand) und danach saubere Dokumentklassifizierung.
- Batch-Verarbeitung ist hart auf max. 100 Mails begrenzt.
- In der Klassifizierungstabelle wird mit **Farbmarke** angezeigt, ob für den Dokumenttyp ein Speicherkonzept vorhanden ist (z. B. Scheine via SharePoint-Import).

## Festgelegte Entscheidungen

- Select-Modus: **`Klassifizierung` komplett durch `document_types` ersetzen**.
- Speicherkonzept-Anzeige: **in der Tabelle als farbiger Marker/Badge**.

## Scope (konkret)

- Frontend:
  - [frontend/src/pages/EmailImportWizardPage.jsx](frontend/src/pages/EmailImportWizardPage.jsx)
  - [frontend/src/lib/api.js](frontend/src/lib/api.js)
- Backend API/Schema/Service:
  - [backend/app/api/routes/mail_stage.py](backend/app/api/routes/mail_stage.py)
  - [backend/app/schemas/email_stage.py](backend/app/schemas/email_stage.py)
  - [backend/app/services/email_stage.py](backend/app/services/email_stage.py)
- Dokumenttyp-/Konzept-Quelle:
  - [backend/app/api/routes/documents.py](backend/app/api/routes/documents.py)
  - [backend/app/services/document_import.py](backend/app/services/document_import.py)

## Umsetzungspakete

### Paket A - Klassifizierung auf `document_types` umstellen

- Statisches `CLASSIFICATION_OPTIONS` aus der Mailseite entfernen.
- Beim Laden der Seite `GET /documents/document-types` nutzen und Select daraus aufbauen.
- Persistenz im Mail-Stage so anpassen, dass der gewählte DB-Dokumenttyp als eigener Wert gespeichert wird (oder klar gemappt wird), statt alter fixer Mail-Klassenwerte.

### Paket B - Matching-Prio auf Dokumenttreffer

- Reihenfolge in Matchinglogik explizit machen:
  1. **existing_document/hash match** (höchste Priorität)
  2. OCR/Feature-gestützte Dokumentklassifizierung
  3. Entitäts-/Namens-/E-Mail-Matching
- Matching-Reasons im Response so erweitern, dass die Priorität transparent sichtbar ist.

### Paket C - Batch-Limit 100

- Alle batch-relevanten Endpunkte/Mutationen auf max. 100 begrenzen (serverseitig hart, UI-seitig entsprechend validiert).
- UI-Hinweis ergänzen: „Maximal 100 Mails pro Batch“.

### Paket D - Speicherkonzept-Farbmarke in Tabelle

- Pro Zeile aus Dokumenttyp ableiten, ob Speicherkonzept vorhanden ist.
- Badge mit drei Zuständen:
  - `green`: Speicherkonzept vorhanden/produktiv
  - `yellow`: teilw. vorhanden / Übergang
  - `red`: kein Speicherkonzept
- Initiale Regelbasis aus bestehender Logik (z. B. Scheine/SharePoint-Import) in Backend bereitstellen, damit Frontend nur rendert.

## Datenfluss

```mermaid
flowchart TD
  loadDocTypes[LoadDocumentTypes] --> classifySelect[ClassificationSelectFromDB]
  classifySelect --> saveStageItem[SaveStageItemDocType]
  saveStageItem --> matchHash[MatchExistingDocumentHash]
  matchHash --> matchOcr[MatchByOCRAndDocClass]
  matchOcr --> matchEntity[MatchEntitySignals]
  matchEntity --> batchProcess[BatchProcessMax100]
  batchProcess --> storageBadge[RenderStorageConceptBadge]
```

## Abnahmekriterien

- `Klassifizierung`-Select zeigt nur DB-`document_types`.
- Matching priorisiert nachweislich Dokumenttreffer vor restlicher Heuristik.
- Batch über >100 wird serverseitig abgelehnt und UI-seitig verhindert.
- Tabelle zeigt farbigen Speicherkonzept-Status je Dokumenttyp.
- Scheine erscheinen mit „Konzept vorhanden“-Markierung entsprechend bestehendem Importpfad.