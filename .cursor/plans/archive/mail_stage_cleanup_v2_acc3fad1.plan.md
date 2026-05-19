---
name: Mail Stage Cleanup V2
overview: "Detailplan für die unsauberen Restpunkte: Lieferanten-/Firmenstammdaten, Rechnungsliste-UX, Klassifizierungsstabilität, Prompt/Heuristik-Fixes, per-Dokument-Mandantenmodell und datenhaltige Script-Läufe (inkl. Anthez/Exentec/IASP)."
todos: []
isProject: false
---

# Mail-Stage Cleanup V2 Detailplan

## Ziel und verbindliche Leitplanken
- Umsetzung bleibt **add-only** (nur ergänzen, keine Lösch-/Umbauaktionen an bestehenden Kernpfaden).
- Mandantenmodell wird gemäß Entscheidung **pro Dokument** umgesetzt (kein globaler Session-Switch).
- Datenaufgaben werden über **`backend/scripts/*`** umgesetzt und im Lauf ausgeführt (inkl. Web-Recherche für Anthez/Exentec).

## Fokus 1: Lieferantenstruktur auf Contractor-Niveau + Anthez-Fix
- Backend-Supplier-Struktur erweitern in [backend/app/models/supplier.py](/root/askb/backend/app/models/supplier.py) um strukturierte Felder analog Contractor-Basis:
  - `first_name`, `phone`, `street`, `house_number`, `postal_code`, `city`, `country`, optional `tax_id`.
- API/Schemas ergänzen:
  - [backend/app/schemas/supplier.py](/root/askb/backend/app/schemas/supplier.py)
  - [backend/app/api/routes/suppliers.py](/root/askb/backend/app/api/routes/suppliers.py)
- Mail-Stage Entity-Create-Pfad korrigieren in [backend/app/services/email_stage.py](/root/askb/backend/app/services/email_stage.py):
  - `create_lieferant` übernimmt strukturierte Felder aus Suggestion/Payload statt nur `name/email/notes`.
- Frontend-Liste/Forms angleichen in [frontend/src/pages/SuppliersPage.jsx](/root/askb/frontend/src/pages/SuppliersPage.jsx):
  - strukturierte Anzeige + editierbare Felder statt Freitext-only Notes.
- Scriptlauf für „Anthez Fotografie“:
  - Neues Skript in [backend/scripts/supplier_enrichment.py](/root/askb/backend/scripts/supplier_enrichment.py).
  - Datenquellen: referenzierte Stage-Dokumente/E-Mails + Web-Recherche.
  - Ausgabe: strukturierte Felder befüllen, Sources im `notes`-Audit anhängen (mit Timestamp).

## Fokus 2: Firmenliste bereinigen + Exentec-Rechercheworkflow
- UI-Änderungen in [frontend/src/pages/CustomersPage.jsx](/root/askb/frontend/src/pages/CustomersPage.jsx):
  - Ansprechpartner-Hinzufügen-Form standardmäßig **hidden/collapsible**.
  - Adressanzeige ohne Präfixe wie „Straße:“, stattdessen natürliche Zeilen.
- Exentec-Recherche als **einmalige Datenpflege**, nicht als App-Funktion:
  - Skript in [backend/scripts/customer_notes_shortlist.py](/root/askb/backend/scripts/customer_notes_shortlist.py).
  - Web-Recherche durchführen, Shortlist in Kunden-Notizen eintragen (Audit-Tag `source=web_research_shortlist`).

## Fokus 3: Rechnungsliste ausklappbar + Preview + volles Edit-Form
- Erweiterung in [frontend/src/pages/DocumentsInvoicesPage.jsx](/root/askb/frontend/src/pages/DocumentsInvoicesPage.jsx):
  - ausklappbare Zeilen pro Rechnung,
  - direktes Dokument-Preview im Expand (Blob/iframe über `document_id`),
  - in collapsed view zusätzlich `invoice_date` anzeigen,
  - Spaltenfilter (serverseitige Query-Params + clientseitige Quickfilter kombinieren).
- Separates Rechnungsformular (nicht Klassifizierungsformular) in derselben Page:
  - eigener Drawer/Modal mit allen Rechnungsfeldern (23+ Felder inkl. Beträge/Adresse/Datum/Steuerlogik),
  - speichern via `documentsApi.upsertInvoice`.
- API-Client ggf. erweitern in [frontend/src/lib/api.js](/root/askb/frontend/src/lib/api.js), falls zusätzliche Filter-Params/Preview-Helfer nötig sind.

## Fokus 4: Klassifizierungsliste Stabilität + Prozessbalken
- Anpassung in [frontend/src/pages/EmailImportWizardPage.jsx](/root/askb/frontend/src/pages/EmailImportWizardPage.jsx):
  - Prozessbalken farblich konsistent pro Status (running/review/done/failed),
  - persistente Detailanzeige aus Timeline/DB fallback, damit Status nicht „verschwindet“.
- Backend-Stabilität in [backend/app/services/email_stage.py](/root/askb/backend/app/services/email_stage.py):
  - Bulk-Reklassifizierung in Chunk-Commits/kurzen Transaktionen, um lange Blockierphasen zu vermeiden,
  - zusätzliche Laufzeit-Telemetrie für Analyze/Bulk/Timeout-Pfade.

## Fokus 5: Promptdesign + Heuristik gegen Fehlbelegungen
- Erweiterung in [backend/app/services/email_stage.py](/root/askb/backend/app/services/email_stage.py):
  - `_extract_invoice_party_fields` Stop-Tokens um Zahlungsblöcke (`Zahlungsart`, `Zahlungsbedingungen`, `Überweisung`) ergänzen,
  - `_sanitize_company_candidate` um Payment/Legal-Satz-Patterns erweitern,
  - LLM-Prompt-Constraints: Company-Felder dürfen keine Zahlungs-/Steuerfließsätze enthalten, sonst `null`.
- Ziel: Fälle wie „Sender Company = Zahlungsart: Überweisung“ zuverlässig verhindern.

## Fokus 6: IASP-Mandant + Subunternehmer anlegen und dokumentbezogen zuordnen
- Datenanlage per Script (ausführen im Lauf):
  - [backend/scripts/bootstrap_iasp_entities.py](/root/askb/backend/scripts/bootstrap_iasp_entities.py)
  - legt Mandant `IASP SPÓŁKA Z OGRANICZONĄ ODPOWIEDZIALNOŚCIĄ` mit gelieferten Stammdaten an,
  - legt benötigte Subunternehmer-Einträge an bzw. linkt vorhandene.
- Per-Dokument-Mandantenzuordnung:
  - Prüfen und ergänzen der Spalten in [backend/app/models/document_invoice.py](/root/askb/backend/app/models/document_invoice.py) und [backend/app/models/documents_email.py](/root/askb/backend/app/models/documents_email.py),
  - falls fehlend: additive Migration + Felder `mandant_id`/`mandant_contact_id` (nullable, indexed),
  - Resolver/Upsert-Pfade so erweitern, dass Zuordnung pro Rechnung/Email-Record separat gesetzt wird.

## Fokus 7: „Dokumente können nicht geladen werden während Batch läuft“
- Backend:
  - Analyse- und Reklassifizierungspfade auf kurze Commit-Intervalle umstellen,
  - Queue-Drain mit kleinen Batches weiterführen,
  - Endpoint-Metriken für Langläufer ergänzen.
- Frontend:
  - Dokument-Preview/Attachment-Queries mit Retry-Strategie und klaren Busy-Indikatoren,
  - bei laufendem Bulk automatische Analyze-Trigger drosseln.

## Ablauf- und Datenfluss für per-Dokument-Mandant
```mermaid
flowchart TD
    stageItem[StageItem] --> attachmentAnalyze[AttachmentAnalyze]
    attachmentAnalyze --> invoicePreview[InvoicePreviewAndFields]
    invoicePreview --> invoiceUpsert[DocumentsInvoiceUpsert]
    invoiceUpsert --> mandantResolve[ResolveMandantPerDocument]
    mandantResolve --> docInvoiceLink[SetMandantIdOnInvoice]
    mandantResolve --> docEmailLink[SetMandantIdOnEmailProjection]
    docInvoiceLink --> uiLists[InvoiceAndClassificationLists]
    docEmailLink --> uiLists
```

## Reihenfolge der Umsetzung
1. Supplier-Datenmodell/API/UI + `create_lieferant` Fix.
2. Prompt/Heuristik-Paket gegen Payment-Fehlbelegung.
3. Rechnungsliste-Expand/Preview/Edit + Filter + Rechnungsdatum.
4. Klassifizierungs-Balken + Stabilitäts/Chunk-Commit-Fixes.
5. Mandant-per-Dokument Spaltenprüfung + ggf. Migration + Resolver.
6. Scripts-Ordner anlegen und drei Daten-Skripte ausführen:
   - `supplier_enrichment.py` (Anthez),
   - `customer_notes_shortlist.py` (Exentec),
   - `bootstrap_iasp_entities.py` (IASP + SU).
7. End-to-End Repro-Run und gezielte Abnahmefälle.

## Abnahmekriterien
- Lieferantenliste nutzt strukturierte Felder; Anthez-Eintrag ist vollständig aus Referenzen/Web angereichert.
- Firmenliste: Ansprechpartner-Form hidden, Adresse ohne Feldpräfixe.
- Rechnungsliste: expandierbar, Preview direkt im Expand, separates Edit-Form, `invoice_date` sichtbar, Spaltenfilter aktiv.
- Klassifizierungsliste: farbiger Prozessbalken stabil, keine scheinbar verlorenen Prozessstände.
- Sender-Company-Fehler durch Zahlungsart-Text reproduzierbar abgefangen.
- IASP Mandant + SU angelegt; Mandantenzuordnung pro Dokument in `documents_invoices`/`documents_email` nachweisbar.
- Während laufendem Batch keine anhaltenden „Dokumente laden“-Ausfälle durch lange Blockierpfade.