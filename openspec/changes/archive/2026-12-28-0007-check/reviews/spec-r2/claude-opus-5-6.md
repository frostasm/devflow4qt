---
reviewer: claude-code:claude-opus-5-6:high
date: '2026-12-27'
commits: 34091e647bf8e3e3459c77c19e35366018d27ff7
---

# Second review of the requirements of `devflow4qt check`

**Verdict:** the corrections go in the right direction, and most of the first round is settled. I would not approve the text yet. Two places still lead to a false success (C1, C2). Three make a correct project fail: on its second run (I1, I2), or with the command that the tool itself offers (I3). Most repairs are one or two sentences.

**What I tried:** nothing was run, because the allowed commands include neither CMake nor clang-tidy.
- "Read" means that it follows from the texts or the code of this repository.
- "Tried by you" means a fact from your task or from `decisions.md`.
- "Thought" means my knowledge of the programs, which you should try first.

## 1. Critical

### C1. The short command for a finding has the wrong exit status, in both directions
- **Place:** "Shorter ways after a failure", D23.
- **Problem:** D23 promises plain clang-tidy, which ends with 0 for most findings (tried by you, D11). The scenario only asks that the command ends with 0 after a correction.
- **Example 1:** `.clang-tidy` has `Checks: 'modernize-use-nullptr'`. An agent changes the wrong line and pastes the command. The finding is printed, the status is 0, and the agent goes on.
- **Example 2:** the project uses `-fno-canonical-system-headers`. clang-tidy then ends with 1 for a clean file (tried by you). The scenario "One finding" cannot hold in the project of the scenario "Options of GCC".
- **Example 3 (thought):** the finding is in a header. Without a header filter the pasted command may not show it.
- **Text:** "The command for a source SHALL show the same findings as the step, and SHALL end with 0 only when none is left that makes the step fail."
- **Scenario:** "WHEN a user pastes this command without a correction, THEN it does not end with 0, also in a project with options that only GCC knows."
- **For the design:** a copy of the compile commands below `build/check`, without the options that clang does not know, together with `--warnings-as-errors` and `--header-filter`, could do this with plain clang-tidy. Not tried.

### C2. One C file turns a failed `asan` into a passed one
- **Place:** "Step asan", D15, the rejection of gpt-6.3-astra C03.
- **Problem:** the step fails only when *no* target has the sanitizer.
- **Example (read, `sanitizers.py`):** the tool hands over `CFLAGS` and `CXXFLAGS` separately.
  - Take the scenario "Flags of the project", where `set(CMAKE_CXX_FLAGS -Wall)` drops the flags, and add one library in C, such as a bundled `sqlite3.c`.
  - That library keeps the sanitizer. All C++ targets and all tests lack it, and the step passes.
- **Text:** "The step SHALL fail when no target, or no program of a test that this build makes, is compiled with the sanitizer for addresses, whatever the reason. A project whose tests start no such program is judged by its targets."
- A library that is left out on purpose still passes with a line, so the reason for D15 stays valid.

## 2. Important

### I1. The second `check` is refused in a project with `ExternalProject`
- **Place:** "Folders of the check": "that have no other build".
- **Example (read, `folder.py:298`; the layout of `ExternalProject` is thought):**
  - `ExternalProject_Add(foo)` makes `foo-prefix/src/foo-build/CMakeCache.txt` in the build folder, and often a clone with `.git`.
  - The existing rule excepts only `_deps` and `CMakeFiles`.
  - The first `check` passes. Every later one ends with 2, because the folder holds "another build" that `check` itself has made.
- In `build` this rule only hides a command. Here it blocks the whole tool.
- **Text:** replace "no other build" with "no other build of this project".
- **Scenario:** "WHEN a build of the project builds another project in its folder, and `devflow4qt check` runs twice, THEN both runs end in the same way."

### I2. Without an answer of git the second run is refused
- **Place:** "Folders of the check" against "Computer without git".
- **Example (read, `folder.py:314`):** a container without git, or one in which git refuses the repository because of another owner.
  - First run: the other steps run, and the status is 3 or 1, as promised.
  - Second run: nobody can show that git knows no file in the folder, so by "Otherwise it SHALL end with 2" nothing runs. This also hits `check build`, which needs no git.
- **Text:** "When git gives no answer about a folder that has to be emptied, the run SHALL end before the first step with 3 when git is not installed, and with 1 below its message when it refuses the repository."
- Add "and there is no `build/check` yet" to the scenario "Computer without git".

### I3. After a failed build the offered command can end with 1 in a correct project
- **Place:** "Last line" together with "Chosen steps".
- **Example (read):** a project has neither tests nor a `.clang-tidy`, and `build` fails for a warning.
  - Whether there are tests may not be known yet, so the last line offers `check build test asan`.
  - The user corrects the warning and pastes the command. Now `test` is a *named* step without tests, and the status is 1.
  - The same happens to `clang-tidy` when it finds nothing to look at.
- **Text:** "After a failed `build` this command SHALL be that of this run."
- It costs only the step `format` again, and it is simpler. Change the scenario "After a failed build" accordingly.

### I4. `WarningsAsErrors` leaves two exit statuses open
- **Place:** "Findings of clang-tidy", "Source that clang does not understand".
- **Case 1:** `WarningsAsErrors: ''`, which a file made with `--dump-config` contains (thought). Read literally, the settings name the key and it names no finding, so nothing ever fails. Read as "not set", every finding fails. The two readings give opposite statuses.
- **Case 2:** `WarningsAsErrors: 'bugprone-*'`, and clang cannot read `src/a.cpp`. By "only the findings that it names do" the step passes. By the other scenario it fails.
- **Case 3:** the error of clang is in a header outside of the project, so it is no finding that counts, but the source was not analyzed.
- **Text:** "An empty `WarningsAsErrors` SHALL count as none. An error that keeps clang from reading a source SHALL make the step fail, wherever it stands and whatever the settings name."

### I5. `HeaderFilterRegex` of the project is still ignored
- **Place:** "Findings of clang-tidy" against "A step SHALL NOT run with other settings than those of the project".
- **Problem:** the first round asked for this (claude-opus-5-6 I4). `verdicts.yaml` does not list it as rejected, so it counts as taken over, but no text has it.
- **Example:** `src/vendor/json.hpp` is tracked, and the project limits findings with `HeaderFilterRegex: 'src/app/.*'`. clang-tidy by hand is silent, and `check` fails for code of others.
- **Text:** "When the settings name `HeaderFilterRegex`, only headers that it names SHALL count." If you reject it, say so in D12 and in the help.

### I6. A program that cannot be installed has no status in `check`
- **Place:** "Wrong settings of a step", "After a failure".
- **Example:** CMake and the formatters are installed, clang-tidy is not, and there is no network.
  - `cli` says 1. Nobody says whether the whole run ends or only `clang-tidy` fails.
  - The tool needs clang-tidy *before* the first step, to read its settings, so an obvious implementation ends the run and `format`, `build` and `test` tell nothing.
- The finding gpt-6.3-astra I04 asked for this scenario. It is neither rejected nor in the text.
- **Text:** "When a program of the tool cannot be installed, only the steps that need it SHALL fail; without uv they could not run. The others run."

### I7. It is open what happens to the other steps when a build shows that a named one has nothing to do
- **Place:** "Chosen steps": "or with 1 when only a build shows it".
- **Example:** tests are registered only for Debug, and `check test asan` runs. Does the run end after `build`, or does `asan` still run? Is `test` "failed" or "left out" in the last line? As "left out", no rule gives a command for the next run.
- **Text:** "When a named step would be left out, the tool SHALL end with 2 before the first step. When only a build shows it, this step SHALL fail, and the others run."

### I8. The most frequent failure has no shorter way
- **Place:** "Shorter ways after a failure".
- **Problem:** there are short commands for findings and for tests, but none for a warning in `build`.
- **Example:** GCC warns only in Release. `devflow4qt build` does not show it, `build --preset strict-gcc` does not exist without a preset, and `check build` starts from nothing after each correction.
- **Text:** "…and for a failed build the one that goes on building in the folder that stays."

### I9. Warnings that are switched off for a part of the project are not named
- **Place:** "Settings of the builds", last sentence; "Library of others".
- **Example:** a user follows the help, writes `set(CMAKE_COMPILE_WARNING_AS_ERROR OFF)` before the library, and forgets `unset()`. All later targets of the project lose the check. An earlier target still has it, so "its warnings are no errors" is not true for the whole build, and nothing is said.
- **Text:** "When only some targets lack this, the line SHALL name the first one and the number of the others", as for `asan`. The flags of the targets are read already.

### I10. The same project under two paths can never keep its folder
- **Place:** "Folders of the check", the rejection of claude-opus-5-6 I16.
- **Example:** a developer runs `check` on the computer and in a container that mounts the project at `/src`. Each change between them ends with 2. `check` has no option for another folder, so there is no way around it.
- The reason for the rejection, "would only save one command", holds for a project that was moved once, not for this case.
- The requirement also contradicts `docs/project-interface.md`, which says that `build/check` in the project belongs to the tool, and that the record is only needed outside.
- **Text:** "A folder that is in the project with links resolved, and whose record names the same place in a project at another path, SHALL count as made by this project." `find_owner()` makes this comparison already (`folder.py:114`).
- At the least, the promise in the verdict, "2 and the command that removes it", has to stand in this requirement. Now it stands nowhere.

### I11. What a preset does not set is only half settled
- **Place:** "Settings of the builds".
- **Example:** a preset `strict-gcc` sets only a toolchain file. By the scenario warnings are errors all the same, so the tool fills this in. Whether it also fills in Release is not said. A preset `asan` without sanitizers is *not* filled in and fails.
- **Text:** "What a preset `strict-gcc` leaves open, the build type and the warnings as errors, SHALL be that of the tool. A preset `asan` has to name its sanitizers itself." Put the second sentence into the help too.

### I12. The last way to lose work of a user
- **Place:** "Folders of the check", "Help of the check".
- **Answer to your question:** links, tracked files, folders of others and shared folders are covered. Two ways remain:
  - untracked files that somebody puts into a folder after a build was there;
  - changes in `build/check/strict-gcc/_deps/<library>-src`. An error of the compiler in a `FetchContent` library names exactly this path, an editor opens it, and the next `check` removes the correction, even a commit in that clone.
- I would accept both, because the page reserves the folder. But the help should say it.
- **Text for the help:** "…that everything in `build/check` is removed by the next run, also changes in the sources of libraries that CMake has fetched there".

## 3. Minor

| # | Place | Problem and example | Text |
|---|---|---|---|
| M1 | "After a failure" | the exception names only a *failed* `build`. Without a compiler `build` "could not run", and nothing says that `asan` is skipped | "after a `build` that has failed or could not run" |
| M2 | "One check at a time" | the promise cannot be kept on a file system without locks. The verdict on C02 promises a notice, but no text has it | "On a file system without locks a notice SHALL say so, as for `build`." |
| M3 | "Files that change during the check" | in an archive, or without git, nobody can say which files are those of the project | "When a file that git names…" |
| M4 | "Step build" | going on without a limit: a missing semicolon in a central header prints the errors of 365 sources, which is too long for an agent | "…SHALL go on until twenty commands have failed" (`-k 20` of Ninja) |
| M5 | "Step clang-tidy" | without `/build/` in `.gitignore`, git "would add" the generated sources of the build, so they are analyzed for minutes although their findings do not count | "every C and C++ source that `format` would count by its place" |
| M6 | "Step asan" | `check format asan` with CMake 3.20: `test` refuses this version with 2, but `check` says nothing | "With a CMake that `test` refuses, a run with `test` or `asan` SHALL end with 2 before the first step." |
| M7 | "Step clang-tidy" | with `CMAKE_UNITY_BUILD=ON` (thought) no source has a command of its own, and "not compiled" would be a wrong reason | the notice says "no command of its own in the build, such as in a unity build" |
| M8 | "Results of an earlier run" | `check build` empties only one folder, so an old report of `asan` stays, and a CI may collect it | one sentence in the help: a report counts only for a step that this run names as passed or failed |
| M9 | `docs/project-interface.md` | it says that the tool simply empties `build/check`. The new requirement refuses in several cases | correct the page with this change |

## 4. Exit statuses, case by case

| State | Run without names | Named step | Clear? |
|---|---|---|---|
| No settings, or no repository | left out, 0 | 2 | yes |
| Settings, git not installed | 3 | 3 | first run only (I2) |
| Git refuses the repository | 1 | 1 | first run only (I2) |
| Broken settings, wrong `--qt-path`, Qt of `dev` gone | 2 | 2 | yes |
| CMake older than 3.24 with `build` | 2 | 2 | yes; `asan` below 3.21 is open (M6) |
| Program of the tool cannot be installed | ? | ? | no (I6) |
| No compiler or no Qt | 3, or 1 when `format` fails | 3 | yes, but see M1 |
| No tests | left out, 0 | 1 | the status is; the other steps are not (I7) |
| All tests skipped | 1 | 1 | yes, by `test` |
| Failed `build` | 1 | 1, also with `asan` | yes, but the offered command is wrong (I3) |
| Nothing for `clang-tidy` after the build | left out, 0 | 1 | as for "No tests" (I7) |
| Findings, with `WarningsAsErrors` | 0 or 1 | 0 or 1 | not for an empty value or an error of clang (I4) |
| Another `check` is running | 1 | 1, `format` runs | yes |
| Stopped | 1 | 1 | yes |

`check test` without tests ends with 1, while `devflow4qt test` ends with 2 for the same project. That follows from adr-0002, because `build` has run by then, but the help should mention it.

## 5. The rejections

| Rejected finding | Do I agree? |
|---|---|
| claude I5, single checks beside a header | yes, it is what clang-tidy does |
| claude I12, plain commands instead of `devflow4qt test` | yes, but their exit status has to be right (C1) |
| claude I14, recognizing code of others | yes |
| claude I16, a project that was moved | **no**, see the container in I10 |
| claude M4, `sccache` | yes |
| gpt C01, a link at `build` | yes, the record is enough there |
| gpt C02, no locks | yes, but the notice is missing in the text (M2) |
| gpt C03, some targets without the sanitizer | **no**, see the C file in C2 |
| gpt I03, a named `asan` after a failed build | yes, one rule is easier, and the last line names it |
| gpt I05, the Qt of `dev` | yes |
| gpt I06, a less strict preset | yes, with the addition of I9 |
| gpt I11, inherited settings and unknown checks | yes |
| gpt I12, files that change | yes |

"`taken_over: all others`" is not quite true. I found no text for these:
- `HeaderFilterRegex` (claude I4);
- a failed installation (gpt I04);
- unity builds (gpt I09);
- sources outside of the project folder (claude M8);
- the pasted commands that start in a folder that is no longer empty (claude I18, second part).

Correct the file or the requirements.

## 6. What I would leave out

- **"The commands for the other sources SHALL only be shown with `--verbose`"**: nobody needs 365 commands. Say only that sources without a finding get none.
- **The list of steps after a failed `build`** in "Last line": the command of this run is enough (I3).
- **Scenario "Long analysis"**: as written, a test has to run for more than a minute. Keep the requirement, and let the design make the interval short in a test.
- **"Files that change during the check"** is the first requirement I would drop if the change has to shrink. `format` settles the same question with one sentence in its help. I would keep it for now, because both reviewers of the first round met the case.

No step and no other decision is too much. D22 and the rule about shared folders look like rare cases, but they are cheap, and the second one protects files.

## 7. What would still surprise somebody who knows only `--help`

- **User:** after a warning in Release, no quick command shows it again (I8).
- **User with a container:** status 2 after each change between the container and the computer (I10).
- **CI:** the first run in a kept work folder works and the second one ends with 2 (I1, I2). A CI with a fresh clone never sees this, so it will be reported as "only on my computer".
- **Agent:** it trusts the status of the pasted clang-tidy command (C1), and it takes the 1 of the offered command for an error in the code (I3).
- **Agent with a time limit:** the help says "several times as long as a build". Add that nothing is kept when a run is stopped, so a long one belongs in the background.

## 8. Order of the corrections

1. C1 and C2, because they are false successes.
2. I1, I2 and I3, because correct projects fail.
3. I4, I6 and I7, because they fix exit statuses, which are promises.
4. The rest, mostly one sentence each.

**Try before the design:**
- the exit status of the short clang-tidy command with an unknown `-f` option;
- `ExternalProject` with two runs;
- `WarningsAsErrors: ''` and `HeaderFilterRegex` in the output of `--dump-config` of both versions.

**Not done:** I did not check each scenario for a test in a container, and I did not run `openspec validate`. All four questions are answered. No file, commit or git state was changed.
