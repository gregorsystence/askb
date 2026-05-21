#!/usr/bin/env python3
"""Smoke: reclassify pipeline imports and registry."""
from __future__ import annotations

import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))

from app.tools.reclassify.doc_types.registry import field_schema_for_code, get_doc_type_module
from app.tools.reclassify.orchestrator import run_reclassification, run_reclassification_batch
from app.tools.reclassify.read_text import read_document_text
from app.tools.reclassify.schemas import ReclassificationRequest

assert get_doc_type_module("supplier_invoice").FIELD_SCHEMA
assert get_doc_type_module("other").FIELD_SCHEMA
assert field_schema_for_code("subcontractor_invoice")
assert callable(run_reclassification)
assert callable(run_reclassification_batch)
assert callable(read_document_text)
assert ReclassificationRequest.model_fields["scope"]
print("smoke_reclassify_pipeline_single: ok")
