# Contributing to KoteGuard

Thanks for taking a look. Bug reports, documentation fixes and focused changes are welcome.

## Set up the project

Fork the repository, then clone your fork. You need Python 3.12 or newer and Git.

```sh
git clone https://github.com/YOUR_USERNAME/KoteGuard.git
cd KoteGuard
python -m venv .venv
```

Activate the virtual environment (`source .venv/bin/activate` on macOS/Linux, `.venv\Scripts\Activate.ps1` in Windows PowerShell), then install the development dependencies:

```sh
python -m pip install -e ".[dev]" -c constraints.txt
git switch -c fix/your-change
```

## Before opening a pull request

- Keep the change focused and explain the problem it solves.
- Add a regression test for bug fixes. Use temporary Git repositories for worktree and merge behavior.
- For template changes, keep the source and packaged copies in sync.
- Do not use real signing keys, credentials or private repositories as test fixtures.
- Review generated code yourself, including changes suggested by AI tools.
- Keep documentation consistent with actual behavior. A Git worktree is not an OS sandbox.

Run the same checks as CI:

```sh
python -m ruff check src/ tests/ .github/scripts/
python -m ruff format --check src/ tests/ .github/scripts/
python -m pytest -q --cov=koteguard --cov-fail-under=88
```

Review the [release readiness checklist](RELEASE_CHECKLIST.md) when preparing a release.

If your change affects packaging, build the wheel and check the installed package, not just the source checkout. If you have not tested a platform, say so in the PR.

Push your branch and open a PR against [main](https://github.com/alisen/KoteGuard). Explain what changed, how you tested it and any remaining limitations.

See [open issues](https://github.com/alisen/KoteGuard/issues) for existing work. Report security issues privately using the [security policy](SECURITY.md).
