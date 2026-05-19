---
name: mailstage-email-first-pipeline
overview: Analyze the current Mail-Stage flow and define a phased implementation plan for an email-first identity+document-type pipeline with deterministic caching, strict fallback behavior, and robust invoice extraction.
todos:
  - id: s1-01-add-new-filename-migration
    content: Alembic-Revision anlegen und Spalte documents.new_filename (nullable) hinzufügen
    status: pending
  - id: s1-02-wire-new-filename-model
    content: Document ORM-Modell um new_filename ergänzen und Serialisierung in documents API erweitern
    status: pending
  - id: s1-03-switch-invoice-target-root
    content: Invoice-Zielablage in email_stage auf /root/askb/datastore/rechnungseingang/{lieferant|subunternehmer} umstellen
    status: pending
  - id: s1-04-remove-hash-subfolder-layout
    content: Hash-/Owner-Unterordner für neue Invoice-Commits deaktivieren
    status: pending
  - id: s1-05-implement-canonical-filename
    content: Dateinamenregel YYYYMMDD_subunternehmername_documenttype implementieren
    status: pending
  - id: s1-06-persist-original-and-new-filename
    content: original_filename unverändert speichern und new_filename als finalen Ablagenamen persistieren
    status: pending
  - id: s1-07-invoice-path-smoke-check
    content: Smoke-Check definieren für einen Commit mit genau einer Datei unter /datastore/rechnungseingang/{lieferant|subunternehmer}
    status: pending
  - id: s2-01-create-reset-script
    content: Reset-Skript optional halten; primär Verifikation für user-seitig durchgeführten Reset bereitstellen
    status: pending
  - id: s2-02-reset-stage-artifacts
    content: Nach user-reset Stage-Zähler (runs/items/attachments/events) verifizieren
    status: pending
  - id: s2-03-reset-document-artifacts
    content: Nach user-reset Dokument-/Invoice-Zähler auf leeren Sollzustand verifizieren
    status: pending
  - id: s2-04-reset-storage-artifacts
    content: Nach user-reset Dateistruktur in datastore/rechnungseingang, committed/documents, mail-stage1, raw/email verifizieren
    status: pending
  - id: s2-05-verify-post-reset-counts
    content: Post-Reset Zähler prüfen und leeren Invoices-Ordner validieren
    status: pending
  - id: s3-01-invoice-date-rule-extraction
    content: Rule-first Extraktion für invoice_date (DE/PL/EN Datumsformen und Labels) implementieren
    status: pending
  - id: s3-02-invoice-date-ambiguity-resolution
    content: Deterministische Mehrfachtreffer-Auflösung für Rechnungsdatum mit reason-codes ergänzen
    status: pending
  - id: s3-03-invoice-date-confidence-and-review
    content: Feld-Confidence und needs_review-Logik für fehlendes/unplausibles invoice_date umsetzen
    status: pending
  - id: s3-04-wire-invoice-date-through-stage
    content: invoice_date durch Preview, Finalize, Takeover und Persistenzpfade durchreichen
    status: pending
  - id: s3-05-backfill-invoice-date
    content: Backfill-Job für bestehende Invoices aus text payload mit Schwellenwert und Report implementieren
    status: pending
  - id: s4-01-define-classified-ready-gate
    content: Einheitliche Backend-Funktion für fertig_durchklassifiziert definieren
    status: pending
  - id: s4-02-stage-list-query-sot
    content: Stage-1 Query auf eine dedizierte Worklist-SoT und Classified-Gate umstellen
    status: pending
  - id: s4-03-exclude-committed
    content: Committed Einträge hart aus der Stage-1 Worklist ausschließen
    status: pending
  - id: s4-04-exclude-already-classified-mailbox-items
    content: Bereits klassifizierte Postfachobjekte beim Run-Ingest ausschließen
    status: pending
  - id: s4-05-run-completion-barrier
    content: Run erst auf done setzen wenn Worklist-Synchronisierung vollständig ist
    status: pending
  - id: s4-06-remove-expand-trigger-dependency
    content: Nachanalyse von UI expandedId entkoppeln und global orchestrieren
    status: pending
  - id: s4-07-frontend-refetch-alignment
    content: Frontend Refetch-Stop an Completion-Barrier statt nur Runstatus koppeln
    status: pending
  - id: s5-01-add-doc-type-json-catalog
    content: JSON-Matching-Katalog in document_types einführen und Resolver für Subject/Body/Filename anbinden
    status: pending
  - id: s5-02-separate-ocr-component
    content: OCR-Fallback in dedizierte Komponente auslagern und no-text-only Gate erzwingen
    status: pending
  - id: s5-03-implement-invoice-boolean-tree
    content: Rule-based Invoice Boolean-Tree mit duplicate_business_key und Mahnung-Referenz umsetzen
    status: pending
  - id: s5-04-implement-invoice-bundle-policy
    content: Mehrseiten-/Bundle-Fälle als ein fachlicher Rechnungseintrag ohne Doppelbuchung behandeln
    status: pending
  - id: s5-05-split-stage-dtos
    content: DTO-Split EmailClassificationDTO und DocumentClassificationDTO mit klarer Source-of-Truth einführen
    status: pending
  - id: s5-06-dynamic-doc-fields-ui
    content: Dokumenttypabhängige dynamische Felder im Attachment-UI inkl. A1 valid_from/valid_until aktivieren
    status: pending
  - id: s5-07-supporter-demo-acceptance
    content: 5 Subunternehmer-Rechnungen end-to-end klassifizieren, prüfen und im Batch committen
    status: pending
  - id: s6-01-sharepoint-year-copy-on-commit
    content: Beim finalen Rechnungs-Commit eine Kopie nach SharePoint in Jahresordner 2025/2026 hochladen
    status: pending
  - id: s6-02-sharepoint-non-blocking-retry
    content: SharePoint-Upload darf Commit nicht blockieren, Fehler markieren und automatische Retry-Queue nutzen
    status: pending
isProject: false
---

# Mail-Stage Plan: Lineare DB-First Pipeline + Sidepaths

## Ist-Analyse (aktuell)

- E-Mail-Klassifikation startet derzeit heuristisch in `_classify_message()` und fällt bei schwachen Treffern auf LLM in `_resolve_message_classification()` zurück ([`/root/askb/backend/app/services/email_stage.py`](/root/askb/backend/app/services/email_stage.py)).
- Identity-Matching läuft bereits separat über `_resolve_identity_candidates()` + `_apply_identity_first_resolution()` mit Exact-Email und Token-Hits über Contractor/Supplier/Customer(+Contact)/Mandant(+Contact) ([`/root/askb/backend/app/services/email_stage.py`](/root/askb/backend/app/services/email_stage.py)).
- Attachment-Ingest macht Text-First (PDF-Textlayer sofort), setzt aber initiale Pipeline-State-Werte direkt beim Ingest (`_ingest_stage_item_attachments`) und kann dadurch frühe Zwischenzustände erzeugen ([`/root/askb/backend/app/services/email_stage.py`](/root/askb/backend/app/services/email_stage.py)).
- Attachment-Analyse ist inzwischen contract-basiert (`_attachment_contract`) und läuft über `_analyze_attachment`; dort werden Features, Typ-Hints, Invoice-Preview und Matching-Recompute aktualisiert.
- Row-Matching aggregiert Attachment-Ergebnisse in `_recompute_item_matching`; Konflikte werden markiert, aber die vorgelagerte E-Mail-Ebene ist noch nicht als dedizierte, persistente Stage aufgebaut.
- Research-Panel nutzt `build_stage_item_research()` und ist bereits näher an einem unified scoring kernel, aber der gewünschte Email-First-Cache-/Stage-Ansatz fehlt noch als explizite Pipeline.

## Gap-Analyse (Soll vs Ist)

- **Linearität fehlt**: Entscheidungen sind aktuell verteilt auf mehrere Funktionen (`_resolve_message_classification`, `_attachment_contract`, `_recompute_item_matching`) statt als ein zentraler Boolean-Tree-Orchestrator.
- **DTO-Grenzen fehlen**: [`/root/askb/backend/app/schemas/email_stage.py`](/root/askb/backend/app/schemas/email_stage.py) mischt Email-, Attachment-, Invoice-, Research- und UI-Transportdaten in einem großen Schema-Set.
- **Dokumenttyp-Logik ist monolithisch**: Dokumenttyp-Entscheidungen und heuristische Regeln liegen schwerpunktmäßig in [`/root/askb/backend/app/services/email_stage.py`](/root/askb/backend/app/services/email_stage.py) statt in dokumenttyp-spezifischen Backend-Modulen.
- **Duplicate-Entscheidung ist unvollständig**: Hash-Dedupe ist da, aber fachliche Fälle (mehrseitige Rechnung, Ersatzdokument bei Ablaufdatum, Business-Key-Konflikte) sind noch nicht als hierarchische Regelkette standardisiert.
- **UI-Sprache/Status nicht sauber getrennt**: Heuristik/LLM-Klassifizierung und OCR-Fallback sind im Verhalten bereits näher getrennt, aber in Status-/Progressbezeichnungen noch nicht konsequent genug separiert.
- **Stage-1 Rebuild instabil**: Liste zeigt nach Run-Ende nur ready-Items und stoppt Nachführung; Fortschritt hängt indirekt an Row-Expand/Klickpfaden.
- **UX-Kerninvariante verletzt**: „klassifiziert -> sofort sichtbar“ ist nicht garantiert; End-of-run erzeugt nicht deterministisch eine vollständige Arbeitsliste.
- **Commit-Exclusion nicht strikt genug abgesichert**: bereits verarbeitete/committete Einträge dürfen in Stage-1 nicht wieder auftauchen, sind aber von Filter-/State-Kombinationen abhängig.

## Best-Practice Check: Grundfunktionalität Stage-1 UX

- **Best Practice Sollzustand**
  - Event-getriebene, backend-driven Listenquelle (keine UI-Klick-Abhängigkeit).
  - Deterministische Zustände (`new -> classified -> ready_for_review -> confirmed -> committed`).
  - Explizite Exclusion-Policy für `committed`.
  - Kein „Run fertig, aber Liste unvollständig“ (eventual consistency bounded + completion barrier).
- **Aktuelle Fehlerquellen**
  - Frontend-Filter (ready/open toggles) mischen fachliche Zustände mit Sichtlogik.
  - Polling stoppt zu früh beim Runstatus.
  - UI-triggered Nachanalyse via expandId statt global orchestriert.
  - Fallback-/Bool-Verzweigungen (`needs_*`, `is_ready_for_stage_list`, `include_processed`) können inkonsistente Sichten erzeugen.
  - DTO-Vermischung (Email/Attachment/UI/Invoice in einem Antwortmodell) erschwert klare SoT.
- **Härtungsvorgabe**
  - Stage-1-Liste als dedizierte Read-Projection mit stabilen Invarianten und klarer Commit-Exclusion.
  - Explizite Completion-Barriere: Run darf erst „done“ sein, wenn Projection synchronisiert ist.

## Best-Practice Proof (gegen Ist-Code geprüft)

- **DB-first Identity vor Dokumentverarbeitung** ist Best-Practice in dokumentenlastigen Pipelines, weil Stammdatenfehler aus OCR/LLM minimiert werden.
  - Ist: `_resolve_identity_candidates()` und `_apply_identity_first_resolution()` existieren, aber nicht als harte, lineare Vorstufe orchestriert.
- **Deterministische Regelkette (Boolean-Tree)** ist Best-Practice für Reproduzierbarkeit/Audit statt verteilter Seiteneffekte.
  - Ist: Entscheidungspunkte sind auf `_resolve_message_classification()`, `_attachment_contract()` und `_recompute_item_matching()` verteilt.
- **DTO-Split nach Prozessphase** ist Best-Practice für Single-Source-of-Truth.
  - Ist: [`/root/askb/backend/app/schemas/email_stage.py`](/root/askb/backend/app/schemas/email_stage.py) bündelt Email, Attachment, Invoice, Research, UI-Status in denselben DTO-Familien.
- **Dokumenttyp-spezifische Matcher als Module** ist Best-Practice für Wartbarkeit.
  - Ist: zentrale, große Datei [`/root/askb/backend/app/services/email_stage.py`](/root/askb/backend/app/services/email_stage.py) enthält E-Mail-Klassifikation, Attachment-Analyse, Matching, Aggregation.
- **OCR nur als Fallback** ist Best-Practice und bereits teilweise umgesetzt.
  - Ist: `_analyze_attachment()` nutzt TextRead-first und ruft Vision nur bei fehlendem Text auf; weiterhin fehlt die vollständige strukturelle Entkopplung in eigene Komponente.
- **Mehrseitige Rechnung als fachliches Bundle** ist Best-Practice gegen Doppelbuchung.
  - Ist: `Document` hat `document_group_id/page_index/page_count`, aber `DocumentInvoice` ist via `document_id` 1:1 gekoppelt; Bundle-Regeln sind nicht als End-to-End Commit-Policy implementiert.
- **Dokumenttyp-abhängige UI/DTO-Felder** sind Best-Practice (ein Formular je Dokumentfamilie statt Invoice-Only Sicht).
  - Ist: Attachment-Liste ist stark auf Rechnungsmetriken fokussiert (`invoice_fillable_count`), generische Dokumentmetadaten sind vorhanden, aber nicht als dynamischer Typ-Form-Contract durchgezogen.

## Zielbild (linear + Nebenpfade)

```mermaid
flowchart TD
  emailMetaIngest[EmailMetaIngest] --> senderLookup[SenderEmailLookup]
  senderLookup -->|found| senderCache[IdentityCacheWrite]
  senderLookup -->|notFound| unresolvedSender[UnknownDataCapturePath]
  senderCache --> docTypeFromMail[DocTypeMatchFromSubjectBodyFilename]
  unresolvedSender --> docTypeFromMail
  docTypeFromMail --> recipientLookup[RecipientEmailLookup]
  recipientLookup --> emailStageResult[EmailEvidenceStage]
  emailStageResult --> attachmentRead[AttachmentTextReadStage]
  attachmentRead -->|textFound| classifyFromText[HeuristicAndLLMClassification]
  attachmentRead -->|noText| ocrVision[VisionOCRFallbackOnly]
  ocrVision --> classifyFromText
  classifyFromText --> invoiceCheck[InvoiceDatabaseCrossCheck]
  invoiceCheck --> formPrefill[DBFirstPrefillAndDeltaExtract]
  formPrefill --> finalContract[FinalizeContractAndStageReady]
  finalContract -->|unknownEntity| unresolvedSender
```

## Änderungs-Scope (Allow-List für Umsetzung)

- Backend Kernpipeline: [`/root/askb/backend/app/services/email_stage.py`](/root/askb/backend/app/services/email_stage.py)
- API/Stage-Endpoints (falls neue Stage-Felder/Filter nötig): [`/root/askb/backend/app/api/routes/mail_stage.py`](/root/askb/backend/app/api/routes/mail_stage.py)
- Schemas für neue Pipeline-/Cache-Felder: [`/root/askb/backend/app/schemas/email_stage.py`](/root/askb/backend/app/schemas/email_stage.py)
- Frontend Stage-UI-Verbrauch der neuen Stage-Daten: [`/root/askb/frontend/src/pages/EmailImportWizardPage.jsx`](/root/askb/frontend/src/pages/EmailImportWizardPage.jsx)
- API-Client Parameterweitergabe: [`/root/askb/frontend/src/lib/api.js`](/root/askb/frontend/src/lib/api.js)
- Guardrails/Regeln: [`/root/askb/.cursor/rules/mailstage-diagnostic-first.mdc`](/root/askb/.cursor/rules/mailstage-diagnostic-first.mdc), [`/root/askb/.cursor/rules/mailstage-ocr-only-when-no-text.mdc`](/root/askb/.cursor/rules/mailstage-ocr-only-when-no-text.mdc)

## Umsetzungsplan

### Phase 0 - Stage-1 Listenstabilität (P0 vor Architekturumbau)

- **Ist-Ursache 1 (Frontend-Filter):** In [`/root/askb/frontend/src/pages/EmailImportWizardPage.jsx`](/root/askb/frontend/src/pages/EmailImportWizardPage.jsx) zeigt `stageRows` bei `runIsRunning=false` standardmäßig nur `is_ready_for_stage_list=true`.
- **Ist-Ursache 2 (Polling stoppt):** `listQuery` refetcht nur solange der Run `running` ist; wenn Runstatus kippt, stoppt die Nachführung.
- **Ist-Ursache 3 (UI-Klick triggert Analyse):** Auto-Analyze hängt an `expandedId`/`attachmentsQuery` der geöffneten Zeile; ohne Öffnen läuft für andere Zeilen kein UI-seitiger Trigger.
- **Ist-Ursache 4 (Backend-Worker-Abbruch):** `_enrich_stage_background` kann bei `stale_rounds` abbrechen, obwohl noch pending Attachments existieren.
- **Soll-Fix:** Listenquelle wird backend-driven stabil nachgeführt, unabhängig vom Expand-Status; Enrichment bis `remaining=0` für den aktiven Run, keine implizite UI-Trigger-Abhängigkeit.

### Phase 0.1 - UX-Invariante „Klassifiziert -> sofort sichtbar“ (P0)

- Harte Invariante 1: Sobald Mail klassifiziert ist, muss sie unmittelbar in Stage-1 erscheinen.
- Harte Invariante 2: Run-Ende bedeutet vollständige, bearbeitbare Liste (z. B. 50/50) für Commit-Workflow.
- Harte Invariante 3: `committed`/archivierte Einträge sind aus Stage-1 ausgeschlossen.
- Umsetzung:
  - Backend-Projektion `stage_worklist` (oder äquivalente Query) als einzige SoT für Stage-1.
  - Run-Completion-Barrier: Status `done` erst nach erfolgreichem Worklist-Projection-Flush.
  - Frontend zeigt Worklist direkt, ohne zusätzliche „ready/open“-Umdeutung als primäre Gate-Logik.
  - Batch-Commit invalidiert/refreshes Worklist deterministisch.

### Phase 1 - Lineare Pipeline + Unknown Sidepath

- Harte Reihenfolge: Sender-E-Mail -> DocType aus Mail-Evidenz -> Empfänger-E-Mail -> Attachment-Read -> Klassifikation -> Finalize.
- Unknown-Path für fehlende Stammdaten als eigener Status (`needs_masterdata_capture`) mit optionaler Ausblendung in Stage-1 Hauptliste.
- Unknown-Path führt in Datenerfassungsroute (vorausgefüllte Felder aus Mail + Dokumenttext), danach Rejoin in Hauptpipeline.

### Phase 2 - Boolean-Tree Regelwerk (zentral)

- Zentralen Decision-Orchestrator einführen (Backend-driven), der pro Item deterministisch folgende Knoten evaluiert:
  - `sender_known?`
  - `doc_type_confident?`
  - `recipient_known?`
  - `document_known_by_hash?`
  - `document_known_by_business_key?`
  - `is_replacement_case?` (z. B. A1/ablaufende Nachweise)
  - `requires_masterdata_capture?`
- Jeder Knoten liefert nur `true/false + reason_code + next_state`.
- Keine Seiteneffekte in den Regelknoten; Persistenz erst nach Abschluss des Tree-Durchlaufs.

### Phase 3 - DB-first Identity und manuelle Erfassungsroute

- Sender/Empfänger-Hits werden als primäre Evidenz in Cache übernommen (confidence + reason-codes).
- Bei Rechnung ohne eindeutig zuordenbare Entität: Commit/Finalize nur über Erfassungsroute (Lieferant/Subunternehmer/Kunde/Mandant anlegen/zuordnen), Sonderstatus in Hauptliste ausblendbar.
- Schreibfehler-Toleranz über DB-normalisierte Vergleichswerte und Fuzzy-Hinweise, aber DB-Werte bleiben führend.

### Phase 4 - Dokumenttyp-Katalog in `document_types` (mehrsprachig)

- `document_types` erhält JSON-basierten Matching-Katalog (Synonyme/Übersetzungen/Optionen), nicht Komma-String.
- Matcher prüft Subject, Body, Filename gegen Katalog (DE/PL/EN) mit reason-codes und Prioritäten.
- LLM bleibt proposal, final entscheidet der deterministische Katalog + Contract.

### Phase 5 - Dynamische Dokumentfelder + A1-Metadaten

- Attachment-UI/DTOs werden dokumenttyp-abhängig aufgebaut:
  - Rechnung -> Rechnungsfelder,
  - A1/Bescheinigungen -> SharePoint-kompatible Metadaten (`valid_from`, `valid_until`, Referenz/Nummer, Aussteller/Empfänger je nach Typ),
  - sonstige Dokumente -> `documents`-Metadatenformular.
- Auto-Prefill für A1 aus textlesbaren Dokumenten über regelbasierte Extraktion (Datum, Laufzeit, Name, Referenzen).
- Keine statische „Rechnungsfelder befüllbar“-Anzeige für Nicht-Rechnungen; stattdessen typ-spezifische Fillability.

### Phase 6 - TextRead vs OCR strikt separieren

- OCR/Vision in eigene Komponente/Funktionsgrenze auslagern (eigener Importpfad, nur aus `no_text` Trigger).
- Hauptpipeline spricht nicht von OCR-Schritten, sondern von `TextRead` und `FallbackVision`.
- UI-Progress trennt klar: `Heuristik/LLM-Matching` vs `Vision-OCR-Fallback`.

### Phase 7 - Rule-based Invoice Tree (LLM only fallback)

- Für Rechnungen expliziten Boolean-Tree implementieren:
  - `invoice_number_detected?`
  - `invoice_number_confident?`
  - `invoice_number_exists_for_entity?`
  - `amounts_consistent_net_vat_gross?`
  - `currency_detected_and_normalized?` (EUR/PLN/sonstige)
  - `vat_mode_detected?` (normal/reverse_charge/steuerfrei)
  - `duplicate_hash?`
  - `duplicate_business_key?`
  - `mahnung_context_with_invoice_reference?`
- LLM nur wenn regelbasierte Extraktion unter Confidence-Schwelle bleibt.
- Ergebnis immer mit Reason-Codes + Confidence je Feld.

### Phase 8 - Invoice-Bundle und Duplicate-Policy

- Best-Practice-Modell: ein fachlicher Rechnungs-Parent + mehrere zugehörige Dateien (mehrseitige Rechnung), keine Doppelbuchung.
- Duplicate-Erkennung zweistufig:
  - technisch: Datei-Hash-Duplikat,
  - fachlich: Business-Key (Entität + Rechnungsnummer + Datum + Betrag).
- Bei Mehrseitenfall: Auto-Bundle statt doppeltem Rechnungsdatensatz; Beträge nur einmal buchen.
- Mahnung+Rechnung-Kombifall: Rechnung nicht doppelt anlegen, Mahnung als referenzierende Beziehung erfassen.

### Phase 9 - DTO-Split und modulare Matcher-Dateien

- DTO-Konzept aufteilen:
  - `EmailClassificationDTO` (sender/recipient/doc-type-from-mail/evidence cache),
  - `DocumentClassificationDTO` (attachment text/vision/classification contract),
  - Subtyp-DTOs (z. B. `InvoiceClassificationDTO`, später A1/Timesheet).
- Pro Dokumentgruppe separate Backend-Matcher/Regeldateien einführen (nicht alles in `email_stage.py`):
  - `matchers/invoice_matcher.py`
  - `matchers/certificate_matcher.py` (A1, tax, insurance)
  - `matchers/timesheet_matcher.py`
- Eine Source-of-Truth-Regel je Phase: Email-Phase darf Dokumentphase nicht überschreiben, Dokumentphase darf Stammdaten nicht frei mutieren.

### Phase 10 - UI-Evidence, Listensteuerung, Abnahme

- Stage-UI zeigt Evidence-Block (Sender/DocType/Recipient) und separaten Status für Unknown-Data-Capture.
- Hauptliste kann Unknown-Fälle ausblenden/einblenden; eigener Kanal für Datenerfassung.
- Pflicht-Abnahmefälle:
  - Run mit 50 Mails: während Lauf fortlaufender Push in Stage-1, Run-Ende = 50 bearbeitbare Zeilen (abzüglich harter Exclusions).
  - Sender gefunden -> DB-first Prefill
  - Sender unbekannt -> Datenerfassungspfad mit Rejoin
  - DocType via Katalog DE/PL/EN
  - OCR nur bei fehlendem Text
  - Mehrseitige Rechnung (2 Anhänge) -> ein Rechnungseintrag ohne Doppelzählung
  - Hash-Duplikat vs Business-Duplikat sauber getrennt
  - A1-Fall: gleiches Dokument/ersetzendes Dokument per Ablaufdatum und Business-Key korrekt unterschieden
  - A1 textlesbar: `valid_from`/`valid_until` auto-ausgelesen und im Dokumentmetadatenpfad verfügbar
  - Mahnung mit beigefügter Rechnung: keine doppelte Rechnungsbuchung, aber referenzierte Mahnung sichtbar
  - Bereits committete Einträge erscheinen nicht erneut in Stage-1
  - Kein manueller Klick nötig, damit nachklassifizierte Mails in Stage-1 nachziehen

## Fileprüfung gegen Planaufgaben (Reuse vs Change vs New)

- **Reuse (gezielt weiterverwenden)**
  - [`/root/askb/backend/app/services/email_stage.py`](/root/askb/backend/app/services/email_stage.py)
    - `_resolve_identity_candidates`, `_apply_identity_first_resolution`
    - `_attachment_contract`, `_analyze_attachment`
    - `_build_matching_token_blob`, `_score_entity_records`
  - [`/root/askb/backend/app/models/document.py`](/root/askb/backend/app/models/document.py)
    - bestehende Gruppierungsfelder (`document_group_id`, `page_index`, `page_count`) als Basis für Bundle-Verknüpfung.

- **Change (gezielt umbauen)**
  - [`/root/askb/backend/app/services/email_stage.py`](/root/askb/backend/app/services/email_stage.py)
    - zentralen Boolean-Tree-Orchestrator ergänzen und verteilte Entscheidungslogik dort konsolidieren.
    - Duplicate/Replacement-Regeln (Hash + Business-Key + Ablaufdatum) als deterministische Regelkette.
  - [`/root/askb/backend/app/schemas/email_stage.py`](/root/askb/backend/app/schemas/email_stage.py)
    - DTO-Split in phasenklare Response-Modelle (Email vs Document vs Subtyp).
  - [`/root/askb/backend/app/api/routes/mail_stage.py`](/root/askb/backend/app/api/routes/mail_stage.py)
    - Endpoints für Unknown-Data-Capture-Status und List-Filter/Toggle.
  - [`/root/askb/backend/app/models/document_invoice.py`](/root/askb/backend/app/models/document_invoice.py)
    - fachliche Bundle-Referenzstrategie ergänzen (ein Rechnungssatz, mehrere Dokumente).
  - [`/root/askb/backend/app/services/document_invoices.py`](/root/askb/backend/app/services/document_invoices.py)
    - rule-based Feldextraktion/Validierung für Rechnungsnummer, Betragslogik, Duplikatpfade, Mahnung-Referenzen.
  - [`/root/askb/frontend/src/pages/EmailImportWizardPage.jsx`](/root/askb/frontend/src/pages/EmailImportWizardPage.jsx)
    - UI-Segmentierung Heuristik/LLM vs OCR, Unknown-Path-Steuerung, Evidence-Block, dynamische Felder je Dokumenttyp.
  - [`/root/askb/frontend/src/lib/api.js`](/root/askb/frontend/src/lib/api.js)
    - neue query/filter/DTO-Aufteilung konsumieren.

- **New (neu anlegen)**
  - Matcher-Module unter Backend-Service:
    - `backend/app/services/matchers/invoice_matcher.py`
    - `backend/app/services/matchers/certificate_matcher.py`
    - `backend/app/services/matchers/timesheet_matcher.py`
  - OCR-Fallback-Komponente:
    - `backend/app/services/ocr_fallback.py` (nur Vision/OCR-Logik)
  - Regel- und Abnahme-Guardrail:
    - zusätzliche `.cursor/rules`-Erweiterung für Boolean-Tree + DTO-SoT-Checks.

## Granulare To-do-Liste (prüfungsbasiert, ausführungsreif)

### Verbindlicher UX-/Run-Vertrag (durch Nutzer freigegeben)

- Stage-1 zeigt **nur fertig durchklassifizierte** Objekte.
- Nicht in DB auffindbare Fälle gehen in **Datenaufbau-/Manuell-Pfad** mit manueller Reklassifizierung.
- Run darf erst `done` sein, wenn **alle Run-Objekte klassifiziert** und **sicher in Commit-Liste sichtbar** sind.
- Bereits klassifizierte Postfach-Objekte dürfen in neuem 50er-Run **nicht erneut erfasst/integriert** werden.

### Block A - P0 Stage-1 Synchronität und Vollständigkeit

- [ ] A1. Frontend-Filterlogik entkoppeln:
  - `Stage-1-Worklist` hart auf `fertig_durchklassifiziert == true` ausrichten.
  - Keine Anzeige für nur teilklassifizierte Items in Stage-1.
- [ ] A2. Polling-Härtung:
  - `listQuery`-Refetch nicht sofort bei `run.status != running` stoppen.
  - Backend-driven Completion-Barrier einbauen (`done` erst nach bestätigter Listen-Synchronisierung).
- [ ] A3. UI-Trigger-Abhängigkeit entfernen:
  - Nachanalyse darf nicht von `expandedId` abhängen.
  - Auto-Analyse global orchestrieren (backend-driven queue).
- [ ] A4. Backend-Enrichment-Abbruchkriterien prüfen/ändern:
  - `stale_rounds`-/`idle_rounds`-Abbruch nur zulassen, wenn keine offenen Items für aktiven Run verbleiben.
- [ ] A5. SoT für Worklist definieren:
  - eine dedizierte Query/Projection als einzige Source-of-Truth für Stage-1.
- [ ] A6. Committed-Exclusion harden:
  - `processing_state in {matched_confirmed, committed}` sauber aus Stage-1 Worklist ausschließen.
- [ ] A6b. Already-Classified Mail-Exclusion:
  - Beim Inbox-Scan Objekte mit vorhandenem klassifizierten/committed Fingerprint nicht erneut in Run aufnehmen.
- [ ] A7. Abnahmefall:
  - Run 50 gestartet -> nur durchklassifizierte Objekte werden progressiv sichtbar.
  - Run beendet -> alle 50 klassifizierten Run-Objekte in Commit-Liste sichtbar.
  - Bereits klassifizierte Postfachobjekte erscheinen nicht erneut.

### Block B - Boolean-Tree Orchestrator (Backend-driven)

- [ ] B1. Zentrale Decision-Engine-Funktion anlegen (`evaluate_stage_item_tree`).
- [ ] B2. Knoten explizit definieren:
  - `sender_known`, `recipient_known`, `doc_type_confident`,
  - `text_available`, `needs_vision_fallback`,
  - `duplicate_hash`, `duplicate_business_key`,
  - `replace_existing_doc`, `requires_masterdata_capture`.
- [ ] B3. Jeder Knoten liefert:
  - `bool`, `reason_code`, `confidence`, `next_state`.
- [ ] B4. Seiteneffekte aus Regelknoten entfernen:
  - Persistenz nur im Orchestrator-Ende.
- [ ] B5. Übergangsstatus normalisieren:
  - `new -> classified -> ready_for_review -> confirmed -> committed`.

### Block C - DTO-Split und Source-of-Truth

- [ ] C1. DTOs trennen:
  - `EmailClassificationDTO`,
  - `DocumentClassificationDTO`,
  - `InvoiceClassificationDTO`,
  - `CertificateClassificationDTO` (A1 etc.).
- [ ] C2. `EmailStageAttachmentRead` entschlacken:
  - keine Vermischung von UI-only Feldern mit Entscheidungs-DTOs.
- [ ] C3. API-Routen auf neue DTOs mappen:
  - `mail_stage.py` Response Contracts anpassen.
- [ ] C4. SoT-Regeln dokumentieren:
  - Email-Phase darf Dokumentphase nicht überschreiben.
  - Dokumentphase darf Stammdaten nicht frei mutieren.

### Block D - Dokumenttyp-Katalog und Matcher

- [ ] D1. `document_types` um JSON-Matching-Katalog erweitern (DE/PL/EN Synonyme).
- [ ] D2. Matching-Resolver für Subject/Body/Filename implementieren.
- [ ] D3. Reason-Codes pro Matchquelle ausgeben.
- [ ] D4. LLM-Nutzung als letzter Fallback:
  - nur wenn Regelkatalog unter Confidence-Schwelle liegt.
- [ ] D5. Abnahmetest:
  - Rechnung/Beleg/Quittung/Faktura-Synonyme korrekt auf Typ mappen.

### Block E - TextRead vs OCR (harte Entkopplung)

- [ ] E1. OCR/Vision in eigene Service-Datei (`ocr_fallback.py`) auslagern.
- [ ] E2. Aufrufregeln harden:
  - nur bei `text_missing == true`.
- [ ] E3. Telemetrie-Felder:
  - `textread_used`, `vision_used`, `vision_reason`.
- [ ] E4. UI-Status trennen:
  - Balken/Labels für `Heuristik+LLM` und `Vision-Fallback`.

### Block F - Invoice Rule-Based Tree (LLM-minimal)

- [ ] F1. Regelknoten implementieren:
  - `invoice_no_detected`, `invoice_no_confident`,
  - `invoice_date_detected`, `invoice_date_confident`,
  - `amounts_consistent`, `currency_normalized`,
  - `vat_mode_detected`, `duplicate_business_key`.
- [ ] F1b. Rechnungsdatum als Pflichtfeld im Invoice-Tree:
  - `invoice_date` muss aus Dokumentinhalt extrahiert werden (nicht aus E-Mail-Metadaten ableiten).
  - bei Mehrdeutigkeit (z. B. PL/DE Datumsformate) deterministische Auflösung + reason-code.
- [ ] F1c. Prioritätsregel für Rechnungsdatum:
  - Heuristik/Rulen zuerst, LLM nur fallback bei unklarer Datumsstelle.
  - erkannte Datumsquelle im Evidence-Protokoll speichern (`invoice_date_source`).
- [ ] F2. Feldspezifische Confidence-Berechnung:
  - Rechnungsnummer, Rechnungsdatum, Netto, USt, Brutto getrennt.
- [ ] F3. Duplikatprüfung:
  - Hash + Business-Key (Entität + Rechnungsnr + Datum + Betrag).
- [ ] F4. Mahnung+Rechnung-Sonderfall:
  - Rechnung nicht doppelt anlegen, Mahnung referenzieren.
- [ ] F5. LLM-Fallback nur bei unklarem Regelresultat.

### Block G - Mehrseiten-/Bundle-Handling

- [ ] G1. Bundle-Erkennung (Seite 1/2 etc.) über Regeln und Dokumentsignale.
- [ ] G2. Parent/Child-Modell umsetzen:
  - ein fachlicher Rechnungseintrag, mehrere Dateireferenzen.
- [ ] G3. Commit-Gate:
  - Beträge nur einmal buchen.
- [ ] G4. UI-Anzeige:
  - Bundle sichtbar, aber als ein Commit-Fall behandelbar.

### Block H - A1/Certificate Pfad

- [ ] H1. Textlesbare A1-Extraktion:
  - `valid_from`, `valid_until`, Referenznummer.
- [ ] H2. Existing-vs-Replacement-Regeln:
  - gleiche Bescheinigung vs ersetzende neue.
- [ ] H3. `documents`-Metadatenformular dynamisch für A1 befüllen.
- [ ] H4. Ablauflogik im Matching berücksichtigen.

### Block I - Batch-Commit Zuverlässigkeit (Subunternehmer-Demo-fähig)

- [ ] I1. Batch-Commit-Vorprüfung:
  - alle Items validiert, keine doppelten Rechnungsbuchungen.
- [ ] I2. Batch-Commit-Ergebnisreport:
  - verarbeitet/übersprungen/abgelehnt mit reason-codes.
- [ ] I3. Post-Commit-Invalidation:
  - Stage-1 Worklist deterministisch aktualisieren.
- [ ] I4. Demo-Abnahme:
  - 5 Subunternehmer-Rechnungen geprüft + sauber im Stapel commitbar.

### Block J - Rechnungsdatum Datenmodell (neu, kritisch)

- [ ] J1. `documents_invoices` um persistente Spalte für Rechnungsdatum erweitern.
- [ ] J2. Alembic-Migration für neue Spalte erstellen (nullable für Backfill-Phase, danach Regelprüfung im Flow).
- [ ] J3. Backend-Model/Schema/API erweitern:
  - Invoice-ORM-Modell, Response-Schema, Upsert-/Commit-Pfade.
- [ ] J4. Klassifizierungs-Pipeline anpassen:
  - `invoice_date` in Extract/Finalize/Takeover integrieren.
- [ ] J5. Backfill/Bestandsdaten:
  - bestehende Rechnungen ohne Datum markieren (nicht stillschweigend faken).
- [ ] J6. Abnahmefälle:
  - PL/DE/EN Datumsschreibweisen,
  - mehrere Datumsangaben im Dokument (Leistungsdatum vs Rechnungsdatum),
  - fehlendes Rechnungsdatum -> reason-code + manueller Review-Pfad.

#### Block J Nacharbeiten (detailliert: neue Speicherung + Priorisierung)

- [ ] J1a. Ziel-Feld festlegen:
  - Spaltenname: `invoice_date`
  - Typ: `DATE` (kein `TIMESTAMP`)
  - Semantik: fachliches Rechnungsdatum laut Dokument.
- [ ] J1b. Migrationsdetails:
  - Alembic-Revision anlegen, `documents_invoices.invoice_date` nullable hinzufügen.
  - Optionalen Index für häufige Duplikatprüfung vorsehen (`sender_reference_id`, `invoice_number`, `invoice_date`).
- [ ] J1c. Rückwärtskompatibilität:
  - bestehende Inserts/Updates dürfen ohne `invoice_date` nicht crashen.
  - fehlendes Datum wird als `None` mit reason-code persistiert.
- [ ] J2a. Modelle/Schemas konkret:
  - `backend/app/models/document_invoice.py`: Feld ergänzen.
  - `backend/app/schemas/document_invoice.py` (bzw. relevantes Invoice-Schema): Feld ergänzen.
  - `backend/app/services/document_invoices.py`: Upsert-/Update-Pfade um Feld erweitern.
- [ ] J2b. Stage-/Takeover-Verkabelung:
  - `backend/app/services/email_stage.py`: `invoice_date` in Preview/Finalize/Commit-Übernahme aufnehmen.
  - `build_attachment_invoice_preview` und `_build_takeover_suggestion` mit `invoice_date` erweitern.
- [ ] J3a. Extraktionspriorität (hoch):
  - Regex-/Rule-Extraktion für Datumsformen (`DD.MM.YYYY`, `YYYY-MM-DD`, `DD/MM/YYYY`).
  - Label-nahe Suche mit Priorität: `Rechnungsdatum`, `Data wystawienia`, `Invoice date`.
  - LLM nur bei Ambiguität oder fehlendem Treffer.
- [ ] J3b. Ambiguitätsauflösung:
  - Wenn mehrere Datumswerte gefunden werden, deterministische Reihenfolge:
    1) label-naher Treffer Rechnungsdatum,
    2) Header-Bereich,
    3) frühestes dokumenttyp-konformes Datum.
  - Auswahl + verworfene Kandidaten als Evidence/Reason-Codes speichern.
- [ ] J3c. Validierung:
  - `invoice_date` darf nicht offensichtlich unplausibel sein (z. B. > Heute + Toleranz).
  - Bei unplausiblem Datum: `needs_review`, aber kein harter Manual-Commit-Blocker.
- [ ] J4a. Duplicate-Policy erweitern:
  - Business-Key um `invoice_date` ergänzen, ohne Hash-Logik zu ersetzen.
  - Konflikte als `duplicate_business_key_conflict` reason-code markieren.
- [ ] J4b. UI-Sichtbarkeit:
  - Stage-1/Detailpanel zeigt `invoice_date` inklusive `source` und `confidence`.
  - fehlendes Datum sichtbar als manueller Nacharbeitsbedarf.
- [ ] J5a. Backfill-Strategie:
  - Bestandseinträge bleiben unverändert, erhalten kein künstliches Datum.
  - optionaler Backfill-Job extrahiert nur bei hohem Confidence-Level aus gespeicherten Texten.
- [ ] J6a. Testmatrix ergänzen:
  - gleiche Rechnung in PL/DE Layout,
  - Leistungsdatum und Rechnungsdatum gleichzeitig vorhanden,
  - nur Monatsname-Formate,
  - Datum fehlt vollständig.
- [ ] J6b. Supporter-Demo-Gate:
  - 5 Subunternehmer-Rechnungen im Batch-Commit nur dann „go“, wenn `invoice_date` je Rechnung vorhanden oder bewusst als `needs_review` markiert und nachvollziehbar begründet ist.

## Gezielte Architektur-Gegenprüfung (warum es aktuell träge wirkt)

- `list_stage_items` berechnet pro Zeile Zusatzlogik inkl. Preview-Fallbacks; das koppelt Listenaufbau an Attachment-Zustand und kann Rebuild verlangsamen.
- Enrichment-Pipeline arbeitet zwar seriell, aber die Abbruch-/Polling-Kopplung (`idle/stale` vs UI-Refetch) kann dazu führen, dass UI den Run als fertig interpretiert, bevor die Liste vollständig nachgezogen ist.
- UI-Selektion (`expandedId`-abhängige Nachanalyse) erzeugt indirekte Klick-Abhängigkeiten; dadurch wirkt die Liste "nur nach Interaktion" vollständig.
- Daraus folgt: der größere Umbau ist berechtigt; erforderlich sind harte Completion-Barrier + entkoppelter Stage-1-Projection-SoT.

## Ist-Befund Dateiablage und DB-Referenzen (Live-Gegenprüfung)

- Aktuelle Storage-Root-Konfiguration: `documents_storage_root=/root/askb/datastore/contractors`; Mail-Stage leitet daraus Pfade via `parent` ab.
- Zielstruktur (neu festgelegt): Commit-Ablage unter `/root/askb/datastore/rechnungseingang/{lieferant|subunternehmer}`.
- Commit-Ablage läuft derzeit in hierarchische Hash-/Owner-Struktur unter:
  - `/root/askb/datastore/committed/documents/<entity_kind>/<entity_id>/<doc_type>/<year>/<hashprefix>_<name>`
- Parallel existiert Legacy-Ablage unter:
  - `/root/askb/datastore/rechnungseingang/...`
- Konsistenzdiagnose `invoice_storage_consistency` meldet zwar aktuell keine fehlenden Dateien für bestehende Referenzen, aber die Ablagestruktur entspricht nicht dem gewünschten Zielbild (`rechnungseingang/{lieferant|subunternehmer}` + kanonischer Dateiname ohne Hashpräfix).
- DB-Befund:
  - `documents_invoices.invoice_date` existiert bereits.
  - Aktuell sind alle geprüften Invoice-Zeilen ohne Datum (`invoice_date = NULL`) und müssen via Regel-Extraktion nachgezogen werden.
  - In `documents` existiert bereits `original_filename`; falls ein separates fachliches Feld `document_file_name` verlangt ist, ist dies als explizite Doppelhaltung zu entscheiden.

## Gegenprüfung: mögliche zusätzliche Lücken (vor Ausführung final prüfen)

- [ ] Fehlt ein idempotenter `run_checkpoint`, damit Rebuilds nach Crash konsistent sind?
- [ ] Gibt es noch versteckte Bool-Gates (`only_ready`, `include_processed`, `matching_status`) mit UX-Nebenwirkungen?
- [ ] Sind Background-Threads ausreichend robust oder braucht es eine persistente Job-Queue?
- [ ] Sind alle Fallbacks deterministisch (kein stilles Überschreiben durch spätere Heuristiken)?
- [ ] Existieren für jede Orchestrator-Entscheidung eindeutige Reason-Codes im API-Output?

## Granulare To-do-Liste Nacharbeiten: Dateiablage + Reset + Reklassifizierung

### Block K - Zielablage Rechnungen (ohne Hash-Unterordner)

- [ ] K1. Commit-Zielpfad für Rechnungen vereinheitlichen auf genau:
  - `/root/askb/datastore/rechnungseingang/lieferant` oder
  - `/root/askb/datastore/rechnungseingang/subunternehmer`
  - keine Hash-/Owner-Unterordner unterhalb dieser Ebene.
- [ ] K2. Dateinamenstandard hart umsetzen:
  - `YYYYMMDD_subunternehmername_documenttype.pdf`
  - Sanitizing für Sonderzeichen/Leerzeichen, deterministische Kleinschreibung.
- [ ] K3. Kollisionsstrategie:
  - bei Namenskollision suffix `_01`, `_02`, ... statt Hashpräfix.
- [ ] K4. DB-Referenzen konsistent halten:
  - `documents.file_path` = neuer kanonischer Pfad,
  - `documents.original_filename` = ursprünglicher Uploadname,
  - neues Feld `documents.new_filename` = finaler Ablagename nach Standardkonvention.
- [ ] K5. Altpfad-Lesbarkeit absichern:
  - bestehende Datensätze während Migration weiterhin lesbar (Fallback-Read) bis vollständiger Umzug abgeschlossen ist.

### Block L - Datenreset für sauberen Neuaufbau

- [ ] L1. Reset wird user-seitig durchgeführt:
  - alle erfassten/klassifizierten Mail-Stage+Dokument+Invoice-Artefakte löschen,
  - Stammdaten (Subunternehmer/Lieferanten/Mandanten/Kunden) behalten.
- [ ] L2. Post-Reset-Verifikation:
  - Zählerabgleich (0 relevante Stage/Invoice/fehlerhafte Dokumentdatensätze),
  - Zielordner `datastore/rechnungseingang/{lieferant|subunternehmer}` vorhanden, leer, schreibbar.
- [ ] L3. Neuverarbeitung:
  - vollständige Re-Klassifizierung der Testmenge,
  - Abnahme: korrekte Anzeige + korrekter Pfad + korrektes Rechnungsdatum.

### Block M - Rechnungsdatum Nachhärtung (Bestandslücke schließen)

- [ ] M1. Rule-first Extraktion für `invoice_date` als High-Priority-Feld.
- [ ] M2. Ergebnis in `documents_invoices.invoice_date` persistieren (kein E-Mail-Fallback).
- [ ] M3. Bei fehlendem Datum: `needs_review` + reason-code, aber kein harter Manual-Commit-Blocker.
- [ ] M4. Batch-Backfill für bereits vorhandene Rechnungen aus Textfeldern (`invoices_text_original` / `invoice_text_german`) mit Confidence-Schwelle.

## Atomare Umsetzungs-TODOs (wesentlich granularer, dateibezogen)

### Sprint 1 - Storage/Naming/Schema (nur Fundament)

- [ ] S1-01: Alembic-Revision anlegen für `documents.new_filename` (nullable).
- [ ] S1-02: Migration `upgrade()` ergänzt Spalte `new_filename` in `documents`.
- [ ] S1-03: Migration `downgrade()` entfernt Spalte sauber.
- [ ] S1-04: `backend/app/models/document.py` um Feld `new_filename: String(512)|None` erweitern.
- [ ] S1-05: `backend/app/api/routes/documents.py` Serializer um `new_filename` erweitern.
- [ ] S1-06: `backend/app/services/email_stage.py` Zielpfadfunktion für Rechnungen auf `/root/askb/datastore/rechnungseingang/{lieferant|subunternehmer}` fixieren.
- [ ] S1-07: Hash-/Owner-Unterordnerlogik für Invoice-Commit-Pfad deaktivieren.
- [ ] S1-08: Dateinamensgenerator auf `YYYYMMDD_subunternehmername_documenttype.pdf` umstellen.
- [ ] S1-09: Sanitizer-Regeln implementieren (ASCII-safe, Sonderzeichenersatz, doppelte `_` reduzieren).
- [ ] S1-10: Kollisionen mit `_01/_02/...` lösen (ohne Hashpräfix).
- [ ] S1-11: Persistenzlogik schreibt `documents.original_filename` (Uploadname) unverändert.
- [ ] S1-12: Persistenzlogik schreibt `documents.new_filename` (finaler Ablagename).
- [ ] S1-13: Persistenzlogik schreibt `documents.file_path` auf finalen Rechnungsablagepfad.
- [ ] S1-14: Smoke-Check: ein Invoice-Commit erzeugt genau eine Datei unter `/datastore/rechnungseingang/{lieferant|subunternehmer}`.

### Sprint 2 - Reset-Pipeline (ohne Stammdatenverlust)

- [ ] S2-01: User-seitigen Reset als Voraussetzung dokumentieren.
- [ ] S2-02: Stage-Tabellen-Zählung nach Reset verifizieren (`runs/items/attachments/events`).
- [ ] S2-03: Dokument/Invoice-Zählung nach Reset verifizieren (`documents/documents_invoices`).
- [ ] S2-04: Dateisystem nach Reset verifizieren (`datastore/rechnungseingang`, `committed/documents`, `mail-stage1`, `raw/email`).
- [ ] S2-05: Stammdaten-Tabellen unverändert verifizieren (Contractor/Supplier/Mandant/Customer).
- [ ] S2-06: Zielordnerstruktur `datastore/rechnungseingang/{lieferant|subunternehmer}` sicherstellen.
- [ ] S2-07: Post-Reset-Verifikationsreport als Markdown in `backend/scripts/output/` schreiben.

### Sprint 3 - Rechnungsdatum High-Priority Heuristik

- [ ] S3-01: `backend/app/services/document_invoices.py` Regelset für Datumsformen ergänzen (`DD.MM.YYYY`, `YYYY-MM-DD`, `DD/MM/YYYY`).
- [ ] S3-02: Label-nahe Priorität ergänzen (`Rechnungsdatum`, `Data wystawienia`, `Invoice date`).
- [ ] S3-03: Mehrfachtreffer-Auflösung implementieren (label-nah > header > fallback).
- [ ] S3-04: Reason-Codes ergänzen (`invoice_date_label_match`, `invoice_date_header_match`, `invoice_date_ambiguous`).
- [ ] S3-05: Confidence-Berechnung für `invoice_date` separat persistieren.
- [ ] S3-06: `email_stage`-Takeover ergänzt `invoice_date` transparent in Vorschau/Finalize.
- [ ] S3-07: LLM nur bei `invoice_date`-Ambiguität/Fallthrough zulassen.
- [ ] S3-08: Wenn Datum fehlt: `needs_review` setzen, aber manuellen Commit nicht blocken.
- [ ] S3-09: Batch-Backfill-Command für vorhandene Invoices mit Confidence-Schwelle ergänzen.
- [ ] S3-10: Backfill-Report (`updated/skipped/ambiguous`) ausgeben.

### Sprint 4 - Stage-1 Synchronität (nur fertig klassifizierte sichtbar)

- [ ] S4-01: Backend-Kriterium `fertig_durchklassifiziert` eindeutig definieren (eine Funktion).
- [ ] S4-02: Stage-1-Query auf dieses Kriterium als einziges Sicht-Gate umstellen.
- [ ] S4-03: Bereits `committed` hart aus der Worklist ausschließen.
- [ ] S4-04: Bereits früher klassifizierte Postfachobjekte beim Run-Ingest ausschließen.
- [ ] S4-05: Completion-Barrier einbauen: Run `done` erst bei vollständiger Worklist-Synchronisierung.
- [ ] S4-06: Frontend-Refetch erst nach bestätigter Barrier beenden.
- [ ] S4-07: UI-Expand-Abhängigkeit für Nachanalyse entfernen.
- [ ] S4-08: Progressiv-Push validieren (klassifiziert -> sofort sichtbar).
- [ ] S4-09: Endzustand validieren (Run 50 -> 50 klassifizierte in Commitliste, abzüglich Exclusions).

### Sprint 5 - Verifikation/Abnahme (Supporter-Demo Gate)

- [ ] S5-01: E2E-Testfall 5 Subunternehmer-Rechnungen vorbereiten.
- [ ] S5-02: Klassifizieren lassen und prüfen, dass alle 5 in Stage-1 erscheinen.
- [ ] S5-03: Prüfen, dass alle 5 Dateien in `/datastore/rechnungseingang/{lieferant|subunternehmer}` liegen.
- [ ] S5-04: Prüfen, dass `original_filename` und `new_filename` korrekt gesetzt sind.
- [ ] S5-05: Prüfen, dass `invoice_date` gesetzt oder nachvollziehbar `needs_review` ist.
- [ ] S5-06: Batch-Commit für alle 5 ausführen.
- [ ] S5-07: Prüfen, dass committed Einträge aus Stage-1 verschwinden.
- [ ] S5-08: Prüfen, dass keine Doppelbuchung via Business-Key entsteht.
- [ ] S5-09: Abschließenden Abnahmebericht mit Ist/Soll schreiben.

### Sprint 6 - SharePoint-Jahresablage (Commit-Kopie)

- [ ] S6-01: Ziel-SharePoint-Pfad fixieren auf den bereitgestellten Link (Root für Rechnungsablage).
- [ ] S6-02: Jahresordner-Logik implementieren (`2025`, `2026`, später generisch `YYYY`).
- [ ] S6-03: Triggerpunkt definieren: Upload nur bei erfolgreichem finalen Invoice-Commit.
- [ ] S6-04: Upload-Dateiname aus finalem kanonischem Namen übernehmen (`new_filename`).
- [ ] S6-05: Upload-Metadaten am Dokument speichern (Zeitpunkt, Zielordner, Ergebnisstatus).
- [ ] S6-06: Fehlerpolitik umsetzen: Upload-Fehler blockiert Commit nicht.
- [ ] S6-07: Retry-Queue implementieren (automatisch, idempotent, begrenzte Wiederholungen).
- [ ] S6-08: Admin-/Diagnose-Endpoint für Retry-Status und letzte Fehler ergänzen.
- [ ] S6-09: Dedupe-Regel für SharePoint-Kopie definieren (nicht mehrfach dieselbe Commit-Version hochladen).
- [ ] S6-10: Abnahmetest: Commit von Rechnungen in 2025/2026 legt jeweils eine Kopie im korrekten Jahresordner ab.
- [ ] S6-11: Abnahmetest: künstlicher Upload-Fehler -> Commit bleibt erfolgreich, Retry holt Upload nach.

#### Sprint 6 - Technische Dateien (geplanter Scope)

- [ ] `backend/app/services/email_stage.py`: Commit-Hook um SharePoint-Copy-Job ergänzen.
- [ ] `backend/app/services/document_import.py` oder dedizierter neuer Service: SharePoint-Upload-Funktion wiederverwendbar kapseln.
- [ ] `backend/app/models/document.py` (oder ergänzende Tabelle): Upload-Status-/Retry-Metadaten persistieren.
- [ ] `backend/app/api/routes/documents.py`: Diagnose-/Retry-Endpunkte ergänzen.
- [ ] `backend/scripts/*`: optionales Wartungsskript für manuelles Replay fehlerhafter Uploads.

## Definition of Done (hart)

- [ ] DoD-01: Kein Invoice-Pfad mehr unter `committed/documents/...` für neue Rechnungs-Commits.
- [ ] DoD-02: Neue Rechnungen liegen ausschließlich unter `/root/askb/datastore/rechnungseingang/{lieferant|subunternehmer}`.
- [ ] DoD-03: `documents.original_filename` enthält Upload-Originalname.
- [ ] DoD-04: `documents.new_filename` enthält finalen Ablagenamen.
- [ ] DoD-05: `documents_invoices.invoice_date` wird regelbasiert befüllt (LLM nur Fallback).
- [ ] DoD-06: Stage-1 zeigt nur fertig durchklassifizierte, nicht-committete Fälle.
- [ ] DoD-07: Nach Reset + Neuverarbeitung ist 5er-Batch-Commit reproduzierbar möglich.
- [ ] DoD-08: Jeder finale Invoice-Commit erzeugt zusätzlich eine SharePoint-Kopie im Jahresordner (`YYYY`), ohne Commit-Blockade bei temporären Upload-Fehlern.

## Risiken und Gegenmaßnahmen

- Risiko: zusätzliche Heuristiken erzeugen Drift -> Gegenmaßnahme: reason-codes + fixed priority order + snapshot tests.
- Risiko: Row- vs Attachment-State drift -> Gegenmaßnahme: attachment-local contracts bleiben Quelle der Wahrheit, row aggregiert nur.
- Risiko: versteckte Regressions bei Stage-1 Sichtbarkeit -> Gegenmaßnahme: bestehende Session-Contract-Rule unverändert als harte Invariante beibehalten.