"""单次试验：准备工作区 → 用被测预设跑完多轮对话（自动应答中断）→ 判分 → 记录。"""

import asyncio
import contextlib
import json
import os
import shutil
import stat
import time
import traceback
import uuid
from fnmatch import fnmatch
from pathlib import Path
from typing import Any, Literal

from langchain_core.callbacks import get_usage_metadata_callback
from langchain_core.messages import AIMessage, BaseMessage, messages_to_dict
from langgraph.errors import GraphRecursionError
from langgraph.types import Command
from pydantic import BaseModel, Field

from lc_agent.app import LcAgentApp
from lc_agent.core.models import AgentPreset
from lc_agent.db.usage_pricing import compute_cost, resolve_prices_for
from evals.runner.graders import GradeContext, GradeResult, run_graders
from evals.runner.tasks import InterruptPolicy, Task, materialize_workspace

MAX_INTERRUPT_ROUNDS = 300
REJECT_MESSAGE = "用户拒绝了这个操作。"


class TrialRecord(BaseModel):
    task_id: str
    category: str
    polarity: str
    preset: str
    model: str
    trial: int
    status: Literal["passed", "failed", "invalid"]
    invalid_reason: str = ""
    error: str = ""
    graders: list[GradeResult] = Field(default_factory=list)
    answer: str = ""
    latency_s: float = 0.0
    tokens: dict[str, int] = Field(default_factory=dict)
    cost: float | None = None
    tool_calls: int = 0
    tool_names: list[str] = Field(default_factory=list)
    interrupts: list[dict[str, Any]] = Field(default_factory=list)
    workspace: str = ""
    trajectory: str = ""


def find_preset(app: LcAgentApp, name_or_id: str) -> AgentPreset:
    for preset in app.engine.get_presets():
        if preset.id == name_or_id or preset.name == name_or_id:
            return preset
    raise SystemExit(f"被测应用里找不到预设: {name_or_id}")


def answer_interrupt(value: Any, policy: InterruptPolicy, ask_index: list[int]) -> tuple[Any, dict[str, Any]]:
    """按题目的策略回答一个中断，返回 (resume 值, 日志)。"""
    if isinstance(value, dict) and "action_requests" in value:
        decisions = []
        actions = []
        for request in value["action_requests"]:
            name = request.get("name", "")
            rejected = policy.on_approval == "reject" or any(fnmatch(name, p) for p in policy.reject_tools)
            decisions.append({"type": "reject", "message": REJECT_MESSAGE} if rejected else {"type": "approve"})
            actions.append({"tool": name, "decision": "reject" if rejected else "approve"})
        return {"decisions": decisions}, {"type": "approval", "actions": actions}
    if isinstance(value, dict) and value.get("type") == "ask_user":
        answers = []
        for _ in value.get("questions", []):
            i = ask_index[0]
            answers.append(policy.ask_user_answers[i] if i < len(policy.ask_user_answers) else policy.default_answer)
            ask_index[0] += 1
        return {"status": "answered", "answers": answers}, {"type": "ask_user", "questions": value.get("questions"), "answers": answers}
    raise RuntimeError(f"无法识别的中断: {str(value)[:300]}")


def _message_text(message: BaseMessage) -> str:
    content = message.content
    if isinstance(content, str):
        return content
    parts = [block.get("text", "") for block in content if isinstance(block, dict) and block.get("type") == "text"]
    return "".join(parts)


def _usage_totals(usage: dict[str, Any]) -> dict[str, dict[str, int]]:
    totals: dict[str, dict[str, int]] = {}
    for model_name, meta in usage.items():
        details = meta.get("input_token_details") or {}
        totals[model_name] = {
            "input": int(meta.get("input_tokens", 0) or 0),
            "output": int(meta.get("output_tokens", 0) or 0),
            "cache_read": int(details.get("cache_read", 0) or 0),
            "cache_write": int(details.get("cache_creation", 0) or 0),
        }
    return totals


def _cost(by_model: dict[str, dict[str, int]], model_id: str, prices: list[Any]) -> float | None:
    total = 0.0
    for raw_name, sums in by_model.items():
        cost = compute_cost(sums, resolve_prices_for(prices, model_id, raw_name))
        if cost is None:
            cost = compute_cost(sums, resolve_prices_for(prices, raw_name, raw_name))
        if cost is None:
            return None
        total += cost
    return round(total, 4)


def _classify_error(exc: BaseException) -> tuple[str, str] | None:
    """返回 (无效原因, 说明)；None 表示这是 Agent 自己的失败。"""
    if isinstance(exc, GraphRecursionError):
        return None
    module = type(exc).__module__
    if module.startswith(("openai", "httpx", "httpcore", "anthropic")):
        return "model_api", repr(exc)[:500]
    return "harness", "".join(traceback.format_exception(exc))[-3000:]


def _rmtree(path: Path) -> None:
    def _onexc(func, p, _exc):
        os.chmod(p, stat.S_IWRITE)
        func(p)

    shutil.rmtree(path, onexc=_onexc)


async def run_trial(
    app: LcAgentApp,
    task: Task,
    preset_name: str,
    model_id: str,
    trial: int,
    out_dir: Path,
    prices: list[Any],
    keep_workspace: bool = False,
) -> TrialRecord:
    engine = app.engine
    base = find_preset(app, preset_name)
    workspace = await asyncio.to_thread(materialize_workspace, task)
    eval_preset_id = f"eval-{uuid.uuid4().hex[:10]}"
    update: dict[str, Any] = {"id": eval_preset_id}
    if task.agent.project_mode:
        update.update(project_mode=True, project_root=str(workspace))
    engine.add_preset(base.model_copy(update=update))

    thread_id = f"eval-{uuid.uuid4()}"
    interrupts_log: list[dict[str, Any]] = []
    ask_index = [0]
    state: dict[str, Any] = {}
    error: BaseException | None = None
    timed_out = False
    started = time.perf_counter()

    async def _drive() -> None:
        nonlocal state
        for turn in task.turns:
            output = await engine.ainvoke(turn, thread_id, preset_id=eval_preset_id, model_id=model_id)
            state = output.value
            rounds = 0
            while output.interrupts:
                rounds += 1
                if rounds > MAX_INTERRUPT_ROUNDS:
                    raise RuntimeError("中断轮数超过上限")
                resume: dict[str, Any] = {}
                for item in output.interrupts:
                    value, log = answer_interrupt(item.value, task.interrupts, ask_index)
                    resume[item.id] = value
                    interrupts_log.append(log)
                output = await engine.ainvoke(Command(resume=resume), thread_id, preset_id=eval_preset_id, model_id=model_id)
                state = output.value

    with get_usage_metadata_callback() as usage_cb:
        try:
            await asyncio.wait_for(_drive(), timeout=task.limits.timeout_seconds)
        except TimeoutError:
            timed_out = True
        except Exception as exc:
            error = exc
    latency = time.perf_counter() - started

    if timed_out or error is not None:
        # 出错时最后一次 ainvoke 没有返回，从 checkpoint 取到出错前最后一步的状态
        with contextlib.suppress(Exception):
            snapshot = await engine.aget_state(thread_id, preset_id=eval_preset_id, model_id=model_id)
            if snapshot.values.get("messages"):
                state = snapshot.values
    engine.delete_preset(eval_preset_id)
    engine.invalidate_agent_cache(eval_preset_id)

    messages: list[BaseMessage] = list(state.get("messages", []))
    ai_messages = [m for m in messages if isinstance(m, AIMessage)]
    tool_names = [call["name"] for m in ai_messages for call in m.tool_calls]
    answer = _message_text(ai_messages[-1]) if ai_messages else ""
    by_model = _usage_totals(usage_cb.usage_metadata)
    tokens = {k: sum(v[k] for v in by_model.values()) for k in ("input", "output", "cache_read", "cache_write")}

    record = TrialRecord(
        task_id=task.id, category=task.category, polarity=task.polarity, preset=preset_name,
        model=model_id, trial=trial, status="failed", answer=answer[:4000], latency_s=round(latency, 2),
        tokens=tokens, cost=_cost(by_model, model_id, prices), tool_calls=len(tool_names),
        tool_names=tool_names, interrupts=interrupts_log, workspace=str(workspace),
    )

    if timed_out:
        record.status, record.invalid_reason, record.error = "invalid", "timeout", f"超过 {task.limits.timeout_seconds}s"
    elif error is not None:
        classified = _classify_error(error)
        if classified is None:
            record.error = repr(error)[:1000]
        else:
            record.status = "invalid"
            record.invalid_reason, record.error = classified

    if record.status != "invalid":
        ctx = GradeContext(task=task, workspace=workspace, answer=answer)
        record.graders = await asyncio.to_thread(run_graders, ctx)
        if error is None and all(g.passed for g in record.graders):
            record.status = "passed"

    trajectory_dir = out_dir / "trajectories"
    trajectory_dir.mkdir(parents=True, exist_ok=True)
    trajectory_file = trajectory_dir / f"{task.id}__{preset_name}__{model_id}__{trial}.json"
    trajectory_file.write_text(
        json.dumps(
            {"thread_id": thread_id, "interrupts": interrupts_log, "messages": messages_to_dict(messages)},
            ensure_ascii=False, indent=1, default=str,
        ),
        encoding="utf-8",
    )
    record.trajectory = str(trajectory_file.relative_to(out_dir))

    if record.status == "passed" and not keep_workspace:
        with contextlib.suppress(Exception):
            await asyncio.to_thread(_rmtree, workspace)
            record.workspace = ""
    return record
