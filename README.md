# ASKB Verwaltung – Phase 1

Operations-, Dokumenten- und Abrechnungssystem für ASKB Anlagenservice.
Phase 1 liefert das Fundament: Auth, Datenbank-Schema und App-Shell.
Fachliche CRUDs (Stammdaten, Dokumente, Abrechnung) folgen in Phase 2–7.

## Stack

- Backend: FastAPI · SQLAlchemy 2 · Alembic · PostgreSQL 16 · JWT (Access + Refresh, bcrypt).
- Frontend: React 19 · Vite 8 · React Router 7 · TanStack Query 5 · Tailwind CSS 4 · react-hook-form + Zod.

## Erststart

Voraussetzungen: Python 3.12, Node 20, PostgreSQL 16, DB `askb` existiert (User `postgres`).

```bash
# 1) Schema anlegen (idempotent)
cd /root/askb/backend
.venv/bin/alembic upgrade head

# 2) Seed: Dokumenttypen + Admin-User (idempotent)
.venv/bin/python -m app.seed.seed --admin admin@askb.eu --password 'AskbAdmin2026!' --name 'ASKB Admin'

# 3) Beide Server starten (stoppt + startet sauber)
python3 /root/askb/backend/restart_servers.py
```

- Frontend: <https://verwaltung.askb.eu>
- Backend API (via NGINX): <https://verwaltung.askb.eu/api/v1>, OpenAPI lokal: `http://127.0.0.1:8010/docs`, Health: `/api/v1/health`

## Wizard Rollout / Neustart Runbook

Nach Aenderungen am SharePoint-Wizard oder Import-Backend diese Reihenfolge nutzen:

```bash
# 1) Migrationen
cd /root/askb/backend
.venv/bin/alembic upgrade head

# 2) Backend + Frontend sauber neu starten/deployen
python3 /root/askb/backend/restart_servers.py
```

### Smoke-Checks nach Neustart

- Wizard-Queue zeigt Spalte `In DB` (`committed/total`).
- Extract-Live-Status tickt (Timer + Stage-Updates).
- Doppel-Play liefert sauber `409 CONTRACTOR_EXTRACT_IN_PROGRESS`.
- Dokumentenliste: Klick auf Dateiname oeffnet Foreground-Preview (PDF/OCR/DE).

## SharePoint Rename Backfill (Altbestand)

Nur fuer sicher zuordenbare Datensaetze (`sharepoint_item_id` + `notes.sharepoint_drive_id`):

```bash
cd /root/askb/backend
.venv/bin/python -m app.scripts.rename_sharepoint_backfill --limit 200
# danach bewusst ausfuehren:
.venv/bin/python -m app.scripts.rename_sharepoint_backfill --apply --limit 200
```

- Default ist Dry-Run.
- Resume ist moeglich via `--after-document-id <uuid>`.

## Kuenftige Intake-Quelle

Backend unterstuetzt nun `ingestion_source_mode` (Default `sharepoint`) in [config.py](backend/app/core/config.py).
Die SharePoint-Pipeline nutzt bereits einen Source-Adapter, damit spaeter `email`/`folder`/`hybrid` ohne Grossumbau anschliessbar sind.

## Auth-Endpunkte (Phase 1)

- `POST /api/v1/auth/login` – `{email, password}` → `{access_token, refresh_token, user, expires_in}`.
- `POST /api/v1/auth/refresh` – `{refresh_token}` → neues Token-Paar (rotiert + revoked das alte).
- `POST /api/v1/auth/logout` – Bearer-Auth + Body `{refresh_token}` → 204.
- `GET  /api/v1/auth/me` – Bearer → aktueller User.

## Wichtige Pfade

- Backend-Code: [`backend/app/`](backend/app)
- Migrationen: [`backend/alembic/versions/`](backend/alembic/versions)
- Seeds: [`backend/app/seed/seed.py`](backend/app/seed/seed.py)
- Frontend-Code: [`frontend/src/`](frontend/src)
- Theme/Branding: [`frontend/src/styles/theme.css`](frontend/src/styles/theme.css)

## Scope-Regeln fuer Agenten

Automatisierte Aenderungen (inkl. AI-Agenten) muessen die Grenzen in [`AGENTS.md`](AGENTS.md) und [`.cursor/rules/askb-change-scope.mdc`](.cursor/rules/askb-change-scope.mdc) einhalten.

## Datenbankmodell

Initial-Migration `0001_init` legt alle Tabellen aus Masterkonzept Sec. 13.2 an
plus `refresh_tokens` (für JWT-Revoke):

users, refresh_tokens, customers, construction_sites, contractors,
contractor_document_requirements, suppliers, document_types, documents,
billing_runs, billing_run_files, billing_run_results,
customer_timesheet_entries, subcontractor_invoice_entries,
import_batches, import_items, review_tasks, audit_log.

System A / System B Trennung (Sec. 2.2/2.3) ist über `review_status` und die
Tabellen `import_batches / import_items / review_tasks` bereits abgebildet.

## Was NICHT in Phase 1 enthalten ist

- Stammdaten-CRUDs (Phase 2).
- Dokumenten-Upload + Ablauf-Monitoring (Phase 3).
- Abrechnungslauf-Workflow + DOCX-Generierung (Phase 4).
- CSV/Excel-Import + Mapping-UI (Phase 5).
- Klassifikation / Extraktion (Phase 6).
- Graph / SharePoint / Buchhaltungsbutler (Phase 7).
