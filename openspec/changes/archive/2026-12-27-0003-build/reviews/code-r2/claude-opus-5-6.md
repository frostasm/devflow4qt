---
reviewer: claude-code:claude-opus-5-6:high
date: '2026-12-27'
commits: 254f0e3919e5dae70a0d927dc31ca4fcfc083a61..26b00fd97e4505f1fb2a28286b1790d39a561ca7
---

# Review of `devflow4qt build`, 254f0e3..26b00fd

I found nothing critical, 2 important findings and 11 minor ones. The core holds up on reading: ownership of folders, the lock, putting the cache back, and refusing a wrong Qt. The weak spots are the commands that messages offer, and facts that one module knows and the next does not.

**I read only and ran nothing.** This session allowed neither `uv` nor `pytest` nor the tool. "Confirmed" means that the code path, or an existing test, shows the behavior. What rests on my knowledge of other programs is marked.

## Important

### 1. The offered commands delete the build folder and then fail for users of `uvx` or `uv run`
- **Where:** `src/devflow4qt/suggest.py:24` and `:59`
- **Confirmed by reading.**
- **Problem:** Every offered line starts with the bare word `devflow4qt`. `README.md:48` shows `uvx --from git+… devflow4qt build` as the first way to start the tool, and `README.md:73` shows `uv run devflow4qt`. In both cases the user's own shell does not know that command.
- **Example:**
  1. `uvx --from git+https://github.com/frostasm/devflow4qt devflow4qt build` takes Qt 6.4.2 of the system.
  2. The notice offers `rm -r build/dev && devflow4qt build --qt-path ~/Qt/6.8.3/gcc_64`.
  3. Pasted, `rm` succeeds, then the shell says `devflow4qt: command not found`.
- **Consequence:** The build and the variables set in it are gone, and nothing was built. This breaks the scenario "Qt of the system" ("these commands, pasted, build the project"). The code is wrong, not the requirement.
- **Why the tests miss it:** `run_as_user` puts the scripts of the environment into `PATH` (`tests/support.py:177-179`), and so does `paste_suggested` in `tests/test_build_folders.py`.
- **Change:** Look for `devflow4qt` in `PATH` without the folder of `sys.executable`. When it is not there, offer `<sys.executable> -m devflow4qt …`. Add a test that pastes a line without the environment in `PATH`.

### 2. "The project did not accept Qt X" is said when a variable of the caller was the reason
- **Where:** `src/devflow4qt/qt_choice.py:383-406`, with the help from `:326` (`_OR_NONE`)
- **Confirmed by the code and by the project's own table.** Rows 12 and 67 of `tests/data/qt.tsv` have a project that names no minimum version, `-DCMAKE_PREFIX_PATH` for 6.8.3, and `Qt6_ROOT` of the caller for 6.10.1. Both expect status 1 and the word `accept`.
- **Problem:** CMake looks at `Qt6_ROOT` before `CMAKE_PREFIX_PATH`. The project would take 6.8.3, but was never offered it.
- **Example:** `Qt6_ROOT=~/Qt/6.10.1/gcc_64 devflow4qt build -DCMAKE_PREFIX_PATH=~/Qt/6.8.3/gcc_64` ends with "the project did not accept Qt 6.8.3 …: CMake has taken Qt 6.10.1 …; name one that it accepts, or none".
- **Consequence:** The cause is wrong and the advice leads away from the solution. It also hits a team preset with `CMAKE_PREFIX_PATH` on a computer that exports `Qt6_ROOT`.
- **Change:** When the name is not direct and no search has ruled out its version, say "CMake has taken B instead of A". Then offer `--qt-path A`, which wins over `Qt6_ROOT`, and mention the variables of the caller. The refusal itself is right.

## Minor

### 3. An offered command takes back what the developer set last with plain CMake
- **Where:** `src/devflow4qt/qt_ways.py:167` and `:129`; cause in `src/devflow4qt/found.py:125-128`
- **Confirmed by reading.**
- **Problem:** `Found.qt_path` ignores the record once plain CMake has configured. `Found.defines_with()` does not.
- **Example**, in a project for which CMake finds no Qt:
  1. `devflow4qt build -DB=1` fails.
  2. `cmake -DB=2 build/dev` fails too.
  3. `devflow4qt build` uses `B=2`, ends with 3, and offers `devflow4qt build --qt-path … -DB=1`.
  4. Pasted, `B` is 1 again.
- **Change:** For the offers, use the `-D` of the record only when `is_retry` is true.

### 4. A project that was moved after a run without a cache is called "another project"
- **Where:** `src/devflow4qt/folder.py:89-99`, message in `src/devflow4qt/found.py:173-178`
- **Confirmed by reading;** `tests/test_folder.py:567-572` fixes this answer.
- **Problem:** `MOVED` needs `CMAKE_CACHEFILE_DIR` from the cache. Without a cache only the record with the old path is left.
- **Example:** Build, delete `CMakeCache.txt` (a usual step after a move), rename the project, build. The last line says "is the build folder of another project, /old/demo; move that folder away".
- **Consequence:** The scenario "Project that was moved" asks for "moved or copied" and the command that removes the folder. The table in section 2 of `design.md` lacks this case.
- **Change:** When only the record speaks and its project is no longer there, say that the project was probably moved. Offer the command under the usual rule for removable folders.

### 5. The offered command fails when the user stands in the build folder
- **Where:** `src/devflow4qt/suggest.py:57-59`
- **Confirmed by reading.**
- **Example:** In `build/dev`, `devflow4qt build --qt-path NEW` finds the project above and offers `rm -r /…/build/dev && devflow4qt build …`. The first half removes the current folder. The second ends with "the current folder is gone" (`src/devflow4qt/cli.py:256-262`).
- **Change:** When the current folder is in the build folder, begin the line with `cd PROJECT &&`, and make a relative `--project` or `--qt-path` absolute.

### 6. `rm -r` asks questions in a terminal when the build holds git checkouts
- **Where:** `src/devflow4qt/suggest.py:59`
- **Not tried; from my knowledge of git and `rm`.**
- **Problem:** `FetchContent` with git leaves read-only pack files below `_deps/*-src/.git`. `rm -r` asks about each one when its input is a terminal. An answer other than yes leaves the folder half removed.
- **Why the tests miss it:** They paste through a pipe, where `rm` does not ask.
- **Change:** Offer `rm -rf`. The checks before the line is shown stay as they are.

### 7. The removal command can take files that are no build
- **Where:** `src/devflow4qt/folder.py:143-160` and `:243-252`
- **Confirmed by reading.**
- **Problem:** `is_disposable()` looks only for other builds.
- **Example:** A repository keeps `build/package.sh`, a preset names `${sourceDir}/build`, and plain CMake has configured there. `--qt-path` for another Qt offers `rm -r build && …` and warns only about lost variables. An installation in `build/install` would go too.
- **Consequence:** The code meets the requirement "Commands that remove a folder", but the requirement is weaker than the first rule of `docs/goal.md`.
- **Change:** Show no command for `build/` itself when it has a reserved folder or files that git tracks, or at least say that everything in the folder is removed.

### 8. A Ninja that a preset names is overridden once
- **Where:** `src/devflow4qt/presets.py:28-39` (`ASKED`) and `src/devflow4qt/cmake_commands.py:176-184`, `:200-204`
- **Confirmed by reading.**
- **Problem:** `CMAKE_MAKE_PROGRAM` is not among the variables that a preset is asked for, but `_build_program()` looks it up as if it were.
- **Example:** A preset changes from `/opt/ninja-1.11/ninja`, which was removed, to `/opt/ninja-1.12/ninja`. The cache still names the old one, so the tool adds `-DCMAKE_MAKE_PROGRAM=<its own>`, which beats the preset. The next run uses the Ninja of the preset.
- **Consequence:** This contradicts "Environment of the caller" in the `cli` specification. The code is wrong.
- **Change:** Add the variable to `ASKED`, with a test for this change of a preset.

### 9. `asan` can lose its sanitizers after a failure
- **Where:** `src/devflow4qt/found.py:61-62` and `:89-92`
- **Confirmed by reading.**
- **Example:** `build/asan` is accepted and its cache is deleted. The next run fails before `project()`, and CMake leaves a cache without compiler flags. After the correction the folder counts as `ACCEPTED`, so the flags are not given again.
- **Consequence:** The build ends with 0 and without sanitizers. The notice does say so.
- **Change:** After a failed run of an accepted folder that had no cache, remove the new cache and keep its `-D`, or note in the record that the settings are still due.

### 10. With a CMake older than 3.24, one failure blocks the folder
- **Where:** `src/devflow4qt/cmake_commands.py:172-175`
- **Confirmed by reading, except the exact message of CMake.** `design.md` names it as a risk.
- **Example:** `uv.lock` fixes CMake 3.22 and the first run fails for a typo. Every later run passes `--fresh`, which this CMake does not know.
- **Consequence:** The last line says "correct what is reported above and run the command again", which never helps.
- **Change:** The version is often known in `Program.version`. For an older one, end with a message that names the reason and the command that removes the folder.

### 11. Options of a failed or interrupted run come back without a word
- **Where:** `src/devflow4qt/found.py:209-212`, `src/devflow4qt/cmake_commands.py:172-175`
- **Confirmed by reading;** returning is decided in D25, the silence is not.
- **Example:** `devflow4qt build --qt-path WRONG -DX=1`, then Ctrl-C because it was a slip, then `devflow4qt build`. It builds with WRONG and `X=1`, and the folder now keeps that Qt.
- **Consequence:** The printed command and the last line show it, but nothing says where it comes from. Only `--verbose` does, and only for the Qt.
- **Change:** One notice: "uses --qt-path … and -DX=1 of the run before, which did not finish".

### 12. `--qt-path ~/Qt/6.8.3` offers kits for other systems
- **Where:** `src/devflow4qt/qt.py:171-176`, used in `src/devflow4qt/qt_choice.py:433`
- **Confirmed by reading.**
- **Example:** With `android_arm64_v8a` and `gcc_64` below 6.8.3, the last line offers both, Android first.
- **Consequence:** This is against the idea of D22. The scenario "Folder without a Qt" has only `gcc_64`, so no test sees it.
- **Change:** When the kit of this computer is among them, name only that one.

### 13. Structure: `suggest()` and the messages depend on the exact options of `build`
- **Where:** `src/devflow4qt/suggest.py:23-35`, `src/devflow4qt/found.py:131`, `src/devflow4qt/qt_ways.py`
- **Confirmed by reading.**
- **Problem:** `suggest()` reads `preset`, `qt_path` and `defines` from the `argparse.Namespace`. A command such as `test` or `format` without `--qt-path` would end in an `AttributeError`. A new option of `build` that is forgotten here is silently missing from every offered command.
- **Related:** `look_into()` needs the whole namespace only to word a refusal, and `test` and `run` will need `look_into()`.
- **Change:** Give `found.py` and `qt_ways.py` a small object that makes the command line, built once by each command. Add a test that compares the options of the parser with those that `suggest()` can write.
- **Same kind:** The names of CMake variables stand separately in `presets.ASKED`, `missing.COMPILERS`, `sanitizers._COMPILERS` and `cmake_commands`. Finding 8 comes from that. `ASKED` should be put together from the constants of the modules that read the values.

## Tests

- **Would pass with a wrong implementation:** see findings 1, 6, 8 and 12. The table also cannot tell the two causes of finding 2 apart, because it checks only the word `accept`.
- **Depends on the computer:** `tests/test_build_stop.py:70` and `:228` wait for processes named `cc1`. Where `cc` is Clang there is none, so the test waits a minute and fails. Set `CC=gcc`, or skip without GCC.

## Checked without remarks

- **Lock and stop:** the keeper holds the lock, the program does not get it, and a stop leaves the record or the old cache in place.
- **Full disk:** the record and the cache are replaced as a whole or not at all.
- **Secrets:** values that a preset takes from the caller are only named, or left out with a notice.
- **Dry run:** it goes through the same decisions as a real run, and the tests compare both line by line.
- **Refusals:** reserved folders, links, folders of other projects, and folders around the project.
- **Status 3:** it needs proof from the log of the same run.

## Limits

- No test, no build and no real Qt was run, so I cannot say whether the test suite passes.
- I read all 24 modules, both specifications, the design of `build`, its decisions and the notes of the trials.
- Of the design of `0001-add-cli` I saw only search results.
- I read most of the `test_build_*` files. I read `test_build.py`, `test_folder.py`, `test_qt.py` and `test_cli.py` only in part. I did not open `test_build_output.py`, `test_build_project.py` or the remaining unit tests.
- I did not look at behavior on network file systems, macOS or arm64.
