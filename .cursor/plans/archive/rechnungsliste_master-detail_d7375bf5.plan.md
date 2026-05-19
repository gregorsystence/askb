---
name: Rechnungsliste Master-Detail
overview: "Die Rechnungsseite wird auf ein festes Zwei-Spalten-Layout (Liste + PDF links, editierbare Metadaten rechts) umgestellt. Filter für Vor-/Nachname werden ergänzt – inkl. Zuordnung zum Subunternehmer über `sender_reference_id` wo möglich. Leere Rechnungsdaten werden systematisch geschlossen: Sync aus dem Mail-Stage überträgt künftig `invoice_date`; bestehende Datensätze können per expliziter Aktion (Auswahl/Zeile) aus Dokumenttext nachgezogen werden."
todos:
  - id: backend-invoice-date-pipeline
    content: invoice_date in LLM-Prompt, Takeover, _sync_invoice_documents_from_stage_item; optional Regex-Fallback
    status: pending
  - id: backend-hydrate-endpoint
    content: POST /documents/{document_id}/invoice/hydrate + Service (OCR/Regex/optional LLM), fill_only_missing
    status: pending
  - id: backend-list-filters
    content: "GET /documents/invoices: sender_firstname/sender_lastname + optional JOIN contractors für subunternehmer"
    status: pending
  - id: frontend-master-detail
    content: "DocumentsInvoicesPage: 2-Spalten, Zeilenwahl, PDF links, Metadaten rechts, Click-to-Edit + Enter save, Hydrate-Button"
    status: pending
  - id: frontend-api-hydrate
    content: documentsApi.hydrateInvoice in api.js
    status: pending
isProject: false
---

# Plan: Rechnungsliste, Filter, Master-Detail, Rechnungsdatum

## Ausgangslage

- UI: [frontend/src/pages/DocumentsInvoicesPage.jsx](frontend/src/pages/DocumentsInvoicesPage.jsx) – breite Tabelle, Auf/Zu-Expand mit iframe, separates Modal „Bearbeiten“.
- API: `GET /documents/invoices` in [backend/app/api/routes/documents.py](backend/app/api/routes/documents.py) delegiert an `document_invoices.list_invoice_rows` ([backend/app/services/document_invoices.py](backend/app/services/document_invoices.py)); Filter nur `sender_type`, `classification_status`, `sender_reference_id`, etc.
- **Warum `invoice_date` oft leer:** [`_sync_invoice_documents_from_stage_item`](backend/app/services/email_stage.py) (`default_payload`) setzt **kein** `invoice_date`. Das Invoice-JSON-Prompt in `DOC_TYPE_EXTRACTION_PROMPTS["invoice"]` enthält aktuell **kein** Feld für Ausstellungs-/Rechnungsdatum – daher kommt nichts zuverlässig in die Übernahme.

Du hast gewählt: **Nachziehen nur auf explizite Aktion** (Auswahl/Knopf), nicht bei jedem Listenladen.

---

## 1. Datenfluss (Zielbild)

```mermaid
flowchart LR
  subgraph ui [DocumentsInvoicesPage]
    List[Liste_PDF_links]
    Fields[Metadaten_rechts]
  end
  subgraph api [FastAPI]
    GET[List GET /documents/invoices]
    PATCH[PUT /documents/id/invoice]
    HYDR[POST hydrate missing]
  end
  subgraph db [DB]
    DI[documents_invoices]
    DOC[documents]
    CO[contractors optional join]
  end
  GET --> DI
  GET --> CO
  List --> GET
  Fields --> PATCH
  List -->|select row| HYDR
  HYDR --> DOC
  HYDR --> DI
```

---

## 2. Backend: fehlendes `invoice_date` künftig beim Commit füllen

- **Prompt + Extraktion:** In [backend/app/services/email_stage.py](backend/app/services/email_stage.py) das Invoice-JSON-Contract in `DOC_TYPE_EXTRACTION_PROMPTS["invoice"]` um **`invoice_date`** (ISO `YYYY-MM-DD` oder `null`) ergänzen und in `_llm_invoice_second_pass` / Merge in `build_attachment_invoice_preview` durchreichen (analog zu anderen Betragsfeldern).
- **Takeover:** `_build_takeover_suggestion` um `invoice_date` aus bestem Attachment-Prefill ergänzen (wenn LLM/Typ-Extract liefert).
- **Sync:** In `_sync_invoice_documents_from_stage_item`, `default_payload` um `"invoice_date": suggestion.get("invoice_date")` ergänzen (`_fill_only_missing: True` bleibt, damit manuelle Korrekturen nicht überschrieben werden).

Optional kleine **Regex-Hilfe** (kein LLM): `invoice_date` aus `invoice_text_german` / `ocr_text` nur wenn LLM leer (z. B. Muster „Ausstellungsdatum“, „Data wystawienia“, `dd.mm.yyyy`). Logik in einer kleinen Hilfsfunktion in `email_stage.py` oder `document_invoices.py`, um Duplikate zu vermeiden.

---

## 3. Backend: explizites Nachziehen für bestehende Einträge

- Neuer Endpoint z. B. **`POST /documents/{document_id}/invoice/hydrate`** (in [backend/app/api/routes/documents.py](backend/app/api/routes/documents.py)):
  - Lädt `Document` + `DocumentInvoice`.
  - Wenn `invoice_date` (optional später weitere Felder) fehlt: Textquelle = `DocumentInvoice.invoice_text_german` oder `DocumentInvoice.invoices_text_original` oder `Document.ocr_text` / `Document.translation_text_de` (Prioritätenliste).
  - Zuerst **deterministisch** (Regex / `_coerce_date`), optional **ein** LLM-Call nur wenn Regex nichts findet und `settings.openai_api_key` gesetzt (Temperature 0, kurzer JSON-Snippet).
  - Speichern via `upsert_invoice_by_document_id` mit `_fill_only_missing: True` für die betroffenen Felder.
- Kein automatisches Massenprocessing beim `GET /invoices` (entspricht deiner Entscheidung).

---

## 4. Backend: Filter Subunternehmer Vor-/Nachname

- **`GET /documents/invoices`** erweitern um optionale Query-Parameter, z. B. `sender_firstname`, `sender_lastname` (Substring, case-insensitive) – angewendet auf die Spalten `documents_invoices.sender_firstname`, `documents_invoices.sender_name`.
- Zusätzlich für saubere Suche nach **gematchtem** Subunternehmer: wenn `sender_type=subunternehmer` und `sender_reference_id` gesetzt, optional **`JOIN contractors`** auf `sender_reference_id = contractors.id` und Filter auch auf `contractor_name`, `contractor_first_name` (Spaltennamen aus [backend/app/models/contractor.py](backend/app/models/contractor.py) verifizieren).
- Umsetzung: neue Query-Variante in `list_invoice_rows` (join + where) oder eigene kleine Funktion `list_invoice_rows_with_filters`, damit die bestehende Signatur nicht explodiert.

---

## 5. Frontend: neues Layout & Interaktion

Datei: [frontend/src/pages/DocumentsInvoicesPage.jsx](frontend/src/pages/DocumentsInvoicesPage.jsx)

- **Layout:** Zweispaltig (z. B. `grid` oder `flex`), fixe Höhe viewport-nah:
  - **Links:** kompakte Rechnungsliste (Zeilen klickbar = Auswahl); darunter oder daneben im linken Bereich **PDF iframe** für `documentsApi.fileUrl(selected.document_id)` (aktueller Ansatz wie im Expand bleibt technisch gültig).
  - **Rechts:** strukturierte Blöcke (Absender, Beträge, Steuern, Empfänger, Referenzen) statt einer flachen `INVOICE_FIELD_KEYS`-Wall.
- **Expand „Auf/Zu“ entfernen**; Auswahl ersetzt den Zustand.
- **Modal „Bearbeiten“ entfernen** zugunsten **Click-to-Edit** auf der rechten Seite: Klick auf Wert → lokales `editingField`; `input`/`textarea`; **Enter** → `documentsApi.upsertInvoice(documentId, { [field]: value, _fill_only_missing: false })` nur mit **Whitelist** der erlaubten Keys (kein `id`, kein `document_id` roh mitschicken). Escape bricht ab.
- **Hydrate-Button** pro ausgewählter Zeile (oder in der rechten Detailleiste): `POST .../hydrate` → danach Query invalidieren.

API-Client: [frontend/src/lib/api.js](frontend/src/lib/api.js) um `hydrateInvoice(documentId)` ergänzen.

---

## 6. Router / Navigation

- Route existiert bereits in [frontend/src/app/router.jsx](frontend/src/app/router.jsx) – **keine Änderung nötig**, solange die Seite nur umgebaut wird (AGENTS.md-konform).

---

## 7. Tests / Smoke

- Manuell: Liste laden, Subunternehmer-Filter, Zeile wählen → PDF sichtbar, Feld editieren + Enter → Reload zeigt Wert.
- Hydrate auf Dokument ohne Datum → `invoice_date` gesetzt, zweiter Aufruf ändert nichts (fill-only).
- Neuer Commit aus Mail-Stage: neues Invoice hat `invoice_date` wenn Extraktion liefert.
