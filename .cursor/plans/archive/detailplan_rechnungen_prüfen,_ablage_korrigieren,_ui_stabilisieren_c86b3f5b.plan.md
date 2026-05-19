---
name: "Detailplan: Rechnungen prüfen, Ablage korrigieren, UI stabilisieren"
overview: "Detailplan auf Basis der Ist-Prüfung: aktuelle Dateipfade, Anzeige-Fehlerursachen und Matching/Ablage-Logik werden zuerst verifiziert (DB↔FS), danach wird die Rechnungsablage auf einen flachen `Invoices`-Ordner ohne Hash-Unterordner umgestellt, die Liste als Master-Detail mit Inline-Edit gebaut und fehlende `invoice_date`-Werte per expliziter Prüfen/Nachziehen-Aktion ergänzt."
todos:
  - id: consistency-audit-endpoint
    content: Readonly Konsistenzprüfung DB↔FS für invoices implementieren und Ergebnisformat festlegen
    status: completed
  - id: flat-invoices-storage
    content: Rechnungsablage auf flachen Invoices-Ordner umstellen, Hash-Unterordner entfernen
    status: completed
  - id: standard-filename-policy
    content: Standard-Dateinamensfunktion einführen und bei Commit/Sync anwenden
    status: completed
  - id: invoice-date-fill-pipeline
    content: invoice_date in Extraktion/Takeover/Sync ergänzen
    status: completed
  - id: hydrate-missing-action
    content: Expliziten Hydrate-Endpoint (single optional batch) für fehlende Felder bauen
    status: completed
  - id: ui-master-detail-inline-edit
    content: DocumentsInvoicesPage auf Zeilenklick-Detailansicht + Inline-Edit mit Enter umbauen
    status: completed
  - id: invoice-filename-column
    content: document_file_name in API und Rechnungsliste sichtbar machen
    status: completed
  - id: repair-vs-reset-decision-gate
    content: Vorprüfungsbericht erzeugen und daraus Reparatur- oder Reset-Entscheidung ableiten
    status: completed
isProject: false
---

# Detailplan: Rechnungen prüfen, Ablage korrigieren, UI stabilisieren

## Scope (verbindlich)

- **Erlaubte Dateien (geplant):**
  - Backend:
    - [backend/app/services/email_stage.py](/root/askb/backend/app/services/email_stage.py)
    - [backend/app/services/document_invoices.py](/root/askb/backend/app/services/document_invoices.py)
    - [backend/app/api/routes/documents.py](/root/askb/backend/app/api/routes/documents.py)
    - [backend/app/models/document_invoice.py](/root/askb/backend/app/models/document_invoice.py)
    - neue Migration unter [backend/alembic/versions](/root/askb/backend/alembic/versions)
  - Frontend:
    - [frontend/src/pages/DocumentsInvoicesPage.jsx](/root/askb/frontend/src/pages/DocumentsInvoicesPage.jsx)
    - [frontend/src/lib/api.js](/root/askb/frontend/src/lib/api.js)
- **Explizit blockiert:** Router/Navigation/AppShell/UI-Shared-Components und alle anderen nicht direkt betroffenen Module.

## Vorprüfung (bereits festgestellt)

- Rechnungsdateien werden aktuell in `.../rechnungseingang/<entity>/<ref>/<year>/...` abgelegt, inkl. Hash-Präfix im Dateinamen (Quelle: `_incoming_invoice_document_path` in [backend/app/services/email_stage.py](/root/askb/backend/app/services/email_stage.py)).
- Für die Rechnungsanzeige nutzt die UI `iframe` mit `documentsApi.fileUrl(document_id)` in [frontend/src/pages/DocumentsInvoicesPage.jsx](/root/askb/frontend/src/pages/DocumentsInvoicesPage.jsx).
- Wenn Datei physisch fehlt, liefert `GET /documents/{document_id}/file` hart `404 Document file missing on server` (Quelle: [backend/app/api/routes/documents.py](/root/askb/backend/app/api/routes/documents.py)).
- `invoice_date` bleibt oft leer, weil beim Stage→Invoice-Sync kein `invoice_date` in `default_payload` gesetzt wird (Quelle: `_sync_invoice_documents_from_stage_item` in [backend/app/services/email_stage.py](/root/askb/backend/app/services/email_stage.py)).

## Zielbild

1. **Ablage ohne Hash-Unterordner:** Alle Rechnungen in einem flachen Ordner `.../Invoices`.
2. **Stabile Benennung:** Standardisierter Dateiname aus Rechnungsdatum + Subunternehmer + Dokumenttyp.
3. **UI ohne Auf/Zu-Expander:** Master-Detail, Zeilenklick lädt Dokument links/rechts direkt.
4. **Inline-Edit per Enter:** Feldklick -> Input -> Enter speichert direkt in DB.
5. **Prüf-/Nachzieh-Mechanik auf Knopfdruck:** Fehlende Pflichtfelder (insb. `invoice_date`) nur explizit nachziehen.

## Umsetzungsschritte

### 1) Technische Prüfung DB↔Dateisystem (Pflicht vor Umbau)

- Neuer readonly Diagnose-Endpoint in [backend/app/api/routes/documents.py](/root/askb/backend/app/api/routes/documents.py), z. B. `GET /documents/invoices/consistency`:
  - prüft für Rechnungsrows: `document_id`, `file_path`, Datei existiert, Dateigröße, `content_hash` vorhanden, Duplikatindikatoren.
  - liefert klare Problemklassen: `missing_db_row`, `missing_file`, `orphan_file`, `hash_mismatch`, `ok`.
- Ergebnis dient als Basis für Reparatur oder Hard-Reset-Entscheidung.

### 2) Ablagepfad auf flachen `Invoices`-Ordner umstellen

- In [backend/app/services/email_stage.py](/root/askb/backend/app/services/email_stage.py): `_incoming_invoice_document_path` ersetzen durch Zielordner:
  - `Path(settings.documents_storage_root).parent / "Invoices"`
- Keine entity/year/hash-Unterordner mehr.
- Dateiname künftig aus standardisiertem Schema (siehe Schritt 3).

### 3) Standardisierte Rechnungs-Dateinamen

- Einführung einer zentralen Hilfsfunktion in [backend/app/services/email_stage.py](/root/askb/backend/app/services/email_stage.py):
  - Input: `invoice_date`, `sender_name/company`, `doc_type`.
  - Output: z. B. `YYYY-MM-DD_Subunternehmername_Rechnung.pdf` (sanitized ASCII, Konfliktlösung via Suffix `_01`, `_02` usw.).
- Beim Commit/Sync wird `Document.original_filename` und `Document.file_path` konsistent gesetzt.

### 4) `invoice_date`-Pipeline schließen

- In [backend/app/services/email_stage.py](/root/askb/backend/app/services/email_stage.py):
  - Invoice-Extraktion/Takeover um `invoice_date` erweitern (LLM + deterministischer Fallback).
  - `_sync_invoice_documents_from_stage_item` ergänzt `invoice_date` im `default_payload`.
- In [backend/app/services/document_invoices.py](/root/askb/backend/app/services/document_invoices.py):
  - bestehende `_safe_date`/upsert-Pfade nutzen, nur fehlende Werte füllen bei `_fill_only_missing`.

### 5) Explizite Nachzieh-Logik (wie gewünscht, nicht automatisch pro Listenload)

- Neuer Endpoint in [backend/app/api/routes/documents.py](/root/askb/backend/app/api/routes/documents.py), z. B. `POST /documents/{document_id}/invoice/hydrate-missing`:
  - prüft fehlende Felder (`invoice_date`, optional weitere).
  - versucht Nachziehen aus `invoice_text_german`/`invoices_text_original`/`ocr_text`.
  - speichert nur fehlende Werte (`_fill_only_missing=true`).
- Optional Batch-Variante mit Limit (`POST /documents/invoices/hydrate-missing`) für kontrollierte Korrekturläufe.

### 6) UI Rechnungsliste: Master-Detail + Inline-Edit

- Umbau in [frontend/src/pages/DocumentsInvoicesPage.jsx](/root/askb/frontend/src/pages/DocumentsInvoicesPage.jsx):
  - Entfernen des Expanders „Auf/Zu“.
  - Zeile ist klickbar (`selectedRowId`).
  - Dokumentvorschau fix im Layout sichtbar (ohne Aufklappen).
  - Rechte Detailspalte: Feldklick aktiviert Editor; Enter speichert nur dieses Feld via `documentsApi.upsertInvoice`.
- Filter ergänzen:
  - Subunternehmer Vorname/Nachname (über `sender_firstname`/`sender_name` und falls nötig `sender_reference_id`-basierte Darstellung).
- In [frontend/src/lib/api.js](/root/askb/frontend/src/lib/api.js): API-Methode für `hydrate-missing` ergänzen.

### 7) Dokumentname in Rechnungsansicht sichtbar machen

- `document_filename` in Rechnungsliste anzeigen (für Aufschlüsselung):
  - API-Serializer in [backend/app/api/routes/documents.py](/root/askb/backend/app/api/routes/documents.py) um `document_file_name` erweitern (aus `documents.original_filename` via Join/Mapping).
  - Spalte in [frontend/src/pages/DocumentsInvoicesPage.jsx](/root/askb/frontend/src/pages/DocumentsInvoicesPage.jsx) ergänzen.

### 8) Altbestand: Reparaturpfad vs. Hard-Reset

- Nach Vorprüfung zwei Wege:
  - **Reparatur:** fehlende Dateien re-linken/umziehen, Pfade korrigieren, Felder hydrieren.
  - **Hard-Reset (nur nach expliziter Freigabe):** Rechnungs-Domain-Rows + zugehörige Ziel-Dateien löschen, dann neu aufbauen.
- Empfehlung: Erst Vorprüfung + Reparaturbericht, dann Entscheidung mit Zahlen (wie viele `missing_file`, `orphan_file`, `ok`).

## Abnahmekriterien

- `Invoices`-Ordner existiert und enthält Rechnungen ohne Hash-Unterordner.
- Rechnungsliste zeigt Dokument bei Zeilenklick direkt, ohne Auf/Zu-Expand.
- Inline-Änderung einzelner Felder via Enter aktualisiert DB sofort.
- `invoice_date` wird bei neuen Commits gefüllt; Altbestand kann per explizitem `hydrate` nachgezogen werden.
- Konsistenzprüfung liefert reproduzierbaren Statusbericht (OK/Fehlerklassen).