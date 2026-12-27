---
reviewer: claude-code:claude-opus-5-6:high
date: '2026-12-27'
commits: 1b63c441a2ff41ae6dc5415e9359d9de0d1f44c2
---

# Review of the design and the tasks of `devflow4qt format`

Started 17:18:45 UTC, last clock reading before writing 17:23:02 UTC. All six questions are covered.

**Basis**
- **Tried here:** `git ls-tree -z` with a commit that does not exist ends with 128 and `fatal: Not a valid object name`. `git ls-files` is silent, with status 0, about a path that does not exist.
- **Read in the code:** everything I say about `cli.py`, `process.py`, `programs.py`, `output.py` and `tests/rules.py`.
- **Only thought through:** everything about clang-format, gersemi, extended attributes and full disks. I could start neither formatter. Where I rely on memory of their behavior, I say so.

**Result:** the approach (mirror, compare, replace) is sound. Two findings are critical, and both have small fixes:
- **C1:** a retry on a damaged copy can cut off a source file.
- **C2:** `format --` would format the whole project with today's `cli.py`.

## Critical

### C1. A retry works on copies that the failed run may have damaged
**Place:** design 4, "the group is divided into halves … both can be asked again for files that are formatted already".

**Problem:** the retry starts from what the failed run left behind. gersemi writes into the file itself (D06), so a failed write leaves a short copy. The next, smaller run can accept that copy with status 0. Only an *empty* copy is guarded against.

**Example:**
1. `/tmp` is in memory and fills up while gersemi writes a large `CMakeLists.txt`.
2. The copy ends after a whole block, between two commands. The group fails and is halved.
3. The short copy is valid CMake, so the retry ends with 0.
4. The tool replaces the project's file with it, and the end of the file is lost.

There is a milder effect too. clang-format is not always idempotent, so a file that goes through up to ten runs can differ from one run in the project.

**Change:** "Before every run the copies of its files are written anew from the bytes that were read. A result counts only from a run that ended with 0 and started from such copies. When a copy cannot be written, the run ends with 1 before any file is replaced, and the message names the temporary folder and `TMPDIR`."

### C2. `format --` with an empty list formats the whole project
**Place:** the module table does not name `cli.py`. Scenario "Empty list", D15.

**Problem:** `_divided()` (`cli.py:276`) removes `--` and returns only the names behind it. `_run()` (`cli.py:259`) then sets `names = [*words, *behind]`. That list is empty both for `format` and for `format --`, so the command cannot tell them apart.

**Example:** `git diff --name-only | xargs devflow4qt format --` with no changes formats everything. D15 calls this critical.

**Change:** add `cli.py` to the module table: "`cli.py` tells the command whether `--` was given." Three more things in this file need a change:
- `add_common()` gives every command `-j`, which D13 excludes for `format`.
- Its help for `--dry-run` says that commands go to standard output.
- `Output` is created there and must learn that this command has a result.

## Important

### Question 1: the mirror

**I1. Settings that lead elsewhere give another result in the mirror.** Design 4, "finds … as it would in the project, also what it inherits".
- **Absolute patterns in `.clang-format-ignore`.** As I remember the code, a pattern that begins with `/` is compared with the absolute path. `/home/user/app/src/table.cpp` does not match `/tmp/x/home/user/app/src/table.cpp`, so a file is formatted that the project excludes.
- **`BasedOnStyle: InheritParentConfig=<folder>`.** As I remember, clang-format has this since about version 22. A relative folder beside the path, such as `../styles`, is not in the mirror.
- **Inheritance above the mirror.** Without a `/.clang-format`, the search goes on to `/tmp/.clang-format`, which any user can create. The design keeps out only the ignore file.

**Change:**
1. Run `--list-ignored` on the files at their own place in the project, before the mirror is made. Never copy the ignored ones.
2. Ask `--dump-config` in the project and again in the mirror, and compare. If the answers differ, end with 2 and name the settings file. This also catches cases that nobody has thought of.
3. If `/` has no `.clang-format`, put one with `BasedOnStyle: LLVM` at the top of the mirror.
4. For versions without `--list-ignored`, refuse absolute patterns with a clear message.

**I2. One slow file ends the whole run.** `ask()` stops after 60 seconds (`QUESTION_LIMIT`) and raises `ToolError`.
- **Example:** a tracked generated table of 50 MB, or an old and slower gersemi from `uv.lock` with many files. Nothing is formatted, and the advice is "try it again".
- **Change:** give the formatting runs a much higher `limit`. When a group runs into it, treat that as a failure and divide the group. A single file that is too slow counts as "cannot be formatted".

**I3. The printed command needs files that the tool has removed.** Design 3 and 4, scenario "The message again", `cli` "Printed commands".
- **Problem:** the JSON for `--config` and the file with the Qt definitions are in the temporary folder. The design does not say that the repeated command does without them. The question about wrong settings has the same problem, and its message would name the JSON instead of `.gersemirc`.
- **Change:** "The command for a refused CMake file is `gersemi --no-cache --check FILE` with an absolute path and without `--config` and `--definitions`; gersemi then finds `.gersemirc` itself. For wrong settings the tool shows the message with the path of `.gersemirc` in place of the JSON, and prints no command." When the repeated run no longer refuses the file, show the first message with the path replaced.

### Question 2: `replacing.py`

**I4. A dry run does not see files that cannot be replaced.** Design 1, "a dry run does the same without 6".
- **Problem:** the checks for write protection, a second name and the owner are all in step 6. "Look first" demands that the dry run names such files.
- **Example:** `src/a.cpp` has the mode 444. The dry run lists it on standard output as a file that would change. The real run ends with 1.
- **Change:** split off a function `why_not(path)` that both runs use. It checks:
  - write permission on the file, and write and search permission on its folder;
  - the number of names;
  - an owner or group that the user cannot give to a new file.

**I5. The comparison comes too early.** Design 6, steps 1 to 4.
- **Problem:** D06 accepts a gap "in the very moment of the replacement". Here the gap covers writing the new file and all its attributes.
- **Change:** use this order:
  1. Check whether the file may be replaced.
  2. Write the new file completely.
  3. Open the old file again and compare.
  4. `os.replace()`.

**I6. Attributes: one case widens access, another refuses every file.** Design 6, step 3.
- **Folder with a default access list.** The new file inherits it. Copying the old attributes does not remove it, and the final `chmod` can activate it. Somebody can then read a file that was closed to them.
- **File system without extended attributes.** `os.listxattr()` fails with `ENOTSUP`. By the text of the design every file is then refused.
- **Attributes that only the system may set**, such as `security.ima`, would also refuse every file.

**Change:** "`ENOTSUP` while listing means that there are none. Attributes that only the new file has are removed. An attribute, an owner or a group that is already equal is not set. The mode comes last."

### Question 3: the settings of gersemi

**I7. Nobody checks the type of `definitions` and `extensions` any more.**
- **Problem:** both keys are removed before gersemi sees the settings.
- **Example:** `definitions: /opt/x.cmake` as plain text instead of a list. Code that walks over it gets single characters, and the first one is `/`, so gersemi would search the whole disk.
- **Change:** `gersemi_settings.py` accepts a list of texts, or nothing. Anything else ends with 2 and names `.gersemirc`. The same holds for:
  - a definition path that is not there;
  - a top level that is no mapping;
  - a YAML value that JSON does not have, such as a date.

  An empty `extensions` does not leave the CMake files out.

**I8. `quiet` can silence the answers that the tool reads.**
- **Problem:** unknown keys, double definitions and unknown commands are all warnings. As I remember, gersemi has `quiet`. I do not know whether 0.30.0 accepts it in `.gersemirc`.
- **Example:** with `quiet: true`, a misspelled `disable_formating` might go unnoticed, and "Misspelled exclusion" fails.
- **Change:** try it. If it is accepted, remove `quiet` from the JSON.

**I9. The design does not say where the unknown commands come from.** The requirement "Commands of Qt in CMake files" wants a notice with at most ten names.
- **Change:** add which text of gersemi is read, that names are collected once across repeated runs, and what happens when an older version words it differently.

**No finding:** `~` and globs. As far as I remember gersemi expands neither, so the tool should not either. Paths should count from the folder in which the name `.gersemirc` stands, also when it is a link.

### Question 4: git and paths

**I10. A new repository without a commit gives the wrong status.** Design 2, `git ls-tree -z HEAD`.
- **Problem:** git ends with 128 there, and "when git fails … the run ends with 1".
- **Example:** `git init`, then `devflow4qt format src/bb.cpp` with a misspelled name. The requirement says 2.
- **Change:** "When `git ls-files` has succeeded and there is no `HEAD`, the last commit has no files."

**I11. A missing git gives 1 instead of 3.**
- **Problem:** `ask()` raises `ToolError` with status 1 when a program cannot start.
- **Change:** look for git with `shutil.which()` first. When a folder is needed, end with 3. For a named path that does not exist, end with 2, because nothing can show that it was removed.

### Question 5: data and tasks

**I12. The Qt data has no script.** Design 5, task 3.4.
- **Problem:** adr-0004 is a decision of the owner. It says that these files are "written by a script of this repository and proved in containers". The design has a list and a test that only runs where Qt is installed.
- **Change:** a task for `scripts/` that reads `cmake_parse_arguments()` from an installed Qt and writes `qt_commands.json`. Let the code add the `qt6_` names.

**I13. No scenario of groups 2 and 3 can pass in its own task.**
- **Problem:** each scenario starts the command, but `formatting.py` and the entry in `cli.py` come only in 4.1.
- **Change:** move a small 4.1 to the front. See the order below.

## Minor

- **M1. Language of the settings (design 3).** `x.cpp` decides for the whole group. Settings can have one section for C++ with `DisableFormat: true` and one for C without it, and then the C files are left out wrongly. Group by settings file and by `.c` or not, and ask with a name of that kind. The second question after a failure then goes.
- **M2. Two runs at the same time.** The second run finds a file that the first one has already formatted and reports "changed meanwhile" with 1. If the file already has the new content, there is nothing to do and nothing to report.
- **M3. Oldest version (Risks).** Early versions of gersemi were pure Python, as I remember, so "the oldest version that has a wheel for Python 3.12" can be the very first one, without `--config`. Name a minimum version for each formatter, and end with 2 below it.
- **M4. Dependencies of an older gersemi (design 8).** Older versions also need `lark` and others. Their versions in `uv.lock` would not count, only those of gersemi and PyYAML. Include what the locked gersemi needs.
- **M5. No `fsync()` (design 6).** "As with an editor that does the same" is weak, because Vim calls it by default. It is one line, and only for changed files. I have not measured its cost.
- **M6. Many refused files (design 4).** Halving needs about two runs for each file when all are refused. Stop dividing when a formatter also fails for an empty input, because then the files are not the reason.
- **M7. Wording (design 2).** "The nearest folder above the project with `.git`" must include the project folder itself. Otherwise a submodule as the project takes the settings of the outer repository.
- **M8. Names that are not UTF-8.** gersemi has a compiled part, and nothing says that it was tried with such names. S1 below avoids the question.

## Scenarios that would fail as designed

| Scenario or requirement | Because of |
|---|---|
| Empty list | C2 |
| The message again (CMake) | I3, unless `--config` is left out |
| Misspelled path, in a repository without a commit | I10 |
| Computer without git | I11 |
| Look first (requirement; no scenario covers it) | I4 |
| Misspelled exclusion, with `quiet: true` | I8, not tried |

Every scenario of `specs/format/spec.md` is named in a task. Add a test for a dry run with a write-protected file.

## Tasks: order and parallel work

**Too large:** 3.2 (YAML script, questions, definitions, extensions) and 3.4 (data, script, generated file, double definitions, notice). Split each in two.

**Underestimated:** the rules in `tests/rules.py`. `check_rules()` demands a build folder, a cache and at least one started command, and none of these fits `format`. Tasks 1.3 and 5.2 both change this file, so give both to one person.

| Step | Work | Files |
|---|---|---|
| First, one person | small 4.1, 1.2, 1.3; the data types between the modules | `cli.py`, `formatting.py`, `process.py`, `output.py`, `tests/rules.py` |
| Parallel A | 2.1 to 2.4 | `sources.py` |
| Parallel B | 1.1, then 3.1 to 3.3 | `programs.py`, `formatters.py`, `data/gersemi_settings.py` |
| Parallel C | 1.4, 1.5, then the script and data of 3.4 | `replacing.py`, `scripts/`, `data/qt_commands.json` |
| Then, one person | rest of 3.4, 4.2 to 4.5, 5.x | `formatters.py`, `formatting.py`, documents |

Each stream needs a test file of its own. Only the first and the last step may change `formatting.py` and `cli.py`.

## What is simpler and just as safe

- **S1. A flat folder for gersemi.** It gets its settings with `--config`, so it should not need the real paths. Copies named `0001.cmake`, `0002.cmake` avoid long paths, unusual names and long command lines. Try first whether the name `CMakeLists.txt` matters. clang-format needs the real names, for its ignore file and for the order of includes.
- **S2. Compare only the content before replacing.** Take mode, owner and number of names from the second opening. Comparing device and inode adds nothing. It also reports a failure when an editor has saved the same content as a new file.
- **S3. Drop `--deduplicate`.** The tool needs a set of paths anyway, and older versions of git do not have the option.

## Looked at without a finding

- **Links:** settings files that are links, and links in the path of the project. The content is copied to the place of the link, and the paths are resolved before.
- **Names that differ only in case:** no problem on the usual file systems of Linux.
- **`sudo`:** root can restore the owner. Root may also write a file with the mode 444, so the test for write protection must not run as root.
- **Signals:** noting them and looking between two files is right. After `kill -9` the mirror stays in the temporary folder, and at most one `.devflow4qt-…` file stays in the project, which no later run takes for a source.
- **Git:** linked worktrees, hooks, and repositories inside the project.
