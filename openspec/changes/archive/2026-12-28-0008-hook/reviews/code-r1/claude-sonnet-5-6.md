---
reviewer: claude-code:claude-sonnet-5-6:high
date: '2026-12-28'
commits: 36fc71de88a6c1ee9906463d0229fbb87491fd8f
---

# Review of `devflow4qt hook pre-push` (`main..HEAD`)

I found one critical issue (still to be confirmed by a trial), four important ones and a few minor ones. **Nothing was run**: your command list has neither `uv` nor `cmake`. Every finding comes from reading the code, and where it also rests on how git, CMake or clang behave, I say so. I changed nothing. I started at 06:28 UTC and finished well within the limit.

## Findings

### 1. Critical, if a trial confirms it: a project header in a precompiled header is reported clean (question 1)

**Where:** `src/devflow4qt/compile_commands.py:236` (`_for_clang`), `src/devflow4qt/hook_look.py:378`

**Problem:** CMake's `cmake_pch.hxx` contains `#pragma GCC system_header`. Clang treats everything included from such a file as a system header too. The copy of the commands keeps `-include …/cmake_pch.hxx`, and clang-tidy runs without `--system-headers`. So it drops every finding in those headers. Include guards stop a later `#include` in a source from undoing this.

**Example:**
- The project has `target_precompile_headers(app PRIVATE src/common.h)`, or a `pch.h` that includes `common.h`.
- A push adds a line with a finding to `common.h`.
- `-M` lists the header, so it is "looked at through" a source.
- Expected result: `no finding in the changed lines of 1 file`, exit status 0.

**Change:** For clang-tidy, point `-include` at a copy of `cmake_pch.hxx` without the pragma, and add a test with a finding in a project header listed there. The existing tests I searched use `<vector>` or look only at dependencies. `check` probably has the same gap already, but only the hook says that this header's new lines were looked at.

**Basis:** reading, plus my knowledge of CMake and clang. Please confirm it with a small project first.

### 2. Important: a header that no compiler can read passes (question 1)

**Where:** `src/devflow4qt/hook_look.py:285-298` and `:331-343`

**Problem:** If a push changes only a header and breaks its preprocessing, `-M` fails for every source that includes it. Those sources count as "unknown", no includer is found, and the push passes.

**Example:** add `#include "no_such.h"` (or an `#error`) to `a.h` and push only that. By the code, the output is a notice `…as far as that is known: the compiler cannot read a.cpp`, then `nothing was looked at; …`, exit status 0. The error is in a new line.

D19 accepts "could not be asked", and the rejected finding was answered with "a source that is looked at anyway is refused". That answer does not cover this case: the source is never looked at, and the changed header itself is the cause.

**Change:** when the compiler's message names a changed file, add that source to those clang-tidy looks at, or refuse the push.

### 3. Important: the `git stash` advice destroys an unfinished merge (questions 3 and 5)

**Where:** `src/devflow4qt/work_tree.py:140-144`

**Problem:** A merge that is resolved and staged but not committed shows as ordinary changes. The hook says `put your changes away with git stash, push again, and get them back with git stash pop --index`. `git stash` resets the work tree, which removes `MERGE_HEAD`, and `pop --index` does not bring it back.

**Example:** run `git merge main`, resolve, `git add`, then `git push`. After following the advice, the next commit is a plain commit with all of `main` squashed into it. Cherry-pick and revert lose their state the same way.

**Change:** check for `MERGE_HEAD`, `CHERRY_PICK_HEAD` and `REVERT_HEAD` first, and say "finish it (commit) and push again". `docs/goal.md` puts not losing the user's work first.

**Basis:** code path read; the effect of stash is from my knowledge of git.

### 4. Important: no second try when a kept folder cannot make what a header's includer needs (questions 4 and 7)

**Where:** `src/devflow4qt/hook_build.py:307-313` and `:226-231`

**Problem:** `make_for(is_needed=False)` swallows `NotMadeError`. The folder is not emptied, the header is left out, the push passes, and the mark is written again.

**Example:** a custom command does `mkdir gen` without `-p`. The first push works. A later push changes its input and a header that only a source using the generated file includes. In the kept folder `mkdir` fails, so nothing looks at the header. A new folder would look at it. Later header-only pushes stay like this.

The requirement "Build that is used again" and design 5 say that a file that cannot be made empties the folder and leads to one more try. Design 6 covers only "refuses nothing", and the code follows that alone.

**Change:** if a header is left without a source, some source's files could not be made, and `made.is_used_again` is true, raise `NotMadeError`. A target that can never be built then costs one rebuild for such a push, but hides nothing.

### 5. Important: a tracked file that configuring writes blocks every push (question 2)

**Where:** `src/devflow4qt/hooking.py:242-243`, `src/devflow4qt/work_tree.py:140-144`

**Problem:** The comparison at the end cannot tell the user's edits from the build's.

**Example:** `configure_file(version.h.in ${CMAKE_SOURCE_DIR}/version.h)`, where `version.h` is committed and its content depends on the build. The hook ends with `version.h is not as in the pushed commit, so the result is not for the pushed commit; put your changes away with git stash, push again…`. The next run writes the file again and gives the same line.

**Change:** at the end, say that the file changed while the hook ran, and that if the project writes it when configuring or building, it should not be in git (or should be written into the build folder).

### 6. Minor: the `git switch` command fails for a branch of another worktree (questions 2 and 5)

**Where:** `src/devflow4qt/work_tree.py:115-119`

**Example:** `git push origin feat` from the main folder while `feat` is checked out in `../wt`. The hook says `switch to it first with git switch feat`, and git answers that the branch is already used by a worktree.

**Change:** ask `git worktree list --porcelain`, and say "push from `../wt`".

### 7. Minor: a `.clang-tidy` of a nested repository or worktree refuses the push (question 2)

**Where:** `src/devflow4qt/work_tree.py:95-97` and `:180-188`

**Example:** an untracked, not ignored clone `third_party/x/`, or a worktree inside the project, has a `.clang-tidy`. The push is refused, although these settings count for no file of the project. "Add it to git" cannot work for a file in another repository.

**Change:** leave nested repositories out of `check_settings_known`.

### 8. Minor: the help does not say how to switch the check on (question 5)

**Where:** `src/devflow4qt/hooking.py:49-155`

- A reader who follows "To switch it on for a project" gets a hook that passes everything when there is no `.clang-tidy`. **Change:** add "clang-tidy looks at nothing without a `.clang-tidy`; the line `Checks: 'bugprone-*'` in one at the root is enough".
- "The hook does not see" omits code outside the project folder. With `--project app`, a change in `../common`, which `app` compiles, is not looked at. **Change:** add it to that list.
- The README shows `devflow4qt hook pre-push` in its table without saying that a user with only prek does not have that command. **Change:** add the `prek run` line.

### 9. Minor: the help promises more than the untracked-file check does (question 7)

**Where:** `src/devflow4qt/hooking.py:101` and `:355-362`

The help says "a file that was used is new, and neither in git nor ignored". Only `.clang-tidy` files, sources of the build and included headers are checked. A forgotten `form.ui`, `.qrc` or `cmake/x.cmake` passes. The code matches the requirement, so **the help is wrong**. **Change:** name those three kinds.

### 10. Minor: an untracked file replaces the line about the findings (question 7)

**Where:** `src/devflow4qt/hooking.py:242-246`

`_check_used_known` raises before `looked.end`. After a run with findings, the last line names only the untracked file, not the findings or the branch. The requirement says the last line names the branch or commit. **Change:** append the findings line to that message.

## Tests (question 8)

- I saw no test for findings 1, 3 or 4. For finding 4, `tests/test_hook_build.py:655` checks that a failure for a candidate refuses nothing, but in one run only.
- `tests/test_hook_build.py:81` looks for `clang++-20` and `-18` only, while `tests/test_includers.py:26` also takes `clang++`. A computer with only plain `clang++` silently skips the former. **Change:** use one shared lookup.
- The short-limit tests I read expect a timeout against `sleep 60`, so a busy computer should not make them fail.

## Other questions

- **Question 3:** apart from finding 3, I found nothing. The git variables are removed before CMake runs, the index is copied before comparing with the work tree, and the mark is removed first.
- **Question 4:** apart from finding 4, I found nothing. I suspected that the kept `CMakeFiles/` could hold an old compiler, but the trial in `facts-2.md` §9 shows it is detected anew.
- **Question 6:** I found no difference in words, status or order for `check`, `build`, `test`, `run` or `format` beyond the intended ones.
- **Question 9:** only small things. `_NO_CHECKS` is defined in both `analyzing.py` and `hook_look.py`, and `hooking.py` imports `JOBS` and `how_many_at_once` from the module of `check`. Both would fit in `looking.py`.

## Not done

- No tests, tool runs or trials, so no finding is reproduced. Findings 1 and 3 are the ones to try first.
- I read the new modules in full except `.pre-commit-hooks.yaml`, which I saw as a diff. Of the changed modules I read mostly the diffs. I read the tests only in parts and did not review `tests/test_runners.py`.
- I did not read the older review reports beyond searching them and their verdicts.
