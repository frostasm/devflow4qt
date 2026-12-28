# cli Specification

## Purpose

What people, scripts and AI agents can rely on in every command: how to start it, how to learn it, what it prints, and how it ends.
Each command has requirements of its own, which only say what is special about it.

## Requirements

### Requirement: Project of a command
A command that works on a project SHALL look for a folder whose `CMakeLists.txt` calls `project()` itself: the current folder and those
above, up to and including the first one that holds `.git`, or all of them when none does. When it finds several, it SHALL guess nothing,
end with 2, and name each of them as a value for `--project`, the nearest first. When the project is not the current folder, the command
SHALL name it on standard error before it does anything else.

#### Scenario: Subfolder
- **WHEN** `devflow4qt build` runs in the folder `src/` of a project
- **THEN** the project is built in its own build folder, the output names the folder of the project, and `src/` has no new file

#### Scenario: Example that is a project of its own
- **WHEN** `examples/consumer/CMakeLists.txt` calls `project()` too, and `devflow4qt build` runs in `examples/consumer/`
- **THEN** the exit status is 2, nothing is built, and the output names `--project .` and `--project ../..`

#### Scenario: Worktree in another checkout
- **WHEN** a git worktree lies in a folder of the checkout that it belongs to, and `devflow4qt build` runs in the worktree
- **THEN** the project of the worktree is built, and that of the outer checkout is not mentioned

#### Scenario: Project only in a comment
- **WHEN** `examples/CMakeLists.txt` has `project()` only in a comment, and `devflow4qt build` runs in `examples/`, below a project
- **THEN** the project above is built

#### Scenario: No project
- **WHEN** no folder up to the one with `.git` is a project
- **THEN** the exit status is 2, and the output says what was looked for, in which folders, and names `--project`

#### Scenario: Unusual path
- **WHEN** the path of a project contains a space and letters outside of ASCII, and `devflow4qt build` runs
- **THEN** the project is built, and the exit status is 0

### Requirement: Project named by the user
Every command that works on a project SHALL accept `--project FOLDER`, the folder of the project itself, in which a `CMakeLists.txt` is
enough. Nothing is searched then. All other paths in the arguments SHALL still count from the current folder.

#### Scenario: One of several projects
- **WHEN** `devflow4qt build --project .` runs in `examples/consumer/`, which is a project in another one
- **THEN** only the example is built, in a build folder of its own

#### Scenario: No call of its own
- **WHEN** a `CMakeLists.txt` that asks for Qt 6 does not call `project()`, and `devflow4qt build --project .` runs in its folder
- **THEN** the project is built

#### Scenario: Folder without a project
- **WHEN** the folder of `--project` does not exist or has no `CMakeLists.txt`
- **THEN** the exit status is 2, and the output names the folder and what it lacks

### Requirement: Help and version
`--help` SHALL explain the tool, and `COMMAND --help` a command, without another document: what it does and changes, the programs behind
it, every argument with its allowed values and its default, the exit statuses, and at least one example. `--version` SHALL print the name and
the version of the tool. All of them SHALL work outside of a project and without uv, and SHALL change no file except caches of Python.

#### Scenario: Overview
- **WHEN** a user starts `devflow4qt --help`, or `devflow4qt` without a command
- **THEN** the output says what the tool is for, lists every command that this version has with one line, and explains every exit status
- **AND** the exit status is 0

#### Scenario: Nothing is left out
- **WHEN** the help of any command is compared with the arguments that the command accepts
- **THEN** every argument is described in each spelling that the command accepts, with its default and, if they are limited, its allowed
  values

#### Scenario: Examples are accepted
- **WHEN** an example from the help of a command that accepts `--dry-run` is started with this option added
- **THEN** the tool accepts it, and the exit status is 0 in a project that has the files and programs that the example names

#### Scenario: Version
- **WHEN** a user starts `devflow4qt --version`
- **THEN** the output is one line with `devflow4qt` and the version of the installed package, and the exit status is 0

### Requirement: Printed commands
Before the tool starts a program that changes something or whose output the user sees, it SHALL print the command to standard error, ahead
of the output of this program, also in a pipe. Pasted into a POSIX shell in the folder of the project, the line SHALL do the same: it
includes another folder, and the variables that the tool sets or removes, where these change the result, and it needs neither a file that
the tool has removed nor input that only the tool has given.

#### Scenario: Copying a command
- **WHEN** a user pastes the lines that `devflow4qt build --jobs 2` has printed into a shell in the folder of the project
- **THEN** the same build is configured and built in the same folder, with the same programs and the same number of jobs

#### Scenario: Reading through a pipe
- **WHEN** an agent reads the output and the errors of `devflow4qt build` together through a pipe
- **THEN** each command stands before the output of its program

### Requirement: Standard output
Standard output SHALL hold only what was asked for and the output of the programs. Notices and errors of the tool SHALL go to standard
error.

#### Scenario: Notice
- **WHEN** a command prints a notice, such as that a version in the group `dev` does not count, and standard output leads into a file
- **THEN** the notice is on the screen and not in the file

### Requirement: Details of a run
Every command SHALL accept `--verbose`. It SHALL add to standard error, as far as the command uses and knows them, the project, the preset,
the Qt, and the path and version of each program, and say where each choice comes from. When a program ends whose command was
printed, its status and duration SHALL follow, except for the program of the project in `run`. The details SHALL NOT show variables of the environment, which can be secrets; the printed
commands name those that the tool changes.

#### Scenario: Origin of a choice
- **WHEN** `devflow4qt build --verbose` runs in a project whose `uv.lock` fixes `cmake==4.4.4` for the group `dev`, and in one that names no version
- **THEN** standard error says that CMake 4.4.4 comes from `uv.lock` in the first run, and that CMake comes from the tool in the second
- **AND** it names the folder of the project, the Qt, and the preset or that there is none

#### Scenario: Status and duration
- **WHEN** a build step waits two seconds and then fails, and `devflow4qt build --verbose` runs
- **THEN** standard error says that the build with CMake ended with a status other than 0 after two seconds or more
- **AND** the last line still begins with `devflow4qt:`, no detail is on standard output, and the exit status is 1

#### Scenario: Details of a dry run
- **WHEN** `devflow4qt build --dry-run --verbose` runs on a computer without Qt and without the programs of the tool
- **THEN** standard error says which details only a real run can find out, and invents no path, status or duration

#### Scenario: Secret in the environment
- **WHEN** a variable of the caller holds a token that no program of the build prints, and `devflow4qt build --verbose` runs
- **THEN** the details are shown, and neither standard output nor standard error holds the token

#### Scenario: Everything in a file
- **WHEN** a source file does not compile, and a user starts the line with which the help of `build` shows how to save a run in a file
- **THEN** the file holds the printed commands, the details, the message of the compiler and the last line, and the exit status is 1

### Requirement: Dry run
Every command that changes a file SHALL accept `--dry-run`. It SHALL then print the commands of a real run to standard output, or to standard error when standard output has its result, name what only a real run can find out,
and change neither the project nor the data of the tool nor the system. Caches of uv and Python and temporary folders do not count. It SHALL end with 2 when it sees wrong arguments or settings, otherwise with 0 when its output can be
written, even if a real run would fail.

#### Scenario: Dry run on a new computer
- **WHEN** `devflow4qt build --dry-run` runs in a fresh clone, without Qt, a compiler and the programs of the tool
- **THEN** the commands for installing the programs, for configuring and for building are printed, the output says that only a real run
  can find out whether there is a Qt that fits, and the exit status is 0
- **AND** no file in the project was created or changed, not even one that git ignores, and nothing was installed into the folder of data

#### Scenario: Dry run with a program of the project
- **WHEN** the project or the cache of its build folder names a build program of its own, and `devflow4qt build --dry-run` runs
- **THEN** this program is not started

#### Scenario: Dry run with a wrong setting
- **WHEN** `CMakePresets.json` of the project is not valid JSON, and `devflow4qt build --dry-run` runs
- **THEN** the exit status is 2, and the last line names this file

### Requirement: Exit status
The tool SHALL end with the statuses of adr-0002 (`docs/decisions/`). An option SHALL be accepted only in full, so that a new one never
changes the meaning of a command that somebody has written down.

#### Scenario: Unknown command
- **WHEN** a user starts `devflow4qt compile`
- **THEN** the exit status is 2, and the output names the known commands

#### Scenario: Shortened option
- **WHEN** a user writes `--dry` instead of `--dry-run`
- **THEN** the exit status is 2, and the output names `--dry-run`

#### Scenario: Error in the code
- **WHEN** a source file does not compile, and `devflow4qt build` runs
- **THEN** the exit status is 1

### Requirement: Errors name the next step
When the tool ends with a status other than 0 for a reason that it knows, the last line on standard error SHALL begin with `devflow4qt:`,
say what is wrong, and name the command or the change that helps. For a failure of a program that it has started, the line SHALL name
this program, whose own message, if it has one, stands above. An expected failure SHALL NOT show a Python traceback. A command that ends with the status
of a program of the project, as `run` does, SHALL add no such line.

#### Scenario: Failed program
- **WHEN** a source file does not compile, and `devflow4qt build` runs
- **THEN** the message of the compiler is shown, and the last line begins with `devflow4qt:` and says that the build with CMake failed and
  what to do next

### Requirement: Offered commands
A command of the tool that a message offers SHALL work when it is pasted into the shell, and in the folder, in which the user has started the tool. When it helps
only under a condition, the message SHALL name this condition. It SHALL keep the options of the run that still fit. When the environment of the tool is gone after the
run, as with `uv run --isolated`, the command begins with the name of the tool, and none SHALL remove a folder.

#### Scenario: Offered command
- **WHEN** a user has started the tool with `uvx` or `uv run`, or stands in the build folder, and pastes a command that a message offers
- **THEN** the same tool runs for the same project, also when the command removes the build folder first

### Requirement: Programs of the tool
The tool SHALL start CMake, Ninja, the formatters and the analyzers in the versions that adr-0006 (`docs/decisions/`) names. It SHALL
install those that are missing without a question, print the command for it, and use them later without the network.

#### Scenario: First build on a computer
- **WHEN** a computer has uv, a compiler and Qt but no CMake, and `devflow4qt build` runs
- **THEN** CMake and Ninja are installed into the folder of data of the tool, the project is built with them, and no `.venv/` was made in
  the project

#### Scenario: Without the network
- **WHEN** a project that names no versions was built, the cache of uv is emptied, the network is not reachable any more, and
  `devflow4qt build` runs in another project that names none
- **THEN** the other project is built with the same programs

#### Scenario: Interrupted installation
- **WHEN** the first `devflow4qt build` on a computer is stopped while it installs the programs, and is started again
- **THEN** the programs are complete, and the project is built

#### Scenario: Two installations at the same time
- **WHEN** `devflow4qt build` runs in two projects at the same time, and the programs are not installed yet
- **THEN** both projects are built

#### Scenario: Version of the project
- **WHEN** the group `dev` names `cmake==4.4.4` and a package that cannot be installed, `uv.lock` fixes both, and `devflow4qt build` runs
- **THEN** the project is configured with the CMake 4.4.4 that `uv.lock` names, and `pyproject.toml`, `uv.lock` and `.venv/` are unchanged

#### Scenario: Version without a lock file
- **WHEN** the group `dev` names `cmake==4.4.4`, there is no `uv.lock`, and `devflow4qt build` runs
- **THEN** the CMake of the tool is used, and the output says that the version of the project does not count without `uv.lock`

#### Scenario: Lock file that does not fit
- **WHEN** the group `dev` names `cmake==4.4.4`, `uv.lock` does not fit `pyproject.toml`, be it for CMake or for another package, and
  `devflow4qt build` runs
- **THEN** the exit status is 2, nothing is built, and the last line names `uv lock`

#### Scenario: Member of a workspace
- **WHEN** the project is a member of a uv workspace, its group `dev` names `cmake==4.4.4`, the `uv.lock` in the root of the workspace
  fixes it, and `devflow4qt build` runs
- **THEN** the project is configured with CMake 4.4.4

#### Scenario: Lock file that does not matter
- **WHEN** the group `dev` names none of the programs, `uv.lock` does not fit `pyproject.toml`, and `devflow4qt build` runs
- **THEN** the project is built

#### Scenario: Programs cannot be downloaded
- **WHEN** the programs are neither installed nor in the cache of uv, the network is not reachable, and `devflow4qt build` runs
- **THEN** the message of uv is shown, and the exit status is 1

#### Scenario: Computer without uv
- **WHEN** the tool was installed without uv, uv is not on the computer, and `devflow4qt build` runs
- **THEN** the exit status is 3, and the last line says how to get uv

### Requirement: Environment of the caller
Programs of the same name in `PATH`, an active Python environment and `PYTHONPATH` SHALL NOT change which programs the tool starts.
Compilers, generators and tests of the project SHALL still get these variables as the user has set them, unless the project changes them
itself. A preset or a build folder that already names the path of another Ninja SHALL keep it as long as this Ninja is there, also one that
an earlier version of the tool has installed.

#### Scenario: Environment of another project
- **WHEN** an environment with another CMake is active, `PYTHONPATH` leads to a package `cmake`, and `devflow4qt build` runs in a project
  with a build step that prints `PYTHONPATH`
- **THEN** the CMake of the tool is used, and the step prints the value of the user

#### Scenario: Ninja of plain CMake
- **WHEN** a developer has configured `build/dev` with plain CMake and the Ninja of the system, and `devflow4qt build` runs
- **THEN** the project is built with this Ninja

#### Scenario: Ninja of an earlier version
- **WHEN** a new version of the tool brings another Ninja, and `devflow4qt build` runs in a project with a build folder of the old version
- **THEN** the project is built with the Ninja that the build folder names, and a new build folder gets the new one

### Requirement: Number of jobs
Every command that builds or tests SHALL accept `--jobs N` and `-j N` with N of 1 or more: how many jobs Ninja, CTest and clang-tidy run at the same
time at most. It SHALL win over the environment variables of CMake and CTest. Without it these variables and the defaults of
CMake and CTest SHALL apply unchanged, and clang-tidy SHALL run as many as `CMAKE_BUILD_PARALLEL_LEVEL` says when it is a number of 1 or more, otherwise as many as the tool may use processors.

#### Scenario: Option and variable
- **WHEN** `CMAKE_BUILD_PARALLEL_LEVEL=8` is set, and `devflow4qt build -j 2` runs
- **THEN** Ninja runs at most two jobs at the same time, and without `-j 2` at most eight

#### Scenario: Wrong number
- **WHEN** `--jobs 0` is given
- **THEN** the exit status is 2, and nothing is started

#### Scenario: Jobs of an analyzer
- **WHEN** `devflow4qt check clang-tidy -j 1` runs in a project with three sources, or without `-j 1` where the tool may use only one processor
- **THEN** clang-tidy never looks at two of them at the same time

### Requirement: Stopping a command
After Ctrl-C, a request to terminate, or the closing of its terminal, the tool SHALL stop the program that it has started together with
all that were started by this one, unless one has moved into a session of its own. It SHALL kill those that still run after half a minute,
and SHALL end with status 1 and without a traceback. Started with `nohup`, it SHALL go on after the terminal is closed. For a program of the
project, `run` has rules of its own.

#### Scenario: Interrupted build
- **WHEN** a user presses Ctrl-C during `devflow4qt build`, or an agent stops it with SIGTERM
- **THEN** no compiler of this build is running any more when the tool has ended, and the exit status is 1

#### Scenario: Program that ignores the request
- **WHEN** a command that Ninja has started during `devflow4qt build` ignores the requests to stop, and the tool is asked to terminate
- **THEN** when the tool has ended, at the latest after a minute, neither this command nor Ninja is running

#### Scenario: Reader that has stopped
- **WHEN** nobody reads the pipe into which `devflow4qt build` writes, although it stays open and is full, and the tool gets SIGTERM
- **THEN** the tool and all that it has started end as usual, and at most its last line is missing

#### Scenario: Closed terminal
- **WHEN** the terminal in which `devflow4qt build` runs is closed
- **THEN** at the latest after a minute neither Ninja nor a compiler of this build is running

#### Scenario: Closed terminal with nohup
- **WHEN** `nohup devflow4qt build &` was started in an interactive shell, and its terminal is closed
- **THEN** the build goes on to its end

### Requirement: Systems that were not tested
On a system other than Linux on x64 a command that builds, tests or checks SHALL say once in every run, on standard error, that the
tool was not tested there, and SHALL go on. A command can have a stricter rule.

#### Scenario: Linux on arm64
- **WHEN** `devflow4qt build` runs on Linux on arm64
- **THEN** the output says that the tool was not tested on this system, and the command goes on as it does on x64
