# Design

How `devflow4qt check` works. The requirements are in `specs/`, what a user can notice in `decisions.md`. "Tried" means on Linux with Python 3.12, clang-tidy 18.1.3 and 23.1.8, GCC 13.3, CMake 4.4.5 and Qt 6.8.3.

## Context

Nearly all parts are there. `build.make()` configures and builds with what a command adds to it (`Steps`), `testing.py` adds the tests, `formatting.py` finds out what the formatters would change, `sources.py` knows the files of the project, `folder.py` knows whom a build folder belongs to.
New are: two builds in folders of the tool, which it may empty; clang-tidy; and a run that goes on after a failure and says at the end what came out.

## Modules

| Module | Task |
|---|---|
| `checking.py` | new, the command `check`: its arguments, the order of a run, which steps run |
| `check_result.py` | new: what has become of each step, the lines about it, the last line, the exit status, the command that runs the rest again |
| `check_builds.py` | new: the builds `strict-gcc` and `asan` of `check`: their settings, their Qt, the variables of the caller that do not count, what `Steps` do |
| `check_folders.py` | new: the lock of `build/check`, which folders may be emptied, and emptying them |
| `analyzing.py` | new, the step `clang-tidy`: the sources, the commands of the build for them, the runs, the findings that count |
| `clang_tidy.py` | new: the command line of clang-tidy, its settings, the parts of its output |
| `formatting.py` | the part before replacing files becomes a function that `format`, its dry run and the step `format` call |
| `sources.py` | the files that have a `.clang-tidy`; the list of all files of the project |
| `formatters.py` | `at_once()` moves to `at_once.py`, with the number of jobs and a call for each answer |
| `build.py`, `build_choice.py`, `cmake_commands.py` | the place and the settings of a build that a command brings along; a look at everything that ends with 2 without configuring; options for Ninja and Make |
| `testing.py` | `Steps` of `test` for another command; an error of its own for "there is no test" |
| `sanitizers.py` | which targets are without the sanitizer for addresses |
| `cmake.py` | the compiler and its version from the file API |
| `programs.py`, `data/programs.json` | clang-tidy |

## Decisions

### 1. The order of a run

1. Arguments, the names of the steps, the folder of the project.
2. What `format` and `clang-tidy` have to look at, without starting anything but git. A named step without settings ends the run here.
3. The programs of all steps. When one cannot be installed, its step has failed and the others go on.
4. A look at everything that can be wrong: the settings files of the formatters and of clang-tidy, and for each build what `make()` checks before it configures, as if the folder were empty. A `ToolError` with status 2 ends the run. Every other one becomes the result of its step, which then does not start.
5. The lock of `build/check`, whether its folders may be emptied, and then emptying those of this run. A run without a build leaves this out.
6. A list of all files of the project with size, time and inode.
7. The steps, one after the other. A `ToolError` is the result of its step; `Stopped` ends the run with the lines so far.
8. The same list again, the notices, the lines of all steps, the last line.

A dry run leaves out 5, 6 and 8. In 4 it starts no formatter and no analyzer that is not installed.

### 2. The builds

- `strict-gcc` and `asan` of `check` are `Build`s with the place `build/check/<name>`. `choose_build()` gets the place and looks for a preset with this name; its folder does not count, because CMake gets `-B`.
- A preset wins over what the tool sets, and `-D` over both: for `strict-gcc` the build type `Release`, `CMAKE_COMPILE_WARNING_AS_ERROR=ON` and, when `clang-tidy` runs, `CMAKE_EXPORT_COMPILE_COMMANDS=ON`; a `-D` of the tool for a variable that the preset sets is left out, because it would win. For `asan` a preset counts as it is, as in `build`.
- The compiler: `CC=gcc` and `CXX=g++`, as `sanitizers.py` does it for `asan`: only when the caller, `-D` and the preset name none and both are there.
- The Qt of `dev`: `choose_build("dev")` names the folder, `look_into()` and `kept_qt()` its Qt. It becomes the choice of this run with the origin `build/dev`. A folder that is not there, was never configured or belongs to another project has none.
- The variables that do not count are removed in every command and question of this run, also in the one about presets, by `changes` of `Command`, so the printed lines have `env -u CXXFLAGS`. Only those that the caller has set are named. `CCACHE_DISABLE=1` is set the same way.
- After an error the build goes on: `-- -k 20` for Ninja, `-- -k` for Make, nothing for other generators.
- `build` and `test` are one call of `make()`, `asan` is another one. `Steps` of `check` hold those of `test`: before the build they ask whether there is a test. For `asan` they also ask whether the sanitizer is where it has to be: in one target of the default build, and in one of the programs that tests start, as far as these are targets. Tests that only the build finds are looked at once more after it. A `no` ends the call before anything is compiled, or before a test runs. For `strict-gcc` a missing test ends only the part of `test`. After the build of `strict-gcc` the result of `build` is noted, and only then the tests begin.
- The line about a build has the folder, the build type, the Qt (as `build` says them), and the compiler with its version (the object `toolchains` of the file API). It names the targets that have no `-Werror` after all their flags, or says that no target has it.

### 3. Folders

- The lock is that of `build/check` itself, taken with `folder.locked()`, for the whole run. The folder is never removed, because the lock would go with it (tried). The lock of each build folder is taken by `make()` as always, behind it.
- `build/check` and each folder in it must be no link. `build` may be one: the record in the folder says whose it is.
- A folder may be emptied when it is empty, or when `find_owner()` says that it is ours at this place. A folder that was made at another place (`Owner.MOVED`) is ours too when it is in the project with links resolved: the same project in a container has another path. All folders are asked before the first one is emptied.
- Three things in it end the run with 2: a file that `git ls-files` names, a mount point below it in `/proc/self/mountinfo`, and what the run needs: a Qt, a toolchain file, a file of a `-D`. Without an answer of git the run ends with 3 or 1. Other builds and repositories in it are no reason, because `FetchContent`, `ExternalProject` and tests of a project make them (`is_disposable()`, which only guards an offered command, stays as it is).
- Emptying goes from the open folder with descriptors (`shutil.rmtree(dir_fd=…)`), so a folder that somebody exchanges for a link meanwhile is not followed. The record goes last: a run that was killed in the middle leaves a folder that still says whose it is. The printed line is `find FOLDER -mindepth 1 -delete`, which does not follow links either.

### 4. Step `format`

`formatting.py` gets `look()`: it selects the files, starts the formatters and returns the changes and the refusals. `format` replaces the files, its dry run and the step only name them. A settings file that changes meanwhile fails the step.

### 5. Step `clang-tidy`

- Sources: C and C++ files of the project, chosen as for `format`, with `.clang-tidy` as the name of the settings. `clang-tidy --dump-config FILE --` for each settings file: an `Error parsing` on standard error is the only sure sign of a broken file (tried); status 2 then. `--verify-config` names unknown checks, for the notice. A folder whose configuration has no check at all is code of others.
- The commands come from `compile_commands.json` of `strict-gcc`. An entry counts when its file is one of the sources and its object file is there. The tool writes the entries that count to `clang-tidy/compile_commands.json` in the folder of this build, without `-Werror` in any form (D20). The runs read this file, and it stays for the command that the user can paste.
- An entry whose file is a `unity_*` of CMake includes the real sources by their paths. When one of these is among the sources and has no entry of its own, the step fails.
- An option that clang does not know: one question for each language, with an empty file and all options of the entries, names all of them at once ("unknown argument"). They are left out of the file, and a notice names them.
- One process for each source, `at_once()` with the number of jobs, `--quiet`, `--warnings-as-errors=*` unless the settings name some, and `--header-filter` unless the settings have a filter. "Have" means another value than `--dump-config` shows without any settings, because the default depends on the version (tried).
- The filter names the folders of the project with files that count: `^PROJECT/(src/|tests/|[^/]*$)`. A folder in which one of others is has its own parts there instead of the whole. So the line that a user pastes leaves out generated headers as the step does, and ends with 0 when the step would find nothing.
- A finding is a line `PATH:LINE:COLUMN: warning|error: TEXT [CHECK]` with the lines up to the next one. It counts by the place in its path. The same place, text and check is shown once. An error without a check of `Checks`, such as one of the compiler, fails the step.
- The findings are printed in the order of the sources, each as soon as all before it are done, so that a run that is stopped has shown what it knows. A line about the progress comes every 30 seconds, on a terminal and into a file alike.
- Not `run-clang-tidy.py`: it ends with 0 after Ctrl-C and leaves programs running after SIGTERM (tried).

### 6. Results

- A step is passed, failed, not possible (something is missing), not run, or left out. The exit status is 1 when one has failed, otherwise 3 when one was not possible, otherwise 0, or 1 when none has passed.
- `suggest()` makes the command of the last line: that of the run when `build` has failed or was not possible, otherwise one with the steps that have failed or were not possible, and the options of the run.
- The short commands: after a failed build `cmake --build FOLDER` with the arguments and the variables of the run; for a source the line of clang-tidy as it was started; for tests `cmake --build FOLDER && ctest --test-dir FOLDER -R …` with the variables of the run.

## Risks

- `make()` was written for one build in one run. The look in 1.4 calls its first half; when both halves drift apart, a run could end with 2 after the first step. A test runs every wrong argument and setting that `build` knows through `check`.
- The output of clang-tidy is text. A line that the tool does not understand is shown, and a status that does not fit the findings fails the step.
