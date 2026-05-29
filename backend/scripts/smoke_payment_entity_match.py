#!/usr/bin/env python3
"""Smoke: payment entity matching pyramid (bank-first, purpose guarded)."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path
from uuid import UUID

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from sqlalchemy import func, or_, select

from app.core.db import SessionLocal
from app.models.banking_account import BankingAccount
from app.models.contractor import Contractor
from app.models.finanzen import PaymentsStageItem
from app.models.other_contact import OtherContact
from app.models.customer import Customer
from app.models.supplier import Supplier
from app.services.iban_utils import normalize_iban
from app.services.matchers.payment_bool import PaymentContext, evaluate_payment
from app.services.payment_posting_match import resolve_posting_account_suggestion
from app.services.payments_stage import reclassify_stage_item

HIH_IBAN = "DE75550104001035534849"
KAI_PRIVAT_IBAN = "DE75500240246381060801"


def _find_supplier_by_iban(db, iban: str) -> Supplier | None:
    bank = db.execute(
        select(BankingAccount).where(
            BankingAccount.deleted_at.is_(None),
            BankingAccount.iban.isnot(None),
        )
    ).scalars().all()
    norm = normalize_iban(iban)
    for row in bank:
        if normalize_iban(row.iban) == norm and str(row.owner_kind or "").lower() in {"lieferant", "supplier"}:
            return db.get(Supplier, row.owner_id)
    return None


def _find_contractor(db, needle: str) -> Contractor | None:
    needle_l = needle.lower()
    for row in db.execute(select(Contractor).where(Contractor.deleted_at.is_(None))).scalars().all():
        labels = [
            str(row.contractor_company or ""),
            str(row.contractor_name or ""),
            f"{row.contractor_first_name or ''} {row.contractor_name or ''}".strip(),
        ]
        if any(needle_l in label.lower() for label in labels if label):
            return row
    return None


def _find_kai_other_contact(db) -> OtherContact | None:
    for row in db.execute(select(OtherContact).where(OtherContact.deleted_at.is_(None))).scalars().all():
        label = str(row.contact_label or row.firma or row.email or "").lower()
        if "kai" in label and "bischoff" in label:
            return row
    return None


def _assert_case(name: str, decision, *, kind: str, entity_id: UUID | None, not_kind: str | None = None) -> None:
    actual_kind = str(decision.entity_kind or "")
    if actual_kind != kind:
        raise AssertionError(f"{name}: expected entity_kind={kind!r}, got {actual_kind!r}")
    if entity_id and decision.entity_id != entity_id:
        raise AssertionError(f"{name}: expected entity_id={entity_id}, got {decision.entity_id}")
    if not_kind and actual_kind == not_kind:
        raise AssertionError(f"{name}: must not match kind {not_kind!r}")
    print(f"OK  {name}: {actual_kind} score={decision.match_score} source={decision.match_source}")


def run_smoke(db) -> None:
    hih = _find_supplier_by_iban(db, HIH_IBAN)
    if hih is None:
        raise RuntimeError(f"HIH supplier for IBAN {HIH_IBAN} not found in banking_accounts")

    michal = _find_contractor(db, "Michal Bis")
    if michal is None:
        raise RuntimeError("Contractor Michal Bis not found")

    kai = _find_kai_other_contact(db)
    if kai is None:
        raise RuntimeError("other_contact Kai Bischoff not found")

    hih_decision = evaluate_payment(
        PaymentContext(
            counterparty_name="HIH SV HIH Deutschland Wohnen Invest",
            counterparty_iban=HIH_IBAN,
            direction="outbound",
            purpose="Kai Bischoff, WG 03",
        ),
        db,
    )
    _assert_case("HIH Miete", hih_decision, kind="lieferant", entity_id=hih.id, not_kind="subunternehmer")
    if hih_decision.entity_id == michal.id:
        raise AssertionError("HIH Miete: must not match Michal Bis")

    michal_decision = evaluate_payment(
        PaymentContext(
            counterparty_name="Michal Bis",
            counterparty_iban="PL87109019390000000133663374",
            direction="outbound",
            purpose="RG-NR 2/3/2026",
        ),
        db,
    )
    _assert_case("Michal Bis RG-NR", michal_decision, kind="subunternehmer", entity_id=michal.id)

    privatentnahme = evaluate_payment(
        PaymentContext(
            counterparty_name="Kai Bischoff",
            counterparty_iban=KAI_PRIVAT_IBAN,
            direction="outbound",
            purpose="Privatentnahme",
        ),
        db,
    )
    _assert_case("Privatentnahme", privatentnahme, kind="other_contact", entity_id=kai.id)

    kai_transfer = evaluate_payment(
        PaymentContext(
            counterparty_name="Kai Bischoff",
            direction="outbound",
            purpose="",
        ),
        db,
    )
    _assert_case("Kai outbound Umbuchung", kai_transfer, kind="other_contact", entity_id=kai.id, not_kind="mandant")

    privateinlage = evaluate_payment(
        PaymentContext(
            counterparty_name="Kai Bischoff",
            counterparty_iban=KAI_PRIVAT_IBAN,
            direction="inbound",
            purpose="Privateinlage",
        ),
        db,
    )
    _assert_case("Privateinlage", privateinlage, kind="other_contact", entity_id=kai.id)

    from app.finanzen.payments.house_accounts import resolve_own_house_bank

    dkb_house = resolve_own_house_bank(
        db,
        bb_payload={"csv_source_bank_profile": "dkb"},
    )
    if not dkb_house or not dkb_house.own_bank_account_id:
        raise AssertionError("DKB house bank resolution failed")
    print(f"OK  DKB Hauskonto: {dkb_house.bankname} mandant={dkb_house.mandant_id}")

    n26_house = resolve_own_house_bank(
        db,
        bb_payload={"csv_source_bank_profile": "n26"},
    )
    if not n26_house or not n26_house.own_bank_account_id:
        raise AssertionError("N26 house bank resolution failed")
    print(f"OK  N26 Hauskonto: {n26_house.bankname} mandant={n26_house.mandant_id}")

    dkb_eval = evaluate_payment(
        PaymentContext(
            counterparty_name="Michal Bis",
            counterparty_iban="PL87109019390000000133663374",
            direction="outbound",
            purpose="RG-NR 2/3/2026",
            bb_payload={"csv_source_bank_profile": "dkb"},
            queue_id=None,
        ),
        db,
    )
    if not dkb_eval.own_bank_account_id:
        raise AssertionError("evaluate_payment DKB profile: own_bank_account_id missing")
    print(f"OK  evaluate DKB profile own_bank={dkb_eval.own_bank_account_id}")

    mopla = db.execute(
        select(Supplier).where(
            Supplier.deleted_at.is_(None),
            Supplier.company.ilike("%MoPla%"),
        )
    ).scalar_one_or_none()
    if mopla is None:
        raise RuntimeError("Supplier MoPla Solutions GmbH not found")

    mopla_decision = evaluate_payment(
        PaymentContext(
            counterparty_name="MO.PLA U.A. D-TICKET",
            direction="outbound",
            purpose="",
            bb_payload={"csv_source_bank_profile": "n26"},
        ),
        db,
    )
    _assert_case("MoPla D-Ticket", mopla_decision, kind="lieferant", entity_id=mopla.id)

    mopla_posting = resolve_posting_account_suggestion(
        db,
        purpose="",
        counterparty_name="MO.PLA U.A. D-TICKET",
        direction="outbound",
        entity_kind=mopla_decision.entity_kind,
        entity_id=mopla_decision.entity_id,
        invoice_id=None,
        invoice_entity_conflict=False,
        manual_override=False,
        existing_account=None,
        bb_payload={"csv_source_bank_profile": "n26"},
    )
    if str(mopla_posting.get("bb_posting_account") or "") != "4673":
        raise AssertionError(
            f"MoPla D-Ticket posting: expected 4673, got {mopla_posting.get('bb_posting_account')!r}"
        )
    print(f"OK  MoPla D-Ticket posting: 4673 source={mopla_posting.get('bb_posting_account_source')}")

    mopla_bewegt_decision = evaluate_payment(
        PaymentContext(
            counterparty_name="MOPLA BEWEGT",
            direction="outbound",
            purpose="",
            bb_payload={"csv_source_bank_profile": "n26"},
        ),
        db,
    )
    _assert_case("MoPla BEWEGT", mopla_bewegt_decision, kind="lieferant", entity_id=mopla.id)

    mopla_bewegt_posting = resolve_posting_account_suggestion(
        db,
        purpose="",
        counterparty_name="MOPLA BEWEGT",
        direction="outbound",
        entity_kind=mopla_bewegt_decision.entity_kind,
        entity_id=mopla_bewegt_decision.entity_id,
        invoice_id=None,
        invoice_entity_conflict=False,
        manual_override=False,
        existing_account=None,
        bb_payload={"csv_source_bank_profile": "n26"},
    )
    if str(mopla_bewegt_posting.get("bb_posting_account") or "") != "4673":
        raise AssertionError(
            f"MoPla BEWEGT posting: expected 4673, got {mopla_bewegt_posting.get('bb_posting_account')!r}"
        )
    print(f"OK  MoPla BEWEGT posting: 4673 source={mopla_bewegt_posting.get('bb_posting_account_source')}")

    n26 = db.execute(
        select(Supplier).where(
            Supplier.deleted_at.is_(None),
            or_(
                func.lower(Supplier.company).contains("n26"),
                func.lower(Supplier.name).contains("n26"),
            ),
        )
    ).scalar_one_or_none()
    if n26 is not None:
        n26_decision = evaluate_payment(
            PaymentContext(
                counterparty_name="N26 Bank GmbH",
                direction="outbound",
                purpose="N26 Metal Mitgliedschaft",
                bb_payload={"csv_source_bank_profile": "n26"},
            ),
            db,
        )
        _assert_case("N26 Metal Mitgliedschaft", n26_decision, kind="lieferant", entity_id=n26.id, not_kind="mandant")
    else:
        print("SKIP N26 Metal (no N26 supplier in DB)")

    vhv = db.execute(
        select(Supplier).where(
            Supplier.deleted_at.is_(None),
            Supplier.company.ilike("%VHV%"),
        )
    ).scalar_one_or_none()
    if vhv is None:
        raise RuntimeError("Supplier VHV Allgemeine Versicherung AG not found")

    vhv_decision = evaluate_payment(
        PaymentContext(
            counterparty_name="VHV Allgemeine Versicherung AG",
            counterparty_iban="DE65250500000101411551",
            direction="outbound",
            purpose="H 025 832914 0000 AECF",
        ),
        db,
    )
    _assert_case("VHV Versicherung", vhv_decision, kind="lieferant", entity_id=vhv.id)

    vhv_posting = resolve_posting_account_suggestion(
        db,
        purpose="H 025 832914 0000 AECF",
        counterparty_name="VHV Allgemeine Versicherung AG",
        counterparty_iban="DE65250500000101411551",
        direction="outbound",
        entity_kind=vhv_decision.entity_kind,
        entity_id=vhv_decision.entity_id,
        invoice_id=None,
        invoice_entity_conflict=False,
        manual_override=False,
        existing_account=None,
        bb_payload={},
    )
    if str(vhv_posting.get("bb_posting_account") or "") != "4360":
        raise AssertionError(
            f"VHV Versicherung posting: expected 4360, got {vhv_posting.get('bb_posting_account')!r}"
        )
    print(f"OK  VHV Versicherung posting: 4360 source={vhv_posting.get('bb_posting_account_source')}")

    exentec = db.execute(
        select(Customer).where(
            Customer.deleted_at.is_(None),
            Customer.company_name.ilike("%Exentec%"),
        )
    ).scalar_one_or_none()
    if exentec is None:
        raise RuntimeError("Customer Exentec Germany GmbH not found")

    exentec_long = (
        "Exentec Germany GmbH                                                  "
        "Ammerthalstrase 22, 85551 Kirchheim bei Munchen"
    )
    exentec_decision = evaluate_payment(
        PaymentContext(
            counterparty_name=exentec_long,
            direction="inbound",
            purpose="110-02-26",
        ),
        db,
    )
    _assert_case("Exentec Kundeneingang", exentec_decision, kind="kunde", entity_id=exentec.id)

    exentec_posting = resolve_posting_account_suggestion(
        db,
        purpose="110-02-26",
        counterparty_name=exentec_long,
        direction="inbound",
        entity_kind=exentec_decision.entity_kind,
        entity_id=exentec_decision.entity_id,
        invoice_id=exentec_decision.invoice_id,
        invoice_entity_conflict=exentec_decision.invoice_entity_conflict,
        manual_override=False,
        existing_account=None,
    )
    if str(exentec_posting.get("bb_posting_account") or "") != "8337":
        raise AssertionError(
            f"Exentec posting: expected 8337, got {exentec_posting.get('bb_posting_account')!r}"
        )
    print(f"OK  Exentec Kundeneingang posting: 8337 source={exentec_posting.get('bb_posting_account_source')}")

    _assert_iban_beats_invoice_hint()
    _assert_unified_bank_flow(db, hih, kai)
    _assert_sub_iban_invoice_guard(db)


def _assert_sub_iban_invoice_guard(db) -> None:
    """Sub pattern: IBAN 100% + RG-NR must not attach wrong subcontractor invoice."""
    from app.services.matchers.payment_bool import _match_invoice_by_purpose
    from app.models.banking_account import BankingAccount

    nyk_iban = "PL05109019390000000130404098"
    bank = db.execute(
        select(BankingAccount).where(
            BankingAccount.deleted_at.is_(None),
            BankingAccount.iban.ilike(f"%{nyk_iban[-8:]}%"),
        )
    ).scalar_one_or_none()
    if bank is None:
        print("SKIP sub IBAN guard: Nyk bank not in DB")
    else:
        wrong = _match_invoice_by_purpose(
            db,
            "RG-NR 15/2025",
            counterparty_iban=nyk_iban,
            entity_kind="subunternehmer",
            entity_id=bank.owner_id,
        )
        if wrong:
            labels = [c.get("label") for c in wrong]
            raise AssertionError(f"Nyk IBAN + 15/2025 must not hint Walewski/other, got {labels}")

        decision = evaluate_payment(
            PaymentContext(
                counterparty_name="Damian Nyk",
                counterparty_iban=nyk_iban,
                direction="outbound",
                purpose="RG-NR 15/2025",
            ),
            db,
        )
        inv = (decision.abgleich or {}).get("invoice_candidates") or []
        if inv:
            raise AssertionError(f"evaluate_payment must drop unconfirmed invoice hints, got {inv[:2]}")
        if not decision.commit_eligible:
            raise AssertionError("Nyk IBAN outbound must be commit_eligible")
        if decision.invoice_entity_conflict:
            raise AssertionError("Nyk must not have invoice_entity_conflict")
        print("OK  Sub IBAN guard: Nyk/15/2025 no wrong invoice hint, commit eligible")

        confirmed = _match_invoice_by_purpose(
            db,
            "RG-NR 02/2026",
            counterparty_iban=nyk_iban,
            entity_kind="subunternehmer",
            entity_id=bank.owner_id,
        )
        if not confirmed:
            print("SKIP sub IBAN positive: no Nyk 02/2026 invoice with IBAN in text")
        else:
            if str(confirmed[0].get("id")) != str(bank.owner_id):
                raise AssertionError("confirmed invoice must belong to IBAN owner")
            print(f"OK  Sub IBAN positive: 02/2026 links to {confirmed[0].get('label')}")

    paralusz_iban = "PL84102021370000940204194130"
    par_bank = db.execute(
        select(BankingAccount).where(
            BankingAccount.deleted_at.is_(None),
            BankingAccount.iban.ilike(f"%{paralusz_iban[-8:]}%"),
        )
    ).scalar_one_or_none()
    if par_bank is None:
        print("SKIP sub IBAN guard: Paralusz bank not in DB")
    else:
        par_wrong = _match_invoice_by_purpose(
            db,
            "RG-NR 15/2025",
            counterparty_iban=paralusz_iban,
            entity_kind="subunternehmer",
            entity_id=par_bank.owner_id,
        )
        if par_wrong:
            labels = [c.get("label") for c in par_wrong]
            raise AssertionError(f"Paralusz IBAN + 15/2025 must not hint wrong entity, got {labels}")
        par_decision = evaluate_payment(
            PaymentContext(
                counterparty_name="Bartosz Paralusz",
                counterparty_iban=paralusz_iban,
                direction="outbound",
                purpose="RG-NR 15/2025",
            ),
            db,
        )
        if par_decision.invoice_entity_conflict:
            raise AssertionError("Paralusz must not have invoice_entity_conflict")
        if not par_decision.commit_eligible:
            raise AssertionError("Paralusz IBAN outbound must be commit_eligible")
        print("OK  Sub IBAN guard: Paralusz/15/2025 no wrong invoice hint, commit eligible")


def _assert_iban_beats_invoice_hint() -> None:
    """RG-NR hints must never block IBAN-linked entity commit."""
    from uuid import uuid4

    from app.services.matchers.payment_bool import (
        PaymentDecision,
        _finalize_payment_decision_gates,
        validate_payment_decision,
    )

    decision = PaymentDecision()
    entity_id = uuid4()
    other_id = uuid4()
    decision.entity_kind = "subunternehmer"
    decision.entity_id = entity_id
    decision.match_source = "counterparty_iban"
    decision.match_score = 1.0
    decision.matching_status = "matched"
    abgleich = {
        "invoice_candidates": [
            {
                "kind": "subunternehmer",
                "id": str(other_id),
                "score": 0.92,
                "source": "invoice_reference",
                "invoice_id": str(uuid4()),
                "invoice_nr": "9/2025",
                "reference": "9/2025",
            }
        ]
    }
    validate_payment_decision(decision, abgleich, manual_override=False)
    _finalize_payment_decision_gates(decision)
    if decision.invoice_entity_conflict:
        raise AssertionError("invoice_entity_conflict must stay false for IBAN entity")
    if not decision.commit_eligible:
        raise AssertionError("commit must stay eligible — invoice hint is non-blocking")
    if decision.field_signals.get("invoice") == "conflict":
        raise AssertionError("invoice signal must be hint, not conflict")
    print("OK  IBAN entity + RG-NR invoice hint: no conflict, commit eligible")


def _assert_unified_bank_flow(db, hih: Supplier, kai: OtherContact) -> None:
    from unittest.mock import patch

    from app.services.banking_account_service import BankingAccountIncompleteError, create_banking_account_enriched
    from app.services.payment_bank_state import resolve_payment_bank_state

    with patch(
        "app.services.banking_account_service.merge_bank_prefill",
        return_value={"bankname": "", "bic": "", "account_holder_name_hint": "EOS KSI Test"},
    ):
        try:
            create_banking_account_enriched(
                db,
                owner_kind="lieferant",
                owner_id=hih.id,
                iban="DE46672922000595000007",
                account_holder_name="EOS KSI Test",
                allow_incomplete=False,
            )
            raise AssertionError("enriched create must block incomplete IBAN without allow_incomplete")
        except BankingAccountIncompleteError:
            print("OK  enriched create blocks auto-save without bankname/bic")

    foreign_state = resolve_payment_bank_state(
        db,
        counterparty_iban="DE46672922000595000007",
        account_holder_name="EOS KSI",
        entity_kind="other_contact",
        entity_id=kai.id,
    )
    if foreign_state.status not in {"missing", "recorded_foreign", "incomplete"}:
        raise AssertionError(f"EOS IBAN on Kai entity must not link as privat: status={foreign_state.status}")
    if foreign_state.display and foreign_state.display.get("is_inhaber_private"):
        raise AssertionError("EOS IBAN must not be labelled inhaber private")
    print(f"OK  foreign IBAN state: {foreign_state.status} (no false Privatkonto link)")


def reclassify_hih_rows(db) -> int:
    norm = normalize_iban(HIH_IBAN)
    rows = db.execute(
        select(PaymentsStageItem).where(
            PaymentsStageItem.deleted_at.is_(None),
            or_(
                PaymentsStageItem.counterparty_iban.ilike(f"%{norm[-8:]}%"),
                PaymentsStageItem.counterparty_name.ilike("%HIH%"),
            ),
        )
    ).scalars().all()
    updated = 0
    for item in rows:
        if normalize_iban(item.counterparty_iban) != norm:
            continue
        before_kind = str(item.entity_kind or "")
        reclassify_stage_item(db, item=item)
        after_kind = str(item.entity_kind or "")
        if before_kind != after_kind or after_kind == "lieferant":
            updated += 1
            print(f"Reclassified {item.id}: {before_kind} -> {after_kind}")
    db.commit()
    return updated


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--reclassify-hih", action="store_true", help="Reclassify stage rows with HIH IBAN")
    args = parser.parse_args()

    db = SessionLocal()
    try:
        run_smoke(db)
        if args.reclassify_hih:
            count = reclassify_hih_rows(db)
            print(f"Reclassified {count} HIH stage row(s)")
        else:
            db.rollback()
        print("smoke_payment_entity_match: all checks passed")
        return 0
    except Exception as exc:
        db.rollback()
        print(f"smoke_payment_entity_match FAILED: {exc}", file=sys.stderr)
        return 1
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())
