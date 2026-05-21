#!/usr/bin/env python3
"""Smoke: reclassify batch schema."""
from __future__ import annotations

import pathlib
import sys
from uuid import uuid4

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))

from app.tools.reclassify.schemas import ReclassificationBatchRequest, ReclassificationRequest

item = ReclassificationRequest(
    scope="committed-document",
    target_id=uuid4(),
    document_type_code="other",
)
batch = ReclassificationBatchRequest(items=[item], mode="preview")
assert batch.mode == "preview"
assert len(batch.items) == 1
print("smoke_reclassify_pipeline_batch: ok")
