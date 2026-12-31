"""Build and execute a minimal mobile fixture from a reviewed KoteGuard session.

No signing accounts, physical devices, IDE GUI, live agents or external services
are needed. The fixture writes a runtime sentinel inside its app data directory.
Build a clean snapshot of the exact agent commit, not the live worktree, so SDK
caches and build output cannot contaminate the agent session.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

from e2e_installed import Harness, check

BUNDLE = "org.example.koteguardfixture"
FIXTURES = Path(__file__).parent / "fixtures/mobile"


def command(args: list[str], cwd: Path, *, timeout: int = 180, capture: bool = False) -> str:
    result = subprocess.run(
        args,
        cwd=cwd,
        timeout=timeout,
        check=True,
        text=True,
        stdout=subprocess.PIPE if capture else None,
    )
    return result.stdout.strip() if capture else ""


def wait_for_sentinel(read, timeout: int = 30) -> None:
    end = time.monotonic() + timeout
    last_error: OSError | subprocess.SubprocessError | None = None
    while time.monotonic() < end:
        try:
            value = read().strip()
        except (OSError, subprocess.SubprocessError) as exc:
            # The app may not have written its sentinel yet. Retry transient
            # read failures, but retain the last cause if they persist.
            last_error = exc
        else:
            if value == "after":
                return
            # A successful read with wrong content is not a read failure.
            last_error = None
        time.sleep(1)
    raise AssertionError("Application runtime sentinel absent or incorrect") from last_error


def android(build: Path) -> None:
    gradle = os.environ.get("KOTE_TEST_GRADLE", "gradle")
    command([gradle, "--version"], build)
    command([gradle, "--no-daemon", "--console=plain", ":app:assembleDebug"], build, timeout=600)
    command(["adb", "version"], build)
    command(["adb", "devices", "-l"], build)
    command(["adb", "shell", "getprop", "ro.build.fingerprint"], build)
    check(
        command(["adb", "shell", "getprop", "sys.boot_completed"], build, capture=True) == "1",
        "Emulator not booted",
    )
    apk = build / "app/build/outputs/apk/debug/app-debug.apk"
    check(apk.is_file(), "APK missing")
    command(["adb", "install", str(apk)], build)
    launch = command(
        ["adb", "shell", "am", "start", "-W", "-n", f"{BUNDLE}/.Screen"], build, capture=True
    )
    check("Status: ok" in launch, "Android activity did not start")
    wait_for_sentinel(
        lambda: command(
            ["adb", "shell", "run-as", BUNDLE, "cat", "files/runtime.txt"],
            build,
            timeout=10,
            capture=True,
        )
    )
    command(["adb", "shell", "am", "force-stop", BUNDLE], build)


def ios(build: Path) -> None:
    command(["xcodebuild", "-version"], build)
    devices = json.loads(
        command(["xcrun", "simctl", "list", "devices", "available", "-j"], build, capture=True)
    )["devices"]
    candidates = [
        (runtime, d)
        for runtime, entries in devices.items()
        if ".iOS-" in runtime
        for d in entries
        if d.get("isAvailable") and d["name"].startswith("iPhone")
    ]
    check(bool(candidates), "No available iPhone simulator on standard macOS runner")
    runtime, device = max(
        candidates,
        key=lambda pair: (
            tuple(int(x) for x in pair[0].split(".iOS-")[1].split("-")),
            pair[1]["name"],
        ),
    )
    udid = device["udid"]
    print(f"iOS fixture target: {runtime} / {device['name']} / {udid}", flush=True)
    if device["state"] != "Booted":
        command(["xcrun", "simctl", "boot", udid], build)
    try:
        command(["xcrun", "simctl", "bootstatus", udid, "-b"], build, timeout=300)
        derived = build / "derived"
        command(
            [
                "xcodebuild",
                "-project",
                "Fixture.xcodeproj",
                "-scheme",
                "Fixture",
                "-configuration",
                "Debug",
                "-sdk",
                "iphonesimulator",
                "-destination",
                f"id={udid}",
                "-derivedDataPath",
                str(derived),
                "CODE_SIGNING_ALLOWED=NO",
                "build",
            ],
            build,
            timeout=600,
        )
        app = derived / "Build/Products/Debug-iphonesimulator/Fixture.app"
        check(app.is_dir(), "Simulator .app missing")
        # Ad hoc signature is only for the disposable simulator, not distribution.
        command(["codesign", "--force", "--sign", "-", str(app)], build)
        command(["xcrun", "simctl", "install", udid, str(app)], build)
        command(["xcrun", "simctl", "launch", udid, BUNDLE], build)
        container = Path(
            command(
                ["xcrun", "simctl", "get_app_container", udid, BUNDLE, "data"], build, capture=True
            )
        )
        wait_for_sentinel(lambda: (container / "Documents/runtime.txt").read_text(encoding="utf-8"))
    finally:
        command(["xcrun", "simctl", "shutdown", udid], build)


def prepare(h: Harness, platform: str) -> tuple[Path, Path, str, dict, str, Path]:
    repo, dummy = h.init_repo(platform)
    dummy.unlink()
    shutil.copytree(FIXTURES / platform, repo, dirs_exist_ok=True)
    relative = (
        "app/src/main/java/org/example/koteguardfixture/Screen.java"
        if platform == "android"
        else "Sources/Screen.swift"
    )
    source = repo / relative
    h.git(repo, "add", "--", ".", ":!untracked notes.txt")
    h.git(repo, "commit", "-m", "Use buildable mobile fixture")
    sid, meta = h.new_session(repo)
    tip = h.mock_agent(repo, source, meta)
    check('"before"' in source.read_text(encoding="utf-8"), "Fixture mutation escaped session")
    build = h.root / "build-copy"
    build.mkdir()
    # Use tracked files from the exact tip; no .git, credentials or other local state.
    archive = h.root / "fixture.tar"
    h.git(Path(meta["worktree_path"]), "archive", "--format=tar", f"--output={archive}", tip)
    import tarfile

    with tarfile.open(archive) as tar:
        tar.extractall(build, filter="data")
    check(
        '"after"' in (build / relative).read_text(encoding="utf-8"),
        "Wrong committed build snapshot",
    )
    return repo, source, sid, meta, tip, build


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("platform", choices=("android", "ios"))
    parser.add_argument(
        "--fixture-only",
        action="store_true",
        help="Test Git fixture and snapshot only, without SDK/device",
    )
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="kote mobile ") as temp:
        h = Harness(Path(temp).resolve())
        repo, source, sid, meta, tip, build = prepare(h, args.platform)
        if not args.fixture_only:
            (android if args.platform == "android" else ios)(build)
        h.cli(repo, "cleanup", sid, "--accept")
        check('"after"' in source.read_text(encoding="utf-8"), "Accepted app source incorrect")
        h.git(repo, "merge-base", "--is-ancestor", tip, "HEAD")
        check(not Path(meta["worktree_path"]).exists(), "Accepted session not removed")
        h.verify_original_data(repo)
        if args.fixture_only:
            print("PASS: mobile fixture Git snapshot only; SDK/device NOT TESTED")
        else:
            print(
                f"PASS: {args.platform} built exact agent commit, app runtime sentinel, guarded acceptance"
            )


if __name__ == "__main__":
    main()
