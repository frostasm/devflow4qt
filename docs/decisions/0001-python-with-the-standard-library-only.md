---
id: adr-0001
status: accepted
date: 2026-12-26
decision_makers: owner
recorded_by:
  tool: claude-code
  tool_version: null
  model: claude-opus-5-6
  effort: null
---

# Python 3.12 or newer, with the standard library only

## Context and Problem Statement

The tool has to run on Linux and later on Windows and macOS, and has to start fast in every project.

## Considered Options

- **Python with nothing but its standard library at run time**: chosen by the owner. `argparse`, `json`, `subprocess` and
  `pathlib` are enough, and nothing in the lock file of a project comes from the tool but the tool itself.
- A shell script: rejected by the owner, because it does not run on Windows.
- A library for the command line, such as Typer: rejected. Its dependencies would be in the environment of every project.

## Decision Outcome

`dependencies` in `pyproject.toml` stays empty. Tests and the tools for the development of this repository may use other
packages; those are in the dependency group `dev`. A program that a command needs is started as a program and never imported.
