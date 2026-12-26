---
id: adr-0003
status: proposed
date: 2026-12-26
decision_makers: AI
recorded_by:
  tool: claude-code
  tool_version: null
  model: claude-opus-5-6
  effort: null
---

# The tool has a dependency group of its own in a project

## Context and Problem Statement

`uv run` installs the default groups of a project before it starts anything. With the tool in the group `dev`, beside CMake,
clang-tidy and the other pinned tools, even `--help` in a fresh clone would first load hundreds of megabytes, and `setup`
would have nothing left to ask about.

## Considered Options

- **A group `flow` that holds only `devflow4qt`, with `default-groups = ["flow"]` in `[tool.uv]`**: chosen. In a fresh clone
  the first `uv run devflow4qt --help` took 0.3 seconds and installed one package. The tool installs the group `dev` itself.
- The tool in the group `dev`: rejected for the reason above.
- No default group, and `uv run --group flow devflow4qt`: rejected, too long for daily use.

## Decision Outcome

Chosen option: the group `flow`. The tool installs the pinned tools with `uv sync --locked --inexact --group dev`; a later
`uv run` leaves them in place (tried with uv 0.11.16).

### Consequences

- Without the tool a developer writes `uv run --group dev cmake --preset dev`, at least the first time.
- A plain `uv sync` removes the pinned tools, because they are in no default group. The next command of the tool that needs
  them installs them again. A commit hook does not go through the tool and may no longer find prek:
  `uv run devflow4qt setup tools` brings it back.
- Whatever starts a pinned tool without this tool, such as a commit hook, names the group: `uv run --locked --group dev TOOL`.
  Without the group a program of the same name from the system would run after a plain `uv sync`, without a message.
