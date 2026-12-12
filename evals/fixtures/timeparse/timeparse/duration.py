UNITS = (("d", 86400), ("h", 3600), ("m", 60), ("s", 1))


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
