---
reviewer: claude-code:claude-opus-5-6:high
date: '2026-12-27'
commits: a0110695e4ba8fc1a49750f26cc924040d5ded2b
---

# Second review of the requirements of `devflow4qt format`

Started 17:06:11 UTC; reading and tries ended 17:09:22 UTC. I changed nothing.

**Verdict:** the corrections are mostly right, and I found nothing critical. Eleven important points remain. Most are gaps or contradictions in exit statuses and notices, and two were introduced by the corrections (1 and 2). One sentence each should fix them. I see no need to redesign anything.

- **Tried:** only read-only git commands in this repository.
- **Read:** the existing code and tests.
- **Thought:** everything else. I started no formatter, because the allowed commands do not include one.

## Question 1: findings

### Important

**1. "The exit status SHALL stay 0" contradicts three other requirements**
- **Place:** "What is left out".
- **Problem:** the first version said that a file that is left out does not change the status. The new sentence fixes the status of the whole run.
- **Example:** `devflow4qt format README.md cmake/broken.cmake`. `README.md` is left out, so the status "stays 0", but "Files that cannot be formatted" demands 1. A run without a `PATH` and without settings leaves out every file and must end with 2.
- **Text:** "A file that is left out SHALL NOT change the exit status. Only a run without a `PATH` in which no file has settings ends with 2."

**2. A removed file in a run without a `PATH` has no rule any more**
- **Place:** "Files of the project".
- **Problem:** the scenario "Removed file" is gone. The new text covers only *named* files that were removed.
- **Example:** `rm src/old.cpp`, then `devflow4qt format`. git still tracks the file, so by the text it has to be formatted. The result can be 1, or a wrong number of files.
- **Text:** add "that are on the disk" after "the files", and restore the scenario: "**WHEN** a file that git tracks was removed from the disk, and `devflow4qt format` runs **THEN** the other files are formatted, and the exit status is 0".

**3. A dry run without a list of git has two statuses**
- **Place:** "Without a list of git", "Look first", `cli` "Dry run".
- **Problem:** `cli` gives a dry run 0 "even if something is missing that a real run needs". The new requirement says 3 without git and 1 when git refuses, with no exception.
- **Example:** `devflow4qt format --dry-run` in a container without git: 3 or 0?
- **Text:** "In a dry run the last two cases SHALL end with 0, and the output SHALL say that the files are not known and why a real run would fail." Status 2 outside of a repository fits both texts.

**4. The dry run calls a certain failure unknown**
- **Place:** "Look first".
- **Problem:** the text says that "only a real run can find this out" for files that the formatter refuses. The dry run has just seen the refusal. Files that cannot be replaced (mode 444, a second name) are not mentioned at all.
- **Example:** a parenthesis is missing in `cmake/a.cmake`. The dry run ends with 0 and tells an agent to start a real run, which ends with 1. The code already has the better form: "a real run would fail, because …" (`programs.py:209`, read).
- **Text:** take the refused files out of the list, and add: "It SHALL name the files that a real run could not format or replace, with the reason, and say that it would end with 1."

**5. Named folders fall through**
- **Place:** "Named files and folders", "What is left out".
- **Problem:** the notice covers only "named *files*". A named folder without a file that counts has neither a notice nor a status.
- **Examples:**
  - `format qml` with only QML files, or `format generated`, which git ignores: 0 without an explanation.
  - `format libs/foo`, a submodule: `git diff --name-only` names a changed submodule in this way.
  - `format server` with `--project app`, or a folder that is a link.
- **Text:** "…and named *paths* that are links, of another kind, removed, outside of the project or in another repository. A named folder in which no file counts SHALL be named too, with the advice that git may ignore it or that its kinds of files do not count." The status is 0.

**6. An empty answer has no result**
- **Place:** "Nothing but the format", scenario "Code of others".
- **Problem:** the text says only what the tool must not do. gersemi answers with nothing for every file whose formatting is switched off. The scenario names no status, so an implementation that counts these files as failed (1) passes its text.
- **Example:** `third_party/.gersemirc` with `disable_formatting: true`. Every run could end with 1.
- **Text:** "When a formatter ends with 0 and gives nothing for a file that is not empty, the file SHALL stay as it is and count as left out, because its formatting is switched off or nothing is left of it." Add "and the exit status is 0" to the scenario.

**7. The limit for settings depends on whether git works**
- **Place:** "Settings of the project", "Without a list of git".
- **Problem:** "root of the git work tree" is not defined when git is missing or refuses the repository.
- **Example:** the project is `apps/editor`, and `.clang-format` is in the root of the repository. `format --project apps/editor apps/editor/a.cpp` formats the file on one computer. In a container without git it may leave the file out, also with 0.
- **Text:** "The root is the nearest folder above the file that has `.git`, also when git is not installed or refuses the repository. Named files SHALL be formatted in both cases."
- The search for the project already works in this way (`project.py:120-127`, read). The same rule shows without git that a file is in another repository.

**8. "That git does not know either" is not defined**
- **Place:** "Named files and folders", D09.
- **Problem:** git can know a path from the index, the last commit or the history. A comparison with another branch names files that are only in the history.
- **Tried:** `git diff --name-only --diff-filter=D 7071287~1 HEAD` with the path names `docs/decisions/0009-a-build-folder-stays-with-its-qt.md`. Neither `git ls-files` nor `git ls-tree HEAD` has this file.
- **Example:** `git diff --name-only main | xargs devflow4qt format --` ends with 2 and formats nothing, because the branch removed one file in an earlier commit.
- **Text:** "one that does not exist and is neither in the index nor in the last commit". The help uses `--diff-filter=d`, and D09 says that a comparison with a branch needs it.

**9. A link in the folder part of a path**
- **Place:** "Named files and folders". This was C4 of the first round; only the last part of a path is covered now.
- **Examples:**
  - `external` is a link to a folder outside, and `format external/a.cpp` runs. The file is not a link, so a file of somebody else is changed.
  - `/home/user/app` is a link to `/data/app`. An agent in `/data/app` names `/home/user/app/src/a.cpp`. Compared as text, this is outside of the project: status 2.
- **Text:** "Links in the folder of a path SHALL be followed before the tool decides where the path is. Only a path that is a link itself is left out."

**10. One `.mm` file could stop every run**
- **Place:** `docs/project-interface.md`, the new table; "Wrong settings".
- **Problem (from memory, please try it):** when `.clang-format` has only a section with `Language: Cpp`, clang-format refuses Objective-C with "Configuration file(s) do(es) not support Objective-C". Many files have this line, because `--dump-config` writes it. By "Wrong settings" the whole project then ends with 2, and nothing is formatted.
- **Try:** `clang-format --assume-filename=x.mm` below such a file, and the same with `x.c`.
- **Text:** remove `.mm` from the list. macOS is not promised, and nobody has asked for it. If `.c` fails too, add: "A file whose language the settings do not name is left out with a notice."

**11. The help line for changed files misses new files**
- **Place:** "Help of the command", scenario "Changed files".
- **Problem:** `git diff` names no file that is not yet added, and without `HEAD` none that is staged. Agents often create files.
- **Example:** an agent writes `src/new.cpp` and pastes the line. The status is 0 and the file is not formatted.
- **Text:** the scenario gets "a changed, a *staged*, a *new*, a removed and an untouched C++ file", and runs in a project below the root of its repository. A line that should do it (its parts are known; the whole was not tried):

  `{ git diff -z --name-only --relative --diff-filter=d HEAD; git ls-files -z --others --exclude-standard; } | xargs -0 devflow4qt format --`

- `--relative` matters, because paths count from the current folder. Tried: `git diff --name-only --relative=docs HEAD~1` gives `todo.md`, not `docs/todo.md`.
- The help should also say that `xargs` ends with 123 when the tool ends with 1, 2 or 3.

### Minor

| # | Place | Problem and example | Text |
|---|---|---|---|
| 12 | "Files of the project" | After `cmake .` the project folder itself is "a folder that CMake has configured". Every new file is then left out without a word | "A notice SHALL say how many such files are left out, and that `git add` or a `.gitignore` settles it" |
| 13 | "Whole files" | The list of reasons is closed. A folder that nobody may write, a full disk and an unreadable file have no rule | End the list with "or that cannot be read or replaced for another reason", and "the output SHALL name the reason" |
| 14 | "Whole files" | After a kill a temporary file can stay beside the source, and `git add -A` takes it | "At most a temporary file may be left, which no later run takes for a source." After Ctrl-C none is left, and the files already replaced are listed |
| 15 | "Named files and folders" | `format src/a.cpp --` formats nothing by the text, because nothing follows `--` | "with `--` and no path at all" |
| 16 | "Commands of Qt" | "SHALL win for a command that both define" has no scenario. gersemi does not do this by itself, so the tool has to leave its own definition out | Scenario: "**WHEN** `.gersemirc` names a definition of `qt_add_qml_module()` that differs from ours **THEN** the call is formatted by that of the project, and gersemi warns about no double definition" |
| 17 | "Wrong settings", "Without a list of git" | `cli` wants the command before any output of a program that the user sees. Here messages of clang-format, gersemi and git are shown without one | "The command SHALL be printed when its message is shown", as `test` does for its question to CTest. A warning can be a notice of the tool |
| 18 | "Result" | `format src src/a.cpp` selects one file twice. It can be counted twice, or look "changed meanwhile" | "Each file SHALL be handled and counted once" |
| 19 | `cli` "Dry run" | "or commands to standard error when it has a result of its own there" is hard to read | "It SHALL then print the commands of a real run to standard output. A command whose standard output has a result of its own SHALL print this result there, and the commands to standard error" |

`tests/rules.py:226` checks that a dry run has only commands on standard output, so `format` needs a rule of its own there. That is work for the design.

### Exit statuses

Bold cells are open or contradictory in the text; the value is my proposal.

| State | No `PATH` | Named file | Named folder | Dry run |
|---|---|---|---|---|
| All works | 0 | 0 | 0 | 0 |
| `--` and no path | – | 0 | – | 0 |
| Empty or unknown path | – | 2 | 2 | 2 |
| No file counts | 2 | 0, notice | **0, notice (5)** | same |
| No settings for any file | 2 | 0, notice | 0, notice | same |
| Broken settings that count | 2 | 2 | 2 | 2; 0 if the formatter is not installed |
| No repository | 2 | 0 | 2 | same |
| git not installed | 3 | **0 (7)** | 3 | **0 (3)**; named file 0 |
| git refuses | 1 | **0 (7)** | 1 | **0 (3)**; named file 0 |
| File refused or not replaceable | 1 | 1 | 1 | **0, says that a real run ends with 1 (4)** |
| One file left out, another refused | 1 | **1 (1)** | 1 | 0 |
| Formatting switched off for all files | **0 (6)** | **0 (6)** | **0 (6)** | 0 |
| Formatter cannot be installed | 1 | 1 | 1 | 0 |
| uv missing and needed | 3 | 3 | 3 | 0 |

## Question 2: rejections

| Finding | My view |
|---|---|
| claude 1, in part (a line before each full run) | Agree. The help should add that scripts always write `--` |
| claude 21 (notice about QML) | Agree for a run without a `PATH`. **I insist on one case:** `format qml` ends with 0 and says nothing, although it did nothing. Finding 5 solves it |
| gpt I1 (`-z`) | Agree |
| gpt I2 (commands on standard output) | Agree |
| gpt I5 (inherited settings above the root) | Agree. The project asked for it |
| gpt I9 (warnings stop the run) | Agree. The price is that a misspelled `disable_formatting` in `third_party/.gersemirc` formats this folder. The warning is shown, and git can undo it for committed files |
| gpt I16 (refuse incomplete code) | Agree |

`verdicts.yaml` says "taken over: all others". I do not find these parts in the text: the link in a folder (gpt C4), the folder of a submodule (claude 2), the folder that nobody may write (gpt I11), the temporary file (claude 11), and the double selection (gpt M1). Correct either the text or the verdicts.

## Question 3: what can go

- **`.mm`:** leave it out (finding 10).
- **The sentence in the help about a save "in the very moment of the replacement":** leave it out. D06 records it, and a user can do nothing with it. "Do not edit the files while it runs" is enough, if anything.
- **The second name (hard link) in "Whole files" and D17:** the weakest of the rules there, but cheap. I would keep it only if it stays one check.

I would keep the definitions for Qt, although reading `.gersemirc` and merging definitions is the most expensive part. Without them gersemi leaves the arguments of the most common Qt calls as they are. Start with a few commands.

## Question 4: what would still surprise

- **User:** the first run also formats copies of libraries that git tracks. The help says so; it should also advise `--dry-run` first.
- **Script:** the 123 of `xargs`, and a comparison with a branch that ends with 2 (8, 11).
- **Script:** `--dry-run` ends with 0 also when files would change. The help has to say that it is no check, and `git diff --exit-code` after `format` can serve the CI until `check` exists.
- **AI agent:** a new file that the help line skips (11), a folder that was silently not formatted (5), and a dry run that hides a certain failure (4).

## Not done

- No formatter, no `xargs` and no hook was started. Findings 6 and 10 need a try with the real programs before the text is fixed.
- One more thing to try: `definitions: [cmake]` while a file in `cmake/` has a syntax error. If gersemi then refuses every file, the text has to say whether that is 1 (a broken file) or 2 (broken settings).
