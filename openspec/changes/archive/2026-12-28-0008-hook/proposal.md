# Proposal

## Why

Wrong form and errors that clang-tidy could name are cheapest to correct before others see them. Today a developer has to think of `devflow4qt format` before each commit and of `devflow4qt check clang-tidy` before each push, and the second one builds the
whole project for a change of one line. git can start both, but a hook that looks at the whole project is switched off after a week.

## What Changes

- New: `.pre-commit-hooks.yaml` in this repository, so that a project takes two hooks from the tool with prek or pre-commit: `devflow4qt-format` for a commit and `devflow4qt-pre-push` for a push.
- New: `devflow4qt hook pre-push` looks with clang-tidy at the C and C++ lines that a push brings, and refuses the push for findings that are errors. Nothing is built but what the targets of these sources need before they are compiled, in the folder `build/pre-push`.
- A user can start it by hand, also before a commit.
- Both change nothing for a project that does not name them.

## Capabilities

### New Capabilities

- `hook`: The hooks of git that a project takes from the tool.

### Modified Capabilities

- `check`: shows findings in a header of the project also when the project precompiles it. The hook uses the same code, and the review of it has found the gap.

## Impact

- `docs/project-interface.md`, "Commit hooks": what a project writes, and what the hooks need (uv in `PATH`, Python 3.12 for pre-commit).
- `README.md`: a section about the hooks.
- The CI takes both hooks from this repository into a sample project.
- `decisions.md` lists what an agent has decided with `docs/goal.md`.

## Not part of this change

- Installing the hooks into a clone: `setup hooks`, version 0.2.0. Until then `prek install` does it.
- A check of a commit that is not the one of the work tree, such as another branch: the hook refuses the push. A copy of the pushed commit could be looked at, but it needs much code around git.
- A hook for the message of a commit: the owner has put it off.
- A start from `.git/hooks` without prek or pre-commit.
