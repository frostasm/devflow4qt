---
reviewer: codex:gpt-6.3-astra:high
date: '2026-12-26'
commits: 089d673fc16d1175626a742abe4474298a7b788b..083168eb9e102bfd6cc9676ef16f5137fb4eb174
---

# Third review of `0001-add-cli`

**Recommendation — correct the requirements before approval.**

I found **1 critical, 5 important and 3 minor issues**. The two options are useful and fit the proposal. The main problems concern what the tool can safely append to a file, what it can promise about the output of another program, and what happens when logging fails.

`spec.md` below means `openspec/changes/0001-add-cli/specs/cli/spec.md` at `083168e`.

## Critical

### 1. A log can damage a file that the tool promises to leave alone

**Log file — `spec.md:116–119, 130–132`**
Also `spec.md:136–137, 199–201`, `docs/decisions/0006-the-tool-names-the-versions-of-its-programs.md:33`, `docs/project-interface.md:109–116`.

The requirement says to append to FILE without restricting what FILE may be. The dry-run exception expressly permits writing it.

Consider these cases.

- `devflow4qt build --dry-run --log-file uv.lock` appends text to the project's lock file. ADR-0006 says the tool never writes that file.
- `build.log` is a symbolic link to `CMakeLists.txt`. An ordinary request for a log damages the project.
- `devflow4qt check --log-file build/check/run.log` opens a log in a folder that the command subsequently empties.

The scenario for two runs would pass with an implementation that appends indiscriminately.

**Proposed text**

> The tool SHALL create FILE or append to an existing regular log of devflow4qt. It SHALL refuse a symbolic link, a file that belongs to another use, and a file in a folder that this command will empty. A file that the tool promises to leave unchanged SHALL remain unchanged, also when another name refers to it. On refusal the tool SHALL end with 2 before starting a program, name FILE and ask for another path.

I would give the log a recognizable first line so that an existing log can be distinguished from an unrelated file.

Add scenarios with an existing unrelated file, a link to a project file, and a log inside a folder scheduled for removal. Check the original contents after refusal.

## Important

### 2. The promise about secrets contradicts the promise to preserve program output

**Details of a run — `spec.md:102–113`**
Also Log file, `spec.md:116–119`, and Environment of the caller, `spec.md:229–238`.

The sentence about other environment variables is reasonable for diagnostics produced by devflow4qt. The scenario extends it to everything on the screen and in the file.

I set `NINJA_STATUS` to a harmless marker and ran Ninja without changing that variable. Ninja printed the marker both on a terminal and through a pipe. I also confirmed that `cmake -E environment` prints an inherited variable.

A project's build step can do the same. Indeed, the existing environment scenario requires a build step to print the caller's `PYTHONPATH`.

Removing such values from arbitrary program output would change that output. Copying it breaks the secret scenario. Arguments and the values of variables that the tool changes can contain secrets too.

**Proposed text**

> In its own details the tool SHALL name only the environment variables that it sets or removes. It SHALL NOT print their previous values or list the environment of the caller. The output of other programs is passed on as they write it. The help SHALL warn that arguments, printed commands and program output can put paths and secrets into the log.

Change the secret scenario to use a program that does not print the token. Require the expected details to be present as well as the token to be absent. Add a separate scenario in which a build step deliberately prints a harmless inherited marker and the marker reaches both destinations.

### 3. Capturing output changes more than colors and progress

**Log file — `spec.md:116–119, 121–124`**
Also Printed commands, `spec.md:79–91`, and Standard output, `spec.md:93–99`.

> The screen SHALL show the same as without this option, except that colors and the progress of a program may be missing.

I confirmed three different effects on Linux.

- Ninja 1.11.1 updated a terminal line with carriage returns and escape sequences. Through a pipe it printed separate progress lines.
- CMake 3.28.3 printed colored text on a terminal and plain text through a pipe.
- A small program that checked its standard output for a terminal asked a question and returned 0 on the terminal. With its input still connected to the terminal but its output captured, it chose batch mode and returned 7.

A further test showed that a line visible before a program read input on a terminal was still buffered when its output went through a pipe.

There is also an ordering problem. I ran two programs that wrote to standard output and standard error in different orders. The two separate captured streams were identical in both runs. A single pipe shared by the streams preserved the different orders, but lost the distinction between the streams.

The existing failure scenario would pass if an implementation merged both streams into standard output, waited for the program to finish, and then displayed everything.

**Proposed text**

> With `--log-file` the tool SHALL pass on the standard output and standard error of its build and other non-interactive programs as it receives them, each to its original destination, and copy both to the log. It SHALL preserve the order within each stream. The order between the two streams is not promised. The printed command SHALL precede its program's output on the screen and in the log. The help SHALL say that a program can change its output when it no longer writes to a terminal.
>
> A project program started by `run` SHALL keep the standard input, output and error of the caller. The log SHALL record its invocation. Its own output is outside this guarantee.

Add a scenario with distinguishable output on both streams, a prompt without a newline, and enough output to fill a pipe. Check that output arrives while the program is running. Test the interactive application with `run` when that command is specified.

The last paragraph is my recommended simplification. Capturing an arbitrary interactive application's terminal faithfully would add considerable platform-specific work.

### 4. A log that fails after it was opened has no defined outcome

**Log file — `spec.md:116–132`**
Also Dry run, `spec.md:135–138`, Errors name the next step, `spec.md:166–170`, `openspec/config.yaml:33` and ADR-0002.

The only failure scenario concerns a missing parent folder. A file can open successfully and fail on the first write, later during the build, or when buffered output is flushed at the end.

I simulated a full disk with an in-memory Python 3.12 logging stream. The standard `StreamHandler` returned normally after a failed flush. With its default error reporting it printed a traceback. With error reporting disabled it printed nothing.

A successful build with an incomplete requested log cannot honestly return 0 under ADR-0002. A project program started by `run`, however, must retain its own status. The current dry-run rule also admits only 0 and 2.

**Proposed text**

> When the tool cannot open FILE or write the beginning of the log, it SHALL start no program, end with 2 and name FILE, the reason and how to choose a writable file.
>
> When writing the log fails later, the tool SHALL say on standard error that the log is incomplete and why. It SHALL continue to pass on program output. An otherwise successful command SHALL end with 1, also in a dry run. An earlier failure keeps its status and its final error line. `run` keeps the status of the project program.

Amend the dry-run rule accordingly. Clarify at line 170 that `run` adds no diagnosis of the application's exit, while a failure of logging itself can still be reported.

Add separate scenarios for failure before starting a program and failure after some output has been written. The latter can use a failing stream in a test without administrator rights.

### 5. Waiting for the rest of the log can prevent an interrupted command from ending

**Log file — `spec.md:116–119`**
Also Stopping a command, `spec.md:261–277`.

A program can start another process that moves into its own session and retains its output pipes. The stopping requirement expressly allows that process to survive.

I reproduced the relevant behavior with a foreground process on a controlling terminal and another session holding the same output pipes. Ctrl-C stopped the foreground process with status 1. Its final diagnostic was readable, but neither pipe reached end of file until the other session closed its descriptors.

An implementation that waits for all captured output before returning can therefore wait indefinitely. The existing interruption scenarios do not enable logging.

There is a related problem when the terminal closes. Forwarding output to a closed destination can itself fail while the tool is stopping the build.

**Proposed text**

> `--log-file` SHALL NOT delay stopping a command beyond the limits of “Stopping a command”. When stopping, the tool SHALL save the output it has received. It SHALL NOT wait for further output from a process that has moved into a session of its own. When the log may be incomplete, it SHALL say so in the log if it can.

Repeat the interrupted-build and closed-terminal scenarios with logging enabled. Include a process in another session that keeps an output pipe open beyond the deadline. Check the exit status, the deadline and the absence of a traceback.

### 6. The tool cannot always know the version, exit status and duration of each program

**Details of a run — `spec.md:102–109`**
Also Dry run, `spec.md:135–144`, and Errors name the next step, `spec.md:169–170`.

CMake's documentation for `CMAKE_MAKE_PROGRAM` confirms that `cmake --build` launches the native build program. In this arrangement devflow4qt starts CMake, and CMake starts Ninja. Knowing Ninja's path and version does not give devflow4qt Ninja's individual exit status and duration.

Other cases make the promise harder still.

- A fresh dry run has no installed CMake, Ninja or known usable Qt.
- A project application may have no version option. Starting it again with `--version` can perform real work.
- Printing a project's exit status and duration after it ends conflicts with the rule that `run` adds no line of its own.

The scenario currently requires a duration for both CMake and Ninja without distinguishing who starts them.

**Proposed text**

> `--verbose` SHALL report the project and the choices the tool has made, with their reasons. It SHALL name the preset, Qt and programs, with their paths and versions, as far as the command has found them out. For each program that the tool starts itself it SHALL report the changes to its environment and, when it ends, its status and duration. A dry run SHALL distinguish what is planned from what is known. The tool SHALL NOT start a project program to obtain these details.

For `run`, I would leave the application's own exit status and duration in the requested log and retain the existing rule against an additional terminal line.

Add a cold dry run with both options and a build in which CMake starts Ninja. Check that the tool reports no invented duration or version.

## Minor

### 7. Help can acquire an unintended file-writing side effect

**Log file — `spec.md:116`**
Also Help and version, `spec.md:56–59`.

`devflow4qt build --log-file build.log --help` is covered by both the requirement to append to the file and the requirement that command help change no file except Python caches.

The result can accidentally depend on whether the parser encounters `--help` before or after the log option.

**Proposed text**

> Help and version SHALL take precedence over `--verbose` and `--log-file`. They SHALL neither open a log nor require a project.

Test both option orders, including a log path whose parent does not exist.

### 8. “Reason for a choice” does not test the reason

**Details of a run — `spec.md:106–109`**

An implementation can list paths, versions and durations without explaining a single choice. It can also omit the preset, changed environment variables and exit statuses. The scenario still passes.

Comparing the entire standard output of two ordinary builds is unreliable. The second build might have nothing left to compile.

**Proposed scenario**

> **WHEN** a preset selects a Ninja different from the one supplied by the tool, the project locks a version of CMake, and `devflow4qt build --verbose` runs
> **THEN** standard error names the project, the preset, the chosen Qt, CMake and Ninja, and says where each choice came from
> **AND** it reports the environment changes, exit status and duration of each program the tool started
> **AND** with the same starting state and fixed program output, standard output and the exit status are unchanged.

Use controlled program output for the comparison. A test should also distinguish a real measured duration from an implementation that always prints zero.

### 9. The absence of a requested log is not specified or tested

**Log file — `spec.md:116–132`**
Also `docs/project-interface.md:92–116`.

An implementation that always creates a default log and additionally writes FILE when requested would pass the new scenarios. The owner's decision excludes that behavior.

The project interface also lists the places where the tool writes outside a project without mentioning a user-selected log. Its `build/check` row already mentions logs, which makes the distinction worth recording.

**Proposed text**

> The tool SHALL write a log of the run only when the user gives `--log-file FILE`. A relative FILE counts from the current folder, also with `--project`. Without `--verbose` the details SHALL appear only in the requested log.

Add the user-selected file to the project interface's inventory of writes. Distinguish it from any reports that `check` produces as part of its own work.

Test a normal build and a verbose build without `--log-file`. Then run from a different folder with `--project` and a relative log path. Verify that only the requested file is created in the caller's folder.

## Testability of the five scenarios

All five scenarios can be tested without administrator rights after the promises above are narrowed.

| Scenario | What a wrong implementation can get away with |
|---|---|
| Reason for a choice, lines 106–109 | Prints facts without reasons, omits environment changes and statuses, or invents durations. |
| Secret in the environment, lines 111–113 | Omits the details entirely. Conversely, a correct forwarding implementation fails when the child prints the token. |
| Log of a failure, lines 121–124 | Merges streams, delays all output until exit, drops other program output, or omits the actionable next step. |
| Two runs with one file, lines 126–128 | Replaces unrelated existing contents, records two headers but loses part of a run, or repeats the same arguments for both. |
| Log that cannot be written, lines 130–132 | Handles a missing folder alone, prints no remedy, or silently loses output after opening the file. |

For the two-run test I would use distinguishable commands, arguments and output. Verify that the entire first run remains intact after the second. For the failure test I would check the actual destination of each message, its order relative to the printed command and final diagnostic, and that the last diagnostic gives a next step.

## What can be left out

The following reductions preserve the useful information for diagnosing a build.

- Exact timing and exit statuses of descendants that another program starts.
- A promise to reproduce the appearance and interaction of an arbitrary terminal program.
- An exact chronological order between independent output streams.
- Any attempt to recognize secrets in arbitrary program output.
- Repeating environment changes in several forms when the printed command already shows them clearly.

The two options, explicit choice of a log file, append behavior and separation of diagnostic output from standard output should stay.

## Checked without further remarks

- The proposal, the two options and the decision to defer a settings file agree with `docs/todo.md`.
- The explicit log-file exception in Dry run is appropriate, subject to the destination and failure rules above.
- `--verbose` writing to standard error and `--log-file` collecting the same details independently are compatible with the existing standard-output rule.
- The printed-command requirement can be retained when logging. The command can precede forwarded program output in both destinations.
- Copying ordinary non-interactive program output to two destinations is feasible with the Python 3.12 standard library.
- The commit trailers for the preceding review corrections and the reviewed change agree with `AGENTS.md`.
- `git diff --check` passed for the requested range.

## Scope and limits

**Read completely:** the requested specification and proposal, `AGENTS.md`, `DEVELOPMENT.md`, `openspec/README.md`, `openspec/config.yaml`, `docs/project-interface.md`, `docs/todo.md`, all six decision records and their index and guide, and the preceding review reports and verdicts. I also examined the complete requested diff, commit messages, roadmap, present CLI and relevant installed CMake documentation.

**Tried on Linux x86-64:** Python 3.12.13, CMake 3.28.3 and Ninja 1.11.1. The experiments covered terminal and pipe output, colors, progress, inherited environment values, interactive input, buffering, ordering, Ctrl-C, open pipes retained by another session, and logging flush failures. A separate in-memory forwarding experiment preserved a prompt without a newline, carriage returns, non-UTF-8 bytes and more than 256 KiB of output across two streams.

**Not verified experimentally:** Windows and macOS, a complete Qt build, actual disk exhaustion, filesystem alias handling, or an interrupted devflow4qt command. The proposed commands have no implementation yet. The portability assessment rests on the behavior of standard streams and Python's available interfaces. In particular, Unix pseudo-terminals do not provide a portable solution for Windows.

The experiments ran in the existing temporary directory with anonymous pipes, pseudo-terminals and memory only. I did not create temporary files, run installation or repository checks that could write caches, or change any file, commit or Git state.

The review began at **19:41:06 UTC on 26 December 2026**. The final read-only Git check at **19:44:04 UTC** confirmed the requested tip and unchanged reviewed files.
