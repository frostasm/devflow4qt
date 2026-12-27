---
reviewer: codex:gpt-6.3-astra:high
date: '2026-12-27'
commits: d87d1d1b65354165ffdcde6adc70dd233b49bb68
---

# Code review of `devflow4qt format`

**Verdict — revise before merging.** I found two critical problems involving which file is changed and which settings protect it. There are also important problems with concurrent changes, dry runs, diagnostics and test isolation.

| Severity | Findings |
|---|---:|
| Critical | 2 |
| Important | 11 |
| Minor | 6 |

**Range reviewed:** `bb65dc9..d87d1d1`
**Started:** 2026-12-27 18:51:42 UTC
**Last clock reading before writing:** 18:57:53 UTC

I read the project rules, development guide, goals, requirements, design, decisions and previous review verdicts. I excluded the known issues listed in the request.

I changed no repository files, commits or Git state.

## Critical findings

### C1. A directory that becomes a link before reading can redirect formatting outside the project

**Where:** `src/devflow4qt/sources.py:198–213,353–367`, `formatting.py:106–111`, `replacing.py:52–58,153–168`

The selection checks links in directories. The subsequent read protects only the final component of the path with `O_NOFOLLOW`.

There can be a considerable delay between these operations, particularly when installing a formatter. The first snapshot of the file is taken **after** that delay.

**Example**

1. Git names `src/a.cpp`. At selection time, `src` is an ordinary directory.
2. While the tool installs clang-format, a checkout or another operation replaces `src` with a link to a directory outside the repository.
3. `read()` opens the external `a.cpp`, which is itself a regular file.
4. The formatter reads it too. Every subsequent identity and timestamp check succeeds.
5. The external file is replaced.

The earlier rejection of directory descriptors relied on a different directory containing a different inode. That reasoning works after the original inode has been recorded. Here, the tool records the wrong inode in the first place.

**Proposed change:** Verify the selected directory chain again when acquiring the original file. Bind the read and replacement to a verified parent directory, and reject a changed directory or a newly introduced link. Add an integration test that exchanges the directory between selection and `read_all()`.

**Evidence:** Code inspection. I did not perform the filesystem exchange.

### C2. An error looking up one settings file can cancel unrelated exclusions

**Where:** `src/devflow4qt/sources.py:203–212,216–223`

One `suppress(OSError)` covers the repository check, build-directory detection and discovery of both formatters' settings. The results are committed together through one `_replace()` call.

An error in any of those lookups can therefore discard facts that the tool has already established.

**Example**

A project has a root `.gersemirc`. A directory `third_party` contains:

- its own `.git`;
- a `.gersemirc` with `disable_formatting: true`;
- an `_clang-format` link whose target cannot be inspected;
- a readable `a.cmake`.

On Python 3.12, a permission error investigating `_clang-format` can leave the cached directory with `is_foreign=False` and the root `.gersemirc`. A named `third_party/a.cmake` can then be formatted despite both exclusions.

I reproduced the erroneous directory state with simulated filesystem answers. Even with `.git` and `CMakeCache.txt` present, the resulting `_Folder` had both flags false and inherited the parent settings.

**Proposed change:** Record the independent facts separately. Distinguish a missing settings file from one that cannot be inspected. When eligibility or the nearest applicable settings cannot be established, refuse that operation before writing. An unrelated formatter's lookup must not invalidate the other formatter's settings.

This is a code defect. The comment on line 203 is also misleading because a failed settings lookup does not imply that reading the source will fail.

## Important findings

### I1. A file that becomes a FIFO can prevent the tool from stopping

**Where:** `src/devflow4qt/replacing.py:43–58,141,209–214`

Selection excludes nonregular files, but `read()` does not verify the file type after opening it. Opening a FIFO for reading can block before `fstat()` executes.

The second occurrence is particularly unfortunate. `_change()` can correctly detect that the file has been replaced, after which `_has()` tries to open the replacement anyway.

**Example:** An editor or generator removes `a.cpp` and creates a FIFO under that name after the formatter has read the original. The tool discovers the change and then waits for a writer on the FIFO. The signal handler records SIGTERM without raising, so the blocking open can resume indefinitely.

**Proposed change:** Open with `O_NOFOLLOW | O_NONBLOCK`, verify `S_ISREG` using the descriptor immediately, then read the regular file. Apply this to the recovery check too. Add a bounded subprocess test for both moments.

**Evidence:** Code inspection.

### I2. The metadata comparison does not establish that the bytes are unchanged

**Where:** `src/devflow4qt/replacing.py:21–24,88–96,166–168`

The comment says that the status-change timestamp tells every change of content. That is too strong.

In particular, repeated stores through an already writable shared memory mapping need not produce a new timestamp for every store. A same-size edit can escape all five comparisons even on a filesystem with fine timestamp resolution.

**Example:** A program has a writable shared mapping of a source. It modifies an already dirty page after the formatter reads the file. Its size and identity stay the same. If the timestamps do too, the replacement can discard the edit.

This is distinct from the known coarse-clock problem and the final interval accepted in D06.

**Proposed change:** Compare the current bytes with the original bytes before replacement, retaining the identity and timestamp checks around that comparison. Keep the final identity check immediately before rename. Correct the unconditional claim in the comment.

**Evidence:** Reasoned from the metadata comparison and shared-mapping semantics. I did not run a mapped-write experiment.

### I3. A replacement can temporarily acquire access rights belonging to a different file

**Where:** `src/devflow4qt/replacing.py:158–166,182–193`

Ownership and mode come from the original snapshot. Extended attributes are read later, through the current pathname.

A POSIX access ACL is an extended attribute that can itself change the effective permission bits when installed. Consequently, the new file can acquire access rights that belong to a subsequent version of the source, before the final check discovers the change.

**Example:** The original contains private content and has mode `0600`. During preparation of the replacement, another version takes its place with an access ACL granting another user read access. `_give_attributes()` copies that ACL to the temporary file containing the earlier private content. A kill at that point can leave the file with those rights.

The final check protects the destination from replacement, but it comes too late to protect the temporary content.

**Proposed change:** Obtain the attributes from the verified original descriptor and include them in the snapshot used for replacement. Check that source metadata is still current before applying those attributes. Test the ACL at intermediate steps, including immediately after setting it.

**Evidence:** Code inspection. The existing privacy test at `tests/test_replacing.py:349–369` uses a source without an access ACL.

### I4. Git warnings can make ignored files eligible

**Where:** `src/devflow4qt/sources.py:407–410,443–460`

A successful Git exit status makes every returned name eligible. Errors on standard error become notices, regardless of whether they affect the completeness or correctness of the list.

Git can continue when an exclusion file cannot be read.

**Example:** An exclusion file contains the pattern for a directory of generated sources but is temporarily inaccessible. Git can return those sources from `ls-files --others --exclude-standard`, warn about the exclusion file and end with 0. The tool will format them.

I confirmed with Git 2.43.0 that an inaccessible `core.excludesFile` produces a permission warning with status 0.

**Proposed change:** Treat a failure to read exclusion rules as an incomplete selection. Stop before changing files and explain how to correct the problem or name files explicitly. Preserve ordinary notices for warnings that cannot enlarge the selected set.

This follows the priority of protecting user files in `docs/goal.md`.

### I5. Git can be a different executable after changing directories

**Where:** `src/devflow4qt/sources.py:388–389,430–438`, `process.py:538–545`

`shutil.which("git")` establishes that Git exists, but its result is discarded. The actual command starts `"git"` after changing its working directory to the project.

**Example:** A caller uses a relative entry in `PATH`, such as `bin`, and starts `devflow4qt format --project app`. The executable found in the caller's `bin` and the executable found in `app/bin` can be different. This also applies to `--dry-run`.

Disabling `core.fsmonitor` does not settle this issue. Resolving the executable was part of the accepted recommendation in the second design review.

**Proposed change:** Resolve Git to an absolute executable path once, before changing directories, as `_find_uv()` already does. Use that executable for every question and in the diagnostic commands.

**Evidence:** Code inspection.

### I6. Some invalid paths cause a Python traceback

**Where:** `src/devflow4qt/sources.py:198–200,290–303,317–324`

A missing path can resolve lexically to the project root. `_take_removed()` then looks up the parent of that root in `_Folders`. The recursive lookup has no stopping condition outside the configured root.

**Example:** In a project that is the repository root:

```sh
devflow4qt format src/a.cpp missing/..
```

I reproduced the underlying lookup with a synthetic path. It raised `RecursionError: maximum recursion depth exceeded`.

A sufficiently deep legal path can cause the same exception through ordinary parent recursion.

**Proposed change:** Reject an invalid traversal that resolves to an existing project or ancestor before asking whether Git knows a removed path. Give `_Folders` an explicit boundary check and use iterative parent traversal. Test `missing/..`, `missing/../.` and deep directory chains.

The expected result for the first example is status 2, with no source changes.

### I7. A dry run returns failure statuses for missing or failing Git

**Where:** `src/devflow4qt/sources.py:337–352,440–453`, `cli.py:391–401`

The amended common CLI requirement requires status 2 for detectable wrong arguments or settings and otherwise status 0 for a preview, including when a real run would fail.

The following paths still raise ordinary `ToolError` exceptions:

| Situation during `format --dry-run` | Current status | Required status |
|---|---:|---:|
| Git missing when a folder is needed | 3 | 0 |
| Git refuses the repository | 1 | 0 |
| Git times out | 1 | 0 |

The same problem applies to some failures of installed formatters and temporary storage.

**Example:** Run `devflow4qt format --dry-run` in a repository with no Git in `PATH`. The current last line requests installation of Git and the status is 3.

**Proposed change:** Handle operational failures explicitly at the preview boundary. Say that the real run would fail and that the selection could not be determined. Preserve status 2 for wrong arguments and settings, and preserve interruption handling.

The code and the design's description of the selection step need adjustment. The amended common requirement is clear.

### I8. A preview can use the wrong formatter version when uv is unavailable

**Where:** `src/devflow4qt/programs.py:131–143,434–439`, `formatting.py:137–145`

When a project fixes a version in `uv.lock` and uv cannot be found, a dry run prints an unknown-version notice and returns an empty mapping. `find_programs()` interprets this as permission to choose the tool's default version.

If that version is already installed, it is actually used.

**Example:** The project fixes clang-format 18.1.8. Only the tool's 23.1.8 is installed and uv is unavailable. The preview can report paths based on 23.1.8, or accept settings that 18.1.8 would reject. The real run would stop for missing uv.

**Proposed change:** Represent an unresolved locked version separately from the absence of a project override. Skip the affected formatter during the preview and report the missing prerequisite. Continue with independently known versions.

Add a test with the default formatter installed, a different locked version and uv hidden.

**Evidence:** Code inspection.

### I9. clang-format can use settings different from those that passed validation

**Where:** `src/devflow4qt/clang_format.py:55–64,83–100,102–122`, `formatting.py:157–167`

The configuration check and formatting are independent invocations. The latter searches the filesystem again, without checking that the configuration or exclusion rules are still the same.

**Example:** `.clang-format` passes validation. While files are being processed, it is removed or replaced by a version with an unknown key.

Some files can then be formatted with the original settings, others with a parent or default style, and others refused. Those refusals become ordinary file errors. The earlier successful results can still be written.

This violates the all-settings-before-writing rule and can produce a mixture of styles within one directory.

**Proposed change:** Record the identity and content of the relevant settings and ignore files during preparation. Before accepting the results, verify that the same files still apply, including newly introduced nearer settings. Abort the write phase if that verification fails.

Keep the native clang-format file lookup required by the accepted design.

**Evidence:** Code inspection. `tests/test_gersemi.py:408–428` covers a settings change for gersemi, but I found no corresponding clang-format test.

### I10. A file replaced by another process is reported as changed by this run

**Where:** `src/devflow4qt/replacing.py:132–141`, `formatting.py:201–208,233–238`

`replace()` returns `None` both when it replaced a file and when it encountered an error but found that somebody else had already written the desired content.

The caller prints the path and increments the changed count in both cases.

**Example:** Two formatting runs read the same unformatted `a.cpp`. The first replaces it before the second checks its snapshot. Both can print:

```text
a.cpp
```

Both can also report `1 file, 1 changed`, although only one replaced the file.

I confirmed the reporting path with simulated answers for the earlier replacement.

**Proposed change:** Return three distinguishable outcomes — replaced, already current, and refused. Treat an already-current file as success without printing or counting it as replaced.

Keep the accepted decision that another run producing identical content should not cause failure. The problem is the incorrect result and count.

### I11. Some printed diagnostic commands cannot reproduce the failure

**Where:** `src/devflow4qt/gersemi.py:223–236,244–254`, `formatting.py:177–183`

There are three related cases.

- A gersemi timeout has no command, so `_tell_refusals()` describes a readable file as unreadable.
- Failure writing a temporary result produces a `gersemi --check` command, which does not perform the failing write.
- `_does_not_work()` prints the original command, which can reference the private settings file and working directory that are removed when the tool exits.

I reproduced this timeout notice through the reporting functions:

```text
devflow4qt: notice: a.cmake cannot be read: gersemi gave no answer within 60 seconds
```

The test at `tests/test_gersemi.py:626–639` already demonstrates a temporary write failure, but it never checks what the suggested diagnostic command does.

In addition, the printed `--check` command discovers the current `.gersemirc` again. If that file has acquired extensions since validation, pasting the command can execute them.

**Proposed change:** Give refusals an explicit cause. Distinguish reading, formatting, timeout, temporary storage and installation failures. Print a reproducing command only when it can reproduce the relevant diagnostic safely. For operational failures, give the actual cause and remedy.

The requirement about reproducing formatter diagnostics should explicitly distinguish a source diagnostic from a failure of the surrounding operation.

### I12. The settings reader accepts invalid empty values and depends on the caller's output encoding

**Where:** `src/devflow4qt/data/gersemi_settings.py:24–29,64`, `gersemi.py:144–157`

The expression `yaml.safe_load(...) or {}` treats every false-valued YAML object as an empty mapping.

I ran the reader with the cached parser. Each of these inputs produced `{}` with status 0:

```yaml
[]
```

```yaml
false
```

```yaml
0
```

An empty string is accepted too. This contradicts the design's requirement for a mapping, with an empty document allowed.

There is a second problem with the same interface. Under `PYTHONIOENCODING=utf-16`, the reader emits UTF-16 JSON. I confirmed that the output contains interleaved zero bytes. `ask()` decodes it as UTF-8, and the subsequent `json.loads()` can raise an uncaught `JSONDecodeError`.

**Proposed change:** Distinguish an empty document from invalid values. Write the JSON protocol as ASCII or UTF-8 bytes through `sys.stdout.buffer`, and handle a malformed response as a controlled tool failure. Add tests for false-valued YAML and a non-UTF-8 `PYTHONIOENCODING`.

### I13. A signal test changes the signal dispositions for subsequent tests

**Where:** `tests/test_sources.py:743–755`, `src/devflow4qt/process.py:173–183`

`test_a_signal_between_two_files` deliberately causes a stop. The production context manager consequently leaves its stop signals ignored. The test does not restore them or reset the writing limit.

I verified this sequence in an isolated Python process. After the first simulated stop, SIGINT, SIGTERM and SIGHUP were all `SIG_IGN`. A second attempt to stop by SIGTERM was ignored.

This can affect later tests in the same worker and the programs that they start. The resulting failures depend on test order and worker assignment.

**Proposed change:** Use the restoring fixture already demonstrated in `tests/test_process.py:94–105` and `tests/test_formatting.py:149–156`. Prefer one shared fixture that restores the previous handlers and writing state even after a failed assertion.

## Minor findings

### M1. The help's changed-files example can format generated build files

**Where:** `src/devflow4qt/formatting.py:31–43,53–60`, `sources.py:262–263,353–365`

The help example sends every untracked, nonignored file to `format` as an explicit pathname.

**Example:** A project has an unignored `build/dev/CMakeCache.txt` and `build/dev/generated.cpp`. Ordinary `format` leaves the generated file out. Pasting the changed-files example makes it an explicit file and formats it.

The example also returns the status of `xargs`, so a failed Git query can leave an apparently successful operation.

**Proposed change:** Explain that explicitly named files override Git and build-directory exclusions. Document the build-directory rule in the main description. Make the example preserve Git failures and explain its scope when run below the project directory. Extend `tests/test_help.py:270–329` with an unignored build directory.

The named-file behavior agrees with the requirements. The help is incomplete.

### M2. The temporary folder contains a file that a later run can take for a source

**Where:** `src/devflow4qt/gersemi.py:33–34,127–134`, `temporary.py:18–23`

The numeric copies have safe names, but the generated Qt definitions are named `qt.cmake`.

**Example:** Set `TMPDIR` to an unignored directory inside the project. Kill the tool during gersemi processing. A subsequent project-wide selection can discover `devflow4qt-…/group0/qt.cmake` as an untracked CMake source.

This contradicts the design's statement that nothing in the private folder can be mistaken for a source.

**Proposed change:** Give the generated definitions a name outside the recognized suffixes, provided gersemi accepts it as an explicit definition file. Test discovery after an interrupted preparation with `TMPDIR` inside the project.

### M3. The promise about line endings is stronger than the formatter behavior

**Where:** `src/devflow4qt/clang_format.py:111–114`, `gersemi.py:103–108`, format requirement “Nothing but the format”

I supplied clang-format 23.1.8 with these bytes and ordinary LLVM settings:

```text
int  a;\r\nint  b;\nint  c;\n
```

Its result was:

```text
int a;\nint b;\nint c;\n
```

I also verified that gersemi normalizes a lone carriage return inside a quoted argument. Its installed implementation normalizes input before formatting, and its in-place writer chooses one line-ending style for the whole output.

The tests correctly cover uniform Windows line endings and explicitly requested conversion. They do not settle mixed endings.

**Proposed change:** Define precisely which line endings must be preserved when the formatter itself normalizes them. If the existing absolute promise is intentional, refuse results that violate it. Otherwise narrow the requirement and add tests documenting the accepted behavior.

### M4. A partial preview can give an unconditional final answer

**Where:** `src/devflow4qt/formatting.py:116–126,263–269`, `tests/test_formatting.py:337–358`

The outcome of the installed formatters is returned before the code considers whether any needed formatter is missing.

**Example:** clang-format looks at one file that is already formatted. gersemi is absent and there are twenty CMake files. The final line can be:

```text
devflow4qt: 1 file is formatted already
```

An earlier notice describes the missing formatter, but the last line does not establish that the preview is incomplete. The same applies to the unconditional `a real run would format` wording when another formatter's settings remain unchecked.

**Proposed change:** Include the incomplete-preview qualification in the final outcome whenever `len(programs) < len(needed)`. Keep the per-formatter counts.

### M5. Two concurrency tests rely on elapsed time instead of establishing the event they test

**Where:** `tests/test_clang_format.py:250–266`, `tests/test_replacing.py:894–935`

The clang-format order test sleeps for half a second in the first task. It never verifies that another task actually finished first. With one available processor, the test passes even if a wrong implementation returns results in completion order.

The repeated-killing test sleeps for up to approximately 17 milliseconds after `fork()`. If the child is scheduled late, it can be killed before beginning a replacement. All files retaining their original content satisfies the assertions.

**Proposed change:** Use a readiness handshake and explicit completion ordering in the first test, with at least two workers. In the second, wait for evidence that replacement has begun before varying the kill time. Assert that the test has observed actual progress across the trials.

The deterministic kill-at-a-step tests are valuable and should remain.

### M6. Blocking reads in interruption tests have no deadline

**Where:** `tests/test_format_results.py:451–458`, `tests/test_replacing.py:925–935`

The timeout on `wait()` or `communicate()` comes after an unbounded `os.read()` or `readline()`.

**Example:** A regression leaves the formatting process alive without printing the next path. The test never reaches `process.wait(LIMIT_S)`. Its cleanup fixture cannot run while the test remains blocked.

**Proposed change:** Wait for readability with a monotonic deadline before each read, and fail with the amount of output received so far. Apply the same bound to the helper process's response in the repeated-killing test.

## Other observations

### Replacement and interruption

The implementation has several good safeguards:

- It obtains `fstat()` before reading the original.
- It writes and flushes the replacement before applying its mode.
- It checks the original again immediately before rename.
- Failure of writing or closing the replacement prevents the rename.
- Direct symbolic links and hard links have explicit handling.
- Failed gersemi batches are restored from the original bytes before individual retries.

I found no additional defect in the normal full-disk handling, the ordering of ownership and final mode assignment, or the intended behavior for ordinary hard links.

I have not counted the accepted final replacement interval, coarse filesystem clocks, the known leftover after a directory rename or macOS attribute loss as findings.

### Formatters and output

I checked the cached layouts of clang-format packages from 6.0.1 through 23.1.8. The two executable locations in `programs.py` cover the versions I inspected. I also inspected the installed gersemi 0.28.0 and 0.30.0 implementations, including their handling of configuration, definitions, warnings and file writes.

The use of absolute clang-format arguments addresses the earlier response-file finding. The private gersemi configuration addresses execution of extensions during ordinary formatting and preview.

I found no ordinary path by which installation output or notices would reach the kept standard output. The incorrect path reporting in I10 remains significant for scripts consuming that output.

### Code structure

I would keep the separation between selection, formatter adapters and replacement. The changes that offer the clearest improvement are the independent directory checks in C2, the explicit replacement outcome in I10 and the explicit refusal cause in I11. Each removes ambiguity that already produces incorrect behavior.

I found no separate maintainability issue substantial enough to warrant another finding in the Qt definitions or their generator.

## Verification and limitations

**Tried successfully**

- Read-only Git commands with Git 2.43.0, including literal path specifications, index and tree queries, relative paths and an inaccessible exclusion file.
- Synthetic byte streams through cached clang-format versions, including 6.0.1, 8.0.1, 9.0.0, 11.0.1, 18.1.8 and 23.1.8.
- gersemi 0.30.0 with synthetic standard input, including invalid UTF-8 and unusual line endings.
- The settings reader with invalid YAML shapes and a different Python output encoding.
- Isolated Python checks of path recursion, directory classification, reporting and signal-handler state.
- `git diff --check bb65dc9..HEAD -- src tests scripts`, which reported no whitespace problems.

**Not run**

The environment enforces read-only filesystem access, including temporary storage. I could not create an isolated checkout, synchronize the locked environment or run the requested pytest command. I did not start `devflow4qt format` against an existing project.

Consequently, the replacement races, permission changes, actual disk exhaustion, eight simultaneous formatter processes and SIGKILL integration behavior were reviewed from the code and tests. I have not claimed an end-to-end reproduction of those cases or a passing test suite.

The review was completed within the requested time limit.
