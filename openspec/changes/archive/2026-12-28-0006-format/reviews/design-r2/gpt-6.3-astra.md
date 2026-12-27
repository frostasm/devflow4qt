---
reviewer: codex:gpt-6.3-astra:high
date: '2026-12-27'
commits: dc487388389e26aa6459b33f3a98709c7ae68646
---

# Second design review of `devflow4qt format`

**Verdict — revise before implementation.** The new design fixes the most serious problems with the original mirror and the retries of failed batches. I found three remaining critical risks and several important gaps. None requires reopening the approved requirements.

Reviewed commit `dc487388389e`, with `feat/0005-run` at `213a30bed2d9` for the forthcoming changes.

Started at 17:31:10 UTC on 2026-12-27. The last clock reading before writing was 17:37:12 UTC. This review changed no files, commits or Git state.

Line numbers below refer to `openspec/changes/0006-format/design.md` unless another file is named.

## 1. Critical findings

### C1. clang-format can read different bytes from those the tool compares

**Place** — §§1, 4 and 7, lines 32–33, 72 and 104–108. Tasks 2.3 and 2.5.

`replacing.py` reads the original, but clang-format opens it independently. The design does not establish that the two read the same version. The final comparison omits file identity and change times.

**Example.** The tool reads A. An editor saves B. clang-format reads B. The editor undoes the change and saves A again. The final comparison succeeds, and the tool replaces A with formatted B. A temporary truncation during an editor's save can have the same effect with a valid, shorter input.

**Change.** Take the snapshot before starting clang-format. Record device, inode, size, `mtime_ns` and `ctime_ns` alongside the existing metadata. Check for stability across the original read, after clang-format finishes, and immediately before replacement. Check the directory entry against the open file as well.

Refuse a changed identity or version. Retain the short final gap accepted by D06. This needs no project-wide lock.

### C2. A dry run can execute a Git filesystem monitor

**Place** — §2, lines 46–56. Task 2.1.

Removing the hook environment variables does not disable commands configured in Git. Both proposed `ls-files` questions invoke an external `core.fsmonitor` when configured.

**Example.** A developer has configured a filesystem monitor supplied by the project. `format --dry-run` starts that program while selecting files, before either formatter runs.

**Change.** Use `git -c core.fsmonitor=false --literal-pathspecs …` for these questions, including the corresponding diagnostic commands. Disable optional Git writes too. Resolve the Git executable to an absolute path before changing the working directory.

**Tried.** With Git 2.43.0, a harmless monitor supplied through `-c` was invoked by both questions, even with `GIT_OPTIONAL_LOCKS=0`. Adding the overriding `-c core.fsmonitor=false` suppressed both invocations.

### C3. Checking extensions and subsequently reopening `.gersemirc` leaves a gap

**Place** — §§3 and 5, lines 64–66 and 85. Task 2.4.

The helper checks extensions before `gersemi --config FILE -`. The design must specify which file `FILE` denotes. If it is the original, gersemi can execute a configuration that the helper never approved.

**Example.** The helper reads an empty configuration. A checkout or editor replaces it with one containing `extensions: [./format.py]` before validation. gersemi executes the extension, including during a preview.

**Change.** Read the original configuration once with `yaml.safe_load`. Validate its shape. Exclude configurations with extensions. Write a private JSON configuration without `extensions`, with absolute definitions, and use that snapshot for **every** gersemi invocation, including the first validation.

The printed command for a subsequent manual diagnosis is a separate operation.

## 2. Important findings

### I1. The final check misses changes to access lists

**Place** — §7, lines 104–108. Tasks 2.5 and 2.6.

The proposed final comparison checks mode, owner, group and link count. An access ACL can change without changing any of these. Successful metadata operations also do not prove that the resulting metadata is identical.

**Example.** An administrator removes a named user's access while formatting is in progress. The ACL mask and mode stay the same. The replacement restores the earlier ACL.

**Change.** Include the metadata change time and the attributes being preserved in the snapshot. Verify the resulting owner, group, mode and ACL after the last `chmod`. Refuse a changed original or a replacement that cannot reproduce the required rights.

Refuse files carrying privileged execution attributes, such as `security.capability`, rather than transferring those privileges to different content.

### I2. A checked directory can become a different directory

**Place** — §§2 and 7, lines 44, 107 and 112. Task 2.5.

The directory checks happen during selection. Installation and formatting can take considerable time before replacement.

**Example.** During a run, the developer changes branches or replaces `src` with a link to another checkout containing the same original file. A comparison of content and permissions alone accepts that file.

**Change.** Remember the verified parent identity. Open and verify the parent again for replacement, then create, compare, rename and clean up relative to that single directory descriptor. This also keeps cleanup in the directory where the temporary file was created.

There is no need to retain a descriptor for every directory throughout the run.

### I3. clang-format interprets response files even after `--`

**Place** — §§3–4, lines 62 and 72. Task 2.3.

LLVM expands arguments beginning with `@` before ordinary option processing.

**Example.** A relative argument `@table.cpp` can cause clang-format to read arguments from `table.cpp`. Its output could belong to another file or several files together.

**Change.** Require absolute source paths in every clang-format invocation, including configuration dumps and repeated diagnostic commands. Keep the original display path separately.

**Tried.** Both clang-format 18.1.3 and 23.1.8 expanded a response argument after `--`. A response containing two existing paths produced their combined formatted output.

### I4. One language probe still cannot decide for every header

**Place** — §3, lines 60–62. Task 2.3.

clang-format can determine the language of a header from its content. Grouping every header with C++ misses this.

**Example.** A configuration disables C++ and enables C. A header beginning with `// clang-format Language: C` should be formatted even if the group's representative `.cpp` file is disabled.

**Change.** Let clang-format decide for ambiguous headers individually. Do not suppress the whole C++ group on the strength of one representative when it contains such headers.

A configuration probe also opens its representative file. If that file is unreadable, try another representative and report the unreadable file separately. It is a file failure, with status 1, rather than proof of broken settings.

**Tried.** clang-format 23.1.8 formatted the C header and left the C++ header unchanged under the same two-section configuration. A dump for a nonexistent representative failed.

### I5. A linked `.gersemirc` can hide a misspelled exclusion

**Place** — §3, line 65. Task 2.4.

gersemi resolves the path passed to `--config`. Its warnings use that resolved path. Its relative definitions are also interpreted from the resolved configuration's directory.

**Example.** `third_party/.gersemirc` links to `styles/vendor.yaml`, which contains `disable_formating: true`. A comparison with the discovered link's name misses the warning. The command can then format precisely the files the project intended to exclude.

**Change.** Use the private configuration from C3. Match its actual diagnostic path and translate it back to the discovered settings name for the user. Resolve relative definitions from the discovered name's parent before serialization.

**Tried.** With an existing symbolic link and an in-memory configuration reader, gersemi 0.30.0 reported the target's absolute path and returned 0 for the unknown key.

### I6. The settings helper needs explicit type rules

**Place** — §§3 and 5, lines 64–66 and 85. Task 2.4.

The first review's I7/I9 was accepted, but the revised design still leaves the rules implicit.

**Example.** `definitions: bad` is a string. gersemi 0.30.0 iterates it and complains that the path `b` is missing. A string whose characters happen to name existing paths can pass the wrong check.

**Change.** Require a mapping, with an empty document allowed. Require lists of strings for `definitions` and `extensions` when present. Reject invalid types and values that cannot be represented faithfully in JSON. Keep unfamiliar keys for gersemi to diagnose.

### I7. Empty output does not prove an ignore rule

**Place** — §4, line 74. Task 2.3.

**Example.** Three spaces without a newline produce empty output with status 0 in both tested clang-format versions, without any ignore file. An ignored empty file also gives no distinguishing content. Versions before 18 do not implement `.clang-format-ignore`.

**Change.** Keep the nonempty-input protection. Give an honest generic reason when the cause is unknown. Use `--list-ignored` where supported, with one original path per question when necessary. Establish and test a fallback for older versions, including the behavior with an actual ignore file.

### I8. An entire gersemi group can exceed the argument limit

**Place** — §5, lines 82–87. Tasks 2.4 and 1.2.

**Example.** Thousands of absolute temporary paths, together with a large caller environment, can make `Popen` fail with `E2BIG`. `ask()` raises `ToolError` before a formatter returns a status.

**Change.** Bound batches by encoded argument size and reduce them on `E2BIG`. Distinguish start failures, timeouts, temporary-storage failures and actual source refusals. Retry only where another attempt can help, always from the original snapshot.

The same distinction matters to the printed diagnosis. `gersemi --check` cannot reproduce a full temporary filesystem or a timeout imposed by the tool.

### I9. Status 128 does not establish an unborn branch

**Place** — §2, line 53. Task 2.1.

**Example.** A damaged or inaccessible Git object can also make `ls-tree` return 128. Treating every such failure as an empty history converts a repository failure into a misspelled-path error.

**Change.** Establish the absence of a first commit separately. Preserve other Git errors and their messages. Compare returned NUL-separated names exactly.

### I10. Path conversion can turn a wrong argument into a valid selection

**Place** — §2, line 43. Tasks 1.1 and 2.1.

**Example.** `Path("")` denotes the current directory. Non-strict resolution of `missing/../a.cpp` can produce the existing `a.cpp`, although the supplied path cannot be opened.

**Change.** Reject empty argument strings before constructing paths. Check existing paths with filesystem semantics before canonicalizing them. Keep the separate Git lookup for genuinely removed names.

**Tried.** Python 3.12 reproduced both conversions, including a path traversing a regular file followed by `..`.

## 3. Eight concurrent calls to `ask()`

### I11. Important — workers cannot use `Output`

**Place** — §4, lines 75–76, §5, line 86, `output.py::_watched()`, `process.py::_request`. Tasks 1.2 and 2.3–2.4.

There is no output lock in either version of `output.py` that I inspected. Adding one would still leave `signal.signal()` restricted to the main thread. The interval timer also belongs to the entire process.

**Example.** Calling `Output.failure()` from a worker raised `ValueError: signal only works in main thread of the main interpreter` on Python 3.12.13.

A second issue is an indefinitely waiting main thread. A signal delivered to another thread may remain pending until the main thread returns to Python.

**Smallest correct arrangement**

1. Install `stop_by_signals()` once in the main thread, as today. Call `keep_output()` there before the first diagnostic, also for previews.
2. Use one bounded `ThreadPoolExecutor`. Workers use only `ask(..., lock=None)`. Keep `start_new_session=True` and the existing polling and session cleanup.
3. Never run a keeper concurrently with these workers. `_request.pipe` has one slot. The ordinary unlocked `ask()` path does not use it.
4. Workers return results and diagnostics as data. They never print, flush streams, install handlers or change the process environment.
5. In the main thread use `wait(..., timeout=0.1, return_when=FIRST_COMPLETED)` and `stop_if_asked()`. Retrieve every completed result through `Future.result()`.
6. Let `Stopped` propagate. It inherits from `BaseException`. Cancel pending work on interruption and join running workers before leaving the signal context or removing their temporary files.
7. Print diagnostics and results in the main thread, preferably after joining the pool. Restrict `output_of_caller()` to the actual result write.

No new signal framework or global lock around `Popen` is needed.

**Tried.** Eight concurrent unlocked questions all raised `Stopped` following SIGTERM, within about 70 ms in that trial. With a signal directed to a worker, an unbounded main-thread wait lasted 1.10 s until the child finished. A 100 ms bounded wait stopped it in 0.20 s.

For the bytes variant, retain `communicate()`'s accumulated output across timeouts. Decode diagnostics separately. Do not apply universal newline translation to formatter results.

## 4. Scenarios that remain at risk

All 43 format scenarios occur exactly once in the tasks. These are the ones for which I found a failing case or an unresolved design conflict.

| Scenario | Failing case |
|---|---|
| Misspelled path | A nonexistent component disappears during normalization, I10 |
| Code of others | An ambiguous header inherits the decision for another language, I4 |
| Misspelled exclusion | A linked settings file reports a different path, I5 |
| Ignored by clang-format | An empty ignored file, or an older pinned formatter, I7 |
| Extension of gersemi | Settings change between inspection and validation, C3 |
| Edited at the same time | The formatter and final comparison observe different versions, C1 |
| The message again | A process or temporary-storage failure is presented as a source refusal, I8 |
| Preview | A configured Git monitor executes project code, C2 |

The ordinary examples of several of these scenarios can pass. Their tests need the additional cases above. I found no further scenario-specific contradiction.

## 5. Rejections in `verdicts.yaml`

| Rejected finding | Verdict |
|---|---|
| GPT C3, directory descriptors | **Partly disagree.** No descriptors throughout traversal are needed. One verified parent descriptor during replacement is justified by I2. |
| GPT I3, memory limit | **Agree in part.** A fixed memory ceiling is unnecessary for now. Bound outstanding work and command-line size. Flat names solve the mirror collisions. |
| GPT I6, privileged attributes | **Disagree.** Successful copying is insufficient grounds to transfer execution privileges. Refuse these rare files explicitly. |
| GPT I15, diagnostic timing | **Disagree in part.** The CLI requires status and duration for printed commands. Measure actual executions. Never attribute their timing to a different suggested replay command. |
| Opus I8, `quiet` | **Agree with the rejection, correct its reason.** gersemi 0.30.0 warns that `quiet` is command-line only and ignores it. It returned 0 and also reported the misspelled key in my probe. |
| Opus M5, `fsync()` | **Agree.** The promise concerns process termination. Successful writing and closing before atomic replacement suffice for that scope. |

## 6. Interfaces to settle before parallel implementation

**Important — tasks 1.1–1.3 and 2.1–2.7.** Shared types alone do not define ownership of validation, snapshots, retries, diagnostics or replacement. For example, two adapters could independently choose incompatible representations for a refused file.

I would agree on these small contracts in group 1. The notation below abbreviates dataclass fields and signatures.

```python
Source(path: Path, settings: Path, language: Language)
Group(settings: Path, language: Language, sources: tuple[Source, ...])
Notice(reason: Reason, paths: tuple[Path, ...])
Selection(groups: tuple[Group, ...], notices: tuple[Notice, ...])

Snapshot(path: Path, content: bytes, stat: os.stat_result, attrs: Attributes)
Diagnostic(command: Command | None, text: str, status: int | None, seconds: float | None)
Change(original: Snapshot, content: bytes)
Refusal(path: Path, diagnostic: Diagnostic)
Result(changes: tuple[Change, ...], refused: tuple[Refusal, ...],
       notices: tuple[Notice, ...], examined: int, unknown: tuple[str, ...])
```

```python
select(project: Path, cwd: Path, names: tuple[str, ...] | None) -> Selection
read(path: Path) -> Snapshot
why_not(original: Snapshot) -> str | None
replace(change: Change) -> Replacement
validate(group: Group, program: Program, work: Path) -> Prepared | Notice
format_group(prepared: Prepared) -> Result
parallel[T, R](items: Iterable[T], work: Callable[[T], R]) -> Iterator[R]
ask_bytes(command: Command, *, limit: float = QUESTION_LIMIT) -> CompletedProcess[bytes]
```

- `names=None` means the whole project. An empty tuple means an explicitly empty selection.
- `Replacement` distinguishes replaced, already equal and refused. `Prepared` belongs to the adapter and retains its validated configuration.
- Settings errors raise `ToolError` with status 2 before formatting. Individual source errors become `Refusal`. `Stopped` always propagates.
- Keep `find_programs()`'s public signature. Define how an adapter obtains the installation directory, executable and installation availability during a preview.
- Give the Qt renderer a separate runtime module and a signature such as `write_definitions(path: Path, omit: frozenset[str]) -> None`.

### Suggested division

| Implementer | Tasks | Owned files |
|---|---|---|
| A | 2.1, 2.5, 2.6 | `sources.py`, `replacing.py`, their tests and fault tests |
| B | 2.2, 2.3, shared pool | `programs.py`, `data/programs.json`, `clang_format.py`, `formatters.py` |
| C | 2.4, 2.7 | `gersemi.py`, `data/gersemi_settings.py`, Qt renderer, generator and JSON |

**Files at risk of concurrent edits**

- `formatters.py` belongs to both adapter tasks unless group 1 finishes the shared contracts and assigns the pool to one person.
- `gersemi.py` belongs to 2.4 and the integration part of 2.7. Keep those together.
- `programs.py` can attract changes from 2.2 and 2.4. Fix the installation interface first.
- `formatting.py`, `cli.py`, `process.py`, `output.py` and shared test helpers should have one integration owner. Give the parallel tasks separate test modules.

Move the interruption tests for the pool and the bytes interface into group 1. Keep the planted replacement faults with the implementer of replacement.

## 7. Evidence and limits

**Tried directly** — Python 3.12.13 concurrent questions, worker output, signal delivery and waiting, path normalization, Git 2.43.0 queries and filesystem-monitor behavior, clang-format response expansion, language selection, configuration errors and byte preservation, gersemi 0.30.0 settings and diagnostics through in-memory readers, and Qt-style definitions supplied through a pipe. I also compared all scenario names against the tasks.

**Inspected** — the requested documents, both first-review reports and verdicts, the current and forthcoming output and process code, and the cached Python and Rust implementation of gersemi.

**Reasoned through only** — editor races, directory replacement, actual ACL and ownership changes, full disks, killed in-place writes, older gersemi releases and full integration of the proposed command. These require writable fixtures or an implementation that does not yet exist.

The strongest parts of the revised design are worth keeping. The original locations for clang-format, neutral copies for gersemi, fresh inputs after a failed batch, and atomic replacement are all sound choices once the remaining safeguards are specified.
