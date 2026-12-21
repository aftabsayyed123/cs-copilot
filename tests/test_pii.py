from app.pii import luhn_ok, mask, unmask


def test_email_phone_and_card_are_masked():
    text = "Mail ravi@example.com, call +91 98765 43210, card 4111 1111 1111 1111."
    masked, mapping = mask(text)
    assert "ravi@example.com" not in masked
    assert "98765" not in masked
    assert "4111" not in masked
    assert set(mapping) == {"[EMAIL_1]", "[PHONE_1]", "[CARD_1]"}
    assert unmask(masked, mapping) == text


def test_order_ids_prices_and_non_cards_stay():
    masked, mapping = mask("Order ORD-55821 cost 89.50, tracking 1234567890123 arrives in 3 days")
    assert "ORD-55821" in masked and "89.50" in masked
    assert "[CARD" not in masked          # 13 digits but fails the Luhn check


def test_same_value_gets_the_same_placeholder():
    masked, mapping = mask("a@b.com wrote, then a@b.com wrote again")
    assert masked.count("[EMAIL_1]") == 2 and len(mapping) == 1


def test_aadhaar_and_iban():
    masked, _ = mask("Aadhaar 1234 5678 9012 and IBAN DE89 3704 0044 0532 0130 00")
    assert "[AADHAAR_1]" in masked and "[IBAN_1]" in masked


def test_luhn():
    assert luhn_ok("4111 1111 1111 1111")
    assert not luhn_ok("4111 1111 1111 1112")
