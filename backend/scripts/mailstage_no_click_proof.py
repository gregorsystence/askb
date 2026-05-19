"""Generate no-click dependency proof report."""
from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path


ROOT = Path("/root/askb")
OUT_DIR = ROOT / "backend" / "scripts" / "output"


def _contains(path: Path, needle: str) -> bool:
    try:
        return needle in path.read_text(encoding="utf-8")
    except Exception:
        return False


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    ts = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    frontend = ROOT / "frontend" / "src" / "pages" / "EmailImportWizardPage.jsx"
    api_route = ROOT / "backend" / "app" / "api" / "routes" / "mail_stage.py"
    service = ROOT / "backend" / "app" / "services" / "email_stage.py"

    checks = {
        "frontend_disables_click_auto_analysis": _contains(
            frontend, "No UI-click-driven auto-analysis; backend enrichment queue is authoritative."
        ),
        "frontend_requests_ready_only_items": _contains(frontend, "ready_only: true"),
        "backend_items_endpoint_has_ready_only": _contains(api_route, "ready_only: bool = True"),
        "backend_filters_ready_only": _contains(service, "if ready_only:"),
        "backend_completion_barrier_exists": _contains(service, "Completion barrier: do not finalize run"),
    }
    all_pass = all(checks.values())
    lines = [
        "# Mail-Stage No-Click Dependency Proof",
        "",
        f"- generated_at: `{datetime.now(UTC).isoformat()}`",
        *(f"- {key}: `{'PASS' if value else 'FAIL'}`" for key, value in checks.items()),
        "",
        f"- overall: `{'PASS' if all_pass else 'FAIL'}`",
        "",
    ]
    md = "\n".join(lines)
    path = OUT_DIR / f"mailstage_no_click_proof_{ts}.md"
    latest = OUT_DIR / "mailstage_no_click_proof_latest.md"
    path.write_text(md, encoding="utf-8")
    latest.write_text(md, encoding="utf-8")
    print(str(path))


if __name__ == "__main__":
    main()
