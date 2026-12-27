## Purpose

One command that builds a project and runs its tests, all of them or some. What holds for every command is in the capability `cli`, and how the project is
built in the capability `build`.

## ADDED Requirements

### Requirement: Test
`devflow4qt test` SHALL configure and build the project as `devflow4qt build` does with the same options, and then run the tests that are registered for CTest in this build
folder. It SHALL accept every option of `build`. When configuring or building does not succeed, it SHALL run no test and end as `build` does. No other run of the tool SHALL build
in this folder before the tests have ended.

#### Scenario: Tests after a change
- **WHEN** the tests of a project have passed, a developer breaks a function that a test checks, and `devflow4qt test` runs
- **THEN** the function is compiled again, this test fails, and the exit status is 1

#### Scenario: Error in the code
- **WHEN** a source file does not compile, the programs of the tests are there from an earlier build, and `devflow4qt test` runs
- **THEN** the message of the compiler is shown, no test runs, and the exit status is 1

#### Scenario: Another build
- **WHEN** `devflow4qt test --preset release` runs
- **THEN** the project is built in the folder of `release`, and the tests of this folder run

#### Scenario: Together with CTest
- **WHEN** `devflow4qt test` has run, and a developer starts `ctest --test-dir build/dev --rerun-failed`
- **THEN** CTest runs the tests that have failed

### Requirement: Chosen tests
`devflow4qt test NAME...` SHALL run only the tests with exactly these names, and `--label LABEL`, also `-L LABEL`, only those with exactly this label. With several names or several labels
a test SHALL need one of them, with both kinds one of each. Tests that a chosen one needs by a fixture run too, as CTest does it. The whole project is built.

#### Scenario: One test
- **WHEN** a project has the tests `io`, `io.fast` and `audio`, and `devflow4qt test io` runs
- **THEN** only `io` runs

#### Scenario: Name with signs
- **WHEN** a test is called `Parser/Numbers.reads(1+1)`, and its name is given to `devflow4qt test`
- **THEN** only this test runs, also when the printed command is pasted into a shell

#### Scenario: Label
- **WHEN** two of three tests have the label `quick`, and `devflow4qt test --label quick` runs
- **THEN** these two run

#### Scenario: Fixture
- **WHEN** `io` requires a fixture that the test `start-server` sets up, and `devflow4qt test io` runs
- **THEN** `start-server` runs before `io`

### Requirement: No such test
When no test has a given name or label, or none is left with all that was given, the tool SHALL run no test and name what does not fit, with similar names of tests or with the labels that there
are. The exit status SHALL be 2 when this can be seen after configuring, before anything is built, and 1 when only the finished build shows which tests there are.

#### Scenario: Misspelled name
- **WHEN** a project has the test `parser`, and `devflow4qt test parsr` runs
- **THEN** nothing is built, no test runs, the exit status is 2, and the last line names `parsr` and `parser`

#### Scenario: Name that only the build shows
- **WHEN** the tests of a program are found by starting it after it was built, as `gtest_discover_tests()` does it, and `devflow4qt test` gets a name that none of them has
- **THEN** the project is built, no test runs, the exit status is 1, and the last line names the given name

#### Scenario: Unknown label
- **WHEN** the labels of the tests are `quick` and `slow`, and `devflow4qt test --label fast` runs
- **THEN** no test runs, the exit status is 2, and the last line names `quick` and `slow`

### Requirement: Project without tests
When there is no test at all, the tool SHALL say so and not end with 0, because somebody who asks for tests would take this for success. It SHALL end with 2 when this can be
seen before anything is built, otherwise with 1, and name what is missing: `enable_testing()` and a test, or a variable of the build folder that switches the tests off.

#### Scenario: No test
- **WHEN** a project registers no test, and `devflow4qt test` runs
- **THEN** nothing is built, the exit status is 2, and the last line names `enable_testing()`

#### Scenario: Tests that are switched off
- **WHEN** a project adds its tests only with `BUILD_TESTING`, a developer has built with `-DBUILD_TESTING=OFF`, and `devflow4qt test` runs
- **THEN** the exit status is 2, and the last line has a command with `-DBUILD_TESTING=ON`, which runs the tests

### Requirement: Result of the tests
The exit status SHALL be 0 when no test that ran has failed, and 1 when at least one failed, crashed, took too long or could not be started. The last line SHALL say how many ran, in
which folder, with which build type and Qt. After a failure it SHALL say how many failed and have the command that runs these again. Tests that were skipped or are switched off SHALL NOT count
as passed: the last line names their number.

#### Scenario: All pass
- **WHEN** a project has three tests, one of them says that it is skipped, the others pass, and `devflow4qt test` runs
- **THEN** the exit status is 0, and the last line says that two tests passed and one was skipped

#### Scenario: Different failures
- **WHEN** of five tests one fails, one crashes, one takes longer than its `TIMEOUT` and one names a program that is not there, and `devflow4qt test` runs
- **THEN** the exit status is 1, the last line says that four of five failed, and the output says for each one what has happened

#### Scenario: Failed tests again
- **WHEN** tests have failed, and a user pastes the command of the last line
- **THEN** the project is built, and only the tests that have failed run

#### Scenario: Nothing has run
- **WHEN** the only test of a project is switched off with the property `DISABLED`, and `devflow4qt test` runs
- **THEN** the exit status is 0, and the last line says that no test ran and one is switched off

### Requirement: Output of the tests
The output of a test that has failed SHALL be shown, and that of one that has passed only with `--verbose`. When standard output does not lead to a terminal, the lines about tests that passed
SHALL be left out too, unless `--verbose` is given, so that an agent reads only what matters. What CTest writes into the build folder stays complete.

#### Scenario: One failure among many
- **WHEN** one of a hundred tests fails and prints why, and `devflow4qt test` runs into a pipe
- **THEN** the output has the text of this test, names no test that passed, and its last line says that 1 of 100 failed

#### Scenario: Everything
- **WHEN** all tests pass, one of them prints a text, and `devflow4qt test --verbose` runs into a pipe
- **THEN** the output has this text and a line for each test

### Requirement: Findings of the sanitizers
With the build `asan` of the tool, a test SHALL fail when its program reports an error of memory, a leak or undefined behavior, also when the program would go on after it. The options of the
sanitizers that the caller has set in the environment SHALL win.

#### Scenario: Undefined behavior
- **WHEN** a test lets a signed number overflow and would pass otherwise, and `devflow4qt test --preset asan` runs
- **THEN** the test fails, the output names the line of the source, and the exit status is 1

#### Scenario: Options of the caller
- **WHEN** the caller has set `UBSAN_OPTIONS=halt_on_error=0`, and the same command runs
- **THEN** the test passes

### Requirement: Tests with windows
When neither `DISPLAY` nor `WAYLAND_DISPLAY` is set, the tool SHALL run the tests with `QT_QPA_PLATFORM=offscreen`, with which Qt needs no display. A value of the caller or of the test itself
SHALL win.

#### Scenario: Computer without a display
- **WHEN** a test shows a window with Qt, neither `DISPLAY` nor `WAYLAND_DISPLAY` is set, and `devflow4qt test` runs
- **THEN** the test passes, and the printed command names `QT_QPA_PLATFORM=offscreen`

#### Scenario: Platform of the caller
- **WHEN** there is no display, the caller has set `QT_QPA_PLATFORM=minimal`, and `devflow4qt test` runs
- **THEN** the tests get `minimal`

### Requirement: Dry run of the tests
A dry run SHALL print the commands for configuring, for building and for the tests. It cannot know the tests, so it SHALL say that only a real run can find out whether there are tests with the given
names and labels.

#### Scenario: Dry run with a name
- **WHEN** `devflow4qt test --dry-run io` runs in a project that was never built
- **THEN** the three commands are printed, nothing is changed, the exit status is 0, and a notice says that the name was not looked for

### Requirement: Stopped tests
When a run is stopped while tests run, CTest, the tests and the programs that they have started SHALL end too, as the capability `cli` says for every command.

#### Scenario: Stopped during a test
- **WHEN** a test has started a server and waits, and the run of `devflow4qt test` gets `SIGINT`
- **THEN** neither CTest nor the test nor the server runs afterwards, and the exit status is 1
