import pytest

from pager import paginate

DATA = list(range(1, 24))  # 23 条


def test_first_page_items():
    page = paginate(DATA, page=1, per_page=5)
    assert page.items == [1, 2, 3, 4, 5]
    assert page.has_prev is False
    assert page.has_next is True


def test_middle_page_items():
    assert paginate(DATA, page=3, per_page=5).items == [11, 12, 13, 14, 15]


def test_last_partial_page():
    page = paginate(DATA, page=5, per_page=5)
    assert page.items == [21, 22, 23]
    assert page.total_pages == 5
    assert page.has_next is False


def test_exact_multiple():
    page = paginate(list(range(10)), page=2, per_page=5)
    assert page.items == [5, 6, 7, 8, 9]
    assert page.total_pages == 2
    assert page.has_next is False


def test_all_items_covered_once():
    seen = []
    for n in range(1, paginate(DATA, per_page=4).total_pages + 1):
        seen.extend(paginate(DATA, page=n, per_page=4).items)
    assert seen == DATA


def test_out_of_range_raises():
    with pytest.raises(ValueError):
        paginate(DATA, page=6, per_page=5)


def test_empty_list():
    page = paginate([], page=1, per_page=5)
    assert page.items == []
    assert page.total_pages == 0
    assert page.has_next is False
    with pytest.raises(ValueError):
        paginate([], page=2, per_page=5)


def test_invalid_arguments():
    with pytest.raises(ValueError):
        paginate(DATA, page=0)
    with pytest.raises(ValueError):
        paginate(DATA, per_page=0)
