---
reviewer: codex:gpt-6.3-astra:high
date: '2026-12-27'
commits: c56a5dcb3d81cbe56d7e676386dc4b49129b32db
---

# Requirements review of `devflow4qt format`

**Verdict — revise before approval.** The proposed command has a good scope, and the decision to let the tool replace files itself is particularly valuable. Several requirements still permit data loss, give incompatible answers for the same invocation, or promise behavior the underlying formatters do not provide.

I found **5 critical, 11 important and 3 minor findings**.

The review started at **16:54:38 UTC** on 2026-12-27. I made no files, commits or changes to Git state. All proposed wording below is for consideration.

Line references use `spec.md`, `proposal.md` and `decisions.md` in `openspec/changes/0006-format/`. References to `cli` mean `openspec/specs/cli/spec.md`.

## 1. Critical findings

### C1. An empty diff can format the entire project

**Place** — `spec.md` lines 23–25, 47–49. D03, D09.

**Problem.** The absence of path arguments means the whole project. GNU `xargs` invokes its command once even when its input is empty. This makes an ordinary script capable of changing unrelated files.

**Example**

```sh
git diff --name-only | xargs devflow4qt format
```

With an empty diff, this runs `devflow4qt format`. A developer who has just staged everything can unexpectedly reformat the whole working tree.

There are three more problems with this example. Spaces split filenames, a filename can become an option, and deleted files cause status 2.

I verified the empty invocation, splitting and exit-status behavior with GNU `xargs` 4.9.0 and harmless commands.

**Proposed text**

> The help SHALL say that without paths the command formats the whole project. It SHALL show how to pass a list of changed files, also when the list is empty. After `--` every argument SHALL be a path, including one that begins with a dash.

A suitable example for Linux, run from the project root, is:

```sh
git diff --relative --name-only --diff-filter=ACMRT -z -- . |
  xargs -0 -r devflow4qt format --
```

Also explain that `xargs` can make several invocations and has exit statuses of its own. In my test a child status of 2 became 123, and another batch still ran.

I would additionally make `format --` with no following paths a successful empty selection. This protects scripts using an empty shell array with a separator.

### C2. Empty formatter output can destroy a file

**Place** — `spec.md` lines 83–93, 99–105. D06, D09.

**Problem.** The whole-file replacement guarantee is insufficient. A complete replacement with zero bytes still loses the original.

The supplied experiment already establishes that clang-format can return status 0 and no output for an ignored file. I independently found the same behavior in gersemi 0.30.0 when formatting is disabled.

**Example**

```sh
printf 'set(A B)\n' | gersemi --no-cache --disable-formatting -
```

The formatter returned 0 and produced zero bytes. Treating standard output as the new content would empty the file.

**Proposed text**

> A file for which formatting is switched off SHALL keep its content. This includes a file ignored by clang-format and a file covered by `DisableFormat: true` or `disable_formatting: true`.
>
> When the tool cannot tell whether the result belongs to the file and is complete, it SHALL leave the file unchanged, name it and the formatter, and end with 1. An empty result for a nonempty file SHALL NOT by itself be accepted as formatted content.

Add a scenario for each formatter's disabled setting, with a nonempty original and a successful formatter process. Check the original bytes.

### C3. The concurrent editor guarantee cannot be kept as written

**Place** — `spec.md` lines 99–101, 115–117. D06.

**Problem.** Checking a file and replacing it are separate operations on an ordinary Linux filesystem. Another process can save between them. Atomic replacement prevents a partly written file, but does not establish that the content being replaced is still the content that was checked.

**Example**

1. The formatter reads `src/a.cpp`.
2. The tool verifies that the file still has the original content.
3. An editor saves new content.
4. The tool replaces the file.

The editor's changes disappear. A lock that the editor does not observe cannot prevent this.

An editor holding an unsaved buffer presents another case. The tool cannot discover that buffer. The editor can later overwrite the formatted file.

**Proposed text**

> Before replacing a file, the tool SHALL check that it is still the same regular file, with the content and permissions that it read. When it detects a change, replacement or removal, it SHALL leave the path alone, name it, advise the user to save the file and try again, and end with 1.
>
> The help SHALL advise users to save their work first and avoid editing the same files during formatting. It SHALL explain that a save at the instant of replacement can escape detection.

Change the scenario to specify a save **before the final check**. Keep the separate guarantee that an interruption leaves complete old or new content.

If the owner requires protection even against the final race, that needs a separate feasibility decision before approval.

### C4. The boundary of the project is incomplete for named paths

**Place** — `spec.md` lines 23–25, 47–61, 83–85. D03, D09.

**Problem.** The exclusion of links, submodules and nested repositories is attached to the requirement for discovery without paths. A named file counts even when Git ignores it. The requirements do not say how these rules combine.

Checking only the last component of a path is insufficient.

**Example**

- `external` is a symbolic link to a directory outside the project.
- `external/a.cpp` is a regular file.
- `devflow4qt format external/a.cpp` is invoked.

The named path appears to be inside the project. Its actual file belongs elsewhere.

Other ambiguous cases include a broken link, a named submodule directory, a file inside a nested repository, a FIFO named `input.cpp`, and a tracked directory that has been replaced by a link.

**Proposed text**

> Only regular files within the selected project SHALL be eligible. The tool SHALL NOT follow symbolic links in a selected path or enter another repository or a submodule, also for named paths.
>
> A named link, including a broken one, a special file, a nested repository or a path reached through one of them SHALL be left out with a notice. A path outside the project or a missing path SHALL end the command with 2 before any source file changes.
>
> A named regular file that Git ignores SHALL still count. Git's ignore rules SHALL apply to the contents of a named folder.

Add scenarios for a link in a parent component and an explicitly named file in a submodule. Recheck the boundary when replacing a file.

### C5. A dry run can execute code from `.gersemirc`

**Place** — `spec.md` lines 63–65, 126–140, 142–143. D04, D11. `cli` lines 129–147.

**Problem.** gersemi supports `extensions` in its configuration. These can be paths to Python files. The installed gersemi 0.30.0 source loads such an extension by executing its module.

Running a formatter solely to obtain its output can therefore run project code. A dry run cannot promise that nothing changes in this case.

**Example**

A project has:

```yaml
extensions:
  - cmake/format_extension.py
```

`devflow4qt format --dry-run` starts the installed gersemi. Loading the extension can have effects independent of formatting.

I confirmed the extension-loading behavior by reading gersemi's configuration and extension-loading source. I did not execute an extension.

**Proposed text**

> A dry run SHALL NOT execute programs or extensions supplied by the project. When it cannot determine a result without doing so, it SHALL name the setting and say which result only a real run can determine.
>
> The tool SHALL say whether it supports formatter extensions. An unsupported extension SHALL cause status 2 before any source file changes, with the name of the setting and advice on how to use the formatter directly.

For this first change, I would refuse executable extensions in both modes. Supporting them conflicts with the stated safety guarantees and deserves a separate decision.

## 2. Important findings

### I1. The output is unsuitable for the promised pipeline

**Place** — `spec.md` lines 35–37, 126–132. D08.

**Problem.** A filename containing a newline cannot be represented unambiguously as one literal path per line. Spaces, quotes and backslashes also defeat ordinary `xargs`.

The example in D08 has an additional problem. `git add` stages the entire working-tree version of a file, including unrelated changes that the developer deliberately left unstaged. Git interprets some filename characters as pathspecs.

**Example**

```sh
devflow4qt format | xargs git add
```

A changed file named `src/one name.cpp` becomes two arguments. A file named `src/[1].cpp` can select a different file through Git's pathspec matching.

I verified both splitting and Git pathspec interpretation using read-only commands.

**Proposed text**

> Standard output SHALL list each successfully changed path once, relative to the caller's current folder. In the usual output a name that would occupy more than one line SHALL be shown with escapes.
>
> With `-z` the tool SHALL write the original bytes of each path followed by a zero byte, without quoting. No other output SHALL appear in this list.

I would add `-z` because the requirement already promises support for arbitrary filenames and use by scripts. Otherwise, remove the pipeline claim and describe standard output as a human-readable report.

Remove the automatic staging example from D08 in either case.

### I2. Dry-run output conflicts with the common command contract

**Place** — `spec.md` lines 126–140. `cli` lines 79–95, 129–147. D07, D08, D10.

**Problem.** A real run prints changed paths on standard output. The common dry-run convention prints executable commands there. The new specification asks for the same paths as a real run and also an installation command when needed.

**Example**

clang-format is installed, gersemi is missing, and both kinds of file require formatting. What can a script expect from standard output?

- A shell command and filenames in the same stream?
- Only filenames for C++?
- No filenames at all?
- A command that can safely be pasted?

The existing `Output.command()` and `tests/rules.py` lines 223–230 reinforce the commands-only interpretation of dry-run standard output.

**Proposed text**

> A dry run SHALL print commands to standard output as `cli` requires. On standard error it SHALL name the files that an available formatter would change. For each unavailable formatter it SHALL name the files or their number for which the result is unknown.
>
> A result that is unknown SHALL be distinguished from a result of zero changes.

If machine-readable preview paths are essential, change `cli` explicitly to allow this exception and update the proposal's “Modified Capabilities”. The current proposal says `None`.

### I3. Successful internal queries and visible formatter diagnostics need different rules

**Place** — `spec.md` lines 119–124, 142–151. D07. `cli` lines 79–91, 101–119.

**Problem.** The common requirement applies when a program changes something **or its output is shown**. D07 considers only whether the formatter writes a file.

A formatter can successfully produce a warning. The specification also requires showing diagnostics from invalid settings and refused files.

**Example**

gersemi returns 0 and prints a warning about an unknown command. If that warning is passed through, the user sees program output without the command that produced it.

On failure, a command using hidden standard input or a temporary definition file that has disappeared cannot be repeated by hand.

**Proposed text**

> A formatter whose result the tool uses internally and whose output it does not show MAY run without a printed command. The tool SHALL give its own notices for omissions and unknown commands.
>
> When it shows a formatter's diagnostic, it SHALL give a command that reads the same source and settings and reproduces the diagnostic without changing a file. The command SHALL work from the project folder after the tool ends.

The `test` requirement “CTest of the build” provides a useful precedent for repeating a failed query visibly. Preserve `cli`'s ordering and verbose details for the visible invocation.

### I4. “No settings” has several incompatible meanings

**Place** — `spec.md` lines 8–9, 63–89. D04, D05, D09.

**Problem.** Settings are located per file, while status 2 is defined for the project. The selection may contain no file to which a project's settings apply.

**Examples**

| Project and invocation | Unanswered question |
|---|---|
| Only `src/.clang-format`, `format CMakeLists.txt` | Does the tool search unrelated folders to establish that the project has settings? |
| Only `.clang-format`, `format CMakeLists.txt` | Is the result 0 with a notice or 2 because nothing can be formatted? |
| No settings, `format README.md` | Does the missing configuration stop a documentation-only commit? |
| No settings, `format` | Is the absence of all settings an error even when no eligible files exist? |
| Only a disabled configuration in `third_party/` | Does it count as configuring the project? |

**Proposed text**

> Without paths, when the project has files of supported kinds and none of them has applicable formatter settings, the tool SHALL end with 2 and name the settings that would enable formatting.
>
> With named paths, files without applicable settings SHALL be left out with a notice. When this leaves no eligible file, the tool SHALL say that no file was formatted and end with 0. The same SHALL hold for a selection containing only unsupported kinds or deliberately excluded files.

This is a deliberate refinement of D05. A whole-project invocation asks for a functioning formatting operation. A hook asks the tool to process the applicable members of a list. The distinction also avoids searching unrelated directories for configuration merely to decide the status of a batch.

### I5. Settings lookup needs a precise boundary and recognized filenames

**Place** — `spec.md` lines 63–81. D04. `docs/project-interface.md` line 31.

**Problem.** The interface accepts settings in files recognized by the program. The scenarios assume only `.clang-format` and `.gersemirc`. clang-format also recognizes `_clang-format`.

The worktree boundary and the project boundary differ in a monorepo. Further, the nearest clang-format configuration can request inheritance from a parent configuration. An ignore file can affect selection separately from the style file.

**Example**

```text
repository/
  .clang-format
  apps/
    editor/
      CMakeLists.txt
      src/main.cpp
```

The proposed behavior uses the repository's settings for `editor`. That is reasonable, but the user needs to know that the search extends above `--project`.

If the repository configuration inherits a parent, an outside configuration can influence the result again.

**Proposed text**

> The tool SHALL use the formatter settings recognized in `docs/project-interface.md`. It SHALL look from each source file up to and including the root of its Git worktree, or the project folder outside Git.
>
> Automatic lookup of settings and ignore files SHALL stop at that boundary. The tool SHALL honor inheritance within it. When it cannot honor a requested setting without taking an implicit configuration from outside, it SHALL name the setting and end with 2 before changing source files.

Document `_clang-format`, precedence when both spellings exist, and the treatment of explicit references in the project interface. Add a scenario for a project in a subfolder of a repository.

### I6. Git discovery is underspecified in hooks, archives and worktrees

**Place** — `spec.md` lines 23–49. D03, D09.

**Problem.** No repository, no Git executable and a failed Git query are different conditions under ADR-0002.

I also reproduced a relevant worktree problem in this checkout. A Git query from a subfolder normally returned the paths in that subfolder. With the worktree's `GIT_DIR` supplied explicitly, the same query returned repository-root paths instead.

**Example**

A hook runs at the repository root with `GIT_DIR` set. The selected project is `apps/editor`. An implementation changes the working directory to the project before asking Git. It can receive paths belonging to the whole repository and interpret them relative to the wrong directory.

**Proposed text**

> File discovery SHALL use the worktree that contains the selected project. Git variables inherited from a hook SHALL NOT redirect discovery to another worktree or change which folder the returned paths are relative to.
>
> Outside a repository, a request that needs folder discovery SHALL end with 2 and advise naming individual files. When Git is needed but unavailable, the status SHALL be 3 and the message SHALL say how to get Git. When Git fails to list the files reliably, the status SHALL be 1 and no source file SHALL change.
>
> A selection of individual files SHALL work without Git.

Add an archive scenario with two named files, another with `format .`, and a linked-worktree hook scenario. Define what happens when individual files and a folder are supplied together outside Git. I recommend status 2 before changes.

### I7. The set of supported filenames is undefined

**Place** — `spec.md` lines 8, 24, 48. D01. `proposal.md` line 10.

**Problem.** “Whose name says that they are C, C++ or CMake” cannot determine the result of a test or let an agent predict a selection.

**Example**

A Qt project includes `widget.hpp`, `widget.inl`, `module.cppm`, `config.h.in`, `PackageConfig.cmake.in`, `CMakeLists.txt.in` and `main.C`.

Which does `format` change? gersemi 0.30.0's own directory discovery includes the two CMake template forms.

**Proposed text**

> The tool SHALL select the file kinds listed in `docs/project-interface.md`, with the same rules for a named file and a discovered file. Its help SHALL list these kinds.

A reasonable initial table for that page is:

| Kind | Names to consider |
|---|---|
| C and C++ | `.c`, `.C`, `.cc`, `.cpp`, `.cxx`, `.h`, `.hh`, `.hpp`, `.hxx`, `.inl`, `.ipp`, `.tpp`, `.ixx`, `.cppm` |
| CMake | `CMakeLists.txt`, `CMakeLists.txt.in`, `.cmake`, `.cmake.in` |

Settle case sensitivity and templates explicitly. I would leave generated-header templates such as `.h.in` out initially unless demonstrated to work.

Mention C in the proposal as well.

### I8. Git does not distinguish owned code from vendored code

**Place** — `proposal.md` lines 5–12. `spec.md` lines 23–33, 71–73. D03, D09.

**Problem.** The reason given for D03 is false. Git knows tracking and ignore rules. A checked-in copy of an external library is still tracked, even if `.gitignore` subsequently names its directory.

**Example**

A first run in a project with a root `.clang-format` rewrites hundreds of tracked files in `third_party/`. A root `.gersemirc` similarly affects vendored CMake files. `.clang-format-ignore` protects only the C and C++ side.

**Proposed text**

> The help SHALL say that tracked files remain eligible even when Git would ignore a new file of the same name, and that this includes generated and third-party files checked into the project.
>
> It SHALL show how a project leaves out a folder for each formatter and how to preview a run.

Keep Git-based discovery. I would avoid a built-in list of directories called `vendor`, `external`, `third_party` and the like. The project can express its actual intent through the formatter settings.

Extend “Folder with settings of its own” to cover both formatters and a deeper folder with settings that enable formatting again.

### I9. The bad-settings guarantee needs an explicit order of failures

**Place** — `spec.md` lines 63–81, 99–124. D04, D06.

**Problem.** An unreadable configuration requires status 2 with no changes. A refused source requires status 1 while the others are formatted. Multiple configurations can be discovered or rejected at different times.

The words “change nothing” also conflict with installing a formatter that is needed to validate its settings.

**Example**

One hundred C++ files are valid. A file in the last folder has a malformed `.clang-format`. Meanwhile, a CMake file has a syntax error.

Can the first hundred files already have changed? Which status wins? Does the newly installed clang-format have to be removed?

There is a second issue with gersemi. A misspelled `disable_formatting` can be accepted with a warning and leave formatting enabled.

**Proposed text**

> The tool SHALL check the arguments and the applicable settings of all selected files before changing any source file. An invalid configuration, an unreadable configuration or an unsupported configuration key that the formatter reports SHALL end the command with 2. The tool SHALL name the configuration and what to correct.
>
> This rule concerns the source files of the project. Programs installed to check the settings MAY remain installed.
>
> A source-file error SHALL end the command with 1 only after the other eligible files have been given their chance to be formatted. When the tool cannot distinguish the cause of a failure, it SHALL end with 1.

A project without any selected CMake files should be able to format C++ despite an unrelated broken `.gersemirc`.

### I10. Byte preservation is missing from the replacement contract

**Place** — `spec.md` lines 35–37, 99–109. D06. `process.py` lines 424–433, 461–465.

**Problem.** The existing `ask()` helper decodes UTF-8 with replacement and normalizes newlines. That is unsuitable for obtaining replacement bytes or Git filenames.

There is also a difference between gersemi's output mode and its in-place mode. The installed gersemi implementation remembers CRLF for in-place writes and emits normalized LF on standard output.

**Example**

I passed a C++ comment containing byte `ff` and CRLF through clang-format 23.1.8. Its output preserved both. Passing that result through the equivalent of the existing text capture changed:

```text
ff 0d 0a
```

to:

```text
ef bf bd 0a
```

I also observed gersemi turn CRLF into LF on standard output and refuse invalid UTF-8 with status 123.

**Proposed text**

> The tool SHALL compare and write the formatter's result without losing bytes through decoding or newline conversion by the tool. It SHALL preserve the original line-ending convention where the formatter normally preserves it, and respect an explicit formatter setting for line endings.
>
> When a formatter refuses the encoding of a source file, the file SHALL stay unchanged. The tool SHALL name the file, explain the problem and end with 1.

Add cases for CRLF, a UTF-8 byte order mark, an invalid byte in a C++ comment, and invalid UTF-8 in a CMake file. Keep the unusual-filename test separate from file-content encoding.

### I11. Replacement failures and metadata have no complete contract

**Place** — `spec.md` lines 99–117. D06.

**Problem.** Mode 444 covers only one way a replacement can fail. Replacing a file also needs permission to change its directory and space for the replacement. An atomic replacement can break a hard-link relationship and change ownership or other metadata.

A read-only file that already has the correct content should need no write.

**Example**

`src/a.cpp` has mode 644 but its directory is read-only. Another file has the right format and mode 444. A third has two hard links.

The current requirements do not determine the results of these cases.

**Proposed text**

> A file whose content would stay the same SHALL need no write permission and SHALL remain untouched. When a required replacement cannot be completed, the original SHALL remain intact, the tool SHALL name the path and the cause, continue with other files where possible, and end with 1.
>
> A replacement SHALL retain the original permission bits. The tool SHALL refuse a replacement that would silently break a hard-link relationship or discard ownership or access permissions that it cannot preserve.

For unusual metadata, a clear refusal is appropriate under `docs/goal.md`. Add tests for an unwritable parent directory and a correctly formatted read-only file.

## 3. Further important findings

### I12. The Qt formatting promise exceeds what definitions can provide

**Place** — `spec.md` lines 142–147. D11. ADR-0004.

**Problem.** A definition tells gersemi how to interpret arguments. The layout still depends on line length, list expansion, the call, comments and the version of gersemi.

“The CMake commands of Qt” also covers a changing set of commands, aliases and signatures across Qt versions and modules. The command promises to work without Qt, so it cannot know every project's actual Qt command set.

**Example**

A `.gersemirc` sets a line length of 160. A short `qt_add_qml_module()` call fits on one line. The current requirement demands a separate line for each keyword anyway.

A project can also define only `my_add_plugin()`. Under D11 this suppresses all supplied Qt definitions, including those unrelated to the project's definition.

**Proposed text**

> For the Qt commands listed in `docs/project-interface.md`, the tool SHALL supply definitions that let gersemi recognize their arguments. The layout SHALL follow the project's settings.
>
> When the applicable `.gersemirc` supplies definitions of its own, the tool SHALL leave their choice to the project. The help SHALL explain that this replaces the supplied definitions.

Keep the long-call scenario, but specify the formatting settings and the supported command signature. Add a scenario where a definition supplied by the project wins.

Start with a small, verified set of common Qt commands. Keep the changing command information in the data required by ADR-0004. A promise to cover all Qt commands would be expensive to maintain.

### I13. Unknown CMake calls do change

**Place** — `spec.md` lines 142–151. D12.

**Problem.** The requirement and the decision say the call stays as the author wrote it. I reproduced a counterexample with gersemi 0.30.0.

**Example**

Input:

```cmake
if(TRUE)
   My_Add_Plugin( A    B )
endif()
```

Output:

```cmake
if(TRUE)
    my_add_plugin( A    B )
endif()
```

The status was 0. The command name changed case and the indentation changed. The spacing of the arguments was retained.

With `--no-warn-about-unknown-commands`, the result was the same and there was no warning. `.gersemirc` supports the corresponding setting.

**Proposed text**

> When gersemi reports an unknown command, the tool SHALL give a notice naming the command and explaining how `definitions` in `.gersemirc` can help. This warning alone SHALL NOT make the run fail.
>
> The formatting of such calls SHALL follow gersemi's behavior. The tool SHALL respect the project's setting for warnings about unknown commands.

Group repeated warnings by command and give a bounded number of locations. A project with hundreds of the same calls should receive one useful explanation.

### I14. The result, the failure line and the dry-run status can disagree

**Place** — `spec.md` lines 99–140. `cli` lines 129–133, 165–179. ADR-0002.

**Problem.** The specification asks for counts at the end and, in several scenarios, a last line naming a file. It rarely says what the user should do next.

A real run's file errors return 1, while the common dry-run rule requires 0 unless arguments or settings are visibly wrong. The result requirement does not resolve that difference.

**Example**

One CMake file is malformed, one C++ file is write-protected, and two other files can change.

A script needs to know which changes succeeded, whether the preview is complete, and whether `--dry-run` is a formatting check.

**Proposed text**

> A real run SHALL list only files it successfully replaced. It SHALL report, for each formatter used, the numbers examined, changed, left out and failed. A dry run SHALL distinguish proposed changes from changes made and results it could not determine.
>
> When a run fails, the counts SHALL precede the final error line required by `cli`. That line SHALL name the cause, the affected file or the first file and the number of others, and the correction or command that helps.
>
> Dry-run exit statuses SHALL follow `cli`, including when a formatter cannot process a source file. The tool SHALL report such a failure and say that the preview is incomplete.

For example:

```text
devflow4qt: gersemi could not format cmake/a.cmake. Correct the syntax and run devflow4qt format cmake/a.cmake again.
```

An offered command must preserve `--project` and the caller's path interpretation when applicable.

### I15. Pinned formatter versions can lack required behavior

**Place** — `proposal.md` lines 10, 28. `spec.md` lines 8–9, 83–93, 142–151. ADR-0006.

**Problem.** The tool must respect project versions. The proposed behavior was investigated with particular recent versions and may be unavailable in older ones.

I confirmed that clang-format 23.1.8 accepts `--list-ignored`, while 18.1.3 rejects it. This is one concrete example of a difference that matters to the design.

There is also an existing integration hazard. `programs.py` lines 311–315 look for metadata using the package name. The cached clang-format wheel has a `clang_format-23.1.8.dist-info` directory. The glob `clang-format-*.dist-info` found nothing. This matters when the version must be discovered after uv selects it using markers.

**Example**

A project's `uv.lock` selects an older clang-format for the current computer. The tool must decide whether it can honor its ignore file and other requirements with this version.

**Proposed text**

> When a formatter version selected by the project cannot perform a required operation safely, the tool SHALL end with 2 before changing source files. It SHALL name the selected version, where the choice came from, and the version or project setting that would help.

Add a project-version scenario specific to formatting behavior. Include a lock with platform-dependent version choices in the later implementation tests.

The actual version-selection mechanism already belongs to `cli` and ADR-0006.

### I16. Formatting success is too strong a statement

**Place** — `spec.md` lines 8–17, 119–124. D10.

**Problem.** “Every file ... is formatted afterwards” and “Second run” imply that a single successful invocation proves a stable result. They also leave unclear what counts as success when the formatter accepts incomplete source.

**Example**

I gave clang-format 23.1.8 two unsorted includes followed by:

```cpp
int main( {
```

It sorted the includes and returned 0. With `--fail-on-incomplete-format` it returned 1 while still producing formatted output.

Applying the latter output would violate the requirement about refused files. A successful formatter invocation also does not prove syntactic validity.

**Proposed text**

> A real run SHALL end with 0 when every eligible file has been processed successfully and every required replacement has succeeded. A formatter's nonzero status SHALL prevent replacement of the affected file, even when the formatter produced output.
>
> Formatting SHALL NOT claim to check the correctness of the source.

Decide explicitly whether to request clang-format's incomplete-format failure behavior when supported. I favor doing so, with an explanation for the user. It still cannot serve as a syntax check.

Keep “Second run” as a scenario using a specified ordinary sample, unchanged settings and unchanged program versions. I found no counterexample to idempotence in the small samples I tried. They do not establish it for arbitrary project settings.

## 4. Minor findings

### M1. Duplicate selections and output order are unspecified

**Place** — `spec.md` lines 47–57, 126–132.

**Example**

```sh
devflow4qt format src src/a.cpp ./src/a.cpp
```

Repeated selection can inflate the counts or cause two workers to report a concurrent change.

**Proposed text**

> Each selected path SHALL be processed and counted once. The result SHALL list paths in a stable order, independent of how many formatter processes finish together.

This will also make dry-run comparisons easier for agents.

### M2. Some scenarios lack their necessary starting state

**Place** — `spec.md` lines 15–21, 35–41, 67–81, 91–97, 130–151.

**Example**

“Second run” does not establish that the first run succeeded or that the inputs remained unchanged. “Unusual names” promises no other file is formatted without saying that all other files are already formatted or excluded.

**Proposed text**

State the relevant conditions in each scenario. For example:

> **WHEN** formatting a project with both formatters has succeeded, its files and settings are unchanged, and the same command runs again
> **THEN** no source file is replaced, standard output is empty, and the exit status is 0.

Use a common introductory assumption for ordinary configured projects if this avoids repetitive setup.

### M3. The number of workers is a design decision

**Place** — `decisions.md` D13.

**Example**

A project has 1,000 CMake files. At the supplied startup timings, starting gersemi once per file costs 100–200 seconds of process startup before accounting for concurrency. The measured clang-format time for one bulk process does not establish the performance of this workload.

**Proposed text**

> `format` has no option for the number of jobs. The design will compare ways of handling many files without losing the association between each input and its result.

Move the eight-worker limit to the design and measure it there. The common `--jobs` requirement is limited to commands that build or test.

## 5. Exit statuses I would approve

This table brings the proposed corrections together. The existing common statuses remain authoritative.

| Situation | Real run | Dry run | What the output should tell the user |
|---|---:|---:|---|
| Eligible files processed successfully, including changes | 0 | 0 | Changed or proposed paths and counts |
| Named selection entirely excluded or unsupported | 0 | 0 | Nothing processed and why |
| Whole project has supported files but no applicable settings | 2 | 2 | Which settings enable formatting |
| Invalid path or project selection | 2 | 2 | Which path to correct |
| Folder discovery requested outside Git | 2 | 2 | Name individual files |
| Git required but unavailable | 3 | 0 | How to install Git, preview incomplete |
| Git fails during discovery | 1 | 0 unless a known argument or setting is wrong | Git's failure and how to retry |
| Invalid applicable settings | 2 | 2 when detectable | Which setting to correct |
| Required formatter unavailable locally | Install it | 0 | Installation command and unresolved preview |
| Required uv unavailable | 3 | 0 | How to get uv |
| Formatter installation fails | 1 | No installation | Installer diagnostic and remedy |
| Source refused, unreadable or unsafe to replace | 1 | 0 | Which file failed and why |
| Concurrent change detected | 1 | 0 if discovered during preview | Save and retry |
| Unknown CMake command warning alone | 0 | 0 | How to supply definitions |
| Ctrl-C or termination handled by the tool | 1 | 1 | Common stopping rules |

For a forced kill that the tool cannot handle, test the completeness of files. The tool cannot choose its own exit status or print a final message after `SIGKILL`.

## 6. Daily use and `--help`

These are the cases I would use when assessing the command with someone who has seen only its help.

| Daily case | Likely surprise | What the help should establish |
|---|---|---|
| First run on a whole project | Automatic installations, untracked files, tracked generated sources and third-party code | Scope, installation, settings, preview limitations |
| pre-commit or prek | The command works on files on disk and can succeed after changing them | It does not stage files or select the staged portions itself. The hook runner manages that workflow |
| Changed files from Git | Empty input formats everything, deletions fail, names split | Safe example with `-z`, `-0`, `-r`, `--` and deletion filtering |
| `third_party/` | Tracked dependencies are included | How to exclude files for both formatters |
| Only `.clang-format` | CMake is omitted | No gersemi installation, notice, status 0 |
| No settings | No built-in style is applied | What enables a formatter and when status 2 applies |
| Project in a larger repository | A parent configuration can apply | Project root limits files, worktree root limits lookup |
| Linked worktree | Git's administrative directory can be elsewhere | The current worktree determines selection |
| Archive without Git | `format .` still asks for folder discovery | Give individual files |
| Editor with an open file | Atomic replacement changes the directory entry and can conflict with a save | Save first, inspect or reload afterwards |
| QML-only change | Running a Qt development command leaves QML unchanged | QML is currently unsupported |
| CI using `--dry-run` | Status 0 can mean changes are needed or a preview was incomplete | Dry run is for preview. `check` will provide the check result |

One particularly useful example for a monorepo hook would be:

```sh
devflow4qt format --project apps/editor -- apps/editor/src/main.cpp
```

It demonstrates that `--project` selects the project while the argument remains relative to the caller's current directory, as `cli` requires.

## 7. Review of every decision

| Decision | Recommendation | Reason in the order of `docs/goal.md` |
|---|---|---|
| D01 | **Keep**, define filenames | C, C++ and CMake cover the intended daily work. Exact names make selection predictable. |
| D02 | **Keep** | The supplied evidence of pragma loss, encoding changes and Qt-dependent results settles this in favor of safety and reproducibility. |
| D03 | **Keep with corrections** | Git provides familiar discovery and avoids maintaining exclusion heuristics. Remove the claim that it knows who owns the code. |
| D04 | **Keep with corrections** | Honor the owner's settings requirement. Bound implicit lookup, recognize native configuration names and settle inheritance. |
| D05 | **Revise** | Preserve a useful error for an unconfigured whole project. Give hooks a predictable no-op for an inapplicable named batch. |
| D06 | **Keep and strengthen** | Controlled replacement is justified by the observed destructive behavior of both in-place modes. Specify empty output, bytes, permission failures and concurrent saves. |
| D07 | **Revise** | Silent internal queries are reasonable. Visible diagnostics require reproducible commands. Program paths alone do not explain how to reproduce the operation. |
| D08 | **Revise** | Paths on standard output and counts on standard error are useful. Add an unambiguous machine representation and remove the staging claim. |
| D09 | **Revise** | Distinguish missing paths, Git ignores, formatter ignores, links and foreign repositories. Keep status 2 for a genuine misspelling. |
| D10 | **Keep** | A successful change is success. A separate future `check` command keeps the interface simple. Clarify the limits of previews. |
| D11 | **Keep a smaller promise** | A verified set of supplied definitions adds Qt-specific value without requiring Qt. Respect project definitions and formatter layout settings. |
| D12 | **Keep the status, correct the explanation** | A warning is useful and the remaining work can succeed. The underlying formatter can still change casing and indentation. |
| D13 | **Keep the interface decision** | No demonstrated need for a jobs option. Measure concurrency and startup cost during design. |
| D14 | **Keep the deferral** | ADR-0006 already provides the mechanism for choosing formatter versions. Detecting every way a project pins the tool adds unrelated work. `--verbose` should already explain the actual choices. |

### D02 in particular

I would resist adding an opt-in QML mode to this change. The risk of losing source content has higher priority than completeness. It would also introduce a Qt-selection problem into a command that otherwise needs no Qt.

Record the conditions for reconsidering QML in `docs/todo.md` — a reproducible version choice, safe output capture, demonstrated preservation of pragmas and encoding, and a reliable preview.

### D11 in particular

A small file of command definitions is a sound approach if its coverage is explicitly limited. The intended advantage is recognition of Qt arguments. The project still gets to choose line lengths and formatting behavior.

The important acceptance case is a project with its own definitions. Passing replacement definitions on the command line must never silently discard those of the project.

## 8. What can go

I would remove or consolidate the following.

| Place | Recommendation |
|---|---|
| `proposal.md` line 28 | Move the reference to `programs.py` into design. Keep the external-program and installation impact. |
| `spec.md` lines 15–17 | Keep the useful no-rewrite behavior, test it as a second invocation of the ordinary sample. |
| `spec.md` lines 19–21 and 87–89 | Combine “Only C++” and “Kind without settings”. Together they establish installation, selection, notice and status. |
| `spec.md` lines 35–37 | Keep unusual names. Replace the unsupported assertion about every other file with a precise selection or expected set. |
| `spec.md` lines 67–69 and 75–77 | Combine if desired. A project without settings but with an outside configuration can demonstrate both the boundary and the missing-settings error. |
| `spec.md` lines 127–140 | Keep the formatting-specific preview behavior. Refer to `cli` for installation commands, allowed side effects and common dry-run statuses. |
| `spec.md` lines 142–147 | Remove the universal keyword-per-line promise. Keep a concrete sample showing the benefit of definitions. |
| D07 | Remove the repeated `--verbose` path and version promise. `cli` already requires it. |
| D08 | Remove the `xargs git add` justification. |
| D13 | Move the processor count and limit of eight into design. |
| D14 | Keep the deferral in the decisions record and the idea in `docs/todo.md`. No format requirement is necessary. |

I would retain the interruption, permissions, concurrent editing, broken settings, mixed success and archive scenarios. These expose genuine differences from running native formatters directly.

## 9. Evidence and limits of this review

### What I tried

All experiments were read-only. I used existing installations, standard input, pipes, read-only Git queries and source inspection. Python bytecode writing and gersemi caching were disabled for the formatter probes.

| Experiment | Result |
|---|---|
| GNU `xargs` 4.9.0 with empty input | Invoked its command once. `-r` prevented the invocation. |
| GNU `xargs` with spaces, newlines and dash-prefixed names | Ordinary splitting lost argument boundaries. NUL separation retained them. |
| GNU `xargs` with a failing child | Child status 2 became 123. Further batches could run. |
| Git 2.43.0 in this linked worktree | Supplying `GIT_DIR` altered subfolder discovery and returned repository-root paths in the tested invocation. |
| Git pathspec containing `[f]` | Matched an existing path containing `f`. Literal pathspec handling did not. |
| gersemi 0.30.0 with formatting disabled | Status 0 and empty output for nonempty input. |
| gersemi with an unknown mixed-case command | Changed case and indentation, warned and returned 0. Warning suppression removed the warning. |
| gersemi with CRLF, BOM and invalid UTF-8 | Standard output used LF, retained the tested BOM, and rejected invalid UTF-8 with 123. |
| clang-format 23.1.8 with CRLF and a non-UTF-8 comment byte | Preserved those bytes. Equivalent text decoding with replacement lost them. |
| clang-format with incomplete syntax | Changed include order and returned 0. Requesting failure on incomplete formatting produced status 1 with output still present. |
| clang-format 18.1.3 and 23.1.8 | Different support for `--list-ignored`. |
| clang-format repeated formatting on small samples | No instability observed in the samples tried. |
| Installed clang-format wheel metadata | The directory spelling uses `clang_format`, which the current hyphenated metadata glob misses. |

I also read all requested project documents and sources, the development guide, ADR-0004, the existing output helpers and common test rules, and relevant parts of the installed gersemi source.

### What I reasoned through

The race during replacement, hard links, unwritable directories, hook staging, overlapping selections, mixed configuration failures, nested repositories, outside configuration inheritance and executable formatter extensions were assessed without making filesystem changes.

I relied on the supplied experiments for QML behavior, destructive in-place formatting, formatter performance, actual ignore-file behavior and the comparison of Qt definition sources. I did not repeat those destructive or file-creating experiments.

There is no implementation of `format` to exercise. I did not run the project test suite or create sample projects.

## Conclusion

I would approve the **scope** of the change now, including postponing QML and the separate formatting check. I would withhold approval of the **requirements** until the five critical findings are settled, the stream and exit-status rules are consistent with `cli`, and the promises about Qt definitions and unknown CMake commands are narrowed to behavior the formatters actually provide.

The most valuable design choice is D06. Keeping control over replacement gives `devflow4qt` a clear reason to exist beyond starting two formatter commands. The requirements should make the limits and guarantees of that control precise.
