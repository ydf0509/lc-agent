from unitconv import convert


def test_meters_to_feet():
    assert round(convert("meters_to_feet", 1), 4) == 3.2808
