---
reviewer: claude-code:claude-opus-5-6:high
date: '2026-12-27'
commits: 1765d79a8f806620e03fda7be62f8f9b816b4ba6
---

# Review of `openspec/changes/0004-test`

## What I tried and what I only read

**I ran nothing.** This run allowed only git and reading commands, so CMake, CTest and the probe projects could not be started. The evidence is marked like this:

- **recorded**: an output, log or note of your own tries in `test-questions/` (`probe1` to `probe4`) or `next-test.md`.
- **read**: documentation and modules of CMake 4.4.5, CMake files of Qt 6.8.3, or code in `src/devflow4qt/`.
- **not tried**: a conclusion from my own knowledge that needs a try.

I read all the files that you named. Line numbers are those of `specs/test/spec.md`.

## Summary

There is 1 critical finding, 12 important ones and 6 minor ones. No decision contradicts the goal as a whole. Two details do: status 0 when nothing ran (I4), and D02's "exactly one test" (M2).

## Critical

### C1. A test that was just written is refused, and stays refused
- **Where:** "No such test", lines 50-51 and 57-59.
- **Problem:** After an earlier build, the folder still holds the old list of `gtest_discover_tests()`. "Can be seen after configuring" lets the tool trust this old list. It then ends with 2 before the build, so the list is never renewed.
- **Example:** A developer has built once, adds `TEST(Parser, Empty)` and runs `devflow4qt test Parser.Empty`. The status is 2 in every run, until somebody runs `build` or `test` without a name.
- **The other direction:** A test removed from the source is still in the old list. The check passes, the build removes the test, and CTest then ends with 0 and "No tests were found!!!".
- **Evidence:** recorded. `next-test.md` says that this requirement "has to say so", but the text does not. The scenario in line 57 passes with the wrong implementation, because a new folder has no old list.
- **Text instead:**
  > The exit status SHALL be 2, before anything is built, only when configuring alone decides which tests there are. When a test file of the build folder includes a list that the build or CTest makes, as with `gtest_discover_tests()`, the tool SHALL build first, look again, and end with 1. A list of an earlier build SHALL NOT decide.
  >
  > Scenario "Test that was just written": **WHEN** a project with `gtest_discover_tests()` was built, a developer adds the test `Parser.Empty`, and `devflow4qt test Parser.Empty` runs, **THEN** the project is built, and only this test runs.
  >
  > Scenario "Test that was removed": **WHEN** a developer removes a test of such a project and runs `devflow4qt test` with its name, **THEN** no test runs, and the exit status is 1.

  Labels and "Project without tests" need the same rule. The scenario "Unknown label" (line 61) should say that the tests come from `add_test()`.

## Important

### I1. A test with its own `UBSAN_OPTIONS` hides its finding
- **Where:** "Findings of the sanitizers", line 111.
- **Problem:** "A test SHALL fail when its program reports an error" cannot be kept by a variable of the environment:
  - The property `ENVIRONMENT` of a test replaces the variable.
  - With `PASS_REGULAR_EXPRESSION`, "the process exit code is ignored".
  - With `WILL_FAIL`, a status other than 0 passes.
- **Example:** `probe3` has the test `own-options` with `ENVIRONMENT "UBSAN_OPTIONS=print_stacktrace=0"`. With `halt_on_error=1` set outside, it is "Passed", while its log holds "runtime error: signed integer overflow".
- **Evidence:** recorded for `ENVIRONMENT`; read for the other two properties.
- **Text instead:**
  > The tool SHALL start the tests so that undefined behavior ends a program with an error. A test that sets the options of a sanitizer itself, or whose properties `WILL_FAIL` or `PASS_REGULAR_EXPRESSION` change what its exit status means, keeps its own rule; a notice SHALL name these tests.

  `ctest --show-only=json-v1` lists the properties of each test, so the tool can know them. The compiler flag `-fno-sanitize-recover` would be stronger, but the scenario "Options of the caller" would then fail, and only new folders would get it.

### I2. Any `UBSAN_OPTIONS` of the caller can switch the check off
- **Where:** line 112 and the scenario in lines 118-120.
- **Problem:** "The options that the caller has set SHALL win" can mean the whole variable or each option in it. The only scenario passes with both.
- **Example:** A CI sets `UBSAN_OPTIONS=print_stacktrace=1`. An implementation that leaves a set variable alone passes every scenario, and overflows are "Passed" again.
- **Evidence:** read. `process.py` can already print such a value, as `sanitizers.py:49` does for `CFLAGS`. That the later option wins in the sanitizers is not tried.
- **Text instead:**
  > The tool SHALL put its options before those of the caller, so that each option of the caller wins and the others stay.
  >
  > Scenario: **WHEN** the caller has set `UBSAN_OPTIONS=print_stacktrace=1`, and the test with the overflow runs in `asan`, **THEN** the test fails, and the output has a stack trace.

### I3. Only the `asan` of the tool is protected
- **Where:** line 111, "With the build `asan` of the tool".
- **Problem:** A project preset called `asan`, or any other build with `-fsanitize=undefined`, runs with the default. A finding there is "Passed" and invisible, which is the case that D06 wants to prevent.
- **Example:** `CMakePresets.json` has `asan` with `-fsanitize=address,undefined`. `devflow4qt test --preset asan` ends with 0 despite an overflow.
- **Evidence:** the default is recorded in `probe3`. That the tool can see the flags of each target is read in `sanitizers.py`.
- **Text instead:** "In a build with a target that is compiled with the sanitizer for undefined behavior, also in one of a preset, ..."

### I4. Status 0 although nothing was tested
- **Where:** "Result of the tests", line 78, and the scenario "Nothing has run", lines 94-96.
- **Problem:** This contradicts three texts:
  - "Project without tests": not 0, "because somebody who asks for tests would take this for success".
  - adr-0002: 0 means that everything that was asked for is done.
  - The goal: "never reports success for something that it did not do".
- **Example:** `devflow4qt test parser`, where `parser` is `DISABLED`, ends with 0. An agent reports that the test passes.
- **Evidence:** read. Also not tried: CTest does not count disabled tests (`probe1`: "out of 3" with four tests), so with only disabled ones it may say "No tests were found!!!". `--no-tests=error` would then turn this scenario into a failure of CTest.
- **Text instead:**
  > The exit status SHALL be 0 when at least one test passed and none failed. When no test passed, because all were skipped or are switched off, it SHALL be 1, and the last line SHALL say so.

### I5. An error of CTest itself can end with 0
- **Where:** line 78.
- **Problem:** "0 when no test that ran has failed" does not cover the case that CTest fails for another reason. Its manual names "an error occurs" as a separate reason for a status other than 0.
- **Example:** A generated file in `TEST_INCLUDE_FILES` has an error, or the discovery of `DISCOVERY_MODE PRE_TEST` stops with `FATAL_ERROR`. Tests are missing, and none of those that ran has failed.
- **Evidence:** read. What CTest runs after such an error is not tried.
- **Text instead:** add
  > When CTest ends with an error although no test failed, or cannot say which tests there are, the exit status SHALL be 1, and the last line SHALL say that CTest failed.

### I6. Nobody learns which test hangs
- **Where:** "Output of the tests", lines 99-100, and "Stopped tests", lines 142-147.
- **Problem:** Into a pipe, the lines of passed tests are left out. The line "Start 7: slow" comes before the result is known, so the tool has to hold it back or drop it. When a test hangs and an agent stops the tool, the output names no test.
- **Example:** One of 100 tests waits forever and has no `TIMEOUT`. The agent stops the tool after two minutes and sees only the commands.
- **Text instead:**
  > When a run is stopped while tests run, the last line SHALL name the tests that were running.

  Add to the scenario "Stopped during a test": "and the last line names this test, also in a pipe".

### I7. "The lines about tests that passed" is not exact enough
- **Where:** lines 99-100 and the scenario in lines 102-104.
- **Problem:** CTest has no option for this, so the tool must filter text. With `-j`, lines of other tests stand between a failed test's result line and its output (recorded, `out-all.txt`). A failed test can also print lines that look like those of CTest.
- **Example:** A failed test starts a CTest of its own and prints `1/1 Test #1: inner ... Passed`. A filter for `Passed` cuts this out of the only output that explains the failure. All scenarios still pass.
- **Text instead:**
  > The tool SHALL leave out only the lines that CTest itself writes about the start and the result of a test that passed. Everything else, above all the output of a failed test, SHALL stay unchanged.
  >
  > Scenario: **WHEN** a failed test prints the line `1/1 Test #1: inner ....   Passed    0.01 sec`, and `devflow4qt test` runs into a pipe, **THEN** the output has this line.

  A safe rule for the design: drop a line only when its number and name are those of a test in the JSON list, and only once for each test.

### I8. Without a display, the build can fail before any test runs
- **Where:** "Tests with windows", line 123.
- **Problem:** `gtest_discover_tests()` starts the test program during the build (`POST_BUILD`). The text sets `QT_QPA_PLATFORM` only for the tests.
- **Example:** A test program creates `QApplication` before `InitGoogleTest()`. On a CI without a display, Qt aborts, the discovery ends with "Error running test executable", and `devflow4qt test` ends with 1 while building. The user sees the misleading advice about `xcb-cursor0` that D07 wants to avoid.
- **Evidence:** read in `GoogleTest.cmake:732` and `GoogleTestAddTests.cmake`; the abort is recorded in `probe2`. The combination is not tried.
- **Text instead:**
  > ..., the tool SHALL build, ask for the tests and run them with `QT_QPA_PLATFORM=offscreen`, because a build can start test programs too.

  `devflow4qt build` has the same problem. Decide whether it gets the variable too, otherwise both commands build differently.

### I9. Test programs that a normal build does not make
- **Where:** "Test", line 9, and "Different failures", lines 86-88.
- **Problem:** Some projects mark their tests with `EXCLUDE_FROM_ALL` and build them with a target such as `check`, which then starts CTest itself. The tool builds only the default target, so every such test is "Not Run". The advice "correct it and run again" does not help.
- **Example:** `add_executable(tst_a EXCLUDE_FROM_ALL ...)`, `add_test(NAME a COMMAND tst_a)` and `add_custom_target(check COMMAND ctest DEPENDS tst_a)`. The output has 14 or more lines "Looked in the following places" for each test (recorded, `not-built.txt`) and never the reason.
- **Text instead:** add
  > When the program of a test is not there after the build, the last line SHALL say that the build does not make it, and name the program. The tool builds no other target.

### I10. Whether tests get the variables of a preset is open
- **Where:** "Test", lines 9-11; also lines 112 and 123.
- **Problem:** `build` hands the `environment` of a preset to the build step. For the tests the text says nothing. Plain CMake passes it on: `inheritConfigureEnvironment` of a test preset is `true` by default (read).
- **Example:** A preset sets `QT_QPA_PLATFORM=xcb` or `LD_LIBRARY_PATH`. The build gets it, the tests do not, and nobody sees why they fail.
- **Text instead:**
  > The tests SHALL get the variables of the caller and those that the preset sets, as the build does. What the preset sets counts as set by the caller for `QT_QPA_PLATFORM`, `DISPLAY` and the options of the sanitizers.

### I11. "What is missing" is often a guess
- **Where:** "Project without tests", line 67, and the scenario in lines 73-75.
- **Problem:** The tool cannot know which variable switches tests off, nor whether `-DBUILD_TESTING=ON` helps. The scenario promises a command "which runs the tests". `cli` asks for the condition when a command helps only sometimes.
- **Example 1:** Both of your trial projects use an option of their own. KeePassXC has `WITH_TESTS`, and `BUILD_TESTING` does nothing there.
- **Example 2:** `enable_testing()` stands only in `tests/CMakeLists.txt`. CTest expects it in the top folder (read) and finds nothing. The message then tells the user to add a call that is already there.
- **Text instead:**
  > It SHALL name `enable_testing()` in the `CMakeLists.txt` of the project folder and a test, and say that an option of the project can switch its tests off. When `BUILD_TESTING` is off in the build folder, it SHALL offer the command with `-DBUILD_TESTING=ON` for the case that the project uses this variable. When only a folder below has tests, it SHALL name this folder.

### I12. No scenario shows that the folder stays locked during the tests
- **Where:** "Test", lines 10-11.
- **Problem:** The existing `build()` gives the lock back when it returns (`build.py:210-252`). The simplest implementation calls it and then starts CTest without a lock. All scenarios pass, and a second run can replace programs while they are tested.
- **Text instead:** add
  > Scenario "Build during the tests": **WHEN** a test of `devflow4qt test` is still running, and `devflow4qt build` starts for the same folder, **THEN** the second run ends at once with 1, and the tests go on undisturbed.

### I13. The command for the failed tests has no limit
- **Where:** line 79 and the scenario in lines 90-92.
- **Problem:** The last line has to repeat the name of every failed test. The goal names "output is too long" as a failure of the tool.
- **Example:** A broken helper lets 800 tests of Google Test fail. The last line has about 40,000 characters. The pasted command then makes one expression for `-R`; the CTest program holds the message "Expression too big" (read), but the limit is not tried.
- **Text instead:**
  > When more than 20 tests failed, the last line SHALL offer the command of this run instead, and say that CTest lists the failed tests above.

## Minor

- **M1. Asking CTest empties its log (lines 25-27 and 100).** `--show-only` writes `LastTest.log` anew (recorded in `next-test.md`). A question after the tests would destroy the log that has to stay "complete", and no scenario notices. Add: "**AND** `Testing/Temporary/LastTest.log` has the output of every test that ran". Also try whether `--rerun-failed` still works after a run that was refused for a wrong name.
- **M2. "Only" and "exactly one" are not quite true (lines 30, 43, 92 and D02).** Setup and cleanup tests of a fixture run too, and two folders can have a test of the same name (read in `add_test`). Write in line 92: "only the tests that have failed, and those of their fixtures, run". Write in D02: "A name is an exact name, not an expression". Say whether tests of fixtures count in the last line.
- **M3. Display (line 123).** `DISPLAY=""` should count as not set. A test that starts `xvfb-run` itself would get `offscreen` too and no longer test with `xcb`. Write: "is set to a value", and let a notice say that the variable was set and how to choose another one.
- **M4. `--verbose` and secrets (lines 99 and 106-108).** The CTest program has the text "Environment variables:" (read). As far as I know, `ctest -V` prints a test's `ENVIRONMENT` with its values. A project that writes `$ENV{TOKEN}` into it would show a token, against the intent of "Secret in the environment" in `cli`. Try it, and say in the help that `--verbose` shows these values.
- **M5. An older CMake of the project.** `uv.lock` can name one. `ctest --test-dir` needs 3.20, `--output-junit` 3.21 and `--no-tests` 3.26 (read). Add: "With a CMake below 3.20 the tool SHALL run no test, end with 2 and name the version", or start CTest in the build folder.
- **M6. "Stopped tests" mostly repeats `cli` (lines 142-147).** The scenario is also wrong for a server in a session of its own, which `cli` excludes; `QProcess::startDetached()` makes one (not tried). Write "a server in the same session".

## Answers to your questions

1. **Contradictions:** I4 (adr-0002, the goal and the text itself), I11 and M6 (`cli`), and M2 (D02). The change of `docs/project-interface.md` fits the text. It should also say that the tool reads `BUILD_TESTING` and the properties of the tests.
2. **What cannot work as written:**
   - **Tests before the build:** `add_test()`, also in subfolders, is known after configuring (recorded). `gtest_discover_tests()` and other files of `TEST_INCLUDE_FILES` are not (C1). With `PRE_TEST`, asking CTest starts the old test program, so the question needs the same variables as the tests. `qt_add_test()` is no command of the installed Qt 6.8.3: I found only a mention in a comment, so nothing is needed for it.
   - **Exactly one test:** `-R '^(a|b)$'` with each special sign escaped works for names with spaces and signs (recorded) and can be pasted. Its limits are I13 and M2.
   - **Leaving out passed tests:** possible only by filtering (I6, I7).
   - **Variables:** they reach the tests. `ENVIRONMENT` of a test defines only the variables that it names, so a test with other variables there still gets those of the tool. One that names the same variable wins (I1).
3. **Open cases:** I8, I9 and I10. `-j`, `RUN_SERIAL`, `RESOURCE_LOCK` and fixtures are the work of CTest and need no text. The same holds for tests that need the installation: they fail as with plain CTest.
4. **Scenarios that a wrong implementation passes:** C1, I2, I7, I12 and M1. I found none that needs administrator rights.
5. **Wrong success or hidden output:** C1 (removed test), I1 to I7, and I9.
6. **What can be simpler:**
   - Reduce "Stopped tests" to the new part of I6, because `config.yaml` says that a command names only what is special about it.
   - Drop the promise "which runs the tests" (I11).
   - Replace the special case "Nothing has run" by the one rule of I4.

## Not done

No try with CTest, CMake or Qt. Before the approval I would try these five, in this order:

1. I8 with a real `QApplication` and Google Test.
2. I5 with an error in an included test file.
3. I4 with only disabled tests and `--no-tests=error`.
4. I2 with two options in `UBSAN_OPTIONS`.
5. M1 with `--rerun-failed` after `--show-only`.
