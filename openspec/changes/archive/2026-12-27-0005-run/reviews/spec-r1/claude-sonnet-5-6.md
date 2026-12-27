---
reviewer: claude-code:claude-sonnet-5-6:high
date: '2026-12-27'
commits: 30869bc483386a0fa50efcec3ba7d7e0440de7e3
---

# Review of the requirements of `devflow4qt run`

**Result:** 2 critical findings, both about `run` without a name, then 9 important and 5 minor ones. I agree with D01–D03 and D05–D09, some with additions, and would change D04.

**Basis:** I read the three documents of the change, the context you named and parts of the code. I ran no CMake, CTest, Python or tool command, so every example below is **thought through, not tried**. The CMake and `execve` facts come from "Tried already", and I did not check them again. Where I name a file and line, I read it in the code. I changed nothing.

## Critical

### C1. A program chosen without a name can be old or missing

**Place:** requirement "Run", last sentence.

**Problem:** A program outside of the default target is built only "when the user has named it". A program can also be chosen without a name, and the file API does not say whether it is in the default target.

**Example:** A library has `add_subdirectory(examples EXCLUDE_FROM_ALL)` with one program `demo`.

1. `devflow4qt run demo` builds and starts it.
2. The developer changes `demo.cpp`.
3. `devflow4qt run` chooses `demo`, builds only the default target and starts the **old** `demo`, probably with status 0.

In a new build folder the file is missing, and the run ends with 1. The first case is what the proposal wants to prevent, and it breaks goal 2.

**Text:** "Besides what `build` makes, it SHALL build the program that it starts, also when this is not part of the default target."

**Scenario:** "WHEN the only program is marked with `EXCLUDE_FROM_ALL`, was built, its source has changed, and `devflow4qt run` runs, THEN the new program is started."

A program chosen only after the build (gtest) then needs a second, short build of its target.

### C2. A test that starts the application removes it from the choice

**Place:** requirement "Chosen program", D04.

**Problem:** Smoke tests such as `add_test(NAME smoke COMMAND app --version)` are common. `app` then counts as a program of a test.

**Examples:**

| Project | `devflow4qt run` |
|---|---|
| `app` with a smoke test, nothing else | ends with 2, although there is one program |
| `app` with a smoke test, plus `tst_app` | ends with 2 |
| `app` with a smoke test, plus a helper `convert` | **starts `convert` without a word** |

The last case is a guess, and nothing names what was left out (goal 2).

**Text:** "Without a name the tool SHALL start the program when there is only one. With several, it SHALL leave out the programs of tests: those that a test starts and that have no rule for the installation. When one program is left, it SHALL start it and name on standard error those that it has left out. A test starts a program when CTest names the file of this program as the one that the test runs."

**Scenarios to add:**
- the one application with a smoke test is started;
- an installed `app` with a smoke test beside `convert` ends with 2.

**What this rule still gets wrong:**
- An application with a smoke test and **no** install rule, beside a helper: the helper is started. The notice makes this visible.
- A library whose only program is one test: that test is started.

The file API already lists install rules. When two installed programs remain, the tool can also end with 2 before the build. The definition of "a test starts" is needed in any case: a test run through `cmake -P`, `sh -c` or `xvfb-run` does not name the program, and the scenarios cannot be tested without saying what counts.

## Important

### I1. Contradiction with `cli` "Details of a run"

**Place:** "Exit status of the program"; proposal, "Modified Capabilities: None".

**Problem:** `cli` says that when a program ends whose command was printed, "its status and duration SHALL follow". `run` says nothing is printed, also with `--verbose`. Both are SHALL.

**Example:** `devflow4qt run --verbose`: one of the two requirements fails.

**Text:** add a MODIFIED delta for `cli`, "…status and duration SHALL follow, except for the program of the project that `run` starts", and name `cli` in the proposal.

### I2. "What the tool … print SHALL go to standard error" is too wide and too narrow

**Place:** "Output of the program".

**Problem:**
- It is too wide: a dry run of the same spec prints lines to standard output, and so does `--help`.
- It is too narrow: it does not name uv installing CMake and Ninja, or CTest.

**Example:** `devflow4qt run --dry-run app > cmds` must fill the file by one requirement and must not by the other.

**Text:** "In a real run, everything that is printed before the program starts SHALL go to standard error, so that standard output has only what the program prints."

### I3. The wrong stream decides how much the build prints, and the last line of `build` is open

**Place:** D08, against `build` "Output of a build".

**Problem:** `build` asks for short output when standard **output** is no terminal (`output.py:78`). In `run` the build writes to standard error.

**Examples:**
- `devflow4qt run > data.json` in a terminal: a long first build shows no progress.
- `devflow4qt run 2> build.log` with a terminal on standard output: the log gets every step.

The spec also does not say whether "built build/dev (Debug) with Qt …" appears before the program. It tells a user which Qt and build type are running.

**Text:** "For `run`, standard error decides what `build` decides by standard output. After a successful build the line of `build` SHALL stand before the printed line of the program."

### I4. The printed line of the program is not defined for another current folder

**Place:** "Dry run of the program", scenario "Known program"; `cli` "Printed commands"; D06.

**Problem:** A printed line must work in the folder of the project, but the program runs in the folder of the caller. "In this folder" can mean either one.

**Example:** `devflow4qt run -- notes.txt` in `docs/`: the line `build/dev/app notes.txt`, pasted in the project, opens another file. With `RUNTIME_OUTPUT_DIRECTORY` set to the project folder, a bare `app` would be searched in `PATH`.

**Text:** "The printed line SHALL start the program in the current folder of the run; when this is not the folder of the project, the line changes into it in a subshell. The path of the program has a `/`." For example: `(cd docs && ../build/dev/app notes.txt)`.

**Scenario:** "…pasted into a shell in the folder of the project, starts the program with these arguments **in the folder where the dry run was started**."

### I5. Asking CTest is not specified

**Place:** "Chosen program", "No such program".

**Problem:** The choice needs CTest, but nothing says:
- when it is asked;
- what status a failure has;
- what happens to the log of the last test run. A question to CTest writes it anew (`ctest.py:334`), and with gtest `PRE_TEST` discovery it can start programs.

**Example:** `devflow4qt test` fails, then `devflow4qt run`: the log of the failure may be gone. A broken `TEST_INCLUDE_FILES` file has no exit status.

**Text:** "The tool SHALL ask CTest only when no name is given and there are several programs. The log of the last test run SHALL stay, and a list of tests from an earlier run SHALL NOT count. When CTest cannot answer, the tool SHALL start nothing, end with 1, and name the programs and `devflow4qt run NAME`."

### I6. The dry run promises too little in one case and leaves CTest open

**Place:** "Dry run of the program".

**Problem:** "When the last configuring tells which one it is … Otherwise … only a real run can find out." With `gui` and `cli` the folder does tell: there are two. And `test` forbids asking CTest in a dry run.

**Example:** `devflow4qt run --dry-run` after a build with `gui` and `cli` says that only a real run can find out the program. A real run ends with 2.

**Text:** "A dry run SHALL NOT ask CTest. When the last configuring does not decide the program, a notice SHALL say that only a real run can, and name the programs of that configuring, if any." The status stays 0, because the project may have changed since.

### I7. Two predictable failures get no explanation

**Place:** "Place of the program", D06.

**Problem:** After the tool has become the program, it can explain nothing.

**Examples:**
- **No display:** `devflow4qt run` of a window in a container ends with 134 and Qt's advice to install a package. The reason for D07 of `test` calls this advice useless.
- **Preset variables:** a preset sets `QML_IMPORT_PATH` or `LD_LIBRARY_PATH` in `environment`. `test --preset x` passes and `run --preset x` cannot load its modules.

**Text:** "Before the start, a notice SHALL say when there is no display (as for `test`), and that `QT_QPA_PLATFORM=offscreen` in front of the command runs a program without one. Another SHALL name the variables of the preset that the program does not get."

The values stay unprinted, and the program still runs as typed.

### I8. "Variables as they were" and signals: two traps without a scenario

**Place:** "Place of the program".

**Problem:**
- With a `C` or `POSIX` locale, Python sets `LC_CTYPE` for its child processes (PEP 538). I know this from the PEP and did not try it. A plain `execve` with `os.environ` then breaks the promise. On Linux, `/proc/self/environ` still has the variables as received.
- `uv run` changes `PATH` and more, so only "as the tool got them" can be promised.
- `SIGPIPE` must be given back, and no scenario notices if it is not.

**Example:** in a container without `LANG`, the program gets `LC_CTYPE=C.UTF-8`, which the shell did not set.

**Text:** "…with the variables as the tool has got them, none added, changed or removed."

**Scenarios:**
- "WHEN no locale variable is set, THEN the program gets none."
- "WHEN a program writes lines without end and `devflow4qt run | head -n 1` runs, THEN the program ends by `SIGPIPE` as it does alone."

### I9. A request to stop just before the start can be lost

**Place:** between "Run" and "Place of the program".

**Problem:** The tool's handler only notes a signal (`process.py:114`). A replacement of the process right after the signal would drop that note.

**Example:** an agent sends `SIGTERM` as the build ends, and the server starts anyway.

**Text:** "After a request to stop that comes before the program has started, no program SHALL start, and the command ends as during a build."

A design has to block the signals around the last check for this to hold.

## Minor

**M1. Messages for arguments** ("Arguments of the program", "No such program").
- `devflow4qt run notes.txt` is a likely mistake, and the message for a wrong name does not mention `--`.
- "Names both and `devflow4qt run`" gives no line that can be pasted.
- **Text:** "The message SHALL offer the command with `--` in its place. A command that any message of `run` offers SHALL keep the name and the arguments of the program." `suggest.py:27` has no field for these arguments today.
- For many programs, list at most ten, as `test` does.
- `run 'My Player'` should answer that the target is `gui`.

**M2. No program to start** (scenario "Library").
- "The project has no program" does not say what helps.
- **Text:** "…and that an option of the project can switch programs on, set with `-D`. When the only programs are those of tests, it says so and names `devflow4qt test`."

**M3. Help of `run`.** An agent knows only `--help`. Require it to say:
- `run` ends when the program ends, so a window or a server blocks;
- after the start, the statuses 1, 2 and 3 are the program's own;
- `--help`, `-j`, `-D`, `--verbose` and `--dry-run` before `--` belong to the tool. `run app --help` shows the help of `run` with status 0, and `run app -j 2` gives the program nothing;
- `--` means "arguments of the program" here, but "names" in `test`.

**M4. Wording.**

| Now | Problem | Proposed |
|---|---|---|
| "programs … that CMake builds for the build type of this folder" | contradicts `EXCLUDE_FROM_ALL`, which CMake does not build by default | "the programs that the configured folder has" |
| "Place of the program", "take the place of the tool" | "place" has two meanings, and the second says how, which cannot hold on Windows | "Start of the program"; "The process that the caller has started SHALL be the program" (Linux) |
| "cannot be started", scenario "for another computer" | a missing library also means "cannot start" to a user, but gives 127 from the program and no word from the tool | "When the system refuses to start the file, …"; add what helps |
| scenario title "Only program" | the project has two programs | "Program beside a test" |

**M5. D09 has a gap in its reason.** In `asan`, undefined behavior prints a message and the status can stay 0, which a script reads as success. Keep the behavior, and let the help name `UBSAN_OPTIONS=halt_on_error=1`.

## What would surprise (question 1)

| Case | What happens as written | Finding |
|---|---|---|
| One program with tests | works, but not with a smoke test | C2 |
| Library with an example | old or missing program if excluded; no hint if switched off | C1, M2 |
| Several programs | 2, or 1 after a build with gtest. Tools of fetched libraries and excluded benchmarks count too, so one application can still give 2 | C2 |
| Program with arguments | some options go to the tool without an error | M3 |
| Program that asks questions | works: the build reads no input (`process.py:259`) | none |
| Window | abort without a display; blocks with one | I7, M3 |
| Server for hours | works, and `build` beside it works. A second `run` during the first build ends with 1, as `build` does | none |
| File or pipe | data stays clean; the amount of build output is odd | I2, I3 |
| `asan` | status 0 despite undefined behavior | M5 |
| Project in a folder below | ends with 2 and names `--project`; the printed line then needs a `cd` | I4 |

## The decisions (question 3)

| Row | Verdict | Reason |
|---|---|---|
| D01 build first | agree | Goal 2. An option to skip the build is not needed, since the printed line starts the old program. |
| D02 default target plus the program | agree, extend (C1) | An old plugin would be silent. The price: a broken test or benchmark in the default target stops `run`. That is an honest failure, and I would accept it. |
| D03 target name | agree | Add the hint for a file name (M1). |
| D04 program without a name | **change** (C2) | "Guesses nothing" ranks above "a good default". |
| D05 `--` | agree | Like `cargo run`. The help and the messages have to carry it (M1, M3). |
| D06 folder and variables | agree, add notices (I7, I8) | Passing the preset's variables would match `test`, but the program would no longer run as typed. A notice is the easier way to undo. |
| D07 become the program | agree | A parent process would need forwarding code for no daily gain. State the result, not the method (M4), and cover I1 and I9. |
| D08 build output to standard error | agree | Fix which stream decides (I3) and the wording (I2). |
| D09 no sanitizer options | agree | See M5. |

## What can go (question 4)

Little; nothing repeats `cli` or `build` enough to matter.
- The scenario "Program of a test" can be one more `THEN` in the first scenario.
- "The tool SHALL leave nothing running beside it" follows from becoming the program.
- In "Request to terminate", `SIGKILL` adds nothing over `SIGTERM`.
- In "Error in the code", "the last line begins with `devflow4qt:`" repeats `cli`. Keep the scenario itself: "no old program starts" is the main promise.
