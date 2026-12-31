"""Offline, wheel-installed KoteGuard CLI smoke through real Git worktrees.

Run with a clean interpreter containing the built wheel, from outside the
source checkout: python /path/to/checkout/tests/e2e_installed.py
Only interactive input and GUI launching are substituted; the local fixture
agent makes actual commits. No mobile SDK, account or model API is required.
"""

from __future__ import annotations

import argparse
import importlib.metadata
import json
import os
import subprocess
import sys
import sysconfig
import tempfile
from pathlib import Path

# The actual CLI is called in a fresh child process in the fixture repository.
# Supplying answers at the questionary boundary avoids TTY dependencies.
WIZARD = """
import builtins
import json
import os
from unittest.mock import patch

from koteguard.cli import main
from koteguard.launcher import IDELauncher

answers = json.loads(os.environ["KOTE_E2E_ANSWERS"])
class Answer:
    def __init__(self, value):
        self.value = value
    def ask(self):
        return self.value

def checkbox(message, *, choices, **kwargs):
    selected = answers["skills"]
    assert all(skill in choices for skill in selected), (selected, choices)
    return Answer(selected)

with (
    patch("questionary.text", side_effect=lambda *a, **k: Answer(answers["text"].pop(0))),
    patch("questionary.checkbox", side_effect=checkbox),
    patch("questionary.select", side_effect=lambda *a, **k: Answer(answers["select"].pop(0))),
    patch("questionary.confirm", side_effect=lambda *a, **k: Answer(answers["confirm"].pop(0))),
    patch.object(builtins, "input", return_value=answers["gate"]),
    patch.object(IDELauncher, "launch_ide", return_value=False) as launch,
):
    try:
        main()
    finally:
        if answers.get("no_launch"):
            launch.assert_not_called()
        assert not answers["text"], "Unexpected change in planning prompts"
"""


def check(condition: bool, message: str) -> None:
    if not condition:
        raise AssertionError(message)


def write(root: Path, relative: str, content: str) -> Path:
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    return path


def invoke(args: list[str], cwd: Path, env: dict[str, str], *, expected: int = 0) -> str:
    completed = subprocess.run(
        args,
        cwd=cwd,
        env=env,
        text=True,
        encoding="utf-8",
        errors="replace",
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        timeout=90,
        check=False,
    )
    check(
        completed.returncode == expected,
        f"{args!r}: wanted exit {expected}, got {completed.returncode}\n{completed.stdout}",
    )
    return completed.stdout


class Harness:
    def __init__(self, root: Path) -> None:
        self.root = root
        self.home = root / "isolated home"
        self.home.mkdir()
        # Prevent inherited Git directories/identity, Python injection, model
        # credentials, or platform-specific user config from seeping in.
        self.env = {
            k: v
            for k, v in os.environ.items()
            if not k.startswith(
                (
                    "GIT_",
                    "PYTHON",
                    "KOTE_",
                    "COPILOT_",
                    "OPENAI_",
                    "ANTHROPIC_",
                    "GEMINI_",
                    "GOOGLE_API_",
                    "GITHUB_",
                    "GH_",
                )
            )
        }
        self.env.update(
            HOME=str(self.home),
            USERPROFILE=str(self.home),
            XDG_CONFIG_HOME=str(self.home / ".config"),
            XDG_CACHE_HOME=str(self.home / ".cache"),
            APPDATA=str(self.home / "AppData" / "Roaming"),
            LOCALAPPDATA=str(self.home / "AppData" / "Local"),
            GIT_CONFIG_NOSYSTEM="1",
            GIT_CONFIG_GLOBAL=str(self.home / ".gitconfig"),
            PYTHONUTF8="1",
            PYTHONIOENCODING="utf-8",
            PYTHONNOUSERSITE="1",
            GIT_TERMINAL_PROMPT="0",
            NO_COLOR="1",
            COLUMNS="200",
        )
        self.kote = Path(sysconfig.get_path("scripts")) / (
            "kote.exe" if os.name == "nt" else "kote"
        )
        check(self.kote.is_file(), f"Installed console script not found: {self.kote}")

    def git(self, repo: Path, *args: str, expected: int = 0) -> str:
        return invoke(["git", *args], repo, self.env, expected=expected)

    def cli(self, repo: Path, *args: str, expected: int = 0) -> str:
        return invoke([str(self.kote), *args], repo, self.env, expected=expected)

    def wizard(
        self, repo: Path, *flags: str, gate: str = "YES", skills=(), agent_mode: str = "none"
    ) -> str:
        answers = {
            "text": [
                "Update screen",
                "Improve screen",
                "Update screen",
                "Screen updated",
                "1 minute",
                "",
            ],
            "skills": list(skills),
            "select": [],
            "confirm": [],
            "gate": gate,
            "no_launch": agent_mode == "none",
        }
        env = self.env | {"KOTE_E2E_ANSWERS": json.dumps(answers)}
        return invoke(
            [sys.executable, "-c", WIZARD, "prep", "--agent-mode", agent_mode, *flags],
            repo,
            env,
        )

    def init_repo(self, platform: str) -> tuple[Path, Path]:
        repo = self.root / f"{platform} test project"
        repo.mkdir()
        self.git(repo, "init", "-b", "main")
        self.git(repo, "config", "user.name", "KoteGuard CI")
        self.git(repo, "config", "user.email", "ci@example.invalid")
        self.git(repo, "config", "core.autocrlf", "false")
        write(repo, ".gitignore", ".env\nlocal notes.txt\n")
        write(repo, "README.md", "Offline fixture\n")
        # These pre-existing tracked instructions must not be overwritten.
        write(repo, "AGENTS.md", "# Project instructions\nKeep this tracked file.\n")
        if platform == "android":
            write(repo, "settings.gradle.kts", 'rootProject.name = "Fixture"\n')
            write(
                repo,
                "build.gradle.kts",
                """
plugins { id("com.android.application") version "8.0.0" }
android { namespace = "org.example.fixture"; compileSdk = 35 }
dependencies { implementation("androidx.navigation:navigation-compose:2.8.0") }
""",
            )
            source = write(repo, "app/src/main/java/Screen.kt", 'val screen = "before"\n')
        else:
            write(repo, "Fixture.xcodeproj/project.pbxproj", "IPHONEOS_DEPLOYMENT_TARGET = 17.0;\n")
            source = write(
                repo,
                "Sources/Screen.swift",
                'import SwiftUI\nstruct Screen: View { var body: some View { Text("before") } }\n',
            )
        self.git(repo, "add", ".")
        self.git(repo, "commit", "-m", "Create fixture")
        write(repo, ".env", "FAKE_SECRET=local-only-sentinel\n")
        write(repo, "local notes.txt", "Ignored local notes must survive.\n")
        write(repo, "untracked notes.txt", "Untracked user notes must survive.\n")
        return repo, source

    def snapshot(self, repo: Path) -> tuple:
        return (
            self.git(repo, "rev-parse", "HEAD"),
            self.git(repo, "status", "--porcelain=v1", "--untracked-files=all"),
            self.git(repo, "worktree", "list", "--porcelain"),
            self.git(repo, "branch", "--format=%(refname)"),
            (repo / ".git/info/exclude").read_bytes(),
            tuple(
                (p.relative_to(repo).as_posix(), p.read_bytes())
                for p in sorted(repo.rglob("*"))
                if p.is_file() and ".git" not in p.relative_to(repo).parts
            ),
        )

    def sessions(self) -> dict[str, dict]:
        return {
            p.parent.name: json.loads(p.read_text(encoding="utf-8"))
            for p in (self.home / ".kote/sessions").glob("*/meta.json")
        }

    def new_session(self, repo: Path, *flags: str, skills=()) -> tuple[str, dict]:
        before = set(self.sessions())
        self.wizard(repo, *flags, skills=skills)
        sessions = self.sessions()
        fresh = set(sessions) - before
        check(len(fresh) == 1, f"Expected one new session; found {fresh}")
        sid = fresh.pop()
        meta = sessions[sid]
        check(meta["session_id"] == sid and meta["status"] == "active", "Session metadata mismatch")
        check(meta["agent_mode"] == "none", "Wrong session agent mode")
        check(Path(meta["project_root"]).resolve() == repo.resolve(), "Wrong project root")
        check(meta["base_branch"] == "main", "Wrong base branch")
        check(
            meta["base_commit"] == self.git(repo, "rev-parse", "HEAD").strip(), "Wrong base commit"
        )
        wt = Path(meta["worktree_path"])
        check(wt.resolve().is_relative_to(self.home.resolve()), "Worktree escaped fake home")
        check(wt.is_dir() and wt != repo, "Missing isolated worktree")
        check(
            self.git(wt, "branch", "--show-current").strip() == meta["branch_name"], "Wrong branch"
        )
        check(
            "PLAN.md" in meta["generated_files"] and "TASK.md" in meta["generated_files"],
            "Missing generated files metadata",
        )
        check(
            "AGENTS.md" not in meta["generated_files"],
            "Tracked user instructions claimed as generated",
        )
        check(
            (wt / "AGENTS.md").read_bytes() == (repo / "AGENTS.md").read_bytes(),
            "Tracked instructions overwritten",
        )
        check(
            (wt / ".env").exists()
            and "local-only-sentinel" not in (wt / ".env").read_text(encoding="utf-8"),
            "Local credential leaked into worktree",
        )
        check(not (wt / "untracked notes.txt").exists(), "Untracked local file carried to worktree")
        check(not (wt / "local notes.txt").exists(), "Ignored local file carried to worktree")
        self.cli(wt, "validate", str(wt / "PLAN.md"), "--workspace", str(wt / "WORKSPACE.md"))
        self.cli(repo, "cli", sid)
        return sid, meta

    def skill(self, meta: dict, platform: str, name: str, template_root: Path) -> str:
        relative = f".kote/session-skills/{meta['session_id']}/{platform}/{name}.skill.md"
        check(
            name in meta["skills_loaded"],
            f"Missing {name} in session metadata: {meta['skills_loaded']}",
        )
        check(
            relative in meta["generated_files"], f"Skill missing from generated_files: {relative}"
        )
        actual = Path(meta["worktree_path"]) / relative
        expected = template_root / f"{platform}-skills" / f"{name}.skill.md"
        check(actual.is_file(), f"Skill guide not materialized: {actual}")
        check(
            actual.read_text(encoding="utf-8") == expected.read_text(encoding="utf-8"),
            "Injected skill content differs from installed template",
        )
        return relative

    def mock_agent(self, base: Path, source: Path, meta: dict) -> str:
        wt = Path(meta["worktree_path"])
        relative = source.relative_to(base).as_posix()
        path = wt / relative
        content = path.read_text(encoding="utf-8")
        check('"before"' in content, "Fixture content unexpected")
        path.write_text(content.replace('"before"', '"after"'), encoding="utf-8")
        plan = wt / "PLAN.md"
        content = plan.read_text(encoding="utf-8")
        check("done: false" in content, "Plan has no incomplete task")
        plan.write_text(content.replace("done: false", "done: true"), encoding="utf-8")
        self.git(wt, "add", "--", relative)
        self.git(wt, "commit", "-m", "Mock local agent updates screen")
        return self.git(wt, "rev-parse", "HEAD").strip()

    def verify_original_data(self, repo: Path) -> None:
        for relative, expected in {
            ".env": "FAKE_SECRET=local-only-sentinel\n",
            "local notes.txt": "Ignored local notes must survive.\n",
            "untracked notes.txt": "Untracked user notes must survive.\n",
            "AGENTS.md": "# Project instructions\nKeep this tracked file.\n",
        }.items():
            check(
                (repo / relative).read_text(encoding="utf-8") == expected,
                f"Local data lost: {relative}",
            )

    def run(self, templates: Path) -> None:
        android, source = self.init_repo("android")
        before = self.snapshot(android)
        for args, gate in [(("--dry-run",), "YES"), ((), "NO")]:
            self.wizard(android, *args, gate=gate)
            check(self.snapshot(android) == before, f"{args or 'abort'} changed original project")
            check(not (self.home / ".kote").exists(), f"{args or 'abort'} created global state")
        print("PASS: dry-run and declined plan do not modify project or configuration", flush=True)

        check(
            "navigation3" in self.cli(android, "android", "skills"),
            "Android skills listing incomplete",
        )
        self.cli(android, "android", "docs")
        sid, meta = self.new_session(android, "--android-first", skills=("navigation3",))
        skill_path = self.skill(meta, "android", "navigation3", templates)
        check(sid in self.cli(android, "status"), "Session absent from status")
        tip = self.mock_agent(android, source, meta)
        wt = Path(meta["worktree_path"])
        check('"before"' in source.read_text(encoding="utf-8"), "Agent changed base prematurely")
        # An unknown local-only file must prevent acceptance, including --force.
        stray = write(wt, "agent local notes.txt", "Uncommitted agent work\n")
        head = self.git(android, "rev-parse", "HEAD").strip()
        self.cli(android, "cleanup", sid, "--accept", "--force", expected=1)
        check(
            stray.read_text(encoding="utf-8") == "Uncommitted agent work\n",
            "Acceptance deleted local work",
        )
        check(
            self.git(android, "rev-parse", "HEAD").strip() == head, "Failed acceptance changed base"
        )
        check(self.sessions()[sid]["status"] == "active", "Failed acceptance closed session")
        stray.unlink()
        self.cli(android, "cleanup", sid, "--accept")
        check('"after"' in source.read_text(encoding="utf-8"), "Agent change not merged")
        self.git(android, "merge-base", "--is-ancestor", tip, "HEAD")
        check(not wt.exists(), "Accepted worktree still exists")
        check(
            meta["branch_name"] not in self.git(android, "branch", "--format=%(refname:short)"),
            "Accepted branch not removed",
        )
        check(self.sessions()[sid]["status"] == "completed", "Acceptance status not persisted")
        history = list((android / ".kote/history").glob(f"*-{sid}"))
        check(len(history) == 1, "Acceptance archive absent")
        check((history[0] / "generated" / skill_path).is_file(), "Skill guide not archived")
        check(
            "done: true" in (history[0] / "PLAN.md").read_text(encoding="utf-8"),
            "Completed plan not archived",
        )
        check(
            (history[0] / "changes.diff").is_file()
            and (history[0] / "validation-report.md").is_file(),
            "Acceptance audit artifacts absent",
        )
        check(
            self.git(android, "status", "--porcelain", "--untracked-files=no") == "",
            "Acceptance left tracked changes",
        )
        self.verify_original_data(android)
        print("PASS: Android skill injection, real commit, guarded acceptance, archive", flush=True)

        ios, source = self.init_repo("ios")
        check("swiftui-patterns" in self.cli(ios, "ios", "skills"), "iOS skills listing incomplete")
        sid, meta = self.new_session(ios)
        self.skill(meta, "ios", "swiftui-patterns", templates)
        head = self.git(ios, "rev-parse", "HEAD").strip()
        self.mock_agent(ios, source, meta)
        self.cli(ios, "cleanup", sid, "--discard")
        check(self.git(ios, "rev-parse", "HEAD").strip() == head, "Discard modified base HEAD")
        check('"before"' in source.read_text(encoding="utf-8"), "Discard modified base source")
        check(not Path(meta["worktree_path"]).exists(), "Discarded worktree still exists")
        check(
            meta["branch_name"] not in self.git(ios, "branch", "--format=%(refname:short)"),
            "Discarded branch not removed",
        )
        check(self.sessions()[sid]["status"] == "discarded", "Discard status not persisted")
        self.verify_original_data(ios)
        self.cli(ios, "sessions", "prune", "--dry-run")
        print("PASS: iOS skill detection, real commit, discard without local data loss", flush=True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--expected-version", help="Version expected by the wheel-building job")
    args = parser.parse_args()
    import koteguard
    from koteguard.templates import _templates_dir

    distribution = importlib.metadata.distribution("koteguard")
    package = Path(koteguard.__file__).resolve().parent
    checkout = Path(__file__).resolve().parent.parent
    check(not Path.cwd().resolve().is_relative_to(checkout), "Run e2e from outside the checkout")
    check(not package.is_relative_to(checkout), f"Source checkout imported: {package}")
    check(
        package.is_relative_to(Path(sys.prefix).resolve()),
        f"Package not installed in test interpreter: {package}",
    )
    direct_url = distribution.read_text("direct_url.json")
    check(
        not direct_url or not json.loads(direct_url).get("dir_info", {}).get("editable"),
        "Editable package installed",
    )
    check(distribution.version == koteguard.__version__, "Package and metadata versions differ")
    if args.expected_version:
        check(distribution.version == args.expected_version, "Wrong release version")
    templates = _templates_dir().resolve()
    check(templates.is_relative_to(package), "Templates were loaded from outside the wheel")
    for relative in (
        "AGENTS.md",
        "android-skills/LICENSE.txt",
        "android-skills/navigation3.skill.md",
        "ios-skills/swiftui-patterns.skill.md",
        "ios-skills/swift-concurrency.skill.md",
        "ios-skills/xctest.skill.md",
    ):
        check((templates / relative).is_file(), f"Wheel omitted {relative}")
    for platform in ("android", "ios"):
        source = checkout / "templates" / f"{platform}-skills"
        installed = templates / f"{platform}-skills"
        expected = {p.name: p.read_text(encoding="utf-8") for p in source.iterdir() if p.is_file()}
        actual = {p.name: p.read_text(encoding="utf-8") for p in installed.iterdir() if p.is_file()}
        check(expected == actual, f"Installed {platform} guide catalog does not match source")
    with tempfile.TemporaryDirectory(prefix="kote installed e2e ") as sandbox:
        harness = Harness(Path(sandbox).resolve())
        check(distribution.version in harness.cli(harness.root, "version"), "CLI version mismatch")
        harness.cli(harness.root, "--help")
        harness.cli(harness.root, "status")
        print(f"PASS: installed wheel {distribution.version}, entry point, templates", flush=True)
        harness.run(templates)


if __name__ == "__main__":
    main()
