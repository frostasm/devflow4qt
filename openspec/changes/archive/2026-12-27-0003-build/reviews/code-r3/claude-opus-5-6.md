---
reviewer: claude-code:claude-opus-5-6:high
date: '2026-12-27'
commits: 26b00fd97e4505f1fb2a28286b1790d39a561ca7..f42f88bcedcf90fd8fed46f5547873997110fd8a
---

# Review of the corrections of `devflow4qt build`, 26b00fd..f42f88b

**Recommendation:** correct findings 1 to 3, then merge. I found nothing critical, 3 important findings and 6 minor ones. Most corrections hold on reading, also beside their examples.

**I ran nothing.** This session allowed only commands that read, so there was no `uv sync`, no `pytest`, no run of the tool and no trial with CMake, git or Qt. "Confirmed" means that the code path or an existing test shows it. What rests on my knowledge of other programs is marked.

## Important

### 1. The offered `rm -rf` can delete a file that the preset needs, so the next command fails
- **Where:** `src/devflow4qt/suggest.py:172-186` (`_paths`)
- **Confirmed by reading.** I did not run the Conan example.
- **Problem:** `_needs()` looks at the Python of the tool, `--project`, `--qt-path`, the `-D` of the run, and `CMAKE_TOOLCHAIN_FILE` in the cache. It never looks at `chosen.preset.values`. Two cases slip through:
  - **No cache:** the toolchain file that a preset names is not seen. This correction makes the case reachable, because a moved project is now recognized without its cache.
  - **With a cache:** every other path of a preset into the folder is missed, such as `CMAKE_PREFIX_PATH` or `CMAKE_PROJECT_TOP_LEVEL_INCLUDES`.
- **Example:**
  1. Conan has written `build/mine/generators/conan_toolchain.cmake`. The preset `mine` has `binaryDir` `${sourceDir}/build/mine` and that `toolchainFile`.
  2. Build, rename the project, delete `CMakeCache.txt`, and build again.
  3. The last line offers `rm -rf build/mine && devflow4qt build --preset mine`.
  4. Pasted, it removes the toolchain file, and the second half cannot configure.
- **Second way:** delete the cache of an accepted folder and name another Qt with `--qt-path`.
- **Consequence:** this breaks "nothing that the command itself needs" in "Commands that remove a folder".
- **Why the tests miss it:** `test_a_toolchain_file_is_not_removed` always has a cache.
- **Change:** let `_paths()` also yield each item of `chosen.preset.values`, counted from the project and from the build folder. The values are already known, and `tests/test_presets.py` shows that `toolchainFile` arrives as `CMAKE_TOOLCHAIN_FILE`. Add "no cache" to the test.

### 2. The offered `rm -rf` still takes files of the user that git does not know, and the message does not say so
- **Where:** `src/devflow4qt/folder.py:307-320`; messages in `src/devflow4qt/qt_ways.py:79-83`, `:153-156`, `:216-221` and `src/devflow4qt/found.py:240-244`
- **Confirmed by reading.** Finding 7 of claude-opus-5-6 is corrected only for its example.
- **Problem:** only files in the index of git protect a folder. Many projects ignore `build/`, so git does not know a file there unless somebody forces it. Without git or a repository nothing is asked at all.
- **Example:**
  1. `.gitignore` has `build/`, and a preset names `${sourceDir}/build`.
  2. Build with Qt 6.8.3, then write `build/package.sh` or `build/notes.txt`.
  3. `--qt-path` for 6.10.1 says "build anew with Qt 6.10.1, which loses the variables set in the folder: `rm -rf build && …`".
- **Consequence:** the message names only the variables as lost. The one for a moved project names nothing. With `-f`, `rm` does not ask either. The code meets the requirement, but the requirement is weaker than the first rule of `docs/goal.md`.
- **Change:** no more detection. Say in every such message that the command removes everything in the folder, for example "which removes all files in build, also your own, and the variables set there". Put that into the requirement.

### 3. New tests run `git add` with the variables of a git hook, which can change the index of the real repository
- **Where:** `tests/test_folder.py:113`, `tests/test_build_folders.py:466`, `tests/test_build_qt_existing.py:526`
- **Confirmed by reading:** these calls pass on every `GIT_*` variable, and the fixture `home` does not remove them (`tests/conftest.py:22`). The hook `pre-push` starts `scripts/check.py`, which runs all tests and removes no `GIT_*` variable. `tests/test_hooks.py` says itself that git sets some and that "the tests also run in one".
- **From my knowledge of git, not tried:** with `GIT_DIR` set, as for a push from a linked worktree, `git -C PROJECT init` and `git add --force build/package.sh` work on the repository of `GIT_DIR`.
- **Consequence:** a push could stage `build/package.sh` in the developer's own index. The tests would also fail or prove nothing, because the sample project gets no repository.
- **Change:** move the helper `git()` of `tests/test_build_project.py:33-46`, which removes these variables, into `tests/support.py` and use it in all three places.

## Minor

### 4. Options of a failed run still count again without a word where the cache stays
- **Where:** `src/devflow4qt/found.py:270-271`, `:299-310`
- **Confirmed by a test:** `test_another_failure_where_plain_cmake_has_failed` expects no notice, although `-DY=1` of the failed run counts again.
- **Problem:** "Variables of CMake" says without an exception that a notice SHALL name such options. The code does it only where the tool gives them to CMake again.
- **Examples:**
  - In an accepted folder, `devflow4qt build -DX=1` fails for a typo. The next `devflow4qt build` uses `X=1` from the cache and says nothing.
  - Plain CMake has failed before it looked for Qt. `devflow4qt build --qt-path OLD -DY=1` fails too. The next `devflow4qt build` keeps `Y`, but drops `--qt-path` without a word and can take the Qt of the system. The loss of `--qt-path` is older than this range.
- **Change:** limit the requirement to a folder that is configured anew, because a value in the cache is what CMake users expect. In the second case, name the `--qt-path` that no longer counts. The record still has it.

### 5. When a preset names the old Qt, the advice still leads into the next refusal
- **Where:** `src/devflow4qt/qt_choice.py:419-422`, `src/devflow4qt/qt_ways.py:184-185`
- **Confirmed by reading.** Finding 17 of gpt-6.3-astra is corrected for `--qt-path` and `-D`, but not for a preset.
- **Example:**
  1. A preset has `Qt6_DIR` for 6.8.3, the folder was built with it, and the project now asks for 6.9.
  2. CMake finds none, and the last line ends with "name one that it accepts, or none".
  3. The developer changes the preset to 6.10.1, and the next run ends with 2, because the folder keeps 6.8.3.
- **Change:** when the folder has a Qt, say "name a newer Qt in the preset" together with the command that removes the folder.

### 6. With a CMake below 3.24, an interrupted first run needs `rm -rf` although nothing is in the way
- **Where:** `src/devflow4qt/found.py:130-133`, `:224`, `src/devflow4qt/cmake_commands.py:172`
- **Confirmed by reading;** `test_a_retry_with_a_cmake_without_fresh[no cache]` fixes it.
- **Problem:** `is_retry` is also true without a cache, where `--fresh` has no cache to remove. The scenario "Interrupted at first" promises that starting again builds the project, and it names no version of CMake.
- **Example:** `uv.lock` fixes CMake 3.22 and the first run gets Ctrl-C before CMake writes its cache. The next run ends with 2. For a folder outside of the project it even asks for another `binaryDir`.
- **Change:** refuse only when there is a cache, and leave out `--fresh` for such a CMake without one. An accepted folder without a cache is already configured without `--fresh`.

### 7. After `uv run --with` or `--isolated`, an offered command does not work
- **Where:** `src/devflow4qt/suggest.py:64-65`
- **Confirmed by a test:** `test_an_environment_that_is_gone_after_the_run` expects the bare `devflow4qt build`.
- **Problem:** "Offered commands" in the `cli` specification has no exception. The design admits only that no command removes a folder then. A line without `rm`, such as those after "No Qt found", ends with `command not found`. Nothing is lost.
- **Change:** name the exception in the requirement. More code is not worth it.

### 8. No test checks what the real `uv` does
- **Where:** `tests/test_suggest.py:106-152`, `:223-237`; code in `src/devflow4qt/suggest.py:124`
- **Confirmed by reading.**
- **Problem:** the correction of the most important finding of claude-opus-5-6 depends on `UV` being set by `uv run` and `uvx`. All tests set `UV` themselves. With a uv that does not set it, `_start()` finds the script in the `PATH` of the tool and offers the bare name again, behind `rm -rf`, and every test passes.
- **Change:** one test that starts the tool with the real `uv run`, takes the offered line and pastes it without the environment in `PATH`.

### 9. The stand-in for an old CMake depends on the version of the tool
- **Where:** `tests/test_build_folders.py:547`
- **Confirmed by reading.**
- **Problem:** the fixture renames `cmake-4.4.5`. When `programs.json` gets a new version, `replace()` changes nothing, and the tests try to install the real CMake 3.22.6 from the network.
- **Change:** take the version from `programs.json`, and assert that one folder was renamed.

## Answers to the questions

1. **Corrected?** Not completely: finding 7 of claude-opus-5-6 (see 2), finding 11 of claude-opus-5-6 (see 4) and finding 17 of gpt-6.3-astra (see 5). For the others that `verdicts.yaml` accepts, I found no gap on reading.
2. **Broken?**
   - **Removal:** findings 1 and 2.
   - **Lost `-D` or cache:** I found no new loss. What stays silent is in finding 4.
   - **Wrong Qt accepted, or a right one refused:** I found no new case. A `-D` now replaces the value of the preset in the choice, the check and the offered command alike.
   - **A stop that hangs, or lost output:** I found none. A write is given up only after a request to stop.
3. **Do requirements, designs and code agree?** Except for findings 1, 4, 6 and 7, yes.
4. **Tests:** findings 3, 8 and 9, and the missing case in finding 1.
5. **Too complicated?** Nothing has to go now. `check_taken()` in `src/devflow4qt/qt_choice.py:300` takes 11 parameters, four of them callbacks that only word a message. If one more is needed, let it return the reason, and let `qt_ways.py` write the help.

## Checked without remarks

All of this by reading only:

- **Ownership:** a cache copied into `docs/`, a project moved with and without its cache, folders beside the project, and a record without its folder.
- **Removal:** links, `build/` with reserved folders, repositories, worktrees, a git that gives no answer, and a user who stands in the folder.
- **Question about a preset:** the place of the answer is out of reach of the preset, and a full disk is no longer called a wrong preset.
- **Plain CMake that has failed:** the cache comes back after a refusal, and the names of another Qt are removed, also `Qt6_ROOT` and `QT_ROOT`.
- **`asan`:** a failure after the cache was deleted leaves no cache, so the sanitizers are given again. The last `-D` or `-U` counts.
- **Stopping:** the timer of a write, the order in the signal handler, and the end of a question with its whole session.
- **Dry run:** it starts no build program that the project names.
- **Smaller corrections:** the folder with a tilde, the names of unfinished installations, white space before a requirement, and the kit of this computer.
- **`verdicts.yaml`:** the reason for the rejected finding 13 of gpt-6.3-astra holds, and so do the reasons for what was done in another way.

## Limits

- I cannot say whether the test suite passes.
- What CMake, git, uv and Conan do is taken from the design, the tests or my own knowledge.
- I read all changed modules, both specifications, the design of `build`, and the changes to the design of `0001-add-cli`, the decisions and the README.
- I read the changes to the tests, but not all of the unchanged tests around them. I did not open `docs/project-interface.md`, the decision records or the notes of the trials.
- I did not consider macOS, arm64 or network file systems.
- I changed no file, no commit and no git state.
