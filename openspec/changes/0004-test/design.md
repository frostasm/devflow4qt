# Design

How `devflow4qt test` works. The requirements are in `specs/test/`, what a user can notice in `decisions.md`. "Tried" means with CMake and CTest 4.4.5.

## Context

`build` does the first half: it finds the project, the programs and the preset, watches over the Qt, configures and builds behind a lock. `test` adds a question before the build (are the given names there?) and a run of CTest after it, both behind the
same lock.

## Modules

| Module | Task |
|---|---|
| `build.py`, `foretell.py`, `cmake_commands.py` | `make()` is what `build()` was, with places where a command adds its own steps, also in a dry run |
| `testing.py` | the command `test`: its options, its steps, the messages about names and labels |
| `testing_result.py` | how a run has ended: the counts, the last line, the command that is offered |
| `testing_variables.py` | the variables that the tests get besides those of the build, and the tests that change them |
| `ctest.py` | what CTest says: which tests there are, whether configuring alone has decided it, and the result of a run |
| `progress.py` | the lines of CTest in its output: which can be left out, and which tests are running |
| `process.py`, `output.py` | `run()` can show each line of a program to a function that says whether it is printed; `ask()` can wait longer and hold the lock; `Stopped` can carry a text |
| `suggest.py`, `cli.py` | names and labels in offered commands and in the arguments; the text of `Stopped` in the last line |

## Decisions

### 1. One flow with places for more

`make(arguments, project, output, steps)` calls the methods of `steps`. For `build` they do nothing, so nothing changes there. `test` looks at the names and labels themselves before (3).

| Method | When | What `test` does |
|---|---|---|
| `check_cmake(cmake)` | when the programs are found, also in a dry run | refuses a CMake that is known to be below 3.21, which has no `ctest --output-junit` |
| `before_configuring(chosen)` | behind the lock, not in a dry run | marks the test files that are there, and keeps which ones and when (2) |
| `variables(preset)` | before the command that builds is made | `QT_QPA_PLATFORM` |
| `before_building(ready)` | after configuring, not in a dry run | refuses names, labels and a project without tests, when that is certain |
| `after_building(ready)` | after building, behind the lock, also in a dry run | runs the tests or prints how, and returns the last line |
| `foretell(building, build_type)` | in a dry run, when nobody knows the folder yet | returns the command of CTest |

`ready` has the program CMake with its version, the chosen build, the command that builds, the build type, the model of CMake, whether the folder keeps its settings, the open lock, what offered commands repeat, the folder with its build type and Qt for a message, and the last line of `build`.
Rejected: `test` calls `build()` and then CTest. The lock would be free in between, and the question before the build has no place.

### 2. Which tests there are

`ctest --show-only=json-v1` names every test with its command, labels and properties. It reads the test files, `CTestTestfile.cmake` in the build folder and in those that `subdirs()` names there. An `include()` in them can start programs of the project (`PRE_TEST`). So:

- **Certain** is the list when the test files hold only what CMake writes for `add_test()`. Then it is asked before the build, also without names, and the answer still counts after the build when the test files are the same. Asking starts nothing of the project then.
- Otherwise it is asked after the build.
- It gets the same `--test-dir`, `-C`, `-j` and variables as the run, and ten minutes instead of one. It is not printed, because the printed run does all that it does. When it fails, takes too long, or its answer cannot be read, its command is shown, and its error output as far as there is one, and the run ends with 1: CTest has failed. The answer begins at the first line `{`: an included file can print something before it.
- It writes `Testing/Temporary/LastTest.log` anew, and changes no other file there (tried). So this file is moved aside before and put back in a `finally`; when there was none, the new one is removed. When the tool is killed just then, the log of the last run lies beside it under the other name. The next question leaves it there and puts it back, unless `LastTest.log` is from a later run: only then it has a line `N/M Testing: NAME` (tried with 3.21.4 and 4.4.5).
- It runs below the keeper as every other program, and only the keeper has the lock. So nothing goes on when the tool is killed, and no other run can begin meanwhile.

**Only what CMake writes** means: each test file can be read as commands and comments of CMake, and the commands are `add_test()`, `set_tests_properties()`, `set_directory_properties()`, `subdirs()` with names that hold no variable, `else()`, `endif()`, and `if(CTEST_CONFIGURATION_TYPE MATCHES "^(…)$")` with its `elseif()`.
Everything else, such as an `include()` or a file that is there and cannot be read, leads to a build first. Below policy `CMP0110` CMake writes the name of a test without quotes, so there are backslashes and parentheses in the arguments too (tried). No folder of a text that cannot be read is followed: CTest runs nothing of a text with an error (tried). A folder of `subdirs()` without a test file has no tests: CTest goes on without a word (tried), and every
project has such a folder that calls `add_subdirectory()` before `enable_testing()`.

A `CTestCustom.cmake` or `CTestCustom.ctest` in the build folder leads to a build first too: CTest runs it as a script also for the question (tried), so it can start anything.

**What an earlier run has left.** CMake writes the test file of a folder where testing is switched on, and leaves the old one where it is not. There CTest goes on running the old tests (tried, for the project and for a folder below it). The time of the file does not tell which case it is: CMake below 4.0 does not touch a file that
would stay the same (tried with 3.21, 3.28, 3.31 and 4.0 to 4.4). So before configuring the tool adds a line to every test file of CMake in the build folder and in those that its files name, a comment that marks it. CMake writes the file anew when testing is on (tried with 3.28 and 4.4), and what still has the mark afterwards is old. One that no other names now can be named
again after configuring, so all are marked, but none in a folder with a `CMakeCache.txt` or a `.git` of its own that nothing names: another run can be at work there. A list that another run of CMake writes, because its folder has a `CMakeCache.txt` or because it is a link, is never marked and never old, also when a file of this build names it, as for an `ExternalProject`: this configuring says nothing about it. A file that was not known then, such as one outside of the build folder that was left out for a run, is old when it was changed last before the marking, by the clock of the file system.
Below 4.0 that can also be a list that would only stay the same; the run then ends once without need, and the next one passes. When configuring fails, the comment does no harm. A file without the first line of CMake is not marked.

- in the build folder itself: the project has no tests;
- in other folders: when they register tests, the run ends and offers the line that removes these files. The tool does not remove them itself, and running the old tests would tell something wrong about the project.

This is looked at before the build, with status 2, and again after it, with status 1 and before CTest is asked, because a build step can configure the project once more.

**Names and labels.** Each given name and each given label has to belong to a test of the list; one that does not is named, a name with those that are similar, a label with those that there are, at most ten of each. Then a test counts as chosen when it has one of the names and one of the labels, as far as they are given; when none does, the message says that they do not fit together. The messages name the build type, because CTest leaves out the tests of another one (`CONFIGURATIONS`).

### 3. The run of CTest

```text
ctest --test-dir FOLDER -C BUILD_TYPE --output-on-failure --output-junit Testing/Temporary/devflow4qt.xml [-j N] [-R '^(a|b)$'] [-L '^(quick|slow)$']
```

- The program is `ctest` beside the CMake of the run. `-C` is left out without a build type. With `--verbose`, `-V` takes the place of `--output-on-failure`.
- Every sign of a name that is no letter, digit, `_`, `-` or `/` gets a backslash. Signs that mean nothing in an expression do not mind it (tried with eleven names, among them quotes, a backslash, a tab, `;` and `ü`).
- CTest compiles an expression into at most 65 535 bytes, calls a larger one too big, and **ends with 0** (tried). A name costs 7 bytes, one for each plain sign and up to 9 for one with a backslash (measured with 3.21 and 4.4). Above 60 000 the names or labels are refused with 2, before anything else is done, with the advice to give a label. That is
  enough for 2400 names of 18 letters. Rejected: numbers with `-I`, which nobody can read in a printed command, and several runs, which would run a
  fixture several times.
- The path of the report counts from the build folder. The file is removed before the run, and stays afterwards: a CI can use it. A CTest that was stopped writes none (tried).

### 4. The result

The report has one entry for each test, with its name and `status`:

| `status` | Reason in `skipped` | Counts as |
|---|---|---|
| `run` | | passed |
| `fail` | | failed |
| `notrun` | begins with `SKIP_` | skipped |
| `notrun` | anything else, such as `Unable to find executable`, `Fixture dependency failed` | failed |
| `disabled` | | switched off |

- The program that CTest has not found stands only in the output of its entry: `Unable to find executable: NAME` (tried).
- A tab or a newline in a name is a space in the report (tried), so names are compared in this form.
- Two folders can have tests of the same name, and the report does not tell them apart. CTest 4.4.5 adds no fixture with the name of a chosen test (tried), but nothing says that this stays so. So for each name, the chosen tests that have passed are the passed entries less those that no chosen test can explain: passed − (entries − chosen), at least 0. The run rather says that no chosen test has passed than the opposite.

The run is a success when CTest has ended with 0, there is an entry for every chosen test, one of them has passed and none of the run has failed. CTest has failed itself when there is no report, it cannot be read, an entry is missing, or CTest has not ended with 0 although no test has failed. The output in
the report is cut at 300 kB, so it is never shown: the output on the screen comes from CTest itself.

Last lines, each behind `devflow4qt: `:

```text
12 tests passed, 1 skipped, 2 switched off in build/dev (Debug) with Qt 6.8.3 in /home/user/Qt/6.8.3/gcc_64
2 tests failed, 10 passed in build/dev (Debug) with Qt …; correct them and run them again: devflow4qt test io net
no chosen test has passed in build/dev (Debug) …: 1 skipped; …
```

The offered command after a failure has the failed names in the place of all names and labels of this run, because a failed fixture can be without the label. The names come from the list, where a tab is still a tab. After more than ten failed tests, when a name has a sign that cannot stand in one line, and when CTest would call the names too big, it is the command of this run. A line that does not fit in one line is never offered. When `BUILD_TESTING` has a value that CMake takes for off, each `-D` for it, also `-DBUILD_TESTING:BOOL=OFF`, gives way to one
`-DBUILD_TESTING=ON`.

### 5. Output in a pipe

Only when standard output is no terminal and there is no `--verbose`, `run()` reads the output of the program through a pipe and asks a function for each line whether it is printed. In all other cases the program writes itself, as before. The tool gives its own streams a buffer when Python has none (`python -u`), because a write into a raw stream can take only a part.

- The function sees a text, read as the answers of programs are, but what is printed are the bytes that have come. A line ends only at `\n`; a last one without an end counts too. All lines of one read are written at once.
- `run()` reads until the keeper has ended, and then only what is in the pipe at this moment: a program in a session of its own can hold the pipe open and go on writing. `ask()` below the keeper does the same.
- Then it looks at how the keeper has ended without collecting it, ends what is left of the session when the lines could not be shown, the keeper was killed or a signal has asked to stop, and only then collects it, so that its number cannot belong to another session meanwhile. A signal after this look concerns a program that has succeeded: what that has left behind stays. Python 3.12 on macOS cannot look without collecting; there the keeper is collected first.
- After a request to stop, the pipe of the keeper closes as before, and `run()` reads on, so that CTest cannot hang while writing.
- After a request to stop, an output whose reader has gone leads to nothing, and the other one stays: Ctrl-C in `devflow4qt test | tee log` ends `tee` too, and the last line still comes.
- When writing fails, because the reader has gone or the disk is full, `run()` closes the pipe of the keeper too, reads on without printing, waits for the keeper, and raises only then. Nothing is running any more when it returns.

`progress.py` gets the number and name of each chosen test and of each test that sets a fixture up or cleans it up, because CTest adds those by itself. It leaves out two forms of lines:

| Line | Left out when |
|---|---|
| `    Start  7: NAME` | the test 7 has this name and has not started yet, and fewer tests have ended or are running than the total, once it is known |
| ` 12/100 Test  #7: NAME ....   Passed    0.01 sec` | the test 7 has this name, has started and not ended, 12 is the number after that of the last result and not above the total, and 100 is the total |

The total is that of the first result, `1/100`: the output of a test comes only after its own result, so this line is from CTest. It can be the result of any kind, also of a test that is switched off. The line of a test that has not passed is always printed, and ends this test too. A test that has started and not ended is running. After a stop, `Stopped` carries these names as a text to
the last line; `stop_by_signals()` passes it on.

### 6. Variables of the tests

They are those of the command that builds, with the values that `process.Command` prints without showing one of the caller. Two can be added.

- `QT_QPA_PLATFORM=offscreen` when `DISPLAY`, `WAYLAND_DISPLAY` and `QT_QPA_PLATFORM` are empty or missing after the preset. The command that builds gets it too.
- `UBSAN_OPTIONS=halt_on_error=1:` followed by the value of the preset, or else of the caller. The later option wins (tried by a reviewer). It is added when a target is compiled with a sanitizer that this variable belongs to, after all `-fsanitize=` and `-fno-sanitize=` in their order, as the file API of CMake says: `undefined`, or one of its checks such as `signed-integer-overflow`. These are all but the other known ones (`address`, `leak`, `thread`, `memory` and their like).

A notice after the run names the first test that has passed and switches this off, and how many there are; so fixtures count, and tests that did not run do not. The report does not tell tests of one name apart, so such a name counts only when each of them switches it off. For each of them, its `ENVIRONMENT` and then its `ENVIRONMENT_MODIFICATION` are applied to the value of the run, in their order; `reset:` leads back to the value after `ENVIRONMENT`. The notice comes when `halt_on_error` was on before and
is not afterwards.

### 7. Arguments

argparse gives a list of names only the first group of words, and treats `--` differently in different places (tried by a reviewer with Python 3.12 to 3.14). So for a command with names `cli.py` divides the arguments at the first `--` before argparse sees them: everything behind it is a name. Before it, unknown words without a
dash are names too, in their order. One with a dash there is refused with 2, also `-4`, which argparse would take for a number. A label with a dash is given as `--label=-x`. Offered commands have the options first, and `--` before the names when one of them begins with a dash.

### 8. A dry run

It takes the same way and asks CTest nothing. `after_building()` prints the command of CTest after the other two. What only a real run can find out is said in notices:

- whether there are tests with the given names and labels, or any at all;
- the build type for `-C`, when nothing names one. A `-D` does, then the preset, then the cache of a folder that keeps its settings, also by having none, and only in another folder the build of the tool;
- whether the tests get `UBSAN_OPTIONS`. That is certain only for a new folder of `asan`, and for a folder that was configured with the file API when the run has no `-D`. A new folder of `asan` whose project has no C or C++, or replaces the flags, does not get them in the real run after all: there the variable has no reader and changes nothing.

When CMake is not installed yet and a preset is named, its folder and its variables are unknown, as for `build`. Then the notice with the commands of a real run gets the one of CTest too, and nothing is printed that could be pasted. The texts of `foretell.py` say "the command that builds" instead of "the last command".

## Tests

- Projects with `LANGUAGES NONE` whose tests are `cmake -E` and `sh`. A program that lists its tests after the build is a script that a custom command starts. Google Test itself is not needed. The scenarios about a change and an error in the code need a compiler.
- A table of PICT for the general rules of `tests/rules.py`: options of `test`, state of the folder, kinds of tests, output into a pipe or a terminal. It is made before the review of the code.
- With real Qt, in the group of the CI: a test with a window without a display, and an overflow in `asan`.
- `process.run()` and the stop are code that stops processes: a mutation tester looks at them before the review.

## Risks

- **A new form of the lines of CTest.** Then nothing is left out, and the output is longer, not wrong. A test with the real CTest notices it.
- **Test files with other commands** in a new CMake. Then the build comes first and the status is 1 instead of 2.
- **A failed test that prints the next line of CTest itself**, with its number, the total, and the number and name of a test that is running just then. This line is left out, and the one of CTest is printed instead, with its own time. When the run is stopped in between, the last line does not name this test. The same holds for a file of `TEST_INCLUDE_FILES` that prints such lines. CTest has no stream of its own for its lines, and a test that imitates them so exactly was not made by chance.
- **A program that outlives CTest and writes to its output** gets a closed pipe. Tests are not concerned, because CTest gives them pipes of its own; a program that a file of `TEST_INCLUDE_FILES` leaves behind could be.
- **The order of the two streams.** The output of CTest goes through the tool, its errors do not. In one file with `2>&1`, an error can stand a few lines too early.
- **Other tests in the run than in the list**, because an included file says something else each time. Only a chosen test without a result is noticed.
- **An answer that was asked before the build** counts afterwards as long as no test file has changed since. A build step that changes how tests are found, and no test file, is not noticed. The same holds for one that configures the project again, switches off tests of the first configuring and leaves their list.
- **A list written by hand that names a folder only under a condition.** The tool follows each `subdirs()`, also below an `if()` that does not hold. CMake writes none like that.
- **A dry run after a change of the project.** It takes the last configuring for true, so it can be wrong about `UBSAN_OPTIONS` when the flags of a target have changed since.
