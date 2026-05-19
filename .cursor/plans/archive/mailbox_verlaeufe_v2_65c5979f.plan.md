---
name: Mailbox Verlaeufe V2
overview: Ersetzt die bestehende `/mailbox`-Ansicht durch eine verlaufsfähige Postfachansicht mit Ordnerbaum und Thread-Darstellung für ausschließlich klassifizierte/gematchte E-Mails. Die Umsetzung bleibt strikt abgegrenzt auf neue Mailbox-V2-Module plus minimal ergänzende Router/Navigation-Anpassungen.
todos:
  - id: scope-lock
    content: "Scope sperren: nur Mailbox-Bereich + explizit freigegebene Router/Navi-Dateien bearbeiten."
    status: completed
  - id: db-v2-schema
    content: V2-DB-Struktur für Emails, Ordner, Matches, Recipients, Attachments, Threads definieren und migrationstauglich machen.
    status: completed
  - id: backend-read-api
    content: Mailbox-Read-Endpunkte für Folderbaum, Message-Liste und Thread-Detail implementieren.
    status: completed
  - id: frontend-mailbox-rework
    content: Bestehende /mailbox-Seite zu verlaufsfähigem 3-Pane-Layout umbauen.
    status: completed
  - id: router-nav-additive
    content: Router/Navi nur ergänzend anpassen, nichts entfernen.
    status: completed
  - id: smoke-verify
    content: Mailbox-Flow und Endpunkte per Smoke-Check validieren, Scope-Check gegen Guardrails dokumentieren.
    status: completed
isProject: false
---

# Mailbox-Plan mit Mailverläufen (abgegrenzt)

## Scope declaration

- **Allowed files/routes/modules**
  - Frontend Mailbox-Bereich (neu):
    - [frontend/src/pages/MailboxPage.jsx](frontend/src/pages/MailboxPage.jsx) (ersetzen/umbauen)
    - [frontend/src/lib/api.js](frontend/src/lib/api.js) (nur neue Mailbox-API-Methoden ergänzen)
    - neue Mailbox-spezifische Komponenten/Module unter `frontend/src/features/mailbox/*` (neu)
  - Backend Mailbox-Bereich (neu/erweitert):
    - [backend/app/api/routes/mail_stage.py](backend/app/api/routes/mail_stage.py) (nur Mailbox-Leseendpunkte ergänzen)
    - [backend/app/schemas/email_stage.py](backend/app/schemas/email_stage.py) (Mailbox-Read-Schemas ergänzen)
    - [backend/app/services/email_stage.py](backend/app/services/email_stage.py) (Mailbox-Query-Services ergänzen)
    - neue Models/Migrationen für Mailbox-V2 unter `backend/app/models/*` und `backend/alembic/versions/*`
- **Explicitly blocked files/routes/modules**
  - Keine Änderungen an `Subunternehmer`/`Dokumente`-Seiten und deren Flows.
  - Keine Änderungen an UI-Shared-Komponenten unter `frontend/src/components/ui/*`.
  - Keine Änderungen an globalen Styles unter `frontend/src/styles/*`.
  - Keine Änderungen an `backend/app/core/*`.
- **Shared/high-blast files**
  - [frontend/src/app/router.jsx](frontend/src/app/router.jsx) — **approved**, nur ergänzend/minimal (nichts entfernen).
  - [frontend/src/app/navigation.js](frontend/src/app/navigation.js) — **approved**, nur ergänzend/minimal (nichts entfernen).
  - [frontend/src/layouts/AppShell.jsx](frontend/src/layouts/AppShell.jsx) — **blocked** (nicht erforderlich).

## Zielbild

Bestehendes `/mailbox` wird zu einer 3-Bereichsansicht:
1. Ordnerbaum (inkl. Unterordner wie im Postfach),
2. E-Mail-Liste (nur klassifizierte/gematchte Mails),
3. Mailverlauf/Thread-Detail (chronologisch, inkl. Anhänge und Match-/Klassifizierungsstatus).

## Datenmodell (V2)

Bestehendes `mail_storage` bleibt als Quelle nutzbar; zusätzlich V2-tabellen für Thread-/Ordnerfähigkeit:

- `documents_emails`
  - 1 Zeile pro E-Mail
  - Kerndaten: `id`, `message_id_o365`, `internet_message_id`, `conversation_id`, `thread_key`, `mailbox`, `folder_id`, `folder_path`, `direction`, `sender_email`, `subject`, `message_date`, `received_at`, `sent_at`, `body_text`, `has_attachments`, `classification_type`, `entity_kind`, `matching_score`, `processing_state`, `classification_snapshot_json`
- `documents_email_folders`
  - Ordnerbaum: `folder_id_o365`, `parent_folder_id_o365`, `display_name`, `relative_path`, `depth`, `is_selectable`
- `documents_email_recipients`
  - Empfänger normalisiert: `email_id`, `recipient_type(to|cc|bcc)`, `email`, `name`
- `documents_email_attachments`
  - Anhangsmetadaten + Referenz auf Dokumente: `email_id`, `attachment_name`, `mime_type`, `file_hash`, `document_id`
- `documents_email_matches`
  - normalisierte Treffer: `email_id`, `entity_type`, `entity_id`, `confidence`, `reason`, `is_primary`
- `documents_email_threads` (optional materialisiert)
  - Thread-Kopf: `thread_key`, `mailbox`, `subject_normalized`, `last_message_date`, `message_count`

## Mailverlauf-Logik

Thread-Bildung in Reihenfolge:
1. Primär: `conversation_id` (O365)
2. Fallback: `internet_message_id` + `references`/`in_reply_to` (falls vorhanden)
3. Letzter Fallback: normalisierter Betreff + Teilnehmer + Zeitfenster

Nur E-Mails mit zulässigem Zustand in der Ansicht:
- `processing_state IN ('matched_confirmed','committed')`
- konfigurierbar für spätere Erweiterung

## API-Plan (nur Read für Mailbox-UI)

Erweiterungen unter bestehendem Prefix `/mail-stage`:

- `GET /mail-stage/mailbox/folders`
  - liefert Ordnerbaum + Zähler
- `GET /mail-stage/mailbox/messages`
  - Filter: `folder_id`, `q`, `classification_type`, `entity_kind`, `date_from`, `date_to`, `limit`, `offset`
- `GET /mail-stage/mailbox/threads`
  - Threadliste je Ordner/Filter
- `GET /mail-stage/mailbox/threads/{thread_key}`
  - kompletter Verlauf + Anhänge + Match-Summary

## Frontend-Plan (`/mailbox` ersetzen)

- `MailboxPage` wird als Container für:
  - FolderTree
  - MessageList
  - ThreadPanel
- Query-Keys strikt mailbox-spezifisch, Polling optional nur für Liste
- URL-State für Deep-Linking:
  - `/mailbox?folder=<id>&thread=<thread_key>&q=<search>`

## Routing/Navi (nur ergänzen)

- [frontend/src/app/router.jsx](frontend/src/app/router.jsx)
  - bestehende Route `/mailbox` bleibt erhalten, aber auf neue verlaufsfähige Seite/Komposition zeigen.
  - optional neue Subroute ergänzen: `/mailbox/thread/:threadKey` (zusätzlich, ohne bestehende Routen zu entfernen).
- [frontend/src/app/navigation.js](frontend/src/app/navigation.js)
  - Label/Child-Einträge nur ergänzen, keine bestehenden Einträge löschen.

## Umsetzungsschritte

1. Migration + Models für `documents_emails*` Strukturen erstellen.
2. Read-Queries/Services für Folderbaum, Listenfilter und Thread-Detail implementieren.
3. API-Schemas + Endpunkte für Mailbox-Read-Layer ergänzen.
4. `/mailbox`-Page auf 3-Pane-Layout mit Threadpanel umbauen.
5. Router/Navigation minimal ergänzen (nur additive Anpassungen).
6. Smoke-Tests für `/mailbox` und Backend-Endpoints durchführen.

## Abnahme-/Schutzkriterien

- Nur klassifizierte/gematchte E-Mails sichtbar.
- Unterordnerstruktur wird korrekt als Baum dargestellt.
- Thread-Panel zeigt Verlauf chronologisch inkl. Anhänge/Match-Metadaten.
- Keine Änderungen an `Subunternehmer`/`Dokumente`-Flows.
- Nur freigegebene High-blast-Dateien wurden minimal-additiv geändert.