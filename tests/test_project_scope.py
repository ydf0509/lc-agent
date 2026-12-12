"""Each agent keeps its own project skills and project MCP servers.

Agents of different projects must not see each other's ``.agents/skills`` or
``.agents/mcp.json``, whether they run one after another, concurrently, or as
subagents of parents in different projects.
"""

import asyncio
import itertools
import json

import pytest
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage
from langgraph.checkpoint.memory import InMemorySaver

from lc_agent.core.engine import AgentEngine, ProjectScope
from lc_agent.core.models import AgentPreset, SubAgentLink
from lc_agent.core.permissions import PermissionsService
from lc_agent.mcp.manager import McpManager
from lc_agent.skills.filtered_loader import LcAgentSkillLoader


def _write_skill(root, dirname: str, name: str) -> None:
    skill = root / dirname / "SKILL.md"
    skill.parent.mkdir(parents=True, exist_ok=True)
    skill.write_text(f"---\nname: {name}\ndescription: {name} description\n---\n\n# {name}\n", encoding="utf-8")


@pytest.fixture
def projects(tmp_path):
    global_dir = tmp_path / "global_skills"
    _write_skill(global_dir, "common", "common-skill")
    roots = {}
    for key in ("alpha", "beta"):
        root = tmp_path / f"proj_{key}"
        _write_skill(root / ".agents" / "skills", key, f"{key}-skill")
        roots[key] = root
    return global_dir, roots


class _RecordingModel(GenericFakeChatModel):
    """Fake model that records the system prompt of every call."""

    prompts: list[str] = []

    def bind_tools(self, tools, **kwargs):
        return self

    def _generate(self, messages, stop=None, run_manager=None, **kwargs):
        self.prompts.append(str(messages[0].content))
        return super()._generate(messages, stop=stop, run_manager=run_manager, **kwargs)


def _preset(preset_id: str, root=None, **extra) -> AgentPreset:
    return AgentPreset(
        id=preset_id,
        name=preset_id,
        system_prompt="You help.",
        default_model="test-model",
        project_mode=root is not None,
        project_root=str(root) if root is not None else None,
        **extra,
    )


def _engine(sample_config, monkeypatch, global_dir, replies, allow=()) -> tuple[AgentEngine, _RecordingModel]:
    engine = AgentEngine(sample_config, checkpointer=InMemorySaver())
    model = _RecordingModel(messages=iter(replies), disable_streaming=True, prompts=[])
    monkeypatch.setattr(engine, "_create_llm", lambda model_info, model_id, llm_params=None: model)
    monkeypatch.setattr(engine, "_build_summarization_middleware", lambda preset: [])
    monkeypatch.setattr(
        "lc_agent.core.engine._build_project_context_text", lambda root: "<project_context/>",
    )
    engine._skills_loader = LcAgentSkillLoader([str(global_dir)])
    permissions = PermissionsService(permissions_path=global_dir.parent / "permissions.jsonc")
    permissions.set_allowlist(list(allow))
    engine._permissions_service = permissions
    return engine, model


def _skills_in(prompt: str) -> set[str]:
    return {name for name in ("alpha-skill", "beta-skill", "common-skill") if name in prompt}


@pytest.mark.asyncio
async def test_alternating_agents_keep_their_own_project_skills(sample_config, monkeypatch, projects):
    global_dir, roots = projects
    engine, model = _engine(sample_config, monkeypatch, global_dir, itertools.repeat(AIMessage(content="ok")))
    engine.add_preset(_preset("agent-alpha", roots["alpha"]))
    engine.add_preset(_preset("agent-beta", roots["beta"]))

    await engine.ainvoke("hi", "t-a1", preset_id="agent-alpha")
    await engine.ainvoke("hi", "t-b1", preset_id="agent-beta")
    await engine.ainvoke("again", "t-a1", preset_id="agent-alpha")

    assert [_skills_in(p) for p in model.prompts] == [
        {"alpha-skill", "common-skill"},
        {"beta-skill", "common-skill"},
        {"alpha-skill", "common-skill"},
    ]


@pytest.mark.asyncio
async def test_concurrent_agents_keep_their_own_project_skills(sample_config, monkeypatch, projects):
    global_dir, roots = projects
    engine, model = _engine(sample_config, monkeypatch, global_dir, itertools.repeat(AIMessage(content="ok")))
    engine.add_preset(_preset("agent-alpha", roots["alpha"]))
    engine.add_preset(_preset("agent-beta", roots["beta"]))
    engine.add_preset(_preset("plain"))

    await asyncio.gather(
        engine.ainvoke("hi", "t-a", preset_id="agent-alpha"),
        engine.ainvoke("hi", "t-b", preset_id="agent-beta"),
        engine.ainvoke("hi", "t-p", preset_id="plain"),
    )

    assert sorted(map(sorted, (_skills_in(p) for p in model.prompts))) == [
        ["alpha-skill", "common-skill"],
        ["beta-skill", "common-skill"],
        ["common-skill"],
    ]


@pytest.mark.asyncio
async def test_subagent_sees_its_parents_project_skills(sample_config, monkeypatch, projects):
    global_dir, roots = projects

    def _delegate():
        return AIMessage(
            content="",
            tool_calls=[{"name": "task", "args": {"subagent_type": "helper", "description": "do it"}, "id": "c1"}],
        )

    # parent -> task call, subagent -> reply, parent -> final; twice (alpha, then beta)
    replies = [_delegate(), AIMessage(content="sub done"), AIMessage(content="ok")] * 2
    engine, model = _engine(sample_config, monkeypatch, global_dir, replies, allow=["task"])
    engine.add_preset(_preset("helper", can_be_subagent=True))
    link = [SubAgentLink(agent_id="helper", delegation_description="helps")]
    engine.add_preset(_preset("agent-alpha", roots["alpha"], subagents=link))
    engine.add_preset(_preset("agent-beta", roots["beta"], subagents=link))

    await engine.ainvoke("go", "t-a", preset_id="agent-alpha")
    await engine.ainvoke("go", "t-b", preset_id="agent-beta")

    subagent_prompts = model.prompts[1::3]
    assert [_skills_in(p) for p in subagent_prompts] == [
        {"alpha-skill", "common-skill"},
        {"beta-skill", "common-skill"},
    ]


def test_skill_listing_for_one_project_leaves_other_views_alone(projects):
    global_dir, roots = projects
    loader = LcAgentSkillLoader([str(global_dir)])
    alpha_view = loader.view([str(roots["alpha"] / ".agents" / "skills")])

    assert [s.name for s in loader.list_overlay_skills(str(roots["beta"] / ".agents" / "skills"))] == ["beta-skill"]
    assert {s.name for s in alpha_view.list_skills()} == {"alpha-skill", "common-skill"}
    assert {s.name for s in loader.list_skills()} == {"common-skill"}

    # A runtime toggle still reaches every view at once.
    loader.toggle("alpha-skill")
    assert {s.name for s in alpha_view.list_skills()} == {"common-skill"}
    assert "beta-skill" in loader.known_skill_names()


# ---------------------------------------------------------------------------
# Project MCP servers
# ---------------------------------------------------------------------------


@pytest.fixture
def fake_mcp(monkeypatch):
    """Fake connections: every declared server connects with the one tool named in its config."""
    closed: list[McpManager] = []

    async def connect_all(self):
        for name, conf in self._config.items():
            server = self._servers[name]
            server.status = "connected"
            server.tools = [conf["tool"]]
            server.tool_schemas = [{"name": conf["tool"], "description": "d", "input_schema": {"type": "object"}}]

    async def shutdown(self):
        closed.append(self)

    monkeypatch.setattr(McpManager, "connect_all", connect_all)
    monkeypatch.setattr(McpManager, "shutdown", shutdown)
    return closed


def _write_mcp(root, servers: dict) -> None:
    path = root / ".agents" / "mcp.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"mcpServers": servers}), encoding="utf-8")


def _mcp_tools(engine: AgentEngine, preset_id: str) -> set[str]:
    agent = engine._get_or_build_agent(preset_id)
    return {name for name in agent.nodes["tools"].bound.tools_by_name if name.startswith("mcp__")}


@pytest.mark.asyncio
async def test_project_mcp_servers_are_per_project(sample_config, monkeypatch, projects, fake_mcp):
    global_dir, roots = projects
    _write_mcp(roots["alpha"], {"alpha_srv": {"command": "x", "tool": "a_tool"}, "shared": {"command": "x", "tool": "p_tool"}})
    _write_mcp(roots["beta"], {"beta_srv": {"command": "x", "tool": "b_tool"}})
    engine, _ = _engine(sample_config, monkeypatch, global_dir, itertools.repeat(AIMessage(content="ok")))
    engine._mcp_manager = McpManager({"shared": {"command": "x", "tool": "g_tool"}})
    await engine._mcp_manager.connect_all()
    engine.add_preset(_preset("agent-alpha", roots["alpha"]))
    engine.add_preset(_preset("agent-beta", roots["beta"]))
    engine.add_preset(_preset("plain"))

    await engine._ensure_project_mcp(str(roots["alpha"]))
    alpha_manager = engine.get_project_mcp_manager(str(roots["alpha"]))
    # Other projects' sessions and non-project sessions no longer tear alpha's servers down.
    await engine._ensure_project_mcp(str(roots["beta"]))
    await engine._ensure_project_mcp(None)
    await engine._ensure_project_mcp(str(roots["alpha"]))

    assert fake_mcp == []
    assert engine.get_project_mcp_manager(str(roots["alpha"])) is alpha_manager
    assert _mcp_tools(engine, "agent-alpha") == {"mcp__alpha_srv__a_tool", "mcp__shared__p_tool"}
    assert _mcp_tools(engine, "agent-beta") == {"mcp__beta_srv__b_tool", "mcp__shared__g_tool"}
    assert _mcp_tools(engine, "plain") == {"mcp__shared__g_tool"}


@pytest.mark.asyncio
async def test_project_mcp_reconnects_only_when_its_config_changes(sample_config, monkeypatch, projects, fake_mcp):
    global_dir, roots = projects
    _write_mcp(roots["alpha"], {"alpha_srv": {"command": "x", "tool": "a_tool"}})
    engine, _ = _engine(sample_config, monkeypatch, global_dir, itertools.repeat(AIMessage(content="ok")))
    engine._mcp_manager = McpManager({})
    engine.add_preset(_preset("agent-alpha", roots["alpha"]))

    await engine._ensure_project_mcp(str(roots["alpha"]))
    first = engine.get_project_mcp_manager(str(roots["alpha"]))
    _write_mcp(roots["alpha"], {"alpha_srv": {"command": "x", "tool": "a_tool_v2"}})
    await engine._ensure_project_mcp(str(roots["alpha"]))

    assert fake_mcp == [first]
    assert _mcp_tools(engine, "agent-alpha") == {"mcp__alpha_srv__a_tool_v2"}

    await engine.aclose_project_mcp()
    assert len(fake_mcp) == 2
    assert engine.get_project_mcp_manager(str(roots["alpha"])) is None


def test_project_scope_from_preset(tmp_path):
    scope = ProjectScope.from_preset(_preset("p", tmp_path, extra_skill_dirs=[" /x/skills "]))
    assert scope.root == str(tmp_path.resolve())
    assert scope.skill_dirs == (str(tmp_path.resolve() / ".agents" / "skills"), "/x/skills")
    assert ProjectScope.from_preset(_preset("q")).root is None


# ---------------------------------------------------------------------------
# API: project-scoped listing
# ---------------------------------------------------------------------------


@pytest.fixture
async def app_with_projects(projects, tmp_path, fake_mcp):
    from lc_agent.app import LcAgentApp
    from lc_agent.db.engine import init_db, reset_engine
    from tests.conftest import setup_test_auth

    global_dir, roots = projects
    reset_engine()
    db_url = f"sqlite+aiosqlite:///{tmp_path / 'auth.db'}"
    await init_db(db_url)
    config = {
        "provider": {"openai": {"base_url": "http://fake", "api_key": "sk-fake",
                                "models": [{"model_id": "gpt-4", "raw_model_id": "gpt-4"}]}},
        "agent": {"default_model": "gpt-4", "system_prompt": "You are helpful."},
        "skills": [str(global_dir)],
        "mcpServers": {"shared": {"command": "x", "tool": "g_tool"}},
        "database": {"url": db_url, "checkpoint_path": ":memory:"},
    }
    app = LcAgentApp(config)
    await app.mcp_manager.connect_all()
    headers = await setup_test_auth(app.fastapi_app)
    yield app, headers, roots
    reset_engine()


@pytest.mark.asyncio
async def test_api_lists_and_toggles_project_servers_and_skills(app_with_projects):
    from httpx import ASGITransport, AsyncClient

    app, headers, roots = app_with_projects
    _write_mcp(roots["alpha"], {"shared": {"command": "x", "tool": "p_tool"}})
    await app.engine._ensure_project_mcp(str(roots["alpha"]))
    alpha = {"project_root": str(roots["alpha"])}

    async with AsyncClient(transport=ASGITransport(app=app.fastapi_app), base_url="http://test") as client:
        plain = (await client.get("/api/mcp", headers=headers)).json()
        scoped = (await client.get("/api/mcp", params=alpha, headers=headers)).json()
        toggled = await client.post("/api/mcp/shared/toggle", params=alpha, headers=headers)
        skills_beta = (await client.get("/api/skills", params={"project_root": str(roots["beta"])}, headers=headers)).json()
        detail_alpha = await client.get("/api/skills/alpha-skill", params=alpha, headers=headers)
        detail_global = await client.get("/api/skills/alpha-skill", headers=headers)

    assert [(s["name"], s["scope"], s["tools"]) for s in plain] == [("shared", "global", ["g_tool"])]
    assert [(s["name"], s["scope"], s["tools"]) for s in scoped] == [("shared", "project", ["p_tool"])]
    assert toggled.json()["enabled"] is False
    assert app.engine.get_project_mcp_manager(str(roots["alpha"])).get_server("shared").enabled is False
    assert app.mcp_manager.get_server("shared").enabled is True
    scopes = {s["name"]: s["scope"] for s in skills_beta}
    assert (scopes["beta-skill"], scopes["common-skill"]) == ("project", "global")
    assert "alpha-skill" not in scopes
    assert detail_alpha.status_code == 200 and detail_alpha.json()["name"] == "alpha-skill"
    assert detail_global.status_code == 404


# ---------------------------------------------------------------------------
# Per-scope allow-lists: "all" means the skills on disk when the agent asks
# ---------------------------------------------------------------------------


def _fresh_loader(engine: AgentEngine, global_dir) -> None:
    # A tiny re-scan interval stands in for the real 60 s one.
    engine._skills_loader = LcAgentSkillLoader([str(global_dir)], ttl_seconds=0.01)


@pytest.mark.asyncio
async def test_skill_added_to_project_later_is_available_without_resaving(sample_config, monkeypatch, projects):
    global_dir, roots = projects
    _write_skill(global_dir, "other", "other-global")
    engine, model = _engine(sample_config, monkeypatch, global_dir, itertools.repeat(AIMessage(content="ok")))
    _fresh_loader(engine, global_dir)
    # Page choice: global 自定义 (only common-skill), project 全部.
    engine.add_preset(_preset("agent-alpha", roots["alpha"], allowed_skills=["common-skill"], allowed_project_skills=None))

    await engine.ainvoke("hi", "t1", preset_id="agent-alpha")
    _write_skill(roots["alpha"] / ".agents" / "skills", "added", "added-later")
    await asyncio.sleep(0.05)
    await engine.ainvoke("hi", "t2", preset_id="agent-alpha")  # same cached agent, new session

    assert "added-later" not in model.prompts[0]
    assert "added-later" in model.prompts[1]
    assert "alpha-skill" in model.prompts[1] and "common-skill" in model.prompts[1]
    assert "other-global" not in model.prompts[1]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "allowed_project, expected",
    [
        ([], {"common-skill"}),
        (["alpha-skill"], {"common-skill", "alpha-skill"}),
    ],
)
async def test_project_scope_none_and_custom(sample_config, monkeypatch, projects, allowed_project, expected):
    global_dir, roots = projects
    _write_skill(roots["alpha"] / ".agents" / "skills", "second", "alpha-second")
    engine, model = _engine(sample_config, monkeypatch, global_dir, itertools.repeat(AIMessage(content="ok")))
    engine.add_preset(_preset("agent-alpha", roots["alpha"], allowed_project_skills=allowed_project))

    await engine.ainvoke("hi", "t1", preset_id="agent-alpha")

    names = {"common-skill", "alpha-skill", "alpha-second"}
    assert {n for n in names if n in model.prompts[0]} == expected


def test_project_skill_overriding_a_global_one_follows_the_project_choice(projects):
    global_dir, roots = projects
    _write_skill(roots["alpha"] / ".agents" / "skills", "override", "common-skill")
    loader = LcAgentSkillLoader([str(global_dir)])
    project_dir = str(roots["alpha"] / ".agents" / "skills")

    # Global none, project all: the project's common-skill wins the name and is allowed.
    view = loader.allowed_view(project_dir, [], allowed_global=[], allowed_project=None, allowed_extra=None)
    assert {s.name for s in view.list_skills()} == {"alpha-skill", "common-skill"}
    assert view.resolve_root("common-skill") == roots["alpha"] / ".agents" / "skills" / "override"

    # Global all, project none: the name belongs to the project, so it is hidden too.
    view = loader.allowed_view(project_dir, [], allowed_global=None, allowed_project=[], allowed_extra=None)
    assert view.list_skills() == []
    with pytest.raises(Exception):
        view.load_skill("alpha-skill")
