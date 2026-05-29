"""Match payments_csv_reference rows against payments_to_classify + enrichment."""
from __future__ import annotations

import re
from datetime import UTC, datetime
from decimal import Decimal
from uuid import UUID

from sqlalchemy.orm import Session

from app.finanzen.payments.csv_profiles import normalize_iban, normalize_name
from app.models.finanzen import AccountPayment, PaymentToClassify, PaymentsCsvReference

MATCH_AUTO_ENRICH_THRESHOLD = Decimal("0.95")
AMOUNT_TOLERANCE = Decimal("0.01")
DATE_TOLERANCE_DAYS = 2
NAME_MATCH_MIN = 0.30


def name_similarity(a: str | None, b: str | None) -> float:
    ta = set(re.findall(r"[a-z0-9]{3,}", normalize_name(a)))
    tb = set(re.findall(r"[a-z0-9]{3,}", normalize_name(b)))
    if not ta or not tb:
        return 0.0
    inter = len(ta & tb)
    union = len(ta | tb)
    return inter / union if union else 0.0


def _amounts_match(a: Decimal | None, b: Decimal | None) -> bool:
    if a is None or b is None:
        return False
    return abs(abs(a) - abs(b)) <= AMOUNT_TOLERANCE


def _dates_compatible(ref: PaymentsCsvReference, queue: PaymentToClassify) -> bool:
    ref_dates = [d for d in (ref.booking_date, ref.value_date) if d]
    queue_dates = [d for d in (queue.booking_date, queue.value_date) if d]
    if not ref_dates or not queue_dates:
        return False
    for rd in ref_dates:
        for qd in queue_dates:
            if rd == qd:
                return True
            if abs((rd - qd).days) <= DATE_TOLERANCE_DAYS:
                return True
    return False


def _score_csv_bb_pair(ref: PaymentsCsvReference, queue: PaymentToClassify) -> tuple[float, str, str]:
    """Cross-field score for CSV reference vs BB queue row."""
    notes: list[str] = []
    score = 0.0
    cust_ref = str(ref.customer_reference or "").strip()
    if cust_ref and cust_ref == str(queue.bb_external_id or "").strip():
        return 1.0, "customer_reference", f"Kundenreferenz={cust_ref}"

    if not _dates_compatible(ref, queue):
        return 0.0, "date_mismatch", "Datum passt nicht"
    score += 0.30
    notes.append("date")

    if not _amounts_match(ref.amount, queue.amount):
        return 0.0, "amount_mismatch", "Betrag passt nicht"
    score += 0.30
    notes.append("amount")

    name_sim = name_similarity(ref.counterparty_name, queue.counterparty_name)
    if name_sim >= NAME_MATCH_MIN:
        score += min(0.25, 0.15 + name_sim * 0.15)
        notes.append(f"name_sim={name_sim:.2f}")
    elif ref.counterparty_name and queue.counterparty_name:
        purpose_sim = name_similarity(ref.counterparty_name, queue.purpose)
        if purpose_sim >= NAME_MATCH_MIN:
            score += min(0.20, 0.10 + purpose_sim * 0.12)
            notes.append(f"purpose_name_sim={purpose_sim:.2f}")
    elif ref.counterparty_name or queue.counterparty_name:
        score += 0.05
        notes.append("name_partial")

    ref_iban = normalize_iban(ref.counterparty_iban)
    queue_iban = normalize_iban(queue.counterparty_iban)
    if ref_iban and queue_iban and ref_iban == queue_iban:
        score += 0.20
        notes.append("iban")

    if ref.purpose and queue.purpose:
        psim = name_similarity(ref.purpose[:120], queue.purpose[:120])
        if psim >= 0.25:
            score += min(0.10, psim * 0.10)
            notes.append(f"purpose_sim={psim:.2f}")

    method = "composite_crossfield"
    if ref_iban and queue_iban and ref_iban == queue_iban:
        method = "iban_amount_date"
    elif name_sim >= NAME_MATCH_MIN:
        method = "amount_date_name"
    elif score >= 0.60:
        method = "amount_date_only"

    return min(1.0, score), method, ";".join(notes)


def find_queue_match(
    db: Session,
    ref: PaymentsCsvReference,
    *,
    exclude_ids: set[UUID] | None = None,
) -> tuple[PaymentToClassify | None, str | None, Decimal | None, str | None]:
    """Return (queue_row, method, confidence, notes)."""
    exclude_ids = exclude_ids or set()
    candidates = db.query(PaymentToClassify).all()
    scored: list[tuple[PaymentToClassify, float, str, str]] = []
    for cand in candidates:
        if cand.id in exclude_ids:
            continue
        score, method, notes = _score_csv_bb_pair(ref, cand)
        if score <= 0:
            continue
        scored.append((cand, score, method, notes))
    scored.sort(key=lambda x: x[1], reverse=True)
    if not scored:
        return None, None, None, None
    best_row, best_score, best_method, best_notes = scored[0]
    if len(scored) > 1 and scored[0][1] - scored[1][1] < 0.08 and scored[0][1] < 0.95:
        return None, None, Decimal("0.750"), f"Mehrdeutig ({len(scored)} Kandidaten, top={best_score:.2f})"
    conf = Decimal(str(min(0.999, best_score))).quantize(Decimal("0.001"))
    return best_row, best_method, conf, best_notes


def rematch_unmatched_csv_references(db: Session) -> dict[str, int]:
    """Re-run cross-field matching for unmatched/conflict CSV rows."""
    refs = (
        db.query(PaymentsCsvReference)
        .filter(PaymentsCsvReference.match_status.in_(["unmatched", "conflict"]))
        .all()
    )
    matched_queue_ids = {
        row[0]
        for row in db.query(PaymentsCsvReference.matched_queue_id)
        .filter(
            PaymentsCsvReference.match_status == "matched",
            PaymentsCsvReference.matched_queue_id.is_not(None),
        )
        .all()
        if row[0]
    }
    stats = {"processed": 0, "newly_matched": 0, "enriched": 0, "still_unmatched": 0}
    for ref in refs:
        stats["processed"] += 1
        queue, method, confidence, notes = find_queue_match(db, ref, exclude_ids=matched_queue_ids)
        apply_match_result(ref, queue, method, confidence, notes)
        if ref.match_status == "matched" and queue:
            stats["newly_matched"] += 1
            if confidence and confidence >= MATCH_AUTO_ENRICH_THRESHOLD:
                ok, _note = enrich_queue_from_reference(db, ref, queue)
                if ok:
                    stats["enriched"] += 1
            matched_queue_ids.add(queue.id)
        elif ref.match_status == "unmatched":
            stats["still_unmatched"] += 1
    return stats


def apply_match_result(
    ref: PaymentsCsvReference,
    queue: PaymentToClassify | None,
    method: str | None,
    confidence: Decimal | None,
    notes: str | None,
) -> None:
    if queue is None or confidence is None:
        ref.match_status = "unmatched"
        ref.match_method = method
        ref.match_confidence = confidence
        ref.match_notes = notes
        ref.matched_queue_id = None
        return

    if "Mehrdeutig" in (notes or ""):
        ref.match_status = "conflict"
    elif confidence >= Decimal("0.70"):
        ref.match_status = "matched"
    else:
        ref.match_status = "unmatched"

    ref.match_method = method
    ref.match_confidence = confidence
    ref.match_notes = notes
    ref.matched_queue_id = queue.id


def enrich_queue_from_reference(
    db: Session,
    ref: PaymentsCsvReference,
    queue: PaymentToClassify,
) -> tuple[bool, str]:
    """Enrich queue row from CSV reference. Returns (success, note)."""
    conflicts: list[str] = []
    updated = False

    csv_iban = normalize_iban(ref.counterparty_iban)
    queue_iban = normalize_iban(queue.counterparty_iban)
    if csv_iban:
        if queue_iban and queue_iban != csv_iban:
            conflicts.append(f"IBAN-Konflikt queue={queue_iban} csv={csv_iban}")
        elif not queue_iban:
            queue.counterparty_iban = csv_iban
            updated = True

    if ref.counterparty_bic and not queue.counterparty_bic:
        queue.counterparty_bic = ref.counterparty_bic
        updated = True

    if ref.purpose and not str(queue.purpose or "").strip():
        queue.purpose = ref.purpose
        updated = True

    if ref.counterparty_name:
        qname = str(queue.counterparty_name or "").strip()
        cname = str(ref.counterparty_name).strip()
        if not qname or (len(cname) > len(qname) + 5):
            queue.counterparty_name = cname
            updated = True

    if ref.direction and not queue.direction:
        queue.direction = ref.direction
        updated = True

    payload = dict(queue.raw_payload or {})
    if ref.own_iban:
        payload["csv_own_iban"] = normalize_iban(ref.own_iban)
        updated = True
    if ref.source_bank_profile:
        payload["csv_source_bank_profile"] = ref.source_bank_profile
        updated = True
    if ref.own_account_label:
        payload["csv_own_account_label"] = ref.own_account_label
        updated = True

    if conflicts:
        ref.match_status = "conflict"
        ref.match_notes = "; ".join(conflicts)
        return False, ref.match_notes

    payload["csv_enrichment"] = {
        "reference_id": str(ref.id),
        "source_filename": ref.source_filename,
        "enriched_at": datetime.now(UTC).isoformat(),
        "match_method": ref.match_method,
        "match_confidence": float(ref.match_confidence) if ref.match_confidence is not None else None,
        "fields_updated": updated,
    }
    queue.raw_payload = payload
    ref.enriched_at = datetime.now(UTC)
    return True, "enriched" if updated else "already_complete"


def queue_iban_stats(db: Session) -> dict[str, int]:
    rows = db.query(PaymentToClassify).all()
    total = len(rows)
    with_iban = sum(1 for r in rows if normalize_iban(r.counterparty_iban))
    return {"total": total, "with_iban": with_iban, "without_iban": total - with_iban}


def csv_reference_to_summary(ref: PaymentsCsvReference) -> dict:
    return {
        "id": str(ref.id),
        "source_filename": ref.source_filename,
        "source_bank_profile": ref.source_bank_profile,
        "booking_date": ref.booking_date.isoformat() if ref.booking_date else None,
        "amount": float(ref.amount) if ref.amount is not None else None,
        "counterparty_name": ref.counterparty_name,
        "counterparty_iban": ref.counterparty_iban,
        "counterparty_bic": ref.counterparty_bic,
        "account_holder_name": ref.account_holder_name,
        "own_account_label": ref.own_account_label,
        "match_status": ref.match_status,
        "match_method": ref.match_method,
        "match_confidence": float(ref.match_confidence) if ref.match_confidence is not None else None,
        "match_notes": ref.match_notes,
        "transaction_type": ref.transaction_type,
        "enriched_at": ref.enriched_at.isoformat() if ref.enriched_at else None,
        "matched_queue_id": str(ref.matched_queue_id) if ref.matched_queue_id else None,
        "matched_account_payment_id": str(ref.matched_account_payment_id) if ref.matched_account_payment_id else None,
    }


PAYMENT_CSV_FALLBACK_THRESHOLD = 0.85


def _dates_compatible_payment(ref: PaymentsCsvReference, row) -> bool:
    ref_dates = [d for d in (ref.booking_date, ref.value_date) if d]
    row_dates = [d for d in (getattr(row, "booking_date", None), getattr(row, "value_date", None)) if d]
    if not ref_dates or not row_dates:
        return False
    for rd in ref_dates:
        for qd in row_dates:
            if rd == qd:
                return True
            if abs((rd - qd).days) <= DATE_TOLERANCE_DAYS:
                return True
    return False


def _score_csv_payment_pair(ref: PaymentsCsvReference, row) -> tuple[float, str, str]:
    """Cross-field score for CSV reference vs stage/committed payment row."""
    notes: list[str] = []
    score = 0.0
    cust_ref = str(ref.customer_reference or "").strip()
    bb_external_id = str(getattr(row, "bb_external_id", None) or "").strip()
    if cust_ref and bb_external_id and cust_ref == bb_external_id:
        return 1.0, "customer_reference", f"Kundenreferenz={cust_ref}"

    if not _dates_compatible_payment(ref, row):
        return 0.0, "date_mismatch", "Datum passt nicht"
    score += 0.30
    notes.append("date")

    row_amount = getattr(row, "amount", None)
    if not _amounts_match(ref.amount, row_amount):
        return 0.0, "amount_mismatch", "Betrag passt nicht"
    score += 0.30
    notes.append("amount")

    counterparty_name = getattr(row, "counterparty_name", None)
    purpose = getattr(row, "purpose", None)
    name_sim = name_similarity(ref.counterparty_name, counterparty_name)
    if name_sim >= NAME_MATCH_MIN:
        score += min(0.25, 0.15 + name_sim * 0.15)
        notes.append(f"name_sim={name_sim:.2f}")
    elif ref.counterparty_name and counterparty_name:
        purpose_sim = name_similarity(ref.counterparty_name, purpose)
        if purpose_sim >= NAME_MATCH_MIN:
            score += min(0.20, 0.10 + purpose_sim * 0.12)
            notes.append(f"purpose_name_sim={purpose_sim:.2f}")
    elif ref.counterparty_name or counterparty_name:
        score += 0.05
        notes.append("name_partial")

    ref_iban = normalize_iban(ref.counterparty_iban)
    row_iban = normalize_iban(getattr(row, "counterparty_iban", None))
    if ref_iban and row_iban and ref_iban == row_iban:
        score += 0.20
        notes.append("iban")

    if ref.purpose and purpose:
        psim = name_similarity(ref.purpose[:120], str(purpose)[:120])
        if psim >= 0.25:
            score += min(0.10, psim * 0.10)
            notes.append(f"purpose_sim={psim:.2f}")

    method = "composite_crossfield"
    if ref_iban and row_iban and ref_iban == row_iban:
        method = "iban_amount_date"
    elif name_sim >= NAME_MATCH_MIN:
        method = "amount_date_name"
    elif score >= 0.60:
        method = "amount_date_only"

    return min(1.0, score), method, ";".join(notes)


def enrich_bb_payload_from_csv_ref(
    bb_payload: dict | None,
    ref: PaymentsCsvReference,
    *,
    link_source: str,
) -> dict:
    """Merge CSV profile metadata into payment bb_payload."""
    payload = dict(bb_payload or {})
    if ref.source_bank_profile:
        payload["csv_source_bank_profile"] = ref.source_bank_profile
    if ref.own_iban:
        payload["csv_own_iban"] = normalize_iban(ref.own_iban)
    if ref.own_account_label:
        payload["csv_own_account_label"] = ref.own_account_label
    if ref.transaction_type:
        payload["csv_transaction_type"] = ref.transaction_type
    payload["csv_enrichment"] = {
        "reference_id": str(ref.id),
        "source_filename": ref.source_filename,
        "source_bank_profile": ref.source_bank_profile,
        "link_source": link_source,
        "enriched_at": datetime.now(UTC).isoformat(),
        "match_method": ref.match_method,
        "match_confidence": float(ref.match_confidence) if ref.match_confidence is not None else None,
    }
    return payload


def find_csv_ref_for_payment_row(
    db: Session,
    row,
    *,
    fallback_threshold: float = PAYMENT_CSV_FALLBACK_THRESHOLD,
) -> tuple[PaymentsCsvReference | None, str | None]:
    """Resolve CSV reference for a stage or committed payment row."""
    queue_id = getattr(row, "queue_id", None)
    if queue_id is None:
        stage_item_id = getattr(row, "stage_item_id", None)
        if stage_item_id:
            from app.models.finanzen import PaymentsStageItem

            stage = db.get(PaymentsStageItem, stage_item_id)
            if stage:
                queue_id = stage.queue_id
    bb_payload = getattr(row, "bb_payload", None) or {}
    payment_id = getattr(row, "id", None)

    if queue_id:
        ref = (
            db.query(PaymentsCsvReference)
            .filter(PaymentsCsvReference.matched_queue_id == queue_id)
            .order_by(PaymentsCsvReference.match_confidence.desc().nullslast())
            .first()
        )
        if ref:
            return ref, "matched_queue_id"

    enrichment = bb_payload.get("csv_enrichment") or {}
    ref_id = enrichment.get("reference_id")
    if ref_id:
        try:
            ref = db.get(PaymentsCsvReference, UUID(str(ref_id)))
            if ref:
                return ref, "bb_payload_csv_enrichment"
        except (ValueError, TypeError):
            pass

    csv_refs = bb_payload.get("csv_references") or []
    if isinstance(csv_refs, list) and csv_refs:
        first = csv_refs[0]
        if isinstance(first, dict) and first.get("id"):
            try:
                ref = db.get(PaymentsCsvReference, UUID(str(first["id"])))
                if ref:
                    return ref, "bb_payload_csv_references"
            except (ValueError, TypeError):
                pass

    if payment_id:
        ref = (
            db.query(PaymentsCsvReference)
            .filter(PaymentsCsvReference.matched_account_payment_id == payment_id)
            .order_by(PaymentsCsvReference.match_confidence.desc().nullslast())
            .first()
        )
        if ref:
            return ref, "matched_account_payment_id"

    if getattr(row, "amount", None) is None:
        return None, None

    scored: list[tuple[PaymentsCsvReference, float, str, str]] = []
    for ref in db.query(PaymentsCsvReference).all():
        if ref.matched_account_payment_id and payment_id and ref.matched_account_payment_id != payment_id:
            continue
        if ref.matched_queue_id and queue_id and ref.matched_queue_id != queue_id:
            continue
        score, method, notes = _score_csv_payment_pair(ref, row)
        if score >= fallback_threshold:
            scored.append((ref, score, method, notes))

    if not scored:
        return None, None

    scored.sort(key=lambda item: item[1], reverse=True)
    best_ref, best_score, _, _ = scored[0]
    if len(scored) > 1 and scored[0][1] - scored[1][1] < 0.08:
        return None, None
    return best_ref, f"fallback_match:{best_score:.2f}"


def get_linked_csv_reference(
    db: Session,
    *,
    queue_id: UUID | None,
    bb_payload: dict | None = None,
) -> PaymentsCsvReference | None:
    if queue_id:
        ref = (
            db.query(PaymentsCsvReference)
            .filter(PaymentsCsvReference.matched_queue_id == queue_id)
            .order_by(PaymentsCsvReference.match_confidence.desc().nullslast())
            .first()
        )
        if ref:
            return ref
    enrichment = (bb_payload or {}).get("csv_enrichment") or {}
    ref_id = enrichment.get("reference_id")
    if ref_id:
        try:
            return db.get(PaymentsCsvReference, UUID(str(ref_id)))
        except (ValueError, TypeError):
            return None
    csv_refs = (bb_payload or {}).get("csv_references") or []
    if isinstance(csv_refs, list) and csv_refs:
        first = csv_refs[0]
        if isinstance(first, dict) and first.get("id"):
            try:
                return db.get(PaymentsCsvReference, UUID(str(first["id"])))
            except (ValueError, TypeError):
                return None
    return None


def try_auto_enrich_queue_from_csv(db: Session, queue: PaymentToClassify) -> PaymentsCsvReference | None:
    """Auto-link CSV reference to queue when confidence is high enough."""
    candidates = find_csv_candidates_for_queue(db, queue, limit=3)
    if not candidates:
        return None
    top = candidates[0]
    confidence = float(top.get("candidate_confidence") or 0)
    if confidence < float(MATCH_AUTO_ENRICH_THRESHOLD):
        return None
    if len(candidates) > 1:
        second = float(candidates[1].get("candidate_confidence") or 0)
        if confidence - second < 0.08:
            return None
    try:
        ref = db.get(PaymentsCsvReference, UUID(str(top["id"])))
    except (ValueError, TypeError):
        return None
    if ref is None:
        return None
    if ref.matched_queue_id and ref.matched_queue_id != queue.id:
        return None
    apply_match_result(
        ref,
        queue,
        str(top.get("candidate_method") or "auto_reverse_lookup"),
        Decimal(str(min(0.999, confidence))).quantize(Decimal("0.001")),
        str(top.get("candidate_notes") or "auto_reverse_lookup"),
    )
    enrich_queue_from_reference(db, ref, queue)
    return ref


def find_csv_candidates_for_queue(
    db: Session,
    queue: PaymentToClassify,
    *,
    limit: int = 5,
) -> list[dict]:
    """Reverse lookup: CSV rows that could match this BB queue row."""
    if queue.amount is None:
        return []

    refs = db.query(PaymentsCsvReference).all()
    scored: list[tuple[PaymentsCsvReference, float, str, str]] = []
    for ref in refs:
        if ref.matched_queue_id and ref.matched_queue_id != queue.id:
            continue
        score, method, notes = _score_csv_bb_pair(ref, queue)
        if score <= 0:
            continue
        scored.append((ref, score, method, notes))

    scored.sort(key=lambda x: x[1], reverse=True)
    out: list[dict] = []
    for ref, score, method, notes in scored[: max(1, min(limit, 20))]:
        summary = csv_reference_to_summary(ref)
        summary["candidate_confidence"] = float(score)
        summary["candidate_method"] = method
        summary["candidate_notes"] = notes
        out.append(summary)
    return out


def manual_link_csv_to_queue(db: Session, *, reference_id: UUID, queue_id: UUID) -> PaymentsCsvReference:
    ref = db.get(PaymentsCsvReference, reference_id)
    queue = db.get(PaymentToClassify, queue_id)
    if ref is None or queue is None:
        raise LookupError("not_found")
    if ref.matched_queue_id and ref.matched_queue_id != queue_id:
        raise LookupError("csv_already_linked")
    apply_match_result(ref, queue, "manual", Decimal("1.000"), "Manuell verknüpft")
    enrich_queue_from_reference(db, ref, queue)
    return ref


def csv_cross_reference_stats(db: Session) -> dict[str, int]:
    csv_total = db.query(PaymentsCsvReference).count()
    csv_matched = db.query(PaymentsCsvReference).filter(PaymentsCsvReference.match_status == "matched").count()
    csv_unmatched = db.query(PaymentsCsvReference).filter(PaymentsCsvReference.match_status == "unmatched").count()
    csv_conflict = db.query(PaymentsCsvReference).filter(PaymentsCsvReference.match_status == "conflict").count()
    bb_total = db.query(PaymentToClassify).count()
    bb_with_csv = (
        db.query(PaymentToClassify)
        .filter(
            PaymentToClassify.id.in_(
                db.query(PaymentsCsvReference.matched_queue_id).filter(
                    PaymentsCsvReference.match_status == "matched",
                    PaymentsCsvReference.matched_queue_id.is_not(None),
                )
            )
        )
        .count()
    )
    return {
        "csv_total": csv_total,
        "csv_matched_bb": csv_matched,
        "csv_unmatched": csv_unmatched,
        "csv_conflict": csv_conflict,
        "bb_total": bb_total,
        "bb_with_csv_match": bb_with_csv,
        "bb_without_csv_match": max(0, bb_total - bb_with_csv),
    }


def finalize_csv_references_on_commit(
    db: Session,
    *,
    queue_id: UUID | None,
    account_payment_id: UUID,
    bb_payload: dict | None,
) -> dict | None:
    """Persist CSV↔BB↔account_payments cross-reference at commit (SoT)."""
    if not queue_id:
        return bb_payload
    refs = db.query(PaymentsCsvReference).filter(PaymentsCsvReference.matched_queue_id == queue_id).all()
    if not refs:
        return bb_payload
    csv_payload = [csv_reference_to_summary(ref) for ref in refs]
    now = datetime.now(UTC)
    for ref in refs:
        ref.matched_account_payment_id = account_payment_id
        ref.match_status = "committed"
        if ref.enriched_at is None:
            ref.enriched_at = now
    payload = dict(bb_payload or {})
    payload["csv_references"] = csv_payload
    payment = db.get(AccountPayment, account_payment_id)
    if payment:
        payment.bb_payload = payload
    return payload
