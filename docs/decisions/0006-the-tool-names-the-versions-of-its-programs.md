---
id: adr-0006
status: accepted
date: 2026-12-26
decision_makers: owner
recorded_by:
  tool: claude-code
  tool_version: null
  model: claude-opus-5-6
  effort: null
---

# The tool names the versions of the programs that it starts

## Context and Problem Statement

The tool starts CMake, Ninja, the formatters and the analyzers. The same version everywhere gives the same result everywhere.
Who names the versions?

## Considered Options

- **The tool, and a project can name its own**: chosen by the owner. A project works with the tool without a file for it, and a
  version of the tool always brings the same programs.
- Only the project, in its `pyproject.toml`: rejected. A project would need this file before the first command works.
- The programs of the system: rejected. Their versions differ from computer to computer.

## Decision Outcome

The versions are data of the tool ([adr-0004](0004-what-goes-stale-is-data-in-json-files.md)). uv installs them into
the folder of data of the tool, each program in each version into a folder of its own (owner, 2026-12-26), so that projects share what is the same. The cache of uv is not the place for them: a
build folder remembers the paths of its CMake and Ninja, and a cache can be emptied at any time.

A version in the group `dev` of the `pyproject.toml` of a project wins when its `uv.lock` fixes it. The tool never writes this file.
These programs go into the folder of data too, and not into the `.venv/` of the project. That one belongs to the developers. Its
programs stop working when the folder of the project is renamed, and a plain `uv sync` removes them when `dev` is not one of the
default groups (tried with uv 0.11.16).

A project cannot name the version of two programs: the CMake that asks for the needs of Qt
([adr-0005](0005-cmake-tells-which-qt-a-project-needs.md)), and aqtinstall ([adr-0003](0003-aqtinstall-downloads-qt.md)). aqtinstall is also the
only one that uv keeps in its cache, because nothing needs it after a download.

### Consequences

- A new version of the tool can bring a new clang-tidy with new findings. A project that does not want this names its own version.
- CMake 4 refuses `cmake_minimum_required` with a version below 3.5, which old code of others in a project can still have. A range that
  ends higher, such as `3.4...3.20`, is accepted (tried with 4.4.5). A project that is refused names an older CMake, or sets
  `CMAKE_POLICY_VERSION_MINIMUM` to 3.5.
