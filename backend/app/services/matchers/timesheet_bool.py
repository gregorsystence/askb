"""Timesheet / Stundenzettel Bool/Heuristik matcher."""
from __future__ import annotations

import re
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from app.services.matchers.types import Decision, InputContext
from app.services.money_parse import parse_money_decimal


_TIMESHEET_TYPE_LABELS = (
    "stundenzettel",
    "stundenliste",
    "stundennachweis",
    "stundennachweise",
    "stundenabrechnung",
    "timesheet",
    "karta pracy",
    "wykaz godzin",
)
_PERIOD_LABELS = (
    "zeitraum",
    "abrechnungszeitraum",
    "kalenderwoche",
    "kw",
    "period",
    "okres",
)
_HOURS_LABELS = (
    "stunden",
    "summe stunden",
    "total hours",
    "godziny",
    "razem",
)

_MONTH_YEAR_PATTERN = re.compile(r"\b(0?[1-9]|1[0-2])[./-](\d{4})\b")
_DATE_PATTERN = re.compile(r"\b(\d{1,2})[./-](\d{1,2})[./-](\d{2,4})\b")

_HEADER_ALIASES = {
    "datum": ("datum", "date", "tag", "data"),
    "baustelle": ("baustelle", "projekt", "site", "einsatzort", "objekt"),
    "kommt_zeit": ("kommt", "von", "start", "beginn", "anfang"),
    "geht_zeit": ("geht", "bis", "ende", "end"),
    "abzug_pause": ("pause", "pausenabzug", "abzug"),
    "stunden_arbeitszeit": ("stunden", "arbeitszeit", "hours", "std", "summe"),
    "subunternehmer_name": ("name", "mitarbeiter", "worker", "subunternehmer"),
}


def _has_text(ctx: InputContext) -> bool:
    body = (ctx.text_german or ctx.text_original or "").strip()
    return len(body) > 0


def _label_in_text(text: str, labels: tuple[str, ...]) -> str | None:
    lower = text.lower()
    for label in labels:
        if label in lower:
            return label
    return None


def _parse_date(value: str) -> date | None:
    m = _DATE_PATTERN.search(str(value or ""))
    if not m:
        return None
    dd, mm, yy = m.group(1), m.group(2), m.group(3)
    year = int(yy)
    if year < 100:
        year += 2000
    try:
        return date(year, int(mm), int(dd))
    except ValueError:
        return None


def _header_map(headers: list[str]) -> dict[str, int]:
    mapping: dict[str, int] = {}
    for idx, header in enumerate(headers):
        low = str(header or "").strip().lower()
        if not low:
            continue
        for field, aliases in _HEADER_ALIASES.items():
            if any(alias in low for alias in aliases):
                mapping.setdefault(field, idx)
    return mapping


def _extract_lines_from_spreadsheet_preview(preview: dict[str, Any]) -> list[dict[str, Any]]:
    sheets = preview.get("sheets") if isinstance(preview, dict) else None
    if not isinstance(sheets, list) or not sheets:
        return []
    sheet = sheets[0] if isinstance(sheets[0], dict) else {}
    headers = [str(h or "") for h in (sheet.get("headers") or [])]
    rows = sheet.get("rows") if isinstance(sheet.get("rows"), list) else []
    if not headers and rows:
        headers = [str(x or "") for x in rows[0]]
        rows = rows[1:]
    colmap = _header_map(headers)
    if not colmap:
        return []
    lines: list[dict[str, Any]] = []
    for line_no, raw_row in enumerate(rows, start=1):
        if not isinstance(raw_row, list):
            continue
        if not any(str(cell or "").strip() for cell in raw_row):
            continue
        entry: dict[str, Any] = {"line_no": line_no, "extraction_source": "excel_cell", "confidence": 0.65}
        for field, idx in colmap.items():
            if idx >= len(raw_row):
                continue
            value = str(raw_row[idx] or "").strip()
            if not value:
                continue
            if field == "datum":
                parsed = _parse_date(value)
                if parsed:
                    entry[field] = parsed.isoformat()
            elif field in {"abzug_pause", "stunden_arbeitszeit"}:
                dec = parse_money_decimal(value)
                if dec is not None:
                    entry[field] = str(dec.quantize(Decimal("0.01")))
            else:
                entry[field] = value
        if entry.get("datum") or entry.get("stunden_arbeitszeit"):
            lines.append(entry)
    return lines


def _spreadsheet_header_text(features: dict[str, Any]) -> str:
    preview = features.get("spreadsheet_preview")
    if not isinstance(preview, dict):
        return ""
    sheets = preview.get("sheets")
    if not isinstance(sheets, list) or not sheets:
        return ""
    first = sheets[0] if isinstance(sheets[0], dict) else {}
    headers = first.get("headers") or []
    return " ".join(str(h or "") for h in headers)


def _extract_tisoware_employees(decision: "Decision", text: str, db: Any = None) -> None:
    """Run the Tisoware extractor and populate ``decision.accepted_fields``.

    Emits ``employees[]`` (multi-employee format) plus back-compat single-worker
    fields (``worker_name``, ``worker_names``, ``lines``, ``worker_matches``).
    Called only when ``document_subtype == 'tisoware'``.
    """
    from app.services.matchers import timesheet_tisoware

    employees = timesheet_tisoware.extract_tisoware(text)
    if not employees:
        decision.required_missing.append("worker_entity")
        return

    # --- resolve each employee's name via existing contractor resolver ---
    if db is not None:
        from app.services.timesheet_worker_resolver import resolve_workers

        all_names = [e.worker_name for e in employees]
        matches_by_name: dict[str, Any] = {}
        for wm in resolve_workers(db, all_names):
            matches_by_name[wm.query_name] = {
                "query_name": wm.query_name,
                "contractor_id": wm.contractor_id,
                "contractor_label": wm.contractor_label,
                "confidence": wm.confidence,
                "needs_review": wm.needs_review,
                "reason": wm.reason,
                "candidates": [
                    {"contractor_id": c.contractor_id, "label": c.label, "score": c.score}
                    for c in wm.candidates
                ],
            }
        for emp in employees:
            wm = matches_by_name.get(emp.worker_name)
            if wm:
                emp.worker_matches = [wm]

    # --- build employees[] payload (Gap 1: inject worker_entity_id per employee) ---
    employees_payload: list[dict[str, Any]] = []
    for emp in employees:
        d = emp.to_dict()
        # Inject confident contractor_id directly into the employee dict so the
        # EmployeeCard selector pre-selects it without requiring a re-resolve.
        if emp.worker_matches:
            wm = emp.worker_matches[0]
            if wm.get("contractor_id") and not wm.get("needs_review"):
                d["worker_entity_id"] = str(wm["contractor_id"])
        employees_payload.append(d)

    decision.accepted_fields["employees"] = employees_payload

    # --- back-compat single-worker fields (first employee) ---
    first = employees[0]
    decision.accepted_fields.setdefault("worker_name", first.worker_name)
    decision.accepted_fields["worker_names"] = [e.worker_name for e in employees]

    # Top-level lines = first employee's lines (legacy back-compat path)
    if first.lines:
        decision.accepted_fields["lines"] = first.lines

    # --- Gap 2: derive period_start/period_end and total_hours at top level ---
    if not decision.accepted_fields.get("period_start"):
        if first.period_year and first.period_month:
            from calendar import monthrange
            import datetime as _dt
            y, m = first.period_year, first.period_month
            decision.accepted_fields["period_start"] = str(_dt.date(y, m, 1))
            decision.accepted_fields["period_end"] = str(_dt.date(y, m, monthrange(y, m)[1]))

    # Sum Istzeit across all employees → top-level total_hours
    _total_h = 0.0
    for _emp in employees:
        _iz = (_emp.totals.istzeit or "") if _emp.totals else ""
        try:
            _total_h += float(str(_iz).replace(",", ".").strip())
        except (ValueError, TypeError):
            pass
    if _total_h > 0:
        decision.accepted_fields.setdefault("total_hours", round(_total_h, 2))

    # --- Gap 3: aggregate unique candidates into top-level worker_matches ---
    _all_candidates: list[dict] = []
    _seen_ids: set[str] = set()
    for _emp in employees:
        for _wm in _emp.worker_matches:
            for _c in _wm.get("candidates", []):
                _cid = str(_c.get("contractor_id") or "")
                if _cid and _cid not in _seen_ids:
                    _seen_ids.add(_cid)
                    _all_candidates.append(_c)
    if _all_candidates:
        decision.accepted_fields["worker_matches"] = [{"candidates": _all_candidates}]

    # If any employee needs review or no confident match found, flag it
    has_confident = any(
        e.worker_matches and e.worker_matches[0].get("contractor_id") and not e.worker_matches[0].get("needs_review")
        for e in employees
    )
    if not has_confident:
        decision.required_missing.append("worker_entity")
    else:
        # Set first confident worker as top-level worker_entity_id
        for emp in employees:
            if emp.worker_matches:
                wm = emp.worker_matches[0]
                if wm.get("contractor_id") and not wm.get("needs_review"):
                    decision.accepted_fields.setdefault("worker_entity_id", wm["contractor_id"])
                    break

    decision.add_node(
        name="tisoware_employees_extracted",
        value=True,
        reason_code="tisoware_multi_employee",
        confidence=0.8,
        detail=f"{len(employees)} employees, {sum(len(e.lines) for e in employees)} total lines",
    )


def evaluate(ctx: InputContext, db: Any = None) -> Decision:
    decision = Decision(doc_type_code=ctx.doc_type_code or "timesheet")
    text = ctx.text_german or ctx.text_original or ""
    has_text = _has_text(ctx)
    decision.add_node(
        name="text_available",
        value=has_text,
        reason_code="text_available_ok" if has_text else "text_missing",
        confidence=1.0 if has_text else 0.0,
    )

    type_hit = _label_in_text(text, _TIMESHEET_TYPE_LABELS)
    decision.add_node(
        name="timesheet_type_detected",
        value=bool(type_hit),
        reason_code="timesheet_label_match" if type_hit else "timesheet_label_missing",
        confidence=0.8 if type_hit else 0.0,
        detail=type_hit,
    )

    period_hit = _label_in_text(text, _PERIOD_LABELS) or bool(_MONTH_YEAR_PATTERN.search(text))
    decision.add_node(
        name="timesheet_period_detected",
        value=bool(period_hit),
        reason_code="period_label_or_pattern_match" if period_hit else "period_missing",
        confidence=0.6 if period_hit else 0.0,
    )

    hours_hit = _label_in_text(text, _HOURS_LABELS)
    decision.add_node(
        name="timesheet_hours_detected",
        value=bool(hours_hit),
        reason_code="hours_label_match" if hours_hit else "hours_label_missing",
        confidence=0.5 if hours_hit else 0.0,
        detail=hours_hit,
    )

    features = dict(ctx.extracted_features or {})
    structure_text = _spreadsheet_header_text(features)

    # Carry page-split bundle metadata through to commit (set at ingest).
    for carry in ("document_group_id", "page_index", "page_count"):
        if features.get(carry) is not None:
            decision.accepted_fields[carry] = features.get(carry)

    # --- DB-driven subtype detection + invoice-attachment collision guard ---
    from app.services.matchers import timesheet_subtype

    subtype_result = timesheet_subtype.detect_subtype(
        text,
        structure_text=structure_text,
        mime_type=ctx.mime_type,
        source_folder=features.get("source_folder_name") or features.get("source_folder_path"),
        db=db,
    )
    if subtype_result.is_invoice_attachment_collision:
        # A billing summary ("Anhang zur Rechnung") belongs to the invoice flow.
        decision.blocking_reasons.append("invoice_attachment_collision")
        decision.validation_flags.append("invoice_attachment_collision")
        decision.accepted_fields["invoice_attachment_collision"] = True
        decision.add_node(
            name="timesheet_invoice_attachment_collision",
            value=True,
            reason_code="invoice_attachment_collision",
            confidence=1.0,
            detail=";".join(subtype_result.collision_reasons),
        )
    elif subtype_result.subtype:
        decision.accepted_fields["document_subtype"] = subtype_result.subtype
        decision.add_node(
            name="timesheet_subtype_detected",
            value=True,
            reason_code=f"subtype:{subtype_result.subtype}",
            confidence=subtype_result.confidence,
            detail=";".join(subtype_result.matched_markers[:6]),
        )

    # --- Subtype-specific extraction (takes priority over generic lines) ---
    document_subtype = (
        decision.accepted_fields.get("document_subtype")
        or str((features.get("timesheet_extraction") or {}).get("document_subtype") or "")
        or str((features or {}).get("document_subtype") or "")
    )
    subtype_handled = False

    if document_subtype == "tisoware" and has_text:
        _extract_tisoware_employees(decision, text, db=db)
        subtype_handled = True
        emp_list = decision.accepted_fields.get("employees") or []
        total_lines = sum(len(e.get("lines") or []) for e in emp_list)
        if total_lines:
            decision.add_node(
                name="timesheet_lines_extracted",
                value=True,
                reason_code="tisoware_lines_extracted",
                confidence=0.75,
                detail=str(total_lines),
            )
        elif has_text:
            decision.required_missing.append("timesheet_lines")

    elif document_subtype == "kinetics" and has_text:
        import re as _re
        from app.services.matchers.timesheet_kinetics import extract_kinetics

        kinetics_text = _re.sub(r'\*+', '', text)
        kinetics = extract_kinetics(kinetics_text)
        subtype_handled = True
        if kinetics is not None:
            if kinetics.worker_name:
                decision.accepted_fields["worker_name"] = kinetics.worker_name
                decision.accepted_fields["worker_names"] = [kinetics.worker_name]
            if kinetics.period_label:
                decision.accepted_fields["period_label"] = kinetics.period_label
            if kinetics.period_start:
                decision.accepted_fields["period_start"] = kinetics.period_start
            if kinetics.period_end:
                decision.accepted_fields["period_end"] = kinetics.period_end
            if kinetics.total_hours is not None:
                decision.accepted_fields["total_hours"] = kinetics.total_hours
            if kinetics.baustelle:
                decision.accepted_fields["baustelle"] = kinetics.baustelle
            if kinetics.lines:
                decision.accepted_fields["lines"] = [ln.to_dict() for ln in kinetics.lines]
            if kinetics.notes:
                decision.accepted_fields["notes"] = kinetics.notes
            decision.add_node(
                name="kinetics_extracted",
                value=True,
                reason_code="kinetics_header_table_extracted",
                confidence=0.8,
                detail=f"lines={len(kinetics.lines)}, total_hours={kinetics.total_hours}",
            )
            # Only request Vision retry when the extraction returned absolutely
            # nothing useful — if total_hours was found the document was
            # understood even if no per-day lines were parsed.
            if not kinetics.lines and not kinetics.total_hours:
                decision.required_missing.append("timesheet_lines")
        else:
            decision.required_missing.append("timesheet_lines")

    if not subtype_handled:
        preview = features.get("spreadsheet_preview")
        lines: list[dict[str, Any]] = []
        line_source = ""
        if isinstance(preview, dict):
            lines = _extract_lines_from_spreadsheet_preview(preview)
            if lines:
                line_source = "excel_lines_extracted"
        if not lines and has_text:
            from app.services.matchers.timesheet_lines_extract import extract_lines_from_text

            lines = extract_lines_from_text(text)
            if lines:
                line_source = "ocr_text_lines_extracted"
        if lines:
            decision.accepted_fields["lines"] = lines
            decision.add_node(
                name="timesheet_lines_extracted",
                value=True,
                reason_code=line_source,
                confidence=0.65 if line_source == "excel_lines_extracted" else 0.5,
                detail=str(len(lines)),
            )
        elif has_text:
            # No structured rows from text -> page likely handwritten -> Vision retry.
            decision.required_missing.append("timesheet_lines")

        # Document-driven worker resolution for generic stundenzettel (ASKB, IFT, Kinetics
        # handwritten).  Mirrors the elif-branch below that only fires for subtype_handled=True.
        if has_text:
            from app.services.matchers.timesheet_lines_extract import collect_worker_names

            _worker_names = collect_worker_names(text)
            if _worker_names:
                decision.accepted_fields.setdefault("worker_names", _worker_names)
                decision.accepted_fields.setdefault("worker_name", _worker_names[0])
                if db is not None:
                    from app.services.timesheet_worker_resolver import resolve_workers

                    _matches = resolve_workers(db, _worker_names)
                    decision.accepted_fields.setdefault(
                        "worker_matches",
                        [
                            {
                                "query_name": m.query_name,
                                "contractor_id": m.contractor_id,
                                "contractor_label": m.contractor_label,
                                "confidence": m.confidence,
                                "needs_review": m.needs_review,
                                "reason": m.reason,
                                "candidates": [
                                    {"contractor_id": c.contractor_id, "label": c.label, "score": c.score}
                                    for c in m.candidates
                                ],
                            }
                            for m in _matches
                        ],
                    )
                    _confident = next(
                        (m for m in _matches if not m.needs_review and m.contractor_id), None
                    )
                    if _confident is not None:
                        decision.accepted_fields.setdefault("worker_entity_id", _confident.contractor_id)
                        decision.accepted_fields.setdefault("worker_name", _confident.query_name)
                    elif any(m.needs_review for m in _matches):
                        if "worker_entity" not in decision.required_missing:
                            decision.required_missing.append("worker_entity")
            else:
                if "worker_entity" not in decision.required_missing:
                    decision.required_missing.append("worker_entity")

    # --- worker (subcontractor) names from the document text (non-Tisoware) ---
    elif has_text:
        from app.services.matchers.timesheet_lines_extract import collect_worker_names

        worker_names = collect_worker_names(text)
        if worker_names:
            decision.accepted_fields["worker_names"] = worker_names
            decision.accepted_fields.setdefault("worker_name", worker_names[0])
            if db is not None:
                from app.services.timesheet_worker_resolver import resolve_workers

                matches = resolve_workers(db, worker_names)
                decision.accepted_fields["worker_matches"] = [
                    {
                        "query_name": m.query_name,
                        "contractor_id": m.contractor_id,
                        "contractor_label": m.contractor_label,
                        "confidence": m.confidence,
                        "needs_review": m.needs_review,
                        "reason": m.reason,
                        "candidates": [
                            {"contractor_id": c.contractor_id, "label": c.label, "score": c.score}
                            for c in m.candidates
                        ],
                    }
                    for m in matches
                ]
                confident = next((m for m in matches if not m.needs_review and m.contractor_id), None)
                if confident is not None:
                    decision.accepted_fields["worker_entity_id"] = confident.contractor_id
                    decision.accepted_fields.setdefault("worker_name", confident.query_name)
                elif any(m.needs_review for m in matches):
                    decision.required_missing.append("worker_entity")
        else:
            decision.required_missing.append("worker_entity")

    if not type_hit:
        decision.required_missing.append("timesheet_type")
    if not period_hit:
        decision.required_missing.append("timesheet_period")

    # --- Doc-type promotion: Tisoware → subcontractor_timesheet; others → stundenzettel ---
    # The arbitrator defaults all subunternehmer timesheets to stundenzettel.
    # Tisoware is an accounting/reconciliation document and must use subcontractor_timesheet.
    final_subtype = decision.accepted_fields.get("document_subtype") or ""
    if final_subtype == "tisoware":
        decision.doc_type_code = "subcontractor_timesheet"
        decision.add_node(
            name="timesheet_doc_type_promoted",
            value=True,
            reason_code="tisoware_promoted_to_subcontractor_timesheet",
            confidence=1.0,
            detail="tisoware",
        )
    elif decision.doc_type_code not in ("stundenzettel", "customer_timesheet"):
        # Non-Tisoware, non-customer → ensure stundenzettel
        decision.doc_type_code = "stundenzettel"
        decision.add_node(
            name="timesheet_doc_type_set",
            value=True,
            reason_code="non_tisoware_stundenzettel",
            confidence=0.9,
            detail=final_subtype or "generic",
        )

    return decision


def validate_decision(decision: Decision, *, doc_type_code: str | None = None) -> tuple[Decision, list[str]]:
    from app.services.matchers.heuristic_engine import FieldEngine

    return FieldEngine.validate_decision(decision, doc_type_code=str(doc_type_code or decision.doc_type_code or ""))


__all__ = ["evaluate", "validate_decision"]
