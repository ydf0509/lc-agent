from fastapi import APIRouter, Depends, HTTPException, Request

from lc_agent.db.models_auth import User
from lc_agent.server.auth_middleware import get_current_user

router = APIRouter(tags=["mcp"])


def _serialize_server(server, scope: str = "global"):
    return {
        "scope": scope,
        "name": server.name,
        "type": server.type,
        "command": server.command,
        "url": server.url,
        "enabled": server.enabled,
        "status": server.status,
        "tools": server.tools,
        "tool_schemas": server.tool_schemas,
        "error": server.error,
    }


def _project_manager(request: Request, project_root: str | None):
    """The MCP manager of one project's .agents/mcp.json servers, if connected."""
    engine = getattr(request.app.state, "engine", None)
    if engine is None or not project_root:
        return None
    return engine.get_project_mcp_manager(project_root)


def _manager_for(request: Request, name: str, project_root: str | None):
    """(manager, scope) owning server ``name``: the project's first, then the global one."""
    project = _project_manager(request, project_root)
    if project is not None and project.get_server(name) is not None:
        return project, "project"
    manager = getattr(request.app.state, "mcp_manager", None)
    if manager is None:
        raise HTTPException(status_code=404, detail="MCP manager not found")
    return manager, "global"


@router.get("/mcp")
def list_mcp_servers(
    request: Request,
    project_root: str | None = None,
    user: User = Depends(get_current_user),
):
    """List MCP servers with their status.

    With ``project_root``, that project's own servers (``scope="project"``)
    come first, and global servers of the same name are left out, as they are
    for the project's agents.
    """
    result = []
    project = _project_manager(request, project_root)
    project_names: set[str] = set()
    if project is not None:
        result.extend(_serialize_server(server, "project") for server in project.servers)
        project_names = {server.name for server in project.servers}
    manager = getattr(request.app.state, "mcp_manager", None)
    if manager is not None:
        result.extend(
            _serialize_server(server) for server in manager.servers if server.name not in project_names
        )
    return result


@router.post("/mcp/refresh")
async def refresh_all_mcp_servers(
    request: Request,
    project_root: str | None = None,
    user: User = Depends(get_current_user),
):
    """Reconnect every enabled MCP server (and the project's own) and reload tool schemas."""
    manager = getattr(request.app.state, "mcp_manager", None)
    if manager is None:
        raise HTTPException(status_code=404, detail="MCP manager not found")
    project = _project_manager(request, project_root)
    if project is not None:
        await project.refresh_all()
    await manager.refresh_all()
    return list_mcp_servers(request, project_root, user)


@router.post("/mcp/{name}/refresh")
async def refresh_mcp_server(
    name: str,
    request: Request,
    project_root: str | None = None,
    user: User = Depends(get_current_user),
):
    """Reconnect one enabled MCP server and reload its tool schemas."""
    manager, scope = _manager_for(request, name, project_root)
    server = manager.get_server(name)
    if server is None:
        raise HTTPException(status_code=404, detail=f"MCP server '{name}' not found")
    if not server.enabled:
        raise HTTPException(status_code=409, detail=f"MCP server '{name}' is disabled")
    return _serialize_server(await manager.refresh_server(name), scope)


@router.post("/mcp/{name}/toggle")
def toggle_mcp_server(
    name: str,
    request: Request,
    project_root: str | None = None,
    user: User = Depends(get_current_user),
):
    """Toggle a MCP server's enabled state at runtime."""
    manager, _ = _manager_for(request, name, project_root)
    server = manager.get_server(name)
    if server is None:
        raise HTTPException(status_code=404, detail=f"MCP server '{name}' not found")
    server.enabled = not server.enabled
    if not server.enabled:
        server.status = "disabled"
    else:
        has_session = name in manager._sessions
        if has_session:
            server.status = "connected"
        else:
            server.status = "disconnected"
    engine = getattr(request.app.state, "engine", None)
    if engine:
        engine._mcp_generation += 1
    return {"name": name, "enabled": server.enabled, "status": server.status}
