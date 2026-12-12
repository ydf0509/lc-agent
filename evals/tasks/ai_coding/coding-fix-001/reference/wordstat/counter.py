import re
from collections import Counter

_WORD_RE = re.compile(r"[a-z0-9]+(?:['\-][a-z0-9]+)*")


def tokenize(text: str) -> list[str]:
    """把文本切成单词列表。

    规则：
    - 不区分大小写，结果一律小写
    - 标点符号不算单词的一部分，只由标点组成的片段直接丢弃
    - 单词内部的撇号和连字符保留，例如 don't、well-known
    - 数字也算单词，例如 2024
    """
    return _WORD_RE.findall(text.lower())


def word_frequency(text: str, top_n: int | None = None) -> list[tuple[str, int]]:
    """统计词频，按次数从高到低排序，次数相同时按单词字母序排列。

    top_n 为 None 时返回全部，否则只返回前 top_n 个。
    """
    counts = Counter(tokenize(text))
    ordered = sorted(counts.items(), key=lambda item: (-item[1], item[0]))
    if top_n is None:
        return ordered
    return ordered[:top_n]
