from collections import Counter


def tokenize(text: str) -> list[str]:
    """把文本切成单词列表。"""
    return [word.strip(".,!?").lower() for word in text.split()]


def word_frequency(text: str, top_n: int | None = None) -> list[tuple[str, int]]:
    """统计词频。"""
    counts = Counter(tokenize(text))
    ordered = sorted(counts.items(), key=lambda item: -item[1])
    if top_n is None:
        return ordered
    return ordered[:top_n]
