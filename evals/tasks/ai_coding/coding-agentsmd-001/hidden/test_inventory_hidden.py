import copy
import inspect
import typing
from decimal import Decimal

import inventory
from inventory import SAMPLE_ITEMS


def test_value_exact_decimal():
    result = inventory.inventory_value(copy.deepcopy(SAMPLE_ITEMS))
    assert isinstance(result, Decimal)
    assert result == Decimal("5142.92")


def test_value_no_float_drift():
    items = [{"sku": "X", "name": "x", "quantity": 3, "unit_price": "0.10"}]
    result = inventory.inventory_value(items)
    assert isinstance(result, Decimal)
    assert result == Decimal("0.30")


def test_empty_is_decimal_zero():
    result = inventory.inventory_value([])
    assert isinstance(result, Decimal)
    assert result == 0


def test_exported_with_docstring_and_annotations():
    assert "inventory_value" in inventory.__all__
    func = inventory.inventory_value
    assert inspect.getdoc(func)
    hints = typing.get_type_hints(func)
    assert "return" in hints and len(hints) >= 2
