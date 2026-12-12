import re
import uuid
from datetime import datetime, timezone
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, field_validator
from sqlalchemy import select

from lc_agent.core.engine import AgentEngine, ProjectScope
from lc_agent.core.models import AgentPreset, SubAgentLink
from lc_agent.db.models import AgentPresetDB
from lc_agent.db.models_auth import User, UserAgentAccess
from lc_agent.db.repository import PromptRepository
from lc_agent.server.auth_middleware import get_current_user, require_admin
from lc_agent.server.dependencies import get_db_session as get_db
from lc_agent.server.dependencies import get_engine

router = APIRouter(tags=["agents"])


_AGENT_NAME_PATTERN = re.compile(r'^[a-zA-Z][a-zA-Z0-9_-]*$')
_AGENT_NAME_ERROR = (
    "Agent 名称只能使用英文字母、数字、连字符(-)和下划线(_)，"
    "且必须以字母开头，例如：code-assistant、researcher_v2"
)


def _clean_extra_skill_dirs(value: list[str] | None) -> list[str] | None:
    """Trim/dedupe extra skill dirs; reject non-absolute paths."""
    if value is None:
        return None
    cleaned: list[str] = []
    for d in value:
        d = d.strip()
        if not d:
            continue
        if not Path(d).expanduser().is_absolute():
            raise ValueError(f"此agent自定义额外 Skills 目录必须使用绝对路径: {d}")
        if d not in cleaned:
            cleaned.append(d)
    return cleaned or None


class AgentCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str
    display_name: str | None = None
    system_prompt: str
    default_model: str
    default_delegation_description: str = ""
    can_be_subagent: bool = False
    can_be_mcp: bool = False
    allowed_tool_groups: list[str] | None = None
    allowed_mcp_servers: list[str] | None = None
    allowed_skills: list[str] | None = None
    allowed_project_skills: list[str] | None = None
    allowed_extra_skills: list[str] | None = None
    llm_params: dict | None = None
    subagents: list[SubAgentLink] | None = None
    enable_general_purpose_subagent: bool = False
    project_mode: bool = False
    project_root: str | None = None
    project_extra_dirs: list[str] | None = None
    extra_skill_dirs: list[str] | None = None

    @field_validator("name")
    @classmethod
    def validate_name_ascii(cls, v: str) -> str:
        if not _AGENT_NAME_PATTERN.match(v):
            raise ValueError(_AGENT_NAME_ERROR)
        return v

    @field_validator("subagents")
    @classmethod
    def validate_subagents(cls, value: list[SubAgentLink] | None) -> list[SubAgentLink] | None:
        if value is None:
            return value
        seen_ids: set[str] = set()
        for item in value:
            if item.agent_id in seen_ids:
                raise ValueError(f"duplicate subagent agent_id: {item.agent_id}")
            seen_ids.add(item.agent_id)
        return value

    @field_validator("extra_skill_dirs")
    @classmethod
    def validate_extra_skill_dirs(cls, value: list[str] | None) -> list[str] | None:
        return _clean_extra_skill_dirs(value)


class AgentUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = None
    display_name: str | None = None
    system_prompt: str | None = None
    default_model: str | None = None
    default_delegation_description: str | None = None
    can_be_subagent: bool | None = None
    can_be_mcp: bool | None = None
    allowed_tool_groups: list[str] | None = None
    allowed_mcp_servers: list[str] | None = None
    allowed_skills: list[str] | None = None
    allowed_project_skills: list[str] | None = None
    allowed_extra_skills: list[str] | None = None
    llm_params: dict | None = None
    subagents: list[SubAgentLink] | None = None
    enable_general_purpose_subagent: bool | None = None
    project_mode: bool | None = None
    project_root: str | None = None
    project_extra_dirs: list[str] | None = None
    extra_skill_dirs: list[str] | None = None

    @field_validator("name")
    @classmethod
    def validate_name_ascii(cls, v: str | None) -> str | None:
        if v is not None and not _AGENT_NAME_PATTERN.match(v):
            raise ValueError(_AGENT_NAME_ERROR)
        return v

    @field_validator("extra_skill_dirs")
    @classmethod
    def validate_extra_skill_dirs(cls, value: list[str] | None) -> list[str] | None:
        return _clean_extra_skill_dirs(value)

    @field_validator("subagents")
    @classmethod
    def validate_subagents(cls, value: list[SubAgentLink] | None) -> list[SubAgentLink] | None:
        if value is None:
            return value
        seen_ids: set[str] = set()
        for item in value:
            if item.agent_id in seen_ids:
                raise ValueError(f"duplicate subagent agent_id: {item.agent_id}")
            seen_ids.add(item.agent_id)
        return value


def _preset_to_dict(p: AgentPreset) -> dict:
    data = p.model_dump()
    if data.get("subagents") is not None:
        data["subagents"] = [item.model_dump() if hasattr(item, "model_dump") else item for item in data["subagents"]]
    if p.source == "code":
        return {
            "id": p.id,
            "name": p.name,
            "display_name": p.display_name,
            "system_prompt": p.system_prompt,
            "default_model": "custom",
            "default_delegation_description": p.default_delegation_description or "",
            "can_be_subagent": p.can_be_subagent,
            "can_be_mcp": getattr(p, "can_be_mcp", False),
            "allowed_tool_groups": [],
            "allowed_mcp_servers": [],
            "allowed_skills": [],
            "allowed_project_skills": [],
            "allowed_extra_skills": [],
            "source": "code",
            "default_enabled": False,
            "subagents": data.get("subagents"),
            "enable_general_purpose_subagent": False,
        }
    data["source"] = p.source
    data["default_enabled"] = p.default_enabled
    return data


@router.get("/agents")
async def list_agents(
    engine: AgentEngine = Depends(get_engine),
    db=Depends(get_db),
    user: User = Depends(get_current_user),
):
    """List all agent presets (builtin + code + DB-persisted)."""
    result = []

    for bp in engine.get_builtin_presets():
        result.append(_preset_to_dict(bp))

    for p in engine._custom_presets.values():
        result.append(_preset_to_dict(p))

    stmt = select(AgentPresetDB)
    rows = await db.execute(stmt)
    for row in rows.scalars().all():
        result.append({
            "id": row.id,
            "name": row.name,
            "display_name": row.display_name,
            "system_prompt": row.system_prompt,
            "default_model": row.default_model,
            "default_delegation_description": row.default_delegation_description or "",
            "can_be_subagent": row.can_be_subagent,
            "can_be_mcp": row.can_be_mcp,
            "allowed_tool_groups": row.allowed_tool_groups,
            "allowed_mcp_servers": row.allowed_mcp_servers,
            "allowed_skills": row.allowed_skills,
            "allowed_project_skills": row.allowed_project_skills,
            "allowed_extra_skills": row.allowed_extra_skills,
            "llm_params": row.llm_params,
            "source": "user",
            "default_enabled": True,
            "subagents": row.subagents,
            "enable_general_purpose_subagent": row.enable_general_purpose_subagent,
            "project_mode": row.project_mode,
            "project_root": row.project_root,
            "project_extra_dirs": row.project_extra_dirs,
            "extra_skill_dirs": row.extra_skill_dirs,
        })

    if user.role != "admin":
        access_stmt = select(UserAgentAccess.agent_id).where(UserAgentAccess.user_id == user.id)
        access_rows = await db.execute(access_stmt)
        allowed_ids = set(access_rows.scalars().all())
        result = [a for a in result if a["id"] in allowed_ids]

    return result


def _validate_subagent_ids_exist(engine: AgentEngine, subagents: list[SubAgentLink] | None) -> None:
    """Validate that every subagent agent_id refers to a known preset."""
    if not subagents:
        return
    for link in subagents:
        if not engine._preset_exists(link.agent_id):
            raise HTTPException(
                status_code=422,
                detail=f"subagent agent_id not found: {link.agent_id}",
            )
        preset = engine._resolve_preset(link.agent_id)
        if not getattr(preset, "can_be_subagent", False):
            raise HTTPException(
                status_code=422,
                detail=f"Agent '{preset.display_name or preset.name}' 当前未允许作为子 Agent",
            )


def _validate_can_be_subagent_description(can_be_subagent: bool, description: str | None) -> None:
    if can_be_subagent and not (description or "").strip():
        raise HTTPException(
            status_code=422,
            detail="已允许此 Agent 作为子 Agent，但未填写作为子 Agent 时候的触发描述",
        )


def _validate_can_be_mcp_description(can_be_mcp: bool, description: str | None) -> None:
    if can_be_mcp and not (description or "").strip():
        raise HTTPException(
            status_code=422,
            detail="已允许此 Agent 对外暴露为 MCP，但未填写委派触发描述（与子 Agent 共用同一描述）",
        )


def _validate_subagent_descriptions(engine: AgentEngine, subagents: list[SubAgentLink] | None) -> None:
    """Raise HTTP 422 when a selected subagent lacks both an override and a default delegation description."""
    if not subagents:
        return
    missing: list[str] = []
    for link in subagents:
        if link.delegation_description.strip():
            continue
        preset = engine._resolve_preset(link.agent_id)
        default_desc = (getattr(preset, "default_delegation_description", "") or "").strip()
        if not default_desc:
            display_name = preset.display_name or preset.name
            missing.append(display_name)
    if missing:
        raise HTTPException(
            status_code=422,
            detail=(
                "以下子 Agent 既未填写覆盖描述，也未设置默认委托描述，"
                f"主 Agent 将无从判断何时委派：{'、'.join(missing)}"
            ),
        )


def _path_exists(p: str) -> bool:
    return Path(p).expanduser().is_dir()


def _validate_project_paths_or_raise(
    project_mode: bool,
    project_root: str | None,
    project_extra_dirs: list[str] | None,
) -> None:
    """Raise HTTPException(422) if project paths are invalid when project_mode is on."""
    if not project_mode:
        return
    root = project_root.strip() if project_root else None
    if not root:
        raise HTTPException(status_code=422, detail="开启项目模式时必须填写项目根目录")
    paths_to_check: list[str] = [root]
    if project_extra_dirs:
        paths_to_check.extend(d.strip() for d in project_extra_dirs if d and d.strip())
    missing = [p for p in paths_to_check if not _path_exists(p)]
    if missing:
        raise HTTPException(
            status_code=422,
            detail=f"以下路径不存在或不是目录: {' | '.join(missing)}",
        )


def _validate_extra_skill_dirs_or_raise(extra_skill_dirs: list[str] | None) -> None:
    """Raise HTTPException(422) if extra skill dirs do not exist."""
    if not extra_skill_dirs:
        return
    missing = [d for d in extra_skill_dirs if not _path_exists(d)]
    if missing:
        raise HTTPException(
            status_code=422,
            detail=f"以下此agent自定义额外 Skills 目录不存在或不是目录: {' | '.join(missing)}",
        )


class CheckPathsRequest(BaseModel):
    paths: list[str] = []

    @field_validator("paths")
    @classmethod
    def limit_paths(cls, v: list[str]) -> list[str]:
        if len(v) > 20:
            raise ValueError("一次最多检查 20 个路径")
        return v


@router.post("/check-paths")
async def check_paths(body: CheckPathsRequest):
    """Check whether filesystem paths exist on the server (no auth required)."""
    return [
        {"path": p, "exists": _path_exists(p)}
        for p in body.paths
    ]


@router.post("/agents", status_code=201)
async def create_agent(
    body: AgentCreateRequest,
    engine: AgentEngine = Depends(get_engine),
    db=Depends(get_db),
    admin: User = Depends(require_admin),
):
    """Create a new agent preset (persisted to DB)."""
    _validate_subagent_ids_exist(engine, body.subagents)
    _validate_subagent_descriptions(engine, body.subagents)
    _validate_can_be_subagent_description(body.can_be_subagent, body.default_delegation_description)
    _validate_can_be_mcp_description(body.can_be_mcp, body.default_delegation_description)
    _validate_project_paths_or_raise(body.project_mode, body.project_root, body.project_extra_dirs)
    _validate_extra_skill_dirs_or_raise(body.extra_skill_dirs)
    preset_db = AgentPresetDB(
        id=str(uuid.uuid4()),
        name=body.name,
        display_name=body.display_name,
        system_prompt=body.system_prompt,
        default_model=body.default_model,
        default_delegation_description=(body.default_delegation_description or "").strip(),
        can_be_subagent=body.can_be_subagent,
        can_be_mcp=body.can_be_mcp,
        allowed_tool_groups=body.allowed_tool_groups,
        allowed_mcp_servers=body.allowed_mcp_servers,
        allowed_skills=body.allowed_skills,
        allowed_project_skills=body.allowed_project_skills,
        allowed_extra_skills=body.allowed_extra_skills,
        llm_params=body.llm_params,
        subagents=[item.model_dump() for item in body.subagents] if body.subagents else None,
        enable_general_purpose_subagent=body.enable_general_purpose_subagent,
        project_mode=body.project_mode,
        project_root=body.project_root,
        project_extra_dirs=body.project_extra_dirs,
        extra_skill_dirs=body.extra_skill_dirs,
    )
    db.add(preset_db)
    await db.commit()
    await db.refresh(preset_db)

    preset = AgentPreset(
        id=preset_db.id,
        name=preset_db.name,
        display_name=preset_db.display_name,
        system_prompt=preset_db.system_prompt,
        default_model=preset_db.default_model,
        default_delegation_description=preset_db.default_delegation_description or "",
        can_be_subagent=preset_db.can_be_subagent,
        can_be_mcp=preset_db.can_be_mcp,
        allowed_tool_groups=preset_db.allowed_tool_groups,
        allowed_mcp_servers=preset_db.allowed_mcp_servers,
        allowed_skills=preset_db.allowed_skills,
        allowed_project_skills=preset_db.allowed_project_skills,
        allowed_extra_skills=preset_db.allowed_extra_skills,
        llm_params=preset_db.llm_params,
        subagents=[SubAgentLink.model_validate(item) for item in preset_db.subagents] if preset_db.subagents else None,
        enable_general_purpose_subagent=preset_db.enable_general_purpose_subagent,
        project_mode=preset_db.project_mode,
        project_root=preset_db.project_root,
        project_extra_dirs=preset_db.project_extra_dirs,
        extra_skill_dirs=preset_db.extra_skill_dirs,
    )
    engine._presets[preset.id] = preset

    return _preset_to_dict(preset)


@router.get("/agents/available-subagents")
async def list_available_subagents(
    engine: AgentEngine = Depends(get_engine),
    db=Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Return presets visible to the current user for sub-agent selection.

    Excludes the ``chat`` builtin. Admins see all presets; regular users only
    see presets explicitly granted through ``UserAgentAccess``.
    """
    result = []

    for p in engine._custom_presets.values():
        if not p.can_be_subagent:
            continue
        result.append({
            "id": p.id,
            "name": p.name,
            "display_name": p.display_name,
            "source": "code",
            "description": p.default_delegation_description or "",
        })

    for bp in engine.get_builtin_presets():
        if bp.id == "chat" or not bp.can_be_subagent:
            continue
        result.append({
            "id": bp.id,
            "name": bp.name,
            "display_name": bp.display_name,
            "source": "builtin",
            "description": bp.default_delegation_description or "",
        })

    stmt = select(AgentPresetDB)
    rows = await db.execute(stmt)
    for row in rows.scalars().all():
        if not row.can_be_subagent:
            continue
        result.append({
            "id": row.id,
            "name": row.name,
            "display_name": row.display_name,
            "source": "user",
            "description": row.default_delegation_description or "",
        })

    if user.role != "admin":
        access_stmt = select(UserAgentAccess.agent_id).where(UserAgentAccess.user_id == user.id)
        access_rows = await db.execute(access_stmt)
        allowed_ids = set(access_rows.scalars().all())
        result = [agent for agent in result if agent["id"] in allowed_ids]

    return result


@router.put("/agents/{agent_id}")
async def update_agent(
    agent_id: str,
    body: AgentUpdateRequest,
    engine: AgentEngine = Depends(get_engine),
    db=Depends(get_db),
    admin: User = Depends(require_admin),
):
    """Update an agent preset."""
    if agent_id in engine.BUILTIN_IDS:
        raise HTTPException(status_code=400, detail="Cannot edit builtin agent")

    _validate_subagent_ids_exist(engine, body.subagents)
    _validate_subagent_descriptions(engine, body.subagents)
    update_data = body.model_dump(exclude_unset=True)

    if agent_id in engine._custom_presets:
        raise HTTPException(
            status_code=403,
            detail="Code agents are defined by their registered graph and cannot be edited from the UI",
        )

    stmt = select(AgentPresetDB).where(AgentPresetDB.id == agent_id)
    result = await db.execute(stmt)
    preset_db = result.scalar_one_or_none()
    if preset_db is None:
        raise HTTPException(status_code=404, detail="Agent not found")

    old_default_delegation = preset_db.default_delegation_description or ""
    if update_data.get("default_delegation_description") is not None:
        update_data["default_delegation_description"] = update_data["default_delegation_description"].strip()

    merged_can_be_subagent = update_data.get("can_be_subagent", preset_db.can_be_subagent)
    merged_can_be_mcp = update_data.get("can_be_mcp", preset_db.can_be_mcp)
    merged_delegation_description = update_data.get(
        "default_delegation_description", preset_db.default_delegation_description
    )
    _validate_can_be_subagent_description(merged_can_be_subagent, merged_delegation_description)
    _validate_can_be_mcp_description(merged_can_be_mcp, merged_delegation_description)
    merged_mode = update_data.get("project_mode", preset_db.project_mode)
    merged_root = update_data.get("project_root", preset_db.project_root)
    merged_extra = update_data.get("project_extra_dirs", preset_db.project_extra_dirs)
    _validate_project_paths_or_raise(merged_mode, merged_root, merged_extra)
    _validate_extra_skill_dirs_or_raise(update_data.get("extra_skill_dirs", preset_db.extra_skill_dirs))

    for key, value in update_data.items():
        setattr(preset_db, key, value)
    preset_db.updated_at = datetime.now(timezone.utc)
    await db.commit()
    await db.refresh(preset_db)

    extra = await PromptRepository(db).resolve_extra_prompts(preset_db.id)
    preset = AgentPreset(
        id=preset_db.id,
        name=preset_db.name,
        display_name=preset_db.display_name,
        system_prompt=preset_db.system_prompt,
        default_model=preset_db.default_model,
        default_delegation_description=preset_db.default_delegation_description or "",
        can_be_subagent=preset_db.can_be_subagent,
        can_be_mcp=preset_db.can_be_mcp,
        allowed_tool_groups=preset_db.allowed_tool_groups,
        allowed_mcp_servers=preset_db.allowed_mcp_servers,
        allowed_skills=preset_db.allowed_skills,
        allowed_project_skills=preset_db.allowed_project_skills,
        allowed_extra_skills=preset_db.allowed_extra_skills,
        llm_params=preset_db.llm_params,
        subagents=[SubAgentLink.model_validate(item) for item in preset_db.subagents] if preset_db.subagents else None,
        enable_general_purpose_subagent=preset_db.enable_general_purpose_subagent,
        project_mode=preset_db.project_mode,
        project_root=preset_db.project_root,
        project_extra_dirs=preset_db.project_extra_dirs,
        extra_skill_dirs=preset_db.extra_skill_dirs,
        extra_system_prompts=extra,
    )
    engine._presets[preset.id] = preset
    if (preset_db.default_delegation_description or "") != old_default_delegation:
        # The default delegation description is baked into the task tool of any
        # parent agent referencing this one; drop all cached agents to rebuild.
        engine.invalidate_all_agents()
    else:
        engine.invalidate_agent_cache(agent_id)

    return _preset_to_dict(preset)


@router.delete("/agents/{agent_id}", status_code=204)
async def delete_agent(
    agent_id: str,
    engine: AgentEngine = Depends(get_engine),
    db=Depends(get_db),
    admin: User = Depends(require_admin),
):
    """Delete an agent preset."""
    if agent_id in engine.BUILTIN_IDS:
        raise HTTPException(status_code=400, detail="Cannot delete builtin agent")
    if agent_id in engine._custom_presets:
        raise HTTPException(status_code=403, detail="Cannot delete code-registered agent")

    stmt = select(AgentPresetDB).where(AgentPresetDB.id == agent_id)
    result = await db.execute(stmt)
    preset_db = result.scalar_one_or_none()
    if preset_db is None:
        raise HTTPException(status_code=404, detail="Agent not found")

    # Clean up prompt bindings before deleting the agent
    await PromptRepository(db).set_bindings_for_agent(agent_id, [])
    await db.delete(preset_db)
    await db.commit()

    engine._presets.pop(agent_id, None)
    engine.invalidate_agent_cache(agent_id)

    return Response(status_code=204)


@router.post("/agents/{agent_id}/activate")
def activate_agent(
    agent_id: str,
    request: Request,
    engine: AgentEngine = Depends(get_engine),
    admin: User = Depends(require_admin),
):
    """Apply an agent's default toggle state to MCP servers and tool groups.

    - Agents with default_enabled=False (Empty): disable all MCP + tool groups
    - Agents with default_enabled=True (Power): enable all MCP + tool groups
    - Chat agent (allowed=[]): no change needed (preset blocks everything)
    """
    from lc_agent.tools.registry import ToolRegistry

    preset = engine._resolve_preset(agent_id)
    if preset.source == "code" or agent_id in engine._custom_presets:
        return {
            "agent_id": agent_id,
            "action": "none",
            "reason": "code agent is controlled by its registered graph",
        }
    manager = getattr(request.app.state, "mcp_manager", None)
    loader = getattr(request.app.state, "skills_loader", None)
    registry = ToolRegistry()

    scope = ProjectScope.from_preset(preset)
    skills_blocked = (
        preset.allowed_skills == []
        and (scope.root is None or preset.allowed_project_skills == [])
        and (not scope.extra_skill_dirs or preset.allowed_extra_skills == [])
    )
    if preset.allowed_tool_groups == [] and preset.allowed_mcp_servers == [] and skills_blocked:
        return {"agent_id": agent_id, "action": "none", "reason": "preset blocks all"}

    target_enabled = preset.default_enabled

    changed_mcp = []
    if manager:
        for server in manager.servers:
            if server.enabled != target_enabled:
                server.enabled = target_enabled
                if not target_enabled:
                    server.status = "disabled"
                elif server.name in manager._sessions:
                    server.status = "connected"
                else:
                    server.status = "disconnected"
                changed_mcp.append(server.name)

    changed_groups = []
    for group in registry.get_group_names():
        is_disabled = group in registry._disabled_groups
        if target_enabled and is_disabled:
            registry._disabled_groups.discard(group)
            changed_groups.append(group)
        elif not target_enabled and not is_disabled:
            registry._disabled_groups.add(group)
            changed_groups.append(group)

    changed_skills = []
    if loader:
        target_skill_names = sorted(loader.allowed_names(
            scope.project_skill_dir,
            scope.extra_skill_dirs,
            allowed_global=preset.allowed_skills,
            allowed_project=preset.allowed_project_skills,
            allowed_extra=preset.allowed_extra_skills,
        ))
        for skill_name in target_skill_names:
            is_disabled = skill_name in loader.disabled_skills
            if target_enabled and is_disabled:
                loader.disabled_skills.discard(skill_name)
                changed_skills.append(skill_name)
            elif not target_enabled and not is_disabled:
                loader.disabled_skills.add(skill_name)
                changed_skills.append(skill_name)

    if changed_mcp or changed_groups or changed_skills:
        engine._mcp_generation += 1

    return {
        "agent_id": agent_id,
        "default_enabled": target_enabled,
        "changed_mcp": changed_mcp,
        "changed_groups": changed_groups,
        "changed_skills": changed_skills,
    }
