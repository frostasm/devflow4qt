# Tasks

In every task the tests come first and fail before their code is there. Each scenario gets a test that starts the command and carries its name as a mark. The parts of group 1 have tests of their own for each function; the scenarios pass in group 2, where the parts come together.

## 1. The parts

- [x] 1.1 `pushed.py`: what a runner has told, the pushed commit, the commits to compare with
- [x] 1.2 `changed_lines.py`: the added lines from the answer of git, for a commit and for the files on the disk
- [x] 1.3 `work_tree.py`, `sources.py`: whether the work tree is that of a commit, and which files git does not know
- [x] 1.4 `process.py`, `folder.py`, `suggest.py`: the variables of git that do not count, the folder of a runner in `PATH`
- [x] 1.5 `check_folders.py`: the place and the words as arguments, a folder that is kept, the proof that a run has finished; `check` stays as it is
- [x] 1.6 `build.py`, `build_choice.py`, `cmake_commands.py`: `carry_out()` in two parts, settings that win over a preset; the other commands stay as they are
- [x] 1.7 `looking.py`, taken out of `analyzing.py`; `clang_tidy.py`: the places of the notes; `check` stays as it is
- [x] 1.8 `compile_commands.py`: entries without an object file; `includers.py`: the question to the compiler and its answer

## 2. The command

- [x] 2.1 `hooking.py` and `cli.py`: the arguments, the order of a run up to the settings, the last lines. Scenarios: New branch, Error that comes back, Error that a merge brings back, Merge of main, Rebased branch, New fork, First push of a project, Shallow clone, File that git takes for a binary one, Only documents, Only removed lines, Project without settings, Another branch, Staged change of the settings, Submodule of another commit, Forgotten settings, Source that is not on the disk, Repository that git refuses, First push of another branch, By hand without anything new
- [x] 2.2 `hook_build.py`: configuring, making what sources need, the second try
- [x] 2.3 `hook_look.py`: which sources and headers, what counts, what became of each file
- [ ] 2.4 Planted faults in 1.5 and 2.2, in a container. All were planted, and those in 1.5 are noticed. Twelve tests for faults in 2.2 are written and wait for the owner, who decides whether they may run outside of a container
- [x] 2.5 The parts together, by one implementer. Scenarios of the build: Generated header, Fresh clone, Second push, Another Qt, Option of a start by hand, Option that the project changes, Run that was stopped, Build that is broken, Folder of somebody else, Two at the same time, Computer without a compiler, Project that cannot be configured, Linked worktree. Scenarios of the look: Finding in a changed line, Finding in an old line, Finding that is no error, Note in a changed line, Removal beside an addition, First push of a clone, Unity build of a target, Finding in a header, Header behind a generated one, Source for another system, Header that the settings leave out, Forgotten header, Build that git does not ignore, Files that change meanwhile, Before the next commit, New file
- [x] 2.6 `.pre-commit-hooks.yaml`, with prek and with pre-commit. Scenarios: Project with both hooks, Project in a folder of its repository, File without the right form, File with the name of an option, Two branches at once, By hand through the runner, Push without findings, Tool that only the runner has
- [x] 2.7 The dry run and the help. Scenarios: Dry run by hand, Help, What the hook does not see

## 3. Documents and wider tests

- [x] 3.1 `docs/project-interface.md`, `README.md`, `CHANGELOG.md`, `docs/roadmap.md`, the overview of the tool
- [x] 3.2 A table of PICT with the options of the hook and the states of a repository, which keeps the general rules of a command
- [x] 3.3 The CI takes both hooks from this repository into a sample project
- [x] 3.4 Every scenario has its test, the coverage of lines and branches is above 95 %
- [x] 3.5 Agents that know only `--help` try the hooks
- [x] 3.6 The hooks in both trial projects
