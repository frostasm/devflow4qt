# test Specification

## Purpose

One command that builds a project and runs its tests, all of them or some. What holds for every command is in the capability `cli`, and how the project is
built in the capability `build`.

## Requirements

### Requirement: Test
`devflow4qt test` SHALL configure and build the project as `devflow4qt build` does with the same options, and then run the tests that are registered for CTest in this build
folder. It SHALL accept every option of `build`. When configuring or building does not succeed, it SHALL start no test and end as `build` does. The rule "One build at a time" of `build` SHALL
hold until the tests have ended.

#### Scenario: Tests after a change
- **WHEN** the tests of a project have passed, a developer breaks a function that a test checks, and `devflow4qt test` runs
- **THEN** the function is compiled again, this test fails, and the exit status is 1

#### Scenario: Error in the code
- **WHEN** a source file does not compile, the programs of the tests are there from an earlier build, and `devflow4qt test` runs
- **THEN** the message of the compiler is shown, no test runs, and the exit status is 1

#### Scenario: Build during the tests
- **WHEN** a test of `devflow4qt test` is still running, and `devflow4qt build` starts for the same folder
- **THEN** the second run ends at once with 1, and the test goes on

#### Scenario: Together with CTest
- **WHEN** one of three tests has failed in `devflow4qt test`
- **THEN** the log of CTest in the build folder has the output of all three, and `ctest --rerun-failed` there runs the failed one again

### Requirement: CTest of the build
CTest SHALL come from the CMake that has configured the build, and get the variables, the build type and the number of jobs of the build, also when the tool only asks it which tests there are. The
command of this question SHALL be printed only when it fails: the run that is printed asks the same again.

#### Scenario: Another build
- **WHEN** a preset names a folder outside of `build/` and sets a variable in its `environment`, without which a file in `TEST_INCLUDE_FILES` registers no test, and
  `devflow4qt test --preset` runs with it
- **THEN** the tests of this folder run, and they get the variable

#### Scenario: Tests of a build type
- **WHEN** a test is registered with `CONFIGURATIONS Release`, and `devflow4qt test --preset release` runs
- **THEN** this test runs, and `devflow4qt test` with its name ends with 2 in the build `dev`

#### Scenario: Jobs of the tests
- **WHEN** four tests do not disturb each other, `CTEST_PARALLEL_LEVEL=4` is set, and `devflow4qt test -j 2` runs
- **THEN** two of them run at the same time and never three, and without `-j 2` all four do

### Requirement: Chosen tests
`devflow4qt test NAME...` SHALL run only the tests with exactly these names, and `--label LABEL`, also `-L LABEL`, only those with exactly this label. With several names or several labels
a test SHALL need one of them, with both kinds one of each. CTest SHALL run all chosen tests in one run, together with the fixtures that they need. After `--` a name MAY begin with a dash.

#### Scenario: One test
- **WHEN** a project has the tests `io`, `io.fast` and `audio`, and `devflow4qt test io` runs
- **THEN** only `io` runs, and `devflow4qt test -- -x` runs only a test called `-x`

#### Scenario: Name with signs
- **WHEN** a test is called `Parser/Numbers.reads(1+1) $x`, and its name is given to `devflow4qt test`
- **THEN** only this test runs, also when the printed command is pasted into a shell

#### Scenario: Labels and names
- **WHEN** `a` has the label `quick`, `b` the label `slow`, `c` both, `d` the label `quicker`, and `devflow4qt test a b --label quick` runs
- **THEN** only `a` runs, and with `--label quick --label slow` and no name `a`, `b` and `c` do

#### Scenario: Fixture
- **WHEN** `io` and `net` require a fixture that the test `start-server` sets up, and `devflow4qt test io net` runs
- **THEN** `start-server` runs once, before both

### Requirement: Limits of CTest
The tool SHALL end with 2 before it configures when CMake is older than 3.21, whose CTest cannot write a result for each test, or when the names or the labels are so many that CTest would call them too big and end with 0. The last
line SHALL say what helps.

#### Scenario: Too many names
- **WHEN** 3000 different names of 20 letters are given to `devflow4qt test`
- **THEN** nothing is configured, no test runs, the exit status is 2, and the last line advises `--label`

#### Scenario: Older CMake of a project
- **WHEN** the `uv.lock` of a project fixes `cmake==3.20.5` for the group `dev`, and `devflow4qt test` runs
- **THEN** nothing is configured, the exit status is 2, and the last line names both versions and `uv.lock`

### Requirement: No such test
When a given name or label belongs to no test, or no test fits all that was given, the tool SHALL start no test and name the build type and what does not fit, with similar names or the labels that there are, at most ten of each. It
SHALL end with 2 before the build when it can see that configuring alone has decided which tests there are. When it is not certain, it SHALL build first and then end with 1. What an earlier
run has left SHALL NOT count.

#### Scenario: Misspelled name
- **WHEN** a project registers its tests with `add_test()`, among them `parser` and `io`, and `devflow4qt test io parsr` runs
- **THEN** nothing is built, no test runs, the exit status is 2, and the last line names `parsr` and `parser`

#### Scenario: Test that was just written
- **WHEN** a project whose tests are found by starting their program after it was built, as `gtest_discover_tests()` does it, was built, a developer adds the test `Parser.Empty`, and
  `devflow4qt test Parser.Empty` runs
- **THEN** the project is built, and only this test runs

#### Scenario: Test that was removed
- **WHEN** a developer removes a test from the program of such a project, and runs `devflow4qt test` with its name
- **THEN** the project is built, no test runs, the exit status is 1, and the last line names the test

#### Scenario: Unknown label
- **WHEN** the labels of tests from `add_test()` are `quick` and `slow`, and `devflow4qt test --label fast` runs
- **THEN** no test runs, the exit status is 2, and the last line names `quick` and `slow`, also when `--label quick` is given besides

#### Scenario: Name without this label
- **WHEN** `io` has the label `quick`, `net` the label `slow`, both from `add_test()`, and `devflow4qt test io --label slow` runs
- **THEN** no test runs, the exit status is 2, and the last line says that `io` does not have this label

### Requirement: Project without tests
When there is no test at all, the tool SHALL say so and not end with 0, because somebody who asks for tests would take this for success. The exit status follows the rule of "No such test".
The last line SHALL name the build type and `enable_testing()` in the `CMakeLists.txt` of the project folder, and say that an option of the project can switch its tests off. When `BUILD_TESTING` is off in
the build folder, it SHALL have the command that switches it on, for a project that uses it.

#### Scenario: No test
- **WHEN** a project registers no test and includes nothing that could do it later, and `devflow4qt test` runs
- **THEN** nothing is built, the exit status is 2, and the last line names `enable_testing()`

#### Scenario: Tests that are switched off
- **WHEN** a project adds its tests only with `BUILD_TESTING`, `devflow4qt test` has passed, and `devflow4qt test -DBUILD_TESTING=OFF` runs
- **THEN** no test runs, the exit status is 2, and the command of the last line runs the tests

### Requirement: Tests of an earlier run
When testing is switched off for a folder of the project, CMake leaves the list of its tests in the build folder, and CTest goes on running them. When the tool finds such lists beside that of the build folder, it SHALL
start no test, name the first folder, and offer the line that removes these files. It SHALL end with 2 before the build, or with 1 when only the build has brought them back.

#### Scenario: Folder that has switched its tests off
- **WHEN** a folder of a project calls `enable_testing()` for its own tests only with the option `CHILD_TESTS`, the project has other tests, `devflow4qt test` has passed, and `devflow4qt test -DCHILD_TESTS=OFF` runs
- **THEN** nothing is built, no test runs, and the exit status is 2
- **AND** after the line of the message was pasted, the same command runs the other tests and none of this folder

#### Scenario: Folder that comes back during the build
- **WHEN** a folder of the project has had tests and is left out now, a build step configures the project again with this folder and without its tests, and `devflow4qt test` runs
- **THEN** no test runs, the exit status is 1, and the last line has the line that removes the old list

### Requirement: Result of the tests
The exit status SHALL be 0 only when at least one chosen test has passed, none has failed, and CTest has a result for each and reports no error; otherwise 1. A test fails too when it crashes,
takes too long, cannot be started or misses its fixture. The last line SHALL say how many passed, failed, were skipped and are switched off, with the fixtures, and name the folder, the build
type and the Qt, or say that CTest itself has failed.

#### Scenario: All pass
- **WHEN** two tests of a project pass, one is skipped with `SKIP_RETURN_CODE`, one is switched off with `DISABLED`, and `devflow4qt test` runs
- **THEN** the exit status is 0, and the last line says 2 passed, 1 skipped and 1 switched off

#### Scenario: Different failures
- **WHEN** of six tests one passes, one fails, one crashes, one takes longer than its `TIMEOUT`, one needs a fixture whose setup fails, and `devflow4qt test` runs
- **THEN** the exit status is 1, the last line says that 5 failed, and the output says for each one what has happened

#### Scenario: Nothing has passed
- **WHEN** `io` is skipped, its fixture `start-server` passes, and `devflow4qt test io` runs
- **THEN** the exit status is 1, and the last line says that no chosen test has passed and one was skipped

#### Scenario: Error of CTest
- **WHEN** a file that a project names in `TEST_INCLUDE_FILES` has an error, and `devflow4qt test` runs
- **THEN** the exit status is 1, the message of CTest is shown, and the last line says that CTest failed

### Requirement: Failed tests again
After a failure the last line SHALL have the command that builds the project and runs the tests with the failed names again. When more than ten have failed, or their names are too long for CTest, it SHALL have the command of
this run instead and no list of names. When CTest has not found the programs of tests, the last line SHALL name the first one and the number of the others, and what to check: the command of the
test, and whether the default target builds the program.

#### Scenario: Two failures
- **WHEN** two of five tests have failed in `devflow4qt test --label quick`, one of them the cleanup of a fixture that has no label, and a user pastes the command of the last line
- **THEN** the project is built, and these two run with their fixtures

#### Scenario: Many failures
- **WHEN** all of 3000 tests fail, and `devflow4qt test` runs
- **THEN** the last line says so and names none of them

#### Scenario: Program that the build does not make
- **WHEN** the program of a test is marked with `EXCLUDE_FROM_ALL`, and `devflow4qt test` runs in a new build folder
- **THEN** the exit status is 1, and the last line names the program and the default target

### Requirement: Output of the tests
The output of a test that has failed SHALL be shown completely, and that of one that has passed only with `--verbose`. When standard output does not lead to a terminal and `--verbose` is not given,
the lines in which CTest names the start or the success of a test SHALL be left out, so that an agent reads only what matters. A line that CTest cannot have printed at this moment SHALL
stay, because it is from a test.

#### Scenario: One failure among many
- **WHEN** one of a hundred tests fails and prints 200 000 lines, and `devflow4qt test -j 4` runs into a pipe
- **THEN** the output has all of this text and no line of CTest about a test that passed, and the last line says that 1 failed and 99 passed

#### Scenario: Output that looks like CTest
- **WHEN** a failed test starts a CTest of its own and prints its line `1/1 Test #1: inner ....   Passed    0.01 sec`, and `devflow4qt test` runs into a pipe
- **THEN** the output has this line

#### Scenario: Everything
- **WHEN** all tests pass, one of them prints a text, and `devflow4qt test --verbose` runs into a pipe
- **THEN** the output has this text and a line for each test

### Requirement: Findings of the sanitizers
When a target of the build is compiled with the sanitizer for undefined behavior, as in `asan`, the tool SHALL let the tests end with an error at the first finding, which would only be a message
in a test that passes. The options in the `UBSAN_OPTIONS` that the build gets SHALL stay and win. When tests change this variable themselves, so that they go on after a finding, one notice SHALL
name the first of them and their number; of tests with one name only when all of them do.

#### Scenario: Undefined behavior
- **WHEN** a test lets a signed number overflow and would pass otherwise, and `devflow4qt test --preset asan` runs, also with `UBSAN_OPTIONS=print_stacktrace=1`
- **THEN** the test fails, the output names the line of the source, in the second case with a stack trace, and the exit status is 1

#### Scenario: Option of the caller
- **WHEN** the caller has set `UBSAN_OPTIONS=halt_on_error=0`, and the same command runs
- **THEN** the test passes

#### Scenario: Preset with sanitizers
- **WHEN** a preset of the project adds `-fsanitize=undefined`, and `devflow4qt test --preset` runs with it and the same test
- **THEN** the test fails

#### Scenario: Option of a test
- **WHEN** this test has the property `ENVIRONMENT` with `UBSAN_OPTIONS=print_stacktrace=0`, or `ENVIRONMENT_MODIFICATION` with `UBSAN_OPTIONS=unset:`
- **THEN** a notice names the test and the variable, and there is none for `ENVIRONMENT` with `UBSAN_OPTIONS=halt_on_error=1`

### Requirement: Tests with windows
When `DISPLAY`, `WAYLAND_DISPLAY` and `QT_QPA_PLATFORM` have no value, neither from the caller nor from the preset, the tool SHALL set `QT_QPA_PLATFORM=offscreen` for the build, which can start
programs of tests, and whenever it starts CTest. Most tests with windows then need no display. What a test sets itself SHALL win.

#### Scenario: Computer without a display
- **WHEN** a test shows a plain window with Qt Widgets, `DISPLAY` is empty, `WAYLAND_DISPLAY` is not set, and `devflow4qt test` runs
- **THEN** the test passes, a build step gets `offscreen` too, and the printed commands name `QT_QPA_PLATFORM=offscreen`

#### Scenario: Platform of the caller
- **WHEN** there is no display, and `QT_QPA_PLATFORM=minimal` comes from the caller, from the preset or from the property `ENVIRONMENT` of a test
- **THEN** the test gets `minimal`, and with `DISPLAY=:99` from the preset it gets no platform from the tool

### Requirement: Dry run of the tests
A dry run SHALL print the command for the tests after those of `build`. It SHALL NOT ask CTest for the tests, because this can start programs of the project and empties the log of the last run.
So it SHALL say that only a real run can find out whether there are tests with the given names and labels.

#### Scenario: Dry run with a name
- **WHEN** a test has failed, and `devflow4qt test --dry-run io` runs
- **THEN** the last printed command is that of CTest with this name, a notice says that the name was not looked for, the exit status is 0, and the log and the list of failed tests are as before

### Requirement: Stopped tests
When a run is stopped while tests run and the lines of CTest are left out, the last line SHALL name the tests that CTest has started and not ended, so that one that hangs can be found.

#### Scenario: Stopped during a test
- **WHEN** `io` has passed, `net` has started a server in the same session and waits, and `devflow4qt test` runs into a pipe and gets `SIGTERM`
- **THEN** neither CTest nor the test nor the server runs afterwards, the exit status is 1, and the last line names `net` and not `io`
