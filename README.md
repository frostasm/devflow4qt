# devflow4qt

One command line to set up, build, test, check and install Qt® 6 projects that use CMake.

## Goal

One command for the daily work on a Qt project, the whole way from a fresh clone to a checked and
installed program or library. People, CI and AI agents use the same commands. A project needs nothing
for it but a `CMakeLists.txt` that asks for Qt 6; what else the tool uses when it is there is in
[docs/project-interface.md](docs/project-interface.md). The planned commands, with their releases in
[docs/roadmap.md](docs/roadmap.md):

| Command | What it is for |
|---|---|
| `setup` | prepare the computer: system packages, CMake and the other programs, Qt, commit hooks, VS Code |
| `doctor` | show what is missing, without changing anything |
| `build`, `test`, `run` | build the project, run its tests, start its program |
| `format`, `check` | format the files, run all checks |
| `install` | install what was built into a folder; with `--with-qt` also what a program needs of Qt, so that it starts on a computer without Qt |
| `hook` | what git starts in every push, and a user by hand: look only at the new lines |

It does not replace CMake. Plain CMake, CTest and an editor stay a full way to work, in the same
folders and with the presets of the project, and the tool prints the commands with which it builds. Every developer
decides whether to use it. What else the tool wants to be, and what not, is in [docs/goal.md](docs/goal.md).

### Which Qt a project gets

`setup` asks CMake which version and which modules of Qt the project needs; no further file is needed
for that. A Qt on the computer that fits is used as it is. Otherwise
`setup` downloads one from the official servers, without an account. All of it can be set by hand:

| Option of `setup qt` | What it sets |
|---|---|
| `--qt-version 6.10` | the version |
| `--qt-modules Charts Positioning` | modules in addition to those of the project |
| `--qt-install-dir FOLDER` | where Qt is installed; otherwise in a folder of the user that all projects share |
| `--qt-path FOLDER` | a Qt that is already in this folder; nothing is downloaded |

## Status

In preparation: nothing is released yet. `build`, `test`, `run`, `format`, `check` and `hook` work on Linux, the other commands are still to come.

## Build a project

To try the current state, start it through [uv](https://docs.astral.sh/uv/) in the folder of a Qt project:

```sh
uvx --from git+https://github.com/frostasm/devflow4qt devflow4qt build
```

`uv tool install git+https://github.com/frostasm/devflow4qt` makes it the command `devflow4qt` of your user. Then:

| Command | What it does |
|---|---|
| `devflow4qt build` | a Debug build in `build/dev`; of a preset, when the project has one with the name `dev` |
| `devflow4qt build --preset asan` | a build whose programs report memory errors, leaks and undefined behavior while they run |
| `devflow4qt build --qt-path ~/Qt/6.8.3/gcc_64` | a new build folder with this Qt |
| `devflow4qt build --dry-run` | prints the commands, and changes nothing |

- It installs CMake and Ninja for itself, not into the system. The project needs a compiler and a Qt.
- It prints every command that it starts, so you can go on with plain CMake in the same folder.
- A build folder keeps its Qt. When CMake would take another one, the build stops and says how to go on.
- A CMake below 4.0, which a project can choose, prints the variables in the `environment` of a preset with their values. So a
  token that a preset passes on is in the log then, as with plain CMake.

`devflow4qt build --help` has every option, with examples.

## Test a project

`devflow4qt test`, in the folder of the project, is all that it takes. It builds the project first, as `devflow4qt build` does with the same
options, and then runs the tests that the project registers for CTest:

| Command | What it does |
|---|---|
| `devflow4qt test` | builds in `build/dev` and runs all tests |
| `devflow4qt test io net` | runs only the tests with exactly these names |
| `devflow4qt test --label quick -j 4` | runs the tests with this label, at most 4 at the same time |
| `devflow4qt test --preset asan` | runs them in the build that finds memory errors, leaks and undefined behavior |

- The exit status is 0 only when a chosen test has passed and none has failed. A project without tests and a misspelled name are errors.
- The output of a failed test is shown completely, and the last line has the command that runs the failed tests again.
- The log of CTest and a report in the format of JUnit, `devflow4qt.xml`, are in `Testing/Temporary/` of the build folder.
- Without a display, tests with windows run all the same, with `QT_QPA_PLATFORM=offscreen`.

`devflow4qt test --help` has the rest.

## Run a program

`devflow4qt run`, in the folder of the project, builds it in the same way and starts its program:

| Command | What it does |
|---|---|
| `devflow4qt run` | builds in `build/dev` and starts the only program of the project |
| `devflow4qt run app -- notes.txt` | starts the program `app`, with everything after `--` as its arguments |
| `devflow4qt run --preset asan` | starts it in the build that finds memory errors, leaks and undefined behavior |
| `devflow4qt run >data.json` | saves what the program prints; what the build prints goes to standard error |

- The program starts as if you had typed its path: in the current folder, with your variables and your terminal. Its exit status is that of the command.
- With several programs, name one by its CMake target. The tool lists them when you do not.

`devflow4qt run --help` has the rest.

## Format the files

`devflow4qt format`, in the folder of the project, formats its C and C++ files with clang-format and its CMake files with gersemi, as
the settings of the project say. It needs no Qt, no compiler and no CMake.

| Command | What it does |
|---|---|
| `devflow4qt format` | formats the files of the project that git tracks or would add |
| `devflow4qt format src CMakeLists.txt` | formats this file, and the files of the project below the folder `src` |
| `devflow4qt format --dry-run` | prints the paths of the files that would change, and changes nothing |

- A project switches each formatter on with its settings: `.clang-format` or `_clang-format` for C and C++, and `.gersemirc`, which can
  be empty, for CMake. A file without them in its folder or above it, up to the root of the git work tree, is left out, and the output says so.
- git tells which files a folder has. Outside of a repository, name the files.
- Files of others count too, when git tracks them. A `.clang-format` with `DisableFormat: true` and a `.gersemirc` with
  `disable_formatting: true` leave their folder out. QML files are not formatted yet.
- It installs clang-format and gersemi for itself with uv, not into the system. A project can
  [fix other versions](docs/project-interface.md#what-the-tool-uses-when-it-is-there).
- Standard output has the paths of the changed files. The exit status is 0 also when files have changed, so `--dry-run` is no check;
  `devflow4qt check format` is one, and fails then.
- Do not edit the files meanwhile: a save in the very moment in which a file is replaced is lost.

`devflow4qt format --help` has the rest, also how to format only the files that differ from the last commit.

## Check a project

`devflow4qt check`, in the folder of the project, runs all checks that the project switches on, and says at the end what has passed, what has
failed and what nobody has looked at:

| Step | What it does | What switches it on |
|---|---|---|
| `format` | looks whether `devflow4qt format` would change a file, and changes none | `.clang-format`, `.gersemirc` |
| `build` | builds for Release, with the warnings of the compiler as errors | always runs |
| `test` | runs all tests in this build | tests that are registered for CTest |
| `asan` | builds once more, for Debug with the sanitizers for memory errors, leaks and undefined behavior, and runs all tests there | the same tests |
| `clang-tidy` | looks at the sources that were built, and at their headers | `.clang-tidy` |

| Command | What it does |
|---|---|
| `devflow4qt check` | runs all steps |
| `devflow4qt check format` | runs only this step, without a build |
| `devflow4qt check format build test asan` | runs these steps, and ends with an error when the project does not switch one on. So a CI names what it expects |
| `devflow4qt check --dry-run` | names the steps and prints the commands, and changes nothing |

- A run of all steps builds the project twice from nothing, in `build/check`. For the daily work there are `build`, `test` and `format`, which build only what has changed.
- **The next run removes everything in its folders below `build/check`.** Keep nothing there.
- A step that fails does not keep the others from running, except `build`: the steps behind it do not run then.
- After a failure the output has a command that looks only at this error again: it goes on building, runs the failed tests, or looks at one source.
- The exit status is 0 only when a step has passed, and none has failed or could not run. A step that the project does not switch on changes nothing, and the last line names it.
- Code of others can be left out: `set(CMAKE_COMPILE_WARNING_AS_ERROR OFF)` before its `add_subdirectory()` and `unset()` of it behind, a `.clang-tidy` with `Checks: '-*'` in its folder, and the
  settings that `format` knows for it.

`devflow4qt check --help` has the rest.

## Hooks for commits and pushes

git can start two parts of this by itself: one hook formats the files of every commit, the other one looks with clang-tidy at the lines that a
push brings. A project takes them with [prek](https://github.com/j178/prek) or [pre-commit](https://pre-commit.com). This is the
`.pre-commit-config.yaml` for it, in the root of the repository:

```yaml
default_install_hook_types: [pre-commit, pre-push]
default_language_version:
  python: python3.12
repos:
  - repo: https://github.com/frostasm/devflow4qt
    rev: TAG-OR-COMMIT
    hooks:
      - id: devflow4qt-format
      - id: devflow4qt-pre-push
```

`rev` is a tag of this repository, or the full hash of a commit as long as there is no release. `prek install`, once in each clone, installs both.
A push needs a Qt: that of `build/dev`, which `devflow4qt build --qt-path FOLDER` chooses, or one that CMake finds by itself.

| Command | What happens |
|---|---|
| `git commit` | formats the C, C++ and CMake files of the commit. When one has changed, the commit is refused: look at the change, add it, and commit again |
| `git push` | looks at the new lines of C and C++, and refuses the push when there is an error in them |
| `devflow4qt hook pre-push` | looks at the new lines by hand, also at those that are not committed yet |

With prek alone there is no command `devflow4qt`: start the hook by hand with `prek run --hook-stage pre-push devflow4qt-pre-push`, which leaves out what
is not staged.

- The settings are those of `format` and `check`. A file without them is left out and refuses nothing.
- Old lines do not count, so a project with many old findings can begin at once. A finding on an old line counts when one of its notes is on a
  new one, such as a use of a value that a new line moves away. All lines count in the first push of a project, and in a file with a carriage
  return that has no line feed behind it. `devflow4qt check clang-tidy`, such as in the CI, looks at all sources.
- A push does not build the project. It configures it in `build/pre-push`, and makes only what a source needs before it is compiled, such as
  generated headers, which can compile a part of the project. The first push takes the longest. **The hook can empty this folder in any run**, so
  keep nothing there.
- prek and pre-commit can take changes that are not staged out of your files until the hooks have ended. Do not edit files meanwhile: what you save can be lost.

`devflow4qt hook --help` has the rest, also for a project in a folder of its repository, how to leave out one hook, and what the hook does not see.

## Start it in a project

A suggestion that is convenient once there is a release: name one version of `devflow4qt` in the
`pyproject.toml` of your project, keep `uv.lock` in git, and start the tool through
[uv](https://docs.astral.sh/uv/):

```sh
uv run devflow4qt --help
```

Every developer and the CI then work with the same version, and nobody installs the tool first.

It is not the only way. `devflow4qt` is an ordinary Python package and runs from any environment with
Python 3.12 or newer, as `devflow4qt --help`. uv has to be on the computer all the same: the tool
gets CMake, clang-tidy and its other programs through it.

## Platforms

Supported first: Linux x86_64 with GCC. The packages of the system are known for Ubuntu 22.04 and
newer. The tool is designed for Windows and macOS too, but not tested there. These two, arm64 and
Clang as a compiler come later and are not promised for 1.0.0. Problems found on an unsupported
platform are recorded in [docs/known-issues.md](docs/known-issues.md).

## Development

This project is developed AI-first: a person writes the requirements with the help of AI, and the
implementation is done by AI agents alone. The requirements are in [openspec/](openspec/README.md);
every commit of an agent names it in its trailers.

Use uv for the environment, checks and commit hooks. Quality tools: ruff (lint and format), typos
(spelling), ty and `mypy --strict` (types), pytest with branch coverage, and prek (commit hooks).
Run all checks with `uv run --locked scripts/check.py` (or its wrapper `./scripts/check`). See
[DEVELOPMENT.md](DEVELOPMENT.md) for the toolset, the typical workflow, setup, coverage, dependency
updates, builds and releases.

## License

MIT; see [LICENSE](LICENSE).

## Trademarks

Qt is a registered trademark of The Qt Company Ltd. and its subsidiaries. This is an independent
project: The Qt Company neither makes nor endorses it.
