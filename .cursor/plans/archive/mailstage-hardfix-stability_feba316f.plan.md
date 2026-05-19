---
name: mailstage-hardfix-stability
overview: Tiefe Stabilisierung der Stage-I Pipeline, damit Textlayer-PDFs deterministisch ohne Vision durchlaufen, Anhänge zuverlässig angezeigt werden und keine hängenden queued/pending Zustände mehr entstehen.
todos:
  - id: hardfix-backend-status-invariants
    content: Status-Invarianten + Fast/Slow Verarbeitung in email_stage robust machen
    status: pending
  - id: hardfix-background-stability
    content: Parallel-Worker/Endlosschleifen im mail_stage background runner eliminieren
    status: pending
  - id: hardfix-preview-file-resolve
    content: Preview/Download Hash-first und deterministische Fehlerpfade absichern
    status: pending
  - id: hardfix-frontend-status-truth
    content: UI-Statusanzeige auf echte Pipelinezustände umstellen
    status: pending
  - id: hardfix-repair-script
    content: Einmaliges Repair-Script für inkonsistente queued/pending Alt-Rows erstellen
    status: pending
  - id: hardfix-e2e-validation
    content: E2E-Verifikation auf betroffener Datei + queued Stichprobe mit Ergebnisreport
    status: pending
isProject: false
---

# Mail-Stage Hardfix (ohne Workarounds)

## Zielbild

- Kein falsches `OCR läuft` bei bereits vorhandenem Text.
- Kein Hängenbleiben in `queued/pending` ohne Fortschritt.
- `Dokument ansehen` lädt deterministisch (lokal/hash-first), auch bei Alt-Daten.
- Textlayer-PDFs lösen **nie** unnötig Vision aus.

## Befund aus Live-Checks

- Für den gemeldeten Hash (`92e8d5...`) ist in DB bereits `done` mit Text vorhanden, während UI zeitweise `queued/pending` zeigt -> Statusinkonsistenz zwischen Pipeline/Zustandsanzeige.
- Es existieren parallel noch mehrere `queued` Rows in Stage-I, bei denen `text_is_empty=False` im UI erscheint -> Statusmodell ist nicht robust genug gegen Alt-/Race-Zustände.
- Backend zeigte zeitweise Health-Timeouts unter Last (lange/parallel laufende Enrichment-Aufrufe), wodurch Liste/Preview nicht zuverlässig nachgeladen werden.

## Umsetzungsplan

1. **Status-Invarianten im Backend hartziehen**
   - In [`/root/askb/backend/app/services/email_stage.py`](/root/askb/backend/app/services/email_stage.py):
     - zentrale Normalisierung: Wenn Text/Features vorliegen, Status nicht als `queued/pending` zurücklassen.
     - klare Übergänge `queued -> processing -> done/failed` und Schutz gegen Rückfall auf `queued` ohne echten Requeue-Grund.
     - Slow/Fast-Pfad weiter text-first, aber ohne Starvation (kontrolliertes Slow-Budget + Fortschrittskriterium).

2. **Hänger-/Thread-Stabilität für Background-Enrichment**
   - In [`/root/askb/backend/app/api/routes/mail_stage.py`](/root/askb/backend/app/api/routes/mail_stage.py):
     - Background-Enrichment nur einmal pro Mailbox aktiv (Guard gegen Parallel-Worker).
     - Abbruchkriterien bei fehlendem Fortschritt + kein aktiver Run (Endlosschleifen verhindern).
     - saubere Telemetrie in Run-Progress (`attachment_counts`, idle/stale indicator) für verlässliche UI-Signale.

3. **Anhänge/Preview robust machen (Hash-first + Alt-Daten)**
   - In [`/root/askb/backend/app/api/routes/mail_stage.py`](/root/askb/backend/app/api/routes/mail_stage.py):
     - File-Resolve strikt lokal/hash-first, anschließend konsistente Rückschreibung auf `existing_document_id`.
     - für Preview-Fehler klare technische Gründe statt stiller Pending-Zustände.
   - In [`/root/askb/backend/app/schemas/email_stage.py`](/root/askb/backend/app/schemas/email_stage.py):
     - Rückgabe der Felder vereinheitlichen, die UI für eindeutige Anzeige braucht.

4. **UI-Statuslogik entkoppeln von fehleranfälligem Einzel-Flag**
   - In [`/root/askb/frontend/src/pages/EmailImportWizardPage.jsx`](/root/askb/frontend/src/pages/EmailImportWizardPage.jsx):
     - `OCR läuft` nur wenn tatsächlich `processing`/aktiver Queue-Fortschritt.
     - wenn Text vorhanden + Analyse fertig, niemals Spinner-Texte anzeigen.
     - `Dokument ansehen` nicht von irrelevanten OCR-Flags blockieren.
   - In [`/root/askb/frontend/src/lib/api.js`](/root/askb/frontend/src/lib/api.js):
     - konsistente Nutzung der gleichen Mail-Stage Route + robustere Fehlerbehandlung für File-Blob.

5. **Einmalige Daten-Reparatur für bereits kaputte Stage-Rows**
   - Neues Repair-Script unter [`/root/askb/backend/scripts/`](/root/askb/backend/scripts/):
     - identifiziert inkonsistente Rows (`queued/pending` trotz vorhandenem Text/Features/Datei),
     - setzt deterministisch korrekte Status,
     - erzeugt Report (vorher/nachher) für Nachvollziehbarkeit.

6. **Verifikation (End-to-End auf deinem Setup)**
   - Prüfen auf betroffener Datei + Stichprobe über alle queued Rows:
     - Stage-Liste Status,
     - `Dokument ansehen` / Download,
     - keine unnötigen Vision-Läufe,
     - Queue-Fortschritt läuft durch bis `done/failed`.

## Datenfluss nach Fix

```mermaid
flowchart TD
  stageRow[StageRowQueued] --> statusGuard[StatusInvariantGuard]
  statusGuard -->|textOrFeaturesPresent| markDone[MarkDoneDeterministic]
  statusGuard -->|noText| fastSlowGate[FastSlowGate]
  fastSlowGate -->|fastPath| parseTextLayer[ParsePdfTextLayer]
  fastSlowGate -->|slowPathControlled| visionPath[VisionOnlyNoTextInvoice]
  parseTextLayer --> finalizeState[FinalizeAttachmentState]
  visionPath --> finalizeState
  finalizeState --> uiModel[UnifiedUiState]
  finalizeState --> fileResolve[HashFirstFileResolve]
  fileResolve --> previewReady[PreviewAndDownloadReady]
```

## Betroffene Dateien (freigegebener Scope)

- [`/root/askb/backend/app/services/email_stage.py`](/root/askb/backend/app/services/email_stage.py)
- [`/root/askb/backend/app/api/routes/mail_stage.py`](/root/askb/backend/app/api/routes/mail_stage.py)
- [`/root/askb/backend/app/schemas/email_stage.py`](/root/askb/backend/app/schemas/email_stage.py)
- [`/root/askb/frontend/src/pages/EmailImportWizardPage.jsx`](/root/askb/frontend/src/pages/EmailImportWizardPage.jsx)
- [`/root/askb/frontend/src/lib/api.js`](/root/askb/frontend/src/lib/api.js)
- [`/root/askb/backend/scripts/`](/root/askb/backend/scripts/)