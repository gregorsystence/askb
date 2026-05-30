#!/usr/bin/env python3
"""ASKB restart — synchronisiert Dev, Produktion, Backend-Service und nginx.

Standard (ohne Flags):
  - DB-Migrationen (alembic upgrade head)
  - Backend-Dependencies + systemd Service askb-backend (:8010)
  - Frontend Production-Build -> /var/www/askb-admin
  - Frontend Dev-Server Vite (:5195, localhost)
  - nginx reload

Aufruf:
  python3 /root/askb/backend/restart_servers.py            # alles
  python3 /root/askb/backend/restart_servers.py --prod-only
  python3 /root/askb/backend/restart_servers.py --dev-only
  python3 /root/server_restart_global.py                   # ASKB + MentioScale + Smoke
"""
from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

SCRIPTS_DIR = Path("/root/scripts")
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from restart_lib import (  # noqa: E402
    banner,
    compare_env_templates,
    deploy_dir,
    disable_systemd_service,
    ensure_node_modules,
    ensure_python_venv,
    http_probe,
    print_port_table,
    print_url_table,
    reload_nginx,
    restart_systemd_service,
    run,
    start_detached,
    stop_pkill_pattern,
    stop_port,
    wait_for_port,
)

BASE_DIR = Path("/root/askb")
BACKEND_DIR = BASE_DIR / "backend"
FRONTEND_DIR = BASE_DIR / "frontend"

BACKEND_PORT = 8010
DEV_FRONTEND_PORT = 5195
BACKEND_SERVICE = "askb-backend"
LEGACY_BACKEND_SERVICE = "askb-api"

FRONTEND_BUILD_DIR = FRONTEND_DIR / "dist"
FRONTEND_WEB_ROOT = Path("/var/www/askb-admin")
DEV_LOG = Path("/tmp/askb-frontend-5195.log")


# Probe (executed by the backend venv python, which has alembic + the app on path)
# to compare the DB's stamped revision against the code's alembic head.
_DB_REVISION_PROBE = (
    "from alembic.config import Config\n"
    "from alembic.script import ScriptDirectory\n"
    "from alembic.runtime.migration import MigrationContext\n"
    "from app.core.db import engine\n"
    "script = ScriptDirectory.from_config(Config('alembic.ini'))\n"
    "head = script.get_current_head()\n"
    "with engine.connect() as conn:\n"
    "    current = MigrationContext.configure(conn).get_current_revision()\n"
    "known = True\n"
    "if current is not None:\n"
    "    try:\n"
    "        script.get_revision(current)\n"
    "    except Exception:\n"
    "        known = False\n"
    "print((current or '') + '|' + (head or '') + '|' + ('1' if (current is not None and not known) else '0'))\n"
)


def _db_revision_status() -> tuple[str | None, str | None, bool]:
    """Return (db_revision, code_head, db_ahead).

    db_ahead is True when the DB is stamped at a revision unknown to the current
    code's alembic scripts (e.g. after a code rollback to an older state while the
    DB still carries newer migrations parked on another branch). In that case
    'alembic upgrade head' would abort, so the caller should skip migration.
    On any probe error we return db_ahead=False to preserve the default behaviour.
    """
    proc = subprocess.run(
        [str(BACKEND_DIR / ".venv" / "bin" / "python"), "-c", _DB_REVISION_PROBE],
        cwd=BACKEND_DIR,
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0:
        return None, None, False
    line = (proc.stdout.strip().splitlines() or [""])[-1]
    parts = line.split("|")
    if len(parts) != 3:
        return None, None, False
    cur, head, ahead = parts
    return (cur or None), (head or None), ahead == "1"


def migrate_db() -> None:
    banner("ASKB DB-Migrationen")
    db_rev, code_head, db_ahead = _db_revision_status()
    if db_ahead:
        # Code-Rollback-Schutz: DB ist neuer als der Code-Head (z.B. main auf b2b3eb3
        # waehrend die DB noch 0127-0130 von wip/scoring-umbau traegt). 'alembic upgrade
        # head' wuerde hier abbrechen. Wir ueberspringen die Migration ohne DB-Aenderung
        # (kein Downgrade, kein Stamp) statt den gesamten Restart fehlschlagen zu lassen.
        print(f"  WARN DB-Revision {db_rev} ist neuer als Code-Head {code_head}.")
        print("       Wahrscheinlich Code-Rollback bei neuerer DB — ueberspringe 'alembic upgrade head'.")
        print("       (Keine DB-Aenderung. Erwartet, solange der Code unter der DB-Revision liegt.)")
        return
    run([str(BACKEND_DIR / ".venv" / "bin" / "alembic"), "upgrade", "head"], cwd=BACKEND_DIR, check=True)


def sync_env_templates() -> None:
    banner("ASKB Env-Templates")
    paths = [
        FRONTEND_DIR / ".env.example",
        FRONTEND_DIR / ".env.production",
        FRONTEND_DIR / ".env.local",
    ]
    warnings = compare_env_templates(paths)
    if warnings:
        for line in warnings:
            print(f"  WARN {line}")
    else:
        print("  OK   frontend/.env.{example,production,local} sind identisch")


def build_and_deploy_prod(*, skip_build: bool = False) -> None:
    banner("ASKB Produktion — Frontend Build + Deploy")
    ensure_node_modules(FRONTEND_DIR)
    if not skip_build:
        run(["npm", "run", "build"], cwd=FRONTEND_DIR, check=True)
    deploy_dir(FRONTEND_BUILD_DIR, FRONTEND_WEB_ROOT)


def restart_backend() -> None:
    banner("ASKB Backend — systemd")
    disable_systemd_service(LEGACY_BACKEND_SERVICE)
    stop_pkill_pattern("uvicorn app.main:app --reload --host 127.0.0.1 --port 8010")
    stop_pkill_pattern("uvicorn app.main:app --host 127.0.0.1 --port 8010")
    stop_port(BACKEND_PORT)
    restart_systemd_service(BACKEND_SERVICE)
    if not wait_for_port(BACKEND_PORT):
        raise RuntimeError(f"Backend lauscht nicht auf Port {BACKEND_PORT}")


def restart_dev_frontend() -> None:
    banner("ASKB Dev — Vite")
    stop_pkill_pattern(f"{FRONTEND_DIR}/node_modules/.bin/vite")
    stop_port(DEV_FRONTEND_PORT)
    ensure_node_modules(FRONTEND_DIR)
    start_detached(
        ["npm", "run", "dev", "--", "--host", "127.0.0.1", f"--port", str(DEV_FRONTEND_PORT)],
        cwd=FRONTEND_DIR,
        log_path=DEV_LOG,
    )
    if not wait_for_port(DEV_FRONTEND_PORT):
        raise RuntimeError(f"Dev-Frontend lauscht nicht auf Port {DEV_FRONTEND_PORT}")
    print(f"  Log: {DEV_LOG}")


def report() -> None:
    print_port_table(
        [
            ("ASKB Backend (systemd)", BACKEND_PORT, "API + nginx /api/"),
            ("ASKB Dev Frontend (Vite)", DEV_FRONTEND_PORT, "http://localhost:5195/"),
            ("nginx HTTPS", 443, "verwaltung.askb.eu"),
        ]
    )
    print_url_table(
        [
            ("Backend Health", f"http://127.0.0.1:{BACKEND_PORT}/health"),
            ("Dev Frontend", f"http://127.0.0.1:{DEV_FRONTEND_PORT}/"),
            ("Dev API Proxy", f"http://127.0.0.1:{DEV_FRONTEND_PORT}/api/v1/auth/me"),
            ("Produktion", "https://verwaltung.askb.eu/"),
            ("Prod API", "https://verwaltung.askb.eu/api/v1/auth/me"),
        ]
    )


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="ASKB Dev + Prod Restart")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--all", action="store_true", help="Dev + Prod + Backend (Default)")
    mode.add_argument("--prod-only", action="store_true", help="Nur Build/Deploy + Backend")
    mode.add_argument("--dev-only", action="store_true", help="Nur Dev-Vite :5195")
    parser.add_argument("--skip-migrate", action="store_true", help="Alembic überspringen")
    parser.add_argument("--skip-build", action="store_true", help="Vorhandenen dist/ deployen")
    parser.add_argument("--no-nginx", action="store_true", help="nginx reload überspringen")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    do_all = args.all or not (args.prod_only or args.dev_only)
    do_prod = do_all or args.prod_only
    do_dev = do_all or args.dev_only

    banner("ASKB Restart")
    print(f"  Modus: all={do_all} prod={do_prod} dev={do_dev}")

    if not BACKEND_DIR.exists() or not FRONTEND_DIR.exists():
        raise RuntimeError("ASKB Projektstruktur unvollständig")

    ensure_python_venv(BACKEND_DIR)
    sync_env_templates()

    if not args.skip_migrate and (do_prod or do_all):
        migrate_db()

    if do_prod:
        build_and_deploy_prod(skip_build=args.skip_build)
        restart_backend()
    elif do_dev:
        # Dev-only: Backend muss trotzdem laufen (API-Proxy in Vite).
        restart_backend()

    if do_dev:
        restart_dev_frontend()

    if not args.no_nginx and (do_prod or do_all):
        reload_nginx()

    report()
    banner("ASKB Restart abgeschlossen")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except subprocess.CalledProcessError as exc:
        print(f"!! Kommando fehlgeschlagen (exit {exc.returncode})")
        raise SystemExit(exc.returncode) from exc
    except RuntimeError as exc:
        print(f"!! {exc}")
        raise SystemExit(1) from exc
