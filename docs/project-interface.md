# What the tool uses of a project

A project needs one thing for the tool: a `CMakeLists.txt` that asks for Qt 6, for example with `find_package(Qt6 ...)`. The tool
finds out the rest by itself, uses what is there, and does without what is not.

What the tool finds out, a user can also set by hand when calling a command, and the option wins. Only `--qt-modules` adds to
what was found. A version of Qt that the project itself does not accept is refused.

This page is the target for version 0.5.0. A part is binding from the release whose commands use it, and `CHANGELOG.md` names that
release. So far there are `build`, `test`, `run`, `format`, `check` and `hook`, and all use the folder of the project. `build`, `test` and `run` use the presets, the
versions of CMake and Ninja, and the builds `dev`, `release` and `asan` with their folders, `test` also the tests with their labels, and `run` the
programs and their rule for the installation. `format` uses the files of the table below, their settings, and the versions of clang-format and
gersemi. `check` uses what `build`, `test` and `format` use, the builds `strict-gcc` and `asan` in `build/check`, `.clang-tidy`, and the version of clang-tidy.
`hook` uses the build `strict-gcc` in `build/pre-push`, `.clang-tidy`, the versions of CMake, Ninja and clang-tidy, and the commits and the remotes of git.
Everything that names another command is still to come.

On the computer the tool needs uv, with which it installs its other programs. `format` and `check` need git too, when they have to find the files of a folder or of the
whole project; files that are named are formatted without it. `hook` always needs git, and the hooks need prek or pre-commit.

## What the tool finds out

| What | From where | By hand |
|---|---|---|
| the folder of the project | the current folder or one above it, up to the one with `.git`, whose `CMakeLists.txt` calls `project()`. When there are several, the user has to name one | `--project` |
| version and modules of Qt | what the project asks of CMake ([adr-0005](decisions/0005-cmake-tells-which-qt-a-project-needs.md)) | `--qt-version`, `--qt-modules`, `--qt-path` |
| programs and libraries, and which of them have a rule for the installation | the file API of CMake. An older CMake, which a project can name, does not list libraries that consist only of headers: 3.28.3 does not, 4.4.5 does. `run` starts an executable target, also one of a test, by the name of the target, not of its file; without a name the only one, and when there are several, it names those that are installed first. The program gets the variables of the caller, not those of the `environment` of a preset, which counts for configuring and building | the name of the program for `run` |
| tests and their labels | CTest: the tests that are registered in the build folder, for which the `CMakeLists.txt` of the project folder has to call `enable_testing()` or `include(CTest)`. Some, such as those of `gtest_discover_tests()`, are known only after the build. A label is one of the property `LABELS`, and the other properties count as for CTest too. When there is no test, the tool looks at `BUILD_TESTING` in the build folder for its advice. Only the default target is built, so a test whose program is not part of it, or that needs an installation, has to see to this itself. Test presets are not used, also not their file of resources | names and labels for `test` |
| the new lines of a push | git: the lines of the pushed commit, which prek or pre-commit names, that are new against the newest commits of all remotes, as the clone knows them | a start by hand takes the files on the disk instead of a pushed commit |

`format` changes files with these names below the folder of the project that git tracks or would add, and those that the user names. Links, submodules and
other git repositories do not count. What git does not track below a folder with a `CMakeCache.txt` counts only when the user names the file. The same
holds for the installed programs of the tool, when its folder of data is in the project:

| Kind | Names | Program | Settings that switch it on |
|---|---|---|---|
| C and C++ | `.c`, `.cc`, `.cpp`, `.cxx`, `.C`, `.h`, `.hh`, `.hpp`, `.hxx`, `.inl`, `.ipp`, `.tpp`, `.ixx`, `.cppm` | clang-format | `.clang-format` or `_clang-format` |
| CMake | `CMakeLists.txt`, `.cmake` | gersemi | `.gersemirc`, which can be empty |

The settings count for the files in their folder and below it, up to those of the next settings file. They can also stand above the project, up to the root of the git work tree; outside of a repository, up to the folder of the project.
A file without settings is left out, also when its `.clang-format` has no section for its language: from clang-format 14 on only the nearest one counts,
and an older version goes on upwards to the next one. So is a file that its
settings leave out, with `DisableFormat: true` or `disable_formatting: true`, or, from clang-format 18 on, with a
`.clang-format-ignore`. CMake files whose `.gersemirc` names `extensions` are left out too, because gersemi would run these as programs. Templates such as
`config.h.in` are no valid code before CMake has filled them in, so they do not count, and QML does not yet.

`project()` counts when the text of this `CMakeLists.txt` calls it, also within `if()`, but not in a comment or in an argument. The tool
runs no code of CMake to find this out.

## What the tool uses when it is there

| What | For | Without it |
|---|---|---|
| every preset for configuring in `CMakePresets.json` and `CMakeUserPresets.json` that is not hidden and not switched off on this computer. One with several configurations in one folder is refused | the build with its name, with the settings of the preset, also when they differ from the table below, and in its folder, or in `build/<name>` when it names none. `check` and `hook` take only the settings | `dev`, `release` and `asan` of the table below are always there: the tool sets such a build up itself, in `build/<name>`. The other two are only for `check`, and `strict-gcc` also for `hook` |
| versions in the group `dev` of the `pyproject.toml` in the folder of the project, not of one above it, fixed by its `uv.lock`, which for a member of a uv workspace is in the root of the workspace. uv takes the version for this computer when the file names several. clang-tidy has to be 15 or newer, gersemi 0.28.0 or newer, and the version of PyYAML that the file fixes is used with it | CMake, clang-format, gersemi, clang-tidy and the other programs that the tool installs | the versions that the tool names ([adr-0006](decisions/0006-the-tool-names-the-versions-of-its-programs.md)) |
| the settings of a formatter or an analyzer, in any file that the program itself reads, such as `.clang-format`, `.gersemirc` or `.clang-tidy` | the step of `check`, `format` and `hook` that these settings belong to | the step is left out, and the output names it and the missing settings. `format` leaves out the files without settings and names them; for the whole project it ends with 2 when no file has settings |
| an installation component `qt` that copies Qt, made with the deploy script of Qt and marked with `EXCLUDE_FROM_ALL`. The program has to look for Qt beside itself, which `qt_standard_project_setup()` sees to | `install --with-qt` | `--with-qt` is refused. `install` does what the project says: when its deploy script is not marked with `EXCLUDE_FROM_ALL`, every installation copies Qt |
| `definitions` in `.gersemirc`: files with the commands of the project and their keywords | `format`, beside the definitions of common commands of Qt that the tool brings; for a command that both define, those of the project count | gersemi leaves the arguments of a command that it does not know as they are, and `format` names the command |
| `.pre-commit-config.yaml` | `setup hooks` | the part shows an example and changes nothing |

`.gitignore` should name `/build/` and `/.qt`, which the tool makes.

## Builds

| Name | Build | For |
|---|---|---|
| `dev` | Debug | daily work |
| `release` | Release | `install` |
| `asan` | GCC, or the compiler that the caller names, Debug, with the sanitizers for addresses, leaks and undefined behavior and the assertions of the standard library | daily work, `check` |
| `strict-gcc` | GCC, or the compiler that the caller names, Release, the warnings of the compiler are errors. The project says which warnings there are | `check`; `hook`, there always with Ninja, without a unity build, and no warning is an error |
| `coverage` | GCC, Debug, counts the lines that ran | a step of `check` that is not there yet, see [to do](todo.md#more-steps-of-check) |

A new build folder gets the Qt of `--qt-path`, otherwise the one that a preset or `-D` names with a variable of CMake, otherwise the one that `setup qt` has chosen, otherwise the one
that CMake finds, as it always does. When neither an option nor a preset names one, `check` and `hook` first take that of the build `dev`, if there is one. The tool hands it over beside `CMAKE_PREFIX_PATH`, which still counts for other libraries. CMake does not look into
`~/Qt`, the usual place of the official installer. The tool looks there only to name the versions that a user could choose. A build
folder keeps its Qt.

The tool brings its own Ninja. A preset or a build folder that already names the path of another one keeps it as long as it is there, also one of an earlier version of the tool.

In a new build folder, also in that of a preset, the tool switches `CMAKE_INSTALL_RPATH_USE_LINK_PATH` on, unless the user, the preset or a `set()` of the project sets it; a default that a project only writes into the cache does not count; otherwise an installed
program does not find a Qt outside of the system. This is for the Qt of this computer, not for a copy beside the program.

Who also builds with plain CMake after `setup qt` can put the link `.qt` into a preset, behind the variable of the caller:
`"environment": {"CMAKE_PREFIX_PATH": "$penv{CMAKE_PREFIX_PATH}:${sourceDir}/.qt"}`. Without `$penv`, or in `cacheVariables`, the preset
would win over this variable. For installed programs such a preset switches on `CMAKE_INSTALL_RPATH_USE_LINK_PATH` too, and
`CMAKE_FIND_PACKAGE_RESOLVE_SYMLINKS`, because CMake leaves folders of the project out of this path.

## Commit hooks

The hooks for Qt and C++ are in the tool, and a project takes them from its repository in the way of prek and pre-commit. The list of the
hooks that are switched on is the `.pre-commit-config.yaml` of the project, so a project can leave one out and add others, such as those for large
files or for the syntax of YAML. [README.md](../README.md#hooks-for-commits-and-pushes) shows this file.

| Hook | For | What it starts |
|---|---|---|
| `devflow4qt-format` | a commit | `devflow4qt format --` with the C, C++ and CMake files of the commit. It stages nothing, and the runner refuses a commit whose files have changed |
| `devflow4qt-pre-push` | a push | `devflow4qt hook pre-push`, which refuses the push for an error of clang-tidy in a new line of C or C++ |

- `args` of a hook can have options of its command. `--project FOLDER` names a project in a folder of the repository. Those of `devflow4qt-format`
  end with `--`, because the names of the files follow them. `-D` and `--qt-path` are for a start by hand, because all developers share this file: the
  preset `strict-gcc` has the settings for everybody, and `build/dev` the Qt of a clone.
- `default_install_hook_types: [pre-commit, pre-push]` lets a plain `prek install` install both kinds.
- The runner installs the tool with Python 3.12 or newer. prek gets one by itself. pre-commit takes the Python that `default_language_version` names, or its own.
- A push looks at the files on the disk, so in the whole repository these have to be the ones of the pushed commit. A `.clang-tidy`, a source or a header that is used has to be in git, or
  ignored by it.
- A project needs no `pyproject.toml` for this. One that also starts `uv run devflow4qt` names the version of the tool in both places.

## For a start through `uv run`

A suggestion for a project that starts the tool as `uv run devflow4qt` and uses Python for nothing else. A project that is also a
Python package keeps its own arrangement and adds `devflow4qt` to a group.

| Part | What it holds |
|---|---|
| `[project]` | `name` and `version`, which uv demands, such as `dev-tools` and `0`; `requires-python` with 3.12 or newer, because uv cannot lock the tool for an older Python |
| `[dependency-groups]` | `flow` with one exact version of `devflow4qt` |
| `[tool.uv]` | `package = false` and `default-groups = ["flow"]`, so that a start loads only the tool and not what is in the group `dev` |
| `[tool.uv.sources]` | only as long as the package is not on PyPI: the address of the archive of a release, `https://github.com/frostasm/devflow4qt/archive/refs/tags/vX.Y.Z.tar.gz`, for which uv needs no git. The version then stands only there, and `flow` names `devflow4qt` without one, because uv does not notice when both differ |

## What the tool makes in a project

| Where | What |
|---|---|
| `build/<name>` | the builds, or the folders that the presets of the project name for them |
| `build/install` | the usual place of an installation, made anew every time |
| `build/check` | the builds of `check`, which never uses the folder of a preset; every build starts from an empty folder. A report of tests there is that of the last run which had this step |
| `build/pre-push` | the build of the hook for a push, in the folder `strict-gcc` there. What was made in it stays for the next push, but every run configures it from nothing. The hook empties it when the last run was stopped, when the Qt or a compiler is another one, and when the project cannot be configured or a file cannot be made in it |
| `devflow4qt-finished.txt` in `build/pre-push/strict-gcc` | the mark that the last run of the hook has come to its end, with the Qt and the compilers of the build. Without it the next run empties the folder |
| `devflow4qt-info.txt` in each of these folders | the version and the folder of the Qt of this build, and the path of the project |
| `CTestTestfile.cmake` in each folder of a build | CMake writes these lists of tests, and `test` adds a comment at their end before it configures. CMake writes each list anew where testing is on. One that still has the comment, or that was not known and is older, is from an earlier run: `test` then ends with 2, or with 1 after the build, instead of running old tests, and says what helps. The lists of another build in the folder stay as they are, and those of a repository that the project does not use |
| `Testing/Temporary/devflow4qt.xml` in the build folder | the report of the last `test` in the format of JUnit, beside the log of CTest |
| `.qt` | a link to the Qt that `setup qt` has chosen |
| `.devflow4qt-…` beside a source file | the new content that `format` was writing when it was killed. No run takes it for a source; delete it |
| `.venv/` | made by uv, not by the tool: for a start through `uv run` |
| `.vscode/` | tasks and the debugger, from `setup vscode` |
| the hooks of the git repository | those of prek, from `setup hooks` |

`devflow4qt-info.txt` lets `build` notice a change of Qt, also one that plain CMake has made. A folder without this file, which only
plain CMake has configured, keeps its Qt and gets the file.

`build/install`, `build/check` and `build/pre-push` in the project belong to the tool, which empties them with everything in them. `check` and `hook` empty only the folders of the builds that they are about to make, and none that is a link, that the same command has not made for this project, or in which git knows a file: they then end with 2. A preset can name `build/` itself, also beside
other builds in it, but not one of these three or a folder in them, nor one that holds the project: the command then ends with 2 and removes nothing.

Outside of the project a folder can hold files of somebody else, or be shared by two projects by mistake. There the tool empties or removes a folder only when its
`devflow4qt-info.txt` names this project. It does not use a build folder whose `CMakeCache.txt` names another project.

Outside of the project the tool writes into its folder of data, which is `devflow4qt/` in `XDG_DATA_HOME`, when this is an absolute path, or else in `~/.local/share`, the caches of uv and prek, temporary folders, and the folders
that a user gives to `install` and with `--qt-install-dir`. `setup system` installs packages of the system.

## Compatibility

This page is a part of the public interface, like the commands, their options and the exit statuses. A change that a
project has to follow is incompatible. `CHANGELOG.md` says what to change in a project.

When something that is there is wrong, such as a preset that CMake cannot read, the command names it. The exit statuses are
those of [adr-0002](decisions/0002-four-exit-statuses.md).

## Open

These points are decided with the requirements of the commands:

- Where `check` reads the C++ standard of a library, and how it tries the library from another project.
- What `install --with-qt` does with a program that does not look for Qt beside itself.
- Whether a program can come from another index or from a folder when `uv.lock` names one. Not tried yet.
- Not tried yet: builds without presets that are the same as those of the presets.
