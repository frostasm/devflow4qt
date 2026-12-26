# Spec Delta

## Purpose

One command that configures and builds a project, in the folders that plain CMake uses too. What holds for every command is in the
capability `cli`.

## ADDED Requirements

### Requirement: Build
`devflow4qt build` SHALL configure the project and then build what CMake builds without a named target. It SHALL configure in every run, so that a
changed preset, variable or package counts, SHALL keep the variables that a developer has set in the build folder, and SHALL build nothing when
configuring fails.

#### Scenario: First build
- **WHEN** `devflow4qt build` runs in a project without presets and without a build folder
- **THEN** the project is a Debug build in `build/dev`, and the exit status is 0

#### Scenario: Library with a QML module
- **WHEN** a project without presets has a static library, a QML module that uses it, tests with Qt Test and Qt Quick Test, and names its minimum version only in
  `qt_standard_project_setup(REQUIRES 6.4)`, and `devflow4qt build --qt-path` runs with Qt 6.8.3
- **THEN** everything is built, the exit status is 0, and `git status` shows no new file except those in `build/`

#### Scenario: Nothing has changed
- **WHEN** `devflow4qt build` runs twice
- **THEN** no source file is compiled in the second run, and the exit status is 0

#### Scenario: Changing between both ways
- **WHEN** a developer pastes the commands that `devflow4qt build` has printed, changes a source file, and starts `devflow4qt build` again
- **THEN** only what depends on this file is built again, in the same folder

#### Scenario: Error in CMakeLists.txt
- **WHEN** `CMakeLists.txt` calls a command that does not exist, and `devflow4qt build` runs
- **THEN** the message of CMake is shown, nothing is built, and the exit status is 1

### Requirement: Name of a build
`--preset NAME` SHALL choose the build, `dev` without it. NAME SHALL be a configure preset that CMake offers for this project on this computer, or
`dev`, `release` or `asan`, which the tool sets up as `docs/project-interface.md` says when the project has no such preset. The folder is that of the
preset, or `build/NAME` when it names none.

#### Scenario: Build of the tool
- **WHEN** `devflow4qt build --preset release` runs in a project without presets
- **THEN** a Release build is in `build/release`, and there is no `build/dev`

#### Scenario: Sanitizers
- **WHEN** a program that writes behind the end of an array was built with `devflow4qt build --preset asan`, and is started
- **THEN** it ends with a report of the sanitizer for addresses

#### Scenario: Preset of the project
- **WHEN** a project has the preset `linux-debug` with the folder `out/debug`, taken over from a hidden one in an included file, and
  `devflow4qt build --preset linux-debug` runs
- **THEN** the project is built in `out/debug` with the settings of the preset, and there is no folder `build/`

#### Scenario: Preset with a name of the tool
- **WHEN** `CMakePresets.json` has a preset `dev` that names a Release build and no folder, and `devflow4qt build` runs
- **THEN** a Release build is in `build/dev`

#### Scenario: Presets without dev
- **WHEN** a project has presets, none of them is `dev`, and `devflow4qt build` runs
- **THEN** the build of the tool is made in `build/dev`, and a notice names the presets of the project and `--preset`

#### Scenario: Changed preset
- **WHEN** a developer changes the build type of a preset from Debug to Release, and builds it again
- **THEN** the project is a Release build in the same folder

#### Scenario: Unknown name
- **WHEN** `--preset` names no preset, a hidden one, or one that is switched off on this computer
- **THEN** the exit status is 2, nothing is configured, and the output lists the names that are possible

### Requirement: Settings of a new folder
The settings of `dev`, `release` and `asan` of the tool SHALL count only for a new build folder. A folder that exists SHALL keep the settings that it has,
also when plain CMake has made it. A preset of the project counts in every run.

#### Scenario: Folder of plain CMake
- **WHEN** a developer has made `build/release` with plain CMake as a Debug build, and `devflow4qt build --preset release` runs
- **THEN** it stays a Debug build, and the last line of the output says `Debug`

#### Scenario: Installed program
- **WHEN** a project says nothing about the run path, was built with a Qt outside of the system by `devflow4qt build`, and is installed with CMake
- **THEN** the installed program starts and finds this Qt

### Requirement: Variables of CMake
`-D NAME=VALUE`, also `-DNAME=VALUE` and with a type, SHALL be handed over to CMake, as often as it is given. As with CMake, the value stays in the build
folder, except that a preset sets its own values again in the next run.

#### Scenario: Option of a project
- **WHEN** a project builds its example only with `-DDEMO_BUILD_EXAMPLES=ON`, `devflow4qt build -DDEMO_BUILD_EXAMPLES=ON` runs, and then `devflow4qt build`
- **THEN** the example is built in both runs

#### Scenario: Not a variable
- **WHEN** `devflow4qt build -D DEMO` runs
- **THEN** the exit status is 2, nothing is configured, and the output shows the form `NAME=VALUE`

### Requirement: Qt of a new build folder
A new build folder SHALL get the Qt of `--qt-path FOLDER`, the folder that holds `lib/cmake/Qt6`, and without this option the one that CMake finds. The tool
SHALL NOT choose another Qt by itself. When it finds others in `~/Qt`, the place of the official installer, it SHALL name them with the option in a
notice.

#### Scenario: Qt named by the user
- **WHEN** the system has a Qt that fits too, and `devflow4qt build --qt-path ~/Qt/6.8.3/gcc_64` runs
- **THEN** all modules come from this folder, and the last line names the version and the folder

#### Scenario: Qt of the system
- **WHEN** CMake finds Qt 6.4.2 of the system, `~/Qt` has 6.8.3, and `devflow4qt build` runs in a project without a build folder
- **THEN** the project is built with 6.4.2, and one notice names 6.8.3 and the command that builds with it

#### Scenario: Other libraries of the caller
- **WHEN** `CMAKE_PREFIX_PATH` names the folder of another library and another Qt, and `devflow4qt build --qt-path` names a third place
- **THEN** the library is found, and Qt comes from `--qt-path`

#### Scenario: Folder without a Qt
- **WHEN** `--qt-path ~/Qt/6.8.3` is given, and only `gcc_64` in it holds a Qt
- **THEN** the exit status is 2, nothing is configured, and the last line names `~/Qt/6.8.3/gcc_64`

### Requirement: Something is missing
When CMake finds no compiler, or no Qt 6 that the project accepts, the exit status SHALL be 3, and the output SHALL say how to get it: the usual
package of the compiler, or for each Qt in `~/Qt` the command that builds with it. It SHALL NOT claim that one of them fits. For everything else that CMake
does not find the exit status SHALL be 1.

#### Scenario: No Qt found
- **WHEN** CMake finds no Qt 6, `~/Qt` has 6.8.3 and 6.10.1, and `devflow4qt build` runs
- **THEN** the exit status is 3, and the output has one complete command for each of the two, the newer one first

#### Scenario: Qt too old
- **WHEN** a project asks for Qt 6.9 in `find_package()`, and CMake finds only 6.4.2
- **THEN** the message of CMake is shown, and the exit status is 3

#### Scenario: No Qt anywhere
- **WHEN** CMake finds no Qt 6, and `~/Qt` does not exist
- **THEN** the exit status is 3, and the last line says to install Qt and to name it with `--qt-path`

#### Scenario: No compiler
- **WHEN** no C++ compiler is on the computer, and `devflow4qt build` runs
- **THEN** the exit status is 3, and the last line names the package that brings one on Ubuntu

#### Scenario: Other library
- **WHEN** a project asks for a library that is not there, and Qt is
- **THEN** the message of CMake is shown, and the exit status is 1

#### Scenario: Again after a failure
- **WHEN** the first `devflow4qt build` ended with 3, and it is started again with `--qt-path` for a Qt that fits
- **THEN** the project is built, and nobody had to remove the build folder

### Requirement: Qt of an existing build folder
A build folder SHALL keep the Qt with which it was configured, because files of the old one stay in it. Another Qt is one in another folder, links
resolved, or of another minor version. When `--qt-path` or the cache of CMake names another one, the tool SHALL change nothing, end with 2, name both,
and say how to go on: with the old Qt, or with the commands that remove the folder and build again.

#### Scenario: Another Qt
- **WHEN** `build/dev` was built with Qt 6.8.3, and `devflow4qt build --qt-path ~/Qt/6.10.1/gcc_64` runs
- **THEN** nothing is configured or built, the exit status is 2, and the output names both with their folders and both ways
- **AND** `devflow4qt build` without the option builds with 6.8.3 as before, and compiles nothing again

#### Scenario: Changed by plain CMake
- **WHEN** `build/dev` was built with Qt 6.8.3, a developer has run `cmake --fresh` in it with Qt 6.10.1, and `devflow4qt build` runs
- **THEN** the exit status is 2, and the output is the same as for `--qt-path`

#### Scenario: Another variable
- **WHEN** `build/dev` was built with Qt 6.8.3, `CMAKE_PREFIX_PATH` names 6.10.1 since then, and `devflow4qt build` runs
- **THEN** the project is built with 6.8.3, a notice names both, and the exit status is 0

#### Scenario: Link to the same Qt
- **WHEN** `--qt-path` names the Qt of the folder through a link
- **THEN** the project is built, and nothing is compiled again

#### Scenario: Folder that plain CMake has made
- **WHEN** a developer has built `build/dev` only with plain CMake and Qt 6.8.3, and `devflow4qt build` runs
- **THEN** the project is built with 6.8.3, and from now on another Qt is refused

### Requirement: Folders that are not used
The tool SHALL configure only in a folder that is new or empty, or that belongs to this project. For any other one, for one in `build/install`,
`build/check` or `build/pre-push`, and for a preset with several configurations in one folder it SHALL change nothing, end with 2 and name the reason and a way
that works.

#### Scenario: Folder of another project
- **WHEN** a preset names a folder outside of the project in which another project was built
- **THEN** the exit status is 2, the output names the other project, and shows no command that removes the folder

#### Scenario: Folder with other files
- **WHEN** a preset names a folder that has files but was never a build folder
- **THEN** the exit status is 2, and the files are unchanged

#### Scenario: Several configurations
- **WHEN** a preset uses the generator `Ninja Multi-Config`, and `devflow4qt build` runs with it
- **THEN** the exit status is 2, and the output shows the commands of plain CMake for it

#### Scenario: Two at the same time
- **WHEN** `devflow4qt build` is building, and is started a second time for the same folder
- **THEN** the second one ends at once with 1, says that the folder is in use, and the first one goes on undisturbed

### Requirement: Output of a build
In a terminal the user SHALL see what CMake and Ninja print. When standard output is no terminal, the tool SHALL leave out their messages about progress
and keep every warning and error, unless `--verbose` is given. After a successful build the last line on standard error SHALL name the build folder, the
build type, and the version and folder of Qt.

#### Scenario: Short in a pipe
- **WHEN** a project with 50 source files and one warning of the compiler is built for the first time through a pipe
- **THEN** the output holds the commands, the warning and the last line, and no line for each file

#### Scenario: Error in a pipe
- **WHEN** a source file does not compile, and `devflow4qt build` runs through a pipe
- **THEN** the whole message of the compiler is in the output

#### Scenario: Everything in a pipe
- **WHEN** the same project is built through a pipe with `--verbose`
- **THEN** the messages of CMake and a line of Ninja for each step are in the output too

#### Scenario: Progress in a terminal
- **WHEN** a project is built in a terminal
- **THEN** the progress of Ninja can be seen while it builds
