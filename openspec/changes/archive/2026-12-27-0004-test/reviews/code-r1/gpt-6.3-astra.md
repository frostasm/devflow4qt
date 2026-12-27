---
reviewer: codex:gpt-6.3-astra:high
date: '2026-12-27'
commits: 78817837d5b20b23928177949833fc82a0277bbc
---

# Code review of `devflow4qt test`

**Range:** `54bc13b..7881783`
**Recommendation:** Request changes before merging.

I found **2 critical, 8 important and 6 minor findings**. The most serious concern is that the tool can run an old test list and report success. I also reproduced incomplete output, a narrow process-cleanup race, and incorrect advice about failed tests.

I used the project's goal and approved requirements to judge the implementation. I checked both rounds of design review and their verdicts. Where a finding concerns a previously discussed risk, I give the additional evidence or distinct failure case.

## Critical findings

### C1. A build can bring back a marked, obsolete test list

**Files:** `src/devflow4qt/testing.py:205–214,293–315`, `src/devflow4qt/build.py:350–375`

`before_building()` checks for obsolete test files. After building, `_tests_after_building()` notices that the files have changed and asks CTest again, but never checks the new set of files for obsolete registrations.

This matters even when the marking mechanism has worked perfectly.

**Example**

1. A project once registered the tests of `child`.
2. During the next configuration, the tool marks the child's old test file. The new root does not include `child`.
3. A build step configures the project again, this time including `child` but with its own testing switched off.
4. CMake leaves the marked child file in place. CTest lists and runs its old tests.

I reproduced the result calculation in memory using a saved CTest report and a simulated change in the reachable files. The obsolete child file was detectable by `old_files()`, yet the post-build path accepted it and returned:

```text
2 tests passed in build/dev (Debug)
```

There is a related case when a second configuration switches testing off altogether and leaves the formerly fresh root unchanged. The cached answer can then survive the second configuration.

**Proposed change**

Validate the reachable files again after building, before accepting either a cached list or a new answer. Track whether CMake regenerated the build during that step. If the tool cannot establish that the registrations belong to the final configuration, refuse the run.

A failure discovered after building should have status 1. Add regressions for a newly reachable marked child and for a second configuration that disables testing.

The implementation and the design's invalidation rule are insufficient for D13 and the requirement “Tests of an earlier run”.

### C2. A previously unreachable external child can escape marking entirely

**File:** `src/devflow4qt/ctest.py:151–189,210–226`

The pre-configuration inventory consists of files physically below the build folder and files reachable through previously known `subdirs()` commands. It cannot cover a previously unreferenced child whose binary directory lies elsewhere.

**Example**

Consider a project with:

```cmake
if(WITH_CHILD)
    add_subdirectory(child "${CMAKE_SOURCE_DIR}/outside")
endif()
enable_testing()
add_test(NAME root COMMAND true)
```

The child's `CMakeLists.txt` calls `enable_testing()` only with `CHILD_TESTS`.

Run these commands in sequence:

```sh
devflow4qt build -DWITH_CHILD=ON -DCHILD_TESTS=ON
devflow4qt build -DWITH_CHILD=OFF
devflow4qt test -DWITH_CHILD=ON -DCHILD_TESTS=OFF
```

The first command leaves `outside/CTestTestfile.cmake`. The second removes its reference from the root without marking it. The third cannot discover that file before configuring. Afterwards the file becomes reachable, carries no mark, and can be accepted as current.

I verified the underlying stale-file behavior against saved reports from nine CMake versions. I did not execute this external-folder variant end to end.

The second design verdict allows marking generated files outside the build folder. That decision does not address an external file that was **unknown when marking took place**.

**Proposed change**

Keep generation evidence for newly reachable files. When an external generated file was outside the initial inventory and its freshness cannot be established, stop with an explanation. One possible implementation is to mark the newly discovered candidates and configure again before trusting them.

Add the three-command regression above. `tests/test_ctest.py:346` currently covers only the physically contained child.

## Important findings

### I1. The file scanner can offer removal of another project's test list

**Files:** `src/devflow4qt/ctest.py:171,187–198,265–275`, `src/devflow4qt/testing.py:392–407`

`_subfolders()` looks for a complete `subdirs()` command on each physical line. It does this even when the surrounding file is uncertain and even inside multiline arguments or bracket comments.

**Example**

A test file contains:

```cmake
add_test("echo" "/bin/echo" "prefix
subdirs([[/other/build]])
suffix")
```

The middle line is an argument to `echo`. `_subfolders()` nevertheless returns `/other/build`. I verified this with the actual function, including the equivalent bracket-comment case.

If the other folder contains a CMake-generated test file, the tool can append its mark there. When that reference remains in the scanned text, the resulting advice can include:

```text
rm /other/build/CTestTestfile.cmake
```

CTest would never have followed that reference.

This is a different issue from the accepted decision to handle genuine external child directories. Here the tool invents the relationship.

**Proposed change**

Recognize directory references only where statement boundaries are established. Track multiline quoted and bracketed content, or conservatively stop following references across uncertain statements. Never offer removal based solely on such an uncertain reference.

Add tests containing apparent `subdirs()` commands inside multiline arguments and comments, asserting that the unrelated file remains byte-for-byte unchanged.

### I2. An interrupted listing can cause the next listing to destroy the previous log

**File:** `src/devflow4qt/ctest.py:333–355`

The fixed backup name and unconditional `log.replace(aside)` make recovery unsafe across invocations.

**Example**

After an interrupted listing, the directory contains:

```text
LastTest.log                 empty listing log
LastTest.log.devflow4qt      previous complete test log
```

The next listing replaces the complete backup with the empty log. Its `finally` then restores the empty log. The previous complete log is gone.

I reproduced this sequence with an in-memory implementation of the path operations used by `_log_kept()`.

The earlier verdict accepts leaving the previous log beside its ordinary location when the tool is killed. The new evidence is that a later invocation can overwrite that surviving copy.

There is also no error translation around restoration in lines 352–355. An unsuccessful restore can escape as an `OSError` and produce a traceback.

**Proposed change**

Preserve an existing recovery file before moving anything. Use a unique backup or an explicit recovery procedure under the build lock. Convert restoration failures into `ToolError` messages that name the surviving copy and explain how to recover it.

Test two consecutive invocations with the interrupted state between them.

### I3. Unbuffered output silently loses bytes with a slow blocking reader

**Files:** `src/devflow4qt/output.py:236–242`, `src/devflow4qt/process.py:343–352`

`stream.buffer.write(text)` can return fewer bytes than requested. With unbuffered Python, that buffer is a raw file object. The return value is ignored.

The periodic alarm installed by `_watched()` makes a partial write possible even when the pipe uses ordinary blocking I/O.

**Reproduced example**

I ran the unchanged `run()` with `lines=bool` and the command:

```sh
printf '%080000d\n' 0
```

The reader used a 4,096-byte pipe and waited 1.5 seconds before reading.

| Python output mode | Bytes received | Return status |
|---|---:|---:|
| Buffered | 80,001 | 0 |
| `PYTHONUNBUFFERED=1` | 4,096 | 0 |

The remaining 75,905 bytes disappeared without a diagnostic.

This also affects the output of a failed CTest test. The known limitation concerning nonblocking output does not apply to this reproduction.

**Proposed change**

Write the remaining bytes in a loop using a `memoryview`, checking the number written on each iteration. Preserve the existing stop and output-error behavior.

Extend `tests/test_process.py:969` with an unbuffered subprocess and a deliberately slow blocking reader. Require exact byte equality.

### I4. The final wait leaves a signal window in both captured paths

**Files:** `src/devflow4qt/process.py:301–312,225–227,428–436`

The captured path checks for a stop at line 303. It then enters `keeper.wait()` outside the cleanup exception handler. A signal arriving between those operations closes the control pipe, but the keeper may already have exited successfully.

The subsequent stop is reported without cleaning up the remaining session.

**Reproduced example**

I used the unchanged process implementation with a short-lived helper:

```sh
sleep 0.5 </dev/null >/dev/null 2>&1 & echo $!
```

I timed SIGTERM at entry to `subprocess.Popen.wait()` using Python's profiling interface. I verified the helper's session and state through `/proc`.

| Path | Result | Helper immediately afterwards |
|---|---|---|
| `run(..., lines=...)` | `Stopped(SIGTERM)` | Sleeping in the keeper's session |
| `ask(..., lock=...)` | `Stopped(SIGTERM)` | Sleeping in the keeper's session |

Both helpers ended naturally shortly afterwards.

The previously rejected finding concerned successful commands deliberately leaving helpers behind. This reproduction concerns an invocation reporting that it **was stopped**. The new implementation explicitly promises cleanup in that case at lines 275–276, and `tests/test_process.py:1083` already tests the neighboring timing.

**Proposed change**

Keep the keeper's identity reserved through the final stop decision. Use a non-reaping observation of its exit where available, perform necessary session cleanup, and reap it afterwards. Cover the boundary immediately before the final wait in both captured paths.

### I5. Cleanup after a killed keeper can use a recycled process number

**File:** `src/devflow4qt/process.py:225–226,293–295,311–312,434–435`

The comment introducing the lifetime pipe correctly explains why collecting the keeper too soon is dangerous. The normal return path nevertheless collects it before checking whether it was killed and calling `end_session()`.

**Example**

The keeper receives SIGKILL. Its session has already emptied. The parent collects it, becomes descheduled, and later calls `end_session()` with its former number. If that number has meanwhile become the identifier of an unrelated new session, cleanup can target its members.

The new locked-question path has the same ordering. This is a race identified by inspection. I did not attempt to force PID reuse.

**Proposed change**

Determine the keeper's termination status without releasing its identity, for example with Linux `waitid()` and `WNOWAIT`. Perform any required cleanup before the final reap. Consolidate this ordering inside the captured-process helper so callers cannot accidentally reverse it.

A regression should check the ordering of cleanup and collection without requiring actual PID reuse.

### I6. The progress filter removes lines that CTest cannot have printed

**File:** `src/devflow4qt/progress.py:48–71`

The tracker knows the total after the first result. It still accepts starts after all results have arrived, and accepts result counts greater than the total.

**Reproduced example**

With an inventory of `1: outer` and `2: inner`, I passed these lines through `Progress`:

```text
    Start 1: outer
1/1 Test #1: outer ....***Failed    0.01 sec
    Start 2: inner
2/1 Test #2: inner ....   Passed    0.01 sec
```

The implementation removed both lines concerning `inner`. It also temporarily reported `inner` as running.

After `1/1`, no further outer test can start. This is outside the accepted risk of a test exactly imitating a possible next CTest line.

A realistic variant is a failed selected test printing the output of a nested CTest whose test number and name happen to match an unselected outer registration.

**Proposed change**

Once the total is known, reject starts when completed and running tests already account for that total. Reject impossible result counts and totals. Such lines must remain visible and leave the tracker unchanged.

Add cases immediately following a genuine final result to `tests/test_progress.py`.

### I7. The help promises that an old executable cannot be tested

**Files:** `src/devflow4qt/testing.py:47–52`, `src/devflow4qt/build.py:371–375`, `docs/project-interface.md:20`

The help says:

> It configures and builds the project first, in every run, so no test checks an old program

The project interface correctly explains that the tool builds only the default target.

**Example**

```cmake
add_executable(check EXCLUDE_FROM_ALL check.c)
add_test(NAME answer COMMAND check)
```

Build `check` explicitly once. Change its source so the test should fail. Then run:

```sh
devflow4qt test answer
```

The default build need not rebuild `check`. CTest can run the old executable and the tool can report `1 test passed`.

`tests/test_test_result.py:329` covers the missing executable in a new folder. It misses the more dangerous case where the old executable exists.

**Proposed change**

Correct the help to state exactly what is built and explain that separately built or installed test programs must be kept current by the project or developer. Add a regression documenting the existing-executable case.

The help is wrong here. Building the default target is consistent with the documented project interface. Expanding the build automatically to other targets would require a separate decision.

### I8. A failure can produce a rerun command that the tool itself refuses

**Files:** `src/devflow4qt/testing_result.py:148–183`, `src/devflow4qt/ctest.py:424–445`

The rerun selection checks the number of failures and whether their names are printable. It never checks whether their expression fits CTest's size limit.

**Reproduced example**

An unrestricted run or a label selection has one failing test whose name consists of 6,666 dots.

`_names_to_offer()` accepts that name. Passing it to the tool's own `expression()` produces:

```text
the names or labels are too many for CTest: they count 60001, and it takes 60000
```

Pasting the offered command therefore ends with 2 before testing anything.

A second problem occurs when the original selection itself contains a tab or newline. `_offered()` can return an empty string, leaving only `correct it and run the command again`. `tests/test_test_result.py:151–154` explicitly accepts this omission.

**Proposed change**

Apply the same expression-size check before choosing a reduced rerun. Fall back to the original command when the reduced selection is too large. Preserve shell-quotable tabs. For names containing actual line breaks, provide a safe one-line representation or explicitly explain why the original invocation must be repeated.

The current behavior conflicts with the requirements “Failed tests again” and “Offered commands”.

## Minor findings

### M1. The sanitizer notice can name a test that did not run

**File:** `src/devflow4qt/testing_variables.py:140–150`

The code converts passing report entries to a set of names. Every registration with a matching name is then considered to have passed.

**Reproduced example**

Two registrations are called `io`. The first has a property setting `UBSAN_OPTIONS=halt_on_error=0`. The second has no such property. Only the second runs and passes.

With that inventory and one passing report entry, `tell_who_goes_on()` prints:

```text
UBSAN_OPTIONS is changed by the test 'io', so undefined behavior there is only a message in LastTest.log and no failure
```

The selected test did not change the variable.

**Proposed change**

Use the known selection when attributing results. Where duplicate registrations or fixtures leave the attribution uncertain, avoid claiming that a particular test changed the variable. Add a duplicate-name case with different properties and an unequal selection.

### M2. A failure to remove the report has the wrong exit status

**Files:** `src/devflow4qt/testing.py:335–343`, `tests/test_test.py:470–483`

The report is removed after the build. A removal failure returns `Status.WRONG`, which is 2.

**Example**

`Testing/Temporary/devflow4qt.xml` is a directory. The tool configures and builds, then reports that the report cannot be removed and exits with 2.

ADR-0002 reserves status 2 for errors found before anything is built.

**Proposed change**

Return status 1 for this post-build failure, or perform an appropriate preflight check before building while retaining the final removal immediately before CTest. Correct the test expectation accordingly.

### M3. A failed listing can omit the command that failed

**Files:** `src/devflow4qt/ctest.py:320–329`, `tests/test_ctest.py:700–717`

The listing command is printed when CTest returns an error or unusable JSON. An exception raised by `ask()` bypasses `output.failure()`.

**Example**

A discovery program hangs for ten minutes. The last line is:

```text
devflow4qt: ctest gave no answer within 600 seconds; try it again
```

The user never receives the command needed to investigate that particular listing.

**Proposed change**

Catch `ToolError` from the listing operation, print `asking.text()` once, and propagate the failure. Preserve the separate behavior for an intentional stop. Extend the timeout test to inspect stderr.

### M4. Pipe allocation can leak descriptors and produce a traceback

**File:** `src/devflow4qt/process.py:287–292`

The list comprehension creates all pipes before registering any cleanup callbacks. If a later allocation fails, previously allocated descriptors are lost.

**Reproduced example**

In an isolated Python process, I temporarily reduced its open-file limit to 10 and called `ask()` with a lock descriptor. It raised:

```text
OSError: [Errno 24] Too many open files
```

Two additional descriptors remained open after the call.

**Proposed change**

Create one pipe at a time and register both ends immediately. Translate allocation errors into a `ToolError` explaining the resource shortage. Add a regression that compares the descriptor inventory before and after partial allocation failure.

### M5. Some tests depend on the caller's environment and pipe capacity

**Files:** `tests/test_process.py:1139–1149`, `tests/test_test_output.py:169–191`, `tests/test_test_dry_run.py:163–175`

Three reproducibility problems stand out.

| Test | Example failure | Proposed change |
|---|---|---|
| `test_all_that_waits_at_the_end_of_the_keeper_is_shown` | The callback waits for the keeper to exit before reading a subsequent 50,000-byte write. On an 8 KiB pipe the writer cannot finish, so the keeper cannot exit. | Size the payload from `F_GETPIPE_SZ` or explicitly establish the required capacity. |
| `test_everything` and terminal output | An inherited `CTEST_PARALLEL_LEVEL=3` allows `net` to start before `io`, invalidating the asserted order. | Clear this variable or explicitly request one job where order matters. |
| `test_the_command_of_a_dry_run_is_that_of_the_real_one` | An inherited `UBSAN_OPTIONS=print_stacktrace=1` changes the expected literal command prefix. | Clear caller sanitizer options in the fixture and test their preservation separately. |

The shared environment fixture at `tests/conftest.py:22,64` does not clear `CTEST_*` or `UBSAN_OPTIONS`.

The pipe capacity on this computer was 65,536 bytes. The first test's assumption happens to hold here.

### M6. The help leaves out changes and limitations that a new user needs

**Files:** `src/devflow4qt/testing.py:46–101,116–136`, `README.md:68–86`

In addition to the old-executable promise in I7, the help omits several material details:

- The minimum CMake version is 3.21.
- A real run can append comments to generated test files before configuration, including when configuration subsequently fails.
- `--verbose` can expose values of environment properties registered by the project, as D11 explains.
- A label beginning with a dash can be supplied as `--label=-quick`.
- A dry run does not establish that the requested tests exist.

The description also says that it configures and builds in every run, although certain invalid selections intentionally prevent the build.

**Example**

A user reading only `test --help` can reasonably expect `devflow4qt test --label -quick` to work and a failed configuration to leave the previous test files untouched.

**Proposed change**

Add a short paragraph covering these limitations and side effects. Keep the examples, but include a dash-prefixed name or label. Extend the help tests beyond checking option spellings, defaults and line widths.

## Additional observations

### Results and selections

The ordinary result calculation is appropriately conservative. I found no additional false success in the following cases with a stable inventory and an ordinary CTest report:

- Exact names and labels, including repeated arguments.
- Multiple registrations of the same name.
- A skipped chosen test with a passing fixture.
- All selected tests disabled.
- A failed setup and its blocked dependent.
- A missing chosen entry, absent report or syntactically truncated XML report.
- A failed build with an executable left from an earlier build.

The principal remaining correctness risk is establishing that the inventory and executable actually belong to the intended build.

One diagnostic deserves particular care. When two distinct registration names become identical after XML whitespace normalization, the conservative calculation can establish only that a chosen pass is uncertain. `_none_passed()` at `testing_result.py:186–200` can nevertheless state that the passing entry was a fixture. I would describe the ambiguity explicitly while preserving the unsuccessful exit status.

### Offered commands

I verified a POSIX-shell round trip containing a relative project path, a definition with spaces, shell metacharacters, a literal quote, multiple dash-prefixed labels and names following `--`. The resulting arguments matched the originals.

The ordinary quoting and placement of `--` are sound. I8 concerns the choice to offer a particular command, rather than its shell escaping.

### Code structure

I would keep the separation between `testing.py`, `ctest.py`, `testing_result.py` and `testing_variables.py`. The `Steps` extension also preserves a single build flow and a single lock scope.

Two small changes would make maintenance easier:

- `ctest.py:293–298` reconstructs the listing arguments by examining overlapping pairs of words. An option-like build-type value can itself be interpreted as an option. Construct the shared argument prefix once and use it for both commands.
- `testing.py:218–219,260–270` determines sanitizer use repeatedly for the same `Ready` instance. Compute the decision once per phase and pass it to command construction. This also avoids repeatedly scanning a large CMake model.

Neither warrants a broader restructuring.

## Verification performed

I read the repository rules, development guide, goal, decision index, project interface, both requested specifications, design and decisions, both design-review verdicts, and the supplied CTest trial notes. I inspected the implementation and test changes in the requested range, including the PICT model and test rules.

**178 tests passed** using the existing Python 3.12.13 environment, with imports directed to the reviewed worktree, bytecode writing disabled and pytest's cache disabled. These comprised 172 selection, result, progress and variable tests and six additional process tests.

I also performed focused checks of the unchanged process implementation, descriptor inheritance and allocation failure, unbuffered output, signal timing, shell argument round trips, report interpretation, and saved CTest results. The interrupted-log and changed-inventory examples used in-memory simulations of filesystem state.

No repository files, commits or Git state were changed.

## Verification not completed

The sandbox mounted both the repository and `/tmp` read-only. Consequently, I could not perform `uv sync --locked`, run the requested complete parallel pytest suite, generate fresh CMake projects, or execute the proposed end-to-end stale-file regressions.

I did not force PID recycling or run a changed copy of either process-management module.

The review started at **13:14:46 UTC** and was completed within the requested 38-minute limit.
