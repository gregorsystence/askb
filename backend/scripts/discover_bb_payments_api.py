#!/usr/bin/env python3
"""Discover BuchhaltungsButler endpoints for bank transactions / payments."""
from __future__ import annotations

import json
import sys
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.services.buchhaltungsbutler import BuchhaltungsButlerClient, BuchhaltungsButlerError  # noqa: E402

# Official BB module: Transactions — "Zahlungen abholen"
PRIMARY_ENDPOINT = "transactions/get"

CANDIDATES = [
    ("POST", PRIMARY_ENDPOINT, {"date_from": "", "date_to": "", "limit": "10"}),
    ("POST", "postings/get", {"date_from": "", "date_to": "", "limit": "10"}),
    ("POST", "receipts/get", {"list_direction": "inbound", "limit": "10"}),
    ("POST", "receipts/get", {"list_direction": "outbound", "limit": "10"}),
    ("POST", "payments/get", {"date_from": "", "date_to": "", "limit": "10"}),
    ("POST", "banktransactions/get", {"date_from": "", "date_to": "", "limit": "10"}),
    ("POST", "accounts/get", {}),
]

FIELD_MAP = {
    "id_by_customer": "bb_external_id",
    "to_from": "counterparty_name",
    "counterparty": "counterparty_name",
    "amount": "amount",
    "booking_date": "booking_date",
    "value_date": "value_date",
    "purpose": "purpose",
    "direction": "direction (derived: amount >= 0 → inbound, else outbound)",
}


def _date_range(days: int = 90) -> tuple[str, str]:
    end = date.today()
    start = end - timedelta(days=days)
    return start.isoformat(), end.isoformat()


def _extract_rows(resp: dict) -> list[dict]:
    rows = resp.get("data")
    if isinstance(rows, list):
        return rows
    for key in ("transactions", "payments", "receipts", "postings"):
        val = resp.get(key)
        if isinstance(val, list):
            return val
    return []


def probe() -> dict:
    client = BuchhaltungsButlerClient()
    date_from, date_to = _date_range()
    results: list[dict] = []

    for method, path, base_data in CANDIDATES:
        data = dict(base_data)
        if "date_from" in data:
            data["date_from"] = date_from
            data["date_to"] = date_to
        entry = {"method": method, "path": path, "ok": False, "row_count": 0, "sample_keys": [], "error": None}
        try:
            resp = client.request(method, path, data=data)
            rows = _extract_rows(resp)
            entry["ok"] = True
            entry["row_count"] = len(rows)
            entry["response_keys"] = sorted(resp.keys()) if isinstance(resp, dict) else []
            if rows:
                entry["sample_keys"] = sorted(rows[0].keys())
                entry["sample_row"] = rows[0]
        except BuchhaltungsButlerError as exc:
            entry["error"] = str(exc)[:500]
        except Exception as exc:  # noqa: BLE001
            entry["error"] = f"{type(exc).__name__}: {exc}"[:500]
        results.append(entry)

    tx = next((r for r in results if r["path"] == PRIMARY_ENDPOINT and r["ok"]), None)
    recommended = PRIMARY_ENDPOINT if tx and tx.get("row_count", 0) > 0 else None
    if not recommended:
        for r in results:
            if r["ok"] and r.get("row_count", 0) > 0:
                recommended = r["path"]
                break

    return {
        "date_from": date_from,
        "date_to": date_to,
        "field_map": FIELD_MAP,
        "recommended_endpoint": recommended,
        "pagination": {"param": "offset", "limit_param": "limit", "max_per_page": 500},
        "results": results,
    }


def main() -> int:
    report = probe()
    out_path = ROOT.parent / ".cursor" / "plans" / "finanzen-bb-api-discovery.md"
    out_path.parent.mkdir(parents=True, exist_ok=True)

    lines = [
        "# BB Payments API Discovery",
        "",
        f"Date range: `{report['date_from']}` … `{report['date_to']}` (90 days)",
        "",
        f"**Recommended endpoint:** `{report['recommended_endpoint'] or 'none'}`",
        "",
        "BB module **Transactions** — bank movements / Zahlungen (`transactions/get`).",
        "",
        "## Field mapping (BB → internal)",
        "",
        "| BB field | Internal |",
        "|----------|----------|",
    ]
    for bb, internal in report["field_map"].items():
        lines.append(f"| `{bb}` | `{internal}` |")
    lines.extend(
        [
            "",
            "## Pagination",
            "",
            f"- `limit` max {report['pagination']['max_per_page']} per request",
            f"- `{report['pagination']['param']}` for next page (e.g. offset=500)",
            "",
            "## Probe results",
            "",
        ]
    )
    for r in report["results"]:
        status = "OK" if r["ok"] else "FAIL"
        lines.append(f"### `{r['method']} {r['path']}` — {status}")
        if r.get("error"):
            lines.append(f"- Error: {r['error']}")
        if r.get("row_count") is not None:
            lines.append(f"- Rows: {r['row_count']}")
        if r.get("sample_keys"):
            lines.append(f"- Sample keys: `{', '.join(r['sample_keys'])}`")
        if r.get("sample_row"):
            lines.append(f"- Sample: `{json.dumps(r['sample_row'], ensure_ascii=False, default=str)[:300]}`")
        lines.append("")

    out_path.write_text("\n".join(lines), encoding="utf-8")
    print(json.dumps(report, indent=2, default=str))
    print(f"\nWrote {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
