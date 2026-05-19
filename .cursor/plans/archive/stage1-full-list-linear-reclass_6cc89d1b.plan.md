---
name: stage1-full-list-linear-reclass
overview: Redesign Stage-1 so it always shows the full processed run list and removes hidden skip behavior. Keep attachment file storage cache, but drive classification/decision flow linearly from live/recomputed data with a hard fallback to always-reclassify when reconstruction is not reliable.
todos:
  - id: stage1-contract-full-list
    content: Stage-1 Backend/Frontend von ready-only auf vollständige Run-Arbeitsliste umstellen
    status: completed
  - id: remove-hidden-skip
    content: Skip-Unsichtbarkeit entfernen; already_processed als sichtbarer Status behandeln
    status: completed
  - id: linear-reclass-pipeline
    content: Lineare Reclassification-Pipeline ohne UI-Trigger festziehen (mit completion barrier)
    status: completed
  - id: reconstruction-gate
    content: "Gate implementieren: heuristische Rekonstruierbarkeit prüfen, sonst always-reclass aktivieren"
    status: completed
  - id: ui-dual-views
    content: UI in Vollanzeige vs Commit-bereit aufteilen mit klaren Status-/Reason-Codes
    status: completed
  - id: acceptance-batch50
    content: "50er-Abnahme nachweisen: vollständige Stage-1 Sicht + konsistenter Commit ohne Ghosts"
    status: completed
isProject: false
---

# Stage-1 Vollanzeige + Linearer Reclass-Flow

## Zielbild (deine Vorgabe)
- Stage-1 ist die **vollständige Arbeitsliste** für Prüfung und Übernahme in den finalen Datenbestand.
- `skipped_already_processed` darf keine Einträge verstecken.
- Vorverarbeitung (Stage) bleibt Hilfsschicht; Commit-Ebene bleibt Zielsystem.
- Dateien dürfen persistent gecacht bleiben (kein ständiger Re-Download), aber Entscheidungslogik soll aus rekonstruierbaren Live-/Reclass-Daten kommen.

## Architektur-Entscheidung (aus deiner Antwort)
- Primärmodus: **vollständige Stage-1 Anzeige** aller im Run verarbeiteten Mails/Anhänge.
- Wenn heuristische Rekonstruktion aus vorhandenem Stage-Stand nicht verlässlich ist: **linear immer neu klassifizieren** (mit Datei-Cache).
- Skip-Verhalten: **A** (nicht verstecken; stattdessen anzeigen/linear verarbeiten).

## Betroffene Dateien
- Backend Kernlogik: [`/root/askb/backend/app/services/email_stage.py`](/root/askb/backend/app/services/email_stage.py)
- Mail-Stage API: [`/root/askb/backend/app/api/routes/mail_stage.py`](/root/askb/backend/app/api/routes/mail_stage.py)
- Stage-Schemas/Statusfelder: [`/root/askb/backend/app/schemas/email_stage.py`](/root/askb/backend/app/schemas/email_stage.py)
- Frontend Stage-Liste: [`/root/askb/frontend/src/pages/EmailImportWizardPage.jsx`](/root/askb/frontend/src/pages/EmailImportWizardPage.jsx)
- API-Client Parameter: [`/root/askb/frontend/src/lib/api.js`](/root/askb/frontend/src/lib/api.js)

## Ablaufmodell
```mermaid
flowchart TD
  runScan[RunScan] --> fileCache[AttachmentFileCache]
  fileCache --> linearClass[LinearReclassification]
  linearClass --> stageProjection[Stage1ProjectionFullList]
  stageProjection --> review[ManualReviewAndConfirm]
  review --> commitLayer[CommittedLayer]
  commitLayer --> archiveView[ArchiveProjection]
```

## Umsetzungsplan

### 1) Stage-1 Sichtvertrag auf Vollständigkeit umstellen
- Stage-1 Query so ändern, dass für den aktiven Run **alle verarbeiteten Items** geliefert werden (nicht nur `ready_only`).
- Keine versteckende Exclusion über `DocumentsEmail`/`MailStorage` für „already processed but not committed“ innerhalb des Run-Kontexts.
- Eindeutige Statusspalte je Zeile: `processing`, `needs_review`, `ready_for_commit`, `already_committed`, `error`.

### 2) Skip-Mechanik entschärfen
- Ingest/Live-Log darf weiterhin „already processed“ erkennen, aber nicht als unsichtbarer Endzustand behandeln.
- Statt `skipped_already_processed`-Ausschluss: Zeile bleibt sichtbar mit Grundcode + Reklassifizierungsstatus.

### 3) Linearer Reclass-Pfad als harte Pipeline
- Für Run-Items deterministisch sequenziell: TextRead -> Klassifikation -> Matching -> Finalize-Contract.
- Datei-Download nur wenn Cache fehlt; sonst aus Stage-Dateispeicher lesen.
- Kein UI-Klick als Trigger; Run-Worker/Barrier steuert vollständig.

### 4) Decision-Gate: Rekonstruktion vs Always-Reclass
- Gate G1: Prüfen, ob bestehende Stage-Daten alle Heuristikfelder konsistent rekonstruieren.
- Wenn G1 failt: Always-Reclass standardmäßig aktivieren (linear, cache-basiert).
- Gate-Ergebnis transparent als Diagnosedaten im Run-Report ausgeben.

### 5) Frontend-Liste in zwei fachliche Sichten trennen
- Sicht A: „Alle verarbeiteten im Run“ (dein Arbeitsmodus, vollständig).
- Sicht B: „Commit-bereit“ (nur `ready_for_commit`).
- Keine impliziten, stillen Filter durch `ready_only` ohne sichtbaren Statushinweis.

### 6) Akzeptanzkriterien
- Run 50 => Stage-1 zeigt 50 verarbeitete Zeilen (abzüglich echter Hard-Fail-Inserts), nicht nur 3 ready.
- Jede nicht-ready Zeile hat klaren Grundcode (`invoice_finalize_incomplete`, `matching_not_matched`, `ocr_not_ready`, etc.).
- `already_processed` führt nicht zu Unsichtbarkeit.
- Commit verarbeitet aus derselben Stage-Liste, ohne Ghost-Effekte.

## Risiken und Absicherung
- Risiko: größere Liste kann UI belasten -> serverseitige Pagination + Statusaggregate.
- Risiko: doppelte Verarbeitung -> idempotente Business-Key-/Hash-Guards im Commit beibehalten.
- Risiko: Reklassifikation dauert länger -> Datei-Cache verpflichtend nutzen, kein Re-Download ohne Bedarf.