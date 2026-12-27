# Proposal

## Why

Starting a program after a change takes three commands, and a path that depends on the project: `build/dev/app`, `build/dev/bin/app` or `build/dev/src/gui/app`. Who forgets the build
starts the old program, and nobody notices. An agent has to search the build folder for the file.

## What Changes

- New: `devflow4qt run` builds the project like `devflow4qt build` and then starts its program. CMake says where it is.
- New: with several programs the user names one: `devflow4qt run NAME`. The only one that the project installs needs no name, so the programs of the tests do not stand in the way.
- New: what stands after `--` goes to the program unchanged.
- The program gets the terminal, the current folder, the variables and the signals as if the user had started it alone, and its exit status is that of the command.

## Capabilities

### New Capabilities

- `run`: One command that builds a project and starts a program of it.

### Modified Capabilities

- `cli`: "Details of a run" makes an exception for the program of the project: nobody tells its status and duration afterwards.

## Impact

- `docs/project-interface.md`: which programs `run` knows, and which one it takes without a name.
- The CI starts the program of a sample project.
- `decisions.md` lists what an agent has decided with `docs/goal.md`.

## Not part of this change

- Starting a program in a debugger, a profiler or `valgrind`. The printed command can be pasted and extended.
- Programs for another system, such as Android or an emulator.
- Options to start without building, for another current folder or for variables of the program: the shell has all of them.
