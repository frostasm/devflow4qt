# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this
project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [0.1.0] - Unreleased

### Added

- The package and its command `devflow4qt` with `--help` and `--version`.
- `devflow4qt build` configures a project with CMake and builds it with Ninja, on Linux:
  - `--preset NAME` chooses a preset of the project, or one of the builds `dev`, `release` and `asan` that the tool brings.
  - `--qt-path FOLDER` names the Qt of a new build folder. After configuring, the tool looks which Qt CMake has taken, and
    refuses another one than the named one, a mixture of two, and a change of the Qt of a build folder.
  - `-D NAME=VALUE`, `-j N` and `--project FOLDER`.
  - `--dry-run` prints the commands and changes nothing. `--verbose` tells where each choice comes from.
  - When a compiler or a Qt is missing, the exit status is 3, and the output has the commands that help.
- `devflow4qt test` builds a project as `build` does, with the same options, and runs its tests with CTest, on Linux:
  - `NAME...` and `--label LABEL` choose tests by their exact names and labels. A name or a label that no test has is an error, and so
    is a project without tests.
  - The last line says how many tests have passed and failed, and has the command that runs the failed ones again. Into a pipe or a
    file, the lines of CTest about tests that start and pass are left out.
  - `Testing/Temporary/devflow4qt.xml` in the build folder is a report in the format of JUnit.
  - A finding of the sanitizer for undefined behavior makes a test fail, unless `UBSAN_OPTIONS` says otherwise.
  - Without a display, the build and the tests get `QT_QPA_PLATFORM=offscreen`.
  - It needs a CMake of 3.21 or later, which matters only for a project that names its own version.
- `devflow4qt run` builds a project as `build` does, with the same options, and starts a program of it, on Linux:
  - `NAME` is the name of a target of CMake; without it the only program of the project starts. Everything after `--` goes to the program.
  - The program starts as if its path had been typed: in the current folder, with the variables and the terminal of the caller. The
    process of the tool becomes the program, so its exit status and its signals are those of the command.
  - What is printed before the program starts goes to standard error, so standard output has only what the program prints.
  - `--dry-run` prints the command of the program when the last configuring of the build folder tells which program it is, and the
    run has no `-D`.
- `devflow4qt format` formats the C, C++ and CMake files of a project with clang-format and gersemi, as its settings say, on Linux.
  It needs no Qt, no compiler and no CMake:
  - Without a `PATH` it takes the files that git tracks or would add; `PATH...` names files and folders.
  - A formatter takes a file only when its settings, `.clang-format` or `.gersemirc`, are in the folder of the file or above it, up to
    the root of the git work tree.
  - gersemi knows the arguments of common CMake commands of Qt, such as `qt_add_qml_module()`, and those that the `definitions` of a
    `.gersemirc` describe.
  - Standard output has the paths of the changed files. `--dry-run` prints them and changes nothing.
  - A file is replaced as a whole, so it has its old or its new content also when the tool is killed. A file that cannot be formatted
    stays as it is, the others are formatted, and the exit status is 1.
  - QML files are not formatted yet.
- `devflow4qt check` runs the checks that a project switches on, on Linux: `format`, `build` with warnings as errors, `test`, `asan` with the
  sanitizers, and `clang-tidy`:
  - `STEP...` chooses steps. A named step that the project does not switch on is an error, so a CI sees when one is missing.
  - It accepts the options of `build` except `--preset`. A preset `strict-gcc` or `asan` of the project counts for the build of this name.
  - It builds in `build/check`, each time from nothing, and with the Qt of `build/dev` when nobody names another one. Before a run it empties the
    folders that an earlier `check` of this project has made there, and no other ones.
  - After the first error the build goes on, and a step that has failed does not keep the others from running, but for `build`. Each
    step has a line about its result, and after a failure the output has a command that looks only at this error again.
  - `CXXFLAGS`, `ASAN_OPTIONS`, `GTEST_FILTER` and other variables of the caller that could hide an error do not count, and ccache answers nothing.
  - A finding of clang-tidy counts when it is in a file of the project, also in a header, and not in one that `moc` or `uic` has made.
- The tool installs CMake 4.4.5, Ninja 1.13.2, clang-format 23.1.8, clang-tidy 23.1.8 and gersemi 0.30.0 for itself with uv, when a run needs
  them. A project can choose other versions in the group `dev` of its `pyproject.toml`, for gersemi 0.28.0 or newer, for clang-tidy 15 or newer.
- Of [what the tool uses of a project](docs/project-interface.md), `build` uses the folder of the project, the presets, the versions
  of CMake and Ninja, and the build folders with their `devflow4qt-info.txt`. `test` uses the same, and the tests that are registered
  for CTest with their labels. `run` uses the same as `build`, and the programs with their rule for the installation. `format` uses the
  folder of the project, the files that git names, the settings of the formatters and their versions. `check` uses all of this but the
  programs, and `.clang-tidy`.
