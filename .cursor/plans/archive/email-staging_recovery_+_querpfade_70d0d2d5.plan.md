---
name: Email-Staging Recovery + Querpfade
overview: "Restore and extend Email-Staging to the requested workflow: full row usability, folder scoping, DB cross-research, and guided takeover actions into core entities/processes."
todos:
  - id: folder-allowlist-scope
    content: Allowlist für Posteingang/polnische mitarbeiter/Rene Eisner implementieren und Sent/Deleted aus Scope entfernen
    status: completed
  - id: stage-list-main-row-recovery
    content: Hauptzeile mit Betreff/Absender/Body/Anhänge/Selects wieder vollständig herstellen, IDs nur Expand
    status: completed
  - id: cross-research-service
    content: Parallele Querresearch-API (Subunternehmer/Kunde/Kontakt/Lieferant/Dokumenthash) inkl. Confidence und Gründen bauen
    status: completed
  - id: classification-driven-actions
    content: Übernahmeaktionen pro Klassifizierung implementieren (inkl. Rechnung/Mahnung/Stundennachweis-Pfade)
    status: completed
  - id: attachment-preview-hardening
    content: Preview/Download-Flow und Hash-/Bestandsanzeige stabilisieren
    status: completed
  - id: scope-reconciliation-acceptance
    content: Scope-basierte Reconciliation + Abnahmetest für die drei Zielordner durchführen
    status: completed
isProject: false
---

# Email-Staging Recovery + Querpfade

## Ziel (korrigiert auf deine Vorgaben)
- Hauptliste zeigt wieder alle operativen Felder (Betreff, Absender, Body-Preview, Anhänge/Preview, Selects).
- IDs nur im Expand-Bereich.
- Importquellen strikt auf gewünschte Ordner: `Posteingang`, `polnische mitarbeiter`, `Rene Eisner`.
- `Deleted Items` / `Sent Items` aus der staging-relevanten Liste raus.
- Querresearch über DB + Filehash als Standardpfad vor jeder Übernahme.

## 1) Folder-Scope hart umsetzen (Backend)
- Ingestion nur über explizit gemappte Folder-IDs/Namen laufen lassen.
- Positive Allowlist in Config + API (`folder_scope_mode=allowlist`).
- Jeder Stage-Datensatz bekommt klaren Source-Folder-Kontext.
- Reconciliation auf diesen Scope beziehen (damit keine falschen „fehlend“-Zahlen durch Sent/Deleted).

Dateien:
- [`/root/askb/backend/app/services/graph_mail.py`](/root/askb/backend/app/services/graph_mail.py)
- [`/root/askb/backend/app/services/email_stage.py`](/root/askb/backend/app/services/email_stage.py)
- [`/root/askb/backend/app/api/routes/mail_stage.py`](/root/askb/backend/app/api/routes/mail_stage.py)
- [`/root/askb/backend/app/core/config.py`](/root/askb/backend/app/core/config.py)

## 2) Stage-Liste UX wiederherstellen (Frontend)
- Hauptzeile zeigt:
  - Betreff
  - Absender (Name + E-Mail)
  - Body-Preview (gekürzt)
  - Anhänge mit Direkt-Preview-Button
  - Klassifizierung/Matching-Selects
- IDs (`message_id`, `internet_message_id`, interne Keys) nur im Expand-Bereich.
- Expand zeigt technische Details + Match-Herkunft + Hash-Infos.

Dateien:
- [`/root/askb/frontend/src/pages/EmailImportWizardPage.jsx`](/root/askb/frontend/src/pages/EmailImportWizardPage.jsx)
- [`/root/askb/frontend/src/lib/api.js`](/root/askb/frontend/src/lib/api.js)

## 3) Querresearch-Engine (DB + Filehash)
- Per Klick auf Mail/Anhang: parallele Suche in
  - Subunternehmer
  - Kunden + Kundenkontakte
  - Lieferanten
  - Dokumente/Bestand per `file_hash`
- Treffer werden als strukturierte Vorschläge inkl. Confidence + Grund angezeigt.
- Ergebnispanel pro Mail mit „beste Treffer“ + „Alternative Treffer“.

Dateien:
- [`/root/askb/backend/app/services/email_stage.py`](/root/askb/backend/app/services/email_stage.py)
- [`/root/askb/backend/app/api/routes/mail_stage.py`](/root/askb/backend/app/api/routes/mail_stage.py)
- [`/root/askb/backend/app/schemas/email_stage.py`](/root/askb/backend/app/schemas/email_stage.py)
- [`/root/askb/frontend/src/pages/EmailImportWizardPage.jsx`](/root/askb/frontend/src/pages/EmailImportWizardPage.jsx)

## 4) Übernahme-Aktionen mit logischen Pfaden
- Aktionen werden abhängig von Klassifizierung + Query-Treffern freigeschaltet:
  - `stundenzettel_subunternehmer`: Subunternehmer verknüpfen, ergänzen oder neu anlegen.
  - `scheine_subunternehmer`: Nachweis per Hash auf Bestand prüfen, dann hinzufügen/zuordnen.
  - `eingangsrechnung_subunternehmer`: Rechnung extrahieren (Betrag/Rechnungsnr/Steuerdaten/Anschrift) und in Rechnungsprozess anlegen; Subunternehmer querprüfen/ergänzen.
  - `mahnungseingang`: als eigener Workflow-Status mit Zuordnung zur Rechnung.
  - `stundenabrechnung_kunde`: Kunde/Kontakt querprüfen, neu anlegen/ergänzen, Stundenabrechnungsdaten persistieren (Tabellenanschluss für Folgeschritt vorbereitet).
- Jeder Übernahme-Click schreibt Audit-Events + Stage-Status-Update.

## 5) Preview + Anhangspfad robust
- Inline-Viewer für PDF/Bild, Fallback-Open/Download für Rest.
- In Anhangskarten immer sichtbar:
  - `file_hash`
  - Bestandsmatch (`existing_document_id`)
  - Duplikatstatus

## 6) Abnahmekriterien
- Keine Sent/Deleted-Objekte in Scope-Liste.
- Drei Zielordner vollständig erfasst (Counter + Reconciliation im Scope).
- Selects + Body + Anhänge in Hauptzeile vorhanden.
- Querresearch liefert Trefferlisten aus DB + Hash.
- Übernahmepfade für alle genannten Klassifizierungen klickbar und nachvollziehbar.

```mermaid
flowchart TD
  stageRow[StageRow] --> queryPanel[QuerresearchPanel]
  queryPanel --> hashCheck[FilehashBestandCheck]
  queryPanel --> entityMatch[EntityMatchSubCustomerSupplier]
  entityMatch --> actionGate[ActionFreigabeNachKlassifizierung]
  actionGate --> takeOver[UebernahmeInZielprozess]
  takeOver --> auditLog[StageAuditUndStatusUpdate]
```
