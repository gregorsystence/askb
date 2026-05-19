---
name: scheine-sharepoint-email-step1
overview: "Importbereich fachlich schärfen (Scheine/Subunternehmer statt generisch SharePoint), Kundenstammdaten auf Firmendaten reduzieren, neue Ansprechpartner-Struktur einführen und E-Mail-Importer Step 1 mit Staging + Prematching für kai@askb.eu umsetzen, ohne bestehende Funktionen zu beschädigen."
todos:
  - id: rename-sharepoint-wizard-labels
    content: SharePoint-Wizard auf Scheine/Subunternehmer-Import umbenennen
    status: pending
  - id: split-customers-masterdata
    content: Customers auf reine Firmendaten umstellen (Adresse gesplittet, Land fest auf Deutschland)
    status: pending
  - id: add-customer-contacts-module
    content: Neue customer_contacts Tabelle + API + Kunden-Untermenue Ansprechpartner mit editierbarer Liste und Suchfilter
    status: pending
  - id: add-email-wizard-route-launcher
    content: Inbox um zweiten Wizard E-Mail-Import erweitern
    status: pending
  - id: build-graph-mail-step1
    content: Graph-Mail Step 1 fuer kai@askb.eu implementieren (alle Mails mit Attachments inkl. Unterordner)
    status: pending
  - id: create-email-staging
    content: Stagingtabellen fuer E-Mail-Inbox, Attachments, Prematching und Selections anlegen
    status: pending
  - id: implement-prematching-selects
    content: Prematching + Selects fuer Subunternehmer/Kunde/Lieferant und Dokumenttyp auf E-Mail-Liste umsetzen (persistiert im Staging)
    status: pending
  - id: regression-guard-existing
    content: Bestehende SharePoint- und Import-Funktionen mit Regression-Guards absichern
    status: pending
isProject: false
---

# Scheine/SharePoint + Kundenstruktur + E-Mail-Import Step 1

## Ziel
- Import klar trennen: **Subunternehmer- und Scheineimport (SharePoint)** vs. **E-Mail-Import**.
- Kundenstamm bereinigen: `customers` enthält nur Firmendaten, Ansprechpartner werden separat geführt.
- E-Mail-Importer Step 1 liefert vollständige Inbox-Liste (nur Mails mit Anhängen) mit Prematching und auswählbaren Zuordnungen.
- Bestehende Funktionen bleiben stabil (keine Regression in vorhandenen Importpfaden).

## Scope (dieser Sprint)
- Rename/UX im Inbox-Bereich.
- Kundenmodell-Anpassung:
  - `customers` nur Firmendaten.
  - Neue `customer_contacts` Struktur.
- Neuer E-Mail-Wizard Step 1 für `kai@askb.eu`:
  - alle Mails mit Anhängen aus Posteingang inkl. Unterordnern.
  - Ausgabe mit Prematching + manuellen Selects.
  - Persistenz ausschließlich in neuen Stagingtabellen.
- Noch kein finales Posting in operative Endtabellen (nur Staging/Evaluierung).

## Architektur-Ansatz
- SharePoint-Wizard bleibt isoliert.
- Kundenbereich bekommt eigene Unterstruktur (`Stammdaten`, `Ansprechpartner`) über Subroute statt globaler Nav-Umbau.
- E-Mail-Step-1 wird als separater Pipeline-Zweig implementiert:
  - Graph Mail Reader
  - Staging Layer
  - Prematching/Selection Layer
  - Listen-UI

```mermaid
flowchart TD
  inboxLauncher[InboxLauncher] --> sharepointWizard[SharepointScheineWizard]
  inboxLauncher --> emailWizard[EmailImportWizard]
  customersRoot[Kunden] --> customersMaster[KundenStammdaten]
  customersRoot --> contactsList[AnsprechpartnerListe]
  emailWizard --> emailApi[EmailImportApi]
  emailApi --> graphMailClient[GraphMailClient]
  graphMailClient --> kaiMailbox[kai@askb.eu]
  emailApi --> stagingStore[EmailStagingTables]
  stagingStore --> prematchEngine[PrematchingEngine]
  prematchEngine --> emailWizard
```

## Umsetzungsplan nach Bausteinen

1. **Import-Benennung schärfen (ohne Logikänderung)**
- Dateien:
  - [`/root/askb/frontend/src/pages/InboxPage.jsx`](/root/askb/frontend/src/pages/InboxPage.jsx)
  - [`/root/askb/frontend/src/pages/SharepointImportWizardPage.jsx`](/root/askb/frontend/src/pages/SharepointImportWizardPage.jsx)
- Maßnahmen:
  - Bestehende Karte/Wizard sprachlich auf Scheine/Subunternehmer präzisieren.
  - Kein Eingriff in SharePoint-Verarbeitungslogik.

2. **Kundenstammdaten entkoppeln (nur Firmendaten in `customers`)**
- Backend:
  - [`/root/askb/backend/app/models/customer.py`](/root/askb/backend/app/models/customer.py)
  - neue Migration unter [`/root/askb/backend/alembic/versions/`](/root/askb/backend/alembic/versions/)
- Maßnahmen:
  - `customers` auf Firmenfelder ausrichten:
    - `company_name`
    - `street`
    - `house_number`
    - `postal_code`
    - `city`
    - `country` (Default/Fix: `Deutschland`)
  - alte personenbezogene Felder aus Customer-Kontext entfernen/deprecated behandeln.

3. **Neue Ansprechpartner-Struktur einführen (`customer_contacts`)**
- Backend:
  - neues Modell z. B. [`/root/askb/backend/app/models/customer_contact.py`](/root/askb/backend/app/models/customer_contact.py)
  - neue Schemas/Routes (aktive Routerstruktur vor Implementierung verifizieren)
- Felder:
  - `customer_id`
  - `first_name`
  - `last_name`
  - `email`
  - `phone`
  - `position`
  - `notes`
  - `active`
- Frontend:
  - Kunden-Subroute für Ansprechpartner mit Suchfilter oben und editierbaren Boxen.

4. **Kunden-Submenü unter `/kunden`**
- Frontend:
  - [`/root/askb/frontend/src/app/router.jsx`](/root/askb/frontend/src/app/router.jsx)
  - neue Kunden-Layoutseite mit Unterpunkten:
    - Stammdaten
    - Ansprechpartner
- Ziel:
  - Globales Hauptmenü bleibt stabil.
  - Untermenü erfolgt innerhalb des Kundenbereichs per Subnav/Route.

5. **E-Mail-Importer Step 1: Graph Read für `kai@askb.eu`**
- Backend:
  - [`/root/askb/backend/app/services/graph_mail.py`](/root/askb/backend/app/services/graph_mail.py)
  - Config-Erweiterungen in [`/root/askb/backend/app/core/config.py`](/root/askb/backend/app/core/config.py)
- Maßnahmen:
  - app-only `Mail.Read` nutzen.
  - alle Mails mit Anhängen aus Inbox + Unterordnern lesen.
  - Felder bereitstellen: `mail_date`, `sender_name`, `sender_email`, `subject`, `attachment_count`, `attachment_names`, `folder`.

6. **Stagingtabellen für E-Mail-Evaluierung + Prematching**
- Neue Stagingstruktur (nur Step 1/2 Vorbereitung):
  - `email_import_messages_staging`
  - `email_import_attachments_staging`
  - `email_import_prematch_staging`
  - `email_import_selection_staging`
- Ziel:
  - Ergebnisse und manuelle Entscheidungen persistieren.
  - Kein direkter Write in operative Endtabellen.

7. **Prematching + Selects in der E-Mail-Liste**
- Frontend-Wizard:
  - neue Seite [`/root/askb/frontend/src/pages/EmailImportWizardPage.jsx`](/root/askb/frontend/src/pages/EmailImportWizardPage.jsx)
  - API in [`/root/askb/frontend/src/lib/api.js`](/root/askb/frontend/src/lib/api.js)
- Ausgabe je Mail:
  - Standardfelder: Datum, Absendername, Absenderadresse, Betreff.
  - Prematching + Selects:
    - Entität: Subunternehmer / Kunde / Lieferant
    - Dokumentart:
      - Eingangsrechnung
      - Stundenzettel Subunternehmer
      - Stundenabrechnung Kunde
      - Scheine Subunternehmer
  - Duplikat-Hinweise: mögliche bereits vorhandene Datensätze markieren.
- Speichern:
  - Benutzer-Selection nur in Stagingtabellen.

8. **Regression-Absicherung (verbindlich)**
- SharePoint-Import unverändert benutzbar.
- Kunden-Umstellung bricht keine referenzierten Prozesse (FK-basierte Checks auf Baustellen/Abrechnung).
- E-Mail-Wizard läuft komplett separat (eigene APIs, eigene Query-Keys, eigene Route).

## Akzeptanzkriterien
- SharePoint-Wizard ist fachlich korrekt benannt als Scheine/Subunternehmer-Import.
- Kundenliste zeigt nur Firmendaten mit gesplitteter Adresse und Land `Deutschland`.
- Ansprechpartner sind in separatem Unterbereich mit eigener Tabelle, Suchfeld und editierbaren Feldern.
- E-Mail-Step-1 listet alle Mails mit Anhängen aus `kai@askb.eu` (Inbox inkl. Unterordner).
- Pro Mail sind Prematching + Selects verfügbar und in Staging persistiert.
- Keine bestehende Importfunktion wird zerstört.