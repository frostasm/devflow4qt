---
reviewer: claude-code:claude-opus-5-6:high
date: '2026-12-26'
commits: f2ea2f56a0989b97aff5503cf054aa39a04f4a56..6c9e30b4534fa3fc1fd2887adb48ee33fb4dd068
---

# Review of the requirements of `devflow4qt build`

**The requirements are not ready for approval.** The specification is missing from the commit. The way a Qt is chosen and kept also has gaps that can end in a build with the wrong Qt and status 0.

**What I read:** `specs/build/spec.md` is not in the reviewed commit (finding 1). I reviewed the uncommitted copy in the main checkout, and all `spec.md` lines refer to that copy. It may differ from what gets committed.

**What I tried:** nothing new. The allowed commands did not include `cmake` or `ninja`. Each finding names its evidence:
- **Tried by the author:** `probe.log` and the caches that the probe left behind.
- **Read:** the CMake 4.4 help and `Qt6Config.cmake` of Qt 6.8.3.
- **Inferred:** my conclusion, to be tried before the text is fixed.

## Critical

### 1. The specification is not in the commit
- **Where:** `.gitignore:13`, `openspec/changes/0003-build/`
- **Problem:** The rule `build/` matches at any depth, so git ignores `specs/build/`. Exceptions exist only for `/src/**/build/` and `/tests/**/build/` (lines 231 and 260).
- **Proof:** `git ls-tree -r HEAD openspec/changes/0003-build` lists only `.openspec.yaml`, `decisions.md` and `proposal.md`.
- **Consequence:** A fresh clone has no requirements to approve or implement. The archived `openspec/specs/build/spec.md` would be ignored too, and `git clean -X` deletes the only copy.
- **Fix:** Add this at the end of the exceptions, then commit the file:
  ```
  !/openspec/**/build/
  ```

### 2. `Qt6_DIR` alone does not choose the Qt in projects that support Qt 5 and 6
- **Where:** `spec.md:94-109`, `docs/project-interface.md:47`
- **Problem:** Many projects follow this common pattern:
  ```cmake
  find_package(QT NAMES Qt6 Qt5 REQUIRED COMPONENTS Core)
  find_package(Qt${QT_VERSION_MAJOR} REQUIRED COMPONENTS Core)
  ```
  The cache entry is named after the package, so the first call uses `QT_DIR` and does not look at `Qt6_DIR`.
- **Evidence:** Read in `find_package.rst:309-315`. The probe has no such project. The results below are inferred.
- **Examples with `--qt-path ~/Qt/6.8.3/gcc_64`:**
  - The system has no Qt: the first call fails, although the user named a Qt.
  - The system has only Qt 5: the project is built with Qt 5, and the status is 0.
  - The system has 6.4.2: `QT_VERSION` says 6.4.2 while the modules come from 6.8.3.
- **Text instead:** "The tool hands the Qt over in `Qt6_DIR` and `QT_DIR`."
- **New scenario:** "WHEN a project looks for Qt with `find_package(QT NAMES Qt6 Qt5)`, the system has only Qt 5, and `--qt-path` names 6.8.3, THEN `QT_VERSION` and all modules are 6.8.3."

## Important

### 3. After a failed first run, the recommended command is refused
- **Where:** `spec.md:140-147`
- **Problem:** The scenario "Again after a failure" covers only status 3. A Qt that was found but does not fit stays in the cache. "Another Qt" is then refused with 2.
- **Evidence:** Tried by the author. After "module missing" and "too old in `REQUIRES`", the caches still hold `Qt6_DIR` and `Qt6Core_DIR`.
- **Example:** The system's 6.4.2 lacks a module. The user follows the advice and adds `--qt-path ~/Qt/6.8.3/gcc_64`. The tool answers 2 and asks them to remove the folder.
- **Second trap:** Replacing only `Qt6_DIR` is not enough. `Qt6Config.cmake:195-206` looks up each module with its own `find_package`, and a cached `Qt6Core_DIR` wins there. The result would be a mix of two Qts (inferred).
- **Text instead:** "A folder has a Qt only after configuring has succeeded in it. Before that, `--qt-path` replaces the Qt and every cached folder of its modules, and other variables stay."
- **Scenario:** Extend it to a first run that ended with 1 because of a missing module.

### 4. When Qt is missing "for certain" is not defined, and two statements contradict each other
- **Where:** `spec.md:115-118`, D11
- **Too old in `REQUIRES`:** Line 116 demands 3 for "no Qt 6 that the project accepts". The notes say the cache cannot prove this case, and D11 then demands 1. It is an ordinary case: `spec.md:20` uses such a project, and adr-0005 names two.
- **Missing module:** The text does not say whether a Qt without Qt Charts is "no Qt 6 that the project accepts" (3) or "everything else" (1).
- **`NOTFOUND` proves little:**
  - Successful runs of the probe contain `Qt6QmlCompilerPlusPrivateTools_DIR-NOTFOUND`.
  - `find_package(Qt6 QUIET)` followed by a missing Boost leaves `Qt6_DIR-NOTFOUND` too, and the tool would wrongly say 3 (inferred).
- **Success without Qt 6:** When Qt 6 is optional and the project falls back to Qt 5, the build succeeds. The text does not say what the last line and the status are.
- **Text instead:** "The status is 3 only when configuring failed, and the error that stopped it is that of a required compiler or of a required `find_package` for Qt 6. A missing module, a version refused by `qt_standard_project_setup(REQUIRES)`, and every doubtful case end with 1. The output then names the Qt that was used and the others in `~/Qt`. When configuring succeeds without Qt 6, nothing is built, and the status is 1."
- **Scenarios:** Add one for each of these four cases.

### 5. A Qt named by the user can be replaced silently
- **Where:** `spec.md:95`, `spec.md:99-101`
- **Problem:** When the version in `<PackageName>_DIR` does not fit, "CMake will ignore it and search from scratch".
- **Evidence:** Read in `find_package.rst:346-350`.
- **Example:** A project asks for Qt 6.9, `--qt-path` names 6.8.3, and `CMAKE_PREFIX_PATH` names 6.10.1. The project is built with 6.10.1, and the status is 0 (inferred). `docs/project-interface.md:7` says that a Qt the project does not accept is refused.
- **Text instead:** "After configuring, the tool compares the Qt that CMake used with that of `--qt-path`. When they differ, it builds nothing, ends with 1 and names both."

### 6. A preset or `-D` can change the Qt of a folder
- **Where:** `spec.md:72`, `spec.md:83-84`, `spec.md:145-147`
- **Contradiction:** "A preset of the project counts in every run" conflicts with "A build folder SHALL keep the Qt".
- **Evidence:** Section 8 of the probe shows that a `-D` beside a preset counts once, and that the next run restores the value of the preset.
- **Examples:**
  - A preset sets `Qt6_DIR` to 6.8.3. The first run uses `--qt-path` with 6.10.1. The second run, without the option, goes back to 6.8.3, while the cached modules stay at 6.10.1 (inferred).
  - A developer changes the Qt in the preset. The cache still names the old one before configuring, so the check notices nothing.
  - `-D Qt6_DIR=...` is not mentioned at all.
- **Text instead:** "The tool hands the Qt of the folder over in every run. A `Qt6_DIR` from a preset or from `-D` counts like `--qt-path`: another one than that of the folder ends with 2 before anything is configured. A preset that names another Qt only in `CMAKE_PREFIX_PATH` gets the notice of the scenario 'Another variable'."

### 7. Generators other than Ninja are left open
- **Where:** `spec.md:71-76`, `spec.md:166-168`, `spec.md:183-185`, `spec.md:191-194`
- **Unix Makefiles:** This is the usual default of plain CMake on Linux. A folder made with `cmake -S . -B build/dev` has it, and so can a preset.
  - Passing `-G Ninja` or the path of the tool's Ninja there breaks the build (known behavior, not tried).
  - The progress lines come from CMake itself (`RULE_MESSAGES.rst`), so `--quiet` does not remove them (inferred).
- **Ninja Multi-Config in an existing folder:** Only a preset is refused. A folder of plain CMake with this generator is not mentioned.
- **Old Ninja:** `cli` keeps the Ninja of a folder. The notes say that one before 1.11 may not know `--quiet`. A build through a pipe could then fail only because of this option.
- **Text instead:** "A folder or a preset keeps its generator. A folder with several configurations is refused like such a preset. When the generator or its version cannot leave out progress, the output is longer, and the build does not fail because of it."
- **Scenario:** "WHEN `build/dev` was made by plain CMake with Unix Makefiles, and `devflow4qt build` runs through a pipe, THEN it is built, and the status is 0."

### 8. The last line can name a wrong build type or none
- **Where:** `spec.md:76`, `spec.md:193-194`
- **Problem:** The text does not say where the build type comes from.
  - `cmake -B build/dev` leaves `CMAKE_BUILD_TYPE` empty, as the caches of the probe show.
  - A project that calls `set(CMAKE_BUILD_TYPE Release)` builds Release while the cache still says Debug (inferred).
- **Text instead:** "The build type is the one with which CMake generated the build, not the one in the cache. When there is none, the line says `no build type`." The code model of the file API gives this value (`cmake-file-api.7.rst:583-587`).
- **Scenario:** Add one for each of the two cases.

### 9. The folder of a preset: no rule for when the tool cannot tell it
- **Where:** `spec.md:37-39`, `spec.md:49-52`, `spec.md:171-173`
- **Problem:** CMake does not tell the folder before configuring (tried by the author), so the tool has to read the preset files itself. The rules are larger than the scenario shows (read in `cmake-presets.7.rst`):
  - the first entry of `inherits` wins;
  - `$env{}` reads the inherited `environment` of the preset, `$penv{}` that of the caller;
  - `include` accepts macros from version 7 on, and more of them from version 9 on;
  - `${fileDir}` changes its meaning with version 12, by the version of the file that contains it;
  - a preset without a generator takes the default of CMake.
- **Consequence:** A wrong folder makes the check of ownership and of the Qt look at the wrong place. A later version of the format breaks the tool without a word.
- **Gap in the tests:** An implementation that ignores macros, `environment` and `CMakeUserPresets.json` passes every scenario.
- **Text instead:** "When the tool cannot tell the folder or the generator for certain, for example with a newer version of the format, or when CMake cannot read the files, it configures nothing, ends with 2, and names the file, the reason and the command of plain CMake. After configuring it compares the folder with the one that CMake used, and builds nothing when they differ."
- **Scenario:** "WHEN `CMakeUserPresets.json` has a preset that inherits `${sourceParentDir}/out/$env{KIND}/${presetName}` from an included file, and sets `KIND` in its `environment`, THEN the project is built in this folder."

### 10. The tool refuses its own folder after an interruption or a move
- **Where:** `spec.md:171-181`
- **Interrupted:** The first run is stopped while CMake configures. `build/dev` then holds `CMakeFiles/`, but perhaps no `CMakeCache.txt` (inferred). It counts as "files but never a build folder", so every later run ends with 2. The same happens after a developer removes only `CMakeCache.txt`, a usual habit.
- **Moved:** The cache names the source folder by its full path (`CMAKE_HOME_DIRECTORY`). After renaming the project, its own `build/dev` counts as that of "another project", and the output may show no command that removes it.
- **Text instead:** "Before the first configuring the tool writes `devflow4qt-info.txt`, and a folder with this file that names this project belongs to it. For a folder below `build/` of the project whose cache names a path that does not exist any more, the output says that the project was moved, and shows the command that removes the folder."
- **Scenario:** Add one for each case.

### 11. The ways on after a refusal lose settings, or do not exist
- **Where:** `spec.md:146-156`
- **Lost variables:** Removing the folder also removes what the developer set with `-D`, for example `DEMO_BUILD_EXAMPLES=ON`. The next build silently does less.
- **No way back:** In "Changed by plain CMake", the output has to say how to go on "with the old Qt". No command of the tool does this. Without the option the cache names another Qt, and with `--qt-path` for the old one it still does.
- **Text instead:** "The output says that variables set in the folder are lost, and names those that were given with `-D`. When plain CMake has changed the Qt, the only way named is to remove the folder and build again, with one command for each of the two."

## Minor

### 12. The Qt of Ubuntu cannot be named
- **Where:** `spec.md:95`
- **Problem:** `--qt-path` wants "the folder that holds `lib/cmake/Qt6`". On this Ubuntu, Qt is in `/usr/lib/x86_64-linux-gnu/cmake/Qt6`, so `/usr` would be refused.
- **Text instead:** "... that holds `lib/cmake/Qt6`, or `lib/<architecture>/cmake/Qt6` as on Ubuntu."

### 13. `~/Qt` can hold a Qt for another system
- **Where:** `spec.md:96`, `spec.md:117`
- **Problem:** The official installer also puts Qt for Android and WebAssembly there. Each would get a "complete command" that fails.
- **Text instead:** "It names only those for this computer, on Linux on x64 the folder `gcc_64`."

### 14. Two scenarios on settings and output are too weak or too strict
- **Sanitizers (`spec.md:45-47`):** A build with only the sanitizer for addresses passes. Undefined behavior and the assertions of the standard library, which `docs/project-interface.md:42` promises, are not tested. Add a program with a signed overflow, and one that reads `v[v.size()]` of a `std::vector`.
- **Short in a pipe (`spec.md:196-198`):** With `--log-level=NOTICE`, CMake still prints three lines, such as `-- Configuring done` (tried by the author). Line 192 forbids them. Write: "at most a few lines of CMake, and no line for each file".

### 15. `docs/project-interface.md` and the specification
- **Out of date:** Line 97 still names only `build/dev`, `build/release` and `build/asan`. Write: "`build/<name>`: the builds, or the folders that the presets name for them."
- **Repeated:** `spec.md:171-172` repeats the three reserved folders of lines 110-111, although `openspec/config.yaml` says to refer to that page. Write: "for one that `docs/project-interface.md` reserves for the tool".

## What can be left out
Apart from the repetition in finding 15, I found nothing that can go without a loss for the user. Refusing doubtful presets (finding 9) also allows a smaller reader of preset files.

## Checked without remarks
- **Decisions:** None of D01 to D15 contradicts `docs/goal.md`. Findings 3, 4, 6 and 7 show gaps in how D02, D11, D14 and D15 are worded, not reasons to reopen them.
- **Hand-over:** `Qt6_DIR` works for a plain `find_package(Qt6 ...)` and keeps `CMAKE_PREFIX_PATH` for other libraries (tried by the author).
- **Environment:** A configured folder keeps its Qt when `CMAKE_PREFIX_PATH` changes (tried by the author).
- **`cli`:** I found no contradiction on the project folder, the printed commands, the number of jobs or stopping. Keeping the Ninja of a folder matters only for finding 7.
- **Two builds at the same time:** Status 1 fits adr-0002.
- **Tests on Linux:** Every scenario can be tested without administrator rights or in a container. Those with the Qt of the system need a container with a fixed Ubuntu.

## Limits of this check
- Everything marked "inferred" needs a short try, above all findings 2, 3, 5 and 6.
- I did not run `openspec validate` or the full check of the repository.
- I did not check how CMake treats comments in preset files, or a compiler named in `CXX` that does not exist.
