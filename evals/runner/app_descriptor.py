"""被测应用描述文件（evals/apps/<name>.yaml）的读取与装配。

装配方式与应用自己的入口一致（预加载模块、注册代码 Agent），区别只在于：
业务库复制一份、checkpoint / 权限文件放临时目录、关闭长期记忆、摘除会绕过隔离的 MCP。
"""

import importlib
import os
import shutil
import sqlite3
import sys
from pathlib import Path
from typing import Any, Callable

import yaml
from pydantic import BaseModel, Field

from lc_agent.app import LcAgentApp
from lc_agent.config import load_config

EVALS_DIR = Path(__file__).resolve().parent.parent
APPS_DIR = EVALS_DIR / "apps"


class CodeAgentSpec(BaseModel):
    name: str
    graph: str | None = None
    graph_factory: str | None = None
    description: str = ""
    display_name: str | None = None
    delegation_description: str | None = None


class AppDescriptor(BaseModel):
    name: str
    app_dir: Path
    config: str = "config.jsonc"
    preload_modules: list[str] = Field(default_factory=list)
    code_agents: list[CodeAgentSpec] = Field(default_factory=list)
    data_db: str
    permissions: str = "permissions.jsonc"
    removed_mcp_servers: list[str] = Field(default_factory=list)
    guard_dirs: list[Path] = Field(default_factory=list)


def load_descriptor(name: str) -> AppDescriptor:
    path = APPS_DIR / f"{name}.yaml"
    if not path.is_file():
        raise SystemExit(f"找不到应用描述文件: {path}")
    return AppDescriptor.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))


def _import_attr(ref: str) -> Callable[..., Any]:
    module_name, _, attr = ref.partition(":")
    if not attr:
        raise ValueError(f"引用格式应为 module:function，实际为 {ref!r}")
    return getattr(importlib.import_module(module_name), attr)


def _copy_sqlite(src: Path, dst: Path) -> None:
    """用 SQLite 在线备份复制，源库只读打开，正在运行的应用写库也能拿到一致快照。"""
    source = sqlite3.connect(f"file:{src.as_posix()}?mode=ro", uri=True)
    target = sqlite3.connect(dst)
    try:
        source.backup(target)
    finally:
        target.close()
        source.close()


def enter_app_dir(descriptor: AppDescriptor) -> None:
    """切到应用目录并导入预加载模块；配置里的相对路径以应用目录为准。"""
    app_dir = descriptor.app_dir.resolve()
    if not app_dir.is_dir():
        raise SystemExit(f"应用目录不存在: {app_dir}")
    os.chdir(app_dir)
    if str(app_dir) not in sys.path:
        sys.path.insert(0, str(app_dir))
    for module_name in descriptor.preload_modules:
        importlib.import_module(module_name)


def verify_imports(descriptor: AppDescriptor) -> list[str]:
    """检查描述文件里引用的模块和函数都能导入，返回错误列表。"""
    errors: list[str] = []
    for spec in descriptor.code_agents:
        ref = spec.graph or spec.graph_factory
        if not ref:
            errors.append(f"{spec.name}: 未配置 graph 或 graph_factory")
            continue
        try:
            _import_attr(ref)
        except Exception as exc:
            errors.append(f"{spec.name}: 无法导入 {ref}: {exc}")
    return errors


def build_isolated_app(descriptor: AppDescriptor, work_dir: Path) -> LcAgentApp:
    """按描述文件装配应用，所有会写的数据都落在 work_dir。"""
    app_dir = descriptor.app_dir.resolve()
    work_dir.mkdir(parents=True, exist_ok=True)

    data_db = work_dir / "data.db"
    _copy_sqlite(app_dir / descriptor.data_db, data_db)

    permissions_path = work_dir / "permissions.jsonc"
    source_permissions = app_dir / descriptor.permissions
    if source_permissions.is_file():
        shutil.copyfile(source_permissions, permissions_path)

    config = load_config(config_path=str(app_dir / descriptor.config))
    database = config.setdefault("database", {})
    database["url"] = f"sqlite+aiosqlite:///{data_db.as_posix()}"
    database["checkpoint_path"] = str(work_dir / "checkpoints.db")
    database.pop("checkpoint_url", None)
    config["memory"] = {**(config.get("memory") or {}), "enabled": False}
    config["permissions"] = {**(config.get("permissions") or {}), "path": str(permissions_path)}
    servers = config.get("mcpServers") or {}
    for name in descriptor.removed_mcp_servers:
        servers.pop(name, None)

    app = LcAgentApp(config)
    for spec in descriptor.code_agents:
        kwargs: dict[str, Any] = {"description": spec.description}
        if spec.display_name:
            kwargs["display_name"] = spec.display_name
        if spec.delegation_description:
            kwargs["delegation_description"] = spec.delegation_description
        if spec.graph:
            app.add_agent(spec.name, graph=_import_attr(spec.graph)(), **kwargs)
        else:
            factory = _import_attr(spec.graph_factory)
            app.add_agent(
                spec.name,
                graph_factory=lambda model_id, llm_params, _f=factory: _f(
                    app.engine, model_id=model_id, llm_params=llm_params
                ),
                **kwargs,
            )
    return app
