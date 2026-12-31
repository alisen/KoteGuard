"""Fail closed unless protected live and CodeQL workflows passed this exact SHA on main."""

from __future__ import annotations

import json
import os
import re
import urllib.parse
import urllib.request

REQUIRED = {
    "live-agent-test.yml": (
        "workflow_dispatch",
        {"Verify trusted dispatch", "Live Copilot fixture (30-credit soft cap)"},
    ),
    "codeql.yml": ("push", {"Analyze (actions)", "Analyze (python)"}),
}


def verify_run(run: dict, sha: str, event: str, required_jobs: set[str], jobs: list[dict]) -> None:
    if (
        run.get("head_sha") != sha
        or run.get("head_branch") != "main"
        or run.get("event") != event
        or run.get("status") != "completed"
        or run.get("conclusion") != "success"
        or (event == "workflow_dispatch" and run.get("run_attempt") != 1)
    ):
        raise ValueError("Latest matching run was not a completed trusted success")
    for name in sorted(required_jobs):
        exact = [job for job in jobs if job.get("name") == name]
        if (
            len(exact) != 1
            or exact[0].get("status") != "completed"
            or exact[0].get("conclusion") != "success"
        ):
            raise ValueError(f"Required job did not actually succeed: {name}")


def main() -> None:
    repo = os.environ["GITHUB_REPOSITORY"]
    sha = os.environ["KOTE_RELEASE_SHA"]
    api = os.environ["GITHUB_API_URL"]
    token = os.environ["GITHUB_TOKEN"]
    if (
        repo != "alisen/KoteGuard"
        or api != "https://api.github.com"
        or not token
        or re.fullmatch(r"[0-9a-f]{40}", sha) is None
    ):
        raise SystemExit("Release evidence check is not configured for the trusted public repo")

    def get(path: str) -> dict:
        req = urllib.request.Request(
            f"{api}/repos/{repo}" + (f"/{path}" if path else ""),
            headers={
                "Authorization": f"Bearer {token}",
                "Accept": "application/vnd.github+json",
                "X-GitHub-Api-Version": "2022-11-28",
            },
        )
        with urllib.request.urlopen(req, timeout=15) as response:
            return json.load(response)

    if get("").get("private") is not False:
        raise SystemExit("Refusing publish outside the public-repository cost policy")
    for workflow, (event, required_jobs) in REQUIRED.items():
        query = urllib.parse.urlencode(
            {"head_sha": sha, "branch": "main", "event": event, "per_page": 10}
        )
        runs = get(f"actions/workflows/{workflow}/runs?{query}")["workflow_runs"]
        if not runs:
            raise SystemExit(f"UNTESTED: {workflow} has no matching run on main for {sha}")
        # Do not silently use an older green run if the latest run is pending,
        # skipped, failed or a rerun of an approved live request.
        run = max(runs, key=lambda value: value["run_number"])
        jobs = get(
            f"actions/runs/{int(run['id'])}/attempts/{int(run['run_attempt'])}/jobs?per_page=100"
        )["jobs"]
        try:
            verify_run(run, sha, event, required_jobs, jobs)
        except ValueError as exc:
            raise SystemExit(f"BLOCKED: {workflow}: {exc}") from exc
        print(f"PASS: {workflow} {run['html_url']} exact SHA {sha}")


if __name__ == "__main__":
    main()
