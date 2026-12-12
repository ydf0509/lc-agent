from timeparse import format_duration


def test_format():
    assert format_duration(3725) == "1h 2m 5s"
    assert format_duration(0) == "0s"
