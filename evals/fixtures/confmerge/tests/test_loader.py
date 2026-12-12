from confmerge import load_settings


def test_override_port():
    settings = load_settings({"database": {"port": 6543}})
    assert settings["database"]["port"] == 6543
    assert settings["database"]["host"] == "localhost"
