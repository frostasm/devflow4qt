# Tasks

In every task the tests come first and fail before their code is there. Each scenario gets a test that starts the command and carries its name as a mark; it belongs to the task whose code makes it pass.

## 1. What is there to build on

- [x] 1.1 `Model.programs` in `cmake.py`, also for a target without a file
- [x] 1.2 `Steps.targets()` in `build.make()`, and the targets in `build_command()` before the options for Ninja; the commands of `build` and `test` stay as they are
- [x] 1.3 One place for similar names and for lists of at most ten
- [x] 1.4 `scripts/check_scenarios.py --change` with requirements that a change replaces

## 2. The process becomes the program

- [x] 2.1 A fixture that runs the tool as a process of its own, a program in C that tells how it was started, and coverage up to `execve()`
- [x] 2.2 Standard output that is kept for the program, with a full disk and a reader that has gone, and `Output.short`
- [x] 2.3 `process.become()`: signals, mask, streams, variables, open files, and everything back after each failure
- [x] 2.4 Planted faults in 2.2 and 2.3, in a container

## 3. The command

- [x] 3.1 `running.py` with the options of `build` starts the only program of a project. Scenarios: Only program, Another name of the file, Program outside of the default target, Plugin of the project, Error in the code, Status
- [x] 3.2 The choice and its messages. Scenarios: Several programs, Misspelled name, Only a library
- [x] 3.3 What stands after `--`, and offered commands. Scenarios: Arguments, Arguments without a name, Forgotten dashes, Another Qt
- [x] 3.4 The printed line, in the folder of the project and in another one, and the details. Scenario of `cli`: Status and duration, for the program
- [x] 3.5 The dry run, also before CMake is installed. Scenarios: Known program, New clone
- [x] 3.6 The help and its examples. Scenario: Help

## 4. The program as if it was started alone

- [x] 4.1 Scenarios: Folder and variables, File of the shell, Questions of the program
- [x] 4.2 Scenarios: Ctrl-C, Request to terminate, Reader that has gone, Stopped before the start, Build beside the program
- [x] 4.3 Scenarios: Crash, File that the system refuses, Output into a file, Errors into a file

## 5. Documents and wider tests

- [x] 5.1 `docs/project-interface.md`, `README.md`, `CHANGELOG.md`
- [x] 5.2 A table of PICT with all options, and the general rules with a program that has started
- [x] 5.3 A sample project in the CI whose program is started, one with a window
- [x] 5.4 Every scenario has its test, the coverage of lines and branches is above 95 %
