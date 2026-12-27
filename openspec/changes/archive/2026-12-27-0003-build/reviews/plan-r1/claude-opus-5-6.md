---
reviewer: claude-code:claude-opus-5-6:high
date: '2026-12-26'
commits: 2fcb13883d4b66e33be8dd101d08a67bb9f1aff7..ab331de438baf89989263010aafa575df0a743d0
---

# Review of the plan and the corrected design of `devflow4qt build`

**Not ready to implement yet. I found 14 important and 8 minor points, none critical.** The design needs a few sentences in decisions 2, 4, 6 and 7. The plan needs a different start order and corrected tests.

**I ran nothing.** This session allows only git and file reading, so CMake, uv, Python and pytest were not started. Each finding names its basis:

- **log**: an existing probe log or a cache or log file that a probe left behind.
- **doc**: the help of CMake 4.4.5.
- **text**: follows from the wording of the design or the plan.
- **inferred**: needs a short try first.

"Design" is `openspec/changes/0003-build/design.md`, and "design 0001" is that of `0001-add-cli`.

## Important: the design

### 1. A failure before the search for Qt is reported as "the project did not accept the named Qt"

**Where:** design, decision 6, lines 134–140. **Basis:** text and log.

When a Qt is expected and the proof has "none", a new folder ends with 1. This comes before the question why. After a failure the proof is the cache, and the cache has no Qt entry at all when CMake stopped earlier. The leftover caches show this: `probe/work8/marker-fails/b` (unknown command) and `probe/work5/compiler-1/b` (no compiler).

**Example:**
- `build --qt-path ~/Qt/6.8.3/gcc_64` with a typing error above `find_package()` says that the project did not accept 6.8.3.
- Without a compiler the same command ends with 1 instead of 3, and does not name the package.
- A preset that names a Qt has the same fault.

**Write in decision 6:**
> After a failure only an entry in the cache is a proof: another Qt 6, or `Qt6_DIR` or `QT_DIR` with `NOTFOUND`. When neither `Qt6_DIR` nor `QT_DIR` is there, CMake stopped before it looked for Qt, and 8 decides.

**Test for Task 13:** `--qt-path` with an unknown command before `find_package()` gives 1 and does not mention "accept". `--qt-path` without a compiler gives 3.

### 2. A named Qt that was refused comes back in every later run

**Where:** design, decisions 4 and 5 (record as a direct name). **Basis:** text and git.

The earlier design said "handed over in every further run, **until it was refused**". The correction lost these words.

**Example** (scenario "Named Qt that is not needed"):
1. The project looks for Qt 6.9 only if it is there. `build --qt-path 6.8.3` ends with 1.
2. The user drops the option. `devflow4qt build` takes 6.8.3 from the record, expects it, and ends with 1 again, every time.
3. If no Qt fits, no other `--qt-path` helps. Only removing the folder does, and its `-D` values are lost. This contradicts D25.

**Write in decision 2, after "it removes this file again":**
> It also removes the named Qt from the record. So a name counts in later runs only as long as configuring failed for another reason.

**Test for Task 12:** after "Named Qt that is not needed", `devflow4qt build` without the option builds without Qt 6.

### 3. A folder of plain CMake whose Qt is gone is built with another Qt and status 0

**Where:** design, decisions 2 and 5; plan, `qts_of_cache` and `Qt.version`. **Basis:** text and doc (`find_package.rst:346-350`: CMake ignores an invalid `_DIR` and searches again).

A Qt is defined by its `Qt6Config.cmake` and a version file. When both are gone, the cache names "no Qt", so nothing is expected.

**Example:**
1. `build/dev` was made only with plain CMake and 6.8.3, so there is no record.
2. 6.8.3 is removed from the computer, and CMake finds 6.10.1.
3. `devflow4qt build` accepts 6.10.1. The requirement "Qt that CMake changes" demands 1.

The scenario "Qt that is gone" does not notice this when the tool itself built the folder first.

**Write in decision 2:**
> When `Qt6_DIR` or `QT_DIR` of the cache names a folder without a `Qt6Config.cmake`, the folder still has this Qt. Its version is unknown, and no other Qt is the same.

**In the plan:** `qts_of_cache` returns such a Qt with the version `""`. **Test for Task 14:** `test_a_qt_that_is_gone_without_a_record`.

### 4. A run that is stopped after configuring skips the comparison and does not put the cache back

**Where:** design, decision 6 ("kept in memory"); design 0001, decision 7 (`run()` raises `Stopped` after the end of the keeper). **Basis:** text; the length of the time window is inferred.

**Example:**
1. `build/dev` has 6.8.3. On a branch that needs 6.9, CMake writes 6.10.1 into the cache.
2. Ctrl-C arrives before step 8. `Stopped` leaves the flow, and the copy in memory is gone.
3. Back on `main`, every run ends with 2, because the cache names another Qt than the record. D34 was made to prevent exactly this.

A new folder has the same gap. `TargetDirectories.txt` stays, so a Qt that should have been refused counts as that of the folder.

**Write in decision 6:**
> A run that is stopped while CMake configures still does step 8 before it ends: it puts the cache back, or removes `TargetDirectories.txt`. Only SIGKILL in this moment prevents it.

**Test for Task 14:** `run` is replaced by one that configures and then raises `Stopped`. The cache is the same as before, byte for byte.

### 5. A folder with an accepted record but no cache: the design contradicts the plan

**Where:** design, decisions 2, 4 and 7; plan, `test_no_cache_but_a_record`. **Basis:** text.

The plan expects the settings of the tool and the old Qt. By the design the folder "has a Qt", so it is not new and gets plain `cmake -B build/dev`: no build type, no Ninja and no Qt handed over. CMake can then take the Qt of the system, and step 8 refuses it. There is no earlier cache to put back, so the new one stays, and from then on every run ends with 2. The first review asked for this rule, and `verdicts.yaml` counts it as taken over, but it is not in the design.

**Write in decision 2:**
> A folder with an accepted record and no cache keeps its Qt, which is handed over and expected. It gets the settings of a new folder. When the comparison fails, the cache that this run has made is removed.

### 6. An existing folder refuses a run that switches an optional Qt off

**Where:** design, decision 6, "or none", with decision 5, "always expects this one". **Basis:** text.

**Example:** A project has `option(WITH_GUI)` around `find_package(Qt6)`, and `build/dev` was built with it. `devflow4qt build -DWITH_GUI=OFF` configures well, reads no `Qt6Config.cmake`, ends with 1, and throws `-DWITH_GUI=OFF` away. Every repetition does the same, while plain CMake builds. The requirement speaks only of *another* Qt, and D17 says that a project without Qt 6 is built.

**Write in decision 6:**
> For a folder that has a Qt, "none" after a success counts as a change only when this run names a Qt, or when `Qt6_DIR` of the cache is no longer that of the folder. Otherwise the project is built, the last line says "without Qt 6", and the record keeps its Qt.

### 7. A preset with `Qt6_DIR` and `find_package(QT NAMES …)` ends with 1 first and with 0 the second time

**Where:** design, decision 4 ("when the preset names one **and `-U` is used**"). **Basis:** log and text.

`probe2.log`, part A: with `Qt6_DIR` alone, `QT_VERSION` is 6.4.2 and `Qt6Core` is 6.8.3. In a new folder without a cache nothing is handed over, so the first run is refused for mixed Qts. The second run has a cache, gets `-U` and `Qt6_ROOT`/`QT_ROOT`, and builds.

**Write in decision 4:**
> A direct name is handed over in every configuring of a new folder, no matter whether `--qt-path`, `-D`, the preset or the record has it.

**Test for Task 12:** a preset with `Qt6_DIR`, a project with `QT NAMES`, another Qt in `CMAKE_PREFIX_PATH`: 0 in the first run.

### 8. `CMAKE_PREFIX_PATH` from `-D` becomes a direct name in the second run

**Where:** design, decisions 2 and 5; plan, `Record.named: str`. **Basis:** text.

The record keeps "the Qt that `-D` has named", and the record is direct. The field holds one Qt, but a prefix path can name several.

**Example:**
1. `build -DCMAKE_PREFIX_PATH="A;B"` with A = 6.8.3 and B = 6.10.1. The project needs 6.9 and has a typing error, so it fails.
2. The error is corrected, and `devflow4qt build` runs. Now A is expected, CMake takes B, and the status is 1. Without the typing error the first run would have built.

**Write in decision 2:**
> The record keeps only a direct name. A `CMAKE_PREFIX_PATH` stays in the cache. As long as the folder is new, its folders count from there with the weight of the last row in 5.

### 9. After a failed run of plain CMake the build type can get lost

**Where:** design, decision 7 ("the cache already has a value for it"). **Basis:** log and text.

A failed plain run leaves `CMAKE_BUILD_TYPE:STRING=` with an empty value (`probe/work2/log-none/b/CMakeCache.txt:25`). `if name in cache` then drops `Debug`. The cache can also name Unix Makefiles, and `-G Ninja` would then fail.

**Example:** `cmake -B build/dev` fails because there is no Qt, which is a usual beginning. Then `devflow4qt build --qt-path …` gives a build without a build type.

No test would notice: with `LANGUAGES NONE` the empty entry does not appear (`work8/marker-fails`).

**Write in decision 7:**
> … or the cache has a value for it that is not empty. When the cache names a generator, `-G` and `-DCMAKE_MAKE_PROGRAM` are both left out.

**Test for Task 13**, with `LANGUAGES CXX`: a failed `cmake -G "Unix Makefiles" -B build/dev`, then the tool. The result is a Debug build made with Makefiles.

## Important: the plan

### 10. Tasks 1, 2, 3 and 5 cannot run at the same time

**Where:** plan, line 185. **Basis:** text.

- Task 1 tests `Stopped`, which Task 3 makes.
- Task 3 needs `Output` from Task 1.
- Tasks 2 and 5 raise `ToolError` from Task 1.

**Write:**
> Task 1 is first and also makes `Stopped`, in `output.py`. Then 2, 3 and 5 can run at the same time.

### 11. `monkeypatch.setattr(process, "GRACE", 1.0)` changes nothing

**Where:** plan, Tasks 3 and 16. **Basis:** the language rules of Python.

`run()` takes `grace: float = GRACE`. Python evaluates a default once, when the function is defined, so the test waits the full 30 s. The parameter is also missing from the interface.

**Write in the interface:**
```python
def run(command: Command, output: Output, *, lock: int | None = None, grace: float | None = None) -> int: ...
# None means GRACE, read when run() is called
```

### 12. "Qt of the system by name" cannot work with `LANGUAGES NONE`

**Where:** plan, Global Constraints and Task 12. **Basis:** doc (`find_package.rst:436-444`).

CMake searches `lib/<arch>` and `lib64` only when a compiled language is enabled. A stand-in in `usr/lib/x86_64-linux-gnu/cmake/Qt6` is therefore not found, although the code is right. An implementer could "correct" the code for it.

**Write:**
> Tests with a Qt in `lib/<arch>` or `lib64` use `LANGUAGES CXX`.

### 13. Neither of the two CI groups can run the tests with two Qts

**Where:** plan, Task 18; design, Tests. **Basis:** text.

`DEVFLOW4QT_TEST_QT` holds two versions, but each group has one: Ubuntu's, or 6.8.3. "Project for Qt 5 and 6", "Again after a failure" and "Qt of the system" need both. With `DEVFLOW4QT_NEEDS_QT=1` they fail.

**Write:**
> One group with the packages of Ubuntu and 6.8.3 from aqtinstall, `DEVFLOW4QT_TEST_QT=/usr:<folder of 6.8.3>`.

This is also simpler than two groups. Correct the last point under Tests in the design in the same way.

### 14. The combinations of PICT and the full check are in no task

**Where:** plan, line 24 and all tasks; design, Tests, first point; `openspec/README.md`, steps 5, 6 and 8. **Basis:** text.

- The design wants folder × who names a Qt × which Qt × preset × what CMake takes, chosen by PICT. No task does it. Findings 2, 3 and 5 to 8 are such combinations.
- The check of a task has neither `check_scenarios.py` nor the coverage limit of 95 %.
- `main()` of the keeper runs only in a process with `-I -S`, where coverage does not measure it without extra work.

**Write after Task 14:**
> Task 14b: `tests/test_build_qt_table.py`. PICT chooses the combinations of the design, the model and its result are committed, and the expected results are written by hand from decisions 2, 5 and 6.

**Write in Task 18:**
> `check_scenarios.py --change 0001-add-cli` and `--change 0003-build` name no missing test, and `scripts/check.py` passes.

Keep `main()` of the keeper small and put its logic into functions that a test can call. A test must never call `end_session()` with the session of pytest.

## Minor

| # | Where | Problem and example | Text |
|---|---|---|---|
| 15 | Design, decision 7; Task 17, first test | A dry run cannot know the generator of a preset in a new folder, so it cannot know whether `-- --quiet` follows. The test demands the same lines and invites a guess | "For a new folder of a preset the dry run leaves `-- --quiet` out and says that only a real run can find out the build program. The test leaves this part out." |
| 16 | Plan, Task 1 and Interfaces | `COMMANDS` holds functions with two parameters, but `build()` has three. Nobody is told to call `find_project`, or to name a project that is not the current folder "before it does anything else" | "`COMMANDS: Mapping[str, Callable[[Namespace, Path, Output], str]]`. `main()` finds the project and first prints `devflow4qt: notice: project: …` when it is not the current folder." |
| 17 | Design 0001, decision 1; Review Focus 4 | In `devflow4qt build \| head -1` the tool itself writes only to standard error, so its writing does not fail. A quiet build can go on to its end | Use `devflow4qt build 2>&1 \| head -1` as the example and in the test |
| 18 | Design, decision 7 | The earlier text said that the folder of Ninja stands "before the value of the caller". This is lost. A caller with `CMAKE_PROGRAM_PATH=/opt/tools` would lose these programs in `find_program()` | "`CMAKE_PROGRAM_PATH=NINJA_FOLDER:"$CMAKE_PROGRAM_PATH"`" |
| 19 | Design, decision 1 | "The environment that configuring will have" is not known yet: it depends on whether the folder is new, and the folder is the answer. With `build/$penv{CMAKE_GENERATOR}` the second run could ask for another folder | "The questions always have `CMAKE_GENERATOR=Ninja` when the caller has none, and never a Qt that is handed over." |
| 20 | Design 0001, decision 8; plan, `ask()` | Nothing says what happens after the minute, so `TimeoutExpired` would be a traceback. No task prints the command and the error output of a failed question | "After a minute the question is stopped, and the status is 1 with the name of the program." Add a test for both to Task 3 |
| 21 | Design 0001, decision 4; Task 4, `test_install` | Inferred: `uv pip install --directory DATA` fails when DATA does not exist. A dry run on a new computer prints this line and does not make the folder. The test hides it with "an empty data folder" | Print `mkdir -p DATA && uv pip install …`, and test without the folder |
| 22 | Plan, Task 14 | No test checks that the message says that `-D` of this run was not kept, as D34 promises | Add it to `test_the_cache_is_put_back` |

## What is more than needed

Only the second CI group (13). I found nothing else that has to go.

## Checked without remarks

- **Scenarios:** by reading, every scenario of both `spec.md` stands in one task.
- **Claims that the logs support:**
  - The answers for a preset with an unused `-B`, and the marks for the parts of a value.
  - `TargetDirectories.txt` without rules for the installation.
  - The list of files that CMake has read, and the cache that is put back.
  - `Qt6_ROOT` in the cache wins over the environment.
- **Lock and keeper:** tried once, released only by closing, handlers instead of `SIG_IGN`, and the keeper does not count itself. I found no gap in the text.
- **Rejected findings in `verdicts.yaml`:** the reasons hold, and nothing here repeats one.
- **Commits:** the trailers of the range follow `AGENTS.md`, and `git diff --check` is clean.

## Limits of the check

- The sequences in 1 to 9 are derived, not run. A short try is worth most for 4 (when CMake writes the cache), 9 (`-G Ninja` on a failed Makefiles folder) and 21.
- I did not check arm64, network file systems or CMake older than 4.4.5.
- I read the two review reports in full, but did not check them again point by point against the new design.
- Started at 20:50 UTC on 26 December 2026. All planned parts were done within the time limit.
