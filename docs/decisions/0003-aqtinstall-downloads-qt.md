---
id: adr-0003
status: accepted
date: 2026-12-26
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
- aqtinstall in the `pyproject.toml` and the lock file of every project: rejected. Every project would have to keep up a
  version that only this tool uses, and could combine it with a version of the tool that was never tried with it.

## Decision Outcome

`setup qt` starts aqtinstall through uv, in an environment of its own and only for a download. The tool chooses the mirror and
hands over settings of its own, so that no file of the user can switch the comparison of checksums off. Only this part knows
aqtinstall, so it can be replaced without a change for the user. A Qt that is already on the computer can be named instead.

The tool names one version of aqtinstall and a point in time, and starts it with `uv tool run`. aqtinstall has more than twenty
dependencies; with the time (`--exclude-newer`) uv takes none that was published later, so a new release of one cannot break a
download. The time ends with `Z`, because uv reads a date alone in the time zone of the computer. A newer aqtinstall comes with
a new version of the tool. Tried with uv 0.11.16: `uv tool run --exclude-newer 2026-12-01T00:00:00Z --from aqtinstall==3.3.0
aqt version` installed 23 packages into the cache of uv.

aqtinstall writes `aqtinstall.log` into the current folder and empties a folder below `HOME`. So it runs in a temporary folder,
which is its `HOME` too.
