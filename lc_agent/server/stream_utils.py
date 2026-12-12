"""SSE stream event processing utilities.

Converts LangGraph astream_events v2 events into SSE-friendly tuples,
accumulates display state and token usage for persistence.
"""

import json
import re
import time
from typing import Any

from langgraph.errors import GraphInterrupt
from sqlalchemy.exc import SQLAlchemyError

from lc_agent.core.engine_helpers.content_helpers import blocks_to_display_text
from lc_agent.utils.error_text import safe_error_text, safe_traceback_text
from lc_agent.utils.image_tokens import estimate_content_image_tokens


# 展示文本里的思考块与 UI 标记都不算“回答”。思考块可能因流式中断没有闭合，
# 这时从 THINK_START 一直吃到字符串末尾。
_THINK_BLOCK_RE = re.compile(r"<!--THINK_START-->.*?(?:<!--THINK_END-->|$)", re.DOTALL)
_DISPLAY_MARKER_RE = re.compile(
    r"<!--(?:TOOL:\d+|HTTP:\d+|SUMMARIZE:\d+:\d+|SUMMARIZE_FAIL:[^>]*)-->"
)


def has_visible_answer(content_parts: list[str]) -> bool:
    """Whether accumulated display content contains a user-visible answer.

    Thinking-only rounds (reasoning_content streamed into the thinking block,
    no ``content`` delta) are not answers. UI markers such as ``<!--HTTP:n-->``
    are not answers either.
    """
    text = "".join(content_parts)
    text = _THINK_BLOCK_RE.sub("", text)
    text = _DISPLAY_MARKER_RE.sub("", text)
    return bool(text.strip())


def _tool_result_display(output: Any) -> tuple[str, int, int]:
    """工具输出 → ``(展示文本, 图片张数, 图片估算 token)``。

    工具可能返回多模态 content blocks（如 read_file 读图后的图片块）：展示文本走
    blocks_to_display_text 把图片压成占位（避免 base64 灌进 SSE 事件），同时单独报出
    图片张数与 token 估算——否则卡片上那个"估算 token"会把图片算成 0，误导用户。
    """
    content = output.content if hasattr(output, "content") else output
    text = blocks_to_display_text(content)
    image_count, image_tokens = estimate_content_image_tokens(content)
    return text, image_count, image_tokens


def _is_interrupt_pause(error: Any) -> bool:
    """Whether a tool "error" is langgraph's interrupt() pause.

    An interrupt pauses the graph to wait for user input; it is not a tool
    failure. NodeInterrupt subclasses GraphInterrupt, so one check covers
    both.
    """
    return isinstance(error, GraphInterrupt)


def _get_checkpoint_ns(event: dict) -> str:
    """Return the langgraph_checkpoint_ns metadata string (empty = main agent)."""
    return event.get("metadata", {}).get("langgraph_checkpoint_ns", "")


def _extract_subagent_tool_call_id(checkpoint_ns: str) -> str | None:
    """Return tool_call_id if this event is INSIDE a sub-agent's execution.

    Sub-agents inherit the parent's checkpoint_ns and append their own layers,
    producing a multi-segment namespace separated by "|":
      - Main agent tool execution:   "tools:{task_uuid}"          (single segment)
      - Sub-agent internal event:    "tools:{task_uuid}|agent"    (multiple segments)
      - Sub-agent internal tool:     "tools:{uuid}|...|tools:{uuid2}" (multiple segments)

    A regular graph node that embeds a compiled agent is also a nested graph,
    but it starts with its node name instead of the parent task tool:
      - Regular nested agent:        "agent:{graph_uuid}|tools:{uuid}"

    Only namespaces rooted at ``tools:{task_uuid}`` represent a sub-agent
    launched through a task tool. Other nested graphs must continue to use
    normal tool events so they can be rendered in the main conversation.

    Returns None for main-agent namespaces and ordinary nested graph events.
    Returns the task_uuid from the root "tools:" segment for task sub-agents.
    """
    segments = checkpoint_ns.split("|")
    if len(segments) <= 1 or not segments[0].startswith("tools:"):
        # Main-agent events and ordinary nested graph events are not task
        # sub-agent events.
        return None
    return segments[0].split(":", 1)[1]


def _extract_tools_task_id(checkpoint_ns: str) -> str | None:
    """Extract the LangGraph task UUID from the first 'tools:{uuid}' segment.

    Unlike _extract_subagent_tool_call_id, this works for both single-segment
    (main-agent tool call) and multi-segment (sub-agent internal) namespaces.
    Used to build the sub_thread_id key that matches engine.py.
    """
    for seg in checkpoint_ns.split("|"):
        if seg.startswith("tools:"):
            return seg.split(":", 1)[1]
    return None


def _extract_task_subagent_type(tool_name: str, tool_input: Any, subagent_tool_names: set[str] | None) -> str | None:
    if not subagent_tool_names or tool_name not in subagent_tool_names:
        return None
    if tool_name != "task":
        return tool_name
    if not isinstance(tool_input, dict):
        return None
    subagent_type = tool_input.get("subagent_type")
    if not isinstance(subagent_type, str) or not subagent_type.strip():
        return None
    return subagent_type.strip()


def _is_subagent_tool_end(
    tool_name: str,
    tool_input: Any,
    subagent_tool_names: set[str] | None,
    active_subagent_tool_call_ids: set[str] | None,
    tool_call_id: str,
) -> bool:
    if not subagent_tool_names or tool_name not in subagent_tool_names:
        return False
    if tool_name != "task":
        return True
    if isinstance(tool_input, dict) and tool_input:
        return _extract_task_subagent_type(tool_name, tool_input, subagent_tool_names) is not None
    return bool(active_subagent_tool_call_ids and tool_call_id in active_subagent_tool_call_ids)


def _is_summarization_llm_event(event: dict) -> bool:
    """识别 SummarizationMiddleware 内部摘要 LLM 调用的流事件。

    摘要调用的 checkpoint_ns 形如
    ``NotifyingSummarizationMiddleware.before_model:<uuid>``，
    metadata 带 ``lc_source=summarization``。这类事件不属于正文：
    token 不渲染、用量另行标记，压缩本身走 summarization_* 自定义事件。
    """
    kind = event.get("event", "")
    if kind not in ("on_chat_model_stream", "on_chat_model_end", "on_chat_model_start"):
        return False
    metadata = event.get("metadata") or {}
    if metadata.get("lc_source") == "summarization":
        return True
    checkpoint_ns = metadata.get("langgraph_checkpoint_ns", "") or ""
    for seg in checkpoint_ns.split("|"):
        seg_name = seg.split(":", 1)[0]
        if "SummarizationMiddleware" in seg_name:
            return True
    return False


def _sanitize_summarize_reason(reason: Any) -> str:
    """消毒压缩失败原因，保证能安全塞进 HTML 注释 marker。"""
    text = str(reason or "")
    # 注释终结符与起始符必须破坏掉，否则会切开 <!-- --> 导致解析错乱
    text = text.replace("-->", "--〉").replace("<!--", "〈!--")
    # marker 是单行注释，换行全部压成空格
    text = " ".join(text.split())
    return text[:100]


def _sanitize_summarize_count(value: Any) -> int:
    """压缩计数只接受非负整数，其他一律归零，避免 marker 格式被污染。"""
    try:
        number = int(value)
    except (TypeError, ValueError):
        return 0
    return number if number > 0 else 0


def is_summarize_usage_row(row: dict) -> bool:
    """判断一行 usage 是否为摘要调用（不进正文轮次、不进前端面板）。"""
    return row.get("source") == "summarize"


def split_chat_usage_rounds(usage_rounds: list[dict]) -> list[dict]:
    """从混合 usage 里摘出正文轮次（过滤摘要行），供 SSE/前端/历史回放用。

    DB 落库（record_usage）用全量，展示侧用这个过滤后的。
    """
    return [r for r in usage_rounds if not is_summarize_usage_row(r)]


def format_sse_event(event_type: str, data: dict) -> str:
    """Format a single SSE event frame.

    Returns a string like:
        event: token
        data: {"type":"token","content":"hello"}

    """
    payload = json.dumps({"type": event_type, **data}, ensure_ascii=False)
    return f"event: {event_type}\ndata: {payload}\n\n"


SSE_HEARTBEAT = ": heartbeat\n\n"


def convert_stream_event(
    event: dict,
    subagent_tool_names: set[str] | None = None,
    subagent_display_map: dict[str, str] | None = None,
    active_subagent_tool_call_ids: set[str] | None = None,
) -> list[tuple[str, dict]]:
    """Convert an astream_events v2 event into SSE event tuples.

    Returns a list of (event_type, payload_dict) for each client-visible
    event produced by this single LangGraph event. May return an empty list
    if the event has no client-visible representation.
    """
    results: list[tuple[str, dict]] = []
    checkpoint_ns = _get_checkpoint_ns(event)
    sa_tool_call_id = _extract_subagent_tool_call_id(checkpoint_ns)
    is_in_subagent = sa_tool_call_id is not None
    kind = event.get("event", "")

    if _is_summarization_llm_event(event):
        # SummarizationMiddleware 内部的摘要 LLM 调用：不属于正文，不转 token，
        # 不计用量（用量侧同样跳过）。压缩本身通过 summarization_* 自定义事件通知。
        return results

    if kind == "on_chat_model_stream":
        chunk = event.get("data", {}).get("chunk")
        if chunk:
            additional = getattr(chunk, "additional_kwargs", None) or {}
            reasoning = additional.get("reasoning_content") or additional.get("reasoning")
            text = ""
            if hasattr(chunk, "content") and chunk.content:
                content = chunk.content
                if isinstance(content, list):
                    content = "".join(
                        p.get("text", "") if isinstance(p, dict) else str(p) for p in content
                    )
                text = content
            if is_in_subagent:
                if reasoning:
                    results.append(("subagent_thinking", {"tool_call_id": sa_tool_call_id, "content": reasoning}))
                if text:
                    results.append(("subagent_token", {"tool_call_id": sa_tool_call_id, "content": text}))
            else:
                if reasoning:
                    results.append(("thinking", {"content": reasoning}))
                if text:
                    results.append(("token", {"content": text}))

    elif kind == "on_tool_start":
        tool_name = event.get("name", "")
        tool_input = event.get("data", {}).get("input", {})
        if not isinstance(tool_input, (dict, list, str, int, float, bool, type(None))):
            tool_input = str(tool_input)
        # NOTE: LangGraph's ToolNode runs ALL tools inside "tools:{tc_id}" checkpoint_ns,
        # so is_in_subagent is True even for the main agent calling a sub-agent tool.
        # We MUST check by tool name first to correctly classify sub-agent invocations.
        subagent_type = _extract_task_subagent_type(tool_name, tool_input, subagent_tool_names)
        if subagent_type:
            # Main agent calling a sub-agent tool (is_in_subagent is False here
            # because the main-agent ToolNode has a single-segment checkpoint_ns).
            # Use _extract_tools_task_id (works for single-segment too) to get the
            # LangGraph task UUID, which matches the tc_id engine.py registers.
            tool_input_dict = tool_input if isinstance(tool_input, dict) else {}
            sa_tc_id = (
                _extract_tools_task_id(checkpoint_ns)  # LangGraph task UUID (single-segment OK)
                or event.get("run_id", "")             # fallback
            )
            display_args = (
                {k: v for k, v in tool_input_dict.items() if k != "tool_call_id"}
                if isinstance(tool_input, dict) else tool_input
            )
            display_name = (subagent_display_map or {}).get(subagent_type, subagent_type)
            query = ""
            if isinstance(tool_input_dict, dict):
                query = str(tool_input_dict.get("description") or tool_input_dict.get("query") or tool_input)
            else:
                query = str(tool_input)
            results.append(("tool_call", {
                "name": display_name,
                "tool_call_id": sa_tc_id,
                "run_id": sa_tc_id,
                "args": display_args,
                "is_subagent": True,
            }))
            start_payload = {
                "name": display_name,
                "tool_call_id": sa_tc_id,
                "query": query,
            }
            if subagent_type:
                start_payload["subagent_type"] = subagent_type
            results.append(("subagent_start", start_payload))
        elif is_in_subagent:
            # Sub-agent calling its own internal tool
            results.append(("subagent_tool_call", {
                "tool_call_id": sa_tool_call_id,
                "name": tool_name,
                "args": tool_input,
            }))
        else:
            # Regular main-agent tool call
            results.append(("tool_call", {
                "name": tool_name,
                "tool_call_id": _extract_tools_task_id(checkpoint_ns) or event.get("run_id", ""),
                "args": tool_input,
            }))

    elif kind == "on_tool_end":
        tool_name = event.get("name", "")
        tool_call_id = _extract_tools_task_id(checkpoint_ns) or event.get("run_id", "")
        output = event.get("data", {}).get("output", "")
        result_str, image_count, image_tokens = _tool_result_display(output)
        tool_input = event.get("data", {}).get("input", {})
        if _is_subagent_tool_end(tool_name, tool_input, subagent_tool_names, active_subagent_tool_call_ids, tool_call_id):
            # Main agent's sub-agent tool finished (single-segment checkpoint_ns)
            sa_tc_id_end = (
                _extract_tools_task_id(checkpoint_ns)  # LangGraph task UUID (matches on_tool_start)
                or event.get("run_id", "")             # fallback
            )
            is_error = result_str.startswith("[Sub-agent error:")
            status = "error" if is_error else "done"
            results.append(("subagent_done", {
                "tool_call_id": sa_tc_id_end,
                "result_preview": result_str[:150],
                "status": status,
                "is_error": is_error,
            }))
        elif is_in_subagent:
            # Sub-agent's internal tool finished
            is_error = result_str.startswith("[Tool error:") or result_str.startswith("Tool error:")
            status = "error" if is_error else "done"
            results.append(("subagent_tool_result", {
                "tool_call_id": sa_tool_call_id,
                "name": tool_name,
                "result": result_str,
                "status": status,
                "is_error": is_error,
                "image_count": image_count,
                "image_tokens": image_tokens,
            }))
        else:
            # Regular main-agent tool finished
            results.append(("tool_result", {
                "name": tool_name,
                "tool_call_id": _extract_tools_task_id(checkpoint_ns) or event.get("run_id", ""),
                "result": result_str,
                "image_count": image_count,
                "image_tokens": image_tokens,
            }))

    elif kind == "on_tool_error":
        tool_name = event.get("name", "")
        tool_call_id = (
            _extract_tools_task_id(checkpoint_ns)
            or event.get("data", {}).get("tool_call_id")
            or event.get("run_id", "")
        )
        tool_input = event.get("data", {}).get("input", {})
        error = event.get("data", {}).get("error", "")
        error_str = str(error) if error else "Tool execution error"
        if _is_subagent_tool_end(tool_name, tool_input, subagent_tool_names, active_subagent_tool_call_ids, tool_call_id):
            sa_tc_id_err = (
                _extract_tools_task_id(checkpoint_ns)
                or event.get("run_id", "")
            )
            results.append(("subagent_done", {
                "tool_call_id": sa_tc_id_err,
                "result_preview": error_str[:150],
                "status": "error",
                "is_error": True,
            }))
        elif is_in_subagent:
            results.append(("subagent_tool_result", {
                "tool_call_id": sa_tool_call_id,
                "name": tool_name,
                "result": error_str,
                "status": "error",
                "is_error": True,
            }))
        else:
            # Regular main-agent tool finished
            if _is_interrupt_pause(error):
                # interrupt() pauses the run to wait for user input; this is
                # not a failure — mark the card as awaiting an answer.
                results.append(("tool_result", {
                    "name": tool_name,
                    "tool_call_id": tool_call_id,
                    "result": "",
                    "status": "waiting_user",
                    "is_error": False,
                }))
            else:
                results.append(("tool_result", {
                    "name": tool_name,
                    "tool_call_id": tool_call_id,
                    "result": error_str,
                    "status": "error",
                    "is_error": True,
                }))

    elif kind == "on_custom_event":
        custom_name = event.get("name", "")
        data = event.get("data", {})
        tool_call_id = _extract_tools_task_id(checkpoint_ns) or event.get("run_id", "")

        if custom_name == "command_output":
            content = data.get("content", "")
            if content:
                results.append(("tool_output_chunk", {
                    "tool_call_id": tool_call_id,
                    "content": content,
                }))
        elif custom_name == "command_process_info":
            results.append(("tool_process_info", {
                "tool_call_id": tool_call_id,
                "pid": data.get("pid"),
                "command": data.get("command", ""),
            }))
        elif custom_name == "file_edit_diff":
            results.append(("tool_file_diff", {
                "tool_call_id": tool_call_id,
                "file": data.get("file", ""),
                "start_line": data.get("start_line", 1),
                "context_before": data.get("context_before", []),
                "removed": data.get("removed", []),
                "added": data.get("added", []),
                "context_after": data.get("context_after", []),
            }))
        elif custom_name == "file_write_preview":
            results.append(("tool_file_preview", {
                "tool_call_id": tool_call_id,
                "file": data.get("file", ""),
                "mode": data.get("mode", "rewrite"),
                "preview_lines": data.get("preview_lines", []),
                "total_lines": data.get("total_lines", 0),
                "start_line": data.get("start_line", 1),
            }))
        elif custom_name == "file_change_record":
            results.append(("file_change", {
                "session_id": data.get("session_id", ""),
                "round_number": data.get("round_number"),
                "file_path": data.get("file_path", ""),
                "change_type": data.get("change_type", ""),
                "old_string": data.get("old_string"),
                "new_string": data.get("new_string"),
                "move_destination": data.get("move_destination"),
                "line_start": data.get("line_start"),
                "context_before": data.get("context_before"),
                "context_after": data.get("context_after"),
                "tool_call_id": tool_call_id,
            }))
        elif custom_name == "file_change_git_snapshot":
            results.append(("file_change_git_snapshot", {
                "session_id": data.get("session_id", ""),
                "git_base_hash": data.get("git_base_hash", ""),
            }))
        elif custom_name == "summarization_start":
            results.append(("summarization_start", {
                "tool_call_id": sa_tool_call_id or "",
                "summarized_count": _sanitize_summarize_count(data.get("summarized_count", 0)),
                "total_count": _sanitize_summarize_count(data.get("total_count", 0)),
            }))
        elif custom_name == "summarization_done":
            results.append(("summarization_done", {
                "tool_call_id": sa_tool_call_id or "",
                "summarized_count": _sanitize_summarize_count(data.get("summarized_count", 0)),
                "kept_count": _sanitize_summarize_count(data.get("kept_count", 0)),
            }))
        elif custom_name == "summarization_failed":
            results.append(("summarization_failed", {
                "tool_call_id": sa_tool_call_id or "",
                "reason": _sanitize_summarize_reason(data.get("reason", "")),
            }))

    return results


def accumulate_display_state(
    event: dict,
    content_parts: list[str],
    tool_calls: list[dict[str, Any]],
    in_thinking: bool,
    subagent_tool_names: set[str] | None = None,
    thread_id: str | None = None,
    subagent_display_map: dict[str, str] | None = None,
    active_subagent_tool_call_ids: set[str] | None = None,
) -> bool:
    """Mirror the client display markers so history can replay the same layout.

    Mutates content_parts and tool_calls in place. Returns updated in_thinking flag.
    """
    kind = event.get("event", "")
    checkpoint_ns = _get_checkpoint_ns(event)
    sa_tool_call_id = _extract_subagent_tool_call_id(checkpoint_ns)
    is_in_subagent = sa_tool_call_id is not None

    if _is_summarization_llm_event(event):
        # 摘要 LLM 自己的输出：不进正文 content_parts，不留痕
        return in_thinking

    if kind == "on_chat_model_stream":
        chunk = event.get("data", {}).get("chunk")
        if not chunk:
            return in_thinking

        if not is_in_subagent:
            additional = getattr(chunk, "additional_kwargs", None) or {}
            reasoning = additional.get("reasoning_content") or additional.get("reasoning")
            if reasoning:
                if not in_thinking:
                    content_parts.append("<!--THINK_START-->")
                    in_thinking = True
                content_parts.append(reasoning)

            if hasattr(chunk, "content") and chunk.content:
                if in_thinking:
                    content_parts.append("<!--THINK_END-->")
                    in_thinking = False
                text = chunk.content
                if isinstance(text, list):
                    text = "".join(
                        p.get("text", "") if isinstance(p, dict) else str(p) for p in text
                    )
                content_parts.append(text)

    elif kind == "on_tool_start":
        tool_name = event.get("name", "")
        # PRIORITY: check by name first — LangGraph's ToolNode sets checkpoint_ns to
        # "tools:{tc_id}" for ALL tool calls, so is_in_subagent would be True even for
        # the main agent calling a sub-agent tool.  Name-based detection is reliable.
        tool_input = event.get("data", {}).get("input", {})
        subagent_type = _extract_task_subagent_type(tool_name, tool_input, subagent_tool_names)
        if subagent_type:
            # Main agent calling a sub-agent tool (single-segment checkpoint_ns here)
            if in_thinking:
                content_parts.append("<!--THINK_END-->")
                in_thinking = False
            tool_input_dict = tool_input if isinstance(tool_input, dict) else {}
            sa_tc_id = (
                _extract_tools_task_id(checkpoint_ns)  # LangGraph task UUID (matches engine.py)
                or event.get("run_id", "")             # fallback
            )
            display_args = (
                {k: v for k, v in tool_input_dict.items() if k != "tool_call_id"}
                if isinstance(tool_input, dict) else tool_input
            )
            sub_session_id = f"{thread_id}--sa--{sa_tc_id}" if thread_id else ""
            display_name = (subagent_display_map or {}).get(subagent_type, subagent_type)
            tool_idx = len(tool_calls)
            tool_calls.append({
                "name": display_name,
                "runId": sa_tc_id,
                "args": display_args,
                "status": "running",
                "is_subagent": True,
                "sub_session_id": sub_session_id,
                "startTime": int(time.time() * 1000),
            })
            content_parts.append(f"\n<!--TOOL:{tool_idx}-->\n")
        elif not is_in_subagent:
            # Regular main-agent tool call (not a sub-agent tool)
            if in_thinking:
                content_parts.append("<!--THINK_END-->")
                in_thinking = False
            tool_idx = len(tool_calls)
            tool_call_id = _extract_tools_task_id(checkpoint_ns) or event.get("run_id", "")
            tool_input = event.get("data", {}).get("input", {})
            if not isinstance(tool_input, (dict, list, str, int, float, bool, type(None))):
                tool_input = str(tool_input)
            if not any(tc.get("runId") == tool_call_id for tc in tool_calls):
                tool_calls.append({
                    "name": tool_name,
                    "runId": tool_call_id,
                    "args": tool_input,
                    "status": "running",
                    "startTime": int(time.time() * 1000),
                })
                content_parts.append(f"\n<!--TOOL:{tool_idx}-->\n")
        # else: sub-agent's internal tool call (is_in_subagent=True, not a subagent tool) — skip

    elif kind == "on_tool_end":
        tool_name = event.get("name", "")
        tool_input = event.get("data", {}).get("input", {})
        tool_call_id = _extract_tools_task_id(checkpoint_ns) or event.get("run_id", "")
        if _is_subagent_tool_end(tool_name, tool_input, subagent_tool_names, active_subagent_tool_call_ids, tool_call_id):
            # Main agent's sub-agent tool finished
            raw_output = event.get("data", {}).get("output", "")
            result_str, image_count, image_tokens = _tool_result_display(raw_output)
            sa_tc_id = (
                _extract_tools_task_id(checkpoint_ns)  # LangGraph task UUID (matches on_tool_start)
                or event.get("run_id", "")             # fallback
            )
            for tc in tool_calls:
                if tc.get("runId") == sa_tc_id and tc.get("is_subagent"):
                    start_time = tc.get("startTime")
                    tc["status"] = "error" if result_str.startswith("[Sub-agent error:") else "done"
                    tc["result"] = result_str
                    tc["duration"] = int(time.time() * 1000) - start_time if start_time else None
                    tc["resultLength"] = len(result_str)
                    tc["resultImageCount"] = image_count
                    tc["resultImageTokens"] = image_tokens
                    break
        elif not is_in_subagent:
            # Regular main-agent tool finished
            raw_output = event.get("data", {}).get("output", "")
            result_str, image_count, image_tokens = _tool_result_display(raw_output)
            tool_call_id = _extract_tools_task_id(checkpoint_ns) or event.get("run_id", "")
            tool_call = next(
                (tc for tc in tool_calls if tc.get("runId") == tool_call_id), None,
            )
            if tool_call:
                start_time = tool_call.get("startTime")
                tool_call["result"] = result_str
                tool_call["status"] = "done"
                tool_call["duration"] = int(time.time() * 1000) - start_time if start_time else None
                tool_call["resultLength"] = len(result_str)
                tool_call["resultImageCount"] = image_count
                tool_call["resultImageTokens"] = image_tokens
        # else: sub-agent's internal tool result (is_in_subagent=True, not a subagent tool) — skip

    elif kind == "on_tool_error":
        tool_name = event.get("name", "")
        tool_input = event.get("data", {}).get("input", {})
        tool_call_id = (
            _extract_tools_task_id(checkpoint_ns)
            or event.get("data", {}).get("tool_call_id")
            or event.get("run_id", "")
        )
        error = event.get("data", {}).get("error", "")
        error_str = str(error) if error else "Tool execution error"
        if _is_subagent_tool_end(tool_name, tool_input, subagent_tool_names, active_subagent_tool_call_ids, tool_call_id):
            sa_tc_id = (
                _extract_tools_task_id(checkpoint_ns)
                or event.get("run_id", "")
            )
            for tc in tool_calls:
                if tc.get("runId") == sa_tc_id and tc.get("is_subagent"):
                    start_time = tc.get("startTime")
                    tc["status"] = "error"
                    tc["result"] = error_str
                    tc["duration"] = int(time.time() * 1000) - start_time if start_time else None
                    tc["resultLength"] = len(error_str)
                    break
        elif not is_in_subagent:
            tool_call = next(
                (tc for tc in tool_calls if tc.get("runId") == tool_call_id), None,
            )
            if tool_call:
                start_time = tool_call.get("startTime")
                if _is_interrupt_pause(error):
                    # Paused on interrupt(): keep the card open awaiting the
                    # user's answer; the resume stream flips it back to done.
                    tool_call["result"] = ""
                    tool_call["status"] = "waiting_user"
                else:
                    tool_call["result"] = error_str
                    tool_call["status"] = "error"
                    tool_call["duration"] = int(time.time() * 1000) - start_time if start_time else None
                    tool_call["resultLength"] = len(error_str)

    elif kind == "on_custom_event":
        # 文件 diff / 写入预览只走 SSE 推送时，刷新后历史里就没有了。
        # 这里把它们挂到同一 tool_call 上，随 tool_calls 一起入库，
        # 历史接口原样返回，前端刷新后直接渲染当时的 diff。
        # 注：custom 事件在子 Agent 内部执行时带多段 ns，
        # _extract_tools_task_id 取的是第一段（父 task 工具），不是内部工具
        # 自己的 id —— 内层调用目前走 subagent_tracker 存子会话，
        # 所以这里只挂主 Agent 自己的工具（单段 ns），避免挂错位置。
        custom_name = event.get("name", "")
        data = event.get("data", {})
        if not isinstance(data, dict):
            return in_thinking
        if custom_name in ("summarization_done", "summarization_failed"):
            # 子 Agent 内部压缩走子会话留痕（subagent_tracker），这里跳过，
            # 避免写进主会话 content_parts 造成串会话。
            if is_in_subagent:
                return in_thinking
            # 压缩留痕：写一条 marker 进正文，随消息一起入库，历史回放可渲染。
            summarized = _sanitize_summarize_count(data.get("summarized_count", 0))
            if custom_name == "summarization_done":
                kept = _sanitize_summarize_count(data.get("kept_count", 0))
                content_parts.append(
                    f"\n<!--SUMMARIZE:{summarized}:{kept}-->\n"
                )
            else:
                reason = _sanitize_summarize_reason(data.get("reason", ""))
                content_parts.append(
                    f"\n<!--SUMMARIZE_FAIL:{reason}-->\n"
                )
            return in_thinking
        if custom_name not in ("file_edit_diff", "file_write_preview"):
            return in_thinking
        if is_in_subagent:
            # 子 Agent 内部工具的 custom 事件：ns 第一段是父 task 工具，
            # 挂到主 tool_calls 会错位；内层调用走子会话持久化，这里跳过
            # （与 on_tool_start/end 跳过内层调用的逻辑一致）。
            return in_thinking
        tool_call_id = _extract_tools_task_id(checkpoint_ns) or event.get("run_id", "")
        if tool_call_id:
            tool_call = next(
                (tc for tc in tool_calls if tc.get("runId") == tool_call_id), None,
            )
            if tool_call is not None:
                if custom_name == "file_edit_diff":
                    tool_call["fileDiff"] = {
                        "file": data.get("file", ""),
                        "start_line": data.get("start_line", 1),
                        "context_before": data.get("context_before", []) or [],
                        "removed": data.get("removed", []) or [],
                        "added": data.get("added", []) or [],
                        "context_after": data.get("context_after", []) or [],
                    }
                elif custom_name == "file_write_preview":
                    tool_call["filePreview"] = {
                        "file": data.get("file", ""),
                        "mode": data.get("mode", "rewrite"),
                        "preview_lines": data.get("preview_lines", []) or [],
                        "total_lines": data.get("total_lines", 0),
                        "start_line": data.get("start_line", 1),
                    }

    return in_thinking


def resolve_model_identity(
    event: dict,
    default_model_id: str = "",
    model_map: dict | None = None,
) -> str:
    """Resolve the configured model_id for an on_chat_model_end event.

    Priority (token_stats.md §4.1):
    1. reported name (response_metadata.model_name / metadata.ls_model_name)
       matched against the config map — by model_id first, then raw_model_id
       (a proxy may report the upstream name instead of our alias);
    2. the current request's model_id (default_model_id);
    3. "unknown" — a row with a token count is worth more than no row.
    """
    output = event.get("data", {}).get("output")
    resp_meta = getattr(output, "response_metadata", None) or {}
    reported = resp_meta.get("model_name") or resp_meta.get("model") or ""
    if not reported:
        reported = (event.get("metadata") or {}).get("ls_model_name") or ""

    if model_map:
        info = model_map.get(reported) or model_map.get(default_model_id)
        if info is not None:
            return getattr(info, "model_id", "") or default_model_id

    if default_model_id:
        return default_model_id
    if model_map and reported in model_map:
        return reported
    return reported or "unknown"


def accumulate_usage(
    event: dict,
    usage_rounds: list[dict],
    *,
    default_model_id: str = "",
    model_map: dict | None = None,
) -> None:
    """Extract token usage from on_chat_model_end events.

    Appends a usage dict to usage_rounds if the event is on_chat_model_end.
    Sub-agent LLM calls are NOT skipped anymore — they are tagged
    role="sub" with sub_session_id so usage_recorder can attribute them
    (token_stats.md §4.1).
    """
    kind = event.get("event", "")
    if kind != "on_chat_model_end":
        return

    if _is_summarization_llm_event(event):
        # 摘要调用单独记 source="summarize"，不混入正文轮次
        _append_summarization_usage(
            event, usage_rounds,
            default_model_id=default_model_id,
            model_map=model_map,
        )
        return

    checkpoint_ns = _get_checkpoint_ns(event)
    sub_id = _extract_subagent_tool_call_id(checkpoint_ns)

    output = event.get("data", {}).get("output")
    if not output:
        usage_rounds.append({
            "input_tokens": 0, "output_tokens": 0, "total_tokens": 0,
            "cache_read_tokens": 0, "cache_write_tokens": 0,
            "role": "sub" if sub_id else "main",
            "sub_session_id": sub_id or "",
            "model_id": "unknown",
            "raw_model_id": "",
            "provider": "",
        })
        return

    meta = getattr(output, "usage_metadata", None)
    if meta is None and hasattr(output, "response_metadata"):
        resp_meta = output.response_metadata or {}
        meta = resp_meta.get("token_usage") or resp_meta.get("usage")

    model_id = resolve_model_identity(event, default_model_id, model_map)
    info = (model_map or {}).get(model_id) if model_map else None

    if meta:
        def _get(obj: Any, key: str, default: int = 0) -> int:
            if isinstance(obj, dict):
                return obj.get(key, default)
            return getattr(obj, key, default)

        input_t = _get(meta, "input_tokens", 0) or _get(meta, "prompt_tokens", 0)
        output_t = _get(meta, "output_tokens", 0) or _get(meta, "completion_tokens", 0)
        total_t = _get(meta, "total_tokens", 0) or (input_t + output_t)

        if isinstance(meta, dict):
            details = meta.get("input_token_details") or {}
        else:
            details = getattr(meta, "input_token_details", None) or {}

        def _d(key: str) -> int:
            if not details:
                return 0
            return details.get(key, 0) if isinstance(details, dict) else getattr(details, key, 0)

        cache_read = _d("cache_read")
        cache_write = _d("cache_creation")

        if isinstance(meta, dict):
            out_details = meta.get("output_token_details") or {}
        else:
            out_details = getattr(meta, "output_token_details", None) or {}
        if out_details:
            reasoning = out_details.get("reasoning", 0) if isinstance(out_details, dict) else getattr(out_details, "reasoning", 0)
        else:
            reasoning = 0

        usage_rounds.append({
            "input_tokens": input_t or 0,
            "output_tokens": output_t or 0,
            "total_tokens": total_t or 0,
            "cache_read_tokens": cache_read or 0,
            "cache_write_tokens": cache_write or 0,
            "reasoning_tokens": reasoning or 0,
            "role": "sub" if sub_id else "main",
            "sub_session_id": sub_id or "",
            "model_id": model_id,
            "raw_model_id": getattr(info, "raw_model_id", "") if info else "",
            "provider": getattr(info, "provider", "") if info else "",
        })
    else:
        usage_rounds.append({
            "input_tokens": 0, "output_tokens": 0, "total_tokens": 0,
            "cache_read_tokens": 0, "cache_write_tokens": 0,
            "role": "sub" if sub_id else "main",
            "sub_session_id": sub_id or "",
            "model_id": model_id,
            "raw_model_id": getattr(info, "raw_model_id", "") if info else "",
            "provider": getattr(info, "provider", "") if info else "",
        })


def _append_summarization_usage(
    event: dict,
    usage_rounds: list[dict],
    *,
    default_model_id: str = "",
    model_map: dict | None = None,
) -> None:
    """摘要 LLM 调用的用量：单独记一行，带 source 标记，不混入正文轮次。

    下游 record_usage 按行内 source 分流落库（chat/title/summarize/automation），
    统计页可单独展示或过滤。子会话内的压缩按 role=sub 归属子会话，
    与普通调用的归属规则一致（token_stats.md §9 第 12 条）。
    """
    checkpoint_ns = _get_checkpoint_ns(event)
    sub_id = _extract_subagent_tool_call_id(checkpoint_ns)
    output = event.get("data", {}).get("output")
    model_id = resolve_model_identity(event, default_model_id, model_map)
    info = (model_map or {}).get(model_id) if model_map else None

    def _get(obj: Any, key: str, default: int = 0) -> int:
        if obj is None:
            return default
        if isinstance(obj, dict):
            return obj.get(key, default)
        return getattr(obj, key, default)

    meta = getattr(output, "usage_metadata", None) if output else None
    input_t = output_t = total_t = cache_read = cache_write = reasoning = 0
    if meta:
        input_t = _get(meta, "input_tokens", 0) or _get(meta, "prompt_tokens", 0)
        output_t = _get(meta, "output_tokens", 0) or _get(meta, "completion_tokens", 0)
        total_t = _get(meta, "total_tokens", 0) or (input_t + output_t)
        details = _get(meta, "input_token_details", None) or {}
        cache_read = _get(details, "cache_read", 0)
        cache_write = _get(details, "cache_creation", 0)
        out_details = _get(meta, "output_token_details", None) or {}
        reasoning = _get(out_details, "reasoning", 0)

    usage_rounds.append({
        "input_tokens": input_t or 0,
        "output_tokens": output_t or 0,
        "total_tokens": total_t or 0,
        "cache_read_tokens": cache_read or 0,
        "cache_write_tokens": cache_write or 0,
        "reasoning_tokens": reasoning or 0,
        "role": "sub" if sub_id else "main",
        "sub_session_id": sub_id or "",
        "model_id": model_id,
        "raw_model_id": getattr(info, "raw_model_id", "") if info else "",
        "provider": getattr(info, "provider", "") if info else "",
        "source": "summarize",
    })


def _class_names(error: BaseException) -> set[str]:
    return {cls.__name__ for cls in type(error).__mro__}


def _status_code(error: BaseException) -> int | None:
    status = getattr(error, "status_code", None)
    if isinstance(status, int):
        return status
    response = getattr(error, "response", None)
    status = getattr(response, "status_code", None)
    return status if isinstance(status, int) else None


def _is_timeout_error(error: BaseException) -> bool:
    return bool(_class_names(error) & {
        "TimeoutError", "TimeoutException", "APITimeoutError",
        "ReadTimeout", "ConnectTimeout", "PoolTimeout",
    })


def _is_connection_error(error: BaseException) -> bool:
    return bool(_class_names(error) & {
        "APIConnectionError", "ConnectError", "ConnectionError",
        "ConnectionResetError", "RemoteProtocolError", "ReadError",
        "WriteError", "NetworkError",
    })


def _timeout_info() -> dict:
    return {
        "title": "请求超时",
        "detail": "AI 模型响应超时，可能是模型负载过高或网络不稳定。",
        "suggestions": ["稍后重试", "尝试减少输入内容长度", "检查网络连接"],
        "error_code": "TIMEOUT",
    }


def _connection_info() -> dict:
    return {
        "title": "模型服务器连接失败",
        "detail": "无法连接到 AI 模型服务器，请检查网络或服务器状态。",
        "suggestions": ["检查服务器地址和端口是否正确", "确认 AI 模型网关服务是否在运行", "检查防火墙或网络代理设置"],
        "error_code": "CONNECTION_FAILED",
    }


def _server_unavailable_info(status: int | None, msg: str) -> dict:
    if status is not None:
        detail = f"AI 模型服务端返回 HTTP {status}，可能是网关/上游服务异常或正在维护。"
    else:
        detail = "AI 模型服务端返回 5xx 错误，可能是服务负载过高或正在维护。"
        if msg:
            detail = f"{detail}\n{msg}"
    return {
        "title": "AI 模型服务暂时不可用",
        "detail": detail,
        "suggestions": ["等待几秒后重试", "如持续不可用，切换其他模型/渠道或联系服务商"],
        "error_code": "SERVER_UNAVAILABLE",
    }


def categorize_error(error: BaseException) -> dict:
    """Categorize an exception into structured Chinese error info for the frontend."""
    msg = safe_error_text(error)
    msg_lower = msg.lower()
    status = _status_code(error)
    names = _class_names(error)

    if "CancelledError" in names:
        return {
            "title": "请求已取消",
            "detail": "本轮请求已取消，未继续执行。",
            "suggestions": ["如需继续，请重新发送消息"],
            "error_code": "CANCELLED",
        }

    if status in (401, 403):
        return {
            "title": "API 密钥认证失败",
            "detail": f"AI 模型的 API 密钥无效或无权限（HTTP {status}）。",
            "suggestions": ["检查配置文件中的 API Key 是否正确", "确认 API Key 是否有对应模型的访问权限", "如已更换密钥，请更新配置后重试"],
            "error_code": "AUTH_FAILED",
        }

    if status == 429:
        return {
            "title": "请求频率超限",
            "detail": "向 AI 模型的请求频率超过限制，已被暂时限流。",
            "suggestions": ["等待一段时间后重试", "降低请求并发数", "联系服务商提升配额"],
            "error_code": "RATE_LIMITED",
        }

    if status == 404:
        return {
            "title": "模型不存在或不可用",
            "detail": "请求的 AI 模型不存在或当前不可用（HTTP 404）。",
            "suggestions": ["检查选择的模型名称是否正确", "确认该模型在 API 服务商处可用", "尝试切换其他模型"],
            "error_code": "MODEL_NOT_FOUND",
        }

    if status in (408, 524):
        return _timeout_info()

    if status is not None and 500 <= status <= 599:
        return _server_unavailable_info(status, msg)

    if _is_timeout_error(error):
        return _timeout_info()

    if _is_connection_error(error):
        return _connection_info()

    if isinstance(error, SQLAlchemyError):
        return {
            "title": "服务端数据存储失败",
            "detail": f"服务端数据库操作失败：{msg}",
            "suggestions": ["检查数据库连接、磁盘空间和数据库状态", "稍后重试", "如持续失败请联系管理员"],
            "error_code": "STORAGE_ERROR",
        }

    if any(k in msg_lower for k in (
        "401", "unauthorized", "authentication", "api key",
        "incorrect api", "invalid key", "auth failed", "credentials",
    )):
        return {
            "title": "API 密钥认证失败",
            "detail": "AI 模型的 API 密钥无效或未授权，请求被拒绝。",
            "suggestions": ["检查配置文件中的 API Key 是否正确", "确认 API Key 是否有对应模型的访问权限", "如已更换密钥，请更新配置后重试"],
            "error_code": "AUTH_FAILED",
        }

    if any(k in msg_lower for k in ("429", "rate limit", "too many requests", "rate_limit")):
        return {
            "title": "请求频率超限",
            "detail": "向 AI 模型的请求频率超过限制，已被暂时限流。",
            "suggestions": ["等待一段时间后重试", "降低请求并发数", "联系服务商提升配额"],
            "error_code": "RATE_LIMITED",
        }

    if any(k in msg_lower for k in ("model not found", "does not exist", "model `")):
        return {
            "title": "模型不存在或不可用",
            "detail": f"请求的 AI 模型不存在或当前不可用。\n{msg}",
            "suggestions": ["检查选择的模型名称是否正确", "确认该模型在 API 服务商处可用", "尝试切换其他模型"],
            "error_code": "MODEL_NOT_FOUND",
        }

    if any(k in msg_lower for k in (
        "connection refused", "connection error", "connection failed",
        "cannot connect", "connectionreset", "connection_reset",
        "connect failed", "no route to host", "name or service not known",
        "getaddrinfo failed",
    )):
        return _connection_info()

    if any(k in msg_lower for k in ("timeout", "timed out", "deadline exceeded")):
        return _timeout_info()

    if any(k in msg_lower for k in ("content filter", "content_filter", "safety", "blocked")):
        return {
            "title": "内容被安全策略拦截",
            "detail": "请求内容被 AI 模型的安全审查机制拦截。",
            "suggestions": ["修改输入内容后重试", "避免使用敏感或违规词汇"],
            "error_code": "CONTENT_FILTERED",
        }

    if any(k in msg_lower for k in ("insufficient", "quota", "balance", "billing", "payment")):
        return {
            "title": "账户配额不足",
            "detail": "API 账户配额或余额不足，无法继续请求。",
            "suggestions": ["检查 API 账户余额", "联系服务商增加配额"],
            "error_code": "INSUFFICIENT_QUOTA",
        }

    if re.search(r"\b5\d{2}\b", msg_lower):
        return _server_unavailable_info(None, msg)

    return {
        "title": "AI 模型接口请求失败",
        "detail": msg,
        "suggestions": ["请稍后重试，如问题持续请联系管理员"],
        "error_code": "UNKNOWN_ERROR",
    }


def build_error_event(error: BaseException) -> dict:
    """Build the SSE error payload: always non-empty detail/message/tech_detail."""
    try:
        info = categorize_error(error)
    except BaseException:
        info = {
            "title": "AI 模型接口请求失败",
            "detail": f"{type(error).__name__}: 未能解析错误详情",
            "suggestions": ["请稍后重试，如问题持续请查看服务端日志"],
            "error_code": "UNKNOWN_ERROR",
        }

    # 归纳只做辅助；原始异常永远是正文第一行，不能被分类文案吞掉。
    try:
        raw = safe_error_text(error, limit=800)
    except BaseException:
        raw = type(error).__name__
    summary = str(info.get("detail") or "").strip()
    if summary:
        info["detail"] = f"原始错误：{summary}" if raw in summary else f"原始错误：{raw}\n\n{summary}"
    else:
        info["detail"] = f"原始错误：{raw}"

    try:
        info["tech_detail"] = safe_traceback_text(error)
    except BaseException:
        info["tech_detail"] = type(error).__name__
    try:
        info["message"] = safe_error_text(error)
    except BaseException:
        info["message"] = type(error).__name__
    return info
