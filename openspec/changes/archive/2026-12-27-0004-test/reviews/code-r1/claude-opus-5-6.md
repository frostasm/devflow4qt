---
reviewer: claude-code:claude-opus-5-6:high
date: '2026-12-27'
commits: 78817837d5b20b23928177949833fc82a0277bbc
---

# Review of the code of `devflow4qt test`, range `54bc13b..HEAD`

**Result: no critical finding, 2 important, 10 minor.** The most serious one is that `devflow4qt test` can end with 0 after running an old program, while its help says that this cannot happen.

I ran nothing. This session allows only commands that read, so there was no `uv sync`, no pytest and no CTest. Every example below follows from reading the code and the tests, and none was reproduced. What I know of CTest and CMake comes from the design and the notes of the trials.

## Important

### 1. An old program can pass, and the help says it cannot (questions 1 and 3)

**Where:** `src/devflow4qt/testing.py:49-50`

**Problem:** The help says "It configures and builds the project first, in every run, so no test checks an old program". Only the default target is built. A test program outside of it is not built again, and an older copy in the build folder runs without a word.

**Example:**
```cmake
enable_testing()
add_executable(check EXCLUDE_FROM_ALL check.c answer.c)
add_test(NAME answer COMMAND check)
```
1. `cmake --build build/dev --target check` builds the program once.
2. The developer breaks `answer.c`.
3. `devflow4qt test` builds the default target, and CTest runs the old `check`. The last line is `1 test passed in build/dev …`, with status 0.

- `docs/project-interface.md:20` says that such a test "has to see to this itself", so the document and the help contradict each other.
- The first review of the requirements (`spec-r1/gpt-6.3-astra.md`, finding 11) asked for this sentence in the help. `verdicts.yaml` does not list it as rejected, yet the help claims the opposite.
- The only test with `EXCLUDE_FROM_ALL` (`tests/test_test_result.py:329`) covers a program that is missing, not one that is old.

**Which is wrong:** the help.

**Change:** At least correct the help, for example: "It configures the project and builds its default target first. A test whose program is not part of this target, or that needs an installation, runs what is there." `README.md` should say the same. A notice for such tests would fit "an honest answer" better. That needs a trial first, because the model that the tool reads today does not say which targets are left out.

### 2. `test` writes into other build folders below its own, without their lock (questions 2 and 4)

**Where:** `src/devflow4qt/ctest.py:187`, in `mark_test_files()`

**Problem:** `folder.walk()` finds every `CTestTestfile.cmake` below the build folder, and each one that CMake has written gets the mark. This includes files of builds that are not part of this one:

- **Another build folder of the project.** A preset with `"binaryDir": "${sourceDir}/build"` around `build/dev` is supported. The scenario "Folder around other builds" (`openspec/specs/build/spec.md:343`) says that the run "leaves `build/dev` as it was", and `tests/test_build_qt_existing.py:498` checks this for `build` only.
- **Builds of `ExternalProject`, and sources that were loaded into `_deps/`.** Such a file can even be tracked in a git checkout there.

**Examples:**
- `devflow4qt test` and then `devflow4qt test --preset all` (folder `build/`): `build/dev/CTestTestfile.cmake` has a new last line.
- One run works in `build/dev` and is between the end of CMake and `before_building()`. A second run with `--preset all` marks its file at this moment; its own lock is on `build/`, so nothing stops it. The first run takes its list for an old one and ends with 2 and "there is no test in build/dev". The window is short.
- One such file is read-only. The whole run ends with 2 and "cannot mark …", although the file has nothing to do with this build.

**Which is wrong:** the code and design section 2 ("All files are marked").

**Change:** While walking, do not go into a folder below the start that has its own `CMakeCache.txt` or `.git`. What the files of this build name is still reached through `_reached()`. Add the test of the scenario above for `test`.

## Minor

### 3. A question that takes too long shows no command (questions 3 and 4)

**Where:** `src/devflow4qt/ctest.py:320-321`, `src/devflow4qt/process.py:459`

- **Problem:** Design section 2 says that when the question fails, "its command and its error output are shown". After the time limit, `ask()` raises before `output.failure()` is reached.
- **Example:** An included file waits for ever. For ten minutes nothing is printed, then comes `devflow4qt: ctest gave no answer within 600 seconds; try it again`. The user has never seen that this command was started, and trying again takes another ten minutes. `tests/test_ctest.py:700` fixes only this text.
- **Which is wrong:** the code.
- **Change:** Catch the `ToolError` in `list_tests()`, print the command, and name `TEST_INCLUDE_FILES` as the place to look.

### 4. The offered command can break the last line (question 3)

**Where:** `src/devflow4qt/testing.py:381`

- **Problem:** `_no_test()` adds `suggest(again)` without the check that `testing_result._offered()` has for signs that do not fit in one line.
- **Example:** `devflow4qt test $'a\nb' -DBUILD_TESTING=OFF` ends with two physical lines, and the last one is only `b'`. The rule "the last line begins with `devflow4qt:`" is broken, and pasting that line fails.
- **Change:** Move `_offered()` to `suggest.py` and use it in both places. `_old_tests()` has the same gap for a folder with a newline in its name.

### 5. The help is wrong or silent in two places (question 3)

**Where:** `src/devflow4qt/testing.py:84-87` and `:128`

- **Exit status:** "what is wrong before the build ends with 2" is not true when configuring fails. That ends with 1, as `tests/test_test.py:501` shows. Proposal: "It is 1 when configuring, the build or a test has failed, …; a wrong name, label or setting that is found before the build ends with 2."
- **Labels with a dash:** `devflow4qt test -L -x` ends with "expected one argument" from argparse and points to the help. The help explains the dash only for names. Proposal: add "one that begins with a dash as `--label=-x`".

### 6. "There is no test" when all tests belong to another build type (question 3)

**Where:** `src/devflow4qt/testing.py:367`

- **Problem:** CTest does not list a test that is registered with `CONFIGURATIONS Release` in a Debug build.
- **Example:** All tests of a project are registered in this way. `devflow4qt test` says that the `CMakeLists.txt` "has to call `enable_testing()`", which it does. For a single name, "no test has the name 'speed'" has the same gap.
- **Change:** Add the build type to both texts: "there is no test for the build type Debug in build/dev". The requirement "Project without tests" needs the same words.

### 7. A dry run is certain about `UBSAN_OPTIONS` when it cannot be (question 4)

**Where:** `src/devflow4qt/testing_variables.py:84`, design section 8

- **Problem:** Without a `-D`, the model of the last configuring counts as certain. The project or its preset can have changed since then.
- **Example:** `devflow4qt test` has run. The developer adds `add_compile_options(-fsanitize=undefined)` and the matching link option. `devflow4qt test --dry-run` prints CTest without `UBSAN_OPTIONS` and gives no notice; the real run sets it.
- **Which is wrong:** the design, and the code follows it.
- **Change:** Word it as what was true at the last configuring, or give the notice whenever `CMakeLists.txt` or a file in `Model.files` is newer than the reply.

### 8. A dry run without CMake guesses the platform (question 4)

**Where:** `src/devflow4qt/build.py:412`, `src/devflow4qt/testing_variables.py:67`

- **Problem:** When the preset cannot be read yet, `variables(None)` decides from the caller alone.
- **Example:** There is no display, the preset sets `DISPLAY=:99`, and CMake is not installed. The foretold commands have `QT_QPA_PLATFORM=offscreen`, and the real ones do not. The notice calls only the preset and its folder unknown.
- **Change:** Say in the notice of `tell_unknown_preset()` that the variables of the preset are not known either.

### 9. A test that can fail by chance (question 5)

**Where:** `tests/test_test_output.py:204`

- **Problem:** `assert len(marked(mark)) == 2` comes directly after the file `ready` appears. `server.sh` makes this file and then calls `exec sleep "$1"`. During the `exec`, a process has no arguments to see for a moment, so only one is found. `tests/test_process.py:449-450` names this very effect and waits for it.
- **Change:** `wait_until(lambda: len(marked(mark)) == 2)`.

### 10. Tests that depend on the variables of the developer (question 5)

**Where:** `tests/conftest.py:22`

- **Problem:** `_OF_THE_TEST` removes the variables of CMake, Qt and compilers, but not `CTEST_*` and `UBSAN_OPTIONS`.
- **Examples:**
  - With `UBSAN_OPTIONS=print_stacktrace=1` in the shell, the real line begins with `env UBSAN_OPTIONS=halt_on_error=1:"$UBSAN_OPTIONS" `. `tests/test_test_dry_run.py:169` expects a space after the `1` and fails.
  - With `CTEST_PARALLEL_LEVEL=4`, `test_everything` and `test_a_terminal_shows_what_ctest_prints` expect the order `start`, `io`, `net`. `net` needs no fixture and can come before `io`.
- **Change:** Add `CTEST_.*` and `UBSAN_OPTIONS` to the expression. The separate `delenv` calls for `UBSAN_OPTIONS` can then go where the `home` fixture is used.

### 11. The last line can have thousands of names (questions 3 and 6)

**Where:** `src/devflow4qt/testing.py:112-113` and `:441-455`

- **Problem:** The comment of `_MOST_LISTED` says "How many names or labels a message lists". `_unknown_names()` uses it only for the search for similar names, and lists every unknown name.
- **Example:** 2000 names of another project give one last line with all 2000. `tests/test_test_choice.py:476` even requires it. `docs/goal.md` calls output that is too long a failure.
- **Change:** List the first ten and "1990 more", as `_some()` does. The requirement "name what does not fit" then needs the same limit.

### 12. A test that says less than its neighbor (questions 5 and 6)

**Where:** `tests/test_test.py:513`

- **Problem:** `test_a_test_without_a_result` checks only that the status is 1. Any other failure after the run passes it too.
- **Change:** Remove it. `test_chosen_tests_without_a_result` (`tests/test_test_result.py:538`) has the same project and checks the whole last line.

## Read without a finding

- **Result:** I followed names, labels, fixtures, tests that are switched off or skipped, tests of one name, a report that is missing, cut off or old, and a status of CTest without a failed test. Apart from finding 1, I found no way to a false 0.
- **`process.py`:**
  - The keeper holds the write ends, so `_looks()` neither spins nor ends too early.
  - After an error, the session is ended before the keeper is collected.
  - The tested program gets neither the lock nor the pipes of the keeper.
  - `run()` and `_ask_below_keeper()` call `end_session()` after collecting a keeper that was killed. Its number could be used again only when nothing of the session is left, and only within an instant, so I do not count it.
- **`ctest.py`:** the log is put back after an answer, an error, the time limit and a stop.
- **Offered commands:** `--`, `--label=-x`, signs of the shell, and `rm` from another folder are handled and tested, except for finding 4.

## Not done

- No test and no example was run, so findings 1, 2, 9 and 10 deserve a short trial before they are corrected.
- I looked at `tests/data/test.pict`, but did not check the rows of `test.tsv` against it.
- I read only the changes, not the whole file, in `foretell.py`, `build_choice.py`, `tests/test_real_qt.py`, `test_help.py`, `test_suggest.py`, `test_output.py` and the four documents. I did not open the small changes in the older `tests/test_build*.py` and `test_cli.py`.
