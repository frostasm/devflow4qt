---
reviewer: claude-code:claude-sonnet-5-6:high
date: '2026-12-28'
commits: 4f8831b2d264f3eaf05980ba0609ea33df9d7ba5
---

# Second review of the code of `devflow4qt hook pre-push` (`d90f32e..HEAD`, head `4f8831b`)

I found no critical problem, one important one and eight minor ones. **Nothing was run.** The allowed commands include neither `uv` nor Python, so every finding comes from reading code and tests. The examples show what I expect, not captured output. I changed nothing. I started at 12:31:51 UTC and finished within the limit.

## Important

### 1. A linked `build` folder with `/build/` in `.gitignore` refuses every push (questions 1 and 3)

**Where:** `src/devflow4qt/includers.py:87-89`, used by `src/devflow4qt/hooking.py:280`

**Problem:** The correction for untracked links to folders adds every link on the way to every included file. That includes `<project>/build` when it is a link, a layout the tool itself suggests ("lead build to another disk with a link"). A pattern with a final slash, such as `/build/`, does not match a symbolic link, and `docs/project-interface.md:60` recommends exactly `/build/`. So git lists `build` as untracked. Before this range only resolved paths were in `used`, so this is new.

**Example:**
```
mv build /other/disk/b && ln -s /other/disk/b build      # .gitignore: /build/
# a source includes a ui_*.h or configure_file() header from the build folder
git push
devflow4qt: build is new, and git neither knows nor ignores it, so the push would come without this file, which was used here; add it to git and commit it, or let git ignore it; no finding in the changed lines of 1 file; …
```
The push is refused for no reason, and the first advice would commit a link that only fits one computer. Ignoring `build` without the slash gets the user out.

**Change:** Leave the project's own `build` out of this comparison. Add a hook test with a linked `build` and `/build/`.

**Basis:** code read, plus git's documented rule for patterns with a slash. It assumes CMake keeps the link in its `-I` paths, as it normally does. Try this one first.

## Minor

### 2. "push again without changing it" does not work (questions 1 and 6)

**Where:** `src/devflow4qt/work_tree.py:40-43`

**Problem:** This line appears only when a tracked file differs at the end. While it differs, the next push is refused at the start.

**Example:** configuring writes the tracked `version.h`.
- The push ends with "push again without changing it".
- The next push says "put your changes away with `git stash`".
- After the stash, configuring writes the file again.

**Change:** say "take the change back with `git restore FILE` (or commit it); when the project writes it while it is configured, let it write into the build folder".

### 3. The offered command for a Qt that is gone is refused (questions 2 and 6)

**Where:** `src/devflow4qt/check_builds.py:294-301`

**Problem:** `devflow4qt build --qt-path FOLDER` on a `build/dev` whose Qt is gone ends with 2: "which is gone, but --qt-path names …". Only that second message has the line that removes the folder. `tests/test_build_qt_existing.py:847-851` shows this refusal. `check` also lost its one-step, non-destructive way, `check --qt-path`.

**Change:** offer the line that removes `build/dev` and builds (`remove_and()`) directly. For `check`, also keep "or name it for this run with `--qt-path`".

### 4. A long compiler command can end in a traceback (question 3)

**Where:** `src/devflow4qt/includers.py:105-113`, called from `hook_look.py:212`

**Problem:** `places_in()` gets `str(error)`, whose first line is the whole command. It splits at the first `:<digit>` and calls `Path.is_file` on every word suffix. In Python 3.12 that raises `OSError` for a name longer than 255 bytes; it does not return `False`.

**Example:** the command has many `-D`, then `'-DSERVER="localhost:8080"'`, and one source cannot be read. The suffix that starts at `/usr/bin/c++` has a part without `/` that is longer than 255 bytes. That raises "File name too long" instead of the refusal or the notice.

**Change:** pass only the compiler's message, not the command line, and treat `OSError` from `is_file` as "no file".

### 5. A warning about a header counts as "the header is the reason" (question 3)

**Where:** `src/devflow4qt/includers.py:106-112`, `hook_look.py:342-343`

**Problem:** Every line with `:<digit>` counts, including warnings, notes and "In file included from".

**Example:** an optional tool includes `a.h`, then a library that is not installed. `a.h` causes a `-Wundef` or `#warning` line, and no other source includes it. The push of `a.h` is refused with an error that is in `tool.cpp`. It cannot pass without installing the library, although D19 means it to pass.

**Change:** ask the compiler with `-w` in this question. Then only errors and their include chain remain.

### 6. A `.modmap` left by an earlier run can hide a changed source (question 3)

**Where:** `src/devflow4qt/hook_build.py:445-454`

**Problem:** `uses_module()` reads `<object>.modmap` whether or not the current command still uses it. The kept folder never removes these files.

**Example:** `a.cpp` imported a module and was pushed once. A later commit removes modules and switches scanning off (C++17, or `CMAKE_CXX_SCAN_FOR_MODULES=OFF`). The old `.modmap` stays, so `a.cpp` is "not looked at: modules …" and a new finding passes.

**Change:** read the file only when the entry's arguments name it (`@….modmap` or `-fmodule-mapper=`).

### 7. `check` with Ninja Multi-Config probably still hides findings in precompiled headers (questions 1 and 2)

**Where:** `src/devflow4qt/compile_commands.py:31`

**Problem:** `_PRECOMPILED` wants `cmake_pch` directly in `<target>.dir/`. As far as I know CMake, multi-config generators put it in `<target>.dir/<Config>/`. No copy is made then, and the first round's critical case remains. The hook is not affected, because it always uses single-config Ninja.

**Change:** `/CMakeFiles/[^/]+\.dir/(?:[^/]+/)?cmake_pch…`, with a test. Confirm the path first.

### 8. In a submodule, the `git stash` advice can still end an unfinished merge (question 1)

**Where:** `src/devflow4qt/work_tree.py:207-211`

**Problem:** `_unfinished()` looks only at the outer repository.

**Example:** a merge in `lib/` is solved and staged but not committed, and the outer repository is pushed. The hook says "commit it, or put it away with `git -C lib stash`". The stash keeps the files but forgets the merge.

**Change:** ask for `MERGE_HEAD` and its like in the submodule too, and then say to finish it.

### 9. The PICT table lets some wrong implementations pass (question 5)

**Where:** `tests/data/hook.pict`, `tests/test_hook_rules.py:86-94`

All 39 rows would still pass with any of these:
- **No final comparison:** `check_work_tree(at_end=True)` and the final `check_settings_known()` are removed. No row changes a file during a run.
- **Too many lines:** every line from the first changed one counts. All additions are at the end of a file, after the old finding.
- **Too strict:** any untracked file refuses a push. The only untracked, not ignored file in the table is compiled.
- **No second try:** no row reaches it.

**Change:**
- Insert the clean line *above* the old finding in the `old` case.
- Add a `TREE` value with an untracked file that nothing uses.
- Say in the docstring of `hook_rules.py` that the final comparison and the second try are covered elsewhere.

## The questions, briefly

1. **First-round corrections:** most hold for their examples as I read them. Findings 1, 2, 7 and 8 above are the cases beside them or new mistakes. Two smaller gaps:
   - Only Ninja's *query* is split. `_make()` still passes all targets to one `cmake --build` (`hook_build.py:384-392`), which would take a very large project to matter.
   - The sparse-checkout check covers the folders of changed files only. A left-out `src/.clang-tidy` is missed when only `include/a.h` changes.
2. **`check` and `build`:** apart from findings 3 and 7 and what the spec states, I found nothing. The shorter Python version in the programs' folder name looks safe, because the programs are native or run with the tool's own Python.
3. **Wrong refusals and passes:** findings 1, 4, 5 and 6.
4. **Writing and emptying folders:** I found nothing. The folders of the hook always go through `_kept_new()`, which checks identity, and `empty_again()` checks ownership again.
5. **PICT table:** finding 9.
6. **Lines for the user:** findings 1, 2 and 3.

## What I tried, and what is not done

- **Only read:** the diff, the changed modules and the code they call, the spec and design changes, both first-round reports and their verdicts, the PICT model, table and test, and `try_hooks.py`.
- **Not run:** `uv sync`, pytest, the tool, git pushes, CMake and clang-tidy.
- **Not reviewed in depth:** `tests/test_hook_run.py`, most other changed tests, the trial reports and `uv run … hook --help` as rendered (I read its source text).
- **Outside this folder:** an `ls` under `/tmp` and an `rg` in Python's library were denied. I also opened two of my own long command outputs, which the harness had saved under `~/.claude`.
