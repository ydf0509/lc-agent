"""判分器自检：不调模型，验证每道题的判分器本身可信。

- 参考解必须通过
- 什么都不做（空运行）必须不通过
- 题目提供错误解时，错误解必须不通过

    python -m evals.runner.selfcheck [--category ai_coding] [--tasks id1,id2]
"""

import argparse
import shutil
import sys
import tempfile
from pathlib import Path

from evals.runner.graders import GradeContext, run_graders
from evals.runner.tasks import Solution, Task, apply_solution, load_tasks, materialize_workspace


def _grade(task: Task, solution: Solution | None, base: Path) -> tuple[bool, list[str]]:
    workspace = materialize_workspace(task, base)
    answer = ""
    if solution is not None:
        apply_solution(task, solution, workspace)
        answer = solution.answer
    results = run_graders(GradeContext(task=task, workspace=workspace, answer=answer))
    failed = [f"{r.grader}: {r.detail.splitlines()[0][:150] if r.detail else ''}" for r in results if not r.passed]
    return not failed, failed


def main() -> None:
    parser = argparse.ArgumentParser(description="判分器自检")
    parser.add_argument("--category")
    parser.add_argument("--tasks")
    args = parser.parse_args()
    tasks = load_tasks(args.category, args.tasks.split(",") if args.tasks else None)

    problems = 0
    with tempfile.TemporaryDirectory(prefix="lcae-selfcheck-", ignore_cleanup_errors=True) as tmp:
        base = Path(tmp)
        for task in tasks:
            checks = [("参考解", task.reference_solution, True), ("空运行", None, False)]
            if task.wrong_solution is not None:
                checks.append(("错误解", task.wrong_solution, False))
            for label, solution, expect in checks:
                ok, failed = _grade(task, solution, base)
                good = ok == expect
                problems += 0 if good else 1
                mark = "OK  " if good else "FAIL"
                verdict = "通过" if ok else "不通过"
                print(f"{mark} {task.id:24s} {label}: {verdict}")
                if not good and failed:
                    for line in failed:
                        print(f"       {line}")
        shutil.rmtree(base, ignore_errors=True)
    print(f"\n{len(tasks)} 道题，{problems} 处判分器问题")
    sys.exit(1 if problems else 0)


if __name__ == "__main__":
    main()
