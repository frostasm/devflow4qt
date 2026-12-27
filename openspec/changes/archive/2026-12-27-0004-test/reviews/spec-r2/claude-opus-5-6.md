---
reviewer: claude-code:claude-opus-5-6:high
date: '2026-12-27'
commits: fbf6e949610193ee086363adf773a227eafa6c3d
---

# Second review of the requirements of `devflow4qt test`

**Result:** no critical finding, 5 important ones and 6 minor ones. The first round's main corrections hold: build before deciding, exact names, the lock during the tests, and "at least one has passed". Three findings of the first round are listed as taken over but are only partly in the text (1, 3 and 9).

## What I tried and what I only read

**I ran no CMake, CTest or Qt**, because only git and reading commands were allowed. The evidence is marked like this:

- **recorded**: output of your own tries in `test-questions/`. This includes `probe6`, which is there but not in `next-test.md`.
- **read**: the help, modules and program texts of CMake 4.4.5, or `src/devflow4qt/`.
- **not tried**: my own knowledge, which needs a try.

Line numbers are those of `specs/test/spec.md`.

## Important

### 1. Tests of one configuration are left out without a word
- **Where:** "Test", lines 9-11, and "Result of the tests", lines 93-95.
- **Problem:** `add_test(... CONFIGURATIONS Release)` is written as `if(CTEST_CONFIGURATION_TYPE MATCHES ...)`. Without `-C`, CTest does not know such a test, even in a Release folder. The first round asked for this (GPT 16, "the same actual build configuration"). `verdicts.yaml` does not reject it, but the text says nothing.
- **Example (recorded, `probe6`):** the cache says `CMAKE_BUILD_TYPE=Release`. One report has `always`, `only-release` and `pattern`; the other has only `always` and `pattern`. The commands were not saved, so `-C` as the difference is my conclusion. `devflow4qt test --preset release` would end with 0 and never mention `only-release`. Given by name, the test would be "no such test".
- **Text instead**, in "Test":
  > CTest SHALL get the build type of the folder as its configuration, both when it is asked for the tests and when it runs them.
  >
  > Scenario: **WHEN** a test is registered with `CONFIGURATIONS Release`, and `devflow4qt test --preset release` runs, **THEN** this test runs.

### 2. Tests that are switched off can still run from an old file
- **Where:** "No such test", lines 59-60, and "Tests that are switched off", lines 88-90.
- **Problem:** CMake writes `CTestTestfile.cmake` only when testing is enabled. As far as I know, it does not remove the file of an earlier run (**not tried**). The old file has only `add_test()`, so your check of the files would call it certain.
- **Example:** a project uses `include(CTest)`. It is built and tested, then `devflow4qt test -DBUILD_TESTING=OFF` runs. The old list is still there, and so are the old programs. They run, pass, and the status is 0. The present scenario does not say that the folder had tests before, so a wrong implementation passes it.
- **Try first:** configure `include(CTest)` plus one test with `ON`, then with `OFF`, and look for the file.
- **Text instead:**
  > Only tests that the configuring of this run has registered SHALL count. A list or a test file that an earlier run has left SHALL NOT decide, and its tests SHALL NOT run.
  >
  > Scenario "Tests that are switched off": **WHEN** a project adds its tests only with `BUILD_TESTING`, `devflow4qt test` has passed, and `devflow4qt test -DBUILD_TESTING=OFF` runs, **THEN** no test runs, the exit status is 2, and the command of the last line runs the tests.

### 3. Asking CTest for the tests has no environment
- **Where:** "Test", lines 9-11, and "Tests with windows", lines 168-169.
- **Problem:** with `gtest_discover_tests(... DISCOVERY_MODE PRE_TEST)` and the new `discover_tests()`, CTest itself starts the test program to get the list (**read**, `GoogleTest.cmake:737-747`, `discover_tests.rst`). Both reviewers asked for the same variables there (Opus I8, GPT 12). The text names only the build and the tests.
- **Example:** a preset sets `LD_LIBRARY_PATH`, or there is no display and the program makes a `QApplication` first. The tool asks with `--show-only` and only the caller's variables. The program aborts, and the run ends with "CTest failed", although the tests would pass.
- **Also:** `process.ask()` is for "a short program that changes nothing" and stops after 60 seconds. Neither fits such a question.
- **Text instead**, in "Test":
  > Whenever the tool starts CTest, also only to ask for the tests, it SHALL give it the same variables.
  >
  > Scenario: **WHEN** a file in `TEST_INCLUDE_FILES` registers a test only when a variable of the preset is set, and `devflow4qt test --preset` runs with it, **THEN** this test runs.

### 4. A passing fixture turns "nothing was tested" into success
- **Where:** "Result of the tests", line 93, and "Nothing has passed", lines 105-107.
- **Problem:** the correction asks for "at least one test has passed". A setup test that CTest adds for a fixture is a test too, and it is counted.
- **Example:** `io` needs the fixture of `start-server` and ends with its `SKIP_RETURN_CODE`. `devflow4qt test io` counts 1 passed and 1 skipped, so the status is 0, although the only chosen test was not done. This is what D04 wants to prevent. That CTest adds the setup is **recorded** (`probe4`); the combination with a skip is **not tried**.
- **Text instead:**
  > The exit status SHALL be 0 only when at least one chosen test has passed, none has failed and CTest reports no error; otherwise 1. A test that runs only as the fixture of another one is not a chosen one.
  >
  > Scenario: **WHEN** `io` is skipped, its fixture `start-server` passes, and `devflow4qt test io` runs, **THEN** the exit status is 1.

### 5. The tool has to name options that it cannot know
- **Where:** "Project without tests", lines 81-82.
- **Problem:** the correction says that the last line SHALL name "options of the project that can switch tests off". The first round had asked only to *say that* such an option can exist. An agent that implements this alone will search the cache for names with `TEST` and guess, which goal 2 forbids.
- **Example:** `PROJECT_BUILD_TESTS=ON` is in the cache of your trial project. It would be named although it is on, or belongs to a dependency.
- **Text instead:**
  > The last line SHALL name `enable_testing()` in the `CMakeLists.txt` of the project folder, and say that an option of the project can switch its tests off, without naming one. When `BUILD_TESTING` is off in the build folder, it SHALL have the command that switches it on.

## Minor

### 6. `UBSAN_OPTIONS`: caller against preset, and a false notice
- **Where:** lines 147-149.
- **Problem 1:** "each option that the caller or the preset sets SHALL win, and the others stay" has no answer when both set the variable. In the build, the preset replaces the caller's whole value (**read**, `process.py:61-72`), and line 10 promises "the variables that the build gets".
- **Problem 2:** the notice comes for every test that sets the variable, even when no finding can be missed. `ENVIRONMENT "UBSAN_OPTIONS=halt_on_error=1:print_stacktrace=1"` is safe. So is `ENVIRONMENT_MODIFICATION "UBSAN_OPTIONS=path_list_append:..."`, which keeps the tool's option. A suite with 500 such tests would name 500 tests in every run.
- **Text instead:**
  > The options in the value of `UBSAN_OPTIONS` that the build gets, from the preset or else from the caller, SHALL win over that of the tool, and all of them stay. When a test replaces or removes this variable with `ENVIRONMENT` or `ENVIRONMENT_MODIFICATION`, and no `halt_on_error=1` is left, one notice SHALL name the first such test, their number and the variable.

### 7. "The build does not make it" with many programs, or with the wrong one
- **Where:** "Failed tests again", lines 114-116.
- **Problem:**
  - The limit of ten covers names of tests, not of programs. With 200 test programs marked `EXCLUDE_FROM_ALL`, the last line has to name 200 paths.
  - With `gtest_discover_tests()`, the missing "program" is the placeholder `tst_NOT_BUILT`, which does not exist anywhere.
  - For `COMMAND shellcheck` on a computer without it, the sentence is true but leads to the wrong cure.
- **Text instead:**
  > When programs of tests are not there after the build, the last line SHALL name the first one and the number of the others, and say that the build makes only the default target. For the placeholder of `gtest_discover_tests()` it SHALL name the target.

### 8. The status 2 is promised for more than the files can show
- **Where:** "No such test", lines 58-60.
- **Problem:** CMake also writes `set_directory_properties(PROPERTIES LABELS ...)` for labels of a folder (**read** in the program). With your three commands only, such a project counts as uncertain, is built, and ends with 1. That is safe, but against the text, because configuring alone does decide there.
- **Text instead:** "... only when **the tool can see that** configuring alone decides which tests there are. **When it is not certain**, the tool SHALL build first and then end with 1." Add `set_directory_properties()` to the known commands in the design.

### 9. A display that the preset names
- **Where:** "Tests with windows", lines 168-169.
- **Problem:** the text does not say where `DISPLAY` is looked for. An implementation that reads only the caller's variables passes every scenario.
- **Example:** a preset sets `DISPLAY=:99` for a virtual display in CI. The tests silently get `offscreen`.
- **Text instead:** "When neither `DISPLAY` nor `WAYLAND_DISPLAY` has a value **for the build, also not from the preset**, ..."
- **Open from round one:** Opus M3 also asked for a notice, because a test that starts `xvfb-run` itself gets `offscreen` too. Only the printed command shows it now. Record that part as rejected or add the notice.

### 10. The offered command and `--label`
- **Where:** "Failed tests again", line 114.
- **Problem:** `cli` keeps "the options of the run that still fit". After `devflow4qt test --label quick`, a failed cleanup test without this label would give `devflow4qt test stop-server --label quick`, which fits no test and ends with 2.
- **Text instead:** "... the command that builds the project and runs the failed tests again **by their names, without `--label`**, ..."

### 11. Scenarios that a wrong implementation passes

| Scenario | What passes | Addition |
|---|---|---|
| Undefined behavior, 151-153 | the tool replaces the caller's `UBSAN_OPTIONS`, so "the others stay" is broken | "and with `print_stacktrace=1` the output has a stack trace" (asked for in Opus I2; the output is recorded in `probe3`) |
| Option of a test, 163-165 | only `ENVIRONMENT` is read | the same with `ENVIRONMENT_MODIFICATION` and `UBSAN_OPTIONS=unset:` |
| Computer without a display, 171-173 | the variable is set only for the tests | "a build step prints `QT_QPA_PLATFORM`, and it is `offscreen`" |
| Platform of the caller, 175-177 | values of a preset or a test are ignored | one test with `ENVIRONMENT "QT_QPA_PLATFORM=minimal"` |
| One failure among many, 134-136 | the output comes from the JUnit file, which is cut at about 300 KB | "prints 200 000 lines" |
| Stopped during a test, 190-192 | all tests that were ever started are named | "and no test that had ended" |
| Name with a dash, line 39 | there is no scenario | a failed test `-x`, and the command of the last line runs it |

## Answers to your questions

1. **Corrections:** new problems are 4, 5 and 6. Left open although claimed closed are 1, the question to CTest in 3, and the notice in 9.
2. **"No such test":** yes, the files are enough, and the rule is safe in the direction of "build first".
   - `include()`, `if()` and `discover_tests()` are none of the three commands, so each leads to a build.
   - The tool has to follow `subdirs()` into every folder.
   - The one unsafe case is an old top file (2). Finding 8 is only about the status.
3. **One run of CTest:** yes, with three sources together.
   - **JUnit file:** gives the counts. A skipped test and one that could not start are both `notrun`, so the message decides: `SKIP_RETURN_CODE=...` and `SKIP_REGULAR_EXPRESSION_MATCHED` mean skipped (**recorded**).
   - **Standard output:** gives the complete text of failures, because the JUnit output is cut. With `-j`, a line of CTest can be told from a copy in a test by its running number, its total and its name.
   - **Status:** 8 stands for failed tests and for an error of CTest alike (**recorded**). Status 8 without a failed test in the JUnit file means that CTest failed.
   - **Stopped run:** I expect no JUnit file then (**not tried**). The names have to come from the "Start" lines, also in a terminal, so the tool has to read the output there too.
4. **Order of the variables:** it works. CTest applies the inherited variables, then `ENVIRONMENT`, then `ENVIRONMENT_MODIFICATION`, so the test wins. For the preset it works once 6 and 9 say which value counts.
5. **Scenarios:** see 11, and the new ones in 1 to 4. None needs administrator rights.
6. **Simpler:** the text of 5 removes a promise. The shorter notice of 6 keeps the output small. I found nothing else that can go without a loss.

**Decisions:** none contradicts the goal. D04 needs the correction of 4, and D06 that of 6.

## Not done

Nothing was tried with CTest. Before the approval I would try, in this order:

1. `BUILD_TESTING` from on to off in one folder (2).
2. A skipped test with a passing fixture (4).
3. `PRE_TEST` with a variable of a preset (3).
4. The JUnit file after `SIGTERM` (question 3).

I started at 08:51 UTC and stayed well within the time limit. I changed no file and nothing in git.
