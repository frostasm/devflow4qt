---
reviewer: claude-code:claude-opus-5-6:high
date: '2026-12-27'
commits: a416bce8458b7c2bce66d54e2848caaaf811defa
---

# Second review of the design and the tasks of `devflow4qt check`

**Verdict:** most corrections are right and fit the code. The single lock, the plan made before emptying, and removing variables from the tool's own environment are sound. Two points must change before the code: the rule for a project with another path (C1) and the sanitizer check on test programs (C2). Five more are important.

**Tried:** nothing was run. The allowed commands include neither CMake, CTest nor clang-tidy.
- **Read** means it follows from the texts or code of this commit, or from the CMake 3.28 modules on this computer.
- **Thought** means my knowledge of CTest or clang; try these first.

## Critical

### C1. The rule for "another path" lets `check` empty folders that it did not make
- **Place:** design 3, third point ("or the folder is in this project, links resolved, and the project had another path").
- **Problem (read):** this second half does not say that the recorded folder has to be `build/check/<name>` of the recorded project. It also does not ask whether the recorded project is still another, living one.
- **Example 1:** a project was built in `/old` and renamed to `/new`, and somebody copied `build/dev` to `build/check/asan`. The record names `/old` and `/old/build/dev`. The folder is in this project, and the project had another path, so it is emptied. The scenario "Build of somebody else at this place" wants 2.
- **Example 2:** `/wt1/build` is a link to `/wt2/build`. `check` ran in `/wt1`, then runs in `/wt2`. The folder is inside `/wt2`, and the record names `/wt1`, so the builds of the first work tree are emptied. The scenario "Folder that two projects share" passes only when the shared folder is outside both.
- **Text:** "The recorded folder has to be `build/check/<name>` of the recorded project, as the paths are written. When the recorded folder still leads to this very folder, the recorded project has to be this one (`samefile`). Otherwise this folder has to be in this project, links resolved."
- This still accepts a container, a moved project and a copied checkout. Add both examples to task 2.1.

### C2. `asan` can pass although no program of a test has the sanitizer
- **Place:** design 2, "The sanitizer for addresses…"; `testing.py:208-211` and `313-315`.
- **Problem:**
  - Thought: CTest leaves `command` out of its JSON while the program of a test does not exist. In `check` the folder is always new, so this holds for every `add_test(NAME t COMMAND app)` at the question before the build.
  - Read: `_tests_after_building()` returns that same list again when the test files are unchanged. `test_test_choice.py:568` fixes this behavior.
  - So there are no words to compare, and the rule never applies.
- **Example:** scenario "Flags of the project", second part. `CMAKE_CXX_FLAGS` is `-Wall`, and a C library keeps the flags. One target has the sanitizer, no program of a test is known, and the step passes. The scenario wants 1.
- **Text:** "Before the build only 'no target has it' ends the step. The commands of the tests are looked at after the build, from a new question to CTest, before one runs."
- **Try first:** `ctest --show-only=json-v1` in a folder that is configured but not built. If `command` is there, this finding falls. The first review named it (gpt I4), and the design does not answer it.

## Important

### I1. The Qt of a `dev` that plain CMake has made is lost
- **Place:** design 2, "The Qt of `dev`" ("the record in it has the Qt").
- **Problem (read):** a `build/dev` made only by plain CMake or an editor has no record. The design then gives `check` whatever Qt CMake finds. The requirement says it gets the Qt of `dev` "when there is one that was made at this place", and `openspec/specs/build/spec.md:297` treats such a folder as one that keeps its Qt.
- **Example:** Qt Creator has configured `build/dev` with 6.8.3. `check` builds with 6.4.2 of the system, which is the case that D07 wants to prevent.
- **Text:** "When `find_owner()` says `OURS`, the Qt is that of `Found.qt`, from the record or else from the cache."
- **Also:** `choose_build("dev")` prints "choose a preset with --preset" when the project has presets but none called `dev` (`build_choice.py:122`). `check` has no `--preset`, so this question must be silent.

### I2. The printed lines lack `CCACHE_DISABLE=1`
- **Place:** design 2, "The variables that do not count…".
- **Problem (read):** `process.py` remembers only the removed names, and `text()` prints only `env -u`. The variable that is set is not printed, although `cli` "Printed commands" demands it.
- **Example:** a project sets ccache as compiler launcher. `build` fails for a warning, and the user pastes the command that goes on building without a correction. ccache answers from its store, and the command ends with 0 (the case in `docs/todo.md`).
- **Text:** "`process.py` remembers what was removed and what was set, and `text()` prints both: `env -u CXXFLAGS CCACHE_DISABLE=1 …`."

### I3. Two kinds of warnings without a place still fail a clean project
- **Place:** design 5, "changed in four ways".
- **Problem (thought):** clang has two more warnings about the command line, `-Wignored-optimization-argument` and `-Wunused-command-line-argument`. They do not contain "unknown argument", so the question misses them. `--warnings-as-errors=*` turns them into errors without a place, and "a status that no line explains" fails the step.
- **Example:** a project compiles with `-fno-gcse` or `-static-libgcc`.
- **Change:** also add `-Wno-ignored-optimization-argument -Wno-unused-command-line-argument` at the end. The first review proposed all four options, and `verdicts.yaml` does not say why two are missing.

### I4. The printed `find` line removes the proof that the tool needs
- **Place:** design 3, last point.
- **Problem (read):** the line also deletes `devflow4qt-info.txt`, in any order.
- **Example:** an agent pastes the lines of `check` or of its dry run. Plain CMake then fills the folder without a record, and every later `check` ends with 2. The same happens when somebody stops `find` in the middle.
- **Text:** "`find FOLDER -xdev -mindepth 1 ! -path FOLDER/devflow4qt-info.txt -delete`".
- In a fresh clone the pasted lines still make a folder without a record. The message of this refusal therefore has to say what helps: look into the folder, then move it away or remove it.

### I5. Tasks of the same group change the same files
| Group | Tasks | Common file (read) | Change |
|---|---|---|---|
| 1 | 1.1, 1.2 | `build.py` (`_building()` calls `quiet_options()`, line 622) and `build_choice.py` (1.2 needs the new fields of `Build`) | one implementer, 1.1 before 1.2 |
| 1 | 1.4 | also needs `formatters.py`, `clang_format.py`, `gersemi.py` and `test_formatters.py`, which it does not name | name them; no conflict with 1.5 as long as 1.5 leaves `formatters.py` alone |
| 2 | 2.1, 2.2 | `check_folders.py`; 2.2 breaks code that 2.1 has to write first | 2.2 after 2.1, same person |
| 2 | 2.5, 2.6 | no common file, but each needs data of the other | agree first: 2.6 returns the refused options, 2.5 takes them as an argument |
| 3 | 3.2, 3.3, 3.4 | `check_builds.py` | one implementer, in this order |
| 3 | 3.5, 3.6 | `analyzing.py` | one implementer |
| 3 | 3.1, 3.7, 3.8, 3.9 | `checking.py` | 3.1 lists all five steps with stand-ins; 3.7 to 3.9 come last |

- **Missing files:** 2.1 also needs `record.py` (reading through an open folder), `suggest.py` (`_paths()` is private) and `folder.py` (an answer of git that tells "missing" from "refused"). 2.7 needs `sources.py` (`_Git` is private).
- **Names of tests:** `tests/test_check*.py` already belong to `scripts/check.py`. Use `test_checking_*.py`, one file for each task.

**Order for three implementers:**
1. A: 1.1, 1.2. B: 1.3, 1.7, 1.6. C: 1.4, 1.5.
2. A: 2.3, 2.4. B: 2.1, 2.2. C: 2.5, 2.6, 2.7.
3. 3.1 alone, then A: 3.2 to 3.4 and C: 3.5, 3.6, while B prepares 4.1 and 4.2. Then 3.7 to 3.9.

## Minor

- **M1. Refused options, requirement against design.** The requirement says that an option clang refuses SHALL NOT fail the step. The design asks only about `-f…` and `-m…`, and everything else fails it. Write "an option `-f…` or `-m…`" into the requirement.
- **M2. A notice with thousands of names.** With GCC 14, C++20 and scanning for modules, CMake gives each source its own `-fmodule-mapper=FILE` (read in `GNU-CXX.cmake:87`; that clang refuses it is thought). Name options without their value, each once, at most ten.
- **M3. A crash can be "explained".** Only status 1 may be explained by lines of findings. A signal or any other status always fails the step.
- **M4. Messages written for a folder that stays.** `report_lacking_checks()` says "only a new build folder gets them", and `name_other_qts()` offers `rm -rf build/check/…` (`sanitizers.py:79`, `qt_ways.py:170`). Both are wrong advice for `check`, so its builds need their own text or none.
- **M5. "also when they have an empty value"** can be read both ways, and `_settings()` treats an empty value as none today. Say: "an empty value of `-D` or a preset counts as set".
- **M6. No `/proc/self/mountinfo`.** On a system without it, the design does not say what happens. I would refuse to empty a folder that is not empty.

## Answers to the questions

**1. The corrections**
- **State after a kill:** I found none in which a folder of `check` has files but no record. `_kept_new()` writes the record before `request_model()` and CMake, each replacement is atomic, and `is_leftover()` knows the rest of a killed write. Only the pasted `find` line leads there (I4).
- **One lock:** it fits `Ready.lock` and the keepers. `locked()` also makes the build folder today, so `check_folders.py` has to do that. After SIGKILL, clang-tidy has no keeper and no time limit, so the lock lasts until it ends by itself. That keeps the promise, but the message should say so.
- **Open folders:** right, apart from the rule in C1.
- **Variables:** no reader of `os.environ` breaks. `sanitizer_variables()`, `_parts_of_values()` and `sanitizer_options()` all see the cleaned state. `env -u X X=value` stays right, because `text()` prints removals first. The remembered names are state of the module, so tests in one process have to reset them.
- **The plan:** one thing can go out of date. A preset file of the project can include a `CMakePresets.json` that an earlier build wrote into the folder, as Conan does (`folder.py:298`). Emptying removes it, and the step then fails with the message of CMake. That is honest and rare; one line in "Risks" is enough.

**2. The analyzer**
- A clean project can fail through I3. A false success is possible through M3.
- `--line-filter` is enough when it gets the full names as clang-tidy prints them, not only the last part. One gap (thought): for a finding inside a macro of another macro, the printed file can differ from the one that the filter compares. Try one such case.

**3. Agreement of the texts**
- They differ in I1 and M1.
- The design cannot pass "Flags of the project" (C2), nor the two variants in C1.

**4. Tasks:** see I5.

**5. What is still too much**
- `-k` for Make. The tool brings Ninja, and only a preset or a caller's variable leads to Make. The requirement would then promise this only for Ninja.
- Removing the binary precompiled header of clang. It matters only when the project itself is built with clang and uses such a header. The step would otherwise fail with a clear message.

I would keep everything else.

## Not done
- I did not check each scenario for a test that can be written in a container.
- No file, commit or git state was changed.
