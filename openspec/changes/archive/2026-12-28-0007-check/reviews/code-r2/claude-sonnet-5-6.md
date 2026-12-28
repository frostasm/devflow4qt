---
reviewer: claude-code:claude-sonnet-5-6:high
date: '2026-12-28'
commits: 39b5fbd4b2c9e5da171acc9a2d43c966ad314ec0
---

# Second review of `devflow4qt check`

**Result: I found no critical or important problem, and six minor ones.** All accepted findings of the first review are corrected, except that the "one command" rule (M1) is corrected only in part.

**This review is by reading only.** The allowed commands include no `uv`, `python` or `pytest`, so I skipped the Setup section. I ran no test, did not start the tool and pasted no printed command. The example outputs below are what the code should print. I changed nothing. I started at 02:00:42 UTC and finished within the limit.

## 1. Accepted findings of the first review

"sonnet" and "astra" are the two reports in `reviews/code-r1/`.

| Finding | Subject | Verdict |
|---|---|---|
| astra C1 | inner repository hides files of an outer one | corrected; finding B is a side effect |
| astra C2, sonnet 4 | copy for clang-tidy follows a link | corrected |
| astra C6, sonnet 6 | toolchain file or compiler of the caller removed | corrected for the named variables; see finding F |
| sonnet 1, astra I8 | `-w` | corrected, both in the line of `build` and in the copy |
| sonnet 2 | undefined-behavior sanitizer missing without a word | corrected |
| astra I16, sonnet 3 | pasted retry of tests takes the shell's filters | corrected |
| astra I6, sonnet 5 | `GTEST_REPEAT` and sharding variables | corrected |
| astra I2 | dry run ignores known needed paths | corrected for `-D` and the caller's variables; preset values cannot be known without CMake |
| astra I9 | findings below `build/` dropped | corrected |
| astra I10 | preset variables not given to clang-tidy | corrected |
| astra I11 | clang-tidy without compile commands passes | corrected |
| astra M1 | two commands on the last line | **in part**, finding A |
| sonnet 7–11 | "nothing compiled", folder of retry lines, "were checked", status after emptying, sentence | corrected |
| astra M2–M5, sonnet 13, 14 | needless names, repeated lookup, test variables, tests that depend on timing, plurals | corrected, as far as reading shows |

## Findings

### A. Minor: the last line can still have two commands, and the second one fails again
`src/devflow4qt/testing.py:486-490`, `check_builds.py:407` and `:454`, `checking.py:429`

`_no_test` puts `devflow4qt check … -DBUILD_TESTING=ON` into its message. For a named `test` or `asan`, the whole message becomes the outcome's text with no short `reason`, so `finish()` copies it into the last line and adds its own command.

**Example:** `devflow4qt check test -DBUILD_TESTING=OFF` in a project with `include(CTest)` should end like this:

`…; test: there is no test …; switch it on: devflow4qt check -DBUILD_TESTING=ON test; to check again: devflow4qt check -DBUILD_TESTING=OFF test`

This breaks "one command of the tool" (requirement "Last line", design §6). A reader who takes the final command gets the same failure. `for_an_old_project` (`qt_choice.py:386-388`) puts a command into a step's error in the same way.

**Change:** give such outcomes a short `reason` for the last line, as `StepError` does, and add a test of `check` with `BUILD_TESTING` off. I found no such test.

### B. Minor: the printed git command for an outer repository does not show the failure
`src/devflow4qt/folder.py:370-377`, `check_folders.py:357`

The question now runs in the root of each repository, with a path counted from that root. `Command.text()` leaves out the folder.

**Example:** git refuses a repository one level above the project `demo`. The output shows `env … git --literal-pathspecs ls-files -z -- demo/build/check/asan`. Pasted in `demo`, as printed commands are meant to be, it looks for `demo/demo/build/check/asan` in the project's own repository. It should print nothing and end with 0.

Also, "or move that folder away" (`check_folders.py:359-360`) helps for only one run when an outer repository is the cause. The next run fills the folder again, and the run after that fails.

**Change:** put `-C <root>` into the command, so the line works from any folder. For an outer repository, name it in the message and drop "move that folder away".

### C. Minor: `README.md` gives the wrong exit status (the README is wrong)
`README.md:144` and `:151`

- Line 144 says that `check format build test asan` "ends with 2 when the project does not switch one on". For `test` and `asan` this shows only after configuring or building, so the status is **1**. The scenario "Named step without tests" and `checking.py:429` agree on 1. A CI that tests for 2 would miss it.
- Line 151 says the status is 0 only when a step passed "and none has failed". A step that could not run also prevents 0.

**Change:** "ends with an error (2 before the first step, or 1 when it shows only later)", and add "or could not run".

### D. Minor: the help leaves out "could not run" (the help is wrong)
`src/devflow4qt/checking.py:81-82`

"Only after a build that has failed, test, asan and clang-tidy do not run." They also do not run after a build that *could not run*, for example with no compiler. The tool reports these as different states. The old text, "has not passed", was right.

**Change:** "that has failed or could not run".

A smaller point at line 85: "Each run builds the project twice" is not true for `check format`, `check build` or a project without tests. "A full run" would be accurate.

### E. Minor: the `find … -delete` line deletes in whatever project it is pasted into
`src/devflow4qt/check_folders.py:285-288`

The path is relative, and nothing next to the line names the folder. The retry lines got ", in the folder X" after the first review, but this line, the destructive one, did not.

**Example:** in `~/other`, `devflow4qt check --project ~/demo --dry-run` prints `find build/check/asan -xdev -mindepth 1 … -delete`. Pasted there, it empties `~/other/build/check/asan` without any of the git, mount or ownership checks.

This follows the CLI rule that printed commands are for the project folder, so it is hardening rather than a broken requirement.

**Change:** print `str(folder.path)`, the absolute path, in the line.

### F. Minor: only some of CMake's variables protect a file the run needs
`src/devflow4qt/suggest.py:30-36`

The design (§3) promises the paths in the caller's variables "that CMake reads for a new build, such as `CMAKE_TOOLCHAIN_FILE` and `CC`". The list lacks `CMAKE_<LANG>_COMPILER_LAUNCHER`, `CMAKE_PROGRAM_PATH`, `CMAKE_INCLUDE_PATH`, `CMAKE_LIBRARY_PATH` and `<Package>_ROOT` / `<Package>_DIR` for packages other than Qt.

**Example:** `CMAKE_CXX_COMPILER_LAUNCHER=$PWD/build/check/asan/launch.sh devflow4qt check asan`, with a script you put into an earlier run's folder. The script is removed, and then the build cannot start it. The same path given with `-D` is refused and kept.

The harm is limited, because the file has to be inside a folder that the help says will be emptied.

**Change:** add these variables, or narrow the sentence in the design to the ones the code covers.

## The other questions

- **Files of the user (question 2):** apart from E and F, I found no new way to remove, empty or change anything outside what D17 allows. I read the git questions across several repositories, `needed_paths`, the exclusive creation of the clang-tidy copy, and the status during emptying. I did not repeat rejected findings.
- **A success that says nothing (question 3):** I found nothing new.
- **What a user reads (question 4):** see A to E. The `cmake` and `ctest` lines of the steps are relative to the project folder, as the CLI requirement says. The retry lines name that folder when you are elsewhere, and the clang-tidy lines use absolute paths.
- **`build`, `test`, `run`, `format` (question 5):** I found no unnamed change in words, status, order or time. `build`, `test` and `run` now withhold the `rm -rf` line in more cases: when an outer repository knows a file there or refuses to answer, or a caller's variable leads into the folder. The `build` requirement "Commands that remove a folder" covers this in general words.
- **Other differences (question 6):** besides C, D and F, design §6 says a left-out step's line "has only the reason". The line of `test` also has what switches it on (`check_builds.py:407`). The design sentence is wrong, because the scenario "Project without tests" needs `enable_testing()` in the output.
- **Tests (question 7):** I saw no new test that obviously depends on this computer or can fail by chance. The gaps are A (`BUILD_TESTING`) and B (the printed line for an outer repository is never pasted).
- **Simplification (question 8):** nothing that I think is worth a change.

## Not done

- Nothing was executed, so the timing and environment behavior of the tests is judged from the code alone.
- I did not read every new test. `test_checking_builds.py`, `test_checking_folders_run.py`, `test_checking_all.py`, `test_checking_format.py` and `test_analyzing.py` got little or no attention.
- The PICT table for `check` (`tests/test_check_rules.py`, `tests/data/check.*`) is not there, so there was nothing to review.
