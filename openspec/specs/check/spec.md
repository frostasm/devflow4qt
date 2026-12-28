# check Specification

## Purpose

One command that runs the checks which a project switches on, in builds of its own, and says what has passed, what has failed and what nobody has looked at. What holds for every command is in the capability `cli`; how the project is built and tested, and which files are formatted, is in `build`, `test` and `format`.

## Requirements

### Requirement: Check
`devflow4qt check` SHALL run the steps `format`, `build`, `test`, `asan` and `clang-tidy`, in this order. It SHALL end with 0 only when at least one step has passed, and none has failed or could not run. The tool itself SHALL change nothing in the project
but its folder `build/check`. It SHALL never say that a step has passed that did not run to its end or has looked at nothing.

#### Scenario: All steps
- **WHEN** a project has a `.clang-format`, a `.gersemirc`, a `.clang-tidy`, tests and `/build/` in its `.gitignore`, nothing is wrong with it, and `devflow4qt check` runs
- **THEN** all five steps pass, the exit status is 0, and `git status` is as before

#### Scenario: Build of the daily work
- **WHEN** a source file has an error, `build/dev` is there from before this error, and `devflow4qt check` runs
- **THEN** the exit status is 1, and `build/dev` is unchanged

### Requirement: Steps of a project
`format` SHALL run when a file has settings as the command `format` wants them, `clang-tidy` when a source has a `.clang-tidy` in its folder or above it up to the root of the git work tree, `test` and `asan` when CTest knows a test in the build of this step, and `build` always.
A step that the project does not switch on, or that finds nothing to look at, SHALL be left out, and the output SHALL say why. This SHALL NOT change the exit status.

#### Scenario: Project without settings
- **WHEN** a project has tests, but neither `.clang-format` nor `.gersemirc` nor `.clang-tidy`, and `devflow4qt check` runs
- **THEN** `build`, `test` and `asan` run, the exit status is 0, and the last line names `format` and `clang-tidy` as left out

#### Scenario: Project without tests
- **WHEN** a project registers no test and includes nothing that could do it later, and `devflow4qt check` runs
- **THEN** `build` runs, nothing is compiled for `asan`, the exit status is 0, and the output names `enable_testing()`

#### Scenario: Tests of one build type
- **WHEN** a project registers its tests only for the configuration `Debug`, and `devflow4qt check` runs
- **THEN** `test` is left out, and `asan` runs them

#### Scenario: Tests that CTest cannot list
- **WHEN** a file that a project names in `TEST_INCLUDE_FILES` has an error, and `devflow4qt check` runs
- **THEN** `test` and `asan` have failed and are not left out, and the exit status is 1

#### Scenario: Settings above the repository
- **WHEN** only the home folder above the repository has a `.clang-tidy`, and `devflow4qt check` runs
- **THEN** `clang-tidy` is left out

#### Scenario: Nothing to look at
- **WHEN** the only `.clang-tidy` is in `examples/`, whose sources are built only with an option that is off, and `devflow4qt check` runs
- **THEN** `clang-tidy` is left out and not named as passed

### Requirement: Files that only git can name
`format` and `clang-tidy` look only at files that git names. Outside of a repository they SHALL be left out. When a step has settings, but git is not installed, the step could not run, because something is missing on the computer. When git refuses the repository, the step SHALL fail below the message of git.

#### Scenario: Archive without a repository
- **WHEN** a project with a `.clang-format` was unpacked from an archive outside of any repository, and `devflow4qt check` runs
- **THEN** `format` is left out, the output says that only git tells which files are those of the project, and the other steps run

#### Scenario: Computer without git
- **WHEN** a repository has a `.clang-format` and no `build/check` yet, git is not installed, and `devflow4qt check` runs
- **THEN** the other steps run, and the exit status is 3

### Requirement: Chosen steps
`devflow4qt check STEP...` SHALL run only the named steps, each once and in the usual order, and before them what they need: `test` and `clang-tidy` need `build`. When a named step would be left out, the tool SHALL end with 2 before the first step
and say what switches it on. When this shows only later, the step SHALL fail, and the others run. An unknown name SHALL lead to 2, and the output names the steps.

#### Scenario: One step
- **WHEN** `devflow4qt check format` runs on a computer without Qt and without a compiler, and all files are formatted
- **THEN** nothing is built, the exit status is 0, and the last line says that only `format` was checked

#### Scenario: Step that needs a build
- **WHEN** `devflow4qt check clang-tidy` runs
- **THEN** `build` and `clang-tidy` run, and `test` does not

#### Scenario: Named step without settings
- **WHEN** a project has no `.clang-tidy`, and `devflow4qt check format clang-tidy` runs
- **THEN** no step runs, the exit status is 2, and the last line names `.clang-tidy`

#### Scenario: Named step without tests
- **WHEN** a project registers its tests only for the configuration `Debug`, and `devflow4qt check test asan` runs
- **THEN** `build` and `asan` pass, `test` has failed, the exit status is 1, and the output names the build type and `enable_testing()`

### Requirement: After a failure
A step that fails SHALL NOT keep the others from running. Only after a `build` that has failed or could not run, `test`, `asan` and `clang-tidy` do not run: they need it, or would mostly repeat its errors. The output SHALL name them. The exit status SHALL be 1 when a step has failed, otherwise 3
when one could not run because something is missing on the computer, as `build` says it. When a program of the tool cannot be installed, only the steps that need it SHALL fail.

#### Scenario: Two failures
- **WHEN** a file is not formatted, a test fails, and `devflow4qt check` runs
- **THEN** all steps run, the exit status is 1, and the last line names `format` and `test` as failed

#### Scenario: Warning
- **WHEN** a source has a warning of GCC, and `devflow4qt check` runs
- **THEN** `build` fails, `test`, `asan` and `clang-tidy` do not run, the exit status is 1, and the last line names all four

#### Scenario: Computer without a compiler
- **WHEN** no compiler is installed, the project fixes no version of CMake, all files are formatted, and `devflow4qt check` runs
- **THEN** `format` passes, `test`, `asan` and `clang-tidy` do not run, the exit status is 3, and the output has the command that installs a compiler
- **AND** the exit status is 1 when a file is not formatted

#### Scenario: Without the network
- **WHEN** clang-tidy is not installed yet, the other programs are, the network is not reachable, and `devflow4qt check` runs
- **THEN** `format`, `build`, `test` and `asan` run, `clang-tidy` has failed, and the exit status is 1

### Requirement: Step format
The step `format` SHALL fail when `devflow4qt format` would change a file or could not format it, and SHALL change none. It SHALL look at the same files with the same settings and the same versions. Its line SHALL name the files, at most ten and the number
of the others, and the command that formats them.

#### Scenario: File that is not formatted
- **WHEN** `src/a.cpp` is not formatted, and `devflow4qt check format` runs
- **THEN** the file is unchanged, the exit status is 1, and the output names `src/a.cpp` and `devflow4qt format`

#### Scenario: File that cannot be formatted
- **WHEN** a parenthesis is missing in `cmake/a.cmake`, and `devflow4qt check format` runs
- **THEN** the message of gersemi is shown, the exit status is 1, and the output names `cmake/a.cmake`

### Requirement: Step build
The step `build` SHALL build the project as `strict-gcc` of `docs/project-interface.md`: for Release, with the warnings of the compiler as errors, and with GCC, unless the caller names another compiler or there is no GCC. The project alone chooses its warnings, and which code it leaves out.
After an error Ninja SHALL go on with what does not depend on it, until twenty commands have failed. With a CMake older than 3.24 a run with this step SHALL end with 2 before the first step.

#### Scenario: Warning that Debug does not show
- **WHEN** a variable is used only within `#ifndef QT_NO_DEBUG`, the project asks for `-Wall`, and `devflow4qt check build` runs
- **THEN** the exit status is 1, and the output has the warning of the compiler as an error

#### Scenario: Two warnings
- **WHEN** two sources have a warning each, and `devflow4qt check build` runs
- **THEN** the output has both

#### Scenario: Library of others
- **WHEN** a project builds a library with a warning between `set(CMAKE_COMPILE_WARNING_AS_ERROR OFF)` and `unset(CMAKE_COMPILE_WARNING_AS_ERROR)`, and `devflow4qt check build` runs
- **THEN** the step passes, and its line names this library

#### Scenario: Computer with only clang
- **WHEN** clang is the only compiler on the computer, and `devflow4qt check build` runs
- **THEN** the project is built, and the line of the step names clang

#### Scenario: Older CMake of a project
- **WHEN** the `uv.lock` of a project fixes `cmake==3.22.6` for the group `dev`, and `devflow4qt check` runs
- **THEN** no step runs, the exit status is 2, and the last line names both versions and `uv.lock`
- **AND** `devflow4qt check format` runs as usual

### Requirement: Step test
The step `test` SHALL run all tests in the build of the step `build`, as `devflow4qt test` does without a name.

#### Scenario: Test that only passes in Debug
- **WHEN** a test calls a function within `Q_ASSERT()` and needs what it does, and `devflow4qt check` runs
- **THEN** `test` fails, and `asan` passes

### Requirement: Step asan
The step `asan` SHALL build the project as `asan` of `docs/project-interface.md`, and run all tests in this build as `devflow4qt test` does, also with its limits. When no target has the sanitizer for addresses, or the tests start programs of this build and none of these has it, the step SHALL fail: its success would say nothing.
When only some targets lack it, or some lack the sanitizer for undefined behavior, the line of the step SHALL name the first one and the number of the others.

#### Scenario: Memory that is lost
- **WHEN** a test passes and loses memory that nothing points to any more, and `devflow4qt check` runs
- **THEN** `test` passes, `asan` fails, and the report of the sanitizer is shown

#### Scenario: Preset without sanitizers
- **WHEN** a preset `asan` of the project only names a Debug build, and `devflow4qt check asan` runs
- **THEN** nothing is compiled, the exit status is 1, and the output names the preset and `-fsanitize=address`

#### Scenario: Flags of the project
- **WHEN** the `CMakeLists.txt` of a project sets `CMAKE_CXX_FLAGS` to `-Wall` and so drops the flags of the tool, and `devflow4qt check asan` runs
- **THEN** the exit status is 1, and the output names `CMAKE_CXX_FLAGS` and `-fsanitize=address`
- **AND** it is so too when the project has a library in C, which keeps the flags

#### Scenario: Library without sanitizers
- **WHEN** a project switches the sanitizers off for one library, and `devflow4qt check asan` runs
- **THEN** the step passes, and its line names this library

### Requirement: Step clang-tidy
The step `clang-tidy` SHALL look at every C and C++ source that `format` would choose by its place, that has a `.clang-tidy`, that the step `build` has compiled and that neither is nor imports a module of C++, with these settings and as it was compiled. A notice SHALL have the name or the number of the others.
When a unity build hides one, or the build has no commands at all, the step SHALL fail. An option `-f…`, `-g…` or `-m…` that clang refuses SHALL lead to a notice, not to a failure.

#### Scenario: Source that is not built
- **WHEN** `examples/a.cpp` is built only with an option that is off, and `devflow4qt check` runs
- **THEN** a notice names it, and the step passes when nothing is found in the others

#### Scenario: Source that imports a module
- **WHEN** `src/a.cpp` has `import m;`, and `devflow4qt check clang-tidy` runs on a build with clang
- **THEN** a notice names it with the words for a module of C++, and the other sources are looked at

#### Scenario: Options of GCC
- **WHEN** a project compiles with `-Wduplicated-cond` and `-fno-canonical-system-headers`, which clang does not know, and `devflow4qt check` runs
- **THEN** `clang-tidy` passes when nothing is found, and a notice names the second one, which clang refuses

#### Scenario: Precompiled header
- **WHEN** a project uses `target_precompile_headers()`, a source gets `<vector>` only from there, and `devflow4qt check` runs with GCC
- **THEN** `clang-tidy` passes when nothing is found

#### Scenario: Finding in a precompiled header
- **WHEN** `target_precompile_headers()` names `src/common.h`, in which clang-tidy finds something, and `devflow4qt check clang-tidy` runs
- **THEN** the finding is shown as one in any other header of the project

#### Scenario: Unity build
- **WHEN** a project sets `CMAKE_UNITY_BUILD`, and `devflow4qt check clang-tidy` runs
- **THEN** `build` passes, `clang-tidy` has failed, and the output offers `-DCMAKE_UNITY_BUILD=OFF`

#### Scenario: Source that clang does not understand
- **WHEN** GCC accepts `src/a.cpp`, clang reports an error in it or in a header of the system that it includes, and `devflow4qt check` runs
- **THEN** the step fails, also with `WarningsAsErrors: 'bugprone-*'`, and the message of clang is shown

### Requirement: Findings of clang-tidy
A finding SHALL count when it stands in a file below the folder of the project that git tracks or would add, also in a header that a source includes. When the settings name a `HeaderFilterRegex`, only the headers that fit it count. Files of a build and files below a `.clang-tidy` that switches off every check SHALL NOT count.
The output SHALL have each finding once, with its place and its check.

#### Scenario: Finding in a header
- **WHEN** two sources include `src/a.h`, a check that `.clang-tidy` names finds something in it, and `devflow4qt check` runs
- **THEN** the finding is shown once, the exit status is 1, and the line of the step says how many findings there are, and of which checks

#### Scenario: Generated code
- **WHEN** a check finds something only in a file that `moc` or `uic` has made, and `devflow4qt check` runs
- **THEN** `clang-tidy` passes

#### Scenario: Headers that the project names
- **WHEN** `.clang-tidy` has `HeaderFilterRegex: 'src/app/.*'`, a check finds something only in `src/vendor/json.hpp`, and `devflow4qt check` runs
- **THEN** `clang-tidy` passes

#### Scenario: Folder of others
- **WHEN** `third_party/.clang-tidy` has `Checks: '-*'`, `src/a.cpp` includes a header from there in which a check would find something, and `devflow4qt check` runs
- **THEN** no source below `third_party/` is looked at, and the step passes

### Requirement: Findings that are errors
Every finding that counts SHALL make the step `clang-tidy` fail. When the settings of a source name something in `WarningsAsErrors`, only the findings that it names do, and the line of the step SHALL have the number of the others. A finding that is an error for one source SHALL count as one, also when it is none for another.
An error that keeps clang-tidy from reading a source SHALL make the step fail, wherever it stands and whatever the settings name.

#### Scenario: Findings that are no errors
- **WHEN** `.clang-tidy` has `WarningsAsErrors: 'bugprone-*'`, only a check of `modernize-*` finds something, and `devflow4qt check` runs
- **THEN** the finding is shown, the step passes, and its line says that there is one finding that is no error

#### Scenario: Nothing named as an error
- **WHEN** `.clang-tidy` has `WarningsAsErrors: ''`, a check finds something, and `devflow4qt check` runs
- **THEN** the step fails

### Requirement: Wrong settings of a step
Before the first step the tool SHALL see whether the programs of all steps of this run can read their settings, and whether the arguments fit the builds. When something is wrong, it SHALL show it and end with 2. Wrong settings that only a later step shows SHALL make this step fail.
A step SHALL NOT run with other settings than those of the project. A check that `.clang-tidy` names and that this version does not know SHALL lead to a notice.

#### Scenario: Broken clang-tidy settings
- **WHEN** `src/.clang-tidy` has a key that clang-tidy does not know, about which clang-tidy itself only warns, and `devflow4qt check` runs
- **THEN** no step runs, the exit status is 2, and the last line names `src/.clang-tidy` and the version of clang-tidy

#### Scenario: Settings of another step
- **WHEN** `.clang-tidy` is broken, and `devflow4qt check format` runs
- **THEN** the step runs

#### Scenario: Wrong argument for a build
- **WHEN** `devflow4qt check --qt-path` names a folder without a Qt, and a file is not formatted
- **THEN** no step runs, and the exit status is 2

#### Scenario: Misspelled check
- **WHEN** `.clang-tidy` names the check `modernize-use-nulptr`, and `devflow4qt check` runs
- **THEN** a notice names it, and the other checks are used

### Requirement: Folders of the check
Each build of `check` SHALL begin in an empty folder below `build/check`. Before the first step the tool SHALL empty the folders of all builds of this run, but only those that a `check` of this project has made there and in which is no file that git knows, no mounted folder and nothing that this run needs. It SHALL follow no link in them.
Otherwise it SHALL end with 2, name the folder and the reason, and change nothing. The folders SHALL stay after the run.

#### Scenario: What an earlier build has left
- **WHEN** `devflow4qt check` has passed, a header that a source includes is removed from the project but was copied into the build folder, and `devflow4qt check` runs
- **THEN** `build` fails

#### Scenario: Results of an earlier run
- **WHEN** all steps have passed, then a source gets an error, and `devflow4qt check` runs
- **THEN** no report of a test is left below `build/check`

#### Scenario: Link in the place of the folder
- **WHEN** `build/check`, or a folder in it, is a link to a folder with files, and `devflow4qt check` runs
- **THEN** the exit status is 2, the last line names the link, and the files are unchanged

#### Scenario: Files of somebody else
- **WHEN** somebody has put files into `build/check/asan`, in which no build was, or has added a file in it to git, and `devflow4qt check` runs
- **THEN** the exit status is 2, and the files are unchanged

#### Scenario: Other projects in the build
- **WHEN** the build of a project fetches another project into its folder and builds it there, as `ExternalProject` does, and `devflow4qt check` runs twice
- **THEN** both runs end in the same way

#### Scenario: Project with two paths
- **WHEN** `devflow4qt check` has run on a computer, and runs again in a container that has the same project in another folder, and in which git accepts the repository
- **THEN** all steps run as usual

#### Scenario: Build of somebody else at this place
- **WHEN** a user has configured the project with plain CMake in `build/check/asan`, or has copied `build/dev` there, and `devflow4qt check` runs
- **THEN** the exit status is 2, and the folder is unchanged

#### Scenario: Folder that two projects share
- **WHEN** `build` is a link to the same folder in two work trees, `devflow4qt check` has run in the first one, and runs in the second one
- **THEN** the exit status is 2, the output names the first one, and its builds are unchanged

#### Scenario: After an abrupt end
- **WHEN** a `devflow4qt check` was killed at any moment, no program of it is running any more, and it is started again
- **THEN** all steps run as usual

### Requirement: Folders without an answer of git
When a folder has to be emptied, and it is not certain that git knows no file in it, the tool SHALL end before the first step with 3 when git is not installed, and with 1 below the message of git when it refuses the repository. It SHALL change nothing. The last line SHALL say what helps.

#### Scenario: Git that has gone
- **WHEN** `devflow4qt check` has run in a repository, git is not installed any more, and `devflow4qt check build` runs
- **THEN** no step runs, the exit status is 3, the last line names git, and the folders are unchanged

### Requirement: One check at a time
From before the first folder is emptied until the last program that builds, tests or analyzes has ended, a `check` that builds SHALL keep every other one that builds from running in the same project. The second one SHALL end at once with 1 and say that a `check` is running. A `check` that builds nothing and the other commands SHALL run beside it. On a file system without locks a notice SHALL say that another run would not be noticed.

#### Scenario: Two at the same time
- **WHEN** a `devflow4qt check` is running, and `devflow4qt check`, `devflow4qt check format` and `devflow4qt build` start in the same project
- **THEN** the second `check` ends at once with 1, the other two run, and the first `check` goes on undisturbed

#### Scenario: Programs that are still running
- **WHEN** a `devflow4qt check` is killed with SIGKILL while a program of it goes on for some seconds, and `devflow4qt check` starts at once
- **THEN** it ends with 1, and changes nothing as long as this program is running

### Requirement: Settings of the builds
`check` SHALL accept the options of `build` except `--preset`, for all of its builds. A preset of the project called `strict-gcc` or `asan` SHALL count for the build of this name with everything but its folder. What `strict-gcc` leaves open SHALL be as without a preset; `asan` has to name its sanitizers itself. When the project has presets, but not that of a build, a notice SHALL
say that the others do not count.

#### Scenario: Option of the project
- **WHEN** `devflow4qt check -DWITH_TESTS=ON` runs
- **THEN** both builds have this option

#### Scenario: Preset of the project
- **WHEN** a preset `strict-gcc` of the project sets a variable that the project needs, and names the folder `out/strict`
- **THEN** `build` uses the variable, builds for Release, warnings are errors, and `out/strict` is not made

### Requirement: Warnings that are no errors
The line of the step `build` SHALL say when, by a preset, `-D` or the project, its warnings are no errors, or that no target is compiled in C or C++. When warnings are no errors only in some targets, it SHALL name the first one and the number of the others.

#### Scenario: Preset that is less strict
- **WHEN** a preset `strict-gcc` of the project names a Debug build and `CMAKE_COMPILE_WARNING_AS_ERROR=OFF`, and `devflow4qt check build` runs
- **THEN** the step passes in spite of a warning, and its line says `Debug` and that warnings are no errors

### Requirement: Qt of the builds
Without `--qt-path`, and when neither `-D` nor the preset of a build names a Qt, it SHALL get the Qt of the build `dev` of this project when there is one that was made at this place, otherwise the one that a new folder of `build` would get. When the Qt of `dev` is not there any more, the tool SHALL end with 2 before the first step, and name the folder of `dev` and
`--qt-path`. The line of each build SHALL name its Qt, and `dev` when it comes from there.

#### Scenario: Qt of the daily work
- **WHEN** CMake would find Qt 6.4.2, the project was built with `devflow4qt build --qt-path` for 6.8.3, and `devflow4qt check` runs
- **THEN** all builds use Qt 6.8.3, and the output names this Qt and `build/dev`

#### Scenario: Fresh clone in a CI
- **WHEN** there is no build folder, CMake finds a Qt, and `devflow4qt check` runs
- **THEN** all builds use it, and the output names it

#### Scenario: Qt that was removed
- **WHEN** the Qt of `build/dev` was removed from the computer, and `devflow4qt check` runs
- **THEN** no step runs, and the exit status is 2

### Requirement: Variables that would hide an error
The variables `CFLAGS`, `CXXFLAGS`, `LDFLAGS`, `ASAN_OPTIONS`, `LSAN_OPTIONS`, `UBSAN_OPTIONS`, `GTEST_FILTER`, `GTEST_REPEAT`, `GTEST_TOTAL_SHARDS`, `GTEST_SHARD_INDEX` and `TESTBRIDGE_TEST_ONLY` of the caller SHALL reach neither a preset nor a program of a step, and ccache SHALL answer nothing from its store. The project MAY set these variables itself, such as in a preset. A notice SHALL name those that the caller has set.

#### Scenario: Warnings that are switched off
- **WHEN** `CXXFLAGS=-w` is set, a source has a warning, and `devflow4qt check build` runs
- **THEN** the exit status is 1, and a notice names `CXXFLAGS`

#### Scenario: Leaks that are switched off
- **WHEN** `ASAN_OPTIONS=detect_leaks=0` is set, a preset `asan` of the project takes over `$penv{ASAN_OPTIONS}`, a test loses memory, and `devflow4qt check asan` runs
- **THEN** the exit status is 1

### Requirement: Result
When a step begins, standard error SHALL name it, and when it ends, have a line about it: passed, with its duration, and for a build its folder, build type, compiler and Qt; failed, with the reason and what helps; could not run; not run; or left out, and why. At the end the lines of all steps of the run SHALL stand together. The output of the builds and the tests is that of `build` and `test`.

#### Scenario: Two steps
- **WHEN** `format` has failed, and `build` has passed after five minutes
- **THEN** the line that says so about `format` is there before the build begins, and both lines stand together at the end

#### Scenario: Stopped check
- **WHEN** `devflow4qt check` gets SIGTERM while `asan` is built or clang-tidy looks at a file
- **THEN** nothing that it has started is running any more, the exit status is 1, the last line names this step, and the lines of the steps before it are there

### Requirement: Output of clang-tidy
The findings SHALL go to standard output, each with the lines of clang-tidy about it. While clang-tidy runs, standard error SHALL say at least once a minute how many files are done, so that nobody takes the run for one that hangs.

#### Scenario: Long analysis
- **WHEN** clang-tidy needs more than a minute for all files, and the output goes into a file
- **THEN** a line with the number of files that are done comes before the minute is over

### Requirement: Last line
The last line SHALL name the steps that have failed, could not run, did not run or were left out, the number of those that have passed, and when steps were named, that only these were checked. After a failure it SHALL have one command of the tool: that of this run when `build` has failed or could not run, otherwise one that runs the steps again that have failed or could not run, with the options of this run.
When a step needs other arguments, it SHALL name this step instead, and no command.

#### Scenario: Last line of a success
- **WHEN** `clang-tidy` is left out, and the other steps pass
- **THEN** the last line says that 4 steps have passed and that `clang-tidy` was left out

#### Scenario: After a failed build
- **WHEN** a project has no tests, `build` has failed in `devflow4qt check --qt-path` with a Qt, the error is corrected, and a user pastes the command of the last line
- **THEN** `build` runs with this Qt, `test` and `asan` are left out, and the exit status is 0

#### Scenario: Without a Qt that fits
- **WHEN** CMake finds only a Qt that is older than the project needs, `~/Qt` has one that fits, and `devflow4qt check --jobs 2` runs
- **THEN** the output has the command with `--qt-path` for this Qt, and the last line has no command and names `build` as the step that says what helps

#### Scenario: After failed tests
- **WHEN** `test` has failed, all other steps have passed, and a user pastes the command of the last line
- **THEN** `build` and `test` run, and nothing else

### Requirement: Shorter ways after a failure
The output SHALL have commands for the folders that stay: after an error of the compiler one that goes on building, for failed tests one that builds and runs them again, and for each source with a finding that counts one that looks at it again. For a header one source is enough. This command SHALL end with 0 only when these findings
are gone, as far as they are errors. The commands for the other sources SHALL only be shown with `--verbose`.

#### Scenario: One finding
- **WHEN** clang-tidy finds something in `src/a.cpp`, a user corrects it and pastes the command for this source
- **THEN** only this source is looked at, and the command ends with 0, also in a project with options that only GCC knows

#### Scenario: Finding that is still there
- **WHEN** a finding in `src/a.cpp` or in a header that it includes has made the step fail, and a user pastes the command for this source without a correction
- **THEN** the finding is shown, and the command does not end with 0

#### Scenario: Warning that was corrected
- **WHEN** `build` has failed for a warning in one source, a user corrects it and pastes the command that goes on building
- **THEN** only what has changed or was not built yet is built, with warnings as errors, and the command ends with 0

#### Scenario: One test
- **WHEN** one of three tests fails in `asan`, a user corrects the code and pastes the command for the failed tests
- **THEN** only what has changed is built, only this test runs, with the sanitizers, and the command ends with 0

### Requirement: Files that change during the check
When a file that git names has changed between the begin and the end of a run, a notice SHALL name it, or the number of such files, and the last line SHALL say that the result is not for one state of the project. This SHALL NOT change the exit status, because a build of the project can write into its sources too.

#### Scenario: Work that goes on
- **WHEN** `src/a.cpp` is changed while `asan` is built, and all steps pass
- **THEN** the exit status is 0, and a notice names `src/a.cpp`

### Requirement: Help of the check
The help SHALL say what each step does and what switches it on; that a run of all steps builds the project twice from nothing, also after one that was stopped; that the next run removes everything in its folders below `build/check`, also changed sources of libraries that CMake has fetched there; which commands are for a single change;
that a CI has to name the steps that it expects; and how a project leaves out code of others.

#### Scenario: Warnings of a library
- **WHEN** a library that the project builds itself has a warning, and a user follows the help
- **THEN** `build` passes without a change of this library

### Requirement: Dry run of the check
With `--dry-run` the tool SHALL name the steps that would run and those that are left out, and print the commands for the folders, the builds and the tests, as if the folders were empty. It SHALL start no formatter, compiler or analyzer on a file of the project, empty no folder, end with 2 for a folder that a real run would refuse, and say what only a real run can find out, such as whether there are tests.

#### Scenario: Preview
- **WHEN** a project has a `.clang-format`, and `devflow4qt check --dry-run` runs on a computer without the programs of the tool
- **THEN** the output names all five steps and what switches `clang-tidy` on, has the commands of both builds, and the exit status is 0
- **AND** nothing in `build/` was changed

#### Scenario: Preview with files of somebody else
- **WHEN** somebody has put files into `build/check/asan`, in which no build was, and `devflow4qt check --dry-run` runs
- **THEN** the exit status is 2, and no line is printed that removes them
