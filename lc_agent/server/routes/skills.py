import logging
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Query, Request

from lc_agent.db.models_auth import User
from lc_agent.server.auth_middleware import get_current_user
from lc_agent.skills.filtered_loader import LcAgentSkillLoader

logger = logging.getLogger(__name__)
router = APIRouter(tags=["skills"])


def _get_loader(request: Request) -> LcAgentSkillLoader | None:
    return getattr(request.app.state, "skills_loader", None)


def _skill_path(loader: LcAgentSkillLoader, name: str, overlay_dirs: list[str] | None = None) -> str | None:
    """Real skill directory for display; still resolved when the skill is disabled."""
    try:
        return str(loader.resolve_root_any(name, overlay_dirs))
    except Exception:
        return None


def _project_skills_dir(project_root: str | None) -> str | None:
    if not project_root:
        return None
    return str(Path(project_root).expanduser().resolve() / ".agents" / "skills")


def _clean_dirs(dirs: list[str]) -> list[str]:
    return [d.strip() for d in dirs if isinstance(d, str) and d.strip()]


def _agent_overlay_dirs(project_root: str | None, extra_dirs: list[str]) -> list[str]:
    """Overlay directories of an agent, in the order the engine composes them."""
    project_dir = _project_skills_dir(project_root)
    return ([project_dir] if project_dir else []) + _clean_dirs(extra_dirs)


@router.get("/skills")
def list_skills(
    request: Request,
    project_root: str | None = None,
    extra_dirs: list[str] = Query(default=[]),
    user: User = Depends(get_current_user),
):
    """List all skills with their enabled state (tier 1 metadata).

    Scopes in the response:
    - ``scope="project"`` — skills found in ``{project_root}/.agents/skills/`` (when ``project_root`` is given)
    - ``scope="extra"``   — skills from explicitly supplied ``extra_dirs`` (repeatable query param)
    - ``scope="global"``  — all other skills from the global loader

    On name conflicts the runtime priority is: project > extra > global;
    the listing mirrors that (later scopes skip names already claimed).
    """
    loader = _get_loader(request)
    if loader is None:
        return []

    result: list[dict] = []
    project_skill_names: set[str] = set()
    extra_skill_names: set[str] = set()

    project_dir = _project_skills_dir(project_root)
    if project_dir and Path(project_dir).is_dir():
        try:
            project_skills = loader.list_overlay_skills(project_dir)
        except Exception:
            logger.warning("Failed to scan project skills at %s", project_dir, exc_info=True)
            project_skills = []
        project_skill_names = {s.name for s in project_skills}
        result.extend(
            {
                "name": s.name,
                "description": s.description,
                "path": _skill_path(loader, s.name, [project_dir]),
                "metadata": s.metadata,
                "enabled": s.name not in loader.disabled_skills,
                "scope": "project",
            }
            for s in project_skills
        )

    # Explicit extra skill directories (per-preset config, scanned read-only)
    for d in _clean_dirs(extra_dirs):
        if not Path(d).expanduser().is_dir():
            continue
        try:
            dir_skills = loader.list_overlay_skills(d)
        except Exception:
            logger.warning("Failed to scan extra skills dir at %s", d, exc_info=True)
            continue
        for s in dir_skills:
            if s.name in project_skill_names or s.name in extra_skill_names:
                continue
            extra_skill_names.add(s.name)
            result.append(
                {
                    "name": s.name,
                    "description": s.description,
                    "path": _skill_path(loader, s.name, [d]),
                    "metadata": s.metadata,
                    "enabled": s.name not in loader.disabled_skills,
                    "scope": "extra",
                    "dir": str(Path(d).expanduser()),
                }
            )

    # Global skills not overridden by the project or extra directories above
    result.extend(
        {
            "name": s.name,
            "description": s.description,
            "path": _skill_path(loader, s.name),
            "metadata": s.metadata,
            "enabled": s.name not in loader.disabled_skills,
            "scope": "global",
        }
        for s in loader.list_global_skills()
        if s.name not in project_skill_names and s.name not in extra_skill_names
    )
    return result


@router.post("/skills/{name}/toggle")
def toggle_skill(
    name: str,
    request: Request,
    user: User = Depends(get_current_user),
):
    """Toggle a skill's enabled state at runtime."""
    loader = _get_loader(request)
    if loader is None:
        raise HTTPException(status_code=404, detail="Skills not configured")
    if name not in loader.known_skill_names():
        raise HTTPException(status_code=404, detail=f"Skill '{name}' not found")
    enabled = loader.toggle(name)
    engine = getattr(request.app.state, "engine", None)
    if engine:
        engine._mcp_generation += 1
    return {"name": name, "enabled": enabled}


@router.get("/skills/{name}")
def get_skill(
    name: str,
    request: Request,
    project_root: str | None = None,
    extra_dirs: list[str] = Query(default=[]),
    user: User = Depends(get_current_user),
):
    """Load a skill's full content (tier 2), as the agent with this project and extra dirs sees it."""
    loader = _get_loader(request)
    if loader is None:
        raise HTTPException(status_code=404, detail="Skills not configured")
    try:
        skill = loader.view(_agent_overlay_dirs(project_root, extra_dirs)).load_skill(name)
    except Exception:
        raise HTTPException(status_code=404, detail=f"Skill '{name}' not found")
    return {
        "name": skill.metadata.name,
        "description": skill.metadata.description,
        "body": skill.body,
        "files": skill.files,
        "root": str(skill.root),
    }


@router.get("/skills/{name}/files/{file_path:path}")
def read_skill_file(
    name: str,
    file_path: str,
    request: Request,
    project_root: str | None = None,
    extra_dirs: list[str] = Query(default=[]),
    user: User = Depends(get_current_user),
):
    """Read a file inside a skill directory (tier 3)."""
    loader = _get_loader(request)
    if loader is None:
        raise HTTPException(status_code=404, detail="Skills not configured")
    try:
        content = loader.view(_agent_overlay_dirs(project_root, extra_dirs)).read_content(name, file_path)
    except Exception:
        raise HTTPException(
            status_code=404,
            detail=f"File '{file_path}' not found in skill '{name}'",
        )
    return {"skill": name, "file": file_path, "content": content}