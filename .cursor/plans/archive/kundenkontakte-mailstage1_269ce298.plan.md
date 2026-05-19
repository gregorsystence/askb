---
name: kundenkontakte-mailstage1
overview: Kunden auf reine Firmendaten umstellen, separate Ansprechpartnerverwaltung einführen und einen robusten Mail-Stage-1-Import mit Staging-Tabelle, Filehash-Dedupe, Prematching/Klassifizierung und editierbarer Liste aufbauen.
todos:
  - id: refactor-customers-firm-only
    content: customers auf reine Firmendaten umstellen (inkl. Deutschland default)
    status: completed
  - id: create-customer-contacts
    content: customer_contacts Tabelle + API + Frontend-Ansicht einführen
    status: completed
  - id: create-mail-stage-schema
    content: mail_stage_item und mail_stage_attachment Tabellen mit message_id/file_hash anlegen
    status: completed
  - id: implement-mail-scan-service
    content: Graph Mail scan (nur Mails mit Anhang) + Stage-Storage/Hashing implementieren
    status: completed
  - id: implement-mail-prematching
    content: SQL-Quersuche + optionale OCR-Hilfe für Prematching/Klassifizierung umsetzen
    status: completed
  - id: build-mail-stage-list-ui
    content: Editierbare Stage-1-Liste mit Selects für Entity/Belegtyp bauen
    status: completed
  - id: add-customers-submenu-ui
    content: Kunden-Untermenü mit Kunden/Ansprechpartner in Navigation und Router ergänzen
    status: completed
  - id: regression-and-idempotency-checks
    content: SharePoint-Flow Regression und Mail-Reimport-Idempotenz prüfen
    status: completed
isProject: false
---

# Kunden + Kontakte + Mail Stage 1 (präzisiert)

## Zielbild
- `customers` enthält ausschließlich Firmendaten (keine Ansprechpartnerfelder).
- Neue Tabelle `customer_contacts` für Ansprechpartnerverwaltung mit eigener UI.
- Neue **Mail-Stage-1-Pipeline** speichert E-Mails/Anhänge strukturiert inkl. `message_id`, Filehash, Klassifizierung und Matching-Status.
- Liste im Frontend ist editierbar (Prematching/Klassifizierung korrigierbar).
- Wiederholte Importe sind idempotent über Hash/Message-ID-Abgleich.

## Fachliche Vorgaben (verbindlich)
1. **Customers nur Firmendaten**
- `company_name`, `street`, `house_number`, `postal_code`, `city`, `country`.
- `country` default/fest `Deutschland`.

2. **Customers Contacts neu**
- Separate Tabelle `customer_contacts` mit:
  - `first_name`, `last_name`
  - `email`, `phone`
  - `position`
  - `notes`
  - `customer_id` (FK)

3. **Mail Stage 1 Tabelle(n) neu**
- Stage speichert alle relevanten Maildaten inkl. `message_id`.
- Klassifikationstypen:
  - `stundenzettel_subunternehmer`
  - `stundenabrechnung_kunde`
  - `eingangsrechnung_subunternehmer`
  - `bestellung_kunde`
  - `scheine_subunternehmer`
  - `sonstiges`
- Entitäts-Matching:
  - `subunternehmer`, `kunde`, `lieferant`
- Prematching + Klassifizierung persistieren, in UI änderbar.
- Alle extrahierten Dateien in Stage 1 ablegen.
- Wiederholungsimport: Duplikatabgleich über `message_id` + `file_hash`.

4. **Matchinglogik**
- Primär SQL-Quersuche (Name, Mailadresse, bekannte IDs/Referenzen).
- Fallback optional OCR/Text-Extraktion, wenn direktes Matching unklar.
- Existenzprüfung "bereits vorhanden?" bevorzugt via `file_hash`.

5. **Signaturen**
- Best-effort Signatur-Extraktion aus Mail-Body speichern (wenn möglich), als Match-Hilfe.

## Datenmodell (Stage 1)

### A) Mail-Kopf-Tabelle
- Datei: neue Migration + Modell, z. B. [`/root/askb/backend/app/models/mail_stage_item.py`](/root/askb/backend/app/models/mail_stage_item.py)
- Felder (Kern):
  - `id` UUID
  - `mailbox` (z. B. `kai@askb.eu`)
  - `message_id` (unique pro mailbox)
  - `internet_message_id`
  - `subject`
  - `sender_name`, `sender_email`
  - `received_at`, `sent_at`
  - `body_preview`, `signature_text`
  - `classification_type` (enum oben)
  - `entity_kind` (`subunternehmer|kunde|lieferant|unknown`)
  - `prematch_entity_id` (nullable UUID/string)
  - `prematch_confidence`, `prematch_reason`
  - `matching_status` (`matched|unmatched|needs_review`)
  - audit/soft-delete

### B) Mail-Anhang-Tabelle
- Datei: z. B. [`/root/askb/backend/app/models/mail_stage_attachment.py`](/root/askb/backend/app/models/mail_stage_attachment.py)
- Felder (Kern):
  - `id` UUID
  - `mail_stage_item_id` FK
  - `attachment_name`, `mime_type`, `size_bytes`
  - `file_hash` (sha256, indexed)
  - `storage_path` (Stage-Storage)
  - `ocr_text` (nullable)
  - `existing_document_id` (nullable, falls Hash schon bekannt)
  - `is_duplicate` bool

## API-Plan
- Neue Routen:
  - [`/root/askb/backend/app/api/routes/customers.py`](/root/askb/backend/app/api/routes/customers.py)
  - [`/root/askb/backend/app/api/routes/customer_contacts.py`](/root/askb/backend/app/api/routes/customer_contacts.py)
  - [`/root/askb/backend/app/api/routes/email_stage.py`](/root/askb/backend/app/api/routes/email_stage.py)
- Endpunkte Mail Stage 1:
  - `POST /email-stage/preflight`
  - `POST /email-stage/scan` (holt nur Mails mit Anhängen)
  - `GET /email-stage/items` (Filter/Suche)
  - `PATCH /email-stage/items/{id}` (Klassifizierung/Prematch editieren)
  - `GET /email-stage/items/{id}/attachments`

## Frontend-Plan
1. **Kundenbereich neu strukturieren**
- Dateien:
  - [`/root/askb/frontend/src/app/navigation.js`](/root/askb/frontend/src/app/navigation.js)
  - [`/root/askb/frontend/src/layouts/AppShell.jsx`](/root/askb/frontend/src/layouts/AppShell.jsx)
  - [`/root/askb/frontend/src/app/router.jsx`](/root/askb/frontend/src/app/router.jsx)
- Untermenü unter Kunden:
  - Kunden
  - Ansprechpartner

2. **Kundenseiten**
- Neue Seiten:
  - [`/root/askb/frontend/src/pages/CustomersPage.jsx`](/root/askb/frontend/src/pages/CustomersPage.jsx)
  - [`/root/askb/frontend/src/pages/CustomerContactsPage.jsx`](/root/askb/frontend/src/pages/CustomerContactsPage.jsx)
- UI:
  - Editierbare Boxen
  - Globales Such-/Filterfeld oben (insb. Ansprechpartner)

3. **Import-Hub + Mail Stage 1 Liste**
- Dateien:
  - [`/root/askb/frontend/src/pages/InboxPage.jsx`](/root/askb/frontend/src/pages/InboxPage.jsx)
  - [`/root/askb/frontend/src/pages/EmailImportWizardPage.jsx`](/root/askb/frontend/src/pages/EmailImportWizardPage.jsx)
  - [`/root/askb/frontend/src/lib/api.js`](/root/askb/frontend/src/lib/api.js)
- Tabellenfelder in Liste:
  - Maildatum, Absendername, Absender-Mail, Betreff
  - Klassifizierung (select)
  - Entitätstyp (select)
  - Prematch-Treffer (select)
  - Duplicate-/Already-exists-Status

## Technische Reihenfolge (sicher)
1. DB-Migrationen (`customers` refactor + `customer_contacts` + `mail_stage_*`).
2. Backend-Modelle/Schemas/CRUD APIs.
3. Graph-Mail-Scan-Service + Storage + Hashing.
4. Prematching-Service (SQL first, OCR fallback optional).
5. Frontend Navigation/Pages/Wizard.
6. Regression- und Smoke-Checks.

## Regression-Schutz
- SharePoint-Scheineimport bleibt getrennt, nur Label/Launcher-Anpassung im Hub.
- Keine Änderung an bestehender Commit-/Review-Logik des SharePoint-Wizards.
- Idempotenztests für Mail-Reimport (`message_id`, `file_hash`).
- Sichtprüfung: bestehende Menüpunkte/Flows weiterhin erreichbar.

## Akzeptanzkriterien
- Kundenliste zeigt nur Firmendatenfelder inkl. festem/deafult Land Deutschland.
- Ansprechpartnerliste ist separat, editierbar, mit Suchfeld.
- Mail Stage 1 speichert Mails inkl. `message_id` und Anhänge inkl. `file_hash`.
- Re-Import erkennt Duplikate zuverlässig.
- Prematching/Klassifizierung sind gespeichert und in der Liste änderbar.
- Liste zeigt Maildatum, Absender, Betreff, Mailadresse und Matching-Status.
- Bestehende Funktionen (insb. SharePoint Import) bleiben intakt.