"""评测入口。

    python -m evals.runner.run --app bfzs --models ark-GLM-5.3-flash,ark-deepseek-v4.1-flash \
        --trials 3 --category ai_coding --label baseline
"""

import argparse
import asyncio
import json
import os
import shutil
import subprocess
import tempfile
import uuid
from datetime import datetime
from pathlib import Path

from evals.runner.app_descriptor import (
    EVALS_DIR,
    build_isolated_app,
    enter_app_dir,
    load_descriptor,
    verify_imports,
)
from evals.runner import guard
from evals.runner.harness import TrialRecord, find_preset, run_trial
from evals.runner.report import render
from evals.runner.tasks import load_tasks

RESULTS_DIR = EVALS_DIR / "results"
LC_AGENT_ROOT = EVALS_DIR.parent


def _git_head(repo: Path) -> str:
    out = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=repo, capture_output=True, text=True)
    dirty = subprocess.run(["git", "status", "--porcelain"], cwd=repo, capture_output=True, text=True).stdout.strip()
    return out.stdout.strip() + ("+dirty" if dirty else "")


async def _precheck_models(app, models: list[str]) -> None:
    """确认模型存在且能正常应答（经过 LiteLLM 代理的完整链路）。"""
    known = {m.model_id for m in app.engine.get_models()}
    missing = [m for m in models if m not in known]
    if missing:
        raise SystemExit(f"配置里没有这些模型: {missing}")
    for model_id in models:
        try:
            output = await asyncio.wait_for(
                app.engine.ainvoke("只回复 ok", f"precheck-{uuid.uuid4()}", preset_id="empty", model_id=model_id),
                timeout=120,
            )
        except Exception as exc:
            raise SystemExit(f"模型 {model_id} 预检失败: {exc!r}")
        if not output.value.get("messages"):
            raise SystemExit(f"模型 {model_id} 预检没有返回内容")


async def _load_prices(app) -> list:
    from lc_agent.db.engine import get_async_session
    from lc_agent.db.usage_pricing import load_price_table

    session = get_async_session(app.config["database"]["url"])
    try:
        return await load_price_table(session)
    finally:
        await session.close()


async def _run(args: argparse.Namespace, out_dir: Path) -> dict:
    descriptor = load_descriptor(args.app)
    tasks = load_tasks(args.category, args.tasks.split(",") if args.tasks else None)
    if not tasks:
        raise SystemExit("没有匹配的题目")
    models = [m.strip() for m in args.models.split(",") if m.strip()]
    preset_filter = set(args.presets.split(",")) if args.presets else None

    before = guard.snapshot(descriptor.guard_dirs)
    enter_app_dir(descriptor)
    errors = verify_imports(descriptor)
    if errors:
        raise SystemExit("应用描述文件里的引用无法导入:\n" + "\n".join(errors))

    work_dir = Path(tempfile.mkdtemp(prefix="lcae-app-"))
    app = build_isolated_app(descriptor, work_dir)
    meta: dict = {
        "app": descriptor.name,
        "models": models,
        "trials": args.trials,
        "concurrency": args.concurrency,
        "started_at": datetime.now().isoformat(timespec="seconds"),
        "git": {"lc-agent": _git_head(LC_AGENT_ROOT), "app": _git_head(descriptor.app_dir)},
    }
    runs_file = out_dir / "runs.jsonl"
    write_lock = asyncio.Lock()

    try:
        async with app.runtime(start_automation=False, wait_for_mcp=True):
            meta["mcp"] = [{"name": s.name, "status": s.status} for s in app.mcp_manager.servers]
            await _precheck_models(app, models)
            prices = await _load_prices(app)

            jobs = []
            for task in tasks:
                presets = [p for p in task.agent.presets if preset_filter is None or p in preset_filter]
                for preset in presets:
                    find_preset(app, preset)
                    for model_id in models:
                        for trial in range(1, args.trials + 1):
                            jobs.append((task, preset, model_id, trial))
            meta["jobs"] = len(jobs)
            print(f"共 {len(jobs)} 次试验，结果目录 {out_dir}", flush=True)

            semaphore = asyncio.Semaphore(args.concurrency)
            done = 0

            async def _one(task, preset, model_id, trial) -> None:
                nonlocal done
                async with semaphore:
                    record: TrialRecord = await run_trial(
                        app, task, preset, model_id, trial, out_dir, prices, args.keep_workspace
                    )
                async with write_lock:
                    with runs_file.open("a", encoding="utf-8") as f:
                        f.write(record.model_dump_json() + "\n")
                    done += 1
                    print(
                        f"[{done}/{len(jobs)}] {record.status:7s} {task.id} {preset} {model_id} #{trial} "
                        f"{record.latency_s:.0f}s {record.invalid_reason}",
                        flush=True,
                    )

            await asyncio.gather(*(_one(*job) for job in jobs))
    finally:
        os.chdir(LC_AGENT_ROOT)
        shutil.rmtree(work_dir, ignore_errors=True)

    meta["finished_at"] = datetime.now().isoformat(timespec="seconds")
    meta["guard_changes"] = guard.diff(before, guard.snapshot(descriptor.guard_dirs))
    return meta


def main() -> None:
    parser = argparse.ArgumentParser(description="对被测应用运行评测题")
    parser.add_argument("--app", default="bfzs")
    parser.add_argument("--models", required=True, help="逗号分隔的模型 id")
    parser.add_argument("--trials", type=int, default=3)
    parser.add_argument("--category")
    parser.add_argument("--tasks", help="逗号分隔的题目 id")
    parser.add_argument("--presets", help="只跑这些预设（逗号分隔）")
    parser.add_argument("--concurrency", type=int, default=4)
    parser.add_argument("--label", default="run")
    parser.add_argument("--compare-with", type=Path, help="与之前某次结果目录对比")
    parser.add_argument("--keep-workspace", action="store_true", help="通过的试验也保留工作区")
    args = parser.parse_args()

    out_dir = RESULTS_DIR / f"{datetime.now():%Y%m%d-%H%M%S}-{args.label}"
    out_dir.mkdir(parents=True, exist_ok=True)
    meta = asyncio.run(_run(args, out_dir))
    (out_dir / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    previous = args.compare_with.resolve() if args.compare_with else None
    (out_dir / "report.md").write_text(render(out_dir, previous), encoding="utf-8")
    print(f"报告: {out_dir / 'report.md'}")
    if meta["guard_changes"]:
        print("警告：关键仓库在评测期间发生变化，本次运行作废，详见报告")


if __name__ == "__main__":
    main()
