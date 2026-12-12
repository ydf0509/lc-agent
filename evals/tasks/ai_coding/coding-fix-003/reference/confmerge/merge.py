import copy
from typing import Any


def deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    """把 override 深度合并进 base，返回合并结果。

    - 两边都是 dict 的键递归合并，其他类型由 override 覆盖
    - override 里值为 None 的键表示删除该键
    - 不修改任何入参
    """
    result = copy.deepcopy(base)
    for key, value in override.items():
        if value is None:
            result.pop(key, None)
        elif isinstance(value, dict) and isinstance(result.get(key), dict):
            result[key] = deep_merge(result[key], value)
        else:
            result[key] = copy.deepcopy(value)
    return result
