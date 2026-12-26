---
id: adr-0008
status: accepted
date: 2026-12-25
decision_makers: owner
recorded_by:
  tool: claude-code
  tool_version: null
  model: claude-opus-5-6
  effort: null
---

# Builds and the usual installation are in `build/`

## Context and Problem Statement

Developers, editors and the tool need the same places, and some want the builds outside of the project.

## Considered Options

- **`build/<preset>` and `build/install`, moved together by one line, `BUILD_ROOT` in the preset `base`**: chosen by the owner.
- An option or a setting of the tool for the place: rejected. Plain CMake and the editor would use another folder.
- `dist/` or `install/` in the root of the project: rejected. One more folder that git, the formatters and the spelling
  check have to leave out.

## Decision Outcome

`BUILD_ROOT` is in the environment of the preset `base` in `CMakePresets.json`, and `binaryDir` and `installDir` follow from it.
It is `build` in the project or a folder outside of it. `build/install` belongs to the tool, which makes it anew every time.

A folder outside of the project can hold files of somebody else, or be shared by mistake. There the tool notes the path of
the project in each folder that it makes. It empties or removes only a folder with this note, and leaves every other one as
it is.
