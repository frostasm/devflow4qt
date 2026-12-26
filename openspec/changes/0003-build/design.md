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
| `cmake.py` | reads `CMakeCache.txt`, the code model and the log of CMake, and asks CMake for the presets |
| `qt.py` | a Qt as a folder with a version, the comparison of two, the Qts in `~/Qt`, what names a Qt |
| `folder.py` | the state of a build folder, its record `devflow4qt-info.txt`, the lock |
| `data/ask.cmake`, `data/answer.py` | the question for a preset |

## The flow

| # | Step | Ends with |
|---|---|---|
| 1 | arguments, `--qt-path` holds a Qt | 2 |
| 2 | project, programs (`0001-add-cli`) | 1, 2, 3 |
| 3 | the build: a preset, or one of the tool; its folder and settings | 2 |
| 4 | the Qts that are named, compared with each other | 2 |
| 5 | the folder is not reserved and does not hold the project; make it, lock it, read its state | 1 in use, 2 not usable |
| 6 | the named Qts and that of the cache, compared with the Qt of the folder | 2 |
| 7 | configure | 1 or 3 |
| 8 | the Qt that CMake has taken, compared with the expected one; write the record | 1 |
| 9 | build type, generator, sanitizers from the code model; notices | 2 for several configurations |
| 10 | build | 1 |
| 11 | last line | 0 |

A dry run goes through 1 to 6, without making or locking the folder, and prints the commands of 7 and 10.

## Decisions

### 1. CMake answers for a preset

When the project has `CMakePresets.json` or `CMakeUserPresets.json`:

1. `cmake --list-presets=configure` fails when CMake cannot read the files (status 2), and else names the usable presets.
2. If NAME is one of them, `cmake --preset NAME [-D …] -N -C ask.cmake` answers in 0.03 seconds. `-N` loads the preset and the cache and runs nothing of the project; it makes no file and changes no cache (tried).

`ask.cmake` starts `answer.py`, which writes its environment as JSON into a temporary file. The values of CMake are handed to it as additional variables with `cmake -E env`, so that no character needs quoting. It answers: the folder, the
variables that can name a Qt, `CMAKE_INSTALL_RPATH_USE_LINK_PATH`, and the environment of the preset. A preset without a folder answers with the folder of the project and gets `-B build/NAME`; a preset that really names the folder of the project
cannot be told from it, and is treated alike.

The difference between the environment of the answer and that of the tool is what the preset changes. The build gets it too, because `cmake --build` alone does not know the preset.

Rejected: reading the JSON files in Python, which would repeat inheritance, macros, conditions and versions of the format. Without CMake, in a dry run, the tool reads only the names in both files and whether they are valid JSON.

### 2. The state of a folder

| State | How the tool knows it | What follows |
|---|---|---|
| empty | it does not exist, holds nothing, or is `build/` and holds only folders with a `CMakeCache.txt` or a record, or reserved ones | new |
| tried | it belongs to the project, and no configuring has led to an accepted Qt: no `cmake_install.cmake`, or the cache still names the Qt that the record calls refused | new, with `-U` (see 4) |
| accepted | it belongs to the project and has `cmake_install.cmake`, which every generator writes at the end of the first successful configuring (tried) | keeps settings and Qt |
| moved | the cache names another place for the build folder itself (`CMAKE_CACHEFILE_DIR`) | 2, with the command that removes it when it is in the project |
| of another project | `CMAKE_HOME_DIRECTORY` or the record names another one | 2 |
| other files | anything else | 2 |

It belongs to the project when the cache or, without a cache, the record names it, links resolved. A folder with nothing but `CMakeFiles/`, a record or `.cmake/` was interrupted at first: tried.

`devflow4qt-info.txt` has one `name: value` in each line: the project, the folder and version of the Qt or `none`, whether `--qt-path` or `-D` named it, and `state: tried`, `refused` or `accepted`. It is written before the first configuring and again after
step 8, each time as a new file that replaces the old one. Unknown lines are ignored, and a missing one means "unknown".

### 3. The lock is on the folder itself

`flock` on the open folder. Two names for the folder lead to the same lock, `cmake --fresh` does not remove it, and no file is left behind (tried). The keeper inherits the lock and the program does not, so the folder is in use exactly as long as the keeper
stops or waits for its program, and a server that a build step has started cannot hold it.

A run tries for one second before it says that the folder is in use. So it does not fail right after another one was killed, whose keeper needs a moment. Where a file system knows no `flock`, the tool goes on without a lock.

### 4. How a Qt is handed over

`Qt6_ROOT` and `QT_ROOT` in the environment of `cmake`, for configuring only. They win over `CMAKE_PREFIX_PATH` everywhere, count for `find_package(QT NAMES Qt6 Qt5)`, leave the other libraries alone and give no warning about unused variables (tried).
Rejected: `-DQt6_DIR`, which `QT NAMES` ignores, and `-DCMAKE_PREFIX_PATH`, which replaces that of a preset.

- A tried folder gets `-U 'Qt6*_DIR' -U QT_DIR -U 'QT_FEATURE_*'` before every configuring, and `-U` for a compiler that the cache calls `NOTFOUND`. CMake then looks for Qt again, does not mix two of them and keeps all other variables (tried). It is also
  needed for the log: CMake writes a search that fails for the second time only after `-U` (tried).
- `-U` also removes the `Qt6_DIR` of a preset (tried), so then the Qt that the preset names is handed over in the same way.
- A Qt that `--qt-path` or `-D` has named stays in the record and is handed over in every further run, until it was refused.
- With `cmake_minimum_required` below 3.12 CMake ignores the variables. Step 8 notices it, and the message names the reason that CMake has printed.

### 5. What names a Qt

| Name | Weight |
|---|---|
| `--qt-path`, also from the record | direct |
| `Qt6_DIR`, `QT_DIR`, `Qt6_ROOT`, `QT_ROOT` in `-D` or in a preset, also in its `environment` | direct |
| each folder with a Qt 6 in `CMAKE_PREFIX_PATH` of `-D` or a preset, except those that the variable of the caller has | counts when nothing is direct; one of them has to be taken |

Direct names have to agree, or the status is 2. The result is the list of the expected Qts, which is empty when nothing names one. For an accepted folder the Qt of the record has to be in the list, or the list empty. After configuring, the Qt of the cache has to be in it.

A Qt is the folder of its `Qt6Config.cmake`, resolved, and the version in `Qt6ConfigVersionImpl.cmake` or `Qt6ConfigVersion.cmake`. Below a given folder it is looked for in `lib/cmake/Qt6`, `lib64/cmake/Qt6` and `lib/*/cmake/Qt6`. Two are the same when the folder and the first two
numbers of the version are.

After configuring an accepted folder, or one with an expected Qt, every `Qt6<Module>_DIR` of the cache counts as well, when the Qt that it lies in has a `Qt6Config.cmake` of its own. So a module of another Qt is found, and a library of somebody else with a name such as `Qt6Keychain` does not disturb.

### 6. The commands

| Case | Configuring |
|---|---|
| build of the tool, new | `CMAKE_GENERATOR=Ninja CMAKE_PROGRAM_PATH=… cmake -B build/dev -DCMAKE_BUILD_TYPE=Debug -DCMAKE_INSTALL_RPATH_USE_LINK_PATH=ON` |
| build of the tool, accepted | `cmake -B build/dev` |
| preset, new | `CMAKE_GENERATOR=Ninja CMAKE_PROGRAM_PATH=… cmake --preset mine`, with `-DCMAKE_INSTALL_RPATH_USE_LINK_PATH=ON` when the preset does not set it, and `-B build/mine` when it names no folder |
| preset, accepted | `cmake --preset mine` |

Behind them come `-U` and the `-D` of the user; a setting of the tool with the same name is left out. In a pipe `--log-level=NOTICE` is added.

- `CMAKE_GENERATOR` changes only a preset without a generator (tried). For a preset the value of the caller stays, for a build of the tool it is always Ninja.
- `CMAKE_PROGRAM_PATH` leads to the folder that holds only Ninja, before the value of the caller. `-DCMAKE_MAKE_PROGRAM` would break a preset with Makefiles.
- An accepted folder keeps its build program. When that file is gone, it gets `-DCMAKE_MAKE_PROGRAM` with the Ninja of the tool, if its generator is Ninja.
- `asan` gets `CFLAGS`, `CXXFLAGS` and `LDFLAGS` behind the values of the caller, and `CC=gcc CXX=g++` unless the caller has set them: `-fsanitize=address,undefined -fno-omit-frame-pointer`, for C++ also `-D_GLIBCXX_ASSERTIONS`. CMake reads them only for a new cache and does not
  warn about C flags in a project without C, as it would for `-DCMAKE_C_FLAGS`.
- A finding of the sanitizer for undefined behavior does not end the program. That stays the default, because the requirements ask for a report; `test` decides how a finding fails a test.

The build is `cmake --build FOLDER [-j N]`, with the variables of the preset. In a pipe `-- --quiet` is added when the generator is Ninja and `ninja --version` says 1.11 or newer.

### 7. Why configuring failed

The status is 3 only with a proof from this run. The tool remembers the size of `CMakeFiles/CMakeConfigureLog.yaml` before the run and reads what was added.

| Proof | Meaning |
|---|---|
| an event `find-v1` for `CMAKE_C_COMPILER` or `CMAKE_CXX_COMPILER` with `found: false`, or `CC` or `CXX` names a program that is not there and the cache has no compiler | no compiler |
| the last event `find_package-v1` is for `Qt6`, or for `QT` with `Qt6` in its names, it is required and `found: null`, and the cache has `Qt6_DIR-NOTFOUND` or `QT_DIR-NOTFOUND`, and no Qt is expected | no Qt that fits; `version_request` says which one was asked for |

Everything else is 1. CMake 4.1 or newer writes these events; with an older one that a project has named, a failure is 1. The log is YAML, but CMake always writes it in the same form, one key in a line, so a reader for these keys is enough.

When a Qt was found and configuring failed all the same, the output names this Qt and the others in `~/Qt`: a missing module is the usual reason.

### 8. What was built

The query `codemodel-v2` of the file API, for the client `devflow4qt`, is put into the folder before configuring. Its answer gives the build type that counts, also when the project sets it, whether there are several configurations, and the flags of
every target. The cache would say `Debug` for a project that sets Release itself (tried). A build of the tool gets a notice when its build type is another one, or when a target of `asan` is compiled without `-fsanitize=address`.

The version and folder of Qt come from `Qt6_DIR` in the cache.

### 9. Commands that the tool suggests

They are made from the arguments of this run: the same options, with one changed. `--project` and paths stay as the user has written them, so they fit the folder where the user is. A command that removes a folder is shown as `rm -r build/dev && devflow4qt build …`, and only when the
folder is in the project and holds no other build folder.

`~/Qt` is searched for `*/gcc_64`, on arm64 `*/gcc_arm64`, with a Qt 6 in it, the newest first.

## Tests

- The states of a folder and the names of a Qt act on each other: state × who names a Qt × same, other or none × preset or not. PICT chooses the combinations; the expected result comes from the two tables above, written down by hand.
- Stand-ins for Qt are enough for the choice, the refusal and the messages. Real Qt is needed for the library with a QML module, both ways of `find_package`, the run path and the retry with `-U`. These tests carry the mark `qt` and need the variable
  `DEVFLOW4QT_TEST_QT` with the folders of two versions. Without it they are skipped, and the CI fails when it is not set.
- The CI gets a group with the Qt of Ubuntu 24.04 and one that aqtinstall downloads, beside the groups that are there.

## Risks

- The answers of CMake can change with a new version. The tool names its version of CMake, so that comes only with a change of `programs.json`, and the tests run against it. For a version that a project names, the
  tool uses only what CMake 3.24 has, except for the proofs of section 7, which are then missing.
- `Qt6*_DIR` in `-U` also removes the place of a library such as `Qt6Keychain` that a user gave with `-D` in an earlier run that failed. CMake looks for it again; the user can give it once more.
- The notice about `~/Qt` comes in the first run of every new folder. Later runs do not repeat it.
