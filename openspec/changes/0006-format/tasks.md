# Tasks

In every task the tests come first and fail before their code is there. Each scenario gets a test that starts the command and carries its name as a mark. The parts of group 2 have tests of their own for each function; their scenarios pass in group 3, where the parts come together.

## 1. What everything else builds on

- [x] 1.1 The command in `cli.py` with its options, `--` with an empty list, no `--jobs`, its kept standard output and the help of `--dry-run`; `formatting.py` for an empty list. Scenario: Empty list
- [x] 1.2 `ask_bytes()`, the error for no answer, `Output.result()`
- [x] 1.3 `formatters.py`: the shared types, `at_once()` with a signal, a program that cannot start and one that gives no answer
- [x] 1.4 `programs.py`: the versions of the tool for clang-format and gersemi, and how gersemi starts; a fixture with both for the tests

## 2. The parts, independent of each other: each has files of its own

- [ ] 2.1 `sources.py`: files of git, named paths, without git, what is left out, settings and groups
- [ ] 2.2 `programs.py`: versions of both from `uv.lock`, the oldest versions
- [ ] 2.3 `clang_format.py`: settings, results, refused and ignored files, a header with Objective-C, a name that begins with `@`
- [ ] 2.4 `gersemi.py` and `gersemi_settings.py`: settings, copies, a run that fails, messages, unknown commands
- [ ] 2.5 `replacing.py`: why not, replace; access lists, a protected folder, a second name, a full disk, a file that changes meanwhile, also there and back
- [ ] 2.6 Planted faults in 2.5, in a container
- [ ] 2.7 `scripts/qt_commands.py`, `data/qt_commands.json` and `qt_definitions.py`

## 3. The command

- [ ] 3.0 `formatting.py`: the order of a run
- [ ] 3.1 Which files. Scenarios: New and generated files, Build folder that git does not ignore, Submodule, Unusual names, Hook in a worktree, Removed file, Files of a commit, Folder, Misspelled path, Link to a folder of somebody else, Archive without git, Computer without git
- [ ] 3.2 Settings. Scenarios: Settings outside of the repository, Project in a larger repository, Code of others, Broken settings, Settings that this run does not need, Misspelled exclusion
- [ ] 3.3 What is left out. Scenarios: Kind without settings, Ignored by clang-format, Changed files of all kinds, Folder without a file that counts, Extension of gersemi
- [ ] 3.4 Results. Scenarios: Both kinds, Second run, Two of ten, Files from Windows, Comment in an old encoding, Error in a CMake file, The message again
- [ ] 3.5 Whole files. Scenarios: Stopped in the middle, Permissions, Write-protected files, Edited at the same time
- [ ] 3.6 Commands of Qt. Scenarios: QML module, Function of the project, Definitions of the project, Another definition of a command of Qt
- [ ] 3.7 The dry run. Scenarios: Preview, Preview on a new computer, Preview of a failure; and those of "Dry run" in `cli`
- [ ] 3.8 The help and its examples. Scenario: Changed files

## 4. Documents and wider tests

- [ ] 4.1 `docs/project-interface.md`, `README.md`, `CHANGELOG.md`
- [ ] 4.2 `tests/format_rules.py`, and a table of PICT with all options and the states of a project that keeps these rules
- [ ] 4.3 The CI formats a sample project
- [ ] 4.4 Every scenario has its test, the coverage of lines and branches is above 95 %
- [ ] 4.5 Agents that know only `--help` try the command
