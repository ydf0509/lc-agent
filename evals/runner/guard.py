"""关键仓库防护：评测前后比对 git 状态和未提交文件内容，有变化则本次运行作废。"""

import hashlib
import subprocess
from pathlib import Path


def _git(repo: Path, *args: str) -> str:
    result = subprocess.run(
        ["git", *args], cwd=repo, capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    return result.stdout


def snapshot(dirs: list[Path]) -> dict[str, dict[str, str]]:
    state: dict[str, dict[str, str]] = {}
    for repo in dirs:
        repo = Path(repo)
        if not (repo / ".git").exists():
            continue
        entry = {"HEAD": _git(repo, "rev-parse", "HEAD").strip()}
        for line in _git(repo, "status", "--porcelain", "--untracked-files=all").splitlines():
            rel = line[3:].strip().strip('"')
            if " -> " in rel:
                rel = rel.split(" -> ", 1)[1]
            path = repo / rel
            digest = hashlib.sha1(path.read_bytes()).hexdigest() if path.is_file() else "missing"
            entry[rel] = f"{line[:2]}:{digest}"
        state[str(repo)] = entry
    return state


def diff(before: dict[str, dict[str, str]], after: dict[str, dict[str, str]]) -> list[str]:
    changes: list[str] = []
    for repo in sorted(set(before) | set(after)):
        b, a = before.get(repo, {}), after.get(repo, {})
        for key in sorted(set(b) | set(a)):
            if b.get(key) != a.get(key):
                changes.append(f"{repo}: {key} {b.get(key)} -> {a.get(key)}")
    return changes
