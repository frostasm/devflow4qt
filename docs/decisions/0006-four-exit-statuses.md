---
id: adr-0006
status: accepted
date: 2026-12-25
decision_makers: owner
recorded_by:
  tool: claude-code
  tool_version: null
  model: claude-opus-5-6
  effort: null
---

# Four exit statuses for all commands

## Context and Problem Statement

Scripts, CI and AI agents have to tell an error in the code from a computer that lacks something, without reading messages.

## Considered Options

- **0, 1, 2 and 3 with one meaning in every command**: chosen by the owner.
- Only 0 and 1: rejected. An agent would look for an error in the code when Qt is missing.
- A number for every kind of failure: rejected. Nobody would remember them, and each one would be a promise.

## Decision Outcome

| Status | Meaning |
|---|---|
| 0 | everything that was asked for is done |
| 1 | it failed, also when the tool cannot tell whether the code or the computer is the reason |
| 2 | the arguments or the settings of the project are wrong; found before anything is built |
| 3 | something is missing that this command does not bring itself; the output says how to get it |

`run` ends with the status of the program that it has started. The meaning holds once the tool runs. A failure of uv before
that has the status of uv ([adr-0002](0002-a-project-names-the-version-and-starts-uv-run-devflow4qt.md)).
