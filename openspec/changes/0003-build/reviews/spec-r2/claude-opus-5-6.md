---
reviewer: claude-code:claude-opus-5-6:high
date: '2026-12-26'
commits: f2ea2f56a0989b97aff5503cf054aa39a04f4a56..71120fcf3a369e7fd1111da2dd4654c43abcc98a
---

# Second review of the requirements of `devflow4qt build`

**The text is not ready for implementation.** The new checks cover the Qt of a new folder. They leave a gap when CMake changes the Qt of an existing folder, and "new folder" is not defined. Both can end in a wrong build with status 0.

**What I tried:** nothing. The allowed commands do not include `cmake`, `ninja` or a write to a temporary folder. Each finding names its evidence:
- **Tried by the author:** the probe logs.
- **Read:** the requirements, the CMake 4.4 help, and the CMake files of Qt 6.8.3.
- **Inferred:** my conclusion, not tried.

Line numbers without a file name mean `openspec/changes/0003-build/specs/build/spec.md`.

## Critical

### 1. CMake can replace the Qt of an existing folder, and the build ends with 0
- **Where:** "Qt of an existing build folder", lines 181-184; the check after configuring is only in lines 113-114, for `--qt-path`.
- **Problem:** Before configuring, the option, the preset and the cache all agree, so nothing is refused. CMake then drops the cached Qt and searches again.
- **Evidence:** Read in `find_package.rst:346-350`: a `<PackageName>_DIR` without a configuration file, or with a version that does not fit, is ignored and CMake will "search from scratch". Probe C shows the second case in a new folder.
- **Examples:** `build/dev` was built with 6.8.3.
  - The project now asks for 6.9, and `CMAKE_PREFIX_PATH` names 6.10.1.
  - Or 6.8.3 was removed from `~/Qt`, and the system has 6.4.2.
  - Without an option, the tool builds with the other Qt over the old files, possibly with modules of both (inferred).
- **Text instead**, after line 184:
  > After every configuring the tool SHALL compare the Qt that CMake has taken (`Qt6_DIR`, `QT_DIR`, `Qt6Core_DIR`) with that of the folder. When they differ, it SHALL build nothing, end with 1, name both, and show the commands that remove the folder and build again. The folder keeps the record of its old Qt.
- **New scenarios:**
  > **Project asks for more:** WHEN `build/dev` was built with 6.8.3, the project now asks for 6.9, and `CMAKE_PREFIX_PATH` names 6.10.1, THEN nothing is built, the exit status is 1, and the output names both.
  >
  > **Qt is gone:** WHEN the Qt of `build/dev` was removed and CMake finds another one, THEN nothing is built, and the exit status is 1.

### 2. "New build folder" is not defined, so a retry can give `asan` without sanitizers
- **Where:** lines 84-85, 112, 177-179, 228-230.
- **Problem:** After a failed or interrupted first run the folder exists. Read literally, line 84 then says that the settings of the tool do not count.
- **Example:** `build --preset asan` fails because Qt is missing or is interrupted. The second run succeeds. Following line 84, it builds without sanitizers and perhaps without a build type. The scenarios "Again after a failure" and "Interrupted at first" still pass, because they only ask that "the project is built".
- **Second trap:** The author's notes call `--fresh` "cleaner" here. It deletes the cache (`cmake.1.rst:211-213`), and with it every `-D` of the first run. That contradicts lines 12 and 96-97. Example: `build -DDEMO=ON` stops at a typing error in `CMakeLists.txt`. After the correction, `build` silently leaves out `DEMO`.
- **Text instead**, in "Settings of a new folder":
  > A build folder is new until CMake has configured it successfully once, no matter who started it. Until then the settings of the tool and `--qt-path` SHALL count as in an empty folder, and variables that were set there SHALL stay.
- **Hint for `design.md`:** Probe M keeps the variables with `-U 'Qt6*_DIR' -U QT_DIR`, but Qt then warns about old `QT_FEATURE_*` values. Adding `-U 'QT_FEATURE_*'` may cure this. It has to be tried.
- **Scenarios:** Use `--preset asan` in both, and add: "the program with the array error reports it". Add one where the first run with `-DDEMO=ON` fails for an error in `CMakeLists.txt`, and `DEMO` is still on after the correction.

## Important

### 3. After "Named Qt too old" the folder belongs to the wrong Qt
- **Where:** lines 113-114 and 136-138, against 182-184 and 208-210.
- **Problem:** CMake has configured successfully with 6.10.1, although nothing was built. The next run sees a folder that "was configured successfully" with 6.10.1.
- **Example:** The same command ends with 1 the first time and with 2 the second time. `--qt-path` with a third Qt that would fit is refused too. `devflow4qt build` alone silently builds with 6.10.1.
- **Text instead**, after line 114:
  > The folder then still counts as new.
- **Scenario:** Add "AND the same command ends in the same way again, and `--qt-path` with a Qt that fits builds the project".

### 4. The command in the notice of "Qt of the system" is refused
- **Where:** lines 124-126, against 182-190.
- **Problem:** The run builds `build/dev` with 6.4.2, and the notice shows "the command that builds with" 6.8.3. When the user starts it, the folder already has another Qt, and the tool ends with 2.
- **Text instead** for line 126:
  > THEN the project is built with 6.4.2, and one notice names 6.8.3 and the commands that remove the build folder and build with it
- **AND:** "these commands, pasted, build the project with 6.8.3".

### 5. It is open what "names" a Qt
- **Where:** lines 183-184 and 192-194. The scenarios use only `Qt6_DIR`.
- **Problem:** The usual way to name a Qt in a preset or with `-D` is `CMAKE_PREFIX_PATH`. A configured folder ignores a change of it. Probe 4 shows this for the variable of the environment. For a preset and `-D` it is inferred from the cached `Qt6_DIR`.
- **Example:** A developer changes `CMAKE_PREFIX_PATH` in the preset from 6.8.3 to 6.10.1. The build goes on with 6.8.3 and ends with 0. Lines 11-12 promise that a changed preset counts.
- **Second gap:** "Two names for a Qt" does not say whether the folder is new. For a new folder, line 112 says that `--qt-path` wins. The refusal is also missing in `decisions.md`.
- **Text instead**, after line 184:
  > `-D` and a preset, also in its `environment`, name a Qt with `Qt6_DIR`, `QT_DIR`, `Qt6_ROOT`, `QT_ROOT`, or the first folder in `CMAKE_PREFIX_PATH` that holds a Qt 6. Folders that come from the variable of the caller do not count. When two of `--qt-path`, `-D` and the preset name different ones, the tool SHALL end with 2 before it configures, also in a new folder.
- **Why the caller's folders do not count:** `docs/project-interface.md:57` recommends a preset with `$penv{CMAKE_PREFIX_PATH}`. D05 would be broken otherwise.
- **Scenario:** "WHEN `build/dev` was built with 6.8.3, and the preset then names 6.10.1 in `CMAKE_PREFIX_PATH`, THEN the exit status is 2, and the output names the preset."

### 6. A named Qt that does not fit has three different ends
- **Where:** lines 113-114, 136-138, 145-147, 173-175.
- **Problem:** The end depends on what else is on the computer:
  - Another Qt fits: status 1.
  - None fits: status 3, because a required search found none. The output may then offer the same command again, since `~/Qt` holds the named Qt.
  - Qt 6 is optional in the project: it is built without Qt 6 and ends with 0, although the user named a Qt. That is a wrong success.
- **Related:** Line 146 promises "for each Qt in `~/Qt` the command that builds with it". For a project that asks for 6.9, the command with 6.8.3 does not build.
- **Text instead** for the last sentence of line 114:
  > When CMake has taken another Qt than the named one, or none, the tool SHALL build nothing, end with 1, and say that the project did not accept the named one.
- **And in lines 145-146:**
  > … when no Qt was named by `--qt-path` … or for each Qt in `~/Qt` that is not older than the version that the search asked for, the command that builds with it. When none is left, the output says what "No Qt anywhere" says, with the version.
- **Evidence:** The configure log holds the version (probe I, `version_request`).
- **Scenarios:** Extend "Qt too old" with 6.8.3 and 6.10.1 in `~/Qt`: only 6.10.1 is offered. Add one for the optional Qt 6 with `--qt-path`.

### 7. After SIGKILL, the programs of the first run can still be working in the folder
- **Where:** lines 241-242 and 248-250.
- **Problem:** SIGKILL ends only the tool. Ninja and the compilers go on. "The project is built" then demands a second Ninja in the same folder, which line 241 is meant to prevent. A lock that ends with the tool passes both scenarios.
- **Text instead**, after line 242:
  > The folder is in use as long as a program that such a run has started for configuring or building is still running.
- **Scenario instead of "After an abrupt end":**
  > WHEN a `devflow4qt build` was killed with SIGKILL while a build step was running, THEN a new one ends with 1 and says that the folder is in use as long as Ninja is running, and builds the project afterwards

### 8. The printed build command can show a secret
- **Where:** lines 55-57 and D18, with `cli/spec.md:80-83` and `:121-123`.
- **Problem:** The variables of a preset count for the build, so the printed command has to include them. A preset can take a value from the caller with `$penv{…}`.
- **Example:** `"environment": {"API_TOKEN": "$penv{CI_TOKEN}"}`. The line `API_TOKEN=<value> cmake --build …` stands in the log of the CI. `cli` promises that no token appears there.
- **Text instead**, as a new sentence in "Name of a build":
  > The printed command names the variables that the preset changes. A part of a value that comes from a variable of the caller stands there as `"$NAME"`, not as its value.
- **Scenario:** With this preset, neither output holds the value, and the pasted line gives the build step the same value.

### 9. The notice about settings comes too often, and misses builds without sanitizers
- **Where:** lines 84-85.
- **Too often:** Read literally, every second run of the tool prints that its settings "were not used", also in a folder that it made itself.
- **Too rarely:** `--preset asan -DCMAKE_CXX_FLAGS=-Wall`, or a project with `set(CMAKE_CXX_FLAGS "-Wall")`, can remove the sanitizers in a new folder (inferred, if they are handed over in this variable). The status is 0, and the last line says only `Debug`.
- **Text instead** for the end of line 85:
  > When the build that CMake has generated lacks the build type or the sanitizers of the chosen name, for whatever reason, a notice SHALL say what is missing.
- **Evidence:** The file API that gives the build type also gives the flags of the compiler, so one source is enough.
- **Scenarios:** The second run in a folder of the tool prints no such notice. A project that sets its own flags gets it.

### 10. A preset with the folder `build/` is refused after any other build
- **Where:** lines 213-214 and 220-222, against `docs/project-interface.md:110`: "A preset can name `build/` itself".
- **Example:** The preset `default` has the common folder `${sourceDir}/build`. `devflow4qt build` first makes `build/dev`. Then `--preset default` finds a folder that "has files but was never a build folder" and ends with 2. `build/check` and `build/pre-push` have the same effect.
- **Text instead**, after line 214:
  > The folder `build/` of the project counts as empty when it holds only build folders of this project and folders that `docs/project-interface.md` reserves.
- **Scenario:** The example above, with status 0 and `build/dev` unchanged.

### 11. No scenario shows a new Qt under the same path
- **Where:** lines 182-183, "or of another minor version" and "links resolved".
- **Problem:** An implementation that compares only paths passes every scenario. The case is ordinary: an update of the system replaces 6.4 in `/usr`, or a link such as `.qt` is pointed to another Qt.
- **Scenario:**
  > WHEN `build/dev` was built with `--qt-path` through a link to 6.8.3, the link now leads to 6.10.1, and `devflow4qt build` runs, THEN nothing is configured, the exit status is 2, and the output names both versions

## Minor

### 12. "Moved" cannot be told from "another project" as written
- **Where:** lines 216-218 and 232-234.
- **Problem:** In both cases the cache names another folder of a project. If "moved" is guessed because the old path is gone, a shared folder of someone else's deleted project gets a command that removes it.
- **Evidence:** The cache of probe H also holds `CMAKE_CACHEFILE_DIR`, the old place of the build folder itself.
- **Text instead** for line 234:
  > … The output says "moved or copied" and shows this command only when the cache names another place for the build folder itself, too.

### 13. The page of the interface promises two builds that `build` refuses
- **Where:** `docs/project-interface.md:28`: "the names of the table below are always there". The table includes `strict-gcc` and `coverage`; line 38 of the specification allows only three names.
- **Text instead:** "`dev`, `release` and `asan` are always there: …".

### 14. Two ordinary ways to ask for Qt are missing in the scenarios for a failure
- **Where:** lines 145-167.
- **`find_package(QT NAMES Qt6 Qt5 REQUIRED)`:** The search has the name `QT` and the cache entry `QT_DIR`. An implementation that looks only for `Qt6` ends with 1 instead of 3. Add to "No Qt found": "also when the project looks with `find_package(QT NAMES Qt6 Qt5)`".
- **`qt_standard_project_setup(REQUIRES 6.9)`:** Probe 5 shows that a Qt was found, so the status is 1. No scenario says so. Add to "Module of Qt": "or one that is older than `qt_standard_project_setup(REQUIRES)` demands".

### 15. "Pass on everything else" contradicts the short output
- **Where:** lines 253-255, against 257-259 and 269-271.
- **Problem:** `--log-level=NOTICE` also removes the project's own `message(STATUS …)`. That is not progress.
- **Text instead:** "… to leave out progress and messages of the level `STATUS`, as far as they can …".

### 16. A preset without a generator
- **Where:** lines 37-39.
- **Problem:** On Linux, CMake then normally takes Unix Makefiles, which needs `make`. The interface says "The tool brings its own Ninja". `-N -C` returns no generator for any new folder (probe K), so the tool cannot see the difference beforehand.
- **Text instead:** "A preset that names no generator gets Ninja, unless the caller has set `CMAKE_GENERATOR`." Handing this over in the variable `CMAKE_GENERATOR` should keep the generator of other presets (read in its help page; not tried with presets).

### 17. The run path is not settled for presets and existing folders
- **Where:** lines 91-93, against `docs/project-interface.md:53`.
- **Problem:** The page switches `CMAKE_INSTALL_RPATH_USE_LINK_PATH` on for every build. Line 84 lets an existing folder keep its settings. The scenario names neither a preset nor an existing folder.
- **Text instead**, in the interface: "… switches … on in a new build folder, also in that of a preset, when …".

## What could be left out
- **"Changed by plain CMake" (line 198):** One pair of commands is enough, for the Qt that the cache names now. The other Qt only has to be named.
- I found nothing else that an ordinary project would not miss.

## Comparison with the first round
I read the first reports after my own list was ready.
- The corrections for `QT NAMES`, the missing module, the build type, Unix Makefiles, the interrupted run and the variables of a preset are in the text.
- Findings 1, 2, 3, 5 and 7 are gaps that remain around those corrections.
- I do not reopen the rejected findings about patch versions, building without Qt 6, and showing the command that removes a folder.

## Checked without remarks
- **Decisions:** None of D01 to D22 contradicts `docs/goal.md` or a decision record.
- **Exit statuses:** 1 for a folder in use, and 2 for foreign folders and unreadable presets, fit adr-0002.
- **Handing over a Qt:** `Qt6_ROOT` and `QT_ROOT` in the environment also win over `CMAKE_PREFIX_PATH` in the cache (probe L).
- **Asking CMake for a preset:** `-N -C` gives the folder and the variables, and makes no file (probe K).
- **`~/Qt`, `--qt-path /usr`, the misspelled `-D`:** consistent with the probes and with `cli`.
- **Tests on Linux:** The scenarios can be tested without administrator rights or in a container. Those with the Qt of the system need a container.
- **Other changed files:** I read `.gitignore`, `scripts/check_scenarios.py`, its tests and the documentation in the diff, and have no remarks.

## Limits of this check
- I ran no build, no test, no `openspec validate` and no full check of the repository.
- What is marked "inferred" needs a short try. The most important are the removed Qt in finding 1, `-U 'QT_FEATURE_*'` in finding 2, and `CMAKE_GENERATOR` with presets in finding 16.
- With a CMake older than 4.1, which a project can name, the configure log has no `find_package` events (author's notes). I did not check how status 3 can be decided there.
