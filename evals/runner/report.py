"""统计与报告。

    python -m evals.runner.report evals/results/<run>              重新生成 report.md
    python -m evals.runner.report --compare evals/results/A evals/results/B
"""

import argparse
import json
import statistics
from collections import defaultdict
from pathlib import Path
from typing import Any


def load_runs(run_dir: Path) -> list[dict[str, Any]]:
    path = run_dir / "runs.jsonl"
    if not path.is_file():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def _p90(values: list[float]) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, int(round(0.9 * (len(ordered) - 1))))]


def task_pass_rates(runs: list[dict[str, Any]]) -> dict[tuple[str, str, str], dict[str, Any]]:
    """(preset, model, task) → 有效试验数、通过数、pass@1、pass^k。"""
    groups: dict[tuple[str, str, str], list[dict[str, Any]]] = defaultdict(list)
    for run in runs:
        groups[(run["preset"], run["model"], run["task_id"])].append(run)
    rates: dict[tuple[str, str, str], dict[str, Any]] = {}
    for key, items in groups.items():
        valid = [r for r in items if r["status"] != "invalid"]
        passed = sum(1 for r in valid if r["status"] == "passed")
        rates[key] = {
            "trials": len(items),
            "valid": len(valid),
            "passed": passed,
            "pass_at_1": passed / len(valid) if valid else None,
            "pass_all": (passed == len(valid) == len(items)) if valid else None,
        }
    return rates


def summarize(runs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    rates = task_pass_rates(runs)
    by_config: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    for run in runs:
        by_config[(run["preset"], run["model"])].append(run)
    rows = []
    for (preset, model), items in sorted(by_config.items()):
        task_rates = [v for (p, m, _), v in rates.items() if p == preset and m == model]
        p1 = [v["pass_at_1"] for v in task_rates if v["pass_at_1"] is not None]
        pk = [v["pass_all"] for v in task_rates if v["pass_all"] is not None]
        valid = [r for r in items if r["status"] != "invalid"]
        costs = [r["cost"] for r in items if r.get("cost") is not None]
        latencies = [r["latency_s"] for r in valid]
        rows.append({
            "preset": preset,
            "model": model,
            "tasks": len(task_rates),
            "trials": len(items),
            "invalid": len(items) - len(valid),
            "pass_at_1": sum(p1) / len(p1) if p1 else None,
            "pass_all": sum(pk) / len(pk) if pk else None,
            "input_tokens": sum(r["tokens"].get("input", 0) for r in items),
            "output_tokens": sum(r["tokens"].get("output", 0) for r in items),
            "cost": round(sum(costs), 4) if len(costs) == len(items) else None,
            "latency_median": statistics.median(latencies) if latencies else 0.0,
            "latency_p90": _p90(latencies),
            "tool_calls_mean": statistics.mean([r["tool_calls"] for r in valid]) if valid else 0.0,
        })
    return rows


def _pct(value: float | None) -> str:
    return "—" if value is None else f"{value * 100:.1f}%"


def render(run_dir: Path, previous: Path | None = None) -> str:
    runs = load_runs(run_dir)
    meta_path = run_dir / "meta.json"
    meta = json.loads(meta_path.read_text(encoding="utf-8")) if meta_path.is_file() else {}
    lines = [f"# 评测报告 {run_dir.name}", ""]
    if meta:
        lines += [
            f"- 应用: {meta.get('app')}　试验次数: {meta.get('trials')}　并发: {meta.get('concurrency')}",
            f"- 开始: {meta.get('started_at')}　结束: {meta.get('finished_at')}",
            f"- lc-agent HEAD: {meta.get('git', {}).get('lc-agent')}　应用 HEAD: {meta.get('git', {}).get('app')}",
        ]
        if meta.get("guard_changes"):
            lines += ["", "**本次运行作废：关键仓库在评测期间发生变化**", ""]
            lines += [f"- {c}" for c in meta["guard_changes"][:30]]
        down = [s for s in meta.get("mcp", []) if s.get("status") != "connected"]
        if down:
            lines.append(f"- 未连接的 MCP: {', '.join(s['name'] for s in down)}")
        lines.append("")

    k = meta.get("trials", "k")
    lines += [
        "## 总览", "",
        f"| 预设 | 模型 | 题数 | 试验 | 无效 | pass@1 | pass^{k} | 输入 tokens | 输出 tokens | 费用 | 耗时中位 | 耗时 P90 | 平均工具调用 |",
        "|---|---|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for row in summarize(runs):
        cost = "—" if row["cost"] is None else f"{row['cost']:.4f}"
        lines.append(
            f"| {row['preset']} | {row['model']} | {row['tasks']} | {row['trials']} | {row['invalid']} | "
            f"{_pct(row['pass_at_1'])} | {_pct(row['pass_all'])} | {row['input_tokens']:,} | {row['output_tokens']:,} | "
            f"{cost} | {row['latency_median']:.0f}s | {row['latency_p90']:.0f}s | {row['tool_calls_mean']:.1f} |"
        )

    lines += ["", "## 逐题", "", "| 题目 | 预设 | 模型 | 通过/有效/总数 |", "|---|---|---|---|"]
    for (preset, model, task_id), v in sorted(task_pass_rates(runs).items(), key=lambda x: (x[0][2], x[0][0], x[0][1])):
        lines.append(f"| {task_id} | {preset} | {model} | {v['passed']}/{v['valid']}/{v['trials']} |")

    failures = [r for r in runs if r["status"] != "passed"]
    if failures:
        lines += ["", "## 未通过的试验", ""]
        for r in sorted(failures, key=lambda x: (x["task_id"], x["preset"], x["model"], x["trial"])):
            reason = r["invalid_reason"] or "; ".join(g["grader"] + ": " + g["detail"].splitlines()[0][:160] for g in r["graders"] if not g["passed"])
            if r.get("error") and not r["invalid_reason"]:
                reason = f"{reason} 异常: {r['error'][:160]}"
            lines.append(f"- `{r['task_id']}` {r['preset']} / {r['model']} #{r['trial']} **{r['status']}**：{reason}　轨迹 `{r['trajectory']}`")

    if previous is not None:
        lines += ["", compare(previous, run_dir)]
    return "\n".join(lines) + "\n"


def compare(old_dir: Path, new_dir: Path) -> str:
    old_rates = task_pass_rates(load_runs(old_dir))
    new_rates = task_pass_rates(load_runs(new_dir))
    lines = [f"## 与 {old_dir.name} 对比", "", "| 题目 | 预设 | 模型 | 之前 pass@1 | 现在 pass@1 | 变化 |", "|---|---|---|---|---|---|"]
    changed = 0
    for key in sorted(set(old_rates) & set(new_rates), key=lambda x: (x[2], x[0], x[1])):
        before, after = old_rates[key]["pass_at_1"], new_rates[key]["pass_at_1"]
        if before is None or after is None or abs(before - after) < 1e-9:
            continue
        changed += 1
        mark = "退步" if after < before else "进步"
        lines.append(f"| {key[2]} | {key[0]} | {key[1]} | {_pct(before)} | {_pct(after)} | {mark} |")
    if not changed:
        lines.append("| （无变化） | | | | | |")
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description="生成评测报告或对比两次运行")
    parser.add_argument("run_dir", nargs="?", type=Path)
    parser.add_argument("--compare", nargs=2, type=Path, metavar=("OLD", "NEW"))
    args = parser.parse_args()
    if args.compare:
        print(compare(*args.compare))
        return
    if not args.run_dir:
        parser.error("需要 run_dir 或 --compare")
    report = render(args.run_dir)
    (args.run_dir / "report.md").write_text(report, encoding="utf-8")
    print(report)


if __name__ == "__main__":
    main()
