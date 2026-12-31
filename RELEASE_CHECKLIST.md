# KoteGuard release readiness checklist

Internal working checklist for each candidate release. A green checkbox must point to evidence from the exact candidate commit or distribution. Do not copy previous results forward. A skipped or untested item stays visible with its reason and risk. This checklist is not a claim that KoteGuard is an OS sandbox or guarantees code correctness.

## 1. Scope and decisions (human review)

- [ ] Define the problem, verify that it is needed, and check existing alternatives.
- [ ] Record candidate commit, release version, supported platforms, change scope, exclusions and assumptions.
- [ ] Review upstream and downstream dependencies, actual versus promised contracts, architecture, existing conventions, and compatibility.
- [ ] Review changes against the approved plan, including unexpected files and documented exceptions.
- [ ] Record decisions, why alternatives were rejected, unresolved risks and rollback procedure.
- [ ] Review any new permissions, security implications and data handling.

## 2. Source and behavior (automated evidence)

- [ ] Fresh checkout, clean base, dependency installation from pinned constraints.
- [ ] Lint and format, full pytest suite, coverage threshold and per-module missing lines reviewed.
- [ ] Test malformed, empty, missing, legacy, changed and incomplete plans.
- [ ] Check scope warnings, original-plan traceability, test evidence requirements and explicit human acceptance behavior.
- [ ] Test dirty/staged/ignored/untracked files, generated placeholders, path collisions, symlinks/junctions, bad metadata, branch rewrites and merge conflicts in disposable repositories.
- [ ] Test failed prep, partial acceptance, interruption, recovery, duplicate operations, concurrent edits and retry behavior.
- [ ] Test project detection, configuration, session metadata, audit history, CLI error codes, path quoting and portability.
- [ ] Test network/cache errors, truncated upstream trees, timeouts, tampering, malformed response data, cache integrity and recovery.
- [ ] Review dependency audit and CodeQL/secret scanning results. No confirmed unresolved critical/high findings within advertised scope.
- [ ] Test all template/source/package parity, upstream guide provenance and license notices.

## 3. Installed package and platform matrix (automated evidence)

- [ ] Build wheel and sdist; verify metadata, license and version.
- [ ] Install each artifact independently in clean environments; invoke installed CLI help, version, prep, status, validate, accept and discard against synthetic repositories.
- [ ] Unit tests on Linux, Windows and macOS with Python 3.12/3.13/3.14; installed distributions on Linux 3.12, Windows 3.14 and macOS 3.12. Record actual matrix.
- [ ] Verify runtime dependencies and installed guide content; no accidental secret or generated data in published artifacts.
- [ ] Confirm same artifacts tested are the ones published; checksum and provenance retained.
- [ ] Verify deterministic recovery jobs on real Git: conflict/retry, dirty and staged data, POSIX late write during merge, and process kill before merge commit. Record limits; arbitrary concurrent or hostile processes and other crash boundaries are not guaranteed safe.
- [ ] Verify Android Gradle emulator and iOS Xcode simulator jobs actually ran for this candidate; confirm runtime sentinel and candidate commit. These are minimal sample applications, not production mobile or IDE GUI coverage.
- [ ] Run protected live Copilot smoke manually from the candidate commit on `main` before creating a release tag. The exact commit and actual successful job are mandatory. Never classify quota exhaustion, missing token, disabled run, skipped job or timeout as PASS.
- [ ] For physical devices and IDE GUI integrations, record separate actual tests, platform/version and any permissions/costs. If untested, document it as unverified, not passing.

## 4. Cost and provider gate (owner review)

- [ ] Prefer public-repository standard GitHub-hosted runners, not self-hosted or paid larger runners. No persistent Actions dependency caches in the core CI; distribution artifacts expire after three days. Recheck billing if repository visibility or runner policy changes.
- [ ] Check personal GitHub Copilot included allowance and overage settings. Do not configure a payment method, allow additional paid usage or use an employer account for this project. A session cap alone does not stop overage.
- [ ] Protect `live-agent-test` environment: deployment only from `main`, required owner review, no administrator bypass, and no secret in untrusted jobs. Keep `LIVE_AGENT_ENABLED=false` unless cost controls and permitted test usage have been verified.
- [ ] Only after owner approval, set a personal fine-grained token with Copilot Requests permission and no repository write permission as environment secret `COPILOT_GITHUB_TOKEN`; store it nowhere else in plaintext. Do not use the project PR-publisher credentials here.
- [ ] Verify no trigger except `workflow_dispatch`, owner/main/repo checks, first attempt only, one invocation, pinned CLI and dependencies, 30-credit soft cap, no autopilot/retries, 10-minute protected job timeout, no sensitive agent output. Credit overrun can occur while a response finishes; never advertise this as an exact hard spend cap.
- [ ] Inspect the actual live run and remaining included allowance before another manually approved invocation. Disable the environment variable when testing is finished; revoke the token when no longer needed.
- [ ] `release.yml` requires exact candidate CodeQL and protected live-agent successes from `main`, plus candidate's full CI and actual mobile jobs. Do not publish if any mandatory item is missing, unverified or failed. Review actual CodeQL findings separately from successful scan execution.

## 5. Claims and release gate (human review)

- [ ] Match README, GitHub Pages, PyPI package description, repo About, SECURITY, CONTRIBUTING, CHANGELOG, CLI help and agent instructions to actual current behavior.
- [ ] Differentiate compatibility, implemented code, verified test result, intended guidance, and roadmap.
- [ ] Do not label keyword matching as semantic validation; do not imply tests are automatically enforced unless that behavior exists and is tested.
- [ ] State Git worktree limitations, shared metadata and secrets, and real sandbox/least-privilege requirements.
- [ ] Check previous release documentation and current candidate separately. Remove outdated statements, not historical facts.
- [ ] Resolve all release-blocking failures, safe recovery issues and misleading claims.
- [ ] Verify release workflow, protected branch/tag, publishing environment and required checks; do not bypass review.
- [ ] Owner approves exact candidate and release notes before tag or publication. Alpha stays alpha unless support and stability justify changing it. Choose a new version; never overwrite existing PyPI distributions.
- [ ] After publication verify GitHub release, exact PyPI artifacts, installed CLI on supported platforms, domain content and rollback guidance.

## Evidence record for each release

| Item | Status | Commit/artifact | Command/run URL | Result | Remaining risk / owner |
| --- | --- | --- | --- | --- | --- |
| Example (replace) | UNTESTED | | | | |

Use PASS, FAIL, BLOCKED, UNTESTED or N/A with explanation. No blanket production-ready statement. Keep the report with the release candidate and retain the prior tested version.