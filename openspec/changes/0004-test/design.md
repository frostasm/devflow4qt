# Design

How `devflow4qt test` works. The requirements are in `specs/test/`, what a user can notice in `decisions.md`. "Tried" means with CMake and CTest 4.4.5.

## Context

`build` does the first half: it finds the project, the programs and the preset, watches over the Qt, configures and builds behind a lock. `test` adds a question before the build (are the given names there?) and a run of CTest after it, both behind the
same lock.

## Modules

| Module | Task |
|---|---|
| `build.py` | `make()` is what `build()` was, with places where a command adds its own steps |
| `testing.py` | the command `test`: its options, its steps, its last line |
| `ctest.py` | what CTest says: which tests there are, whether configuring alone has decided it, and the result of a run |
| `progress.py` | the lines of CTest in its output: which can be left out, and which tests are running |
| `process.py` | `run()` can hand the lines of a program to a function before they are printed |
| `suggest.py`, `cli.py` | names and labels in offered commands and in the arguments |

## Decisions

### 1. One flow with places for more

`make(arguments, project, output, steps)` calls four methods of `steps`. For `build` they do nothing, so nothing changes there.

| Method | When | What `test` does |
|---|---|---|
| `before_configuring(chosen, cmake)` | behind the lock | refuses a CMake below 3.21, which has no `ctest --output-junit`; notes the time of `CTestTestfile.cmake` |
| `variables(chosen)` | before the first command | `QT_QPA_PLATFORM` for the build |
| `before_building(ready)` | after configuring | refuses names, labels and a project without tests, when that is certain |
| `after_building(ready, last)` | after building, behind the lock | runs the tests and returns the last line |

`ready` has the program CMake, the chosen build, the model of CMake, the open lock and what offered commands repeat. Rejected: `test` calls `build()` and then CTest. The lock would be free in between, and the question before the build has no place.

### 2. Which tests there are

`ctest --show-only=json-v1` names every test with its command, labels and properties. It runs the test files, which can start programs of the project (`PRE_TEST`), and it writes `Testing/Temporary/LastTest.log` anew. So:

- Before the build it is asked only when names or labels are given and the list is certain. After the build it is always asked.
- It runs as a question (`process.ask()`), with ten minutes instead of one, and with the variables of the tests. `LastTest.log` gets its content back.
- When it fails, its error output is shown, and the run ends with 1: CTest has failed.

**Certain** is a list when each line of `CTestTestfile.cmake`, and of those in the folders that `subdirs()` names, is empty, a comment, or begins with `add_test(`, `set_tests_properties(`, `subdirs(`, `set_directory_properties(`, or with `if(CTEST_CONFIGURATION_TYPE`,
`elseif(CTEST_CONFIGURATION_TYPE`, `else()` or `endif()`. Everything else, such as an `include()`, a text over several lines or a file that cannot be read, leads to a build first.

**An old list** does not count. CMake writes `CTestTestfile.cmake` at every configuring when testing is switched on, and leaves the old file alone when it is off (tried). So when its time is the same before and after configuring, or there is none, the project has no tests, and
that is certain.

### 3. The run of CTest

```text
ctest --test-dir FOLDER -C BUILD_TYPE --output-on-failure --output-junit Testing/Temporary/devflow4qt.xml [-j N] [-R '^(a|b)$'] [-L '^(quick|slow)$']
```

- The program is `ctest` beside the CMake of the run. `-C` is left out without a build type. With `--verbose`, `-V` takes the place of `--output-on-failure`.
- Every sign of a name that is no letter, digit, `_`, `-` or `/` gets a backslash. Signs that mean nothing in an expression do not mind it (tried with eleven names, among them quotes, a backslash, a tab, `;` and `ü`).
- An expression above 20 000 bytes is refused with 2 and the advice to give a label: at about 30 000 bytes and more CTest calls it too big and **ends with 0** (tried: 29 kB work, 59 kB do not).
- The path of the report counts from the build folder. The file is removed before the run, and stays afterwards: a CI can use it.

### 4. The result

The report has one entry for each test, with its name and `status`:

| `status` | Reason in `skipped` | Counts as |
|---|---|---|
| `run` | | passed |
| `fail` | | failed |
| `notrun` | begins with `SKIP_` | skipped |
| `notrun` | anything else, such as `Unable to find executable`, `Fixture dependency failed` | failed |
| `disabled` | | switched off |

The run is a success when CTest has ended with 0, every chosen test of the list has an entry (names are counted, because two folders can have the same one), one of them has passed and none has failed. CTest has failed itself when there is no report, an entry is missing, or it has
not ended with 0 although no test has failed. The output in the report is cut at 300 kB, so it is never shown: the output on the screen comes from CTest itself.

Last lines, each behind `devflow4qt: `:

```text
12 tests passed, 1 skipped, 2 switched off in build/dev (Debug) with Qt 6.8.3 in /home/user/Qt/6.8.3/gcc_64
2 tests failed, 10 passed in build/dev (Debug) with Qt …; correct them and run them again: devflow4qt test io net
no chosen test has passed in build/dev (Debug) …: 1 skipped; …
```

### 5. Output in a pipe

Only when standard output is no terminal and there is no `--verbose`, `run()` reads the output of the program through a pipe and hands each line to a function, which returns it or nothing. In all other cases the program writes itself, as before.

- `run()` reads until the keeper has ended and nothing is left in the pipe. It does not wait for the end of the pipe: a program in a session of its own can hold it open.
- Lines stay bytes that are no text (`surrogateescape`), and a line without an end is printed too.
- A stop closes the pipe of the keeper as before; what CTest still prints is read, so that it cannot hang while writing.

`progress.py` leaves out two forms of lines, and only for tests of the list:

| Line | Left out when |
|---|---|
| `    Start  7: NAME` | the test 7 has this name and has not started yet |
| ` 12/100 Test  #7: NAME ....   Passed    0.01 sec` | also 12 is the number after that of the last result, and 100 is the total |

A test that prints the same line itself would have to guess the running number. Then its line is left out and that of CTest stays, which is the same text. A test has started and not ended when its result line has not come; these names go into the last line after a stop.

### 6. Variables of the tests

They are those of the build command, which has the `environment` of the preset. Two can be added. Both use the values that `process.Command` prints without showing a value of the caller.

- `QT_QPA_PLATFORM=offscreen` when `DISPLAY`, `WAYLAND_DISPLAY` and `QT_QPA_PLATFORM` are empty or missing after the preset. The build gets it too.
- `UBSAN_OPTIONS=halt_on_error=1:` followed by the value of the preset, or else of the caller. The later option wins (tried by a reviewer). It is added when a target has a flag `-fsanitize=` with `undefined`, as the file API of CMake says.

A notice names the first test, and how many there are, whose `ENVIRONMENT` sets `UBSAN_OPTIONS` without `halt_on_error=1`, or whose `ENVIRONMENT_MODIFICATION` sets, unsets or resets it so. The list of the tests has both properties.

### 7. Arguments

argparse gives a list of names only the first group of words: in `test a -j 2 b` the `b` is unknown. So `cli.py` adds unknown words without a dash to the names of a command that has names, and everything behind the first `--`. Names and labels are part of what an offered command
repeats; when a name begins with a dash, they stand behind `--`.

### 8. A dry run

It takes the same way: `after_building()` prints the command of CTest and says what only a real run can find out. It asks nothing, also not before the build, and reads no test file. When CMake is not installed yet and a preset is named, the folder is unknown, as for `build`.

## Tests

- Projects with `LANGUAGES NONE` whose tests are `cmake -E` and `sh`. A program that lists its tests after the build is a script that a custom command starts. Google Test itself is not needed.
- A table of PICT for the general rules of `tests/rules.py`: options of `test`, state of the folder, kinds of tests, output into a pipe or a terminal. It is made before the review of the code.
- With real Qt, in the group of the CI: a test with a window without a display, and an overflow in `asan`.
- `process.run()` and the stop are code that stops processes: a mutation tester looks at them before the review.

## Risks

- **A new form of the lines of CTest.** Then nothing is left out, and the output is longer, not wrong. A test with the real CTest notices it.
- **Test files with other commands** in a new CMake. Then the build comes first and the status is 1 instead of 2.
