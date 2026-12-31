# Security policy

## Supported versions

KoteGuard is in alpha. The latest release is the supported version. See [GitHub releases](https://github.com/alisen/KoteGuard/releases) for what is available to install.

| Version | Supported |
|---------|-----------|
| 1.0.0a7 (latest) | ✅ |
| < 1.0.0a7 | ❌ |

## Scope and limits

KoteGuard prepares a separate Git worktree and performs Git-state checks before acceptance. Plan warnings are advisory; it does not enforce requirement coverage or a file allowlist, and it cannot verify that the agent follows the plan. It is not an operating-system sandbox. Worktrees share Git metadata, and the tool does not enforce filesystem, process or network restrictions.

Missing local signing or configuration files may have placeholders. Files already tracked in Git, environment variables and credentials accessible to the agent are not protected by those placeholders. Copilot CLI deny-tool flags are not a security boundary.

Use your agent's sandbox, least-privilege permissions and appropriate secret management. Review changes and run your own tests before merging. Do not rely on KoteGuard to protect production credentials or restrict access to files outside the worktree.

## Reporting a vulnerability

Please do not report an exploitable vulnerability in a public issue or PR.

Use [GitHub Private Vulnerability Reporting](https://github.com/alisen/KoteGuard/security/advisories/new) or email [hello@koteguard.com](mailto:hello@koteguard.com).

Include:

- The affected KoteGuard version and operating system.
- A minimal reproduction using a disposable repository and dummy credentials.
- What you expected, what actually happened and the potential impact.
- A suggested mitigation, if you have one.

Do not attach real credentials, signing files or confidential project data.

I prioritize issues that could expose credentials, lose work or compromise the integrity of a repository. I review reports as time permits; there is no guaranteed response time for this alpha project.
