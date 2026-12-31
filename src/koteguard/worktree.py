"""Git worktree engine – create, list, and tear down agent worktrees."""

from __future__ import annotations

import json
import re
import shutil
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import git

from koteguard.config import (
    SESSIONS_DIR,
    WORKTREES_DIR,  # noqa: F401 — imported for test-patching
    append_audit,  # noqa: F401 — imported for test-patching
    append_session_audit,
    atomic_write_text,
    checked_session_path,
    load_global_config,
)
from koteguard.models import AgentMode, SessionMeta, SessionStatus


class CleanupError(RuntimeError):
    """Cleanup could not safely complete; preserve the session for recovery."""


def _slugify(text: str) -> str:
    """Convert arbitrary string to a safe directory slug."""
    text = text.lower()
    text = re.sub(r"[^a-z0-9]+", "-", text)
    text = text.strip("-")
    return text[:40] or "project"


def _session_meta_path(session_id: str) -> Path:
    return checked_session_path(SESSIONS_DIR, session_id, "meta.json")


def load_session(session_id: str) -> SessionMeta | None:
    """Load a session from ~/.kote/sessions/<id>/meta.json."""
    path = _session_meta_path(session_id)
    if not path.exists():
        return None
    data = json.loads(path.read_text(encoding="utf-8"))
    meta = SessionMeta.model_validate(data)
    if meta.session_id != session_id:
        raise ValueError("Session metadata ID does not match directory")
    return meta


def save_session(meta: SessionMeta) -> None:
    """Persist session metadata."""
    path = _session_meta_path(meta.session_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    atomic_write_text(path, json.dumps(meta.model_dump(mode="json"), indent=2, default=str))


def list_sessions() -> list[SessionMeta]:
    """Return all known sessions, sorted by created_at ascending (oldest first)."""
    sessions: list[SessionMeta] = []
    if not SESSIONS_DIR.exists():
        return sessions
    for session_dir in SESSIONS_DIR.iterdir():
        meta_file = session_dir / "meta.json"
        if meta_file.exists():
            try:
                meta = load_session(session_dir.name)
                if meta is not None:
                    sessions.append(meta)
            except Exception:
                pass
    # Sort by created_at so active[-1] always returns the most recently created session.
    # Folder names are random UUIDs — alphabetical order has no time relationship.
    sessions.sort(key=lambda s: s.created_at)
    return sessions


class WorktreeEngine:
    """Creates and manages isolated git worktrees for agent sessions."""

    def __init__(self, project_root: Path | None = None) -> None:
        self.project_root = project_root or Path.cwd()

    def _get_repo(self) -> git.Repo:
        return git.Repo(self.project_root, search_parent_directories=True)

    def create_worktree(
        self,
        task_description: str = "agent-task",
        session_id: str | None = None,
        base_branch: str | None = None,
        plan_title: str = "",
        agent_mode: AgentMode = AgentMode.COPILOT_CLI,
    ) -> SessionMeta:
        """
        Create a new git worktree for an agent session.

        Returns a populated SessionMeta.
        """
        cfg = load_global_config()
        with self._get_repo() as repo:
            project_root = Path(repo.working_tree_dir)

            if not session_id:
                session_id = str(uuid.uuid4())[:8]
            if _session_meta_path(session_id).exists():
                raise ValueError("Session ID already exists")
            timestamp = datetime.now(tz=UTC).strftime("%Y%m%d-%H%M%S")
            project_slug = _slugify(project_root.name)
            branch_name = f"kote/{session_id}-{_slugify(task_description)[:30]}"

            worktree_path = (
                Path(cfg.worktrees_dir).expanduser().resolve()
                / project_slug
                / f"{session_id}-{timestamp}"
            )
            worktree_path.parent.mkdir(parents=True, exist_ok=True)

            if base_branch is None:
                if repo.head.is_detached:
                    base_branch = "HEAD"
                else:
                    base_branch = repo.active_branch.name

            base_commit = repo.commit(base_branch).hexsha
            repo.git.worktree("add", "-b", branch_name, str(worktree_path), base_branch)

        meta = SessionMeta(
            session_id=session_id,
            project_slug=project_slug,
            project_root=project_root,
            worktree_path=worktree_path,
            branch_name=branch_name,
            base_branch=base_branch,
            base_commit=base_commit,
            status=SessionStatus.ACTIVE,
            plan_title=plan_title or task_description,
            agent_mode=agent_mode,
        )
        save_session(meta)

        # Create session subdirectory structure
        self._create_session_dirs(session_id)

        first_entry: dict[str, Any] = {
            "timestamp": datetime.now(tz=UTC).isoformat(),
            "event": "session_created",
            "session_id": session_id,
            "details": {
                "branch": branch_name,
                "worktree_path": str(worktree_path),
                "project_root": str(project_root),
                "plan_title": plan_title,
            },
        }
        append_session_audit(session_id, first_entry)

        return meta

    def _create_session_dirs(self, session_id: str) -> None:
        """Create context/, logs/, output/ subdirs for a session."""
        for subdir in ("context", "logs", "output"):
            (SESSIONS_DIR / session_id / subdir).mkdir(parents=True, exist_ok=True)

    def copy_context_files(
        self,
        session_id: str,
        files: dict[str, Path],
        *,
        required: set[str] | None = None,
        source_root: Path | None = None,
    ) -> None:
        """Copy session context, keeping missing optional inputs distinct from failures."""
        required = required or set()
        context_dir = checked_session_path(SESSIONS_DIR, session_id, "context")
        context_dir.mkdir(parents=True, exist_ok=True)
        for dest_name, src_path in files.items():
            if Path(dest_name).name != dest_name or not dest_name:
                raise ValueError(f"Invalid context filename: {dest_name}")
            if source_root is not None and not src_path.resolve().is_relative_to(
                source_root.resolve()
            ):
                raise ValueError(f"Context source escapes worktree: {dest_name}")
            if not src_path.exists():
                if dest_name in required:
                    raise FileNotFoundError(f"Required context missing: {dest_name}")
                continue
            if src_path.is_symlink() or not src_path.is_file():
                raise ValueError(f"Refusing nonregular context file: {dest_name}")
            destination = checked_session_path(SESSIONS_DIR, session_id, f"context/{dest_name}")
            with src_path.open("rb") as source, destination.open("xb") as target:
                shutil.copyfileobj(source, target)

    @contextmanager
    def _checked_repos(self, meta: SessionMeta) -> Iterator[tuple[git.Repo, git.Repo]]:
        """Resolve the actual project and session worktree, never a parent fallback."""
        if meta.status != SessionStatus.ACTIVE:
            raise CleanupError("Session is not active.")
        with self._get_repo() as repo:
            root = Path(repo.working_tree_dir).resolve()
            if root != meta.project_root.resolve():
                raise CleanupError("Run cleanup from the session's original project.")
            with git.Repo(meta.worktree_path) as wt:
                if (
                    Path(wt.working_tree_dir).resolve() != meta.worktree_path.resolve()
                    or Path(wt.common_dir).resolve() != Path(repo.common_dir).resolve()
                    or wt.head.is_detached
                    or wt.active_branch.name != meta.branch_name
                    or not meta.branch_name.startswith("kote/")
                ):
                    raise CleanupError(
                        "Session worktree or branch does not match its saved metadata."
                    )
                yield repo, wt

    @staticmethod
    def _has_pending_operation(repo: git.Repo) -> bool:
        return any(
            (Path(repo.git_dir) / name).exists()
            for name in (
                "MERGE_HEAD",
                "CHERRY_PICK_HEAD",
                "REVERT_HEAD",
                "rebase-merge",
                "rebase-apply",
                "sequencer",
            )
        )

    @contextmanager
    def check_accept(self, meta: SessionMeta) -> Iterator[tuple[git.Repo, git.Repo]]:
        """Verify merge target and worktree contents before destructive operations."""
        with self._checked_repos(meta) as (repo, wt):
            if not meta.base_branch or not meta.base_commit or meta.base_branch == "HEAD":
                raise CleanupError(
                    "No recorded named base branch; merge this legacy/detached session manually."
                )
            if repo.head.is_detached or repo.active_branch.name != meta.base_branch:
                raise CleanupError(
                    f"Check out the original base branch {meta.base_branch!r} first."
                )
            if self._has_pending_operation(repo) or self._has_pending_operation(wt):
                raise CleanupError("Finish or abort the existing Git operation before cleanup.")
            if not repo.is_ancestor(meta.base_commit, repo.head.commit):
                raise CleanupError("Base branch no longer contains the original session commit.")
            if not repo.is_ancestor(meta.base_commit, wt.head.commit):
                raise CleanupError(
                    "Worktree branch no longer contains the original session commit."
                )
            if repo.is_dirty(untracked_files=False):
                raise CleanupError(
                    "Original project has tracked local changes; commit or stash them first."
                )
            # Git's --no-overwrite-ignore alone is not reliable for every merge
            # strategy. Refuse collisions with any untracked/ignored destination
            # path, including file-to-directory transitions, before merging.
            changes = repo.git.diff(
                f"{meta.base_commit}...{meta.branch_name}", "--name-only", "-z"
            ).split("\0")
            local_paths = [Path(path) for path in self._local_files(repo)]
            for changed in filter(None, changes):
                path = Path(changed)
                if any(
                    path.is_relative_to(local) or local.is_relative_to(path)
                    for local in local_paths
                ):
                    raise CleanupError(
                        f"Merge would overlap a local untracked/ignored project path: {changed!r}"
                    )
            # Git worktree remove can delete ignored files too: neither force nor
            # validation overrides may discard any uncommitted content on acceptance.
            if self._unsafe_local_files(meta, wt):
                raise CleanupError(
                    "Worktree has uncommitted, untracked or ignored files. Review and commit intended "
                    "changes, or move local-only files to a safe location before retrying."
                )
            yield repo, wt

    def _local_files(self, wt: git.Repo) -> set[str]:
        # -z prevents spaces, quotes, and unusual characters from changing path identity.
        paths = wt.git.ls_files("--others", "--exclude-standard", "-z")
        ignored = wt.git.ls_files("--others", "--ignored", "--exclude-standard", "-z")
        return set((paths + "\0" + ignored).split("\0")) - {""}

    def _unsafe_local_files(self, meta: SessionMeta, wt: git.Repo) -> bool:
        if wt.is_dirty(untracked_files=False):
            return True
        local = self._local_files(wt)
        if local - set(meta.generated_files):
            return True
        return any(
            not (meta.worktree_path / path).is_file()
            or (meta.worktree_path / path).is_symlink()
            or not (meta.worktree_path / path)
            .resolve()
            .is_relative_to(meta.worktree_path.resolve())
            for path in local
        )

    def changed_files(self, meta: SessionMeta) -> list[str]:
        with self.check_accept(meta) as (repo, _):
            return [
                path
                for path in repo.git.diff(
                    f"{meta.base_commit}...{meta.branch_name}", "--name-only", "-z"
                ).split("\0")
                if path
            ]

    def accept_worktree(
        self,
        session_id: str,
        force: bool = False,
    ) -> bool:
        """Merge a clean session into its recorded base; never hide a Git failure."""
        meta = load_session(session_id)
        if not meta:
            return False

        with self.check_accept(meta) as (repo, wt):
            tip = wt.head.commit.hexsha
            # Persistent GitPython subprocesses hold the worktree directory open on Windows.
            wt.close()
            committed_stubs = set(self.changed_files(meta)) & set(meta.generated_files)
            if committed_stubs:
                raise CleanupError(
                    f"Committed KoteGuard placeholder or session-only guidance paths: {sorted(committed_stubs)!r}; "
                    "remove them from the commit before accepting."
                )
            history_dir = self._history_dir(meta.project_root, session_id)
            history_dir.mkdir(parents=True, exist_ok=False)
            patch_content = repo.git.diff(f"{meta.base_commit}...{tip}", "--binary")
            (history_dir / "changes.diff").write_text(patch_content, encoding="utf-8")
            self._archive_accept(session_id, meta.worktree_path, history_dir)

            try:
                repo.git.merge(
                    tip,
                    "--no-ff",
                    "--no-overwrite-ignore",
                    "-m",
                    f"feat(kote/{session_id}): accept agent changes",
                )
            except git.GitCommandError as exc:
                # We checked for an existing merge before starting ours. Abort only
                # this failing merge, not a pre-existing user operation.
                if (Path(repo.git_dir) / "MERGE_HEAD").exists():
                    try:
                        repo.git.merge("--abort")
                    except git.GitCommandError as abort_exc:
                        raise CleanupError(
                            "Merge failed and automatic abort failed. Resolve or abort manually; "
                            "the session worktree has been retained."
                        ) from abort_exc
                raise CleanupError(
                    "Merge failed; original session worktree and branch retained."
                ) from exc

            if not repo.is_ancestor(tip, repo.head.commit):
                raise CleanupError(
                    "Git did not confirm the session commit is merged; retained worktree."
                )
            # Recheck after merging to avoid deleting changed worktree contents.
            with self.check_accept(meta) as (_, checked_wt):
                if checked_wt.head.commit.hexsha != tip:
                    raise CleanupError("Worktree changed during merge; retained for review.")
                # Archive session-generated files rather than commit them or discard them.
                # Move only paths produced by prep and validated as ordinary files.
                local_files = self._local_files(checked_wt)
                generated_dir = history_dir / "generated"
                for relative in sorted(local_files):
                    source = meta.worktree_path / relative
                    destination = generated_dir / relative
                    destination.parent.mkdir(parents=True, exist_ok=True)
                    if destination.exists():
                        raise CleanupError(
                            "Generated file archive already exists; retained worktree."
                        )
                    shutil.move(str(source), str(destination))
                if self._local_files(checked_wt) or checked_wt.is_dirty(untracked_files=False):
                    raise CleanupError("Worktree changed during merge; retained for review.")
            try:
                self._remove_worktree(meta, repo, discard=False)
            except git.GitCommandError as exc:
                raise CleanupError(
                    "Merge succeeded, but Git cleanup failed. The session remains active; "
                    "its committed changes are already in the base branch. Close the agent "
                    "and inspect git worktree list and git branch before retrying. "
                    "If Git removed the worktree registration, recreate it from the "
                    "retained session branch before retrying."
                ) from exc
            self._complete(meta, SessionStatus.COMPLETED, history_dir, "worktree_accepted")
            return True

    def discard_worktree(self, session_id: str) -> bool:
        """Explicitly discard one checked session's changes, but never delete an arbitrary path."""
        meta = load_session(session_id)
        if not meta:
            return False
        with self._checked_repos(meta) as (repo, wt):
            wt.close()
            history_dir = self._history_dir(meta.project_root, session_id)
            history_dir.mkdir(parents=True, exist_ok=False)
            self._archive_discard(session_id, history_dir)
            self._remove_worktree(meta, repo, discard=True)
            self._complete(meta, SessionStatus.DISCARDED, history_dir, "worktree_discarded")
            return True

    def _complete(
        self, meta: SessionMeta, status: SessionStatus, history_dir: Path, event: str
    ) -> None:
        meta.status = status
        meta.completed_at = datetime.now(tz=UTC)
        save_session(meta)
        append_session_audit(
            meta.session_id,
            {
                "timestamp": datetime.now(tz=UTC).isoformat(),
                "event": event,
                "session_id": meta.session_id,
                "details": {"history_dir": str(history_dir)},
            },
        )

    @staticmethod
    def _archive_file(
        root: Path, relative: str, history_dir: Path, *, name: str | None = None
    ) -> None:
        src = root / relative
        if not src.exists() and not src.is_symlink():
            return
        if (
            src.is_symlink()
            or not src.is_file()
            or not src.resolve().is_relative_to(root.resolve())
        ):
            raise CleanupError(f"Refusing to archive nonlocal or nonregular file: {relative}")
        dest = history_dir / (name or src.name)
        with src.open("rb") as source, dest.open("xb") as target:
            shutil.copyfileobj(source, target)

    def _archive_accept(self, session_id: str, worktree_path: Path, history_dir: Path) -> None:
        """Archive session context; failures must stop cleanup."""
        history_dir.mkdir(parents=True, exist_ok=True)
        for fname in ("PLAN.md", "TASK.md"):
            self._archive_file(worktree_path, fname, history_dir)
        self._archive_file(
            SESSIONS_DIR / session_id, "context/PLAN.md", history_dir, name="initial-plan.md"
        )
        for relative in ("logs/audit.jsonl", "output/validation-report.md"):
            self._archive_file(SESSIONS_DIR / session_id, relative, history_dir)

    def _archive_discard(self, session_id: str, history_dir: Path) -> None:
        """On discard, archive the original plan and audit log."""
        history_dir.mkdir(parents=True, exist_ok=True)
        for relative in ("context/PLAN.md", "logs/audit.jsonl"):
            self._archive_file(SESSIONS_DIR / session_id, relative, history_dir)

    def _remove_worktree(self, meta: SessionMeta, repo: git.Repo, *, discard: bool) -> None:
        """Use Git itself; never fall back to recursively deleting a directory."""
        args = ["remove"]
        if discard:
            args.append("--force")
        repo.git.worktree(*args, str(meta.worktree_path))
        repo.git.branch("-D" if discard else "-d", meta.branch_name)

    def _history_dir(self, project_root: Path, session_id: str) -> Path:
        timestamp = datetime.now(tz=UTC).strftime("%Y%m%d-%H%M%S")
        slug = _slugify(session_id)
        archive_root = project_root / ".kote" / "history"
        if (
            (project_root / ".kote").is_symlink()
            or archive_root.is_symlink()
            or not archive_root.resolve().is_relative_to(project_root.resolve())
        ):
            raise CleanupError("Refusing to archive outside project history.")
        return archive_root / f"{timestamp}-{uuid.uuid4().hex[:8]}-{slug}"
