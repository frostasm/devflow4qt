---
reviewer: claude-code:claude-sonnet-5-6:high
date: '2026-12-28'
commits: f72c447e1bb858ca6e17d30cba3c181f1cf1269b
---

# Review of `devflow4qt check` (`main..HEAD`, without `openspec/`)

I found no critical problem and three important ones.

**This review is by reading only.** `uv sync --locked` was denied, so I ran no test and did not start the tool. The example outputs below are what the code should print, not something I saw. I changed nothing. I used no subagents. Start was 01:06:45 UTC, well inside the limit.

## Important

### 1. Warnings switched off with `-w` still give a silent "build passed"
`src/devflow4qt/sanitizers.py:193` (`_has_werror`)

It looks only for `-Werror` and `-Wno-error`. With `-w`, GCC prints no warning at all, so the `-Werror` beside it does nothing. The line of the step then says nothing about it.

**Example:** `devflow4qt check build -DCMAKE_CXX_FLAGS=-w`, or `add_compile_options(-w)` in the project, with an unused variable and `-Wall`. The result is `build passed`, with no "warnings are no errors".

**Change:** return `False` when `"-w"` is among the words. The existing "in TARGET" wording then also names a library of others that uses `-w`. Add a case in `tests/test_sanitizers.py`; I found none for `-w`.

**Related:** `compile_commands.py:196` (`_for_clang`) keeps `-w` in the copy for clang-tidy. This silences at least clang's own `clang-diagnostic-*` warnings. I could not check whether it also hides findings of checks. I suggest dropping `-w` there and testing it with both clang-tidy versions.

### 2. `asan` passes without the sanitizer for undefined behavior, and says nothing
`src/devflow4qt/build.py:736`, `check_builds.py:575` (`about_sanitizers`)

Only `-fsanitize=address` is looked for. `report_lacking_checks()` is skipped for the builds of `check`. That is the message which names a missing `undefined` for `build --preset asan` without a preset.

**Example:** a preset `asan` with `"CMAKE_CXX_FLAGS": "-fsanitize=address"`, or `add_compile_options(-fno-sanitize=undefined)`, and a test with a signed overflow. `asan passed: 1 test passed in build/check/asan, …`. The help says this step finds "errors in memory, leaks and undefined behavior".

**Change:** keep the status, but name the targets without `undefined` in the line, as is done for `address`. D15 and the design speak only of `address`, so they need the same addition.

### 3. A pasted command can end with 0 without the correction
`src/devflow4qt/process.py:189` (`ignore_of_caller`)

The printed lines remove only the variables that were set **during the run**. If a variable is set only in the shell where the line is pasted, it counts again.

**Example:** `check` runs in CI, or in a clean terminal, and a leak test fails in `asan`. The line `… cmake --build … && env … ctest … -R '^leak$' --no-tests=error` is pasted into a shell with `ASAN_OPTIONS=detect_leaks=0`. The test passes and the status is 0. The same holds for `GTEST_FILTER=Other.*` with a test that runs a whole gtest binary.

**Change:** in the printed test commands, always remove `ASAN_OPTIONS`, `LSAN_OPTIONS` and `GTEST_FILTER`, set or not. A value of a preset still wins. The tests at `test_checking_tests.py:414` and `test_checking_builds.py:460` set the variable for the run too, so they do not catch this.

## Minor

### 4. Writing the commands for clang-tidy follows a link
`compile_commands.py:187-188`, called from `analyzing.py:170`

`mkdir(exist_ok=True)` and `write_bytes` follow a link that the build or a test has made at `build/check/strict-gcc/clang-tidy`.

**Example:** `file(CREATE_LINK ${CMAKE_SOURCE_DIR} ${CMAKE_BINARY_DIR}/clang-tidy SYMBOLIC)`. `compile_commands.json` in the source folder is then overwritten. This is contrived, but it is a write outside `build/check`.

**Change:** refuse a link at both places (open with `O_NOFOLLOW`), or remove and create them anew.

### 5. `GTEST_TOTAL_SHARDS` and `GTEST_SHARD_INDEX` of the caller still count
`check_builds.py:72`

With `GTEST_TOTAL_SHARDS=2 GTEST_SHARD_INDEX=0`, a test that runs a whole binary runs half of its cases and passes. D16 means "`GTEST_FILTER` and their like".

**Change:** add both to `_HIDING`, and to the requirement.

### 6. What a variable of CMake in the environment names is not protected
`check_folders.py:117`, `suggest.py:216`

`needed_paths()` reads `-D`, the preset and the arguments, but not the caller's environment.

**Example:** `CMAKE_TOOLCHAIN_FILE=$PWD/build/check/asan/tc.cmake devflow4qt check` removes that file, then fails to configure. The same file given with `-D` is refused and kept.

**Change:** add `CMAKE_TOOLCHAIN_FILE`, `CMAKE_PREFIX_PATH`, `CC` and `CXX` from the environment to the needed paths.

### 7. "build passed" when nothing was compiled
`check_builds.py:341` (`_StrictSteps.after_building`)

If an option switches off every target, or all are `EXCLUDE_FROM_ALL`, the step passes and only names the build. The requirement says never to report a pass for a step that looked at nothing.

**Change:** say in the line that no target of C or C++ is built.

### 8. The shorter commands do not say which folder they need
`check_builds.py:551`, and the lines for tests

`check` works from a subfolder, but `cmake --build build/check/strict-gcc` fails there. This conforms to the `cli` rule ("pasted … in the folder of the project"), but the user is not told.

**Change:** put `cd <project> && ` before it when the current folder is another one, as `remove_and()` does.

### 9. "only … were checked" includes steps that did not run
`check_result.py:106`

**Example:** `build failed; test did not run; no step passed; only build and test were checked`. `test` was not checked.

**Change:** "only build and test were asked for".

### 10. Status 2 is possible after a folder was already emptied
`check_folders.py:265`

The `mkdir` of a missing folder sits inside `_using()`, which gives 2. If `build/check` is not writable, `strict-gcc` exists and `asan` does not, `strict-gcc` is emptied and then the run ends with 2. The design says an error while emptying ends with 1.

**Change:** raise status 1 there.

### 11. A sentence that is hard to follow
`check_builds.py:515-517`

"…the flags of the tool are lost, and add_compile_options() adds others without that".

**Change:** "…are lost; add your own flags with add_compile_options(), which keeps them".

### 12. Specification and design disagree about a project at another path
`check_folders.py:240`

The scenario "Project with two paths" says all steps run. The design also requires the folder to be inside the project once links are resolved. So with `build` linked to another disk, a container with another path gets 2 on every run. The tool itself suggests such a link when locking fails.

The code follows the design, and I think the design is right. **Change:** state this exception in the specification.

### 13. A test that can fail by chance
`tests/test_at_once.py:148`

`4 <= len(counts)` fails if the main thread stalls for about half a second of the 0.8 s run.

**Change:** lower the bound to 2, or let the work wait until four calls have come.

### 14. Small duplication
`analyzing.py:428`, `testing_result.py:220`, `formatting.py:436`

These are three helpers for the same plural. One in `names.py` would do.

## Answers where nothing was found

- **Files of the user (question 1):** apart from findings 4, 6 and 10, I found no way to remove anything outside what D17 allows. I checked links, two runs at once, a killed run, exchanged folders, mounts and tracked files. I did not repeat the rejected point about copied or moved projects.
- **Programs (question 3):** I found no new problem. After SIGKILL a running clang-tidy goes on with no time limit and keeps the lock. The design intends this. Signals go only to children not yet reaped.
- **`build`, `test`, `run`, `format` (question 5):** I found no difference in words, status or order. Two internal changes: `format` now kills its other running formatters when one fails, and every configure also asks CMake for `toolchains-v1`.

## Not done

- Nothing was executed: no tests, no trial run, no pasted command.
- **Tests (question 7) are only partly reviewed.** I read `test_at_once.py`, the new parts of `test_process.py` and part of `test_analyzing.py`, and only searched the other test files.
- I did not read `docs/project-interface.md` or `README.md` in full, or the earlier review reports beyond searching their verdicts.
