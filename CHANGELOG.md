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
- The tool installs CMake 4.4.5 and Ninja 1.13.0 for itself with uv. A project can choose other versions in the group `dev` of its
  `pyproject.toml`.
- Of [what the tool uses of a project](docs/project-interface.md), `build` uses the folder of the project, the presets, the versions
  of CMake and Ninja, and the build folders with their `devflow4qt-info.txt`.
