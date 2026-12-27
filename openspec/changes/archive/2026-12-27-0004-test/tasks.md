# Tasks

In every task the tests come first and fail before their code is there. Each scenario gets a test that starts the command and carries its name as a mark.

## 1. Output of a program, line by line

- [x] 1.1 `process.run()` with a function for the lines, also when the run is stopped or its output cannot be written
- [x] 1.2 `progress.py`: lines that can be left out, tests that are running
- [x] 1.3 `Stopped` with a text, up to the last line

## 2. What CTest says

- [x] 2.1 `ctest.py`: whether configuring alone has decided the list, and what an earlier run has left
- [x] 2.2 The list of the tests, and the expression for names and labels
- [x] 2.3 The report of a run

## 3. One flow with places for more

- [x] 3.1 `build.make()` with steps, without a change for `build`
- [x] 3.2 The same in a dry run, also when the folder is unknown

## 4. The command

- [x] 4.1 Arguments, the run of CTest, the last line of a success
- [x] 4.2 Scenario: Tests after a change
- [x] 4.3 Scenario: Error in the code
- [x] 4.4 Scenario: Build during the tests
- [x] 4.5 Scenario: Together with CTest
- [x] 4.6 Scenario: Another build
- [x] 4.7 Scenario: Tests of a build type
- [x] 4.8 Scenario: Jobs of the tests
- [x] 4.9 Scenario: One test
- [x] 4.10 Scenario: Name with signs
- [x] 4.11 Scenario: Labels and names
- [x] 4.12 Scenario: Fixture
- [x] 4.13 Scenario: Too many names
- [x] 4.14 Scenario: Older CMake of a project

## 5. Tests that are not there

- [x] 5.1 The question before the build and after it
- [x] 5.2 Scenario: Misspelled name
- [x] 5.3 Scenario: Test that was just written
- [x] 5.4 Scenario: Test that was removed
- [x] 5.5 Scenario: Unknown label
- [x] 5.6 Scenario: Name without this label
- [x] 5.7 Scenario: No test
- [x] 5.8 Scenario: Tests that are switched off
- [x] 5.9 Scenario: Folder that has switched its tests off

## 6. The result

- [x] 6.1 Counting, the last line of a failure, the offered command
- [x] 6.2 Scenario: All pass
- [x] 6.3 Scenario: Different failures
- [x] 6.4 Scenario: Nothing has passed
- [x] 6.5 Scenario: Error of CTest
- [x] 6.6 Scenario: Two failures
- [x] 6.7 Scenario: Many failures
- [x] 6.8 Scenario: Program that the build does not make

## 7. Output and stopping

- [x] 7.1 The filter in the command
- [x] 7.2 Scenario: One failure among many
- [x] 7.3 Scenario: Output that looks like CTest
- [x] 7.4 Scenario: Everything
- [x] 7.5 Scenario: Stopped during a test

## 8. Variables of the tests

- [x] 8.1 `testing_variables.py`: `UBSAN_OPTIONS` and `QT_QPA_PLATFORM`, tests with their own
- [x] 8.2 Scenario: Undefined behavior
- [x] 8.3 Scenario: Option of the caller
- [x] 8.4 Scenario: Preset with sanitizers
- [x] 8.5 Scenario: Option of a test
- [x] 8.6 Scenario: Computer without a display
- [x] 8.7 Scenario: Platform of the caller

## 9. Dry run, help and documents

- [x] 9.1 The dry run, the details with `--verbose`
- [x] 9.2 Scenario: Dry run with a name
- [x] 9.3 The help with its examples, `README.md`, `CHANGELOG.md`, `DEVELOPMENT.md`, `docs/project-interface.md`

## 10. All options together

- [x] 10.1 A table of PICT with the general rules
- [x] 10.2 Tests with real Qt in the CI
