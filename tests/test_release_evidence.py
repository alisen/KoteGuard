"""Release gates and live-provider policy must fail closed rather than treating skips as PASS."""

import importlib.util
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
SHA = "a" * 40


@pytest.fixture
def evidence():
    path = ROOT / ".github/scripts/verify_release_evidence.py"
    spec = importlib.util.spec_from_file_location("release_evidence", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def successful(evidence):
    event, names = evidence.REQUIRED["live-agent-test.yml"]
    run = {
        "head_sha": SHA,
        "head_branch": "main",
        "event": event,
        "status": "completed",
        "conclusion": "success",
        "run_attempt": 1,
    }
    jobs = [
        {"name": name, "status": "completed", "conclusion": "success"} for name in sorted(names)
    ]
    return run, event, names, jobs


def test_exact_success(evidence, successful):
    run, event, names, jobs = successful
    evidence.verify_run(run, SHA, event, names, jobs)


@pytest.mark.parametrize(
    ("field", "bad"),
    [
        ("head_sha", "b" * 40),
        ("head_branch", "other"),
        ("event", "pull_request"),
        ("status", "queued"),
        ("conclusion", "skipped"),
        ("conclusion", "failure"),
        ("run_attempt", 2),
    ],
)
def test_wrong_commit_event_or_run(evidence, successful, field, bad):
    run, event, names, jobs = successful
    run[field] = bad
    with pytest.raises(ValueError):
        evidence.verify_run(run, SHA, event, names, jobs)


@pytest.mark.parametrize("bad", ["skipped", "failure", "cancelled", "neutral", None])
def test_unverified_job(evidence, successful, bad):
    run, event, names, jobs = successful
    jobs[0]["conclusion"] = bad
    with pytest.raises(ValueError, match="Required job"):
        evidence.verify_run(run, SHA, event, names, jobs)


@pytest.mark.parametrize("mode", ["missing", "duplicate"])
def test_missing_or_duplicate_job(evidence, successful, mode):
    run, event, names, jobs = successful
    jobs = jobs[:-1] if mode == "missing" else jobs + [jobs[-1]]
    with pytest.raises(ValueError, match="Required job"):
        evidence.verify_run(run, SHA, event, names, jobs)


def workflow(name):
    return yaml.load(
        (ROOT / ".github/workflows" / name).read_text(encoding="utf-8"), Loader=yaml.BaseLoader
    )


def test_live_workflow_only_manual_and_approved_token_step():
    live = workflow("live-agent-test.yml")
    assert set(live["on"]) == {"workflow_dispatch"}
    assert live["permissions"] == {"contents": "read"}
    jobs = live["jobs"]
    assert jobs["live"]["environment"] == "live-agent-test"
    assert jobs["live"]["needs"] == "guard"
    assert jobs["live"]["timeout-minutes"] == "10"
    assert 'test "$RUN_ATTEMPT" = 1' in jobs["guard"]["steps"][0]["run"]
    assert live["concurrency"]["cancel-in-progress"] == "false"
    assert 'test "$ENABLED" = true' in jobs["live"]["steps"][0]["run"]
    token_steps = [step for step in jobs["live"]["steps"] if "secrets." in str(step)]
    assert len(token_steps) == 1
    assert token_steps[0]["name"] == "One live synthetic agent run"
    assert token_steps[0]["env"]["COPILOT_GITHUB_TOKEN"] == "${{ secrets.COPILOT_GITHUB_TOKEN }}"
    assert "continue-on-error" not in jobs["live"]
    assert all("continue-on-error" not in step for step in jobs["live"]["steps"])


def test_release_depends_on_actual_test_jobs():
    release = workflow("release.yml")["jobs"]
    assert set(release["release"]["needs"]) == {
        "verify-tag",
        "full-ci",
        "mobile-smoke",
        "verified-evidence",
    }
    assert "if" not in release["release"] and "continue-on-error" not in release["release"]
    assert release["verified-evidence"]["permissions"] == {"contents": "read", "actions": "read"}
    assert release["mobile-smoke"]["needs"] == "full-ci"
    assert "if" not in release["mobile-smoke"]
    mobile = workflow("mobile-smoke.yml")
    for job in mobile["jobs"].values():
        assert "continue-on-error" not in job and "if" not in job


def test_public_runner_cost_guards():
    for workflow_name, job in (
        ("ci.yml", "lint"),
        ("codeql.yml", "analyze"),
        ("release.yml", "verify-tag"),
        ("sync-android-skills.yml", "sync"),
        ("live-agent-test.yml", "guard"),
        ("recovery-nightly.yml", "recovery"),
    ):
        assert (
            workflow(workflow_name)["jobs"][job]["if"]
            == "toJSON(github.event.repository.private) == 'false'"
        )
    assert workflow("release.yml")["jobs"]["full-ci"]["needs"] == "verify-tag"


def test_mobile_smoke_pr_scope_and_public_runner_guard():
    ci = workflow("ci.yml")["jobs"]["mobile-smoke"]
    condition = " ".join(ci["if"].split())
    assert condition == (
        "toJSON(github.event.repository.private) == 'false' && "
        "((github.ref == 'refs/heads/main' && github.event_name != 'pull_request') || "
        "(github.event_name == 'pull_request' && "
        "github.event.pull_request.head.repo.full_name == github.repository))"
    )
    assert ci["needs"] == "installed-smoke"
    assert ci["uses"] == "./.github/workflows/mobile-smoke.yml"


def test_android_smoke_uses_resolved_tools_and_runtime_gate():
    job = workflow("mobile-smoke.yml")["jobs"]["android"]
    assert job["runs-on"] == "ubuntu-24.04"
    assert job["timeout-minutes"] == "30"
    setup, runtime = [step["run"] for step in job["steps"] if step.get("shell") == "bash"]
    assert 'source "$GITHUB_WORKSPACE/.github/scripts/setup_android_sdk_env.sh"' in setup
    assert '"$android_tools_bin/sdkmanager" --sdk_root="$ANDROID_HOME" --install' in setup
    assert "'platform-tools' 'emulator'" in setup
    assert 'source "$GITHUB_WORKSPACE/.github/scripts/create_android_avd.sh"' in runtime
    assert runtime.index("create_android_avd.sh") < runtime.index("-avd kote-ci")
    assert "export ANDROID_SERIAL=emulator-5554" in runtime
    assert 'kill -0 "$1"' in runtime
    assert '"$ANDROID_HOME/emulator/emulator" -avd kote-ci -port 5554' in runtime
    assert '"$ANDROID_HOME/emulator/emulator" -accel-check' in setup
    assert 'python "$GITHUB_WORKSPACE/tests/e2e_mobile.py" android' in runtime
    assert "trap cleanup EXIT" in runtime
