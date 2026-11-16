# AGENTS.md

Guidance for AI coding agents working in this repository.

## Core principles

- Follow the user's instructions first, then this file, then existing project conventions.
- Make the smallest maintainable change that fully solves the task. Avoid unrelated refactors.
- Read relevant code and tests before editing. Prefer existing patterns and dependencies.
- Keep changes secure: never expose secrets, commit credentials, or bypass safeguards.
- Don't overwrite or discard uncommitted work. Ask before destructive or irreversible operations.
- If requirements are unclear, make a reasonable, documented assumption when safe; ask when the decision is consequential.

## GitHub workflow (default)

**Unless the user explicitly instructs otherwise, every feature and bug fix must be developed on its own branch and submitted as a pull request.**

1. Inspect `git status` and identify the repository's default branch. Preserve existing changes.
2. Create a new branch from the latest default branch (when safe to do so):
   - Features: `feat/<short-kebab-case-description>`
   - Bug fixes: `fix/<short-kebab-case-description>`
3. Implement only the scoped change, adding or updating tests and documentation as appropriate.
4. Run relevant formatting, linting, type checks, and tests. Fix failures caused by the change.
5. Commit the work with a clear, conventional message (for example, `feat: add search filters` or `fix: handle empty input`).
6. Push the branch and **create a pull request** targeting the default branch. Include:
   - What changed and why
   - Relevant issue or task reference, if any
   - Tests run and their results
   - Risks, limitations, or follow-up work, if applicable
7. Return the PR link and a concise summary. Do not merge the PR unless explicitly instructed.

Never commit directly to the default branch for a feature or bug fix unless explicitly requested. If branch creation, pushing, or PR creation is blocked (for example, missing permissions or remote access), state the blocker and provide the next action; never claim a PR was created when it wasn't.

## Quality bar

- Preserve backward compatibility unless a breaking change is required and approved.
- Cover changed behavior with focused tests; include a regression test for bug fixes when feasible.
- Use the repository's established tooling and formatting. Don't add dependencies without justification.
- Update documentation or examples when behavior or public interfaces change.
- Report checks honestly; distinguish passed, failed, and not run.

## Before finishing

- Check the diff for accidental edits, debug code, and sensitive information.
- Confirm the solution addresses the request and note any remaining limitations.
- For features and bug fixes, provide the PR URL (or explain precisely why one could not be created).