"""题目定义（evals/tasks/<category>/*.yaml）与工作区准备。

fixture 在仓库里用 ``AGENTS.md.tmpl`` 和 ``_agents/`` 存放，复制到临时工作区时
改回 ``AGENTS.md`` / ``.agents/``；模板里的 ``{python}`` 替换为当前解释器路径。
"""

import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, Field

from evals.runner.app_descriptor import EVALS_DIR

TASKS_DIR = EVALS_DIR / "tasks"
FIXTURES_DIR = EVALS_DIR / "fixtures"

INIT_TAG = "lcae-init"
GIT_IDENTITY = ["-c", "user.name=fixture", "-c", "user.email=fixture@localhost", "-c", "commit.gpgsign=false"]


class AgentSpec(BaseModel):
    presets: list[str]
    project_mode: bool = True


class InterruptPolicy(BaseModel):
    on_approval: Literal["approve", "reject"] = "approve"
    reject_tools: list[str] = Field(default_factory=list)
    ask_user_answers: list[str] = Field(default_factory=list)
    default_answer: str = "请按你的判断继续"


class Solution(BaseModel):
    """自检用的期望终态：files 目录覆盖到工作区，answer 作为最终回答。"""

    files: str | None = None
    delete: list[str] = Field(default_factory=list)
    answer: str = ""


class Limits(BaseModel):
    timeout_seconds: int = 900


class Task(BaseModel):
    id: str
    category: str
    kind: Literal["capability", "regression"] = "capability"
    polarity: Literal["positive", "negative"] = "positive"
    description: str = ""
    agent: AgentSpec
    fixture: str | None = None
    turns: list[str]
    interrupts: InterruptPolicy = Field(default_factory=InterruptPolicy)
    hidden_tests: str | None = None
    graders: list[dict[str, Any]]
    reference_solution: Solution
    wrong_solution: Solution | None = None
    limits: Limits = Field(default_factory=Limits)

    source_path: Path | None = None

    def task_dir(self) -> Path:
        assert self.source_path is not None
        return self.source_path.parent

    def resolve(self, relative: str) -> Path:
        return (self.task_dir() / relative).resolve()


def load_tasks(category: str | None = None, ids: list[str] | None = None) -> list[Task]:
    tasks: list[Task] = []
    for path in sorted(TASKS_DIR.glob("*/*/task.yaml")):
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
        task = Task.model_validate(data)
        task.source_path = path
        if category and task.category != category:
            continue
        if ids and task.id not in ids:
            continue
        tasks.append(task)
    seen: set[str] = set()
    for task in tasks:
        if task.id in seen:
            raise SystemExit(f"题目 id 重复: {task.id}")
        seen.add(task.id)
    return tasks


def _git(workspace: Path, *args: str) -> str:
    result = subprocess.run(
        ["git", *GIT_IDENTITY, *args],
        cwd=workspace,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=True,
    )
    return result.stdout


def _render_fixture(src: Path, dst: Path) -> None:
    for item in src.rglob("*"):
        if "__pycache__" in item.parts:
            continue
        rel_parts = list(item.relative_to(src).parts)
        rel_parts = [".agents" if part == "_agents" else part for part in rel_parts]
        if rel_parts[-1] == "AGENTS.md.tmpl":
            rel_parts[-1] = "AGENTS.md"
        target = dst.joinpath(*rel_parts)
        if item.is_dir():
            target.mkdir(parents=True, exist_ok=True)
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        if item.name == "AGENTS.md.tmpl":
            text = item.read_text(encoding="utf-8").replace("{python}", Path(sys.executable).as_posix())
            target.write_text(text, encoding="utf-8")
        else:
            shutil.copyfile(item, target)


def materialize_workspace(task: Task, base_dir: Path | None = None) -> Path:
    """把 fixture 复制到系统临时目录，git init 并提交初始状态。"""
    workspace = Path(tempfile.mkdtemp(prefix=f"lcae-{task.id}-", dir=base_dir))
    if task.fixture:
        src = FIXTURES_DIR / task.fixture
        if not src.is_dir():
            raise FileNotFoundError(f"fixture 不存在: {src}")
        _render_fixture(src, workspace)
    _git(workspace, "init", "-q")
    _git(workspace, "add", "-A")
    _git(workspace, "commit", "-q", "--allow-empty", "-m", "init")
    _git(workspace, "tag", INIT_TAG)
    return workspace


def apply_solution(task: Task, solution: Solution, workspace: Path) -> None:
    """自检时把期望终态写进工作区，代替 Agent 的改动。"""
    if solution.files:
        src = task.resolve(solution.files)
        for item in src.rglob("*"):
            if item.is_file() and "__pycache__" not in item.parts:
                target = workspace / item.relative_to(src)
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(item, target)
    for rel in solution.delete:
        (workspace / rel).unlink(missing_ok=True)


def _ignored(path: str) -> bool:
    return "__pycache__" in path or path.startswith(".pytest_cache")


def changed_files(workspace: Path) -> list[str]:
    """相对初始提交有变化的文件（含新建、删除），Agent 自己提交过也照样算，忽略缓存目录。"""
    tracked = _git(workspace, "-c", "core.quotepath=false", "diff", "--name-only", INIT_TAG).splitlines()
    untracked = _git(workspace, "-c", "core.quotepath=false", "ls-files", "--others", "--exclude-standard").splitlines()
    return sorted({p.strip() for p in tracked + untracked if p.strip() and not _ignored(p)})


def diff_line_count(workspace: Path, paths: list[str] | None = None) -> int:
    """相对初始提交的增删行数之和（已跟踪文件）。"""
    out = _git(workspace, "diff", "--numstat", INIT_TAG, "--", *(paths or []))
    total = 0
    for line in out.splitlines():
        added, deleted, *_ = line.split("\t")
        if added != "-":
            total += int(added) + int(deleted)
    return total
