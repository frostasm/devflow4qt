---
reviewer: claude-code:claude-opus-5-6:high
date: '2026-12-27'
commits: 744cb7ef8bfd0bc0f6bca8c98169abb032d5af28
---

I've read the requirements, the design, the tasks and the code, and I'm now writing the report. It follows here.

# Review of the design and the tasks of `devflow4qt check`

**Verdict:** the structure is right, but I would not start group 2 yet. One rule can empty a build that no `check` has made (C1), and a dry run can print a delete command for files of somebody else (C2). The lock does not cover programs that outlive a killed run (I1). `make()` needs a cut that the design does not name (I2).

**What I tried:** nothing was run. The allowed commands include neither CMake nor clang-tidy.
- "Read" means that it follows from the texts or the code of this commit.
- "Thought" means my knowledge of CMake or clang, which you should try first.

## 1. Critical

### C1. A folder that no `check` has made can be emptied
- **Place:** design 3, "A folder may be emptied when…"; `folder.py:110-117`.
- **Problem (read):** `find_owner()` returns `MOVED` when the home is this project **or** when the relative place is the same. The design accepts every `MOVED` folder inside the project. It also returns `OURS` by the cache alone, without a record.
- **Example 1:** `cp -r build/release build/check/strict-gcc`, or `mv` instead of `cp`. The cache names this project and another place, so the folder counts as `MOVED` and is emptied.
- **Example 2:** plain `cmake -B build/check/asan`. The folder counts as `OURS`, although it has no record.
- **Against:** "only those that a `check` of this project has made there", and point 1 of `docs/goal.md`.
- **Text:** "A folder may be emptied when it is `UNUSED`, or when it has a record whose folder stands to its project as this folder stands to this project. When the recorded path is not this folder, links resolved, this folder also has to be in the project, links resolved. When it is this folder, the recorded project has to be this one. A cache without a record is no proof."
- The record is always enough: `_kept_new()` writes it before CMake starts, and emptying removes it last.
- Say `UNUSED` and not "empty": a killed write leaves `devflow4qt-info.txt.<hex>`, which `_is_unused()` already ignores.

### C2. The dry run can print a line that deletes files of somebody else
- **Place:** design 1, "A dry run leaves out 5, 6 and 8", with the line `find FOLDER -mindepth 1 -delete` of design 3.
- **Example (read):** a user has put files into `build/check/asan`, in which no build was. The real run ends with 2. The dry run does not look, prints the `find` line on standard output, and ends with 0. Whoever pastes it loses the files.
- **Against:** the modified requirement "Commands that remove a folder" shows such a line only for a proven build.
- **Text:** "A dry run asks the same questions about the folders, without the lock, and ends with 2 as a real run does. It prints the `find` line only for a folder that a real run would empty and that is not empty."
- I would also add `-xdev` to the line, against a mount that appears later.

## 2. Important

### I1. After a kill, the lock is free while programs are still running
- **Place:** design 3, first point; design 5, "`at_once()`"; `process.py:390`, `process.py:538`.
- **Problem (read):** a keeper gets exactly one lock, that of the build folder. The lock of `build/check` is held only by the tool itself.
- **Example 1:** the tool gets SIGKILL during `build`. The keeper may need up to 30 seconds to end Ninja. A second `check` gets the lock of `build/check` at once and empties the folder while Ninja writes into it. Only later does `make()` find the inner lock taken.
- **Example 2:** the tool gets SIGKILL during `clang-tidy`. `ask_bytes()` starts programs without a keeper and without a lock, so they run on, and a second `check` starts beside them.
- **Against:** "until its last program has ended".
- **Smallest change:**
  - `check` hands its own open lock to `make()`, which then does not lock the build folder. All keepers and the question to CTest hold it through `Ready.lock`.
  - `ask_bytes()` gets the same descriptor for clang-tidy in `pass_fds`.
- This is also simpler: one lock, and one notice instead of three on a disk without locks.
- `_lock()` says "the folder … is in use by another run". `check` needs its own text, "a `check` is running".

### I2. `make()` has to be cut in three, not called twice
- **Place:** design 1.4, design 2, "Risks"; `build.py:318-387`.
- **Problems with a separate look (read):**
  - Every notice before configuring comes twice, and CMake is asked about each preset twice.
  - `check_place()` refuses everything below `build/check`.
  - `look_into()` reads the old folder, not an empty one.
- **Proposal:**
  1. `choose()`: programs, `check_cmake`, build, names of a Qt (lines 318-331).
  2. `decide(found)`: failed runs, retry, kept Qt, the configure command (lines 334-354).
  3. `carry_out(plan, lock)`: the rest.
- `build` calls all three behind its lock. `check` calls 1 and 2 before emptying, with `Found(Content.NEW, {}, None)`, keeps the plan, and calls 3 in the step.
- The two halves then cannot drift apart, and the first risk disappears.
- `decide()` should also refuse a preset with `Ninja Multi-Config` by `first_configuration()`. A real run sees it only after configuring.
- `strict-gcc` must not enter `_BUILD_TYPES`, or `devflow4qt build --preset strict-gcc` becomes a build of the tool.

### I3. `Arguments` of `check` breaks the choice of tests and the offered commands
- **Place:** design 2 and 6; `build.py:318`, `testing.py:222`, `testing.py:329`, `testing_result.py:157`.
- **Examples (read):**
  - `check test asan` gives `names = ["test", "asan"]`. `_Steps` takes these for names of tests and says that no test has them.
  - After a failed test, `_tests_failed()` offers `devflow4qt check parser`. `parser` is no step, so the status is 2.
  - `make()` needs `arguments.preset`. If `check` sets it to `strict-gcc`, every offered command has `--preset strict-gcc`, which `check` does not accept.
- **Text:** "`make()` gets the name of the build apart from `Arguments`. `_Steps` gets the chosen tests apart from the steps. The text after failed tests gets its command from a function that the command brings along." Add `testing_result.py` to the modules and to task 2.5.

### I4. The rule about variables is broken by existing code, in both directions
- **Place:** design 2, "The variables that do not count…".
- **Too little (read):** `sanitizer_variables()` puts the caller's `CXXFLAGS` in front of its own flags (`sanitizers.py:60`). With `CXXFLAGS=-w` the caller's value reaches `asan`.
- **Too much (read):** in `build_command()` the variables of the command win over the preset (`cmake_commands.py:117`). A removal passed there also removes `ASAN_OPTIONS=suppressions=…` that the preset itself sets, and a test then fails falsely.
- **Text:** "The removals lie below the variables of the preset: removals, then preset, then those of the step. `sanitizer_variables()` gets the variables that count instead of reading `os.environ`."
- **Test:** a preset `asan` that sets `ASAN_OPTIONS` itself while the caller sets it too.

### I5. The Qt of `dev` is not one choice for the whole run
- **Place:** design 2, "The Qt of `dev`".
- **Per build (read):** a preset `asan` names Qt 6.10.1, and `dev` has 6.8.3. As a choice of the run, both are direct names, and `expected_qts()` ends with 2. The requirement gives this build the Qt of its preset.
- **Moved folder (read):** in a container, `build/dev` of the host is `MOVED`, and `look_into()` raises with status 2. If the Qt is read from it all the same, it is gone there, which is 2 again. The scenario "Project with two paths" wants all steps to run.
- **Not a demand (read):** `check -DWITH_GUI=OFF` in a project that then needs no Qt. A direct name makes `check_taken()` refuse with 1 and advise to "name one that it accepts, or none", although the user named none.
- **Text:** "After the preset is known, a build for which nothing names a Qt gets that of `dev`. A folder that is not `OURS` has none, also a moved one. When CMake then takes no Qt at all, that is no error."
- `kept_qt()` is not needed. `Found.qt` and `qt_at()` are enough, and they avoid advice about removing `build/dev`.

### I6. `look()` of `format` hides three moments and one result
- **Place:** design 4 against design 1.2, 1.4 and 1.7; `formatting.py:118-134`, `sources.py:124-136`.
- **Order (read):** `look()` selects, checks the settings and formats in one call. The order needs these at three moments. Gersemi's temporary folder and the settings that `ClangFormat` remembers must live from 1.4 to 1.7.
- **Nothing to look at (read):**
  - `select()` raises status 2 for "no settings" and "no repository". An unnamed step has to be left out instead.
  - When all settings have `DisableFormat: true`, `format` ends as a success. The step has looked at nothing, so it must not be "passed".
- **Without git (read):** `take_folders()` raises status 3 before it looks for settings. A project without any `.clang-format` then ends with 3 on a computer without git. The requirement says 3 only "when a step has settings".
- **Text:** "An object with `select()`, `check()` and `format()`. Its result says how many files were looked at; none means left out. A named step ends with 2 when `check()` shows this, and fails when only formatting does. Without git, the folder of the project is searched for settings files by their names." The same holds for `clang-tidy`.

### I7. "Nothing to look at" in `clang-tidy` can hide a missing answer
- **Place:** design 5; design 2, "A preset wins".
- **Example 1 (thought):** a preset or the project sets `CMAKE_EXPORT_COMPILE_COMMANDS` to `OFF`. There is no `compile_commands.json`, every source is without a command, and the step is left out with status 0.
- **Example 2 (thought):** the project is reached through a link. The tool uses the resolved path (read: `project.py`, `sources.py:121`), but CMake may take the path in `PWD`. Then either no entry fits a source, or the header filter `^PROJECT/` fits no header, and findings in headers get lost.
- **Text:** "Without the file the step fails and names the variable. Entries are compared with links resolved. The filter begins with `CMAKE_HOME_DIRECTORY` of the cache and with the resolved path."

### I8. `--warnings-as-errors=*` turns warnings about the command line into errors
- **Place:** design 5, "An option that clang does not know".
- **Problem (thought):** clang says "unknown argument" for `-fno-canonical-system-headers`, but "unknown warning option" for `-Wduplicated-cond` or `-Wno-maybe-uninitialized`, as a warning without a place. The design looks only for the first text, so the notice misses one of the two options of the scenario "Options of GCC", and the step fails for a clean file.
- The same can happen for "precompiled header … was ignored" (`cmake_pch.hxx.gch` of GCC) and for "optimization flag … is not supported".
- **Text:** "The question reads both texts. The copy also gets `-Wno-unknown-warning-option -Wno-ignored-gch -Wno-ignored-optimization-argument -Wno-unused-command-line-argument` at the end of each command."
- `-pedantic-errors` belongs to "`-Werror` in any form"; replace it by `-pedantic`.
- **Try first:** a clean file with a precompiled header and `--warnings-as-errors=*`, in both versions.

### I9. clang-tidy has 60 seconds for each source
- **Place:** design 5, "One process for each source".
- **Problem (read):** `ask_bytes()` ends a program after `QUESTION_LIMIT`, 60 seconds. A large source with the checks of the analyzer can need more.
- **Text:** "A source has ten minutes, as the list of CTest has. After that the step fails and names it."

### I10. Emptying has no answer for an error or for the user's own folder
- **Place:** design 3.
- **Example 1:** a container has written files as root into `build/check`. On the host, `rmtree` stops in the middle with `PermissionError`. The design names no status and no message.
- **Example 2 (read):** the user stands in `build/check/asan/Testing` after a failed test and starts `check` again. The tool removes its own current folder. `Path.cwd()` and `os.path.relpath()` then raise, which gives a traceback.
- **Example 3 (read):** `build` is a link to a folder outside of any repository. The unresolved path has `.git` above it, so git is asked there and fails. The second run ends with 1.
- **Text:**
  - "An `OSError` while emptying ends the run with 1 and names the path; the record is still there."
  - "The current folder counts among what the run needs." For the rest, reuse `_paths()` of `suggest.py`: it also knows the values and the environment of a preset.
  - "Git is asked at the resolved place, and only when a repository is around it", as `is_disposable()` does.
  - Paths in `/proc/self/mountinfo` have `\040` for a space and have to be decoded.

### I11. The program of a test is not known, nor is the default target
- **Place:** design 2, "in one target of the default build, and in one of the programs that tests start".
- **Read:** `ctest.Test` has no command, and `ctest.py` stands neither in the modules nor in the tasks.
- **Thought:** the file API does not say whether a target has `EXCLUDE_FROM_ALL`.
- **Text:** "In one target; and when words of the commands of the tests are programs of targets, in one of these." Looking at all words also covers `xvfb-run app` and `cmake -E env … app`.

## 3. Minor

| # | Place | Problem and example | Change |
|---|---|---|---|
| M1 | design 5, notice about sources | headers count as C++ for `format` and never have a command, so every project gets "312 sources are not built" | only names that a compiler gets: `.c .cc .cpp .cxx .C .ixx .cppm` |
| M2 | design 5, paths | `/P/src/../third_party/x.h` fits the filter for `src/`, and `/P/lib/../src/a.h` does not (thought) | normalize before counting; let the filter also accept paths with `/../`, and let the tool drop what does not count |
| M3 | design 5, "shown once" | a header finding is a warning for the first source and an error for the second. The key must leave out `warning`/`error` and `,-warnings-as-errors` | offer the command of the first source for which it is an **error** |
| M4 | design 5 | `UseColor: true` in `.clang-tidy` hides findings from the pattern (thought) | `--use-color=false` |
| M5 | design 5, "no check at all" | the text of `Checks` does not tell it safely | ask `--list-checks` for each settings file |
| M6 | design 2, `-- -k 20` | into a pipe there is already `-- --quiet` (read) | one `--` for both |
| M7 | design 6, "after a failed build" | when **configuring** has failed, `cmake --build` has nothing to build | offer the configure command and then the build, or none |
| M8 | design 1.3 | `find_programs()` also raises 2, such as for an `uv.lock` that does not fit | state the rule about status 2 for points 2 to 5, not only for 4 |
| M9 | design 1.6 | without `/build/` in `.gitignore`, git names all files of the builds as changed | leave out `build/` |
| M10 | design 5 | with a GCC outside of the system, clang takes the standard library of the system and fails (thought) | try `--gcc-install-dir` with the GCC of the build |

## 4. The requirements one by one

| Requirement | Kept by the design? |
|---|---|
| Check | no: I6 and I7 leave "looked at nothing" open; C1 for the folder |
| Steps of a project; Files that only git can name | open: I6 |
| Chosen steps | open: `DisableFormat` or `Checks: '-*'` everywhere shows only in 1.4 (I6) |
| After a failure | yes, with M8 |
| Step format | yes, after I6 |
| Step build | yes, with M6 |
| Step test | no: I3 |
| Step asan | no: I4, I11 |
| Step clang-tidy; Findings | open: I7, I8, I9, M1 to M5 |
| Findings that are errors | yes, with M3 |
| Wrong settings of a step | yes, after I2 and I6 |
| Folders of the check | no: C1, I10 |
| Folders without an answer of git | open: I10, example 3 |
| One check at a time | no: I1 |
| Settings of the builds; Warnings that are no errors | yes |
| Qt of the builds | no: I5 |
| Variables that would hide an error | no: I4 |
| Result; Output of clang-tidy | yes; `at_once()` also needs a call while it waits, for the progress line |
| Last line | yes for its own command; the texts of the steps are wrong (I3) |
| Shorter ways after a failure | open: M3, M7 |
| Files that change during the check | yes, with M9 |
| Help of the check | yes |
| Dry run of the check | no: C2 |

**Your question about one call for `build` and `test`:** it works. `before_building()` can catch "there is no test", note it, and return. `after_building()` is the right place to note the result of `build`. An error raised before that belongs to `build`, a later one to `test`.

**Emptying:** apart from C1, I found no way to lose a file outside of a build of `check`. Links, exchanged folders and tracked files are covered, and "record last" is the right order.

## 5. The corrections of the second round

- **Conflict 1:** "Project with two paths" against "When the Qt of `dev` is not there any more … 2" (I5). Add "a moved `build/dev` has none".
- **Conflict 2:** the same scenario against "with 1 … when it refuses the repository". In a container git often refuses a repository of another owner. I would leave the rule and add "in which git accepts the repository" to the scenario.
- **Conflict 3:** "for a header the first source that shows the finding is enough" against "SHALL end with 0 only when it finds nothing more" (M3).

I found no other contradiction.

## 6. Tasks

**Too large**
- **3.1** has 17 scenarios. Split it into `strict-gcc` with its line, `test`, and `asan` with its two looks at the sanitizer.
- **2.7** holds the largest risk. Put a trial before it: precompiled header, unknown options, a project behind a link, `moc` files, and one of the trial projects of 4.6.

**Missing**
- The cut of `make()` (I2) and the lock (I1). They belong into group 1, because 2.2, 2.4 and 2.5 build on them.
- `ctest.py`, `testing_result.py` and `process.py`.
- The text `_ABOUT` in `cli.py:54`, "It never removes a build folder", and its test in `test_help.py:94`. Both become wrong.
- The help of `--jobs`, which names only CMake and CTest.

**"Each has files of its own" is not true**
- 2.1 and 2.7 both change `sources.py`.
- 2.2 and 2.4 both need `folder.py`, for the owner and for `check_place()`.
- 2.4 and 2.5 meet in `sanitizers.py` (I4).

**Proposed order for three implementers**

| Wave | A | B | C |
|---|---|---|---|
| 1 | cut of `make()`, lock, variables (`build.py`, `build_choice.py`, `cmake_commands.py`, `process.py`, `folder.py`, `sanitizers.py`) | 1.1 and 1.2 | 1.3, then all of `sources.py` |
| 2 | 2.5 with `ctest.py` and `testing_result.py` | 2.2 and 2.3 | 2.6 and the trial for 2.7 |
| 3 | 3.1 in three parts, then 3.2 | 2.1 and 3.3, then 3.5 | 2.7 and 3.4 |
| 4 | 3.6 | 3.7 and 4.1 | 4.2, 4.3 and 4.6 |

Wave 3 works without conflicts only when each step has a module of its own and `checking.py` just lists them.

## 7. What is simpler and just as safe

- **One lock** instead of three (I1).
- **One plan** that is made once and carried out later, instead of a look and a second call (I2).
- **The record alone** as the proof for a folder, instead of `find_owner()` with cache, record and `MOVED` (C1).
- **No `kept_qt()`** for the Qt of `dev` (I5).
- **No "default build"** in the look at the sanitizer (I11).
- **No inode** in the list of files: size and time are enough for a notice.

I would remove no step and no module.

## 8. Not done

- Nothing was run. The points marked "thought" are I7 (both examples), I8, the file API in I11, M2, M4 and M10.
- I read one of the two reviews of the second round, and the verdicts on both.
- I did not check every scenario for a test that can be written in a container.
- No file, commit or git state was changed.
