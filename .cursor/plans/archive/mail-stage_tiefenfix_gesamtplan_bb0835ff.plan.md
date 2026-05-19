---
name: Mail-Stage Tiefenfix Gesamtplan
overview: Gesamtplan (add-only) für die 5/23→23/23-Race-Condition, Run-Fehler, Attachment-Timeouts, Extraktionsqualität, Mandant-Domain und Navigation/UX-Änderungen ohne Entfernen/Refactor bestehender Pfade.
todos:
  - id: confirm-root-causes
    content: Root-Cause-Protokoll für Run-Error, OCR-Race, Timeout und Live-Status inkonsistenz finalisieren
    status: completed
  - id: fix-documenttype-softdelete
    content: DocumentType SoftDelete additiv via Model + Alembic ergänzen
    status: completed
  - id: stabilize-enrichment-loop
    content: Background-Enrichment auf Queue-Drain-Lifecycle erweitern und ready_for_review an OCR-Gate koppeln
    status: completed
  - id: optimize-attachments-endpoint
    content: Attachments-Listing auf cached previews begrenzen und teure LLM-Arbeit entkoppeln; API-timeout scoped erhöhen
    status: completed
  - id: harden-party-extraction
    content: PL/DE Party-Parsing (Sprzedawca/Nabywca) + Satz-Blacklist für recipient_company ergänzen
    status: completed
  - id: enforce-netto-rule
    content: Fachregel Netto nicht berechnen; Tax-Exchange Fallback Brutto=Netto in Extraction+Validation umsetzen
    status: completed
  - id: add-mandant-domain
    content: Neue Tabellen mandant/mandant_contacts mit Migration und API-Routen additiv einführen
    status: completed
  - id: extend-identity-matching
    content: Identity-First Matching um Mandant-Entitäten und Kontaktauflösung erweitern
    status: completed
  - id: navigation-and-docs-ux
    content: Dokumente-Navigation umlabeln, Untermenü-Design verfeinern, Rechnungs-Dokumentenliste als neuen Unterpunkt ergänzen
    status: completed
  - id: wizard-progress-separation
    content: "Wizard: OCR-Gate für 100%-Status, grüner 100%-Balken und separater Matching-Balken implementieren"
    status: completed
  - id: e2e-run-validation
    content: Sauberen End-to-End Run-Check mit Repro-Matrix und KPI/Timeout-Monitoring durchführen
    status: completed
isProject: false
---

# Mail-Stage Tiefenfix Gesamtplan

## Leitplanken und Zielbild
- **Add-only**: nur ergänzen, nichts löschen/umbauen (wie von dir freigegeben).
- Schwerpunkt ist ein stabiler Erstlauf: OCR + Feld-Matching müssen ohne Öffnen des Formulars zuverlässig vollständig laufen.
- Parallel werden Domain-/UI-Lücken geschlossen (Mandant, Navigation, Progress-Anzeige, Dokumentenrouter-Detail).

## Sofortdiagnose (bereits bestätigt)
- Backend läuft aktuell (Uvicorn-Prozess aktiv auf `127.0.0.1:8010`).
- Der Run-Fehler `type object 'DocumentType' has no attribute 'deleted_at'` kommt aus `_document_type_codes_for_classification` in [backend/app/services/email_stage.py](/root/askb/backend/app/services/email_stage.py), während `DocumentType` in [backend/app/models/document.py](/root/askb/backend/app/models/document.py) kein `deleted_at` hat.
- `Anhänge konnten nicht geladen werden: timeout of 15000ms exceeded` ist konsistent mit globalem Axios-Timeout in [frontend/src/lib/api.js](/root/askb/frontend/src/lib/api.js) plus teurer Attachments-Route, die pro Attachment Preview/LLM-Pfade aufruft in [backend/app/api/routes/mail_stage.py](/root/askb/backend/app/api/routes/mail_stage.py).
- Erstlauf-Problem (5/23, danach 23/23) ist hauptsächlich ein Timing-/Lifecycle-Problem:
  - Neue Attachments werden im Ingest nur auf `ocr_status=queued` gesetzt.
  - Gleichzeitig markiert Live-Check bereits `ocr done` + `ready_for_review`.
  - Der Enrichment-Thread wird separat gestartet und läuft nicht robust bis Queue-Drain durch.

## Arbeitsstrom A – Erstlauf OCR/Matching deterministisch machen

### A1. `DocumentType.deleted_at` hart stabilisieren
- Model ergänzen: `DocumentType` in [backend/app/models/document.py](/root/askb/backend/app/models/document.py) um Soft-Delete-Feld erweitern (per `SoftDeleteMixin` oder äquivalente Spalte).
- Alembic-Migration ergänzen in [backend/alembic/versions](/root/askb/backend/alembic/versions): `document_types.deleted_at TIMESTAMPTZ NULL`.
- Ziel: bestehende Query-Logik in [backend/app/services/email_stage.py](/root/askb/backend/app/services/email_stage.py) bleibt unverändert und crasht nicht mehr.

### A2. Enrichment-Lifecycle so umbauen, dass Queue wirklich leer verarbeitet wird
- In [backend/app/api/routes/mail_stage.py](/root/askb/backend/app/api/routes/mail_stage.py) den Enrich-Worker additiv von „einmal aufrufen“ auf „drain loop“ erweitern:
  - solange Run aktiv ist **oder** queued/failed Attachments vorhanden sind,
  - in kurzen Intervallen `process_pending_attachment_enrichment(...)` laufen lassen,
  - sauberer Exit nur bei leerer Queue und beendetem Run.
- In [backend/app/services/email_stage.py](/root/askb/backend/app/services/email_stage.py) zusätzliche Laufzeit-Metriken/Felder für `processed/failed/remaining` pro Tick loggen.

### A3. Live-Checks semantisch korrigieren (kein falsches 100% bei OCR)
- In [backend/app/services/email_stage.py](/root/askb/backend/app/services/email_stage.py):
  - beim Attachment-Download nur `attachments_stored` markieren,
  - `ocr done` erst setzen, wenn `_analyze_attachment` wirklich für alle Attachments `done|failed` erreicht hat,
  - `mail_state=ready_for_review` erst nach OCR-Completion-Gate setzen.
- Additiv: separater Check-Status `ocr_enrichment` einführen, statt bestehende Check-Namen zu entfernen.

### A4. Hidden Autofill wirklich „unsichtbar“ vor UI-Öffnen befüllen
- Beim Ingest nach `_ingest_stage_item_attachments` in [backend/app/services/email_stage.py](/root/askb/backend/app/services/email_stage.py) additiv entweder:
  - synchrones Initial-Analyze für frische Attachments, oder
  - verbindliches Queue-Drain-Gate vor `ready_for_review`.
- In beiden Fällen bleibt manuelles `OCR/ANALYSE` als Retry-Mechanismus bestehen.

### A5. Attachments-Endpoint entkoppeln, damit kein Timeout bei Listing
- In [backend/app/api/routes/mail_stage.py](/root/askb/backend/app/api/routes/mail_stage.py) und [backend/app/services/email_stage.py](/root/askb/backend/app/services/email_stage.py):
  - `list_attachments` auf **cached**/bereits extrahierte Daten begrenzen,
  - teure LLM-Nachläufe nur bei explizitem Analyze-Call oder separatem Background-Refresh.
- In [frontend/src/lib/api.js](/root/askb/frontend/src/lib/api.js): für `listAttachments` additiv per Request-Override höheres Timeout (z. B. 60s), globalen Default unverändert lassen.

### A6. Dateihash-/Staging-Transparenz erweitern
- In [backend/app/services/email_stage.py](/root/askb/backend/app/services/email_stage.py) zusätzliche Diagnosefelder pro Attachment:
  - `dedupe_scope` (same_item / cross_item / documents_table),
  - `existing_document_id`,
  - `hash_seen_before_count`.
- Ziel: klar nachvollziehbar, ob gelöscht wurde oder nur neue Stage-Zeile mit gleichem Hash erzeugt wurde.

## Arbeitsstrom B – Rechnungsfeld-Qualität (Adress-/Empfängerfehler, Promptdesign)

### B1. Parteienextraktion für PL-DE Layouts robust machen
- `_extract_invoice_party_fields` in [backend/app/services/email_stage.py](/root/askb/backend/app/services/email_stage.py) additiv erweitern:
  - Marker unterstützen: `Sprzedawca` (Verkäufer), `Nabywca` (Käufer), `Odbiorca`.
  - strukturierte Blockgrenzen statt Freitext-Sätze.
- `_sanitize_company_candidate` ergänzen: legaler Satz-/Steuerklausel-Blacklist (z. B. „Ist verpflichtet ... Mehrwertsteuer ... abzuführen“) für `recipient_company`.

### B2. LLM-Prompt gegen logische Adressfehler härten
- Prompt in [backend/app/services/email_stage.py](/root/askb/backend/app/services/email_stage.py) additiv erweitern:
  - Einzelunternehmer-Regel: Personendaten priorisieren, `recipient_company` nur wenn echter Firmenindikator vorhanden.
  - Verbot, normative Erklärungssätze als Company/Street/City zu übernehmen.
  - Wenn unsicher: `null` statt Halluzination.

### B3. Netto-Regel gemäß Fachvorgabe
- In [backend/app/services/email_stage.py](/root/askb/backend/app/services/email_stage.py) und [backend/app/services/document_invoices.py](/root/askb/backend/app/services/document_invoices.py):
  - **Netto nicht errechnen**, wenn nicht explizit vorhanden.
  - Wenn kein Netto ausgewiesen: `tax_exchange=true` und `value_net_euro=value_gross_euro` (Brutto=Netto), `value_vat_euro` leer/0 gemäß Regel.
- Validierungsregeln additiv angleichen, damit Finalize diese Fachlogik akzeptiert.

## Arbeitsstrom C – Mandant-Domain additiv einführen

### C1. Neue Tabellen analog Kundenstruktur
- Neue Modelle ergänzen:
  - [backend/app/models/mandant.py](/root/askb/backend/app/models/mandant.py)
  - [backend/app/models/mandant_contact.py](/root/askb/backend/app/models/mandant_contact.py)
- Spaltenbild analog [backend/app/models/customer.py](/root/askb/backend/app/models/customer.py) und [backend/app/models/customer_contact.py](/root/askb/backend/app/models/customer_contact.py) (company/name/adress/email/phone/status/notes + SoftDelete/Timestamps).
- Alembic-Migration ergänzen in [backend/alembic/versions](/root/askb/backend/alembic/versions).

### C2. API- und Matching-Integration (additiv)
- Neue Routes ergänzen (analog Kunden):
  - [backend/app/api/routes/mandants.py](/root/askb/backend/app/api/routes/mandants.py)
  - [backend/app/api/routes/mandant_contacts.py](/root/askb/backend/app/api/routes/mandant_contacts.py)
- Identity-Resolver in [backend/app/services/email_stage.py](/root/askb/backend/app/services/email_stage.py) um Mandant/Mandant-Contact Kandidaten erweitern.

## Arbeitsstrom D – Dokumentenrouter/Navigation/UX

### D1. Dokumentenrouter-Detail (add-only, keine Entfernung)
- Bestehenden Router in [backend/app/api/routes/documents.py](/root/askb/backend/app/api/routes/documents.py) unverändert lassen.
- Additiv Invoice-Route-Modul ergänzen (z. B. [backend/app/api/routes/documents_invoices.py](/root/askb/backend/app/api/routes/documents_invoices.py)); alte Endpoints als kompatibler Pfad erhalten.

### D2. Navigation umlabeln + Untermenü-Design
- Labels in [frontend/src/app/navigation.js](/root/askb/frontend/src/app/navigation.js) additiv anpassen:
  - Hauptpunkt: `Dokumente`
  - Unterpunkt bisher „Dokumente“ -> `Nachweise SU`
  - zusätzlicher Unterpunkt `Rechnungen` (Dokumentenliste Rechnungen)
- Darstellung in [frontend/src/layouts/AppShell.jsx](/root/askb/frontend/src/layouts/AppShell.jsx):
  - kleinere Typografie Unterpunkte,
  - dünne Haarlinie zwischen Unterpunkten (nur ergänzende Klassen/Markup).

### D3. Neue Rechnungs-Dokumentenliste unter Dokumente
- Neue Seite [frontend/src/pages/DocumentsInvoicesPage.jsx](/root/askb/frontend/src/pages/DocumentsInvoicesPage.jsx) ergänzen (Quelle: `/documents/invoices`).
- Route additiv in [frontend/src/app/router.jsx](/root/askb/frontend/src/app/router.jsx): `/dokumente/rechnungen`.

## Arbeitsstrom E – Prozessanzeigen im Wizard korrekt machen

### E1. 100%-Balken nur bei echten Gates
- In [frontend/src/pages/EmailImportWizardPage.jsx](/root/askb/frontend/src/pages/EmailImportWizardPage.jsx):
  - Prozess-100% nur wenn `checks_done==checks_total` **und** OCR-Gate erfüllt (`all attachments done|skipped`).
  - 100%-Balken grün (`success`) bei erfülltem Gate.

### E2. Separater Balken für Dokumenten-Matching
- In [frontend/src/pages/EmailImportWizardPage.jsx](/root/askb/frontend/src/pages/EmailImportWizardPage.jsx):
  - zweite Progressbar nur für Matching (`matching_score` / Matching-Checks),
  - getrennte Beschriftung von OCR-Fortschritt.

### E3. Hidden Autofill UX ohne Formular-Öffnen sichtbar machen
- Im gleichen Screen klarer Indikator „OCR/Analyse im Hintergrund läuft“ + `fillable_count` erst nach Abschluss aktualisieren.
- Attachments-Query Retry/Timeout additiv optimieren.

## Ablaufdiagramm Zielzustand (Erstlauf)
```mermaid
flowchart TD
    ingestStart[RunStart] --> msgUpsert[StageItemUpsert]
    msgUpsert --> attStore[AttachmentStoreHash]
    attStore --> ocrQueue[EnrichmentQueue]
    ocrQueue --> ocrAnalyze[AnalyzeAttachmentWorker]
    ocrAnalyze --> typedExtract[TypedExtractAndSecondPass]
    typedExtract --> prefillCache[PersistPrefillAndFlags]
    prefillCache --> itemMatch[RecomputeItemMatching]
    itemMatch --> ocrGate{AllAttachmentsDoneOrSkipped}
    ocrGate -->|No| keepProcessing[KeepMailStateProcessing]
    ocrGate -->|Yes| readyReview[SetReadyForReview]
```

## Verifikation & Abnahmekriterien
- Reproduktionsrun mit deiner Run-ID-Klasse (inkl. Fehlerfällen) liefert bei Invoice-Anhängen im Erstlauf keine 5/23-Stagnation mehr.
- Kein `DocumentType.deleted_at` Crash mehr.
- `list attachments` liefert stabil ohne 15s Timeout.
- `recipient_company` enthält keine normativen Satzfragmente mehr.
- Netto-Regel erfüllt: kein Rechnen, fallback Brutto=Netto bei Tax-Exchange.
- UI zeigt getrennte, logische Balken (OCR vs Matching), 100% nur wenn OCR wirklich fertig.

## Risiken und Absicherung
- Migrationen (`document_types.deleted_at`, `mandant*`) mit Vorab-Schema-Check und Rollback-Skript.
- Neue Router/Navigation nur additiv; bestehende Endpoints/Routes bleiben aktiv.
- Feature-Flags für neue OCR-Gates und neue Matching-Parser, damit schrittweise Aktivierung möglich ist.