---
name: invoice-policy-architecture-cut
overview: "Big-Bang Umbau der Rechnungsvalidierung in der Mail-Stage: zentrale Policy-Entscheidung, LLM nur als Proposal, deterministischer Finalize-Contract, lernende Persistenz und belastungssichere Prüfung bei unveränderter bestehender UI/UX."
todos:
  - id: t01_baseline_inventory
    content: Ist-Stand inventarisieren (alle Invoice-Schreibpfade, Validatoren, Statusquellen) und Freeze der Zielschnittstellen dokumentieren
    status: completed
  - id: t02_policy_schema_contracts
    content: Neue Policy-Schemas erstellen (InvoiceInputContext, InvoiceProposalSet, PolicyDecision, FinalizeContract inkl. Reason-Code-Katalog)
    status: completed
  - id: t03_db_migration_invoice_text_columns
    content: Alembic-Migration für documents_invoices mit invoices_text_original und invoice_text_german hinzufügen
    status: completed
  - id: t04_model_and_schema_wiring
    content: SQLAlchemy-Modelle und API-Schemas auf neue Textspalten und FinalizeContract-Strukturen erweitern
    status: completed
  - id: t05_translation_in_classification_flow
    content: PL->DE Translation verpflichtend in OCR/Klassifizierungsfluss verankern (Original und Deutschtext persistieren)
    status: completed
  - id: t06_policy_engine_core
    content: InvoicePolicyEngine als zentrale hard-rule Instanz implementieren und deterministische Feldentscheidungen liefern
    status: completed
  - id: t07_llm_proposal_only_refactor
    content: LLM auf proposal-only umbauen (keine direkten finalen Feldschreibungen außerhalb PolicyEngine)
    status: completed
  - id: t08_finalize_contract_enforcement
    content: Alle Persist-Pfade auf FinalizeContract erzwingen (build preview, confirm, upsert invoice)
    status: completed
  - id: t09_unified_validation_layer
    content: Mail-stage confirm validation und invoice finalize validation in gemeinsame Contract-Validierung überführen
    status: completed
  - id: t10_logical_invariant_guards
    content: Harte Invarianten gegen logisch unsinnige Werte implementieren (13b/TaxExchange/Payment-Noise/Recipient-Regeln/EUR-Regeln)
    status: completed
  - id: t11_learning_store_design
    content: Lernspeicher-Design implementieren (positive/negative Signals, Versionierung, Fingerprints, Drift-Erkennung)
    status: completed
  - id: t12_learning_feedback_ingestion
    content: Lernfeedback aus unkorrigierten finalen und korrigierten Fällen persistieren und priorisiert auswerten
    status: completed
  - id: t13_learning_retrieval_path
    content: Lernretrieval in Proposal-Pfad integrieren (vor LLM) mit Policy-sicherer Absicherung
    status: completed
  - id: t14_status_model_backend
    content: Einheitliches OCR/Matching/Validation PipelineState backendseitig implementieren
    status: completed
  - id: t15_api_compat_adapter
    content: API-Kompatibilitätsadapter liefern damit bestehende Frontend-UX unverändert bleibt
    status: completed
  - id: t16_field_cleanup_migration
    content: Euro-/Tax-Feldlogik bereinigen inkl. Migration/Backfill und klarer Canonical-Amount-Regeln
    status: completed
  - id: t17_backfill_invoice_texts
    content: Backfill für bestehende Rechnungen durchführen (invoices_text_original und invoice_text_german)
    status: completed
  - id: t18_observability_audit_payloads
    content: Explainability-Payloads und strukturierte Fehlercodes für Ablehnungen/Blocking-Reasons ausrollen
    status: completed
  - id: t19_determinism_tests
    content: Determinism-Tests für identische Inputs über run/analyze/confirm hinzufügen
    status: completed
  - id: t20_regression_tests_known_failures
    content: Regressionssuite für bekannte Fehlerbilder (recipient/company noise, 4/23, duplicate preview, tax rules) ergänzen
    status: completed
  - id: t21_load_test_1000_docs
    content: Lasttest mit 1000 Dokumenten durchführen und KPIs erfassen (logic_violation_rate, p95, auto-finalize-rate)
    status: completed
  - id: t22_hardening_and_cutover
    content: Big-Bang Cutover absichern (Deployment-Reihenfolge, Smoke-Checks, Rollback-Plan)
    status: completed
isProject: false
---

# Mail-Stage Rechnungsvalidierung Architektur-Schnitt (Big-Bang)

## Detaillierte Abarbeitungs-Checkliste (sequenziell)

- [ ] **T01** Ist-Stand inventarisieren (Schreibpfade, Validatoren, Statusquellen, API-Verträge einfrieren).
- [ ] **T02** Policy-Schemas und Reason-Codes definieren.
- [ ] **T03** Migration für `invoices_text_original` + `invoice_text_german` erstellen.
- [ ] **T04** Modelle/Schemas verdrahten (DB + API).
- [ ] **T05** Translation PL->DE als Pflichtschritt in Klassifizierung integrieren.
- [ ] **T06** `InvoicePolicyEngine` Kern implementieren.
- [ ] **T07** LLM strikt auf Proposal-only umbauen.
- [ ] **T08** FinalizeContract über alle Persist-Pfade erzwingen.
- [ ] **T09** Validierungslayer vereinheitlichen.
- [ ] **T10** Harte Logik-Invarianten implementieren (No-Nonsense Guards).
- [ ] **T11** Lernspeicher designen (Signals, Fingerprints, Drift).
- [ ] **T12** Feedback-Ingestion (unkorrigiert + korrigiert) implementieren.
- [ ] **T13** Lern-Retrieval vor LLM integrieren (Policy-sicher).
- [ ] **T14** Einheitliches PipelineState-Modell backendseitig ausrollen.
- [ ] **T15** API-Kompatibilitätsadapter liefern (UX unverändert).
- [ ] **T16** Euro-/Tax-Feldbereinigung mit Migration/Backfill umsetzen.
- [ ] **T17** Altbestand-Backfill für Invoice-Textspalten durchführen.
- [ ] **T18** Explainability/Audit-Payloads und Fehlercodes ausrollen.
- [ ] **T19** Determinismus-Tests implementieren.
- [ ] **T20** Regressionssuite für bekannte Fehlerbilder abschließen.
- [ ] **T21** Lasttest (1000 Dokumente) und KPI-Auswertung durchführen.
- [ ] **T22** Big-Bang Cutover mit Rollback-Absicherung durchführen.

## Nicht verhandelbare Pflichtpunkte (hart fixiert)

- [ ] In `documents_invoices` werden **verbindlich** genau diese Textspalten eingeführt:
  - `invoices_text_original`
  - `invoice_text_german`
- [ ] Polnisch -> Deutsch Translation ist **Pflichtbestandteil** des Klassifizierungsprozesses (kein optionaler Nebenschritt).
- [ ] Reihenfolge ist fix:
  1. OCR erzeugt `invoices_text_original`
  2. Translation erzeugt `invoice_text_german`
  3. Klassifizierung/Matching läuft primär auf `invoice_text_german` mit Fallback auf Originaltext
- [ ] Ohne diese Punkte gilt der Architektur-Schnitt als **nicht abgenommen**.

## Detailanalyse (Ist-Stand und Hauptursachen)

- Die Entscheidungslogik ist aktuell auf mehrere Pfade verteilt: Klassifizierung in `[/root/askb/backend/app/services/email_stage.py](/root/askb/backend/app/services/email_stage.py)` läuft teils heuristisch, teils LLM-basiert, teils attachment-basiert; dabei werden Felder wie `classification_source` und `classification_type` später erneut überschrieben.
- LLM wird heute nicht nur als Vorschlag behandelt: in `_extract_attachment_features`, `_llm_extract_by_doc_type`, `_llm_invoice_second_pass` und Merge-Logik in `build_attachment_invoice_preview` kann Proposal in effektive Daten übergehen, ohne zentralen, typisierten Final-Entscheider.
- Validation ist verteilt und semantisch uneinheitlich: `_validate_confirmable` (mail-stage commit gate) und `_validate_invoice_fields_for_finalize` (invoice finalize gate) prüfen ähnliche Dinge mit unterschiedlichen Regeln/Fehlerformen.
- Statusmodell ist fragmentiert über Item/Attachment/Run/Live-Log: `ocr_status`, `analysis_status`, `processing_state`, `matching_status`, `ocr_ready`, `matching_score`, `matching_percent`, `checks[]`; Frontend in `[/root/askb/frontend/src/pages/EmailImportWizardPage.jsx](/root/askb/frontend/src/pages/EmailImportWizardPage.jsx)` muss daraus eigene Prozentlogik ableiten.
- Diese Verteilung erklärt die Schleifenfehler: gleiche Rechnung kann je nach Einstiegspunkt (run vs manual analyze vs list call mit/ohne llm fallback) unterschiedliche Feldwerte, Scores und Freigabestatus bekommen.

## Zielbild (Soll-Architektur)

- **InvoicePolicyEngine (hard-rules only)** ist die einzige Instanz, die aus Inputs (OCR, Heuristik, DB-Referenzen, LLM-Proposals) eine verbindliche, nachvollziehbare Entscheidung erzeugt.
- **LLM nur Proposal**: LLM liefert ausschließlich `proposals`, niemals final persisted values ohne Policy-Akzeptanz.
- **Deterministischer Finalize-Contract**: typisiertes Ergebnisobjekt mit `accepted_fields`, `rejected_fields`, `rejection_reasons`, `blocking_reasons`, versioniert und API-stabil.
- **Einheitliches Statusmodell**: ein Pipeline-State für OCR/Matching/Validation mit klaren Stages, Prozenten, Countern und current step; backendseitig konsolidiert und in bestehende API/UX kompatibel abgebildet.
- **UX-Invarianz**: vorhandene Frontend-Visualisierung und Nutzerfluss bleiben unverändert; Änderungen erfolgen ausschließlich hinter API/Backend-Adaptern.
- **Lernende Persistenz**: wiederkehrende Rechnungen desselben Subunternehmers erzeugen regelkonforme, versionierte Lernartefakte (nur als proposal-prior, nie als final override ohne Policy).

```mermaid
flowchart TD
  ingest[IngestMessageAndAttachments] --> ocr[RunOcrAndTextExtraction]
  ocr --> heur[HeuristicExtraction]
  heur --> llmProposal[BuildLlmProposalOnly]
  llmProposal --> policy[InvoicePolicyEngine]
  policy --> finalizeContract[FinalizeContractTyped]
  finalizeContract --> persist[PersistDeterministicResult]
  persist --> status[UpdateUnifiedPipelineState]
  status --> adapter[ApiCompatibilityAdapter]
  adapter --> api[MailStageApiResponse]
  api --> ui[EmailImportWizardUi]
```

## Freigegebener Scope (Allow-List für diesen Schnitt)

- Backend Kernlogik:
  - `[/root/askb/backend/app/services/email_stage.py](/root/askb/backend/app/services/email_stage.py)`
  - `[/root/askb/backend/app/services/document_invoices.py](/root/askb/backend/app/services/document_invoices.py)`
  - `[/root/askb/backend/app/api/routes/mail_stage.py](/root/askb/backend/app/api/routes/mail_stage.py)`
  - `[/root/askb/backend/app/api/routes/documents_invoices.py](/root/askb/backend/app/api/routes/documents_invoices.py)`
  - `[/root/askb/backend/app/schemas/email_stage.py](/root/askb/backend/app/schemas/email_stage.py)`
- Neue Backend-Module (additiv) unter:
  - `[/root/askb/backend/app/services/invoice_policy_engine.py](/root/askb/backend/app/services/invoice_policy_engine.py)`
  - `[/root/askb/backend/app/schemas/invoice_policy.py](/root/askb/backend/app/schemas/invoice_policy.py)`
- Datenmodell/Migrationen (breaking cleanup erlaubt):
  - `[/root/askb/backend/app/models/document_invoice.py](/root/askb/backend/app/models/document_invoice.py)`
  - `[/root/askb/backend/alembic/versions/*](/root/askb/backend/alembic/versions/)`
- Frontend Scope:
  - **Keine UX/Visualisierungsänderungen** in `[/root/askb/frontend/src/pages/EmailImportWizardPage.jsx](/root/askb/frontend/src/pages/EmailImportWizardPage.jsx)`.
  - Nur falls zwingend: minimaler Kompatibilitäts-Hook in `[/root/askb/frontend/src/lib/api.js](/root/askb/frontend/src/lib/api.js)` ohne UI-Verhaltensänderung.
- Fachlicher Scope:
  - **Nur Rechnungsvalidierung/-finalisierung**; keine Ausweitung in andere Dokumenttypen im selben Cut.

## Umsetzungsplan (Detail)

### 1) Policy-Domain einführen (zentral, typisiert)

- Neue typisierte DTOs/Schemas erstellen:
  - `InvoiceInputContext` (OCR text, extracted tokens, db candidates, duplicate metadata)
  - `InvoiceProposalSet` (heuristic proposal, llm proposal, identity proposal)
  - `PolicyDecision` (accepted/rejected je Feld + reason codes)
  - `FinalizeContract` (persistable values + blocking reasons + explainability blob)
- Reason-Code-Katalog festlegen (stabil, maschinenlesbar), z. B. `rule_reverse_charge_forced`, `rule_recipient_lastname_only`, `reject_tax_exchange_as_name`, `reject_currency_non_eur_total`.
- `InvoicePolicyEngine.evaluate(context, proposals) -> FinalizeContract` als einzige Final-Entscheidung implementieren.

### 2) LLM strikt als Proposal kapseln

- In `email_stage.py` alle LLM-Ergebnisse in Proposal-Strukturen umleiten; kein direkter Feld-Write mehr in `extracted_features` als final.
- `_llm_invoice_second_pass` semantisch in proposal namespace verschieben oder ersetzen durch policy-compatible proposal source.
- `allow_llm_fallback`-Sonderfälle eliminieren und durch einheitlichen proposal path ersetzen, damit list/analyze/confirm identisches Ergebnis sehen.

### 3) Deterministischen Finalize-Contract verdrahten

- `build_attachment_invoice_preview` auf `FinalizeContract` umstellen: UI bekommt nur policy-final fields plus rejection reasons.
- `_validate_confirmable` und `_validate_invoice_fields_for_finalize` auf einen gemeinsamen Contract-Validator zusammenziehen.
- `upsert_invoice_by_document_id` nur noch Contract-Output akzeptieren (oder Contract daraus erzeugen), damit kein alternativer Persist-Pfad die Regeln umgehen kann.

### 4) Einheitliches Pipeline-Statusmodell definieren und durchziehen

- Neues Status-Schema (einheitlich für API/UI) definieren, z. B.:
  - stages: `ocr`, `heuristic_matching`, `db_crosscheck`, `llm_proposal`, `policy_validation`, `finalize`
  - je stage: `status`, `percent`, `done_count`, `total_count`, `error_count`, `current_step`
  - top-level: `overall_percent`, `is_blocked`, `blocking_reasons`
- In `mail_stage.py` und `email_stage.py` alle bisherigen Statusfelder auf dieses Modell mappen; nach außen kompatiblen Response über API-Adapter liefern.
- Frontend-Änderungen vermeiden: bestehende Felder weiter bedienen, intern aber aus dem neuen PipelineState ableiten.

### 5) Breaking Cleanup für Euro-/Tax-Felder sauber abschließen

- Canonical amount contract festlegen: `value_euro` (total), `value_net_euro`, `value_vat_euro`, `value_vat_percent`; `value_gross_euro` als legacy markieren/entfernen (gemäß breaking cleanup Entscheidung).
- Policy-Regeln erzwingen:
  - EUR total nie aus PLN ableiten, wenn EUR vorhanden.
  - Reverse-charge/§13b erzwingt `tax_exchange=true`, `value_vat_euro=0`, `value_vat_percent=0`.
  - Netto nur aus explizitem Netto oder definierter Tax-Exchange-Regel.
- Migration + Backfill-Skript für konsistente Alt-Daten durchführen.

### 5a) Rohrechnungstext in `documents_invoices` ergänzen (neu)

- In `documents_invoices` **verpflichtend** zwei Textfelder ergänzen:
  - `invoices_text_original` (OCR-Originaltext)
  - `invoice_text_german` (Deutsch-Übersetzung)
- Translation (Polnisch -> Deutsch) wird verpflichtender Schritt vor/innerhalb der Klassifizierung und Proposal-Bildung.
- Befüllung deterministisch aus bestehender OCR-Pipeline:
  - bevorzugt aus kanonischer Dokumentquelle (`documents.ocr_text`, `documents.translation_text_de`),
  - synchron beim Persistieren der Invoice-Metadaten, nicht nur temporär im stage payload.
- Klassifizierungs-/Matching-Reihenfolge festziehen:
  - OCR extrahiert `invoices_text_original`,
  - Translation erzeugt `invoice_text_german`,
  - Heuristik + LLM-Proposal arbeiten primär auf `invoice_text_german` mit Rückgriff auf Originaltext bei Ambiguität.
- Backfill für vorhandene Rechnungen ergänzen, damit Lernbasis sofort vollständig nutzbar ist.
- Datenschutz/Größe:
  - Textlängenlimit + Kompression/Hashing-Strategie für Performance und Storage-Kontrolle.

### 6) Beobachtbarkeit und Debugbarkeit

- FinalizeContract + PolicyDecision (kompakt) in stage attachment/item debug payload speichern (versioniert).
- API-Fehler für UI vereinheitlichen: strukturierte `code`, `field`, `reason`, `blocking`.
- Optionaler Audit-Endpoint für “warum wurde Feld X abgelehnt/akzeptiert” ergänzen.

### 7) Lernende Persistenz für wiederkehrende Rechnungen (neu)

- Lernartefakt pro `subunternehmer + sender_signature + template_fingerprint` speichern (versioniert, TTL/Invalidation, mit Quality-Score).
- Nur akzeptierte Policy-Entscheidungen als Lernsignal übernehmen (keine rohen LLM-Ausgaben).
- Lernnutzung als priorisierte Proposal-Quelle vor LLM, aber weiterhin vollständig durch PolicyEngine validiert.
- Negatives Lernen integrieren: wiederholt abgelehnte Feldmuster explizit markieren (`rejected_pattern_memory`), um Fehlvorschläge zu reduzieren.
- Drift-Schutz: bei Strukturabweichung oder OCR-Qualitätsabfall Lernartefakt nicht anwenden und auf normalen Pfad zurückfallen.

### 8) Teststrategie (Pflicht für Big-Bang)

- Unit-Tests für PolicyEngine reason codes und harte Invarianten.
- Determinism-Tests: gleicher Input -> identischer FinalizeContract (mehrfach/rerun).
- Integrationstests run/analyze/confirm inkl. duplicate-path und path-resolution.
- Contract-Tests API <-> Frontend für neues Statusmodell.
- Regressionsfälle exakt aus den bekannten Fehlerbildern (recipient company/name, tax_exchange, 4/23, duplicate with missing preview).
- Lasttests für 1000 Dokumente (gemischt, inkl. Duplikate) mit Zielmetrik-Tracking für Matchingquote, Latenz und Fehlerrate.

### 9) Performance- und Qualitätsziel (neu)

- Primärziel: **keine logisch unzulässigen Entscheidungen** (0 Toleranz für Policy-Verstöße wie `tax_exchange` als Name/Firma, falsche Währung trotz EUR, unlogische Recipient-Felder).
- Sekundärziel: hohe Automatisierung auf 1000 Dokumenten; Matchingquote ist nachgelagert zur Logik-Sicherheit.
- Pipeline-Beschleunigung:
  - Caching für OCR-Hashes/Proposal-Features.
  - Lernartefakt-Hit vor LLM-Call, LLM nur bei Policy-Unsicherheit.
  - Batchweise DB-Lookups und reduzierte Recompute-Pfade.
- Messung:
  - p50/p95 Laufzeit pro Attachment.
  - Quote `policy_accept_without_manual`.
  - Quote `llm_called`.
  - Fehlerbudget für `validation_blocked` und `ocr_failed`.
  - KPI `logic_violation_rate` muss bei 0 liegen.

### 10) Lernkreislauf (Best-Practice konkretisiert)

- Lernspeicher nutzt beide Signale:
  - **Unkorrigiert persistierte finale Fälle** als positives Stabilitätssignal.
  - **Korrigierte Fälle** als starkes Override-Signal (höhere Priorität als unkorrigierte Historie).
- Retrieval basiert auf:
  - 1:1 Text-Fingerprints (normalisiert),
  - Sender-/Subunternehmer-Signatur,
  - Strukturfingerprint (Positions-/Label-Muster) für Folgerechnungen.
- Erwartete Varianz bei Folgerechnungen:
  - Leistungstext/Betrag dürfen differieren ohne Neuklassifizierung.
  - Strukturbruch (typisch Rechnungsprogramm-Wechsel) löst automatische Drift-Erkennung und Re-Klassifizierungspfad aus.
- Best-Practice-Sicherheit:
  - Lernwissen bleibt **proposal-only**.
  - Jede gelernte Anwendung muss erneut durch `InvoicePolicyEngine` + Finalize-Validator.
  - Versions- und Zeitstempel je Lernartefakt für Rollback/Audit.

## Architektur-Gaps zu Best-Practice und konkrete Schließung

- Gap: mehrere Schreibpfade auf dieselben Felder -> Lösung: ein finaler Policy-Ausgang.
- Gap: LLM kann indirekt final wirken -> Lösung: proposal-only + rejectable by rules.
- Gap: Validation nur punktuell -> Lösung: typed FinalizeContract mit zentralem Validator.
- Gap: UI baut eigene Wahrheit aus verstreuten Feldern -> Lösung: ein versioniertes PipelineState-Objekt.
- Gap: Wiederkehrende Rechnungen profitieren nicht systematisch von früheren korrekten Entscheidungen -> Lösung: policy-sicheres Lernartefakt mit Drift-Kontrolle.
- Gap: Korrekturen werden nicht als systematisches Feedback priorisiert -> Lösung: dualer Lernkanal (auto-stabil + manuell-korrigiert, mit Korrekturpriorität).

## Rollout (Big-Bang, von dir gewählt)

- Branch mit vollständigem Switch ohne Legacy-Fallback.
- Migrations zuerst, dann Backend Contract, dann Frontend Umschaltung in derselben Auslieferung.
- Hard-stop deployment check: keine alten API-Reader mehr aktiv; nur neues Status-/Finalize-Schema.

## Abnahme-Kriterien

- Für identische Rechnung liefern run, manual analyze und confirm denselben finalen Satz an Feldern.
- `tax_exchange` wird nie als Name/Firma akzeptiert und erscheint als erklärter Reject.
- OCR/Matching/Validation Fortschritt in UI entspricht exakt den Backend-Stages ohne lokale Workarounds.
- Duplicate-Dokumente zeigen reproduzierbar Preview über kanonischen Pfad.
- Keine divergenten Werte durch unterschiedliche API-Endpunkte.
- UI/Visualisierung verhält sich für Nutzer unverändert (gleiches Look-and-feel und gleiche Interaktion).
- Lernpfad verbessert Wiederholungsfälle messbar und bleibt policy-konform (kein unvalidiertes Override).
- `logic_violation_rate = 0` in der Abnahme-Stichprobe.