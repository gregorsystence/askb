---
name: kundenkontakte-email-step1
overview: Kundenstammdaten auf reine Firmendaten umstellen, separate Ansprechpartnerverwaltung einführen und den neuen E-Mail-Step-1-Importer mit Prematching-Liste aufbauen, ohne bestehende Importfunktionen zu gefährden.
todos:
  - id: refactor-customers-firm-only
    content: Customers auf reine Firmendaten umstellen (Modell + Migration + API)
    status: pending
  - id: create-customer-contacts-table
    content: Neue Tabelle customer_contacts mit CRUD-API einführen
    status: pending
  - id: build-customers-frontend-pages
    content: Kunden- und Ansprechpartnerseiten mit Untermenü und Suchfeld bauen
    status: pending
  - id: rename-sharepoint-import-labels
    content: SharePoint-Wizard auf Subunternehmer/Scheine-Kontext umbenennen
    status: pending
  - id: add-email-import-wizard-shell
    content: Neuen E-Mail-Wizard im Inbox-Hub und Router ergänzen
    status: pending
  - id: implement-email-step1-backend
    content: Graph Mail.Read app-only für kai@askb.eu + Step-1 Listen-API implementieren
    status: pending
  - id: implement-email-prematching-ui
    content: Prematching/Selects für Entität und Belegtyp in E-Mail-Liste umsetzen
    status: pending
  - id: regression-evaluation
    content: Bestehende Funktionen und neuen Flow per Smoke/Regression prüfen
    status: pending
isProject: false
---

# Kunden + Kontakte + E-Mail Step 1

## Zielbild
- `customers` enthält nur Firmendaten (keine Ansprechpartnerdaten mehr).
- Neue Tabelle `customer_contacts` für Ansprechpartner mit editierbarer UI.
- Importbereich klar getrennt:
  - **Subunternehmer- und Scheineimport (SharePoint)**
  - **E-Mail-Import (Step 1: Liste aller Mails mit Anhang aus kai@askb.eu)**
- E-Mail-Step-1 liefert Prematching + Selects für Entität/Belegtyp und zeigt vorhandene Datensatz-Treffer.
- Bestehende Funktionen bleiben stabil (Regression-Schutz).

## Ist-Check (wichtig für sichere Umsetzung)
- Frontend-Kundenroute ist aktuell nur Placeholder: [`/root/askb/frontend/src/app/router.jsx`](/root/askb/frontend/src/app/router.jsx), [`/root/askb/frontend/src/pages/PlaceholderPage.jsx`](/root/askb/frontend/src/pages/PlaceholderPage.jsx)
- Navigation ist flach (kein Untermenü): [`/root/askb/frontend/src/app/navigation.js`](/root/askb/frontend/src/app/navigation.js), [`/root/askb/frontend/src/layouts/AppShell.jsx`](/root/askb/frontend/src/layouts/AppShell.jsx)
- `customers` hat derzeit gemischte Felder inkl. Kontakt: [`/root/askb/backend/app/models/customer.py`](/root/askb/backend/app/models/customer.py), [`/root/askb/backend/alembic/versions/0001_init.py`](/root/askb/backend/alembic/versions/0001_init.py)
- E-Mail-Ingestion ist aktuell nicht implementiert (nur Stub): [`/root/askb/backend/app/services/ingestion_sources.py`](/root/askb/backend/app/services/ingestion_sources.py)

## Umsetzungsreihenfolge

1. **Kundendatenmodell auf Firmendaten umstellen**
- Dateien:
  - [`/root/askb/backend/app/models/customer.py`](/root/askb/backend/app/models/customer.py)
  - neue Migration unter [`/root/askb/backend/alembic/versions/`](/root/askb/backend/alembic/versions/)
- Zielstruktur `customers`:
  - `company_name`
  - `street`
  - `house_number`
  - `postal_code`
  - `city`
  - `country` (default/fix `Deutschland`)
  - + bestehende Status/Notes/Audit
- Kontaktfelder aus `customers` entfernen/ablösen (`contact_name`, `email`, `phone`).

2. **Neue Tabelle `customer_contacts` einführen**
- Neue Model-Datei: [`/root/askb/backend/app/models/customer_contact.py`](/root/askb/backend/app/models/customer_contact.py)
- Migration + FK auf `customers.id`
- Felder:
  - `customer_id`
  - `first_name`
  - `last_name`
  - `email`
  - `phone`
  - `position`
  - `notes`
  - `active`
  - audit/soft-delete analog Projektstandard

3. **Backend-API für Kunden + Ansprechpartner bereitstellen**
- Da im aktuellen Workspace Customer-Routen fehlen, neue Routen explizit anlegen:
  - [`/root/askb/backend/app/api/routes/customers.py`](/root/askb/backend/app/api/routes/customers.py)
  - [`/root/askb/backend/app/api/routes/customer_contacts.py`](/root/askb/backend/app/api/routes/customer_contacts.py)
- Pydantic-Schemas ergänzen unter [`/root/askb/backend/app/schemas/`](/root/askb/backend/app/schemas/)
- CRUD-Endpunkte:
  - Kundenliste (nur Firmendaten), Edit in Boxen
  - Ansprechpartnerliste/CRUD mit Suchfilter-Unterstützung

4. **Frontend: Kundenbereich mit Untermenü + Filterfeld bauen**
- Router/Navi umbauen:
  - [`/root/askb/frontend/src/app/router.jsx`](/root/askb/frontend/src/app/router.jsx)
  - [`/root/askb/frontend/src/app/navigation.js`](/root/askb/frontend/src/app/navigation.js)
  - [`/root/askb/frontend/src/layouts/AppShell.jsx`](/root/askb/frontend/src/layouts/AppShell.jsx)
- Neue Seiten:
  - [`/root/askb/frontend/src/pages/CustomersPage.jsx`](/root/askb/frontend/src/pages/CustomersPage.jsx)
  - [`/root/askb/frontend/src/pages/CustomerContactsPage.jsx`](/root/askb/frontend/src/pages/CustomerContactsPage.jsx)
- UX:
  - Kundenliste = reine Firmendatenfelder
  - Ansprechpartnerseite = Karten/Boxen + Such-/Filterfeld oben

5. **Importbereich umbenennen und neuen E-Mail-Wizard ergänzen**
- Dateien:
  - [`/root/askb/frontend/src/pages/InboxPage.jsx`](/root/askb/frontend/src/pages/InboxPage.jsx)
  - [`/root/askb/frontend/src/pages/SharepointImportWizardPage.jsx`](/root/askb/frontend/src/pages/SharepointImportWizardPage.jsx)
  - [`/root/askb/frontend/src/app/router.jsx`](/root/askb/frontend/src/app/router.jsx)
- SharePoint-Wizard nur umbenennen (fachlich: Scheine/Subunternehmer), Kernlogik unverändert.
- Neue Seite hinzufügen:
  - [`/root/askb/frontend/src/pages/EmailImportWizardPage.jsx`](/root/askb/frontend/src/pages/EmailImportWizardPage.jsx)

6. **Backend E-Mail Step 1 (kai@askb.eu, nur Mails mit Anhängen)**
- Neue Services:
  - [`/root/askb/backend/app/services/graph_mail.py`](/root/askb/backend/app/services/graph_mail.py)
  - optional ergänzende Settings in [`/root/askb/backend/app/core/config.py`](/root/askb/backend/app/core/config.py)
- Graph app-only `Mail.Read` verwenden (vereinbart).
- Step-1 API (preflight + list):
  - neue Route z. B. [`/root/askb/backend/app/api/routes/email_import.py`](/root/askb/backend/app/api/routes/email_import.py)
- Ausgabe pro Mail:
  - Maildatum, Absendername, Absenderadresse, Betreff
  - Attachment-Metadaten
  - nur Einträge mit Anhängen

7. **Prematching + Selects für Entität und Belegtyp (Step 1 UI/DTO)**
- Ziel-Spalten in E-Mail-Liste:
  - Prematch Entität: Subunternehmer / Kunde / Lieferant
  - Select Belegtyp:
    - Eingangsrechnung (mit SU/Lieferant-Matching)
    - Stundenzettel vom Subunternehmer
    - Stundenabrechnung vom Kunden
    - Scheine vom Subunternehmer
- Bei fehlendem Treffer: Datenübernahme-Vorschlag aus ermittelten Mail/Attachment-Daten (noch kein finaler Persist-Commit in diesem Schritt).
- Vorhandene Datensätze (wo möglich) als "bereits vorhanden" markieren.

8. **Regression-Schutz + Evaluierung vor Freigabe**
- SharePoint-Wizard-Flow smoke testen (Preflight/Queue/Review/Commit unverändert nutzbar).
- Kunden-/Kontaktfunktionen separat testen.
- E-Mail-Step-1 read-only-safe: keine destruktiven Schreibaktionen auf bestehende Dokumentpipelines.

## Datenfluss (neuer E-Mail Step 1)
```mermaid
flowchart TD
  inboxHub[InboxHub] --> spWizard[SharepointScheineWizard]
  inboxHub --> mailWizard[EmailImportWizard]
  mailWizard --> mailApi[EmailImportApi]
  mailApi --> graphMail[GraphMailClientAppOnly]
  graphMail --> kaiMailbox[kai_at_askb_eu]
  mailApi --> prematchEngine[PrematchEngine]
  prematchEngine --> entitySelects[EntityAndDocTypeSelects]
  entitySelects --> mailListUi[MailListWithAttachment]
```

## Akzeptanzkriterien
- Kundenliste zeigt nur Firmendatenfelder (sauber getrennt).
- Ansprechpartner sind in eigener Tabelle/API/UI mit Suchfeld verwaltbar.
- Menü/Unterbereich unter Kunden enthält Ansprechpartneransicht.
- Import-Hub zeigt klar getrennten SharePoint- und E-Mail-Wizard.
- E-Mail-Step-1 listet ausschließlich Mails mit Anhängen inkl. Maildatum/Absender/Betreff/Mailadresse.
- Prematching + Selects für Entität/Belegtyp sind sichtbar und editierbar.
- Bestehender SharePoint-Import funktioniert weiterhin ohne Regression.