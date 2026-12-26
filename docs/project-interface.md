# What the tool expects from a project

The tool is the same in every project. What is special about a project it reads only from the files that this page names.
All of them are useful with plain CMake too, so a project without the tool stays complete.

This page is the target for version 1.0.0. The tool reads nothing of it yet. A part is binding from the release whose
commands use it, and `CHANGELOG.md` names that release.

## For every command

| File | What it has to hold |
|---|---|
| `pyproject.toml`, `[tool.uv]` | `package = false` and `default-groups = ["flow"]` ([adr-0003](decisions/0003-the-tool-has-a-dependency-group-of-its-own.md)) |
| `pyproject.toml`, `[dependency-groups]` | `flow` with one exact version of `devflow4qt`; `dev` with the pinned tools: `cmake`, `ninja`, `clang-format`, `clang-tidy`, `cppcheck`, `gcovr`, `gersemi`, `oxfmt`, `prek`, `typos`; in a library also `cmake-minimum` with the oldest CMake that can build it |
| `pyproject.toml`, `[tool.devflow4qt]` | `kind`, which is `application` or `library`; `program`, what `run` starts, as a path in the build folder of a preset |
| `uv.lock` | the exact versions of all groups |
| `.python-version` | the Python of the tool, 3.12 or newer |
| `cmake/Qt.cmake` | `REQUIRED_QT_VERSION`, such as `6.8`, and `REQUIRED_QT_MODULES`; nothing but these two `set()` commands and comments, so that the tool can read it without CMake |
| `CMakePresets.json` | the presets `dev`, `release` and `asan` for configuring, building and testing, with the generator Ninja; the preset `base` as described below |
| `.gitignore` | `/.venv/`, `/build/` and `/.qt` |

The root of a project is the folder with the `pyproject.toml` that has the table `[tool.devflow4qt]`. The tool looks for it from
the current folder upwards.

The preset `base` holds the place of all builds once, as `BUILD_ROOT` in its environment, and derives `binaryDir`
(`BUILD_ROOT/<preset>`) and `installDir` (`BUILD_ROOT/install`) from it. It appends the link `.qt` to the
`CMAKE_PREFIX_PATH` of the caller, so that a variable of the caller wins. The other presets inherit from it.

`CMakeLists.txt` includes `cmake/Qt.cmake` and asks `find_package(Qt6)` for this version and these modules.

## What a build of the project leaves for the tool

| What | Form | For |
|---|---|---|
| `qt-of-this-folder.txt` in the build folder | two lines, written when configuring has succeeded: the minor version of Qt, such as `6.8`, and the folder of its `Qt6Config.cmake` with links resolved; the CMake files refuse another Qt in this folder | `build`, `doctor` |
| labels of each test | its folder, `unit` or `e2e`; its own name; the groups that it was given | `test` |
| environment of each test | what CTest gives it, also in a file beside the test program | `setup vscode` |
| `compile_commands.json` | written in every build folder | `check`, `hook pre-push` |
| installation component `qt` | copies Qt for another computer; only in an application whose Qt is not in a folder of the system | `install --with-qt` |

## For `check`, `format` and the commit hooks

- Code is in `src/`, `tests/unit/` and `tests/e2e/`, in a library also in `include/` and `examples/`. A test is a file
  `tst_<name>.cpp`.
- `CMakePresets.json` has two more presets for configuring: `strict-gcc`, in which warnings are errors, and `coverage`. The
  preset `asan` uses the sanitizers for addresses and for undefined behavior.
- Every test has a home folder of its own in the build folder. The sanitizers write what they find into the folder
  `findings/` of the build folder.
- The settings of the tools are in `.clang-format`, `.clang-tidy`, `.gersemirc` and `.oxfmtrc.json`, and in `[tool.gcovr]` and
  `[tool.typos]` of `pyproject.toml`.
- A library has `examples/consumer`, a project of its own that uses the library installed or from its sources.
- `.pre-commit-config.yaml` starts `uv run --locked devflow4qt hook commit-msg FILE` and
  `uv run --locked devflow4qt hook pre-push`. The formatters it starts directly.

## What the tool makes in a project

| Where | What |
|---|---|
| `.venv/` | the tool itself, made by uv, and the pinned tools |
| `build/dev`, `build/release`, `build/asan` | the builds, the same as those of plain CMake |
| `build/install` | the usual place of an installation, made anew every time |
| `build/check`, `build/pre-push` | builds and logs of `check`, and the build folder of the hook for a push |
| `.qt` | a link to the Qt that `setup qt` has chosen |
| `.vscode/` | tasks and the debugger, from `setup vscode` |
| the hooks of the git repository | those of prek, from `setup hooks` |

`build/` stands for `BUILD_ROOT` here. Outside of the project the tool writes only into its folder of data and the caches of
uv and prek, and `setup system` installs packages of the system.

## Compatibility

This page is a part of the public interface, like the commands, their options and the exit statuses. A change that a
project has to follow is incompatible. `CHANGELOG.md` says what to change in a project. When something named here is missing
or has another form, a command that needs it ends with status 2 and names it.
