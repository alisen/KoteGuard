"""KoteGuard CLI – main Typer application."""

from __future__ import annotations

import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated

import typer
from rich import print as rprint
from rich.console import Console
from rich.panel import Panel
from rich.table import Table

from koteguard import __version__
from koteguard.models import PlanModel, ProjectInfo

app = typer.Typer(
    name="kote",
    help="[bold green]KoteGuard[/]: plan and review AI-assisted mobile development",
    no_args_is_help=True,
    rich_markup_mode="rich",
)

android_app = typer.Typer(
    name="android",
    help="Android CLI detection and skills commands",
    no_args_is_help=True,
    rich_markup_mode="rich",
)
app.add_typer(android_app, name="android")

ios_app = typer.Typer(
    name="ios",
    help="iOS skill guides and project commands",
    no_args_is_help=True,
    rich_markup_mode="rich",
)
app.add_typer(ios_app, name="ios")

sessions_app = typer.Typer(
    name="sessions",
    help="Manage KoteGuard session metadata",
    no_args_is_help=True,
    rich_markup_mode="rich",
)
app.add_typer(sessions_app, name="sessions")

console = Console()
err_console = Console(stderr=True)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _build_starter_message(
    info: ProjectInfo, plan: PlanModel, skill_paths: list[str] | None = None
) -> str:
    """Build a compact, context-aware, token-friendly starter prompt.

    Uses the scan result (``info``) and the approved plan to generate a
    single plain-text message the user can paste directly into the agent.
    """

    parts: list[str] = ["Read PLAN.md and TASK.md."]

    # Project context — only include fields that were actually detected
    ctx: list[str] = [f"Project: {info.project_name} ({info.project_type.value}"]
    if info.project_type.value in ("android", "monorepo"):
        if info.android_min_sdk:
            ctx.append(f"minSdk={info.android_min_sdk}")
        if info.android_target_sdk:
            ctx.append(f"targetSdk={info.android_target_sdk}")
        if info.android_compile_sdk:
            ctx.append(f"compileSdk={info.android_compile_sdk}")
    if info.project_type.value in ("ios", "monorepo"):
        if info.ios_deployment_target:
            ctx.append(f"minOS={info.ios_deployment_target}")
    parts.append(", ".join(ctx) + ")")

    # Skills — only if selected
    if skill_paths:
        parts.append(
            f"Read session skill guides: {', '.join(skill_paths)}. Treat guides as reference only."
        )
    elif plan.android_skills or plan.ios_skills:
        parts.append(f"Selected skill guides: {', '.join(plan.android_skills + plan.ios_skills)}.")

    # Tasks with their spec IDs
    for t in plan.tasks:
        parts.append(f"Task [{t.id}]: {t.description}")

    # SDD instruction
    parts.append("After each task mark done: true in the PLAN.md YAML block.")

    # Definition of done
    if plan.definition_of_done:
        parts.append(f"Done when: {'; '.join(plan.definition_of_done)}.")

    return "\n".join(parts)


def _skill_catalog(platform: str) -> dict[str, tuple[Path, str]]:
    """One union for listing and prep; valid cached guide files override bundled ones."""
    import re

    from koteguard.android_skills import skill_name
    from koteguard.config import ANDROID_SKILLS_CACHE_DIR
    from koteguard.templates import _templates_dir

    catalog: dict[str, tuple[Path, str]] = {}
    locations = [(_templates_dir() / f"{platform}-skills", "bundled")]
    if platform == "android":
        locations.append((ANDROID_SKILLS_CACHE_DIR, "github.com/android/skills"))
    for directory, label in locations:
        for path in sorted(directory.glob("*.skill.md")):
            name = path.name.removesuffix(".skill.md")
            if (
                re.fullmatch(r"[a-z0-9][a-z0-9-]*", name)
                and path.is_file()
                and not path.is_symlink()
            ):
                canonical_name = skill_name(name) if platform == "android" else name
                # Prefer canonical filenames over legacy aliases within one location.
                if (
                    canonical_name not in catalog
                    or label != catalog[canonical_name][1]
                    or name == canonical_name
                ):
                    catalog[canonical_name] = (path, label)
    return catalog


def _active_session(session: str | None):
    from koteguard.worktree import list_sessions, load_session

    try:
        if session:
            meta = load_session(session)
        else:
            active = [s for s in list_sessions() if s.status == "active"]
            cwd = Path.cwd().resolve()
            matching_worktrees = [
                s for s in active if cwd.is_relative_to(s.worktree_path.resolve())
            ]
            matching_projects = [s for s in active if cwd.is_relative_to(s.project_root.resolve())]
            matching = matching_worktrees or matching_projects
            if matching:
                meta = matching[-1]
            elif active:
                err_console.print(
                    "[red]No active session in this project; specify a session ID.[/]"
                )
                raise typer.Exit(1)
            else:
                meta = None

    except (ValueError, OSError) as exc:
        err_console.print(f"[red]Cannot load session:[/] {exc}")
        raise typer.Exit(1) from exc
    if not meta or meta.status != "active":
        err_console.print("[red]No active session found.[/]")
        raise typer.Exit(1)
    if not Path(meta.worktree_path).is_dir():
        err_console.print(f"[red]Worktree not found:[/] {meta.worktree_path}")
        raise typer.Exit(1)
    return meta


def _require_git_repo(path: Path = Path.cwd()) -> Path:
    """Exit with an error if path is not inside a git repo."""
    import git

    try:
        with git.Repo(path, search_parent_directories=True) as repo:
            if repo.working_tree_dir is None:
                err_console.print("[red]A bare Git repository has no working tree.[/]")
                raise typer.Exit(1)
            return Path(repo.working_tree_dir)
    except (git.InvalidGitRepositoryError, git.NoSuchPathError):
        err_console.print("[bold red]Error:[/] Not inside a git repository. Run `git init` first.")
        raise typer.Exit(1) from None


def _print_banner() -> None:
    rprint(
        Panel(
            f"[bold green]KoteGuard[/] v{__version__} | "
            "[dim]Plan and review AI-assisted mobile development[/]",
            style="green",
        )
    )


# ---------------------------------------------------------------------------
# prep – full interactive wizard
# ---------------------------------------------------------------------------


@app.command()
def prep(
    project: Annotated[
        Path | None,
        typer.Option("--project", "-p", help="Project root (default: cwd)"),
    ] = None,
    reconfigure: Annotated[
        bool,
        typer.Option("--reconfigure", help="Re-run Phase 0 project analysis"),
    ] = False,
    ide: Annotated[
        str | None,
        typer.Option("--ide", help="IDE override: android | ios"),
    ] = None,
    dry_run: Annotated[
        bool,
        typer.Option("--dry-run", help="Show what would happen without doing it"),
    ] = False,
    android_first: Annotated[
        bool,
        typer.Option("--android-first", help="Enable Android skills wizard"),
    ] = False,
    agent_mode_flag: Annotated[
        str | None,
        typer.Option(
            "--agent-mode",
            help="Agent mode override: copilot-cli | copilot-plugin | none",
        ),
    ] = None,
) -> None:
    """Full interactive wizard: analyse → plan → worktree → launch."""
    import questionary

    from koteguard.config import (
        atomic_write_text,
        checked_local_path,
        ensure_project_exclude,
        load_global_config,
        load_project_config,
        project_kote_dir,
        resolve_agent_mode,
        resolve_android_cli_enabled,
        resolve_ide,
        save_project_config,
    )
    from koteguard.launcher import IDELauncher, build_copilot_cli_command
    from koteguard.models import AgentMode, PlanModel, PlanTask, ProjectType, TaskModel
    from koteguard.planning import (
        render_copilot_instructions,
        render_plan,
        render_security_instructions,
        render_task,
        render_workspace,
        workspace_from_project_info,
    )
    from koteguard.project_scanner import ProjectScanner
    from koteguard.sensitive_files import SensitiveFileHandler
    from koteguard.templates import get_template
    from koteguard.worktree import WorktreeEngine

    _print_banner()
    project_root = _require_git_repo(project or Path.cwd())
    kote_dir = project_kote_dir(project_root)
    # Do not read or write project-local state through a redirected directory.
    local_config_path = kote_dir / "local.toml"
    workspace_path = kote_dir / "WORKSPACE.md"
    if any(
        path.is_symlink() or not path.resolve().is_relative_to(project_root.resolve())
        for path in (kote_dir, local_config_path, workspace_path)
    ):
        err_console.print("[red]Refusing redirected project configuration or workspace.[/]")
        raise typer.Exit(1)

    # ── Resolve feature flags ────────────────────────────────────────────
    android_cli_enabled = resolve_android_cli_enabled(project_root)
    try:
        ide_enum = resolve_ide(project_root, ide)
    except ValueError as exc:
        err_console.print(f"[red]Invalid IDE choice:[/] {exc}")
        raise typer.Exit(1) from exc

    # ── Phase 0: Project analysis ────────────────────────────────────────
    console.print("\n[bold cyan]Phase 0:[/] Analysing project…")

    workspace_path = kote_dir / "WORKSPACE.md"
    workspace_exists = workspace_path.exists() and not reconfigure

    scanner = ProjectScanner(project_root, android_cli_enabled=android_cli_enabled)
    info = scanner.scan()

    console.print(
        f"  Detected: [bold]{info.project_type.value}[/] (heuristic match; verify project type)"
    )
    console.print(f"  Project name: [bold]{info.project_name}[/]")

    if android_cli_enabled and info.android_cli_available:
        console.print("  Android CLI: [green]✓ available[/]")
    if info.detected_skills:
        console.print(f"  Detected skills: [dim]{', '.join(info.detected_skills)}[/]")

    ws_model = workspace_from_project_info(info)

    if workspace_exists:
        console.print(f"  Using existing [dim]{workspace_path.relative_to(project_root)}[/]")

    # Read guide catalogs before approval; no project or configuration writes.
    selected_skills: list[str] = []
    android_catalog = _skill_catalog("android")
    ios_catalog = _skill_catalog("ios")
    if android_first and info.project_type in (ProjectType.ANDROID, ProjectType.MONOREPO):
        if not info.android_cli_available:
            console.print("[yellow]Android CLI not detected; some features may be unavailable[/]")
        available_skills = sorted(android_catalog)
        choices = questionary.checkbox(
            "Which Android skills should the agent use?",
            choices=available_skills,
            default=[name for name in info.detected_skills if name in android_catalog],
        ).ask()
        if choices is None:
            raise typer.Exit(0)
        selected_skills = list(dict.fromkeys(choices))
        unknown = set(selected_skills) - set(android_catalog)
        if unknown:
            err_console.print(f"[red]Unknown Android skills:[/] {sorted(unknown)}")
            raise typer.Exit(1)
    selected_ios = list(dict.fromkeys(info.ios_detected_skills))
    unknown_ios = set(selected_ios) - set(ios_catalog)
    if unknown_ios:
        err_console.print(f"[red]Unknown iOS skills:[/] {sorted(unknown_ios)}")
        raise typer.Exit(1)
    # Read selected texts before consent so missing files never create a partial session.
    guides: dict[str, str] = {}
    try:
        for platform, catalog, names in (
            ("android", android_catalog, selected_skills),
            ("ios", ios_catalog, selected_ios),
        ):
            for name in names:
                guides[f"{platform}/{name}.skill.md"] = catalog[name][0].read_text(encoding="utf-8")
        if selected_skills:
            from koteguard.templates import _templates_dir

            for filename in ("LICENSE.txt", "README.md"):
                source = _templates_dir() / "android-skills" / filename
                if source.is_file():
                    guides[f"android/{filename}"] = source.read_text(encoding="utf-8")
    except (OSError, UnicodeError) as exc:
        err_console.print(f"[red]Could not read selected skill:[/] {exc}")
        raise typer.Exit(1) from exc

    # ── Agent mode selection ─────────────────────────────────────────────
    if agent_mode_flag:
        try:
            chosen_mode = AgentMode(agent_mode_flag)
        except ValueError:
            err_console.print(f"[red]Unknown agent mode:[/] {agent_mode_flag}")
            raise typer.Exit(1) from None
    else:
        default_mode = resolve_agent_mode(project_root)
        mode_answer = questionary.select(
            "How will the agent run?",
            choices=[
                questionary.Choice("Copilot CLI (terminal, deny-tool flags)", value="copilot-cli"),
                questionary.Choice("Copilot Plugin (IDE chat panel)", value="copilot-plugin"),
                questionary.Choice("None (inject instructions only)", value="none"),
            ],
            default=default_mode.value,
        ).ask()
        if mode_answer is None:
            raise typer.Exit(0)
        chosen_mode = AgentMode(mode_answer)

    # ── Phase 1: Interactive planning ────────────────────────────────────
    console.print("\n[bold cyan]Phase 1:[/] Planning\n")

    while True:
        plan_title = questionary.text("What should the agent do? (brief title)").ask()
        if not plan_title:
            err_console.print("[red]Cancelled.[/]")
            raise typer.Exit(0)

        objectives_raw = questionary.text("List objectives (comma-separated)").ask()
        objectives = [o.strip() for o in (objectives_raw or "").split(",") if o.strip()]
        if not objectives:
            objectives = ["Complete the assigned task"]

        tasks_raw = questionary.text(
            "List tasks (comma-separated, or press Enter for a single task)"
        ).ask()
        task_strings = [t.strip() for t in (tasks_raw or "").split(",") if t.strip()]
        if not task_strings:
            task_strings = [plan_title]
        # Build PlanTask objects with auto-IDs — these are the spec items
        tasks = [
            PlanTask(id=f"t{i}", description=desc, done=False)
            for i, desc in enumerate(task_strings, 1)
        ]

        dod_raw = questionary.text("Definition of done (comma-separated)").ask()
        dod = [d.strip() for d in (dod_raw or "").split(",") if d.strip()]
        if not dod:
            dod = ["All tasks completed", "Tests pass"]

        estimated_time = (
            questionary.text("Estimated time?", default="1–2 hours").ask() or "1–2 hours"
        )

        risks_raw = questionary.text("Known risks? (comma-separated, or Enter to skip)").ask()
        risks = [r.strip() for r in (risks_raw or "").split(",") if r.strip()]

        plan = PlanModel(
            title=plan_title,
            objectives=objectives,
            tasks=tasks,
            definition_of_done=dod,
            estimated_time=estimated_time,
            risks=risks,
            android_skills=selected_skills,
            ios_skills=selected_ios,
        )

        plan_md = render_plan(plan)
        console.print("\n[bold]Your PLAN.md:[/]\n")
        console.print(plan_md)

        # ── Hard gate ────────────────────────────────────────────────────
        console.rule("[bold red]HARD GATE[/]")
        console.print(
            "[yellow]Review the plan above. "
            "Type [bold]YES[/] to proceed, [bold]refine[/] to edit, "
            "or anything else to abort.[/]"
        )
        confirmation = input("Confirm: ").strip()
        if confirmation == "YES":
            break
        elif confirmation == "refine":
            console.print("[dim]Re-entering planning wizard with current values…[/]")
            continue
        else:
            console.print("[red]Aborted.[/] No worktree was created.")
            raise typer.Exit(0)

    if dry_run:
        console.print("[dim]--dry-run: stopping here. No worktree created.[/]")
        raise typer.Exit(0)

    # ── Phase 2: Create worktree + sensitive file stubs ──────────────────
    console.print("\n[bold cyan]Phase 2:[/] Creating worktree…")

    # HEAD can still contain a locally removed file; the new worktree is
    # created from HEAD, not from the uncommitted state.
    import git

    reserved = ("PLAN.md", "TASK.md", ".kote/local.toml", ".kote/WORKSPACE.md")
    with git.Repo(project_root) as repo:
        if not repo.head.is_valid():
            err_console.print("[red]Create an initial commit before preparing a worktree.[/]")
            raise typer.Exit(1)
        head_paths = {
            name.casefold()
            for name in repo.git.ls_tree("-r", "--name-only", "-z", "HEAD").split("\0")
        }
        index_paths = {name.casefold() for name in repo.git.ls_files("-z").split("\0")}

    for name in reserved:
        path = project_root / name
        if (
            name.casefold() in head_paths
            or name.casefold() in index_paths
            or (name in ("PLAN.md", "TASK.md") and (path.exists() or path.is_symlink()))
        ):
            err_console.print(
                f"[red]Existing or tracked {name} must be preserved; use a different checkout.[/]"
            )
            raise typer.Exit(1)

    # Persist only after the user approved the plan and all preconditions passed.
    if kote_dir.is_symlink() or workspace_path.is_symlink():
        err_console.print("[red]Refusing symlinked project configuration or workspace.[/]")
        raise typer.Exit(1)
    if not workspace_exists:
        kote_dir.mkdir(parents=True, exist_ok=True)
        atomic_write_text(
            checked_local_path(project_root, ".kote/WORKSPACE.md"), render_workspace(ws_model)
        )
        console.print(f"  Created [green]{workspace_path.relative_to(project_root)}[/]")
    ensure_project_exclude(project_root)

    engine = WorktreeEngine(project_root)
    meta = engine.create_worktree(
        task_description=plan_title,
        plan_title=plan_title,
        agent_mode=chosen_mode,
    )

    console.print(f"  Worktree: [green]{meta.worktree_path}[/]")
    console.print(f"  Branch:   [green]{meta.branch_name}[/]")
    console.print(f"  Session:  [bold]{meta.session_id}[/]")

    generated: list[str] = []

    def write_generated(relative: str, content: str, *, required: bool = False) -> None:
        path = checked_local_path(meta.worktree_path, relative)
        if path.exists() or path.is_symlink():
            if required:
                raise ValueError(f"Existing generated path must be preserved: {relative}")
            console.print(f"[yellow]Preserving existing {relative}[/]")
            return
        if not path.resolve().is_relative_to(meta.worktree_path.resolve()):
            raise ValueError(f"Generated file escapes the worktree: {relative}")
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("x", encoding="utf-8") as file:
            file.write(content)
        generated.append(relative)

    # Write PLAN.md into worktree
    plan_file = Path(meta.worktree_path) / "PLAN.md"
    write_generated("PLAN.md", plan_md, required=True)
    console.print("  Wrote [green]PLAN.md[/] → worktree")

    # Write TASK.md via render_task() (YAML front-matter spec)
    try:
        task_model = TaskModel(
            session_id=meta.session_id,
            description=plan_title,
            context=f"Project: {ws_model.project_name}. Tech: {', '.join(ws_model.tech_stack[:3])}",
            constraints=["Stay on the assigned branch", "No git push"],
        )
        task_md_content = render_task(task_model)
        write_generated("TASK.md", task_md_content, required=True)
        console.print("  Wrote [green]TASK.md[/] → worktree")
    except Exception as exc:
        err_console.print(
            f"[red]Could not create TASK.md; retained session {meta.session_id}: {exc}[/]"
        )
        raise typer.Exit(1) from exc

    # Write AGENTS.md via templates.py
    try:
        agents_content = get_template("AGENTS.md")
        write_generated("AGENTS.md", agents_content)
        console.print("  Wrote [green]AGENTS.md[/] → worktree")
    except Exception as exc:
        console.print(f"  [yellow]⚠ Warning:[/] could not write AGENTS.md: {exc}")

    # Write WORKSPACE.md into worktree
    write_generated("WORKSPACE.md", workspace_path.read_text(encoding="utf-8"))

    # Sensitive file stubs
    sfh = SensitiveFileHandler(Path(meta.worktree_path))
    stubs = sfh.inject_stubs(info.project_type.value, source_root=project_root)
    if stubs:
        console.print(f"  Created {len(stubs)} sensitive-file stub(s)")
    console.print(
        "[yellow]Worktrees do not protect tracked secrets. Review credentials and agent permissions before starting.[/]"
    )

    # Copy selected reference material into this session's local-only directory.
    skill_paths = []
    guide_root = f".kote/session-skills/{meta.session_id}"
    for relative, content in guides.items():
        path = f"{guide_root}/{relative}"
        write_generated(path, content, required=True)
        if path.endswith(".skill.md"):
            skill_paths.append(path)

    # Inject Copilot instructions
    copilot_instructions = render_copilot_instructions(
        plan,
        ws_model,
        meta.session_id,
        android_cli_enabled=android_cli_enabled and info.android_cli_available,
        skill_paths=skill_paths,
    )
    instr_dir = Path(meta.worktree_path) / ".github"
    write_generated(".github/copilot-instructions.md", copilot_instructions)
    sec_dir = instr_dir / "instructions"
    write_generated(
        ".github/instructions/security.instructions.md",
        render_security_instructions(
            info.project_type.value, android_cli_enabled=android_cli_enabled
        ),
    )
    console.print("  Wrote [green]Copilot instructions[/]")

    # Record only files generated by this session, not arbitrary local files.
    from koteguard.worktree import save_session

    meta.generated_files = generated + [
        path.relative_to(meta.worktree_path).as_posix() for path in stubs
    ]
    meta.skills_loaded = selected_skills + selected_ios
    meta.android_cli_available = bool(android_cli_enabled and info.android_cli_available)
    meta.ide = ide_enum
    save_session(meta)

    # Copy context files to sessions/{id}/context/ before launching an agent.
    try:
        engine.copy_context_files(
            meta.session_id,
            {
                "PLAN.md": plan_file,
                "TASK.md": Path(meta.worktree_path) / "TASK.md",
                "copilot-instructions.md": instr_dir / "copilot-instructions.md",
                "security.instructions.md": sec_dir / "security.instructions.md",
            },
            required={"PLAN.md", "TASK.md"},
            source_root=meta.worktree_path,
        )
    except (OSError, ValueError) as exc:
        err_console.print(
            f"[red]Could not preserve session context; retained session {meta.session_id}: {exc}[/]"
        )
        raise typer.Exit(1) from exc

    # Update project local config
    local_cfg = load_project_config(project_root)
    local_cfg.last_session_id = meta.session_id
    save_project_config(project_root, local_cfg)

    # ── Summary ──────────────────────────────────────────────────────────
    console.print()
    console.rule("[green]Session Ready[/]")
    console.print(f"\n[bold]Session ID:[/]  {meta.session_id}")
    console.print(f"[bold]Worktree:[/]    {meta.worktree_path}")
    console.print(f"[bold]Agent Mode:[/]  {chosen_mode.value}\n")

    # Mode-appropriate next step
    if chosen_mode == AgentMode.COPILOT_CLI:
        copilot_cmd = build_copilot_cli_command(Path(meta.worktree_path), agent_mode=chosen_mode)
        console.print("[bold]Run Copilot CLI:[/]")
        console.print(copilot_cmd, markup=False, soft_wrap=True)
    elif chosen_mode == AgentMode.COPILOT_PLUGIN:
        console.print(
            f"[bold]Next step:[/] Open your IDE at the worktree path and use the Copilot chat panel:\n"
            f"  [dim]{meta.worktree_path}[/]\n"
        )
    else:  # none
        console.print("[bold]Next step:[/]")
        console.print(
            IDELauncher(Path(meta.worktree_path)).print_cd_command(), markup=False, soft_wrap=True
        )

    # ── Starter message ───────────────────────────────────────────────────
    console.rule("[dim]Starter Message[/]")
    console.print(_build_starter_message(info, plan, skill_paths), markup=False)
    console.rule()

    # Respect the configured preference; instructions-only mode never starts an IDE.
    if chosen_mode != AgentMode.NONE and load_global_config().auto_open_ide:
        launcher = IDELauncher(Path(meta.worktree_path))
        if launcher.launch_ide(ide_enum):
            console.print("[green]IDE launched.[/]")
        else:
            console.print("[yellow]No IDE launched. Open the worktree manually.[/]")


# ---------------------------------------------------------------------------
# ide – fast path
# ---------------------------------------------------------------------------


@app.command()
def ide(
    session: Annotated[
        str | None,
        typer.Argument(help="Session ID (default: most recent active session in this project)"),
    ] = None,
    ide_override: Annotated[
        str | None,
        typer.Option("--ide", help="IDE override: android | ios"),
    ] = None,
) -> None:
    """Fast path: launch IDE for an existing agent worktree."""
    from koteguard.config import resolve_ide
    from koteguard.launcher import IDELauncher

    meta = _active_session(session)
    try:
        ide_enum = resolve_ide(meta.project_root, ide_override)
    except ValueError as exc:
        err_console.print(f"[red]Invalid IDE choice:[/] {exc}")
        raise typer.Exit(1) from exc
    launcher = IDELauncher(Path(meta.worktree_path))
    if launcher.launch_ide(ide_enum):
        console.print(f"[green]IDE launched[/] for session [bold]{meta.session_id}[/]")
    else:
        err_console.print("[yellow]No IDE launched. Enter the worktree manually:[/]")
        console.print(launcher.print_cd_command(), markup=False, soft_wrap=True)
        raise typer.Exit(1)


# ---------------------------------------------------------------------------
# cli – fast path for terminal Copilot CLI
# ---------------------------------------------------------------------------


@app.command()
def cli(
    session: Annotated[
        str | None,
        typer.Argument(help="Session ID (default: most recent active session in this project)"),
    ] = None,
) -> None:
    """Fast path: open a terminal at the agent worktree with full Copilot CLI command."""
    from koteguard.launcher import IDELauncher, build_copilot_cli_command

    meta = _active_session(session)

    from koteguard.models import AgentMode as _AgentMode

    worktree_path = Path(meta.worktree_path)
    launcher = IDELauncher(worktree_path)
    mode = _AgentMode(meta.agent_mode) if meta.agent_mode else _AgentMode.COPILOT_CLI

    console.print(f"[bold]Session:[/]    {meta.session_id}")
    console.print(f"[bold]Worktree:[/]   {worktree_path}")
    console.print(f"[bold]Agent Mode:[/] {mode.value}\n")

    copilot_cmd = build_copilot_cli_command(worktree_path, agent_mode=mode)

    if copilot_cmd is not None:
        console.print("[bold]Run Copilot CLI:[/]")
        console.print(copilot_cmd, markup=False, soft_wrap=True)
        if not launcher.open_terminal():
            err_console.print("[yellow]Terminal could not be opened; run the command manually.[/]")
            raise typer.Exit(1)
    elif mode == _AgentMode.COPILOT_PLUGIN:
        console.print(
            "[bold]Next step:[/] Open your IDE at the worktree path and use the Copilot chat panel."
        )
    else:
        console.print("[bold]Next step:[/]")
        console.print(launcher.print_cd_command(), markup=False, soft_wrap=True)


# ---------------------------------------------------------------------------
# status
# ---------------------------------------------------------------------------


@app.command()
def status() -> None:
    """Show a Rich table of all agent worktrees."""
    from koteguard.worktree import list_sessions

    sessions = list_sessions()
    now = datetime.now(tz=UTC)

    table = Table(title="KoteGuard Sessions", show_header=True, header_style="bold cyan")
    table.add_column("Session ID", style="bold")
    table.add_column("Plan")
    table.add_column("Project")
    table.add_column("Status")
    table.add_column("Session Age")
    table.add_column("Agent Mode")
    table.add_column("Android CLI")
    table.add_column("Skills")
    table.add_column("Plan Size")
    table.add_column("Created At")

    status_style = {
        "active": "green",
        "completed": "dim",
        "discarded": "red",
        "pending_review": "yellow",
    }

    old_sessions_found = False

    for s in sessions:
        created = (
            s.created_at.strftime("%Y-%m-%d %H:%M")
            if isinstance(s.created_at, datetime)
            else str(s.created_at)
        )
        style = status_style.get(str(s.status), "")

        # Session age
        if isinstance(s.created_at, datetime):
            age_seconds = (
                now - s.created_at.replace(tzinfo=UTC)
                if s.created_at.tzinfo is None
                else (now - s.created_at)
            ).total_seconds()
            if age_seconds < 3600:
                age_str = f"{int(age_seconds / 60)}m ago"
            elif age_seconds < 86400:
                age_str = f"{age_seconds / 3600:.1f}h ago"
            else:
                age_str = f"{age_seconds / 86400:.1f}d ago"
                if str(s.status) == "active":
                    old_sessions_found = True
        else:
            age_str = "unknown"

        # Agent mode
        agent_mode_str = (
            str(s.agent_mode) if hasattr(s, "agent_mode") and s.agent_mode else "copilot-cli"
        )

        # Android CLI
        android_cli_str = "[green]✓[/]" if s.android_cli_available else "[red]✗[/]"

        # Skills count
        skills_count = len(s.skills_loaded) if s.skills_loaded else 0
        skills_str = str(skills_count) if skills_count > 0 else "—"

        # File size is observable; actual model context usage is not.
        plan_path = Path(s.worktree_path) / "PLAN.md"
        try:
            pressure_str = f"{plan_path.stat().st_size / 1024:.1f} KiB"
        except OSError:
            pressure_str = "n/a"

        plan_title_str = (s.plan_title[:35] + "…") if len(s.plan_title) > 35 else s.plan_title

        table.add_row(
            s.session_id,
            plan_title_str or "[dim]—[/]",
            s.project_slug,
            f"[{style}]{s.status}[/]" if style else str(s.status),
            age_str,
            agent_mode_str,
            android_cli_str,
            skills_str,
            pressure_str,
            created,
        )

    if not sessions:
        console.print("[dim]No sessions found.[/]")
        return

    console.print(table)

    if old_sessions_found:
        console.print("\n[yellow]Tip:[/] Sessions older than 24h may benefit from a fresh worktree")


# ---------------------------------------------------------------------------
# cleanup
# ---------------------------------------------------------------------------


@app.command()
def cleanup(
    session: Annotated[
        str | None,
        typer.Argument(help="Session ID to clean up"),
    ] = None,
    accept: Annotated[
        bool,
        typer.Option("--accept", help="Merge changes back and remove worktree"),
    ] = False,
    discard: Annotated[
        bool,
        typer.Option("--discard", help="Discard all changes and remove worktree"),
    ] = False,
    all_sessions: Annotated[
        bool,
        typer.Option("--all", help="Apply to all sessions"),
    ] = False,
    force: Annotated[
        bool,
        typer.Option("--force", help="Force acceptance even when validation has errors"),
    ] = False,
    compact: Annotated[
        bool,
        typer.Option("--compact", help="Prompt for session summary to append to WORKSPACE.md"),
    ] = False,
) -> None:
    """Cleanup agent worktrees: --accept or --discard."""

    from koteguard.worktree import WorktreeEngine, list_sessions, load_session

    if accept == discard or (all_sessions and session):
        err_console.print("[red]Specify exactly one of --accept or --discard, and one target.[/]")
        raise typer.Exit(1)

    engine = WorktreeEngine()
    if session:
        targets = [session]
    else:
        import git

        active = [s for s in list_sessions() if s.status == "active"]
        if not active:
            console.print("[dim]No active sessions to clean up.[/]")
            return
        try:
            with engine._get_repo() as repo:
                if repo.working_tree_dir is None:
                    raise ValueError("Bare repository has no working tree")
                root = Path(repo.working_tree_dir).resolve()
        except (git.GitError, OSError, ValueError) as exc:
            err_console.print(f"[red]Cannot identify project:[/] {exc}")
            raise typer.Exit(1) from exc
        targets = [s.session_id for s in active if s.project_root.resolve() == root]
        if not all_sessions:
            targets = targets[-1:]

    if not targets:
        console.print("[dim]No active sessions to clean up.[/]")
        return

    failed = False
    for sid in targets:
        try:
            meta = load_session(sid)
            if meta is None:
                raise ValueError("Session not found")
            if accept:
                from koteguard.validation import (
                    render_validation_report,
                    validate_changes_against_plan,
                    validate_plan_file,
                    warn_on_plan_drift,
                    write_validation_report,
                )

                changed_files = engine.changed_files(meta)
                worktree_path = Path(meta.worktree_path)
                plan_path = worktree_path / "PLAN.md"
                plan_result = validate_plan_file(plan_path)
                changes_result = validate_changes_against_plan(
                    worktree_path, plan_path, changed_files
                )
                warn_on_plan_drift(sid, plan_path, changes_result)
                report_content = render_validation_report(
                    session_id=sid,
                    plan_result=plan_result,
                    changes_result=changes_result,
                    skills_result=None,
                    worktree_path=worktree_path,
                    plan_path=plan_path,
                    created_at=meta.created_at,
                )
                write_validation_report(sid, report_content)
                for error in plan_result.errors + changes_result.errors:
                    err_console.print(f"[red]Validation error:[/] {error}")
                for warning in plan_result.warnings + changes_result.warnings:
                    console.print(f"[yellow]Validation warning:[/] {warning}")
                if (plan_result.errors or changes_result.errors) and not force:
                    raise ValueError("Validation errors; review the report or use --force.")
                if not engine.accept_worktree(sid, force=force):
                    raise ValueError("Session could not be accepted.")
                console.print(f"[green]Accepted[/] session {sid}")
            else:
                if not engine.discard_worktree(sid):
                    raise ValueError("Session could not be discarded.")
                console.print(f"[yellow]Discarded[/] session {sid}")
        except Exception as exc:
            failed = True
            err_console.print(f"[red]Failed[/] session {sid}: {exc}")

    if failed:
        raise typer.Exit(1)

    # --compact: accumulate session summary to project-local WORKSPACE.md
    if compact:
        import questionary as q

        # Resolve project root from the most recently processed session
        _compact_project_root: Path | None = None
        for sid in targets:
            _m = load_session(sid)
            if _m:
                _compact_project_root = Path(_m.project_root)
                break

        summary = q.text(
            "Session summary (what was accomplished, key decisions, lessons learned):"
        ).ask()
        if summary:
            _append_workspace_summary(summary, project_root=_compact_project_root)


def _append_workspace_summary(summary: str, project_root: Path | None = None) -> None:
    """Append a session summary section to the project-local .kote/WORKSPACE.md.

    Falls back to ~/.kote/WORKSPACE.md when no project root is known.
    Writing to the project-local file ensures future worktrees pick up the
    accumulated knowledge (it is copied into each worktree during kote prep).
    """
    from koteguard.config import atomic_write_text, checked_local_path

    workspace_path = checked_local_path(project_root or Path.home(), ".kote/WORKSPACE.md")

    date_str = datetime.now(tz=UTC).strftime("%Y-%m-%d %H:%M UTC")
    section = f"\n## Session Summary ({date_str})\n\n{summary}\n"

    if workspace_path.exists():
        existing = workspace_path.read_text(encoding="utf-8")
        atomic_write_text(workspace_path, existing + section)
    else:
        workspace_path.parent.mkdir(parents=True, exist_ok=True)
        atomic_write_text(workspace_path, f"# KoteGuard Knowledge Base\n{section}")
    console.print(f"[green]✓ Summary appended to[/] {workspace_path}")


# ---------------------------------------------------------------------------
# validate
# ---------------------------------------------------------------------------


@app.command()
def validate(
    plan_file: Annotated[
        Path | None,
        typer.Argument(help="Path to PLAN.md (default: ./PLAN.md)"),
    ] = None,
    workspace_file: Annotated[
        Path | None,
        typer.Option("--workspace", "-w", help="Path to WORKSPACE.md"),
    ] = None,
) -> None:
    """Parse and structurally check PLAN.md (and optionally WORKSPACE.md); warnings are advisory."""
    from koteguard.validation import validate_plan_file, validate_workspace_file

    plan_path = plan_file or Path.cwd() / "PLAN.md"

    result = validate_plan_file(plan_path)

    if result.errors:
        console.print(f"[bold red]PLAN.md validation FAILED:[/] {plan_path}")
        for err in result.errors:
            console.print(f"  [red]✗[/] {err}")
    else:
        console.print(f"[green]✓ PLAN.md is valid:[/] {plan_path}")

    for warn in result.warnings:
        console.print(f"  [yellow]⚠[/] {warn}")

    ws_result = None
    if workspace_file:
        ws_result = validate_workspace_file(workspace_file)
        if ws_result.errors:
            console.print(f"[bold red]WORKSPACE.md validation FAILED:[/] {workspace_file}")
            for err in ws_result.errors:
                console.print(f"  [red]✗[/] {err}")
        else:
            console.print(f"[green]✓ WORKSPACE.md is valid:[/] {workspace_file}")
        for warn in ws_result.warnings:
            console.print(f"  [yellow]⚠[/] {warn}")

    if not result or (ws_result is not None and not ws_result):
        raise typer.Exit(1) from None


# ---------------------------------------------------------------------------
# version
# ---------------------------------------------------------------------------


@app.command()
def version() -> None:
    """Print KoteGuard version."""
    console.print(f"KoteGuard v{__version__}")


# ---------------------------------------------------------------------------
# android – subcommand group
# ---------------------------------------------------------------------------


@android_app.command("skills")
def android_skills(
    project: Annotated[
        Path | None,
        typer.Option("--project", "-p", help="Project root (default: cwd)"),
    ] = None,
) -> None:
    """List available Android skills and suggest relevant ones for the current project.

    Cached skills from `kote android update` take priority over bundled skills.
    """
    from koteguard.config import ANDROID_SKILLS_CACHE_DIR
    from koteguard.project_scanner import ProjectScanner

    table = Table(title="Android Skills", show_header=True, header_style="bold cyan")
    table.add_column("Skill", style="bold")
    table.add_column("Description")
    table.add_column("Source")
    table.add_column("Suggested")

    # Detect project suggestions
    project_root = project or Path.cwd()
    suggested: list[str] = []
    try:
        from koteguard.config import resolve_android_cli_enabled as _resolve_cli

        _android_cli_enabled = _resolve_cli(project_root)
        scanner = ProjectScanner(project_root, android_cli_enabled=_android_cli_enabled)
        info = scanner.scan()
        suggested = info.detected_skills
    except Exception:
        pass

    def _extract_description(skill_file: Path) -> str:
        try:
            content = skill_file.read_text(encoding="utf-8")
            lines = content.splitlines()
            for i, line in enumerate(lines):
                if line.startswith("# ") and i + 2 < len(lines):
                    return (
                        lines[i + 2].strip() if lines[i + 1].strip() == "" else lines[i + 1].strip()
                    )
        except Exception:
            pass
        return "Android best practices skill"

    skill_entries = {
        name: (_extract_description(path), label)
        for name, (path, label) in _skill_catalog("android").items()
    }

    for skill_name, (description, source) in sorted(skill_entries.items()):
        is_suggested = "✓" if skill_name in suggested else ""
        suggested_style = "green" if is_suggested else ""
        source_style = "cyan" if source != "bundled" else "dim"
        table.add_row(
            skill_name,
            description,
            f"[{source_style}]{source}[/]",
            f"[{suggested_style}]{is_suggested}[/]" if is_suggested else "",
        )

    console.print(table)

    if ANDROID_SKILLS_CACHE_DIR.exists():
        count = len(list(ANDROID_SKILLS_CACHE_DIR.glob("*.skill.md")))
        console.print(
            f"\n[cyan]{count} skill(s) synced from github.com/android/skills[/] "
            f"(run [bold]kote android update[/] to refresh)"
        )
    else:
        console.print(
            "\n[dim]Tip: run [bold]kote android update[/] to sync the latest official "
            "Android skill guides from github.com/android/skills[/]"
        )

    if suggested:
        console.print(f"[dim]Suggested for your project: {', '.join(suggested)}[/]")
    else:
        console.print("[dim]Run `kote prep --android-first` to enable skills for a session.[/]")


@android_app.command("update")
def android_update(
    force: Annotated[
        bool,
        typer.Option("--force", help="Re-download even if skill is already up to date"),
    ] = False,
    token: Annotated[
        str | None,
        typer.Option(
            "--token",
            help="GitHub personal access token (avoids rate limits). Also read from $GITHUB_TOKEN.",
            envvar="GITHUB_TOKEN",
        ),
    ] = None,
) -> None:
    """Sync Android skill guides into ~/.kote/android-skills/.

    All guides must download successfully before any cache file is changed.
    """
    import os
    import re
    import tempfile
    import urllib.request
    from urllib.parse import urlparse

    from koteguard.android_skills import discover_skill_files, skill_name
    from koteguard.config import ANDROID_SKILLS_CACHE_DIR

    repo_url = "https://github.com/android/skills"

    console.print(
        f"[bold cyan]Syncing Android skills[/] from "
        f"[link={repo_url}]github.com/android/skills[/link] …\n"
    )

    # Do not mutate the existing cache until discovery and downloads have all succeeded.
    downloads: dict[str, str] = {}
    try:
        skill_refs = discover_skill_files(token=token)
        if not skill_refs:
            raise ValueError("No skills found in repo. Check your connection.")
        for leaf_name, download_url in sorted(skill_refs):
            name = skill_name(leaf_name)
            if not re.fullmatch(r"[a-z0-9][a-z0-9-]*", name):
                raise ValueError(f"Invalid skill name: {name!r}")
            if name.casefold() in {key.casefold() for key in downloads}:
                raise ValueError(f"Duplicate skill name: {name!r}")
            parsed = urlparse(download_url)
            if (
                parsed.scheme != "https"
                or parsed.hostname not in ("raw.githubusercontent.com", "raw.github.com")
                or parsed.username is not None
                or parsed.password is not None
            ):
                raise ValueError(f"Unexpected download origin for {name!r}")
            req = urllib.request.Request(
                download_url, headers={"User-Agent": "KoteGuard/kote-android-update"}
            )
            with urllib.request.urlopen(req, timeout=15) as resp:
                downloads[name] = resp.read().decode("utf-8")
    except Exception as exc:
        err_console.print(f"[red]Failed to fetch Android skills; cache unchanged:[/] {exc}")
        raise typer.Exit(1) from None

    added = updated = unchanged = 0
    try:
        ANDROID_SKILLS_CACHE_DIR.mkdir(parents=True, exist_ok=True)
        for name in downloads:
            dest = ANDROID_SKILLS_CACHE_DIR / f"{name}.skill.md"
            if dest.is_symlink() or (dest.exists() and not dest.is_file()):
                raise ValueError(f"Not a regular cache file: {dest}")
        for name, new_content in downloads.items():
            dest = ANDROID_SKILLS_CACHE_DIR / f"{name}.skill.md"
            existed = dest.exists()
            if existed and not force and dest.read_text(encoding="utf-8") == new_content:
                console.print(f"  [dim]—  {name}[/] (unchanged)")
                unchanged += 1
                continue
            # Replace complete files rather than truncating an existing guide if a write fails.
            temp_path: Path | None = None
            try:
                with tempfile.NamedTemporaryFile(
                    mode="w", encoding="utf-8", dir=dest.parent, delete=False
                ) as temp:
                    temp_path = Path(temp.name)
                    temp.write(new_content)
                os.replace(temp_path, dest)
            finally:
                if temp_path is not None:
                    temp_path.unlink(missing_ok=True)
            if existed:
                console.print(f"  [cyan]↑  {name}[/] (updated)")
                updated += 1
            else:
                console.print(f"  [green]✓  {name}[/] (new)")
                added += 1
    except (OSError, ValueError) as exc:
        err_console.print(
            f"[red]Could not complete Android skills cache update:[/] {exc}\n"
            f"{added} new, {updated} updated, {unchanged} unchanged before failure."
        )
        raise typer.Exit(1) from None

    console.print(
        f"\n[green]Done.[/] {added} new, {updated} updated, {unchanged} unchanged.\n"
        f"Skills cached at: [dim]{ANDROID_SKILLS_CACHE_DIR}[/]\n"
        f"Run [bold]kote android skills[/] to see the full list."
    )


@android_app.command("docs")
def android_docs() -> None:
    """Show Android documentation reference links and local worktree context."""
    from koteguard.config import check_worktree_context

    table = Table(title="Android Documentation", show_header=True, header_style="bold cyan")
    table.add_column("Resource", style="bold")
    table.add_column("URL")

    docs = [
        ("Android Developers", "https://developer.android.com"),
        ("Jetpack Compose", "https://developer.android.com/jetpack/compose"),
        ("Navigation 3", "https://developer.android.com/guide/navigation"),
        ("AGP Migration", "https://developer.android.com/build/migrate-to-declarative"),
        (
            "Edge-to-Edge",
            "https://developer.android.com/develop/ui/views/layout/edge-to-edge",
        ),
    ]

    for name, url in docs:
        table.add_row(name, url)

    console.print(table)
    console.print("[dim]Reference links; availability has not been checked.[/]")

    in_worktree = check_worktree_context()
    if in_worktree:
        console.print("\n[green]✓ Running inside a KoteGuard worktree[/]")
    else:
        console.print("\n[dim]Not inside a KoteGuard worktree[/]")


# ---------------------------------------------------------------------------
# init – interactive global config setup
# ---------------------------------------------------------------------------


@app.command()
def init() -> None:
    """Interactively configure KoteGuard global settings (~/.kote/config.toml)."""
    import questionary

    from koteguard.config import load_global_config, save_global_config
    from koteguard.models import AgentMode, IDEChoice

    _print_banner()
    cfg = load_global_config()

    console.print("[bold cyan]KoteGuard Init[/] – configure your global defaults\n")
    console.print("[dim]Press Enter to keep the current value shown in brackets.[/]\n")

    # Agent mode
    mode_answer = questionary.select(
        "Default agent mode?",
        choices=[
            questionary.Choice("Copilot CLI (terminal, deny-tool flags)", value="copilot-cli"),
            questionary.Choice("Copilot Plugin (IDE chat panel)", value="copilot-plugin"),
            questionary.Choice("None (inject instructions only)", value="none"),
        ],
        default=str(cfg.agent_mode),
    ).ask()
    if mode_answer:
        cfg.agent_mode = AgentMode(mode_answer)

    # Default IDE
    ide_answer = questionary.select(
        "Default IDE?",
        choices=[
            questionary.Choice("Auto-detect", value="auto"),
            questionary.Choice("Android Studio", value="android"),
            questionary.Choice("Xcode", value="ios"),
        ],
        default=str(cfg.default_ide),
    ).ask()
    if ide_answer:
        cfg.default_ide = IDEChoice(ide_answer)

    # Android CLI
    android_answer = questionary.confirm(
        "Enable Android CLI integration?", default=cfg.android_cli_enabled
    ).ask()
    if android_answer is not None:
        cfg.android_cli_enabled = android_answer
    auto_open_answer = questionary.confirm(
        "Automatically open IDE after prep?", default=cfg.auto_open_ide
    ).ask()
    if auto_open_answer is not None:
        cfg.auto_open_ide = auto_open_answer

    # Worktrees dir
    wt_dir_answer = questionary.text(
        "Worktrees directory?",
        default=str(cfg.worktrees_dir),
    ).ask()
    if wt_dir_answer and wt_dir_answer.strip():
        cfg.worktrees_dir = Path(wt_dir_answer.strip())

    save_global_config(cfg)
    console.print(f"\n[green]✓ Config saved[/] → {Path.home() / '.kote' / 'config.toml'}")
    console.print(f"  agent_mode      = [bold]{cfg.agent_mode}[/]")
    console.print(f"  default_ide     = [bold]{cfg.default_ide}[/]")
    console.print(f"  android_cli     = [bold]{cfg.android_cli_enabled}[/]")
    console.print(f"  auto_open_ide   = [bold]{cfg.auto_open_ide}[/]")
    console.print(f"  worktrees_dir   = [bold]{cfg.worktrees_dir}[/]")


# ---------------------------------------------------------------------------
# sessions prune – remove old session metadata
# ---------------------------------------------------------------------------


@sessions_app.command("prune")
def sessions_prune(
    days: Annotated[
        int,
        typer.Option("--days", help="Remove sessions older than N days (default: 30)"),
    ] = 30,
    dry_run: Annotated[
        bool,
        typer.Option("--dry-run", help="Preview what would be removed without deleting"),
    ] = False,
) -> None:
    """Remove completed/discarded session metadata older than N days."""
    import re
    import shutil as _shutil

    from koteguard.models import SessionMeta
    from koteguard.worktree import SESSIONS_DIR as sessions_dir

    if days < 0:
        err_console.print("[red]--days must be non-negative.[/]")
        raise typer.Exit(1)
    if not sessions_dir.exists() and not sessions_dir.is_symlink():
        console.print(f"[dim]No completed/discarded sessions older than {days} days.[/]")
        return
    if sessions_dir.is_symlink() or sessions_dir.is_junction() or not sessions_dir.is_dir():
        err_console.print(f"[red]Unsafe sessions directory; nothing removed:[/] {sessions_dir}")
        raise typer.Exit(1)

    now = datetime.now(tz=UTC)
    cutoff_seconds = days * 86400
    removed = failed = 0
    root = sessions_dir.resolve()
    try:
        entries = sorted(root.iterdir())
    except OSError as exc:
        err_console.print(f"[red]Cannot list sessions:[/] {exc}")
        raise typer.Exit(1) from None

    # Never construct a removal path from untrusted metadata. Validate each on-disk
    # entry and require the metadata ID to equal that entry's name.
    for session_dir in entries:
        try:
            if session_dir.is_symlink() or session_dir.is_junction():
                raise ValueError("linked session directory")
            if not session_dir.is_dir():
                continue
            if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]*", session_dir.name):
                raise ValueError("invalid session directory name")
            if session_dir.resolve().parent != root:
                raise ValueError("session directory is outside session root")
            meta_file = session_dir / "meta.json"
            if meta_file.is_symlink() or meta_file.is_junction():
                raise ValueError("linked session metadata")
            if not meta_file.exists():
                continue
            if not meta_file.is_file():
                raise ValueError("invalid session metadata file")
            s = SessionMeta.model_validate_json(meta_file.read_text(encoding="utf-8"))
            if s.session_id != session_dir.name:
                raise ValueError("session ID does not match directory name")
            if str(s.status) not in ("completed", "discarded"):
                continue
            timestamp = s.completed_at or s.created_at
            if timestamp.tzinfo is None:
                timestamp = timestamp.replace(tzinfo=UTC)
            if (now - timestamp).total_seconds() <= cutoff_seconds:
                continue
            if dry_run:
                console.print(
                    f"  [dim]would remove[/] {s.session_id} "
                    f"({s.plan_title[:40] or s.project_slug}, {s.status})"
                )
            else:
                _shutil.rmtree(session_dir)
                if session_dir.exists() or session_dir.is_symlink():
                    raise OSError("session directory was not removed")
                console.print(f"  [yellow]removed[/] {s.session_id}")
            removed += 1
        except (OSError, ValueError) as exc:
            failed += 1
            err_console.print(f"  [red]Failed to prune {session_dir.name}:[/] {exc}")

    if not removed and not failed:
        console.print(f"[dim]No completed/discarded sessions older than {days} days.[/]")
        return
    action = "Would remove" if dry_run else "Removed"
    console.print(f"\n{action} {removed} session(s); {failed} failed.")
    if failed:
        raise typer.Exit(1)


# ---------------------------------------------------------------------------
# ios skills
# ---------------------------------------------------------------------------


@ios_app.command("skills")
def ios_skills(
    project: Annotated[
        Path | None,
        typer.Option("--project", "-p", help="Project root (default: cwd)"),
    ] = None,
) -> None:
    """List available iOS skill guides and suggest relevant ones for the current project."""
    from koteguard.templates import _templates_dir

    table = Table(title="iOS Skills", show_header=True, header_style="bold cyan")
    table.add_column("Skill", style="bold")
    table.add_column("Description")
    table.add_column("Suggested")

    # Detect project suggestions
    project_root = project or Path.cwd()
    suggested: list[str] = []
    try:
        from koteguard.config import resolve_android_cli_enabled as _resolve_cli
        from koteguard.project_scanner import ProjectScanner

        _android_cli_enabled = _resolve_cli(project_root)
        scanner = ProjectScanner(project_root, android_cli_enabled=_android_cli_enabled)
        info = scanner.scan()
        suggested = info.ios_detected_skills
    except Exception:
        pass

    # Read from templates/ios-skills/
    skills_dir = _templates_dir() / "ios-skills"
    skill_entries: list[tuple[str, str]] = []
    if skills_dir.exists():
        for skill_file in sorted(skills_dir.glob("*.skill.md")):
            skill_name = skill_file.stem.replace(".skill", "")
            description = ""
            try:
                content = skill_file.read_text(encoding="utf-8")
                lines = content.splitlines()
                for i, line in enumerate(lines):
                    if line.startswith("# ") and i + 2 < len(lines):
                        description = (
                            lines[i + 2].strip()
                            if lines[i + 1].strip() == ""
                            else lines[i + 1].strip()
                        )
                        break
            except Exception:
                pass
            skill_entries.append((skill_name, description or "iOS best practices skill"))
    else:
        skill_entries = [
            ("swiftui-patterns", "SwiftUI state management and scene lifecycle"),
            ("swift-concurrency", "async/await, actors, structured concurrency"),
            ("xctest", "XCTest, async testing, snapshot testing"),
        ]

    for skill_name, description in skill_entries:
        is_suggested = "✓" if skill_name in suggested else ""
        suggested_style = "green" if is_suggested else ""
        table.add_row(
            skill_name,
            description,
            f"[{suggested_style}]{is_suggested}[/]" if is_suggested else "",
        )

    console.print(table)

    if suggested:
        console.print(f"\n[dim]Suggested for your project: {', '.join(suggested)}[/]")
    else:
        console.print("\n[dim]Run `kote prep` in your iOS project directory to enable skills.[/]")


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------


def main() -> None:
    """Entry point wrapper for pip-installed console script."""
    # Legacy Windows consoles and redirected streams can use a narrow encoding.
    # Rich's Unicode labels must not crash the CLI when a glyph is unavailable.
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")
    app()


if __name__ == "__main__":
    main()
