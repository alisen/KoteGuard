# KoteGuard

![KoteGuard: Plan. Isolate. Review.](https://raw.githubusercontent.com/alisen/KoteGuard/main/koteguard.png)

A CLI for planning, running and reviewing AI-assisted changes in Android and iOS repositories.

I started KoteGuard to make working with coding agents on mobile projects easier to review. Instead of giving an agent my current checkout, I give it a separate Git worktree, a written plan and a clear point at which I decide whether to accept the result.

[PyPI](https://pypi.org/project/koteguard/) · [Releases](https://github.com/alisen/KoteGuard/releases) · [Source](https://github.com/alisen/KoteGuard)

## Getting started

You need Python 3.12+ and Git. Android Studio, Xcode and GitHub Copilot CLI are optional, depending on how you work.

```sh
pipx install --pip-args=--pre koteguard
# or: python -m pip install --pre koteguard
```

KoteGuard is still in alpha. See [releases](https://github.com/alisen/KoteGuard/releases) for the latest published version. The current development version can be tested from source using the instructions below.

From an existing Git repository:

```sh
kote init     # optional: set local defaults
kote prep
kote status
```

`kote prep` detects the project, asks for a plan and creates a separate worktree after you approve it. Keep the session ID shown by the command.

Run your agent in that worktree. If you use GitHub Copilot CLI, `kote cli <session-id>` prints the command. For another agent, choose `kote prep --agent-mode none` and start it yourself in the worktree.

Review the changes, run the project's own tests, and commit only the files you intend to keep. Then, from the original project:

```sh
kote cleanup <session-id> --accept
```

Stop the agent before cleanup. KoteGuard checks the recorded base branch, the worktree and the plan before merging. It won't silently discard uncommitted changes or delete a worktree after a failed merge. If the check fails, the session is retained so you can resolve the problem and retry. Generated local session files are archived separately.

If Git reports that merging succeeded but cleanup failed, your committed changes are already in the base branch. Close the agent or any program using the worktree and inspect `git worktree list` and `git branch`. If Git already removed the worktree registration, recreate the worktree from the retained session branch with `git worktree add <original-worktree-path> <session-branch>` before retrying. Do not delete the session branch or overwrite local files to force cleanup.

To intentionally throw away an agent session, use `kote cleanup <session-id> --discard`. This removes that worktree and its changes, so review it first.

## What it does

- Creates a per-session branch and Git worktree, without modifying tracked files in your active checkout.
- Prepares `PLAN.md`, `TASK.md` and developer guidance for the agent.
- Detects Android and iOS projects and suggests relevant mobile development skills.
- Supports Copilot CLI and IDE workflows, or lets you bring your own agent. Windows commands use PowerShell.
- Checks the plan and committed file changes before acceptance and archives a local report.

Peer review, a successful build and tests are still your responsibility. KoteGuard's plan checks do not prove that the implementation is correct.

## Important limits

A Git worktree separates working directories; it is not an operating-system sandbox.

KoteGuard can create placeholders for known local configuration and signing files that are absent from the worktree. It does not protect secrets already tracked in Git, credentials in your environment, or files outside the worktree. The Copilot command includes restrictions for a few Git operations, but those are not a security boundary.

Use your agent's actual sandbox and appropriate permissions when handling sensitive repositories. Do not rely on KoteGuard alone to protect production credentials or restrict network access.

For sessions created by older releases that don't store the source branch and commit, review and merge manually rather than forcing acceptance. `--force` overrides plan validation errors only, not the Git safety checks.

## Android and iOS

KoteGuard bundles a snapshot of Android development guides from [android/skills](https://github.com/android/skills), along with SwiftUI, Swift concurrency and XCTest guidance. Android guides are flattened Markdown files. Linked resources and scripts may not be included. See the [upstream content notice](https://github.com/alisen/KoteGuard/blob/main/templates/android-skills/README.md).

```sh
kote android skills
kote android update
kote ios skills
```

Use `kote prep --android-first` to select Android guides. Detected iOS guides are included in the session. Guides are copied as local reference files; review them before use.

Google also provides an [Android CLI](https://developer.android.com/tools/agents/android-cli) for current skills and Android development tools. Prefer the upstream tool for full skills, supporting resources and device operations.

## Development

```sh
git clone https://github.com/alisen/KoteGuard.git
cd KoteGuard
python -m venv .venv
# Activate the virtual environment for your shell.
python -m pip install -e ".[dev]" -c constraints.txt
python -m pytest
```

Run `kote --help` for the full command reference. CI also installs the built wheel and source distribution in clean environments, then exercises the real Git workflow with a local test agent on Linux, Windows and macOS. This does not call a live LLM or launch a mobile IDE. The current release candidate has been tested on Linux with Python 3.12 and Windows with Python 3.14; live Copilot sessions and macOS end-to-end workflows still need verification. Bug reports and focused contributions are welcome. For security concerns, see the [security policy](https://github.com/alisen/KoteGuard/security/policy).

KoteGuard is MIT-licensed. Bundled upstream Android skill content retains its Apache 2.0 license and attribution.
