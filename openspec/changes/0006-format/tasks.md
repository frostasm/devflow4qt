# Tasks

In every task the tests come first and fail before their code is there. Each scenario gets a test that starts the command and carries its name as a mark; it belongs to the task whose code makes it pass.

## 1. What is there to build on

- [ ] 1.1 `programs.py`: clang-format and gersemi with its parser for YAML, one folder for each minor version of Python, versions from `uv.lock`
- [ ] 1.2 `process.ask()` with bytes
- [ ] 1.3 `Output` for a command with a result of its own, and the rule for it in `tests/rules.py`
- [ ] 1.4 `replacing.py`: read, compare, replace, with mode, owner, access lists, a second name, a protected folder and a full disk
- [ ] 1.5 Planted faults in 1.4, in a container

## 2. Which files

- [ ] 2.1 `sources.py` without a `PATH`. Scenarios: New and generated files, Build folder that git does not ignore, Submodule, Unusual names, Hook in a worktree, Removed file
- [ ] 2.2 Named paths. Scenarios: Files of a commit, Folder, Empty list, Misspelled path, Link to a folder of somebody else
- [ ] 2.3 Without git. Scenarios: Archive without git, Computer without git
- [ ] 2.4 Settings files and groups. Scenarios: Settings outside of the repository, Project in a larger repository

## 3. The formatters

- [ ] 3.1 The mirror, and clang-format in it. Scenarios: Comment in an old encoding, Ignored by clang-format, Broken settings, Settings that this run does not need
- [ ] 3.2 gersemi and its settings. Scenarios: Misspelled exclusion, Extension of gersemi, Code of others, Files from Windows
- [ ] 3.3 Refused files and their message. Scenarios: Error in a CMake file, The message again
- [ ] 3.4 Definitions of Qt. Scenarios: QML module, Function of the project, Definitions of the project, Another definition of a command of Qt

## 4. The command

- [ ] 4.1 `formatting.py` with the order of a run. Scenarios: Both kinds, Second run, Two of ten
- [ ] 4.2 What is left out. Scenarios: Kind without settings, Changed files of all kinds, Folder without a file that counts
- [ ] 4.3 Whole files in a run. Scenarios: Stopped in the middle, Permissions, Write-protected files, Edited at the same time
- [ ] 4.4 The dry run. Scenarios: Preview, Preview on a new computer, Preview of a failure; and those of "Dry run" in `cli`
- [ ] 4.5 The help and its examples. Scenario: Changed files

## 5. Documents and wider tests

- [ ] 5.1 `docs/project-interface.md`, `README.md`, `CHANGELOG.md`
- [ ] 5.2 A table of PICT with all options and the states of a project, and the general rules
- [ ] 5.3 The CI formats a sample project
- [ ] 5.4 Every scenario has its test, the coverage of lines and branches is above 95 %
