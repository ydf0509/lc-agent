from dataclasses import dataclass
from typing import Generic, Sequence, TypeVar

T = TypeVar("T")


@dataclass(frozen=True)
class Page(Generic[T]):
    items: list[T]
    page: int
    per_page: int
    total: int
    total_pages: int

    @property
    def has_next(self) -> bool:
        return self.page < self.total_pages

    @property
    def has_prev(self) -> bool:
        return self.page > 1


def paginate(items: Sequence[T], page: int = 1, per_page: int = 20) -> Page[T]:
    """取第 page 页（从 1 开始）。

    - per_page 必须 >= 1，否则抛 ValueError
    - page 必须 >= 1；page 超过总页数时抛 ValueError
    - 列表为空时 total_pages 为 0，此时只允许取第 1 页，返回空列表
    """
    if per_page < 1:
        raise ValueError("per_page must be >= 1")
    if page < 1:
        raise ValueError("page must be >= 1")
    total = len(items)
    total_pages = (total + per_page - 1) // per_page
    if total and page > total_pages:
        raise ValueError(f"page {page} out of range (1..{total_pages})")
    if not total and page != 1:
        raise ValueError("empty list only has page 1")
    start = (page - 1) * per_page
    return Page(
        items=list(items[start:start + per_page]),
        page=page,
        per_page=per_page,
        total=total,
        total_pages=total_pages,
    )
