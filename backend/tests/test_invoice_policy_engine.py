from app.schemas.invoice_policy import InvoiceInputContext, InvoiceProposalSet
from app.services.invoice_policy_engine import evaluate_policy


def test_policy_rejects_payment_noise_company() -> None:
    contract = evaluate_policy(
        context=InvoiceInputContext(text_original="Zahlungsart: Ueberweisung", text_german="Zahlungsart: Ueberweisung"),
        proposals=InvoiceProposalSet(
            deterministic={
                "sender_company": "Zahlungsart Ueberweisung",
                "recipient_company": "Santander Bank",
                "value_gross_euro": "100.00",
                "invoice_nr": "FV/2026/0001",
            }
        ),
    )
    assert contract.final_fields.get("sender_company") in (None, "")
    assert contract.final_fields.get("recipient_company") in (None, "")
    assert "sender_company_implausible" in contract.validation_flags


def test_policy_rejects_recipient_label_garbage() -> None:
    contract = evaluate_policy(
        context=InvoiceInputContext(text_original="Nabywca: IASP", text_german="Käufer: IASP"),
        proposals=InvoiceProposalSet(
            deterministic={
                "recipient_company": "/ Käufer/-in",
                "sender_company": "Sultanowski",
                "value_gross_euro": "100.00",
                "invoice_nr": "FV/1",
            }
        ),
    )
    assert contract.final_fields.get("recipient_company") in (None, "")
    assert "recipient_company_implausible" in contract.validation_flags


def test_policy_forces_reverse_charge_values() -> None:
    contract = evaluate_policy(
        context=InvoiceInputContext(text_original="§13b UStG", text_german="Reverse Charge"),
        proposals=InvoiceProposalSet(
            deterministic={
                "value_gross_euro": "1200.00",
                "value_vat_euro": "228.00",
                "invoice_nr": "INV-42",
                "sender_company": "Firma Test",
                "recipient_company": "ASKB",
            }
        ),
    )
    assert contract.final_fields.get("tax_exchange") is True
    assert str(contract.final_fields.get("value_vat_euro")) == "0.00"
    assert str(contract.final_fields.get("value_vat_percent")) == "0.00"


def test_policy_corrects_vat_equals_net() -> None:
    contract = evaluate_policy(
        context=InvoiceInputContext(text_original="Netto 100 USt 100", text_german="Netto 100 USt 100"),
        proposals=InvoiceProposalSet(
            deterministic={
                "value_gross_euro": "119.00",
                "value_net_euro": "100.00",
                "value_vat_euro": "100.00",
                "invoice_nr": "FV/2",
                "sender_company": "Test GmbH",
                "recipient_company": "Mandant GmbH",
            }
        ),
    )
    assert str(contract.final_fields.get("value_vat_euro")) == "19.00"
