"""Additional attachment document types Bool/heuristic matcher."""
from __future__ import annotations

import re
from typing import Any

from app.services.matchers.types import Decision, InputContext

# Scale notation regex: "1:50", "1:100", "1:200", "skala 1:", "m 1:", etc.
_SCALE_RE = re.compile(r"\b(?:skala\s+1\s*:|m\s+1\s*:|maßstab\s+1\s*:|1\s*:\s*\d{2,4})\b")

# Pipe-dimension marker: DN followed by 2–3 digits + length in metres (≥3 hits → strong plan signal)
_DN_PIPE_RE = re.compile(r"\bdn\d{2,3}\s*-\s*\d+\.\d+\s*m\b", re.I)

# Strong German/EN construction-plan keywords
_PLAN_DE = frozenset([
    # Legacy generic construction terms
    "baustellenplan", "bauplan", "grundriss", "lageplan",
    "technische zeichnung", "planzeichnung", "schnittzeichnung",
    "maßstab", "draufsicht", "baufeldplan", "construction plan",
    # EN titelblock fields (unique to engineering drawings)
    "sheet no:", "sheet name:", "sheet date:", "revision no:",
    # DE titelblock fields
    "blattdatum", "blattname", "revisionsnr", "blatt nr:",
    # Fire-protection classes (never in invoices/orders/timesheets)
    "rei90", "bauart bw",
    # HVAC-specific elements
    "brandschutzklappe", "volumenstromregler", "lüftungssystem", "lüftungsanlage",
    # HVAC duct-positioning abbreviations
    "rduk", "zwduk", "zwdok", "uzuk", "stok",
])

# Strong Polish construction-plan keywords
_PLAN_PL = frozenset([
    "plan budowy", "rysunek techniczny", "rzut", "przekrój",
    "plan sytuacyjny", "schemat", "projekt techniczny",
])

# Filename patterns that signal construction-plan files
_PLAN_FILENAME_RE = re.compile(
    r"(?:_plan\.|_bauplan\.|_rzut\.|_zeichnung\.|\.dwg$|\.dxf$"
    r"|_iso_optimized|_gr_optimized|_kin\.|_aex\.|_cex\.|cub_|b37\.)",
    re.I,
)

# --- Titelblock extraction patterns ---
# Two flavours:
# (A) Inline:    "Sheet No: B37.2A"
# (B) Multiline: "**Blatt Nr:**\nB37.2A"  (markdown bold, value on next line)
_TITELBLOCK_SEP = r"(?:\*{0,2})\s*[:\s]*(?:\*{0,2})\s*\n?\s*"

_SHEET_NO_RE = re.compile(
    r"(?:sheet\s+no|blatt\s*nr|sheet\s+number)" + _TITELBLOCK_SEP + r"([A-Z0-9][A-Z0-9\-_./]{0,40})",
    re.I,
)
_REVISION_NO_RE = re.compile(
    r"(?:revision\s+no|revisionsnr|rev\b)" + _TITELBLOCK_SEP + r"([A-Z0-9][A-Z0-9\-_.]{0,20})",
    re.I,
)
_PROJECT_REF_RE = re.compile(
    r"(?:sheet\s+name|blattname|project\b|projekt\b)" + _TITELBLOCK_SEP + r"(.{4,80}?)(?:\n|$)",
    re.I,
)
_ISSUE_DATE_RE = re.compile(
    r"(?:sheet\s+date|blattdatum)\s*(?:\*{0,2})\s*[:\s]*(?:\*{0,2})\s*\n?\s*"
    r"(\d{1,2}[.\-/]\d{1,2}[.\-/]\d{2,4}|\d{4}-\d{2}-\d{2})",
    re.I,
)


def _is_construction_plan(text: str, filename: str) -> bool:
    """Return True when the document signals a construction/technical plan."""
    # Keyword match (German/EN or Polish)
    if any(k in text for k in _PLAN_DE) or any(k in text for k in _PLAN_PL):
        return True
    # Scale notation in text (strong title-block indicator)
    if _SCALE_RE.search(text):
        return True
    # DN pipe-dimension marker: ≥3 occurrences signals a plan (not an incidental mention)
    if len(_DN_PIPE_RE.findall(text)) >= 3:
        return True
    # Filename pattern match
    if filename and _PLAN_FILENAME_RE.search(filename):
        return True
    return False


_TITELBLOCK_LABEL_RE = re.compile(
    r"^\s*\*{0,2}\s*(Blatt\s*Nr|Blattname|Blattdatum|Revisionsnr|"
    r"Sheet\s+No|Sheet\s+Name|Sheet\s+Date|Revision\s+No)"
    r"\s*:?\s*\*{0,2}\s*$",
    re.I | re.MULTILINE,
)

# Map normalized label → meta key
_LABEL_TO_KEY: dict[str, str] = {
    "blatt nr": "sheet_no",
    "sheet no": "sheet_no",
    "blattname": "project_ref",
    "sheet name": "project_ref",
    "blattdatum": "issue_date",
    "sheet date": "issue_date",
    "revisionsnr": "revision_no",
    "revision no": "revision_no",
}


def _extract_plan_meta(text: str) -> dict[str, Any]:
    """Extract titelblock metadata from a construction plan.

    Handles two formats:
    (A) Inline:     "Sheet No: B37.2A"
    (B) Sequential: All labels first, then all values in the same order
                    (the Kinetics Großtanklager markdown export format)

    Returns dict with keys: sheet_no, revision_no, project_ref, issue_date.
    Also sets document_number (→ reference_no), notes, valid_from for the
    documents_projects commit path.
    """
    meta: dict[str, Any] = {}
    lines = text.splitlines()

    # --- Pass 1: sequential titelblock detection ---
    # Find a run of titelblock label lines, then collect the values that follow.
    label_seq: list[str] = []
    label_end_idx = -1
    i = 0
    while i < len(lines):
        stripped = lines[i].strip().lstrip("*").rstrip("*").strip().rstrip(":").strip().lower()
        if stripped in _LABEL_TO_KEY:
            if not label_seq:
                label_start = i
            label_seq.append(stripped)
            label_end_idx = i
        elif label_seq and stripped:
            # non-empty, non-label line right after label run → stop collecting labels
            break
        i += 1

    if label_seq and label_end_idx >= 0:
        # Collect value lines immediately following the label block
        val_lines: list[str] = []
        j = label_end_idx + 1
        while j < len(lines) and len(val_lines) < len(label_seq):
            v = lines[j].strip().lstrip("*").rstrip("*").strip()
            if v:
                val_lines.append(v)
            j += 1
        for lbl, val in zip(label_seq, val_lines):
            key = _LABEL_TO_KEY[lbl]
            if val and not meta.get(key):
                meta[key] = val

    # --- Pass 2: inline regex fallback for any missing fields ---
    if not meta.get("sheet_no"):
        m = _SHEET_NO_RE.search(text)
        if m:
            meta["sheet_no"] = m.group(1).strip()
    if not meta.get("revision_no"):
        m = _REVISION_NO_RE.search(text)
        if m:
            meta["revision_no"] = m.group(1).strip()
    if not meta.get("project_ref"):
        m = _PROJECT_REF_RE.search(text)
        if m:
            meta["project_ref"] = m.group(1).strip()
    if not meta.get("issue_date"):
        m = _ISSUE_DATE_RE.search(text)
        if m:
            meta["issue_date"] = m.group(1).strip()

    # --- Map to commit-path column names ---
    if meta.get("sheet_no"):
        meta["document_number"] = meta["sheet_no"]
    if meta.get("project_ref"):
        meta["notes"] = meta["project_ref"]
    if meta.get("issue_date"):
        meta["valid_from"] = meta["issue_date"]

    return meta


def evaluate(ctx: InputContext) -> Decision:
    decision = Decision(doc_type_code=ctx.doc_type_code or "other")
    filename = (ctx.attachment_filename or "").lower()
    text = f"{filename} {ctx.text_german or ctx.text_original or ''}".lower()

    order_attachment = any(k in text for k in ("anhang", "attachment", "beilage")) and any(
        k in text for k in ("bestellung", "purchase order", "order", "po")
    )
    contract_attachment = any(k in text for k in ("anhang", "attachment", "beilage", "nachtrag")) and any(
        k in text for k in ("vertrag", "contract")
    )
    construction_plan = _is_construction_plan(text, filename)

    if order_attachment:
        code = "order_attachment"
    elif contract_attachment:
        code = "contract_attachment"
    elif construction_plan:
        code = "construction_plan"
    else:
        code = ctx.doc_type_code or "other"

    decision.doc_type_code = code
    decision.add_node(
        name="additional_doc_type_detected",
        value=code in {"order_attachment", "contract_attachment", "construction_plan"},
        reason_code=f"additional_doc_{code}" if code != "other" else "additional_doc_none",
        confidence=0.7 if code != "other" else 0.0,
        detail=code,
    )
    if code != "other":
        decision.accepted_fields["document_type_code"] = code

    if code == "construction_plan":
        full_text = ctx.text_german or ctx.text_original or ""
        plan_meta = _extract_plan_meta(full_text)
        if plan_meta:
            decision.accepted_fields["document_meta_manual"] = plan_meta

    return decision


__all__ = ["evaluate", "_is_construction_plan", "_extract_plan_meta"]
