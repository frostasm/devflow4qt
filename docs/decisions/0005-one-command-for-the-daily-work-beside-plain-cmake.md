---
id: adr-0005
status: accepted
date: 2026-12-25
decision_makers: owner
recorded_by:
  tool: claude-code
  tool_version: null
  model: claude-opus-5-6
  effort: null
---

# One command for the daily work, beside plain CMake

## Context and Problem Statement

After a clone a developer needs a compiler, Qt with its system libraries, pinned tools and commit hooks, and then several
commands of CMake, CTest and the analyzers. Which of that does the tool take over, and does it replace CMake?

## Considered Options

- **One command with subcommands for the whole way from a fresh clone to a checked and installed project**: chosen by the owner.
- Only the check, with separate scripts for the rest: rejected by the owner. A project that has such a tool should start
  everything through it.
- A build system of its own that hides CMake: rejected. A developer decides whether to use the tool.

## Decision Outcome

The commands are `setup`, `doctor`, `build`, `test`, `run`, `install`, `format` and `check`, and `hook` for the commit hooks.
`setup` has the parts `system`, `tools`, `qt`, `hooks` and `vscode`. All of them belong to version 1.0.0.

Plain CMake, CTest and an editor stay a full way to work: they use the same presets and the same folders, and the tool prints
the commands that it starts. `setup vscode` always adds the same tasks; an option to choose them was taken out again
(owner, 2026-12-25).
