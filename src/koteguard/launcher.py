"""Phase 4 – IDE and CLI launcher."""

from __future__ import annotations

import os
import platform
import shlex
import shutil
import subprocess
from pathlib import Path

from koteguard.models import AgentMode, IDEChoice

# ---------------------------------------------------------------------------
# IDE detection helpers
# ---------------------------------------------------------------------------

_ANDROID_STUDIO_BINARY_NAMES = [
    "studio",
    "studio.sh",
    "studio64.exe",
    "android-studio",
]

_ANDROID_STUDIO_PATHS = [
    "/opt/android-studio/bin/studio.sh",
    "/usr/local/android-studio/bin/studio.sh",
    str(Path.home() / "android-studio" / "bin" / "studio.sh"),
    str(Path.home() / "Applications" / "Android Studio.app" / "Contents" / "MacOS" / "studio"),
    "/Applications/Android Studio.app/Contents/MacOS/studio",
    str(
        Path.home()
        / "Applications"
        / "Android Studio Preview.app"
        / "Contents"
        / "MacOS"
        / "studio"
    ),
    "/Applications/Android Studio Preview.app/Contents/MacOS/studio",
]

_XCODE_BINARY_NAMES = ["xed"]
_XCODE_PATHS = ["/Applications/Xcode.app/Contents/MacOS/Xcode"]

# Deny-list for Copilot CLI security
_DENY_TOOLS = [
    "shell(git push)",
    "shell(git remote add)",
    "shell(git remote set-url)",
    "shell(git clone)",
]


def detect_android_studio() -> str | None:
    """Return path to Android Studio binary, or None if not found."""
    for name in _ANDROID_STUDIO_BINARY_NAMES:
        if path := shutil.which(name):
            return path
    for path_str in _ANDROID_STUDIO_PATHS:
        if Path(path_str).is_file():
            return path_str
    if platform.system() == "Darwin":
        try:
            result = subprocess.run(
                ["osascript", "-e", 'return POSIX path of (path to application "Android Studio")'],
                capture_output=True,
                text=True,
                timeout=3,
            )
            candidate = result.stdout.strip().rstrip("/") + "/Contents/MacOS/studio"
            if Path(candidate).is_file():
                return candidate
        except Exception:
            pass
    return None


def detect_xcode() -> str | None:
    """Return path to Xcode binary (xed), or None if not found."""
    for name in _XCODE_BINARY_NAMES:
        if path := shutil.which(name):
            return path
    for path_str in _XCODE_PATHS:
        if Path(path_str).is_file():
            return path_str
    return None


def pick_ide(ide_choice: IDEChoice, worktree_path: Path) -> str | None:
    """
    Determine the IDE binary to launch based on user preference and detection.
    """
    choice = ide_choice if isinstance(ide_choice, str) else ide_choice.value

    if choice == "android":
        return detect_android_studio()
    if choice == "ios":
        return detect_xcode()

    android_binary = detect_android_studio()
    xcode_binary = detect_xcode()

    has_gradle = any(worktree_path.rglob("build.gradle*"))
    has_xcode = (
        any(p for p in worktree_path.iterdir() if p.suffix in (".xcodeproj", ".xcworkspace"))
        if worktree_path.exists()
        else False
    )

    if has_gradle and android_binary:
        return android_binary
    if has_xcode and xcode_binary:
        return xcode_binary
    return android_binary or xcode_binary


def _powershell_literal(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def build_cd_command(worktree_path: Path) -> str:
    """Return a shell-specific directory command without interpolating raw paths."""
    if platform.system() == "Windows":
        return (
            f"Set-Location -LiteralPath {_powershell_literal(str(worktree_path))} -ErrorAction Stop"
        )
    return f"cd -- {shlex.quote(str(worktree_path))}"


def build_copilot_cli_command(
    worktree_path: Path,
    agent_mode: AgentMode = AgentMode.COPILOT_CLI,
) -> str | None:
    """Build a copy-paste command for PowerShell on Windows or POSIX shells.

    The CLI still prompts for its own permissions. Deny flags are not a sandbox.
    """
    if agent_mode != AgentMode.COPILOT_CLI:
        return None

    deny_flags = " ".join(f"--deny-tool='{tool}'" for tool in _DENY_TOOLS)
    instructions_dir = ".github/instructions"
    cd = build_cd_command(worktree_path)
    if platform.system() == "Windows":
        return (
            f"try {{ {cd}; "
            f"$env:COPILOT_CUSTOM_INSTRUCTIONS_DIRS = '{instructions_dir}'; "
            f"copilot {deny_flags} }} catch {{ Write-Error $_ }}"
        )
    return f'{cd} && COPILOT_CUSTOM_INSTRUCTIONS_DIRS="{instructions_dir}" copilot {deny_flags}'


class IDELauncher:
    """Launches an IDE or terminal at the worktree path."""

    def __init__(self, worktree_path: Path) -> None:
        self.worktree_path = worktree_path

    def launch_ide(self, ide_choice: IDEChoice = IDEChoice.AUTO) -> bool:
        """Launch the IDE and open the worktree. Return false on launch errors."""
        if not self.worktree_path.is_dir():
            return False
        binary = pick_ide(ide_choice, self.worktree_path)
        if not binary:
            return False

        args = [binary, str(self.worktree_path)]
        try:
            subprocess.Popen(
                args,
                start_new_session=True,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                cwd=self.worktree_path,
            )
        except OSError:
            return False
        return True

    def open_terminal(self) -> bool:
        """Open a supported terminal in the worktree without a shell-built path."""
        if not self.worktree_path.is_dir():
            return False
        system = platform.system()
        env = os.environ.copy()
        env["COPILOT_CUSTOM_INSTRUCTIONS_DIRS"] = ".github/instructions"
        try:
            if system == "Darwin":
                subprocess.Popen(
                    ["open", "-a", "Terminal", str(self.worktree_path)],
                    start_new_session=True,
                    env=env,
                )
                return True
            if system == "Linux":
                for term, options in (
                    ("gnome-terminal", ["--working-directory", str(self.worktree_path)]),
                    ("konsole", ["--workdir", str(self.worktree_path)]),
                    ("xfce4-terminal", ["--working-directory", str(self.worktree_path)]),
                    ("xterm", []),
                ):
                    if binary := shutil.which(term):
                        subprocess.Popen(
                            [binary, *options],
                            start_new_session=True,
                            env=env,
                            cwd=self.worktree_path,
                        )
                        return True
                return False
            if system == "Windows":
                binary = shutil.which("pwsh") or shutil.which("powershell")
                if not binary:
                    return False
                subprocess.Popen(
                    [binary, "-NoLogo", "-NoExit"],
                    creationflags=getattr(subprocess, "CREATE_NEW_CONSOLE", 0),
                    env=env,
                    cwd=self.worktree_path,
                )
                return True
        except OSError:
            return False
        return False

    def print_cd_command(self) -> str:
        """Return a shell-specific command to enter the worktree."""
        return build_cd_command(self.worktree_path)
