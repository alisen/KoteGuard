"""Config management – read/write TOML for global and per-project config."""

from __future__ import annotations

import json
import re
import tempfile
import tomllib
from pathlib import Path
from typing import Any

import tomli_w

from koteguard.models import AgentMode, GlobalConfig, IDEChoice, ProjectLocalConfig

# ---------------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------------

KOTE_HOME = Path.home() / ".kote"
GLOBAL_CONFIG_PATH = KOTE_HOME / "config.toml"
TEMPLATES_DIR = KOTE_HOME / "templates"
SESSIONS_DIR = KOTE_HOME / "sessions"
WORKTREES_DIR = KOTE_HOME / "worktrees"
AUDIT_LOG_PATH = KOTE_HOME / "audit.jsonl"

# User-level cache for skills downloaded from github.com/android/skills
ANDROID_SKILLS_CACHE_DIR = KOTE_HOME / "android-skills"


def checked_local_path(root: Path, relative: str | Path) -> Path:
    """Reject paths redirected outside local state or through symlinks."""
    rel = Path(relative)
    if rel.is_absolute() or rel.drive or ".." in rel.parts:
        raise ValueError(f"Invalid local state path: {relative}")
    path = root / rel
    if not path.resolve().is_relative_to(root.resolve()):
        raise ValueError(f"Local state path escapes its root: {relative}")
    if any(
        (root / Path(*rel.parts[:index])).is_symlink() for index in range(1, len(rel.parts) + 1)
    ):
        raise ValueError(f"Symlinked local state path: {relative}")
    return path


def checked_session_path(root: Path, session_id: str, relative: str = "") -> Path:
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]*", session_id):
        raise ValueError("Invalid session ID")
    return checked_local_path(root, Path(session_id) / relative)


def atomic_write_text(path: Path, content: str) -> None:
    """Replace a local state file only after the new contents are written."""
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.is_symlink():
        raise ValueError(f"Refusing to overwrite symlink: {path}")
    tmp = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=path.parent, delete=False
        ) as file:
            tmp = Path(file.name)
            file.write(content)
        tmp.replace(path)
    finally:
        if tmp is not None:
            tmp.unlink(missing_ok=True)


def _ensure_kote_home() -> None:
    """Create ~/.kote directory structure if it doesn't exist."""
    for d in (KOTE_HOME, TEMPLATES_DIR, SESSIONS_DIR, WORKTREES_DIR):
        d.mkdir(parents=True, exist_ok=True)


# ---------------------------------------------------------------------------
# Global config
# ---------------------------------------------------------------------------


def load_global_config() -> GlobalConfig:
    """Read ~/.kote/config.toml, returning defaults without writing anything."""
    if not GLOBAL_CONFIG_PATH.exists():
        return GlobalConfig()
    raw = tomllib.loads(GLOBAL_CONFIG_PATH.read_text(encoding="utf-8"))
    return GlobalConfig.model_validate(raw)


def save_global_config(cfg: GlobalConfig) -> None:
    """Persist global config to ~/.kote/config.toml."""
    _ensure_kote_home()
    data = cfg.model_dump(mode="json")
    data = {k: str(v) if isinstance(v, Path) else v for k, v in data.items()}
    atomic_write_text(GLOBAL_CONFIG_PATH, tomli_w.dumps(data))


# ---------------------------------------------------------------------------
# Per-project config
# ---------------------------------------------------------------------------


def project_kote_dir(project_root: Path) -> Path:
    return project_root / ".kote"


def load_project_config(project_root: Path) -> ProjectLocalConfig:
    """Load per-project .kote/local.toml (git-ignored)."""
    cfg_path = checked_local_path(project_root, ".kote/local.toml")
    if not cfg_path.exists():
        return ProjectLocalConfig()
    raw = tomllib.loads(cfg_path.read_text(encoding="utf-8"))
    return ProjectLocalConfig.model_validate(raw)


def save_project_config(project_root: Path, cfg: ProjectLocalConfig) -> None:
    """Persist per-project .kote/local.toml."""
    cfg_path = checked_local_path(project_root, ".kote/local.toml")
    data = cfg.model_dump(mode="json", exclude_none=True)
    atomic_write_text(cfg_path, tomli_w.dumps(data))


def ensure_project_gitignore(project_root: Path) -> None:
    """Add .kote/local.toml and .kote/history/ to the project .gitignore."""
    gi_path = project_root / ".gitignore"
    entries_needed = [".kote/local.toml", ".kote/history/"]

    existing = gi_path.read_text(encoding="utf-8") if gi_path.exists() else ""
    additions = [e for e in entries_needed if e not in existing]

    if additions:
        content = existing
        if content and not content.endswith("\n"):
            content += "\n"
        content += "\n".join(additions) + "\n"
        gi_path.write_text(content, encoding="utf-8")


def ensure_project_exclude(project_root: Path) -> None:
    """Keep local session files ignored without modifying the repository's .gitignore."""
    import git

    with git.Repo(project_root) as repo:
        exclude = Path(repo.common_dir).resolve() / "info" / "exclude"
    exclude.parent.mkdir(parents=True, exist_ok=True)
    existing = exclude.read_text(encoding="utf-8") if exclude.exists() else ""
    if "/.kote/" not in existing.splitlines():
        content = existing + ("\n" if existing and not existing.endswith("\n") else "")
        exclude.write_text(content + "/.kote/\n", encoding="utf-8")


# ---------------------------------------------------------------------------
# Audit log (JSONL) – global
# ---------------------------------------------------------------------------


def append_audit(entry: dict[str, Any]) -> None:
    """Append a JSON-serialisable dict to the global JSONL audit log."""
    _ensure_kote_home()
    with AUDIT_LOG_PATH.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(entry) + "\n")


def read_audit_log() -> list[dict[str, Any]]:
    """Return all entries from the JSONL audit log."""
    if not AUDIT_LOG_PATH.exists():
        return []
    entries: list[dict[str, Any]] = []
    for line in AUDIT_LOG_PATH.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line:
            try:
                entries.append(json.loads(line))
            except json.JSONDecodeError:
                pass
    return entries


# ---------------------------------------------------------------------------
# Per-session audit log
# ---------------------------------------------------------------------------


def append_session_audit(session_id: str, entry: dict[str, Any]) -> None:
    """Append an entry to the per-session audit.jsonl in sessions/{id}/logs/."""
    session_logs_dir = checked_session_path(SESSIONS_DIR, session_id, "logs")
    session_logs_dir.mkdir(parents=True, exist_ok=True)
    audit_path = checked_session_path(SESSIONS_DIR, session_id, "logs/audit.jsonl")
    with audit_path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(entry) + "\n")

    # Also write to global audit log
    append_audit(entry)


def read_session_audit(session_id: str) -> list[dict[str, Any]]:
    """Return all per-session audit entries."""
    audit_path = checked_session_path(SESSIONS_DIR, session_id, "logs/audit.jsonl")
    if not audit_path.exists():
        return []
    entries: list[dict[str, Any]] = []
    for line in audit_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line:
            try:
                entries.append(json.loads(line))
            except json.JSONDecodeError:
                pass
    return entries


# ---------------------------------------------------------------------------
# Feature-flag helpers
# ---------------------------------------------------------------------------


def resolve_android_cli_enabled(project_root: Path) -> bool:
    """Return effective android_cli_enabled: project local → global → default True."""
    local = load_project_config(project_root)
    if local.android_cli_enabled is not None:
        return local.android_cli_enabled
    return load_global_config().android_cli_enabled


def resolve_ide(project_root: Path, override: str | None = None) -> IDEChoice:
    """Explicit override wins over the project default, then the global default."""
    if override is not None:
        return IDEChoice(override)
    local = load_project_config(project_root)
    if local.default_ide is not None:
        return IDEChoice(local.default_ide)
    return IDEChoice(load_global_config().default_ide)


def resolve_agent_mode(project_root: Path | None = None) -> AgentMode:
    """Return effective agent mode from global config."""
    cfg = load_global_config()
    return AgentMode(cfg.agent_mode)


# ---------------------------------------------------------------------------
# Worktree context check
# ---------------------------------------------------------------------------


def check_worktree_context() -> bool:
    """Return True if CWD is inside a known kote worktree."""
    cwd = Path.cwd()
    if not SESSIONS_DIR.exists():
        return False
    for session_dir in SESSIONS_DIR.iterdir():
        meta_file = session_dir / "meta.json"
        if not meta_file.exists():
            continue
        try:
            data = json.loads(meta_file.read_text(encoding="utf-8"))
            wt_path = Path(str(data.get("worktree_path", "")))
            if wt_path.exists() and (cwd == wt_path or cwd.is_relative_to(wt_path)):
                return True
        except Exception:
            pass
    return False
