# build Specification

## Purpose

One command that configures and builds a project, in the folders that plain CMake uses too. What holds for every command is in the
capability `cli`.

## Requirements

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
- **THEN** the library, the module and the tests are built, and no file of the project outside of `build/` is new or changed, not even one that git ignores

#### Scenario: Nothing has changed
- **WHEN** `devflow4qt build` runs twice in a project that makes no source file anew in every build
- **THEN** the second run configures again and compiles no source file, and the exit status is 0

#### Scenario: Changing between both ways
- **WHEN** a developer pastes the commands that `devflow4qt build` has printed, changes a source file, and starts `devflow4qt build` again
- **THEN** only what depends on this file is built again, in the same folder

#### Scenario: Error in CMakeLists.txt
- **WHEN** `CMakeLists.txt` calls a command that does not exist, and `devflow4qt build` runs
- **THEN** the message of CMake is shown, nothing is built, and the exit status is 1

### Requirement: Name of a build
`--preset NAME` SHALL choose the build, `dev` without it. NAME SHALL be a configure preset that CMake offers for this project on this computer, or else
`dev`, `release` or `asan`, which the tool sets up as `docs/project-interface.md` says. A hidden or switched off preset does not count. The folder is that
of the preset, or `build/NAME` when it names none. A preset without a generator SHALL get Ninja, unless the caller has set `CMAKE_GENERATOR`.

#### Scenario: Build of the tool
- **WHEN** `devflow4qt build --preset release` runs in a project without presets
- **THEN** a Release build is in `build/release`, and there is no `build/dev`

#### Scenario: Sanitizers
- **WHEN** four programs were built with `devflow4qt build --preset asan`: one writes behind the end of an array, one loses memory, one lets a signed number overflow,
  one reads `v[v.size()]` of a `std::vector` that has reserved more
- **THEN** each of them reports its own error when it is started

#### Scenario: Preset of the project
- **WHEN** `CMakeUserPresets.json` has the preset `mine`, which inherits the folder `${sourceParentDir}/out/$env{KIND}/${presetName}` from a hidden one in an
  included file and sets `KIND` in its `environment`, and `devflow4qt build --preset mine` runs
- **THEN** the project is built in this folder with the settings of the preset, and there is no folder `build/`

#### Scenario: Variable of a preset
- **WHEN** a preset sets a variable in its `environment`, and a build step prints this variable
- **THEN** the step prints the value of the preset

#### Scenario: Secret in a preset
- **WHEN** a preset sets `API_TOKEN` to `$penv{CI_TOKEN}` in its `environment`, and `devflow4qt build` runs with it and with CMake 4 or newer
- **THEN** a build step gets the token, the printed command names `$CI_TOKEN`, and the token is not in the output

#### Scenario: Uncertain variable of a preset
- **WHEN** a preset is for `CI=true` only and sets `KIND` to `$penv{CI}!` in its `environment`, and `devflow4qt build` runs with it
- **THEN** a build step gets the value, the printed command for building leaves `KIND` out, and a notice names it

#### Scenario: Question about a preset
- **WHEN** a preset sets, in its `environment` or as variables of CMake, the names by which the tool asks for it, to the path of a file, also with `--dry-run`
- **THEN** the file is unchanged

#### Scenario: Name of a folder with a tilde
- **WHEN** a preset names the folder `${sourceDir}/~/out`, and `devflow4qt build` runs with it
- **THEN** the project is built in this folder, and nothing is new in the home folder

#### Scenario: Preset with a name of the tool
- **WHEN** `CMakePresets.json` has a preset `dev` that names a Release build and neither a folder nor a generator, and `devflow4qt build` runs
- **THEN** a Release build is in `build/dev`, made with Ninja

#### Scenario: Preset for another system
- **WHEN** the only preset `dev` is switched off on this computer, and `devflow4qt build` runs
- **THEN** the build of the tool is made in `build/dev`

#### Scenario: Presets without dev
- **WHEN** a project has presets, none of them is `dev`, and `devflow4qt build` runs
- **THEN** the build of the tool is made in `build/dev`, and a notice names the presets of the project and `--preset`

#### Scenario: Changed preset
- **WHEN** a developer changes the build type of a preset from Debug to Release, and builds it again
- **THEN** the project is a Release build in the same folder

#### Scenario: Unknown name
- **WHEN** `--preset` names something that is neither a usable preset nor a build of the tool
- **THEN** the exit status is 2, nothing is configured, and the output lists the names that are possible

#### Scenario: Presets that CMake refuses
- **WHEN** a preset inherits from one that does not exist, and `devflow4qt build` runs, also for a build of the tool
- **THEN** the message of CMake is shown, the exit status is 2, and nothing is configured

#### Scenario: Dry run of a preset without CMake
- **WHEN** CMake is not installed, the preset `mine` has its folder from an included file, and `devflow4qt build --preset mine --dry-run` runs
- **THEN** the exit status is 0, the output says that only a real run can find out the folder of the preset, and it names no other folder for it

### Requirement: Settings of a new folder
A build folder is new until CMake has configured it with a Qt that the tool accepts. The settings of `dev`, `release` and `asan` of the tool SHALL count only for a new
folder. Every other one SHALL keep the settings that it has, also when plain CMake has made it. When the build type or the sanitizers of the chosen build of the
tool are missing, for whatever reason, a notice SHALL say so. A preset of the project counts in every run.

#### Scenario: Folder of plain CMake
- **WHEN** a developer has made `build/asan` with plain CMake as a Debug build without sanitizers, and `devflow4qt build --preset asan` runs
- **THEN** its settings stay, the exit status is 0, and a notice says that this build has no sanitizers

#### Scenario: Flags of the project
- **WHEN** a project sets `CMAKE_CXX_FLAGS` to `-Wall` in its `CMakeLists.txt`, and `devflow4qt build --preset asan` runs
- **THEN** the project is built, and a notice says that this build has no sanitizers

#### Scenario: Folder of the tool
- **WHEN** `devflow4qt build --preset asan` runs twice in a project that sets no flags
- **THEN** no run prints a notice about missing settings

#### Scenario: Correction after a failure
- **WHEN** the first `devflow4qt build --preset asan -DDEMO=ON` fails for an error in `CMakeLists.txt`, a developer corrects it, and `devflow4qt build --preset asan` runs
- **THEN** the project is built with the sanitizers, and `DEMO` is still on

#### Scenario: Installed program
- **WHEN** a project says nothing about the run path, was built by `devflow4qt build` with a Qt outside of the project and the system, and is installed with CMake
- **THEN** the run path of the installed program names this Qt

### Requirement: Variables of CMake
`-D NAME=VALUE`, also `-DNAME=VALUE` and with a type, SHALL be handed over to CMake, as often as it is given. As with CMake, the value stays in the build
folder, except that a preset sets its own values again in the next run, which a notice SHALL say. When a folder is configured anew after a run that did
not finish, the options of that run count again, and a notice SHALL name them.

#### Scenario: Option of a project
- **WHEN** a project builds its example only with `-DDEMO_BUILD_EXAMPLES=ON`, `devflow4qt build -DDEMO_BUILD_EXAMPLES=ON` runs, and then `devflow4qt build`
- **THEN** the example is built in both runs

#### Scenario: Variable that a preset sets too
- **WHEN** a preset sets `A=1`, `devflow4qt build -DA=2` runs with it, and then `devflow4qt build`
- **THEN** `A` is 2 after the first run and 1 after the second, and a notice of the first run says that `-DA` counts for this run only

#### Scenario: Options of a failed run
- **WHEN** a preset sets `A=1`, `devflow4qt build -DA=2 -DB=2` fails with it for an error in `CMakeLists.txt`, a developer corrects it, and `devflow4qt build` runs with
  the preset
- **THEN** `A` is 1 and `B` is 2, and a notice names `-DB=2` and not `-DA=2`

#### Scenario: Misspelled option
- **WHEN** `devflow4qt build -DDEMO_BUILD_EXAMPLE=ON` runs, and the project has no such variable
- **THEN** the warning of CMake that names it is shown, also in a pipe

#### Scenario: Not a variable
- **WHEN** `devflow4qt build -D DEMO` runs
- **THEN** the exit status is 2, nothing is configured, and the output shows the form `NAME=VALUE`

### Requirement: Qt of a new build folder
A new build folder SHALL get the Qt below `--qt-path FOLDER`, also when `CMAKE_PREFIX_PATH` leads to another one. A preset and `-D` can name a Qt too, with the variables
by which CMake finds it. Otherwise the folder SHALL get the one that CMake finds: the tool SHALL NOT choose one by itself. When it finds others for this
computer in `~/Qt`, the place of the official installer, it SHALL name them in a notice.

#### Scenario: Qt named by the user
- **WHEN** the system has a Qt that fits too, and `devflow4qt build --qt-path ~/Qt/6.8.3/gcc_64` runs
- **THEN** all modules come from this folder, and the last line names the version and the folder

#### Scenario: Project for Qt 5 and 6
- **WHEN** a project looks for Qt with `find_package(QT NAMES Qt6 Qt5)`, the system has another Qt, and `--qt-path` names 6.8.3
- **THEN** `QT_VERSION` and all modules are 6.8.3

#### Scenario: Qt of the system
- **WHEN** CMake finds Qt 6.4.2 of the system, `~/Qt` has 6.8.3, and `devflow4qt build` runs in a project without a build folder
- **THEN** the project is built with 6.4.2, and one notice names 6.8.3 and the commands that remove the build folder and build with it
- **AND** these commands, pasted, build the project with 6.8.3

#### Scenario: Qt of the system by name
- **WHEN** `--qt-path /usr` is given, and Qt is in `/usr/lib/x86_64-linux-gnu`
- **THEN** the project is built with this Qt

#### Scenario: Other libraries of the caller
- **WHEN** `CMAKE_PREFIX_PATH` names the folder of another library and another Qt, and `devflow4qt build --qt-path` names a third place
- **THEN** the library is found, and Qt comes from `--qt-path`

#### Scenario: Two names for a Qt
- **WHEN** a preset sets `Qt6_DIR` to 6.8.3, and `--qt-path` names 6.10.1
- **THEN** the exit status is 2, nothing is configured, and the output names both and the preset

#### Scenario: Folder without a Qt
- **WHEN** `--qt-path ~/Qt/6.8.3` is given, and only `gcc_64` in it holds a Qt
- **THEN** the exit status is 2, nothing is configured, and the last line names `~/Qt/6.8.3/gcc_64`

#### Scenario: Variable without a Qt
- **WHEN** the system has a Qt, and `devflow4qt build -DQt6_DIR=FOLDER` names a folder without `Qt6Config.cmake`
- **THEN** the exit status is 2, nothing is configured, and the last line names the variable and the folder

### Requirement: Qt that does not fit
When configuring has not led to a Qt that was named, also when the folder has this Qt, the tool SHALL build nothing, end with 1, and say that the project did not
accept the named one, or which variable of the caller has led CMake to another one. When CMake has taken two Qts for one build, the tool SHALL build
nothing, end with 1, and name both. A new folder stays new, and what a developer has set in it with plain CMake stays there.

#### Scenario: Named Qt too old
- **WHEN** a project asks for Qt 6.9, `--qt-path` names 6.8.3, and `CMAKE_PREFIX_PATH` names 6.10.1
- **THEN** nothing is built, the exit status is 1, and the output says that the project did not accept 6.8.3
- **AND** the same command ends in the same way again, and one with `--qt-path` for 6.10.1 builds the project

#### Scenario: Named Qt that is not needed
- **WHEN** a project looks for Qt 6.9 only if it is there, and `--qt-path` names 6.8.3
- **THEN** nothing is built, and the exit status is 1
- **AND** `devflow4qt build` without the option then builds the project without Qt 6

#### Scenario: Named Qt that is not needed any more
- **WHEN** `build/dev` was built with `--qt-path` for 6.8.3, and the same command runs with `-DWITH_GUI=OFF`, with which the project looks for no Qt
- **THEN** nothing is built, and the exit status is 1
- **AND** `devflow4qt build -DWITH_GUI=OFF` then builds the project without Qt 6

#### Scenario: Two Qts in one build
- **WHEN** variables of the caller lead `find_package(QT NAMES Qt6 Qt5)` to 6.8.3 and `find_package(Qt6)` to 6.10.1, and `devflow4qt build` runs
- **THEN** nothing is built, the exit status is 1, and the output names both

#### Scenario: Variable of the caller that wins
- **WHEN** a project accepts 6.8.3 and 6.10.1, `Qt6_ROOT` of the caller names 6.10.1, and `devflow4qt build -DCMAKE_PREFIX_PATH=FOLDER` names 6.8.3
- **THEN** nothing is built, the exit status is 1, and the output names `Qt6_ROOT` and the command with `--qt-path` for 6.8.3, which builds the project

#### Scenario: Refused after plain CMake
- **WHEN** plain CMake with `-DDEMO=ON` has failed in `build/dev`, and `devflow4qt build --qt-path` for a Qt that the project does not accept is refused
- **THEN** `DEMO` is still on in the next `devflow4qt build`

### Requirement: Something is missing
When configuring fails because CMake finds no compiler, or because a required search for Qt 6 finds none that fits, and at most `CMAKE_PREFIX_PATH` names one, the exit status SHALL be 3.
The output SHALL say how to get it: the usual package of the compiler, or for each Qt in `~/Qt` that is new enough for this search the command that builds with it.
The reason SHALL be what this run of CMake has shown. Every other failure of CMake, and every one whose reason is not certain, SHALL end with 1.

#### Scenario: No Qt found
- **WHEN** CMake finds no Qt 6, `~/Qt` has 6.8.3 and 6.10.1, and `devflow4qt build -DDEMO=ON` runs, also in a project with `find_package(QT NAMES Qt6 Qt5 REQUIRED)`
- **THEN** the exit status is 3, and the output has one complete command for each of the two, also with `-DDEMO=ON`, the newer one first

#### Scenario: Qt too old
- **WHEN** a project asks for Qt 6.9 in `find_package()`, CMake finds only 6.4.2, also through `-DCMAKE_PREFIX_PATH`, and `~/Qt` has 6.8.3 and 6.10.1
- **THEN** the message of CMake is shown, the exit status is 3, and the output has the command for 6.10.1 and none for 6.8.3

#### Scenario: No Qt anywhere
- **WHEN** CMake finds no Qt 6, and `~/Qt` does not exist
- **THEN** the exit status is 3, and the last line says to install Qt and to name it with `--qt-path`
- **AND** for a folder that was built with an older Qt than the project needs now, it also names the command that removes this folder

#### Scenario: No compiler
- **WHEN** no C++ compiler is on the computer, and `devflow4qt build` runs, also with `--preset asan`
- **THEN** the exit status is 3, and the last line names the package that brings one on Ubuntu

#### Scenario: Module of Qt
- **WHEN** CMake finds a Qt without a module that the project requires, or stops because `qt_standard_project_setup(REQUIRES)` demands a newer one
- **THEN** the message of CMake is shown, the exit status is 1, and the output names this Qt and the others in `~/Qt`

#### Scenario: Other library
- **WHEN** a project looks for Qt 6 only if it is there, does not find it, and stops because another library is missing
- **THEN** the message of CMake is shown, and the exit status is 1

#### Scenario: Other failure after a missing Qt
- **WHEN** a `devflow4qt build` ended with 3 because there is no Qt, `CMakeLists.txt` gets an error before its search for Qt, and `devflow4qt build` runs again
- **THEN** the exit status is 1

#### Scenario: Built without Qt 6
- **WHEN** a project can do without Qt 6 or takes Qt 5, and CMake finds no Qt 6
- **THEN** the project is built, and the last line says that it was built without Qt 6

#### Scenario: Again after a failure
- **WHEN** the first `devflow4qt build -DDEMO=ON` failed because the Qt that CMake found has not all modules, and `devflow4qt build` runs with `--qt-path` for one that has
- **THEN** the project is built, all modules come from the named Qt, `DEMO` is still on, and nobody had to remove the build folder

### Requirement: Qt of an existing build folder
A build folder that is not new SHALL keep its Qt, because files made with it stay there. Another Qt is one in another folder, links resolved, or of another minor version. The
variables of the caller SHALL NOT count here. When `--qt-path`, a preset, `-D` or the cache of CMake names only another one, the tool SHALL change
nothing, end with 2, name both and what names the new one, and say how to go on.

#### Scenario: Another Qt
- **WHEN** `build/dev` was built with Qt 6.8.3, and `devflow4qt build --qt-path ~/Qt/6.10.1/gcc_64` runs
- **THEN** nothing is configured or built, the exit status is 2, and the output names both with their folders and two ways: to leave the option out, or the commands
  that remove the folder and build with 6.10.1, with the hint that variables set in the folder are lost
- **AND** `devflow4qt build` without the option builds with 6.8.3 as before, and compiles nothing again

#### Scenario: Preset with a new Qt
- **WHEN** `build/dev` was built with a preset whose `CMAKE_PREFIX_PATH` names 6.8.3, a developer changes it to 6.10.1, and `devflow4qt build` runs
- **THEN** the exit status is 2, nothing is configured, and the output names the preset

#### Scenario: Changed by plain CMake
- **WHEN** `build/dev` was built with Qt 6.8.3, a developer has run `cmake --fresh` in it with Qt 6.10.1, and `devflow4qt build` runs
- **THEN** the exit status is 2, and the output names both and has the commands that remove the folder and build with 6.10.1

#### Scenario: Another variable
- **WHEN** `build/dev` was built with Qt 6.8.3, `CMAKE_PREFIX_PATH` names 6.10.1 since then, and `devflow4qt build` runs
- **THEN** the project is built with 6.8.3, and the exit status is 0

#### Scenario: Link to the same Qt
- **WHEN** `--qt-path` names the Qt of the folder through a link
- **THEN** the project is built, and nothing is compiled again

#### Scenario: Link to another Qt
- **WHEN** `build/dev` was built with `--qt-path` for a link to 6.8.3, the link now leads to 6.10.1, and `devflow4qt build` runs
- **THEN** the exit status is 2, nothing is configured, and the output names both versions

#### Scenario: Folder that plain CMake has made
- **WHEN** a developer has built `build/dev` only with plain CMake and Qt 6.8.3, and `devflow4qt build` runs
- **THEN** the project is built with 6.8.3, and from now on another Qt is refused

### Requirement: Qt that CMake changes
When CMake takes another Qt for an existing build folder while it configures, also only for a module, the tool SHALL build nothing, end with 1, and name
both and how to go on.

#### Scenario: Project that asks for more
- **WHEN** `build/dev` was built with Qt 6.8.3, the project now asks for 6.9, `CMAKE_PREFIX_PATH` names 6.10.1, and `devflow4qt build` runs
- **THEN** nothing is built, the exit status is 1, and the output names both and the commands that remove the folder and build again
- **AND** the same command ends in the same way again, and when the project asks for 6.5 as before, `devflow4qt build` builds with 6.8.3

#### Scenario: Qt that is gone
- **WHEN** the Qt of `build/dev` was removed from the computer, CMake finds another one, and `devflow4qt build` runs
- **THEN** nothing is built, the exit status is 1, and the output names both

### Requirement: Folders that are not used
The tool SHALL configure only in a folder that is new or empty, or that belongs to this project, links resolved. The folder `build/` of the project counts as empty when it holds
only other build folders of the project. The tool SHALL change nothing in any other folder, in one that holds the project, or in one that
`docs/project-interface.md` reserves for another command, end with 2, and name the reason and a way that works. It SHALL build nothing in a folder with several configurations.

#### Scenario: Folder of another project
- **WHEN** a preset names a folder outside of the project in which another project was built
- **THEN** the exit status is 2, the output names the other project, and shows no command that removes the folder

#### Scenario: Folder with other files
- **WHEN** a preset names a folder that has files but was never a build folder
- **THEN** the exit status is 2, and the files are unchanged

#### Scenario: Reserved folder
- **WHEN** the folder of a preset is a link to `build/check` of the project, or the folder above the project
- **THEN** the exit status is 2, and nothing is changed there

#### Scenario: Interrupted at first
- **WHEN** the first `devflow4qt build` was stopped while CMake was configuring, and is started again
- **THEN** the project is built with the settings of `dev`

#### Scenario: Several configurations
- **WHEN** a preset uses the generator `Ninja Multi-Config`, and `devflow4qt build` runs with it
- **THEN** nothing is built, the exit status is 2, and the output shows the commands of plain CMake for it

### Requirement: Commands that remove a folder
`build`, and every command that builds in the same folders, SHALL NOT remove or empty one itself. It SHALL show a command that does so only for a folder in the project that is a build of this project and holds
no other build folder, no folder that the tool keeps for itself, no file that git knows, and nothing that the command itself needs. The message SHALL say that everything in the folder is removed.

#### Scenario: Folder around other builds
- **WHEN** there is `build/dev`, a preset names the folder `build/` itself, and it is built with Qt 6.8.3 and then with `--qt-path` for 6.10.1
- **THEN** the first run builds the project and leaves `build/dev` as it was
- **AND** the second one ends with 2, and shows no command that removes `build/`

#### Scenario: Files that are no build
- **WHEN** a preset names the folder `build/`, git knows a file in it, and it is built with Qt 6.8.3 and then with `--qt-path` for 6.10.1
- **THEN** the second run ends with 2, and shows no command that removes the folder

#### Scenario: Copied cache
- **WHEN** a preset names the folder `docs/`, which has files of the project and a copy of the `CMakeCache.txt` of another build, and `devflow4qt build` runs with it
- **THEN** the exit status is 2, nothing is changed there, and the output shows no command that removes the folder

#### Scenario: Project that was moved
- **WHEN** a project was built with `devflow4qt build`, its folder gets another name, and `devflow4qt build` runs, also after `CMakeCache.txt` was deleted
- **THEN** the exit status is 2, and the output says that the project was moved or copied and shows the command that removes the build folder

### Requirement: One build at a time
Two runs of the tool SHALL NOT configure or build in the same folder at the same time, also when they name it differently. The second one SHALL end at once with 1 and say
that the folder is in use. It is in use as long as a program that a run has started there for configuring or building is running. When the tool itself was killed, these programs
SHALL be stopped as after a request to terminate.

#### Scenario: Two at the same time
- **WHEN** the first `devflow4qt build` in a new folder is still configuring, and a second one starts for a preset whose folder is a link to this one
- **THEN** the second one ends at once with 1, and the first one goes on undisturbed

#### Scenario: After an abrupt end
- **WHEN** a `devflow4qt build` was killed with SIGKILL during a build step
- **THEN** no program of this build is running any more after at most a minute, and `devflow4qt build` then builds the project

#### Scenario: File system without locks
- **WHEN** the build folder is on a file system that has no locks, as some network file systems, and `devflow4qt build` runs
- **THEN** the project is built, and a notice says that a second run in this folder would not be noticed

### Requirement: Output of a build
In a terminal the user SHALL see what CMake and the build program print. When standard output is no terminal and `--verbose` is not given, the tool SHALL ask these programs to
leave out progress and the messages that CMake calls `STATUS`, as far as they can, and SHALL pass on everything else. After a successful build the last line on standard error
SHALL name the build folder, the build type that CMake used, and the version and folder of Qt.

#### Scenario: Short in a pipe
- **WHEN** a project with 50 source files and one warning of the compiler is built for the first time through a pipe
- **THEN** the output holds the commands, the whole warning and the last line, no line for each file, and at most a few lines of CMake

#### Scenario: Output of a build step
- **WHEN** a build step prints several lines to standard output, and the project is built through a pipe
- **THEN** all of these lines are in the output

#### Scenario: Error in a pipe
- **WHEN** a source file does not compile, and `devflow4qt build` runs through a pipe
- **THEN** the whole message of the compiler is in the output

#### Scenario: Everything in a pipe
- **WHEN** the same project is built for the first time through a pipe with `--verbose`
- **THEN** the messages of CMake and a line of Ninja for each step are in the output too

#### Scenario: Progress in a terminal
- **WHEN** a project is built in a terminal
- **THEN** the progress of Ninja can be seen while it builds

#### Scenario: Another build program
- **WHEN** `build/dev` was made by plain CMake with Unix Makefiles, and `devflow4qt build` runs through a pipe
- **THEN** the project is built with them, and the exit status is 0

#### Scenario: Build type of the project
- **WHEN** a project sets `CMAKE_BUILD_TYPE` to Release in its `CMakeLists.txt`, and another one has a folder without a build type
- **THEN** the last line says `Release` for the first one and `no build type` for the other
