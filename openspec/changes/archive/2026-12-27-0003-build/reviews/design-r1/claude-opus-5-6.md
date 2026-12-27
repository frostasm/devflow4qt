---
reviewer: claude-code:claude-opus-5-6:high
date: '2026-12-26'
commits: 71120fcf3a369e7fd1111da2dd4654c43abcc98a..2fcb13883d4b66e33be8dd101d08a67bb9f1aff7
---

# Review of the design of `devflow4qt build`

**I could not run anything.** This session allows only git and read/search commands, so CMake, Ninja, uv and Python were not started. Each finding says what it rests on:

- **log**: shown by the existing probe logs.
- **source**: read in the files of CMake 4.4.5.
- **text**: follows from the wording of the design.
- **inferred**: needs a short try first.

## Critical

### 1. The question for a preset also returns the cache, so old values count as names in the preset

**Where:** `0003-build/design.md`, decisions 1 and 5; flow steps 3, 4 and 6.
**Basis:** log and text.

`cmake --preset NAME -N -C ask.cmake` loads the cache of an existing folder. In `probe5.log:43` the answer holds `USER=1`. Only the earlier configuring had set it (`probe5.py:143`), not the preset and not the question (line 151). In the same way, `Qt6_DIR` in the answer can come from the cache, and decision 5 treats it as a direct name of the preset.

- **Wrong success** (scenario "Preset with a new Qt"):
  1. `build/dev` was built with a preset whose `CMAKE_PREFIX_PATH` names 6.8.3. The preset changes to 6.10.1.
  2. The answer holds `Qt6_DIR` = 6.8.3 from the cache, which is direct, so `CMAKE_PREFIX_PATH` no longer counts.
  3. The list is [6.8.3], the folder matches, and the tool builds with 6.8.3 and ends with 0.
- **Refusal without a way out** (scenario "Again after a failure", with a preset):
  1. The first run takes 6.4.2 of the system and fails for a missing module.
  2. `--preset mine --qt-path ~/Qt/6.8.3/gcc_64` finds two direct names and ends with 2. It blames the preset, which names no Qt.

**Write in decision 1:**
> The tool asks twice. The first question, without `-B`, gives only the folder. The second has `-B` with a folder that does not exist, so no cache is loaded. It gives the variables and the environment. Only the second answer says what the preset sets. The options `-D` of this run are not handed to it; they are names of their own.

### 2. What happens when CMake changes the Qt of an accepted folder is not defined, and both readings are wrong

**Where:** decision 2 (state "tried", the record), decision 5, flow steps 7 and 8; scenarios "Project that asks for more" and "Qt that is gone".
**Basis:** log for the behaviour of CMake, text for the rest.

- **Step 8 is not reached.** In `probe6.log:34-41` CMake ends with 1, and the cache already names 6.10.1 while `Qt6Core_DIR` stays at 6.8.3. The flow ends at step 7, and decision 7 names only the Qt that was found. The scenario demands both.
- **Nothing is compared when nobody has named a Qt.** The expected list is then empty. For "Qt that is gone", decision 5 read literally accepts the new Qt.
- **The next run is wrong in either case:**
  - If the record becomes `refused` for 6.10.1, the folder counts as "tried". The next run accepts 6.10.1 in a folder full of files made with 6.8.3 and ends with 0.
  - If the record stays, the cache differs from it. A user who tried a branch that needs 6.9 and went back to `main` gets 2 for ever. The only way out is to remove the folder with all its variables, although the tool itself caused the change.

**Write in decision 2:**
> For an accepted folder the expected Qt is always that of the record. The comparison of step 8 follows every configuring, also a failed one, and comes before decision 7. Before configuring an accepted folder the tool keeps a copy of `CMakeCache.txt`. When the Qt or a module has changed or is gone, it writes the copy back as a new file, leaves the record as it is, builds nothing, ends with 1, and names both. So the same command ends in the same way again, and the folder works again when the reason is gone. `-D` of this run is then not kept, and the message says so.

`Qt6_DIR-NOTFOUND` in an accepted folder needs the same rule. Otherwise decision 7 gives 3 with commands `--qt-path …` that the next run refuses with 2.

## Important

### 3. The table of states has three more sequences with a wrong end

**Where:** decision 2.
**Basis:** text.

| Sequence | What the table gives |
|---|---|
| Build, rename the project, `cmake --fresh -B build/dev` with plain CMake, `devflow4qt build` | The cache names this project, the record the old one: "of another project", 2, and no command that removes it. This contradicts "when the cache or, without a cache, the record names it" |
| Build, `rm build/dev/CMakeCache.txt` (common advice), `devflow4qt build` | `cmake_install.cmake` is there, so "accepted": plain `cmake -B build/dev` without build type, generator and run path |
| `build --qt-path 6.8.3` fails, the developer configures and builds with plain CMake and 6.10.1, `devflow4qt build` | "Accepted", but the record still hands over 6.8.3: refused with 2, although the folder is a valid one of plain CMake |

`state: tried` is written, but no rule reads it. "Refused" means the Qt that CMake took in decision 2 and the named one in decision 4, while the record has room for one Qt.

**Write:**
> Whom a folder belongs to is said by the cache; the record counts only without a cache. "Accepted" needs `CMakeCache.txt` and `cmake_install.cmake`. The Qt of an accepted folder is that of the record when its state is `accepted`, otherwise that of the cache, and the record is then written anew. A folder without a cache but with an accepted record is configured with the settings of the tool, and the Qt of the record is handed over and expected.

See also the first simplification below, which removes `refused`.

### 4. A retry overwrites variables that the user has set

**Where:** decision 6, rows "new"; D25; requirement "Build" ("SHALL keep the variables").
**Basis:** text.

A tried folder gets the command of a new one. The settings of the tool are left out only for a `-D` of *this* run.

**Example:** `devflow4qt build -DCMAKE_BUILD_TYPE=RelWithDebInfo` fails for a typing error in `CMakeLists.txt`. After the correction `devflow4qt build` passes `-DCMAKE_BUILD_TYPE=Debug`. The value is lost without a word. The same happens to `CMAKE_INSTALL_RPATH_USE_LINK_PATH=OFF`.

**Write:**
> A setting of the tool is left out when `-D` of this run sets it, or when the cache already has a value for it that is not empty.

### 5. `-U` removes variables of a preset in every retry, and leaves `Qt6_ROOT` in place

**Where:** decision 4; Risks, second point.
**Basis:** log for `-U` beside a preset (`probe7.log:13-19`), source for the order of the roots (`find_package.rst:504-516`), inferred for the sequences.

- A preset sets `Qt6Keychain_DIR=/opt/keychain/…`. The first run fails for a typing error. From then on every run has `-U 'Qt6*_DIR'`, which removes the value of the preset, so the library is never found. The folder never becomes accepted. The risk section says "the user can give it once more", which does not help here.
- `build -DQt6_ROOT=A` fails for a missing module, then `build --qt-path B` runs. `Qt6_ROOT` stays in the cache, and the CMake variable wins over the environment variable. CMake takes A, and the tool says that the project did not accept B, which is wrong.

**Write:**
> The tool reads the cache and names the variables one by one: `-U` for each `Qt6*_DIR` and `QT_DIR` that is `NOTFOUND` or lies in a Qt (the rule of decision 5), for `Qt6_ROOT` and `QT_ROOT` when this run names another Qt, and for `QT_FEATURE_*`. A variable that the preset sets itself is not removed, except those that name a Qt, which is then handed over.

### 6. A library installed beside the Qt of the system is taken for a module of another Qt

**Where:** decision 5, last paragraph ("does not disturb").
**Basis:** text; the library itself is inferred, it is not installed here.

The rule asks whether the Qt beside the module has a `Qt6Config.cmake`. A distribution puts `Qt6Keychain` into `/usr/lib/x86_64-linux-gnu/cmake/`, right beside `Qt6/Qt6Config.cmake`.

**Example:** The project uses `--qt-path ~/Qt/6.8.3/gcc_64` and Keychain of the system. `Qt6Keychain_DIR` "lies in" 6.4.2, so the tool ends with 1, while plain CMake builds. That is against point 3 of the goal.

**Write:**
> A module counts only when the version in its own `…ConfigVersionImpl.cmake` or `…ConfigVersion.cmake` has the same first two numbers as the Qt beside it. A library of somebody else has a version of its own.

### 7. `CMAKE_PREFIX_PATH` given with `-D` is ignored when the caller has the same value

**Where:** decision 5, third row ("except those that the variable of the caller has").
**Basis:** text.

**Example:** `build/dev` has 6.8.3 and `CMAKE_PREFIX_PATH` is exported for 6.10.1. `devflow4qt build -DCMAKE_PREFIX_PATH=$HOME/Qt/6.10.1/gcc_64` drops the entry, the list is empty, and it builds with 6.8.3 and status 0. The requirement demands 2, because `-D` names another Qt. A preset that sets it in `cacheVariables` has the same fault.

**Write:**
> Folders of the caller are left out only from `CMAKE_PREFIX_PATH` in the `environment` of a preset, where `$penv{}` brings them in. In `-D` and `cacheVariables` every folder counts. The separator is `:` in the environment and `;` in a variable of CMake.

### 8. A Qt from the record can contradict the one that the user names now

**Where:** decision 5, first row ("also from the record | direct"), with "Direct names have to agree".
**Basis:** text.

**Example:** `build --qt-path A` fails for a missing module. The user then runs `build --qt-path B`, runs `build -DQt6_DIR=B/lib/cmake/Qt6`, or writes B into the preset. Read literally, A from the record and B are two direct names, so the status is 2.

**Write:**
> The named Qt of the record counts only for a tried folder, and only when `--qt-path`, `-D` and the preset of this run name none.

### 9. The keeper has no rule for signals that reach it

**Where:** `0001-add-cli/design.md`, decision 7; requirements "Stopping a command" and "One build at a time".
**Basis:** text; the effect is inferred.

- `pkill -f devflow4qt`, or the stop of a container or service, sends SIGTERM to the keeper too, because its command line holds `devflow4qt/keeper.py`. By default it dies at once. The lock is then free, and nobody sends SIGKILL to a build step that ignores SIGTERM.
- If the keeper alone is killed, the tool sees a failed program and ends while Ninja goes on.
- If a signal raises the exception while `Popen()` is still starting the keeper, the tool has no object to wait for and can end before the compilers do.

**Write:**
> The keeper treats SIGTERM, SIGINT and SIGHUP like the end of the pipe, with handlers and not with `SIG_IGN`, because a program inherits an ignored signal. It leaves alone a signal that was ignored from the start. It does not count itself or processes in state `Z`, and after SIGKILL it looks again until nothing is left. When the keeper ends without passing on a status, the tool stops the rest of the session itself in the same way. In the tool a handler only notes the signal; the exception is raised where the tool waits for the keeper, never during its start.

### 10. Values printed as `$NAME` can mean something else in the shell of the user

**Where:** `0001-add-cli/design.md`, decision 6; scenarios "Copying a command" and "Secret in a preset".
**Basis:** text.

- **`PWD`:** The tool runs in `<home>/proj/src`, and a preset sets `QML_DIR` to `${sourceDir}/src/qml`. The value contains `$PWD`, so `QML_DIR="$PWD/qml"` is printed. Pasted in the folder of the project, as the requirement says, it gives `<home>/proj/qml`.
- **Variables of `uv run`:** It sets `VIRTUAL_ENV`, which the shell of the user does not have. A preset with `${sourceDir}/.venv/bin/python` is printed as `"$VIRTUAL_ENV/bin/python"`, which becomes `/bin/python`.
- **Short tokens:** `API_TOKEN` from a `CI_TOKEN` with fewer than 8 characters is printed in plain text.

**Write:**
> A value is replaced by the variable of the same name, by one that is equal to the whole value when its name looks like a secret (`TOKEN`, `KEY`, `SECRET`, `PASS`), whatever its length, or by a part of at least 8 characters. `PWD`, `OLDPWD`, `_`, `SHLVL`, `VIRTUAL_ENV` and names that begin with `UV` are never used.

### 11. `found: false` for a compiler does not prove that none was found

**Where:** decision 7, first row.
**Basis:** source (`CMakeDetermineCompiler.cmake:51-58` and `:73`); that both searches are logged is inferred.

For a second language CMake first searches only the folder of the first compiler, then everywhere. The first search can fail and the second succeed.

**Example:** `CC=/opt/x/bin/clang` without a C++ compiler beside it, and `c++` in `/usr/bin`. The log has `found: false` for `CMAKE_CXX_COMPILER`, then `/usr/bin/c++`. When configuring fails later for another library, the tool ends with 3 and tells the user to install a compiler.

**Write:**
> the *last* event `find-v1` for this variable in this run has `found: false`, and the cache calls it `NOTFOUND`; or …

`probe7.log:8-10` shows no such event, but only because its `grep` expects single spaces. The log file in `work7/a/b` has it.

## Minor

| # | Where | Problem | Text |
|---|---|---|---|
| 12 | Decision 3 | A run waits one second, while the requirement says "at once". After SIGKILL the keeper can need 30 seconds, so the wait does not cover that case either | "It tries once. When the folder is in use, the message says that a stopped build can need up to half a minute." Or change the requirement to "within two seconds" |
| 13 | Decision 3 | `flock` for writing on a folder can fail on NFS with `EBADF`, not only with "not supported" (inferred). The lock is then missing without a word | "Any error other than 'in use' means no lock, and a notice says so." |
| 14 | Decision 4 | With `cmake_minimum_required` 3.10 and no higher maximum, `--qt-path` can never work (`probe5.log:2`), but the notices recommend exactly this option | "The message then shows the command with `-DQt6_DIR=…/lib/cmake/Qt6`, and `-DQT_DIR=…` too for `QT NAMES`." |
| 15 | Decision 4 | Scenario "Link to another Qt" works only when the link itself is handed over. With the resolved path the cache keeps 6.8.3 and the build succeeds | "The path is handed over absolute but not resolved; the record holds the resolved one." |
| 16 | Decision 6 | "`CC=gcc CXX=g++` unless the caller has set them": with only `CC=clang`, C uses Clang and C++ uses GCC | "When the caller has set one of the two, the tool sets neither." |
| 17 | Decision 6 | The replacement of a missing Ninja covers only accepted folders. A tried folder whose Ninja is gone fails in every run | "A folder with a cache keeps its build program …" |
| 18 | Decision 6 | `-DCMAKE_INSTALL_RPATH_USE_LINK_PATH=ON` gives a warning about an unused variable in a project without a target (`probe5.log:8,10`). The user never set it | Name it under Risks, with a notice that this variable comes from the tool |
| 19 | `0001`, decision 1 | `devflow4qt build 2>&1 \| head` or a closed terminal makes the tool's own output fail. An unexpected exception shows a traceback | "`BrokenPipeError` and `EIO` while writing are ignored; the programs are stopped as usual and the status is 1." |

## What could be simpler

- **The state `refused`.** When the Qt of a *new* folder is refused, the tool can remove the `cmake_install.cmake` that this run has just made. "Tried" then has one test: this file is missing. The record needs no second Qt, and a later configuring with plain CMake makes the folder "accepted" by itself. Nothing is lost.
- **Printing parts of values as `$NAME`.** Replacing only the variable of the same name and values that look like secrets would do. Long values of `PATH` stay short, because they have the same name. What gets lost: other long values are printed in full.
- **The keeper.** I see no simpler way that also survives SIGKILL of the tool. Keep it.

## What an implementer has to guess

Beside the findings above:

- What `none` means in the record when a project with an optional Qt 6 finds one later. I would accept it and write it down when nothing has named a Qt, because no files of another Qt are in the folder.
- What standard input of the programs is. I would use `/dev/null`: the keeper has no terminal, and a pasted line may not need input.
- Which part prints the notice of "Systems that were not tested". The design of `0001` does not mention it.
- How the status differs when the keeper cannot start the program at all.
- That a folder in `CMAKE_PREFIX_PATH` can also be `…/lib/cmake`, which CMake accepts (`find_package.rst:390`) and the search of decision 5 does not see.

## Checked without remarks

- **Scenarios:** I went through all of both `spec.md`. Those not named above are covered by the design as far as reading can tell.
- **Requirements:** in the diff since `71120fc` I found no contradiction with the goal or the decision records. Only "at once" (12) does not fit the design.
- **Decisions:** none of D01 to D33 contradicts the goal. D32 deviates from the wording of adr-0006 and says so, so the owner has to confirm it.
- **Claims that the logs support:**
  - `Qt6_ROOT` and `QT_ROOT` win over `CMAKE_PREFIX_PATH`.
  - The lock on the folder survives `cmake --fresh`.
  - `CMAKE_GENERATOR` changes only a preset without a generator.
  - A repeated failure is logged only after `-U`.
  - `uv export` makes no `.venv/`.
  - Progress is shown from a session of its own.
- **Installation of the programs:** a folder for each version with `rename` at the end is sound for interrupted and parallel runs.

## Limits of the check

- Nothing was tried. Before the text is changed, a short try is worth most for 1 (both sequences), 5 (`Qt6_ROOT` in the cache), 6 (a library beside the Qt of the system), 9 (`pkill -f` during a build) and 11.
- I read the earlier `verdicts.yaml` after my list was ready, and only the headings of the earlier reports. No finding repeats a rejected one.
- I saw the changes to `scripts/check_scenarios.py` and its test only in the diff, and did not review them or run the tests.
- NFS, arm64 and CMake older than 4.1 were judged only from the text.
