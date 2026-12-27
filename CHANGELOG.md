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
- The tool installs CMake 4.4.5 and Ninja 1.13.0 for itself with uv. A project can choose other versions in the group `dev` of its
  `pyproject.toml`.
- Of [what the tool uses of a project](docs/project-interface.md), `build` uses the folder of the project, the presets, the versions
  of CMake and Ninja, and the build folders with their `devflow4qt-info.txt`. `test` uses the same, and the tests that are registered
  for CTest with their labels. `run` uses the same as `build`, and the programs with their rule for the installation.
