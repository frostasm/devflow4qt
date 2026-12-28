---
reviewer: claude-code:claude-sonnet-5-6:high
date: '2026-12-28'
commits: ad64839a0e48d5d71bac9c25c66383d8ef0e0d0b
---

I have what I need: two git behaviours are confirmed by trial, and the rest comes from reading the code. Writing the report now.

# Review of the design and tasks of the hooks

**Verdict:** the structure holds, but I would not start the implementers yet. Findings 1 and 2 give a wrong success. Findings 8 and 14 change interfaces that the plan calls fixed.

**What "tried" means here.** Only read-only commands were allowed, so I could not make a repository of my own (`git init`, commits). I tried two things with git: `--inter-hunk-context` on this repository's history, and `ls-files` with a path outside it. I also checked that `git diff --raw -p -z` gives names, modes and hunks in one answer. I ran no CMake, clang-tidy or hook. "Read" means seen in the code. "Thought" means reasoning from how git, CMake or clang behave.

## Critical

### 1. The user's git settings change which lines count
- **Place:** design §3 and Risks; task 1.2.
- **Problem:** the named options do not override every setting, and the two answers do not always line up.
- **`diff.interHunkContext` (tried):** with 3, the hunk is `@@ -8,6 +8,6 @@` although three of those six lines are unchanged. Only the numbers of `@@` are read, so old lines count.
- **`diff.submodule=log` or `diff` (thought):** a changed submodule gives no `diff --git` part, or one for each file inside it. In the order `a.cpp, sm, z.cpp`, the lines of `z.cpp` then go to `sm` or are lost. The push passes.
- **`diff.relative=true` (thought):** git starts in the project folder (`sources.py`), so the names are relative to it. Joined with the repository root they match nothing.
- **A link that becomes a file (thought):** its status is `T`. `--diff-filter=AMR` drops it, although design §3 says it counts with all its lines. The first question has no filter, so its list is also longer than the second answer.
- **Change:** ask once: `git --no-optional-locks diff --raw -z -p -U0 -M --inter-hunk-context=0 --submodule=short --no-relative --no-ext-diff --no-textconv --no-color --text`. The raw records give names and modes, so links and submodules are recognised. There is one snapshot by hand, too. Handle `T` explicitly (two patch parts). Add these settings and `T` to the test tables.

### 2. A folder that is used again keeps old values of the cache
- **Place:** design §5; requirement "Build that is used again"; decision D07.
- **Problem:** `Found(Content.NEW)` changes only the command. CMake still reads the old `CMakeCache.txt`. A changed `option()` default or `set(... CACHE)` does not take effect, and the text of the folder does not change.
- **Example:** a push turns `option(WITH_NET ... OFF)` into `ON` and changes `net.cpp`. The hook says that the build has no command for it, and the push passes. A fresh clone would look at it. Switching between branches mixes their values the same way.
- **Change:** in a reused folder, remove `CMakeCache.txt` before configuring. Then it really is "the plan of a new folder", and generated files and objects stay. `--fresh` also works, but removes the top `CMakeFiles/`, so a generator program there is compiled again. Try and time it. Add the test "a changed option default counts at the next push".

## Important

### 3. A failed `-MM -MG` question has no defined result
- **Place:** design §6; `ask_includes()`.
- **Problem (thought):** the question can fail. A missing generated config header leads to `#error` or `#include MACRO`. Clang with a CMake PCH has `-include-pch` of a file that was never built. If a failure means "includes nothing", the header is reported as included by no source, and the push passes. Only sources with a missing file are asked again.
- **Change:** clean the command as `_for_clang()` does, and drop `-Werror` and `-M*`. A failed source counts as `missing` and is asked again after making. If it fails then, end with 1 and show the compiler's message.

### 4. A header outside the repository refuses every push
- **Place:** design §4; `forgotten()`.
- **Problem (tried):** `git ls-files --others --exclude-standard -- /etc/debian_version` ends with 128, "is outside repository". `_Git._names` turns that into a `ToolError`. `-MM` names every header from a non-system `-I`, such as `/opt/sdk/include` or a sibling folder.
- **Change:** `forgotten()` asks only about paths inside the repository. Add this case to task 1.3.

### 5. A preset can still make warnings errors
- **Place:** design §5: only `-G Ninja` and `CMAKE_UNITY_BUILD=OFF` win over the preset. This breaks "Build of the hook".
- **Example:** the preset `strict-gcc` sets `CMAKE_COMPILE_WARNING_AS_ERROR=ON`, which is likely for that name. A generator program has a warning, and the push is refused.
- **Change:** `CMAKE_COMPILE_WARNING_AS_ERROR=OFF` wins over the preset as well. See finding 14 for how.

### 6. `CMAKE_AUTOGEN_ORIGIN_DEPENDS=OFF` changes what a project may rely on
- **Place:** design §5.
- **Problem (thought, from CMake's documentation of the property):** `<target>_autogen` no longer gets the target's dependencies. A project whose moc input needs a header from a linked library or from `add_dependencies()` builds with `build` and `check`. In the hook, moc can run before that header exists, or ignore it silently. The result is a flaky or permanent refusal.
- **Change:** leave the default ON. The price is the measured 32 instead of 12 compiles, once per new folder. Or keep OFF and let the second try configure without it.

### 7. The order phony does not cover all that a source needs
- **Place:** design §5 and §7.
- **Problem (thought):** a header made by a custom command and named only in `OBJECT_DEPENDS` of a source belongs to that object's edge, not to the target's order phony. clang says "file not found". Making did not fail, so there is no second try, and every later push of this source is refused.
- **Change:** when a looked-at source still misses a file after the phony (from `-MM -MG`), build its object file with Ninja, then look. This also covers a changed internal name in part. Allow it in "Build of the hook" and add a test project. The Risks say the tool locks the CMake version, but the group `dev` of a project can name another one.

### 8. The second try cannot live inside `make_for()`
- **Place:** plan, `HookBuild`; design §5 says "everything from configuring on runs once more".
- **Problem (read):** after emptying, the entries, the includers and the copy that the caller holds are stale. A failure in `configure()` needs the same handling.
- **Change:** `HookBuild.run(step: Callable[[Build], T]) -> T` configures and calls `step` (questions, making, look). On a `ToolError` of configuring or making in a reused folder it empties and does both again. B2 owns it.

### 9. Errors of clang in a reused folder can refuse for ever
- **Place:** design §5; decision D07.
- **Problem (thought):** a stale generated header, say a `config.h` that moved into `src/`, stays first on the include path. Configuring and making succeed, so no second try follows.
- **Change:** also try an empty folder once after an error of clang in a reused one. This needs one more sentence in "Build that is used again". At least, the refusal must say that removing `build/pre-push` can help.

### 10. A run killed while emptying can leave a folder that is reused
- **Place:** design §5; `check_folders.py:400` (`_remove_all` puts only the record last).
- **Problem (read):** the second try empties a folder whose text equals the current one. A kill in the middle can leave `devflow4qt-pre-push.txt` and half of `_deps` or the autogen folders.
- **Change:** remove the text file first, before any emptying, and write it atomically.

### 11. `HeaderFilterRegex` in Python can drop a header silently in effect
- **Place:** design §6; requirement "Files that are not looked at".
- **Problem (thought):** the regex also decides which source is chosen. clang-tidy matches the name as clang spells it (with `..` or a linked folder), not the resolved path. LLVM and Python also differ: `\d` is a literal `d` in LLVM. A wrong "no" means the header is never looked at.
- **Also:** `ExcludeHeaderFilterRegex` is ignored. Such a header counts as looked at although clang-tidy hides its findings, against "by its settings".
- **Change:** use the regex only to prefer a source. If none passes but one includes the header, look through it anyway, and report the regex as a notice only. Match the path as `-MM` prints it. Read the exclude expression too.

### 12. The header search runs before anything is made
- **Place:** design §1, step 6.
- **Problem:** a source that is looked at anyway includes `a.h` only through a generated `bridge.h`. In a new folder a source of group 3 wins, in a reused folder the group 1 source. This breaks "one that is looked at anyway" and "always the same".
- **Change:** first make what the changed sources need, then search.

### 13. Two requirements contradict each other (from the last corrections)
- **Place:** "Build of the hook" against "Headers of a push"; design §6.
- **Problem:** the first builds nothing but what the targets of looked-at sources need. The second needs what all sources need before it says that no source includes a header.
- **Change:** add to the first: "and, before it says that no source includes a header, what the other targets need".

### 14. The plan cannot be built as divided
- **Settings that must win (read):** `plan_new` cannot force `-G` or override a preset value, and nobody owns `cmake_commands.py`. Smallest change: B2 appends `-G Ninja` and the two `-D` to `plan.command.args`, and sets `plan.program` to Ninja. A preset with Ninja Multi-Config is refused earlier in `plan_new`, so test that case.
- **`carry_out()` (read, `build.py:433-451`):** an empty `targets()` builds everything. Do not use `Steps`. Cut it into `configure(plan, lock, output) -> Model` and `build(plan, targets)`, with no build call for an empty list. The hook builds up to twice, and `make()` stays as it is.
- **`hooking.py`:** A2 and C2 both write it in wave 2, against "nobody touches a file of another task", and C2 comes "after 2.1". Give C2 a new `hook_look.py` with a signature fixed now.
- **Task 2.3 is too large:** split it into (a) sources and findings, (b) headers, (c) files not in the commit and the end comparison.

## Minor

15. **Settings of the chosen source** (requirement gap): an untracked, not ignored `.clang-tidy` above an includer in another folder decides the checks for a changed header. Look for forgotten settings for every looked-at source, not only for changed files.
16. **By hand** (design §3): `ls-files --others` without `.gitignore` lists what builds made below `build/`. All of it "counts with all lines". Take `build/` out, as `files_that_count()` does.
17. **Old tip** (design §2; thought): `PRE_COMMIT_REMOTE_BRANCH` is, as I know pre-commit, a full ref (`refs/heads/x`). Strip it, or the old tip is never found and a test with a short name still passes. A missing `@{push}` must not be an error.
18. **Hidden changes:** `assume-unchanged` and `skip-worktree` files differ without showing in `status`. Check `git ls-files -v` for them, or name the limit in the help.
19. **`ignore_of_caller()`** (`process.py:189`, read) replaces what it recorded before. A second call by `ignore_hiding_variables()` loses the `GIT_*` names. Merge them, or call it once.
20. **The copy that replaces another** (`write_copy(replaces=True)`): refuse when `devflow4qt-clang-tidy` is a link, or the rename writes into its target.
21. **C++20 with GCC 14 (not tried, check it):** module scanning can put `-fmodule-mapper` files into the commands, which do not exist before a build. If so, default `CMAKE_CXX_SCAN_FOR_MODULES=OFF`.

## The questions

**1. Requirements that are broken or open.** I found no other breaks by reading.

| Requirement | Findings |
|---|---|
| Hook for a push ("nothing in the repository": `git diff` can refresh the index) | 1 (`--no-optional-locks`) |
| Lines of a push | 1, 17 |
| Work tree of the pushed commit | 18 |
| Files that are not in the commit | 4, 15 |
| Sources of a push, Generated header | 6, 7 |
| Headers of a push | 3, 12, 13 |
| Files that are not looked at | 3, 11 |
| Build of the hook | 5, 13 |
| Build that is used again | 2, 9, 10 |

**2. Lines of a push.** Wrong success: findings 1 (submodule, relative, `T`) and 17 (wrong refusal). Lines of others: `interHunkContext` and finding 17. A moved file is consistent with the requirement, also one moved in from outside the project. The boundary and intersection rule gave me no new history beyond the limits that D03 already accepts.

**3. Build folder.** See 2, 8, 9, 10. I found no new way to lose a user's file apart from the far-fetched case in 20. The lock covers two runs.

**4. Making what sources need.** See 3, 6, 7, 21. The smallest cut is in 14.

**5. What counts.** See 11 and 15. The rule for notes and errors of clang matches the requirement. One source per header can miss code under another target's `#ifdef`, which D05 accepts.

**6. Tasks and plan.** See 8 and 14.

**7. Simpler and just as safe.**
- One `git diff --raw -p` instead of two questions and the order assumption (1).
- No cache in a reused folder, instead of trusting the text to cover what the cache holds (2).
- Drop `CMAKE_AUTOGEN_ORIGIN_DEPENDS=OFF` (6).
- `HeaderFilterRegex` only as a preference and a notice (11).
