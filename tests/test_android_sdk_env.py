"""Regression tests for the Android SDK setup path, using fake SDK executables."""

import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / ".github/scripts/setup_android_sdk_env.sh"


def bash_path():
    if os.name == "nt":
        candidate = Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Git/bin/bash.exe"
        if candidate.is_file():
            return str(candidate)
        pytest.skip("Git Bash is unavailable on Windows")
    path = shutil.which("bash")
    if not path:
        pytest.skip("Bash is unavailable")
    return path


def shell_path(path):
    if os.name == "nt":
        return "/" + path.drive[0].lower() + path.as_posix()[2:]
    return str(path)


@pytest.fixture
def runner(tmp_path):
    sdk = tmp_path / "android sdk"
    sdk.mkdir()
    java = tmp_path / "jdk17"
    (java / "bin").mkdir(parents=True)
    executable(java / "bin/java")
    env_file = tmp_path / "github-env"
    path_file = tmp_path / "github-path"
    env_file.touch()
    path_file.touch()
    env = {
        **os.environ,
        "ANDROID_HOME": shell_path(sdk),
        "ANDROID_SDK_ROOT": shell_path(sdk),
        "JAVA_HOME_17_X64": shell_path(java),
        "GITHUB_ENV": shell_path(env_file),
        "GITHUB_PATH": shell_path(path_file),
    }
    return sdk, java, env_file, path_file, env


def executable(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("#!/usr/bin/env bash\nexit 0\n", encoding="utf-8", newline="\n")
    path.chmod(0o755)


def tools(sdk, version):
    folder = sdk / "cmdline-tools" / version / "bin"
    executable(folder / "sdkmanager")
    executable(folder / "avdmanager")
    return folder


def run(env):
    command = (
        'set -euo pipefail; source "$1"; command -v sdkmanager; command -v avdmanager; '
        'sdkmanager --version; printf "%s\\n" "$JAVA_HOME" "$ANDROID_SDK_ROOT"'
    )
    return subprocess.run(
        [
            bash_path(),
            "--noprofile",
            "--norc",
            "-c",
            command,
            "fixture",
            shell_path(SCRIPT),
        ],
        env=env,
        text=True,
        capture_output=True,
        timeout=20,
        check=False,
    )


@pytest.mark.parametrize("version", ["latest", "12.0"])
def test_sdk_discovery_without_path(runner, version):
    sdk, java, env_file, path_file, env = runner
    bin_path = tools(sdk, version)
    result = run(env)
    assert result.returncode == 0, result.stderr
    assert shell_path(bin_path / "sdkmanager") in result.stdout
    assert shell_path(bin_path / "avdmanager") in result.stdout
    assert f"JAVA_HOME={shell_path(java)}" in env_file.read_text()
    assert f"ANDROID_SDK_ROOT={shell_path(sdk)}" in env_file.read_text()
    assert shell_path(bin_path) in path_file.read_text().splitlines()


def test_sdk_root_only_and_incomplete_latest(runner):
    sdk, _, _, _, env = runner
    env.pop("ANDROID_HOME")
    executable(sdk / "cmdline-tools/latest/bin/sdkmanager")
    bin_path = tools(sdk, "12.0")
    result = run(env)
    assert result.returncode == 0, result.stderr
    assert shell_path(bin_path / "sdkmanager") in result.stdout


@pytest.mark.parametrize("failure", ["missing-tools", "missing-jdk", "conflicting-sdk"])
def test_setup_fails_closed(runner, failure):
    sdk, _, env_file, path_file, env = runner
    if failure != "missing-tools":
        tools(sdk, "latest")
    if failure == "missing-jdk":
        env.pop("JAVA_HOME_17_X64")
    if failure == "conflicting-sdk":
        env["ANDROID_HOME"] = shell_path(sdk.parent / "other")
    result = run(env)
    assert result.returncode != 0
    assert env_file.read_text() == path_file.read_text() == ""


def run_avd(runner, mode):
    sdk, _, _, _, env = runner
    bin_path = tools(sdk, "latest")
    temp = sdk.parent / "runner temp"
    temp.mkdir()
    avd_manager = bin_path / "avdmanager"
    avd_manager.write_text(
        """#!/usr/bin/env bash
set -euo pipefail
test "$ANDROID_USER_HOME" = "$ANDROID_SDK_HOME/.android"
test "$ANDROID_EMULATOR_HOME" = "$ANDROID_USER_HOME"
test "$ANDROID_AVD_HOME" = "$ANDROID_USER_HOME/avd"
test "$ANDROID_SDK_HOME" = "$RUNNER_TEMP/kote-android"
test "$*" = "create avd --force --name kote-ci --package system-images;android-35;google_apis;x86_64 -p $ANDROID_AVD_HOME/kote-ci.avd"
read -r answer
test "$answer" = no
if [[ "$MODE" = create-fails ]]; then exit 9; fi
mkdir -p "$ANDROID_AVD_HOME/kote-ci.avd"
if [[ "$MODE" = wrong-path ]]; then
    printf 'path=/other/kote-ci.avd\n' > "$ANDROID_AVD_HOME/kote-ci.ini"
elif [[ "$MODE" != missing-registration ]]; then
    printf 'path=%s/kote-ci.avd\n' "$ANDROID_AVD_HOME" > "$ANDROID_AVD_HOME/kote-ci.ini"
fi
if [[ "$MODE" != missing-config ]]; then
    printf 'abi.type=x86_64\n' > "$ANDROID_AVD_HOME/kote-ci.avd/config.ini"
fi
""",
        encoding="utf-8",
        newline="\n",
    )
    emulator = sdk / "emulator/emulator"
    executable(emulator)
    emulator.write_text(
        """#!/usr/bin/env bash
set -euo pipefail
test "$1" = -list-avds
test "$ANDROID_AVD_HOME" = "$RUNNER_TEMP/kote-android/.android/avd"
if [[ "$MODE" = list-fails ]]; then exit 9; fi
if [[ "$MODE" = not-listed ]]; then printf 'kote-ci-other\n'; else printf 'kote-ci\n'; fi
""",
        encoding="utf-8",
        newline="\n",
    )
    env.update(
        {
            "RUNNER_TEMP": shell_path(temp),
            "MODE": mode,
            "ANDROID_SDK_HOME": "/inherited/sdk",
            "ANDROID_USER_HOME": "/inherited/user",
            "ANDROID_EMULATOR_HOME": "/inherited/emulator",
            "ANDROID_AVD_HOME": "/inherited/avd",
        }
    )
    return subprocess.run(
        [
            bash_path(),
            "--noprofile",
            "--norc",
            "-c",
            'set -euo pipefail; source "$1"; source "$2"; printf "%s\\n" "$ANDROID_AVD_HOME"',
            "fixture",
            shell_path(SCRIPT),
            shell_path(ROOT / ".github/scripts/create_android_avd.sh"),
        ],
        env=env,
        text=True,
        capture_output=True,
        timeout=20,
        check=False,
    )


def test_android_avd_isolated_creation_and_discovery(runner):
    result = run_avd(runner, "ok")
    assert result.returncode == 0, result.stderr
    assert "Verified AVD kote-ci" in result.stdout
    assert "runner temp/kote-android/.android/avd" in result.stdout


@pytest.mark.parametrize(
    ("mode", "message"),
    [
        ("create-fails", "AVD creation failed"),
        ("wrong-path", "AVD registration or configuration"),
        ("missing-registration", "AVD registration or configuration"),
        ("missing-config", "AVD registration or configuration"),
        ("list-fails", "Emulator could not enumerate AVDs"),
        ("not-listed", "not visible to the emulator"),
    ],
)
def test_android_avd_setup_fails_closed(runner, mode, message):
    result = run_avd(runner, mode)
    assert result.returncode != 0
    assert message in result.stderr
    assert "Verified AVD" not in result.stdout
