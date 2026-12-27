# AGENTS.md

Notes for coding agents working on `devflow4qt`. `CLAUDE.md` imports this file.
`DEVELOPMENT.md` is the development guide for people and agents alike: follow it.

## Project

- Python package `devflow4qt` in `src/`, distribution `devflow4qt`, managed by uv.
- Command `devflow4qt` (`src/devflow4qt/cli.py`), also runnable as
  `uv run --locked python -m devflow4qt`.
- Python 3.12 or newer; development runs on 3.12.

## Read before a change

- [docs/goal.md](docs/goal.md): what the tool is for, what wins when two things conflict, and how to decide when nothing else says it.
- [docs/decisions/index.md](docs/decisions/index.md): the decisions behind the tool. Those of the owner are binding: do not
  reopen them unless the owner asks.
- [docs/project-interface.md](docs/project-interface.md): what the tool uses of a project.
- [openspec/README.md](openspec/README.md): the requirements, and how a change goes from a proposal to the merge. Write no code
  for a command before its requirements are approved.

## Rules

- At run time the package uses only the Python standard library: `dependencies` in
  `pyproject.toml` stays empty. Tests and development tools may use other packages, in the `dev` dependency group.
- Everything in the repository is in English: code, comments, documentation and commit messages.

## Commit trailers

Trailers stand in the last paragraph of the commit message. An AI agent is named as
`<tool>[:<model>[:<effort>]]`, for example `claude-code:claude-opus-5-6:high`. Leave out a part that
you do not know together with the parts after it; never guess. The hook for messages checks the form of
the trailers, and asks an agent for `Generated-by` when it knows it by a variable of the environment.

- `Generated-by: <agent>` stands in every commit that an AI agent creates, also in a merge and in a
  `fixup!`, where `-m` adds it. Commits that a person writes carry none.
- `AI-reviewed-by: <agent>` stands in every commit that fixes findings of an AI review, one line for
  each reviewer whose findings the commit fixes.
  - It applies to every AI review: a review step of a development workflow as well as a separate
    review by another model or by the same one.
  - A reviewer is an agent that did not write the change: another model, or the same model with a
    fresh context (a subagent or a separate session). An author who checks their own work, a linter
    and a test are not reviewers.
  - Take the model and the effort from the review report or from the parameters of its launch, not
    from the plan.
  - Commit the fixes apart from other changes. The trailer of such a commit says who found the
    problems. It does not say that the fix was reviewed.
  - A review that led to no fix, because it found nothing or its findings were rejected, is named in
    the merge commit of the branch into `main`. Merge with `--no-ff`, so that this commit exists.
- `Reviewed-by: <name> <email>` is only for people. Add it only when that person says that they
  reviewed the change; a consent to merge is not a review. Without this trailer no person is known
  to have reviewed the change.

## Commands

- Set up or refresh the environment: `uv sync --locked`.
- Full check: `uv run --locked scripts/check.py`, or the equivalent `./scripts/check`; it
  changes neither code nor `uv.lock`.
- Tests: `uv run --locked pytest` (single tests with `-k`).
- Any other tool of the project: `uv run --locked <tool>`.
