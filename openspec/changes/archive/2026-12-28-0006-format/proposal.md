# Proposal

## Why

A project with a `.clang-format` still needs a clang-format of the right version, a list of the files that are its own, and a second program for the files of CMake. Two developers with two versions
change the same lines back and forth. A formatter that is stopped in the middle, or that writes into a link, can damage a file.

## What Changes

- New: `devflow4qt format` formats the C, C++ and CMake files of the project with clang-format and gersemi, in the versions of the tool or of the project.
- New: `devflow4qt format PATH ...` formats only these files and folders, for the hook of a commit and for an agent that has changed a few files. `format --` with an empty list formats nothing.
- A file is formatted only when the project has settings for its formatter. What is left out is named.
- The formatters only give their result. The tool writes it, so that a file is always either the old or the new one.
- `--dry-run` names the files that would change, as far as it can find out.

## Capabilities

### New Capabilities

- `format`: One command that formats the source files of a project.

### Modified Capabilities

- `cli`: "Dry run" keeps commands out of standard output when a command has a result of its own there, as `format` has the paths of the files.

## Impact

- clang-format and gersemi are installed like CMake and Ninja; neither is a dependency of the package. gersemi needs a parser for YAML, whose version the tool names too.
- The tool brings a file with the arguments of the CMake commands of Qt.
- `docs/project-interface.md`: which names of files count, and which settings.
- `docs/todo.md`: what has to be settled before QML can follow.
- The CI formats a sample project.
- `decisions.md` lists what an agent has decided with `docs/goal.md`.

## Not part of this change

- QML. `qmlformat` comes with Qt, and its result depends on the version of Qt: 6.4.2 removes a part of a `pragma`, and all versions that were tried move lines and drop a byte order mark. It needs rules of its own.
- YAML, JSON, TOML and Python. Other programs and hooks format them in any project.
- A status that says whether all files are formatted. `check` does this.
- The hook itself. It comes with `check`.
- Making settings for a project that has none.
