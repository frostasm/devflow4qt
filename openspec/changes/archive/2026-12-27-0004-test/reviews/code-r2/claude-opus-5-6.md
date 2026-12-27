---
reviewer: claude-code:claude-opus-5-6:high
date: '2026-12-27'
commits: 1c48a9400336f056aedff34b21cf787190e7b75f
---

# Second review of the code of `devflow4qt test`, `7881783..HEAD`

**Result: no critical finding, 2 important, 3 minor.** `process.py`, `output.py` and `progress.py` look right to me. Both important findings are in how `ctest.py` treats the files `CTestTestfile.cmake`.

**I ran nothing.** The run allows only commands that read, so there was no `uv sync`, no pytest and no CTest. All findings come from reading the code, the tests, and the CMake 3.28 documentation on this computer (`cmake-language(7)`, policy `CMP0110`). Findings 1 and 2 need a short trial before they are corrected.

## Important

### 1. One unusual test name hides all folders below, and old tests pass with 0

**Where:** `src/devflow4qt/ctest.py:63` (`_WORD`), `:68-72` (`_COMMAND`), `:196` (`_reached()`). This is new, from the correction of I1 (questions 2 and 3).

**Problem:**
- `_commands()` returns `None` for the whole file when one command has a form that it does not know. Then no `subdirs()` of this file is followed, and `old_files()` never sees the lists below.
- The reason given in the docstring and in design section 2 is that CTest runs nothing of a text with an error. But `None` also comes for text that CMake reads without an error:
  - a word with an escape, such as `io\ fast` (`unquoted_element` can be an `escape_sequence`);
  - parentheses inside the arguments, such as `add_test(f(x) "prog")`.
- With `CMP0110` on `OLD`, CMake writes a name without quotes, so it can write both forms itself. That it writes them raw is from my memory of CMake.
- The reader before this correction looked at each line alone and still found `subdirs("child")`.

**Example:** `child` calls `enable_testing()` and `add_test()` only with `CHILD_TESTS`.
```cmake
cmake_minimum_required(VERSION 3.16)
project(demo NONE)
option(CHILD_TESTS "" ON)
add_subdirectory(child)
enable_testing()
add_test(NAME "io\\ fast" COMMAND true)
```
1. The root list has `add_test(io\ fast "…/true")`. CTest reads the name `io fast`.
2. `devflow4qt test` passes.
3. `devflow4qt test -DCHILD_TESTS=OFF` marks `child/CTestTestfile.cmake`, and CMake leaves it alone. The root list cannot be read, so the mark is never looked at.
4. CTest runs the old test of `child`. Expected output: `2 tests passed in build/dev …`, status 0. The requirement "Tests of an earlier run" asks for 2.

**Change:**
- Accept `\\.` in `_WORD`, and balanced parentheses in the arguments.
- When a list still cannot be read, do not go on silently. If CTest nevertheless lists tests, end with 1 and name the file.
- Add a project with `CMP0110` on `OLD` to `tests/test_ctest.py`. `EVERY_FORM` seems to cover only names that CMake quotes.

### 2. A build of its own that a list names is still marked, called old, and offered for removal

**Where:** `src/devflow4qt/ctest.py:223-225` and `:278`. The correction of finding 2 of `claude-opus-5-6` covers only the walk (`_folders_with_tests()`), not the folders that a list names (questions 1 and 3).

**New reason against the verdict of plan-r2:** it says that the first line of CMake shows whose file it is. That line shows only that some CMake wrote it. The mark proves something only when this configuring would write the file anew. A folder with its own `CMakeCache.txt` is configured by another CMake run, so its mark always stays.

**Example:** a project around an `ExternalProject`, without `enable_testing()` at the top.
```cmake
ExternalProject_Add(inner … BINARY_DIR ${CMAKE_BINARY_DIR}/inner)
file(WRITE ${CMAKE_BINARY_DIR}/CTestTestfile.cmake "subdirs(\"inner\")\n")
```
1. `devflow4qt build` builds `inner`, and plain `ctest` runs its tests.
2. `devflow4qt test` marks `inner/CTestTestfile.cmake` without the lock of that build. The outer configuring does not write it.
3. The run ends with 2 and offers `rm build/dev/inner/CTestTestfile.cmake`, although this list is current.
4. After this line is pasted, the next run finds only a `subdirs()` without a list. It ends with 2 and "there is no test", before a build could bring the list back.

So `devflow4qt test` cannot run the tests of this project. If a list written by hand names the build of another project, that file is changed and offered for removal too.

**Change:**
- In `_reached()`, tell a folder other than the build folder that has its own `CMakeCache.txt`. Follow it for `is_decided()`, but neither mark it nor count it as old.
- Leave `.git` out of this rule: the test with `build/repository` shows a real child in such a folder.
- `docs/project-interface.md:103` ("The lists of another build or repository in the folder stay as they are") and D17 are untrue for a named folder until then.

## Minor

### 3. After ten minutes the advice is still only "try it again"

**Where:** `src/devflow4qt/ctest.py:414-416`, `src/devflow4qt/process.py:482` (questions 1 and 4)

- **Problem:** The command is printed now, but nothing says what it is. The last line does not mention it, and it advises another ten minutes of waiting. Finding 3 of `claude-opus-5-6` also asked for the place to look, and the verdicts do not reject that.
- **Example:** An included file hangs. The output is a bare line `…/ctest --show-only=json-v1 …`, then `devflow4qt: ctest gave no answer within 600 seconds; try it again`.
- **Change:** Give `list_tests()` its own text: "CTest has not listed the tests within 600 seconds; the command above shows where it waits, for example in a file of TEST_INCLUDE_FILES".

### 4. The notice about `UBSAN_OPTIONS` counts tests that did not run

**Where:** `src/devflow4qt/testing_variables.py:149-154` (question 1, M1)

- **Problem:** The name is right now, the number is not. Every registration with the name counts, also when only one has run. Design section 6 says that tests that did not run do not count.
- **Example:** Two tests `io` both set `halt_on_error=0`, and only one has the label `quick`. `devflow4qt test -L quick` runs one test, and the notice says `'io' and 1 more`. `tests/test_testing_variables.py` ("both take it away") fixes this number with a single passed entry.
- **Change:** Count at most as many tests of a name as entries of this name have passed.

### 5. Two messages say something slightly wrong

**Where:** `src/devflow4qt/testing.py:427-431`, `src/devflow4qt/ctest.py:456-461` (question 4)

- **Old lists:** "remove the old lists and run the command again: rm …" puts the wrong command behind "the command again". Proposal: "…, and CTest would run them; run the command again after removing the old lists: rm …".
- **Log, when there was none before:** "cannot put LOG back as it was" is untrue. The tool only failed to remove the new one. Proposal: "cannot remove LOG".
- **Log, when there was one:** the advice to move the other file by hand is not needed. The next question puts it back itself, so "allow writing in its folder" is enough.

## Question 1: the findings of the first round

| Finding | State from reading |
|---|---|
| C1, C2 | corrected, except where a list cannot be read (finding 1) |
| I1 | corrected, but it caused finding 1 |
| `claude-opus-5-6` 2 | corrected for the walk only (finding 2) |
| `claude-opus-5-6` 3 / M3 | corrected in part (finding 3) |
| M1 | corrected in part (finding 4) |
| I2 to I8, M2, M4, M5, and the taken-over parts of M6 | corrected |
| `claude-opus-5-6` 1, 4 to 6 and 8 to 12 | corrected |

## Read without a finding

- **`_below_keeper()` and `_collect()`:**
  - The handler raises nothing, so no pipe can get lost between its opening and its registration.
  - A signal before the start closes the pipe, and the keeper ends at once.
  - When a pipe or the start fails, everything opened before it is closed.
  - The session is ended before the keeper is collected, except on macOS with Python 3.12, as the design says.
  - The program gets neither the lock nor the pipe that tells of the keeper's end.
- **`_prepared()`:** it keeps the number, the encoding and the error handler. It does not empty a file, and the old stream does not close the number.
- **The log that is put aside:** I followed no log, the log of a question, the log of a later run, and a tool that was killed twice. The log of the last run survives in each case.
- **The rule for old files:** the time counts only for a file that was not known. A wrong answer goes to the safe side: one run that ends without need.
- **A false 0:** apart from finding 1 and the risks that the design names, I found no way to it.

## Not done

- No test and no example was run, and no signal was timed.
- I read the changed tests as a diff, and only the first 340 lines of `tests/test_ctest.py` as a file.
- One search with `find`, which is not on the list of allowed commands, was refused. Nothing in the repository was changed.

Started 13:55 UTC; the last time check, before writing, was at 13:58 UTC.
