#!/usr/bin/env python3
"""Smoke: trade_registration builds certificate DTO from document_preview_cached."""
from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.services.email_stage_dto_adapter import build_certificate_dto


def main() -> int:
    att = SimpleNamespace(
        id="00000000-0000-0000-0000-000000000001",
        extracted_classification="trade_registration",
        extracted_features={
            "classification_hint": "trade_registration",
            "document_preview_cached": {
                "prefill": {
                    "document_number": "H4YJN15K0F0N",
                    "issuer_name": "CEIDG",
                    "valid_from": "2016-03-01",
                    "valid_until": "2024-07-01",
                }
            },
        },
    )
    item = SimpleNamespace(id="00000000-0000-0000-0000-000000000002", classification_type="trade_registration")
    dto = build_certificate_dto(att, item=item)
    assert dto is not None, "certificate DTO must not be None for trade_registration"
    assert dto.cert_reference_no == "H4YJN15K0F0N"
    assert str(dto.valid_from) == "2016-03-01"
    print(f"smoke_trade_registration_form: cert_type={dto.cert_type} ref={dto.cert_reference_no}")
    print("smoke_trade_registration_form: OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
