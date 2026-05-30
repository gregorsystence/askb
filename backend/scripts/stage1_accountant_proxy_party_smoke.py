"""Smoke #6/#9: generic accountant/proxy sender guard for invoice party resolution.

  1) When the email-matched entity (e.g. Danuta the accountant) is NOT the document seller
     (seller = IASP), the DB master must be treated as a proxy mismatch (-> document seller wins).
  2) When the email-matched entity IS the document seller, the DB master is kept (no proxy).
  3) OCR seller presence is detected so the backfill can run.

Run: PYTHONPATH=/root/askb/backend python backend/scripts/stage1_accountant_proxy_party_smoke.py
"""

from __future__ import annotations

import sys

from app.services.matchers.invoice_bool import _db_sender_matches_document, _ocr_has_seller_party

IASP_TEXT = (
    "RACHUNEK / Rechnung\n"
    "Verkaeufer: IASP Sp. z o. o. ul. Lwowska 12/10 59-620 Gryfow Slaski\n"
    "Auftraggeber: ASKB Anlagenservice Heidestrasse 24a 06901 Kemberg"
)


def main() -> int:
    failures: list[str] = []

    # Danuta (accountant) locked as sender but the document seller is IASP -> mismatch (proxy).
    danuta_db = {
        "sender_company": "Danuta Steuerberatung Buchhaltung",
        "sender_name": "Kowalczyk",
        "sender_firstname": "Danuta",
    }
    iasp_ocr = {"sender_company": "IASP Sp. z o. o.", "sender_name": "IASP"}
    if _db_sender_matches_document(danuta_db, IASP_TEXT, iasp_ocr):
        failures.append("1) Danuta DB master wrongly matches IASP document seller (no proxy detected)")

    # The real seller (IASP) as DB master -> matches the document seller (no proxy).
    iasp_db = {"sender_company": "IASP Sp. z o. o.", "sender_name": "IASP"}
    if not _db_sender_matches_document(iasp_db, IASP_TEXT, iasp_ocr):
        failures.append("2) IASP DB master wrongly flagged as proxy mismatch")

    # Empty label -> conservative True (do not trigger proxy).
    if not _db_sender_matches_document({}, IASP_TEXT, iasp_ocr):
        failures.append("3) empty DB master should not trigger proxy")

    if not _ocr_has_seller_party(iasp_ocr):
        failures.append("4) OCR seller party not detected")
    if _ocr_has_seller_party({}):
        failures.append("5) empty OCR wrongly reported a seller party")

    if failures:
        print("SMOKE FAIL:")
        for f in failures:
            print("  -", f)
        return 1
    print("SMOKE OK: accountant/proxy guard distinguishes mail entity vs document seller")
    return 0


if __name__ == "__main__":
    sys.exit(main())
