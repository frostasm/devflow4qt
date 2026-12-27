---
reviewer: claude-code:claude-sonnet-5-6:high
date: '2026-12-27'
commits: e9431b0d92df472cf5ec6b76e6cb8450c59f299c
---

# Second review of `devflow4qt run`: the corrections (`93d5935..HEAD`)

No critical finding, 1 important and 5 minor. **Nothing was run:** `uv sync --locked` was denied, and `uv` is not on the list of allowed commands. Every example output below is derived from the code.

## Findings

### 1. Important: the notice about another build's program is missing with common linkers

**Where:** `src/devflow4qt/running.py:179-182`, `openspec/changes/0005-run/design.md:50`

**Problem:** the code gives no notice with Ninja and CMake 3.31 or later. As far as I know Ninja, it sees a foreign, newer output only through the linker's dependency file. CMake does not always use that file. The documentation of 4.4 (`CMAKE_LINK_DEPENDS_USE_LINKER`) and `Modules/Linker/GNU.cmake:63-68` turn it off for GNU ld below 2.41 and for gold. A project can also turn it off.

**Example:** `app` has `RUNTIME_OUTPUT_DIRECTORY ${CMAKE_SOURCE_DIR}/bin`, with ld 2.38 (Ubuntu 22.04, from memory) or `set(CMAKE_LINK_DEPENDS_USE_LINKER OFF)`.

```text
devflow4qt run                    # links bin/app as Debug
devflow4qt run --preset release   # links bin/app as Release
devflow4qt run                    # nothing to link
```

Expected: the third run says `built build/dev (Debug)`, gives no notice and starts the Release program.

The verdict rejected part of I2 because "CMake 3.31 and later notices the file of another build". That does not hold for these linkers. This machine has binutils 2.42 (from `libbfd-2.42`), which is probably why your trial passed.

**Change:** drop the Ninja and version exception, and give the notice for every program outside the build folder. Change the design, the verdict's reason and the tests of the exception to match. To confirm first, run the three commands with `CMAKE_LINK_DEPENDS_USE_LINKER OFF`.

### 2. Minor: a misspelled `--dry-run` gets a command that starts the program

**Where:** `src/devflow4qt/cli.py:180-186`

**Example:** `devflow4qt run --dry app`
```text
unrecognized arguments: --dry app (did you mean --dry-run? arguments of the program stand after --,
as in devflow4qt run -- --dry app)
```
Pasting it builds and starts the only program, although the user wanted a dry run.

**Change:** when the similar option is `--dry-run`, offer no command, or offer `devflow4qt run --dry-run app`.

### 3. Minor, older than the corrections: an unknown option before `run` moves the name behind `--`

**Where:** `src/devflow4qt/cli.py:330-334`, `:370-375`

**Example:** `devflow4qt --zzz run app`
```text
unrecognized arguments: --zzz app (arguments of the program stand after --, as in devflow4qt run -- --zzz app)
```
`app` is called unrecognized and becomes an argument of the program. With `-- x` at the end, the user's `--` is lost too. This contradicts "the command as it was meant".

**Change:** refuse unknown options that stand before the command on their own, without an example.

### 4. Minor: the caller's alarm can still fail to arrive

**Where:** `src/devflow4qt/output.py:286-300`

- **A write that blocks:** the caller's timer is cleared for the whole write, and `_look` ends a write only after a request to stop. With `perl -e 'alarm 5; exec @ARGV' devflow4qt run` and a full standard error pipe that nobody reads, the tool hangs for ever. The alarm would have ended it.
- **A blocked SIGALRM:** the verdict on I8 accepts the loss only for a signal that came before the start. One that becomes pending at any later time, for example during a long build, is also consumed by the next write. `_watched()` unblocks it under `_look`.

**Change:** set the tool's first timer to `min(PATIENCE, delay)`. Once the caller's deadline has passed, have `_look` restore the caller's handler and raise the signal. For the blocked case, check `signal.sigpending()` before unblocking and leave the signal blocked if it is already pending. That write then has no watchdog.

### 5. Minor: the design says `run` still falls back to standard output

**Where:** `openspec/changes/0005-run/design.md:58`

The design says that when standard error cannot be written, "`write()` tries standard output, which then leads to the same place". `allow_fallback(allowed=False)` now holds for the whole of `run`, so `write()` never tries it (`output.py:347`).

**Change:** say that `run` never falls back, before or after standard output is kept. The code is right.

### 6. Minor: the requirements lag behind the code

**Where:** `openspec/changes/0005-run/specs/run/spec.md`

- **The notice (`:23-37`):** there is a scenario "File of two builds", but no SHALL says when the notice comes.
- **Dash names (`:40`):** "No such program" asks for "the command for the first one". The code offers the first name that CMake can build. When every name begins with a dash, it names one program and offers no command.
- **Placement (`:108-114`):** "Stopped before the start" now stands under "Process of the program", but its SHALL is in "Start of the program" (`:79`).

**Change:** add the SHALL for the notice, say "the first that CMake can build" with the all-dash exception, and move the scenario.

## Answers

1. **Right and complete?**
   - **Places of words:** repeated words and values equal to the name keep their places. I found no path on 3.12.13 where `argparse` hands on a word without its place.
   - **`-h`:** `-h` is the only short option without a value, so the override covers `build`, `test` and `run`. `-host`, `-h=2` and `-help` are refused, and words behind `--` are not touched.
   - **Other corrections:** I found no gap in the dash-name refusal, the deep-JSON errors, the fence handling or the last line of a dry run.
   - **Gaps:** findings 1 to 4.
2. **Broken something?** I found nothing.
3. **`_watched()`:**

| Case | Result |
|---|---|
| Fires before a write | Handled as the caller set it, unless blocked (finding 4) |
| Fires during a write that returns | Fires right after it |
| Fires during a write that blocks | Held back (finding 4) |
| Fires after a write | Not affected |
| Handler or default action | Restored before the timer is set again, which is the right order |
| Interval | Kept; missed periods merge and the phase shifts, which is harmless |

4. **Tests:**
   - **Without the corrections:** by reading, the tests aimed at each correction would fail.
   - **Guards that pass either way:** the help test, `-h build`, `--preset=-host`, `app -- -host`, the non-dry "no project" case, and the "own folder" and "ninja" rows.
   - **By chance:** one small risk at `tests/test_run_program.py:155`. If garbage collection closes a file left by an earlier test, the count drops and `==` fails; `<=` avoids that.
5. **Do the documents and code agree?** Not fully: see findings 5 and 6, and the claim about Ninja in finding 1.

## Not done

- No setup, tests or start of the tool, so no finding is confirmed by output.
- Finding 1 rests on the CMake 4.4 files in the uv cache and on my knowledge of Ninja. I did not read CMake 3.31 itself.
- For `argparse` I read only 3.12.13, not newer Python versions.

I changed no file and no git state. Started 16:36:39 UTC, last time check 16:41:45 UTC.
