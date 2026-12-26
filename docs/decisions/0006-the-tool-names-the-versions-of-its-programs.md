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

The versions are data of the tool ([adr-0004](0004-what-goes-stale-is-data-in-json-files.md)), and uv brings the programs. A version in
the group `dev` of the `pyproject.toml` of a project wins.

### Consequences

A new version of the tool can bring a new clang-tidy with new findings. A project that does not want this names its own version.
