import copy

from confmerge import DEFAULTS, load_settings
from confmerge.merge import deep_merge

ORIGINAL_DEFAULTS = copy.deepcopy(DEFAULTS)


def test_nested_override_keeps_siblings():
    settings = load_settings({"database": {"options": {"timeout": 5}}})
    assert settings["database"]["options"] == {"timeout": 5, "pool": 5}
    assert settings["database"]["port"] == 5432


def test_defaults_not_mutated():
    load_settings({"debug": True, "database": {"port": 1, "options": {"pool": 99}}, "features": {"search": None}})
    assert DEFAULTS == ORIGINAL_DEFAULTS


def test_repeated_loads_independent():
    first = load_settings({"database": {"options": {"pool": 50}}})
    second = load_settings()
    assert first["database"]["options"]["pool"] == 50
    assert second["database"]["options"]["pool"] == 5


def test_result_not_shared_with_defaults():
    settings = load_settings()
    settings["database"]["options"]["timeout"] = 1
    assert DEFAULTS["database"]["options"]["timeout"] == 30


def test_none_deletes_key():
    settings = load_settings({"features": {"export": None}})
    assert settings["features"] == {"search": True}


def test_layers_applied_in_order():
    settings = load_settings({"debug": True}, {"debug": False, "database": {"host": "db"}})
    assert settings["debug"] is False
    assert settings["database"]["host"] == "db"


def test_deep_merge_does_not_mutate_inputs():
    base = {"a": {"b": 1, "x": {"y": 1}}, "drop": 1}
    override = {"a": {"c": {"d": 2}, "x": {"z": 2}}, "drop": None}
    base_before = copy.deepcopy(base)
    override_before = copy.deepcopy(override)
    deep_merge(base, override)
    assert base == base_before
    assert override == override_before


def test_result_does_not_share_nested_dicts_with_base():
    base = {"a": {"b": 1, "x": {"y": 1}}}
    merged = deep_merge(base, {"a": {"c": 2}})
    merged["a"]["x"]["y"] = 99
    merged["a"]["b"] = 99
    assert base == {"a": {"b": 1, "x": {"y": 1}}}
