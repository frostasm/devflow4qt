---
reviewer: codex:gpt-6.3-astra:high
date: '2026-12-27'
commits: 1b63c441a2ff41ae6dc5415e9359d9de0d1f44c2
---

# Review of the design and tasks of `devflow4qt format`

**Verdict — revise the design before implementation.** The division into source selection, formatting and replacement is sound. I found four critical problems that can lead to changes the user did not request or to loss of file content. Most can be corrected without changing the approved requirements.

I started at **17:18:48 UTC**. This was a read-only review. I changed no files, created no commits and made no changes to Git state.

References to D01–D19 are to the decisions of change `0006-format`. Line numbers below refer to its `design.md` and `tasks.md` unless another file is named.

## 1. Critical findings

### C1. An empty list can format the whole project

**Place** — Design §1, tasks 2.2 and 4.1, `src/devflow4qt/cli.py:250–296`.

**Problem.** The existing `_divided()` removes `--` and returns the words behind it. `_run()` combines those words with the other positional arguments. The command cannot subsequently distinguish an absent separator from a separator followed by nothing.

**Example.** These two invocations would reach the handler with the same list of names.

```sh
devflow4qt format
devflow4qt format --
```

The first must format the project. The second must format nothing. This is precisely the protection introduced by D15 for an empty invocation from `xargs`.

**Proposed change.** Preserve the presence of `--` as a separate boolean in the parsed arguments. Decide whether the whole project was requested before selecting files. Test the two invocations through the actual CLI, including `--dry-run`, `--verbose` and an explicit empty string as a path.

Add an early task for registering `format` in `cli.py`. This cannot be implemented entirely in `sources.py`.

**Evidence.** Inspected the existing parser.

### C2. Retrying a failed batch can turn a damaged copy into an accepted result

**Place** — Design §4, lines 63–66, task 3.3.

**Problem.** The design divides a failed batch and tries its files again, including copies that the preceding invocation has already changed. This assumes that every failed formatter invocation leaves each copy either intact or correctly formatted.

That assumption does not hold for write failures. gersemi 0.30.0 uses `std::fs::write` for an in-place rewrite. A failed write can leave a truncated file. Rejecting an empty result catches only one possible length of a truncated file.

**Example.** A CMake file contains 100 complete commands. The temporary filesystem fills while gersemi is writing it. The copy now contains 30 complete commands. A retry accepts those 30 commands. The proposed replacement algorithm can then replace the original with that result.

A second problem is that applying a formatter twice is not necessarily equivalent to applying it once.

**Proposed change.**

> Every attempt starts with copies of the original bytes. A failed attempt supplies no result for replacement. Restore the original input before retrying a file. Distinguish a refusal of a source from a failure of the process, its settings or the temporary filesystem.

Stop dividing a batch on a known installation, configuration or system failure. A timeout or a killed process must not be treated as a collection of syntax errors.

Add a fault test in which the formatter writes a nonempty, syntactically valid prefix and then fails.

**Evidence.** Inspected gersemi's `rust-backend/runner.rs`, including `write_code()` and `rewrite_in_place()`. The full-disk example is reasoned through.

### C3. A tracked name can lead through a directory link outside the project

**Place** — Design §2, lines 39–42, §6, tasks 2.1 and 1.4.

**Problem.** The design describes resolution of named paths and checking whether a file is regular. It does not give the equivalent rule for every component of paths returned by Git. `O_NOFOLLOW` on the final component alone does not protect the directories leading to it.

**Example.** Git tracks `src/a.cpp`. On disk, `src` has been replaced with a symbolic link to another checkout. `git ls-files --cached` can still return `src/a.cpp`. The final component is a regular file. Both reading it and making a temporary file alongside it can operate in the other checkout.

There is also a smaller version of this problem when an argument ends in `..`. Resolving only its parent and appending the final `..` does not give a canonical path for a containment test.

**Proposed change.**

- Resolve the project and repository roots once.
- For Git results, reject links in the route from the project to the candidate. Check for nested repositories on that route too.
- For explicit arguments, follow directory links as D09 requires, canonicalize `.` and `..`, and apply the boundary rules to the resulting location. Leave a final symbolic link out.
- Use the verified parent directory for opening, staging and replacing a file. On Linux, directory descriptors and the `dir_fd` arguments of the standard library make this possible.

Test a tracked directory replaced with a link, a project reached through a link, a link back into the project and a final `..`.

**Evidence.** Inspected the path-handling code and reasoned through the filesystem operations.

### C4. The mirror can contain files that a later run takes for sources

**Place** — Design §4 and Risks, lines 56–68 and 107, task 3.1.

**Problem.** The design does not specify where a temporary folder is allowed to be. Python can select a folder given by `TMPDIR`, including one inside the project. Its search for a usable temporary directory can also reach the current directory.

**Example.** A developer sets `TMPDIR` to a folder in the checkout to avoid a small memory-backed `/tmp`. The first run makes a mirror containing `.cpp` and `.cmake` files. A simultaneous run discovers those files through `git ls-files --others`. After `SIGKILL`, a later run can discover them too.

A project with `definitions: [.]` can also discover the temporary CMake files while looking for definitions.

**Proposed change.** Require a private, unique temporary directory outside the worktree, or outside the project for an archive. Check its actual location after resolving links. If no suitable place is available, give a clear failure before formatting.

State separately what happens after a handled signal and after `SIGKILL`. The latter can leave the mirror behind. Its invisibility to future source selection must follow from its location.

**Evidence.** Reasoned through temporary-directory selection, Git discovery and gersemi's directory traversal.

## 2. The mirror and the formatters

### I1. One clang-format probe cannot decide whether a group is enabled

**Severity** — Important
**Place** — Design §3, line 49, task 3.1.

**Problem.** A settings file can contain several language sections. Trying `x.c` only when `x.cpp` fails misses valid differences between the sections.

**Example.**

```yaml
---
Language: Cpp
DisableFormat: true
---
Language: C
DisableFormat: false
```

I supplied this configuration to clang-format 23.1.8 through a pipe. The dump for `example.cpp` reported `true`, and the dump for `example.c` reported `false`. The design would leave the whole group out.

Headers can also require language detection that a synthetic `x.cpp` does not exercise.

**Proposed change.** Validate the settings for the languages actually encountered. Do not use one successful dump to disable the whole group. Let clang-format decide the formatting of individual files wherever possible. Account separately for disabled files when producing notices.

**Evidence.** Reproduced with the specified clang-format version.

### I2. An absolute path in a mirror is a different absolute path

**Severity** — Important
**Place** — Design §4, lines 56–65, task 3.1.

**Problem.** Reproducing the directory hierarchy below a temporary root preserves relative relationships. It changes absolute paths. clang-format supports absolute patterns in `.clang-format-ignore`.

The design also protects against an ignore file above the mirror but does not give equivalent protection against a style file above it when inheritance continues past the copied hierarchy.

**Example.** A project at `/work/app` has an ignore pattern `/work/app/src/table.cpp`. The copy is at `/tmp/run/work/app/src/table.cpp`. A pattern that names the original absolute path no longer names the copy.

A linked `.clang-format` can also point to settings outside the copied hierarchy. Copying the link itself can break it. A relative link can acquire a different target.

**Proposed change.**

- Ask `--list-ignored` about the **original paths** and exclude those files before formatting.
- For versions lacking that option, establish a tested alternative that can identify ignored files. The notice at line 65 alone does not fulfil *Ignored by clang-format*.
- Read linked settings through their original location and materialize their contents at the discovery location if a mirror is retained.
- Test inheritance beyond the repository root, including when the temporary directory's ancestors have their own style files.
- Never silently omit an unreadable settings or ignore file.

Use a separate query for names containing line breaks if the formatter's listing has no unambiguous separator.

**Evidence.** Confirmed that 23.1.8 supports `--list-ignored` and 18.1.3 rejects it. The mirror examples are reasoned through.

### I3. A mirror needs explicit protection against collisions and resource exhaustion

**Severity** — Important
**Place** — Design §4, lines 56 and 70, Risks, line 107, tasks 3.1–3.3.

**Problem.** The assumption that the mirror needs as much space as the sources omits simultaneous copies in memory, the formatter's working space, replacement files and filesystem overhead.

There are also limits other than available disk space.

| Example | Consequence |
|---|---|
| `A.cpp` and `a.cpp` on a case-sensitive source filesystem, with a case-insensitive temporary filesystem | One copy can overwrite the other |
| A usable original path close to the system pathname limit | Adding the mirror prefix can make it unusable |
| A large repository on a small memory-backed `/tmp` | The command can exhaust memory before reaching replacement |
| Thousands of CMake files or definitions | gersemi can exceed the argument limit too |
| A large environment | Even a batch below 100,000 bytes of names can exceed the remaining argument space |

**Proposed change.** Create copies exclusively, detect aliases, and give an explicit failure if two source names cannot be represented independently. Preserve filename bytes. Bound batches by both total input size and encoded argument size for both programs. Reduce a batch on `E2BIG`.

Avoid retaining all original contents and all formatted contents in memory simultaneously. Use bounded reads and store successful results in private temporary storage until the global settings check is complete.

Make the timeout for formatter batches explicit. `process.ask()` currently defaults to 60 seconds.

**Evidence.** Inspected `process.py` and reasoned through the filesystem and argument limits.

### I4. A diagnostic command must survive removal of the mirror

**Severity** — Important
**Place** — Design §4, lines 63–64, §7 and §8, tasks 3.3 and 4.4.

**Problem.** Running `--check` on an original CMake file does not establish that the printed command is reproducible. The command may still name a temporary JSON configuration, generated Qt definitions or the temporary working directory. Running gersemi directly on the project can also rediscover settings that the tool deliberately excluded.

**Example.** A syntax error is reported using `--config /tmp/run/settings.json` and `--definitions /tmp/run/qt.cmake`. The command fails differently as soon as the temporary directory is removed.

There are also mirror failures, such as a failed write, that `--check` on the original cannot reproduce.

**Proposed change.** Specify two distinct cases.

1. For a source refusal, produce a read-only diagnostic invocation that works after cleanup, from the project directory, with the correct program and applicable settings. Test it by actually pasting it after cleanup.
2. For a failure of the mirror, process or replacement, report the actual operation and its system error. Do not present a successful check as a reproduction of that failure.

Map temporary configuration names back to their original settings files in diagnostics. Recognize warnings separately from source refusals, and deduplicate them across retries.

**Evidence.** Inspected `Command.text()`, `Output.failure()` and the formatter invocation design. Reproduced gersemi's status 123 for an unbalanced parenthesis on stdin.

## 3. Replacing a file

### I5. The final comparison is too early

**Severity** — Important
**Place** — Design §6, lines 81–88, tasks 1.4 and 4.3.

**Problem.** The design accepts the unavoidable gap between checking and replacing a file. It unnecessarily extends that gap over the entire write and metadata setup of the replacement.

**Example.** A large formatted file takes several seconds to write. An editor saves the original during those seconds. The proposed `os.replace()` overwrites the editor's version.

Two format runs can likewise both validate the same original before either has prepared its replacement.

**Proposed order.**

1. Read the original through an open descriptor. Check that it is regular and that its identity and relevant metadata remain stable during the read.
2. Compare the formatter's result with those original bytes. Stop here for unchanged files.
3. Check eligibility for replacement.
4. Create the private temporary file exclusively in the verified parent directory. Write and close or flush it successfully. Apply and verify its metadata.
5. Immediately before replacement, reopen or recheck the original and its directory entry. Compare identity, contents, link count and metadata with the snapshot.
6. Replace using the same parent directory descriptor. Print the result after success.
7. Remove an uninstalled temporary file in `finally`.

Include modification and change times at nanosecond resolution as additional evidence of change. Do not use them as the only comparison.

A second run should normally find that the original inode has changed and refuse its stale result. A short advisory lock around final validation and replacement can serialize cooperating runs if necessary. A lock for the whole formatting run seems unnecessary.

**Evidence.** Reasoned through the order of operations and the existing signal-handling mechanism.

### I6. Permissions require more than copying the old mode and extended attributes

**Severity** — Important
**Place** — Design §6, lines 83–85, task 1.4.

**Problem.** Several operations on metadata affect earlier operations. A new file can also inherit metadata that the original did not have.

**Examples.**

- A directory has a default POSIX ACL and the original file has no extended access ACL. A replacement can inherit one.
- Ownership changes can clear special mode bits. Changing the mode can alter the ACL mask.
- A file with mode `0444` can appear writable to a process running as root.
- A filesystem may lack extended attributes altogether.
- The file can be writable while its parent directory prevents creation or replacement.

**Proposed change.**

- Check the file's write bits as well as effective write access. Explicitly test the promised `0444` behavior under `sudo`.
- Check the parent's write and search permissions. Treat actual create and rename failures as authoritative.
- Start with a private temporary file. Finish writing before applying ownership and permissions. Verify the resulting owner, group, mode and access ACL.
- Account for inherited ACLs that must be removed. Distinguish absence of attribute support from a failure to read or preserve existing attributes.
- Define which additional attributes must survive replacement. Refuse a changed file when required metadata cannot be preserved. In particular, do not blindly restore privileged execution attributes to new content.

Keep the refusal of hard links. It is cheap and justified.

**Evidence.** Reasoned through Linux metadata and permission semantics. I did not create ACLs, change ownership or run as root.

### I7. The dry run skips checks that it needs

**Severity** — Important
**Place** — Design §1, line 35, §6, tasks 1.4 and 4.4.

**Problem.** Omitting replacement step 6 also omits its eligibility checks.

**Example.** `a.cpp` would change but has mode `0444`, and `b.cpp` would change and is writable. The proposed preview can print both. The real run replaces only `b.cpp`.

**Proposed change.** Split replacement into a shared, read-only eligibility check and the actual write. Run the first for each changed file in both modes. A preview excludes known failures from its result, reports them on standard error and ends with 0.

Name whatever cannot be checked without attempting a write, such as free space at the moment of replacement or the success of a metadata operation.

**Evidence.** Direct consequence of the proposed order.

### I8. Signals need checks outside the replacement loop

**Severity** — Important
**Place** — Design §§1, 4 and 6, tasks 1.5 and 4.3.

**Problem.** The existing signal handler records requests without raising immediately. A long copy, comparison or traversal can therefore continue until the next explicit check.

**Example.** SIGTERM arrives during the copying of several gigabytes of input. No formatter is running, so there is no subprocess call to observe the request.

**Proposed change.** Use `stop_if_asked()` between files, between bounded portions of long copies, before starting a batch and before entering each replacement. Once replacement has begun, complete or abandon that file safely, clean up and then honour the request.

Keep the decision to omit `fsync()` for the stated guarantee against process termination. Power-loss durability is a different guarantee.

Add interruption tests during preparation, writing, metadata setup, the last comparison, immediately after rename and during cleanup. Include `SIGKILL` separately.

**Evidence.** Inspected `process.stop_by_signals()`, `_Request` and `output.write()`. No signals were sent.

## 4. The settings of gersemi

### I9. Removing `definitions` can hide invalid project settings

**Severity** — Important
**Place** — Design §§3–4, lines 50 and 62, task 3.2.

**Problem.** The proposal removes the project's `definitions` before asking gersemi to validate the settings. Without another equivalent check, the tool can turn an invalid configuration into a valid one.

I inspected gersemi 0.30.0's `configuration.py` and exercised its configuration loader with inputs held in memory.

| Setting | Observed behavior |
|---|---|
| Empty configuration | Accepted |
| `definitions: [src/devflow4qt/data]` | Resolved to the existing directory |
| `definitions: [src/**/*.cmake]` | Missing path error |
| `definitions: [~/foo.cmake]` | Missing path error |
| `definitions: [./absent]` | Status 1 |
| `definitions: null` | Status 1 without an override, 0 with a command-line definition |
| `disable_formatting: "false"` | Status 1 |
| `disable_formating: true` | Warning, status 0 |

**Proposed change.** Preserve gersemi's path semantics.

- Use its installed PyYAML and `safe_load`, with the same UTF-8 reading rules.
- Resolve relative definitions from the directory in which the settings file was discovered. Pay particular attention to a `.gersemirc` that is itself a symbolic link.
- Do not expand globs, `~` or environment variables. Version 0.30.0 treats these as literal paths.
- Preserve actual directory arguments so that gersemi performs its own discovery and applies its ignore rules.
- Validate missing paths and malformed values before replacing or removing the setting.
- Pass through unfamiliar configuration keys to the selected formatter version. Avoid a fixed list of currently known keys in `devflow4qt`.
- Convert parsing and serialization errors into a settings error naming the original file.

Test an empty configuration, a linked configuration, a directory containing ignored definitions and a newer version's additional setting.

### I10. The empty-input check needs a precise invocation and interpretation

**Severity** — Important
**Place** — Design §3, line 50, §5, line 77, tasks 3.2 and 3.4.

**Problem.** Empty stdin and no source arguments are different operations. An exit status of 0 does not establish that the settings are valid under D19.

**Example.** I ran gersemi with an in-memory configuration containing `disable_formating: true`. With `-- -` and empty stdin it warned and returned 0. Without a source argument it returned 0 without the warning.

The Rust implementation returns immediately when the list of sources is empty.

**Proposed change.**

> Validate each applicable configuration with an explicit stdin source, `-- -`, and empty input. Interpret unsupported-setting diagnostics as status 2 even when gersemi exits successfully. Handle duplicate-definition diagnostics separately.

Do not use `--warnings-as-errors` indiscriminately. It also covers warnings that the requirements allow.

Do not skip validation merely because `disable_formatting` has a truthy YAML value. Validate its type first. Keep the early exclusion of configurations that would execute extensions, including in a dry run.

**Evidence.** Reproduced with gersemi 0.30.0 and inspected `rust-backend/app.rs`.

### I11. The Qt definition merge can be simpler

**Severity** — Important
**Place** — Design §§4–5, tasks 3.2 and 3.4.

**Problem.** The design introduces two ways of supplying settings to gersemi and a potentially long list of command-line arguments. The generated definitions also have to be particular to each settings group.

**Example.** `app/.gersemirc` defines `qt_add_qml_module` itself. `examples/.gersemirc` does not. Removing the tool's definition globally after checking `app` would leave `examples` without it.

**Proposed change.** Put the absolute paths of the project's definitions and the generated Qt definition file together in the temporary JSON configuration. Omit `extensions`. Use the result through `--config`, without a separate `--definitions` argument.

Run the conflict probe per settings group. Remove only the tool's conflicting commands for that group, regenerate its definition file and validate the result. Preserve genuine conflicts between two project definitions as diagnostics of the project.

**Evidence.** I supplied JSON with absolute definition paths through an in-memory configuration reader to gersemi 0.30.0. It loaded an installed Qt definition and formatted a call. With two existing copies of `CMakePackageConfigHelpers.cmake`, it reported both conflicting commands on empty stdin. This also worked with unknown-command warnings disabled.

This experiment did not exercise a generated Qt stub or an older gersemi release. Add both to the compatibility tests.

### I12. `--no-cache` does not prevent creation of a cache directory

**Severity** — Important
**Place** — Design §8, lines 100–101, task 4.4.

**Problem.** In gersemi 0.30.0, `ControlConfiguration.cache_dir` evaluates `default_cache_dir()` when the configuration module is loaded. The Rust implementation of `user_cache_dir()` calls `create_dir_all()`. The later `--no-cache` option prevents use of the database but does not prevent this earlier operation.

**Example.** On a computer where gersemi is installed and has never been started, a preview can create a gersemi cache directory in the user's home folder.

**Proposed change.** Give the gersemi process a temporary `XDG_CACHE_HOME` from its first invocation, including validation and diagnostic invocations. Retain `--no-cache`. Test a dry run with an initially absent gersemi cache.

**Evidence.** Inspected gersemi's `configuration.py:296–297` and `rust-backend/backend.rs:76–84`. The existing cache directory on this computer predates this review.

## 5. Git, paths and the installed programs

### I13. The Git questions need exact selection and error rules

**Severity** — Important
**Place** — Design §2, lines 39–43, tasks 2.1–2.3.

The two questions for tracked and untracked files are justified. I would keep them.

The missing details concern interpreting their answers.

**Examples.**

- `git ls-tree -z HEAD` without a path specification or recursion lists only the current level. Its records also include mode, object type and object ID.
- In a repository with no first commit, `HEAD` cannot answer the question about a misspelled name.
- An index query for a directory can return descendants when checking a missing path.
- A named tracked file under `CMakeCache.txt` still counts. An explicitly named untracked file there counts too.
- A project that is itself a submodule has a `.git` file at its root. It must be allowed to format its own sources.

**Proposed change.**

Specify the following operations explicitly.

```sh
git --literal-pathspecs ls-files -z --cached --deduplicate -- PATH...
git --literal-pathspecs ls-files -z --others --exclude-standard -- PATH...
git --literal-pathspecs ls-tree -z --name-only HEAD -- PATH...
```

Use exact comparisons of NUL-separated names for a missing path. Check the index first. Handle an unborn branch as an absent last commit, while retaining real repository failures.

For a named path outside the project but within the worktree, perform any necessary removal check relative to the correct repository location. Preserve the distinction between an existing path outside the project and a misspelled path.

Check `CMakeCache.txt` on the applicable ancestor chain, including the project directory itself, only for candidates selected as untracked through a folder. Deduplicate named candidates and folder results with explicit selection taking precedence.

The project or worktree root's own `.git` is a boundary. A `.git` below that root on the way to a candidate identifies a nested repository.

**Evidence.** Exercised read-only queries with Git 2.43.0 in this linked worktree, including queries from a subdirectory, literal names, paths in another part of the worktree and `ls-tree` output. The unborn-branch and submodule cases are reasoned through.

### I14. An installation must identify both gersemi and its YAML parser

**Severity** — Important
**Place** — Design §8, lines 99–102, task 1.1, `programs.py:149–212,333–381`.

**Problem.** The example installation directory identifies gersemi and the Python minor version. It does not identify the YAML parser. The current program lookup also filters exported requirements by the requested program name.

**Example.** Two projects select gersemi 0.30.0 on Python 3.12. Their lock files select different compatible PyYAML versions. Both would use `gersemi-0.30.0-py3.12`, so the installation made first can decide what the second project gets.

**Proposed change.** Make the installation identity depend on the complete relevant set of requirements, including markers and Python compatibility. Reuse the existing `_digest()` mechanism. Keep the actual formatter version separately for reporting.

Test two lock files selecting different parser versions, a lock with markers, a missing parser in an installation and two concurrent installations.

Keep package-name normalization and the isolated program invocation. The helper that imports YAML belongs in gersemi's process, as proposed. This respects ADR-0001.

**Evidence.** Inspected the existing installation, export and lookup code, and the installed distribution metadata.

### I15. The output change extends beyond `Output.command()`

**Severity** — Important
**Place** — Design §7, tasks 1.2–1.3, `process.py:177–228,395–469`, `tests/rules.py`.

**Problem.** Changing the destination of printed command lines does not control the standard output of the programs that `run()` starts. It also does not provide status and duration for a formatter diagnostic printed through `Output.failure()`.

**Example.** A first installation that writes anything to stdout can mix those lines with the changed paths. A verbose run can print a diagnostic command without its required status and duration.

There is another distinction for unusual names. `os.fsdecode()` preserves otherwise undecodable filesystem bytes, but the text variant of `ask()` uses replacement decoding. gersemi's diagnostic code can itself render an undecodable path as `---`.

**Proposed change.**

- Route installation output away from the result stream for this command.
- Preserve raw bytes for Git results and formatter output used to identify paths.
- Keep the original path alongside each operation. Do not recover its identity solely from human-readable diagnostics.
- Give printed diagnostic invocations the required verbose timing information.
- Escape line separators in displayed result paths, keeping the ordering independent of quoting.

Test a first installation with a program that deliberately writes progress to stdout, and a refused CMake file with a non-UTF-8 name.

**Evidence.** Inspected the process and output implementations and gersemi's `runner.rs`.

## 6. Scenarios and tasks

### I16. The scenario tests cannot pass in the proposed task order

**Severity** — Important
**Place** — `tasks.md:3,13–33`.

I compared the scenario headings with the task list. **All 43 format scenarios are assigned exactly once.** The three modified CLI scenarios already have marked tests in `tests/test_build_dry_run.py`.

The problem is the dependency between tasks. The introduction requires each scenario to start the command and belong to the task that makes it pass. Tasks 2.1–3.4 precede the command implementation. For example, *New and generated files* requires selection, formatting and replacement.

**Proposed change.** Register the CLI and define the interfaces and result types first. Give the lower-level tasks unit tests for their own contracts. Write the marked end-to-end tests before the corresponding behavior is connected, and identify the integration task in which each becomes green.

The following scenarios deserve particular attention.

| Scenario | Remaining failure in this design |
|---|---|
| Empty list | The parser loses the separator |
| Code of others | One language's disabled setting can suppress another language |
| Ignored by clang-format | Older versions cannot provide the proposed notice |
| Unusual names | Line-oriented formatter listings and lossy diagnostics |
| Misspelled exclusion | A warning can have status 0 |
| Another definition of a command of Qt | Conflicts must be handled per settings group |
| The message again | The printed command can depend on deleted temporary files |
| Edited at the same time | The final comparison precedes a potentially long write |
| Write-protected files | Root access and preview eligibility |
| Preview | Known replacement failures can appear as successful changes |
| Stopped in the middle | Failed retries and temporary files inside the checkout |

### I17. The general test rules need a separate path for formatting

**Severity** — Important
**Place** — Tasks 1.3 and 5.2, `tests/rules.py:102–159,200–233,257–293,333–343`.

**Problem.** Several existing rules assume a build even after the destination of dry-run commands is changed.

**Example.** `check_only_build_changed()` rejects the intended modification of sources. `check_dry_run()` expects at least one printed command, although a successful format with installed programs can print none. `check_same_end()` compares the last line of two runs, which can legitimately report different numbers of changes. `check_statuses()` assumes that no program follows a failed one.

**Proposed change.** Share the general output, secrecy, project selection and unchanged-preview checks. Add a format-specific sequence that checks:

- The preview leaves the project and tool data unchanged.
- Its predicted changes agree with the real changes when they are knowable.
- Only eligible source files change.
- The stdout paths correspond exactly to successful replacements.
- A second successful run writes nothing.
- Known refusals do not prevent successful independent replacements.
- Replaying a diagnostic changes nothing.

Keep the existing build rules intact.

### M1. The Qt data needs a generation task

**Severity** — Minor
**Place** — Design §5, lines 74–75, task 3.4.

**Problem.** ADR-0004 calls for data generated by a repository script and proved in containers. Task 3.4 provides no explicit owner for that script or its verification.

A simple comparison with the first `cmake_parse_arguments()` in a Qt function is insufficient. In the installed Qt, `qt6_add_resources()` has alternative branches and delegates part of its work. `qt6_add_executable()` passes arguments on to another command.

**Proposed change.** Split 3.4 into generation and verification of the JSON, rendering definitions from it, and integration with project definitions. Test aliases, positional arguments and commands with several signatures. Record which Qt versions the data was checked against.

**Evidence.** Inspected the installed Qt 6 Core and QML macro files.

### M2. Several tasks need a different boundary

**Severity** — Minor
**Place** — Tasks 1.4, 3.1–3.4, 4.1–4.5 and 5.1–5.4.

**Problem.** Task 1.4 combines several independently testable filesystem contracts. Task 3.1 combines the entire mirror with one formatter. The four tasks of section 3 all point to `formatters.py`. Section 4 has a similar concentration in `formatting.py`.

**Proposed change.**

- Split 1.4 into snapshot and identity, eligibility, metadata preservation, and atomic replacement. Keep planted faults with those contracts.
- Separate staging and batch execution from each formatter's adapter.
- Move CLI registration and option parsing ahead of source selection. `cli.add_common()` currently adds `--jobs` to every command and describes the old dry-run output. Both require attention for `format`.
- Add explicit compatibility tests for the oldest supported formatter versions, as promised in Risks.
- Include the changelog entry with the user-visible implementation commit, as `DEVELOPMENT.md` requires.
- Add the help trial with agents required by `openspec/README.md` after the implementation is available.

## 7. Work for two or three implementers

Agree on the small shared interfaces first. In particular, define the source candidate, original snapshot, formatting result, refusal, exclusion and replacement eligibility. Give one implementer ownership of each shared file.

A workable division for three implementers follows.

| Stage | Implementer A | Implementer B | Implementer C |
|---|---|---|---|
| Foundation | `programs.py`, `data/programs.json`, program tests | `replacing.py`, replacement tests and planted faults | `process.py`, `output.py`, `cli.py`, `tests/rules.py` |
| Independent components | gersemi adapter, YAML helper, Qt JSON and generator | `sources.py`, Git and path tests | staging, batch execution, clang-format adapter |
| Integration | gersemi scenarios and compatibility tests | file identity, interruption and Git scenarios | `formatting.py`, CLI integration, output and preview |
| Completion | packaged program and Qt data tests | PICT data and independent filesystem tests | help, documentation, changelog and CI integration |

Give each adapter and each group of tests its own file. For example, `clang_format.py` and `gersemi.py` can share a small interface in `formatters.py`. Reserve changes to `formatting.py` and the CLI wiring for one implementer.

With two implementers, combine A's formatter work with C's staging work after the foundation is complete. B can do selection and replacement independently throughout most of that work.

Tasks 2.1–2.4 in the current layout should stay together. Tasks 4.1–4.5 should have one integration owner.

## 8. What can be simpler

I would make four substantial simplifications.

1. **Consider eliminating the clang-format mirror.** Run clang-format on each original file without `-i`, capture its output as bytes and retain the safe replacement mechanism. This preserves its actual configuration discovery, absolute ignore rules and inheritance. In a small local measurement, 40 individual clang-format invocations averaged about 3 ms each. I also confirmed preservation of CRLF and byte `0xFF` on stdout. Measure this against a representative project before deciding. gersemi has stronger reasons to retain batching and file-based formatting.
2. **Use one generated gersemi configuration per settings group.** Put absolute definitions in its JSON. This removes the separate long `--definitions` argument list and one source of path-handling errors.
3. **Keep the two Git queries.** Combining them would require another way to distinguish tracked from untracked files. The existing split expresses D03 directly.
4. **Keep atomic replacement, hard-link refusal and the existing signal framework.** Move the last validation closer to the rename. Avoid a project-wide lock, a backup-and-restore protocol and additional durability machinery unless testing establishes a need.

The first simplification would also remove much of the machinery for reproducing the absolute directory hierarchy, protecting its upper boundary and copying linked clang-format settings.

## 9. What I tried and what remains unverified

**Tried or inspected directly**

- The requested project rules, decisions, requirements, code, data files and general test rules.
- The mapping of all 43 format scenarios to tasks.
- Git 2.43.0 read-only queries in the current linked worktree.
- clang-format 23.1.8 configuration dumps for C and C++, language-specific disabling, byte preservation and individual invocation time.
- Availability of `--list-ignored` in clang-format 23.1.8 and 18.1.3.
- gersemi 0.30.0's Python and Rust implementation, including configuration, definition discovery, conflict reporting, caching and in-place writes.
- gersemi settings and JSON configurations supplied through an in-memory reader, existing CMake definitions, empty stdin, unknown commands and a syntax error.
- The installed Qt 6 command definitions.

**Reasoned through only**

The mirror on a case-insensitive or full filesystem, long paths, concurrent formatters and editors, actual ACL and ownership changes, privileged execution, interruption at each replacement step, and the archive, unborn-repository and submodule fixtures. These experiments would require creating or changing files or process state beyond the requested read-only review. I also did not install or exercise older gersemi versions.

I found no reason to reopen the settled requirements. The critical corrections belong in the design and its implementation tasks.
