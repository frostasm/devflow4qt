# AGENTS.md

Notes for coding agents working on `devflow4qt`. `CLAUDE.md` imports this file.
`DEVELOPMENT.md` is the development guide for people and agents alike: follow it.

## Project

- Python package `devflow4qt` in `src/`, distribution `devflow4qt`, managed by uv.
- Command `devflow4qt` (`src/devflow4qt/cli.py`), also runnable as
  `uv run --locked python -m devflow4qt`.
- Python 3.12 or newer; development runs on 3.12.

## Rules

- At run time the package uses only the Python standard library: `dependencies` in
  `pyproject.toml` stays empty. Development tools go to the `dev` dependency group.
- Everything in the repository is in English: code, comments, documentation and commit messages.
- Every commit that an AI agent creates ends with the trailer
  `Generated-by: <tool>[:<model>[:<effort>]]`, for example
  `Generated-by: claude-code:claude-opus-5-6:high`. Leave out a part that you do not know together
  with the parts after it; never guess. Commits that a person writes carry none.

## Commands

- Set up or refresh the environment: `uv sync --locked`.
- Full check: `uv run --locked scripts/check.py`, or the equivalent `./scripts/check`; it
  changes neither code nor `uv.lock`.
- Tests: `uv run --locked pytest` (single tests with `-k`).
- Any other tool of the project: `uv run --locked <tool>`.
