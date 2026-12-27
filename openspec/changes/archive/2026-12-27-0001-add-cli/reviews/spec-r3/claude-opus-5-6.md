---
reviewer: claude-code:claude-opus-5-6:high
date: '2026-12-26'
commits: 089d673fc16d1175626a742abe4474298a7b788b..083168eb9e102bfd6cc9676ef16f5137fb4eb174
---

# Third review of `0001-add-cli`: "Details of a run" and "Log file"

There is no critical finding, but there are 7 important and 5 minor ones. The largest group comes from one sentence, "The screen SHALL show the same as without this option" (`spec.md:117-118`). No implementation can keep it.

**Basis of the findings:** I tried nothing. The allowed commands include no Python, CMake, Ninja or shell, and the run may create no file.
- "Read" means that I found it in this repository or in files installed here.
- "Known, not tried" is general knowledge that a short trial should confirm before `design.md`.

Line numbers without a file name refer to `openspec/changes/0001-add-cli/specs/cli/spec.md`.

## Important

### 1. A log written only at the end passes every scenario
- **Requirement and lines:** Log file, 115-132; Stopping a command, 261-265.
- **Problem:** Nothing says that the screen and the file are written while the programs run. Nothing says what the log holds after an interrupt.
- **Example:** An implementation calls `subprocess.run(..., capture_output=True)`, then prints the output and writes the log.
  - It passes "Log of a failure", "Two runs with one file" and "Log that cannot be written".
  - The user sees nothing during a build of 20 minutes. After Ctrl-C the output is on neither the screen nor in the file, although a hanging build is a main reason for a log.
- **Text:** Add to the requirement: "Both the screen and the file SHALL get the output while the programs run. When a command is stopped, the file SHALL hold everything up to then and say that it was stopped." Add two scenarios:

> #### Scenario: Log while the command runs
> - **WHEN** the first of two build steps has printed a line and ended, the second one waits, and `devflow4qt build -j 1 --log-file build.log` runs
> - **THEN** the line is on the screen and in `build.log` before the second step ends
>
> #### Scenario: Log of a stopped command
> - **WHEN** this build is then stopped with Ctrl-C or SIGTERM
> - **THEN** `build.log` still holds the line, and says that the command was stopped

The scenario needs two steps because Ninja holds back the output of a step until the step ends (read in the Ninja manual).

### 2. "The screen SHALL show the same" cannot be kept
- **Requirement and lines:** Log file, 117-118; Standard output, 93-95.
- **Problem:** To copy the output, the tool has to put a pipe or a pseudo terminal between the program and the screen.
  - **Progress:** It is not "missing" in a pipe, there is more of it. Ninja rewrites one line on a terminal and prints one line per step into a pipe (known, not tried).
  - **Order:** CMake prints `STATUS` messages to standard output and warnings and errors to standard error (read in the help of CMake 3.28). With two pipes, the order between them can change on the screen and in the file.
  - **One pipe for both:** This keeps the order but mixes the streams. `devflow4qt build --log-file build.log > out.txt` would then hide CMake's errors in `out.txt`.
  - **Pseudo terminal:** This is no way out. The `pty` module of Python says "Only tested on Linux, FreeBSD, and macOS" and imports `tty` (read), so it does not serve Windows. A single one also mixes the two streams.
- **Example:** A build of 500 files shows one changing line without the option and about 500 lines with it. A strict test of line 117 fails for every implementation.
- **Text:** Replace the sentence with: "With this option the programs write into a pipe and not to a terminal. Their text SHALL reach the same stream as without it, standard output or standard error, and the file unchanged. Colors may be missing, progress may appear as lines of its own, and the order between the two streams may differ."

### 3. A program that `run` starts can break when its output is copied
- **Requirement and lines:** Log file, 116 ("Every command") and 117 ("the output of the programs").
- **Problem:** A program of the project may talk to the user, and it notices that its output is no longer a terminal. "Stopping a command" leaves such programs to `run` (264-265); "Log file" does not.
- **Example** (known, not tried):
  - A C program calls `printf("Name? ")` and then reads. In a pipe the question stays in its buffer, so the user sees an empty screen and a program that seems to hang.
  - On Windows, Qt sends `qDebug()` to the debugger when standard error is no console. The messages would then be missing on the screen and in the log.
- **Text:** Add: "For the output of a program of the project, `run` has rules of its own." I recommend for the requirements of `run`: the program keeps the terminal, and the log holds the command, the exit status, the duration and a line saying that the output is not in it.

### 4. A process left in the background can keep the tool from ending
- **Requirement and lines:** Log file, 117; Stopping a command, 262-264 and 273.
- **Problem:** A pipe closes only when every process that inherited it has ended. `Popen.communicate()` reads until then (read in `subprocess.py`). "Stopping a command" exempts processes in a session of their own, and exactly these can hold the pipe.
- **Example:** `execute_process()` without `OUTPUT_VARIABLE` shares the output of CMake (read in the CMake help). If it starts a server that stays, such as one for a compiler cache, `devflow4qt build` ends but `devflow4qt build --log-file build.log` waits for the server. After Ctrl-C it can miss the limit of one minute. A program that `run` starts and that calls `QProcess::startDetached()` can do the same.
- **Text:** Add: "The option SHALL NOT change when a command ends: it does not wait for a process that its program has left behind." Add a scenario:

> #### Scenario: Process that stays
> - **WHEN** `CMakeLists.txt` starts a process that moves into a session of its own, keeps the output open and runs for ten minutes, and `devflow4qt build --log-file build.log` runs
> - **THEN** the command ends when the build has ended, with exit status 0

### 5. The tool can delete the log that it is writing
- **Requirement and lines:** Log file, 116 and 126-128; `docs/project-interface.md`, "What the tool makes in a project".
- **Problem:** The tool empties `build/install`, `build/check` and `build/pre-push`. No text forbids a log there. This touches the first priority of the owner, that nothing of the user is lost.
- **Example:** `devflow4qt check --log-file build/check/run.log` runs twice.
  - On Linux the second run removes the log of the first, and possibly its own while it writes.
  - On Windows removing an open file usually fails, so the command would fail (known, not tried).
- **Text:** Add: "A FILE in a folder that the tool empties SHALL be refused with 2, before anything is removed." Add a scenario: "**WHEN** `--log-file build/check/run.log` is given to any command **THEN** the exit status is 2, nothing is started or removed, and the last line names the folder and says to choose another one".

### 6. `run --verbose` contradicts "Errors name the next step"
- **Requirement and lines:** Details of a run, 102-104; Errors name the next step, 169-170.
- **Problem:** `--verbose` has to show the exit status and the duration of each program, which are known only after it ends. Line 170 says that `run` "SHALL add no line of its own" when it ends with the status of the program.
- **Example:** `devflow4qt run app --verbose`, and `app` ends with 7. Either the line with status and duration is missing, or line 170 is broken.
- **Text:** In 169-170 write: "SHALL add no line of its own, except the details of `--verbose`." In 102 add: "The details SHALL stand before the last line that begins with `devflow4qt:`."

### 7. "Reason for a choice" checks no reason
- **Requirement and lines:** Details of a run, 106-109.
- **Problem:** The requirement promises "why it decided so", but the scenario asks only for names, versions and durations. The preset and the variables have no scenario either. The second part cannot be tested as written: CMake prints its own durations, and a second build prints other text than the first.
- **Example:** An implementation that prints `cmake 4.4.4 /path/cmake 3.1 s` and never a reason passes.
- **Text:** Replace the second part with "**AND** no line of the details is on standard output, and the exit status is the same as without `--verbose`". Add a scenario:

> #### Scenario: Where a version comes from
> - **WHEN** `devflow4qt build --verbose` runs once in a project whose `uv.lock` fixes `cmake==4.4.4` for the group `dev`, and once in a project that names no version
> - **THEN** standard error says that CMake comes from `uv.lock` in the first run and from the tool in the second, and whether a preset is used

## Minor

### 8. The rule for secrets has two gaps
- **Requirement and lines:** Details of a run, 103-104; Log file, 118-119.
- **Problem:** "The variables that the tool sets or removes" does not say whether the old value of a removed variable is shown. The help warns only of paths, but the log also holds the arguments and the output of programs.
- **Example:** The tool removes a variable of uv that holds [an address with a user name and a token], and `--verbose` prints its value. Or `devflow4qt run app --token abc --log-file run.log` writes the token into the file.
- **Text:** "Of a variable that it removes or replaces, only the name and the new value SHALL be shown." And: "The help SHALL say that the file holds paths of this computer, the arguments and the output of programs, and can therefore hold secrets."

### 9. A log that cannot be written is only half described
- **Requirement and lines:** Log file, 130-132.
- **Problem:** The rules in `openspec/config.yaml` ask for an exit status for every failure and for what the output tells the user. The scenario names no message. A disk that fills up during the run is not covered at all.
- **Example:** The disk is full after ten minutes. A traceback, a stopped build and a silently incomplete log would all be allowed or unclear.
- **Text:** Extend the scenario: "…, and the last line names the folder and says to create it or to choose another file". Add to the requirement: "When FILE cannot be written any more during a run, the command SHALL go on, say so on standard error, and end with 1 instead of 0." This follows adr-0002, where 0 means that everything asked for is done. `run` keeps the status of its program.

### 10. It is open whether wrong arguments are logged
- **Requirement and lines:** Log file, 116-117 ("the notices and errors of the tool").
- **Problem:** Wrong arguments are found before the tool knows the file for certain.
- **Example:** `devflow4qt build --jobs 0 --log-file build.log` ends with 2. The text demands the error in the log, but `argparse` normally ends before a log is open.
- **Text:** "The log begins when the arguments are accepted; an error in them is only on the screen."

### 11. The lists say too much and too little
- **Requirement and lines:** Details of a run, 102-104; Log file, 116-117.
- **Problem:**
  - "Each program" and "the output of the programs" also cover hidden questions such as `cmake --version`, or the long JSON output of CTest.
  - A command such as `format` has no Qt. A dry run on a new computer has no path or version of a program that is not installed.
  - What the tool itself prints to standard output, such as the lines of a dry run or a later summary of `check`, is not clearly in the list for the log.
- **Text:** In 102: "as far as the command uses and knows them: the project, …". In 116-117: "the details of `--verbose` and everything that the command shows".

### 12. `docs/project-interface.md` does not name the log file
- **Place:** the paragraph "Outside of the project the tool writes into …".
- **Problem:** This list reads as complete and is part of the public interface. A log can lie outside of the project, so the page is no longer true.
- **Text:** Add "and the file of `--log-file`".

## Answers to the questions

1. **Contradictions:** One is direct (finding 6). Two promises conflict in practice: "Standard output" (finding 2) and "Stopping a command" (finding 4). I found no conflict with a decision record. `openspec/config.yaml` is missed in finding 9.
2. **Screen and file at the same time:** Yes on all three systems, with one pipe for each stream, bytes copied unchanged and written at once. The promise has to give up the terminal look and the order between the streams. Programs of `run` need their own rule.
3. **Tests:**

| Scenario | Testable | Wrong implementation that passes |
|---|---|---|
| Reason for a choice | only partly | one that gives no reason |
| Secret in the environment | yes | one that prints the values of removed variables |
| Log of a failure | yes | one that shows and writes everything at the end |
| Two runs with one file | yes | the same one |
| Log that cannot be written | yes | one with a message that does not help |

4. **What can be left out:**
   - the list of contents in 116-117, replaced by "the details of `--verbose` and everything that the command shows";
   - the promise of the same screen;
   - the output of programs that `run` starts.

   Two commands that write one log at the same time need no requirement.

## Checked without remarks

- **Dry run:** It excludes the log file from what may not change, and 2 for a wrong log folder fits "the arguments are wrong".
- **Printed commands:** The tool can write a command to the screen and the log before it starts the program.
- **`--verbose` alone:** It needs no pipe, so programs keep the terminal, as `proposal.md` promises.
- **Relative paths:** A relative `--log-file` counts from the current folder (line 42).
- **`proposal.md` and `docs/todo.md`:** Both fit the decision for two options and no file for settings.
- **Review reports:** A search for home folders and Gmail addresses in the change folder found none.

## Limits

- Findings 1, 5, 6, 7 and 9 to 12 follow from the texts, apart from the behavior of Windows in 5 and of `argparse` in 10. Findings 2, 3 and 4 rest partly on known behavior that I did not try.
- I could not read the installed Ninja and Qt sources. The help of CMake was that of 3.28, not of the version that the tool will bring.
- I looked at the other 13 requirements only where they meet these two. Of the changes to `DEVELOPMENT.md`, `pyproject.toml` and `openspec/README.md` I read only the diff, and I did not judge the older review reports.
