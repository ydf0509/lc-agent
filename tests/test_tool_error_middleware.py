import pytest
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command

from lc_agent.core.engine import AgentEngine
from lc_agent.core.permissions import PermissionsService
from lc_agent.tools.registry import ToolRegistry


def _broken_sync(path: str) -> str:
    """Read a file."""
    raise PermissionError(f"Access denied: {path!r} is outside allowed directories")


async def _broken_async(query: str) -> str:
    """Search something."""
    raise RuntimeError("backend unavailable")


@pytest.fixture(autouse=True)
def _broken_tools(monkeypatch):
    """Register test-only failing tools on a private copy of the global registry."""
    monkeypatch.setattr(ToolRegistry, "_global_tools", dict(ToolRegistry._global_tools))
    registry = ToolRegistry()
    registry.register(_broken_sync, name="broken_sync", group="utility")
    registry.register(_broken_async, name="broken_async", group="utility")


class _ToolCallingFakeModel(GenericFakeChatModel):
    def bind_tools(self, tools, **kwargs):
        return self


def _engine(sample_config, monkeypatch, messages, tmp_path, allow=None) -> AgentEngine:
    engine = AgentEngine(sample_config, checkpointer=InMemorySaver())
    model = _ToolCallingFakeModel(messages=iter(messages), disable_streaming=True)
    monkeypatch.setattr(engine, "_create_llm", lambda model_info, model_id, llm_params=None: model)
    monkeypatch.setattr(engine, "_build_summarization_middleware", lambda preset: [])
    permissions = PermissionsService(permissions_path=tmp_path / "permissions.jsonc")
    permissions.set_allowlist(allow or [])
    engine._permissions_service = permissions
    return engine


def _call(name: str, args: dict, call_id: str = "call_1") -> AIMessage:
    return AIMessage(content="", tool_calls=[{"name": name, "args": args, "id": call_id}])


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "tool, args, error_text",
    [
        ("broken_sync", {"path": "C:/tmp/x"}, "PermissionError"),
        ("broken_async", {"query": "q"}, "RuntimeError: backend unavailable"),
    ],
)
async def test_tool_exception_is_returned_to_model(sample_config, monkeypatch, tmp_path, tool, args, error_text):
    engine = _engine(
        sample_config, monkeypatch, [_call(tool, args), AIMessage(content="换个方式完成了")], tmp_path, allow=[tool],
    )

    output = await engine.ainvoke("做点事", "thread-err", preset_id="power")

    assert output.interrupts == ()
    tool_messages = [m for m in output.value["messages"] if m.type == "tool"]
    assert len(tool_messages) == 1
    assert tool_messages[0].status == "error"
    assert error_text in tool_messages[0].content
    assert output.value["messages"][-1].content == "换个方式完成了"


@pytest.mark.asyncio
async def test_ask_user_interrupt_still_pauses(sample_config, monkeypatch, tmp_path):
    question = {"question": "用哪个方案？"}
    engine = _engine(
        sample_config,
        monkeypatch,
        [_call("ask_user", {"questions": [question]}), AIMessage(content="按 A 做了")],
        tmp_path,
        allow=["ask_user"],
    )

    paused = await engine.ainvoke("帮我选", "thread-ask", preset_id="power")

    assert len(paused.interrupts) == 1
    assert paused.interrupts[0].value["type"] == "ask_user"
    resumed = await engine.ainvoke(
        Command(resume={paused.interrupts[0].id: {"status": "answered", "answers": ["A"]}}),
        "thread-ask",
        preset_id="power",
    )
    assert resumed.interrupts == ()
    tool_messages = [m for m in resumed.value["messages"] if m.type == "tool"]
    assert tool_messages and tool_messages[0].status != "error"
    assert resumed.value["messages"][-1].content == "按 A 做了"


@pytest.mark.asyncio
async def test_rejected_approval_still_reaches_model(sample_config, monkeypatch, tmp_path):
    engine = _engine(
        sample_config, monkeypatch, [_call("broken_sync", {"path": "x"}), AIMessage(content="好的不做了")], tmp_path,
    )

    paused = await engine.ainvoke("删掉它", "thread-reject", preset_id="power")
    assert len(paused.interrupts) == 1
    resumed = await engine.ainvoke(
        Command(resume={paused.interrupts[0].id: {"decisions": [{"type": "reject", "message": "不允许"}]}}),
        "thread-reject",
        preset_id="power",
    )
    assert resumed.interrupts == ()
    assert resumed.value["messages"][-1].content == "好的不做了"
