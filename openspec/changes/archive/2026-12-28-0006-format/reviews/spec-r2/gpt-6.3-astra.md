---
reviewer: codex:gpt-6.3-astra:high
date: '2026-12-27'
commits: a0110695e4ba8fc1a49750f26cc924040d5ded2b
---

# Second review of `devflow4qt format`

**Verdict — revise before approval.** The corrections improve the requirements considerably. I agree with the scope, the decision to postpone QML, the distinction between whole-project and named selections, and the decision to let the tool replace files itself.

Two risks of changing files unasked remain. Several combinations of failures still have contradictory exit statuses. The new dry-run contract also needs a clearer distinction between a complete preview and a partial one.

I found **2 critical, 10 important and 2 minor findings**.

Reviewed commit `a0110695e4ba` against its parent. Started on 2026-12-27 at 17:06:17 UTC. All work was read-only.

Line references below are to `openspec/changes/0006-format/specs/format/spec.md` unless otherwise indicated. `cli` means the requirements currently in force, with the proposed change to “Dry run” applied.

## 1. Critical findings

### C1. A named path can lead through a link outside the project

**Place** — “Files of the project”, lines 19–21, “Named files and folders”, lines 43–45, “What is left out”, lines 103–105, D09. First review GPT C4.

The correction covers a named file that is itself a link. It does not adequately cover a regular file reached through a linked directory. The exclusion of submodules and other repositories is also attached principally to discovery without paths.

**Example**

- `external/` is a symbolic link to a directory outside the checkout.
- `external/a.cpp` is a regular file.
- The project has a `.clang-format`.
- Someone runs `devflow4qt format external/a.cpp`.

The named file is a regular file and its written path starts inside the project. Following the path and replacing its last component changes another directory's file.

A related case is a tracked directory replaced locally by a link. Git can still name paths below it.

**Proposed text**

> Only regular files within the selected project SHALL count. The tool SHALL NOT follow a symbolic link in a selected path or enter a submodule or another repository, also when a file or folder is named. A named link, a path through a link, a special file and a named path in such a repository SHALL be left out with a notice. The tool SHALL check that a replacement still belongs to the selected file and project before writing it.

Add scenarios for a linked parent directory, a broken link and a named file inside a submodule.

**Evidence** — reasoned through. No links or files were created.

### C2. Executable gersemi extensions invalidate the guarantees of a real run

**Place** — “Wrong settings”, lines 91–97, “Whole files”, lines 119–137, “Files that cannot be formatted”, lines 150–159, “Look first”, lines 169–183, D06, D18. First review GPT C5.

The dry-run correction is right. The remaining problem is more serious than the help currently suggests.

A real run executes Python supplied by the project. That code can change source files before the tool has checked all settings. It can also write ordinary output into the stream from which the tool obtains formatted content.

**Example**

A project's `.gersemirc` names an extension that prints a diagnostic when it loads. The extension otherwise supplies valid command definitions. Another folder has invalid formatter settings.

`devflow4qt format` can execute the extension during validation. Its effects can precede the promised refusal to change files. If ordinary output is used as replacement content, its diagnostic can become part of a CMake file.

The same problem applies to the promise that pasting a diagnostic command changes nothing.

Comparing this with `build` overlooks an important difference. `format` promises control over the contents of existing source files.

**Proposed text for the first version**

> When applicable gersemi settings name executable extensions, a real run SHALL end with 2 before changing any source file. It SHALL name the settings file and explain that this version does not support extensions. Neither a real run nor a dry run SHALL execute them.

A dry run that can detect this unsupported setting should then also return 2, following `cli`.

If real-run extension support is essential, the owner should explicitly decide which guarantees apply to project code. The requirements must still prohibit accepting extension output as formatted content.

**Evidence** — inspected gersemi 0.30.0's extension loader, configuration handling and output handling. I used the supplied experiment for actual execution of project extensions. The example of an extension printing a diagnostic is reasoned through.

## 2. Important findings

### I1. A whole project without settings has both status 0 and status 2

**Place** — lines 20–21, 75–81, 103–105, D05 and `docs/project-interface.md:41`. First review Opus 5 and GPT I4.

The new sentence “The exit status SHALL stay 0” makes the conflict particularly direct.

**Example**

A repository contains `CMakeLists.txt` and `src/a.cpp`, with neither settings file.

`devflow4qt format` must end with 2 under “Settings of the project”. Both files are also left out under “What is left out”, which requires 0.

A repository containing only an ignored project folder additionally encounters “When no file is left”.

A third case has a `.clang-format` in a folder containing no C++ files and a CMake file without `.gersemirc`. The project has settings, but none apply.

**Proposed text**

> An omission SHALL NOT by itself change the exit status. Without a `PATH`, when discovery finds no file of a supported kind, the tool SHALL end with 2 and explain that git may ignore the folder. When it finds such files but none has applicable settings, it SHALL end with 2 and name the settings that enable formatting. With named paths, an entirely omitted selection SHALL end with 0 unless another error applies.

Define deliberately disabled configurations and formatter ignore rules as omissions after finding applicable settings. An entirely disabled but configured selection can then return 0.

Change the project-interface table to say “when none of the selected files has applicable settings”.

**Evidence** — comparison of the requirements.

### I2. Git failures and missing paths have overlapping or absent statuses

**Place** — lines 43–45, 55–73, 103–117, D09. First review Opus 2, 3 and 9, GPT I6.

The distinction between an absent repository, absent Git and a failed Git query is useful. The requirements do not settle their intersections.

| Command and state | Problem |
|---|---|
| `format` in an archive on a computer without Git | Both 2 and 3 apply |
| `format src/a.cpp src/` in the same archive | The file could be formatted, but folder discovery cannot succeed |
| `format src/old.cpp` after `git rm`, with Git unavailable | The existence of a deletion cannot be established |
| `format src/missing.cpp` when Git refuses the repository | A failed query cannot prove a spelling mistake |
| `format --project app ../other/a.cpp` outside the worktree | The path is both outside the project and a named omission |
| `format --project app .` from the repository root | The named folder contains the project but is outside it |

The specification also needs a testable meaning for “git knows”. A file that has been removed with `git rm` is generally absent from the index and still present in `HEAD`.

**Proposed text**

> An existing named regular file SHALL need no git query to establish that it is eligible. A missing path known to the index or to `HEAD` SHALL be treated as removed. A missing path that neither knows SHALL lead to 2. When a required git query cannot be made, the tool SHALL end with 3 if git is missing and with 1 if git fails. It SHALL NOT diagnose an unknown path from a failed query.
>
> Outside a repository, folder discovery SHALL lead to 2, also when git is missing. A missing path there SHALL lead to 2.
>
> A named path outside the project but within its worktree SHALL be left out. A path outside both SHALL lead to 2. These rules SHALL apply to folders too.

All fatal selection errors must precede source changes, including mixed selections.

I would give a positively identified archive precedence over missing Git. That is a proposed choice, absent from the current text.

**Evidence** — inspected the Git discovery rules and tried read-only Git queries. Missing programs, archives and refused repositories were reasoned through.

### I3. The order of configuration, installation and source failures is incomplete

**Place** — lines 7–9, 91–101, 150–155, D19, `cli` “Programs of the tool”. First review GPT I9 and I15.

Checking all settings before the first change is a valuable correction. It still leaves several combinations unresolved.

**Example**

- `src/a.cpp` needs formatting.
- `cmake/b.cmake` has a syntax error.
- A third folder has an invalid `.clang-format`.
- gersemi is installed. clang-format needs installation.

A successful installation should permit discovering the bad settings and returning 2 without changing either source. An unsuccessful installation prevents that discovery. The source failure already seen cannot establish that the other settings are valid.

There is a related problem with the words “no file is changed”. Installing a formatter changes files in the tool's data folder.

**Proposed text**

> Before replacing any source file, the tool SHALL validate the selection, obtain the required programs and check all applicable settings. A known error in an argument or applicable setting SHALL lead to 2 before any source replacement. Programs installed for this check MAY remain installed.
>
> When validation cannot be completed, no source file SHALL be changed. A missing prerequisite SHALL lead to 3 and another failure to 1. After successful validation, failures of individual source files SHALL lead to 1 without preventing independent files from being formatted.

Also specify the visible behavior for a formatter selected by `uv.lock` that lacks a required capability.

> When the selected version cannot perform a required operation safely, the tool SHALL name the version, its origin and the setting or version that helps, and end with 2 before changing source files.

The detection mechanism belongs in design. The refusal and status belong in the requirements.

**Evidence** — clang-format 23.1.8 accepted `--list-ignored`. The installed 18.1.3 rejected it. I also inspected the existing program-selection code.

### I4. Build-folder exclusion contradicts its scenario

**Place** — lines 19–29, D03, `docs/project-interface.md:22–30`. First review Opus 7.

The requirement excludes **untracked** files in a folder configured by CMake. The scenario excludes **every** file in that folder.

It also fails to say how a configured folder is recognized, whether the exclusion covers descendants and how explicit naming affects it.

**Example**

`build/dev/` contains a `CMakeCache.txt`, a tracked `example.cpp`, and an untracked `generated/moc_widget.cpp`.

`devflow4qt format` should include `example.cpp` under the requirement and exclude it under the scenario.

With an in-source build, the interpretation can exclude every new source in the project.

**Proposed text**

> During discovery, an untracked file below a folder containing `CMakeCache.txt` SHALL be left out, also in its subfolders. A tracked file SHALL still count. An explicitly named regular file SHALL count even when this discovery rule would leave it out.

Specify the treatment of an in-source build. I would apply the same rule and give a notice explaining that individual new files can be named.

Change the scenario to contain both tracked and untracked files. Record the discovery rule in `docs/project-interface.md`.

**Evidence** — reasoned through.

### I5. “Whole files” still treats an unchanged protected file as a failure

**Place** — lines 119–137, 150–155, D06, D17. First review Opus 11 and GPT I11.

The scenario now correctly distinguishes two files with mode 444. The requirement still says that a file which the user may not write counts as one that cannot be formatted, without limiting this to required replacements.

The same ambiguity affects hard links and ownership.

In addition, “Files that cannot be formatted” defines the behavior of formatter refusal. It does not clearly cover errors encountered while replacing a successfully formatted file.

**Example**

- `src/a.cpp` is formatted already and has mode 444.
- `src/b.cpp` needs formatting and is writable, but its directory is read-only.
- `src/c.cpp` needs formatting and can be replaced normally.

The expected result is an unchanged `a.cpp` without an error, a failure for `b.cpp`, a successful replacement of `c.cpp`, and status 1.

**Proposed text**

> A file whose content would stay the same SHALL require no replacement and SHALL NOT fail because replacement would be forbidden.
>
> When a required replacement cannot be completed, the original SHALL remain intact. The tool SHALL name the file and the cause, continue with independent files where possible, and end with 1. This includes inability to preserve ownership, the group, access permissions or a hard-link relationship.

Make the mode-444 scenario specify an ordinary user without permission to override it. Mode 444 alone does not establish inability to write for every user.

**Evidence** — reasoned through using Linux filesystem behavior.

### I6. An empty formatter result still has no defined outcome

**Place** — lines 87–89, 103–113, 139–155. First review GPT C2 and Opus 10.

The prohibition on replacing a file with an empty answer prevents direct data loss. It leaves the status and explanation open.

I reproduced three distinct cases.

| Input | Formatter | Status | Output |
|---|---|---:|---|
| One space | clang-format 23.1.8, LLVM style | 0 | Zero bytes |
| `set( A B )` | gersemi 0.30.0, formatting disabled | 0 | Zero bytes |
| Empty input | gersemi 0.30.0, formatting enabled | 0 | One newline |

An empty answer cannot by itself identify disabled formatting. A successfully processed file can also have a legitimate empty formatted result.

**Example**

`src/empty.cpp` contains one space. `devflow4qt format src/empty.cpp` receives status 0 and no bytes. The current text forbids the replacement but also permits treating the formatter's acceptance as success.

**Proposed text**

> A file deliberately excluded or disabled by its formatter SHALL stay unchanged, with a notice and without a failure. An empty result for an empty file SHALL be accepted as unchanged. An empty result for a nonempty file that the tool cannot establish was deliberately excluded SHALL leave the file unchanged, name the file and formatter, and lead to 1. Output from a failed formatter SHALL never be installed.

This deliberately chooses a conservative refusal for the rare whitespace-only case.

**Evidence** — tried all three formatter cases through standard input.

### I7. Byte preservation depends on an intention that cannot be tested

**Place** — lines 139–148. First review GPT I10.

“Every byte that the formatter does not change on purpose” is difficult to turn into an observable test. There are real conflicts between preserving line endings and honoring formatter settings.

**Example**

A Windows C++ file has CRLF endings and `.clang-format` explicitly specifies `LineEnding: LF`.

`devflow4qt format` must obey the settings under “Format”, while the Windows scenario unconditionally requires CRLF.

A CMake file containing both styles presents another problem. gersemi normalizes the input before formatting. Its standard output no longer contains the information needed to reconstruct the original ending of every line.

**Proposed text**

> The tool SHALL preserve the formatter's output without introducing decoding replacements or newline conversions of its own. For uniformly LF or CRLF input it SHALL preserve that convention unless the formatter settings explicitly choose another one. It SHALL preserve a byte order mark. When a formatter refuses an encoding, the file SHALL stay unchanged and the run SHALL end with 1.

For mixed line endings, either follow the selected formatter's documented file-writing behavior or refuse the replacement with an explanation. I recommend the former for the first version.

Limit the Windows scenario to settings that do not request another convention.

**Evidence** — tried CRLF, UTF-8 BOM, Ukrainian text, an invalid byte, mixed line endings and explicit clang-format line-ending settings. Inspected gersemi's newline conversion. gersemi rejected invalid UTF-8 with status 123.

### I8. The dry-run contract still conflicts with real-run failures

**Place** — lines 63–73, 91–97, 150–155, 161–183, proposed `specs/cli/spec.md:3–7`, D08 and D10. First review GPT I2 and I14.

Moving installation commands to standard error is correct. The remaining ambiguity concerns which files may appear and what status applies.

**Example**

A project has four files.

- `a.cpp` would change.
- `b.cpp` would change but has mode 444.
- `c.cmake` has invalid syntax.
- `d.cmake` uses an extension.

With both formatters installed, what precisely does `format --dry-run` report?

A real run cannot replace `b.cpp`. The formatter has already refused `c.cmake`, so that outcome is known. An extension can make `d.cmake` unknowable.

“Files that cannot be formatted” requires 1. The common dry-run rule requires 0 unless arguments or settings are wrong. The same conflict arises for Git's 1 and 3.

There is a further problem. With a missing formatter, a dry run cannot establish that all settings are valid. A later real run may reject the entire operation before changing any of the apparently known files.

**Proposed text for `cli`**

> A dry run SHALL print the commands of a real run to standard output. When a command specifies a result of its own on standard output for a dry run, the commands SHALL go to standard error instead, also when the result is empty.
>
> A dry run SHALL end with 2 for an argument or setting that it can establish is wrong, and otherwise with 0, subject to “Stopping a command”. It SHALL report missing prerequisites, failed checks and results that remain unknown.

**Proposed text for `format`**

> Standard output SHALL list the files for which the preview has established that formatting would change their content and no known condition prevents replacement. Known failures and unknown results SHALL be distinguished on standard error. An incomplete preview SHALL say so, also when standard output is empty.
>
> When a known error prevents every source replacement, standard output SHALL be empty. Results obtained before all prerequisites and settings can be checked SHALL be described as conditional.

Change the proposal's unqualified promise that `--dry-run` names the files that would change accordingly.

**Evidence** — comparison of requirements. I also inspected `tests/rules.py:200–230` and the current common help. Both assume commands-only standard output for dry runs. They will need adjustment during implementation.

### I9. D07 still conflicts with the rule for printed commands

**Place** — D07, lines 91–97, 150–159 and 185–195, `cli` lines 79–91 and 101–105. First review GPT I3.

The common requirement applies to a program whose output the user sees, including a program that changes nothing.

**Example**

gersemi receives a configuration with an unsupported key, emits a warning and returns 0.

“Wrong settings” requires showing the warning. D07 says no command is printed for a formatter that has done its work. `cli` requires the command before visible program output.

A diagnostic command that depends on temporary definitions removed after the run would also violate `cli`.

**Proposed text**

> When the tool consumes formatter output internally, it MAY give its own notices without printing the formatter command. Whenever it presents a formatter's own diagnostic, the printed-command and verbose-output rules of `cli` SHALL apply. A diagnostic command SHALL work from the project folder after the run and require no temporary file or hidden input.

Amend D07 to make this distinction. For transient failures, require a command that repeats the operation under the same conditions. Reproducing the exact message after conditions have changed cannot be guaranteed.

**Evidence** — reproduced an unsupported-key warning with gersemi 0.30.0 and status 0. Inspected the existing output helpers and common requirements.

### I10. Project definitions winning over supplied Qt definitions remains unproved

**Place** — lines 185–199, D11, proposal line 29. First review Opus 6 and GPT I12.

The new intention is sound. The acceptance scenario tests two different commands, although the difficult promise concerns two definitions of the **same** command.

I inspected gersemi 0.30.0's `get_just_schemas()` and conflict-reporting code. It sorts definitions by their source locations and chooses the first. I also supplied two existing CMake definition files in both argument orders. The same definition won each time.

Consequently, combining the lists alone is insufficient. Moving a checkout can change the winner.

**Example**

The tool supplies `qt_add_qml_module()`. A project supplies its own definition of that command and another function. The tool's definition sorts first. gersemi warns, uses the tool's definition and returns 0.

The present scenarios can all pass while the precedence requirement fails.

There is a second issue with promising that each keyword begins a line with its values. With the same recognized Qt command, changing gersemi's list-expansion setting changed whether the values appeared beside or below `QML_FILES` in my test.

**Proposed text**

> For a Qt command supplied by both the project and the tool, the project's definition SHALL determine formatting. Other supplied definitions SHALL remain available. Formatting SHALL follow the applicable gersemi settings.

Add a collision scenario with observably different argument definitions and test it with both relative orders of the two definition paths.

For the layout scenario, specify the permitted line length, list-expansion setting and exact sample. Otherwise require recognition of the keywords and leave layout to gersemi.

If reliable merging cannot be demonstrated before approval, I would narrow this feature for the first version, as described below.

**Evidence** — tried conflicting definition files in both orders, tried installed Qt definitions and inspected gersemi's source. The proposed tool's own definition file does not exist yet.

## 3. Minor findings

### M1. Overlapping selections and an empty argument list are still ambiguous

**Place** — lines 43–61 and 161–167, D15. First review GPT M1.

Sorting the result does not establish that every file is processed once.

**Example**

```sh
devflow4qt format src src/a.cpp ./src/a.cpp
devflow4qt format src/a.cpp --
```

The first command selects one file three times. In the second, the literal wording “with nothing after it no file is formatted” could discard a valid earlier argument.

There is also an interaction between `format --` outside a project and the common project-selection requirements.

**Proposed text**

> Each selected path SHALL be processed and counted once, irrespective of overlapping arguments. A `--` ends option processing. When it is present and the complete list of path arguments is empty, the selection SHALL be empty. Without `--` and without paths the selection SHALL be the whole project.

I would retain common project and argument validation even for an empty selection. State that choice explicitly.

Add a named-folder scenario containing `[1]`. I confirmed that ordinary Git pathspec interpretation can select a different name.

**Evidence** — tried Git pathspec matching. The command behavior was reasoned through.

### M2. The version promise in the decisions and todo is broader than the result requirement

**Place** — D14, `docs/todo.md:60–63`, lines 161–179.

The decision and todo promise formatter versions in every run. “Result” promises versions only for formatters used.

**Example**

`devflow4qt format --dry-run` runs with no installed formatters, a project lock containing platform-dependent versions and no uv.

The tool may be unable to determine a version. `format README.md` may need no formatter at all.

**Proposed text**

> `format` reports the version of every formatter it uses. In a dry run it reports the selected versions when known and explains any choice that it cannot determine.

Use this wording in D14 and `docs/todo.md`.

**Evidence** — comparison of the requirements and inspection of the existing version-selection code.

## 4. Exit statuses I would approve

The following is my proposed resolution of the combinations. It includes choices that the current text leaves open.

### Selection and discovery

Apply these rules before trying to install a formatter.

| Selection and state | Real | Dry |
|---|---:|---:|
| Invalid option, project or empty path argument | 2 | 2 |
| Explicit empty selection after valid project selection | 0 | 0 |
| Existing individual files outside a repository, with or without Git | Continue | Continue |
| Existing individual files inside a worktree, Git unavailable, no query needed | Continue | Continue |
| Missing path in an archive | 2 | 2 |
| Missing path known to the index or `HEAD` | Omit | Omit |
| Missing path confirmed unknown | 2 | 2 |
| Path outside the project but in its worktree | Omit | Omit |
| Path outside the allowed worktree or outside an archive project | 2 | 2 |
| Whole project or folder in an identified archive | 2 | 2 |
| Required Git query, Git unavailable | 3 | 0, incomplete |
| Required Git query, Git refuses or fails | 1 | 0, incomplete |
| Named selection entirely omitted or empty discovered folder | 0 | 0 |
| Whole-project discovery finds no supported source | 2 | 2 |

For a selection containing both individual files and folders, any fatal selection error prevents all replacements.

`format .` remains a named-folder selection. This matters when no applicable settings exist. Its status can differ from `format` even when the same folder is selected.

### Settings, versions and programs

| State of the selected files | Real | Dry |
|---|---:|---:|
| No applicable settings, whole-project selection | 2 | 2 |
| No applicable settings, named selection | 0 | 0 |
| Only one kind has applicable settings | Use that formatter | Preview that kind |
| All configured files deliberately ignored or disabled | 0 | 0 |
| Invalid settings belonging exclusively to omitted files | Ignore | Ignore |
| Applicable settings known to be invalid | 2 | 2 |
| Applicable settings cannot yet be checked | Resolve prerequisites first | 0, incomplete |
| Relevant stale `uv.lock` established | 2 | 2 |
| No relevant locked version | Use tool version | Use tool version |
| Selected version known to lack a necessary capability | 2 | 2 |
| Required formatter already installed and version established | Continue | Continue |
| Required formatter missing, uv available | Install | 0, incomplete for that formatter |
| Required uv unavailable | 3 | 0, incomplete |
| Installation attempted and failed | 1 | No installation |
| Warning about an unknown CMake command alone | 0 | 0 |

With one available formatter and one unavailable formatter, preview the available part and identify the unknown part. An error that prevents all real replacements takes precedence over reporting proposed changes.

### Processing and replacement

| Outcome after successful validation | Real | Dry |
|---|---:|---:|
| Every eligible file accepted, including successful changes | 0 | 0 |
| Source rejected by formatter | 1 | 0, report failure |
| Formatter returns nonzero with apparently useful output | 1, discard output | 0, report failure |
| Unexplained empty result for a nonempty file | 1 | 0, report failure |
| Already formatted protected file | 0 | 0 |
| Required replacement would lose ownership, permissions or hard links | 1 | 0, report known obstacle |
| File changed before the final check | 1 | 0 if encountered during preview |
| Replacement fails because of directory permissions or lack of space | 1 | 0 if detectable |
| Successful and failed source files together | 1, list successful replacements | 0, distinguish failures |
| Handled interruption | 1 | 1 |

A forced `SIGKILL` permits testing file completeness. It cannot require a final message or an exit status chosen by the tool.

### Precedence for combinations

I would specify this order explicitly.

1. Reject established argument, selection and applicable settings errors with 2.
2. When a required operation cannot be attempted, return 3 for a missing prerequisite and 1 for another failure.
3. Finish checking applicable settings before replacing any source file.
4. Once individual formatting begins, continue independent files and return 1 if any required operation failed.
5. Omissions never erase an error.
6. Apply the common dry-run and interruption rules throughout.

This gives predictable answers without requiring the tool to discover errors that an unavailable prerequisite prevents it from seeing.

## 5. Rejected findings from the first review

I agree with five rejections, agree conditionally with one, and would reopen one.

| Rejected finding | Assessment |
|---|---|
| Opus 1, announcement before every whole-project run | **Agree.** The explicit empty selection protects the intended script. A repeated announcement would rarely change the outcome. |
| Opus 21, notice about QML during discovery | **Agree.** The limitation belongs in help. Naming explicitly requested QML files is sufficient. |
| GPT I1, `-z` output | **Agree for the first version.** The automatic staging example is gone. Describe the default output as a human-readable list. Git cannot reconstruct an exact preview or distinguish pre-existing changes, so D08's justification should be narrower. |
| GPT I2, commands on standard output during a dry run | **Agree.** The changed capability is the right approach. Apply I8 to settle incomplete previews and statuses. |
| GPT I5, refusing explicit inheritance above the worktree | **Agree conditionally.** Honor explicitly requested inheritance, but document the exception and settle automatic ignore-file lookup separately. |
| GPT I9, accepting unsupported settings keys | **Reopen.** A warning can indicate that a requested exclusion has been ignored. |
| GPT I16, refusing incomplete C++ | **Agree.** Formatting is useful on incomplete source. A successful run makes no claim about compilation or syntax. |

### The rejection I would still insist on

**Important — GPT I9, D19, “Wrong settings”.**

**Example**

A developer attempts to protect third-party CMake files with a misspelled setting.

```yaml
disable_formating: true
```

gersemi accepts unknown keys with a warning and status 0. A real `format` can therefore rewrite the very files the developer meant to exclude.

A warning displayed during or after a large rewrite does not protect those files.

This concern is separate from unknown CMake commands, which can reasonably remain warnings.

**Proposed text**

> An unsupported key in applicable formatter settings SHALL be reported before any source replacement and SHALL lead to 2. The message SHALL name the settings file, the key, the formatter version and how to select a compatible version. Warnings about unknown commands SHALL remain notices.

I understand the compatibility argument in D19. Under the priority order in `docs/goal.md`, an explicit and reversible refusal is preferable to silently applying the formatter's default in place of an intended exclusion.

I reproduced the warning and status-0 behavior using an existing YAML file with unsupported keys. The particular misspelling above is a reasoned example.

### The condition on inheritance

**Important clarification to I5.** D04 explains explicit parent inheritance, while the public project interface describes only a boundary at the worktree root.

A `.clang-format-ignore` above the worktree is a different case. It can affect selection without any request in the project to inherit settings.

I propose adding this to `docs/project-interface.md`.

> Automatic discovery of formatter settings and ignore files ends at the worktree root, or at the project root outside a repository. Explicit inheritance requested by a clang-format configuration can read a parent configuration beyond this boundary.

If the intended behavior is to accept automatic outside ignore files as well, document that choice. Otherwise a developer and CI can produce different results despite identical project settings.

This interaction was reasoned through using the supplied formatter-search behavior.

## 6. What I would leave out of the first version

The strongest candidates are executable extensions and automatic resolution of conflicting command definitions.

| Requirement or decision | Recommendation |
|---|---|
| D18, real-run gersemi extensions | Defer support. Refuse them clearly as described in C2. |
| D11, guaranteed precedence when both definition sets describe the same command | Keep only after proving it with a collision test. Otherwise defer automatic conflict resolution and refuse a detected collision with 2. |
| QML module scenario, exact keyword layout | Replace the general layout promise with one concrete sample and verified settings. |
| “The message again”, lines 157–159 | Keep the reproducible-command requirement. Fold its scenario into “Error in a CMake file”. |
| D13, number of jobs | Keep the absence of an option. Leave performance and concurrency choices to design. |
| D14, detecting a different version of devflow4qt | Keep deferred to `check`. |

I would retain the following even though they increase implementation effort.

- The empty selection after `--`.
- Named individual files outside Git.
- The distinction between tracked vendored files and untracked build products.
- Validation of all applicable settings before the first replacement.
- Whole-file replacement, ownership protection and the final check for concurrent edits.
- A partial dry run when only one formatter is available.
- A small verified set of common Qt definitions.

These address concrete daily cases or protect existing work.

The QML deferral in `docs/todo.md` is appropriate. The reported losses of content justify it independently of the version-selection problem.

## 7. What would still surprise someone who knows only `--help`

The new help requirement covers important cases. I would add the following explicit promises.

| Situation | What the help should establish |
|---|---|
| First whole-project run | New untracked files count. Tracked generated and third-party files can change. |
| `format .` | It selects a folder and needs Git, even though named files can work without Git. |
| `format` versus `format .` without settings | The former returns 2. A wholly omitted named selection returns 0. |
| `format --` | Explicit empty selection, including when a script supplies no paths. |
| Explicitly named ignored file | Git's ignore rules do not protect that individual file. Formatter exclusions still apply. |
| Monorepo project | `--project` selects the project. Other arguments remain relative to the caller's directory. Settings can come from above the project. |
| Partially staged file | Formatting changes the working-tree file. It does not select staged lines or update the index. |
| Broken settings | One invalid applicable configuration prevents all source replacements. |
| Failure with status 1 | Some other files can have changed successfully. |
| Empty dry-run output | The preview might be incomplete. Read standard error. |
| Status 0 after `--dry-run` | It proves neither that formatting is unnecessary nor that a real run will succeed. |
| Editor open during formatting | Save first and reload afterwards. A simultaneous save can still be lost. |
| Extension settings | State explicitly whether they are refused or execute project code. |

### Changed-files example

For Linux, from the selected project root, I would show:

```sh
git diff --relative --name-only --diff-filter=ACMRT -z -- . |
  xargs -0 -r devflow4qt format --
```

Explain that it selects unstaged changes to tracked files. `git diff --cached` selects staged names, but the formatter still operates on working-tree contents.

The plain `git diff --name-only | xargs ...` example in “Empty list” is safe for that scenario's empty input. It should not become the general example in help.

I confirmed that ordinary `xargs` split the filename `src two.cpp` into two arguments, `src` and `two.cpp`. The first can be an existing folder, making this another way to request a much larger change unintentionally.

GNU `xargs` also returned 123 for a child returning 2. A script must distinguish the pipeline's status from the status of a direct `devflow4qt` invocation.

## 8. Evidence and limits

### What I tried

All formatter probes used existing programs, standard input or existing read-only files. Python bytecode writing and gersemi caching were disabled.

| Experiment | Result |
|---|---|
| clang-format 23.1.8, one space | Status 0, zero output bytes |
| clang-format, `DisableFormat: true` | Tested input returned unchanged |
| clang-format, incomplete C++ | Status 0 with partial formatting. The incomplete-format failure option returned 1 and still produced output |
| clang-format, CRLF and invalid comment byte | Preserved both in the tested default style |
| clang-format, `LineEnding: LF` | Converted CRLF to LF |
| clang-format 18.1.3 and 23.1.8 | Different support for `--list-ignored` |
| gersemi 0.30.0, disabled formatting | Status 0, no output |
| gersemi, empty configuration | Accepted |
| gersemi, unsupported configuration keys | Warning and status 0 |
| gersemi, malformed configuration | Status 1 from gersemi |
| gersemi, invalid UTF-8 | Status 123 |
| gersemi, CRLF, mixed endings and BOM | Standard output normalized line endings and retained the tested BOM |
| gersemi, duplicate definitions | Same winner in both argument orders |
| gersemi, Qt command definitions | Layout changed with list expansion and available argument definitions |
| Git 2.43.0 in this linked worktree | Explicit `GIT_DIR` changed the interpretation of paths in a subfolder |
| Git pathspec matching | A bracket expression matched a differently spelled path. Literal pathspecs prevented it |
| GNU `xargs` 4.9.0 | Confirmed empty invocation, splitting, NUL-safe input and status translation |

I also read the requested documents, both complete first-round reports, the verdicts, the relevant commit diff, the additional decision records on dependencies and data, and relevant existing CLI, output, program-selection and test helpers.

### What I only thought through

- Concurrent saves, hard links, ownership, directory permissions and interrupted replacement.
- Links in path components, nested repositories and mixed selections.
- Missing Git, refused repositories, archives and unavailable uv.
- The effects of executing a project extension during validation or diagnostic replay.
- Interactions among failed installations, invalid settings and individual formatter failures.
- Automatic configuration and ignore-file lookup above a worktree.

I did not execute a project extension, create a sample project, invoke an in-place formatter, run the project test suite or modify Git state. There is no implementation of `format` to test.

## Conclusion

The second version resolves many first-round findings, especially the empty selection, configuration lookup for individual files, the separation of preview output, and the recognition of formatter limitations.

I would approve the **scope** now. Before approving the **requirements**, I would settle C1 and C2, adopt an explicit order for selection and failures, finish the replacement and dry-run contracts, and require evidence for definition precedence. Those are the remaining decisions most likely to affect user files or become difficult to change once scripts depend on them.
