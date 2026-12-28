# Design

How the hooks work. The requirements are in `specs/`, what a user can notice in `decisions.md`. "Tried" means on Linux with git 2.43, prek 0.5.7, pre-commit 4.6.2, clang-tidy 23.1.8, CMake 4.4.5, Ninja 1.13 and Qt 6.8.3, in small projects.

## Context

`check` has nearly all that the hook for a push needs: a build in a folder that the tool may empty (`check_folders.py`, `check_builds.py`), the commands of a build in a form that clang reads (`compile_commands.py`), clang-tidy with the settings of a project and a reader for its output (`clang_tidy.py`), and a look at many sources at once (in `analyzing.py`).
New are: which lines a push brings, whether the work tree is that of the pushed commit, a build folder that is used again, sources that were never compiled, and headers without a source of their own in the push.

## Modules

| Module | Task |
|---|---|
| `hooking.py` | new, the command `hook`: its arguments, the order of a run, the last line |
| `pushed.py` | new: what prek or pre-commit has told, the pushed commit, and with which commits it is compared |
| `changed_lines.py` | new: the added lines of each file, from the answers of git |
| `work_tree.py` | new: whether the work tree is that of a commit, and which used files git does not know |
| `hook_build.py` | new: the build in `build/pre-push`, making the files that some sources need, the second try |
| `hook_look.py` | new: which sources and headers are looked at, and what counts |
| `includers.py` | new: which files a source includes, from the answer of the compiler |
| `looking.py` | the settings files of a run and the look at the sources, taken out of `analyzing.py`; which findings count becomes an argument |
| `check_folders.py` | the place and the words of the messages become arguments; a folder can be kept instead of emptied |
| `build.py`, `build_choice.py`, `cmake_commands.py` | `carry_out()` in two parts, configuring and building; settings of a build that win over a preset |
| `compile_commands.py` | entries without an object file |
| `clang_tidy.py` | the places of the notes of a finding |
| `process.py`, `suggest.py`, `sources.py`, `cli.py` | all variables of git that do not count; the folder of a runner in `PATH`; the names of C and C++ for others; the command `hook` |

`.pre-commit-hooks.yaml` stands at the top of the repository.

## Decisions

### 1. The order of a push

1. Arguments, the folder of the project. The variables that git gives to its hooks (`git rev-parse --local-env-vars`) and those that change a comparison, such as `GIT_DIFF_OPTS`, go for the whole run, together with those that `check` leaves out, in one call of `ignore_of_caller()`. So neither a question of the tool nor `FetchContent` works in the repository of the user by mistake. `GIT_CONFIG_PARAMETERS` and `GIT_CONFIG_COUNT` stay, as git itself does it for a submodule: a CI sets `safe.directory` with them.
2. What the runner has told, the pushed commit, the commits to compare with, the added lines (2, 3). Without a line of C or C++ in the project the run ends with 0.
3. The work tree is compared (4), and settings files that git does not know are looked for.
4. The settings: the sources of the project with a `.clang-tidy`, as `check` finds them. Without one the run ends with 0 before anything is installed. Then clang-tidy, and what the settings mean: those of the changed sources, and when a header has changed, those of all sources. When none switches a check on, the run ends with 0.
5. The lock of `build/pre-push`, CMake and Ninja, the plan of the build (5).
6. Configuring, making what the sources need, choosing a source for each header, looking (5, 6, 7).
7. The work tree is compared once more, and the files that were used are looked for among those that git does not know (4). This happens also when the look has failed, because a change in the work tree can be the reason. Then the last line; the notices stand before it already.

Started by hand the steps 3 and 7 are left out, and 2 reads the files on the disk. A dry run names the files with changed lines after 2, then prints how the folder would be configured, and says that the rest is known only after that. What is missing for it, such as clang-tidy or CMake, does not end it.

### 2. What was pushed

- prek and pre-commit read what git writes to the hook, and tell the rest by variables (tried): `PRE_COMMIT_TO_REF`, `PRE_COMMIT_LOCAL_BRANCH`, `PRE_COMMIT_REMOTE_NAME`, `PRE_COMMIT_REMOTE_BRANCH`. A run with one of them is a push, every other one is a start by hand.
- The commit is `TO_REF^{commit}`, or that of the local branch: for the first push of a project pre-commit gives no `TO_REF` (tried). It can be the object of a tag. What git cannot resolve ends the run with 1.
- `PRE_COMMIT_FROM_REF` is not used. After a forced push prek gives another commit than pre-commit, and for a new branch both give one that can be much older than what the remote has (tried).
- The commits to compare with: the lines with `-` of `git rev-list --boundary COMMIT --not --remotes`, and of these only those that no other one contains (`git merge-base --independent`). An old one beside a newer one comes from a branch that has merged `main`; with it a line that `main` has corrected, and the merge brings back, would not count. When the branch itself was pushed with this line, it does not count: the user has not written it in this push.
  When `rev-list` prints nothing, a remote has the commit, and no line counts. When it prints commits and no boundary, all lines count; `git rev-parse --is-shallow-repository` decides about the notice.
- The old tip of a rewritten branch is `refs/remotes/<remote name>/<branch>`, when it is there and no ancestor of the commit. The runners name the remote branch in full, `refs/heads/feat` (tried). Another mapping of the remote is not looked at: then the lines of this branch that were pushed before count once more. By hand it is `@{push}`; without one there is no old tip.
- Each question to git has `--no-replace-objects`: `git replace` changes only what this clone sees, and not what a push sends.
- By hand the tip is `HEAD` for these questions. When a remote has it, `HEAD` itself is the one commit to compare with. A repository without a commit has none, and all lines count.

### 3. The added lines

- git counts lines by the line feed, clang also by a carriage return alone. A file on the disk that has such a one counts with all its lines.
- For each commit to compare with one question, from the top of the repository: `git --no-optional-locks diff --raw -z -p -U0 -M -l0 --inter-hunk-context=0 --submodule=short --ignore-submodules=none --no-relative --no-ext-diff --no-textconv --no-color --text B COMMIT`. It answers with one record for each file, with its modes and its name between zero bytes, and then the patch.
  The parts of the patch that begin with `diff --git` have the order of the records, one for each, but two for a file whose type has changed (tried with 19 kinds of changes and 20 settings of the user that could disturb this). So no name has to be read from a text with quotes. When the numbers do not fit, the run ends with 1. Only the numbers of the lines `@@` are read.
  This question may take ten minutes instead of one: with `-l0` git compares each removed file with each new one, and 3000 files that were moved and changed took 22 seconds (tried). With a limit for their number git would take moved files for new ones, and all their old lines would count.
- By hand the same question without `COMMIT` compares with the files on the disk. It gets a copy of the index with its time (`GIT_INDEX_FILE` in the temporary folder of the run) and `diff.autoRefreshIndex=true`, because git writes into the index here, also with `--no-optional-locks` (tried), and without that names files that were only touched. It gets `core.splitIndex=false` too: with a split index git writes one half of it into the repository, also when `GIT_INDEX_FILE` names the copy (tried). The files that git would add (`ls-files --others --exclude-standard`) come with all lines, but not what a build has made, by the rule of `files_that_count()`.
- `--text` lets a file count that `.gitattributes` or its size makes a binary one. A file that was a link or a submodule before counts with all its lines; what is one now counts with none.
- A line counts when each of these answers has it: the numbers are those of the pushed commit in all of them. The files are chosen afterwards: with a path in the question git would take a file that was moved from outside of the project for a new one.
- Files that end like C or C++ (`sources.py`) below the project count. When all lines count, the files come from `git ls-tree -r -z`, with their modes, and by hand from `git ls-files --cached --others --exclude-standard`, as far as they are on the disk. "All" is a value of its own and no long list.
- For clang a carriage return without a line feed ends a line, and for git it does not. All lines of a file with one count, because the numbers of the two differ behind it.

### 4. The work tree

- The commit that is checked out has to be the pushed one, not only one with the same files: then one question, `git --no-optional-locks status --porcelain=v2 -z --untracked-files=no --ignore-submodules=untracked`, has staged and other changes and the submodules, whatever the settings of the user are (tried). It is asked for the whole repository.
- A changed file that is not on the disk refuses the push, and so does a `.clang-tidy` in its folder or above it that git knows: a sparse checkout does not show either as a difference. For a changed header this holds for the settings above every source of the project that is on the disk: it is looked at through one that includes it, and nobody knows yet which one that is. What a user has hidden from git with `--assume-unchanged` stays hidden from the hook too.
- Files that git does not know: one question for all untracked files of the repository that are not ignored, once in step 3 and once more in step 7, because a file can come meanwhile. A `.clang-tidy` among them, in the project or above it, refuses the push both times, but not one in another repository below the project, whose settings count for nothing here; the sources in the commands of the build, and the files that the sources that were looked at include, refuse it in step 7. What `files_that_count()` takes for the work of a build is taken out. Of these paths only the folder is resolved: a link that nobody has added has its own name and not that of its target. The links to folders on the way to an included file count too.

### 5. The build

- It is a build of the command like those of `check`, with the name `strict-gcc`, in `build/pre-push/strict-gcc`. So `build/pre-push` stays and has the lock for the whole run, and all rules of `check_folders.py` hold without a second set of them. The preset `strict-gcc` of the project counts for it.
- What the hook needs wins over the preset and `-D`: `-G Ninja` with the program Ninja, `CMAKE_UNITY_BUILD=OFF`, `CMAKE_EXPORT_COMPILE_COMMANDS=ON`, and `--compile-no-warning-as-error`. This is known before the program that builds is chosen, so that a preset for another generator is no error. Below the preset it is `Release`, as in `check`, and has `CMAKE_AUTOGEN_ORIGIN_DEPENDS=OFF`: otherwise moc and uic of a target wait until every library that it is linked with is compiled. In KeePassXC its command line needs 9 compiled files before instead of 130, and a test 166 instead of 311 (tried). A target with a custom command of its own, such as one for D-Bus, still waits for its libraries: CMake gives each such command all that the target needs, and nobody can tell whether it does.
- Before each configuring `CMakeCache.txt`, `compile_commands.json` and `.cmake`, with the answers of the file API, are removed, through the open folder and following no link. So the plan is that of a new folder, no list of commands is from another run, and nobody has to find out whether an option, a Qt, a compiler or a default in the `CMakeLists.txt` is still the same. Tried with a changed default, a `-D` of the run before, a value that plain CMake has set, another compiler in `PATH` and behind the same link: each time the build was that of a new folder, but for generated files whose rule is gone.
  Generated files and objects stay, and Ninja makes again what has another command. It costs less than a second for each push. `cmake --fresh` also removes `CMakeFiles` with the objects in it: 33 compiles instead of one (tried).
- A folder is used again when it has a mark, `devflow4qt-finished.txt`, with the text of the Qt and the compilers with their versions, as `check` prints them. The hook removes the mark before it changes anything in the folder, and writes it when the run in it has come to its end, also with an error, unless a program was stopped or a file could not be made. So a run that is killed at any moment leaves a folder that the next one empties.
  When the build that was just configured has another text, the folder is emptied too: Ninja does not notice another compiler behind the same path, and would keep a program of the project that the old one has built (tried).
- **What a source needs before it is compiled** are the inputs of its object file: `ninja -t query <object>` names them, also those that must only be there before it. All but the source itself, when it is no generated file, the binary form of a precompiled header, and the file of a module of C++ are then the targets of the build. Tried with `ui_*.h`, `moc`, D-Bus, a QML module, headers of custom commands and targets, `OBJECT_DEPENDS`, a generated source and a `FILE_SET`: 42 of 64 sources could not be read before, and afterwards only one, for which CMake writes no rule and the whole build fails too. The name that CMake gives to these files as a group, `cmake_object_order_depends_target_<target>`, is not enough: a `FILE_SET` has a second one.
  Ninja 1.11 and 1.13 give the same text, one block for each object. The object is named by the field `output` of its entry, from the build folder; for a name with `$` the `-o` of the command is another one. Older versions of CMake than 3.26 have only this. An object that Ninja does not know refuses the push. Ninja is asked about 5000 objects at once, because Linux limits the length of a command.
- When configuring, asking Ninja or making a file fails in a folder that was used again, it is emptied, and everything from configuring on runs once more: the commands, the targets and the choice of sources come from the new build. The messages of the first try are printed as they come, and a line before the second one says why it comes. A refusal for safety, a stop, and a finding are no reason for a second try. When clang cannot read a source in such a folder, the output names the folder: a generated file whose rule is gone can lie in it.
- `carry_out()` is cut into configuring, which returns what is known of the configured build, and building named targets, which starts nothing without a target. `carry_out()` itself stays for the other commands.
- The offered command for another Qt is one of `build`, not of `hook`: it makes `build/dev` with this Qt, which later pushes take over. So `Arguments` of the plan are those of `build` with `--project`.

### 6. Sources and headers

- A changed source is looked at when `compile_commands.json` has an entry for it, links resolved; its object file need not be there. `hidden_in_unity()` finds those of a unity build that the property of a target has switched on: 1. Without the file or with an empty list: 1. A source with several entries keeps all of them, as in `check`.
- First what the changed sources need is made. Then the compiler is asked which files each of them includes: with the command of the entry and the variables of the preset, without all options that write a file (`-c`, `-o`, `-MD`, `-MF` and their like), without a binary precompiled header, and with `-M`: `-MM` leaves out what a precompiled header brings in (tried). `-MF - -o /dev/null` at the end wins over the same options in a file that the command names with `@`; an answer that does not begin with the source is an error. The answer has the form of a Makefile. There is no `-MG`, because everything is made by then, and a file that is missing could hide others.
- A header that none of them includes is looked for in the other sources of the project whose settings switch a check on, in two groups: those with the name of the header without its ending, then all others. For each group what its sources need is made first, and then they are asked; so no answer is from before its files were made. The first source by its path that includes the header is looked at too. The last ones to be asked are the files of a unity build: when one of them includes the header, the push is refused as for a changed source.
- Otherwise the header is named as one that no source with a check includes, together with the first source that the compiler could not read or whose files could not be made. That refuses nothing: an optional program that needs something else on the computer would refuse every push of such a header. But when the message of the compiler about a source names the header as a place, the source includes it, and what is wrong is in or below the header. Then the push is refused with this message, as for a changed source that the compiler cannot read.
- When a file could not be made in a folder that was used again, and a header stays without a source, everything runs once more in an empty folder: what an earlier run has left can be the reason.
- The compiler of the build answers, not clang. A header that is included only for one of the two (`#ifdef __clang__`) can be left out, or be called looked at although clang has not seen it. The help says so.
- `HeaderFilterRegex` is an expression of LLVM, compared with a path as clang writes it, so the tool does not judge it: clang-tidy gets the settings unchanged, and a notice says that this setting, or `ExcludeHeaderFilterRegex`, decides.
- Not done: clang-tidy with the header alone. It takes the options of another source without a word, and reported errors that are none in 3 of 9 cases (tried).

### 7. The look and what counts

- The look is that of `check`: one process for each source, the same settings, the same copy of the commands, without the options that clang refuses. The folder of the copy from the last run is removed before, through the open build folder and without following a link.
- clang-tidy gets no `--line-filter`. It compares the ends of names as they are written, so a header that is reached by `-I../common` would be lost without a word, and an empty list of lines means the whole file (tried). The tool reads the whole output, as `check` does. The time is the same: clang-tidy filters only what it prints.
- A finding counts when it counts for `check` (its file is one of the project, and not one of a build or below settings without a check), and its place, or the place of a line `note:` in it, is one of the added lines, links and `..` resolved. This is decided for each finding before the same one from another source is left out.
- An error of clang counts wherever it stands. After it the push is refused with 1.
- A finding that is no error by the settings is shown and counted for the last line.
- With C++20 a source can need the file of a scan for modules; Ninja names it like any other input (tried with clang 18). A source that imports a module is not looked at, like the module itself: the compiled module is no target of Ninja, and clang-tidy could not read that of another compiler.
- CMake begins the text of a precompiled header with `#pragma GCC system_header`, or `clang` in the place of `GCC`, and clang shows no finding in the headers of the project that stand in it. So the copy of the commands names a copy of this file without the line; a header of a folder for system headers stays one there. This holds for `check` too.
- For each changed file the result has what became of it: looked at, through which source, or why not. The last line counts files, not sources.

### 8. The two hooks

- `.pre-commit-hooks.yaml` has `devflow4qt-format` (`entry: devflow4qt format`, `args: [--]`, `stages: [pre-commit]`, `require_serial: true`, `files` with the names of `sources.py`; a test compares both) and `devflow4qt-pre-push` (`entry: devflow4qt hook pre-push`, `stages: [pre-push]`, `always_run: true`, `pass_filenames: false`, `verbose: true`). Without `always_run` both runners skip the hook for a branch that is not checked out, and for two branches at once (tried).
- `args: [--]` keeps a file such as `--project=other.cpp` from being read as an option. The example for a project in a folder has `args: [--project, app, --]`.
- `language: python`, without a version: prek gets a Python that fits by itself, pre-commit takes the one that runs it. The example in the help has `default_language_version` for that.
- `devflow4qt format` leaves out named files that are not in the project, and then ends with 0 (tried), so two projects in a repository need no `files:` of their own.
- A command that is offered starts with `devflow4qt` only when it belongs to this installation, as now, and is in a folder of `PATH` that is not the one of the environment in which the tool runs. A runner puts this folder there only for the hook. Then the line names the Python of this environment.
- `hook` has one word for the hook, `pre-push`, and one parser, so `hook --help` and `hook pre-push --help` print the same.

## Risks

- The text of `ninja -t query` is no promise of Ninja. The project can fix another version in `uv.lock`; a text that the tool does not understand refuses the push with 1 and names the version. A test builds a project with every kind of generated file.
- A header-only push asks many sources, and makes what they need, in a project where no source has the name of the header. That is slow once, because the files stay.
- A first push of a whole project takes minutes: 138 s for 23 sources on two processors under load (tried). The help says that a server can end the waiting connection.
- A link in git that leads over another link, which nobody has added, is not noticed: the build has the resolved name, and only the first link is known to git.
- The refactoring takes `looking.py` out of a step that has just been reviewed, and cuts `carry_out()`, which four commands use. Their tests stay as they are and have to pass.
