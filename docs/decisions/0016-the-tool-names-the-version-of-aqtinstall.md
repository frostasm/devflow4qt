---
id: adr-0016
status: proposed
date: 2026-12-26
decision_makers: AI
recorded_by:
  tool: claude-code
  tool_version: null
  model: claude-opus-5-6
  effort: null
---

# The tool, not the project, names the version of aqtinstall

## Context and Problem Statement

aqtinstall is needed only for a download of Qt ([adr-0010](0010-aqtinstall-downloads-qt.md)), but it has more than twenty
dependencies. Who fixes the versions?

## Considered Options

- **The tool names one version of aqtinstall and a point in time, and starts it with `uv tool run`**: chosen. With the time
  (`--exclude-newer`, in UTC) uv takes no dependency that was published later, so a new release of one cannot break a
  download. A project needs nothing for it, and a new version comes with the tool.
- A group in the `pyproject.toml` and the lock file of the project: rejected. Every project would have to keep up a version
  that only this tool uses, and could combine it with a version of the tool that was never tried with it.

## Decision Outcome

Chosen option: the tool names it. Tried with uv 0.11.16: `uv tool run --exclude-newer 2026-12-01 --from aqtinstall==3.3.0 aqt`
installed 23 packages into the cache of uv and changed nothing in the project.
