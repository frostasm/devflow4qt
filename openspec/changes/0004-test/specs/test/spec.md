## Purpose

One command that builds a project and runs its tests, all of them or some. What holds for every command is in the capability `cli`, and how the project is
built in the capability `build`.

## ADDED Requirements

### Requirement: Test
`devflow4qt test` SHALL configure and build the project as `devflow4qt build` does with the same options, and then run the tests that are registered for CTest in this build
folder, with the CTest of the same CMake and the variables that the build gets. It SHALL accept every option of `build`. When configuring or building does not succeed, it SHALL start no
test and end as `build` does. The rule "One build at a time" of `build` SHALL hold until the tests have ended.

#### Scenario: Tests after a change
- **WHEN** the tests of a project have passed, a developer breaks a function that a test checks, and `devflow4qt test` runs
- **THEN** the function is compiled again, this test fails, and the exit status is 1

#### Scenario: Error in the code
- **WHEN** a source file does not compile, the programs of the tests are there from an earlier build, and `devflow4qt test` runs
- **THEN** the message of the compiler is shown, no test runs, and the exit status is 1

#### Scenario: Another build
- **WHEN** a preset names a folder outside of `build/` and sets a variable in its `environment`, and `devflow4qt test --preset` runs with it
- **THEN** the tests of this folder run, and they get the variable

#### Scenario: Build during the tests
- **WHEN** a test of `devflow4qt test` is still running, and `devflow4qt build` starts for the same folder
- **THEN** the second run ends at once with 1, and the test goes on

#### Scenario: Jobs of the tests
- **WHEN** four tests take a second each, `CTEST_PARALLEL_LEVEL=4` is set, and `devflow4qt test -j 2` runs
- **THEN** never more than two of them run at the same time, and without `-j 2` all four do

#### Scenario: Together with CTest
- **WHEN** a test has failed in `devflow4qt test`, and a developer starts `ctest --rerun-failed` in the same build folder
- **THEN** CTest runs this test again, and its log has the output of every test of the first run

### Requirement: Chosen tests
`devflow4qt test NAME...` SHALL run only the tests with exactly these names, and `--label LABEL`, also `-L LABEL`, only those with exactly this label. With several names or several labels
a test SHALL need one of them, with both kinds one of each. CTest SHALL run all chosen tests in one run, together with the fixtures that they need. After `--` a name MAY begin with a dash.

#### Scenario: One test
- **WHEN** a project has the tests `io`, `io.fast` and `audio`, and `devflow4qt test io` runs
- **THEN** only `io` runs

#### Scenario: Name with signs
- **WHEN** a test is called `Parser/Numbers.reads(1+1) $x`, and its name is given to `devflow4qt test`
- **THEN** only this test runs, also when the printed command is pasted into a shell

#### Scenario: Labels and names
- **WHEN** `a` has the label `quick`, `b` the label `slow` and `c` both, and `devflow4qt test a b --label quick` runs
- **THEN** only `a` runs, and with `--label quick --label slow` and no name all three do

#### Scenario: Fixture
- **WHEN** `io` and `net` require a fixture that the test `start-server` sets up, and `devflow4qt test io net` runs
- **THEN** `start-server` runs once, before both

### Requirement: No such test
When a given name or label belongs to no test, or no test fits all that was given, the tool SHALL start no test and name what does not fit, with similar names or the labels that there are. The exit
status SHALL be 2, before anything is built, only when configuring alone decides which tests there are. Otherwise the tool SHALL build first and then end with 1. A list that an earlier
build has left SHALL NOT decide.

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
- **THEN** no test runs, the exit status is 2, and the last line names `quick` and `slow`

### Requirement: Project without tests
When there is no test at all, the tool SHALL say so and not end with 0, because somebody who asks for tests would take this for success. The exit status follows the rule of "No such test".
The last line SHALL name `enable_testing()` in the `CMakeLists.txt` of the project folder, and options of the project that can switch tests off. When `BUILD_TESTING` is off in the build
folder, it SHALL have the command that switches it on.

#### Scenario: No test
- **WHEN** a project registers no test, and `devflow4qt test` runs
- **THEN** nothing is built, the exit status is 2, and the last line names `enable_testing()`

#### Scenario: Tests that are switched off
- **WHEN** a project adds its tests only with `BUILD_TESTING`, a developer has built with `-DBUILD_TESTING=OFF`, and `devflow4qt test` runs
- **THEN** the exit status is 2, and the command of the last line runs the tests

### Requirement: Result of the tests
The exit status SHALL be 0 only when at least one test has passed, none has failed and CTest reports no error; otherwise 1. A test fails too when it crashes, takes too long, cannot be started or
misses its fixture. The last line SHALL say how many passed, failed, were skipped and are switched off, as CTest counts them, and name the folder, the build type and the Qt. When CTest
itself has failed, it SHALL say so.

#### Scenario: All pass
- **WHEN** two tests of a project pass, one is skipped with `SKIP_RETURN_CODE`, one is switched off with `DISABLED`, and `devflow4qt test` runs
- **THEN** the exit status is 0, and the last line says 2 passed, 1 skipped and 1 switched off

#### Scenario: Different failures
- **WHEN** of six tests one passes, one fails, one crashes, one takes longer than its `TIMEOUT`, one needs a fixture whose setup fails, and `devflow4qt test` runs
- **THEN** the exit status is 1, the last line says that 5 failed, and the output says for each one what has happened

#### Scenario: Nothing has passed
- **WHEN** the only test with the given name is switched off, and `devflow4qt test` runs with it
- **THEN** the exit status is 1, and the last line says that no test has passed and one is switched off

#### Scenario: Error of CTest
- **WHEN** a file that a project names in `TEST_INCLUDE_FILES` has an error, and `devflow4qt test` runs
- **THEN** the exit status is 1, the message of CTest is shown, and the last line says that CTest failed

### Requirement: Failed tests again
After a failure the last line SHALL have the command that builds the project and runs the failed tests again, with their fixtures. When more than ten have failed, it SHALL have the command of this
run instead, because a line with all names helps nobody. When the program of a test is not there after the build, the last line SHALL name this program and say that the build does not make
it.

#### Scenario: Two failures
- **WHEN** two of five tests have failed, and a user pastes the command of the last line
- **THEN** the project is built, and only these two run

#### Scenario: Many failures
- **WHEN** all of 3000 tests fail, and `devflow4qt test` runs
- **THEN** the last line says so and names none of them

#### Scenario: Program that the build does not make
- **WHEN** the program of a test is marked with `EXCLUDE_FROM_ALL`, and `devflow4qt test` runs in a new build folder
- **THEN** the exit status is 1, and the last line names the program and says that the build does not make it

### Requirement: Output of the tests
The output of a test that has failed SHALL be shown completely, and that of one that has passed only with `--verbose`. When standard output does not lead to a terminal and `--verbose` is not given,
the lines in which CTest names the start or the success of a test SHALL be left out, so that an agent reads only what matters. Nothing else SHALL be left out.

#### Scenario: One failure among many
- **WHEN** one of a hundred tests fails and prints why, and `devflow4qt test -j 4` runs into a pipe
- **THEN** the output has all of this text and no line of CTest about a test that passed, and the last line says that 1 failed and 99 passed

#### Scenario: Output that looks like CTest
- **WHEN** a failed test starts a CTest of its own and prints its line `1/1 Test #1: inner ....   Passed    0.01 sec`, and `devflow4qt test` runs into a pipe
- **THEN** the output has this line

#### Scenario: Everything
- **WHEN** all tests pass, one of them prints a text, and `devflow4qt test --verbose` runs into a pipe
- **THEN** the output has this text and a line for each test

### Requirement: Findings of the sanitizers
When a target of the build is compiled with the sanitizer for undefined behavior, as in `asan`, the tool SHALL let the tests end with an error at the first finding, which would only be a message
in a test that passes. Each option that the caller or the preset sets in `UBSAN_OPTIONS` SHALL win, and the others stay. When a test sets this variable itself, a notice SHALL say that
its findings can be missed.

#### Scenario: Undefined behavior
- **WHEN** a test lets a signed number overflow and would pass otherwise, and `devflow4qt test --preset asan` runs, also with `UBSAN_OPTIONS=print_stacktrace=1`
- **THEN** the test fails, the output names the line of the source, and the exit status is 1

#### Scenario: Option of the caller
- **WHEN** the caller has set `UBSAN_OPTIONS=halt_on_error=0`, and the same command runs
- **THEN** the test passes

#### Scenario: Preset with sanitizers
- **WHEN** a preset of the project adds `-fsanitize=undefined`, and `devflow4qt test --preset` runs with it and the same test
- **THEN** the test fails

#### Scenario: Option of a test
- **WHEN** this test has the property `ENVIRONMENT` with `UBSAN_OPTIONS=print_stacktrace=0`
- **THEN** a notice names the test and the variable

### Requirement: Tests with windows
When neither `DISPLAY` nor `WAYLAND_DISPLAY` has a value, the tool SHALL set `QT_QPA_PLATFORM=offscreen` for the build, which can start programs of tests, and for the tests. Qt then
needs no display. A value of the caller, of the preset or of a test itself SHALL win.

#### Scenario: Computer without a display
- **WHEN** a test shows a plain window with Qt Widgets, `DISPLAY` is empty, `WAYLAND_DISPLAY` is not set, and `devflow4qt test` runs
- **THEN** the test passes, and the printed command names `QT_QPA_PLATFORM=offscreen`

#### Scenario: Platform of the caller
- **WHEN** there is no display, the caller has set `QT_QPA_PLATFORM=minimal`, and `devflow4qt test` runs
- **THEN** the tests get `minimal`

### Requirement: Dry run of the tests
A dry run SHALL print the command for the tests after those of `build`. It SHALL NOT ask CTest for the tests, because this can start programs of the project and empties the log of the last run.
So it SHALL say that only a real run can find out whether there are tests with the given names and labels.

#### Scenario: Dry run with a name
- **WHEN** a test has failed, and `devflow4qt test --dry-run io` runs
- **THEN** the last printed command is that of CTest with this name, a notice says that the name was not looked for, the exit status is 0, and the log of the failure is still there

### Requirement: Stopped tests
When a run is stopped while tests run, the last line SHALL name those that were running, so that a test that hangs can be found, also in a pipe.

#### Scenario: Stopped during a test
- **WHEN** the test `net` has started a server in the same session and waits, and `devflow4qt test` runs into a pipe and gets `SIGTERM`
- **THEN** neither CTest nor the test nor the server runs afterwards, the exit status is 1, and the last line names `net`
