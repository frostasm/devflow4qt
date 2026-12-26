---
id: adr-0009
status: accepted
date: 2026-12-25
decision_makers: owner
recorded_by:
  tool: claude-code
  tool_version: null
  model: claude-opus-5-6
  effort: null
---

# A build folder stays with the Qt that it was configured with

## Context and Problem Statement

CMake keeps the Qt that it found first. After a change of the version, files of the old `moc` stay in the folder, even after
`cmake --fresh`, and the build fails with a message that helps nobody (tried with Qt 6.8.3 and 6.10.1).

## Considered Options

- **`build` stops when a new folder would get another Qt, and names the ways out**: chosen by the owner.
- The tool changes the folder to the new Qt by itself: rejected. It throws a good build away without a question.
- The version of Qt in the name of the folder: rejected. The name is fixed before CMake looks for Qt.

## Decision Outcome

The CMake files of a project write `qt-of-this-folder.txt` into the build folder. `build` compares it with the Qt that a new
folder would get and ends with status 1 when they differ. `doctor` names such folders. A build with another Qt goes into a
folder of its own, with plain CMake.
