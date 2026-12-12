import copy

from inventory import SAMPLE_ITEMS, restock


def test_restock():
    items = copy.deepcopy(SAMPLE_ITEMS)
    assert restock(items, "A-001", 10)["quantity"] == 130
