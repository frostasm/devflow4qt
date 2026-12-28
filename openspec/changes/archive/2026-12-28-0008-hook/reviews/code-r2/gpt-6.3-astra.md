---
reviewer: codex:gpt-6.3-astra:high
date: '2026-12-28'
commits: 4f8831b2d264f3eaf05980ba0609ea33df9d7ba5
---

# Second code review of `devflow4qt hook pre-push`

**Recommendation: hold the merge.** I found two remaining risks to user files, several ways for a push to pass without the required analysis, and a regression affecting `check clang-tidy`.

The first-round corrections address most of their original examples. The principal remaining problems concern cases immediately beside those examples.

I started at **12:31:56 UTC on 28 December 2026**. No files, commits or Git state were changed.

All source file references below are relative to `src/devflow4qt/` unless otherwise indicated.

## Critical findings

### C1. A replacement folder can still acquire the ownership record during cleanup

**Location:** `hook_build.py:217–222`, `found.py:405–415`, `check_folders.py:279–289`.

The correction checks the identity of the folder before and after CMake. However, `_kept_new()` writes the first record before taking its initial `stat()`.

There is a potentially long interval between the last identity check and this write. `remove_in()` can recursively remove the previous `.cmake` and `devflow4qt-clang-tidy` directories. It does this through the open directory descriptor, while the subsequent record is written through the pathname.

**Example**

1. Start a second `devflow4qt hook pre-push` with a large retained build.
2. While the hook removes the old `.cmake` directory, move `strict-gcc` away and put a directory containing `notes.txt` in its place.
3. Cleanup continues through the descriptor of the original directory.
4. `write_record()` writes into the replacement, and `folder.stat()` records the identity of that replacement.
5. The later `Held` identity check can refuse the run, but the replacement already has the proof of ownership.
6. The next run can empty it, including `notes.txt`.

This is more than the small interval considered in the first-round verdict for C1. Recursive cleanup can take appreciable time.

**Proposed change:** Pass the verified directory descriptor to the record-writing operations of the hook and `check`. Create and replace the record relative to it. At minimum, repeat the identity check immediately after cleanup and before writing the first record. Add a replacement test during cleanup, including a subsequent run.

**Basis:** Code inspection. I did not perform a filesystem replacement.

### C2. A dependency query can still overwrite a file named in a response file

**Location:** `compile_commands.py:303–322`, `includers.py:19–24,67–83`, `tests/test_includers.py:226–235`.

The new `-MF - -o /dev/null` protects the original `-MF` example. It does not protect every way of directing compiler output.

The new test `test_an_answer_that_goes_elsewhere` explicitly describes GCC writing a file. It asserts the subsequent refusal without checking that the original content survived.

**Example**

A target has the following option.

```cmake
target_compile_options(demo PRIVATE "@${CMAKE_SOURCE_DIR}/flags.rsp")
```

`flags.rsp` contains:

```text
-Wp,-MD,../../../notes.txt
```

From `build/pre-push/strict-gcc`, that destination is the project's `notes.txt`.

The dependency query retains the response argument and appends the new options. GCC can write the dependency rule into `notes.txt`. The hook then reports that the compiler does not say which files the source includes.

The refusal occurs after the write. The affected target can even be an optional candidate considered during a header search.

**Proposed change:** Prevent unsafe response-file arguments from reaching dependency queries. Expand and filter supported response files, including nested ones, or refuse queries whose output destinations cannot be established. Preserve support for CMake's module maps. Extend the existing test to assert preservation of the original file, including a destination outside the build folder.

**Basis:** I confirmed the constructed arguments in memory. The GCC behavior is documented by the new test itself. I did not run the writing command.

## Important findings

### I1. An obsolete module map can hide a source that no longer imports a module

**Location:** `hook_build.py:77,445–454`, `hook_look.py:199–202,295–297`.

`uses_module()` reads `<object>.modmap` whenever that file exists. It does not establish that the current build uses this scan result.

The hook retains ordinary generated files between configurations.

**Example**

1. A C++20 target contains `a.cpp`, which imports a module. Its scan writes `a.cpp.o.modmap` containing a `.pcm` name.
2. A subsequent commit removes the import, switches scanning off for this target and introduces `int *p = 0;` into `a.cpp`.
3. Push the commit with `modernize-use-nullptr` enabled.

The old module map can remain beside the object. The new compilation command has no module map, yet the hook reports:

```text
not looked at: src/a.cpp: modules of C++ and sources that import them are not supported
nothing was looked at
```

The push passes. A fresh build folder would expose the finding.

D20 does not cover this case. The current source imports no module.

**Proposed change:** Consult a module map only when the current compilation command or current Ninja rule actually uses it. Add a test that changes a scanned target into an ordinary target while retaining its object path.

**Basis:** An in-memory probe with an ordinary compilation command and a simulated old module map produced the successful skip above.

### I2. Moving a precompiled header's text changes the meaning of relative includes

**Location:** `compile_commands.py:220–235,273–300`, `analyzing.py:164–170`, `hook_look.py:453–458`.

The new copy removes the system-header pragma, as intended. Moving the wrapper into `devflow4qt-clang-tidy` also changes the starting directory for quoted relative includes.

CMake permits explicitly quoted precompiled header names.

**Example**

```cmake
file(WRITE "${CMAKE_CURRENT_BINARY_DIR}/config.h" "#define VALUE 42\n")
add_library(demo STATIC a.cpp)
target_precompile_headers(demo PRIVATE [["../../config.h"]])
```

For a wrapper in `CMakeFiles/demo.dir/cmake_pch.hxx`, the original include reaches `config.h` in the build directory.

In the new copy, the same include reaches the parent of the build directory.

| Wrapper | Resolved header |
|---|---|
| Original | `build/pre-push/strict-gcc/config.h` |
| Copy | `build/pre-push/config.h` |

`devflow4qt check clang-tidy` can now report a missing header after a successful compilation. If another `config.h` exists at the second location, clang-tidy can analyze different code.

**Proposed change:** Preserve the original quoted-include lookup when making the copy. Rewrite relative quoted includes that resolve beside the original wrapper to their absolute paths, or use an equivalent mechanism that preserves the original lookup location.

Test both a missing second file and a second file with different content.

**Basis:** I exercised `_open_header()` with synthetic wrapper content and confirmed the two different resolved paths. I did not run CMake or clang-tidy.

### I3. A sparse checkout can still omit the settings required for a header-only push

**Location:** `work_tree.py:78–83,230–239`, `hooking.py:316–340`.

The new check considers settings above the files with changed lines. A header is analyzed with the settings of an including source, which can be in another part of the project.

**Example**

```text
include/a.h
src/a.cpp
src/.clang-tidy
```

`src/a.cpp` includes `a.h`. The only `.clang-tidy` enables `modernize-use-nullptr`.

Use a non-cone sparse checkout that includes `src/a.cpp` and `include/a.h` but excludes `src/.clang-tidy`. Push a change introducing a finding in `include/a.h`.

The settings lookup checks only `.clang-tidy` and `include/.clang-tidy`. The source selection can then report that no source has settings and end with 0.

A complete checkout refuses the same push.

**Proposed change:** When a header changes, check for missing tracked settings above candidate sources too, before accepting the early exit without settings. Also handle a tracked settings symlink whose target is absent from the sparse checkout.

**Basis:** The in-memory settings query for this example omitted `src/.clang-tidy`.

### I4. An untracked intermediate symlink is still lost

**Location:** `includers.py:84–89`, `hook_look.py:241–242`, `hooking.py:275–280`.

The correction preserves symlink components that appear explicitly in the compiler's dependency paths. It misses a symlink encountered while resolving another symlink's target.

**Example**

```text
real/api.h          tracked
src/alias           tracked symlink to ../via
via                 untracked symlink to real
src/a.cpp           tracked
```

The pushed source adds:

```cpp
#include "alias/api.h"
```

If the compiler reports `src/alias/api.h`, the dependency collector records `src/alias` and `real/api.h`. The untracked `via` is absent.

The push can pass, although a fresh checkout cannot follow `src/alias`.

**Proposed change:** Collect every symlink traversed during resolution, including components introduced by symlink targets. Retain the existing protection against loops. Test a chain in which only the intermediate link is untracked.

**Basis:** I simulated the compiler answer and link resolution in memory. The intersection with the untracked path was empty.

### I5. An error in one candidate can prevent the clean retry needed by another

**Location:** `hook_look.py:308–315,338–352,385–399`, `hook_build.py:176–186`.

The clean retry is decided in `_check_folder()`. `_source_with()` can raise an ordinary `ToolError` before execution reaches that check.

**Example**

A changed `shared.h` has two possible including sources.

- `a.cpp` enables an optional feature. The compiler reports a missing optional header at a line of `shared.h`.
- `b.cpp` includes `shared.h` successfully under its own definitions, but needs a generated file that cannot be made in the retained folder.

In the retained folder, the hook reports:

```text
the compiler cannot read src/a.cpp; correct what is shown above
```

It does not retry. In an empty folder, the prerequisite of `b.cpp` is made and that source is selected successfully.

The two runs disagree because of the retained folder. The problem is the order of the new error handling and the retry decision.

**Proposed change:** Before refusing an unresolved header because a compiler names it, check whether a candidate's prerequisites failed in a reused folder. Allow the clean retry first. Apply the existing compiler-error rule after the retry.

**Basis:** An in-memory probe produced `ToolError` without a retry in the retained case and selected `b.cpp` in the fresh case.

### I6. The stash advice can still destroy an unfinished merge inside a submodule

**Location:** `work_tree.py:166–172,197–211`.

The correction checks unfinished operations in the enclosing repository. For a change confined to a submodule, it bypasses that check and offers `git -C … stash`.

**Example**

1. In `lib`, a submodule, start a merge, resolve its conflicts and stage the resolution without committing.
2. Push a commit of the enclosing repository that changes C++ code.
3. The enclosing repository can report the submodule as `.M S.M.`.

The hook advises:

```text
the submodule lib has a changed file; commit it, or put it away with git -C lib stash, and push again
```

Following this advice can remove the submodule's merge state. Restoring the stash does not restore the merge parents.

**Proposed change:** Check `MERGE_HEAD`, `CHERRY_PICK_HEAD` and `REVERT_HEAD` in the submodule before offering a stash there. Alternatively, give neutral advice to finish or set aside the work inside the submodule.

**Basis:** I confirmed the advice using a synthetic porcelain record. The existing submodule merge test concerns a merge in the enclosing repository.

### I7. A compiler diagnostic can name the changed header without the hook recognizing it

**Location:** `includers.py:26,105–113`, `hook_look.py:209–213,342–343`.

`places_in()` splits at the first colon followed by a digit. That sequence can occur in a valid Linux filename.

**Example**

`src/a.cpp` includes `include/v:2/error.h`. The push adds `#error broken` to that header.

A diagnostic such as:

```text
/project/include/v:2/error.h:1:2: error: #error broken
```

is reduced to `/project/include/v`. The changed header is absent from the recognized places.

The hook can treat the source as an unavailable candidate, report that the header was left out and return 0.

D19 requires refusal when the compiler names the changed header as the location of the error. Here it does.

**Proposed change:** Recognize complete location fields and test possible filename boundaries against existing files. Prefer the longest valid filename. Add tests for a colon followed by digits in a directory and in the header name.

**Basis:** In-memory probes recognized an ordinary filename but missed both `include/v:2/error.h` and `include/one:234.h`.

### I8. An untracked dependency that disappears during the run can escape both comparisons

**Location:** `hooking.py:251–257,274–280`.

The hook obtains the untracked paths at the beginning but uses that set only for settings. The final dependency comparison uses a newly obtained set.

**Example**

A pushed source contains:

```cpp
#include "local.h"
```

`local.h` exists locally, is untracked and is not ignored. The compiler and clang-tidy read it successfully. While the hook is still processing other sources, somebody removes `local.h`.

At the final comparison, Git no longer lists it as untracked. The tracked files are unchanged. The hook can report success for a commit that lacks the required header.

**Proposed change:** Retain the initial untracked paths and check used dependencies against both observations. For dependencies discovered during the run, check that they still exist or can be accounted for as generated files.

**Basis:** I simulated both untracked-file observations and a result containing the dependency. `_run()` accepted the result.

### I9. The argument limit is addressed for Ninja queries but remains for the build

**Location:** `hook_build.py:357–359,384–392`, `build.py:458–463`, `cmake_commands.py:110–114`.

The new batching applies to `ninja -t query`. `_make()` still passes all distinct prerequisites to one `cmake --build … --target …` command.

The new large-project test creates phony objects without prerequisites. It therefore exercises the query but misses this second command.

**Example**

I constructed 16,000 entries with distinct module-map prerequisites and measured the arguments produced in memory.

| Command | Argument bytes |
|---|---:|
| First query of 5,000 objects | 748,890 |
| Build of all prerequisites | 2,516,944 |
| System `ARG_MAX` | 2,097,152 |

The build exceeds the system limit before accounting for environment variables and pointers. A large first push can consequently fail even after the clean retry.

The fixed count of 5,000 also gives no guarantee for unusually long paths.

**Proposed change:** Batch both queries and build targets using an encoded-byte budget with room for the environment. Test objects with distinct, nonempty prerequisite lists. Consider the same bound for the new settings query in `work_tree.py:235–239`.

**Basis:** Actual in-memory command construction and measurement. I did not start Ninja or CMake.

## Minor findings

### M1. The replacement Qt command is itself refused

**Location:** `check_builds.py:292–301`, `hooking.py:137–144`, `tests/test_hook_build.py:367–382`.

The new message suggests `devflow4qt build --qt-path FOLDER` when the Qt of an existing `build/dev` has disappeared.

The existing build tests establish that selecting another Qt for that folder is refused.

**Example**

```text
devflow4qt build --qt-path /new/Qt
```

The expected outcome at `tests/test_build_qt_existing.py:847–851` is a refusal explaining that the folder has the old Qt and must be built anew.

The user can recover through this second message, but the first command does not do what its introduction promises.

**Proposed change:** Explain that the existing `dev` build must be made anew. Reuse the established safe guidance for changing its Qt. Test the entire recovery, including a later push without options.

**Basis:** Comparison of the new message with the existing build implementation and tests.

### M2. The rerun command can still be ambiguous without an explicit project option

**Location:** `hooking.py:229–232`, `project.py:96–109`, `tests/test_hooking.py:841–856`.

An explicitly supplied `--project` is now made absolute. When the runner supplies none, the offered command still relies on rediscovery.

**Example**

The repository root and `sub/` both contain a `CMakeLists.txt` calling `project()`. The root hook is installed without `--project`. A user pushes from `sub/src`.

The hook starts at the root, but the offered command pasted into `sub/src` can end with status 2:

```text
several folders from here up are projects; run again with --project .. or --project ../..
```

**Proposed change:** For a real push, always put the absolute selected project into an offered rerun command. Retain the existing behavior for a manual invocation.

**Basis:** I confirmed the ambiguous project lookup in memory.

### M3. The early exits still shorten required file lists

**Location:** `hooking.py:323–339`, `looking.py:228–235`.

The correction uses `all_named()` for files left out after configuration. The early exits still use the ten-name summary.

**Example**

Push twelve changed `.cppm` files in a project with configured C++ sources. The message ends with:

```text
m08.cppm, m09.cppm and 2 more: modules of C++ are not supported
```

The last two names appear nowhere.

**Proposed change:** Use `all_named()` for the early per-file explanations too, or print complete groups before the summary.

**Basis:** Reproduced in memory with twelve module names.

### M4. The README still overstates the exclusion of old findings

**Location:** `README.md:186–190`, `hooking.py:103–106,154–163`.

The README now describes the first push and the possible compilation of generator programs. It still says that old lines do not count without explaining two relevant exceptions.

**Example**

A newly added move operation produces a diagnostic at an unchanged use of the moved value. The hook refuses the push because the note is on the changed line. A file containing a lone carriage return can also make an old finding count.

Both behaviors have tests.

**Proposed change:** Say that a finding counts when its location or one of its notes is on a changed line, and that all lines count in a file with a lone carriage return. Keep the existing first-push explanation.

**Basis:** Documentation compared with `hook_look.py:60–63,132–140` and the end-to-end test expectations.

### M5. Compiler tests still assume a particular system header location

**Location:** `tests/test_includers.py:24–31,82–84`.

The locale correction addresses translated diagnostics. The dependency comparison still subtracts only `/usr/include/stdc-predef.h`.

**Example**

A GCC installation with a different sysroot reports its own `…/usr/include/stdc-predef.h`. A test expecting only `a.cpp` and `a.h` receives this additional path and fails although dependency discovery is correct.

**Proposed change:** Establish the compiler's implicit dependencies with an empty-source probe, or compare only the dependencies relevant to the individual test.

**Basis:** Code inspection. I did not have a second compiler installation available for a trial.

## The PICT table and CI

I read all 39 rows and exercised the expectation model in memory. All 15 modeled outcomes occur. The advertised positive pair coverage is present.

The table nevertheless admits some incorrect implementations.

### M6. The table cannot establish the output stream for every kind of finding

**Location:** `tests/data/hook.tsv:21`, `tests/test_hook_rules.py:463–478`, `tests/hook_rules.py:230–234`.

The only row reaching a finding in a header during a real push has `OUTPUT=both`. The harness merges the streams and supplies the merged text as both `out` and `err`.

**Example**

An implementation that writes header findings to standard error only during real pushes passes this row. The manual header cases with separate streams do not exercise that condition.

I supplied such a merged result to `check_findings()`. It accepted it.

**Proposed change:** Run at least one successful analysis of each finding kind and invocation kind with separate streams. Keep merged-stream cases for ordering and presentation.

### M7. The general rules do not check the actual use of `--jobs`

**Location:** `tests/test_hook_rules.py:139–148,602–618`, `tests/hook_rules.py:150–175,214–222`.

`JOBS` varies in the table, but no assertion establishes how many jobs the build uses. The dry-run comparison stops at configuration. The compiler wrapper counts starts without measuring concurrency or recording arguments.

**Example**

An implementation that preserves `--jobs 2` in the suggested rerun command but drops it from `cmake --build` can pass the table. It can use more processors than requested on a larger computer.

**Proposed change:** Check the build command's job option, using the existing general command rules where applicable. Retain the separate concurrency tests for analysis.

### Other observations about the tests

- The preservation correction in `tests/test_hook_run.py:225–236` now includes sibling build directories. The PICT tests also place a user file under `build/`.
- The snapshot records contents and modification times. A permission-only change can escape that comparison. Including file type and permission bits would strengthen the preservation rule.
- `scripts/try_hooks.py:161–174` checks the expected hook verdicts, the formatted content, the named clang-tidy check and the corrected remote commit. I found no additional concrete defect in this CI exercise.
- The scanner test now checks for a neighboring `clang-scan-deps`, and the compiler lookup is shared. That addresses the original missing-program example. It establishes presence rather than actual compatibility.

## Disposition of the first-round findings

The identifiers in this table refer to the original reports.

| First-round finding | Second-review assessment |
|---|---|
| GPT C1 | Original replacement during CMake addressed. Cleanup interval remains, C1 above. |
| GPT C2 | Original `-MF` example addressed. Forwarded output still unsafe, C2 above. |
| GPT I1, Claude 4 | Ordinary retained-folder failure now retries. Mixed candidate failures remain, I5. |
| GPT I3 | Lone carriage returns handled. D21 remains accepted. |
| GPT I4 | `--no-replace-objects` is present in the shared Git command construction. |
| GPT I6 | Settings appearing during analysis are checked at the end. Disappearing dependencies remain, I8. |
| GPT I7 | Missing settings above changed files handled. Header includer settings remain, I3. |
| GPT I8 | Explicit directory links handled. Intermediate targets remain, I4. |
| GPT I10 | Queries batched. Build arguments remain unbounded, I9. |
| GPT I11 | Persistent recovery is now addressed, but the first suggested command is refused, M1. |
| GPT I12 | Working directory and printable preset changes are included. Sensitive values remain omitted. |
| GPT M1 | Dry-run wording now describes changed files. |
| GPT M2 | Ordinary per-file output corrected. Early exits remain, M3. |
| GPT M3 | Explicit project paths corrected. Implicit project discovery remains, M2. |
| GPT M4 | First-push and generator explanations improved. Old-line exceptions remain, M4. |
| GPT M6 | Sibling build directories included in preservation checks. |
| GPT M7 | Scanner availability and shared compiler lookup improved. |
| GPT M8 | Locale handled. System header assumption remains, M5. |
| Claude 1 | Ordinary project headers in precompiled headers addressed. Relative includes regress, I2. |
| Claude 2 | Ordinary compiler locations handled. Colon-digit filenames remain, I7. |
| Claude 3 | Enclosing repository operations handled. Submodule operations remain, I6. |
| Claude 5–7 | Advice after configuration, other-worktree advice and nested repository settings corrected for the reported examples. |
| Claude 8–9 | Help now identifies `.clang-tidy`, the project boundary and the relevant untracked file kinds. |
| Claude 10 | The used-file refusal now retains the analysis result. |
| Additional module-import finding | Ordinary scanned imports are excluded. Obsolete scan results remain, I1. |

I have not reopened the rejected findings about completion marks, successful answers from one of several compilation commands, compiler identity or note-processing cost.

## Effects on existing commands

The concrete behavioral regression I found in `check clang-tidy` is **I2**, involving relative includes in the copied precompiled header. The intended new reporting of findings in project headers is consistent with the modified check specification.

The removed-Qt message affects both `check` and the hook, as described in M1.

I found no additional definite change in the ordinary success or failure behavior of `build` from the shared code examined. The ownership issue remains relevant because these commands share record-writing operations.

## What I tried

- Read the repository instructions, development guidance, goal, hook design and decisions, both changed specifications, both first-round reports and their verdicts.
- Examined the supplied implementation, associated tests, PICT model and table, CI exercise, documentation and relevant trial reports.
- Parsed 173 Python files with Python 3.12's AST parser.
- Rendered the hook help from the argument parser in memory using the package metadata from `pyproject.toml`.
- Exercised the carriage-return predicate, module-map handling, compiler diagnostic location recognition, settings lookup, link collection, retry selection, untracked-file comparisons and early file-list output with in-memory inputs or stand-ins.
- Measured the generated prerequisite command against the system argument limit.
- Checked the PICT combinations, evaluated the expectation model and exercised the merged-stream assertion.

## What I could not verify

The execution environment permits filesystem reads only. I could not create an isolated temporary project, perform `uv sync`, or run pytest, actual Git histories, either hook runner, CMake, Ninja or clang-tidy.

The checkout's Git metadata points outside the permitted directory. I did not follow it or run Git against this checkout. Consequently, I could not independently reconstruct the exact `d90f32e..HEAD` diff or make executable before-and-after comparisons. I used the supplied current files, the first-round reports and their verdicts to identify the corrections under review.

The filesystem replacement, compiler writes and real build examples therefore require end-to-end confirmation. The in-memory observations are identified individually above.
