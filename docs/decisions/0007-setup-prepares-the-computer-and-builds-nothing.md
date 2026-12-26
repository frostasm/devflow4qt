---
id: adr-0007
status: accepted
date: 2026-12-25
decision_makers: owner
recorded_by:
  tool: claude-code
  tool_version: null
  model: claude-opus-5-6
  effort: null
---

# `setup` prepares the computer and builds nothing

## Context and Problem Statement

The first step in a fresh clone changes the computer. Should it also build the project and run the tests, to show that
everything works?

## Considered Options

- **`setup` only prepares, and names `uv run devflow4qt test` as the next step**: chosen by the owner.
- `setup` ends with a build and the tests: rejected by the owner. It takes long and mixes errors in the code with those of
  the computer.

## Decision Outcome

`setup` shows a plan and asks once before it changes anything. Only its part `system` uses administrator rights. With `--yes`
it does so only when this part is named.
