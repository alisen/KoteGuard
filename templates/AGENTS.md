# AGENTS.md – KoteGuard Agent Guidance

> KoteGuard adds this file when no existing agent guidance is present.
> It provides guidance for AI coding agents operating in this worktree.

## Worktree isolation is not a security sandbox

This session starts in a separate git worktree. Stay within it. It shares Git
metadata with the original project and does not limit filesystem or network access.
Your changes require independent review before merging.

## What You Should Do

1. Read `PLAN.md` carefully before making any changes.
2. Read `WORKSPACE.md` to understand the project structure and conventions.
3. Follow the tasks listed in `PLAN.md` in order.
4. Commit only intended project source changes, using explicit paths. Do not stage
   all files indiscriminately; leave generated documentation and placeholders local.
5. Write clear, descriptive commit messages.

## What You Must NOT Do

- Push to any remote branch.
- Create pull requests.
- Modify `.github/copilot-instructions.md` or `.github/instructions/security.instructions.md`.
- Access credentials or secrets (stubs are provided for reference only).
- Delete or move the `PLAN.md` or `WORKSPACE.md` files.

## Sensitive Files

Recognized missing sensitive files may have placeholders. Tracked sensitive
files can still contain real data. Do not access, stage or use them for signing
or authentication.

## Getting Help

If you are uncertain about a task, leave a comment in the relevant file
explaining what you need clarification on.
