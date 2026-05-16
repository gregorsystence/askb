#!/usr/bin/env python3
import shutil
import subprocess
from pathlib import Path


BASE_DIR = Path("/root/askb")
BACKEND_DIR = BASE_DIR / "backend"
FRONTEND_DIR = BASE_DIR / "frontend"

BACKEND_PORT = "8010"
FRONTEND_BUILD_DIR = BASE_DIR / "frontend" / "dist"
FRONTEND_WEB_ROOT = Path("/var/www/askb-admin")


def run(cmd: list[str], *, cwd: Path | None = None, check: bool = False) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, cwd=str(cwd) if cwd else None, check=check)


def run_shell(cmd: str, *, cwd: Path | None = None, check: bool = False) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, cwd=str(cwd) if cwd else None, shell=True, check=check)


def ensure_backend_env() -> None:
    venv_python = BACKEND_DIR / ".venv" / "bin" / "python"
    venv_pip = BACKEND_DIR / ".venv" / "bin" / "pip"

    if not venv_python.exists():
        print("==> Erzeuge Python venv ...")
        run(["python3", "-m", "venv", ".venv"], cwd=BACKEND_DIR, check=True)

    print("==> Aktualisiere Python Dependencies ...")
    run([str(venv_pip), "install", "--upgrade", "pip"], cwd=BACKEND_DIR, check=True)

    requirements = BACKEND_DIR / "requirements.txt"
    if requirements.exists():
        run([str(venv_pip), "install", "-r", "requirements.txt"], cwd=BACKEND_DIR, check=True)
    else:
        run([str(venv_pip), "install", "fastapi", "uvicorn", "psycopg2-binary", "python-dotenv"], cwd=BACKEND_DIR, check=True)


def ensure_frontend_env() -> None:
    package_json = FRONTEND_DIR / "package.json"
    node_modules = FRONTEND_DIR / "node_modules"

    if not package_json.exists():
        raise RuntimeError(f"package.json fehlt unter {FRONTEND_DIR}")

    if not node_modules.exists():
        print("==> npm install ...")
        run(["npm", "install"], cwd=FRONTEND_DIR, check=True)
    else:
        print("==> node_modules vorhanden, npm install wird übersprungen.")

    print("==> Erzeuge Frontend Production Build ...")
    run(["npm", "run", "build"], cwd=FRONTEND_DIR, check=True)


def deploy_frontend_build() -> None:
    if not FRONTEND_BUILD_DIR.exists():
        raise RuntimeError(f"Frontend-Build fehlt: {FRONTEND_BUILD_DIR}")

    print(f"==> Deploye Frontend nach {FRONTEND_WEB_ROOT} ...")
    FRONTEND_WEB_ROOT.mkdir(parents=True, exist_ok=True)
    # Remove existing files first to avoid stale bundles.
    for child in FRONTEND_WEB_ROOT.iterdir():
        if child.is_dir():
            shutil.rmtree(child)
        else:
            child.unlink()

    for child in FRONTEND_BUILD_DIR.iterdir():
        target = FRONTEND_WEB_ROOT / child.name
        if child.is_dir():
            shutil.copytree(child, target)
        else:
            shutil.copy2(child, target)

    run(["chown", "-R", "www-data:www-data", str(FRONTEND_WEB_ROOT)], check=True)


def restart_backend_service() -> None:
    print("==> Stoppe evtl. laufenden Dev-Backend-Prozess ...")
    run(["pkill", "-f", "uvicorn app.main:app --reload --host 127.0.0.1 --port 8010"])

    print("==> Starte/Restarte systemd Service askb-backend ...")
    run(["systemctl", "daemon-reload"], check=True)
    run(["systemctl", "enable", "askb-backend"], check=True)
    run(["systemctl", "restart", "askb-backend"], check=True)


def reload_nginx() -> None:
    print("==> Prüfe und lade nginx neu ...")
    run(["nginx", "-t"], check=True)
    run(["systemctl", "reload", "nginx"], check=True)


def main() -> None:
    print("==> Prüfe Projektstruktur ...")

    if not BACKEND_DIR.exists():
        raise RuntimeError(f"Backend-Ordner fehlt: {BACKEND_DIR}")

    if not FRONTEND_DIR.exists():
        raise RuntimeError(f"Frontend-Ordner fehlt: {FRONTEND_DIR}")

    ensure_backend_env()
    ensure_frontend_env()
    deploy_frontend_build()
    restart_backend_service()
    reload_nginx()

    print("==> Status Zielports:")
    run_shell(
        f"ss -tlnp 2>/dev/null | grep -E ':{BACKEND_PORT}|:443|:80' || echo 'Keine Prozesse auf Zielports gefunden'",
        check=False,
    )
    print("==> Fertig. Stabiler Produktionsmodus aktiv.")


if __name__ == "__main__":
    main()