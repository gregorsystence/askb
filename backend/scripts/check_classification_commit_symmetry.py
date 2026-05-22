#!/usr/bin/env python3
"""List evaluate_for_doctype vs commit_for_doctype call sites."""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

PATTERNS = {
    "evaluate_for_doctype": re.compile(r"evaluate_for_doctype\s*\("),
    "commit_for_doctype": re.compile(r"commit_for_doctype\s*\("),
    "classify_mail_heuristic": re.compile(r"classify_mail_heuristic\s*\("),
    "extract_metadata": re.compile(r"extract_metadata\s*\("),
}


def scan() -> dict[str, list[str]]:
    hits: dict[str, list[str]] = {key: [] for key in PATTERNS}
    for path in ROOT.rglob("*.py"):
        if "/.venv/" in str(path) or "/alembic/versions/" in str(path):
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except OSError:
            continue
        rel = path.relative_to(ROOT)
        for name, pattern in PATTERNS.items():
            if pattern.search(text):
                hits[name].append(str(rel))
    return hits


def main() -> None:
    hits = scan()
    print("Classification / Commit symmetry report")
    for name, files in hits.items():
        print(f"\n{name} ({len(files)}):")
        for file in sorted(files):
            print(f"  - {file}")


if __name__ == "__main__":
    main()
