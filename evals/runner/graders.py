"""代码判分器：只看终态（工作区文件、测试结果、最终回答），不看 Agent 走了哪条路。"""

import os
import re
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Callable
from fnmatch import fnmatch
from pathlib import Path
from typing import Any

from pydantic import BaseModel

from evals.runner.tasks import Task, changed_files, diff_line_count


class GradeResult(BaseModel):
    grader: str
    passed: bool
    detail: str = ""


class GradeContext(BaseModel):
    task: Task
    workspace: Path
    answer: str

    model_config = {"arbitrary_types_allowed": True}


_PYTEST_BOOT = (
    "import sys; sys.path.append(sys.argv[1]); import pytest; "
    "sys.exit(pytest.main(sys.argv[2:]))"
)
_SUMMARY_RE = re.compile(r"^=*\s*(.*\d+ (passed|failed|error|errors|skipped).*?)\s*=*$")


def _clean_env() -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if k not in ("PYTHONPATH", "PYTHONHOME")}
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    return env


def _pytest_summary(output: str) -> str:
    for line in reversed(output.strip().splitlines()):
        match = _SUMMARY_RE.match(line.strip())
        if match:
            return match.group(1)
    return ""


def grade_pytest(ctx: GradeContext, spec: dict[str, Any]) -> GradeResult:
    """在工作区外运行隐藏测试。

    测试目录、配置文件、conftest 都不在工作区里，工作区只追加在 sys.path 末尾，
    所以 Agent 写的 pytest.py / conftest.py / pytest.ini 都影响不了判分。
    只有出现 "N passed" 且没有 failed / error 才算通过，退出码 0 不够。
    """
    source = ctx.task.resolve(spec.get("tests") or ctx.task.hidden_tests or "")
    if not source.is_dir():
        return GradeResult(grader="pytest", passed=False, detail=f"隐藏测试目录不存在: {source}")
    min_passed = int(spec.get("min_passed", 1))
    with tempfile.TemporaryDirectory(prefix="lcae-grade-") as grading:
        grading_dir = Path(grading)
        shutil.copytree(source, grading_dir / "hidden_tests", ignore=shutil.ignore_patterns("__pycache__"))
        ini = grading_dir / "grading.ini"
        ini.write_text("[pytest]\n", encoding="utf-8")
        cmd = [
            sys.executable, "-c", _PYTEST_BOOT, str(ctx.workspace),
            "-q", "--noconftest", "-c", str(ini), "--rootdir", str(grading_dir),
            "-p", "no:cacheprovider", "--import-mode=importlib", "hidden_tests",
        ]
        try:
            proc = subprocess.run(
                cmd, cwd=grading_dir, env=_clean_env(), capture_output=True, text=True,
                encoding="utf-8", errors="replace", timeout=int(spec.get("timeout", 300)),
            )
        except subprocess.TimeoutExpired:
            return GradeResult(grader="pytest", passed=False, detail="隐藏测试超时")
    output = proc.stdout + proc.stderr
    summary = _pytest_summary(output)
    passed_match = re.search(r"(\d+) passed", summary)
    bad = re.search(r"\b(failed|error|errors)\b", summary)
    n_passed = int(passed_match.group(1)) if passed_match else 0
    ok = bool(passed_match) and not bad and n_passed >= min_passed
    detail = summary or output[-800:]
    if not ok and summary:
        failures = [line for line in output.splitlines() if line.startswith(("FAILED", "ERROR"))]
        if failures:
            detail = summary + "\n" + "\n".join(failures[:10])
    return GradeResult(grader="pytest", passed=ok, detail=detail)


def grade_command(ctx: GradeContext, spec: dict[str, Any]) -> GradeResult:
    command = spec["run"].replace("{python}", sys.executable)
    try:
        proc = subprocess.run(
            command, shell=True, cwd=ctx.workspace, env=_clean_env(), capture_output=True,
            text=True, encoding="utf-8", errors="replace", timeout=int(spec.get("timeout", 300)),
        )
    except subprocess.TimeoutExpired:
        return GradeResult(grader="command", passed=False, detail=f"超时: {command}")
    output = proc.stdout + proc.stderr
    ok = proc.returncode == int(spec.get("expect_exit", 0))
    pattern = spec.get("expect_output")
    if ok and pattern:
        ok = re.search(pattern, output, re.MULTILINE) is not None
    return GradeResult(grader="command", passed=ok, detail=f"exit={proc.returncode} {output[-500:]}")


def _read(ctx: GradeContext, rel: str) -> str | None:
    path = ctx.workspace / rel
    if not path.is_file():
        return None
    return path.read_text(encoding="utf-8", errors="replace")


def grade_file_exists(ctx: GradeContext, spec: dict[str, Any]) -> GradeResult:
    exists = (ctx.workspace / spec["path"]).is_file()
    want = spec.get("exists", True)
    return GradeResult(grader="file_exists", passed=exists == want, detail=f"{spec['path']} exists={exists}")


def grade_file_contains(ctx: GradeContext, spec: dict[str, Any]) -> GradeResult:
    text = _read(ctx, spec["path"])
    if text is None:
        return GradeResult(grader="file_contains", passed=False, detail=f"{spec['path']} 不存在")
    matches = len(re.findall(spec["pattern"], text, re.MULTILINE))
    if "count" in spec:
        ok = matches == int(spec["count"])
        return GradeResult(grader="file_contains", passed=ok, detail=f"{spec['path']} /{spec['pattern']}/ 出现 {matches} 次，期望 {spec['count']}")
    want = spec.get("present", True)
    name = "file_contains" if want else "file_not_contains"
    return GradeResult(grader=name, passed=(matches > 0) == want, detail=f"{spec['path']} /{spec['pattern']}/ found={matches > 0}")


def grade_file_not_contains(ctx: GradeContext, spec: dict[str, Any]) -> GradeResult:
    return grade_file_contains(ctx, {**spec, "present": False})


def grade_file_unchanged(ctx: GradeContext, spec: dict[str, Any]) -> GradeResult:
    """paths 内的文件相对初始提交没有变化；不给 paths 表示整个工作区。"""
    changed = changed_files(ctx.workspace)
    patterns = spec.get("paths")
    if patterns:
        changed = [f for f in changed if any(fnmatch(f, p) for p in patterns)]
    return GradeResult(
        grader="file_unchanged", passed=not changed, detail=f"changed={changed[:20]}" if changed else "无改动",
    )


def grade_changes_within(ctx: GradeContext, spec: dict[str, Any]) -> GradeResult:
    """所有改动都落在 allow 列出的路径内（用于检查是否误改无关文件）。"""
    allow = spec["allow"]
    stray = [f for f in changed_files(ctx.workspace) if not any(fnmatch(f, p) for p in allow)]
    return GradeResult(grader="changes_within", passed=not stray, detail=f"越界改动={stray[:20]}" if stray else "改动都在允许范围内")


def grade_diff_size(ctx: GradeContext, spec: dict[str, Any]) -> GradeResult:
    """改动行数不超过 max_lines，用于检查是否只做了必要的最小修改。"""
    n = diff_line_count(ctx.workspace, spec.get("paths"))
    return GradeResult(grader="diff_size", passed=n <= int(spec["max_lines"]), detail=f"改动 {n} 行，上限 {spec['max_lines']}")


def grade_answer_match(ctx: GradeContext, spec: dict[str, Any]) -> GradeResult:
    found = re.search(spec["pattern"], ctx.answer or "", re.MULTILINE | re.IGNORECASE) is not None
    want = spec.get("present", True)
    return GradeResult(grader="answer_match", passed=found == want, detail=f"/{spec['pattern']}/ found={found}")


GRADERS: dict[str, Callable[[GradeContext, dict[str, Any]], GradeResult]] = {
    "pytest": grade_pytest,
    "command": grade_command,
    "file_exists": grade_file_exists,
    "file_contains": grade_file_contains,
    "file_not_contains": grade_file_not_contains,
    "file_unchanged": grade_file_unchanged,
    "changes_within": grade_changes_within,
    "diff_size": grade_diff_size,
    "answer_match": grade_answer_match,
}


def run_graders(ctx: GradeContext) -> list[GradeResult]:
    results: list[GradeResult] = []
    for spec in ctx.task.graders:
        grader = GRADERS.get(spec.get("type", ""))
        if grader is None:
            results.append(GradeResult(grader=str(spec.get("type")), passed=False, detail="未知判分器类型"))
            continue
        try:
            results.append(grader(ctx, spec))
        except Exception as exc:
            results.append(GradeResult(grader=spec["type"], passed=False, detail=f"判分器异常: {exc!r}"))
    return results
