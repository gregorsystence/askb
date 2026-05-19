---
name: Stage+Invoice Stabilisierung
overview: Zuerst stabilisieren wir die Staging-Liste (korrekte Labels ohne Duplikate, zuverlässige Dokument-/Hash-Aufschlüsselung, keine Auto-Überschreibung manueller Auswahl). Danach erweitern wir `documents_invoices` um Buchhaltungsbutler-Sync/Push/Verbucht/Bezahlt und schließen mit einem E2E-Einzelmail-Check ab.
todos:
  - id: stage-label-dedupe
    content: Stage-Klassifizierungslabels kanonisieren und Legacy-Duplikate im Select entfernen.
    status: completed
  - id: stage-hash-visibility
    content: Hash-/Dokument-Treffer in Stage zuverlässig ermitteln, persistieren und im UI anzeigen.
    status: completed
  - id: stage-manual-override
    content: Manuelle Select-Änderungen gegen Auto-Recompute absichern (Override-Lock/Reset).
    status: completed
  - id: invoice-bb-migration
    content: documents_invoices per Migration um BB-Sync/Push/Verbucht/Bezahlt-Felder erweitern.
    status: completed
  - id: invoice-bb-api
    content: Document-Invoice Service/API inkl. Push-to-Buchhaltungsbutler implementieren.
    status: completed
  - id: invoice-bb-frontend
    content: Rechnungs-UI um Sync-Spalten und Push-Aktion ergänzen.
    status: completed
  - id: single-mail-e2e-check
    content: Einzelmail-End-to-End bestätigen und Ablage/Invoice/Mail-Archiv fachlich prüfen.
    status: completed
isProject: false
---

# Stage-Liste stabilisieren + Documents-Rechnung erweitern

## Zielbild
- In der Stage-Liste werden pro Dokumenttyp nur noch korrekte Fachbezeichnungen angezeigt (z. B. **Subunternehmerrechnung**) und keine doppelten Legacy/Technik-Labels.
- Dokument-/Hash-Treffer in der Stage-Ansicht sind belastbar sichtbar (kein falsches "keine Dokumente gefunden" bei vorhandenem Match).
- Manuelle Select-Änderungen in der Stage-Liste bleiben bestehen und werden nicht durch Auto-Matching überschrieben.
- `documents_invoices` erhält Buchhaltungsbutler-relevante Synchronisierungsfelder + Push-Workflow + Verbucht/Bezahlt-Status.
- Ein vollständiger Einzelmail-Durchlauf (Bestätigen) wird fachlich gegen Zielpfade/Datensätze verifiziert.

## Block A — Stage-Liste (Priorität 1)
1. **Label-Kanonisierung ohne Duplikate**
   - Backend-Kanonisierung auf effektiven Dokumenttyp-Code konsistent anwenden und Label-Auflösung aus `document_types.label_de` erzwingen.
   - Frontend-Select-Optionen deduplizieren (ein Dokumenttyp = eine sichtbare Option), Legacy-Keys nur intern mappen.
   - Betroffene Stellen: [backend/app/services/email_stage.py](/root/askb/backend/app/services/email_stage.py), [frontend/src/pages/EmailImportWizardPage.jsx](/root/askb/frontend/src/pages/EmailImportWizardPage.jsx).

2. **Dokument-/Hash-Aufschlüsselung robust machen**
   - Hash-Matches nicht nur aus stale `existing_document_id`, sondern live über `Document.content_hash` verifizieren/backfillen.
   - Research-/Detail-Payload so erweitern, dass Treffer/Alternativen sauber sichtbar sind (inkl. Hash/Doc-Referenz).
   - UI-Panel "Datei-Hash Bestand" auf diese belastbare Quelle umstellen.
   - Betroffene Stellen: [backend/app/services/email_stage.py](/root/askb/backend/app/services/email_stage.py), [backend/app/schemas/email_stage.py](/root/askb/backend/app/schemas/email_stage.py), [backend/app/api/routes/mail_stage.py](/root/askb/backend/app/api/routes/mail_stage.py), [frontend/src/pages/EmailImportWizardPage.jsx](/root/askb/frontend/src/pages/EmailImportWizardPage.jsx), [frontend/src/lib/api.js](/root/askb/frontend/src/lib/api.js).

3. **Matching-Override sichern**
   - Manuelle Auswahl (`classification_type`, `entity_kind`, `prematch`, `matching_status`) als Override markieren.
   - Recompute-/Run-Pfade respektieren den Override und überschreiben nicht.
   - Optional: explizite "Auto-Matching erneut anwenden"-Aktion als bewusster Reset.
   - Betroffene Stelle: [backend/app/services/email_stage.py](/root/askb/backend/app/services/email_stage.py).

## Block B — Documents-Rechnung + Buchhaltungsbutler
1. **Datenmodell erweitern**
   - Migration für `documents_invoices` mit Feldern für:
     - BB-Sync-Status
     - letzter Push-Zeitpunkt
     - letzter Push-Fehler
     - externe BB-Referenz
     - Verbucht-Status
     - Bezahlt-Status (konsistent mit bestehender Nutzung)
   - Betroffene Stellen: [backend/alembic/versions](/root/askb/backend/alembic/versions), [backend/app/models/document_invoice.py](/root/askb/backend/app/models/document_invoice.py).

2. **API + Service erweitern**
   - Upsert/List/Detail-Serialisierung um neue Felder ergänzen.
   - Push-Endpoint implementieren (Dokument/Rechnung an Buchhaltungsbutler senden) inkl. Status-/Fehlerpersistenz.
   - Betroffene Stellen: [backend/app/services/document_invoices.py](/root/askb/backend/app/services/document_invoices.py), [backend/app/api/routes/documents.py](/root/askb/backend/app/api/routes/documents.py), [backend/app/services/buchhaltungsbutler.py](/root/askb/backend/app/services/buchhaltungsbutler.py).

3. **Frontend-Spalten/Aktionen ergänzen**
   - In der Rechnungsansicht Spalten für Sync/Push/Verbucht/Bezahlt anzeigen.
   - Aktion "Push to Buchhaltungsbutler" mit UI-Feedback und Refresh.
   - Betroffene Stellen: [frontend/src/lib/api.js](/root/askb/frontend/src/lib/api.js), [frontend/src/pages/DocumentsPage.jsx](/root/askb/frontend/src/pages/DocumentsPage.jsx) (und ggf. Rechnungskontext in [frontend/src/pages/EmailImportWizardPage.jsx](/root/askb/frontend/src/pages/EmailImportWizardPage.jsx)).

## Verifikation (verbindlich)
1. **Stage-UI-Check**
   - Keine doppelten Klassifizierungsoptionen mehr.
   - "Subunternehmerrechnung" erscheint als korrekte Bezeichnung.
   - Select-Änderungen bleiben stabil trotz laufendem Matching.

2. **Hash-/Dokument-Check**
   - Für bekannte Hash-Treffer werden Dokumente in der Stage-Detailansicht angezeigt.
   - Empty-State erscheint nur bei echtem Nicht-Treffer.

3. **Einzelmail-E2E (dein Kernfall)**
   - Eine Mail vollständig klassifizieren und **Bestätigen**.
   - Verifizieren:
     - Ablage in richtigen Rechnungsordner (existiert/ggf. angelegt).
     - Rechnungssatz in `documents_invoices` korrekt angelegt/aktualisiert.
     - E-Mail in Archiv-/Mailbox-Liste mit vollständigen Feldern vorhanden.

4. **Block-B-Fachcheck**
   - Push nach Buchhaltungsbutler setzt Sync-Status + Zeit + Fehler/OK nachvollziehbar.
   - Verbucht/Bezahlt in UI und API konsistent.