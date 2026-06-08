---
name: Invoice Year-as-Amount + Kinetics Photo OCR Fix
overview: "Three independent fixes: (1) invoice amount extraction falsely picks up year 2026 as EUR amount; (2) truncated JPEG phone photos (Kinetics Stundenzettel) fail Pillow conversion and never get Vision OCR; (3) failed image conversions stay permanently queued instead of marking as failed."
todos:
  - id: year-integer-guard
    content: "invoice_amount_extract.py: add year-integer guard (1900-2099) in is_amount_match_excluded before the date-window check"
    status: pending
  - id: lookback-widen
    content: "invoice_amount_extract.py: widen date-exclusion lookback from start-4 to start-8 at line 1182"
    status: pending
  - id: eur-pattern-newline
    content: "invoice_amount_extract.py: restrict _EUR_INTEGER_PATTERN lookahead from \\s* to [ \\t]* to prevent cross-newline year matches"
    status: pending
  - id: pillow-truncated-image-flag
    content: "image_document_convert.py + text_extraction.py: set PIL.ImageFile.LOAD_TRUNCATED_IMAGES = True before Image.open() in _convert_image_to_pdf_pillow and raster_image_bytes_to_pages so truncated phone JPEGs convert and get Vision OCR"
    status: pending
  - id: ocr-status-image-convert-failed
    content: "email_stage.py line ~9728: add 'image_convert_failed:' to the vision_failed prefix list so attachments with failed image conversion get ocr_status='failed' instead of staying queued forever"
    status: pending
  - id: db-reset-stuck-queued
    content: "Run SQL to reset stuck queued attachments that have image_convert_failed in analysis_flags back to failed, so they stop re-queuing"
    status: pending
  - id: regression-smoke
    content: Run heuristic_parity_smoke (17/18) and smoke_anthez_systence_invoices (green)
    status: pending
isProject: false
---

# Invoice Year-as-Amount + Kinetics Photo OCR Fix

---

## Issue 1 — Year `2026` extracted as EUR invoice amount (FS_5_2026.pdf)

**Correct amount: 3,400.00 EUR** (WIKPLAST / Bogdan Baran). The year `2026` in `24.03.2026\n  EUR` scores 122 vs the real gross 83, due to three compounding bugs.

### Bug 1 — `_EUR_INTEGER_PATTERN` lookahead crosses newlines

[`backend/app/services/invoice_amount_extract.py`](backend/app/services/invoice_amount_extract.py) line 31:
```python
# Before — \s* crosses newlines:
r"(?<!\d)(\d{1,3}(?:[.\s']\d{3})+|\d{3,})(?=\s*(?:€|EUR|eur|euro)\b)"
# After — only horizontal whitespace on the same line:
r"(?<!\d)(\d{1,3}(?:[.\s']\d{3})+|\d{3,})(?=[ \t]*(?:€|EUR|eur|euro)\b)"
```

### Bug 2 — Date-exclusion lookback window too narrow

Line 1182:
```python
# Before (misses "24." prefix of "24.03.2026"):
window_start = max(0, start - 4)
# After:
window_start = max(0, start - 8)
```

### Bug 3 — No explicit year-integer guard

Inside `is_amount_match_excluded()`, before the date-window check:
```python
# Guard: a bare year integer (1900–2099) is never a valid invoice amount.
if dec == dec.to_integral_value() and 1900 <= int(dec) <= 2099:
    return True
```

---

## Issue 2 — Kinetics phone photo misclassified (1000019196.jpg)

**File**: `1000019196.jpg` (782 921 bytes, hash `9653dc1e…`), Konrad Szuniewicz Kinetics Stundenzettel. Currently stuck at `ocr_status = "queued"` forever, classified as `subcontractor_invoice`.

### Root cause chain

```
1. Mail subject "rechnung februar1 korrekt" + entity_kind=subunternehmer
   → mail heuristic: classification_hint = subcontractor_invoice

2. JPEG → PDF conversion FAILS with two errors:
   ├─ LibreOffice: "source file could not be loaded"
   └─ Pillow: OSError: "image file is truncated (4 bytes not processed)"
      ← Pillow strict mode rejects slightly truncated JPEG on img.save()

3. No PDF produced → Vision OCR is never invoked
   → ocr_text = NULL, text_is_empty = True

4. With empty text: timesheet_bool / Kinetics anchors never fire
   → classification_hint stays "subcontractor_invoice" (mail heuristic wins)

5. vision_failed check (line 9728) does NOT match "image_convert_failed:" prefix
   → att.ocr_status = "queued"  (should be "failed")
   → process_pending_attachment_enrichment re-queues it on every run → infinite loop
```

### Fix A — Allow Pillow to load truncated images

[`backend/app/services/image_document_convert.py`](backend/app/services/image_document_convert.py) in `_convert_image_to_pdf_pillow()`:

```python
def _convert_image_to_pdf_pillow(source: Path, out_dir: Path) -> Path:
    try:
        from PIL import Image, ImageFile  # type: ignore
    except Exception as exc:
        raise RuntimeError("image_convert_pillow_missing") from exc
    ImageFile.LOAD_TRUNCATED_IMAGES = True   # ← add this line
    target = out_dir / f"{source.stem}.pdf"
    img = Image.open(source)
    ...
```

[`backend/app/services/text_extraction.py`](backend/app/services/text_extraction.py) in `raster_image_bytes_to_pages()`:

```python
def raster_image_bytes_to_pages(image_bytes: bytes, ...) -> list[bytes]:
    try:
        from PIL import Image, ImageFile  # type: ignore
    except Exception:
        return []
    try:
        ImageFile.LOAD_TRUNCATED_IMAGES = True   # ← add this line
        img = Image.open(BytesIO(image_bytes))
        ...
```

### Fix B — Mark `image_convert_failed` attachments as `failed`, not `queued`

[`backend/app/services/email_stage.py`](backend/app/services/email_stage.py) lines 9728–9732:

```python
# Before:
vision_failed = any(
    str(flag or "").startswith(prefix)
    for flag in merged_flags
    for prefix in ("vision_error:", "local_ocr_error:", "scan_ocr_error:")
)
# After — also catch image conversion failures:
vision_failed = any(
    str(flag or "").startswith(prefix)
    for flag in merged_flags
    for prefix in ("vision_error:", "local_ocr_error:", "scan_ocr_error:", "image_convert_failed:")
)
```

### Fix C — DB: reset stuck queued attachments to failed

One-shot SQL to drain the infinite-requeue loop for already-processed attachments that got stuck:

```sql
UPDATE mail_stage_attachments
SET ocr_status = 'failed'
WHERE ocr_status = 'queued'
  AND extracted_features::text ILIKE '%image_convert_failed%'
  AND deleted_at IS NULL;
```

Run via: `cd backend && .venv/bin/python -c "from app.core.db import SessionLocal; db=SessionLocal(); db.execute(text(...)); db.commit()"`

---

## Scope

- [`backend/app/services/invoice_amount_extract.py`](backend/app/services/invoice_amount_extract.py) — year guard + lookback + pattern
- [`backend/app/services/image_document_convert.py`](backend/app/services/image_document_convert.py) — LOAD_TRUNCATED_IMAGES
- [`backend/app/services/text_extraction.py`](backend/app/services/text_extraction.py) — LOAD_TRUNCATED_IMAGES
- [`backend/app/services/email_stage.py`](backend/app/services/email_stage.py) — vision_failed prefix list
- DB one-shot: reset stuck queued attachments

## Regression gate

```bash
cd backend && .venv/bin/python scripts/heuristic_parity_smoke.py        # 17/18
cd backend && .venv/bin/python scripts/smoke_anthez_systence_invoices.py # green
```
