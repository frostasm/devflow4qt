---
id: adr-0012
status: accepted
date: 2026-12-25
decision_makers: owner
recorded_by:
  tool: claude-code
  tool_version: null
  model: claude-opus-5-6
  effort: null
---

# What goes stale is data in JSON files

## Context and Problem Statement

Which package of Ubuntu brings a library, which modules a version of Qt has, and which mirrors work changes without a change
of the tool.

## Considered Options

- **JSON files in the package, written by a script of this repository and proved in containers**: chosen by the owner. The code
  stays simple, and Python reads JSON without a dependency.
- Tables in the Python code: rejected. Every new version of Ubuntu or Qt would be a change of code.
- YAML: rejected. Python cannot read it without a dependency.

## Decision Outcome

A set of packages is named by the system with its version, the architecture, the minor version of Qt and the modules. Without
data for one of them the tool says so and guesses nothing.
