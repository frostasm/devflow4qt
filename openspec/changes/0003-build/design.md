# Design

How `devflow4qt build` meets its requirements. The command line, the programs, starting and stopping are in the design of `0001-add-cli`. What is marked "tried" was tried on Ubuntu 24.04 with
CMake 4.4.5, Ninja 1.13.0 and Qt 6.4.2, 6.8.3 and 6.10.1.

## Context

CMake knows almost everything that `build` needs, but it says it in different places, and it is silent about two things: that it has taken another Qt than expected, and that a folder was made for something else.
The design asks CMake and reads its files. It repeats no logic of CMake, such as the inheritance of presets.

## Modules

| Module in `src/devflow4qt/` | What it does |
|---|---|
| `build.py` | the flow of the command, the settings of `dev`, `release` and `asan`, the messages |
| `cmake.py` | reads `CMakeCache.txt`, the file API and the log of CMake, and asks CMake for the presets |
| `qt.py` | a Qt as a folder with a version, the comparison of two, the Qts in `~/Qt`, what names a Qt |
| `folder.py` | whom a build folder belongs to, its record `devflow4qt-info.txt`, the lock |
| `data/ask.cmake`, `data/answer.py` | the question for a preset |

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
| 8 | after every configuring, also a failed one: the Qt that CMake has taken, compared with the expected one | 1 |
| 9 | why configuring failed | 1 or 3 |
| 10 | write the record; several configurations, build type, sanitizers | 2 for several configurations |
| 11 | build | 1 |
| 12 | last line | 0 |

A dry run goes through 1 to 6, without making or locking the folder, and prints the commands of 7 and 11.

## Decisions

### 1. CMake answers for a preset

When the project has `CMakePresets.json` or `CMakeUserPresets.json`, `cmake --list-presets=configure` fails when CMake cannot read the files (status 2), and else names the usable presets. If NAME is one of them, the tool asks

`cmake -S PROJECT --preset NAME -N -C ask.cmake`

from an empty temporary folder and with the environment that configuring will have. `-N` loads the preset and runs nothing of the project; it makes no file and changes no cache. Three questions take 0.1 seconds together (all tried):

| Question | Answer |
|---|---|
| as above | the build folder. The temporary folder as the answer means that the preset names none, and then it is `build/NAME` |
| with `-B` for a folder that does not exist | what the preset itself sets. Without this `-B` CMake would mix in the cache of an existing folder, and an old Qt would look like one that the preset names |
| the same, with `<<NAME>>` as the value of every variable `NAME` of the caller | where the parts of the `environment` come from: `API_TOKEN` is `<<CI_TOKEN>>`, `PATH` is `/x:<<PATH>>` |

The third question is asked only when the preset changes a variable. When a condition of the preset makes its answer differ, so that the parts do not give the real value, the tool leaves this variable out of the printed command and says so in a notice.

`ask.cmake` starts `answer.py` with `cmake -E env`, which adds the values of CMake to the environment, and `answer.py` writes all of it as JSON into a temporary file. So no character needs quoting. The options `-D` of this run are not part of
a question; they are names of their own. The variables that the preset changes count for the build too, because `cmake --build` alone does not know the preset.

Rejected: reading the JSON files in Python, which would repeat inheritance, macros, conditions and versions of the format. In a dry run without CMake the tool only sees whether both files are valid JSON. When one of them has a preset NAME, it prints
`cmake --preset NAME` and says that only a real run can find out the folder. When none has it, it prints the build of the tool and says that an included file could name such a preset.

### 2. Whom a folder belongs to, and its Qt

Two questions that do not depend on each other.

**Whom does it belong to?** The cache answers with `CMAKE_HOME_DIRECTORY`, and only without a cache the record. Links are resolved.

| Answer | What follows |
|---|---|
| this project | the folder is used |
| it does not exist, is empty, or is `build/` and holds only folders that belong to this project or are reserved | the folder is used |
| another project, and the cache names another place for the build folder itself (`CMAKE_CACHEFILE_DIR`) | "moved or copied", 2, with the command that removes it when that is allowed (9) |
| another project | 2 |
| nobody: neither a cache nor a record | 2 |

The tool writes the record before anything else into a new folder, so a first run that was interrupted leaves a folder that belongs to the project.

**Which Qt does it have?** The record, when it says `accepted`. Otherwise that of the cache, when plain CMake has generated the folder, which `CMakeFiles/TargetDirectories.txt` tells: every generator writes it at the end, also without rules for the installation (tried).
Otherwise the folder is new.

When the tool refuses the Qt of a new folder after step 8, it removes this file again, which the same run has made. So the folder is still new, and when a developer then configures it with plain CMake, it is a folder of plain CMake.

`devflow4qt-info.txt` has one `name: value` in each line: the project; `state: tried` or `accepted`; the folder of the Qt, resolved, and its version, or `none`; the Qt that `--qt-path` or `-D` has named, as it was written. It is replaced as a whole. Unknown lines are ignored, and a missing one
means "unknown". `none` binds nothing: when the project finds a Qt later, that one is written down.

### 3. The lock is on the folder itself

`flock` on the open folder, tried once. Two names for the folder lead to the same lock, `cmake --fresh` does not remove it, and no file is left behind (tried). The keeper inherits the open folder and the program does not, so the folder is in use exactly as long as the keeper
stops or waits for its program, and a server that a build step has started cannot hold it. It is released only by closing: `LOCK_UN` in one process would release it for the other too.

The message for a folder in use says that a build that was stopped can need up to half a minute. Any other error of `flock`, as on some network file systems, means that there is no lock, and a notice says so.

### 4. How a Qt is handed over

`Qt6_ROOT` and `QT_ROOT` in the environment of `cmake`, for configuring only. They win over `CMAKE_PREFIX_PATH` everywhere, count for `find_package(QT NAMES Qt6 Qt5)`, leave the other libraries alone and give no warning about unused variables (tried).
Rejected: `-DQt6_DIR`, which `QT NAMES` ignores, and `-DCMAKE_PREFIX_PATH`, which replaces that of a preset. The path is absolute but as the user has written it: a link stays a link, so that a link to another Qt is noticed later.

It is handed over when `--qt-path` or `-D` has named it, now or, while this run names none, in the record, and when the preset names one and `-U` is used.

A new folder that already has a cache gets, before every configuring:

- `-U 'Qt6*_DIR' -U QT_DIR -U 'QT_FEATURE_*'`. CMake then looks for Qt again, does not mix two of them and keeps all other variables (tried). It is also needed for the log: CMake writes a search that fails for the second time only after `-U` (tried). When the cache has
  a `Qt6*_DIR` that lies in no Qt, such as `Qt6Keychain_DIR=/opt/keychain`, the variables are named one by one, without this one.
- `-U Qt6_ROOT -U QT_ROOT` when the cache has them and this run names another Qt; there they would win over the environment (tried).
- `-U` for a compiler that the cache calls `NOTFOUND`, for the log.

With `cmake_minimum_required` below 3.12 CMake ignores `Qt6_ROOT`. Step 8 notices it, and the message shows the same command with `-DQt6_DIR=…` in the place of `--qt-path`.

### 5. What names a Qt

| Name | Weight |
|---|---|
| `--qt-path` | direct |
| `Qt6_DIR`, `QT_DIR`, `Qt6_ROOT`, `QT_ROOT` in `-D` or in a preset, also in its `environment` | direct |
| the named Qt of the record of a new folder, when none of the above is there | direct |
| each folder with a Qt 6 in `CMAKE_PREFIX_PATH` of `-D` or of a preset. In its `environment` those that the variable of the caller has do not count | when nothing is direct; one of them has to be taken |

Direct names have to agree, or the status is 2. The result is the list of the expected Qts; it is empty when nothing names one. A folder that has a Qt always expects this one: when the list has only others, or `Qt6_DIR` or `QT_DIR` of the cache lies in another Qt 6, the status is 2.

A Qt is the folder of its `Qt6Config.cmake`, resolved, and the version in `Qt6ConfigVersionImpl.cmake` or `Qt6ConfigVersion.cmake`. Below a given folder it is looked for in `cmake/Qt6`, `Qt6`, `lib/cmake/Qt6`, `lib64/cmake/Qt6` and `lib/*/cmake/Qt6`. Two are the same when the folder and the first two
numbers of the version are.

### 6. Which Qt was taken

| Configuring | Proof |
|---|---|
| succeeded | `cmakeFiles-v1` of the file API lists every file that this run has read, so also each `Qt6…Config.cmake`. No `Qt6Config.cmake` means built without Qt 6. An optional Qt that did not fit is not in the list (tried) |
| failed | `Qt6_DIR`, `QT_DIR` and `Qt6<Module>_DIR` of the cache |

A package `Qt6<Name>` counts as a module only when its version has the same first two numbers as the Qt that it lies beside. So `Qt6Keychain` 0.14, which a distribution puts beside its Qt, does not disturb.

When a Qt was expected and the proof has another one, also for a module, or none:

- **A new folder** stays new (2), and the status is 1.
- **A folder that has a Qt** gets its `CMakeCache.txt` back, which the tool has kept in memory before configuring, and the record stays. The same command then ends in the same way again, and when the reason is gone, such as after a change of the branch, the folder works again without
  compiling everything (tried). The message says that `-D` of this run was not kept.

After a failure this comes before the question why, because the message of CMake in this case is about targets of two Qts and helps nobody. A failure with the expected Qt, or without an expected one, goes to 8.

### 7. The commands

| Case | Configuring |
|---|---|
| build of the tool, new | `cmake -B build/dev -G Ninja -DCMAKE_MAKE_PROGRAM=… -DCMAKE_BUILD_TYPE=Debug -DCMAKE_INSTALL_RPATH_USE_LINK_PATH=ON` |
| build of the tool, not new | `cmake -B build/dev` |
| preset, new | `CMAKE_GENERATOR=Ninja CMAKE_PROGRAM_PATH=… cmake --preset mine -B FOLDER -DCMAKE_INSTALL_RPATH_USE_LINK_PATH=ON` |
| preset, not new | `cmake --preset mine -B FOLDER` |

`-B` is always there, so CMake configures exactly the folder that was checked and locked. Behind it come `-U` and the `-D` of the user. When standard output is no terminal and `--verbose` was not given, `--log-level=NOTICE` is added.

- A setting of the tool is left out when `-D` of this run, the preset or the cache already has a value for it. So `-DCMAKE_BUILD_TYPE=Release` survives a first run that failed.
- The generator of a preset cannot be asked for: the answer is empty for a new folder (tried). `CMAKE_GENERATOR` changes only a preset that names none (tried), and the value of the caller stays. `CMAKE_PROGRAM_PATH` leads to the folder that holds only Ninja; `-DCMAKE_MAKE_PROGRAM` would break
  a preset with Makefiles. A Ninja in `CMAKE_PREFIX_PATH` would win over it, which is a choice of the user.
- A folder with a cache keeps its build program. When that file is gone and the generator is Ninja, it gets `-DCMAKE_MAKE_PROGRAM` with the Ninja of the tool.
- `asan` gets `CFLAGS`, `CXXFLAGS` and `LDFLAGS` behind the values of the caller: `-fsanitize=address,undefined -fno-omit-frame-pointer`, for C++ also `-D_GLIBCXX_ASSERTIONS`. CMake reads them only for a new cache and does not
  warn about C flags in a project without C, as it would for `-DCMAKE_C_FLAGS`. It also gets `CC=gcc CXX=g++` when both are on the computer and the caller has set neither.
- A finding of the sanitizer for undefined behavior does not end the program. That stays the default, because the requirements ask for a report; `test` decides how a finding fails a test.

The build is `cmake --build FOLDER [-j N]`, with the variables of the preset. Under the same condition as `--log-level`, `-- --quiet` is added when the generator is Ninja and `ninja --version` says 1.11 or newer.

### 8. Why configuring failed

The status is 3 only with a proof from this run. The tool remembers the size of `CMakeFiles/CMakeConfigureLog.yaml` before the run and reads what was added.

| Proof | Meaning |
|---|---|
| the last event `find-v1` for `CMAKE_C_COMPILER` or `CMAKE_CXX_COMPILER` has `found: false`, and the cache calls this compiler `NOTFOUND` | no compiler |
| the last event `find_package-v1` is for `Qt6`, or for `QT` with `Qt6` in its names, it is required and `found: null`, the cache has `Qt6_DIR-NOTFOUND` or `QT_DIR-NOTFOUND`, and no Qt is expected | no Qt that fits; `version_request` says which one was asked for |

Everything else is 1, also a `CXX` of the caller that is not there: CMake names it. CMake 4.1 or newer writes these events; with an older one that a project has named, a failure is 1. The log is YAML, but CMake always writes it in the same form, one key in a line, so a reader for these keys is enough.

When a Qt was found and configuring failed all the same, the output names this Qt and the others in `~/Qt`: a missing module is the usual reason.

### 9. Commands that the tool suggests

They are made from the arguments of this run: the same options, with one changed. `--project` and paths stay as the user has written them, so they fit the folder where the user is. A command that removes a folder is shown as `rm -r FOLDER && devflow4qt build …`. FOLDER is quoted, and
absolute unless the user is in the folder of the project. It is shown only when the folder is in the project and holds no other build folder.

`~/Qt` is searched for `*/gcc_64`, on arm64 `*/gcc_arm64`, with a Qt 6 in it, the newest first.

### 10. What was built

The queries `codemodel-v2` and `cmakeFiles-v1` of the file API, for the client `devflow4qt`, are put into the folder before configuring. The code model gives the build type that counts, also when the project sets it, whether there are several configurations, and the flags of
every target. The cache would say `Debug` for a project that sets Release itself (tried).

A build of the tool gets a notice when its build type is another one. `asan` also gets one when a target is compiled without `address` or `undefined` in `-fsanitize=`, or a C++ target without `_GLIBCXX_ASSERTIONS`; it names what is missing and one such target.

## Tests

- Who the folder belongs to, its Qt and the names of a Qt act on each other: folder × who names a Qt × same, other or none × preset or not × what CMake takes. PICT chooses the combinations; the expected result comes from the tables above, written down by hand.
- Stand-ins for Qt are enough for the choice, the refusal and the messages. Real Qt is needed for the library with a QML module, both ways of `find_package`, the run path and the retry with `-U`. These tests carry the mark `qt` and need the variable
  `DEVFLOW4QT_TEST_QT` with the folders of two versions. Without it they are skipped, and the CI fails when it is not set.
- The CI gets a group with the Qt of Ubuntu 24.04 and one that aqtinstall downloads, beside the groups that are there.

## Risks

- The answers of CMake can change with a new version. The tool names its version of CMake, so that comes only with a change of `programs.json`, and the tests run against it. For a version that a project names, the
  tool uses only what CMake 3.24 has, except for the proofs of section 8, which are then missing.
- CMake 3.28 prints the environment of a preset while it configures, with all values (tried by a reviewer). A project that names such a CMake gets this with plain CMake too.
- A project that writes a default for `CMAKE_INSTALL_RPATH_USE_LINK_PATH` into the cache does not get it, because the value of the tool is there first. A plain `set()` wins. `docs/project-interface.md` says so.
- In a project without any target CMake warns that this variable was not used, although the user never set it.
