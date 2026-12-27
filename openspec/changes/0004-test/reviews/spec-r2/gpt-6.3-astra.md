---
reviewer: codex:gpt-6.3-astra:high
date: '2026-12-27'
commits: fbf6e949610193ee086363adf773a227eafa6c3d
---

# Second review of `devflow4qt test`

**Verdict — changes are needed before approval.**

The corrections resolve several findings of the first review. In particular, the requirements now cover an earlier discovery list, the build-folder lock during testing, the CTest supplied with CMake, shared fixtures, and a selection consisting entirely of disabled tests.

I found **2 critical, 8 important and 3 minor findings**. The most serious remaining problems are a successful result for an incomplete selection and the absence of a reliable boundary for refusing a selection before the build.

I would keep the proposed command-line interface, the default build, literal selection, one execution of the selected tests, and the exclusion of test presets.

The review started at **08:51:07 UTC on 2026-12-27**, according to `date -u`. No files or Git state were changed.

Line numbers below refer to `openspec/changes/0004-test/specs/test/spec.md` unless another file is named.

## Critical findings

### 1. Configuring alone cannot be established from the commands in the test files

**No such test, lines 57–77. Project without tests, lines 79–90. Decision D03.**

The correction closes the particular problem of an old GoogleTest discovery list. It leaves open what the tool must know before it can safely refuse a name, a label or an empty project.

A `CTestTestfile.cmake` containing only `add_test()`, `set_tests_properties()` and `subdirs()` describes registrations at the time the file is read. It cannot establish that the build will leave them unchanged.

For example, a project can have an ordinary test file containing only `add_test("existing" ...)`, and an `ALL` target that runs a program which appends another registration to that file. Before the build, the file satisfies the proposed restriction. Refusing the new name prevents the build that would register it.

There are less unusual problems too.

- A child reached through `subdirs()` can contain an `include()` or `discover_tests()`.
- A child can be outside the build folder being searched.
- An `add_test()` restricted to a configuration can generate an `if()` in the test file.
- A project can have no registrations until discovery runs, including a discovery which eventually returns an empty list.

The last case also contradicts the unconditional scenario “No test”, which requires status 2 and no build.

**Evidence.** I read the generated files of probes 4 and 6 and the CMake 4.4.5 documentation for `discover_tests()`, `TEST_INCLUDE_FILES` and `add_test()`. The example of a build step appending registrations is a constructed counterexample, not a project I ran.

**Suggested replacement**

> After configuring, the tool SHALL refuse an invalid selection or an empty project with status 2 before building only when the registrations and their labels are known to be complete for this configuration. When this is uncertain, it SHALL build first and obtain the registrations again. An invalid selection or an empty project found then SHALL end with 1. An earlier list SHALL NOT establish completeness.

The design can recognize a conservative subset of generated test files, following every referenced directory. Anything outside that subset must lead towards building first. If the intended guarantee includes projects that replace otherwise ordinary test files during the build, the early refusal cannot be guaranteed from these files alone.

Narrow “No test” to a project without discovery whose configuration registers no tests. Add another scenario for discovery that returns no tests after building.

### 2. A successful CTest execution can omit a requested test

**Chosen tests, lines 37–39. No such test, lines 57–60. Result of the tests, lines 92–111. Decision D04.**

The new condition requires one pass, no failures and no CTest error. It still permits success for an incomplete result.

Consider `devflow4qt test a b`. Discovery reports both names. When CTest processes the project again for execution, a discovery script reports only `a`. It passes. CTest can return 0, one test has passed, and none has failed.

This can happen with an included script that obtains cases from an external program or a changing collection of test data. CTest 4.4 also supports discovery at test time itself.

A second example needs no changing list. The selected `io` is skipped, but its automatically added setup and cleanup tests both pass. Counting those two passes satisfies the new success condition even though none of the tests the user selected passed.

This leaves part of the first review's GPT finding 3 open. A successful status from CTest does not establish that the requested work was done.

**Evidence.** Read in the CTest documentation, including the rules for fixtures and discovery. I did not run the changing-discovery example.

**Suggested replacement**

> The tool SHALL end with 0 only when CTest has finished successfully, the results account for the selected registrations and their fixtures, at least one selected test has passed, and none has failed. A missing or incomplete result SHALL end with 1. The last line SHALL say which results are missing, or that their number is unknown. Passing fixtures added by CTest SHALL NOT by themselves make the run successful.

Add both examples as scenarios. The comparison must account for repeated registrations of the same name.

## Important findings

### 3. The configuration used to discover and run tests is missing

**Test, lines 8–11. No such test, lines 57–60.**

The tool promises to run the tests of the chosen build. The CTest configuration can change which tests exist, even with a single-configuration generator.

The additional saved probe 6 contains a Ninja build with `CMAKE_BUILD_TYPE=Release` and this registration:

```cmake
add_test(NAME only-release CONFIGURATIONS Release COMMAND true)
```

Its generated `CTestTestfile.cmake` guards the registration with a condition on `CTEST_CONFIGURATION_TYPE`. The two saved XML reports contain three tests and two tests respectively. `only-release` is the difference.

I also ran CTest 4.4.5 in script mode. The configuration was empty without `-C`, `Release` with `-C Release`, and `Debug` with `-C Debug`.

An implementation can therefore build Release, omit the Release-only test, and report success. A named selection can instead receive a mistaken “No such test”.

**Suggested replacement**

> When CMake has given the build a configuration, the tool SHALL use that configuration both when asking CTest for the tests and when running them. When the build has no configuration, it SHALL leave the configuration unspecified.

Add a Release build with one unrestricted test, one Release-only test and one Debug-only test. Check both the complete run and a selection by name.

This was also suggested in GPT finding 16 of the first review. The saved generated file now supplies direct evidence.

### 4. CTest and its JUnit report count failures differently

**Result of the tests, lines 92–107. Failed tests again, lines 113–128.**

The wording “as CTest counts them” has two different answers in the supplied results.

I parsed `probe5/F/b/j.xml` with Python's standard library and compared it with `LastTestsFailed.log`.

| Registration | JUnit result | Required result |
|---|---|---|
| `setup` | fail | failed |
| `use` | notrun, fixture dependency failed | failed |
| `gone` | notrun, unable to find executable | failed |
| `loud` | fail | failed |
| `skipped` | notrun, `SKIP_RETURN_CODE=77` | skipped |
| `off` | disabled | switched off |
| `env` | run | passed |

The JUnit totals are **2 failures and 3 skipped**. CTest's failure log lists **4 failures**. The required summary is 1 passed, 4 failed, 1 skipped and 1 switched off.

Probe 6 supplies another genuine skip reason, `SKIP_REGULAR_EXPRESSION_MATCHED`. CTest also documents a missing `REQUIRED_FILES` entry as a failed test with status “Not Run”.

An implementation that treats every JUnit `<skipped>` element as a skip will offer the wrong rerun command too.

**Suggested replacement**

> The summary SHALL count each selected registration once, including fixtures added by CTest. A registration that CTest records as failed counts as failed even when its program did not start. A test skipped by a skip condition and a disabled test count separately. Neither counts as passed. When CTest cannot supply complete results, the tool SHALL report that fact and end with 1.

Add a scenario combining a genuine skip, a failed fixture dependency and a missing executable. Check the four counts and the offered rerun together.

### 5. Exact reruns are not always expressible by the command

**Failed tests again, lines 113–124. Chosen tests, lines 37–39. Decisions D02 and D10.**

The new D02 says that all registrations of the same name run. The rerun requirement and its scenario still promise only the failed registrations.

Probe 5 supplies an actual counterexample. In `U/b/Testing/Temporary/LastTest.log`, the first `same` runs `true` and passes. The second runs `false` and fails. `LastTestsFailed.log` identifies only registration 2.

The offered command `devflow4qt test same` necessarily selects both. No combination of the proposed options distinguishes them when their labels are the same.

D10 introduces another contradiction. If the original command explicitly named eleven tests and all failed, repeating that command necessarily names them. D10 requires the original command and no names.

The limit of ten also does not ensure that an expression fits. In CTest 4.4.5 script mode I obtained `Expression too big` with ten names of approximately 6,600 characters each. Ten of approximately 6,500 worked.

**Suggested replacement**

> After a completed run with failed tests, the last line SHALL offer a command that rebuilds the same project and selects the failed names with their fixtures. When this also selects other registrations of the same name, the message SHALL say so. When more than ten registrations failed, or a working selection cannot be expressed in one command, it SHALL offer the original command instead, without adding a list of failures.

For “Two failures”, specify distinct names and allow their fixtures. Add the duplicate-name example and a run started with more than ten explicit names.

This keeps D02 and the useful limit of D10.

### 6. The output filter cannot always distinguish progress from diagnostics

**Output of the tests, lines 130–144. Decision D05.**

The new scenario catches a filter which removes every line containing `Passed`. A filter which checks the number and name against the outer test list still passes that scenario. It can remove a real diagnostic when a nested run uses the same names and numbers.

The supplied JUnit report cannot always settle the question. The output of `loud` ends with a truncation notice at 307,200 bytes.

I constructed two synthetic parallel executions with three registrations. The first and third fail, the second passes. In one execution the first failure prints a copy of the second and third result lines. In the other, the third failure prints the copy. Long diagnostic prefixes hide the difference from the truncated report.

The two executions had:

- identical unfiltered console text;
- identical first 307,200 bytes of each failure's output;
- different correct filtered text.

Thus the console stream, the default JUnit output and the exit status do not always contain enough information for the unconditional promise.

**Suggested replacement**

> The tool SHALL preserve the failure diagnostics and errors that CTest prints. Without `--verbose`, into a pipe or a file, it SHALL omit CTest's individual start and success messages when it can distinguish them from diagnostics. When the distinction is uncertain, it SHALL keep the text.

Strengthen the scenario with a nested line whose number and name also belong to the outer run. Add a failure longer than the normal JUnit output limit and verify both ends of its diagnostic.

The choice of how to obtain unambiguous output belongs in the design.

### 7. An interrupted run need not have a final report or an exact list of running tests

**Stopped tests, lines 187–192. Result of the tests, lines 92–95. Failed tests again, lines 113–116. CLI, lines 269–285.**

An interrupted CTest process need not finish writing its XML report. A report from an earlier invocation might still exist if the same destination is reused.

The progress stream gives an approximation of what was running. A test may have finished while its completion line is still waiting in a pipe. Another test may have started before the tool reads its start line. A full output pipe makes this particularly relevant. CLI already allows the last line itself to be missing in that case.

The current text simultaneously asks for an exact list of active tests, complete counts and a rerun of the failures.

**Evidence.** I read the process and keeper code and the recorded parallel output. I did not interrupt an ordinary CTest execution.

**Suggested replacement**

> After an interruption the tool SHALL end as `cli` requires. When it can still write its last line, it SHALL say that the run was interrupted and name the tests that CTest reported as started without a known result. When these are unknown, it SHALL say so. It SHALL NOT report the run as complete or use results from an earlier run.

Add a parallel scenario with two waiting tests and one completed test, and an earlier successful report. The completed test must not be reported as waiting when its completion was received.

### 8. The sanitizer defaults and the project's changes need an explicit order

**Findings of the sanitizers, lines 146–165. Test, lines 9–10. Proposal, line 13. Decision D06.**

“Each option that the caller or the preset sets ... SHALL win” cannot settle conflicting values.

For example, the caller supplies `halt_on_error=0` and the configure preset supplies only `print_stacktrace=1`. The existing build environment uses the preset's value for the whole variable. An implementation that merges the caller's individual options back into it produces a different result.

There is another gap. `ENVIRONMENT_MODIFICATION` can remove the variable or append an option without using `ENVIRONMENT`.

I exercised GCC 13's UBSan runtime from Python children started through CTest 4.4.5 script mode. I used `cmake -E env --modify` for the modification operations.

| Effective setting or change | Overflow diagnostic | Child status |
|---|---|---:|
| `halt_on_error=1:print_stacktrace=1` | Yes | 1 |
| `halt_on_error=1:halt_on_error=0` | Yes | 0 |
| `halt_on_error=1:exitcode=0` | Yes | 0 |
| Append `:halt_on_error=0` to the default | Yes | 0 |
| Unset `UBSAN_OPTIONS` | Yes | 0 |
| Set `halt_on_error=0`, then reset to the inherited default | Yes | 1 |

Probe 3 independently demonstrates replacement by a real test's `ENVIRONMENT`.

The CTest documentation establishes that `ENVIRONMENT_MODIFICATION` applies after `ENVIRONMENT`. Its `reset` restores the value from `ENVIRONMENT` when present, otherwise the inherited value.

**Suggested replacement**

> For a build with undefined-behavior instrumentation, the tool SHALL supply `halt_on_error=1` as a default in the `UBSAN_OPTIONS` that the build environment gives CTest. Explicit options in that value SHALL take precedence. CTest SHALL apply each test's `ENVIRONMENT` and then `ENVIRONMENT_MODIFICATION` as usual. When either property changes or removes `UBSAN_OPTIONS`, a notice SHALL name the test and the variable and say that findings can be missed. The result of the test is the result reported by CTest.

Add scenarios with conflicting caller and preset values, an appended override, and an unset operation. Check that the next test still receives the original defaults.

Change proposal line 13 and D06 to promise the default and its effect in the absence of overrides. The unconditional promise that every finding fails the test remains impossible.

### 9. The headless default must cover discovery, with the effective environment

**Tests with windows, lines 167–177. Test, lines 9–10. Proposal, line 14. Decision D07.**

Adding the build to this requirement resolves the `POST_BUILD` case. The text still leaves a separate CTest query for discovery open.

A test program using `QApplication` and `gtest_discover_tests(... DISCOVERY_MODE PRE_TEST)` can need the platform while CTest is obtaining the list. An implementation that supplies `offscreen` only to the build and the eventual execution can pass the existing scenarios and fail during discovery.

A second wrong implementation decides from the caller's environment before applying the preset. A preset supplying `DISPLAY=:99` or `QT_QPA_PLATFORM=minimal` then loses its intended effect.

A test that sets only `DISPLAY` through `ENVIRONMENT` also inherits the earlier `offscreen` choice. CTest does not recompute that choice.

**Evidence.** Read in the installed GoogleTest module, CTest property documentation and the saved Qt 6.8.3 probe. I verified `set` and `unset` of the platform through the CMake environment modification operations.

**Suggested replacement**

> After applying the configure preset to the caller's environment, when `DISPLAY`, `WAYLAND_DISPLAY` and `QT_QPA_PLATFORM` all have no value, the tool SHALL supply `QT_QPA_PLATFORM=offscreen` to the build, test discovery and test execution. CTest's per-test environment changes SHALL still apply. The printed commands SHALL show the default where it is supplied.

Add discovery that needs Qt, a preset supplying a display, and a test changing the platform through `ENVIRONMENT_MODIFICATION`.

Proposal line 14 can simply say that the tool chooses the offscreen platform by default without a display. The platform cannot ensure that every window test works.

### 10. Two diagnostics still claim causes the tool cannot establish

**Project without tests, lines 79–90. Failed tests again, lines 114–128. `docs/project-interface.md`, line 20.**

The new project-interface row says that `BUILD_TESTING` explains why there are no tests. This remains part of first-round findings I11 and GPT 16.

A project can have `BUILD_TESTING=OFF` in its cache and use `WITH_TESTS` as its only switch. `BUILD_TESTING` controls the behavior of `include(CTest)` when the project uses that module. It does not control every project.

Likewise, an absent executable does not establish that the build does not make it. A project can build the executable and register its old path, or register a missing launcher.

Even the scenario using `EXCLUDE_FROM_ALL` needs the condition that no default target depends on the excluded program.

**Suggested replacement**

> When no tests are registered, the tool SHALL suggest checking top-level `enable_testing()` and the project's options for enabling tests. When the cache has `BUILD_TESTING` off, it SHALL offer the command with `-DBUILD_TESTING=ON` for projects that use this option.
>
> When CTest cannot find a program after the build, the last line SHALL name it and suggest checking the registered command, its build target or its installation.

For the project-interface row:

> The tool reads the registered tests, their labels and their CTest properties. Some registrations are available only after building. It uses the cached value of `BUILD_TESTING` for advice when there are no tests.

Keep the existing statements about the default target and test presets.

## Minor findings

### 11. The rerun scenario checks the first log too late

**Together with CTest, lines 33–35. Dry run of the tests, lines 179–185.**

The scenario asks for the first run's complete log after a second CTest execution. Plain CTest writes its log again. In probe 5, the seven-test JUnit report remains, but `LastTest.log` contains only the later execution of `env`.

The dry-run scenario's “log ... is still there” also permits an implementation that empties that log. Probe 1 has a 121-byte `LastTest.log` containing only the opening and closing lines, alongside the intact failure list.

**Suggested replacement**

> Immediately after `devflow4qt test` ends, CTest's log contains the output of the tests of that run and its failure list names the failures. A subsequent `ctest --rerun-failed` in the same folder runs those failures and their fixtures.

For the dry run, require the contents of the previous log and failure list to remain unchanged. Include a discovery program whose invocation can be observed.

### 12. The jobs scenario accepts a serial implementation

**Jobs of the tests, lines 29–31. Decision D09.**

An implementation that supplies `-j 1` whenever the user supplies `-j 2`, and otherwise respects `CTEST_PARALLEL_LEVEL`, passes both assertions.

Conversely, “all four do” is not guaranteed for tests with `RUN_SERIAL`, `RESOURCE_LOCK`, multiple `PROCESSORS` or a limiting job server.

**Suggested replacement**

> **WHEN** four independent tests each need one job, no other limit applies, `CTEST_PARALLEL_LEVEL=4` is set, and `devflow4qt test -j 2` runs
> **THEN** two tests overlap and never three, and without `-j 2` all four can overlap.

A synchronization point in the test programs makes this observable without relying on four one-second sleeps starting at nearly the same time.

### 13. Several selection errors still have no distinguishing scenario

**Chosen tests, lines 37–55. No such test, lines 57–77.**

The corrections improve the selection scenarios considerably. These wrong implementations can still pass them:

| Wrong implementation | Scenario to add |
|---|---|
| Matches labels by substring | With labels `fast` and `fastest`, `-L fast` selects only the former. |
| Ignores an unknown label if another matches | `-L quick -L quik` refuses the selection and runs nothing. |
| Checks names and labels independently but accepts an empty intersection | `io` has `quick`, `net` has `slow`. `test io -L slow` runs nothing and explains the conflict. |
| Treats a dash-leading name as an option after `--` | `test -- -special` runs the registration named `-special`. |
| Accepts a successful run in which all tests were skipped | The only selected test returns its `SKIP_RETURN_CODE`. Status is 1 and the summary says one skipped. |

**Suggested replacement**

> Every given name and every given label SHALL exist. Matching SHALL be exact and case-sensitive. A selection with no common match SHALL be refused even when every name and label exists separately.

Add the cases above to the corresponding requirements. For the invalid selections, use ordinary registrations known after configuring and require status 2.

## What one CTest execution can provide

For a completed execution with stable registration, the proposed approach is workable with the qualifications above.

| Promise | Evidence available |
|---|---|
| Complete failure diagnostics | The recorded `--output-on-failure` output, subject to preserving it during filtering. |
| Passed, failed, skipped and disabled counts | Individual JUnit results and their reasons, checked against CTest's status and the expected registrations. |
| Failed names | Individual results, including unsuccessful registrations whose programs never started. |
| Plain CTest reruns | CTest's own failure history, preserved after the execution. |
| Parallel scheduling and fixtures | One execution of the selected registrations by CTest. |
| Exact active tests after interruption | No general guarantee from these outputs. Only observed starts and completions are available. |
| Complete output reconstructed from the default JUnit report | Impossible for the long diagnostic recorded in probe 5. |

A separate discovery query may be necessary. It must not be confused with a second execution of the selected tests. A query after execution can destroy the log that the user expects to inspect.

## What can be simpler

1. **Combine the rules for invalid selections and empty projects.** They share the same decision about completeness and exit status. Keep separate diagnostic scenarios.
2. **Define success and counting once.** Refer to CTest registrations and their reported outcomes. There is no need to interpret Qt Test or GoogleTest's own individual case counts.
3. **Make the rerun promise conditional on known failures.** A discovery error, an interruption and an all-skipped run need an explanation. They need no invented list of failures.
4. **State the environment order once.** The effective build environment comes first, followed by the tool's defaults and CTest's per-test changes. The two special requirements then only need to describe their respective defaults.
5. **Leave the choice of CTest options and report format to the design.** The observable promises are selection, diagnostics, counts, reruns and preservation of plain CTest operation.

I found no scenario that inherently requires administrator rights on Linux. Several need narrower preconditions or a different observation, as noted above.

## Evidence and limits of this review

**I read** the root instructions, development guide, goal, all owner decision records, project interface, OpenSpec configuration and workflow, the complete `cli` and `build` specifications, the three proposed documents, both first-round reports and their verdicts, and the corrections in commit `fbf6e94`. I also inspected the relevant build, environment, process and test-rule code, installed CMake 4.4.5 documentation, the shared experiment notes and the available probe results, including the additional probe 6.

**I tried** the following without creating files:

- CTest 4.4.5 script mode with different configurations.
- CTest's regular-expression engine with long selections.
- GCC 13's UBSan runtime through Python 3.12 children of CTest script mode, including option replacement, appending, resetting and unsetting through CMake's environment operations.
- Parsing the existing JUnit reports and comparing them with the recorded failure lists.
- A synthetic ambiguity test for parallel output filtering.

**I could not independently run ordinary CTest project executions.** The sandbox mounts the repository and temporary storage read-only. I therefore did not copy or execute the supplied projects. The complete Qt window run, the ordinary CTest scheduling and fixture runs, log replacement, and actual interruption behavior are assessed from supplied evidence and documentation. The build-step registration and changing-discovery examples are reasoned counterexamples.

The first two findings should be settled before the design starts. They determine when the tool can honestly refuse work and when it can honestly report success.
