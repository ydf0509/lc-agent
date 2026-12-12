import copy
from typing import Any

from confmerge.merge import deep_merge

DEFAULTS: dict[str, Any] = {
    "debug": False,
    "database": {"host": "localhost", "port": 5432, "options": {"timeout": 30, "pool": 5}},
    "features": {"search": True, "export": False},
}


def load_settings(*layers: dict[str, Any]) -> dict[str, Any]:
    """从 DEFAULTS 开始依次合并各层配置。"""
    settings = copy.deepcopy(DEFAULTS)
    for layer in layers:
        settings = deep_merge(settings, layer)
    return settings
