# What the tool uses of a project

A project needs one thing for the tool: a `CMakeLists.txt` that asks for Qt 6 with `find_package(Qt6 ...)`. The tool finds out
the rest by itself, uses what is there, and does without what is not.

What the tool finds out, a user can also set by hand when calling a command, and the option wins.

This page is the target for version 1.0.0. The tool reads nothing of it yet. A part is binding from the release whose
commands use it, and `CHANGELOG.md` names that release.

## What the tool finds out

| What | From where | By hand |
|---|---|---|
| version and modules of Qt | the questions of the project to CMake ([adr-0005](decisions/0005-cmake-tells-which-qt-a-project-needs.md)) | `--qt-version`, `--qt-modules`, `--qt-path` |
| programs and libraries, and which of them are installed | the file API of CMake | the name of the program for `run` |
| tests | CTest, which lists every test of the project, with its labels | names and labels for `test` |

## What the tool uses when it is there

| What | For | Without it |
|---|---|---|
| a preset for configuring in `CMakePresets.json` with the name of a build below | that build, with the settings and the folder of the preset | the tool sets the build up itself, in `build/<name>` |
| versions in the group `dev` of `pyproject.toml`, fixed by `uv.lock` | CMake, clang-tidy and the other programs that the tool starts | the versions that the tool names ([adr-0006](decisions/0006-the-tool-names-the-versions-of-its-programs.md)) |
| `.clang-format`, `.clang-tidy`, `.gersemirc`, `.oxfmtrc.json`, and `[tool.typos]` and `[tool.gcovr]` in `pyproject.toml` | the step of `check` and `format` that these settings belong to | the step is left out, and the output names it and the missing settings |
| an installation component `qt` that copies Qt, made with the deploy script of Qt and marked with `EXCLUDE_FROM_ALL` | `install --with-qt` | an ordinary `install` works, `--with-qt` does not |
| `.pre-commit-config.yaml` | `setup hooks` | the part shows an example and changes nothing |

`.gitignore` should name `/build/` and `/.qt`, which the tool makes.

## Builds

| Name | Build | For |
|---|---|---|
| `dev` | Debug | daily work |
| `release` | Release | `install` |
| `asan` | GCC, Debug, with the sanitizers for addresses, leaks and undefined behavior and the assertions of the standard library | daily work, `check` |
| `strict-gcc` | GCC, Release, warnings are errors | `check` |
| `coverage` | GCC, Debug, counts the lines that ran | `check` |

The tool hands the chosen Qt over to CMake. Who also builds with plain CMake after `setup qt` can put the link `.qt` behind the
`CMAKE_PREFIX_PATH` of a preset, in its environment and not in its `cacheVariables`, where it would win over a variable of the
caller. `CMAKE_FIND_PACKAGE_RESOLVE_SYMLINKS` has to be on then; otherwise CMake takes this Qt for a folder of the project, and an
installed program does not find it.

## Commit hooks

The hooks for Qt and C++ are in the tool: the formatters for the files of a commit, the check of its message, and clang-tidy on
the lines of a push. The list of the hooks that are switched on is in the project, so a project can leave one out and add
others, such as those for large files or for the syntax of YAML. The hooks of the tool come from its repository, in the way of
pre-commit and prek:

```yaml
repos:
  - repo: https://github.com/frostasm/devflow4qt
    rev: vX.Y.Z
    hooks:
      - id: devflow4qt-format
      - id: devflow4qt-commit-msg
      - id: devflow4qt-pre-push
```

A project needs no `pyproject.toml` for this. One that also starts `uv run devflow4qt` names the version of the tool in both places.
`default_install_hook_types: [pre-commit, commit-msg, pre-push]` lets a plain `prek install` install all three kinds.

## For a start through `uv run`

Only a project that starts the tool as `uv run devflow4qt` needs these parts of `pyproject.toml`:

| Part | What it holds |
|---|---|
| `[project]` | `name` and `version`, which uv demands, such as `dev-tools` and `0`; `requires-python` with 3.12 or newer, because uv cannot lock the tool for an older Python |
| `[dependency-groups]` | `flow` with one exact version of `devflow4qt` |
| `[tool.uv]` | `package = false` and `default-groups = ["flow"]`, so that a start loads only the tool and not the group `dev` |
| `[tool.uv.sources]` | only as long as the package is not on PyPI: the address of the archive of a release, `https://github.com/frostasm/devflow4qt/archive/refs/tags/vX.Y.Z.tar.gz`, for which uv needs no git. The version then stands only there, and `flow` names `devflow4qt` without one, because uv does not notice when both differ |

## What the tool makes in a project

| Where | What |
|---|---|
| `build/dev`, `build/release`, `build/asan` | the builds, or the folders that the presets of the project name for them |
| `build/install` | the usual place of an installation, made anew every time |
| `build/check` | builds and logs of `check`; every build starts from an empty folder |
| `build/pre-push` | the build folder of the hook for a push, made anew after a change of Qt |
| `devflow4qt-info.txt` in each of these folders | the version and the folder of the Qt of this build, and the path of the project |
| `.qt` | a link to the Qt that `setup qt` has chosen |
| `.vscode/` | tasks and the debugger, from `setup vscode` |
| the hooks of the git repository | those of prek, from `setup hooks` |

`devflow4qt-info.txt` lets `build` notice a change of Qt, also one that plain CMake has made. A build folder outside of the project can
hold files of somebody else, or be shared by two projects by mistake. So the tool empties or removes a folder only when this file
names the project there, and it does not use a build folder whose `CMakeCache.txt` names another project.

Outside of the project the tool writes into its folder of data, the caches of uv and prek, temporary folders, and the folder
that a user gives to `install`. `setup system` installs packages of the system.

## Compatibility

This page is a part of the public interface, like the commands, their options and the exit statuses. A change that a
project has to follow is incompatible. `CHANGELOG.md` says what to change in a project.

When something that is there is wrong, such as a preset that CMake cannot read, the command names it. The exit statuses are
those of [adr-0002](decisions/0002-four-exit-statuses.md).

## Open

These points are decided with the requirements of the commands:

- How the tool finds the root of a project from a subfolder, also when an example in it is a project of its own.
- Where `check` reads the C++ standard of a library, and how it tries the library from another project.
- Not tried yet: builds without presets that are the same as those of the presets, and Qt handed over without the link `.qt`.
