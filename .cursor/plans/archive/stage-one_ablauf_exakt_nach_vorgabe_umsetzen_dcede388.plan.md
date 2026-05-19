---
name: Stage-One Ablauf exakt nach Vorgabe umsetzen
overview: "Präzisierter Umsetzungsplan exakt nach gewünschter Funktionslogik: sofortige Mail-Sichtbarkeit pro Erfassung, Stage-Abgleich je Mail, danach sequenzielle OCR/Matching-Checks mit Live-Status pro Mail."
todos:
  - id: mail-read-log-first
    content: Per-Mail Reader-Log (Subject/Sender/State) direkt nach Graph-Read bereitstellen und ausgeben.
    status: completed
  - id: mail-stage-match-visibility
    content: Sofortigen Stage-Abgleich je Mail mit in_stage/stage_item_id sichtbar machen.
    status: completed
  - id: sequential-check-status-per-mail
    content: Sequenzielle Einzelchecks pro Mail mit Name/Titel/Status/Detail implementieren.
    status: completed
  - id: active-mail-top-sorting
    content: Aktive Mail immer nach oben sortieren und im UI hervorheben.
    status: completed
  - id: ingest-hang-hardening
    content: Ingest-Loop mit Heartbeats/Fehlerisolierung härten, damit Mail-Log kontinuierlich fortschreibt.
    status: completed
  - id: live-acceptance-smoke
    content: Akzeptanztest gegen 5-10s Sichtbarkeit, Stage-Abgleich und laufende Check-Anzeigen durchführen.
    status: completed
isProject: false
---

# Stage-One Ablauf exakt nach Vorgabe umsetzen

## Gewünschte Funktionslogik (verbindlich)
- **Schritt 1:** E-Mails werden sofort beim Lesen sichtbar (Subject, Absender, Message-State) – innerhalb weniger Sekunden.
- **Schritt 2:** Für jede gelesene Mail wird sofort gezeigt, ob sie bereits in Stage-Tabellen existiert.
- **Schritt 3:** OCR/Matching/Klassifizierung laufen danach pro Mail sequenziell und sichtbar durch.
- **Schritt 4:** Die aktuell verarbeitete Mail steht immer ganz oben.
- **Schritt 5:** Pro Mail sind alle Checks einzeln sichtbar (Name, Titel, Status, Detail).

## Scope
- Backend:
  - [backend/app/services/email_stage.py](/root/askb/backend/app/services/email_stage.py)
  - [backend/app/api/routes/mail_stage.py](/root/askb/backend/app/api/routes/mail_stage.py)
  - [backend/app/schemas/email_stage.py](/root/askb/backend/app/schemas/email_stage.py)
- Frontend:
  - [frontend/src/pages/EmailImportWizardPage.jsx](/root/askb/frontend/src/pages/EmailImportWizardPage.jsx)
  - [frontend/src/lib/api.js](/root/askb/frontend/src/lib/api.js)

## Umsetzungsblöcke (in genau dieser Reihenfolge)
1. **Sofortige Mail-Erfassungsanzeige (Read-Log) bauen**
   - Backend liefert einen Live-Log-Stream/Snapshot je gelesener Mail:
     - `message_id`, `subject`, `sender`, `received_at`, `mail_state`, `last_step_at`.
   - Die Anzeige darf nicht auf Stage-Insert warten.
   - Message-State startet bei `email_read` direkt nach erfolgreichem Graph-Read.

2. **Stage-Abgleich pro Mail direkt danach**
   - Für jede gelesene Mail sofort Abgleich gegen Stage (`mailbox + message_id`).
   - Pro Mail-Feld ausgeben:
     - `in_stage` (bool)
     - `stage_item_id` (falls vorhanden)
     - `stage_match_reason` (`already_in_stage` / `new_stage_item`).

3. **Sequenzielle Verarbeitung pro Mail mit Einzelchecks**
   - Nach dem Stage-Abgleich pro Mail Statuspipeline durchlaufen und live fortschreiben:
     - `attachment_fetch`
     - `ocr`
     - `doc_classification`
     - `entity_match`
     - `persist`
   - Jeder Check enthält:
     - `check_name` (maschinenlesbar)
     - `check_title` (menschenlesbar)
     - `status` (`pending|running|done|failed|skipped`)
     - `detail`/`reason`.

4. **Sortierung und Fokus auf aktive Mail**
   - Backend liefert/Frontend sortiert strikt nach `last_step_at desc`.
   - Mail mit `running`-Check steht immer ganz oben.
   - UI markiert aktive Mail klar (z. B. „Aktuell in Verarbeitung“).

5. **Ingest-Hänger technisch entschärfen**
   - Heartbeats bei jedem relevanten Schritt im Run (`updated_at`, `phase_reason`).
   - Einzelne Fehler dürfen den Gesamtloop nicht blockieren; pro Mail `failed` markieren und mit nächster Mail weiter.
   - `phase_reason` nur als globaler Kontext; primär ist jetzt der per-Mail-Live-Log maßgeblich.

## UI-Struktur (konkret)
- Oberhalb der bestehenden Stage-Tabelle neues Panel: **„Live-Erfassung / Reader-Log“**.
- Je Mail-Zeile anzeigen:
  - Subject
  - Absender
  - Message-State
  - Stage-Abgleich (`in_stage` + `stage_item_id`)
  - Check-Fortschritt (`done/total`)
  - letzter Fehler/Detail
- Unterpunkte/Expand pro Mail mit kompletter Checkliste (Name + Titel + Status + Detail).

## Abnahmekriterien
- Innerhalb von 5–10s nach Run-Start erscheinen gelesene Mails im Live-Log (auch wenn Stage-Liste noch nachzieht).
- Pro Mail ist der Stage-Abgleich sichtbar, bevor OCR/Matching startet.
- Pro Mail laufen Checks nachvollziehbar nacheinander durch und werden live aktualisiert.
- Aktive Mail steht immer oben und ist visuell als „in Verarbeitung“ erkennbar.
- Kein „ewig ingest ohne sichtbare Mail-Aktivität“ mehr.