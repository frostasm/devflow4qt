# Proposal

## Why

Building a Qt project takes two commands of CMake, and before them a build folder, a build type and the Qt. The first command is easy to forget after a
change, and the wrong Qt is taken without a word: CMake takes the one of the system, also when a newer one is installed beside it.

## What Changes

- New: `devflow4qt build` with `--preset`, `-D`, `--qt-path`, and the options of every command.
- New: a project without presets gets the builds `dev`, `release` and `asan`.
- New: the tool watches over the Qt of a build folder and says which one was used.

## Capabilities

### New Capabilities

- `build`: One command that configures and builds a project, in the folders that plain CMake uses too.

### Modified Capabilities

None. What holds for every command comes with `0001-add-cli`, whose requirements are implemented together with this change.

## Impact

- `docs/project-interface.md`: every preset of a project can be built, not only those with the names of the tool. `~/Qt` is looked at to name what is there.
  Two points leave the section "Open": a preset with several configurations, and how a Qt is handed over.
- The CI builds sample projects with Qt on Linux, in groups that run at the same time.
- `decisions.md` lists what an agent has decided with `docs/goal.md`.

## Not part of this change

- An option for a single target. The printed command of CMake takes `--target`.
- Build presets, test presets and workflow presets. `--preset` means a configure preset.
- Finding, installing or remembering a Qt for the whole project. That is `setup qt`.
- Windows and macOS (`docs/roadmap.md`).
