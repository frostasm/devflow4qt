---
id: adr-0013
status: accepted
date: 2026-12-25
decision_makers: owner
recorded_by:
  tool: claude-code
  tool_version: null
  model: claude-opus-5-6
  effort: null
---

# Linux with GCC comes first

## Context and Problem Statement

Projects shall build on Linux, Windows and macOS. Nobody can test all three from the start.

## Considered Options

- **Design for all three, implement and test Linux on x64 with GCC first**: chosen by the owner.
- Linux only: rejected. A shell script and Linux paths everywhere would have to be replaced later.
- All three at once: rejected. A result that nobody has verified is worse than a clear refusal.

## Decision Outcome

On another system a command that was not tested there says so. `check` ends with status 1 there, and the hook for a push
passes, so that work stays possible. The packages of the system are known for Ubuntu 22.04 and newer. Clang as a compiler,
Windows, macOS and arm64 come later and are not promised for 1.0.0.
