---
reviewer: claude-code:claude-opus-5-6:high
date: '2026-12-27'
commits: c56a5dcb3d81cbe56d7e676386dc4b49129b32db
---

I've read everything and tried the git parts; here is the report.

# Review of the requirements of `devflow4qt format`

Started 16:54:34 UTC, reading finished 16:58:16 UTC. Nothing in the repository was changed.

**Verdict:** the core is right: the tool writes the files itself, settings switch a step on, and git names the files. Do not approve the text yet. One daily command line formats the whole project unasked, `--dry-run` breaks `cli`, status 0 is defined in two ways, and the advice for unknown CMake commands switches off the definitions for Qt.

"Tried" means a read-only git command here. "Read" means seen in a file of the repository. "Thought" means not tried: I could not start the formatters, and what I say about them comes from your list or from memory.

## Findings

### 1. Critical: an empty list of files formats the whole project
- **Place:** "Files of the project", D08, D09, help.
- **Problem:** GNU `xargs` starts its command once even without input. The tool cannot see the difference from a run without arguments. This breaks rule 1 of the goal.
- **Example:** nothing has changed, and `git diff --name-only | xargs devflow4qt format` runs. Every file of the project is formatted. `devflow4qt format "$FILES"` with an empty variable is similar: `Path("")` is the current folder. `project.py:28` already refuses an empty `--project`. (Thought)
- **Text:** "An empty `PATH` SHALL end with 2. Without a `PATH` the tool SHALL say on standard error, before it changes a file, that it formats the whole project. The help SHALL show the line for changed files: `git diff -z --name-only --relative --diff-filter=d | xargs -0 -r devflow4qt format --`."

### 2. Important: the output of `git diff --name-only` does not fit the rules for paths
- **Place:** "Named files and folders", D09.
- **Problem:** D09 leaves files out because `git diff --name-only` "names all files", but four kinds of its output fail:
  - Removed files are named (tried), so one removed file stops the run with 2.
  - Paths count from the root of the repository, not from the current folder.
  - Names outside of ASCII are quoted.
  - A changed submodule is named as a folder. `git ls-files` started inside it would list the files of the submodule.
- **Text:** "A named path that does not exist, but that git has in its index or in `HEAD`, SHALL be left out with a notice. Any other missing path SHALL end with 2. A named submodule SHALL be left out with a notice."
- **Scenario:** `src/old.cpp` was removed with `git rm`, and `devflow4qt format src/old.cpp src/a.cpp` runs. `src/a.cpp` is formatted, a notice names `src/old.cpp`, and the status is 0.

### 3. Important: a project in a folder of a larger repository
- **Place:** "Named files and folders".
- **Problem:** hooks start in the root of the repository. The project is searched only upwards, so the run ends with 2. With `--project app`, every commit that also touches `server/x.cpp` ends with 2 and formats nothing.
- **Example:** `devflow4qt format --project app app/a.cpp server/x.cpp`. (Thought, from `cli` and `project.py`)
- **Text:** "A named file outside of the project but in the same git work tree SHALL be left out with a notice. A path outside of the work tree, or outside of the project when there is no git, SHALL end with 2."

### 4. Important: standard output of `--dry-run` has two meanings
- **Place:** "Result", scenario "Look first on a new computer", proposal "Modified Capabilities: None".
- **Problem:** `cli` prints the commands of a real run to standard output, while here it holds paths. With a missing formatter it holds an installation command, or both when only one is missing. `tests/rules.py:223` also requires that a dry run prints only commands there (read).
- **Example:** on a new computer, `devflow4qt format --dry-run | wc -l` counts the installation command as a file.
- **Text:** "With `--dry-run` standard output SHALL have only paths. The command that would install a formatter SHALL stand on standard error. The files of a formatter that is installed SHALL be named also when the other one is missing." Add to `cli`, "Dry run": "unless the command says what standard output holds", and name `cli` under "Modified Capabilities".
- **Also missing:** the dry run of a file that cannot be formatted. I propose: message on standard error, status 0, as `cli` says.

### 5. Important: what 0 means, and runs that format nothing
- **Place:** "Format", "What is left out", D05.
- **Problem:** "Format" gives 0 when every file that was asked for is formatted. "What is left out" gives 0 also when it is not. adr-0002 says "everything that was asked for is done". There is no status for a run without any file.
- **Example:** an archive unpacked below a home folder that is a git repository ignoring everything. git names no file, and the run ends with 0.
- **Text:** "It SHALL end with 0 when every file that was not left out is formatted. When it has formatted no file because all were left out, the last line SHALL say so. When git names no C, C++ or CMake file in a run without a `PATH`, it SHALL end with 2 and say that git may ignore the folder." The last case is never right, because a project has a `CMakeLists.txt`.

### 6. Important: following the notice switches off the definitions for Qt
- **Place:** "Commands of Qt in CMake files", D11, D12.
- **Problem:** the notice advises `definitions` in `.gersemirc`. As soon as a project has them, those of the tool no longer count.
- **Example:** a user adds `definitions: [cmake/MyPlugin.cmake]`. In the next run every `qt_add_qml_module()` stays as it is, and the notice lists the commands of Qt. (Follows from your facts)
- **Text:** "Definitions of the project SHALL be added to those of the tool, and SHALL win for a command that both define."
- **Try first:** what gersemi does with two definitions of one command, and how the tool reads `definitions` without a YAML parser. If it cannot be done, the notice has to say that the definitions for Qt no longer count.
- **Also:** "the CMake commands of Qt" has no end, since each Qt adds some. Write "that the tool knows".

### 7. Important: build folders that git does not ignore
- **Place:** "Files of the project", D03.
- **Problem:** `docs/project-interface.md` says only that `.gitignore` *should* name `/build/`. Without it, git "would add" generated files and sources that CMake downloaded as an archive.
- **Example:** a fresh project without `.gitignore`, after `devflow4qt build`. `format` rewrites files in `build/dev`. (Thought)
- **Text:** "Files that git does not track SHALL NOT count when they are below a folder with a `CMakeCache.txt`."

### 8. Important: which settings count
- **Place:** "Settings of the project", "What is left out".
- **Problems:**
  - clang-format also reads `_clang-format` (from memory). `docs/project-interface.md` promises "any file that the program itself reads".
  - With only `src/.clang-format`, `tests/x.cpp` has no settings although the project has some. The notice covers only "a kind for which the project has no settings".
  - A broken settings file in a folder that the run does not touch would stop the run.
  - An unknown key often means a newer clang-format than that of the tool. The last line names the file but not what helps.
- **Text:** "…those without settings for their formatter in their folder or above it…"; "When a formatter cannot read a settings file *that a file of this run needs*…"; "The last line SHALL name the file, the version of the formatter, and that the group `dev` with `uv.lock` can name another one."
- **Scenario "Settings outside of the project":** add the exit status, which is 2.

### 9. Important: git is missing or refuses
- **Place:** "Files of the project".
- **Problem:** only "without a git repository" has a status. In a container git often refuses a folder of another owner ("dubious ownership"), and "no repository" would then be false. Without git, a named *folder* fails too, although the message says that "files can be named".
- **Text:** "When git is not installed and the run needs it, the tool SHALL end with 3. When git gives no list, it SHALL show the message of git and end with 1. Without a repository a named folder SHALL end with 2, and the last line SHALL say that single files can be named."

### 10. Important: the result has to be safe before it is written
- **Place:** "Whole files", "What is left out".
- **Problem:** D06 makes the tool responsible for the bytes. For an ignored file clang-format prints nothing with status 0, and a file with only blank lines may give the same. Line ends, a byte order mark and the encoding can also be lost on the way through a pipe, above all with gersemi, which is a Python program.
- **Text:** "An empty result SHALL never replace a file that is not empty. Line ends, a byte order mark and letters outside of ASCII SHALL stay, whatever the language settings of the caller are, unless the settings of the project say otherwise."
- **Scenario:** a `CMakeLists.txt` with CRLF and a comment in UTF-8 is formatted with `LC_ALL=C`. (Thought; try both formatters)

### 11. Important: promises of "Whole files" that go too far or have gaps
- **Changed meanwhile:** between the last look and the replacement there is always a moment. Write "that has changed *when the tool looks right before it writes*".
- **Write-protected:** the text makes every such file a failure, even one that is formatted already. Write "a file that *would change* and that nobody, or not the user, may write".
- **Owner:** a renamed new file belongs to who runs the tool, for example root in a container. Add: "When the new file cannot have the owner of the old one, the file SHALL stay as it is and count as one that cannot be formatted."
- **Rest after a kill:** a temporary file can stay beside the source. Add: "At most a temporary file may be left, whose name no later run takes for a source." (All thought)

### 12. Important: gersemi is not one package
- **Place:** proposal "Impact", adr-0006.
- **Problem:** gersemi needs other Python packages (from memory). `programs.py` installs `name==version` and lets uv choose the rest. From `uv.lock` it keeps only the line of the program itself (`programs.py:356-359`, read). Two computers can then get different parsers.
- **Text for the proposal:** "The data of the tool fix gersemi together with the packages that it needs; from `uv.lock` all of them count."

### 13. Important: warnings of the formatters
- **Place:** missing.
- **Problem:** gersemi only warns about an unknown key. With `line_lenght: 100` the whole project is formatted with the default, and no requirement shows the warning.
- **Text:** "A warning of a formatter about the settings SHALL be shown once."

### Minor findings

| # | Place | Problem | Proposal |
|---|---|---|---|
| 14 | "Result", D08 | A name with a line break takes two lines, and `xargs git add` splits at spaces | Say that such a name is quoted. In D08 write `xargs -d '\n' -r git add --` |
| 15 | "Result" | "At the end" competes with the last line of `cli` for errors. A stopped run may not name what it changed | "The numbers stand before the last line of a failure. Each path is written as soon as its file is replaced." |
| 16 | "Files that cannot be formatted" | "Name every such file" has no limit | In the last line at most ten, then the number |
| 17 | "Files of the project" | "Whose name says" cannot be tested: `.inl`, `.ipp`, `.cppm`, `config.h.in`? | List the endings here and in the help. Leave `.in` out: templates are not valid code |
| 18 | "Second run" | A formatter does not always give the same result for its own output | Limit the scenario to the files of "Both kinds" |
| 19 | "Unusual names" | Covers only a run without a `PATH`. git reads `[12]` in a path as a pattern (tried); `:(literal)` stops this (tried) | Add a named folder `[1]`, and "after `--` a path MAY begin with a dash" |
| 20 | Missing | Hook in a linked worktree. `folder.py:29` removes the variables of git already | Scenario: `GIT_DIR` is set by a hook, and the files are those of this worktree |
| 21 | "What is left out" | QML is named only in the help, although a `.qmlformat.ini` shows that the project wants it | One notice when this file is there |
| 22 | `docs/project-interface.md:31` | Says that a step without settings is left out; D05 ends with 2 when all are missing | Add this case |
| 23 | "No settings at all" | `cli` wants the change that helps, not only two names | Show the smallest useful content of each file |

## The daily cases

| Case | Surprise |
|---|---|
| Whole project, first time | Vendored code that git tracks is formatted, and the result mixes with uncommitted work. The help should say: commit first, look with `--dry-run` |
| Hook of pre-commit or prek | Works, because both notice changed files themselves. Fails in a larger repository (3) |
| `git diff --name-only \| xargs …` | 1 and 2 |
| `third_party/` | Needs `DisableFormat: true` *and* `disable_formatting: true`. Nobody learns this from the tool, so put it into the help |
| Only a `.clang-format` | Good |
| No settings | Status 2 is right; the next step is missing (23) |
| Folder of a larger repository | 3 |
| Worktree | Good, with a scenario (20) |
| Archive without git | Clear for files, not for folders (9) |
| Editor with the file open | Nothing on the disk is lost; the editor has to load the new file |

## Decisions

| ID | What I would do |
|---|---|
| D01 | Agree |
| D02 | Agree: two versions of Qt would undo each other's work, and a lost value in a `pragma` breaks rule 1. Add the notice of 21 |
| D03 | Agree, with the exception for build folders (7) |
| D04 | Agree: the same result as in the CI matters more than a file in a home folder. Add `_clang-format` |
| D05 | Agree with both statuses. Add the run without files (5) |
| D06 | Agree: no other way keeps links, permissions and a complete file. It needs the rules of 10 |
| D07 | Agree for normal runs. For rule 4 of the goal, `--verbose` should show for each formatter one command that prints the result of one file, with the definitions for Qt |
| D08 | Agree with paths on standard output. Correct the example (14) |
| D09 | Change: removed files and files of the same repository are left out, not an error (2, 3). A misspelled path stays 2 |
| D10 | Agree. Until `check` is there, the help can name `git diff --exit-code` after `format` for the CI |
| D11 | Agree with bringing definitions, not with "all or nothing" (6). adr-0004 wants names of Qt commands as JSON data, so generate the file for gersemi from it |
| D12 | Agree with 0. Name at most ten commands. If gersemi has a setting against this warning, respect it |
| D13 | Agree |
| D14 | Agree to wait with the warning. But name the version in the line with the numbers, such as "clang-format 23.1.8: 10 files, 2 changed", because different versions are the reason for this change |

## What can go

- **Scenario "Only C++":** merge it into "Kind without settings", which has the same project. Add there "and gersemi is not installed".
- **Scenario "Look first on a new computer":** mostly repeats `cli`. Keep only what 4 adds.
- **"SHALL install only the formatters that the run needs":** keep it. `cli` does not say it.
- I found no whole requirement that nobody needs.

## Not done

- No formatter was started. Try 6, 10, 12, 13 and 18 before the design.
- `xargs`, a hook with `GIT_DIR`, and "dubious ownership" were not tried, because the allowed commands do not cover them.
