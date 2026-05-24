"""Stage-1 contract: row visible only after all live checks complete for that mail.

Static source assertions — no DB required for the core gates.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
REPO = ROOT.parent


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def main() -> int:
    fe_path = (REPO / "frontend/src/pages/EmailImportWizardPage.jsx").resolve()
    es_path = (ROOT / "app/services/email_stage.py").resolve()
    fe = _read(fe_path)
    es = _read(es_path)
    violations: list[str] = []

    # Frontend gate: mapLiveItemToStageRow returns null until complete
    if "function isLiveMailProcessingComplete" not in fe:
        violations.append("missing:isLiveMailProcessingComplete")
    if "if (!isLiveMailProcessingComplete(liveItem)) return null" not in fe:
        violations.append("missing:mapLiveItemToStageRow_complete_gate")

    required_checks = [
        "stage_lookup",
        "attachment_fetch",
        "mail_entity_match",
        "mail_classification",
        "doc_classification",
        "doc_entity_match",
        "master_data_prep",
        "persist",
    ]
    gate_block = fe.split("isLiveMailProcessingComplete")[1][:1200]
    for check in required_checks:
        if check not in gate_block:
            violations.append(f"missing:frontend_required_check:{check}")

    # No localStorage runId persistence (removeItem cleanup allowed)
    if re.search(r"localStorage\.(setItem|getItem).*runId|localStorage\.(setItem|getItem).*mailstage\.lastRunId", fe, re.I):
        violations.append("forbidden:localStorage_runId_persist")

    # Reconnect only with run_id when live-log empty
    if "listItems({ run_id: runId" not in fe and "run_id: runId" not in fe:
        violations.append("missing:reconnect_run_id_guard")

    # Backend LIVE_CHECK_ORDER includes persist last among pipeline checks
    m = re.search(r"LIVE_CHECK_ORDER\s*=\s*\[(.*?)\]", es, re.DOTALL)
    if not m:
        violations.append("missing:LIVE_CHECK_ORDER")
    else:
        order_body = m.group(1)
        if "persist" not in order_body:
            violations.append("missing:persist_in_LIVE_CHECK_ORDER")

    # list_seq sort — never last_step_at primary sort
    if "Never sort by last_step_at" not in es:
        violations.append("missing:list_seq_sort_comment")
    if re.search(r"items\.sort\(key=.*last_step_at", es):
        violations.append("forbidden:sort_by_last_step_at")

    # No unscoped list bootstrap on mount
    if re.search(r"listItems\(\s*\{[^}]*\}\s*\).*enabled:\s*true", fe) and "run_id" not in fe:
        violations.append("suspicious:unscoped_listItems")

    out = {"violations": violations, "ok": len(violations) == 0}
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 2 if violations else 0


if __name__ == "__main__":
    sys.exit(main())
