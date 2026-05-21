#!/usr/bin/env python3
"""Smoke checks for contractor SharePoint folder naming."""
from __future__ import annotations

import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.models.contractor import Contractor
from app.services.contractor_sharepoint_folders import sharepoint_folder_name_for_contractor


def main() -> int:
    c = Contractor(contractor_name="Peitzsch", contractor_first_name="Ronny")
    assert sharepoint_folder_name_for_contractor(c) == "Ronny Peitzsch"
    c2 = Contractor(contractor_name="Mustermann", contractor_first_name=None)
    assert sharepoint_folder_name_for_contractor(c2) == "Mustermann"
    print("contractor_sharepoint_folder_ok")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
