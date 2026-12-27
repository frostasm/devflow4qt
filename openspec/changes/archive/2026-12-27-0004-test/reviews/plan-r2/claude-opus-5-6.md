---
reviewer: claude-code:claude-opus-5-6:high
date: '2026-12-27'
commits: 5e59426393fa9361c04c78615fcc9103b7c8f083
---

# Second review of the design and the plan of `devflow4qt test`

Started 09:27 UTC, last clock check 09:33 UTC, commit 5e59426.

**Result:** nothing critical, 6 important findings, 6 minor. Most corrections are right. One rejection rests on a reason that the code contradicts (finding 1), and the detection of old test files has a hole (finding 2). The dry run foretells wrong values for a folder that plain CMake has made (finding 3).

**What I tried:** nothing with CMake, CTest or Python, because only read commands were allowed. "Seen" means read in the code, the tests or the saved probes. "From memory" means knowledge of CTest that I could not run here.

## Important

### 1. Section 2: the question to CTest runs without the lock, and the reason for that is wrong
- **Problem:** The verdict on gpt-6.2-sol 3 says that a program started by a test file "could keep it for ever". With `run()` only the keeper gets the lock, never the program. Seen: `process.py:168-169` and `test_the_lock_is_kept_by_the_keeper_only` (`tests/test_process.py:617`).
- **The design's other reason** is that such a question "only reads". It writes `LastTest.log`, and a `PRE_TEST` program can write its list of tests.
- **Example:** A project uses `gtest_discover_tests(... DISCOVERY_MODE PRE_TEST)`, and the discovery hangs.
  - The tool is killed with SIGKILL during the question. The lock is free at once, and nothing stops CTest or the test program.
  - A second `devflow4qt test` builds beside them. This breaks "One build at a time", which `test` promises "until the tests have ended".
- **Second part of that finding, answered nowhere:** `ask()` waits for the end of both pipes (`process.py:258`). A helper that left the session and still holds standard error makes the tool wait. The limit is now ten minutes, and then the message says that CTest "gave no answer".
- **Instead:** "The question runs below the keeper too, which holds the lock. After the end of the keeper, only what is in the pipes at this moment is read."

```python
def ask(command, *, limit: float = QUESTION_LIMIT, lock: int | None = None) -> CompletedProcess[str]
def list_tests(asking: Command, folder: Path, output: Output, lock: int | None) -> list[Test]
```

Give `ask()` to task A. Otherwise A and B both change how `process.py` reads pipes.

### 2. Section 2: an old test file goes unnoticed when the earlier root file did not name it
- **Problem:** `before_configuring()` notes the files of `test_files(folder)`: those that the *old* root file reaches, and none when the root has no file. After configuring, the *new* root file can reach others. They were never noted, so they count as new.
- **Example**, which follows the tool's own advice:
  1. Only `lib/CMakeLists.txt` calls `enable_testing()`. The build folder has `lib/CTestTestfile.cmake` and none of its own. The tool ends with 2 and names `enable_testing()` in the project folder.
  2. The developer moves the line to the end of the main `CMakeLists.txt` and adds the test `io`.
  3. The new root file names `lib`, whose old file stays. Nothing was noted before, so the old tests run and can end with 0.
- The same happens when `add_subdirectory(lib)` was off for one run and comes back with its testing off.
- **Instead:** "Before configuring, the tool notes every `CTestTestfile.cmake` below the build folder, and those that the old files name outside of it."

```python
def files_before(folder: Path) -> TestFiles   # every CTestTestfile.cmake below the folder, reached or not
def test_files(folder: Path) -> TestFiles     # what CTest reads now
```

### 3. Section 8: the dry run foretells a wrong build type and wrong sanitizers
- **Build type:** The plan takes it from "`-D`, preset, folder, tool, in this order". The tool sets its build type only when the folder does not keep its settings (`cmake_commands.py:252`).
  - **Example:** plain CMake has made `build/release` without a build type. The dry run prints `-C Release`, the real run prints no `-C`. `check_dry_run()` compares these lines exactly, and `build.tsv` already has this state (row 4: `release`, `plain`).
- **Model:** `read_model()` raises `ToolError` for a folder without a reply of the file API (`cmake.py:253`). A folder that only plain CMake has configured normally has none. Taken literally, the dry run ends with 1.
- **Sanitizers:** "Otherwise the last configuring or the build of the tool tells it" is wrong in two cases:
  - `build/asan` made by plain CMake without sanitizers: the dry run foretells `UBSAN_OPTIONS`, the real run does not set it.
  - `test --dry-run -DWITH_UBSAN=ON` in a configured folder: the last configuring knows nothing of the new flags.
- **Instead:**
  - "The build type is that of `-D`, else of the preset, else of the last configuring or the cache. The build of the tool counts only for a folder that does not keep its settings."
  - "`UBSAN_OPTIONS` is certain only for a new folder of `asan`, or when there is a model and the run has no `-D`. Otherwise a notice says that it is open."
  - `Ready` gets `keeps_settings: bool`. Its `model` is also None when there is no reply.

### 4. Section 2: `CTestCustom.cmake` makes a "certain" list uncertain
- **Problem:** From memory, plain `ctest` also reads `CTestCustom.cmake` in the build folder and `CTestCustom.ctest` below it. `CTEST_CUSTOM_PRE_TEST` starts commands, and `CTEST_CUSTOM_TESTS_IGNORE` removes tests. The names `CTestCustom` and `CTEST_CUSTOM_PRE_TEST` are in the program `ctest` 4.4.5 (seen). Whether `--show-only` runs the commands has to be tried.
- **Example:** A project writes `CTestCustom.cmake` with a pre-test command that starts a program of the build. All test files look certain, so the question comes before the first build. The program is not there, CTest fails, and the run ends with 1 without ever building.
- **Instead:** "The list is certain only when there is also no `CTestCustom.cmake` or `CTestCustom.ctest` in the build folder." Use `is_decided(folder: Path, files: TestFiles) -> bool`, and add a test to task 2.1.

### 5. Section 8 and the plan: task C cannot follow both the design and the constraint
- **Problem:** The design changes "the last command" to "the command that builds" in `foretell.py`. The plan says that the tests of `build` stay "except for a name of an import".
- **Example:** The old text stands in `tests/rules.py:44`, `tests/test_build_dry_run.py:57` and `tests/test_build_qt_table.py:253`. After the change, `_OPEN_ENDS` in `rules.py` no longer matches. Rows of `build` whose real run adds `-- --quiet` then fail. `rules.py` belongs to task G, which comes last.
- **Instead:** Either `build` keeps its text and `Steps` has the word for `test`, or C also owns these three lines and the constraint names the exception. I would take the first, because it keeps "nothing of `build` changes".

```python
class Steps:
    building_is: str = "the last command"   # `test`: "the command that builds"
```

### 6. Sections 1 and 3: the two refusals of "Limits of CTest" have no complete place
- **Too many names:** Section 3 says "refused with 2", but no row of the table in section 1 does it. The requirement demands it before configuring. An agent who reads `expression()` in task B sees no limit and no error there.
- **Old CMake:** `before_configuring()` is not called when the folder is unknown, and `foretell(building)` gets no version.
  - **Example:** `uv.lock` fixes `cmake==3.20.5`, CMake is not installed, and `devflow4qt test --preset mine --dry-run` runs. The version is known, but the run ends with 0. The capability `cli` demands 2 when a dry run can see it.
- **Instead:** "`test()` checks the length of both expressions before it calls `make()`."

```python
def expression(words: Sequence[str]) -> str   # ToolError with status 2 above 20 000 bytes
def foretell(self, building: Command, cmake: Program) -> Sequence[Command]   # refuses an old CMake too
```

## Minor

| No. | Section | Problem and example | Instead |
|---|---|---|---|
| 7 | 2 | "The line that removes this file" fits one file. Two sibling folders that switch testing off need two runs that end with 2. An old file without any test also stops the run: `enable_testing()` moves below `add_subdirectory(src)`, and the old file in `src` has only comments. | "The line removes all old files that register a test. An old file without tests, also in the folders it names, does not count." |
| 8 | 4 | "Counted for the fixture first" does not say when a fixture ran. `a/io` is chosen and passes. `b/io` is a fixture that nobody needed. Counted by the list, no chosen test has passed. | "For each name, chosen tests that passed = passed entries − (entries − chosen tests), at least 0." No fixtures have to be worked out. |
| 9 | 4 | `Entry.name` has a space for a tab, so the offered command would name a test that does not exist. | "Offered commands take the name from the list, not from the report." |
| 10 | 2 | That CMake writes each file anew carries two refusals with 2. `probe9/try.py` tried inode and time only with 4.4.5 and Unix Makefiles, but D16 allows 3.21 and later, and the tool uses Ninja. If one version kept equal files, every second run would end with 2. | Add to task 2.1: configure twice with Ninja, with 4.4.5 and with 3.21. |
| 11 | 6 | Only the word `undefined` counts. A preset with `-fsanitize=signed-integer-overflow` has the same check, and its finding stays a message in a test that passes. | Count the single checks of this sanitizer too, or name the limit under "Risks". |
| 12 | Risks | "Only the time in it can differ" is not all. After such a line, a stop leaves the running test out of the last line. | Add this half sentence. |

## Question 1: critical and important findings of the first review

| Finding | Correction |
|---|---|
| Opus 1 to 6, 9 | Right and complete |
| Opus 7 | Both ways of the dry run are there; the values are wrong in finding 3, a version is missing in finding 6 |
| Opus 8 | Limit, `-C`, `-j` and the log are right; the lock is finding 1 |
| GPT 1 | Inode and time are right; the set of files is finding 2 |
| GPT 2, rejected in part | Good reason: a build first is only slower. The full form of `if()` is right. Finding 4 is new |
| GPT 3, rejected in part | **Reason not good**, finding 1. Not printing the question is fine |
| GPT 4, 5, 10, 12 | Right |
| GPT 6, rejected | Good reason: the real line of CTest is still printed. See also minor 12 |
| GPT 7, rejected in part | Good reason; the rule needs the formula of minor 8 |
| GPT 8, rejected in part | Good reason |
| GPT 9, rejected in part | Good reason; the place of the check is finding 6 |
| GPT 11 | Order and both ways are right; the build type is finding 3 |
| GPT 13 | Right, except that the rule for `test -4` is missing (see question 3) |
| GPT 14 | Right, except for findings 1 and 5 |
| GPT 15 | Mostly in the list for G; `-C` is missing (see question 3) |

## Question 2: what is new

- **Certain list after the build:** apart from finding 4, I found no fault. When CMake configures again during the build, the files get new inodes, so the question is asked again.
- **Old file in a folder below:** findings 2 and 7.
- **`run()` when writing fails:** no fault found. `write()` leads the streams to nothing before it raises, and the keeper ends the session after its pipe closes.
- **Total of the first result:** no fault found. In the saved output of `probe1`, the output of each test comes after its own result line. The first result can also be a test that did not pass (`1/8 Test #3: off ... ***Not Run (Disabled)`), so the parser has to read the total from that form too.
- **Dry run:** findings 3 and 6.

## Question 3: interfaces that lack something

Besides `ask`, `list_tests`, `test_files`, `is_decided`, `Ready`, `expression`, `foretell` and `Steps` above:

- **`Lines` (A):** say how bytes become text: UTF-8 with `replace`, as `ask()` does. Otherwise names from the list and from the output can differ.
- **`list_tests` (B):** say what happens when the output is no JSON. From memory, an included file with `execute_process()` can print before the `{`. It should be a `ToolError`, not a traceback.
- **`Ready.described` (C):** say what it is in a dry run, such as empty.
- **`Stopped` with a text (E):** `run()` raises it without one. Write down that `testing.py` catches it and raises `Stopped(stopped.signal, text)`.
- **Arguments (D):** `test -4` is in the list of tests, but no result is named. Suggestion: "A word with a dash before `--` is refused with 2, also when argparse takes it for a number."
- **Dry run (D and F):** `make()` calls `after_building()` in a dry run too, so D has to print the command of CTest there. Only the notices can wait for F.
- **G:** `_OPEN_ENDS` only allows more at the end of a line. An open `-C` or `UBSAN_OPTIONS` stands in the middle or in front.

## Question 4: scenarios

I went through all 39, and each has exactly one task.

- **Without a complete way:** "Too many names", because no step does the check (finding 6).
- **With a way as written, but a gap close by:**
  - "Folder that has switched its tests off": findings 2 and 7.
  - "Older CMake of a project": only its dry run, finding 6.
  - "Dry run with a name": in a folder of plain CMake, finding 3.
  - "Preset with sanitizers": only with single checks, minor 11.
- **The other 34** have a way through the design.

## Not done

- No finding was reproduced with a program. Try finding 4 first, because it rests partly on memory, then finding 2 with the three steps above.
- Some read commands on the saved probes were refused. I read most of those files another way, but not the long output of `probe6`.
- I did not read the two earlier reviews of the requirements, or the plan and the brief of `0003-build`.
