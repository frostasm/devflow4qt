---
reviewer: claude-code:claude-opus-5-6:high
date: '2026-12-27'
commits: d87d1d1b65354165ffdcde6adc70dd233b49bb68
---

# Review of `devflow4qt format`, `bb65dc9..HEAD`

I found no critical finding, 4 important ones and 10 minor ones. Replacing a file (`replacing.py`) looks sound. The important findings are about which settings clang-format really uses, and one crash on a wrong path.

**Basis:** I ran nothing. Only git and read commands were allowed, so there was no `uv sync`, no pytest and no start of the tool. Everything below comes from reading the code, the tests, the design and the earlier reviews. Where a finding rests on what I remember of clang-format or gersemi, I say so.

## Important

### I1. clang-format can use other settings than those that were checked
**Place:** `src/devflow4qt/clang_format.py:55-81` and `:102-114`

**Problem:** `check()` asks for the settings once. Later each `clang-format -- FILE` searches for them again. The last look in `replacing.py` compares only the source, not its settings. gersemi is protected against this by its JSON copy; clang-format is not.

**Example:**
1. The branch `feature` has a `.clang-format`, `main` has none. `devflow4qt format` runs on `feature` and takes a few seconds.
2. Meanwhile the user runs `git switch main`. Git does not touch sources that are the same in both branches, so their inode and times stay.
3. For the remaining files clang-format finds no settings and falls back to LLVM, or to a `.clang-format` in the home folder.
4. These files are replaced in the wrong style, and the status is 0.

**Change:**
- Keep the answer of `--dump-config` for each group. At the end of `format()`, ask again and compare.
- If it differs, end with 1 and "the settings have changed meanwhile; run the command again". Nothing is replaced at that point, and inherited settings are covered too.
- Do not use `--fallback-style=none` for this. As I remember, it changes the base of `InheritParentConfig` when there is no parent.

### I2. Settings above the repository count when the nearest ones lack the language
**Place:** `clang_format.py:93-100` and `:106-117`

**Problem:** This breaks D04 and the requirement "Settings of the project". As I remember `getStyle()`, a settings file without a section for the language is only noted, and the search goes on upwards. It does not stop at the root of the work tree. The error "do(es) not support" comes only when no file above fits either.

**Example:**
- The repository has `.clang-format` with `Language: Cpp`, and `mac/view.h` has `@interface`.
- The developer has a `~/.clang-format` without a `Language` line.
- On their computer the header is formatted in their own style. In the CI it is left out (D21).

`test_a_header_with_objective_c` has no settings above the project, so it passes.

**Change:**
- Hand over the file that was found: `--style=file:SETTINGS`, for versions that know it (from 14, as I remember). Try the message it gives for a missing section, because `_NO_SECTION` may not match it. Try `InheritParentConfig` too.
- Add a test with a second `.clang-format` above the root.

### I3. A language that the settings do not cover ends the whole run with 2
**Place:** `clang_format.py:97-99`

**Problem:** The requirement "What is left out" says that files which the settings "do not cover" get a notice and do not change the status. The code does this only while formatting (`:115`). In `check()` the same message leads to `wrong_settings()`.

**Example:** `.clang-format` has only `Language: C`; the project has 50 `.c` files and one `test.cpp`. `devflow4qt format` ends with 2, "does not accept … .clang-format", and formats nothing, not even the C and CMake files.

**Change:** The code is wrong here, not the requirement. Match `_NO_SECTION` in `check()` too, and return a `LeftOut` with the same reason. Add this case as a test.

### I4. A missing folder with `/..` ends in a traceback
**Place:** `src/devflow4qt/sources.py:319-324`, with `:198-200`

**Problem:** For `missing/..`, `_find()` returns the project and no mode. `_take_removed()` then asks for `self._folders[path.parent]`. When the project is the root, this lies above the root. `__missing__` climbs to `/`, whose parent is `/`, and never ends.

**Example:** In the root of a repository, `devflow4qt format missing/..` or `devflow4qt format CMakeLists.txt/..` gives a `RecursionError` and a traceback. Status 2 and "does not exist" are expected. The same happens in a project without git. No file is changed.

`test_a_path_that_is_not_there` has `missing/../src/a.cpp`, but no name that ends in `/..`.

**Change:** Ask `path.exists(follow_symlinks=False)` before `_folders`. Let `_Folders` also stop above the root. Add both names to the test.

## Minor

### M1. What the tool itself has made can count as a source
**Place:** `src/devflow4qt/gersemi.py:34` and `:131`

- **Temporary folder:** design 5 says that nothing in it is taken for a source, "not even when `TMPDIR` is in the project". The copies `0001` fulfil this, but `qt.cmake` does not.
  - *Example:* `TMPDIR=$PWD/tmp`, which git does not ignore. After SIGKILL a later run formats `tmp/devflow4qt-…/group0/qt.cmake`. A second run at the same time can end with 1, because the file has gone meanwhile.
- **Folder of data:** with `XDG_DATA_HOME=$PWD/.cache`, as a CI may need it for its cache, the `.cmake` modules of the installed CMake count too.

**Change:** Give the file a name without `.cmake`, if gersemi accepts it (to be tried). Write a `.gitignore` with `*` into the folder of data.

### M2. "cannot be read" stands above a timeout of gersemi
**Place:** `src/devflow4qt/formatting.py:180-183`, `gersemi.py:225-227`

**Problem:** Every refusal without a command is shown as a file that cannot be read.

**Example:** `a.cmake cannot be read: gersemi gave no answer within 60 seconds`. The file was read. No test joins the two parts. When the question about the settings takes too long, the message names the Python program and not gersemi (`process.py:593`).

**Change:** Put "cannot be read: " into the message in `read_all()`, and print only path and message in `formatting.py`. Catch `NoAnswerError` in `Gersemi.check()` and name gersemi.

### M3. A full temporary disk is blamed on a file of the project
**Place:** `gersemi.py:197-206` and `:223-231`

**Problem:** When gersemi cannot write its result, the file of the project is refused. The printed `gersemi --check FILE` writes nothing, so it cannot show this message again. `test_no_room_for_a_result` fixes this behaviour.

**Change:** After a failed run of a single file, compare the copy with `original.content`. If it differs, writing has failed: end with the message about the temporary folder.

### M4. A save in the middle can look like an ignored file
**Place:** `clang_format.py:111-113`

**Example:** An editor empties a file and writes it again. If clang-format reads it in between, it gives nothing. The notice names `.clang-format-ignore`, and the status is 0. "Edited at the same time" asks for a refusal and 1. Nothing is lost.

**Change:** Before a `LeftOut` for an empty result, look whether the file has changed since it was read. If so, refuse it.

### M5. The folder of the project, named through a link, is "outside of the project"
**Place:** `sources.py:290-301`

**Example:** `/home/user/app` is a link to `/data/app`. In it, `devflow4qt format "$PWD"` ends with 2: "is outside of the project /data/app: it is /home/user/app". With a slash at the end it works, and only this form is tested.

**Change:** When the path is outside of the root, but `real_path(name)` is the project or a folder above it, take the project.

### M6. Any line on standard error blames `.gersemirc`
**Place:** `gersemi.py:169-174`

**Example:** With `PYTHONPROFILEIMPORTTIME=1` or `PYTHONVERBOSE=1`, Python itself writes to standard error. The run then ends with 2, "gersemi … does not accept .gersemirc". `PYTHONWARNINGS` and `PYTHONDEVMODE` can do the same.

**Change:** Remove these variables in `gersemi_command()`.

### M7. The help does not name git, nor the status of its pipeline
**Place:** `formatting.py:25-63`

- `cli` asks for "the programs behind it". The help says what is not needed, but not that git is needed unless files are named.
- The line with `xargs` ends with 123 when `format` ends with 1 or 2 (GNU). A script that knows only the listed statuses misreads this.

**Change:** Add "It needs git, unless you name only files." and "xargs ends with 123 when format fails."

### M8. A message about a program that does not exist
**Place:** `src/devflow4qt/output.py:224`

`keep_output()` says "cannot keep standard output for the program". `format` starts no program of the project. **Change:** "cannot keep standard output: …".

### M9. Tests that can fail by chance or on another computer
- **`tests/test_formatters.py:149`:** the limit of 1 second also holds for `echo a`, `echo b` and `echo c`. On a busy computer one of them can take longer and gives `None`.
- **`tests/test_gersemi.py:505`:** `b.cmake` has to finish within 4 seconds, and that is two starts of Python, one after the other.
- **`tests/test_clang_format.py:34`:** the same with 3 seconds for `other.cpp`, which is less likely to fail.
- **`tests/test_format_results.py:441`:** the test needs a pipe of 4096 bytes. With memory pages of 64 KiB the pipe holds all 100 paths (about 19 kB), and `< len(names)` can fail.

**Change:** Give the short limit only to the program that sleeps, for example with a stand-in for `ask()` that chooses it by the file. In the last test, use more or longer names when the real size of the pipe is larger.

### M10. Implementations that are wrong and pass
- **`gersemi.py:204`:** without `warnings += answer.stderr` all tests still pass. No test has a broken file beside one with an unknown command.
- The cases of I1 to I4 and M2 have no test.

**Change:** Add `my_command(a)` to a good file in `test_a_broken_file_among_good_ones`, and expect the notice.

## Answers to the questions

1. **Files of the user:** I found no way to lose, shorten or mix content beyond the known gaps.
   - The status is taken before the content, and the last look compares inode, size and both times.
   - The new file is private until its rights are set. The order owner, attributes, mode is right.
   - Links, a second name, access lists, a closed folder, a full disk and parallel runs end in a refusal, or in the same content.
   - I1 and I2 are the ways in which a file is changed as nobody meant it.
   - After SIGKILL a private folder with copies can stay in `TMPDIR`. The requirement speaks only of a file.
2. **Which files:** the questions to git are sound: literal paths, `-z`, no variables of a hook, no `core.fsmonitor`. The findings are I4, M1 and M5.
3. **Formatters:** I found no way for code of the project to run, also not in a dry run. A result cannot belong to another file. It can belong to other settings (I1, I2). Wrong blame: I3, M3, M6.
4. **Output:** I found nothing but paths that can reach standard output. Untrue or unclear texts: M2, M3, M4, M7, M8.
5. **Code against design and requirements:** the code is wrong in I2 (D04), I3 ("What is left out") and M1 (design 5).
6. **Tests:** M9 and M10. I found no test in the new files that expects an order of signals which only the scheduler gives.
7. **Simpler code:** one place. `Gersemi._temporary_files()` (`gersemi.py:256`) words the same error as `temporary.no_place()` a second time. One function with the folder as an option would do.

## Not done

- No test and no trial was run. Please try I2 first, because it rests most on memory: `~/.clang-format` with `IndentWidth: 8`, a repository with `Language: Cpp`, and a header with `@interface`.
- I did not compare `qt_commands.json` with a real Qt.
- I read `scripts/qt_commands.py` and the changes in `test_programs.py` only once, and found nothing there.
