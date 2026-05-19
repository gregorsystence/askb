---
name: stage1-fragment-cleanup
overview: Systematische Bereinigung der verbliebenen Stage-1 Filter/Fallback-Fragmente, damit Anzeige- und Blockierregeln exakt den vereinbarten Invarianten folgen. Fokus auf Run-Scoping, Listenlogik, Readiness-Semantik und UI-Kopplungen ohne neue Nebenpfade.
todos:
  - id: contract-rules
    content: Stage-1 Invarianten und State-Matrix in Service/Route/Schema festziehen.
    status: completed
  - id: list-semantics
    content: run_id/include_processed Semantik in list_stage_items entkoppeln und konsistent machen.
    status: completed
  - id: ingestion-reasons
    content: Skip/Discard-Pfade mit stabilen Reason-Codes und ohne stille continue-Nebenwirkungen vereinheitlichen.
    status: completed
  - id: state-normalization
    content: Legacy-State `skipped_already_processed` vollständig entfernen und auf erlaubte Zielzustände migrieren.
    status: completed
  - id: commit-source-of-truth
    content: Commit-Status ausschließlich aus `documents_email` plus gültigem `document_type` ableiten; Stage-Tabellen dürfen keinen Commit-Status mehr treiben.
    status: completed
  - id: stage-list-membership-rule
    content: Stage-1 Mitgliedschaft strikt über `documents_email` steuern (vorhanden => nicht listen, nicht vorhanden => listen und commitbar).
    status: completed
  - id: stage-hard-delete-on-commit
    content: Nach erfolgreichem Commit Stage-Item/Stage-Attachments/Stage-Storage hart löschen (kein „bereits committed“ Rest in Stage).
    status: completed
  - id: architecture-rules-codification
    content: Feste Architecture Rules dokumentieren (Commit-SOT, List-Membership, No-Legacy-States, Delete-on-Commit) und als Stop-Gates verankern.
    status: completed
  - id: ui-dependency-prune
    content: EmailImportWizardPage von redundanten Filtern/Fallbacks/ungenutzten State-Kopplungen bereinigen.
    status: completed
  - id: form-contract-cleanup
    content: Create-/Submit-Feldaliases endgültig entfernen und auf festen Feldvertrag reduzieren.
    status: completed
  - id: acceptance-gates
    content: Gezielte Stage-1 Regressions- und Sichtbarkeitsabnahme für problematische Mailfälle durchführen.
    status: completed
isProject: false
---

# Stage-1 Fragment- und Abhängigkeitsbereinigung

## Ziel
Stage-1 soll deterministisch und transparent funktionieren: keine versteckten Session-Leerzustände, keine doppelte Filterung mit abweichender Semantik, keine stillen Couplings zwischen "sichtbar", "ready", "commitbar" und "archiviert".

## Verbindliche Architekturvorgaben (User-Entscheid)
- **Commit Source of Truth:** Nur `documents_email` in Kombination mit gültigem `document_type` definiert „committed“.
- **Stage ist kein Commit-Speicher:** Stage-Tabellen (`mail_stage_*`) dürfen keinen Commit-Status treiben oder als Commit-Quelle dienen.
- **Stage-1 Mitgliedschaft:** Eintrag erscheint nur, wenn er **nicht** in `documents_email` liegt. Ist er dort vorhanden, darf er nicht in Stage-1 auftauchen.
- **Commit-Pflichtfluss:** Alles, was klassifiziert werden muss und nicht in `documents_email` ist, muss in Stage-1 erscheinen und commitbar sein.
- **Delete-on-Commit:** Nach Commit werden Stage-Item und alle zugehörigen Stage-Daten gelöscht (keine „bereits committed“-Leichen in Stage).
- **Logs entkoppeln:** Logs dürfen bestehen bleiben, sind aber rein diagnostisch und dürfen niemals Stage-Mitgliedschaft, Commit-Status oder UI-Filter beeinflussen.
- **Verbotene Legacy-States:** `skipped_already_processed` und ähnliche Schattenzustände sind unzulässig.

## Relevante Befunde (aus Code-Audit)
- In der UI wird die Liste bei fehlender lokaler `runId` hart auf leer gesetzt ([`/root/askb/frontend/src/pages/EmailImportWizardPage.jsx`](/root/askb/frontend/src/pages/EmailImportWizardPage.jsx)).
- Backend-Semantik von `include_processed` ist bei gesetztem `run_id` praktisch wirkungslos; das erzeugt Missverständnisse und inkonsistente Erwartung ([`/root/askb/backend/app/services/email_stage.py`](/root/askb/backend/app/services/email_stage.py)).
- Ingestion hat mehrere `continue`-/Discard-Pfade (`already_archived`, delta/top-Limits), die Rows nicht erzeugen oder in `discarded` schieben; diese Effekte sind im UI nur indirekt sichtbar ([`/root/askb/backend/app/services/email_stage.py`](/root/askb/backend/app/services/email_stage.py)).
- UI hat zusätzliche clientseitige Kopplungen (`ready`-View, `visibleIds`, Polling-Gates, ungenutzter `runFilter`), die Verhalten schwer nachvollziehbar machen ([`/root/askb/frontend/src/pages/EmailImportWizardPage.jsx`](/root/askb/frontend/src/pages/EmailImportWizardPage.jsx)).

## Bereinigungsstrategie

### 1) Stage-1 Vertragsregeln explizit machen (Single Source of Truth)
- Invarianten direkt im Backend-Service definieren und kommentieren:
  - Was bedeutet "All" vs "Ready" verbindlich?
  - Welche `processing_state` müssen immer sichtbar bleiben?
  - Welche Zustände dürfen nie commit-blockierend wirken?
- Service-seitige Semantik vereinheitlichen und an Route/Schema angleichen in:
  - [`/root/askb/backend/app/services/email_stage.py`](/root/askb/backend/app/services/email_stage.py)
  - [`/root/askb/backend/app/api/routes/mail_stage.py`](/root/askb/backend/app/api/routes/mail_stage.py)
  - [`/root/askb/backend/app/schemas/email_stage.py`](/root/askb/backend/app/schemas/email_stage.py)
- Commit-Entscheidung vollständig auf `documents_email` + `document_types` umstellen.

### 2) `run_id`/`include_processed` Entkopplung ohne Überraschung
- `list_stage_items` so umbauen, dass Parametersemantik unabhängig und nachvollziehbar ist:
  - `run_id` = Scope (welche Run-Menge)
  - `include_processed` = Sichtbarkeit verarbeiteter Zustände (immer wirksam)
- Eindeutige state-Matrix implementieren (z. B. `staged`, `discarded`, `committed`, `matched_confirmed`) und testbar machen.

### 3) Ingestion-Pfade für "nicht sichtbar" diagnostisch machen
- Alle `already_archived`/`skip`/`discarded` Pfade mit konsistenten Reason-Codes markieren, sodass UI exakt sagen kann, warum etwas nicht in Stage-1 aktiv ist.
- Keine stillen `continue` ohne eindeutiges Diagnose-Signal.
- Legacy-Zustand `skipped_already_processed` wird entfernt:
  - kein Schreiben dieses States mehr in Live-/List-Projektionen,
  - bestehende Vorkommen werden beim Lesen/Backfill auf gültige Zielzustände normalisiert (z. B. `already_in_stage` oder `discarded_duplicate` mit Reason-Code).
- Stage-Liste strikt nach `documents_email`-Existenz aufbauen (vorhanden => nicht listen, nicht vorhanden => listen).

### 4) UI auf reine Darstellung reduzieren
- In [`/root/askb/frontend/src/pages/EmailImportWizardPage.jsx`](/root/askb/frontend/src/pages/EmailImportWizardPage.jsx):
  - redundante Filter-/Fallback-Logik entfernen,
  - `All`/`Ready` nur als klare View-Umschaltung halten,
  - ungenutzte/irreführende Zustände (`runFilter` etc.) entfernen,
  - eindeutige Empty-States je Ursache (kein Run, kein Treffer, nur gefiltert) anzeigen.

### 5) Form- und Action-Pfade weiter vereinfachen
- Create-/Link-Formpfade auf feste Feldverträge begrenzen (`contractor_first_name`/`contractor_name` etc.) und keine Alias-Fallbacks mehr im Submit erlauben.
- Dadurch verschwinden alte Restabhängigkeiten wie `sendername`/`senderfirstname` vollständig.

### 6) Stop-Gates und Abnahme
- Pflicht-Checks vor Abschluss:
  - Stage-1 zeigt in "All" alle erwarteten Run-Items ohne Legacy-State `skipped_already_processed`.
  - Kein Eintrag mit vorhandenem `documents_email` erscheint in Stage-1.
  - Jeder Stage-1 Eintrag ohne `documents_email` ist commitbar.
  - Nach Commit existieren keine zugehörigen Stage-Datensätze mehr.
  - Logs können vorhanden sein, aber haben keinerlei funktionale Wirkung auf Listing/Commit/Status.
  - "Ready" blendet nur nach dokumentierter Regel aus.
  - Keine neuen versteckten Couplings in Query-Key/Polling/Selection.
- Prüfpunkte über gezielte Smoke-Szenarien für die von dir genannten Mail-Typen.

## Umsetzungsreihenfolge
1. Commit-Source-of-Truth auf `documents_email`/`document_types` umstellen.
2. Stage-1 Mitgliedschaft strikt über `documents_email` regeln.
3. Delete-on-Commit für alle Stage-Daten implementieren.
4. Ingestion-/Reason-Code-Pfade harmonisieren und Legacy-States entfernen.
5. UI-Fallbacks/Redundanzen entfernen (nur Darstellung, keine Schattenlogik).
6. Form-Aliasreste eliminieren.
7. End-to-end Abnahme mit reproduzierbaren Stage-1 Szenarien.