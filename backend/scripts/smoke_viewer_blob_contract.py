#!/usr/bin/env python3
"""Smoke: mailboxAttachmentFileBlob return contract."""
from __future__ import annotations

import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[2]
API = ROOT / "frontend" / "src" / "lib" / "api.js"
text = API.read_text(encoding="utf-8")
assert "mailboxAttachmentFileBlob" in text
assert "blob: r.data" in text
print("smoke_viewer_blob_contract: ok")
