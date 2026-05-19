---
name: Stage Async Mailbox Recovery v2
overview: "Erweiterter Recovery-Plan für Stage-One mit Fokus auf Run-Hänger: stale Runs gezielt beenden, Fortschritt/Fehlergründe sichtbar machen und danach sauber neu anfahren."
todos: []
isProject: false
---

# Stage Async + Mailbox Recovery (mit Run-Kill/Recovery)

## Zielbild
- Stage-One zeigt pro Run und pro Item verlässliche Live-Fortschritte (Ingest, Attachment-Fetch, OCR, Matching, Persistenz).
- Hängende/lange laufende Jobs blockieren den Betrieb nicht mehr: stale Runs werden sauber erkannt und beendet.
- Voll-Rescan bleibt idempotent und erzeugt keine offenen Duplikate.
- Die Seite `E-Mail-Postfach` bleibt additive Archivsicht.

## Scope (unverändert)
- Backend:
  - [backend/app/services/email_stage.py](/root/askb/backend/app/services/email_stage.py)
  - [backend/app/api/routes/mail_stage.py](/root/askb/backend/app/api/routes/mail_stage.py)
  - [backend/app/schemas/email_stage.py](/root/askb/backend/app/schemas/email_stage.py)
- Frontend:
  - [frontend/src/pages/EmailImportWizardPage.jsx](/root/askb/frontend/src/pages/EmailImportWizardPage.jsx)
  - [frontend/src/lib/api.js](/root/askb/frontend/src/lib/api.js)
  - [frontend/src/app/navigation.js](/root/askb/frontend/src/app/navigation.js) (nur additiv)
  - [frontend/src/app/router.jsx](/root/askb/frontend/src/app/router.jsx) (nur additiv)
  - [frontend/src/pages/MailboxPage.jsx](/root/askb/frontend/src/pages/MailboxPage.jsx)

## Ergänzter Umsetzungsblock: Run-Recovery / „laufende Schrats abschießen"
1. **Stale-Run-Detection im Backend**
   - `running`-Runs als stale markieren, wenn `updated_at`/Fortschritt über konfigurierte Zeit nicht vorankommt.
   - Bei stale Zustand maschinenlesbaren Grund setzen (`stale_no_progress`, `graph_timeout`, `worker_interrupted`).
2. **Gezieltes Beenden laufender Runs**
   - API-Aktion für „alle laufenden Runs beenden“ innerhalb Mailbox-Scope bereitstellen (Status `cancelled` + Reason).
   - Optional vor neuem Start (`/runs/start`) Auto-Guard: bereits laufende stale Runs zuerst sauber canceln.
3. **UI-Recovery-Controls**
   - In Stage-UI Button „Hängende Runs beenden“ + sichtliches Ergebnis (wie viele Runs beendet, warum).
   - Warnhinweis, wenn mehr als 1 `running`-Run existiert.
4. **Betriebsablauf erzwingen**
   - Reihenfolge im UI/Runbook: `Cancel stale runs` -> `Soft reset` -> `Reclassify` -> `Start full run`.

## Diagnose/Observability Härtung
- Progress-Endpoint um `phase_reason`, `last_progress_at`, `is_stale`, `stale_for_seconds` ergänzen.
- Item-Timeline um klaren Fehler-/Wait-State erweitern (z. B. `graph_retry_backoff`, `ocr_worker_waiting`).
- Tracking-Antworten mit `total/processed/failed/remaining` je Phase konsistent halten.

## Matching-Checks transparent machen
- Backend liefert im Tracking eine feste Liste der aktiven Matching-Checks inkl. Trefferzähler:
  - `p1_exact_file_hash_match`
  - `p2_ocr_doc_classification`
  - `p3_sender_email_matches_subunternehmer`
  - `p3_sender_email_matches_lieferant`
  - `p3_token_match_supplier`
  - `p3_token_match_subunternehmer`
  - `p3_token_match_kunde`
  - `p3_token_match_kundenkontakt`
- UI zeigt diese Checks als „aktiv + Treffer“ statt nur abstraktem Score.

## Verifikation (Life-Test)
- Testfall A: absichtlich parallele Runs erzeugen -> stale detection greift -> „hängende Runs beenden“ bereinigt.
- Testfall B: neuer Full-Run nach Cleanup verarbeitet wieder Mails/Attachments sichtbar.
- Testfall C: Progress/Reason/Timeline zeigen nachvollziehbar, woran es hängt oder was läuft.
- Testfall D: keine `Multiple rows` Regression, keine Änderungen außerhalb Scope.

## Datenfluss (Recovery ergänzt)
```mermaid
flowchart TD
  startRun[StartRun] --> guardCheck[RunningRunsGuard]
  guardCheck -->|"stale detected"| cancelStale[CancelStaleRuns]
  guardCheck -->|"clean"| ingestPhase[IngestPhase]
  cancelStale --> ingestPhase
  ingestPhase --> attachPhase[AttachmentFetch]
  attachPhase --> ocrPhase[OCRPhase]
  ocrPhase --> matchPhase[MatchPhase]
  matchPhase --> persistPhase[PersistPhase]
  persistPhase --> mailboxView[MailboxPage]
  ingestPhase --> progressView[ProgressTracking]
  ocrPhase --> progressView
  matchPhase --> progressView
```

## Guardrails
- Keine Änderungen an Seiten außerhalb Scope.
- `navigation`/`router` nur additiv.
- Keine Drive-by-Refactors; Recovery-Änderungen strikt auf Stage-Flow begrenzen.