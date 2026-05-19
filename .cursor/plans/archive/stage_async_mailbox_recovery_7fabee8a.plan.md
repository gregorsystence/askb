---
name: Stage Async Mailbox Recovery
overview: Stabilisierungsplan für asynchrones Stage-Processing, vollständige Re-Scan/Re-Match-Pipeline und eine separate klassifizierte E-Mail-Postfach-Liste mit additiver Sidebar-Erweiterung.
todos: []
isProject: false
---

# Stage Async + Klassifizierte Mailbox Recovery Plan

## Zielbild
- Stage-One zeigt transparent, was gerade passiert (Scan, OCR, Matching, Entity-Abgleich, Persistenz) pro Run und pro Item.
- Voll-Rescan kann bestehende Stage-Datensätze idempotent neu klassifizieren/rematchen.
- Eine separate Seite `E-Mail-Postfach` zeigt die klassifizierte Kopie aller durchgelaufenen Mails (nicht das Live-Online-Postfach).
- Sidebar/Router werden **nur additiv erweitert** (keine bestehende Navigation/Flows ändern).

## Scope (freigegeben)
- Backend:
  - [backend/app/services/email_stage.py](/root/askb/backend/app/services/email_stage.py)
  - [backend/app/api/routes/mail_stage.py](/root/askb/backend/app/api/routes/mail_stage.py)
  - [backend/app/schemas/email_stage.py](/root/askb/backend/app/schemas/email_stage.py)
  - (falls nötig) neue Alembic-Migration in [backend/alembic/versions](/root/askb/backend/alembic/versions)
- Frontend:
  - [frontend/src/pages/EmailImportWizardPage.jsx](/root/askb/frontend/src/pages/EmailImportWizardPage.jsx)
  - [frontend/src/lib/api.js](/root/askb/frontend/src/lib/api.js)
  - **additiv** Navigation/Route für neue Mailbox-Seite:
    - [frontend/src/app/navigation.js](/root/askb/frontend/src/app/navigation.js)
    - [frontend/src/app/router.jsx](/root/askb/frontend/src/app/router.jsx)
  - neue Seite: `frontend/src/pages/MailboxPage.jsx` (klassifizierte Kopie)

## Umsetzungsblöcke
1. **Async-Observability im Stage-Flow härten (Priorität A)**
   - Run/Item-Statusmodell vervollständigen: ingest -> attachment fetch -> OCR -> classification -> entity matching (inkl. contacts/to/cc) -> persist -> archived.
   - Tracking-Antworten so erweitern, dass UI echte Fortschrittsstände zeigt (total/processed/failed/remaining je Phase).
   - Event/Reason-Felder pro Item standardisieren (maschinenlesbar + UI-lesbar).

2. **Voll-Rescan + Re-Match idempotent (Priorität C)**
   - Full-scan branch so anpassen, dass bestehende `mail_stage_items` nicht nur als "already present" zählen, sondern reklassifiziert/rematcht werden.
   - Bereits archivierte/committed Mails nicht als offene Stage-Items duplizieren; stattdessen Recompute-Update im bestehenden Datensatz.
   - Matching-Quellen vollständig einbeziehen: Absender, Betreff, Body, Signatur, OCR-Text, Lieferanten/Kunden/Subunternehmer/Mandanten + Kundenkontakte + to/cc Hinweise.

3. **Separate „E-Mail-Postfach“-Seite liefern (additive UI-Erweiterung)**
   - Neue Seite mit gefilterter klassifizierter Kopie aus `mail_storage`/Archivdaten.
   - Tabelle mit Such-/Filter-Controls, Klassifizierung, Entity, Matching-Qualität, Status, Zeitstempel und Drilldown.
   - Sidebar/Router ausschließlich erweitern (neuer Eintrag + neue Route), keine bestehenden Menüpunkte umbauen.

4. **Diagnostik sichtbar machen (pro Mail/Dokument)**
   - In Stage-UI einheitliche Timeline/Statusbadges je Datensatz anzeigen: `EmailRead`, `AttachmentRead`, `OCR`, `MatchEntities`, `Persisted`.
   - Fehlergründe explizit und reproduzierbar anzeigen (z. B. missing file, OCR failed, ambiguous entity, duplicate hash).

5. **Verifikation + Betriebsablauf**
   - Reihenfolge: Migration(en) -> Seed/Backfill -> Server-Restart -> Soft-Reset/Reclassify -> Smoke.
   - Smoke: Stage zählt hoch, Fortschritt sichtbar, Re-scan aktualisiert bestehende Items, neue Mailbox-Seite zeigt klassifizierte Kopie, keine `Multiple rows` Fehler.

## Datenfluss (Ziel)
```mermaid
flowchart TD
  graphRun[GraphMailboxScan] --> stageUpsert[UpsertMailStageItem]
  stageUpsert --> attLoad[LoadAttachments]
  attLoad --> ocrStep[OCRAndTextExtract]
  ocrStep --> matchStep[EntityAndDocMatching]
  matchStep --> persistStep[PersistStageAndArchive]
  persistStep --> mailboxView[ClassifiedMailboxPage]
  matchStep --> trackingView[StageTrackingPanel]
  ocrStep --> trackingView
  attLoad --> trackingView
```

## Guardrails
- Keine Änderungen an `Subunternehmer`/`Dokumente` Seiten außerhalb der explizit genannten Scope-Dateien.
- Geschützte Shared-Dateien nur additiv erweitern (Router/Navigation: neuer Eintrag/Route, keine Umbauten bestehender Einträge).
- Keine Drive-by-Refactors außerhalb dieses Scopes.