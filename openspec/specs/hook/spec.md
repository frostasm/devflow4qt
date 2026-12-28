# hook Specification

## Purpose

The hooks of git that a project takes from the tool with prek or pre-commit: one that formats the files of a commit, and one that looks with clang-tidy at the lines of a push. What holds for every command is in the capability `cli`; which files are formatted is in `format`, and how clang-tidy looks at a source, which findings count and how a build is made is in `check`. "The push is refused" means that the hook ends with another status than 0.

## Requirements

### Requirement: Hooks of a project
The repository of the tool SHALL offer the hooks `devflow4qt-format` and `devflow4qt-pre-push` to prek and pre-commit. Each SHALL run only for its kind of hook. A project SHALL need no other file for them but `.pre-commit-config.yaml` and the settings of the programs.

#### Scenario: Project with both hooks
- **WHEN** a project has the example of `devflow4qt hook --help` in its `.pre-commit-config.yaml`, `prek install` ran, and somebody commits and pushes
- **THEN** the commit starts only `devflow4qt-format`, and the push only `devflow4qt-pre-push`

#### Scenario: Project in a folder of its repository
- **WHEN** two projects are in the folders `app` and `tool` of a repository, both hooks are there for each of them, with `args` that name the project as the help shows it, and a commit and a push change only files in `tool`
- **THEN** the files in `tool` are formatted and looked at, and nothing is configured for `app`

### Requirement: Hook for a commit
`devflow4qt-format` SHALL format the C, C++ and CMake files of a commit as `devflow4qt format` does with these files. It SHALL stage nothing. A commit whose files it has changed SHALL be refused.

#### Scenario: File without the right form
- **WHEN** a commit has `src/a.cpp`, which is not formatted, and the user adds the file again after the refusal and commits once more
- **THEN** the first commit is refused and `src/a.cpp` is formatted, and the second one is accepted

#### Scenario: File with the name of an option
- **WHEN** a commit has only a new file `--project=other.cpp`, and `other.cpp` is a folder with another project
- **THEN** no file of this other project is changed

### Requirement: Hook for a push
`devflow4qt hook pre-push` SHALL look with clang-tidy at the lines of C and C++ that a push brings to the project, with the settings of the project, and refuse the push with 1 when a finding in them is an error by the rules of `check`. The tool itself SHALL change nothing in the project but the folder `build/pre-push`, and nothing in the repository.

#### Scenario: Finding in a changed line
- **WHEN** a commit adds a line to `src/a.cpp` in which clang-tidy finds something, `.clang-tidy` has no `WarningsAsErrors`, and the user pushes it
- **THEN** the push is refused, and the output has the finding with its place and its check

#### Scenario: Finding in an old line
- **WHEN** clang-tidy finds something only in lines of `src/a.cpp` that the push does not change
- **THEN** the push is not refused, and the last line says that there is no finding in the changed lines

#### Scenario: Finding that is no error
- **WHEN** `.clang-tidy` has `WarningsAsErrors: 'bugprone-*'`, and only a check of `modernize-*` finds something in a changed line
- **THEN** the output has the finding, the push is not refused, and the last line says that there is one finding that is no error

#### Scenario: Linked worktree
- **WHEN** a project fetches a library with git while it is configured, and is pushed from a linked worktree, for which git gives its hooks variables such as `GIT_DIR`
- **THEN** the library is fetched, and `HEAD`, the index and the branches of the user are unchanged

### Requirement: Lines of a push
A line SHALL count when it is in the pushed commit, and git shows it as added against each of the newest commits below the new ones that the remotes have, as the clone knows them. For a rewritten branch this holds also for its old tip when the clone has it. When there is no such commit, all lines count; a shallow clone SHALL then lead to a notice with `git fetch --unshallow`. The hook SHALL ask no remote itself; in a partial clone git MAY fetch a file that is missing.

#### Scenario: New branch
- **WHEN** a branch with one commit on top of a pushed `main` is pushed for the first time
- **THEN** only the lines of this commit count

#### Scenario: Error that comes back
- **WHEN** a pushed commit has corrected a line, and a new commit on top of it reverts this correction
- **THEN** the line counts, although an older commit that the remote has contains it

#### Scenario: Error that a merge brings back
- **WHEN** a branch that no remote has began at a pushed commit with an error, `main` has corrected it since, and the branch merges `main` but keeps the error
- **THEN** the line counts

#### Scenario: Merge of main
- **WHEN** a pushed `main` with findings was merged into the branch with a conflict, and the branch is pushed
- **THEN** the lines of `main` do not count, but those with which the user has solved the conflict

#### Scenario: Rebased branch
- **WHEN** a pushed branch was rebased onto a new `main` without a conflict, got one more commit, and is pushed with `--force-with-lease`
- **THEN** only the lines of this commit count

#### Scenario: Carriage return alone
- **WHEN** a push adds a line to `src/a.cpp` in which a carriage return stands without a line feed
- **THEN** all lines of this file count, and a notice says so

#### Scenario: New fork
- **WHEN** a user adds a remote for a fork, from which nothing was fetched yet, and pushes a branch with one commit on top of `main` of `origin`
- **THEN** only the lines of this commit count

#### Scenario: First push of a project
- **WHEN** a project is pushed into an empty repository, and there is no other remote
- **THEN** all lines count

#### Scenario: Shallow clone
- **WHEN** the clone has only the last commit of `main`, and a branch with two commits on top of it is pushed
- **THEN** only the lines of these two count

#### Scenario: File that git takes for a binary one
- **WHEN** `.gitattributes` has `*.cpp -diff`, and a push adds a line to `src/a.cpp`
- **THEN** this line counts

### Requirement: Nothing to look at
When a push brings no line of C or C++ to the project, the hook SHALL end with 0 and say so, with the folder of the project when it is not the top of the repository, and without a look at the work tree. When there are lines, but no source has a `.clang-tidy`, or none that switches a check on, it SHALL end with 0 too and say that. It SHALL then not configure the project, and without a `.clang-tidy` also install nothing.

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
The hook reads the work tree, so this has to be that of the pushed commit. When there are lines, the hook SHALL compare first, before it looks for settings. When another commit is checked out, a tracked file of the repository differs from the pushed commit, staged or not, or a submodule is at another commit or has a changed tracked file, the push SHALL be refused with 1. The output SHALL name such a file and say what helps, but not `git stash` in an unfinished merge.

#### Scenario: Another branch
- **WHEN** `main` is checked out, and the user pushes the branch `topic`, which has changed lines of C++
- **THEN** the push is refused, and the output says to switch to `topic` first

#### Scenario: Staged change of the settings
- **WHEN** `Checks: '-*'` in the `.clang-tidy` at the top of the repository is staged but not committed, and a push changes lines of C++ in the project `app` below it
- **THEN** the push is refused, and the output names `.clang-tidy`, `git stash`, and `git stash pop --index` for afterwards

#### Scenario: Merge that is not finished
- **WHEN** the conflicts of a merge are solved and staged, but the merge is not committed, and the user pushes
- **THEN** the push is refused, the output says to finish the merge or to give it up, and does not name `git stash`, which would forget it

#### Scenario: Submodule of another commit
- **WHEN** a pushed commit names another commit of a submodule than the one that is checked out there
- **THEN** the push is refused, and the output names the submodule and `git submodule update`

### Requirement: Files that are not in the commit
The push SHALL be refused with 1 too when a `.clang-tidy` in the project or above it, a source of the build, or a header that a source looked at includes, or a link to a folder on the way to it, is in the repository, but git neither knows nor ignores it, and when a changed file or its `.clang-tidy` in git is not on the disk, for a header that of any source. What the build has made SHALL NOT count. At the end the hook SHALL look once more, and refuse a result that is not for the pushed commit.

#### Scenario: Forgotten header
- **WHEN** a pushed source includes the new file `src/b.h`, which nobody has added to git
- **THEN** the push is refused, and the output says to add `src/b.h` to git or to let git ignore it

#### Scenario: Forgotten settings
- **WHEN** `.clang-tidy` is in git, the new file `src/.clang-tidy` with `Checks: '-*'` is not, and a push changes `src/a.cpp`
- **THEN** the push is refused, and the output names `src/.clang-tidy`

#### Scenario: Source that is not on the disk
- **WHEN** a sparse checkout leaves out `src/`, and a push of the commit that is checked out changes `src/a.cpp`
- **THEN** the push is refused, and the output names `src/a.cpp`

#### Scenario: Build that git does not ignore
- **WHEN** a project has no `.gitignore`, and a changed source includes `ui_form.h`, which the build makes below `build/pre-push`
- **THEN** the push is not refused because of this file

#### Scenario: Files that change meanwhile
- **WHEN** the user changes `src/a.cpp` while the hook is running, and leaves it so
- **THEN** the push is refused, and the output says that the result is not for the pushed commit

### Requirement: Findings of a push
A finding that counts by the rules of `check` SHALL count here when its place or that of one of its notes is in a line of the push. An error with which clang cannot read a source SHALL count wherever it stands. After findings the output SHALL say how to run the hook again before the next commit.

#### Scenario: Note in a changed line
- **WHEN** a push adds the line that moves a value away, and an old line below uses it
- **THEN** the push is refused, and the output has the finding with both places

#### Scenario: Removal beside an addition
- **WHEN** a push adds a clean line to `src/a.cpp`, and only removes a line in `src/b.cpp`, which has an old finding
- **THEN** the push is not refused

#### Scenario: Tool that only the runner has
- **WHEN** only prek or pre-commit has installed the tool, in an environment of its own, and a push is refused for a finding
- **THEN** the command in the output starts in the shell of the user, where there is no `devflow4qt` in `PATH`

### Requirement: Sources of a push
A changed source SHALL be looked at when the build has a command for it, also when it was never compiled there. When a unity build hides a changed source, or the only one that includes a changed header, or the build has no commands at all, the push SHALL be refused with 1, and the output SHALL say what helps.

#### Scenario: First push of a clone
- **WHEN** there is no `build/pre-push` yet, and a push changes `src/a.cpp`, which has a finding in the changed line
- **THEN** the push is refused, and `src/a.cpp` was not compiled

#### Scenario: Unity build of a target
- **WHEN** a `CMakeLists.txt` sets the property `UNITY_BUILD` of a target, and a push changes a source of it
- **THEN** the push is refused, and the output names the source and the target property

### Requirement: Headers of a push
A changed header SHALL be looked at through one source of the project that includes it and has a `.clang-tidy` that switches a check on, with the options and the settings of this source. It SHALL be one that is looked at anyway if there is one, and for the same push always the same. The output SHALL name it. When none does, the output SHALL also name the first one that the compiler cannot read; when it cannot because of the header, the push SHALL be refused.

#### Scenario: Finding in a header
- **WHEN** a push changes only `include/a.h`, there is only `src/.clang-tidy`, clang-tidy finds something in the changed line, and `src/a.cpp` and `src/b.cpp` include it
- **THEN** the push is refused, and the output has the finding once and names the source through which it was found

#### Scenario: Header that nobody can read
- **WHEN** a push adds `#include "no_such.h"` to `include/a.h` and changes nothing else, and `src/a.cpp` includes `include/a.h`
- **THEN** the push is refused, and the output has the place in `include/a.h`

#### Scenario: Header that is precompiled
- **WHEN** a push changes only `include/a.h`, which `target_precompile_headers` names, and clang-tidy finds something in the changed line
- **THEN** the push is refused, and the output has the finding

#### Scenario: Header behind a generated one
- **WHEN** a push changes only `include/a.h`, which no file includes but `bridge.h`, and the build writes `bridge.h`, which `src/a.cpp` includes
- **THEN** the header is looked at through `src/a.cpp`

### Requirement: Files that are not looked at
A changed file SHALL be named with the reason, and change nothing in the exit status, when the build has no command for this source, no source includes this header, no check is switched on for it, or it is or imports a module of C++. When every changed file is such a one, the last line SHALL say that nothing was looked at. When a header was looked at with settings that have a `HeaderFilterRegex`, a notice SHALL say that this decides whether findings in headers count.

#### Scenario: Source for another system
- **WHEN** a push changes only `src/port_win.cpp`, which is built only on Windows
- **THEN** the push is not refused, and the last line says that nothing was looked at, and names this file

#### Scenario: Header that the settings leave out
- **WHEN** `.clang-tidy` has `HeaderFilterRegex: 'src/.*'`, and a push changes `include/a.h`, in which clang-tidy would find something without this filter
- **THEN** the push is not refused, and a notice names `HeaderFilterRegex`

### Requirement: Build of the hook
The hook SHALL configure the project in `build/pre-push` as `check` does for its step `build`, but always with Ninja, without a unity build, and without making warnings errors. It SHALL build only what the sources that it looks at need before they are compiled, such as generated headers, and before it says that no source includes a header, what the other sources need. This can compile a program or a library of the project with which a file is made.

#### Scenario: Generated header
- **WHEN** a changed source includes `ui_form.h`, which `uic` makes from `form.ui`, and `build/pre-push` is not there yet
- **THEN** the header is made, no source is compiled, and clang-tidy looks at the changed one

#### Scenario: Fresh clone
- **WHEN** there is no `build/dev`, CMake finds no Qt that fits, `~/Qt` has one, and the user pushes changed lines of C++
- **THEN** the exit status is 3, and the output has a command that chooses this Qt also for later pushes

### Requirement: Build that is used again
What a push has made in `build/pre-push` SHALL stay for the next one, and be made again when that of which it is made has changed. But no option of an earlier run SHALL count. The hook SHALL empty the folder when the last run in it was stopped, the Qt or the compiler is another one, or the project cannot be configured or a file not be made in it, and then try once more. When clang cannot read a source in it afterwards, the output SHALL say that a file in it can be out of date.

#### Scenario: Second push
- **WHEN** a push was not refused, for which a program of the project had to be built, and a second one changes one other source
- **THEN** only this source is looked at, and the program is not built again

#### Scenario: Another Qt
- **WHEN** `build/dev` was made anew with another Qt since the last push
- **THEN** `build/pre-push` is emptied and configured with this Qt, and the output names it

#### Scenario: Option of a start by hand
- **WHEN** a user starts `devflow4qt hook pre-push -D WITH_GUI=OFF` by hand, and then pushes a changed source that is built only with this option on
- **THEN** the push is configured without the option of the user, and the source is looked at

#### Scenario: Option that the project changes
- **WHEN** a push switches an option in `CMakeLists.txt` on by default, and changes a source that is built only with it
- **THEN** the source is looked at, also when an earlier push has used the folder

#### Scenario: Run that was stopped
- **WHEN** a push was stopped with SIGKILL while a program of the project wrote a header, and the user pushes again
- **THEN** the header is made anew

#### Scenario: Build that is broken
- **WHEN** a file of Ninja in `build/pre-push` is damaged, so that Ninja refuses to work, and the user pushes
- **THEN** the push ends as in a new folder

### Requirement: Folder of the hook
The rules of `check` for its folders SHALL hold for `build/pre-push`: only a folder that the hook of this project has made is used or emptied, no link, nothing with a file that git knows or that the run needs, and not without an answer of git. While one run of the hook works in it, a second one SHALL end at once with 1.

#### Scenario: Folder of somebody else
- **WHEN** `build/pre-push/strict-gcc` holds files and was not made by the hook
- **THEN** the exit status is 2, the output names the folder and what helps, and the files are unchanged

#### Scenario: Two at the same time
- **WHEN** a user starts the hook by hand while a push is waiting for it
- **THEN** the second one ends with 1 and says that the hook is running

### Requirement: Check that cannot be done
When there are lines to look at, but the hook cannot do it, or git cannot say which lines are new, the push SHALL be refused, with the statuses of `build` and `check`: 3 when something is missing on the computer, 2 for wrong arguments and settings, 1 when git, CMake, a program that makes files, or clang-tidy fails. The output SHALL say what helps, and SHALL NOT offer to push without the check.

#### Scenario: Computer without a compiler
- **WHEN** a push has changed lines of C++, and there is no C++ compiler
- **THEN** the exit status is 3, and the output has the command that installs one

#### Scenario: Project that cannot be configured
- **WHEN** a push changes `src/a.cpp`, and `CMakeLists.txt` has an error
- **THEN** the exit status is 1, and the message of CMake is shown

#### Scenario: Repository that git refuses
- **WHEN** the repository belongs to another user, and git refuses to read it
- **THEN** the exit status is 1, and the output has the message of git

### Requirement: Which commits
The hook SHALL take the pushed commit that prek or pre-commit names, and when they name only a branch, as for the first push of a project, the commit of this branch; for a tag its commit. When they name a push, but the clone has no such commit, the push SHALL be refused with 1, and no other commit looked at. Unless it says why nothing could be looked at, the last line SHALL name the branch or the commit, and say that prek and pre-commit have named only this one.

#### Scenario: Two branches at once
- **WHEN** a user pushes the branches `a` and `b` with one command, and prek names `a`
- **THEN** the last line says that only `a` was looked at

#### Scenario: First push of another branch
- **WHEN** `main` is checked out, and `git push URL topic` brings changed lines of C++ to a repository that is no remote of the clone
- **THEN** the push is refused, and the output says to switch to `topic` first

### Requirement: Start by hand
When no push is named, the hook SHALL look at the C and C++ files as they are on the disk: at the lines that are new against `HEAD` when a remote has it, and otherwise against the commits that count for a push of `HEAD`. A new file that git would add SHALL count with all its lines. The rules for the work tree and for files that are not in the commit SHALL NOT hold then. The hook SHALL read no input.

#### Scenario: Before the next commit
- **WHEN** a push was refused, the user corrects the line, and starts the hook by hand with the command from the output before the next commit
- **THEN** the exit status is 0, and the last line says that the work tree was looked at

#### Scenario: New file
- **WHEN** `src/new.cpp` is built, has a finding, and is not in git yet, and the user starts the hook by hand
- **THEN** the exit status is 1, and the output has the finding

#### Scenario: By hand without anything new
- **WHEN** a user starts `devflow4qt hook pre-push` in a branch without changes whose commits a remote has
- **THEN** the exit status is 0, and the output says that there is no new line

#### Scenario: By hand through the runner
- **WHEN** a user starts `prek run --hook-stage pre-push devflow4qt-pre-push` without a push
- **THEN** the hook looks at the work tree as if it was started by hand, but without what is not staged, because the runners put that away

### Requirement: Output of the hook
Before clang-tidy starts, a line SHALL say how many files have changed lines and how many sources are looked at, and while it runs, at least every minute how many are done. The last line SHALL say how many files were looked at and how many were not, and that only changed lines count; when something has failed, it SHALL say that first, behind a used file that git does not know. A runner SHALL show the output also when the push is not refused.

#### Scenario: Push without findings
- **WHEN** a push changes two sources without findings
- **THEN** the output of the push says that there is no finding in the changed lines of 2 files

### Requirement: Dry run of the hook
With `--dry-run` the hook SHALL name the files with changed lines, and say that a real run looks at those that the build uses.

#### Scenario: Dry run by hand
- **WHEN** a user starts `devflow4qt hook pre-push --dry-run` before the first push
- **THEN** the output names the changed files, `build/pre-push` is not made, nothing is installed, and the exit status is 0

### Requirement: Help of the hook
The help SHALL have an example for `.pre-commit-config.yaml` with which a plain `prek install` installs both hooks, also for a project in a folder. It SHALL say that nothing is looked at without a `.clang-tidy`, how one hook is skipped, what `git push --no-verify` leaves out besides, that `build/pre-push` can be emptied at any time, and that a runner can take unstaged changes out of the work tree until the hook has ended.

#### Scenario: Help
- **WHEN** a user runs `devflow4qt hook --help`
- **THEN** the output has the example with both hooks and `default_install_hook_types`

### Requirement: Limits in the help
The help SHALL say what the hook does not see: findings outside of the changed lines, another branch of the same push, lines that a remote has got without the hook, code outside of the project, and headers that only one compiler includes. It SHALL name `devflow4qt check clang-tidy`, which looks at all sources of the build. It SHALL also say that a server can close the connection of a push whose hook takes minutes, and which setting of ssh keeps it open.

#### Scenario: What the hook does not see
- **WHEN** a user runs `devflow4qt hook pre-push --help`
- **THEN** the output names `devflow4qt check clang-tidy` and `ServerAliveInterval`
