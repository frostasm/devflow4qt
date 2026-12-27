# Proposal

## Why

Starting a program after a change takes three commands, and a path that depends on the project: `build/dev/app`, `build/dev/bin/app` or `build/dev/src/gui/app`. Who forgets the build
starts the old program, and nobody notices. An agent has to search the build folder for the file.

## What Changes

- New: `devflow4qt run` builds the project like `devflow4qt build` and then starts its program. CMake says where it is.
- New: with several programs the user names one: `devflow4qt run NAME`. A program that only tests start does not have to be told apart by hand.
- New: what stands after `--` goes to the program unchanged.
- The program gets the terminal, the current folder, the variables and the signals as if the user had started it alone, and its exit status is that of the command.

## Capabilities

### New Capabilities

- `run`: One command that builds a project and starts a program of it.

### Modified Capabilities

None.

## Impact

- `docs/project-interface.md`: from which programs `run` chooses.
- The CI starts the program of a sample project.
- `decisions.md` lists what an agent has decided with `docs/goal.md`.

## Not part of this change

- Starting a program in a debugger, a profiler or `valgrind`. The printed line can be pasted and extended.
- Programs for another system, such as Android or an emulator.
- An option to start the program without building.
