def render_notes(entries: list[str]) -> str:
    """把条目渲染成 markdown 列表。"""
    return "\n".join(f"- {entry}" for entry in entries)
