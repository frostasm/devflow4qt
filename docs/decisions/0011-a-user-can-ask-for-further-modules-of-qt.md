---
id: adr-0011
status: accepted
date: 2026-12-25
decision_makers: owner
recorded_by:
  tool: claude-code
  tool_version: null
  model: claude-opus-5-6
  effort: null
---

# A user can ask `setup` for further modules of Qt

## Context and Problem Statement

`setup qt` installs the modules that the project names in `cmake/Qt.cmake`. A reviewer proposed to leave out the option for
more modules, because the file can be changed instead.

## Considered Options

- **`--qt-modules NAME...` adds modules to those of the project**: chosen by the owner. A console application needs only
  `Core`, so nothing else is installed by default, and whoever wants to try a module does not have to change the project.
- Only the file: rejected by the owner.
- All modules of Qt: rejected. They take several gigabytes.

## Decision Outcome

The names are written as in `cmake/Qt.cmake`, for example `Charts`. The option adds to the modules of the project and never
replaces them.
