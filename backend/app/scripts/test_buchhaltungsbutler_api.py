"""CLI helper to test BuchhaltungsButler API credentials."""
from __future__ import annotations

import argparse
import json
import sys

from app.services.buchhaltungsbutler import (
    BuchhaltungsButlerClient,
    BuchhaltungsButlerError,
)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Test BuchhaltungsButler API access.")
    parser.add_argument(
        "--path",
        default="",
        help="API path relative to base URL, e.g. invoices/list",
    )
    parser.add_argument(
        "--method",
        default="POST",
        choices=["GET", "POST"],
        help="HTTP method to use (default: POST).",
    )
    args = parser.parse_args(argv)

    client = BuchhaltungsButlerClient()
    try:
        if not args.path:
            client.test_auth()
            print("[buchhaltungsbutler] credentials are configured")
            return 0

        response = client.request(args.method, args.path)
        print("[buchhaltungsbutler] request successful")
        print(json.dumps(response, ensure_ascii=True, indent=2))
        return 0
    except BuchhaltungsButlerError as exc:
        print(f"[buchhaltungsbutler] failed: {exc}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
