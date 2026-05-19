---
name: Rechnungs-Ablage und Klassifizierungsfluss sauber trennen
overview: "Empfehlung: eingehende Rechnungsdateien direkt nach erfolgreicher Mail-Klassifizierung als echte Datei (keine Symlinks) nach `datastore/rechnungseingang` verschieben, dabei Mail- und Dokument-Klassifizierung sauber trennen und mit Stage-II-Prüfung im Invoice-Domain absichern."
todos:
  - id: incoming-invoice-storage-trigger
    content: Rechnungsdateien bei Bestätigung physisch nach `datastore/rechnungseingang` ablegen und Document-Pfad konsistent setzen.
    status: pending
  - id: invoice-stage2-model
    content: Stage-II-Klassifizierungsstatus in `documents_invoices` per Migration/Model/API einführen.
    status: pending
  - id: invoice-sender-reference-id
    content: `documents_invoices.sender_reference_id` einführen und je `sender_type` fachlich validieren (Subunternehmer/Lieferant/Kunde).
    status: pending
  - id: viewer-edit-persistence
    content: Viewer-nahe Select-/Textfelder für Dokument/Rechnung robust editierbar machen und speichern.
    status: pending
  - id: stage2-data-propagation
    content: Datenübernahmen in Folgetabellen an Stage-II-Freigabe binden und idempotent ausführen.
    status: pending
  - id: bb-push-gating
    content: Buchhaltungsbutler-Push an Stage-II-`approved` koppeln und Statuspfad verifizieren.
    status: pending
  - id: end-to-end-storage-proof
    content: E2E-Beleglauf mit physischer Dateiablage und vollständiger DB/Archiv-Verifikation durchführen.
    status: pending
isProject: false
---

# Rechnungs-Ablage und Klassifizierungsfluss sauber trennen

## Empfehlung (klar)
- **Trigger:** Bei erfolgreichem `Bestätigen` der Mail (`matched_confirmed`) wird die Rechnungsdatei als **echte Datei** (keine Symlinks) nach `datastore/rechnungseingang/...` verschoben.
- **Trennung der Ebenen:**
  - Mail-Klassifizierung bleibt Stage-Flow (Inbox, Matching, Commit).
  - Dokument-Klassifizierung bekommt eine **Stage-II-Prüfebene** in `documents_invoices` (prüfen/freigeben).
- **Viewer-first:** Dokumenttyp + relevante Rechnungsfelder müssen im Viewer/Detail bearbeitbar bleiben; Änderungen müssen persistieren und bei Bedarf in abhängige Tabellen übernommen werden.

## Zielarchitektur
- `mail_stage` entscheidet, ob es eine eingehende Rechnung ist.
- Beim Bestätigen:
  - Datei physisch in `datastore/rechnungseingang/...`
  - `Document.file_path` auf Zielpfad
  - `documents_invoices`-Datensatz anlegen/aktualisieren
  - `sender_reference_id` passend zu `sender_type` setzen (z. B. Subunternehmer-/Lieferanten-Referenz)
  - Klassifizierungsstatus auf `not_finalized`
- Nach Stage-II-Freigabe:
  - Status `finalized`
  - optionale Datenübernahmen/Verknüpfungen in Folgetabellen
  - BB-Push erst ab `finalized` (empfohlen)

## Umsetzungsblöcke
1. **Storage-Flow umstellen (eingehende Rechnungen)**
   - In [backend/app/services/email_stage.py](/root/askb/backend/app/services/email_stage.py) den Rechnungspfad auf `datastore/rechnungseingang` umstellen.
   - Physisches `copy/move` sicherstellen, keine Symlink-Strategie.
   - `Document.file_path` konsequent auf den Zielpfad setzen.

2. **Stage-II-Felder im Invoice-Domain**
   - Migration + Modell in [backend/alembic/versions](/root/askb/backend/alembic/versions) und [backend/app/models/document_invoice.py](/root/askb/backend/app/models/document_invoice.py):
     - `classification_status` (`not_finalized|finalized`)
     - `classification_status_comment`
     - `classification_status_updated_at`
     - `sender_reference_id` (technische Referenz-ID der Sender-Entität)
   - Service/API in [backend/app/services/document_invoices.py](/root/askb/backend/app/services/document_invoices.py) und [backend/app/api/routes/documents.py](/root/askb/backend/app/api/routes/documents.py) erweitern.

3. **Sender-Referenzvalidierung (fachlich)**
   - `sender_type`-abhängige Validierung einbauen:
     - `subunternehmer` -> Referenz auf Subunternehmer-ID
     - `lieferant` -> Referenz auf Lieferanten-ID
     - `kunde` -> Referenz auf Kunden-ID (falls verwendet)
   - Fehlertexte klar zurückgeben, wenn `sender_reference_id` nicht zum `sender_type` passt.

4. **Viewer-/UI-Bearbeitbarkeit (Select/Textfelder)**
   - In [frontend/src/pages/EmailImportWizardPage.jsx](/root/askb/frontend/src/pages/EmailImportWizardPage.jsx) und [frontend/src/pages/DocumentsPage.jsx](/root/askb/frontend/src/pages/DocumentsPage.jsx):
     - Dokumenttyp-Select + Rechnungsfelder editierbar
     - `sender_type` + `sender_reference_id` editierbar/prüfbar
     - Stage-II-Status sichtbar/änderbar
     - klare Fehlermeldungen bei Persistenzfehlern

5. **Datenübernahmen in Folgetabellen absichern**
   - Bei `classification_status=finalized` definierte Übernahmen ausführen (z. B. Rechnungsmetadaten in Zielobjekte).
   - Änderungen idempotent gestalten (mehrfaches Speichern ohne Dubletten).

6. **Buchhaltungsbutler-Gating**
   - BB-Push nur bei `classification_status=finalized` zulassen.
   - Sync-Status/Fehler wie bereits geplant weiterführen.

7. **Verifikation (verbindlich)**
   - Einzelmail von Stage bis Bestätigung durchlaufen.
   - Prüfen:
     - Datei liegt physisch unter `datastore/rechnungseingang/...`
     - `Document.file_path` zeigt auf diesen Pfad
     - `documents_invoices` enthält `classification_status` (`not_finalized/finalized`) + bearbeitete Felder
     - `sender_type` und `sender_reference_id` sind fachlich konsistent
     - Viewer-Änderungen bleiben erhalten
     - BB-Push blockiert vor Freigabe, erlaubt nach Freigabe

## Hinweis für später (nicht jetzt umsetzen)
- `datastore/rechnungsausgang/...` als getrennte Ausgabepipeline vorbereiten, aber erst aktivieren, wenn ausgehende Rechnungen fachlich freigegeben sind.