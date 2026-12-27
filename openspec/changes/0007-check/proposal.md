# Proposal

## Why

Before a developer hands on a change, or a CI accepts it, somebody wants to know whether the form is right, whether GCC has something to say, whether the tests pass without `Q_ASSERT` and with it, and whether one of them reads
memory that is not its own. Today these are five commands with folders and options that everybody has to remember. A run in the folder of the daily work can also pass by mistake, because something
from an earlier build is still there.

## What Changes

- New: `devflow4qt check` runs the steps `format`, `build`, `test`, `asan` and `clang-tidy`, as far as the project switches them on, and says what has passed, what has failed and what nobody has looked at.
- New: `devflow4qt check STEP...` runs only these steps, and what they need.
- `check` changes no source file, and builds in empty folders of its own below `build/check`.
- One failure does not hide the others: the other steps still run, but after a failed build nothing else is built or tested.
- After a failure there is one command for the rest, and a short one for each source with findings and for the failed tests.
- clang-tidy becomes a program of the tool, in its version or in that of the project.
- `--jobs` counts for clang-tidy too.

## Capabilities

### New Capabilities

- `check`: One command that runs the checks which a project switches on, and says what came out.

### Modified Capabilities

- `cli`: "Number of jobs" counts for clang-tidy.
- `build`: "Folders that are not used" and "Commands that remove a folder" say that `check` uses and empties the folders that are reserved for it.

## Impact

- `docs/project-interface.md`: which settings switch a step on, what `check` builds with, and what is not there yet.
- `docs/todo.md`: the ideas of the next section that somebody could want.
- `docs/roadmap.md`, `openspec/README.md`, `openspec/config.yaml`: `hook` becomes a change of its own, after `check`.
- clang-tidy is installed like clang-format. It is no dependency of the package.
- The CI checks a sample project.
- `decisions.md` lists what an agent has decided with `docs/goal.md`.

## Not part of this change

- The hooks. The hook for a commit starts `format`, and that for a push looks with clang-tidy at the changed lines of a pushed commit, which needs a copy of this commit. Both come next, in a change of their own.
- A hook for the message of a commit, and the spelling with `typos`: the owner has put them off. Neither has to do with Qt, and other hooks do both.
- `qmllint`: the same warning has another exit status in Qt 6.4.2 than in 6.8.3, and QML is not formatted yet either. It should come first when somebody misses a step.
- A limit for the lines that tests cover. It needs a third build, and neither trial project has such a limit.
- A notice when the project names another version of the tool.
