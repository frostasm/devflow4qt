# Tasks

In every task the tests come first and fail before their code is there. Each scenario gets a test that starts the command and carries its name as a mark. The parts of the groups 1 and 2 have tests of their own for each function; their scenarios pass in group 3, where the parts come together.

## 1. Cuts through what is there; `build`, `test`, `run` and `format` stay as they are

- [x] 1.1 `build.py`, `build_choice.py`, `folder.py`: `make()` in three parts, a build that a command brings along, its place, its lock
- [x] 1.2 `cmake_commands.py`, `sanitizers.py`: defaults below the preset and `-D`, the compiler, options for Ninja and Make
- [x] 1.3 `process.py`: variables of the caller that do not count, a lock for `ask_bytes()`
- [x] 1.4 `at_once.py`: the number of jobs, a call for each answer in the order of the questions, one while it waits
- [x] 1.5 `formatting.py`, `sources.py`: choosing, looking at the settings and formatting as operations of one object; errors of their own for "no settings" and "no repository"; settings files without git; sources with a `.clang-tidy`
- [x] 1.6 `check_result.py`: the states of a step, its line, the last line, the exit status, the command after a failure
- [x] 1.7 `programs.py`, `data/programs.json`: clang-tidy, its version from `uv.lock`, the oldest one

## 2. The parts, independent of each other: each has files of its own

- [x] 2.1 `check_folders.py`: the lock of `build/check`, whose folder it is, what may not be in it, emptying
- [x] 2.2 Planted faults in 2.1 and in 1.3, in a container
- [x] 2.3 `testing.py`, `testing_result.py`, `ctest.py`: the chosen tests apart from the arguments, the result as data, the commands of the tests
- [x] 2.4 `cmake.py`, `sanitizers.py`: the compilers, targets without the sanitizer for addresses and without `-Werror`, programs of targets
- [x] 2.5 `compile_commands.py`: the entries that count, unity builds, the copy for clang-tidy
- [x] 2.6 `clang_tidy.py`: its settings, the options that it refuses, the parts of its output
- [x] 2.7 `check_files.py`: the files of the project before and after a run

## 3. The command

- [x] 3.1 `checking.py` and `cli.py`: the arguments, which steps a run has, the order of a run with the step `format`. Scenarios: File that is not formatted, File that cannot be formatted, One step, Named step without settings, Two steps, Archive without a repository, Computer without git
- [x] 3.2 `check_builds.py`, the step `build` and its settings. Scenarios: Build of the daily work, Warning, Computer without a compiler, Warning that Debug does not show, Two warnings, Library of others, Computer with only clang, Older CMake of a project, Option of the project, Preset of the project, Preset that is less strict, Wrong argument for a build, Warnings that are switched off, Warning that was corrected
- [x] 3.3 The Qt of the builds. Scenarios: Qt of the daily work, Fresh clone in a CI, Qt that was removed
- [x] 3.4 The steps `test` and `asan`. Scenarios: Project without tests, Tests of one build type, Tests that CTest cannot list, Named step without tests, Test that only passes in Debug, Memory that is lost, Preset without sanitizers, Flags of the project, Library without sanitizers, Leaks that are switched off, After failed tests, One test
- [x] 3.5 `analyzing.py`, the step `clang-tidy`: which sources and commands. Scenarios: Settings above the repository, Nothing to look at, Step that needs a build, Without the network, Source that is not built, Options of GCC, Precompiled header, Unity build, Source that clang does not understand, Broken clang-tidy settings, Settings of another step, Misspelled check; and Jobs of an analyzer in `cli`
- [x] 3.6 Its findings. Scenarios: Finding in a header, Generated code, Headers that the project names, Folder of others, Findings that are no errors, Nothing named as an error, Long analysis, One finding, Finding that is still there
- [x] 3.7 Folders and runs. Scenarios: What an earlier build has left, Results of an earlier run, Link in the place of the folder, Files of somebody else, Other projects in the build, Project with two paths, Build of somebody else at this place, Folder that two projects share, After an abrupt end, Git that has gone, Two at the same time, Programs that are still running, Stopped check, Work that goes on
- [x] 3.8 All steps together. Scenarios: All steps, Project without settings, Two failures, Last line of a success, After a failed build
- [x] 3.9 The dry run and the help. Scenarios: Preview, Preview with files of somebody else, Warnings of a library

## 4. Documents and wider tests

- [x] 4.1 `docs/project-interface.md`, `README.md`, `CHANGELOG.md`, the overview of the tool, which says that it removes no build folder, the help of `format` and of `--jobs`
- [x] 4.2 `tests/check_rules.py`, and a table of PICT with all options, the steps and the states of a project that keeps these rules
- [x] 4.3 The CI checks a sample project
- [ ] 4.4 Every scenario has its test, the coverage of lines and branches is above 95 %
- [x] 4.5 Agents that know only `--help` try the command
- [ ] 4.6 The command in both trial projects, with and without `.clang-tidy`
