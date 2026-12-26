---
id: adr-0002
status: accepted
date: 2026-12-26
decision_makers: owner
recorded_by:
  tool: claude-code
  tool_version: null
  model: claude-opus-5-6
  effort: null
---

# A project names the version of the tool and starts it with `uv run devflow4qt`

## Context and Problem Statement

Everybody who works on a project, and its CI, should run the same version of the tool, without installing it first.

## Considered Options

- **`devflow4qt` in the `pyproject.toml` of the project, started as `uv run devflow4qt COMMAND`**: chosen by the owner. The
  lock file fixes the version, and uv is the only thing that a developer has to install.
- A small file `dev.py` in the root of every project that names the version: rejected by the owner, because this name does not
  suit a tool for all projects.
- One installation for the whole computer (`uv tool install`): rejected. The command is shorter, but computers and CI can
  have different versions.

## Decision Outcome

The documents of a project and the help of the tool name `uv run devflow4qt COMMAND`. It works in every subfolder of the
project. Commit hooks and CI use `uv run --locked devflow4qt COMMAND`.

### Consequences

Tried on 2026-12-26 with uv 0.11.16:

- A start takes about 0.15 seconds, and works offline once uv has loaded the package.
- uv works before the tool does, so what the tool promises begins after this start:
  - The start makes `.venv/` with the tool in it, also for `--help`, `--dry-run` and `doctor`, and before `setup` asks.
  - When uv itself fails, the message and the status are those of uv, usually 2, and no line comes from the tool.
  - When an environment of another project is active, uv warns that it ignores it. `uv run --no-active` does not warn.
- After a change of `pyproject.toml` without `uv lock`, plain `uv run` writes `uv.lock` anew. With `--locked` uv ends with status 2
  instead, so in CI a stale lock file never reaches `check`.
- In a project folder that was renamed uv says "Failed to spawn: `devflow4qt`" and ends with 2, because the start script in
  `.venv/` names the old folder. The documents say what helps: remove `.venv/` and start again.
- In a copied folder the script starts the Python of the original. The tool has to notice that and say the same. When the
  original is gone, uv fails as in a renamed folder.
- uv takes the nearest `pyproject.toml`. From another Python project inside of the project, the tool is started with
  `uv run --project ROOT devflow4qt COMMAND`. This option does not change the current folder, from which the tool looks for the
  project. From outside of the project it is `uv run --directory ROOT devflow4qt COMMAND`; relative paths are then read from
  ROOT.
- A developer of the tool tries a local copy in a project without a change of the project:
  `uv run --with-editable ../devflow4qt devflow4qt COMMAND`.
