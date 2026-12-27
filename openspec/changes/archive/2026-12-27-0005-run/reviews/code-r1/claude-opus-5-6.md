---
reviewer: claude-code:claude-opus-5-6:high
date: '2026-12-27'
commits: b0525ab7ef095913781a1168fcc1b1c48315ac3c
---

I've finished reading the code, tests and specs, and I'm writing the report now.

# Review of the code of `devflow4qt run`

**Result:** no critical finding, 2 important and 4 minor.

**How I checked:**
- **Nothing was run.** `uv`, `pytest` and the tool are not in the list of allowed commands, so I did not do the setup or the tests.
- Every example is derived from the code. For argument parsing I also read `argparse.py` of the system's Python 3.12.
- What I say about Ninja is from memory.

## Important

### I1. The offered command can start the program with other arguments, or name the wrong program
**Place:** `src/devflow4qt/cli.py:359`, `_name_and_rest()` (questions 1 and 4)

**Problem:** the words are put back in order with `sorted(..., key=argv.index)`. `index()` always returns the first place of a text. A word that occurs twice, or that is also the value of an option, therefore moves.

| Input | Offered in the last line | Right |
|---|---|---|
| `run app --width 2 --height 2` | `devflow4qt run app -- --width 2 2 --height` | `… app -- --width 2 --height 2` |
| `run app a b a` | `devflow4qt run app -- a a b` | `… app -- a b a` |
| `run -j 2 app 2` | `devflow4qt run --jobs 2 2 -- app` | `… --jobs 2 app -- 2` |
| `run --preset release app release` | `devflow4qt run --preset release release -- app` | `… --preset release app -- release` |

- In the first two rows the pasted line works, and the program gets wrong arguments without a word.
- In the last two rows the message calls `app` unrecognized, and the pasted line ends with 2.
- This breaks "Every other command that `run` shows SHALL keep the name and the arguments of the program".

**Change:** sort by the real place of each word, not by its text. One way is to give argparse words of a small `str` subclass that carries its place, because argparse passes positional and unknown words on unchanged. I have not tried this. Add the four rows to `test_what_is_neither_an_option_nor_the_name`.

### I2. A program outside of the build folder can be that of another build
**Place:** `src/devflow4qt/running.py:168` and `:174` (question 1)

**Problem:** many projects set `CMAKE_RUNTIME_OUTPUT_DIRECTORY` to `${CMAKE_SOURCE_DIR}/bin`. All builds then write the same file. As far as I know, Ninja only looks at whether the file is older than its inputs, and at its own log in the build folder. A newer file from another build counts as up to date.

**Example:**
1. `devflow4qt run --preset asan` links `bin/app` with the sanitizers.
2. A source changes, and `devflow4qt run` links `bin/app` without them.
3. `devflow4qt build --preset asan` links it again, and then `devflow4qt build --preset release` does.
4. `devflow4qt run --preset asan` finds nothing to do, prints `built build/asan (Debug) …`, and starts the Release program `bin/app`.

The user believes that the sanitizers found nothing. Plain CMake has the same trap, but here the tool names a build that the program is not from. `docs/goal.md` puts "an honest answer" second.

**Change:** when `program.path` is not below `chosen.folder`, print a notice before the start. For example: "the file of the program 'app' is outside of build/asan, so another build can have written it; give each build its own RUNTIME_OUTPUT_DIRECTORY". `test_the_line_in_the_folder_of_the_project` already has such programs and could check it.

## Minor

### M1. The line offered for forgotten dashes drops `--dry-run`
**Place:** `src/devflow4qt/cli.py:298`, `src/devflow4qt/suggest.py:30` (questions 4 and 5)

- **Example:** `devflow4qt run --dry-run app notes.txt` offers `devflow4qt run app -- notes.txt`. Pasted, it builds and starts the program, although the user asked for neither.
- **Which is wrong:** the code. `cli` says that an offered command "SHALL keep the options of the run that still fit". The reason in the docstring, "whoever pastes a line wants the build", does not hold for a correction of the same command.
- **Change:** keep `--dry-run` in the line of `refuse()`, and leave it out elsewhere as now. Add a test row.

### M2. A notice tells the user to give the program variables that it does not get
**Place:** `src/devflow4qt/build_choice.py:98` (question 4)

- **Problem:** for a preset with an uncertain variable, the notice says that "the printed commands that follow the one for configuring leave out KIND … set them yourself when you paste one". With `run`, the last of these commands is that of the program, which must not get `KIND`.
- **Example:** the preset of the scenario "Uncertain variable of a preset", with `devflow4qt run`. Whoever follows the notice starts the program differently from the real run.
- **Change:** say "the printed commands of CMake and CTest that follow …". Two tests have this text: `tests/test_build_presets.py:192` and `tests/test_test_variables.py:203`.

### M3. A time limit set by the caller is lost
**Place:** `src/devflow4qt/output.py:266-275`, `_watched()` (question 2)

- **Problem:** each write sets `ITIMER_REAL` and then clears it. A timer that the caller has set survives `execve()`, but not the first line of the tool.
- **Example:** `perl -e 'alarm 60; exec @ARGV' devflow4qt run`. Started alone, the program ends after 60 seconds. Through the tool it has no limit.
- **Change:** `signal.setitimer()` returns the old timer, so `_watched()` can set it again, less the time that has passed. If that is not worth the code, name it as a known limit.

### M4. Two tests can fail by chance on a busy computer
**Place:** `tests/test_become.py:579` and `:591` (question 6)

- **Problem:** both tests run the script once for each line of the code, and count the messages "stopped by". After a signal, `PATIENCE` gives a write one second of real time, and then drops the text. If the system pauses one of these runs for that long during its last line, the count is one too low. This is rare, but there are many runs.
- **Change:** set `output.PATIENCE` to a high value in these scripts.

## The questions

1. **Wrong or old program:** I2, and the offered lines of I1. I found no fault in the choice by name, several programs, `EXCLUDE_FROM_ALL`, `-D`, a build that fails, or one that is stopped.
2. **Becoming the program:** only M3.
   - **Signals and mask:** they are blocked before the last look, and the exact mask comes back.
   - **Open files:** those of the tool close by themselves, and those of the caller stay open.
   - **Failures:** each way out puts everything back before something is printed.
   - **Terminal in the background:** I saw nothing special, but only by reading.
3. **Standard output:** nothing found. It is kept before the first notice and given back only around `execve()`. A failed write to standard error cannot reach it, and neither can a traceback. Usage errors go to standard error.
4. **What a user reads:** I1, M1 and M2. The help is right and has what the requirement asks for.
5. **Differences:** I1 and M1, where the code is wrong. The requirement "No such program" also always asks for a command in the last line. The code leaves it out when an argument holds a newline. There the code is right, and the requirement could name this exception.
6. **Tests:** M4. The table for forgotten dashes has no repeated word, so it passes with the fault of I1. No test has two builds that write the same file (I2). `test_become.py` needs `cc`, `/proc`, `/dev/full` and `env --default-signal` of GNU, which is fine for a tool tested only on Linux.
7. **Code:** nothing where a change would make it clearly better.

## Not done

- No test and no start of the tool, so the examples of I1, M1 and M2 are not confirmed by output.
- I2 needs one try with the Ninja of the tool before you change anything.
- I read the changes of `scripts/check_scenarios.py` without a finding, but only skimmed its tests.

Started 15:55 UTC, last check of the time 15:59 UTC. No file and no git state was changed.
