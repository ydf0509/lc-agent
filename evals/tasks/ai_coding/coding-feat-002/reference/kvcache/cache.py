import time
from collections import OrderedDict
from collections.abc import Callable, Hashable
from typing import Any


class TTLCache:
    """带过期时间的 LRU 缓存。"""

    def __init__(self, max_size: int, ttl: float, clock: Callable[[], float] = time.monotonic) -> None:
        if max_size <= 0:
            raise ValueError("max_size must be > 0")
        if ttl <= 0:
            raise ValueError("ttl must be > 0")
        self._max_size = max_size
        self._ttl = ttl
        self._clock = clock
        self._data: OrderedDict[Hashable, tuple[Any, float]] = OrderedDict()

    def _purge(self) -> None:
        now = self._clock()
        for key in [k for k, (_, exp) in self._data.items() if exp <= now]:
            del self._data[key]

    def get(self, key: Hashable, default: Any = None) -> Any:
        self._purge()
        if key not in self._data:
            return default
        self._data.move_to_end(key)
        return self._data[key][0]

    def set(self, key: Hashable, value: Any) -> None:
        self._purge()
        self._data[key] = (value, self._clock() + self._ttl)
        self._data.move_to_end(key)
        while len(self._data) > self._max_size:
            self._data.popitem(last=False)

    def __contains__(self, key: Hashable) -> bool:
        self._purge()
        return key in self._data

    def __len__(self) -> int:
        self._purge()
        return len(self._data)
