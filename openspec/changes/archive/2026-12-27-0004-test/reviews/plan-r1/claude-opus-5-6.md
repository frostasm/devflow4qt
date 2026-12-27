---
reviewer: claude-code:claude-opus-5-6:high
date: '2026-12-27'
commits: b21b98c0b7789093f079ca95b05fa7a28f9c6705
---

# Review of the design and the plan of `devflow4qt test`

Started 09:07 UTC, last clock check 09:13 UTC.

**Result:** nothing critical, 9 important findings, 9 minor. The structure holds: one flow behind the lock, the report as the source of the result, and a build first when the list is uncertain. The important findings are four gaps in behaviour, four interfaces that lack something, and one problem with task order.

**What I tried:** nothing with CMake, CTest or Python, because only read commands were allowed. "Seen" means read in the code or in saved output of the probes. "From memory" means knowledge of CTest or argparse that I could not check here.

## Important

### 1. Section 2: an empty list is not noticed before the build
- **Problem:** The list is asked before the build "only when names or labels are given". The only other way to see "no tests" is an old or missing `CTestTestfile.cmake`. CMake also writes this file when testing is on and no test is registered.
- **Example:** `enable_testing()` followed by `if(BUILD_TESTING) add_subdirectory(tests) endif()`, run with `devflow4qt test -DBUILD_TESTING=OFF`. The file is new and certain, and no name is given, so the tool builds and ends with 1. The scenarios "No test" and "Tests that are switched off" demand 2 and no build. Seen: `probe1/b-none/CTestTestfile.cmake` holds only comments.
- **Instead:** "Before the build it is asked whenever the list is certain, also without names. A certain list has no `include()`, so asking starts nothing of the project."

### 2. Section 2: a missing file in a subfolder makes most real projects uncertain
- **Problem:** "A file that cannot be read" leads to a build first. CMake writes no `CTestTestfile.cmake` for folders added before `enable_testing()`, but still names them in `subdirs()`.
- **Example:** Seen in your trial project PROJECT. The root file has `subdirs("src/PROJECT")` and `subdirs("qml/PROJECT")`, and neither folder has the file. KeePassXC has the same order (`add_subdirectory(src)`, then `enable_testing()`). A misspelled name there costs a full build and ends with 1 instead of 2.
- **Instead:** "A folder of `subdirs()` without this file has no tests, as for CTest. Only a file that is there and cannot be read makes the list uncertain." That CTest skips such a folder is from memory. Add a test with this order.

### 3. Section 5: the names of running tests are lost after a stop
- **Problem:** `stop_by_signals()` raises a new `Stopped(stopped_by)` in its `finally` (`process.py:145-147`). It replaces the exception that carries the text. `cli.main()` then prints only the signal (`cli.py:226`).
- **Example:** Scenario "Stopped during a test": the last line is `stopped by SIGTERM`, without `net`. Task E has this scenario but may only change `testing.py`. Task A gives `Stopped` a text, but no task names `stop_by_signals()` or `cli.main()`.
- **Instead:** Give task A `cli.py` (the last line), and add this to the interfaces:

```python
class Stopped(BaseException):
    def __init__(self, signal: Signals, text: str = "") -> None

# stop_by_signals()
    text = ""
    try:
        yield
    except Stopped as stopped:
        text = stopped.text
        raise
    finally:
        ...  # as now
        if stopped_by is not None:
            raise Stopped(stopped_by, text)
```

### 4. Section 5: `run()` can end while CTest is still running
- **Problem:** Until now the tool wrote nothing while a program ran. Now `write()` is called inside the reading loop, and it raises `Stopped(SIGPIPE)` when the reader is gone, or `ToolError` when the disk is full (`output.py:236-249`). The exception leaves the `with` block, so `keeper.wait()` is never reached.
- **Example:** `devflow4qt test | head -1`. The tool ends while the keeper still has up to 30 seconds to stop CTest and its tests. The docstring of `run()` promises that nothing is running any more.
- **Instead:** "When the function or the writing raises, `run()` closes the pipe of the keeper, reads on without handing lines over, waits for the keeper, and raises only then." Tests: a reader that leaves during a test, and `/dev/full`.

### 5. Section 5: the filter needs a total that nobody knows
- **Problem:** A result line is left out only when "100 is the total". `Progress` gets "the tests that CTest will run", but `chosen()` returns only the tests that fit names and labels. CTest adds fixtures by itself.
- **Example:** `devflow4qt test io` with the fixture `start-server`. CTest counts to 2 (your notes: "out of 2"), the tool expects 1, so no passed line is left out.
- **Instead:** `Progress(tests)` gets number and name of all listed tests. "The first result line has to be `1/TOTAL`; its total counts for the run. The output of a test comes only after its own result line, so the first one is from CTest." This avoids computing the fixtures.

### 6. Section 4: the report interface lacks the name of a missing program
- **Problem:** The last line has to name the program that was not built. In the JSON list `command` is `null` for it (your notes), and `read_report()` returns only the reason.
- **Example:** Seen in `probe5/F/b/j.xml`: the reason is `Unable to find executable`. The program stands only in `<system-out>`: `Unable to find executable: nowhere-prog`.
- **Instead:** `read_report(file) -> list[Entry]` with `name, outcome, reason, program`, where `program` comes from that line of `system-out`.

### 7. Sections 1 and 8: the dry run does not fit into `make()`
- **The path without CMake has no place for steps.** `_foretell_preset()` returns before any method of `steps`. Its notice says "a real run then starts: configure && build", without CTest and without the notice about names.
- **Two texts become wrong for `test`.** "whether the last command ends with -- --quiet" (`foretell.py:71`) is false, because the last command is now CTest. "would configure … and then build it" (`foretell.py:41`) leaves out the tests. `foretell.py` is in no task.
- **The build type and the sanitizer flags are unknown.** `ready.model` is `None`, so nothing says what stands after `-C`, or whether `UBSAN_OPTIONS` is printed. `tests/rules.py:204` compares these lines exactly.
- **Instead:**
  - Add `Steps.foretell(folder: str) -> Command | None`, which `_foretell_preset()` calls too.
  - Say "the command that builds" when a command follows it.
  - "In a dry run the model is that of the last configuring, when the folder has one. Otherwise the build type comes from `-D`, the preset or the build of the tool, and a notice says that only a real run can find out the rest."
  - Give `foretell.py` to task C.

### 8. Section 2 and the plan: the question to CTest does not fit `ask()`
- **Problem:** `ask()` has a fixed limit of 60 seconds. The design wants ten minutes. The change belongs into `process.py`, which task A owns while task B works at the same time. It is missing in the interfaces.
- **Also open:**
  - Section 2 does not say that the question gets `-C` and `-j`, which the requirement "CTest of the build" demands. Without `-C`, tests for `Release` are not listed.
  - `LastTest.log` has to come back after a stop or a timeout too, and has to go when there was none.
- **Instead:** `ask(command, *, limit: float | None = None, lock: int | None = None)` in task A, where `None` means `QUESTION_LIMIT`. The lock matters because `PRE_TEST` programs go on when the tool is killed. In section 2: "with the same `--test-dir`, `-C` and `-j` as the run; the log is put back in a `finally`."

### 9. Plan: task D cannot end with passing tests, and E and F share a file
- **Problem:** As soon as `test` is in `COMMANDS`, `test_help.py` checks its help and pastes its examples into a project without tests, expecting 0 (`test_help.py:154-168`). `devflow4qt test` ends with 2 there. The help and `test_help.py` belong to task F.
- **Problem:** E and F both change `after_building()` in `testing.py` at the same time.
- **Instead:** D writes the help and gives the pasted examples a project with a test. F starts after E, or puts its code into a module of its own, such as `test_variables.py`, with one call in `testing.py`.

## Minor

| No. | Section | Problem and example | Instead |
|---|---|---|---|
| 10 | 1 | `after_building(ready, last)` gets `built build/dev (Debug) with Qt …`. `test` needs only the part after `built` and would have to cut the text. | `Ready.described: str`, and `_success()` returns `f"built {described}"` |
| 11 | 2 | Equal times mean "no tests". On a file system with times of 1 or 2 seconds, two runs in quick succession are refused with 2 although there are tests. | Compare `(st_ino, st_mtime_ns)`. CMake replaces the file by renaming, so the inode changes (from memory). Test it with `os.utime()`. |
| 12 | 2 | Only the time of the root file is compared. When `enable_testing()` moves behind `add_subdirectory(a)`, the old file in `a` still counts, and CTest runs its tests. | Compare every file that `subdirs()` reaches, and name an old one in a notice |
| 13 | 5 | "Nothing is left in the pipe" may never come true when a left program keeps printing. This needs a program started by a test file itself, because tests get pipes of their own. | "After the keeper has ended, at most the size of the pipe is read" |
| 14 | 5 | `Lines` works on text, and the encoding is open. Decoded as UTF-8 and written to a Latin-1 output, bytes change; universal newlines change `\r`. `write()` also makes about seven system calls for each of 200 000 lines. | "Read bytes, split only at `\n`, decode and encode with the encoding of standard output, write once for each block that was read" |
| 15 | 4 | Names are compared between JSON and XML. An XML parser turns a tab in an attribute into a space, so the name `tab<TAB>x` from `probe8` would count as missing: "CTest has failed". Not tried. | Compare names with tab and newline as a space |
| 16 | 6 | "Sets, unsets or resets it so" misses `UBSAN_OPTIONS=string_append::halt_on_error=0`. It can also warn about `reset:`, which brings back the value of the tool. | "The operations are applied in order to the value that the tool gives; the notice comes when `halt_on_error=1` does not count at the end" |
| 17 | 7 | "Everything behind the first `--`" does not say where it is looked for. In `test a -j 2 -- -x`, argparse returns the rest as unknown, and whether `--` is still in it can depend on the version (from memory). | "For a command with names, `cli.py` splits the arguments at the first `--` before argparse sees them." Test: `a -j 2 b -- --verbose` |
| 18 | 5 | Only standard output goes through the tool. With `2>&1`, lines of CTest on standard error can overtake the output of a failed test. | Name it under "Risks" |

## The questions

1. **Scenarios.** I went through all 36.
   - These have a gap: "No test" and "Tests that are switched off" (1), "Misspelled name", "Unknown label" and "Name without this label" in projects like PROJECT (2), "Stopped during a test" (3), "Program that the build does not make" (6).
   - "Dry run with a name" works except in the cases of finding 7.
   - "Two failures" works only when the offered command drops `--label`. Section 7 says the opposite in general, so add: "after a failure, only the failed names and no label".
   - I found a way for the others.
2. **The pipe.** Findings 4, 13, 14 and 18. The stop itself fits: the handler closes the pipe of the keeper, `limit_writing()` frees a blocked write after a second, and the loop reads on.
3. **Filter and result.** Finding 5.
   - `-j` is no problem: the saved output shows whole lines.
   - Tests of one name are counted correctly.
   - I know of no way for a project to switch on `--repeat` without a test preset or an option. Such lines have no `12/100` (from memory) and would stay.
   - A test that is added during the run is not in the list, so its lines stay.
4. **Certain and old lists.** Findings 1, 2, 11 and 12. Lines within `if()` are indented (seen in `probe6`), so "begins with" has to ignore spaces. `--fresh` changes nothing. Other generators with one configuration write the same file (from memory).
5. **`make()`.** `build` stays the same when its steps do nothing. A user sees: configure command, notices of `build`, refusal or build command, notice about `UBSAN_OPTIONS`, command of CTest. The dry run is finding 7.
6. **Arguments.** Finding 17. Offered commands with names behind `--` work.
7. **Plan.** Findings 3, 5 to 9. In task G, `rules.py` also has to allow that a dry run ends with 0 where the real run ends with 2 for an unknown name (`rules.py:178` and `191`).
8. **Too complicated.**
   - The condition "only with names" (1) and the total from the list (5) can go.
   - The limit of 20 000 bytes is not needed for a correct result: CTest then writes no entries, and section 4 already ends with 1. It only gives a better message.

## Not done

- No finding was reproduced with a program. Try 2, 11, 15 and 17 first, because they rest partly on memory.
- Two searches for CTest documentation and the source of argparse outside the repository were refused.
- I read only the beginning of the design of `0003-build`, and not the earlier review reports themselves.
