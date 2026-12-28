## Purpose

The hooks of git that a project takes from the tool: one that formats the files of a commit, and one that looks with clang-tidy at the lines of a push. What holds for every command is in the capability `cli`; which files are formatted is in `format`, and which findings count in `check`.

## ADDED Requirements

### Requirement: Hooks of a project
The repository of the tool SHALL offer the hooks `devflow4qt-format` and `devflow4qt-pre-push` to prek and pre-commit. A project that names one of them gets it for its kind of hook only, and a project needs no other file for it but the settings of the programs.

#### Scenario: Project with both hooks
- **WHEN** a project names both hooks with the address of this repository and a revision in `.pre-commit-config.yaml`, `prek install` ran, and somebody commits and pushes
- **THEN** the commit starts only `devflow4qt-format`, and the push only `devflow4qt-pre-push`

### Requirement: Hook for a commit
`devflow4qt-format` SHALL format the C, C++ and CMake files of a commit as `devflow4qt format` does. A commit whose files it has changed SHALL be refused, with the changed files in the work tree. What is not staged SHALL stay as it was.

#### Scenario: File without the right form
- **WHEN** a commit has `src/a.cpp`, which is not formatted, and the user adds the file again after the refusal and commits once more
- **THEN** the first commit is refused and `src/a.cpp` is formatted, and the second one is accepted

#### Scenario: Partly staged file
- **WHEN** only a part of the changes in `src/a.cpp` is staged for a commit
- **THEN** the other changes are still there afterwards, and not part of the commit

#### Scenario: Commit without such files
- **WHEN** a commit changes only `README.md`
- **THEN** the hook does not run, and the commit is accepted

### Requirement: Hook for a push
`devflow4qt hook pre-push` SHALL look with clang-tidy at the lines of C and C++ files that a push brings, with the settings of the project. It SHALL end with 1 when a finding in them is an error as in `check`, and then git does not push. It SHALL change nothing
in the project but the folder `build/pre-push`, and nothing in the repository.

#### Scenario: Finding in a changed line
- **WHEN** a commit adds a line to `src/a.cpp` in which clang-tidy finds something, and the user pushes it
- **THEN** the push is refused, the output has the finding with its place and its check, and the remote is unchanged

#### Scenario: Finding in an old line
- **WHEN** clang-tidy finds something only in lines of `src/a.cpp` that the push does not change
- **THEN** the push goes through, and the last line says that there is no finding in the changed lines

#### Scenario: After a correction
- **WHEN** a push was refused, the user corrects the line, commits, and pushes again
- **THEN** the push goes through

### Requirement: Lines of a push
The lines of a push SHALL be those that its new commits bring: the commits that no branch of this remote has. A line that a merge brings from a branch which the remote has already SHALL NOT count, and neither one that was pushed before a rebase. Without a commit that the remote has, all lines count.

#### Scenario: New branch
- **WHEN** a branch with one commit on top of a pushed `main` is pushed for the first time
- **THEN** only the lines of this commit count

#### Scenario: Merge of main
- **WHEN** a pushed `main` with findings was merged into the branch, and the branch is pushed
- **THEN** the lines of `main` do not count, but those with which the user has solved a conflict

#### Scenario: Rebased branch
- **WHEN** a pushed branch was rebased onto a new `main`, got one more commit, and is pushed with `--force-with-lease`
- **THEN** only the lines of this commit count

#### Scenario: First push of a project
- **WHEN** a project is pushed into an empty repository
- **THEN** all lines count

#### Scenario: Annotated tag
- **WHEN** an annotated tag of a commit that the remote does not have is pushed
- **THEN** the lines of this commit and of those before it that the remote does not have count

### Requirement: Nothing to look at
When a push brings no line in a C or C++ file, or no changed file has a `.clang-tidy` with a check in its folder or above it up to the root of the repository, the hook SHALL end with 0 and say why. It SHALL then start neither CMake nor clang-tidy, install nothing, and look at nothing else in the work tree.

#### Scenario: Only documents
- **WHEN** a push changes only `README.md`, and there is neither a compiler nor a Qt on the computer
- **THEN** the push goes through, and the output says that no line of C or C++ has changed

#### Scenario: Branch that is deleted
- **WHEN** the user deletes a branch of the remote
- **THEN** it is deleted

#### Scenario: Only removed lines
- **WHEN** a push only removes lines
- **THEN** the push goes through, and the output says so

### Requirement: Work tree of another commit
The hook looks at the files of the work tree. When a file that git tracks differs from the pushed commit, it SHALL end with 1 before it starts anything, name such a file, and say what helps. A file in a submodule and a new file that git does not know SHALL NOT count as a difference.

#### Scenario: Another branch
- **WHEN** `main` is checked out, and the user pushes the branch `topic`, which has changed lines of C++
- **THEN** the push is refused, and the output says to switch to `topic`, or to push with `--no-verify`

#### Scenario: Staged change
- **WHEN** a change of `src/b.cpp` is staged but not committed, and the user pushes
- **THEN** the push is refused, and the output names `src/b.cpp`, `git stash` and `--no-verify`

#### Scenario: Files that change meanwhile
- **WHEN** the user changes `src/a.cpp` while the hook is running
- **THEN** the push is refused, and the output says that the result is not for the pushed commit

### Requirement: Headers of a push
A changed header SHALL be looked at through a source of the project that includes it, with the options of this source. A header that no source includes, and a source that the build does not compile, SHALL be named with this reason; they SHALL NOT change the exit status.

#### Scenario: Finding in a header
- **WHEN** a push changes only `src/a.h`, clang-tidy finds something in the changed line, and `src/a.cpp` includes it
- **THEN** the push is refused, and the output has the finding once

#### Scenario: Source for another system
- **WHEN** a push changes only `src/port_win.cpp`, which is built only on Windows
- **THEN** the push goes through, and the last line says that `src/port_win.cpp` was not looked at

### Requirement: Build of the hook
The hook SHALL configure the project in `build/pre-push` as the step `build` of `check` does, with the same preset `strict-gcc`, the same Qt and the same variables that do not count, and make only the files that the changed sources need, such as those of `moc` and `uic`. The next run SHALL use this folder again. When it cannot be
used any more, such as with another Qt, the tool SHALL empty it and begin anew, but only a folder that the hook of this project has made.

#### Scenario: Second push
- **WHEN** a push has gone through, and a second one changes one source
- **THEN** only this source is looked at, and nothing is generated again that it does not need

#### Scenario: Another Qt
- **WHEN** `build/dev` was made anew with another Qt since the last push
- **THEN** `build/pre-push` is emptied and configured with this Qt, and the output says so

#### Scenario: Folder of somebody else
- **WHEN** `build/pre-push` holds files that the hook has not made
- **THEN** the push is refused, the output names the folder and what helps, and the files are unchanged

#### Scenario: Generated header
- **WHEN** a changed source includes `ui_form.h`, which `uic` makes from `form.ui`, and `build/pre-push` is not there yet
- **THEN** the header is made, the source is not compiled, and clang-tidy looks at it

### Requirement: Check that cannot be done
When there are lines to look at, but the hook cannot do it, the push SHALL be refused: with 3 when uv, a compiler or a Qt that fits is missing, with 2 for settings that clang-tidy or CMake does not accept, and with 1 when configuring, generating or reading a source fails. The output SHALL say what helps, and name `git push --no-verify`.

#### Scenario: Computer without a compiler
- **WHEN** a push has changed lines of C++, and there is no C++ compiler
- **THEN** the push is refused, the exit status of the hook is 3, and the output has the command that installs one

#### Scenario: Project that cannot be configured
- **WHEN** `CMakeLists.txt` of the pushed commit has an error
- **THEN** the push is refused, and the message of CMake is shown

### Requirement: Which commits
The hook SHALL take the pushed commits from prek or pre-commit, or from git when it is itself the hook of the repository; then it looks at every branch of the push. Started by hand it SHALL look at the commit of the work tree, against the remote of its branch or, without one, against all remotes. It SHALL NOT wait for input, and SHALL ask no remote.
The first line SHALL name the commit and the number of files.

#### Scenario: By hand
- **WHEN** a user starts `devflow4qt hook pre-push` in a branch with two commits that are not pushed
- **THEN** the lines of both are looked at, and nothing is pushed

#### Scenario: Hook without a runner
- **WHEN** `.git/hooks/pre-push` starts `devflow4qt hook pre-push "$@"`, and the user pushes two branches at once, of which the second is checked out
- **THEN** the output is about both branches

#### Scenario: Nothing to push
- **WHEN** a user starts `devflow4qt hook pre-push` in a branch whose commits the remote has
- **THEN** the exit status is 0, and the output says that there is nothing to push

### Requirement: Result of the hook
The last line SHALL say how many files were looked at, that only their changed lines count, and what was not looked at. After findings the output SHALL have for each source a command that looks at it again, as in `check`. A run that takes longer SHALL say how far it is.

#### Scenario: Push without findings
- **WHEN** a push changes two sources without findings
- **THEN** the output, which the runner shows, says that there is no finding in the changed lines of 2 files

### Requirement: Dry run of the hook
With `--dry-run` the hook SHALL name the files that it would look at, and also say when a real run would refuse the work tree.

#### Scenario: Dry run by hand
- **WHEN** a user starts `devflow4qt hook pre-push --dry-run` before the first push
- **THEN** the output names the changed files, `build/pre-push` is not made, and nothing is installed

### Requirement: Help of the hook
The help SHALL have the lines for `.pre-commit-config.yaml`, say that a runner tells the hook only one branch of a push, that only changed lines count and `devflow4qt check clang-tidy` looks at all, how a push goes through without the hook, and how a project in a folder below its repository names it.

#### Scenario: Help
- **WHEN** a user runs `devflow4qt hook --help`
- **THEN** the output has an example for `.pre-commit-config.yaml` with both hooks
