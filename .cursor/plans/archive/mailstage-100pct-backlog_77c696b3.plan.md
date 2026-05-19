---
name: mailstage-100pct-backlog
overview: Detaillierter Backlog zur Härtung der Mail-Stage/Rechnungsklassifizierung auf deterministischen Text-first-Betrieb, strikt serielle Verarbeitung und logisch vollständige 23/23-Ergebnisse mit korrektem Matching.
todos:
  - id: bp01-classification-arbitration
    content: "Klassifikations-Arbitration einführen: Heuristik/Policy primär, LLM nur Proposal mit Guard-Reason-Codes"
    status: completed
  - id: bp02-global-serial-guard
    content: Globalen Serial-Guard + Idempotenz pro Attachment für enrich/analyze/reclassification implementieren
    status: completed
  - id: bp03-frontend-single-analysis-path
    content: Frontend auf einen einzigen auto-analyze Pfad am pipeline_state.contract konsolidieren
    status: completed
  - id: bp04-logical-23-of-23-contract
    content: Finalize-Contract auf logische Vollständigkeit (provided/derived/allowed_empty/missing_invalid) umstellen
    status: completed
  - id: bp05-stage-ready-redefinition
    content: is_ready_for_stage_list auf finalize_contract_complete + matching_ready + text/classification_ready umstellen
    status: completed
  - id: bp06-matching-hardening
    content: Top-Fehlmuster 22/23 und mismatch deterministisch schließen, Identity-first Matching priorisieren
    status: completed
  - id: bp07-learning-drift-versioning
    content: Learning-Memory versionieren, manual-corrected priorisieren, Drift-Detection mit Reclassification-Trigger ergänzen
    status: completed
  - id: bp08-regression-kpi-suite
    content: Guard-Suite und Batch-KPI-Report erweitern und als Abnahme-Nachweis standardisieren
    status: completed
isProject: false
---

# Mail-Stage 100%-Backlog + Tiefenanalyse

## Verbindlicher Scope (freigegeben)

- Nur Mail-Stage + Rechnungs-Klassifizierung.
- Keine Änderungen außerhalb dieser Domäne.
- Primäre Dateien:
  - [/root/askb/backend/app/services/email_stage.py](/root/askb/backend/app/services/email_stage.py)
  - [/root/askb/backend/app/api/routes/mail_stage.py](/root/askb/backend/app/api/routes/mail_stage.py)
  - [/root/askb/backend/app/services/document_invoices.py](/root/askb/backend/app/services/document_invoices.py)
  - [/root/askb/backend/app/services/invoice_policy_engine.py](/root/askb/backend/app/services/invoice_policy_engine.py)
  - [/root/askb/frontend/src/pages/EmailImportWizardPage.jsx](/root/askb/frontend/src/pages/EmailImportWizardPage.jsx)
  - [/root/askb/backend/scripts/*mailstage*](/root/askb/backend/scripts/)

## Tiefenanalyse (Ist vs Soll)

- **Ist-Stärke**
  - Text-first Ingest ist vorhanden, Archivschutz in Stage-Liste ist vorhanden, Stage-ready-Gate ist bereits streng.
- **Ist-Defekte (Root Causes)**
  - LLM kann die Heuristik-Klassifikation direkt überschreiben (nicht nur Proposal).
  - Serielle Verarbeitung ist nur im Enrichment-Worker gelockt; Analyze/Reclassification können parallel schreiben.
  - Frontend hat weiterhin einen zweiten Auto-Analyze-Pfad, der unsaubere Trigger erzeugen kann.
  - 23/23 wird aktuell zu stark als „Feld gefüllt“ gelesen statt „logisch vollständig + korrekt abgeleitet“.
  - Learning-Memory ist vorhanden, aber Drift-/Versionslogik noch nicht stark genug in den Stage-Pfad integriert.

## Zielbild (Best Practice)

```mermaid
flowchart TD
  ingest[IngestAttachment] --> textCheck[TextCheckCacheTextlayer]
  textCheck -->|textFound| classify[HeuristicAndPolicyClassification]
  textCheck -->|noText| vision[VisionOCR]
  vision --> classify
  classify --> derive[DeterministicFieldDerivation]
  derive --> validate[FinalizeContractValidation]
  validate --> match[EntityMatching]
  match --> gate[StageReadyGate]
  gate -->|ready| stageDone[StageOneReadyList]
  gate -->|openOrError| worklist[OpenWorklist]
  stageDone --> commit[CommitArchive]
  commit --> archiveGuard[ArchiveExclusionGuard]
```

## 23/23-Definition (neu, fachlich korrekt)

- 23/23 bedeutet **logisch vollständiger Finalize-Contract**, nicht blind „alle Felder non-empty“.
- Beispiele (wie von dir vorgegeben):
  - Keine USt angegeben, aber valide Reverse-Charge/Steuerlogik -> deterministisch `0`/`0.00` ableiten, Feld gilt als erfüllt.
  - Einzelunternehmer ohne Firmenname -> `sender_company` darf leer bleiben, wenn Sender-Typ + Name/Adresse plausibel erfüllt sind.
- Dafür wird pro Feld ein Erfüllungsstatus geführt: `provided | derived | allowed_empty | missing_invalid`.

## Umsetzungsplan (sequenziell)

1. **Klassifikationshoheit fixieren (LLM nur Proposal)**
   - In `email_stage` Klassifikations-Arbitration einführen: Heuristik/Deterministik als Primärquelle, LLM nur als Vorschlag mit Guard-Regeln.
   - LLM-Override nur bei explizit erlaubten Fällen + nachvollziehbarem Reason-Code.

2. **Global-serielle Ausführung sicherstellen**
   - Gemeinsamen Serial-Guard für `enrich`, `analyze`, `reclassification` einführen (nicht nur Worker-intern).
   - Idempotenzschutz je Attachment (`version/checkpoint`) ergänzen, damit Doppeltrigger keine Zustandsrennen auslösen.

3. **Frontend auf einen synchronen Analysepfad reduzieren**
   - Einen einzigen Auto-Analyze-Triggerpfad nutzen, vollständig am `pipeline_state.contract` orientiert.
   - Kein Trigger mehr aus stale `selectedAttachment`-Snapshot.

4. **Finalize-Contract auf „logische Vollständigkeit“ umstellen**
   - In `invoice_policy_engine` explizite Derivationsregeln und `allowed_empty`-Regeln ergänzen.
   - `document_invoices` nutzt diese Entscheidung als harte Quelle für 23/23-Erfüllung.

5. **Stage-Ready-Gate fachlich präzisieren**
   - `is_ready_for_stage_list` basiert auf: `text_ready`, `classification_ready`, `matching_ready`, `finalize_contract_complete`.
   - Nicht auf rohes „alle prefill-Felder non-empty“.

6. **Matching-Qualität auf 100%-Ziel trimmen**
   - Häufigste 22/23+matched/needs_review-Fälle als Prioritätsliste auswerten.
   - Deterministische Matching-Checks (Identity-first) vor LLM-Signalen erzwingen.

7. **Learning-Memory produktionsfest machen**
   - Versionierte Memory-Sources (`auto`, `manual_corrected`) strikt trennen.
   - Drift-Detection (Template/Strukturfingerprint-Wechsel) -> automatische Re-Klassifizierungspflicht.

8. **Regression- & Betriebs-Guardrails**
   - Erweiterte Guard-Skripte: LLM-Override-Verstöße, Parallelitätsverstöße, Gate-Fehlentscheidungen, Archive-Leak.
   - KPI-Report pro Batch: `ready_rate`, `logical_23_23_rate`, `match_precision`, `rework_rate`, `race_incidents`.

## Akzeptanzkriterien (Definition of Done)

- Kein Attachment-Race: maximal eine aktive Analyse pro Attachment global.
- Kein LLM-Direct-Override ohne Reason-Code und Guard-Pass.
- Stage-1 zeigt nur fachlich vollständige (`finalize_contract_complete`) + matched Fälle.
- Archivierte Mails erscheinen nie wieder in Stage-1.
- 23/23 ist logisch korrekt (inkl. abgeleiteter/erlaubt-leerer Felder), nicht kosmetisch.
- Stabiler Batchbetrieb ohne Prozessüberläufe und ohne UI-Zustandssprünge.

## Verifikationsreihenfolge

1. Unit-Tests Policy/Derivation + Arbitration.
2. Service-Tests für Serial-Guard und Idempotenz.
3. API-Tests für `analysis_status`/`is_ready_for_stage_list`.
4. Frontend-Behavior-Test für Single Auto-Analyze-Pfad.
5. 50-Mail Realbatch-Report mit Vorher/Nachher-Metriken.

## Deliverables

- Technischer Backlog (oben), mit implementierbaren Arbeitspaketen.
- Erweiterte Validierungs-Skripte unter `backend/scripts`.
- Ein finaler Audit-Report mit Metrikvergleich und Rest-Risiken.