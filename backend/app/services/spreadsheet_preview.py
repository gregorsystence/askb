"""Read-only spreadsheet preview for stage attachments (xlsx/xls)."""
from __future__ import annotations

from io import BytesIO
from pathlib import Path
from typing import Any

MAX_ROWS = 50
MAX_COLS = 20


def _cell_value(value: Any) -> str:
    if value is None:
        return ""
    return str(value).strip()


def build_spreadsheet_preview(path: Path, *, max_rows: int = MAX_ROWS, max_cols: int = MAX_COLS) -> dict[str, Any]:
    suffix = path.suffix.lower()
    if suffix not in {".xlsx", ".xls", ".xlsm"}:
        raise ValueError("unsupported_spreadsheet_format")

    sheets: list[dict[str, Any]] = []
    truncated = False

    if suffix in {".xlsx", ".xlsm"}:
        try:
            from openpyxl import load_workbook  # type: ignore
        except Exception as exc:  # noqa: BLE001
            raise ValueError("openpyxl_not_available") from exc
        wb = load_workbook(filename=path, read_only=True, data_only=True)
        try:
            for ws in wb.worksheets[:3]:
                rows: list[list[str]] = []
                for row_idx, row in enumerate(ws.iter_rows(values_only=True)):
                    if row_idx >= max_rows:
                        truncated = True
                        break
                    values = [_cell_value(cell) for cell in (row or [])[:max_cols]]
                    if any(values):
                        rows.append(values)
                sheets.append({"name": ws.title, "headers": rows[0] if rows else [], "rows": rows[1:] if len(rows) > 1 else rows})
        finally:
            wb.close()
    else:
        try:
            import xlrd  # type: ignore
        except Exception as exc:  # noqa: BLE001
            raise ValueError("xlrd_not_available") from exc
        book = xlrd.open_workbook(file_contents=path.read_bytes())
        for sheet in book.sheets()[:3]:
            rows: list[list[str]] = []
            for row_idx in range(min(sheet.nrows, max_rows)):
                values = [_cell_value(sheet.cell_value(row_idx, col_idx)) for col_idx in range(min(sheet.ncols, max_cols))]
                if any(values):
                    rows.append(values)
            if sheet.nrows > max_rows:
                truncated = True
            sheets.append({"name": sheet.name, "headers": rows[0] if rows else [], "rows": rows[1:] if len(rows) > 1 else rows})

    return {"sheets": sheets, "truncated": truncated}


def build_spreadsheet_preview_from_bytes(payload: bytes, filename: str) -> dict[str, Any]:
    suffix = Path(filename).suffix.lower() or ".xlsx"
    tmp_path = Path(f"/tmp/preview-{abs(hash(filename))}{suffix}")
    tmp_path.write_bytes(payload)
    try:
        return build_spreadsheet_preview(tmp_path)
    finally:
        tmp_path.unlink(missing_ok=True)
