# Design

How the hooks work. The requirements are in `specs/`, what a user can notice in `decisions.md`. "Tried" means on Linux with git 2.43, prek 0.5.7, pre-commit 4.6.2, clang-tidy 23.1.8, CMake 4.4.5 and Qt 6.8.3, in small projects.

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
| `hook_build.py` | new: the build in `build/pre-push`, whether it is used again, and making the files that some sources need |
| `includers.py` | new: which headers a source includes, and choosing a source for a header |
| `looking.py` | the settings files of a run and the look at the sources, taken out of `analyzing.py`; which findings count becomes an argument |
| `check_folders.py` | the place and the name of the user of the folders become arguments; a folder can be kept instead of emptied |
| `compile_commands.py` | entries without an object file; a copy that replaces the one of the last run |
| `clang_tidy.py` | the places of the notes of a finding; the value of `HeaderFilterRegex` |
| `suggest.py` | the folder in `PATH` that a runner has put there does not count |
| `sources.py` | the names of C and C++ for others; questions to git about given files |
| `cli.py` | the command `hook` with the word that names the hook |

`.pre-commit-hooks.yaml` stands at the top of the repository.

## Decisions

### 1. The order of a push

1. Arguments, the folder of the project, the variables that git gives to its hooks: they go for the whole run (`ignore_of_caller()`), so that neither a question of the tool nor `FetchContent` works in the repository of the user by mistake. The variables that `check` leaves out go too.
2. What the runner has told, the pushed commit, the commits to compare with, the added lines (2, 3). Without a line of C or C++ in the project the run ends with 0.
3. The work tree is compared (4). Settings files that git does not know are looked for here, too.
4. The settings: no `.clang-tidy` ends with 0 before anything is installed; then clang-tidy, and what each settings file means. No check that is switched on ends with 0.
5. CMake and Ninja, the plan of the build, the lock of `build/pre-push`, and whether the folder is used again or emptied (5).
6. Configuring; the sources and headers that are looked at (6); making what they need; the look (7).
7. The work tree is compared once more. Then the notices and the last line.

Started by hand the steps 3 and 7 are left out, and 2 reads the files on the disk. A dry run ends after the plan of 5: it prints how the folder would be configured, and names what only a real run can know.

### 2. What was pushed

- prek and pre-commit read what git writes to the hook, and tell the rest by variables (tried): `PRE_COMMIT_TO_REF`, `PRE_COMMIT_LOCAL_BRANCH`, `PRE_COMMIT_REMOTE_NAME`, `PRE_COMMIT_REMOTE_BRANCH`. A run with one of the first two is a push, every other one is a start by hand.
- The commit is `TO_REF^{commit}`, or that of the local branch: for the first push of a project pre-commit gives no `TO_REF` (tried). It can be the object of a tag. What git cannot resolve ends the run with 1.
- `PRE_COMMIT_FROM_REF` is not used. After a forced push prek gives another commit than pre-commit, and for a new branch both give one that can be much older than what the remote has (tried).
- The commits to compare with: the lines with `-` of `git rev-list --boundary COMMIT --not --remotes`. When it prints nothing, a remote has the commit, and no line counts. When it prints commits and no boundary, all lines count; `git rev-parse --is-shallow-repository` decides about the notice.
- The old tip of a rewritten branch is `refs/remotes/<remote name>/<remote branch>`, when it is there and no ancestor of the commit. By hand it is `@{push}`. As an ancestor it would be wrong: it can be older than a boundary after a merge.
- By hand the tip is `HEAD` for these questions. When a remote has it, `HEAD` itself is the one commit to compare with. A repository without a commit has none, and all lines count.

### 3. The added lines

- For each commit to compare with: `git diff --name-status -z -M`, then `git diff -U0 -M --diff-filter=AMR`, both with `--no-ext-diff --no-textconv --no-color --text`, against the pushed commit, or by hand against the work tree. The parts of the second answer that begin with `diff --git` have the order of the names in the first one, so no name has to be read from a text with quotes. Only the numbers of the lines `@@` are read.
- `--text` lets a file count that `.gitattributes` or its size makes a binary one. A file that was a link before counts with all its lines.
- A line counts when each of these answers has it: the numbers are those of the pushed commit in all of them. The files are chosen afterwards: with a path in the question git would take a file that was moved from outside of the project for a new one (read).
- Files that end like C or C++ (`sources.py`) below the project count, links and what is in a submodule do not. By hand the files that git would add (`ls-files --others --exclude-standard`) come with all lines.
- All lines are one value of their own and no long list, because the first push of a project has every file.

### 4. The work tree

- The commit that is checked out has to be the pushed one, not only one with the same files: then one question, `git status --porcelain=v2 -z --untracked-files=no --ignore-submodules=untracked` with `--no-optional-locks`, has staged and other changes and the submodules. It is asked for the whole repository.
- A settings file counts for a changed file when it is in its folder or above it in the repository, as clang-tidy looks for it. Each that git would add (not ignored) refuses the push.
- The same question, about files that git would add, is asked for the sources in the commands of the build, before the look, and for the headers that the sources that are looked at include. What lies below the folder `build` of the project is taken out before.

### 5. The build

- It is a build of the command like those of `check`, with the name `strict-gcc`, in `build/pre-push/strict-gcc`. So `build/pre-push` stays and has the lock, while the folder in it is emptied, and all rules of `check_folders.py` hold without a second set of them. The preset `strict-gcc` of the project counts for it.
- Defaults of the tool, for what the preset and `-D` leave open: `Release`, `CMAKE_EXPORT_COMPILE_COMMANDS=ON`, `CMAKE_AUTOGEN_ORIGIN_DEPENDS=OFF`. The last one keeps CMake from building whole libraries before `moc` runs: 12 instead of 32 compiled files for all targets of the trial project (tried). What the hook needs wins over the preset: `-G Ninja` and `CMAKE_UNITY_BUILD=OFF`. Warnings are not made errors.
- The plan is always that of a new folder, as in `check`. Its command, the variables that it sets, the preset, and the variables of the caller that CMake can read for a new build (those that `check` protects: `CC`, `CXX`, `CMAKE_*`, `*_ROOT`, `*_DIR`) are written as text into `devflow4qt-pre-push.txt` in the folder, after CMake has configured it. The folder is used again when this text is the same, byte for byte. So nobody has to compare a Qt or a compiler, and an option of a start by hand makes another text.
- Used again means: the proof of the folder is checked as before emptying it, and then the same command configures it once more, which takes under a second (tried). When configuring or making a file fails in a folder that was used again, it is emptied and everything from configuring on runs once more. The messages of the first try are printed as they come, and a line before the second one says why it comes.
- What a source needs before it is compiled: its target is in the path of its object file, `CMakeFiles/<target>.dir/`, and `cmake_object_order_depends_target_<target>` makes everything for it (tried with AUTOUIC, D-Bus, a QML module and a custom command). This name is one of the inside of CMake. When Ninja does not know it, the push is refused with 1, and the message names the version of CMake.
- The offered command for another Qt is one of `build`, not of `hook`: it makes `build/dev` with this Qt, which later pushes take over. So `Arguments` of the plan are those of `build` with `--project`.

### 6. Sources and headers

- A changed source is looked at when `compile_commands.json` has an entry for it, links resolved; its object file need not be there. `hidden_in_unity()` finds those of a unity build that the property of a target has switched on: 1. Without the file or with an empty list: 1.
- For a header the compiler is asked with the command of a source, without `-c` and `-o`, with `-MM -MG`: it names all files that the source includes but those of the system, also when some of them are not made yet (tried, about 0.1 s for each source).
  The sources are asked in three groups, and the first group with a source that includes the header ends the search: those that are looked at anyway, those with the same name without its ending, all others of the project. Within a group the first one by its path counts. A source counts only when its settings switch a check on and its `HeaderFilterRegex` lets the header through.
- When a header is left without a source after that, what all sources need is made, and those for which `-MM -MG` has named a file that was not there are asked again. Only then is the header named as one that no source includes.
- `HeaderFilterRegex` is a regular expression of LLVM. The tool reads it with `re` of Python, only to say that a header is left out: what counts is decided by clang-tidy, which gets the settings unchanged. An expression that Python does not take, or with `[[:`, leaves nothing out.
- Not done: clang-tidy with the header alone. It takes the options of another source without a word, and reported errors that are none in 3 of 9 cases (tried).

### 7. The look and what counts

- The look is that of `check`: one process for each source, the same settings, the same copy of the commands, without the options that clang refuses. The copy replaces that of the last run by a rename.
- clang-tidy gets no `--line-filter`. It compares the ends of names as they are written, so a header that is reached by `-I../common` would be lost without a word, and an empty list of lines means the whole file (tried). The tool reads the whole output, as `check` does, and a finding counts when its place, or the place of a line `note:` in it, is one of the added lines, links and `..` resolved. The time is the same: clang-tidy filters only what it prints.
- An error of clang counts wherever it stands. After it the push is refused with 1.
- A finding that is no error by the settings is shown and counted for the last line.

### 8. The two hooks

- `.pre-commit-hooks.yaml` has `devflow4qt-format` (`entry: devflow4qt format`, `stages: [pre-commit]`, `require_serial: true`, `files` with the names of `sources.py`; a test compares both) and `devflow4qt-pre-push` (`entry: devflow4qt hook pre-push`, `stages: [pre-push]`, `always_run: true`, `pass_filenames: false`, `verbose: true`). Without `always_run` both runners skip the hook for a branch that is not checked out, and for two branches at once (tried).
- `language: python`, without a version: prek gets a Python that fits by itself, pre-commit takes the one that runs it. The example in the help has `default_language_version` for that.
- `devflow4qt format` leaves out named files that are not in the project, and then ends with 0 (tried), so two projects in a repository need no `files:` of their own.
- A command that is offered starts with `devflow4qt` only when it is in a folder of `PATH` that is not the one of the environment in which the tool runs. A runner puts this folder there only for the hook. Then the line names the Python of this environment.
- `hook` has one word for the hook, `pre-push`, and one parser, so `hook --help` and `hook pre-push --help` print the same.

## Risks

- `cmake_object_order_depends_target_<target>` can change with a version of CMake. The version is locked by the tool, and a test builds a project with every kind of generated file.
- A first push of a whole project takes minutes: 138 s for 23 sources on two processors under load (tried). The help says that a server can end the waiting connection.
- What git does in a repository with settings such as `diff.noprefix`, `diff.renames` or `status.submoduleSummary`: the options above win over them; a test runs with such settings.
- The refactoring takes `looking.py` out of a step that has just been reviewed. Its tests stay as they are and have to pass.
