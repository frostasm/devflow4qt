# What the tool expects from a project

The tool is the same in every project. What is special about a project it reads only from the files that this page names.
All of them are useful with plain CMake too, so a project without the tool stays complete.

This page is the target for version 1.0.0. The tool reads nothing of it yet. A part is binding from the release whose
commands use it, and `CHANGELOG.md` names that release.

## For every command

| File | What it has to hold |
|---|---|
| `pyproject.toml`, `[tool.uv]` | `package = false` and `default-groups = ["flow"]` ([adr-0003](decisions/0003-the-tool-has-a-dependency-group-of-its-own.md)); in a library also `conflicts = [[{ group = "dev" }, { group = "cmake-minimum" }]]`, because uv cannot lock two versions of CMake otherwise |
| `pyproject.toml`, `[dependency-groups]` | `flow` with one exact version of `devflow4qt`; `dev` with the pinned tools: `cmake`, `ninja`, `clang-format`, `clang-tidy`, `cppcheck`, `gcovr`, `gersemi`, `oxfmt`, `prek`, `typos`; in a library also `cmake-minimum` with the oldest CMake that can build it |
| `pyproject.toml`, `[tool.uv.sources]` | a tag of the repository of `devflow4qt`, as long as the package is not on PyPI |
| `pyproject.toml`, `[tool.devflow4qt]` | `kind`, which is `application` or `library`; `program`, what `run` starts, in a library its example: a relative path without `..` in the build folder of a preset |
| `uv.lock` | the exact versions of all groups |
| `.python-version` | the Python of the tool, 3.12 or newer |
| `cmake/Qt.cmake` | `REQUIRED_QT_VERSION` with exactly two numbers, such as `6.8`; `REQUIRED_QT_MODULES` with names as in `find_package(Qt6 COMPONENTS ...)`; nothing but these two `set()` commands and comments, so that the tool can read it without CMake |
| `CMakePresets.json` | the presets `dev`, `release` and `asan` for configuring, building and testing, with the generator Ninja; the preset `base` as described below |
| `.gitignore` | `/.venv/`, `/build/` and `/.qt` |

The root of a project is the folder of the nearest `pyproject.toml`, from the current folder upwards, that has the group `flow`
or the table `[tool.devflow4qt]`.

`CMakeLists.txt` includes `cmake/Qt.cmake` and asks `find_package(Qt6)` for this version and these modules. The module `Test`
is not in the list: the tests ask for it themselves, and `setup qt` always brings it. So a library does not demand it from
the projects that use it.

## The preset `base`

All other presets inherit from it.

- `BUILD_ROOT` in its environment holds the place of all builds once. `binaryDir` is `BUILD_ROOT/<preset>` and `installDir` is
  `BUILD_ROOT/install`.
- The link `.qt` stands behind the `CMAKE_PREFIX_PATH` of the caller, so that a variable of the caller wins.
- `CMAKE_FIND_PACKAGE_RESOLVE_SYMLINKS` is on. Otherwise CMake takes the Qt behind `.qt` for a folder of the project, and an
  installed program does not find it.
- `CMAKE_EXPORT_COMPILE_COMMANDS` is on.

## The Qt of a build folder

When configuring, the CMake files write `qt-of-this-folder.txt` into the build folder: one line with the minor version of Qt,
such as `6.8`, and one with the folder of its `Qt6Config.cmake`, links resolved. They refuse another Qt in this folder.

- The file counts only together with `build.ninja`, because an error while CMake generates leaves it behind. A folder without
  both belongs to no Qt, which is no error.
- Only the project that is built writes and refuses. A library that another project adds with its sources does neither.

## Installation

- A program is installed into `bin/`. A library installs its public headers and a CMake package, which asks for the Qt modules
  that its users need.
- `CMAKE_INSTALL_RPATH_USE_LINK_PATH` is on by default and can be switched off with `-D`. So an installed program or library
  finds a Qt that is not in a folder of the system.
- An application whose Qt is not in a folder of the system has the component `qt`, which copies Qt for another computer. It is
  marked with `EXCLUDE_FROM_ALL`; otherwise every installation would copy Qt.

## Tests

A test is one file, `tests/unit/tst_<name>.cpp` or `tests/e2e/tst_<name>.cpp`. The name of its program and of the test in CTest is
`tst_<name>`, which is unique in the project. Paths are in the build folder.

| What | Form | For |
|---|---|---|
| program | `tests/tst_<name>` | `setup vscode` |
| labels | the folder, `unit` or `e2e`; the name, `tst_<name>`; the groups of the test, made of letters, digits, `_` and `-`. A group is not called `unit`, `e2e` or `tst_...` | `test` |
| report | `reports/tst_<name>.xml`, in the form `junitxml` of Qt Test. It shows skipped and empty tests, which CTest counts as passed | `check` |
| findings | `findings/tst_<name>.asan.<process>` and `.ubsan.<process>`, from `log_path` in `ASAN_OPTIONS` and `UBSAN_OPTIONS`, also from a program that the test starts | `test`, `check` |
| home folder | `tests/home/tst_<name>`, in `HOME`, `XDG_CACHE_HOME`, `XDG_CONFIG_HOME`, `XDG_DATA_HOME` and `XDG_STATE_HOME` | `check` |
| program under test | `APPLICATION` and `APPLICATION_VERSION`, in an application | tests in `e2e` |
| environment | `tests/tst_<name>.env`: the variables that the project sets for this test, one `NAME=value` in a line, written anew when they change | `setup vscode` |

A test ends after 60 seconds. It has no property of CTest that lets a disabled, skipped or failed test pass.

## For `check`, `format` and the commit hooks

- Code is in `src/` and `tests/`, in a library also in `include/` and `examples/`.
- Every build defines `QT_ENABLE_STRICT_MODE_UP_TO` with the minimum version of Qt, which among others forbids `connect()` to a
  lambda without a context object.
- Three presets build for the check, all with GCC:

  | Preset | Build | Library |
  |---|---|---|
  | `strict-gcc` | optimized, warnings are errors | shared |
  | `coverage` | Debug, counts the lines that ran | static |
  | `asan` | Debug, with the sanitizers for addresses, leaks and undefined behavior, and the assertions of the standard library | static |

- `pyproject.toml` has `[tool.gcovr]` with `filter` and the limit `fail-under-line`, and `[tool.typos]`. The other settings are
  in `.clang-format`, `.clang-tidy`, `.gersemirc` and `.oxfmtrc.json`.
- `cmake/AddTest.cmake` holds the CMake function that adds a test. The formatter for CMake files reads its definition there.
- A library has `examples/consumer`, a project of its own that uses the library installed or from its sources, static or
  shared.
- `.pre-commit-config.yaml` starts `uv run --locked devflow4qt hook commit-msg FILE` and
  `uv run --locked devflow4qt hook pre-push`. The formatters it starts directly, as `uv run --locked --group dev TOOL`.

## What the tool makes in a project

| Where | What |
|---|---|
| `.venv/` | the tool itself, made by uv, and the pinned tools |
| `build/dev`, `build/release`, `build/asan` | the builds, the same as those of plain CMake |
| `build/install` | the usual place of an installation, made anew every time |
| `build/check`, `build/pre-push` | builds and logs of `check`, and the build folder of the hook for a push, both made anew when needed |
| `.qt` | a link to the Qt that `setup qt` has chosen |
| `.vscode/` | tasks and the debugger, from `setup vscode` |
| the hooks of the git repository | those of prek, from `setup hooks` |

`build/` stands for `BUILD_ROOT` here. When this is a folder outside of the project, the tool empties or removes only what it
has made there for this project ([adr-0008](decisions/0008-builds-and-the-installation-are-in-build.md)).

Outside of the project the tool writes into its folder of data, the caches of uv and prek, temporary folders, and the folder
that a user gives to `install`. `setup system` installs packages of the system.

## Compatibility

This page is a part of the public interface, like the commands, their options and the exit statuses. A change that a
project has to follow is incompatible. `CHANGELOG.md` says what to change in a project.

When a file or a setting named here is missing or wrong, a command that needs it names it and ends with status 2, before it
builds. When a build has not left what it should, such as a program or a report, the command ends with status 1.
