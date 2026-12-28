---
reviewer: claude-code:claude-opus-5-6:high
date: '2026-12-27'
commits: f326a7738e7b23a471c3941770c119ead6091440
---

# Review of the requirements of `devflow4qt check`

**Verdict:** the shape is right: five steps, folders of its own, no new options. I would not approve it yet. In three places it can report success for something that nobody checked (C1 to C3), and that breaks the second rule of `docs/goal.md`.

**What I tried:** nothing was run, because the allowed commands include neither CMake, Ninja nor clang-tidy. I read the requirements and the code. "Read" means that it follows from a text or from code in the repository. "Thought" means my knowledge of the programs, which you should try before relying on it.

## 1. Critical findings

### C1. `asan` can pass without any sanitizer
- **Place:** "Step asan", D15.
- **Problem:** only a *preset* without a sanitizer fails the step. The build of the tool can lose its sanitizers too.
- **Example (read):** a project has `set(CMAKE_CXX_FLAGS -Wall)` in its `CMakeLists.txt`.
  - The scenario "Flags of the project" in `build` ends with 0 and a notice, and `test_flags_of_the_project` confirms it.
  - `check` would then report `asan` as passed.
- **Second example (thought):** `check -DCMAKE_CXX_FLAGS=-I/opt/x`. The tool hands its sanitizers over in the variable `CXXFLAGS` (`sanitizers.py:58`), and CMake ignores that variable when the cache variable is given.
- **Text:** "The step SHALL fail when no target of its build is compiled with the sanitizer for addresses, whatever the reason: a preset, `-D` or the project itself. When only some targets lack it, the line of the step SHALL name the first one and the number of the others."
- **Scenario:** "WHEN a project sets `CMAKE_CXX_FLAGS` to `-Wall` in its `CMakeLists.txt`, and `devflow4qt check asan` runs, THEN the exit status is 1, and the last line names `-fsanitize=address`."

### C2. `clang-tidy` and `format` can pass although they looked at no file
- **Place:** "Step clang-tidy", "Source that is not built", "Steps of a project".
- **Problem:** a source that is not in the build is only a notice. Nothing says what happens when this is true for all of them.
- **Examples (thought):**
  - A project uses `CMAKE_UNITY_BUILD=ON`. `compile_commands.json` then names `unity_0_cxx.cxx` and not `src/a.cpp`, so no source is looked at and the step passes.
  - The only `.clang-tidy` is in `examples/`, which is switched off.
  - Every `.clang-format` has `DisableFormat: true`.
- **Text:** "A step that has looked at no file SHALL NOT pass. It is left out with the reason, and when it was named, the exit status is 1. The line of a step that has passed SHALL say how many files it has looked at and how many it has left out."

### C3. The offered command after a failed build leads to a false success
- **Place:** "Result": "the command that runs the failed steps again".
- **Example (read):** in the scenario "Warning", `build` fails and `test`, `asan` and `clang-tidy` do not run. The command is therefore `check build`. An agent corrects the warning, pastes the command, gets 0 and reports that all is well. No test has run.
- **Text:** "After a failure it SHALL have the command that runs the steps again that have failed or did not run. The last line of a run with named steps SHALL say that only these were checked."

## 2. Important findings

### I1. Settings are there, but git is not: status 0
- **Place:** "Archive without git", D04.
- **Problem:** "left out" is meant for a step that the project does not switch on. Here the project has a `.clang-format`, and the tool cannot look.
- **Example (thought):** a CI container without git. `actions/checkout` then downloads an archive without `.git`, and both steps drop out silently on every run.
- **Also open (read):** `format` ends with 1 when git refuses the repository, which is common for a container with another owner. `check` does not say what it does then.
- **Text:** "When settings of a step are there but git cannot name the files, the step could not run: the other steps run, and the exit status is 3. When git refuses the repository, the step fails below its message." Whoever checks an archive names the steps `build test asan`.

### I2. Status 2 has no place once the run has begun
- **Place:** "After a failure" knows only 1 and 3.
- **Problem:** `build` has many ends with 2: `--qt-path` without a Qt, two names for a Qt, presets that CMake refuses, several configurations. adr-0002 says that 2 is found before anything is built.
- **Text:** "Whatever `build` refuses with 2 SHALL be looked for before the first step, for all builds of this run, and end with 2. What shows only later makes its step fail, with 1."

### I3. The last line has to hold too much
- **Place:** "Result" and seven scenarios.
- **Problem:** it holds failures, steps that did not run, steps left out, the Qt, up to ten files, the number of findings, `devflow4qt format`, and the command for the next run. With three failures nobody can read it. It also offers two commands, although after a failed `format` only `devflow4qt format` helps.
- **Text:** "The line of a step SHALL have its reason and what helps. The last line SHALL have only the names of the steps by result, the Qt, and one command." Scenarios with details should then ask for "the line of the step".

### I4. "With the settings of the project" and "every finding" contradict each other
- **Place:** "Step clang-tidy" against "Wrong settings of a step", D11.
- **Problem (read):** `WarningsAsErrors` and `HeaderFilterRegex` are settings of the project. The first requirement overrides both, and the second forbids that.
- **Example:** a project uses `.clang-tidy` for hints in the editor and sets `WarningsAsErrors: 'bugprone-*'`. With 1132 findings, as in KeePassXC, `check` can never pass unless the project gives up its hints.
- **Text:** "When the settings name `WarningsAsErrors`, only these findings SHALL make the step fail, and its line SHALL have the number of the others. Without it every finding does. A `HeaderFilterRegex` of the project SHALL count; without one, the headers of the project do."

### I5. "A file of the project" is not defined for findings
- **Place:** "Step clang-tidy".
- **Example (thought):** `src/a.cpp` includes `third_party/x.h`, and `third_party/.clang-tidy` has `Checks: '-*'`. clang-tidy uses the settings of `src/a.cpp` for the header, so the finding fails the step although the folder was left out. A header in a submodule has the same problem.
- **Text:** "A file of the project is one that `format` would count by its place: git tracks it or would add it, and it is in no submodule. A finding in a header SHALL NOT count when the `.clang-tidy` nearest to the header switches off its check."

### I6. `build` shows only the first error
- **Place:** "Step build", D05.
- **Problem:** Ninja stops at the first failed job, and `build_command()` passes no other wish (read). A project with 20 warnings needs up to 20 runs from an empty folder. "One run shows as much as it can" is then not true.
- **Text:** "The step SHALL go on after an error with what does not depend on it, so that one run shows the warnings of all files." For Ninja this is `-- -k 0`, for Make `-- -k`.

### I7. The wrong build decides whether there are tests for `asan`
- **Place:** "Steps of a project": "`test` and `asan` when CTest knows a test".
- **Example (read):** a test is registered with `CONFIGURATIONS Debug`, or a preset `asan` alone sets `BUILD_TESTING=ON`. The Release build knows no test, so `asan` is left out although it has some.
- **Text:** "`test` SHALL run when CTest knows a test in the build of `build`, `asan` when it knows one in its own. For `asan` this is asked after configuring where that is enough." Configuring once more takes seconds. The scenario "nothing is built for `asan`" still holds.

### I8. It is open what may undo Release and `-Werror`
- **Place:** "Step build", "Preset of the project", D09.
- **Problem:** the requirement says "every warning as an error". D09 says that a preset may switch this off. The scenario says that with a preset "warnings are errors". `-D` counts for all builds, so `check -DCMAKE_BUILD_TYPE=Debug` makes the strict build a Debug build.
- **Text:** "A preset `strict-gcc`, `-D` and the project MAY change the build type and this rule. The line of the step SHALL then say so, such as `passed, but it is a Debug build` or `passed, but warnings are no errors`."

### I9. The Qt is not settled in every case
- **Place:** "Settings of the builds", D07.
- **Open cases:**
  - The Qt of `build/dev` is gone from the computer.
  - The project no longer accepts it, so the message names a Qt that the user never typed.
  - Only the preset `dev` names a Qt. "The one that a new folder of `build` would get" can be read with or without this preset, and then a developer and a fresh clone may differ.
  - The preset `asan` names a Qt and `strict-gcc` does not: two builds, two Qts, but "the Qt" in the last line.
- **Text:** "…otherwise the one that `devflow4qt build` would give to a new folder `dev`, also by a preset `dev`. When the Qt of `build/dev` is gone, the tool SHALL end with 2 and name the folder and `--qt-path`. When the builds have different Qts, the last line SHALL name both."

### I10. Half an hour without a sign of life
- **Place:** "Result": the lines of the steps come "at the end".
- **Problem:** into a pipe the output is short, and clang-tidy alone takes 22 minutes in KeePassXC. A CI or an agent with a limit for silence kills the run, and the results so far are lost.
- **Text:** "Standard error SHALL have a line when a step begins, and its result as soon as it ends. While clang-tidy runs, a line SHALL say at least once a minute how many files are done. At the end the results SHALL stand together again." The scenario "Stopped check" should also ask for the results so far.

### I11. Files that change during the run
- **Place:** missing.
- **Example:** a developer goes on working. `format` has seen the old `src/a.cpp`, and clang-tidy sees the new one. The run ends with 0 for a state that never existed.
- **Text:** "When a file of the project has changed between the first step and the end, the last line SHALL say so with its name or the number of such files, and that the result is not for one state."
- I would leave the status alone, because a build step of the project can also write into its sources. The owner should decide this.

### I12. No short way from a failure to the next attempt
- **Place:** "Result", "Step clang-tidy".
- **Problem:** every attempt starts from an empty folder. Correcting one finding in KeePassXC costs 33 minutes. The commands that `test` offers for failed tests cannot work here, because `build/check` is refused as a build folder (`folder.py:74`).
- **Text:**
  - "For each source with findings the tool SHALL print the command that shows them again in the folder that stays."
  - "For failed tests the line of the step SHALL have `devflow4qt test` with `--preset release` or `--preset asan`, their names and the options of this run."
- `cli` ("Printed commands") would otherwise ask for one line for each of 365 sources. Say here that only those with findings get one.

### I13. "It SHALL change nothing in the project" cannot be kept
- **Place:** "Check", scenario "All steps".
- **Problem:** build steps and tests of the project can write into its sources, for example files of translations. And without `/build/` in `.gitignore`, `git status` shows a new folder.
- **Text:** "The tool itself SHALL change nothing in the project but `build/check`." Add "`.gitignore` names `/build/`" to the scenario.

### I14. Libraries of others
- **Place:** "Step build", D09.
- **Problem 1:** a project with a library that has a warning fails until somebody changes its `CMakeLists.txt`. That is against the third rule of the goal, and only the help says what to do.
- **Text 1:** "When all errors are warnings in files that are not of the project, the line of the step SHALL say so and show the lines of CMake that leave this code out."
- **To try:** `set(CMAKE_COMPILE_WARNING_AS_ERROR OFF)` before `FetchContent_MakeAvailable()` and `unset()` after it. This needs no list of targets.
- **Problem 2 (thought):** both builds begin empty, so `FetchContent` downloads everything twice in each run. Without a network `check` fails where `build` works. The help should name `-DFETCHCONTENT_SOURCE_DIR_<NAME>=FOLDER`.

### I15. An old CMake stops steps that do not need a new one
- **Place:** "Step build", D10: "SHALL end with 2 before the first step".
- **Example:** `cmake==3.22.6` is fixed, and `check format` or `check asan` runs. By this text both end with 2.
- **Text:** add "when `build` is one of the steps of this run".

### I16. Whose folder is emptied
- **Place:** "Folders of the check".
- **Problem 1:** "a run of the tool has made it" does not say for which project. `build` itself can be a link to a fast disk that two worktrees share. Then one `check` empties the folder of the other.
- **Problem 2:** a project that was renamed has the old path in its record, and nothing says whether `check` refuses it.
- **Text:** "In the project, links resolved, the folder is the tool's own, also after the project was moved. Outside of it, the tool SHALL empty it only when its record names this project."
- **For the design:** "killed at any moment" also covers the moment in which the folder is emptied. The record has to be written first and removed last, and the lock belongs on `build/check`, which is never removed.

### I17. A second `check` that builds nothing is refused
- **Place:** "Two at the same time".
- **Example:** an agent runs `check format` while a long `check` runs. It gets 1, which it takes for a file that is not formatted.
- **Text:** "A second `check` that builds SHALL end at once with 1…"

### I18. Contradictions to `build` and `cli` that the change does not touch
- `build`, "Folders that are not used" (read): "The tool SHALL configure only in a folder that…" is not one that the page reserves. `check` configures in exactly such a folder. This requirement needs a change like the one for "Commands that remove a folder".
- `cli`, "Printed commands": the pasted lines have to do the same, but `check` starts from an empty folder. Print the line that empties the folder too, or name the exception.

### I19. Presets of the project are passed over in silence
- **Place:** "Settings of the builds".
- **Example:** the preset `dev` sets a toolchain file or an option that the project needs. `build` works, and `check` fails in CMake with a message about a missing library.
- **Text:** "When the project has presets but none for a build of this run, a notice SHALL name `strict-gcc` and `asan` and say that the others do not count." `build` has the same notice for `dev`.

### I20. A computer with only clang
- **Place:** "Step build", D19.
- **Problem:** "with GCC, unless the caller names another" leaves open whether `check` ends with 3. The code for `asan` takes what CMake finds when `gcc` is missing (`sanitizers.py:55`).
- **Text:** "Without GCC the compiler that CMake finds SHALL count. The line of each build SHALL name the compiler and its version." D19 promises the name, but no requirement does.

### I21. There is no requirement for the help
- `format` has one. For `check` it matters more, because the help is all that an agent knows.
- **Text:** "The help SHALL say:
  - that a run builds the project twice from nothing and takes several times as long as a build;
  - that `build` and `test` are for a single change;
  - that a CI names the steps that it expects, because a step without settings is left out with 0;
  - that QML, spelling and coverage are not checked;
  - how code of others is left out;
  - a complete preset `asan` with a file of suppressions in `LSAN_OPTIONS`."
- The last point is needed because D16 removes `LSAN_OPTIONS`, and a preset replaces the settings of the tool, so the project has to write the sanitizers itself.

### I22. Three things to try before the design (thought)
- The compile commands of the strict build contain `-Werror`. Does clang-tidy then report warnings of clang as errors that `Checks` does not name?
- What does clang do with options that only GCC knows, and with a precompiled header of GCC? Either could fail the step in every run of a correct project.
- A target with `EXCLUDE_FROM_ALL` is in `compile_commands.json` but was not built, so its generated headers are missing. "Has compiled" needs a rule, such as "its object file is there".

## 3. Minor findings

| # | Place | Problem | Proposal |
|---|---|---|---|
| M1 | "Finding" | 300 findings at the first run help nobody to decide | add the number for each check, the most frequent first, at most ten |
| M2 | "Wrong settings" | a misspelled name of a check finds nothing and passes | a notice with the names that `--verify-config` does not know |
| M3 | `cli`, "Number of jobs" | `CMAKE_BUILD_PARALLEL_LEVEL=2` limits the build, but clang-tidy takes all processors | let this variable count for clang-tidy too |
| M4 | "Variables that would hide an error" | `sccache` is not covered, and `GTEST_FILTER` hides tests | promise only ccache by name, and add `GTEST_FILTER` |
| M5 | Purpose, proposal | "ready to be handed on" says more than five steps can | "whether the checks that a project has switched on pass" |
| M6 | "Result" | the folder of a build is never named, but it "stays" for whoever looks for a reason | name it in the line of the step |
| M7 | whole text | `build`, `test` and `format` are commands and steps with other meanings; the step `format` formats nothing | write "step `build`" in every message |
| M8 | "Step clang-tidy" | sources outside of the project folder, such as `../shared/a.cpp`, are left out without a word | count them in the same notice |
| M9 | "Result" | it is open whether findings go to standard output | "findings go to standard output, all lines of the tool to standard error" |

## 4. The daily cases

| Case | What surprises | Finding |
|---|---|---|
| Small project without settings | nothing: three steps run, two are named. Good | – |
| First `.clang-tidy`, 300 findings | no summary; a full rebuild after each correction | M1, I12, I4 |
| Large project | silence, and results only at the end | I10 |
| `FetchContent` or a submodule | fails for code of others; downloads twice; headers of a submodule | I14, I5 |
| No tests | 0 with a clear line. But tests that were switched off by mistake look the same | D04 below |
| Fresh clone in a CI | another Qt than the developer has; without git two steps are missing | I9, I1 |
| Agent with one small change | `check` is the wrong command, and nothing says so | I21, I12 |
| Twice in a row | the second run takes as long as the first | I21 |
| Work goes on meanwhile | success for a mixed state | I11 |
| Folder of a larger repository | settings above count, as in `format`. Good; sources beside the project are left out silently | M8 |
| Only clang | not settled | I20 |

## 5. The decisions

| ID | Verdict | What I would do, and why |
|---|---|---|
| D01 | agree | a smaller review. Correct `openspec/README.md` and `config.yaml` with it, as the proposal says |
| D02 | agree | the help has to say that QML is not checked |
| D03 | agree | every project gets an answer without preparation |
| D04 | agree in part | 0 is right when the project does not switch a step on. It is wrong when the step is on but cannot look (I1), or looked at nothing (C2). A CI that wants certainty names its steps, and a named step without tests does not end with 0 |
| D05 | agree in part | keep the rule, but let the build go on after an error (I6). Running `asan` after a failed build would show more for a mere warning, but costs minutes after each typing error. `check asan` is there for this |
| D06 | agree | like `test NAME`. It closes the way to `check PATH` later, which the next change should know |
| D07 | agree | an unexpected Qt is worse than a rule to learn. Settle the open cases (I9) |
| D08 | agree | a hidden `-D` would make two computers differ. Add the notice about presets (I19) |
| D09 | agree in part | the variable of CMake can be repeated by hand, unlike reading the output for warnings. But the message has to help when only code of others fails (I14), and the text contradicts itself (I8) |
| D10 | change | only when `build` is one of the steps (I15) |
| D11 | change | respect `WarningsAsErrors` when the project has set it, and count all findings otherwise (I4). It is the project's own word for the same question, and the number of the others keeps the answer honest |
| D12 | agree in part | right for generated files. Sources outside of the build need a number in the result, and none at all is no success (C2) |
| D13 | agree | the reason was tried. Add the case `EXCLUDE_FROM_ALL` (I22) |
| D14 | agree | the same as D19 of `format` |
| D15 | extend | to every reason for a missing sanitizer (C1) |
| D16 | agree | an honest answer stands above "works as it is". The notice should also say how to go on, because `-DCMAKE_CXX_FLAGS` as a way out would remove the sanitizers (C1) |
| D17 | agree | name the folder (M6) |
| D18 | agree | correct "builds and logs" in `docs/project-interface.md` |
| D19 | agree in part | the case without GCC is missing, and so is the name of the compiler in a requirement (I20) |

## 6. What can go

- **"Step test"**, scenario "Test that only passes in Debug": keep the requirement in one sentence. The scenario is good, because it is the only one that shows why Release is tested.
- **"Unknown step"**: it repeats the pattern of `cli`, "Unknown command". One sentence in "Chosen steps" is enough.
- **"Fresh clone in a CI"** with `--qt-path`: it repeats "Qt named by the user" of `build`. Use the place for a fresh clone *without* `--qt-path`, which is the open case (I9).
- **"Leaks that are switched off"**: the same rule as "Warnings that are switched off". Both can be one scenario with two variables.
- **"Broken clang-tidy settings"** and **"Settings of another step"**: keep both, they protect different mistakes.
- No step can go. Each finds something that the others do not.

## 7. Order of the corrections

1. C1, C2 and C3, because they are false successes.
2. I1, I2, I4, I8 and I9, because they fix exit statuses and meanings that are hard to change later.
3. The trials of I22, because their result can change "Step clang-tidy".
4. The rest, mostly one sentence each.

**Not done:** none of the examples was run, and I did not check the scenarios of `check` for a test in a container one by one. All four questions are answered.
