# Design

How `devflow4qt check` works. The requirements are in `specs/`, what a user can notice in `decisions.md`. "Tried" means on Linux with Python 3.12, clang-tidy 18.1.3 and 23.1.8, GCC 13.3, CMake 4.4.5 and Qt 6.8.3.

## Context

Nearly all parts are there. `build.make()` configures and builds with what a command adds to it (`Steps`), `testing.py` adds the tests, `formatting.py` finds out what the formatters would change, `sources.py` knows the files of the project, `record.py` writes into each build folder whom it belongs to.
New are: two builds in folders of the tool, which it may empty; clang-tidy; and a run that goes on after a failure and says at the end what came out.

## Modules

| Module | Task |
|---|---|
| `checking.py` | new, the command `check`: its arguments, the order of a run, which steps run |
| `check_step.py` | new: what a run knows of a step, and choosing the files that only git can name |
| `check_result.py` | new: what has become of each step, the lines about it, the last line, the exit status, the command that runs the rest again |
| `check_builds.py` | new: the builds `strict-gcc` and `asan` of `check`, their Qt, what `Steps` do for them, the lines about them |
| `check_folders.py` | new: the lock of `build/check`, which folders may be emptied, and emptying them |
| `check_files.py` | new: the list of the files of the project before and after a run |
| `analyzing.py` | new, the step `clang-tidy`: the sources, the runs, the findings that count, the commands for single sources |
| `clang_tidy.py` | new: the command line of clang-tidy, its settings, the parts of its output |
| `compile_commands.py` | new: the commands of a build, and the copy of them for clang-tidy |
| `at_once.py` | `at_once()` of `formatters.py`, with the number of jobs, a call for each answer and one while it waits |
| `formatting.py` | choosing, looking at the settings and formatting become three operations of one object, which `format` and the step `format` use |
| `sources.py` | the sources that have a `.clang-tidy`; errors of their own for "no settings" and "no repository" |
| `build.py`, `build_choice.py`, `cmake_commands.py` | `make()` in three parts; a build that a command brings along, with its place and its defaults; options for Ninja and Make |
| `testing.py`, `testing_result.py`, `ctest.py` | the chosen tests apart from the arguments of the run; the result as data before it becomes a message; the commands of the tests |
| `sanitizers.py`, `cmake.py` | which targets are without the sanitizer for addresses, without that for undefined behavior and without `-Werror`, also because of `-w`; the compiler and its version from the file API |
| `process.py` | variables of the caller that do not count for a run; a lock for `ask_bytes()` |
| `programs.py`, `data/programs.json` | clang-tidy |

## Decisions

### 1. The order of a run

1. Arguments, the names of the steps, the folder of the project. The variables that do not count go (2). When the run builds and `build/check` is there, its lock is taken, so that a second `check` ends at once.
2. The list of all files that git names, with size and time. What `format` and `clang-tidy` have to look at. A named step without settings ends the run here.
3. The programs of each step, one step after the other. A `ToolError` with status 2 ends the run; every other one becomes the result of the steps that need this program.
4. A look at everything that can be wrong: the settings files of the formatters and of clang-tidy, and the plan of each build (2). A `ToolError` with status 2 ends the run. Every other one becomes the result of its step, which then does not start.
5. The folders of all builds of this run are looked at, and only then emptied (3). `build/check` is made and locked when it was not there. A build that is known not to start, such as when CMake cannot be installed, keeps its folder. That there is no compiler only CMake can say, so the folder is empty then.
6. The steps in their order. A `ToolError` is the result of its step, whatever its status is. `Stopped` and `LostOutputError` end the run; the text of `Stopped` names the step.
7. The list of 2 again, the notices, the lines of all steps, the last line.

A dry run looks at the folders of 5 without the lock and empties none, and prints the commands instead of 6. In 4 it starts no formatter and no analyzer that is not installed. It ends with 2 where a real run does, otherwise with 0.

The status 2 comes only from 1 to 5. What an answer of git leaves open there ends the run with 1 or 3 only where folders have to be emptied.

### 2. The builds

- `make()` becomes three functions: which build, with its programs and its Qt; the plan for a folder in a given state (`Found`), with the command that configures; and carrying the plan out. `build`, `test` and `run` call them one after the other behind the lock of the build folder, so nothing changes for them.
  `check` makes the plan of a new folder, `Found(Content.NEW, {}, None)`, for each build before it empties anything, and carries out this same plan in the step. So nothing is decided or said twice. A preset with several configurations ends the plan as far as its generator is known; otherwise the step fails.
- A build that a command brings along has a name, a place below `build/check`, a build type and defaults for variables of CMake. It does not enter the builds of the tool that `--preset` knows. `check_place()` allows this one place for it. A preset of the project with its name counts, with `-B` for the folder of `check`.
- What the tool sets fills only what `-D` and the preset leave open; an empty value there counts as set: for `strict-gcc` the build type `Release`, `CMAKE_COMPILE_WARNING_AS_ERROR=ON` and, when `clang-tidy` runs, `CMAKE_EXPORT_COMPILE_COMMANDS=ON`. For `asan` a preset counts as it is, as in `build`.
- The compiler: `CC=gcc` and `CXX=g++`, as `sanitizers.py` does it for `asan`: only when the caller, `-D` and the preset, also its environment, name none, and both are there.
- The Qt of `dev`: when nothing names a Qt for a build, its choice becomes that of the build `dev`. `choose_build("dev")` names the folder, without its notices. When `find_owner()` says that it is ours, `Found.qt` has the Qt, from the record or from the cache of plain CMake. A folder that is not there, was never configured, was moved or belongs to another project has none, and neither has one that was built without Qt. A Qt that is not on the computer any more ends the run with 2. When CMake takes no Qt at all, although `dev` has one, that is no error: an option can switch off the part that needs it.
- The variables that do not count are removed from the environment of the tool itself at the begin of the run, and `CCACHE_DISABLE=1` is set there. So presets, the questions of the tool, its own decisions such as `sanitizer_variables()`, and every program see the same, and a value that a preset sets stays. `process.py` remembers both, and `Command.text()` prints them: `env -u CXXFLAGS CCACHE_DISABLE=1 …`. Otherwise ccache could answer a pasted line from its store.
- After an error the build goes on: `-k 20` for Ninja, behind the same `--` as `--quiet`. For Make, which only a preset or a variable of the caller can choose, nothing.
- `build` and `test` are one carrying out, `asan` is another one. `Steps` of `check` hold those of `test`. For `strict-gcc` they ask about tests only after the build: it has to be built anyway, and so no error of CTest can become one of `build`. The result of `build` is noted before the tests begin.
  For `asan` they ask before the build, as `test` does, and end it when there is certainly no test.
- The sanitizer for addresses has to be in one target. That is known before the build. And when tests that can run start programs of targets, it has to be in one of these: the first word of a command that is such a program counts, because of `cmake -E env … app`, and the words behind it are only arguments. CTest names no command as long as the program of a test is not built (tried), so it is asked once more after the build, before a test runs.
- The line about a build has the folder, the build type, the Qt (as `build` says them), and the compilers with their versions (the object `toolchains` of the file API), when they are known. It names the targets of which a part has no `-Werror` after all its flags, or says that none has it. `-w` is a lack too, because GCC then warns about nothing. `-Wno-error=NAME` is none. `-Wno-error` in `target_compile_options()` ends nothing: CMake puts its own `-Werror` behind it (tried), so only the variable or the property `COMPILE_WARNING_AS_ERROR` of a target leaves one out.
- Messages of `build` that offer another folder or remove this one, such as those of `report_lacking_checks()` and `name_other_qts()`, do not come for these builds.

### 3. Folders

- There is one lock, that of `build/check` itself, for the whole run. The folder is never removed, because the lock would go with it (tried). The builds get this open folder as their lock instead of one of their own, so every keeper holds it, and `ask_bytes()` hands it to clang-tidy too. When the tool is killed, the next `check` cannot begin before the last program that builds, tests or analyzes has ended; a formatter, which only reads sources, has no lock. No other command uses these folders.
- `build/check` and each folder in it must be no link. `build` may be one.
- The proof that a folder was made by a `check` is its record, `devflow4qt-info.txt`, a file and no link: only `check` writes one whose folder is `build/check/<name>` of its project. A `CMakeCache.txt` proves nothing. The recorded folder has to be `build/check/<name>` of the recorded project, as the paths are written. When the recorded folder still leads to this very folder, the recorded project has to be this one (`samefile()`). Otherwise the project had another path, as in a container, and this folder has to be in this project, links resolved.
- `make()` writes the record before it starts CMake, and emptying removes it last. So a run that was killed at any moment leaves an empty folder, perhaps with a rest of writing a record that `is_leftover()` knows, or one with its record.
- Also refused with 2: a file in it that git knows; a mount point at the folder or below it (`/proc/self/mountinfo`, where a space is `\040`; a system without this file can empty no folder that holds something); and what the run needs, as far as it can be known: the paths that `suggest.py` looks at before it offers to remove a folder, also those in the variables of the caller that CMake can read for a new build: `CC`, `CXX`, all that begin with `CMAKE_`, and all that end with `_ROOT` or `_DIR`, because that is how a package is named, the current folder of the user, and the programs of the tool. What only the old cache names is not needed: a project can fetch its toolchain file into the build. Other builds and repositories in it are no reason, because `FetchContent`, `ExternalProject` and tests of a project make them.
- git is asked at the resolved place, in every repository that is around it: an inner one does not tell what an outer one tracks. The question has the whole path of the folder, so git refuses to answer when its work tree is elsewhere. Without its answer the run ends with 3 or 1.
- All folders are looked at before the first one is emptied. Each is opened without following a link before the look; the record is read and the entries are removed through this open folder (`dir_fd`), so a folder that somebody puts in its place meanwhile is not touched. A folder in it that nobody may write, as a test can leave it, gets this right first. A build begins only when its path still leads to the folder that was emptied, and nothing is in it; otherwise the step fails.
- An error while emptying ends the run with 1 and names the path. The record is still there, so the next run can go on.
- The printed line, below one that says what it is for, is `find FOLDER -xdev -mindepth 1 ! -path FOLDER/devflow4qt-info.txt -delete`, with the whole path, so that it can empty nothing in another project; it does not follow links either and leaves the proof. A dry run prints it only for a folder that a real run would empty.
- The message for a folder without a record says what helps: look into it, and move it away or remove it.

### 4. Step `format`

- Choosing the files, looking at the settings and formatting happen at three moments of a run, with the same object, which keeps the prepared formatters and their temporary folder. `format` calls all three and then replaces the files; its dry run and the step only name them.
- "No settings" and "no repository" are errors of their own: a named step ends with 2 then, another one is left out. When the settings leave out every file, it is the same. When only formatting shows that nothing is left to look at, a named step has failed.
- Without git nobody knows the files. Then the folder of the project, without its build folders, and those above it are searched for settings files by their names: with one the step could not run, without one it is left out. The same for `clang-tidy`.

### 5. Step `clang-tidy`

- Sources: the names of C and C++ that a compiler gets (`.c`, `.cc`, `.cpp`, `.cxx`, `.C`), no headers, chosen as for `format`, with `.clang-tidy` as the name of the settings. Modules of C++ (`.ixx`, `.cppm`) are left out with a notice, because clang cannot read those of another compiler. A header in a folder that the project includes with `SYSTEM` has no findings: clang leaves it out, and the project has said so.
- The settings: `clang-tidy --dump-config FILE --` for each settings file. An `Error parsing` on standard error, or another error there, is the only sure sign of a broken file (tried); status 2 then. `--verify-config` names unknown checks, for the notice. `--list-checks` says whether there is a check at all; without one the folder is code of others.
  A value in `CheckOptions` that a check does not take is an error too: clang-tidy only warns, with `[clang-tidy-config]` and without a place, and uses another value; the dump says nothing (tried). So each file is asked once more with `--config-file=FILE` and an empty source. A value that only shows when a source is looked at makes the step fail.
  A `HeaderFilterRegex` or `WarningsAsErrors` counts as set when it has another value than without any settings, because the default depends on the version (tried).
- The commands come from `compile_commands.json` of `strict-gcc`. Without this file the step fails and names `CMAKE_EXPORT_COMPILE_COMMANDS`. An entry counts when its file is one of the sources, links resolved, and the object file of its `-o` is there; the field `output` is only there from CMake 3.26 on. A source with several entries keeps all of them, and clang-tidy looks at each.
- An entry for `CMakeFiles/<target>.dir/Unity/unity_*` includes the real sources by their paths. When one of these is among the sources and has no entry of its own, the step fails.
- The tool writes the entries that count to `devflow4qt-clang-tidy/compile_commands.json` in the folder of this build, into a folder that must not be there yet, as lists of arguments, changed in four ways: no `-w` and no `-Werror` in any form (`-pedantic-errors` becomes `-pedantic`); without the options that clang refuses; without a binary precompiled header (`-Xclang -include-pch -Xclang FILE`, whose text follows it), which another version cannot read;
  and with `-Wno-unknown-warning-option -Wno-ignored-gch -Wno-ignored-optimization-argument -Wno-unused-command-line-argument -Wno-invalid-command-line-argument` at the end. With them a clean file of GCC with a precompiled header, `-Wduplicated-cond`, `-fno-gcse` and `-static-libgcc` ends with 0, also with `--warnings-as-errors=*` (tried).
- The options that clang refuses: one question with an empty file names all of them at once, the same for C and C++ (tried with 15, 18 and 23), as `unknown argument: 'X'`, `unknown argument 'X'; did you mean …` or `unsupported argument 'Y' to option 'X='` (tried). It has only the options of the entries that begin with `-f`, `-g` or `-m`, and comes again without those that were named, until none is. The notice names each once without its value, at most ten: with modules of C++20 every source has a `-fmodule-mapper=FILE` of its own. What is still refused makes the step fail with the message of clang.
- One process for each source, with the variables that the preset of the build sets, because clang finds headers by `CPATH` and its like as the compiler does; `at_once()` with `--jobs`, `--quiet`, `--use-color=false`, `--warnings-as-errors=*` unless the settings name some, and `--header-filter=.*` unless they have a filter. A source has ten minutes; then the step fails and names it.
- What counts is decided by the tool from the output, and never by an expression for clang-tidy: a path can be relative to the folder of the command or have `..` in it (tried), and a folder can have generated files beside others. A finding is a line `PATH:LINE:COLUMN: warning|error: TEXT [CHECK]` with the lines up to the next one. Its path is resolved, and the file has to be a source of this run, or one that git tracks or would add; one that git only would add does not count below a folder with a `CMakeCache.txt` or in a folder that the tool keeps for itself, because a build has made it.
  The same place, text and check is shown once, without `,-warnings-as-errors` in the comparison. It is an error when it is one for any source.
- An error without `,-warnings-as-errors` behind its check is one of clang itself. It makes the step fail wherever it stands. One with these words but without a place is a warning about the command line and does not count, but for one about the settings. A status of 1 that no line explains, and every other one but 0, makes the step fail too, and so does the message that clang-tidy found no command for the source, after which it ends with 0.
- The findings are printed in the order of the sources, each as soon as all before it are done, so that a run that is stopped has shown what it knows. The number of sources that are done, in any order, comes every 30 seconds, on a terminal and into a file alike.
- The command for a source is that of the run with `--line-filter`, a list of the source and of those headers in which it has findings that count, by the ends of their names as clang-tidy prints them. So it leaves out generated files such as `main.moc`, and ends with 0 when these findings are gone and with 1 for an error of clang (tried). For a header the first source for which the finding is an error stands for all.
- Not `run-clang-tidy.py`: it ends with 0 after Ctrl-C and leaves programs running after SIGTERM (tried).
- The oldest version is 15, the first with `--verify-config`; an older one of `uv.lock` ends with 2. Below 18 a precompiled header of GCC is an error of clang (tried with 14 to 17), which the step then shows.

### 6. Results

- The line of a step comes before the next step begins, and all lines stand together at the end. Behind the last step that begins there is nothing to wait for, so its line comes only there. The line of a step that is left out has only the reason; who names the step gets also what switches it on. The same notice, or the same message of a program, comes once in a run.
- A step is passed, failed, not possible (something is missing), not run, or left out. The exit status is 1 when one has failed, otherwise 3 when one was not possible, otherwise 0, or 1 when none has passed.
- `Arguments` of `check` has the steps as its names and no preset, so that every command that a message offers is one of `check`. The name of the build and the chosen tests go their own way.
- The last line comes from `check_result.py`: as the answer of the command after a success, otherwise as a `ToolError` with the status of the run. Its command is that of the run when `build` has failed or was not possible, otherwise one with the steps that have failed or were not possible, and the options of the run. It is the only command of the tool there: when the line of the step has another one, such as that of `format`, its error has a short `reason` for the last line, which also has a number in the place of many file names. When the same run can only fail again, because the step needs other arguments, such as another Qt, the last line names this step and has no command.
- The short commands are those that have run, with their variables: after an error of the compiler the one that builds; for tests this one and that of CTest with the names of the failed tests (`ctest.expression()`, with its limit) and `--no-tests=error`; for a source see 5. After an error of configuring there is none.
- `check_files.py` compares names, sizes and times in nanoseconds of what git names, without `build/`. When git gives no second answer, a notice says that nobody knows.

## Risks

- The cut through `make()` touches three commands that work. Their tests stay as they are and have to pass.
- The output of clang-tidy is text. A line that the tool does not understand is shown, and a status that does not fit the findings fails the step.
- clang takes the standard library of the newest GCC of the system, also when the project is built with another one. The step can then fail for a project with a compiler outside of the system; no trial project has one.
- A preset can include a file that an earlier build has written into its folder, as Conan does. The folder is empty then, and the step fails with the message of CMake.
