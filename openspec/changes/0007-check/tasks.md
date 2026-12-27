# Tasks

In every task the tests come first and fail before their code is there. Each scenario gets a test that starts the command and carries its name as a mark. The parts of group 2 have tests of their own for each function; their scenarios pass in group 3, where the parts come together.

## 1. What everything else builds on

- [ ] 1.1 `check_result.py`: the states of a step, its line, the last line, the exit status, the command after a failure. No other module of the change is needed for it
- [ ] 1.2 `checking.py` and `cli.py`: the command with its arguments, which steps a run has, their order, a step that ends with a `ToolError`, `Stopped`. The steps are objects with one interface, and stand-ins in the tests
- [ ] 1.3 `at_once.py`: moved from `formatters.py`, with the number of jobs and a call for each answer in the order of the questions

## 2. The parts, independent of each other: each has files of its own

- [ ] 2.1 `formatting.py`: `look()` for `format`, its dry run and the step `format`
- [ ] 2.2 `check_folders.py`: the lock of `build/check`, which folders may be emptied, emptying; `folder.py` as far as this needs it
- [ ] 2.3 Planted faults in 2.2, in a container
- [ ] 2.4 `build.py`, `build_choice.py`, `cmake_commands.py`: the place and the settings of a build that a command brings along, the look before the first step, going on after an error. `build`, `test` and `run` stay as they are
- [ ] 2.5 `cmake.py`, `sanitizers.py`, `testing.py`: the compiler, targets without the sanitizer for addresses and without `-Werror`, programs of tests, an error of its own for "there is no test"
- [ ] 2.6 `programs.py`, `data/programs.json`, `clang_tidy.py`: the version of clang-tidy, its command line, its settings, the parts of its output
- [ ] 2.7 `sources.py`, `analyzing.py`: the sources with a `.clang-tidy`, the copy of the commands, the header filter, the runs, the findings that count and those that are errors

## 3. The command

- [ ] 3.1 `check_builds.py` and the steps `build`, `test` and `asan`. Scenarios: Build of the daily work, Project without tests, Tests of one build type, Tests that CTest cannot list, Named step without tests, Warning, Computer without a compiler, Warning that Debug does not show, Two warnings, Library of others, Computer with only clang, Older CMake of a project, Test that only passes in Debug, Memory that is lost, Preset without sanitizers, Flags of the project, Library without sanitizers
- [ ] 3.2 Settings of the builds. Scenarios: Option of the project, Preset of the project, Preset that is less strict, Qt of the daily work, Fresh clone in a CI, Qt that was removed, Wrong argument for a build, Warnings that are switched off, Leaks that are switched off; and Jobs of an analyzer in `cli`
- [ ] 3.3 The step `format`, and what git says. Scenarios: File that is not formatted, File that cannot be formatted, One step, Archive without a repository, Computer without git, Git that has gone
- [ ] 3.4 The step `clang-tidy`. Scenarios: Settings above the repository, Nothing to look at, Step that needs a build, Named step without settings, Without the network, Source that is not built, Options of GCC, Unity build, Source that clang does not understand, Finding in a header, Generated code, Headers that the project names, Folder of others, Findings that are no errors, Nothing named as an error, Broken clang-tidy settings, Settings of another step, Misspelled check, Long analysis
- [ ] 3.5 Folders and runs. Scenarios: What an earlier build has left, Results of an earlier run, Link in the place of the folder, Files of somebody else, Other projects in the build, Project with two paths, Folder that two projects share, After an abrupt end, Two at the same time, Stopped check, Work that goes on
- [ ] 3.6 Results. Scenarios: All steps, Project without settings, Two failures, Two steps, Last line of a success, After a failed build, After failed tests, One finding, Finding that is still there, Warning that was corrected, One test
- [ ] 3.7 The dry run and the help. Scenarios: Preview, Warnings of a library

## 4. Documents and wider tests

- [ ] 4.1 `docs/project-interface.md`, `README.md`, `CHANGELOG.md`, the help of `format`
- [ ] 4.2 `tests/check_rules.py`, and a table of PICT with all options, the steps and the states of a project that keeps these rules
- [ ] 4.3 The CI checks a sample project
- [ ] 4.4 Every scenario has its test, the coverage of lines and branches is above 95 %
- [ ] 4.5 Agents that know only `--help` try the command
- [ ] 4.6 The command in both trial projects, with and without `.clang-tidy`
