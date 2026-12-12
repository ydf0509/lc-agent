"""lc-agent skill loader: global skill directories plus per-agent overlays.

One loader serves the whole app, and it never changes which skills an agent
sees after the agent was built:

- ``BlacklistSkillLoader`` holds ``disabled_skills`` by reference, so a
  runtime toggle takes effect on ``list / load / read / resolve`` of every view
  at once.
- A preset allows skills per scope (global / project / extra), each either
  "all" (``None``), "none" (``[]``) or an explicit list. :meth:`allowed_view`
  resolves "all" against the skills on disk at call time, so a skill added to
  a project later is available without re-saving the preset. A skill belongs
  to the scope of the directory that wins for its name.
- Project and extra skill directories are per agent. :meth:`view` returns an
  independent loader for "global + these overlay directories"; the engine
  gives each agent its own view, so agents of different projects never see
  each other's skills, whether they run one after another or concurrently.
  Directory loaders and views are cached by directory, so building agents
  never re-scans a directory that was already scanned. The merge order is
  global first, overlay last (the package ``CompositeSkillLoader`` is
  last-wins, which is what makes a project skill override a global one of the
  same name).
- The loader itself, used as a ``SkillLoader``, is the global view.

The reporting helpers (``list_all_skills`` / ``list_global_skills`` /
``list_overlay_skills`` / ``resolve_root_any``) answer the UI's questions,
which are deliberately wider than agent visibility: they include disabled
skills, and take the overlay directories to report on as an argument.
"""

from collections.abc import Callable
from pathlib import Path

from nb_langchain_agentskills import (
    BlacklistSkillLoader,
    CompositeSkillLoader,
    DirectorySkillLoader,
    SkillContent,
    SkillLoader,
    SkillMetadata,
    SkillNotFoundError,
)

DEFAULT_TTL_SECONDS = 60.0
DEFAULT_EXCLUDE_DIRS = ["__pycache__"]


def _normalize_dirs(dirs: str | list[str] | tuple[str, ...] | None) -> tuple[str, ...]:
    """Resolve, de-duplicate and keep only existing directories, in order."""
    if isinstance(dirs, str):
        dirs = [dirs]
    kept: list[str] = []
    for d in dirs or []:
        if not isinstance(d, str) or not d.strip():
            continue
        resolved = str(Path(d.strip()).expanduser().resolve())
        if not Path(resolved).is_dir() or resolved in kept:
            continue
        kept.append(resolved)
    return tuple(kept)


class _ScopeAllowedSkillLoader(SkillLoader):
    """Expose only the names ``allowed_names()`` returns, re-evaluated on every call."""

    def __init__(self, inner: SkillLoader, allowed_names: Callable[[], set[str]]) -> None:
        self._inner = inner
        self._allowed_names = allowed_names

    @property
    def last_warnings(self):
        return self._inner.last_warnings

    def _check(self, name: str) -> None:
        allowed = self._allowed_names()
        if name not in allowed:
            available = sorted(allowed & {m.name for m in self._inner.list_skills()})
            raise SkillNotFoundError(name, available=available)

    def list_skills(self) -> list[SkillMetadata]:
        allowed = self._allowed_names()
        return [m for m in self._inner.list_skills() if m.name in allowed]

    def load_skill(self, name: str) -> SkillContent:
        self._check(name)
        return self._inner.load_skill(name)

    def read_content(self, skill_name: str, file_path: str) -> str:
        self._check(skill_name)
        return self._inner.read_content(skill_name, file_path)

    def resolve_root(self, skill_name: str) -> Path:
        self._check(skill_name)
        return self._inner.resolve_root(skill_name)


class LcAgentSkillLoader(SkillLoader):
    """Global skills minus the disabled names; hands out per-agent overlay views."""

    def __init__(
        self,
        global_dirs: list[str],
        *,
        ttl_seconds: float = DEFAULT_TTL_SECONDS,
    ) -> None:
        dirs: list[str] = []
        for d in global_dirs or []:
            if isinstance(d, str) and d.strip():
                resolved = str(Path(d.strip()).expanduser().resolve())
                if resolved not in dirs:
                    dirs.append(resolved)
        if not dirs:
            raise ValueError("LcAgentSkillLoader requires at least one skills directory")

        self._ttl_seconds = float(ttl_seconds)
        self._global_dirs = dirs
        global_loaders = [
            DirectorySkillLoader(
                d,
                exclude_dirs=DEFAULT_EXCLUDE_DIRS,
                ttl_seconds=self._ttl_seconds,
            )
            for d in dirs
        ]
        self._global_loader: SkillLoader = (
            global_loaders[0]
            if len(global_loaders) == 1
            else CompositeSkillLoader(global_loaders, ttl_seconds=self._ttl_seconds)
        )
        self._dir_loaders: dict[str, SkillLoader] = {}
        self._views: dict[tuple[str, ...], SkillLoader] = {}
        self._disabled: set[str] = set()
        self._global_view: SkillLoader = BlacklistSkillLoader(self._global_loader, self._disabled)

    # ------------------------------------------------------------------
    # SkillLoader contract — the global view (no overlay).
    # ------------------------------------------------------------------

    @property
    def last_warnings(self):
        return self._global_view.last_warnings

    def list_skills(self) -> list[SkillMetadata]:
        return self._global_view.list_skills()

    def load_skill(self, name: str) -> SkillContent:
        return self._global_view.load_skill(name)

    def read_content(self, skill_name: str, file_path: str) -> str:
        return self._global_view.read_content(skill_name, file_path)

    def resolve_root(self, skill_name: str) -> Path:
        return self._global_view.resolve_root(skill_name)

    # ------------------------------------------------------------------
    # Per-agent views
    # ------------------------------------------------------------------

    def view(self, overlay_dirs: str | list[str] | tuple[str, ...] | None) -> SkillLoader:
        """Return the loader an agent should use: global skills plus ``overlay_dirs``.

        Accepts one directory or a list. Non-existent entries are skipped;
        a later directory overrides an earlier one of the same skill name.
        The view is independent of every other view, and disabled skills are
        hidden in it. Views are cached by their directory list.
        """
        signature = _normalize_dirs(overlay_dirs)
        if not signature:
            return self._global_view
        cached = self._views.get(signature)
        if cached is not None:
            return cached
        sources: list[SkillLoader] = [self._global_loader]
        sources.extend(self._dir_loader(d) for d in signature)
        view = BlacklistSkillLoader(
            CompositeSkillLoader(sources, ttl_seconds=self._ttl_seconds),
            self._disabled,
        )
        return self._views.setdefault(signature, view)

    def allowed_view(
        self,
        project_skill_dir: str | None,
        extra_skill_dirs: list[str] | tuple[str, ...] | None,
        *,
        allowed_global: list[str] | None,
        allowed_project: list[str] | None,
        allowed_extra: list[str] | None,
    ) -> SkillLoader:
        """:meth:`view` of the project and extra directories, limited to what a preset allows.

        Each ``allowed_*`` is ``None`` for every skill of that scope, ``[]`` for
        none, or a list of names. "Every skill" is whatever the directories hold
        when the agent asks, not when the preset was saved.
        """
        overlay = ([project_skill_dir] if project_skill_dir else []) + list(extra_skill_dirs or [])
        view = self.view(overlay)
        if allowed_global is None and allowed_project is None and allowed_extra is None:
            return view
        return _ScopeAllowedSkillLoader(
            view,
            lambda: self.allowed_names(
                project_skill_dir,
                extra_skill_dirs,
                allowed_global=allowed_global,
                allowed_project=allowed_project,
                allowed_extra=allowed_extra,
            ),
        )

    def allowed_names(
        self,
        project_skill_dir: str | None,
        extra_skill_dirs: list[str] | tuple[str, ...] | None,
        *,
        allowed_global: list[str] | None,
        allowed_project: list[str] | None,
        allowed_extra: list[str] | None,
    ) -> set[str]:
        """Names a preset allows right now, disabled skills included."""
        project = _normalize_dirs(project_skill_dir)
        ordered = _normalize_dirs(list(project) + list(extra_skill_dirs or []))
        owner: dict[str, str] = {m.name: "global" for m in self._global_loader.list_skills()}
        for d in ordered:
            scope = "project" if d in project else "extra"
            for metadata in self._dir_loader(d).list_skills():
                owner[metadata.name] = scope
        allowed = {"global": allowed_global, "project": allowed_project, "extra": allowed_extra}
        return {
            name for name, scope in owner.items()
            if allowed[scope] is None or name in allowed[scope]
        }

    def _dir_loader(self, directory: str) -> SkillLoader:
        loader = self._dir_loaders.get(directory)
        if loader is None:
            loader = self._dir_loaders.setdefault(
                directory,
                DirectorySkillLoader(
                    directory,
                    exclude_dirs=DEFAULT_EXCLUDE_DIRS,
                    ttl_seconds=self._ttl_seconds,
                ),
            )
        return loader

    # ------------------------------------------------------------------
    # Runtime enable/disable
    # ------------------------------------------------------------------

    @property
    def disabled_skills(self) -> set[str]:
        return self._disabled

    def toggle(self, name: str) -> bool:
        """Toggle a skill's enabled state. Returns the new enabled state."""
        if name in self._disabled:
            self._disabled.discard(name)
            return True
        self._disabled.add(name)
        return False

    # ------------------------------------------------------------------
    # UI reporting (wider than agent visibility)
    # ------------------------------------------------------------------

    def list_global_skills(self) -> list[SkillMetadata]:
        """Global skills only, disabled ones included."""
        return self._global_loader.list_skills()

    def list_overlay_skills(self, overlay_dirs: str | list[str] | tuple[str, ...] | None) -> list[SkillMetadata]:
        """Skills from ``overlay_dirs``, later directories winning."""
        merged: dict[str, SkillMetadata] = {}
        for d in _normalize_dirs(overlay_dirs):
            for metadata in self._dir_loader(d).list_skills():
                merged[metadata.name] = metadata
        return [merged[name] for name in sorted(merged)]

    def list_all_skills(self, overlay_dirs: str | list[str] | tuple[str, ...] | None = None) -> list[SkillMetadata]:
        """Global skills plus ``overlay_dirs``, disabled skills included."""
        merged: dict[str, SkillMetadata] = {
            metadata.name: metadata for metadata in self._global_loader.list_skills()
        }
        for metadata in self.list_overlay_skills(overlay_dirs):
            merged[metadata.name] = metadata
        return [merged[name] for name in sorted(merged)]

    def known_skill_names(self) -> set[str]:
        """Names from the global directories and every overlay directory seen so far."""
        names = {metadata.name for metadata in self._global_loader.list_skills()}
        for loader in list(self._dir_loaders.values()):
            names.update(metadata.name for metadata in loader.list_skills())
        return names

    def resolve_root_any(
        self,
        name: str,
        overlay_dirs: str | list[str] | tuple[str, ...] | None = None,
    ) -> Path:
        """Real directory of a skill for display, ignoring the disabled filter."""
        sources: list[SkillLoader] = [self._global_loader]
        sources.extend(self._dir_loader(d) for d in _normalize_dirs(overlay_dirs))
        for loader in reversed(sources):
            try:
                return loader.resolve_root(name)
            except SkillNotFoundError:
                continue
        available = sorted({metadata.name for metadata in self.list_all_skills(overlay_dirs)})
        raise SkillNotFoundError(name, available=available)
