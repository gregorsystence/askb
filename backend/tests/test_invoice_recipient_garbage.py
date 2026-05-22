from app.services.matchers.invoice_bool import looks_like_recipient_label_garbage


def test_recipient_label_garbage_erwerber_and_kaeufer() -> None:
    assert looks_like_recipient_label_garbage("Erwerber") is True
    assert looks_like_recipient_label_garbage("/ Käufer/-in") is True
    assert looks_like_recipient_label_garbage("Käufer und Zahler") is True
    assert looks_like_recipient_label_garbage("ASKB Anlagenservice") is False
