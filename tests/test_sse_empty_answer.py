"""SSE 收尾：只有思考、没有回答的轮次必须报错，不能静默 done。"""
from types import SimpleNamespace

import pytest

from lc_agent.server import persistence, run_session, sse


def _chunk_event(content="", reasoning=None):
    additional = {"reasoning_content": reasoning} if reasoning is not None else {}
    return {
        "event": "on_chat_model_stream",
        "run_id": "run1",
        "metadata": {},
        "data": {"chunk": SimpleNamespace(content=content, additional_kwargs=additional)},
    }


def _usage_event():
    return {
        "event": "on_chat_model_end",
        "run_id": "run1",
        "metadata": {},
        "data": {"output": SimpleNamespace(
            usage_metadata={
                "input_tokens": 10,
                "output_tokens": 5,
                "total_tokens": 15,
                "output_token_details": {"reasoning": 5},
            },
            response_metadata={"model_name": "test-model"},
        )},
    }


class FakeEngine:
    recursion_limit = 25

    def __init__(self, events):
        self._events = events

    def get_models(self):
        return []

    def _resolve_preset(self, preset_id):
        return SimpleNamespace(project_mode=False, project_root=None)

    def get_subagent_tool_names(self, *args, **kwargs):
        return set()

    def get_subagent_display_name_map(self, *args, **kwargs):
        return {}

    def _find_model(self, model_id):
        return None

    def _get_or_build_agent(self, *args, **kwargs):
        return SimpleNamespace(aget_state=self.aget_state)

    async def aget_state(self, config):
        return SimpleNamespace(tasks=[])

    async def reset_thread(self, thread_id):
        return None

    async def chat_stream(self, *args, **kwargs):
        for event in self._events:
            yield event


async def _run_send_stream(monkeypatch, thread_id, events):
    async def fake_noop(*args, **kwargs):
        return None

    async def fake_count(*args, **kwargs):
        return 0

    async def fake_user_count(*args, **kwargs):
        return 1

    saved_messages = []

    async def fake_save_ui_message(*args, **kwargs):
        saved_messages.append((args, kwargs))

    monkeypatch.setattr(sse, "_engine", FakeEngine(events))
    monkeypatch.setattr(sse, "record_usage", fake_noop)
    monkeypatch.setattr(persistence, "ensure_session", fake_noop)
    monkeypatch.setattr(persistence, "get_session_message_count", fake_count)
    monkeypatch.setattr(persistence, "get_session_user_message_count", fake_user_count)
    monkeypatch.setattr(persistence, "save_ui_message", fake_save_ui_message)
    monkeypatch.setattr(persistence, "truncate_from_message", fake_noop)
    monkeypatch.setattr(persistence, "increment_session_message_count", fake_noop)

    async def fake_disconnected():
        return False

    request = SimpleNamespace(
        app=SimpleNamespace(state=SimpleNamespace(auth_service=None)),
        is_disconnected=fake_disconnected,
    )
    req = sse.RunStreamRequest(input=[{"type": "text", "text": "hello"}], preset_id="power", model="")

    try:
        response = await sse._send_stream(thread_id, req, request)
        chunks = []
        async for chunk in response.body_iterator:
            chunks.append(chunk.decode() if isinstance(chunk, bytes) else chunk)
    finally:
        run_session._sessions.pop(thread_id, None)

    return "".join(chunks), saved_messages


@pytest.mark.asyncio
async def test_send_stream_emits_empty_answer_error(monkeypatch):
    body, saved = await _run_send_stream(
        monkeypatch,
        "thread-empty-answer",
        [_chunk_event(reasoning="只有思考，没有回答"), _usage_event()],
    )

    assert "EMPTY_ANSWER" in body
    assert "event: error" in body
    assert "event: done" not in body
    assert saved


@pytest.mark.asyncio
async def test_send_stream_thinking_plus_answer_still_done(monkeypatch):
    body, saved = await _run_send_stream(
        monkeypatch,
        "thread-thinking-and-answer",
        [
            _chunk_event(reasoning="内部思考"),
            _chunk_event(content="最终回答"),
            _usage_event(),
        ],
    )

    assert "EMPTY_ANSWER" not in body
    assert "event: done" in body
    assert saved
