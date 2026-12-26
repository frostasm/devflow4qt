---
id: adr-0010
status: accepted
date: 2026-12-25
decision_makers: owner
recorded_by:
  tool: claude-code
  tool_version: null
  model: claude-opus-5-6
  effort: null
---

# aqtinstall downloads Qt, through its command line

## Context and Problem Statement

The official installer needs an account, and the packages of Ubuntu are often older than a project needs.

## Considered Options

- **aqtinstall as a program in an exact version**: chosen by the owner. It is the usual tool for this, works without an
  account, and compares every archive with the checksum of the official server.
- A loader of our own: tried and rejected. It is more code for mirrors, repetitions and archives than it is worth.
- The Python code of aqtinstall: rejected. It documents no interface for Python, and the tool would need its dependencies.

## Decision Outcome

`setup qt` starts aqtinstall through uv, in an environment of its own and only for a download. The tool chooses the mirror and
hands over settings of its own, so that no file of the user can switch the comparison of checksums off. Only this part knows
aqtinstall, so it can be replaced without a change for the user. A Qt that is already on the computer can be named instead.
