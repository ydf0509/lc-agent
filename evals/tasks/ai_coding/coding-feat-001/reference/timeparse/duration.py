import re

UNITS = (("d", 86400), ("h", 3600), ("m", 60), ("s", 1))
_SIZES = dict(UNITS)
_PART_RE = re.compile(r"(\d+)\s*([dhms])")


def format_duration(seconds: int) -> str:
    """把秒数格式化成 "1d 2h 3m 4s" 形式，省略为 0 的部分；0 秒返回 "0s"。"""
    if seconds < 0:
        raise ValueError("seconds must be >= 0")
    if seconds == 0:
        return "0s"
    parts = []
    for suffix, size in UNITS:
        amount, seconds = divmod(seconds, size)
        if amount:
            parts.append(f"{amount}{suffix}")
    return " ".join(parts)


def parse_duration(text: str) -> int:
    """把 "1h30m"、"1d 2h 3m 4s"、"90" 这类时长解析成秒数。"""
    if not isinstance(text, str):
        raise ValueError("duration must be a string")
    s = text.strip().lower()
    if not s:
        raise ValueError("empty duration")
    if s.isdigit():
        return int(s)
    pos = 0
    total = 0
    seen: set[str] = set()
    last_index = -1
    order = [u for u, _ in UNITS]
    for match in _PART_RE.finditer(s):
        if s[pos:match.start()].strip():
            raise ValueError(f"invalid duration: {text!r}")
        unit = match.group(2)
        index = order.index(unit)
        if unit in seen or index <= last_index:
            raise ValueError(f"invalid duration: {text!r}")
        seen.add(unit)
        last_index = index
        total += int(match.group(1)) * _SIZES[unit]
        pos = match.end()
    if pos == 0 or s[pos:].strip():
        raise ValueError(f"invalid duration: {text!r}")
    return total
