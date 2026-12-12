from pager import paginate


def test_first_page():
    page = paginate(list(range(10)), page=1, per_page=5)
    assert page.total == 10
