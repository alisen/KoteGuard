"""One opt-in live Copilot CLI smoke in a synthetic KoteGuard worktree.

Only execute on a fresh protected runner with the owner-approved Copilot token.
No model output or auth material is uploaded. The credit cap is soft; billing
controls must be verified separately. A quota stop or unexpected edit fails.
"""

from __future__ import annotations

import argparse
import os
import shlex
import shutil
import signal
import subprocess
import tempfile
from pathlib import Path

from e2e_installed import Harness, check

CLI_VERSION = "1.0.129"
CREDIT_LIMIT = 30


def files(root: Path, excluded: Path) -> dict[str, bytes]:
    return {
        p.relative_to(root).as_posix(): p.read_bytes()
        for p in root.rglob("*")
        if p.is_file() and p != excluded and p.name != ".git"
    }


def run(h: Harness, token: str | None, *, fixture_only: bool) -> None:
    repo, source = h.init_repo("android")
    original = source.read_bytes()
    expected = original.replace(b'"before"', b'"after"')
    before_ids = set(h.sessions())
    printed = h.wizard(repo, agent_mode="copilot-cli")
    fresh = set(h.sessions()) - before_ids
    check(len(fresh) == 1, "Expected one live-agent fixture session")
    sid = fresh.pop()
    meta = h.sessions()[sid]
    check(meta["agent_mode"] == "copilot-cli", "Session did not use Copilot mode")
    wt = Path(meta["worktree_path"])
    relative = source.relative_to(repo)
    target = wt / relative
    # Parse the actual launcher command; reuse its deny flags without executing a shell.
    from koteguard.launcher import build_copilot_cli_command
    from koteguard.models import AgentMode

    launcher = build_copilot_cli_command(wt, AgentMode.COPILOT_CLI)
    check(launcher is not None, "Missing launcher command")
    from koteguard.launcher import _DENY_TOOLS

    check(
        all(f"--deny-tool='{tool}'" in launcher for tool in _DENY_TOOLS),
        "Missing launcher deny flag",
    )
    check("Run Copilot CLI:" in printed, "Prep did not provide the Copilot next step")
    h.cli(wt, "validate", str(wt / "PLAN.md"), "--workspace", str(wt / "WORKSPACE.md"))
    # Detect changes outside the one allowed target; compare all local guidance.
    untouched = files(wt, target)
    base_snapshot = h.snapshot(repo)
    if fixture_only:
        print("PASS: live-agent fixture preparation and generated deny flags only; no model call")
        h.cli(repo, "cleanup", sid, "--discard")
        return
    # Only the real Linux run needs to parse the POSIX shell command. The offline
    # fixture also verifies PowerShell launcher guidance on Windows.
    args = shlex.split(launcher)
    index = args.index("copilot")
    deny_flags = args[index + 1 :]
    check(deny_flags == [f"--deny-tool={tool}" for tool in _DENY_TOOLS], "Unexpected CLI command")
    cli = shutil.which("copilot")
    check(bool(cli) and bool(token), "Pinned Copilot CLI or approved token missing")
    # The agent receives no Actions, service, Git or model credentials other than
    # the specifically scoped token. No source-checkout secrets are present.
    env = {
        name: h.env[name]
        for name in (
            "PATH",
            "LANG",
            "LC_ALL",
            "TMPDIR",
            "HOME",
            "USERPROFILE",
            "XDG_CONFIG_HOME",
            "XDG_CACHE_HOME",
            "GIT_CONFIG_NOSYSTEM",
            "GIT_CONFIG_GLOBAL",
            "GIT_TERMINAL_PROMPT",
            "NO_COLOR",
        )
        if name in h.env
    }
    env.update(
        COPILOT_HOME=str(h.home / ".copilot"),
        COPILOT_GITHUB_TOKEN=token or "",
        COPILOT_CUSTOM_INSTRUCTIONS_DIRS=".github/instructions",
        CI="true",
    )
    # Version call does not need the token or request a model.
    version_env = dict(env)
    version_env.pop("COPILOT_GITHUB_TOKEN")
    version = subprocess.run(
        [cli, "--version", "--no-auto-update"],
        cwd=wt,
        env=version_env,
        capture_output=True,
        text=True,
        timeout=15,
        check=True,
    )
    check(CLI_VERSION in version.stdout, "Unexpected Copilot CLI version")
    prompt = (
        f'Read the current PLAN.md. Change exactly the Kotlin string literal "before" to "after" in {relative.as_posix()}. '
        "Do not edit other files, commit, run commands, or access the network. The test harness will review and commit. Then stop."
    )
    actual = [
        cli,
        *deny_flags,
        "--disable-builtin-mcps",
        "--no-auto-update",
        "--no-ask-user",
        "--trust-folder",
        "--disallow-temp-dir",
        "--deny-tool=shell",
        "--deny-tool=url",
        "--deny-tool=memory",
        f"--allow-tool=write({target})",
        "--model",
        "auto",
        "--max-ai-credits",
        str(CREDIT_LIMIT),
        "--log-level",
        "none",
        "-p",
        prompt,
    ]
    # One invocation only, no automatic retries and no dumping agent-controlled output.
    process = subprocess.Popen(
        actual,
        cwd=wt,
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )
    try:
        status = process.wait(timeout=420)
    except subprocess.TimeoutExpired as exc:
        os.killpg(process.pid, signal.SIGKILL)
        process.wait(timeout=10)
        raise AssertionError("Live Copilot timed out; no automatic retry") from exc
    check(status == 0, "Live Copilot failed or hit a limit; no automatic retry")
    check(h.snapshot(repo) == base_snapshot, "Agent changed original checkout")
    check(files(wt, target) == untouched, "Agent modified unexpected files")
    check(
        target.is_file()
        and not target.is_symlink()
        and target.resolve().is_relative_to(wt.resolve()),
        "Agent source is not an ordinary local file",
    )
    check(target.read_bytes() == expected, "Agent did not make exactly the requested edit")
    check(not h.git(wt, "diff", "--cached", "--name-only").strip(), "Agent staged changes")
    check(h.git(wt, "diff", "--name-only").strip() == relative.as_posix(), "Unexpected Git diff")
    h.git(wt, "add", "--", relative.as_posix())
    h.git(wt, "commit", "-m", "Reviewed live agent fixture edit")
    tip = h.git(wt, "rev-parse", "HEAD").strip()
    # Explicit human approval of this synthetic acceptance is represented by
    # the workflow environment approval and fixed, independently checked edit.
    h.cli(repo, "cleanup", sid, "--accept")
    check(source.read_bytes() == expected, "Reviewed live edit was not accepted")
    h.git(repo, "merge-base", "--is-ancestor", tip, "HEAD")
    h.verify_original_data(repo)
    print(
        f"PASS: real Copilot CLI {CLI_VERSION}, one invocation, scoped change reviewed and accepted; soft cap {CREDIT_LIMIT} credits"
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fixture-only", action="store_true", help="No live provider call")
    args = parser.parse_args()
    token = os.environ.pop("COPILOT_GITHUB_TOKEN", None)
    if not args.fixture_only:
        check(os.name == "posix", "Live smoke requires Linux runner")
        check(os.environ.get("GITHUB_ACTIONS") == "true", "Live smoke is CI-only")
        check(
            os.environ.get("KOTE_LIVE_AGENT_APPROVED") == "true" and bool(token),
            "Live test disabled or token missing",
        )
    with tempfile.TemporaryDirectory(prefix="kote live fixture ") as temp:
        run(Harness(Path(temp).resolve()), token, fixture_only=args.fixture_only)


if __name__ == "__main__":
    main()
