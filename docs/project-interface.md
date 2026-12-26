# What the tool expects from a project

The tool is the same in every project. What is special about a project it reads only from the files that this page names.
All of them are useful with plain CMake too, so a project without the tool stays complete.

This page is the target for version 1.0.0. The tool reads nothing of it yet. A part is binding from the release whose
commands use it, and `CHANGELOG.md` names that release.

## For every command

| File | What it has to hold |
|---|---|
| `pyproject.toml`, `[project]` | `name` and `version`, which uv demands, such as `dev-tools` and `0`: the version of the product is in `CMakeLists.txt`; `requires-python` with 3.12 or newer, because uv cannot lock the tool for an older Python |
| `pyproject.toml`, `[tool.uv]` | `package = false` and `default-groups = ["flow"]`, so that a start through `uv run` loads only the tool and not the pinned tools; in a library also `conflicts = [[{ group = "dev" }, { group = "cmake-minimum" }]]`, because uv cannot lock two versions of CMake otherwise |
| `pyproject.toml`, `[dependency-groups]` | `flow` with one exact version of `devflow4qt`; `dev` with the pinned tools: `cmake`, `ninja`, `clang-format`, `clang-tidy`, `cppcheck`, `gcovr`, `gersemi`, `oxfmt`, `prek`, `typos`; in a library also `cmake-minimum` with the oldest CMake that can build it |
| `pyproject.toml`, `[tool.uv.sources]` | only as long as the package is not on PyPI: the address of the archive of a release, `https://github.com/frostasm/devflow4qt/archive/refs/tags/vX.Y.Z.tar.gz`, for which uv needs no git. The version then stands only there, and `flow` names `devflow4qt` without one, because uv does not notice when both differ |
| `pyproject.toml`, `[tool.devflow4qt]` | `kind`, which is `application` or `library`; `program`, what `run` starts, in a library its example: a relative path without `..` in the build folder of a preset |
| `uv.lock` | the exact versions of all groups |
| `.python-version` | the Python of the tool, 3.12 or newer |
| `CMakePresets.json` | the presets for configuring that are described below, and presets for building and testing with the names `dev`, `release` and `asan`, each for the configuration of its name |
| `.gitignore` | `/.venv/`, `/build/` and `/.qt` |

The root of a project is the folder of the nearest `pyproject.toml`, from the current folder upwards, that has the group `flow`
or the table `[tool.devflow4qt]`.

The CMake files ask for Qt as in every project, with `find_package(Qt6 VERSION REQUIRED COMPONENTS ...)`. The tool needs nothing
else for it: CMake tells which version and which modules a project asks for
([adr-0005](decisions/0005-cmake-tells-which-qt-a-project-needs.md)).

An ordinary build makes the program or the library, all tests, and in a library also the example.

## The presets for configuring

| Preset | Build | For |
|---|---|---|
| `base` | hidden; all others inherit from it | |
| `dev` | Debug; says nothing about `BUILD_SHARED_LIBS`, so that a developer can choose | daily work |
| `release` | Release | `install` |
| `strict-gcc` | GCC, Release, warnings are errors, a library is shared | `check` |
| `coverage` | GCC, Debug, counts the lines that ran, a library is static | `check` |
| `asan` | GCC, Debug, with the sanitizers for addresses, leaks and undefined behavior and the assertions of the standard library, a library is static | daily work, `check` |

The generator is Ninja. The preset `base` holds what all have in common:

- `BUILD_ROOT` in its environment holds the place of all builds once. `binaryDir` is `BUILD_ROOT/<preset>` and `installDir` is
  `BUILD_ROOT/install`. The value is `${sourceDir}/build` or a folder outside of the project, never another folder in it. The
  tool reads it without CMake, so it may only use `${sourceDir}`, `${sourceParentDir}`, `${sourceDirName}` and `$penv{NAME}`.
  The tool has no option for this place: plain CMake and an editor would not know it and would use another folder.
- The link `.qt` stands behind the `CMAKE_PREFIX_PATH` of the caller, in the environment of the preset and not in its
  `cacheVariables`. In the cache it would win over a variable of the caller.
- `CMAKE_FIND_PACKAGE_RESOLVE_SYMLINKS` is on. Otherwise CMake takes the Qt behind `.qt` for a folder of the project, and an
  installed program does not find it.
- `CMAKE_EXPORT_COMPILE_COMMANDS` is on.

## Installation

- A program is installed into `bin/`. A library installs its public headers and a CMake package, which asks for the Qt modules
  that its users need.
- An installed program looks for libraries in `lib/` beside its `bin/` first (`$ORIGIN/../lib`), as
  `qt_standard_project_setup()` sets it. Otherwise it would not find the Qt that was copied for another computer.
- `CMAKE_INSTALL_RPATH_USE_LINK_PATH` is on by default, so that an installed program or library finds a Qt that is not in a
  folder of the system. The CMake files set this default and no preset does, because a preset would overwrite the `-D` of a
  developer in the next run.
- An application whose Qt is not in a folder of the system has the component `qt`, which copies Qt for another computer. It is
  marked with `EXCLUDE_FROM_ALL`; otherwise every installation would copy Qt.

## Tests

A test is one file, `tests/unit/tst_<name>.cpp` or `tests/e2e/tst_<name>.cpp`. The name of its program and of the test in CTest is
`tst_<name>`, which is unique in the project. The paths of this table are in the build folder; CTest and the debugger get them
as absolute paths.

| What | Form | For |
|---|---|---|
| program | `tests/tst_<name>` | `setup vscode` |
| labels | the folder, `unit` or `e2e`; the name, `tst_<name>`; the groups of the test, made of letters, digits, `_` and `-`. A group is not called `unit`, `e2e` or `tst_...` | `test` |
| report | `reports/tst_<name>.xml`, in the form `junitxml` of Qt Test, beside the usual text on standard output. It shows skipped and empty tests, which CTest counts as passed | `check` |
| findings | `findings/tst_<name>.asan.<process>` and `.ubsan.<process>`, from `log_path` in `ASAN_OPTIONS` and `UBSAN_OPTIONS`, also from a program that the test starts | `test`, `check` |
| home folder | `HOME` is `tests/home/tst_<name>`; `XDG_CACHE_HOME`, `XDG_CONFIG_HOME`, `XDG_DATA_HOME` and `XDG_STATE_HOME` are its subfolders `cache`, `config`, `data` and `state` | `check` |
| program under test | in an application: `APPLICATION` is the absolute path of the built program, `APPLICATION_VERSION` the version in `project()` | tests in `e2e` |
| environment | `tests/tst_<name>.env`: the variables that the project sets for this test, one `NAME=value` in a line, written anew when they change | `setup vscode` |

The time limit of every test, `TIMEOUT`, is 60 seconds. A test has no property of CTest that lets a disabled, skipped or failed
test pass.

## For `check`, `format` and the commit hooks

- Code is in `src/` and `tests/`, in a library also in `include/` and `examples/`.
- Every build defines `QT_ENABLE_STRICT_MODE_UP_TO` with the minimum version of Qt, such as `0x060800` for 6.8. Qt knows it since
  6.8, where it forbids among others `connect()` to a lambda without a context object.
- `pyproject.toml` has `[tool.typos]` and `[tool.gcovr]`, there with `filter`, the folders that count, and the limit
  `fail-under-line`, which gcovr accepts only as a string such as `"90"`. The other settings are in `.clang-format`, `.clang-tidy`,
  `.gersemirc` and `.oxfmtrc.json`.
- `cmake/AddTest.cmake` holds the CMake function that adds a test. The formatter for CMake files reads its definition there.
- A library has `examples/consumer`, a project of its own, which the build of the library adds with `add_subdirectory()` too. It
  uses the target `<name>::<name>`, where `<name>` is the one in `project()` of the library. When this target is not there yet,
  it takes the library from its sources if the variable `LIBRARY_FOLDER` names their folder, and otherwise with
  `find_package(<name>)`. `BUILD_SHARED_LIBS` chooses the kind of a library that is built from its sources.
- `.pre-commit-config.yaml` has `default_install_hook_types: [pre-commit, commit-msg, pre-push]`; without it prek installs only
  the first one. It starts `uv run --locked devflow4qt hook commit-msg FILE` and
  `uv run --locked devflow4qt hook pre-push`, each in its stage, the second one always and without names of files. The
  formatters it starts directly, as `uv run --locked --group dev TOOL`: without the group a program of the same name from the
  system may run, without a message.

## What the tool makes in a project

| Where | What |
|---|---|
| `.venv/` | the tool itself, made by uv, and the pinned tools |
| `build/dev`, `build/release`, `build/asan` | the builds, the same as those of plain CMake |
| `devflow4qt-info.txt` in each of these folders | the version and the folder of the Qt of this build, and the path of the project. The tool writes it after it has configured the folder, so that `build` can notice a change of Qt |
| `build/install` | the usual place of an installation, made anew every time |
| `build/check` | builds and logs of `check`; every build starts from an empty folder |
| `build/pre-push` | the build folder of the hook for a push, made anew after a change of Qt |
| `.qt` | a link to the Qt that `setup qt` has chosen |
| `.vscode/` | tasks and the debugger, from `setup vscode` |
| the hooks of the git repository | those of prek, from `setup hooks` |

`build/` stands for `BUILD_ROOT` here. A folder outside of the project can hold files of somebody else, or be shared by two
projects by mistake. When `BUILD_ROOT` is outside of the project:

- `install`, `check` and `pre-push` have a `devflow4qt-info.txt` with the path of the project too. The tool empties or removes
  only a folder that names this project there, and changes nothing in another one.
- The folder of a preset can be without this file, because plain CMake makes it too. The tool never empties it, and does not
  use it when its `CMakeCache.txt` names another project.

Outside of the project the tool writes into its folder of data, the caches of uv and prek, temporary folders, and the folder
that a user gives to `install`. `setup system` installs packages of the system.

## Compatibility

This page is a part of the public interface, like the commands, their options and the exit statuses. A change that a
project has to follow is incompatible. `CHANGELOG.md` says what to change in a project.

The tool checks what it reads itself before it builds: `[tool.devflow4qt]` and the presets. When one of them is missing or
wrong, the command names it and ends with status 2; `--help` works all the same. uv, git and CMake report their own
mistakes. A mistake that only CMake, CTest or a step of `check` can find gives status 1, such as a test in a wrong folder. What
is missing on the computer, such as Qt or a compiler, gives status 3 ([adr-0002](decisions/0002-four-exit-statuses.md)).

## Open

- Where `check` reads the C++ standard of a library, with which it builds the example. This is decided with the requirements
  of `check`.
