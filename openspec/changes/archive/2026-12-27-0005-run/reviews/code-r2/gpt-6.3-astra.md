---
reviewer: codex:gpt-6.3-astra:high
date: '2026-12-27'
commits: e9431b0d92df472cf5ec6b76e6cb8450c59f299c
---

# Second code review of `devflow4qt run`

**Recommendation — fix the important findings before merging.**

Reviewed `93d5935..e9431b0`. I found 3 important and 5 minor issues, none critical.

## Important

### I1. The caller's alarm can still be lost or delayed indefinitely

`src/devflow4qt/output.py:286–300`

`_watched()` disables the caller's timer throughout each write. Its own alarm does nothing until a stop is requested.

I reproduced the following with real, unblocked timers.

| Experiment | Result |
|---|---|
| 50 ms deadline, write to a full pipe | Still blocked after 1.25 seconds |
| 3 ms deadline, repeated short pipe writes, default signal action | 11 of 100 processes survived |
| Same experiment without `_watched()` | All 100 ended by `SIGALRM` |
| First alarm at 25 ms, interval 50 ms, write lasting 140 ms | Handler called at 140 and 190 ms |

Repeated cancellation can lose an imminent alarm. An overdue periodic timer also changes its schedule.

**Proposed change.** Leave the caller's timer running and use an independent mechanism to interrupt blocked writes. Test real deadlines across consecutive writes and during a blocked write.

### I2. A caller's timeout becomes an output failure

`src/devflow4qt/output.py:299–300,325–349`

With a handler that raises `TimeoutError`, a 1 ms alarm and a write lasting 15 ms, I reproduced this error five times.

> cannot write to standard output: None; make room, or lead it to another place

The restored alarm fires inside the `try` that catches `OSError`. `TimeoutError` is its subclass. The stream is discarded despite a successful write.

**Proposed change.** Keep exceptions from the caller's handler outside the handling of stream failures. Add a test with a raising handler.

### I3. An early option value can still let diagnostics reach stdout

`src/devflow4qt/cli.py:161–171,316–319`

The first word matching a command determines the fallback policy, even when it is an option value.

I reproduced `devflow4qt --project build run 2>/dev/full` returning 1 and writing 108 bytes to stdout. Conversely, `--project run build` suppresses the fallback that `build` previously had.

**Proposed change.** Identify the command while accounting for option values. Use the same result for early diagnostics and fallback selection.

## Minor

### M1. A leading separator changes the meaning of a second separator

`src/devflow4qt/cli.py:370–375`

`devflow4qt -- run -- notes.txt` accepts `notes.txt` as the program name. `devflow4qt -- test -- -host` rejects the test name. I reproduced both. The first problem already existed.

**Proposed change.** Reject a separator before the command or consume it before splitting the command's arguments.

### M2. The shared-file notice misses symbolic links

`src/devflow4qt/running.py:175–177`

If `build/dev/bin` links to a shared directory, `build/dev/bin/app` passes the lexical containment check. Even with Unix Makefiles, there is no notice. I verified the check using an existing directory link.

**Proposed change.** Compare resolved paths. Extend the test at `tests/test_run.py:214` to run `dev`, `release`, then `dev` again with distinguishable programs.

### M3. The requirements disagree with the handling of unusable names

`src/devflow4qt/running.py:278–290`, `openspec/changes/0005-run/specs/run/spec.md:25,40–41`, `design.md:52`

With installed `--clean-first` and ordinary `app`, the message lists `--clean-first` first and offers `run app`. With only `--clean-first`, `run missing` loses the required hint about `--`. The new tests explicitly expect these results.

**Proposed change.** Specify the first usable name as the suggested one, retain the hint for wrong names, and document the dry-run exception.

### M4. A fenced example in a list can hide real scenarios

`scripts/check_scenarios.py:19,45–54`

I tried the following Markdown.

````text
- ```text
  example
  ```

#### Scenario: Real
````

The opening fence is missed. The closing fence opens a block, and `Real` disappears from the check.

**Proposed change.** Recognize list-prefixed fences and add this regression case.

### M5. The deadline test depends on the inherited signal mask

`tests/test_output.py:172–178,199–209`

With `SIGALRM` blocked before pytest starts, `test_a_deadline_that_passes_during_a_line_still_comes` failed after 60 seconds. The alarm remained pending.

**Proposed change.** Have the fixture unblock `SIGALRM` for the test and restore the previous mask afterwards.

## Verification

- **130 tests passed** using the existing Python 3.12 environment, checkout source and disabled caches.
- Against `93d5935`, all eight new argument-error cases and five new `-h…` rejection cases failed as intended. The alarm inheritance and descriptor checks also detected the old faults.
- The new positive controls for exact help, `--preset=-host` and ordinary `run` with unwritable stderr already pass before the corrections. That is appropriate.
- I tried repeated words, equals signs, dash-prefixed values, separators, missing commands and errors on `/dev/full`. I found no further regression in ordinary `build` or `test` parsing.
- I exercised deeply nested JSON through all three changed readers with simulated inputs. Each now produces `ToolError`. The scenario checker passed for `0005-run`.

The conditional dry-run summary and the revised preset notice agree with their intended behavior. The design at line 58 still describes a stdout fallback that the corrected code disables.

## Not run

The read-only sandbox prevented `uv sync --locked`, the full requested pytest invocation and actual CMake builds. I reviewed those integration tests and the generator/version condition by inspection.

No files or Git state were changed. Started at 16:36:44 UTC and finished within the requested limit.
