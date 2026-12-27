---
reviewer: codex:gpt-6.3-astra:high
date: '2026-12-27'
commits: b0525ab7ef095913781a1168fcc1b1c48315ac3c
---

# Code review of `devflow4qt run`

**Recommendation — fix the important findings before merging.** I found ways to start an old executable, contaminate standard output, and offer a command that runs something different from what the user requested.

I reviewed `6f2e8af..b0525ab7ef095913781a1168fcc1b1c48315ac3c`, excluding changes under `openspec/`. I read the requested requirements, design, decisions and previous review verdicts as context.

I found **8 important and 8 minor issues**. I classified none as critical.

## Important findings

### I1. An executable target can become an option of CMake

`src/devflow4qt/running.py:136–144`, `src/devflow4qt/cmake_commands.py:109–113`

CMake permits a target name beginning with a dash. Automatic selection passes that name directly to `cmake --build`, which can interpret it as an option.

For example, consider an executable with these properties.

```cmake
add_executable(--verbose EXCLUDE_FROM_ALL main.c)
set_target_properties(--verbose PROPERTIES OUTPUT_NAME app)
```

Suppose `app` exists from an earlier build and its source has changed. `devflow4qt run --verbose` constructs this command.

```sh
cmake --build build/dev --target all --verbose
```

CMake enables verbose output and builds `all`. The excluded executable can remain unchanged. The tool then starts the old `app`.

I verified the option interpretation with CMake 4.4.5 and the generated command with the actual Python implementation. I could not build the example here.

The previous review rejected a request to describe how users spell dash-prefixed names. This is a different problem affecting automatic selection, even when the user supplies no name. `--clean-first` is another particularly undesirable interpretation.

**Proposed change:** Refuse a selected target that cannot safely be passed as a target to CMake. Explain why and suggest renaming it. Apply the same check to dry runs and suggested commands. Add an integration test with an excluded target and an existing executable.

### I2. Two builds can silently use each other's executable

`src/devflow4qt/cmake.py:295–304`, `src/devflow4qt/running.py:147–172`

The program can be outside the build folder. The tool assumes that a successful incremental build establishes which build produced the file.

Consider a project using Unix Makefiles with the following setting.

```cmake
set_target_properties(app PROPERTIES
    RUNTIME_OUTPUT_DIRECTORY "${CMAKE_SOURCE_DIR}/bin")
```

Run these commands in order.

```sh
devflow4qt run
devflow4qt run --preset release
devflow4qt run
```

Both builds produce `bin/app`. On the third run, the Release executable can be newer than every prerequisite in the Debug build. Make can report success without linking it again. The tool describes a Debug build and starts the Release executable.

The build-folder locks also do not protect the shared output against concurrent builds in different folders.

This follows from the code and Make's timestamp rules. I did not run this project.

**Proposed change:** At minimum, warn when the executable is outside the build folder that another build may have replaced it. Recommend a separate output directory for each build. If the guarantee is that an unverified executable must never start, refuse this case unless its provenance can be established. Add a test alternating two build types with distinguishable output.

### I3. A successful Make invocation need not have built anything

`src/devflow4qt/cmake_commands.py:109–117`, `src/devflow4qt/build.py:384–387`, `src/devflow4qt/running.py:147–152`

The build inherits the caller's variables and those of the preset. In a configured Unix Makefiles folder, this permits the following case.

```sh
MAKEFLAGS=n devflow4qt run app
```

GNU Make prints the recipes without executing them and can return 0. An old executable is then started. The same problem is possible with `MAKEFLAGS=i`, which tells Make to ignore recipe failures.

I verified both behaviors with GNU Make using an in-memory rule whose command was `false`. Both returned 0. The complete CMake run was unavailable.

**Proposed change:** For Makefile generators, check the effective Make flags, including preset changes, before starting the build for `run`. Refuse modes that skip execution, touch outputs or ignore failures. Name the offending variable and tell the user how to clear it. Preserve ordinary Make settings, including parallelism.

### I4. A parsing error can put diagnostics on standard output

`src/devflow4qt/cli.py:119–129,284–309`, `src/devflow4qt/output.py:317–325`

`keep_output()` runs after argument parsing. Before that, a write failure on standard error makes `write()` redirect Python's error stream to the original standard output.

I reproduced this with:

```sh
devflow4qt run --typo 2>/dev/full
```

The command returned 1 and wrote the following to **standard output**.

```text
devflow4qt: cannot write to standard error: No space left on device; make room, or lead it to another place
```

A dry run with an invalid project also leaked this diagnostic.

This differs from the known case where an unwritable standard error produces no explanation. Here the diagnostic reaches the user's data.

**Proposed change:** Disable the fallback to standard output for diagnostics of `run` before parsing can produce an error. Keep explicit help and dry-run commands on their intended streams. Test malformed options, invalid option values and dry-run failures with `/dev/full`.

### I5. An unknown option beginning with `-h` prints help and succeeds

`src/devflow4qt/cli.py:108–114,284–298`

I reproduced these commands on Python 3.12.13.

```sh
devflow4qt run app -host
devflow4qt run app -hello
devflow4qt run app -hfoo
```

Each returned 0 and printed 4,250 bytes of help to standard output. No program started.

`allow_abbrev=False` does not disable argparse's handling of combined short options. Its help action can run before the remaining characters are refused.

This violates both the requirement for a misplaced program argument and the standard-output guarantee. A script expecting program data can accept the help text as a successful result.

**Proposed change:** Recognize help only for an exact `-h` or `--help` before the separator. Reject other words beginning with `-h` through the usual unknown-argument path. Test `-host` before and after `--`.

### I6. The suggested correction can change the program and reorder arguments

`src/devflow4qt/cli.py:342–361`

`_name_and_rest()` sorts words using `argv.index`. Every occurrence of an equal word gets the position of its first occurrence, including occurrences used as option values and the command name itself.

I reproduced the following results.

| Input after `devflow4qt run` | Suggested command |
|---|---|
| `app a b a -- q` | `devflow4qt run app -- a a b q` |
| `--preset debug app debug` | `devflow4qt run --preset debug debug -- app` |
| `-j 1 app 1` | `devflow4qt run --jobs 1 1 -- app` |

The second suggestion can start a different program if the project has both `app` and `debug`.

**Proposed change:** Preserve the position of each argument occurrence while parsing. Exclude recognized options and their values by position. Take the first remaining eligible word as the name and preserve the order of all others. Add tests for repeated words, values equal to target names and the word `run`.

### I7. A suggested correction silently drops `--dry-run`

`src/devflow4qt/cli.py:145–157`, `src/devflow4qt/suggest.py:26–55`

I reproduced:

```sh
devflow4qt run --dry-run app --delete-all -- 'a; b'
```

The suggested correction was:

```sh
devflow4qt run app -- --delete-all 'a; b'
```

Pasting it builds and executes the program with an option that the user had intended only to preview.

The assumption in `Arguments` that somebody pasting a suggestion wants a real build is unsafe for a syntax correction. The user has explicitly requested a dry run, and that option still fits.

**Proposed change:** Preserve `--dry-run` when correcting the syntax of the current invocation. Keep the existing separate policy for suggestions that explicitly explain how to perform a real build.

### I8. The write watchdog cancels the caller's alarm

`src/devflow4qt/output.py:258–275`, `src/devflow4qt/process.py:258–266`

`_watched()` replaces `ITIMER_REAL` and then disables it. It restores the handler and signal mask but loses the caller's timer. It also temporarily unblocks `SIGALRM`, which can consume a pending alarm belonging to the caller.

I compared a direct `execve()` with the actual `keep_output()` and `become()` path.

| Caller state | Direct start | Through the tool |
|---|---:|---:|
| `alarm(25)` before starting | 25 seconds remaining | 0 |
| Blocked and pending `SIGALRM` | Pending | No longer pending |

A program started under a launcher that uses an inherited alarm as a deadline can run beyond that deadline.

**Proposed change:** Preserve the caller's timer and pending signal state. Use a different mechanism for monitoring writes when the caller already owns an alarm, or restore the remaining time with elapsed time accounted for. Add both cases to the process tests.

## Minor findings

### M1. A missing artifact can turn several programs into an automatic choice

`src/devflow4qt/cmake.py:295–304`, `src/devflow4qt/running.py:189–193`

The design says to omit executable targets without artifacts. The requirement defines programs by executable targets for which CMake made rules.

I supplied `_programs()` with a synthetic reply containing `gui` without artifacts and `helper` with an artifact. The resulting command was:

```sh
cmake --build build/dev --target all helper -- --quiet
```

The tool would describe `helper` as the only program.

I did not establish that a supported CMake version produces this reply for an ordinary Linux executable. The existing tests nevertheless explicitly support replies without artifacts.

**Proposed change:** Keep the executable name even when the path is unknown. Count it when deciding whether the choice is unique. Refuse to start it when its file cannot be established. The design should follow the requirement here.

### M2. A program inherits a pending signal from a child of the tool

`src/devflow4qt/process.py:162–163,298–315`, `tests/support.py:151–180`

With `SIGCHLD` blocked by the caller, a child started and collected by the tool can leave a pending `SIGCHLD` across `execve()`.

I reproduced this by starting `/bin/true` before `become()` and examining `/proc/self/status` in the resulting program.

```text
SigBlk: 0000000000010000
ShdPnd: 0000000000010000
```

Without the intermediate child, `ShdPnd` was zero. A program waiting for child notifications can receive one before it has started a child of its own.

**Proposed change:** Record the initial pending state and avoid carrying a new notification from the tool's children into the program. Extend the native probe's Python reader to compare `SigPnd` and `ShdPnd` as well as dispositions and masks.

### M3. Closed standard streams are reopened in the program

`src/devflow4qt/output.py:155–170,225–229`

The design deliberately substitutes `/dev/null` for closed streams. The requirement promises the standard streams of a direct invocation.

I verified that a program started with descriptors 0 and 2 closed sees both pointing to `/dev/null` through the tool. A direct start leaves them closed. Reading a closed descriptor gives `EBADF`, whereas reading `/dev/null` gives EOF.

**Proposed change:** Remember which descriptors were originally closed. Keep the substitutes during the build, and mark them close-on-exec during the final handoff. Restore their previous state on refusal. Alternatively, explicitly approve and document the design's exception to the requirement.

### M4. A pasted command can change non-ASCII arguments

`src/devflow4qt/running.py:184–186,292–300`, `src/devflow4qt/output.py:86–88,144–149`

With `PYTHONIOENCODING=ascii`, I passed `café` to `/bin/echo` through the implementation.

The program received the UTF-8 bytes for `café`. The tool printed:

```sh
/bin/echo 'caf\xe9'
```

Pasting this into `sh` produced the literal characters `caf\xe9`.

Shell quoting is correct before the text stream changes the encoded representation.

**Proposed change:** Write executable command lines using the same filesystem encoding and byte-preserving conversion as the arguments passed to `execve()`. Keep the existing escaping policy for ordinary diagnostics. Test by pasting the emitted bytes and comparing argument bytes.

### M5. Some valid one-line arguments suppress the offered command

`src/devflow4qt/suggest.py:94–104`, `src/devflow4qt/running.py:255–256`, `tests/test_run_choice.py:252–254`

`str.isprintable()` rejects tabs as well as newlines.

For a project with `app` and `test`, I supplied an argument containing a horizontal tab. The message ended with:

```text
the project has the programs 'app' and 'test'; name one of them
```

There was no command. A quoted tab can be represented in a one-line POSIX shell command.

The requirement for an offered command also has no exception for a newline, although the current test deliberately expects omission in that case.

**Proposed change:** Distinguish line-breaking characters from characters that can safely remain inside quotes. For arguments that cannot be shown faithfully on one line, provide a safe representation or explicitly explain why the command is omitted and settle that exception in the requirements.

### M6. The dry-run summary promises a start that is still unknown

`src/devflow4qt/running.py:120,159–166`, `tests/test_run_dry_run.py:102–123`, `CHANGELOG.md:34`

For a configured library-only project, a misspelled name or several programs without a name, the dry run says that only a real run can determine the program. Its final line nevertheless says:

```text
devflow4qt: a real run would configure build/dev, build it and start a program; this dry run has changed nothing
```

With an unchanged library-only project, the real run stops before building.

The help also does not explain when the program command is omitted. The changelog omits the `-D` exception.

**Proposed change:** When selection is unknown, use a conditional summary such as “a real run would configure build/dev and, if a program can be chosen, build and start it.” Explain the last-configuration and `-D` rules in the help and changelog. Keep the approved dry-run exit status.

### M7. The in-process test fixture leaks a descriptor per real run

`src/devflow4qt/output.py:193–216`, `tests/conftest.py:130–137`

The fixture restores descriptor 1 and closes its own duplicate. It leaves the duplicate created by `keep_output()` open. The next invocation overwrites `_Kept.number`.

I repeated twelve refused invocations of `main()` using the fixture's restoration pattern. The descriptor count grew from 5 to 17.

This can make later tests fail under a low open-file limit. An ordinary one-shot invocation releases the descriptor when it exits.

**Proposed change:** Give ownership of the saved descriptor an explicit lifetime. Close it when a real invocation returns without executing the program. Leave descriptor 1 redirected as required by the design. Add a repeated-refusal test that checks the descriptor count.

### M8. The build-beside-program test can wait forever

`tests/test_run_program.py:273–288`

`process.stdout.readline()` and `process.stdout.read()` have no deadline. Meanwhile, stderr is a separate pipe that nobody drains.

An implementation that fails to print `started`, a build that fills the stderr pipe, or a program that fails to finish after `go` can block the test indefinitely. The subsequent `wait(LIMIT_S)` is never reached.

**Proposed change:** Wait for readiness with a deadline while draining both streams, or use a readiness file and redirect stderr to a temporary file. Use `communicate(timeout=LIMIT_S)` for the final output. Keep the existing assertion that the running process survives the second build.

## Other observations

- **Program selection and failed builds.** For ordinary target names, the real run reads the new configuration, checks the build folder's ownership and Qt, selects before building, and starts the program only after a successful build. I found no separate route around those checks.
- **Presets and `-D`.** The real run uses the configured model. The dry run correctly suppresses program selection when `-D` is present. I found no additional discrepancy in the separation of the preset environment from the program environment.
- **Signals and process replacement.** The ordering around `execve()`, restoration after refusal, preservation of ordinary inherited descriptors and handling of stop requests are well considered. The tested background terminal correctly stopped the resulting program with `SIGTTIN` and resumed it in the foreground.
- **Removal commands.** Replacing `run` with `build` and removing the program name and arguments is correct. I found no new issue in this change.
- **Scenario checking.** The replacement of modified requirements is consistent with the intended workflow. The scenario check passed.
- **Simplification.** In `running.py:191–193`, the unnamed case constructs a list of every name and then searches it for every program. A direct `len(programs) == 1` check expresses the rule more clearly. With synthetic inputs, the present implementation took approximately 0.15 seconds for 5,000 programs and 0.62 seconds for 10,000.

## Verification

I started at **15:55:05 UTC** on 27 December 2026 and completed the review within the requested time limit.

The checkout, Git state and repository files were left unchanged. I used the original `process.py` and `keeper.py` throughout.

| Check | Result |
|---|---|
| `uv sync --locked` | Blocked by the read-only uv cache |
| Requested `uv run --locked pytest -q -n 2 …` | Blocked before pytest started |
| Scenario checker with `--change 0005-run` | Passed |
| Selected name and output tests | 28 passed |
| Selected CLI stream and error tests | 42 passed |
| Direct calls of existing file-free `test_become.py` cases | 14 passed |
| `git diff --check` for the review range outside `openspec/` | Passed |

For the executable checks, I used an existing Python 3.12.13 environment, verified that the imported code belonged to this checkout, disabled bytecode and pytest cache writing, and set `XDG_DATA_HOME` to a temporary location.

I also exercised malformed arguments, full error output, missing uv, command quoting, descriptor lifetime, inherited alarms, pending signals, closed streams, background terminal behavior and refused execution. I checked CMake argument interpretation with the pinned CMake 4.4.5.

## Not completed

The filesystem restrictions also made the temporary directories read-only. Consequently, I could not run the complete requested suite, compile the native probes, create fresh CMake projects, or execute the real Qt integration tests.

The full build examples in I1–I3 therefore remain integration cases to verify. The report distinguishes these from the failures I reproduced directly.
