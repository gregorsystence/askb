---
name: mailstage-code-defect-deepfix
overview: "Tiefenfix auf Code-Ebene für Stage-I: falsche Statusinvarianten, parallele Auto-Analyse, Preview-Hänger und instabile Sortierung/Selektion – ohne Runtime-Workarounds."
todos:
  - id: td01-freeze-best-practice-contract
    content: "Best-Practice-Vertrag als harte Invarianten festschreiben: text/cache/textlayer -> classify+match -> nur no-text vision; keine Abzweigung erlaubt"
    status: completed
  - id: td02-backend-state-machine
    content: Attachment-State-Machine in email_stage.py implementieren (deterministische Transitionen, kein queued/pending bei vorhandenen Textdaten)
    status: in_progress
  - id: td03-backend-analysis-status
    content: analysis_status im API-Response strikt aus pipeline_state ableiten, nie mehr direkt aus ocr_status
    status: in_progress
  - id: td04-backend-ingest-initial-defaults
    content: Ingest-Initialwerte korrigieren (kein inkonsistentes ocr_status/text_is_empty Default-Konstrukt)
    status: completed
  - id: td05-backend-list-attachments-cost
    content: "list_attachments entkoppeln/entlasten: teure Preview-Berechnungen nicht auf jedem Polling-Zyklus für alle Attachments"
    status: in_progress
  - id: td06-frontend-serial-queue
    content: Auto-Analyze im Frontend strikt serialisieren (maximal 1 aktiver Analyse-Request global)
    status: in_progress
  - id: td07-frontend-no-selection-reset
    content: Polling darf selectedAttachment nie mehr auf rows[0] überschreiben; aktive Dokumentansicht muss stabil bleiben
    status: completed
  - id: td08-frontend-ocr-running-truth
    content: "'OCR läuft' nur bei real processing-Phase anzeigen; bei text-ready/classification-ready keine Spinner-Texte"
    status: in_progress
  - id: td09-stage-list-finished-only
    content: Stage-I Standardansicht auf fertig klassifiziert+gematcht umstellen; offene Fälle in separate Arbeitsliste
    status: completed
  - id: td10-repair-existing-bad-rows
    content: "Einmaliges Repair-Script für Alt-Daten: queued/pending trotz Text, inkonsistente Flags, falsche Anzeigezustände"
    status: completed
  - id: td11-best-practice-regression-guard
    content: "Automatisierte Guard-Prüfungen hinzufügen: Textlayer-PDF darf nicht in Vision-Pfad, Klassifizierung bleibt intakt"
    status: completed
  - id: td12-e2e-proof-on-real-cases
    content: E2E-Nachweis auf Problemhash + queued-Stichprobe + Preview-Stabilität + Stage-I fertig-only Darstellung
    status: completed
isProject: false
---

# Mail-Stage Code-Defect Deepfix

## Ziel

- Fehlerursachen im Code beheben, nicht durch Runtime-Eingriffe kaschieren.
- Deterministischer Ablauf: **Text erfassen -> klassifizieren/matchen -> nur no-text: OCR/Vision -> finalisieren**.
- UI zeigt immer den echten Zustand (kein falsches `OCR läuft`, keine springende Auswahl, keine hängende Dateiansicht).

## Nachgewiesene Code-Defekte

- In [`/root/askb/frontend/src/pages/EmailImportWizardPage.jsx`](/root/askb/frontend/src/pages/EmailImportWizardPage.jsx) setzt `attachmentsQuery.onSuccess` die Auswahl regelmäßig auf `rows[0]` zurück -> Preview springt/"hängt" beim Polling.
- In derselben Datei feuert der Auto-Analyze-Loop über alle Anhänge (`for (const att of rows) ... mutate(...)`) parallel und aggressiv.
- In [`/root/askb/backend/app/services/email_stage.py`](/root/askb/backend/app/services/email_stage.py) werden neue Attachments initial als `ocr_status='queued'` angelegt, obwohl `text_is_empty=False` default ist -> inkonsistente Ausgangslage.
- In [`/root/askb/backend/app/api/routes/mail_stage.py`](/root/askb/backend/app/api/routes/mail_stage.py) ist `analysis_status` direkt an `ocr_status` gekoppelt (`done|processing|pending`) statt an den tatsächlichen Pipelinezustand (Text vorhanden, Klassifizierung fertig, Vision nötig ja/nein).
- `list_attachments` berechnet pro Refresh umfangreiche Previews/Prefills synchron für alle Rows -> UI-Latenz/Timeout-Risiko bei Polling.
- Sortierung ist technisch `created_at desc`, aber UX-Selektion ist durch Reset-Logik nicht stabil, daher subjektiv „Sortierung kaputt“.

## Fix-Strategie (Code-First)

1. **Statusmodell entkoppeln und invariant machen (Backend)**
   - In [`/root/askb/backend/app/services/email_stage.py`](/root/askb/backend/app/services/email_stage.py):
     - Neue interne Invariantenfunktion für Attachments: konsistenter Zustand aus `ocr_text`, `text_is_empty`, `extracted_features`, `analysis_flags`.
     - `ocr_status` nur noch als technischer Verarbeitungszustand; zusätzliche explizite Felder in `pipeline_state` für `text_extraction`, `classification`, `vision`.
     - Bei Textlayer/Cached-Text: kein Vision-Pfad, kein pseudo-pending.

2. **Serialisierung der Analyse (Frontend + Backend-Vertrag)**
   - In [`/root/askb/frontend/src/pages/EmailImportWizardPage.jsx`](/root/askb/frontend/src/pages/EmailImportWizardPage.jsx):
     - Auto-Analyze von parallel auf strikt **serial queue (1-at-a-time)** umstellen.
     - Kein weiterer `mutate`-Call, solange einer aktiv ist.
     - Nur triggern, wenn backend-seitiger Zustand `needs_text_extraction` oder `needs_classification` wirklich offen ist.

3. **Preview-Stabilität reparieren (Frontend)**
   - `attachmentsQuery.onSuccess` darf `selectedAttachment` nicht auf `rows[0]` zurücksetzen, wenn aktuelle Auswahl noch in der Liste existiert.
   - Blob-Viewer an stabile Attachment-ID koppeln; Polling-Refresh darf die aktive Ansicht nicht überschreiben.

4. **`analysis_status` fachlich korrekt ableiten (API Route)**
   - In [`/root/askb/backend/app/api/routes/mail_stage.py`](/root/askb/backend/app/api/routes/mail_stage.py):
     - `analysis_status` aus `pipeline_state` ableiten (z. B. `text_ready`, `classification_ready`, `vision_needed`, `failed`) statt aus `ocr_status` allein.
     - `OCR läuft` nur bei realem `processing` und aktivem Step.

5. **`list_attachments` entlasten (Code-Defect Performance)**
   - In [`/root/askb/backend/app/api/routes/mail_stage.py`](/root/askb/backend/app/api/routes/mail_stage.py):
     - teure Preview-Berechnungen nur bei Bedarf bzw. cached pro attachment-version.
     - Polling-Antwort auf essentielle Felder begrenzen, Detailfelder lazy/fokussiert laden.

6. **Initialzustand beim Ingest korrigieren (Backend)**
   - In [`/root/askb/backend/app/services/email_stage.py`](/root/askb/backend/app/services/email_stage.py):
     - initiale Attachment-Defaults konsistent setzen (kein `queued` + `text_is_empty=False` ohne echte Analyse).
     - expliziter Startzustand `pending_text_check` (in pipeline_state), danach deterministische Transition.

7. **Einmaliger Repair für Alt-Daten (Script)**
   - Unter [`/root/askb/backend/scripts/`](/root/askb/backend/scripts/):
     - bestehende inkonsistente Rows korrigieren (`queued` trotz vorhandenem Text, falscher analysis_status etc.).
     - Vorher/Nachher-Report mit betroffenen IDs/Hashes.

8. **Sortierung/UX-Verhalten stabilisieren**
   - Sortierlogik in UI als explizites Kriterium dokumentieren und Auswahlpersistenz sichern.
   - Kein ungewollter Wechsel der aktiven Datei bei Background-Refresh.

9. **Stage-I Anzeige auf „fertig klassifiziert & gematcht“ umstellen**
   - In [`/root/askb/backend/app/services/email_stage.py`](/root/askb/backend/app/services/email_stage.py) und [`/root/askb/backend/app/api/routes/mail_stage.py`](/root/askb/backend/app/api/routes/mail_stage.py):
     - eindeutiges `is_ready_for_stage_list`-Kriterium aus Pipelinezuständen ableiten (`text_ready`, `classification_ready`, `matching_ready`, keine Blocker).
     - offene/in Bearbeitung befindliche Anhänge nicht mehr als „normal fertig“ in der Stage-I Arbeitsliste darstellen.
   - In [`/root/askb/frontend/src/pages/EmailImportWizardPage.jsx`](/root/askb/frontend/src/pages/EmailImportWizardPage.jsx):
     - Standardansicht zeigt nur `is_ready_for_stage_list`.
     - separate Sicht „In Verarbeitung/Fehler“ für manuelle Nacharbeit.

10. **Best-Practice-Guardrail für Klassifizierung (nicht durch OCR-Fix zerstören)**
    - In [`/root/askb/backend/app/services/email_stage.py`](/root/askb/backend/app/services/email_stage.py):
      - harte Prozessreihenfolge: `text/cache/pdf_textlayer -> klassifizierung/matching -> nur no-text: vision`.
      - Klassifizierungs- und Matchinglogik nicht mehr vom technischen OCR-Queue-Status abhängig machen.
      - Guard-Flags in `pipeline_state` und `analysis_flags` ergänzen, damit Abweichungen sofort sichtbar sind.
    - In [`/root/askb/backend/scripts/`](/root/askb/backend/scripts/):
      - zusätzlicher Prüfschritt im Repair-/Validierungsscript, der Verstöße gegen diese Reihenfolge reportet.

## Verifikation (Code-getrieben)

- Betroffene Datei `92e8d5...` zeigt:
  - keine springende Auswahl,
  - `Dokument ansehen` stabil,
  - kein falsches `OCR läuft` bei vorhandenem Textlayer.
- Serial-Analyse nachweisbar (max 1 aktive Analyse gleichzeitig).
- Textlayer-PDFs gehen ohne Vision direkt durch Klassifizierung/Matching.
- Stage-I Liste bleibt stabil und konsistent bei Polling.
- Stage-I Standardansicht enthält nur fertig klassifizierte + gematchte Einträge; offene Fälle erscheinen nur in separater Arbeitsliste.
- Keine Regression der Klassifizierungsqualität durch OCR-Entkopplung (text-first Guardrail eingehalten).

## Reihenfolge der Umsetzung

1. `td01` bis `td05` (Backend-Vertrag, State-Machine, API-Status, Ingest-Defaults, Kostenreduktion)
2. `td06` bis `td08` (Frontend serial queue, stabile Auswahl, wahrheitsgemäße OCR-Anzeige)
3. `td09` (Stage-I fertig-only + offene Arbeitsliste)
4. `td10` (Repair Alt-Daten)
5. `td11` (Regression-Guards)
6. `td12` (E2E-Nachweis auf realen Fällen)

## Verbindliche Abarbeitungsregel

- Kein Schritt darf als erledigt markiert werden ohne dokumentierten Nachweis gegen seine Akzeptanzkriterien.
- Jeder Schritt wird strikt sequenziell abgearbeitet (kein Überspringen, kein Zusammenfassen).
- Best-Practice-Check ist pro Schritt Pflicht:
  - Text-first erhalten?
  - OCR nur no-text?
  - Klassifizierung/Matching entkoppelt vom OCR-Queue-Status?
  - Preview/Selektion stabil?