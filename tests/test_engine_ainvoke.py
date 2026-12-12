import pytest
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command

from lc_agent.app import LcAgentApp
from lc_agent.core.engine import AgentEngine
from lc_agent.core.permissions import PermissionsService
from lc_agent.db.engine import reset_engine
from lc_agent.tools.registry import ToolRegistry


def _probe_clock(timezone: str = "UTC") -> str:
    """Return a fixed time for the given timezone."""
    return f"2026-01-01 12:00:00 ({timezone})"


@pytest.fixture(autouse=True)
def _probe_tool(monkeypatch):
    """Register a test-only tool on a private copy of the global registry."""
    monkeypatch.setattr(ToolRegistry, "_global_tools", dict(ToolRegistry._global_tools))
    ToolRegistry().register(_probe_clock, name="probe_clock", group="utility")


class _ToolCallingFakeModel(GenericFakeChatModel):
    """Fake chat model that accepts tool binding and replays scripted messages."""

    def bind_tools(self, tools, **kwargs):
        return self


def _engine_with_script(sample_config, monkeypatch, messages, permissions=None) -> AgentEngine:
    engine = AgentEngine(sample_config, checkpointer=InMemorySaver())
    # 流式路径会丢掉 tool_calls，测试只关心调用结果，固定走非流式
    model = _ToolCallingFakeModel(messages=iter(messages), disable_streaming=True)
    monkeypatch.setattr(engine, "_create_llm", lambda model_info, model_id, llm_params=None: model)
    monkeypatch.setattr(engine, "_build_summarization_middleware", lambda preset: [])
    if permissions is not None:
        engine._permissions_service = permissions
    return engine


def _time_tool_call() -> AIMessage:
    return AIMessage(
        content="",
        tool_calls=[{"name": "probe_clock", "args": {"timezone": "UTC"}, "id": "call_time_1"}],
    )


@pytest.mark.asyncio
async def test_ainvoke_returns_final_state_without_interrupts(sample_config, monkeypatch):
    engine = _engine_with_script(sample_config, monkeypatch, [AIMessage(content="你好")])

    output = await engine.ainvoke("hi", "thread-plain", preset_id="chat")

    assert output.interrupts == ()
    messages = output.value["messages"]
    assert messages[0].content == "hi"
    assert messages[-1].content == "你好"


@pytest.mark.asyncio
async def test_ainvoke_pauses_for_approval_and_resumes(sample_config, monkeypatch, tmp_path):
    permissions = PermissionsService(permissions_path=tmp_path / "permissions.jsonc")
    engine = _engine_with_script(
        sample_config,
        monkeypatch,
        [_time_tool_call(), AIMessage(content="现在时间已查到")],
        permissions=permissions,
    )

    paused = await engine.ainvoke("现在几点", "thread-hitl", preset_id="power")

    assert len(paused.interrupts) == 1
    request = paused.interrupts[0].value
    assert request["action_requests"][0]["name"] == "probe_clock"

    resumed = await engine.ainvoke(
        Command(resume={paused.interrupts[0].id: {"decisions": [{"type": "approve"}]}}),
        "thread-hitl",
        preset_id="power",
    )

    assert resumed.interrupts == ()
    messages = resumed.value["messages"]
    tool_results = [m for m in messages if m.type == "tool"]
    assert len(tool_results) == 1
    assert "(UTC)" in tool_results[0].content
    assert messages[-1].content == "现在时间已查到"


@pytest.mark.asyncio
async def test_aget_state_returns_pending_interrupt(sample_config, monkeypatch, tmp_path):
    permissions = PermissionsService(permissions_path=tmp_path / "permissions.jsonc")
    engine = _engine_with_script(
        sample_config, monkeypatch, [_time_tool_call(), AIMessage(content="ok")], permissions=permissions,
    )
    await engine.ainvoke("现在几点", "thread-state", preset_id="power")

    snapshot = await engine.aget_state("thread-state", preset_id="power")

    assert [m.type for m in snapshot.values["messages"]] == ["human", "ai"]
    assert len(snapshot.interrupts) == 1


@pytest.mark.asyncio
async def test_ainvoke_runs_allowlisted_tool_without_pausing(sample_config, monkeypatch, tmp_path):
    permissions = PermissionsService(permissions_path=tmp_path / "permissions.jsonc")
    permissions.set_allowlist(["probe_clock"])
    engine = _engine_with_script(
        sample_config,
        monkeypatch,
        [_time_tool_call(), AIMessage(content="完成")],
        permissions=permissions,
    )

    output = await engine.ainvoke("现在几点", "thread-allow", preset_id="power")

    assert output.interrupts == ()
    assert any(m.type == "tool" for m in output.value["messages"])
    assert output.value["messages"][-1].content == "完成"


@pytest.mark.asyncio
async def test_ainvoke_rejects_project_mode_without_root(sample_config, monkeypatch):
    from lc_agent.core.models import AgentPreset

    engine = _engine_with_script(sample_config, monkeypatch, [AIMessage(content="x")])
    engine.add_preset(AgentPreset(
        id="proj", name="proj", system_prompt="s", default_model="test-model", project_mode=True,
    ))

    with pytest.raises(ValueError, match="project_root"):
        await engine.ainvoke("hi", "thread-proj", preset_id="proj")


@pytest.mark.asyncio
async def test_chat_returns_last_message_text(sample_config, monkeypatch):
    engine = _engine_with_script(sample_config, monkeypatch, [AIMessage(content="答案")])

    assert await engine.chat("问题", "thread-chat", preset_id="chat") == "答案"


@pytest.mark.asyncio
async def test_runtime_can_skip_automation_and_wait_for_mcp(tmp_path, sample_config):
    reset_engine()
    config = {
        **sample_config,
        "database": {
            "url": f"sqlite+aiosqlite:///{tmp_path / 'data.db'}",
            "checkpoint_path": str(tmp_path / "checkpoints.db"),
        },
        "memory": {"enabled": False},
        "permissions": {"path": str(tmp_path / "permissions.jsonc")},
        "mcpServers": {},
    }
    app = LcAgentApp(config)

    async with app.runtime(start_automation=False, wait_for_mcp=True):
        assert app.automation_scheduler.scheduler.running is False
        assert app.engine._checkpointer is not None

    reset_engine()
