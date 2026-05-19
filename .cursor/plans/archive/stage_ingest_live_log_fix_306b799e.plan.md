---
name: Stage Ingest Live Log Fix
overview: Behebt den ingest-Hänger im Stage-Run und ergänzt eine echte Live-E-Mail-Logansicht mit Subject/Sender/Status und Check-Fortschritt pro Mail.
todos:
  - id: harden-ingest-heartbeat-and-graph-calls
    content: Ingest-Loop mit Heartbeats, Timeout-/Retry-Wrapping und nicht-blockierenden Fehlerpfaden härten.
    status: pending
  - id: add-per-mail-live-log-contract
    content: Backend-Response für per-Mail-Livelog mit Subject/Sender/State/Checks implementieren.
    status: pending
  - id: render-live-mail-log-panel
    content: Stage-UI um sortiertes per-Mail-Livelogpanel mit Check-Zählern und aktiver Mail ergänzen.
    status: pending
  - id: show-stage-id-match-per-mail
    content: Staging-Abgleich (already_in_stage/new_stage_item) pro Mail sichtbar machen.
    status: pending
  - id: verify-end-to-end-live-behavior
    content: "End-to-End-Test: schneller erster Fortschritt, laufende Mail-Statusupdates, Cleanup responsiv."
    status: pending
isProject: false
---

# Stage-One: Ingest-Hänger + Live-E-Mail-Log beheben

## Ist-Zustand (kurz)
- Aktuelle Runs bleiben teils auf `ingest` mit `seen=0`, obwohl Graph-Reconciliation Mails findet.
- In diesen Fällen werden keine `MailStageItem`-Zeilen für den Run erzeugt (`latest_run_items=0`), daher sieht die Klassifizierungsliste keine neuen Einträge.
- UI zeigt Run-Metadaten, aber keinen robusten per-Mail-Laufstatus (welche Mail gerade gelesen/matched/ocr wird).

## Scope
- Backend:
  - [backend/app/services/email_stage.py](/root/askb/backend/app/services/email_stage.py)
  - [backend/app/api/routes/mail_stage.py](/root/askb/backend/app/api/routes/mail_stage.py)
  - [backend/app/schemas/email_stage.py](/root/askb/backend/app/schemas/email_stage.py)
- Frontend:
  - [frontend/src/pages/EmailImportWizardPage.jsx](/root/askb/frontend/src/pages/EmailImportWizardPage.jsx)
  - [frontend/src/lib/api.js](/root/askb/frontend/src/lib/api.js)
  - (optional additive Anzeige) [frontend/src/pages/MailboxPage.jsx](/root/askb/frontend/src/pages/MailboxPage.jsx)

## Umsetzung
1. **Ingest-Hänger robust machen (Root-Cause-Fix)**
   - In `run_stage_ingestion_full` harte Heartbeats setzen: `run.updated_at` + `phase_reason` nach jedem kritischen Schritt (Folder fetch, Page fetch, Message loop, Attachment fetch).
   - Graph-Aufrufe mit defensivem Timeout-/Retry-Wrapping und explizitem Fehlergrund (`graph_page_timeout`, `graph_attachments_timeout`, `graph_api_error`) versehen.
   - Wenn ein einzelner Message-/Attachment-Read hängt/fehlschlägt, den Run nicht „tot“ blockieren: sauber zählen (`failed`) und mit nächster Mail fortfahren.
   - Start-/Resume-Guard erweitern: stale-running Run sofort `cancelled` + reason, danach neuen Run starten.

2. **Per-E-Mail Live-Log bereitstellen (backend-driven)**
   - Pro gelesener Mail eine Logzeile mit mindestens: `message_id`, `subject`, `sender`, `received_at`, `mail_state`.
   - `mail_state` als Pipeline-Status führen (z. B. `email_read`, `in_stage_match_check`, `ocr_pending`, `matching`, `persisted`, `error:<reason>`).
   - Reihenfolge so liefern, dass die aktuell verarbeitete Mail oben steht (most-recent activity first).
   - Für jede Mail `checks_total`, `checks_done`, `checks_failed` + Liste der einzelnen Checks (`name`, `title`, `status`, `detail`) ausgeben.

3. **Stage-UI um Live-Logpanel ergänzen**
   - Oberhalb/unterhalb der Stage-Tabelle ein neues „Live-Erfassung“-Panel mit den Mail-Logzeilen anzeigen.
   - Sichtbare Spalten: Subject, Sender, Message-State, Checks (`done/total`), letzter Schritt/Fehler.
   - Aktive Mail (aktuell verarbeitet) visuell hervorheben und nach oben sortieren.
   - Fortschrittsbalken aus Run-Phasen beibehalten, aber um Mail-Log koppeln (nicht nur globale Zahlen).

4. **Staging-Abgleich explizit sichtbar machen**
   - Für jede gelesene Mail anzeigen, ob sie bereits in Stage existiert (`message_id_match`: ja/nein, ggf. vorhandene item_id).
   - In UI klar labeln: `already_in_stage` vs `new_stage_item`.

5. **OCR/Matching sequentiell sichtbar machen**
   - Für jede Mail (bzw. deren Anhänge) nacheinander Check-Status aktualisieren:
     - `attachment_fetch`
     - `ocr`
     - `doc_classification`
     - `entity_match` (inkl. Subchecks)
     - `persist`
   - Jeder Check bekommt Name + Titel + Status, damit nachvollziehbar ist, welcher Check hängt/fehlschlägt.

## Verifikation
- Test A: Full-Scan startet -> innerhalb weniger Sekunden steigt `messages_seen` > 0 und Live-Log zeigt erste Mails mit Subject/Sender.
- Test B: Mindestens eine Mail zeigt Zustandsübergänge live (`email_read` -> `matching` -> `persisted` oder Fehlerzustand).
- Test C: `already_in_stage`/`new_stage_item` pro Mail sichtbar und konsistent mit Stage-Liste.
- Test D: Run-Cleanup bleibt responsiv (kein 15s-Timeout) und blockiert nicht den nächsten Start.

## Abnahmekriterien
- Du siehst unmittelbar nach Start eine laufende Mail-Erfassung mit konkreten Mails (nicht nur Ordner/KPIs).
- Pro Mail sind Status + Check-Fortschritt + Fehlergrund sichtbar.
- Hänger im ersten Ingest-Schritt führen nicht mehr zu „ewig ingest ohne Bewegung“.