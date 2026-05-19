---
name: mailstage-multi-attachment-stability
overview: Stabilize multi-attachment first-pass classification, prevent viewer breakage on attachment switching, and harden cross-DB matching with deterministic scoring and regression guardrails so small changes cannot re-break Stage-1 behavior.
todos:
  - id: ms01-attachment-ui-isolation
    content: Frontend Attachment-Flow isolieren (kein cross-attachment prefill bleed, viewer lifecycle stabilisieren)
    status: completed
  - id: ms02-quality-gate-contract
    content: Backend attachment quality gate und analyze decision pro Anhang schärfen
    status: completed
  - id: ms03-row-aggregation-conflict-safe
    content: Mail-row Aggregation konfliktfest machen (kein stilles Winner-Takes-All bei Mehrfachanhängen)
    status: completed
  - id: ms04-unified-crossdb-matching
    content: Einheitliches deterministisches Scoring über Subunternehmer/Lieferant/Kunde/Kontakte/Mandant umsetzen
    status: completed
  - id: ms05-diagnostic-guardrails
    content: Diagnose-first Cursor Rule + verpflichtende Abnahmechecks hinzufügen
    status: completed
isProject: false
---

# Mail-Stage Detailplan: Multi-Attachment + Matching Stabilization

## Ziel
- Zweiter/weiterer Anhang wird in der Erstinstanz stabil klassifiziert (kein Pflicht-Nachklick auf OCR/Analyse).
- Umschalten zwischen Anhängen bricht die Dokumentansicht nicht mehr.
- Subunternehmer/Dienstleister/Kundenkontakt/Mandant-Matching wird in einer deterministischen, einheitlichen Routine zusammengeführt.
- Änderungen sind regressionssicher durch feste Diagnose- und Abnahme-Guardrails.

## Beobachtete Root-Causes (aus Analyse)
- **Attachment-Bleed**: Mail-weite Klassifikation/Prefill überschreibt attachment-spezifische Sicht.
  - Aggregation in [backend/app/services/email_stage.py](/root/askb/backend/app/services/email_stage.py) (`_recompute_item_matching`, `_build_takeover_suggestion`).
- **Second attachment under-classified**: `classification_ready` ist zu schwach definiert (nur Hint vorhanden), daher fehlt Nachanalyse bei schwacher Qualität.
  - In [backend/app/services/email_stage.py](/root/askb/backend/app/services/email_stage.py) (`_attachment_contract`).
- **Viewer break on switch**: Blob-URL-Lifecycle und Query-Caching sind beim schnellen Hin-und-Herschalten fragil.
  - In [frontend/src/pages/EmailImportWizardPage.jsx](/root/askb/frontend/src/pages/EmailImportWizardPage.jsx) (`blobQuery`, `selectedAttachment`, revoke-Flow).
- **Matching-Drift**: Identity-Scoring und Research-Scoring verwenden unterschiedliche Korpora/Regeln.
  - In [backend/app/services/email_stage.py](/root/askb/backend/app/services/email_stage.py) (`_resolve_identity_candidates`, `_choose_identity_candidate`, `build_stage_item_research`, `_score_hits`).

## Umsetzungsphasen

### Phase 1: Stabilität ohne fachliche Erweiterung (Stop the bleeding)
1. **Attachment-isolated UI flow**
- Im Frontend Klassifizierungs-UI strikt an den aktuell selektierten Anhang koppeln.
- Beim Öffnen eines Anhanges kein unkontrolliertes Mergen von mail-weitem `takeover_suggestion` in attachment-spezifische Felder.
- Invoice-vs-Document-Zweig an attachment-spezifischer Klassifikation ausrichten (fallback nur explizit).

2. **Viewer lifecycle hardening**
- Blob-Loading auf attachment-id aus `queryKey` stabilisieren.
- Object-URL Erzeugung/Freigabe pro aktivem Attachment kapseln (keine stale URL Wiederverwendung).
- Defensive Guards beim Attachment-Wechsel (sofortige Nullung alter URL-Referenz).

3. **Fail-safe list/render protection**
- Listen-/Preview-Pfad darf bei Einzelattachment-Fehlern nicht 500en.
- Fehlerhafte Attachment-Preview wird isoliert markiert, Restliste bleibt auslieferbar.

### Phase 2: Multi-Attachment Erstklassifizierung robust machen
4. **Strengerer `classification_ready` Contract**
- `classification_ready` nicht nur „Hint vorhanden“, sondern qualitätsbasiert (z. B. Mindestfüllgrad/Contract-Signale pro Doc-Typ).
- Für schwache Erstklassifikation automatische Nachanalyse des betroffenen Attachments einplanen.

5. **Attachment-local inference first**
- Analyze-Pfad (`_analyze_attachment`) darf nicht von fremder Mail-Row-Klassifikation falsche OCR/Vision-Entscheidungen ableiten.
- Invoice/vision decision primär aus aktuellem Attachment (Name/MIME/attachment-hints), nicht aus fremdem Attachmentsieger.

6. **Mail-row aggregation entkoppeln**
- `_recompute_item_matching` so anpassen, dass bei Konflikt zwischen mehreren Anhängen keine aggressive Überschreibung der row-Klassifikation erfolgt.
- Konfliktzustand explizit markieren statt stiller Winner-Takes-All-Übernahme.

### Phase 3: Deterministisches Unified Matching (alle DBs)
7. **Einheitliche Candidate-Engine**
- Ein gemeinsamer Evidence-Blob und ein gemeinsamer Scoring-Kernel für:
  - Subunternehmer (Contractor)
  - Dienstleister/Lieferanten (Supplier)
  - Kunden + Kundenkontakte
  - Mandanten + Mandantenkontakte
- Einheitliche Reason-Codes + tie-breaker Reihenfolge (deterministisch).

8. **Research und Identity vereinheitlichen**
- `build_stage_item_research` auf denselben Scoring-Kernel umstellen wie Identity-Prematch.
- Keine divergenten Punktesysteme/Korpora mehr.

### Phase 4: Guardrails gegen Regressions
9. **Diagnose-first Regel als Cursor Rule**
- Neue Rule in `.cursor/rules`: vor jeder Mail-Stage-Änderung Pflichtdiagnose (Repro, Endpoint, DB-Zustand, Root-Cause, Abnahmebeweis).
- Verbot von Workaround-Patches ohne Root-Cause-Nachweis.

10. **Abnahmetests (Pflicht)**
- Multi-attachment Szenario (2+ PDFs, unterschiedliche Klassen): beide Anhänge erstklassifiziert ohne manuelle Nachanalyse.
- Schnelles Attachment-Toggling: Viewer stabil, kein „Dokument kann nicht angezeigt werden“.
- Cross-DB Matching Cases: einfache Treffer müssen automatisch gematcht werden.
- Stage-1 Session-Invarianten bleiben bestehen (Reload leer, aktueller Run füllt schrittweise).

## Geplante Dateien
- Backend Kernlogik: [backend/app/services/email_stage.py](/root/askb/backend/app/services/email_stage.py)
- API (falls attachment-scoped research param nötig): [backend/app/api/routes/mail_stage.py](/root/askb/backend/app/api/routes/mail_stage.py)
- Frontend Wizard: [frontend/src/pages/EmailImportWizardPage.jsx](/root/askb/frontend/src/pages/EmailImportWizardPage.jsx)
- Frontend API helper (optional Paramweitergabe): [frontend/src/lib/api.js](/root/askb/frontend/src/lib/api.js)
- Neue Diagnose-Regel: `.cursor/rules/mailstage-diagnostic-first.mdc`

## Architektur-Skizze (Soll)
```mermaid
flowchart TD
  attachmentSelect[AttachmentSelected] --> attachmentAnalyze[AnalyzeAttachmentLocal]
  attachmentAnalyze --> qualityGate[QualityGatePerAttachment]
  qualityGate -->|ready| attachmentPrefill[AttachmentScopedPrefill]
  qualityGate -->|weak| reanalyze[TargetedReanalyze]
  reanalyze --> attachmentPrefill
  attachmentPrefill --> uiForm[InlineEditorAttachmentScoped]
  attachmentAnalyze --> identityKernel[UnifiedIdentityScoringKernel]
  identityKernel --> rowMatch[RowMatchingState]
  rowMatch --> stageList[StageListRender]
```

## Risikominimierung
- Reihenfolge strikt: zuerst Stabilitätsfixes (Phase 1), dann fachliche Schärfung (Phase 2/3).
- Kleine, isolierte Commits pro Phase mit reproduzierbarem Vorher/Nachher-Test.
- Keine Drive-by-Änderungen außerhalb der oben genannten Dateien.