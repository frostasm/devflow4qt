# Design

How `devflow4qt build` meets its requirements. The command line, the programs, starting and stopping are in the design of `0001-add-cli`. What is marked "tried" was tried on Ubuntu 24.04 with
CMake 4.4.5, Ninja 1.13.0 and Qt 6.4.2, 6.8.3 and 6.10.1.

## Context

CMake knows almost everything that `build` needs, but it says it in different places, and it is silent about two things: that it has taken another Qt than expected, and that a folder was made for something else.
The design asks CMake and reads its files. It repeats no logic of CMake, such as the inheritance of presets.

## Modules

| Module in `src/devflow4qt/` | What it does | What it knows nothing about |
|---|---|---|
| `build.py` | the options, the help and the flow of the command, its last lines | the options of CMake, the record |
| `build_choice.py` | what is built: a preset, or `dev`, `release` or `asan` of the tool, and in which folder | what is in the folder, Qt |
| `found.py` | what is in the build folder, which Qt it keeps, what a failed run leaves there, when it is accepted | how CMake is started |
| `folder.py` | whom a build folder belongs to, where it may be, whether it may be removed, the lock | what is in it |
| `record.py` | the record `devflow4qt-info.txt`, and a cache that is put back; both are written as a whole | what they mean for a run |
| `defines.py` | the form of `-D NAME=VALUE`, and which one counts | what a variable means |
| `cmake_commands.py` | the commands that configure and build, with their options and variables | what CMake answers |
| `sanitizers.py` | how `asan` gets its checks, and which ones a target lacks | when a folder gets them |
| `presets.py` | asks CMake for the presets of the project | what is built with them |
| `cmake.py` | reads what CMake leaves in a folder: `CMakeCache.txt`, the file API and the log; it starts nothing | what it means for a run |
| `qt.py` | a Qt as a folder with a version, the comparison of two, the Qts in `~/Qt`, what names a Qt | builds |
| `qt_choice.py` | what names a Qt for a build, how it is handed over, whether CMake has taken it, the refusal | how a command to paste is made |
| `qt_ways.py` | the ways to a build with another Qt, which the messages offer | whether a Qt is the right one |
| `suggest.py` | a run as a line to paste, with some options changed, also one that removes the folder first; how the shell of the user starts the tool | why it is offered |
| `missing.py` | what the log and the cache of CMake prove to be missing: a compiler, or a Qt that fits | what helps, except for a compiler |
| `foretell.py` | what a dry run says in the place of a result, and what it cannot know | the steps of a run |
| `data/ask.cmake`, `data/answer.py` | the question for a preset | what the answer is for |

## The flow

| # | Step | Ends with |
|---|---|---|
| 1 | arguments, `--qt-path` holds a Qt | 2 |
| 2 | project, programs (`0001-add-cli`) | 1, 2, 3 |
| 3 | the build: a preset, or one of the tool; its folder and what it names | 2 |
| 4 | the Qts that this run names, compared with each other | 2 |
| 5 | the folder is neither reserved nor holds the project; make it, lock it | 1 in use, 2 not usable |
| 6 | whom it belongs to, its Qt; compared with what this run and the cache name | 2 |
| 7 | configure | |
| 8 | after every configuring, also a failed one: the Qt that CMake has taken; is it one, and the expected one? | 1 |
| 9 | why configuring failed | 1 or 3 |
| 10 | several configurations: the folder stays new, so that another generator can still be chosen; else write the record; build type, sanitizers | 2 for several configurations |
| 11 | build | 1 |
| 12 | last line | 0 |

A dry run goes through 1 to 6, without making or locking the folder, and prints the commands of 7 and 11.

## Decisions

### 1. CMake answers for a preset

When the project has `CMakePresets.json` or `CMakeUserPresets.json`, the tool asks

`cmake -S PROJECT --preset NAME -N -C ask.cmake`

from an empty temporary folder. `-N` loads the preset and runs nothing of the project; it makes no file and changes no cache. The questions take 0.1 seconds together (all tried):

| Question | Answer |
|---|---|
| as above | the build folder. The temporary folder as the answer means that the preset names none, and then it is `build/NAME`; a NAME that is no single folder is then refused with 2 |
| with `-B` for a folder that does not exist | what the preset itself sets. Without this `-B` CMake would mix in the cache of an existing folder, and an old Qt would look like one that the preset names |
| the same, with `<<NAME>>` as the value of every variable `NAME` of the caller whose value occurs in one that the preset sets, because a condition of the preset sees the marks too | where the parts of the `environment` come from: `API_TOKEN` is `<<CI_TOKEN>>`, `PATH` is `/x:<<PATH>>` |

When the first question fails, `cmake --list-presets=configure` decides. When it fails too, CMake cannot read the files, and the status is 2. With a line that begins with `"NAME"` the preset is wrong, and the message of CMake is shown with status 2; without one there is no such preset, and NAME is a build of the tool or unknown. The list serves for messages only. Its lines cannot be
taken apart safely, because a name can contain quotes.

The third question is asked only when the preset changes a variable. When a condition of the preset makes its answer differ, so that the parts do not give the real value, the tool leaves this variable out of the printed command and says so in a notice.

**One environment.** The list, the questions and configuring all have the same: that of the caller, with `CMAKE_GENERATOR=Ninja` when the caller has none, and the folder of Ninja in front of `CMAKE_PROGRAM_PATH`. It is the same for a new and an existing folder, where CMake keeps the generator of the cache
(tried), so a preset that uses these variables always means the same folder. Only `Qt6_ROOT` and `QT_ROOT` are added for configuring; a preset that builds its folder from them is not supported.

`ask.cmake` adds all variables of the cache, which are those that the preset sets and a few of CMake itself, such as `CMAKE_ROOT`, to its environment, by number, so that no name can disturb. Then it starts `answer.py`, which writes all of it as JSON into a temporary file. This file is the proof that CMake has answered: with `-N` its status is 0 also after an
error in `ask.cmake` (tried). So no character needs quoting. Where the file is and which Python writes it, CMake gets with `-D`, which wins over a preset that sets the same variables (tried with CMake 3.22 to 4.4). In the environment a preset could change them, and lead the answer into a file of the user. When `answer.py` cannot write, it says so on standard error, and the run ends with 1 and a message about the temporary folder. The options `-D` of this run are not part of
a question; they are names of their own. The variables that the preset changes count for the build too, because `cmake --build` alone does not know the preset.

Rejected: reading the JSON files in Python, which would repeat inheritance, macros, conditions and versions of the format. In a dry run without CMake the tool reads both files itself, but only for the names of the presets that are not hidden, for whether they include others, and for whether they are valid JSON. When one of
them has a preset NAME, or includes others and NAME is no build of the tool, only a real run can find out the folder. The notice that says so has the commands with the word `FOLDER` in its place. They are not printed as commands: without `-B`, a preset that names no folder makes its files beside the sources (tried).
Otherwise the tool prints its own build, and when there are included files, it says that one of them could have such a preset.

### 2. Whom a folder belongs to, and its Qt

**Whom does it belong to?** The cache answers with `CMAKE_HOME_DIRECTORY`, and only without a cache the record. Links are resolved.

| Answer | What follows |
|---|---|
| it was made at another place, and is a build of this project: it names this project, or its place in the project that it names is the same as here | "moved or copied", 2, with the command that removes it when that is allowed (9) |
| this project | the folder is used; a record that names another project does not count |
| it does not exist, is empty, or is `build/` and holds, at any depth, only folders that belong to this project or are reserved | the folder is used |
| another project, also at another place, as a cache that somebody has copied into a folder with other files | 2 |
| nobody: neither a cache nor a record | 2 |

Where the folder was made says `CMAKE_CACHEFILE_DIR`, and without a cache the record, so a project that was moved is seen also when its cache was deleted.

The tool writes the record before anything else into a new folder, so a first run that was interrupted leaves a folder that belongs to the project.

**What is in it?** The first row that fits counts.

| What the folder has | Its Qt | How it is configured |
|---|---|---|
| a record `accepted` and a cache | that of the record | as it is |
| a record `accepted`, no cache | that of the record, which is handed over | with the settings of a new folder and the `-D` of failed runs since then |
| no cache, or the cache that a failed run of the tool has left | none, the folder is new | with the settings of a new folder; after a failed run also with its options and with `--fresh`; without a cache a CMake that does not have this option goes on without it |
| `CMakeFiles/TargetDirectories.txt`, which every generator writes at the end, also without rules for the installation (tried) | that of the cache: plain CMake has made it | as it is |
| anything else: plain CMake has failed, or the tool was killed | none, the folder is new | with the settings of a new folder that the cache lacks |

`--fresh` makes CMake forget the cache, and the tool gives the options of the failed runs again. So a retry is the same as a first run: no Qt of the first try is left, CMake looks for everything again and writes it into its log, and no `-D` of the user is lost (tried). The cache of a
failed run of plain CMake can hold variables that the tool does not know, so it stays.

**The record** `devflow4qt-info.txt` has one `name: value` in each line and is replaced as a whole. Unknown lines are ignored, a missing one means "unknown".

- Always: the project, the folder itself, and `state: tried` or `accepted`.
- `accepted`: the folder of the Qt, resolved, with its version, or `none`, which binds nothing until plain CMake has given the folder a Qt that is there; and the path of `--qt-path`, absolute, with its links as they were written, when the Qt was named so. After a failed run in a folder without a cache also its `-D`.
- `tried`: `--qt-path` and the `-D` of the failed runs, the later one for the same name, and the time of change of the `CMakeCache.txt` that the tool has left. When it differs, somebody else has configured since.
  In a folder where plain CMake has failed the time is never written: the variables of plain CMake would get lost with the next `--fresh`.

When a Qt was refused (6), the options that name one are not written down; a `CMAKE_PREFIX_PATH` keeps its folders without a Qt. So a name that does not fit does not come back.

The options of failed runs count only as long as nobody else has configured the folder, and never for a variable that the preset sets, because a preset sets its own values again in every run. A notice names those that count again: whoever has stopped a run because of a wrong option would be surprised otherwise.

### 3. The lock is on the folder itself

`flock` on the open folder, tried once. Two names for the folder lead to the same lock, `cmake --fresh` does not remove it, and no file is left behind (tried). The keeper inherits the open folder and the program does not, so the folder is in use exactly as long as the keeper
stops or waits for its program, and a server that a build step has started cannot hold it. It is released only by closing: `LOCK_UN` in one process would release it for the other too.

The message for a folder in use says that a build that was stopped can need up to half a minute. Some network file systems have no locks and say so (`ENOLCK`, `ENOTSUP`,
`ENOSYS`, `EINVAL`); then the tool goes on, and a notice says that it cannot see another run. Any other error is a failure.

### 4. How a Qt is handed over

`Qt6_ROOT` and `QT_ROOT` in the environment of `cmake`, for configuring only. They win over `CMAKE_PREFIX_PATH` everywhere, count for `find_package(QT NAMES Qt6 Qt5)`, leave the other libraries alone and give no warning about unused variables (tried).
Rejected: `-DQt6_DIR`, which `QT NAMES` ignores, and `-DCMAKE_PREFIX_PATH`, which replaces that of a preset. The path is absolute but as the user has written it: a link stays a link, so that a link to another Qt is noticed later.
For every direct name it is the folder of the Qt, as `--qt-path` names it, and that of `Qt6Config.cmake` only when the folder has several Qts. The tools, such as `moc`, are packages of their own, which CMake looks for below `Qt6_ROOT` first and then in `CMAKE_PREFIX_PATH`: with the folder of `Qt6Config.cmake` it took them from another Qt, and the compiler failed (tried).

It is handed over

- for a new folder whenever there is a direct name (5), no matter who gives it. Also a preset with `Qt6_DIR` needs it, because of `QT NAMES`;
- for a folder that has a Qt always. The cache leads CMake only to what was found before: when a project later asks for another module, CMake took `moc` and all other tools from the Qt of the caller, and nobody noticed (tried with 6.8.3 and 6.10.1).

In a folder where plain CMake has failed, and when this run names a Qt, `-U` removes the variables of every other Qt that this failed run has left in the cache: `Qt6_DIR`, `QT_DIR`, `Qt6_ROOT`, `QT_ROOT` and those of its packages, also of its tools. CMake would keep them, although another Qt is named (tried). All other variables of plain CMake stay.

In a folder that is not configured with `--fresh`, `-U` also removes `Qt6_DIR`, `QT_DIR` and the compilers when the cache calls them `NOTFOUND` and this run gives them no value, with `-D` or by the preset, and nothing else. CMake searches for them in each run anyway, but writes into its log only what differs from the cache: without `-U` the second run of the same failure would end with 1 (tried), also in a folder that was built before the project needed a Qt.

With `cmake_minimum_required` below 3.12 CMake ignores `Qt6_ROOT`. Step 8 notices it, and the message shows the same command with `--qt-path` and `-DCMAKE_POLICY_DEFAULT_CMP0074=NEW`, which stays in the cache (tried, also with `QT NAMES`). Rejected: `-DQt6_DIR=…` and `-DQT_DIR=…`, with which
CMake still takes the tools from the Qt of the caller, and the compiler fails (tried with 6.8.3 and 6.10.1). The tool does not set this variable itself, because it changes how the project finds all its other libraries.

### 5. What names a Qt

| Name | Weight |
|---|---|
| `--qt-path` | direct |
| `Qt6_DIR`, `QT_DIR`, `Qt6_ROOT`, `QT_ROOT` in `-D` or in a preset, also in its `environment` | direct |
| each folder with a Qt 6 in `CMAKE_PREFIX_PATH` of `-D` or of a preset. In its `environment` those that the variable of the caller has do not count | counts when nothing is direct: when CMake takes a Qt 6, it has to be one of them |

A `-D` replaces the value of the preset for the same variable, as in CMake (tried), also as a name of a Qt. A message that says to leave out an option also names the preset, when that would name another Qt then. An offered command keeps a `-D` without a value, which takes back a name of the preset.

The names of this run come first. Only when it has none of them, and the options of the failed runs are given again (2), those in the record count, with the same weight.
When this run names a Qt, the names of the failed runs are not given again; a `CMAKE_PREFIX_PATH` among them stays beside a direct name, because it can lead to other libraries too.

CMake separates the folders of a variable of the environment only at `:` and those of `-D` and of a preset only at `;` (tried), and so does the tool. When `Qt6_DIR` or `Qt6_ROOT` in `-D` leads to no Qt 6, the status is 2, because CMake would silently take another one (tried). In a preset this is no error:
it can be meant for another computer. When a folder without a Qt holds the kits of several systems, the message names only that of this computer, if it is there.

Direct names have to agree, or the status is 2. The result is the list of the expected Qts; it is empty when nothing names one. A folder that has a Qt always expects this one: when the list has only others, or `Qt6_DIR` or `QT_DIR` of the cache lies in another Qt 6, the status is 2.

A Qt is the folder of its `Qt6Config.cmake`, resolved, and the version in `Qt6ConfigVersionImpl.cmake` or `Qt6ConfigVersion.cmake`. Below a given folder it is looked for in `cmake/Qt6`, `Qt6`, `lib/cmake/Qt6`, `lib64/cmake/Qt6` and `lib/*/cmake/Qt6`. Two are the same when the folder and the first two
numbers of the version are. When the cache names a folder that has no `Qt6Config.cmake` any more, this is still the Qt of the folder, without a version, and no other one is the same. A relative path in the cache counts from the project, because CMake leaves it as it was given (tried).

### 6. Which Qt was taken

| Configuring | Proof |
|---|---|
| succeeded | `cmakeFiles-v1` of the file API lists every file that this run has read, so also each `Qt6…Config.cmake`. No `Qt6Config.cmake` means built without Qt 6. An optional Qt that is too old is not in the list (tried) |
| failed | `Qt6_DIR`, `QT_DIR` and `Qt6<Module>_DIR` of the cache, when they name a folder. `NOTFOUND`, or no entry because CMake has stopped before it looked for Qt, proves nothing here and goes to 8 |

A package `Qt6<Name>` counts as a module only when its version has the same first two numbers as the Qt that it lies beside. So `Qt6Keychain` 0.14, which a distribution puts beside its Qt, does not disturb. `Qt6HostInfo` and `Qt6<Name>Tools` do not count, except for the libraries `Qt6Tools`, `Qt6UiTools` and `Qt6ShaderTools`, because a build for another system takes them from
the Qt of this computer.

The Qt is refused with status 1 when

- the proof has two Qts, no matter whether anybody has named one;
- it is not an expected one;
- nothing was taken, although configuring succeeded or a required search has found no Qt that fits, and a direct name of this run or of the failed ones is there.

A folder that has a Qt and takes none, because the project was told to do without, is built without Qt 6 and keeps the Qt in its record.

After a refusal, after a required search that finds no Qt (8), and also when a run is stopped while CMake configures:

- **A new folder** stays new: the record says `tried` and has the time of the cache.
- **A folder that has a Qt** gets its `CMakeCache.txt` back, which the tool has kept in memory before configuring; when it had none, the new one is removed. The record stays. The same command then ends in the same way again, and when the reason is gone, such as after a change of the branch, the folder works
  again without compiling everything (tried). The message says that `-D` of this run was not kept. When an accepted folder had no cache, every failure removes the new one, because it would hide that the settings of a new folder are still due. The record gets the `-D` of the run before CMake starts, so they count again after a failure or a stop, but not after a refusal.
- **A folder in which plain CMake has failed** gets its `CMakeCache.txt` back only after a refusal, with all that a developer has set there. After a stop or another failure the new one stays, which has these variables too. `CMakeFiles/TargetDirectories.txt` of the refused run is removed: with it the folder would look like one that plain CMake has configured.

A `CMAKE_PREFIX_PATH` is weaker than `Qt6_ROOT` of the caller. When this variable has led CMake to the other Qt, and no search has ruled the named one out, the message names the variable instead of saying that the project did not accept the Qt, and offers `--qt-path`, which wins over it. The same when only one of the two searches of `find_package(QT NAMES …)` follows this variable, so that CMake has taken two Qts.

After a failure this comes before the question why, because the message of CMake in this case is about targets of two Qts and helps nobody.

### 7. The commands

| Case | Configuring |
|---|---|
| build of the tool, new | `cmake -B build/dev -G Ninja -DCMAKE_MAKE_PROGRAM=… -DCMAKE_BUILD_TYPE=Debug -DCMAKE_INSTALL_RPATH_USE_LINK_PATH=ON` |
| build of the tool, not new | `cmake -B build/dev`, with the variables of 4 when it has a Qt |
| preset, new | `env CMAKE_GENERATOR=Ninja CMAKE_PROGRAM_PATH=…:"$CMAKE_PROGRAM_PATH" cmake --preset mine -B FOLDER -DCMAKE_INSTALL_RPATH_USE_LINK_PATH=ON` |
| preset, not new | the same without `-D` |

`-B` is always there, so CMake configures exactly the folder that was checked and locked. It is relative to the project, which is easy to read, except when the path begins with `-` or with `~`, which CMake replaces with the home folder (tried). `--fresh` comes first when 2 says so. Behind it stand the `-D` of the failed runs and those of this run. When standard output is no terminal and `--verbose` was not given, `--log-level=NOTICE` is added.

- A setting of the tool is left out when `-D`, the preset or a cache that stays has a value for it that is not empty. A failed run of plain CMake leaves an empty build type (seen in a cache). `-G` and `-DCMAKE_MAKE_PROGRAM` are left out together when a cache that stays names a generator.
- The generator of a preset cannot be asked for: the answer is empty for a new folder (tried). `CMAKE_GENERATOR` changes only a preset that names none (tried), and the value of the caller stays. `CMAKE_PROGRAM_PATH` leads to the folder that holds only Ninja; `-DCMAKE_MAKE_PROGRAM` would break
  a preset with Makefiles. A Ninja in `CMAKE_PREFIX_PATH` would win over it, which is a choice of the user.
- A folder with a cache keeps its build program. When that file is gone and the generator is Ninja, it gets `-DCMAKE_MAKE_PROGRAM` with the Ninja of the tool.
- `asan` gets `CFLAGS`, `CXXFLAGS` and `LDFLAGS` behind the values of the caller: `-fsanitize=address,undefined -fno-omit-frame-pointer`, for C++ also `-D_GLIBCXX_ASSERTIONS`. CMake reads them only for a new cache and does not
  warn about C flags in a project without C, as it would for `-DCMAKE_C_FLAGS`. It also gets `CC=gcc CXX=g++` when both are on the computer and the caller has named no
  compiler: neither with `CC` or `CXX`, nor with `-D` for `CMAKE_C_COMPILER`, `CMAKE_CXX_COMPILER` or `CMAKE_TOOLCHAIN_FILE`. Two compilers would mix two versions of the sanitizers, and the program would end at its start (tried).
  In a folder where plain CMake has failed, CMake takes the flags only where its cache has none yet, so `asan` can lack the sanitizers there; the notice of decision 10 says so.
- A finding of the sanitizer for undefined behavior does not end the program. That stays the default, because the requirements ask for a report; `test` decides how a finding fails a test.

The build is `cmake --build FOLDER [-j N]`, with the variables of the preset. Under the same condition as `--log-level`, `-- --quiet` is added when the generator is Ninja and `ninja --version` says 1.11 or newer. The Ninja that is asked is the one
that the cache of the folder names, which can be older than that of the tool. That of the tool is not asked, because its version is known. A dry run cannot know the generator of a preset in a new folder, and starts no build program that the project names; it leaves `-- --quiet` out and
says so.

### 8. Why configuring failed

The status is 3 only with a proof from this run. The tool remembers `CMakeFiles/CMakeConfigureLog.yaml` before the run, its content and its time, and reads what was added. The size alone is not enough: after `--fresh` the same failure writes the same bytes again (tried).

| Proof | Meaning |
|---|---|
| the last event `find-v1` for `CMAKE_C_COMPILER` or `CMAKE_CXX_COMPILER` has `found: false`, and the cache calls this compiler `NOTFOUND` | no compiler |
| the last event `find_package-v1` is for `Qt6`, or for `QT` with `Qt6` in its names, it is required and `found: null`, the cache has `Qt6_DIR-NOTFOUND` or `QT_DIR-NOTFOUND`, | no Qt that fits; `version_request` says which one was asked for, with `EXACT` and the upper end of a range |

When no Qt fits and a direct name is there, the status is 1 all the same: the project did not accept the named one. For a folder that has a Qt, the commands also remove the folder (9). When no Qt in `~/Qt` fits such a folder, the last line has this command with the word `FOLDER` for the Qt that has to be installed. When the preset names the Qt of the folder, the message says to name another one there, and has the command that removes the folder and builds this preset: the new name alone would be refused.

Everything else is 1, also a `CXX` of the caller that is not there: CMake names it. CMake 4.1 or newer writes these events; with an older one that a project has named, a failure is 1. The log is YAML, but CMake always writes it in the same form, one key in a line, so a reader for these keys is enough.

When a Qt was found and configuring failed all the same, the output names this Qt and the others in `~/Qt`: a missing module is the usual reason.

### 9. Commands that the tool suggests

They are made from the arguments of this run: the same options, with one changed. `--project` and paths stay as the user has written them, so they fit the folder where the user is. `uv run` and `uvx` put the folder with the command `devflow4qt` only into the `PATH` of the tool (tried), so the shell of the user
does not know it; then the line begins with the Python of the tool and `-P -m devflow4qt`. Without `-P`, a file of the project such as `json.py` would take the place of a module of Python (tried). `uv run --with` and `--isolated` give the tool an environment that is
gone after the run (tried): then no command that removes a folder is shown.

A command that removes a folder is shown as `rm -rf FOLDER && devflow4qt build …`. Without `-f`, `rm` asks for every object of git below `_deps/`. FOLDER is quoted, and
absolute unless the user is in the folder of the project. When the user is in the build folder, a line that removes it begins with `cd PROJECT`, and its paths are absolute. It is shown only when the folder

- is in the project, and looks like a build: it has a record or `CMakeFiles/`;
- holds no other build folder. Only a cache below `_deps/` or `CMakeFiles/` is a part of the build itself. Any other one counts as another build, also that of an `ExternalProject`: where its sources are does not prove whose it is;
- holds no folder that the tool keeps for itself, such as `build/install`;
- holds no repository and no `CMakePresets.json` outside of `_deps/` and `CMakeFiles/`, and no file that git knows. Conan writes such presets there, and those of the project include them (tried). Without a repository around it this is not asked. When git gives no answer, also because it is not on the computer, the command is not shown. The question leaves out the variables with which git tells its hooks another repository;
- holds nothing that the next run needs: the Python of the tool, `--project`, `--qt-path`, a path in a `-D` or in a variable of the preset, also of its environment, or the file of the tool chain that the cache names, which Conan writes into the build folder. A relative name of this file counts from the build folder too.

Files of the user in it that git does not know cannot be told from those of a build step, so each message says that everything in the folder is removed.

`~/Qt` is searched for `*/gcc_64`, on arm64 `*/gcc_arm64`, with a Qt 6 in it, the newest first.

### 10. What was built

The queries `codemodel-v2` and `cmakeFiles-v1` of the file API, for the client `devflow4qt`, are put into the folder before configuring. The code model gives the build type that counts, also when the project sets it, whether there are several configurations, and the flags of
every target. The cache would say `Debug` for a project that sets Release itself (tried).

A build of the tool gets a notice when its build type is another one. `asan` also gets one when a target is compiled without `address` or `undefined` in `-fsanitize=`, or a C++ target without `_GLIBCXX_ASSERTIONS`, for which the last `-D` or `-U` counts, whatever its value (tried); it names what is missing and one such target.

## Tests

- Who the folder belongs to, its Qt and the names of a Qt act on each other: folder × who names a Qt × same, other or none × preset or not × what CMake takes. PICT chooses the combinations; the expected result comes from the tables above, written down by hand.
- All options and states of a project together keep general rules, which need no result: a dry run says what the real run does and changes nothing, a wrong value ends with 2, the same command ends in the same way again, nothing outside of the build folder
  changes. PICT chooses the rows, and `tests/rules.py` holds the rules, for the next commands too.
- Stand-ins for Qt are enough for the choice, the refusal and the messages. Real Qt is needed for the library with a QML module, both ways of `find_package`, the run path and the retry with another Qt. These tests carry the mark `qt` and need the variable
  `DEVFLOW4QT_TEST_QT` with the folders of two versions, the older one first. Without it they are skipped, and the CI fails when it is not set.
- The CI gets one group more, with the packages of Qt 6.4 of Ubuntu 24.04 and a 6.8.3 that aqtinstall downloads.

## Risks

- The answers of CMake can change with a new version. The tool names its version of CMake, so that comes only with a change of `programs.json`, and the tests run against it. For a version that a project names, the
  tool uses only what CMake 3.24 has, except for the proofs of section 8, which are then missing.
- Every CMake below 4.0 prints the environment of a preset while it configures, with all values (tried with 3.22 to 4.4). A project that names such a CMake gets this with plain CMake too, and the README says it.
- A project that writes a default for `CMAKE_INSTALL_RPATH_USE_LINK_PATH` into the cache does not get it, because the value of the tool is there first. A plain `set()` wins. `docs/project-interface.md` says so.
- In a project without any target CMake warns that this variable was not used, although the user never set it.
- A project that looks for Qt 6 only if it is there, with a module that is missing, goes on without Qt 6. CMake has read `Qt6Config.cmake` all the same, and neither its files nor its log show the difference (tried), so the last line names this Qt.
- When a wrong Qt was refused after CMake had generated the build, its rules stay until the next configuring. Plain `cmake --build` configures first, because the cache is newer; a project with `CMAKE_SUPPRESS_REGENERATION` switches that off.
- A retry needs `--fresh`, which CMake has since 3.24. With an older one that a project names, a run after one that has failed and left a cache ends with 2 before CMake is started, with the command that removes the folder.
