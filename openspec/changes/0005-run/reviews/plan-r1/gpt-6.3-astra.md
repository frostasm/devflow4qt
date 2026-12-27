---
reviewer: codex:gpt-6.3-astra:high
date: '2026-12-27'
commits: 24eca90669d735eea8bc704ee9d2663558058e4b
---

# Design review of `devflow4qt run`

**Verdict — revise before implementation.** The basic design is sound. I found no critical defect, but several important gaps in failure handling, dry runs and testing. All 28 scenarios of `run` have task entries.

## Important findings

### I1. A failed write can reach the program's standard output

**Place** — `design.md:51–54`, `output.py:254–287`, `cli.py:265–273,309–317`.

On a full standard error, `write()` makes `sys.stderr` refer to `sys.stdout`. Restoring descriptor 1 before the CLI prints the error sends that error into the user's data. A verbose project notice can fail even before `running.py` takes control. A failed buffered write can also survive `_discard()` and appear after restoration.

**Example** — `run --verbose >data.json 2>/dev/full`. I reproduced both the diagnostic and buffered bytes reaching standard output.

**Change** — Protect standard output before the first notice. Keep it protected through failure reporting, including interpreter shutdown. Restore it for `execve()` only, and protect it again if execution fails. Test buffered and unbuffered Python, a full disk and a broken pipe.

### I2. `become()` needs a failure path for every step

**Place** — `design.md:60–68`, `process.py:144–169`.

After resetting `SIGPIPE`, reporting a failed `execve()` to a closed pipe kills the tool with signal 13. I reproduced this. A failure after blocking signals can also leave the caller's mask changed. Moreover, `stop_by_signals()` currently discards the original disposition of `SIGCHLD`.

**Change** — Save the original `SIGCHLD` disposition at entry. Prepare the arguments, environment and paths before changing signals. Save the signal mask and restore it with `SIG_SETMASK`. On every unsuccessful return, restore the tool's handlers and streams before reporting the failure. Include failures of `dup()`, `dup2()` and signal setup. Use `finally`, since `Stopped` derives from `BaseException`.

### I3. The last signal check assumes a single thread

**Place** — `design.md:61–64`.

`pthread_sigmask()` blocks signals only in the calling thread. I reproduced a worker receiving SIGTERM after the last check, `_request.signal` becoming 15, and the program starting anyway.

**Change** — Make single-threaded execution an explicit condition of this handover. Ensure any tool workers have ended. Check the recorded request again after replacing the handlers. Test this interval separately from a signal during the build.

### I4. The dry-run paths disagree

**Place** — `design.md:33–34,85`, `build.py:315–319,378–422`.

Section 1 refuses a missing program, while section 7 promises a notice in a dry run. An unresolved preset without CMake bypasses both `targets()` and `after_building()`. I confirmed that only `variables()` and `foretell()` run there.

There is also a risk in accepting an unchecked name. `run --dry-run install` could print a command that installs the project when pasted.

**Change** — Refuse unknown names only in real runs. Add `--target all NAME` only for a confirmed executable. Otherwise print the ordinary build command and the unknown-program notice. Implement the notice in `foretell()` too. Add tests for an unresolved preset, a missing name in an old model and a named run with `-D`.

### I5. The build command needs an explicit insertion point

**Place** — `design.md:27–33`, `build.py:356–375,607–608`, `cmake_commands.py:89–113`.

Appending targets to the existing options produces `-- --quiet --target all app`. Ninja receives CMake's options.

**Change** — Call `targets(model)` after configuration has been accepted and before constructing `Ready`. Insert `--target all app` before `*quiet`. Return an empty tuple for `build` and `test`. Extend `test_build_steps.py` to check the order and unchanged commands.

### I6. The printed command can enter the wrong folder

**Place** — `design.md:74–75`.

`cd docs` obeys `CDPATH`. I reproduced a shell entering another directory and printing its path. A folder removed during the build also makes a later `Path.cwd()` raise, although the initial check in `cli._start()` succeeded.

**Change** — Use a quoted absolute directory or `./docs`. Handle a disappearing current folder with a `ToolError`. Print `output.last(ready.last)` explicitly before the real program command, since successful execution never returns to `cli._run()`.

### I7. The planned test infrastructure cannot be reused unchanged

**Place** — `design.md:89–93`, `tasks.md:3,36–59`.

- `tests/conftest.py:106–129` runs the command inside pytest. A successful `execve()` would replace the test runner. Use a subprocess fixture for real runs, with configurable input and inherited descriptors.
- A Python script changes `LC_CTYPE` and `SIGPIPE` itself. Use a native probe for these scenarios. Rebuild actual sources for the changed-program and plugin scenarios.
- `tests/test_help.py:161–178` pastes examples into a project with no executable. Give the `run` examples a real target.
- `tests/rules.py:167–177,218–231,319–343` assumes four statuses, matching command counts, jobs for every subsequent command and a duration for each. Separate build commands from the application and allow an unknown dry-run application.

### I8. The scenario check cannot pass as planned

**Place** — `tasks.md:3`, `scripts/check_scenarios.py:68–88`.

I ran the checker's comparison in memory. It reports all five modified `cli` scenarios as duplicates, independently of the missing `run` tests.

**Change** — Make `--change` replace scenarios of modified requirements while retaining duplicate detection within each specification. Add a regression test and a task for this.

## Minor findings

| Place | Problem and example | Proposed change |
|---|---|---|
| `design.md:24`, `cmake.py:246–272` | The existing executable fixture has no `artifacts`. Unconditional indexing breaks model tests and could affect `build` and `test`. | Collect programs alongside flags in one pass. Handle missing artifacts explicitly and update the fixture. |
| `design.md:67` | An environment entry without `=` breaks ordinary pair unpacking. An empty key or empty `argv` makes `execve()` raise `ValueError`. | Parse bytes with `partition(b"=")`, retain empty values, skip malformed entries and require a nonempty executable path. |
| `design.md:40–47,79` | The empty candidate list has no first command. `run app --verb` can receive only the similar-option hint. | Specify the no-program message and project-option advice. Include the separator hint alongside spelling suggestions. Keep the existing behavior of `test`. |
| `tasks.md:19–59` | Task 3.1 implements behavior whose scenario tests follow it. The promised mutation review has no task. | Put the corresponding failing tests before each implementation step. Add mutation testing, coverage verification across `execve()` and the final scenario check. |

## What can stay simple

Keep `execve()`, the existing lock and one build invocation. `locked()` opens a non-inheritable descriptor, and `_collect()` waits for the keeper before returning. I found no reason to unlock early or add a general child-reaping loop.

`Output.short` follows the redirected descriptor correctly. `open_streams()` already prepares the buffers, including under `-u`. Reuse `flush()` and the existing command quoting.

## Verification

I read the requested code, requirements and both sets of review verdicts. I ran isolated Python 3.12.13 probes for output failures, signal handling, descriptor inheritance, environment and argument errors, disappearing directories, shell replay, the unknown-preset path and scenario checking.

I reasoned through CMake target selection, build ordering, Qt recovery, terminal interaction and the remaining scenarios. I did not repeat the supplied CMake experiments or run the full suite.

Started at **14:06:08 UTC**. No files or Git state were changed.
