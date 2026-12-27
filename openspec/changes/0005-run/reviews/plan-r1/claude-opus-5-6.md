---
reviewer: claude-code:claude-opus-5-6:high
date: '2026-12-27'
commits: 24eca90669d735eea8bc704ee9d2663558058e4b
---

# Review of the design of `devflow4qt run`

**Result:** no critical finding, 4 important and 6 minor. The main choices hold: `--target all NAME`, `dup2()` for the whole run, blocking signals before the last look, and `execve()` behind the lock.

**Tried:** nothing was run, because only reading commands were allowed. I read the design, the requirements, both `verdicts.yaml`, the code, the tests, `shlex.quote()` of Python 3.12 and the file API manual of CMake 3.28. Every example below is thought through from these.

## Important

### I1. The usual test fixture would be replaced by the program
**Place:** "Tests"; tasks 3.2 to 6.2; `tests/conftest.py:106`.

**Problem:** The fixture `tool` calls `main()` inside the pytest process.
- `os.execve()` would replace the pytest worker, so no test that starts a program can use it. The runs of `Case` in `rules.py` use `tool` too.
- After a refusal, descriptor 1 would still lead to standard error in this process. A second `tool("run", "--dry-run")` in the same test would then find its lines in `err`.
- `test_the_examples_work_when_pasted` pastes each example into a project with `LANGUAGES NONE`. Every example of `run` ends with 2 there, because the project has no program.

**Change:**
- Add a task before 2.1: "A fixture that runs the tool as a process of its own and returns a `Result`, with a choice of standard input; `Case.run` of `run` uses it."
- Add to 3.1: "The project for the examples of the help gets the programs that they name."
- For the place where standard output is put back, see I2.

### I2. `become()` and the redirection do not say what is put back
**Place:** decisions 3 and 4; `process.py:153`; `output.py:276`.

| Moment | Problem |
|---|---|
| Step 3, `SIGCHLD` "what the caller had" | `stop_by_signals()` throws the old value away, so nobody knows it any more |
| Step 4, "take the block away" | With `SIG_UNBLOCK`, a signal that the caller had blocked is open in the program. The requirement says "as the caller has set them" |
| `Stopped` in step 2 | The three signals stay blocked |
| `execve()` refused | The last line is written with `SIGPIPE` and `SIGTERM` at their default. A reader that has gone, or a SIGTERM, then ends the tool with 141 or 143 instead of 1 |
| Standard error cannot be written | `write()` makes `sys.stderr` the same as `sys.stdout`. If standard output is already back, `run > data.json 2> log` on a full disk writes the line of the tool into `data.json` |

**Text for decision 4:**
> `stop_by_signals()` keeps what the caller had for `SIGCHLD`. Step 2 keeps the mask, and step 4 sets exactly this mask again. When `become()` raises, it first puts back the handlers, the mask, the ignored `SIGPIPE` and `SIGXFSZ`, and the way of standard output to standard error.

**Text for decision 3:**
> When no program starts, `main()` gives standard output its place back, after the last line.

### I3. The hint about `--` is missing for options that resemble one of the tool
**Place:** decision 6, "an unknown option that resembles none of the tool"; `cli.py:123`.

**Problem:** "Arguments of the program" wants the hint whenever something else stands before `--`. The design gives it only when nothing is similar.

**Example:** `--help-all` is an option of every program with `QCommandLineParser`. `devflow4qt run app --help-all` would say only "did you mean --help?", because `help-all` and `help` have a ratio of 0.67, above the limit of 0.6.

**Text:**
> Another word, or any unknown option, ends with 2 and the hint that arguments of the program stand after `--`. A similar option of the tool is named besides.

Add `--help-all` to the test of "Forgotten dashes".

### I4. A dry run with a preset before CMake is installed is forgotten
**Place:** decisions 1 and 7; `build.py:378`, `_foretell_preset()`.

**Problem:** This way leaves `make()` early and makes its own command that builds. It calls neither the new `targets()` nor `after_building()`, only `variables()` and `foretell()`. The design names neither this way nor `Steps.foretell()` and `Steps.task`.

**Example:** a new clone has the preset `dev`, and CMake is not installed. `devflow4qt run --dry-run app` tells `cmake --build FOLDER` without `--target all app`, and has no notice about the program. That breaks the scenario "New clone".

**Text for decision 7:**
> `_foretell_preset()` calls `targets(None)` too. `foretell()` of `run` returns no command and gives the notice about the program. `task` is ", build it and start a program".

Add this case to task 5.2.

## Minor

### M1. The printed line can mean something else in the shell
**Place:** decision 5.

- **An assignment:** `shlex.quote()` leaves `=` alone. With the `binaryDir` `${sourceDir}/qt=6.8`, the line `qt=6.8/app notes.txt` sets a variable and starts `notes.txt`.
- **`cd docs`:** it can lead elsewhere when `CDPATH` is set, and fails for a folder like `-x`.
- **A folder that is gone:** a build step can remove the current folder, for example one in `build/dev`. `Path.cwd()` after the build then raises a traceback.

**Text:**
> The current folder is read once, before configuring. In another folder than that of the project, both paths of the line begin at the root: `(cd /home/user/demo/docs && /home/user/demo/build/dev/app notes.txt)`. The short path begins with `./` when it has a `=`.

### M2. The dry run does not name all that is open
**Place:** decisions 1, 3 and 7.

- **Target:** without a known program and without a name, the dry run prints `cmake --build build/dev`, and the real run adds `--target all app`. `check_dry_run()` fails on this difference. **Notice:** "only a real run can find out which program starts; the command that builds then has --target all and its name". It also needs an entry in `_OPEN` of `rules.py`.
- **Length:** `Output.short` looks at standard output in a dry run and at standard error in a real one. In a terminal, `run --dry-run > x` prints `--log-level=NOTICE` and `-- --quiet`, but `run > x` does not use them. **Change:** `run` asks standard error in both cases, for example by a field of `Output`.

### M3. `Model.programs` can break `build` and `test`
**Place:** decision 1; `cmake.py:224`.

**Problem:** `artifacts` is optional in the file API. `read_model()` turns a `KeyError` into "no reply of the file API", and does not catch the `IndexError` of an empty list. Both would then also end `build` and `test`. The sample `tests/data/reply/target-app-….json` is already an `EXECUTABLE` without `artifacts`.

**Text:** "A target without a file is left out. The programs are read in the same pass as the flags. The field has an empty default."

### M4. Failures that are no `OSError` of `execve()`
**Place:** decision 4, step 5; decision 3.

- **Variables:** an entry of `/proc/self/environ` without `=` breaks a simple split. One with an empty name (`=x`) should make `execve()` raise a `ValueError`; I know this from memory and did not check it. **Text:** "Entries without a name or without `=` are left out, the first as Python does it."
- **`dup()`:** it fails when no more files may be open, and would show a traceback. Turn it into a `ToolError`, as `_open_pipe()` does.
- **The refused file:** `_cannot_start()` already has the file, the reason and a hint for `E2BIG`. Use it.

### M5. The help and the details
**Place:** task 3.1.

- `_STATUSES` stands below the help of every command, and says that 2 means wrong arguments. For `run`, add: "after the program has started, the status is its own".
- No step tells with `--verbose` why this program was chosen, which "Details of a run" asks for. **Text:** "detail: program app (the only one of the project)", before the printed command.

### M6. The order of the tasks
**Place:** `tasks.md`.

**Problem:** 3.1 has the whole command, so the tests of 3.2 to 3.14 and of groups 4 and 5 cannot fail before their code is there, as the first sentence asks.

**Change:** 3.1 only starts the one program of a project. Then follow, each with its scenarios:
1. the choice and its messages
2. arguments and offered commands
3. the printed line in another folder
4. the dry run
5. the help

The mutation test of `become()` is in the design but has no task. All 28 scenarios of `run` have one.

## What would be simpler

- **`become(args, line, output)`** instead of a `Command`: the program has no changed variables and no folder of its own. `Command.text()` then stays as it is, and the dry run prints the same `line`.
- **`isGeneratorProvided`:** I know no case where such a target is an `EXECUTABLE`. Leave the rule out unless you have one; otherwise no test can show it.
- **Keep the block of the signals.** Without it, a signal that arrives while its handler is being replaced can get lost in Python.

## Checked, without a finding

- **Order in `make()`:** `targets()` before `_building()` is right. A refusal comes before Ninja is asked for its version, and `build` and `test` keep their command with an empty default.
- **Lock:** the descriptor closes with `execve()`, and the keeper has ended by then.
- **Buffer:** `write()` empties it each time, and `dup2()` works below it, also with `PYTHONUNBUFFERED`.
- **Threads and children:** the tool starts no thread, and `_collect()` and `ask()` wait for every child.
- **Timer:** `_watched()` switches it off, so no `SIGALRM` reaches the program.
- **Empty `argv`:** it cannot happen, because the path is always the first word.
- **Closed standard streams:** the program gets `/dev/null` instead. This differs from a start by hand, but I would accept it.
- **CMake that runs again during the build:** the path of the program could be an old one then. `run` has configured just before, so I would accept this too.

**Not done:** no probe with real processes, and no check with CMake 3.21.4 or 4.4.5.
