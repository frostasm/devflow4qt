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
- After a change of `pyproject.toml` without `uv lock`, plain `uv run` writes `uv.lock` anew before the tool starts, so the tool
  cannot prevent that. With `--locked` uv refuses to start instead.
- In a project folder that was renamed uv says "Failed to spawn: `devflow4qt`", because the start script in `.venv/` names the
  old folder. The tool cannot explain this itself. The documents say it: remove `.venv/` and start again.
- In a copied folder the script starts the Python of the original. The tool has to notice that and say the same.
- A developer of the tool tries a local copy in a project without a change of the project:
  `uv run --with-editable ../devflow4qt devflow4qt COMMAND`.
