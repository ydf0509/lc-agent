import pytest

from timeparse import format_duration, parse_duration


@pytest.mark.parametrize(
    "text, expected",
    [
        ("45s", 45),
        ("2m", 120),
        ("1h30m", 5400),
        ("1h 30m 15s", 5415),
        ("2d", 172800),
        ("1d2h3m4s", 93784),
        ("90", 90),
        ("0", 0),
        ("  1H30M ", 5400),
        ("10m 0s", 600),
    ],
)
def test_parse_valid(text, expected):
    assert parse_duration(text) == expected


@pytest.mark.parametrize("text", ["", "   ", "1x", "h", "5 minutes", "-5m", "1.5h", "1h 1h", "30m 1h", "abc"])
def test_parse_invalid(text):
    with pytest.raises(ValueError):
        parse_duration(text)


@pytest.mark.parametrize("seconds", [1, 59, 60, 3599, 3600, 86399, 86400, 93784, 1000000])
def test_round_trip(seconds):
    assert parse_duration(format_duration(seconds)) == seconds


def test_exported_from_package():
    import timeparse

    assert "parse_duration" in timeparse.__all__
