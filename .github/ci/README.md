# CI evidence and cost boundaries

The public repository uses only standard GitHub-hosted runners. The core CI avoids persistent dependency caches and keeps its tested distribution artifacts for three days. Automatic entry jobs do not run if the repository becomes private; dependent tests and release will be blocked/skipped, not treated as verified evidence. No paid runner or external model is part of PR, push, tag or nightly tests. Review the account-level billing policy and existing artifact/cache usage separately; this does not change GitHub account billing settings.

## Before a release

1. Merge the reviewed candidate with the normal branch rules intact; verify main CI, CodeQL findings and mobile smoke results. Record the exact SHA.
2. Verify personal Copilot included allowance and that additional paid usage is blocked. The session limit is **soft**, with a minimum of 30 credits, so a response already in progress may exceed it. Do not use a company account, enable overage, or create a payment method. If billing cannot be verified, do not enable live testing or publish.
3. Repository Settings > Environments > `live-agent-test`: require owner review, allow only `main`, do not allow administrator bypass. Leave `LIVE_AGENT_ENABLED` false until the cost review is complete. If approved, add only a personal, fine-grained Copilot Requests token with no repository write access as the environment secret `COPILOT_GITHUB_TOKEN`. Do not put this token in a repository-wide secret or any PR workflow.
4. From Actions > Protected live Copilot smoke, dispatch `main` once and approve the waiting environment job. This tests that exact commit with one pinned CLI invocation, an automatic model under the personal plan, 30 soft credits, no autopilot, no retries, a bounded job and a synthetic single-file task. It does not publish logs authored by the agent, give the agent access to the actual project checkout, or claim to sandbox the agent. Do not click Re-run; a rerun is rejected before the provider call. If the run failed, inspect the cause and usage before deciding on a new explicitly approved dispatch.
5. Set `LIVE_AGENT_ENABLED=false` after testing, revoke the token if not needed, and retain the successful Actions run URL in the internal release evidence. Check usage and any unexpected charges before considering another run.
6. Create the approved version tag only after review. The tag release verifies ancestry/version, rebuilds and tests the exact distributions, runs both mobile fixtures, and requires completed successful CodeQL and protected live-agent jobs for the exact commit on `main`. The latest matching run must be successful, and skipped jobs do not qualify. Only then can PyPI publishing proceed. If evidence expires or artifacts expire while waiting, retry the unpaid checks or obtain fresh explicit approval for live testing; do not bypass the gate.

A successful fixture is narrow evidence, not proof of semantic plan correctness, safety against adversarial processes, all crash boundaries, production apps, real physical devices, IDE GUI integration or all providers. Record those separately in `RELEASE_CHECKLIST.md`.

Official references:

- [Standard GitHub-hosted runners](https://docs.github.com/en/actions/reference/runners/github-hosted-runners)
- [Protected environments](https://docs.github.com/en/actions/reference/workflows-and-actions/deployments-and-environments)
- [Copilot CLI automation](https://docs.github.com/en/copilot/how-tos/copilot-cli/automate-copilot-cli/automate-with-actions)
- [Copilot session cap](https://docs.github.com/en/copilot/how-tos/copilot-cli/use-copilot-cli/set-session-limit)
- [Account billing protection](https://docs.github.com/en/billing/how-tos/set-up-budgets)
- [Gradle release checksums](https://gradle.org/release-checksums/)
- [Android Gradle Plugin compatibility](https://developer.android.com/build/releases/about-agp)
- [Xcode command line tools](https://developer.apple.com/documentation/xcode/xcode-command-line-tool-reference)
