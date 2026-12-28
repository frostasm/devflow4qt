## Purpose

The hooks of git that a project takes from the tool with prek or pre-commit: one that formats the files of a commit, and one that looks with clang-tidy at the lines of a push. What holds for every command is in the capability `cli`; which files are formatted is in `format`, and how clang-tidy looks at a source, which findings count and how a build is made is in `check`. "The push is refused" means that the hook ends with another status than 0.

## ADDED Requirements

### Requirement: Hooks of a project
The repository of the tool SHALL offer the hooks `devflow4qt-format` and `devflow4qt-pre-push` to prek and pre-commit. Each SHALL run only for its kind of hook. A project SHALL need no other file for them but `.pre-commit-config.yaml` and the settings of the programs.

#### Scenario: Project with both hooks
- **WHEN** a project has the example of `devflow4qt hook --help` in its `.pre-commit-config.yaml`, `prek install` ran, and somebody commits and pushes
- **THEN** the commit starts only `devflow4qt-format`, and the push only `devflow4qt-pre-push`

#### Scenario: Project in a folder of its repository
- **WHEN** two projects are in the folders `app` and `tool` of a repository, both hooks are there for each of them with `args: [--project, app]` and `args: [--project, tool]`, and a commit and a push change only files in `tool`
- **THEN** the files in `tool` are formatted and looked at, and nothing is configured for `app`

### Requirement: Hook for a commit
`devflow4qt-format` SHALL format the C, C++ and CMake files of a commit as `devflow4qt format` does with these files. It SHALL stage nothing. A commit whose files it has changed SHALL be refused.

#### Scenario: File without the right form
- **WHEN** a commit has `src/a.cpp`, which is not formatted, and the user adds the file again after the refusal and commits once more
- **THEN** the first commit is refused and `src/a.cpp` is formatted, and the second one is accepted

### Requirement: Hook for a push
`devflow4qt hook pre-push` SHALL look with clang-tidy at the lines of C and C++ that a push brings to the project, with the settings of the project, and refuse the push with 1 when a finding in them is an error by the rules of `check`. It SHALL change nothing in the project but the folder `build/pre-push`, and nothing in the repository.

#### Scenario: Finding in a changed line
- **WHEN** a commit adds a line to `src/a.cpp` in which clang-tidy finds something, and the user pushes it
- **THEN** the push is refused, and the output has the finding with its place and its check

#### Scenario: Finding in an old line
- **WHEN** clang-tidy finds something only in lines of `src/a.cpp` that the push does not change
- **THEN** the push is not refused, and the last line says that there is no finding in the changed lines

#### Scenario: Linked worktree
- **WHEN** a project fetches a library with git while it is configured, and is pushed from a linked worktree, for which git gives its hooks variables such as `GIT_DIR`
- **THEN** the library is fetched, and `HEAD`, the index and the branches of the user are unchanged

### Requirement: Lines of a push
A line SHALL count when it is in the pushed commit, and git shows it as added against every commit that a remote had before, as the clone knows the remotes. So lines that a merge brings from a pushed branch, and those that were pushed before a rebase, do not count. When no remote has a commit of this history, all lines count. The hook SHALL ask no remote.

#### Scenario: New branch
- **WHEN** a branch with one commit on top of a pushed `main` is pushed for the first time
- **THEN** only the lines of this commit count

#### Scenario: Merge of main
- **WHEN** a pushed `main` with findings was merged into the branch with a conflict, and the branch is pushed
- **THEN** the lines of `main` do not count, but those with which the user has solved the conflict

#### Scenario: Rebased branch
- **WHEN** a pushed branch was rebased onto a new `main` without a conflict, got one more commit, and is pushed with `--force-with-lease`
- **THEN** only the lines of this commit count

#### Scenario: New fork
- **WHEN** a user adds a remote for a fork, from which nothing was fetched yet, and pushes a branch with one commit on top of `main` of `origin`
- **THEN** only the lines of this commit count

#### Scenario: First push of a project
- **WHEN** a project is pushed into an empty repository, and there is no other remote
- **THEN** all lines count

#### Scenario: Shallow clone
- **WHEN** the clone has only the last commit of `main`, and a branch with two commits on top of it is pushed
- **THEN** only the lines of these two count

### Requirement: Nothing to look at
When a push brings no line of C or C++ to the project, the hook SHALL end with 0 and say so, without a look at the work tree. When there are lines, but no source has a `.clang-tidy`, or none that switches a check on, it SHALL end with 0 too and say that. It SHALL then not configure the project, and without a `.clang-tidy` also install nothing.

#### Scenario: Only documents
- **WHEN** a push of a branch that is not checked out changes only `README.md`, a change is staged, and there is neither a compiler nor a Qt on the computer
- **THEN** the push is not refused, and the output says that no line of C or C++ has changed

#### Scenario: Only removed lines
- **WHEN** a push only removes lines
- **THEN** the push is not refused, and the output says so

#### Scenario: Project without settings
- **WHEN** a push changes `src/a.cpp`, and the project has no `.clang-tidy`
- **THEN** the push is not refused, nothing is installed, and the output says what switches the hook on

### Requirement: Work tree of the pushed commit
The hook reads the work tree, so this has to be that of the pushed commit. When there are lines to look at, but another commit is checked out, or a tracked file or a submodule of the project differs from the pushed commit, staged or not, the push SHALL be refused with 1 before anything is installed or configured. The output SHALL name such a file and say what helps.

#### Scenario: Another branch
- **WHEN** `main` is checked out, and the user pushes the branch `topic`, which has changed lines of C++
- **THEN** the push is refused, and the output says to switch to `topic` first

#### Scenario: Staged change
- **WHEN** a removal of `.clang-tidy` is staged but not committed, and a pushed commit has changed lines of C++
- **THEN** the push is refused, and the output names `.clang-tidy` and `git stash`

### Requirement: Files that are not in the commit
The push SHALL also be refused with 1 when a source, a header or a settings file that the hook has used is in the project, but neither in git nor ignored by it, and when a tracked file of the project differs from the pushed commit at the end.

#### Scenario: Forgotten header
- **WHEN** a pushed source includes the new file `src/b.h`, which nobody has added to git
- **THEN** the push is refused, and the output says to add `src/b.h`

#### Scenario: Submodule of another commit
- **WHEN** a pushed commit names another commit of a submodule than the one that is checked out there
- **THEN** the push is refused, and the output names the submodule and `git submodule update`

#### Scenario: Files that change meanwhile
- **WHEN** the user changes `src/a.cpp` while the hook is running
- **THEN** the push is refused, and the output says that the result is not for the pushed commit

### Requirement: Findings of a push
A finding SHALL count when its place or the place of one of its notes is in a line of the push, and otherwise by the rules of `check`. An error with which clang cannot read a source SHALL count wherever it stands. After findings the output SHALL say how to run the hook again before the next commit.

#### Scenario: Note in a changed line
- **WHEN** a push adds the line that moves a value away, and an old line below uses it
- **THEN** the push is refused, and the output has the finding with both places

#### Scenario: Removal beside an addition
- **WHEN** a push adds a clean line to `src/a.cpp`, and only removes a line in `src/b.cpp`, which has an old finding
- **THEN** the push is not refused

### Requirement: Headers of a push
A changed header SHALL be looked at through one source of the project that includes it, with the options and the settings of this source; the same source each time, and one that is looked at anyway if there is one. The output SHALL name this source.
A header that no source includes, and a source that the build does not compile, SHALL be named and change nothing in the exit status. When every file is such a one, the last line SHALL say that nothing was looked at.

#### Scenario: Finding in a header
- **WHEN** a push changes only `include/a.h`, there is only `src/.clang-tidy`, clang-tidy finds something in the changed line, and `src/a.cpp` and `src/b.cpp` include it
- **THEN** the push is refused, and the output has the finding once and names the source through which it was found

#### Scenario: Source for another system
- **WHEN** a push changes only `src/port_win.cpp`, which is built only on Windows
- **THEN** the push is not refused, and the last line says that nothing was looked at, and names this file

### Requirement: Build of the hook
The hook SHALL configure the project in `build/pre-push` as `check` does for its step `build`, with the same options, but always with Ninja and without a unity build. It SHALL make only the files that the sources need before they are compiled; this can build a program of the project that writes one.
It SHALL use the folder again the next time, and empty it first when the Qt or the compiler is another one.

#### Scenario: Second push
- **WHEN** a push was not refused, and a second one changes one other source
- **THEN** only this source is looked at, and the project is not configured from nothing

#### Scenario: Another Qt
- **WHEN** `build/dev` was made anew with another Qt since the last push
- **THEN** `build/pre-push` is emptied and configured with this Qt, and the output names it

#### Scenario: Generated header
- **WHEN** a changed source includes `ui_form.h`, which `uic` makes from `form.ui`, and `build/pre-push` is not there yet
- **THEN** the header is made, no source is compiled, and clang-tidy looks at the changed one

#### Scenario: Fresh clone
- **WHEN** there is no `build/dev`, CMake finds no Qt that fits, `~/Qt` has one, and the user pushes changed lines of C++
- **THEN** the exit status is 3, and the output has a command that chooses this Qt also for later pushes

### Requirement: Folder of the hook
The rules of `check` for its folders SHALL hold for `build/pre-push`: only a folder that the hook of this project has made is used or emptied, no link, nothing with a file that git knows or that the run needs, and not without an answer of git. While one run of the hook works in it, a second one SHALL end at once with 1.

#### Scenario: Folder of somebody else
- **WHEN** `build/pre-push` holds files and was not made by the hook
- **THEN** the exit status is 2, the output names the folder and what helps, and the files are unchanged

#### Scenario: Two at the same time
- **WHEN** a user starts the hook by hand while a push is waiting for it
- **THEN** the second one ends with 1 and says that the hook is running

### Requirement: Check that cannot be done
When there are lines to look at, but the hook cannot do it, the push SHALL be refused, with the statuses of `build` and `check`: 3 when something is missing on the computer, 2 for wrong arguments and settings, 1 when CMake, a program that makes files, or clang-tidy fails. The output SHALL say what helps, and SHALL NOT offer to push without the check.

#### Scenario: Computer without a compiler
- **WHEN** a push has changed lines of C++, and there is no C++ compiler
- **THEN** the exit status is 3, and the output has the command that installs one

#### Scenario: Project that cannot be configured
- **WHEN** a push changes `src/a.cpp`, and `CMakeLists.txt` has an error
- **THEN** the exit status is 1, and the message of CMake is shown

### Requirement: Which commits
The hook SHALL take the pushed commit from prek or pre-commit. The last line SHALL name its branch, or the commit, and say that prek and pre-commit have named only this one. Started by hand it SHALL look at the lines of the work tree instead, committed or not, that no remote has, and name new files that git does not know yet. It SHALL read no input.

#### Scenario: Two branches at once
- **WHEN** a user pushes the branches `a` and `b` with one command, and prek names `a`
- **THEN** the last line says that only `a` was looked at

#### Scenario: Before the next commit
- **WHEN** a push was refused, the user corrects the line, and starts the hook by hand with the command from the output before the next commit
- **THEN** the exit status is 0, and the last line says that the work tree was looked at

#### Scenario: By hand without anything new
- **WHEN** a user starts `devflow4qt hook pre-push` in a branch without changes whose commits a remote has
- **THEN** the exit status is 0, and the output says that there is no new line

### Requirement: Output of the hook
Before clang-tidy starts, a line SHALL say how many files have changed lines and how many sources are looked at, and while it runs, at least every minute how many are done. The last line SHALL say how many files were looked at, that only changed lines count, and which files were not looked at. A runner SHALL show the output also when the push is not refused.

#### Scenario: Push without findings
- **WHEN** a push changes two sources without findings
- **THEN** the output of the push says that there is no finding in the changed lines of 2 files

### Requirement: Dry run of the hook
With `--dry-run` the hook SHALL name the files with changed lines, and say when a real run would refuse the work tree.

#### Scenario: Dry run by hand
- **WHEN** a user starts `devflow4qt hook pre-push --dry-run` before the first push
- **THEN** the output names the changed files, `build/pre-push` is not made, nothing is installed, and the exit status is 0

### Requirement: Help of the hook
The help SHALL have an example for `.pre-commit-config.yaml` with which a plain `prek install` installs both hooks, also for a project in a folder. It SHALL say what the hook does not see, and that `devflow4qt check clang-tidy` looks at everything; that prek and pre-commit hand on one branch of a push,
and take unstaged changes out of the work tree until the hook has ended; how one hook is skipped, and what `git push --no-verify` leaves out besides.

#### Scenario: Help
- **WHEN** a user runs `devflow4qt hook --help`
- **THEN** the output has the example with both hooks and `default_install_hook_types`
