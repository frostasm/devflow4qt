# Spec Delta

## Purpose

What people, scripts and AI agents can rely on in every command: how to start it, how to learn it, what it prints, and how it ends.
Each command has requirements of its own, which only say what is special about it.

## ADDED Requirements

### Requirement: Project of a command
A project is a folder whose `CMakeLists.txt` calls `project()` itself. A command that works on a project SHALL look for it in the current
folder and in those above, up to and including the first one that holds `.git`. When it finds several, it SHALL guess nothing, end with 2,
and name each of them as a value for `--project`. When the project is not the current folder, the command SHALL name it on standard error
before it does anything else.

#### Scenario: Subfolder
- **WHEN** `devflow4qt build` runs in the folder `src/` of a project
- **THEN** the project is built in its own build folder, the output names the folder of the project, and `src/` has no new file

#### Scenario: Example that is a project of its own
- **WHEN** `examples/consumer/CMakeLists.txt` calls `project()` too, and `devflow4qt build` runs in `examples/consumer/`
- **THEN** the exit status is 2, nothing is built, and the output names `--project .` and `--project ../..`

#### Scenario: Worktree in another checkout
- **WHEN** a git worktree lies in a folder of the checkout that it belongs to, and `devflow4qt build` runs in the worktree
- **THEN** the project of the worktree is built, and that of the outer checkout is not mentioned

#### Scenario: No project
- **WHEN** no folder up to the one with `.git` is a project
- **THEN** the exit status is 2, and the output says what was looked for, in which folders, and names `--project`

#### Scenario: Unusual path
- **WHEN** the path of a project contains a space and letters outside of ASCII, and `devflow4qt build` runs
- **THEN** the project is built, and the exit status is 0

### Requirement: Project named by the user
Every command that works on a project, except `hook`, SHALL accept `--project FOLDER`, the folder of the project itself. Nothing is searched
then. All other paths in the arguments SHALL still count from the current folder.

#### Scenario: One of several projects
- **WHEN** `devflow4qt build --project .` runs in `examples/consumer/`, which is a project in another one
- **THEN** only the example is built, in a build folder of its own

#### Scenario: Folder without a project
- **WHEN** the folder of `--project` does not exist, or its `CMakeLists.txt` does not call `project()`
- **THEN** the exit status is 2, and the output names the folder and what it lacks

### Requirement: Help and version
`--help` SHALL explain the tool, and `COMMAND --help` a command, without another document: what it does and changes, the programs behind
it, every argument with its allowed values and its default, the exit statuses, and at least one example. `--version` SHALL print the name and
the version of the tool. All of them SHALL work outside of a project and without uv, and SHALL change no file.

#### Scenario: Overview
- **WHEN** a user starts `devflow4qt --help`, or `devflow4qt` without a command
- **THEN** the output says what the tool is for, lists every command that this version has with one line, and explains every exit status
- **AND** the exit status is 0

#### Scenario: Nothing is left out
- **WHEN** the help of any command is compared with the arguments that the command accepts
- **THEN** every argument is described in each spelling that the command accepts, with its default and, if they are limited, its allowed
  values

#### Scenario: Examples are true
- **WHEN** an example from the help of a command that accepts `--dry-run` is started with this option added
- **THEN** the exit status is 0 in a project that has the files, programs and tests that the example names

#### Scenario: Version
- **WHEN** a user starts `devflow4qt --version`
- **THEN** the output is one line with `devflow4qt` and the version of the installed package, and the exit status is 0

### Requirement: Printed commands
Before the tool starts a program that changes something or whose output the user sees, it SHALL print the command to standard error, ahead
of the output of this program, also in a pipe. Pasted into a POSIX shell in the folder of the project, the line SHALL do the same: it
includes another folder, and the variables that the tool sets or removes, where these change the result. A command that keeps logs SHALL
write the line into the log instead.

#### Scenario: Copying a command
- **WHEN** a user pastes the lines that `devflow4qt build --jobs 2` has printed into a shell in the folder of the project
- **THEN** the same build is configured and built in the same folder, with the same programs and the same number of jobs

#### Scenario: Reading through a pipe
- **WHEN** an agent reads the output and the errors of `devflow4qt build` together through a pipe
- **THEN** each command stands before the output of its program

### Requirement: Dry run
Every command that changes a file, except `hook`, SHALL accept `--dry-run`. It SHALL then print to standard output what it would do, and
change neither the project nor the folder of data of the tool nor the system. The caches of uv and temporary folders do not count. It SHALL
end with 0 even if something is missing that a real run needs, and with 2 when the arguments or the settings of the project are wrong. It
SHALL say so when only a real run can find out whether an argument is right.

#### Scenario: Dry run on a new computer
- **WHEN** `devflow4qt build --dry-run` runs in a fresh clone, without Qt, a compiler and the programs of the tool
- **THEN** the commands for installing the programs, for configuring and for building are printed, and the exit status is 0
- **AND** no file in the project was created or changed, not even one that git ignores

### Requirement: Exit status
The tool SHALL end with the statuses of adr-0002 (`docs/decisions/`). When one step of a command
ends with 1 and another one with 3, the command SHALL end with 1. An option SHALL be accepted only in full, so that a new one never changes
the meaning of a command that somebody has written down.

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
this program, whose own message stands above. An expected failure SHALL NOT show a Python traceback.

#### Scenario: Failed program
- **WHEN** a source file does not compile, and `devflow4qt build` runs
- **THEN** the message of the compiler is shown, and the last line begins with `devflow4qt:` and names the step that failed

### Requirement: Programs of the tool
The tool SHALL start CMake, Ninja, the formatters and the analyzers in the versions that adr-0006 (`docs/decisions/`) names. It SHALL
install those that are missing without a question, print the command for it, and use them later without the network. Programs of the same
name in `PATH`, an active Python environment and `PYTHONPATH` SHALL NOT change which ones are started.

#### Scenario: First build on a computer
- **WHEN** a computer has uv, a compiler and Qt but no CMake, and `devflow4qt build` runs
- **THEN** CMake and Ninja are installed into the folder of data of the tool, the project is built with them, and no `.venv/` was made in
  the project

#### Scenario: Without the network
- **WHEN** a project was built, the network is not reachable any more, and `devflow4qt build` runs in another project that names no versions
- **THEN** the other project is built with the same programs

#### Scenario: Version of the project
- **WHEN** the group `dev` names `cmake==4.4.4`, `uv.lock` fixes it, and `devflow4qt build` runs
- **THEN** the project is configured with CMake 4.4.4, and `pyproject.toml`, `uv.lock` and `.venv/` are unchanged

#### Scenario: Version without a lock file
- **WHEN** the group `dev` names `cmake==4.4.4`, there is no `uv.lock`, and `devflow4qt build` runs
- **THEN** the CMake of the tool is used, and the output says that the version of the project does not count without `uv.lock`

#### Scenario: Lock file that does not fit
- **WHEN** `pyproject.toml` was changed after `uv.lock` was made, and `devflow4qt build` runs
- **THEN** the exit status is 2, nothing is built, and the last line names `uv lock`

#### Scenario: Environment of another project
- **WHEN** an environment with another CMake is active, `PYTHONPATH` leads to a package `cmake`, and `devflow4qt build` runs
- **THEN** the CMake of the tool is used

#### Scenario: Programs cannot be downloaded
- **WHEN** the programs are neither installed nor in the cache of uv, the network is not reachable, and `devflow4qt build` runs
- **THEN** the message of uv is shown, and the exit status is 1

#### Scenario: Computer without uv
- **WHEN** the tool was installed without uv, uv is not on the computer, and `devflow4qt build` runs
- **THEN** the exit status is 3, and the last line says how to get uv

### Requirement: Number of jobs
Every command that builds, tests or analyses, except `hook`, SHALL accept `--jobs N` and `-j N` with N of 1 or more: how many compilers, tests
and analyses run at the same time. It SHALL win over the environment variables of CMake and CTest. Without it these variables and the
defaults of CMake and CTest SHALL apply unchanged.

#### Scenario: Option and variable
- **WHEN** `CMAKE_BUILD_PARALLEL_LEVEL=8` is set, and `devflow4qt build -j 2` runs
- **THEN** no more than two compilers run at the same time

#### Scenario: Wrong number
- **WHEN** `--jobs 0` is given
- **THEN** the exit status is 2, and nothing is started

### Requirement: Stopping a command
After Ctrl-C, a request to terminate, or the closing of its terminal, the tool SHALL stop the program that it has started together with
all that were started by this one, SHALL kill those that do not stop when they are asked to, and SHALL end with status 1 and without a
traceback. Started with `nohup`, it SHALL go on after the terminal is closed. A command can have a rule of its own for a program that must
not be killed.

#### Scenario: Interrupted build
- **WHEN** a user presses Ctrl-C during `devflow4qt build`, or an agent stops it with SIGTERM
- **THEN** no compiler of this build is running any more when the tool has ended, and the exit status is 1

#### Scenario: Program that ignores the request
- **WHEN** a command that Ninja has started during `devflow4qt build` ignores the requests to stop, and the tool is asked to terminate
- **THEN** half a minute later neither this command nor Ninja is running

#### Scenario: Closed terminal
- **WHEN** `nohup devflow4qt build &` was started, and the terminal is closed
- **THEN** the build goes on to its end

### Requirement: Systems that were not tested
On a system other than Linux on x64 a command that builds, tests or checks SHALL say once on standard error that the tool was not tested
there, and SHALL go on. A command can have a stricter rule.

#### Scenario: Linux on arm64
- **WHEN** `devflow4qt build` runs on Linux on arm64 with a compiler and Qt
- **THEN** the output says that the tool was not tested on this system, and the project is built
