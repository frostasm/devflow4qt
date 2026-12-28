---
reviewer: claude-code:claude-sonnet-5-6:high
date: '2026-12-28'
commits: 1aad228799202a5f1db29e8c94fca852b533dda6
---

# Second review of the design of the hooks

**Result:** I found no critical finding, no way to lose a user's file, and no new way to be refused for ever. There are four important findings: 1, 2, 9 and 11.

**What was tried:** nothing was built or run. I read the files you named and used `git log -p` and `date`. Every example below is thought through from the text and the code, or from what I know of git, CMake and Ninja. I did not read `cli.py`.

## 1. Findings of the first review that are not solved, or solved in part

**1. Important: an old `compile_commands.json` stays (Codex C4, fourth example).** Design 5 and 6 (`design.md:73`, `:84`).
- **Problem:** only `CMakeCache.txt` and the copy folder are removed. CMake does not delete a database that it no longer writes, so the folder is not like a new one.
- **Example:** a push adds `set(CMAKE_EXPORT_COMPILE_COMMANDS OFF)` to `CMakeLists.txt`, which wins over `-D`, and also adds `src/new.cpp`. The old database has no entry for it. The hook reports "no command for this source" and passes, while a new folder would refuse.
- **Change:** remove `compile_commands.json` together with the cache, before each configuring.

**2. Important: by hand, when all lines count, staged new files are missed (Codex I3).** Design 3 (`design.md:58-61`).
- **Problem:** the list comes from `git ls-tree` plus `ls-files --others`. A file that is added but not committed is in neither. Without any commit, `ls-tree` cannot run at all.
- **Example:** a project has no remote yet. `git add src/new.cpp`, then a start by hand: the file is not looked at, and the exit status is 0.
- **Change:** by hand with no base, take `ls-files -z --cached --others --exclude-standard` and keep what is on the disk. Keep `ls-tree` for a push.

**3. Minor: `ExcludeHeaderFilterRegex` is still ignored (Claude 11).**
- **Example:** the setting excludes `include/a.h`. The hook counts the header as looked at, and no notice appears.
- **Change:** name this setting in the notice too. It needs its own field in `Settings`, because `names_headers` also decides `--header-filter=.*`.

**4. Minor: C++20 module scanning with GCC 14 (Claude 21).** Neither the design nor the plan's tests mention it. `ninja -t query` probably covers the modmap files, but nobody has tried it. Add one such project to the tests of B2.

## 2. The build that is used again

**5. Minor: not every broken folder leads to the second try.** Design 5 (`design.md:78`), plan `HookBuild.run`.
- **Problem:** `run` retries only after `NotMadeError`. The plan does not say that a failing `configure()` or `ninja -t query` raises it. The design names only configuring and making.
- **Example:** Ninja refuses a damaged file at the query. Every push then ends the same way, against the scenario "Build that is broken".
- **Change:** B2 turns a failure of both into `NotMadeError`.

**6. Minor: marking the record before emptying can block `check`.** Plan B1, `check_folders.py`.
- **Problem:** writing a record needs free space, but emptying does not.
- **Example:** the disk is full. Today `check` empties its folder and frees space. With the new write it fails first, every time.
- **Change:** write the mark only for the hook's folders. Or use a separate "finished" file that is removed first.

**7. Minor: the price in D07 is higher than stated.** A stale generated header can also give a wrong success, not only a refusal.
- **Example:** a push removes the rule for `version.h` but keeps the `#include`. The old file satisfies it, and a fresh clone fails.
- **Change:** name this in D07. `ninja -t cleandead` could remove such outputs, but only try it with a guard: it must not delete a former output in the source tree that is now a tracked file.

## 3. The lines

Finding 2 is the clearest wrong success here.

**8. Minor: the copy of the index must keep its time.** Design 3 (`design.md:58`), A1.
- **Problem:** git uses the time of the index file to find "racy" entries. A copy with a newer time loses this protection.
- **Example:** `git add a.cpp`, then an edit of the same size within the same second. By hand the edit can stay unseen.
- **Change:** copy with `shutil.copy2`.

**Also minor: a pushed branch that merges `main` and keeps a corrected error passes.** Its old tip is one of the newest commits and has the line. A rebased branch behaves the same way. This follows the text of the requirement, but the scenario "Error that a merge brings back" holds only when the branch's line was never pushed. Say so in the scenario or in the help.

## 4. Headers

**9. Important: a target that cannot be made refuses a header-only push.** Design 6 (`design.md:86`).
- **Problem:** the second group makes the inputs of all other sources. `compile_commands.json` also lists targets with `EXCLUDE_FROM_ALL`.
- **Example:** an optional benchmark needs a tool that is not installed. `build` passes. A push that changes a header no source includes, or one only a later source includes, is refused every time. In a folder used again it is also emptied and rebuilt first.
- **Change:** treat a failed make like a refusing compiler. Ask the sources anyway, and refuse only when no includer is found.

**10. Minor: projects that get a misleading "no source includes it".**
- A header-only `QObject` that only `mocs_compilation.cpp` compiles.
- A header that sources include through a copy made by `configure_file` or `file(COPY)`.
- A header whose includers are all below `Checks: '-*'` or have no settings. These are never asked, so say "no source with a check includes it".
- A header included only under `#ifdef __clang__`, because GCC answers the question.

The reverse case of the last one is a wrong success: GCC includes the header under `#ifndef __clang__`, clang-tidy never parses it, and it counts as looked at. I see no cheap fix, so name it as a limit.

## 5. Interfaces: change these in the first wave

**A1:** findings 2 and 8.

**B1:**

**11. Important: B2 cannot get the Qt of `build/dev`.** `plan_new()` is public, but `_qt_of_dev` is a private property of `Builds` (`check_builds.py:236`), and `Builds.plan()` returns nothing.
- **Change:** make the Qt function public, or let `Builds.plan()` return the `Plan`. Without it the scenario "Another Qt" needs private code.

**12. Minor: the variables of git.**
- `ignore_hiding_variables()` calls `ignore_of_caller()` itself, and a second call replaces the first record (`process.py:189`). Give it a parameter for more names, which its notice does not list.
- `--local-env-vars` includes `GIT_CONFIG_PARAMETERS` and `GIT_CONFIG_COUNT`. Removing them drops a CI's `url.insteadOf` or `safe.directory`, so `FetchContent` can fail only in the hook. Git itself keeps both when it enters another repository (from memory, not checked).
- The first trials also advised removing `GIT_NAMESPACE`, which the design leaves out.

Also, `overrides: Mapping[str, str] = {}` in a dataclass raises at import. It needs `default_factory`.

**C1:**

**13. Minor: `Entry.object` must come from `output` when there is one.** Design 5 says so, but the plan points C1 only to designs 6 and 7, and the current code reads `-o` (`compile_commands.py:97-101`). A source with `$` in its name would be refused as unknown to Ninja.

**14. Minor: the copy of the commands stays behind in `analyzing.py`.** `_write_commands` (`analyzing.py:222-232`) is not in the `looking.py` interface, and C2 needs it. Move it with its notice. Add the field from finding 3 here too.

**For wave 2:**
- `about(result, push)` cannot name the old folder after a clang error (design 5), or give the command to run again. Pass both in.
- The hook's steps need the check for CMake 3.24 or newer, because of `--compile-no-warning-as-error`.

## 6. What can go

I found nothing worth removing. The group of same-named sources, the second try and the second look at the work tree each prevent a concrete cost or error.
