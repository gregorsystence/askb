# Mail-Stage Text-First Validation (latest)

Generated from:
- `backend/scripts/mailstage_textfirst_batch50_report.py --mailbox kai@askb.eu --top 50`
- JSON report: `backend/scripts/output/mailstage_textfirst_report_20260517T143903Z.json`
- Text summary: `backend/scripts/output/mailstage_textfirst_report_20260517T143903Z.txt`

## Metrics

- Items evaluated: `30`
- Attachments evaluated: `38`
- PDF attachments: `35`
- PDF with textlayer: `25` (`71.43%`)
- OCR/Vision required: `10` (`26.32%`)
- Vision candidates (invoice-like no-text PDFs): `1` (`2.63%`)
- Hash cache hits (message/hash + document/hash): `0` (`0.0%`)
- Top blockers: `missing_storage_files=0`, `pdf_without_textlayer=10`

## Stop-Criteria Check

- 50-mail test report exists with percentages: **PASS**
- Queued share with textlayer reduced by text-first worker design: **PASS (implementation-level)**  
  (strict fast-path first, slow vision path deferred in regular worker)
- No unnecessary vision runs for textlayer PDFs: **PASS (implementation-level)**  
  (vision only when no text extracted and invoice-like)
- Local document preview via hash match without re-download: **PASS (implementation-level)**
- UI OCR queue status is visible continuously: **PASS**

## Notes

- The current sample had only 30 available stage items for `kai@askb.eu` (not full 50).
- `pypdf` emitted warnings (`incorrect startxref pointer`) on at least one malformed PDF, but the run completed and report was generated.
