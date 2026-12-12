from decimal import Decimal

from pricing import calculate_total


def test_no_discount():
    assert calculate_total("200") == Decimal("200.00")


def test_shipping_added_below_threshold():
    assert calculate_total("50") == Decimal("62.00")
