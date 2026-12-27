## Purpose

One command that says whether a project is ready to be handed on. What holds for every command is in the capability `cli`; how the project is built and tested, and which files are formatted, is in `build`, `test` and `format`.

## ADDED Requirements

### Requirement: Check
`devflow4qt check` SHALL run the steps `format`, `build`, `test`, `asan` and `clang-tidy`, in this order. It SHALL end with 0 only when at least one step has passed and none has failed. It SHALL change nothing in the project
but its own folder `build/check`, and SHALL never say that a step has passed that did not run to its end.

#### Scenario: All steps
- **WHEN** a project has a `.clang-format`, a `.gersemirc`, a `.clang-tidy` and tests, nothing is wrong with it, and `devflow4qt check` runs
- **THEN** all five steps pass, the exit status is 0, and `git status` is as before

#### Scenario: Build of the daily work
- **WHEN** a source file has an error, `build/dev` is there from before this error, and `devflow4qt check` runs
- **THEN** the exit status is 1, and `build/dev` is unchanged

### Requirement: Steps of a project
`format` SHALL run when a file has settings as the command `format` wants them, `clang-tidy` when a source has a `.clang-tidy` in its folder or above it up to the root of the git work tree, `test` and `asan` when CTest knows a
test, and `build` always. A step that the project does not switch on SHALL be left out, and the output SHALL name it and what switches it on. This SHALL NOT change the exit status.

#### Scenario: Project without settings
- **WHEN** a project has tests, but neither `.clang-format` nor `.gersemirc` nor `.clang-tidy`, and `devflow4qt check` runs
- **THEN** `build`, `test` and `asan` run, the exit status is 0, and the last line names `format` and `clang-tidy` as left out

#### Scenario: Project without tests
- **WHEN** a project registers no test, and `devflow4qt check` runs
- **THEN** `build` runs, nothing is built for `asan`, the exit status is 0, and the output names `enable_testing()`

#### Scenario: Settings above the repository
- **WHEN** only the home folder above the repository has a `.clang-tidy`, and `devflow4qt check` runs
- **THEN** `clang-tidy` is left out

#### Scenario: Archive without git
- **WHEN** a project with a `.clang-format` was unpacked from an archive outside of any repository, and `devflow4qt check` runs
- **THEN** `format` and `clang-tidy` are left out, because only git tells which files are those of the project, and the other steps run

### Requirement: Chosen steps
`devflow4qt check STEP...` SHALL run only the named steps, each once and in the usual order, and before them what they need: `test` and `clang-tidy` need `build`. When a named step cannot run because the project does not switch it on,
the tool SHALL end with 2, or with 1 when only the build shows that there is no test, and say what switches it on. An unknown name SHALL lead to 2, and the output names the steps.

#### Scenario: One step
- **WHEN** `devflow4qt check format` runs on a computer without Qt and without a compiler
- **THEN** only the form is checked, nothing is built, and the exit status is 0 when it is right

#### Scenario: Step that needs a build
- **WHEN** `devflow4qt check clang-tidy` runs
- **THEN** `build` and `clang-tidy` run, and `test` does not

#### Scenario: Named step without settings
- **WHEN** a project has no `.clang-tidy`, and `devflow4qt check format clang-tidy` runs
- **THEN** no step runs, the exit status is 2, and the last line names `.clang-tidy`

#### Scenario: Unknown step
- **WHEN** `devflow4qt check tidy` runs
- **THEN** nothing is started, the exit status is 2, and the output names `clang-tidy`

### Requirement: After a failure
A step that fails SHALL NOT keep the others from running, except that after a failed `build` the steps `test`, `asan` and `clang-tidy` do not run: they need it, or would mostly repeat its errors. The output SHALL name them. The exit status SHALL be 1 when a step has failed, otherwise 3
when a step could not run because something is missing on the computer.

#### Scenario: Two failures
- **WHEN** a file is not formatted, a test fails, and `devflow4qt check` runs
- **THEN** all steps run, the exit status is 1, and the last line names `format` and `test` as failed

#### Scenario: Warning
- **WHEN** a source has a warning of GCC, and `devflow4qt check` runs
- **THEN** `build` fails, `test`, `asan` and `clang-tidy` do not run, the exit status is 1, and the last line names all four

#### Scenario: Computer without a compiler
- **WHEN** no compiler is installed, all files are formatted, and `devflow4qt check` runs
- **THEN** `format` passes, the exit status is 3, and the output has the command that installs a compiler
- **AND** the exit status is 1 when a file is not formatted

### Requirement: Step format
The step `format` SHALL fail when `devflow4qt format` would change a file or could not format it, and SHALL change none. It SHALL look at the same files with the same settings and the same versions, and SHALL name the files, at most ten in one line and the number
of the others, and the command that formats them.

#### Scenario: File that is not formatted
- **WHEN** `src/a.cpp` is not formatted, and `devflow4qt check format` runs
- **THEN** the file is unchanged, the exit status is 1, and the last line names `src/a.cpp` and `devflow4qt format`

#### Scenario: File that cannot be formatted
- **WHEN** a parenthesis is missing in `cmake/a.cmake`, and `devflow4qt check format` runs
- **THEN** the message of gersemi is shown, the exit status is 1, and the last line names `cmake/a.cmake`

### Requirement: Step build
The step `build` SHALL configure and build the project as `strict-gcc` of `docs/project-interface.md`: with GCC, unless the caller names another compiler, for Release, and with every warning as an error. The project alone chooses its
warnings. The help SHALL say how a project leaves out code of others that it builds. With a CMake older than 3.24, which cannot do this for every compiler, the tool SHALL end with 2 before the first step.

#### Scenario: Warning that Debug does not show
- **WHEN** a variable is used only in `Q_ASSERT()`, the project asks for `-Wall`, and `devflow4qt check build` runs
- **THEN** the exit status is 1, and the output has the warning of GCC as an error

#### Scenario: Library of others
- **WHEN** a project builds a library with `FetchContent` that has a warning, marks its targets with the properties `SYSTEM` and `COMPILE_WARNING_AS_ERROR OFF`, and `devflow4qt check build` runs
- **THEN** the step passes

#### Scenario: Older CMake of a project
- **WHEN** the `uv.lock` of a project fixes `cmake==3.22.6` for the group `dev`, and `devflow4qt check` runs
- **THEN** nothing is built, the exit status is 2, and the last line names both versions and `uv.lock`

### Requirement: Step test
The step `test` SHALL run all tests in the build of the step `build`, as `devflow4qt test` does without a name.

#### Scenario: Test that only passes in Debug
- **WHEN** a test calls a function within `Q_ASSERT()` and needs what it does, and `devflow4qt check` runs
- **THEN** `test` fails, and `asan` passes

### Requirement: Step asan
The step `asan` SHALL build the project with the sanitizers, as `asan` of `docs/project-interface.md`, and run all tests in this build as `devflow4qt test` does. When a preset `asan` of the project has no sanitizer for addresses, the step SHALL fail and say so,
because its success would say nothing.

#### Scenario: Memory that is lost
- **WHEN** a test passes and loses memory, and `devflow4qt check` runs
- **THEN** `test` passes, `asan` fails, and the output names the line that has asked for the memory

#### Scenario: Preset without sanitizers
- **WHEN** a preset `asan` of the project only names a Debug build, and `devflow4qt check asan` runs
- **THEN** the exit status is 1, and the last line names the preset and `-fsanitize=address`

### Requirement: Step clang-tidy
The step `clang-tidy` SHALL look at every C and C++ source that git tracks or would add, that has a `.clang-tidy`, and that the step `build` has compiled, with the checks that this file names. Every finding in a file of the project SHALL make the step fail, also one in a header that such a source includes, and SHALL be shown once with
its line and the name of its check. What a build has made and what is outside of the project SHALL NOT count.

#### Scenario: Finding
- **WHEN** two sources include `src/a.h`, a check that `.clang-tidy` names finds something in it, and `devflow4qt check` runs
- **THEN** the finding is shown once, the exit status is 1, and the last line says how many findings there are

#### Scenario: Generated code
- **WHEN** a check finds something only in a file that `moc` or `uic` has made, and `devflow4qt check` runs
- **THEN** `clang-tidy` passes

#### Scenario: Code of others
- **WHEN** `third_party/.clang-tidy` has `Checks: '-*'`, and `devflow4qt check` runs
- **THEN** no file below `third_party/` is looked at, and the step passes when nothing is found in the others

#### Scenario: Source that is not built
- **WHEN** `examples/a.cpp` is built only with an option that is off, and `devflow4qt check` runs
- **THEN** a notice has its name or the number of such files, and the step passes when nothing is found in the others

#### Scenario: Source that clang does not understand
- **WHEN** GCC accepts `src/a.cpp`, clang reports an error in it, and `devflow4qt check` runs
- **THEN** the step fails, and the message of clang is shown

### Requirement: Wrong settings of a step
Before the first step the tool SHALL see whether the programs of all steps of this run can read their settings. When one cannot, it SHALL show what is wrong, end with 2, and name the file and the version of the program. A step SHALL NOT run with other settings than those of the project.

#### Scenario: Broken clang-tidy settings
- **WHEN** `src/.clang-tidy` has a key that clang-tidy does not know, about which clang-tidy itself only warns, and `devflow4qt check` runs
- **THEN** no step runs, the exit status is 2, and the last line names `src/.clang-tidy` and the version of clang-tidy

#### Scenario: Settings of another step
- **WHEN** `.clang-tidy` is broken, and `devflow4qt check format` runs
- **THEN** the step runs

### Requirement: Folders of the check
Each build of `check` SHALL begin in an empty folder below `build/check`. The tool SHALL empty only what lies there and is no link, and only when it can see that a run of the tool has made it. Otherwise it SHALL end with 2 before the first step and change nothing. The folder stays after the run. A second `check` of the project at the same time SHALL end
at once with 1.

#### Scenario: What an earlier build has left
- **WHEN** `devflow4qt check` has passed, a header that a source includes is removed from the project but was copied into the build folder, and `devflow4qt check` runs
- **THEN** `build` fails

#### Scenario: Link in the place of the folder
- **WHEN** `build/check`, or a folder in it, is a link to a folder with files, and `devflow4qt check` runs
- **THEN** the exit status is 2, the last line names the link, and the files are unchanged

#### Scenario: Files of somebody else
- **WHEN** somebody has put files into `build/check/asan`, in which no build was, and `devflow4qt check` runs
- **THEN** the exit status is 2, and the files are unchanged

#### Scenario: After an abrupt end
- **WHEN** a `devflow4qt check` was killed at any moment, and is started again
- **THEN** all steps run as usual

#### Scenario: Two at the same time
- **WHEN** a `devflow4qt check` is running, and `devflow4qt check` and `devflow4qt build` start in the same project
- **THEN** the second `check` ends at once with 1, the `build` runs, and the first `check` goes on undisturbed

### Requirement: Settings of the builds
`check` SHALL accept the options of `build` except `--preset`, for all of its builds. A preset of the project called `strict-gcc` or `asan` SHALL count for the build of this name with everything but its folder. Without `--qt-path`, and when neither `-D` nor such a preset names a Qt, the builds SHALL get the Qt of the build `dev` when its
folder has one, otherwise the one that a new folder of `build` would get. The output SHALL name the Qt and where it comes from.

#### Scenario: Qt of the daily work
- **WHEN** CMake would find Qt 6.4.2, the project was built with `devflow4qt build --qt-path` for 6.8.3, and `devflow4qt check` runs
- **THEN** all builds use Qt 6.8.3, and the output names this Qt and `build/dev`

#### Scenario: Fresh clone in a CI
- **WHEN** there is no build folder, and `devflow4qt check --qt-path` names a Qt
- **THEN** all builds use it

#### Scenario: Option of the project
- **WHEN** `devflow4qt check -DWITH_TESTS=ON` runs
- **THEN** both builds have this option

#### Scenario: Preset of the project
- **WHEN** a preset `strict-gcc` of the project sets a variable that the project needs, and names the folder `out/strict`
- **THEN** `build` uses the variable, warnings are errors, and `out/strict` is not made

### Requirement: Variables that would hide an error
`CFLAGS`, `CXXFLAGS`, `LDFLAGS`, `ASAN_OPTIONS`, `LSAN_OPTIONS` and `UBSAN_OPTIONS` of the caller SHALL NOT reach a step, and ccache SHALL answer nothing from its store. A preset of the project MAY set these variables. A notice SHALL name those that the caller has set.

#### Scenario: Warnings that are switched off
- **WHEN** `CXXFLAGS=-w` is set, a source has a warning, and `devflow4qt check build` runs
- **THEN** the exit status is 1, and a notice names `CXXFLAGS`

#### Scenario: Leaks that are switched off
- **WHEN** `ASAN_OPTIONS=detect_leaks=0` is set, a test loses memory, and `devflow4qt check asan` runs
- **THEN** the exit status is 1

### Requirement: Result
At the end standard error SHALL have a line for each step: passed with its duration, failed with the reason, not run, or left out and why. The last line SHALL name what has failed, what did not run and what was left out, and the Qt when something was built. After a failure it SHALL have the command that runs the failed steps again. The output of
the builds and the tests is that of `build` and `test`.

#### Scenario: Last line of a success
- **WHEN** `clang-tidy` is left out, and the other steps pass
- **THEN** the last line says that 4 steps have passed and that `clang-tidy` was left out, and names the Qt

#### Scenario: Failed steps again
- **WHEN** `test` and `clang-tidy` have failed in `devflow4qt check --qt-path` with a Qt, and a user pastes the command of the last line
- **THEN** `build`, `test` and `clang-tidy` run with this Qt, and neither `format` nor `asan`

#### Scenario: Stopped check
- **WHEN** `devflow4qt check` gets SIGTERM while `asan` is built or clang-tidy looks at a file
- **THEN** nothing that it has started is running any more, the exit status is 1, and the last line names this step

### Requirement: Dry run of the check
With `--dry-run` the tool SHALL name the steps that would run and those that are left out, and print the commands of the builds and the tests. It SHALL start no formatter, compiler or analyzer on a file of the project, empty no folder, and say what only a real run can find out, such as whether there are tests.

#### Scenario: Preview
- **WHEN** a project has a `.clang-format`, and `devflow4qt check --dry-run` runs on a computer without the programs of the tool
- **THEN** the output names all five steps and what switches `clang-tidy` on, has the commands of both builds, and the exit status is 0
- **AND** nothing in `build/` was changed
