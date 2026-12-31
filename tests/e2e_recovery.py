"""Bounded real-Git interference and interruption tests in disposable repositories.

This is not a concurrency/security guarantee. POSIX hook barriers let us exercise
specific interleavings reproducibly instead of depending on sleep-based races.
"""

from __future__ import annotations

import argparse
import os
import signal
import subprocess
import tempfile
import time
from pathlib import Path

from e2e_installed import Harness, check, write


def merge_conflict(root: Path) -> None:
    h = Harness(root)
    repo, source = h.init_repo("android")
    sid, meta = h.new_session(repo)
    wt = Path(meta["worktree_path"])
    tip = h.mock_agent(repo, source, meta)
    source.write_text('val screen = "original branch edit"\n', encoding="utf-8")
    h.git(repo, "add", "--", str(source.relative_to(repo)))
    h.git(repo, "commit", "-m", "Conflicting base edit")
    original = h.git(repo, "rev-parse", "HEAD").strip()
    h.cli(repo, "cleanup", sid, "--accept", expected=1)
    check(h.git(repo, "rev-parse", "HEAD").strip() == original, "Conflict rewrote base HEAD")
    check(not (repo / ".git/MERGE_HEAD").exists(), "KoteGuard did not abort its failed merge")
    check('"original branch edit"' in source.read_text(encoding="utf-8"), "Base edit lost")
    check(h.git(wt, "rev-parse", "HEAD").strip() == tip, "Agent commits lost")
    check(h.sessions()[sid]["status"] == "active", "Failed merge closed session")
    h.verify_original_data(repo)
    h.git(repo, "revert", "--no-edit", original)
    # The archive directory is allocated with second resolution; preserve the
    # failed attempt as independent evidence and wait for a fresh timestamp.
    time.sleep(1.1)
    h.cli(repo, "cleanup", sid, "--accept")
    check(h.sessions()[sid]["status"] == "completed", "Conflict recovery did not complete")
    h.git(repo, "merge-base", "--is-ancestor", tip, "HEAD")
    h.verify_original_data(repo)
    print("PASS: real conflict, preserved branches, successful retry", flush=True)


def dirty_base(root: Path) -> None:
    h = Harness(root)
    repo, source = h.init_repo("android")
    sid, meta = h.new_session(repo)
    tip = h.mock_agent(repo, source, meta)
    local = repo / "README.md"
    write(repo, "README.md", "staged user change\n")
    h.git(repo, "add", "README.md")
    write(repo, "README.md", "unstaged user change\n")
    before = h.snapshot(repo)
    cached = h.git(repo, "diff", "--cached", "--binary")
    h.cli(repo, "cleanup", sid, "--accept", "--force", expected=1)
    check(h.snapshot(repo) == before, "Dirty base was altered")
    check(h.git(repo, "diff", "--cached", "--binary") == cached, "Staging area altered")
    check(h.git(Path(meta["worktree_path"]), "rev-parse", "HEAD").strip() == tip, "Agent tip lost")
    check(h.sessions()[sid]["status"] == "active", "Dirty base closed session")
    check(local.read_text(encoding="utf-8") == "unstaged user change\n", "Worktree edit lost")
    h.cli(repo, "cleanup", sid, "--discard")
    check(h.git(repo, "diff", "--cached", "--binary") == cached, "Discard altered staging")
    check(local.read_text(encoding="utf-8") == "unstaged user change\n", "Discard altered edit")
    print(
        "PASS: forced accept refused dirty and staged original; discard preserved both", flush=True
    )


def wait_for(path: Path, process: subprocess.Popen, timeout: float = 30) -> None:
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if path.is_file():
            return
        if process.poll() is not None:
            raise AssertionError(f"Process exited before hook barrier: {process.returncode}")
        time.sleep(0.05)
    raise AssertionError("Hook barrier timed out")


def stop_group(process: subprocess.Popen) -> None:
    # Only the disposable child's process group; never the caller or another job.
    if process.poll() is None:
        os.killpg(process.pid, signal.SIGKILL)
        process.wait(timeout=10)


def barrier_case(root: Path, *, crash: bool) -> None:
    h = Harness(root)
    repo, source = h.init_repo("android")
    sid, meta = h.new_session(repo)
    wt = Path(meta["worktree_path"])
    tip = h.mock_agent(repo, source, meta)
    original = h.git(repo, "rev-parse", "HEAD").strip()
    ready, proceed = root / "ready", root / "proceed"
    hook = write(
        repo,
        ".git/hooks/pre-merge-commit",
        '#!/bin/sh\nset -eu\n: > "$KOTE_TEST_READY"\n'
        'while [ ! -f "$KOTE_TEST_PROCEED" ]; do sleep 0.1; done\n',
    )
    hook.chmod(0o700)
    env = h.env | {"KOTE_TEST_READY": str(ready), "KOTE_TEST_PROCEED": str(proceed)}
    with (root / "accept.log").open("w", encoding="utf-8") as log:
        process = subprocess.Popen(
            [str(h.kote), "cleanup", sid, "--accept"],
            cwd=repo,
            env=env,
            stdout=log,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
        try:
            wait_for(ready, process)
            if crash:
                stop_group(process)
            else:
                # Separate writer while the real merge is paused inside Git.
                subprocess.run(
                    [
                        "sh",
                        "-c",
                        'printf "%s\\n" "late agent data" > "$1"',
                        "writer",
                        str(wt / "late.txt"),
                    ],
                    check=True,
                    timeout=5,
                )
                proceed.touch()
                check(process.wait(timeout=30) == 1, "Concurrent modification not refused")
        finally:
            stop_group(process)
    hook.unlink()
    check(wt.is_dir(), "Interrupted operation removed worktree")
    check(h.git(wt, "rev-parse", "HEAD").strip() == tip, "Interrupted operation lost agent tip")
    check(h.sessions()[sid]["status"] == "active", "Interrupted operation closed session")
    h.verify_original_data(repo)
    if crash:
        check(h.git(repo, "rev-parse", "HEAD").strip() == original, "Pre-commit crash rewrote HEAD")
        # Git may leave its own index lock or merge/index changes. The test only
        # removes a lock after confirming the killed process group is gone; it
        # never purports to auto-recover a user's active Git operation.
        lock = repo / ".git/index.lock"
        if lock.exists():
            lock.unlink()
        if (repo / ".git/MERGE_HEAD").exists():
            h.git(repo, "merge", "--abort")
        elif h.git(repo, "status", "--porcelain", "--untracked-files=no").strip():
            h.git(repo, "reset", "--hard", original)
    else:
        check(
            (wt / "late.txt").read_text(encoding="utf-8") == "late agent data\n", "Late write lost"
        )
        h.git(repo, "merge-base", "--is-ancestor", tip, "HEAD")
        (wt / "late.txt").unlink()
    time.sleep(1.1)
    h.cli(repo, "cleanup", sid, "--accept")
    h.git(repo, "merge-base", "--is-ancestor", tip, "HEAD")
    check(h.sessions()[sid]["status"] == "completed", "Interruption retry failed")
    h.verify_original_data(repo)
    print(
        f"PASS: {'SIGKILL before merge commit' if crash else 'concurrent worktree edit'}; recovery",
        flush=True,
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--posix-barriers",
        action="store_true",
        help="Run concurrent and killed Git process scenarios",
    )
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="kote recovery ") as temp:
        root = Path(temp).resolve()
        scenarios = [("merge conflict", merge_conflict), ("dirty base", dirty_base)]
        if args.posix_barriers:
            check(os.name == "posix", "Process group test requires POSIX")
            scenarios.extend(
                [
                    ("late writer", lambda p: barrier_case(p, crash=False)),
                    ("killed merge", lambda p: barrier_case(p, crash=True)),
                ]
            )
        for name, run in scenarios:
            child = root / name
            child.mkdir()
            run(child)


if __name__ == "__main__":
    main()
