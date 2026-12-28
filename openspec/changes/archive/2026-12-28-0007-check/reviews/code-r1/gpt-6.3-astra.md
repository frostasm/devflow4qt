---
reviewer: codex:gpt-6.3-astra:high
date: '2026-12-28'
commits: f72c447e1bb858ca6e17d30cba3c181f1cf1269b
---

# Code review of `devflow4qt check`

**Verdict — request changes before merging.** I found several ways to lose user files, including two that require no concurrent modification. I also found ways to report success without running the intended checks.

I reviewed `main..HEAD` at `f72c447`, with the specified exclusions. I read the project rules, requirements, design, decisions and earlier review verdicts. I have excluded the known issues listed in the request.

The review started at 01:06:49 UTC on 28 December 2026. No repository files or Git state were changed.

## Summary

| Severity | Count | Main concern |
|---|---:|---|
| Critical | 6 | Removal or modification of user files |
| Important | 13 | False success, incomplete checks, process control and misleading commands |
| Minor | 5 | Test reliability, unnecessary work and output |

File references below are relative to `src/devflow4qt/` unless they begin with `tests/`. I distinguish results observed in isolated probes from consequences established by reading the code.

## 1. Files of the user

### C1. Critical — An inner repository hides files tracked by the outer repository

`folder.py:361–372`, `check_folders.py:202,344–368`

`question_for_git()` establishes that there is a repository somewhere around the folder, then asks `git ls-files` from inside the folder. Git answers for the nearest repository. An enclosing repository can have a completely different index.

**Example**

1. An earlier `check asan` has made its folder.
2. The project tracks `build/check/asan/notes`, added with `git add -f`.
3. Somebody initializes another repository in `build/check/asan`, with an empty index.
4. The user edits `notes` without committing the changes.
5. `devflow4qt check asan` runs again.

The inner repository returns an empty list. `_remove_all()` removes the tracked file, including the uncommitted changes, and the inner repository.

`tests/test_checking_folders.py:563–578` tests three possible locations of the repository separately. It misses their coexistence.

**Proposed change.** Ask every enclosing repository that can track files at the resolved location. Run Git from each repository root with a literal pathspec for the relevant subtree. Refuse removal if any answer includes a file or cannot be trusted.

This preserves the accepted case of repositories fetched *inside* a build.

### C2. Critical — Writing the clang-tidy database can overwrite an unrelated file

`analyzing.py:170–172,221–231`, `compile_commands.py:184–188`

`write_copy()` uses `mkdir(exist_ok=True)` followed by `write_bytes()`. Both operations use paths. The first accepts an existing link to a directory and the second follows a link to a file. A hard link is dangerous too.

**Example**

A project's configuration or build creates this layout.

```text
build/check/strict-gcc/clang-tidy/
    compile_commands.json -> /home/user/notes
```

`devflow4qt check clang-tidy` subsequently truncates `notes` and replaces its contents with JSON.

This requires no race. The link can be created during an otherwise successful build.

**Proposed change.** Create a fresh directory exclusively through the held build directory descriptor. Refuse collisions. Create the database with `O_CREAT | O_EXCL | O_NOFOLLOW` through that directory descriptor. Add tests for links at both levels, hard links and existing ordinary files.

The implementation violates both the general requirement about changing nothing elsewhere and the folder requirement.

### C3. Critical — Removing the previous CTest report can remove a file outside the build

`testing.py:436–443`, `ctest.py:483–508`, `check_builds.py:397–400,474–476`

The shared test implementation removes `Testing/Temporary/devflow4qt.xml` by path. The code that preserves `LastTest.log` similarly renames and removes files by path.

**Example**

The build produces a link from `Testing/Temporary` to a directory containing a user's `devflow4qt.xml`.

When `check test` reaches `_run_ctest()`, `report.unlink()` removes that external file. CTest can then write its replacement there.

The cleanup protections in `check_folders.py` do not cover this operation because it happens after the build.

**Proposed change.** Validate and open the report directory without following links, relative to the held build folder. Perform the tool's own removals and renames through the resulting descriptor. Refuse an unsafe report destination before invoking CTest.

This is inherited behavior in the shared test machinery, newly relevant to the stronger guarantees of `check`.

### C4. Critical — A folder exchanged during configuration can acquire a valid ownership record

`check_builds.py:197–201`, `build.py:666–670,729`, `found.py:390,400–408`, `record.py:225–239`

`Held.begin()` verifies the folder immediately before the build. The next operations lose the identity of that folder. `carry_out()` receives the parent lock, and record writes use the original pathname.

In particular, `_kept_new()` writes another record in its `finally` block, even after configuration fails.

**Example**

1. Configuration starts in the verified `strict-gcc` folder.
2. While CMake runs, somebody renames that folder and moves another directory containing personal files into its place.
3. Configuration fails.
4. `_kept_new()` writes the `tried` record into the replacement directory.
5. The next `check build` accepts the replacement as its own and empties it.

No symbolic link or fabricated record is necessary.

The exchange tests in `tests/test_checking_folders.py:911–975` cover emptying and the verification at `begin()`. They do not cover the period after `begin()`.

**Proposed change.** Keep the identity of the open build folder available throughout configuration, acceptance, testing and analysis. Write records through its descriptor, including on failure. Revalidate the pathname before and after external operations that require a pathname. Never authorize a replacement directory.

### C5. Critical — A mount introduced after validation can be emptied

`check_folders.py:197,269–273,323–341,413–424`

Mount detection takes place once, before any folder is emptied. Recursive removal subsequently uses `O_NOFOLLOW`, which protects against symbolic links but permits crossing mount points.

**Example**

Both builds have passed `look()`. While the first is being emptied, another process bind-mounts a directory containing user files at `build/check/asan/data`.

The root of `asan` still passes `_still_open()`. `_remove()` opens `data`, possibly changes its permissions, and removes its contents. Only the eventual `rmdir()` may report that the mount is busy.

A bind mount can be on the same filesystem, so checking only `st_dev` is insufficient.

**Proposed change.** Check the mount identity of each newly opened directory before inspecting, changing permissions or descending into it. On Linux the mount ID of the open descriptor is available through `/proc/self/fdinfo`. Alternatively, use an appropriate no-cross-mount opening operation. Fail safely when the identity cannot be established.

### C6. Critical — The tool can delete the toolchain file selected by the caller

`check_builds.py:174–178`, `suggest.py:216–245`, `check_folders.py:242–257`

The list of required paths includes `-D` values and the preset environment, but omits the caller's effective `CMAKE_TOOLCHAIN_FILE`.

CMake has supported this environment variable for a new build since 3.21. I confirmed this in the installed CMake documentation and checked the paths returned by `needed_paths()` in memory.

**Example**

```sh
CMAKE_TOOLCHAIN_FILE="$PWD/build/check/asan/toolchain.cmake" \
    devflow4qt check asan
```

The folder has a valid record from an earlier run. The toolchain file is there and is required by this invocation. Cleanup removes it before CMake starts.

`tests/test_checking_folders.py:884–895` covers the equivalent `-D` case and the intentionally ignored old cache. The environment case is absent.

**Proposed change.** Include effective caller-supplied toolchain and compiler paths in the protected inputs, with the appropriate resolution of relative paths. Apply this to all folders before emptying any of them.

This is a current input of the run, distinct from the previously accepted case of a toolchain mentioned only in an old cache.

## 2. Ownership and dry-run decisions

### I1. Important — An impossible record is accepted as proof of ownership

`check_folders.py:234–240,371–376`, `record.py:118–145`, `tests/test_checking_folders.py:269–274,288–306`

The relocation rule treats an invalid pathname in the same way as a valid pathname that is no longer accessible.

**Example**

The existing test supplies the following record, where `\0` represents an actual zero byte.

```text
project: /a\0b
folder: /a\0b/build/check/asan
state: tried
```

`_record_of()` accepts it. The two `Path` objects satisfy the lexical comparison. `stat()` raises `ValueError`, `_is_same()` returns false, and the relocation branch accepts the folder.

I confirmed the parsing and path comparison in memory. The test explicitly expects removal.

No successful invocation can have written a pathname containing a zero byte. A relative project path can also satisfy the lexical comparison.

**Proposed change.** Require structurally valid absolute project and folder paths before applying relocation rules. Distinguish a missing old location from malformed paths and unexpected filesystem errors.

The earlier decision allows genuine relocation. This finding concerns records that the writer could never have produced.

### I2. Important — A dry run can approve removal despite an explicit protected input

`build.py:392–395,489–499`, `check_builds.py:174–178`, `foretell.py:111–113`, `check_folders.py:282–288`

When CMake is unavailable during a dry run and an applicable preset exists, `plan_new()` can return `None`. `Builds.needed()` then yields nothing for that build, including the inputs already known from the command line.

**Example**

Given an `asan` preset, an existing owned folder and an uninstalled CMake, run:

```sh
devflow4qt check --dry-run asan \
    -DCMAKE_TOOLCHAIN_FILE="$PWD/build/check/asan/toolchain.cmake"
```

The preview can print the destructive `find` command. A real run that obtains its plan would discover the explicit toolchain path and refuse removal.

**Proposed change.** Collect the known protected paths independently of whether the complete plan exists. Do not print a removal command while a known input makes it unsafe.

The earlier verdict retaining the printed `find` command assumes precisely this check succeeds.

## 3. Success without the intended checks

### I3. Important — Text inside a definition can be mistaken for an active sanitizer

`cmake.py:302–313`, `sanitizers.py:174–190`, `check_builds.py:456–462,486–496`

CMake definitions and compiler fragments are concatenated into one string. The detection code then uses `text.split()`, which loses argument boundaries.

**Example**

A target without instrumentation has one definition containing the text:

```text
-DMESSAGE="try -fsanitize=address here"
```

I passed the corresponding CMake model through `_flags()` and `targets_with_address_sanitizer()`.

The observed result was `('app',)`.

The compiler receives a single definition. The tool sees an independent `-fsanitize=address` option. The same defect applies to `-Werror` and options that switch checks off.

**Proposed change.** Preserve definitions as individual arguments and tokenize compiler fragments according to the compiler command syntax. Keep their order. Add tests in which enabling and disabling options occur inside quoted values.

### I4. Important — A path passed as data counts as a program that a test starts

`ctest.py:570–591`, `check_builds.py:481–501`

`program_of()` searches every word of a test command for a target pathname. Finding that pathname does not establish that the command executes it.

**Example**

```cmake
add_test(NAME smoke COMMAND plain)
add_test(NAME show_path
         COMMAND ${CMAKE_COMMAND} -E echo "$<TARGET_FILE:instrumented>")
```

`plain` is compiled without ASan. `instrumented` has ASan.

The second test merely prints a pathname. I reproduced `_check_programs()` accepting this combination with an in-memory model.

Consequently, both tests can pass and the result can say `asan passed` although every executed project program lacks ASan.

**Proposed change.** Recognize direct executable invocations and specific supported wrappers, including the actual program position of `cmake -E env`. Treat other commands as unknown. An arbitrary argument must not provide positive evidence of instrumentation.

The first-matching-word rule in the design is wrong here. D15 and the requirement should prevail.

### I5. Important — An unbuilt target can provide all the evidence for ASan

`check_builds.py:455–462,469–496`, `tests/test_checking_tests.py:352–355`

The presence of a sanitized target is established from the configured model. The code does not require evidence that the target was subsequently built.

**Example**

```cmake
add_library(spare STATIC EXCLUDE_FROM_ALL spare.cpp)
enable_testing()
add_test(NAME smoke COMMAND ${CMAKE_COMMAND} -E true)
```

Suppose `spare` is the only target with ASan flags.

It satisfies the check before building. The default build does not compile it. The test starts no recognized project program, so the second check also succeeds.

The result can report ASan success without a single instrumented object being produced.

**Proposed change.** After building, confirm that at least one instrumented target or compile group actually produced an artifact. Keep the existing allowance for opaque test scripts where instrumented code really was built.

### I6. Important — `GTEST_REPEAT=0` can make both test steps pass without executing a test body

`check_builds.py:71–77,106–117`, `testing_result.py:114–130`

The environment cleanup removes `GTEST_FILTER` but leaves other GoogleTest controls active.

**Example**

```sh
GTEST_REPEAT=0 devflow4qt check test asan
```

Register a GoogleTest executable containing an unconditional failure as one CTest test.

I confirmed that the environment cleanup preserves `GTEST_REPEAT=0`. I also inspected the installed GoogleTest implementation. It reads the repeat count from the environment, initializes its failure state to false, performs zero iterations for a repeat count of zero and returns success.

CTest consequently sees a successful process.

`GTEST_TOTAL_SHARDS` and `GTEST_SHARD_INDEX` present a related risk of silently executing a subset.

**Proposed change.** Remove the caller's GoogleTest repeat and sharding controls alongside `GTEST_FILTER`. Preserve intentional project settings under the existing preset rule. Add a failing GoogleTest executable to the regression tests.

The explicit list in the requirements is incomplete relative to the general requirement that a successful step must have looked at something.

### I7. Important — GNU Make can ignore compilation failures inherited from the shell

`check_builds.py:71–77`, `build.py:448–454`, `cmake_commands.py:137–144`

The Make generator is permitted, but `MAKEFLAGS` reaches it unchanged.

**Example**

```sh
CMAKE_GENERATOR='Unix Makefiles' MAKEFLAGS=-i devflow4qt check build
```

A compilation command fails. GNU Make has been told to ignore failures and can return zero. The build implementation accepts that status.

I verified the underlying behavior with an isolated GNU Make invocation containing a failing recipe. I did not run the complete CMake case.

`MAKEFLAGS=-n` is a related concern for builds that reach the build phase.

**Proposed change.** Remove caller-supplied Make options that disable execution or ignore failures, including their equivalents in `GNUMAKEFLAGS`. Preserve supported parallelism independently. Test a failing compilation with the Make generator.

### I8. Important — A suppressed warning can be reported as subject to `-Werror`

`sanitizers.py:193–196`, `check_builds.py:566–572`

The warning classification considers only `-Werror` and `-Wno-error`. GCC's `-w` suppresses warnings entirely, including when `-Werror` follows it.

**Example**

```sh
devflow4qt check build -DCMAKE_CXX_FLAGS=-w
```

I verified that GCC accepts an unused local variable under `-Wall -w -Werror` and rejects it without `-w`. The corresponding model produced an empty `about_warnings()` result.

The user receives no indication that the warning check has been effectively disabled.

**Proposed change.** Recognize blanket warning suppression and disclose it in the step result, including the affected targets. Continue accepting deliberate project choices as D09 requires.

### I9. Important — A source can be analyzed and then have all its findings discarded

`sources.py:254–274,595–611`, `analyzing.py:160–172,358–366`

The source selector permits tracked sources in a directory named `build`, subject to its usual selection rules. The set used to decide whether findings count excludes every path below `build/`.

**Example**

A project tracks `build/helpers.cpp`, outside the generated build directories. It compiles the source and enables `modernize-use-nullptr`. The source contains a finding.

The source reaches clang-tidy. The finding fails `finding.path in self._files` and disappears. A status of 1 explained by a promoted diagnostic can consequently produce a successful step.

The reverse problem is possible for untracked generated headers under a build directory with another name.

**Proposed change.** Separate the file set used for changed-file notices from the set used to classify diagnostics. Include every selected source and determine generated-file exclusions from actual build folders.

The earlier verdict excludes tracked files below `build/` from the comparison of project states. It does not authorize discarding diagnostics from sources the analyzer was asked to check.

### I10. Important — clang-tidy loses environment settings used during compilation

`cmake_commands.py:108–117`, `analyzing.py:157–175,347–349`, `clang_tidy.py:259–260`

The strict build receives the preset environment. The analyzer constructs a new `Command` with no corresponding changes.

**Example**

A preset provides `CPATH` pointing to a required include directory. The compiler finds a header through that environment variable, so the compilation database need not contain an `-I` option for it.

clang-tidy cannot find the header. With conditional inclusion through `__has_include`, it can silently analyze different code instead.

**Proposed change.** Carry the relevant environment of the strict build into analysis and its printed retry commands. Preserve the handling of values that cannot safely be printed.

This violates the requirement that analysis use the way in which the source was compiled.

### I11. Important — clang-tidy can fall back to unrelated compiler flags and still pass

`clang_tidy.py:277–309`

`read_answer()` ignores most standard-error output when the exit status is zero. The recognized settings errors do not include failure to load the compilation database.

**Example**

I ran the installed clang-tidy 18.1.3 against an empty input with a nonexistent database directory. It reported messages including:

```text
Error while trying to load a compilation database:
Running without flags.
```

It returned zero. Passing this result to `read_answer()` in memory produced no error.

A database that becomes unavailable or unreadable between writing and use can therefore produce a successful check with different compilation settings.

**Proposed change.** Recognize failure to load the database, fallback without flags and skipped-input diagnostics as analysis failures. Retain the original diagnostic. Add fixtures for the supported clang-tidy versions.

## 4. Programs, cancellation and locks

### I12. Important — An error in a later worker can allow every queued job to start

`at_once.py:44–46,52–70,80–89`, `tests/test_at_once.py:198–251`

All jobs are submitted immediately. Exceptions are observed in input order.

**Example**

I reproduced this with two workers and ten items. Item 0 waited for an event, item 1 raised `ValueError`, and item 9 set the event.

All ten items started before the caller received the exception.

With actual analyzer processes, a slow first source can delay cancellation for its full timeout. The documentation promises that waiting jobs do not begin after an error.

**Proposed change.** Observe worker failures independently of ordered result delivery. Stop submitting work and cancel pending requests when the first failure becomes known. Preserve ordered delivery of completed earlier results.

Add a test where the failing worker is behind a deliberately blocked earlier item.

### I13. Important — Formatter processes do not keep the check lock after SIGKILL

`checking.py:149–158,445–451`, `clang_format.py:124–132`, `process.py:614–625`

The combined run empties its build folders before starting formatters. `_Format.run()` receives `held` but does not pass the lock into formatting.

**Example**

Start `devflow4qt check format build` with a slow formatter. Kill the main process with SIGKILL while the formatter is running. Start another building check immediately.

The formatter has no inherited lock descriptor. The second check can acquire the lock while a program of the first run is still active.

The existing test for the inherited clang-tidy lock in `tests/test_analyzing.py:769–779` does not establish the same guarantee for formatters.

**Proposed change.** Pass the lock through the formatter request path when formatting belongs to a building check. Retain the independent behavior of `check format` alone.

### I14. Important — A special file can block the run indefinitely

`record.py:81–82,104–110`, `cmake.py:76–77`, `check_builds.py:245`, `process.py:130–144`

The descriptor-based record reader verifies the file type before opening the file. The file can change between these operations. The ordinary readers used to obtain the Qt of `dev` do not check the file type at all.

**Example**

With a FIFO at `build/dev/devflow4qt-info.txt` and no writer, `devflow4qt check build` can block in `read_bytes()` while choosing the Qt.

A second example is a regular ownership record exchanged for a FIFO between `stat()` and `open()`.

The signal handler records a stop request without raising. A blocking open can be restarted without reaching `stop_if_asked()`.

**Proposed change.** Open with `O_NONBLOCK` and the appropriate link protections, validate the actual descriptor with `fstat()` and accept only regular files. Apply this to the automatic lookup of `dev` as well.

The existing tests for a FIFO and a record exchanged for a link cover the two ingredients separately.

### I15. Important — Cancellation can signal a reused process number

`process.py:632–634`, `keeper.py:101–128`

This is an inherited issue in the session termination mechanism used by the changed process code.

`end_session()` obtains a list of numeric process IDs, then signals each number separately. There is no reference keeping those individual processes identifiable between enumeration and signaling.

**Example**

A child of an analyzer ends after the session was enumerated. Its process number is reused before `os.kill()` reaches that member. The new process can belong to another session of the same user.

Keeping the original session leader identifiable does not protect the identities of the other members.

**Proposed change.** On Linux, acquire process descriptors and verify membership before signaling through them. Avoid using an old enumeration as authorization to signal a newly obtained process identity.

I identified this by inspection. I did not attempt to reproduce PID reuse.

## 5. Commands and what the user reads

### I16. Important — A pasted retry can inherit filters that the check would remove

`process.py:91–110,186–190`, `testing_result.py:60–70`, `tests/test_process.py:252–304`

`ignore_of_caller()` records removals only for variables that were present when the original process started.

**Example**

Run a check in a clean environment. Paste its short CTest retry later into a shell containing:

```sh
export CXXFLAGS=-w
export GTEST_FILTER='One.*'
```

I reproduced the difference with an isolated shell command. The original command saw neither value. The rendered command contained only `env CCACHE_DISABLE=1` and the pasted command saw both values.

A previously failing GoogleTest executable can therefore return success because its failing case was filtered out.

**Proposed change.** Render the complete list of ignored variables as removals, even when they were absent in the original shell. Allow explicit project replacements to override them. Keep the notice restricted to variables actually supplied.

This differs from the previously rejected example concerning a preset that copies `CCACHE_DISABLE`.

### M1. Minor — The last line can contain two commands

`check_result.py:112–119`, `checking.py:475–493`, `tests/test_check_result.py:219–225`

When format is the only failure, its explanatory text already includes `devflow4qt format`. `finish()` copies that text into the final line and appends `devflow4qt check format`.

The same problem occurs when an installation command is embedded in the sole failure explanation.

The requirement calls for one command on the last line.

**Proposed change.** Keep detailed corrective commands on the individual step lines. Store a concise reason separately for the final summary. Adjust the test that currently requires both commands.

### Working directory and quoting

The common CLI specification makes a distinction between printed external commands and offered commands of the tool. The former are specified for the project directory. The latter must work from the original directory.

The short commands using `cmake --build build/check/...` and `ctest --test-dir build/check/...` depend on this distinction. They will fail or address another build if pasted from an unrelated directory. A short indication of the required directory would help.

I found no additional definite regression in shell quoting for ordinary spaces, single quotes or brackets. I did not verify the complete set of generated commands against actual builds.

## 6. Daily commands and maintainability

### M2. Minor — Ordinary `test` now constructs retry information that it does not need

`testing.py:302–304`, `testing_result.py:245,265–299`

The refactored `run_tests()` calls `complete_names()` for every run, including successful runs. For failures, the ordinary `test` result goes through the name selection again.

Previously, the full name reconstruction was part of failure reporting.

**Example**

A successful `devflow4qt test` with thousands of tests constructs another dictionary containing all test names even though there is no failed test to rerun.

**Proposed change.** Return immediately when there are no failures. Compute retry information lazily and share the result between the consumers that need it.

### M3. Minor — ASan repeatedly resolves every executable of the project

`ctest.py:584–590`, `check_builds.py:486–495`

`program_of()` builds the entire resolved-path lookup for every test. The lookup is identical throughout `_check_programs()`.

I measured approximately 3.4 seconds for 512 synthetic test descriptions and 128 executable paths in the available environment. This was an isolated lookup measurement, without compiling or running tests.

**Proposed change.** Construct the lookup once per model and pass it to the command classifier. This also provides a natural location for the correction in I4.

### Other differences from `main`

I found the following changes in the shared paths.

- `build`, `test` and `run` now request and read the CMake `toolchains-v1` reply. This adds work even when the compiler description will never be displayed.
- `format` now checks for `.clang-tidy` while collecting directory settings in `sources.py:448–455`.
- After an error, the shared formatting worker pool now requests cancellation of active questions. The previous implementation waited for them to finish. This is a potentially beneficial timing difference.

I found no further definite change in ordinary success messages, exit statuses or execution order for these four commands by comparing their code. I could not establish full behavioral equivalence without running their integration tests.

## 7. Tests

### M4. Minor — Tests inherit variables that change their expected output

`tests/conftest.py:28–32,72–80`, `tests/test_checking_builds.py:149–155,412–416`

The test environment removes `UBSAN_OPTIONS` but leaves `ASAN_OPTIONS`, `LSAN_OPTIONS` and `GTEST_FILTER`.

**Example**

Run the tests from a shell with `GTEST_FILTER=Example.*`. The check now notices an additional variable and adds an additional `env -u` argument to its printed commands.

Tests comparing entire command lines or exact notices can fail even though the implementation behaves correctly.

**Proposed change.** Clear all caller variables controlled by the check in the common fixture. Set them explicitly in tests that exercise their handling.

### M5. Minor — Several concurrency tests depend on scheduling or unbounded reads

`tests/test_at_once.py:155–195`, `tests/test_checking_tidy.py:409–430`, `tests/test_checking_folders.py:1454–1467,1480–1501`

Two recurring patterns weaken the tests.

- `test_an_error_of_waiting_ends_all()` expects a callback to observe zero completed jobs and exactly one started job. The first worker sleeps for 0.5 seconds. A delayed main thread can miss that interval.
- The reader test waits in `tool.stdout.readline()` before reaching its timed wait. If the expected diagnostic never appears, the test can remain blocked while another worker waits for a file that the test has yet to create. The lock tests have similar reads before their assertions.

**Proposed change.** Coordinate worker state with events or barriers. Give every readiness wait a deadline, including output reads. Ensure cleanup releases waiting workers and terminates subprocesses even when an assertion or readiness check fails.

The elapsed-time limits remain useful as an outer safeguard.

### Missing regression cases with the highest value

The following tests would exercise the principal findings directly.

| Area | Test that should be added |
|---|---|
| Git | An outer tracked file combined with an empty nested repository |
| Ownership | Exchange the folder after configuration starts, including a failing configuration |
| Mounts | Introduce a mount below a directory after `look()` |
| File writes | Links and hard links at the database and report destinations |
| Required inputs | Caller-selected toolchain file and a dry run without installed CMake |
| ASan | A quoted definition, an executable path passed to `echo`, and an excluded target |
| Tests | A failing GoogleTest executable under `GTEST_REPEAT=0` |
| Analysis | A preset-only include directory and a missing compilation database |
| Cancellation | A later worker fails while an earlier worker remains blocked |
| Replay | Paste a command into a shell with additional ignored variables |

## 8. Requirements and design

These are the differences for which I would change the design or requirements alongside the implementation.

| Subject | Which should change |
|---|---|
| Ownership and folder exchanges | The implementation must preserve the folder identity beyond `Held.begin()`. The design should describe that lifetime explicitly. |
| Mounts | The design's single preliminary inspection needs an additional check during traversal. |
| Required inputs | The design should include effective environment-selected inputs. |
| Sanitized programs | Replace the design's first-matching-word rule. Preserve D15. |
| Sanitized targets | Require evidence that instrumentation was actually built. |
| Caller environment | Extend the specified protection to execution-suppressing Make and GoogleTest controls. |
| Analyzer environment | The implementation must honor the requirement about how the source was compiled. |
| Result commands | The implementation and an existing test disagree with the one-command requirement. |

I would retain the earlier decisions allowing moved projects, deliberately excluded libraries, ordinary fetched repositories and independent format-only runs.

## 9. Verification and limitations

### What I ran

- `date -u` at the start and during the review.
- Read-only Git comparisons of `main..HEAD`, including `git diff --check`, which passed.
- **83 selected pytest cases passed** using an existing Python 3.12.13 environment from the parent checkout. Imports came from this worktree. Bytecode writing, pytest caching and automatic plugin loading were disabled.
- In-memory probes of sanitizer and warning classification, executable identification, environment cleanup and command replay, record parsing, protected inputs and worker cancellation.
- Isolated GCC, GNU Make and clang-tidy behavior checks.
- An isolated executable-lookup timing measurement.

### What I could not run

The sandbox was read-only and provided no writable temporary directory. The requested environment synchronization and full pytest invocation could not be completed. An attempt to use `uv` without synchronization also encountered the read-only cache lock. An earlier selected pytest invocation encountered eleven fixture setup errors requiring temporary directories.

I therefore did not execute the complete build, folder-removal, mount, process-tree, SIGKILL or end-to-end replay scenarios. Their findings above are based on code inspection and, where indicated, isolated probes.

I ran no changed copy of the protected process or folder modules.

**My first priority would be C1 through C6.** The current safeguards during recursive removal are substantial, but the ownership decision and subsequent writes still leave routes to irreversible loss of user files.
