---
id: adr-0005
status: accepted
date: 2026-12-26
decision_makers: owner
recorded_by:
  tool: claude-code
  tool_version: null
  model: claude-opus-5-6
  effort: null
---

# CMake tells which Qt a project needs

## Context and Problem Statement

`setup` has to know the minimum version and the modules of Qt before Qt is on the computer, and perhaps no compiler either. A
project names them in `find_package(Qt6 ...)`, but its CMake files are a program and not data.

## Considered Options

- **Ask CMake itself**: chosen by the owner. A project stays as it is, and variables, conditions and several files are no problem.
- A file with the version and the modules, which CMake includes and the tool reads as text: rejected by the owner. Every
  project would have to hold it and change its CMake files for it.
- Reading the text of the CMake files: rejected. In a large project the version stayed unknown, because it comes from a JSON
  file, and calls from folders that are not built were collected too.
- Only options of the command: rejected. Every developer and the CI would have to know the right values.

## Decision Outcome

The tool configures the project in a temporary folder with a dependency provider of CMake. It writes down every call for Qt 6,
answers that Qt is there, and puts empty stand-ins in the place of the targets and commands of Qt. A toolchain file pretends a
compiler, so neither Qt nor a compiler has to be there. Another package that is missing is noted, and the question goes on
without it. A user can still set the version, the modules and the place of Qt by hand.

This answer is a first list, made under pretended conditions. It decides what is downloaded, not what a build needs:

1. The stand-in says that it is the version of Qt that the plan is going to use. When the answer leads to another version, the tool
   asks again with that one, because a project can ask for other modules with another version.
2. When this Qt is there, the tool asks again, with the real Qt, and adds what is still missing. This question too goes on without other
   packages.

The tool keeps what a project says: an exact version or a range, and which modules are only optional. The question always uses the
CMake of the tool ([adr-0006](0006-the-tool-names-the-versions-of-its-programs.md)), since dependency providers need version 3.24.

### Consequences

Tried on 2026-12-26 with CMake 3.28.3, without Qt, a compiler and the network:

- The answer came in 0.1 to 1 second. In three projects it was the same as that of a real configuration with Qt 6.10.1.
- A project that stops by itself without a real Qt hides what it asks for after that. The second question found it. With CMake 4.4.5 and
  Qt 6.10.1 it also found a module that a project asks for after a library that is missing.
- When the first question ends early, the tool says what it has found and why it ended, and names `--qt-version` and
  `--qt-modules`. An empty answer does not mean that a project needs no Qt.
- CMake knows only one dependency provider. A project with one of its own, such as that of a package manager, does without it
  during the question, so packages can be missing there.
- Two projects name the version in `qt_standard_project_setup(REQUIRES ...)` and not in `find_package()`. The stand-in for this
  command writes it down too. When a project names no version at all, the plan offers the newest one with long-term support.
- The CMake code of the project runs, and may download something. So the question needs a time limit.
- The names of the commands of Qt are data that goes stale ([adr-0004](0004-what-goes-stale-is-data-in-json-files.md)).
