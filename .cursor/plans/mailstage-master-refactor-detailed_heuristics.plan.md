---
name: mailstage-master-refactor-detailed-heuristics
overview: Vollständige, granulare Master-Repräsentation für den Klassifizierungs-Umbau mit Heuristik-Spezifikation, Ist-vs-Soll-Abbildung und ausführungsreifen Detail-Todos.
todos:
  - id: arch-01-boolean-tree-orchestrator
    content: Zentralen Boolean-Tree-Orchestrator als einzige Decision-Achse implementieren
    status: pending
  - id: arch-02-dto-split
    content: DTO-Split in EmailClassificationDTO, DocumentClassificationDTO, InvoiceClassificationDTO, CertificateClassificationDTO abschließen
    status: pending
  - id: arch-03-modular-matchers
    content: Monolithische Matcher aus email_stage.py in modulare Matcher-Dateien extrahieren
    status: pending
  - id: arch-04-no-text-ocr-enforcement
    content: OCR ausschließlich bei text_missing durch eigene Fallback-Komponente erzwingen
    status: partial
  - id: stage-01-worklist-sot
    content: Stage-1 Worklist als dedizierte Source-of-Truth Query/Projection finalisieren
    status: pending
  - id: stage-02-completion-barrier
    content: Run done erst nach vollständiger Worklist-Synchronisierung freigeben
    status: partial
  - id: stage-03-no-click-proof
    content: Nachweis liefern, dass kein UI-Klick als Trigger für Nachlauf nötig ist
    status: pending
  - id: inv-01-invoice-date-rules
    content: Invoice-Date Regelpfad mit Ambiguitätsauflösung und Reason-Codes finalisieren
    status: pending
  - id: inv-02-invoice-date-backfill
    content: Backfill für invoice_date mit Report updated/skipped/ambiguous durchführen
    status: pending
  - id: inv-03-duplicate-business-key
    content: Business-Key-Duplikaterkennung mit invoice_date verbindlich härten
    status: pending
  - id: ops-01-canonical-invoice-storage
    content: Kanonische Invoice-Ablage und Dateinamenstrategie endgültig verifizieren
    status: partial
  - id: ops-02-sharepoint-nonblocking-retry
    content: SharePoint-Kopie non-blocking, idempotent und retry-observable finalisieren
    status: partial
  - id: acc-01-batch5-e2e
    content: 5er Batch E2E vollständig nachweisen
    status: pending
  - id: acc-02-final-acceptance-report
    content: Finalen Ist/Soll-Abnahmebericht erstellen
    status: pending
isProject: false
---

# Mail-Stage Masterplan (detaillierte Heuristik + Ist/Soll)

## Warum 6 To-dos nicht gereicht haben

- Die 6 Punkte waren nur **Makro-Phasen**.
- Für deinen Anspruch (komplettes Refactoring der Klassifizierungslogik) braucht es die **technische Tiefensicht**:
  - explizite Heuristikregeln,
  - klare Decision-Hierarchie,
  - Ist-vs-Soll pro Regelblock,
  - feingranulare ausführbare To-dos.
- Diese Datei ist deshalb die detaillierte Master-Repräsentation.

## Autorisierte Scope-Grenze

- Backend: `/root/askb/backend/app/services/email_stage.py`
- Backend: `/root/askb/backend/app/services/document_invoices.py`
- Backend: `/root/askb/backend/app/api/routes/mail_stage.py`
- Backend: `/root/askb/backend/app/api/routes/documents.py`
- Backend: `/root/askb/backend/app/schemas/email_stage.py`
- Backend: `/root/askb/backend/app/models/document_invoice.py`
- Backend: `/root/askb/backend/app/models/document.py`
- Backend: `/root/askb/backend/app/services/sharepoint.py`
- Frontend: `/root/askb/frontend/src/pages/EmailImportWizardPage.jsx`
- Frontend: `/root/askb/frontend/src/lib/api.js`
- Neue Module: `backend/app/services/matchers/*`, `backend/app/services/ocr_fallback.py`

## Heuristik-Spezifikation (verbindliches Soll)

### 1) DB-first Identität vor Dokumentlogik

- Sender/Empfänger zuerst gegen DB auflösen.
- OCR/LLM dürfen DB-Treffer nicht überschreiben.
- Ergebnis je Knoten: `bool`, `reason_code`, `confidence`, `next_state`.

### 2) Dokumenttyp zuerst aus Mail-Evidenz

- Reihenfolge: Subject -> Body -> Filename -> Katalog-Synonyme (DE/PL/EN).
- LLM nur Fallback, wenn Regelkatalog unter Schwelle bleibt.
- Jede Quelle muss eigene Reason-Codes liefern.

### 3) Text-first, OCR nur bei no-text

- PDF-Textlayer immer zuerst lesen.
- Vision/OCR nur wenn `text_missing=true`.
- OCR ist technischer Fallback, kein primärer Klassifizierungsweg.

### 4) Zentraler Boolean-Tree statt verteilter Seiteneffekte

- Alle Kernentscheidungen laufen durch einen Orchestrator.
- Regelknoten ohne Persistenz-Seiteneffekte.
- Persistenz nur nach abgeschlossener Kette.

### 5) Invoice Rule Tree (LLM-minimal)

- Pflichtknoten:
  - `invoice_no_detected`
  - `invoice_date_detected`
  - `amounts_consistent_net_vat_gross`
  - `currency_normalized`
  - `vat_mode_detected`
  - `duplicate_hash`
  - `duplicate_business_key`
- `invoice_date` ist Pflichtfeld mit deterministischer Ambiguitätsauflösung.

### 6) Stage-1 Invarianten

- Sichtbar nur: fertig klassifiziert + nicht committed.
- Run `done` nur nach synchroner Worklist-Projektion.
- Kein Klick/Expand darf Nachanalyse triggern müssen.

### 7) Unknown/Masterdata Sidepath

- Nicht zuordenbare Entitäten gehen in manuelle Erfassungsroute.
- Danach Rejoin in Hauptpipeline.
- Hauptliste kann Unknown-Fälle separat ein-/ausblenden.

### 8) Multi-Attachment / Bundle / Mahnung

- Mehrseitige Rechnung als ein fachlicher Rechnungseintrag.
- Mahnung + beigefügte Rechnung: keine doppelte Rechnungsbuchung.
- Technisches Hash-Dedupe und fachliches Business-Key-Dedupe getrennt.

### 9) Mandant-first Empfänger-Prefill

- Bei Mandant-Treffer Empfängerfelder aus Mandant-Stammdaten bevorzugen.
- OCR/LLM-Felder nur als Delta-Hinweis, nicht als Prioritätsquelle.

### 10) Commit/Storage/SharePoint

- Lokale Canonical-Ablage unter `datastore/rechnungseingang/{lieferant|subunternehmer}`.
- `original_filename` bleibt Upload-Name, `new_filename` ist finaler Ablagename.
- SharePoint-Kopie non-blocking, retry-fähig, idempotent und beobachtbar.

## Ist-Stand (Code-Realität aus bisheriger Umsetzungshistorie)

### Bereits umgesetzt

- Email-first Cache + deterministischer Term-Matcher.
- OCR-Fallback-Richtung: no-text-only als Zielregel verankert.
- `new_filename` in Migration/Modell/API ergänzt.
- SharePoint-Statusfelder + Retry-Endpunkte grundlegend ergänzt.
- Stage-UI: Evidence-Block und Refetch-Nachlaufbasis ergänzt.

### Teilweise umgesetzt

- Stage-1 Completion-Barrier existiert in Richtung, aber End-to-End-No-Click-Nachweis fehlt.
- Stage-1 SoT und Frontend-Refetch noch nicht vollständig auf eine harte Invariante gezogen.
- Invoice-Date als durchgängiger Pflichtpfad inkl. Backfill/Abnahme nicht abgeschlossen.
- SharePoint idempotente Härtung und Retry-Observability noch nicht final nachgewiesen.

### Offen

- Vollständiger zentraler Boolean-Tree-Orchestrator.
- Vollständiger DTO-Split + modulare Matcher.
- Vollständige Bundle-/Duplicate-Policy mit stabilen Commit-Gates.
- Verbindlicher 5er-E2E-Abnahmebericht als Abschluss.

## Granularer Ausführungs-Backlog (Refactor-first)

### Block A - Decision Architecture

- [ ] A1. `evaluate_stage_item_tree` als zentrale Engine anlegen.
- [ ] A2. Regelknoten auf ein einheitliches Result-Format umstellen.
- [ ] A3. Seiteneffekte aus Knoten entfernen.
- [ ] A4. Statusübergänge normalisieren (`new -> classified -> ready_for_review -> confirmed -> committed`).
- [ ] A5. Reason-Code-Katalog zentralisieren.

### Block B - DTO/Schema Entflechtung

- [ ] B1. `EmailClassificationDTO` definieren.
- [ ] B2. `DocumentClassificationDTO` definieren.
- [ ] B3. `InvoiceClassificationDTO` definieren.
- [ ] B4. `CertificateClassificationDTO` definieren.
- [ ] B5. API-Responses auf DTO-Split mappen.

### Block C - Modulare Matcher

- [ ] C1. `invoice_matcher.py` auslagern.
- [ ] C2. `certificate_matcher.py` auslagern.
- [ ] C3. `timesheet_matcher.py` auslagern.
- [ ] C4. Document-type Resolver auf Katalog/Matcher umstellen.
- [ ] C5. LLM als letzter Fallback erzwingen.

### Block D - Textread/OCR Trennung

- [ ] D1. `ocr_fallback.py` einführen.
- [ ] D2. Aufrufregel `text_missing == true` hart durchsetzen.
- [ ] D3. Telemetrie (`textread_used`, `vision_used`, `vision_reason`) ergänzen.
- [ ] D4. UI-Status für Heuristik vs Vision klar trennen.

### Block E - Stage-1 SoT und No-Click-Invariante

- [ ] E1. Dedizierte Worklist-SoT Query/Projection fertigstellen.
- [ ] E2. `committed` strikt aus Worklist ausschließen.
- [ ] E3. Bereits klassifizierte Mailbox-Items beim Ingest ausschließen.
- [ ] E4. Completion-Barrier für Run-`done` finalisieren.
- [ ] E5. Frontend-Refetch an Completion-Barrier koppeln.
- [ ] E6. Nachweis: kein `expandedId`/Klick als Trigger nötig.

### Block F - Invoice-Date Pflichtpfad

- [ ] F1. Rule-first Extraktion (`DD.MM.YYYY`, `YYYY-MM-DD`, `DD/MM/YYYY`) vervollständigen.
- [ ] F2. Label-Priorität (`Rechnungsdatum`, `Data wystawienia`, `Invoice date`) erzwingen.
- [ ] F3. Ambiguitätsauflösung deterministisch machen.
- [ ] F4. `invoice_date_source` + confidence persistieren.
- [ ] F5. Fehlend/unplausibel -> `needs_review` + reason-code.

### Block G - Duplicate/Bundle/Mahnung

- [ ] G1. Business-Key-Dedupe mit `invoice_date` finalisieren.
- [ ] G2. Mehrseiten-Bundle als ein Rechnungseintrag abbilden.
- [ ] G3. Mahnung-Rechnung-Referenzfall ohne Doppelbuchung implementieren.
- [ ] G4. UI-Darstellung für Bundle-Fälle ergänzen.

### Block H - Mandant-first und Masterdata Sidepath

- [ ] H1. Mandant-first Empfänger-Prefill als harte Priorität absichern.
- [ ] H2. Unknown-Entity Sidepath mit Rejoin sauber abgrenzen.
- [ ] H3. Konfliktfälle (DB vs OCR/LLM) mit klaren Prioritätsregeln markieren.

### Block I - Storage/SharePoint Härtung

- [ ] I1. Canonical Local Storage final gegen Ist-Code verifizieren.
- [ ] I2. `original_filename`/`new_filename` Konsistenzprüfung automatisieren.
- [ ] I3. SharePoint-Kopie idempotent finalisieren.
- [ ] I4. Retry-Queue/Status-Endpunkte mit Fehlerbelegen validieren.

### Block J - Abnahme und Reporting

- [ ] J1. Rebaseline-Report mit Ist/Soll pro Regelblock erzeugen.
- [ ] J2. Reset-Verifikation (DB/Storage/Stage leer) reporten.
- [ ] J3. Invoice-Date Backfill-Report (`updated/skipped/ambiguous`) erzeugen.
- [ ] J4. 5er Batch E2E vollständig protokollieren.
- [ ] J5. Finalen Abnahmebericht mit Gate-Entscheidung liefern.

## Harte Gate-Definition (Stop/Go)

- [ ] GATE-1: Boolean-Tree + DTO-Split aktiv.
- [ ] GATE-2: Stage-1 Invarianten erfüllt (ready-only, non-committed, no-click).
- [ ] GATE-3: Invoice-Date Pfad + Backfill abgeschlossen.
- [ ] GATE-4: SharePoint non-blocking + retry-stabil nachgewiesen.
- [ ] GATE-5: 5er E2E reproduzierbar erfolgreich.

## Was das konkret ändert

- Keine Intransparenz über Makro-Todos mehr.
- Heuristik-Regeln sind explizit und prüfbar dokumentiert.
- Refactoring steht wieder als Hauptstrang vor operativer Härtung.
- Ist-vs-Soll ist pro Block nachvollziehbar und abnahmefähig.
