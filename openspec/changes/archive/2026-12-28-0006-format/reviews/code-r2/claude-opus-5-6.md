---
reviewer: claude-code:claude-opus-5-6:high
date: '2026-12-27'
commits: a0a29cec9004f34888fa9df8982bed17a32ca3a9
---

# Second review of `devflow4qt format`: the corrections

I found no critical problem, 3 important ones and 11 minor ones. Most corrections are right, and `replacing.py` looks sound. The important findings are about inherited settings, settings that change during a run, and an overwritten `.gitignore`.

**Basis:** I tried nothing, because only git and read commands were allowed: no test, no clang-format, no gersemi. All of this comes from reading the two commits, the callers, the tests, the documents and the first review. I say where a point rests on what I remember of clang-format or Python.

## Important

### I1. Inherited settings without a section for the language are a failure again
**Place:** `src/devflow4qt/clang_format.py:36`, `:125`, `:146`, `:160-161`

**Problem:** `_is_unsuitable()` knows only a message that ends with `: Unsuitable`. clang-format says that when the file named in `--style=file:` lacks the language. When that file has `BasedOnStyle: InheritParentConfig`, clang-format searches upwards. If only the parent lacks the language, I remember the older message: `Configuration file(s) do(es) not support Objective-C: /p/.clang-format`. It ends with a path. The old pattern `_NO_SECTION` matched it, and the correction removed that pattern.

**Example:**
- `/p/.clang-format` has `Language: Cpp`.
- `/p/mac/.clang-format` has `BasedOnStyle: InheritParentConfig` and `ColumnLimit: 120`.
- `mac/view.h` has `@interface`.

Before the correction the header was left out with 0. Now it is refused, and every run ends with 1, which D21 wanted to avoid. For a group of `.c` files whose parent has only `Language: ObjC`, `_configuration()` ends the whole run with 2.

The same holds for versions before 14, which never get `--style=file:`. I expect the older message from them too. `test_the_oldest_version` does not try a missing language.

**Change:** Accept both messages in `_is_unsuitable()`. Add tests with an inherited parent that has only `Language: Cpp`, and with a version before 14.

### I2. The second look at the settings misses new files
**Place:** `clang_format.py:89-94`; no second look in `gersemi.py`

**Problem:** The tool asks again only about the settings file that it found at the start, and `--style=file:` now ties clang-format to this file. Three changes are not noticed:
- a nearer `.clang-format` that appears;
- a `.clang-format-ignore` that appears or changes;
- another `.gersemirc`, because its settings are read only once.

**Example:** The branch `other` adds `third_party/.clang-format` with `DisableFormat: true`; the root settings and the sources are the same in both branches. During the run somebody runs `git switch other`. The second look at the root settings gives the same answer. The files in `third_party/` are replaced, although their settings now switch the formatter off, and the status is 0. The scenario "Settings that change meanwhile" wants 1 and no change.

`verdicts.yaml` counts gpt I9 as taken over completely. That finding asked for ignore files and "newly introduced nearer settings" by name.

**Change:** After all formatters and just before the first replacement, look for the settings of each file again. Compare the paths and contents, also of the ignore files and `.gersemirc`. Any difference ends the run with 1.

### I3. An installation overwrites a `.gitignore` of the user
**Place:** `src/devflow4qt/programs.py:336`

**Problem:** `write_text("*\n")` runs at every installation, also when the file is there. The folder of data is `$XDG_DATA_HOME/devflow4qt`, which can be a folder that the user already has. This affects `build`, `test` and `run` too, and breaks the first rule of `docs/goal.md`.

**Example:** A checkout is in `/work/devflow4qt`, as with this repository, and `XDG_DATA_HOME=/work`. The first `devflow4qt build` replaces the `.gitignore` of the checkout by `*`. Edits that were not committed are lost, and git no longer shows new files.

An existing `.gitignore` that cannot be written also stops an installation that would have worked.

**Change:** Create it only when it is missing (`open("x")`, and pass over `FileExistsError`). Writing it into `programs/`, which belongs only to the tool, is safer still.

## Minor

### M1. A dry run calls a passing problem a failure of the real run
**Place:** `src/devflow4qt/cli.py:403-405`

**Example:** Somebody saves `.clang-format` during `format --dry-run`. The last line is "a real run would fail: … has changed meanwhile; run the command again", with 0. A real run would not fail; the preview is only void. A timeout (`NoAnswerError`) has the same problem in all commands.

**Change:** Give such errors a class of their own, and say "this dry run could not find out …".

### M2. Settings that are removed meanwhile get the wrong status and advice
**Place:** `clang_format.py:90`, `:127-129`

**Example:** `git switch main`, where `main` has no `.clang-format`. This was the example of the first review. The second look calls `wrong_settings()`: status 2, "does not accept …; correct what is reported above, or choose another version". The version is not to blame. `test_settings_that_are_removed_meanwhile` fixes this status.

**Change:** In the second look, treat any failure as "has changed meanwhile", with 1.

### M3. The help and one document are not true for older versions of clang-format
**Place:** `src/devflow4qt/formatting.py:50-51`, `docs/project-interface.md:36-38`

- The help says that `.clang-format-ignore` leaves out single files. Design 9 says that this works only from 18 on, and a comment in `tests/test_help.py:281` says so too. A project with version 14 would have the named files formatted.
- The document says "only the nearest one counts". D04 and the design say that versions before 14 go on upwards.

**Change:** Add "from clang-format 18 on" and "from 14 on".

### M4. A `.git` that cannot be looked at counts as no repository
**Place:** `src/devflow4qt/sources.py:200`, `:211-216`, `:251`

**Problem:** The comment says that reading a file will fail then. That is not so when only `.git` is a link to a closed place.

**Example:** `vendor/lib/.git` is such a link, and `format vendor/lib/a.cpp` runs. The file can be read, so it is formatted although it belongs to another repository. The behaviour is old, but the correction of gpt C2 left it. For the project itself with `--project`, line 251 has no protection. As I remember Python 3.12, `Path.exists()` raises `PermissionError`, so the run ends in a traceback.

**Change:** Ask with `follow_symlinks=False`, and take a `PermissionError` for "there is a repository".

### M5. `"$PWD"` fails when the link is inside the repository
**Place:** `sources.py:310`

**Example:** The project is `/repo/apps/editor`, and `/repo/link` leads to it. In `/repo/link`, `devflow4qt format "$PWD"` says that the project is "outside of the project", formats nothing and ends with 0. The new code runs only when the path is outside of the root of the repository.

**Change:** Compare with the project instead: resolve the link when the path is not below `self._project` and leads to one of `_holders`.

### M6. A dry run without uv says untrue things about a version
**Place:** `programs.py:143-147`

- `--verbose` prints `ninja at …/ninja-1.13.0/… (the version of uv.lock)`, but this is the version of the tool. `build`, `test` and `run` print it too.
- When the version of the tool is not installed, the run prints a command that installs `clang-format==23.1.8`, although the project has fixed 18.1.8. No real run starts this command. It was so before, but the code now knows better.

**Change:** Describe such a program as "version not known", and print no installation for it.

### M7. An error of the disk is taken for a reader that is gone
**Place:** `src/devflow4qt/output.py:351-355`

**Example:** `format >changed.txt` on a failing disk gives `EIO`. Now the remaining paths are dropped without a word, and the status is 0. Before, the run ended with 1.

**Change:** With `needs_reader=False`, go on only after `EPIPE`, or after `EIO` from a terminal.

### M8. The printed installation no longer does what the tool does
**Place:** `programs.py:85-100`

**Problem:** The docstring says that the line does all that the tool does. It does not write the `.gitignore`.

**Example:** `XDG_DATA_HOME` is in the project, and a user pastes the printed lines. The next `format` finds the programs, writes no `.gitignore`, and takes the `.cmake` files of the installed programs for sources. A cache that was filled earlier has the same effect.

**Change:** Leave out the folder of data in `sources.py`, or make sure of the `.gitignore` also when nothing has to be installed.

### M9. One new test can fail on a fast computer
**Place:** `tests/test_gersemi.py`, `test_no_answer_about_the_settings`

**Problem:** The limit is 0, but `_answer_of()` (`process.py:584`) always waits 0.1 s first. If the reader and gersemi both end within that time, nothing is raised. The design gives 0.1 to 0.2 s for a start of gersemi, so there is little room.

**Change:** Use a stand-in that sleeps, as in the test for clang-format.

### M10. A test hangs instead of failing without its correction
**Place:** `tests/test_replacing.py`, the case "a pipe" in `MEANWHILE`

**Problem:** Without `O_NONBLOCK`, `_has()` opens the pipe and waits for ever. pytest has no time limit here; only `scripts/check.py` stops after 600 s, without naming the test. `test_a_pipe_with_the_name_of_a_source` has a rescue for this.

**Change:** Use the same rescue in both.

### M11. The first of the two commits fails its own test
**Place:** commit `d860bc7`, `tests/test_formatting.py:660-672`

**Problem:** The test expects 0 and two formatted files when nobody reads the paths. `needs_reader` and the scenario "Reader that has seen enough" come only with `a0a29ce`. In between, `git bisect` hits a failing test.

**Change:** Move this test into the second commit, if the history may still change.

## Answers to the questions

1. **Corrections and callers.**
   - Not complete: I1, I2, M2, M4, M5. New errors: I1, I3, M1, M7.
   - The callers in `build`, `test` and `run` accept an empty version: `check_retry()`, `check_cmake()` and `_can_be_quiet()` all handle it.
   - `LostOutputError` still ends a dry run with 1, and `tests/test_cli.py:669-670` covers it.
   - I found nothing wrong in the absolute path of git, `missing/..`, the empty lists in `.gersemirc`, the variables of Python, or the check for a full temporary folder.
2. **Files of the user.**
   - In `replacing.py` I found no way to lose, mix or expose content beyond the known gap (D06).
   - I3 loses a file of the user. I2 and M4 change files that nobody meant.
3. **Messages and documents.**
   - Not true: M1, M2, M3, M6, M8.
   - The dry-run requirement in `specs/cli/spec.md` says "otherwise with 0". It does not name the exception for output that cannot be written.
   - I could not check the new entry in `docs/known-issues.md`. I found nothing untrue in `README.md` and `CHANGELOG.md`.
4. **Tests.**
   - By reading, the other new tests would fail without their correction. Exceptions and risks are M9 and M10.
   - I found none that is likely to fail on a busy computer. `test_killed_at_any_moment` needs one hit in 100 tries, which is very likely with files of 1 MB.
   - The new status of a dry run is tested only with `format`, not with `build`, `test` or `run`.
5. **Rejected findings.**
   - **gpt I4 (warnings of git): the reason is wrong.** "Have lost nothing" is not enough, because the first rule of the goal also says "or changed unasked". The language of the user is no obstacle either: the tool can start git with `LC_ALL=C` and then tell the two warnings apart. I propose to stop when git cannot read an ignore file, or to write down that this rare case is accepted.
   - **gpt I9** is listed as taken over, but only a part was (I2).
   - The other reasons hold.
   - `verdicts.yaml` says 34 findings; the two reports have 14 and 21 numbered ones.

## Not done

- No test or trial was run. Please try I1 first, with 14 and 23, because it rests most on memory.
- I did not compare `format.tsv` with its model, and did not check that all 492 pairs pass.
- I changed nothing. `git status` now shows untracked names such as `.bashrc` and `.mcp.json`; these are placeholders of the sandbox of this session.
