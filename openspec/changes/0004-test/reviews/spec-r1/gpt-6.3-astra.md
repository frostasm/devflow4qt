---
reviewer: codex:gpt-6.3-astra:high
date: '2026-12-27'
commits: 1765d79a8f806620e03fda7be62f8f9b816b4ba6
---

# Requirements review of `devflow4qt test`

**Verdict: changes are needed before approval.** I found three critical problems. A valid test can be refused before it is built, a sanitizer finding can be hidden behind a successful result, and the result rules permit success when CTest has failed to establish what ran.

The proposed command is otherwise a good fit for the project. I would keep building first, literal names and labels, fixture handling, the existing build options and the exclusion of test presets.

## Scope and evidence

I started at **08:37:43 UTC on 2026-12-27**, as reported by `date -u`. The review is within the requested time limit.

I read `AGENTS.md`, `DEVELOPMENT.md`, the goal, all the decision records, the project interface, the OpenSpec instructions and configuration, the complete `cli` and `build` specifications, all three documents of change `0004-test`, and `git show HEAD` for commit `1765d79`. I also inspected the relevant implementation of `build`, the process and locking code, and the general test rules.

I read the supplied experiment notes, the project sources and the available results of probes 1–4.

**Experiments I ran** used CMake and CTest 4.4.5, the installed Qt 6.8.3, Python 3.12 and GCC 13 sanitizer runtimes. I ran scripts through standard input, checked regular expressions through a POSIX shell, exercised the GoogleTest module with file operations replaced by in-memory observations, and checked environment inheritance and sanitizer behavior.

**Limit of the experiments.** The filesystem sandbox mounts even the temporary directories read-only. I could not copy and build the supplied projects or run a new ordinary CTest suite. Where results come from the supplied runs or documentation, I identify them below. I made no file or Git changes.

Line references named **Test** refer to `openspec/changes/0004-test/specs/test/spec.md`. **CLI** and **Build** refer to their respective specifications.

---

## Critical findings

### 1. The list before the build can be complete, incomplete or obsolete

**Test 9–11, 49–75. Decisions D03 and D04. Project interface 20.**

The requirement makes the exit status depend on when a missing name or label can be recognized. It does not say what establishes that the list is complete.

A successful `ctest --show-only=json-v1` does not establish that.

Consider a developer who has already built a GoogleTest program containing `Suite.one`. The developer adds `Suite.two` and runs:

```sh
devflow4qt test Suite.two
```

The previous discovery result still contains only `Suite.one`. Rejecting the name with status 2 prevents the very build that would register it.

There are several distinct cases.

| Registration | What can be known after configuring |
|---|---|
| Ordinary `add_test()` | The name and properties can be known even when the executable is missing. |
| `add_test()` in a subfolder | The same, through the subdirectories registered with CTest. |
| `gtest_discover_tests()` with `POST_BUILD` | The previous list or a placeholder can be present. |
| `gtest_discover_tests()` with `PRE_TEST` | Asking CTest can itself start an existing executable. |
| `TEST_INCLUDE_FILES` | A script can compute arbitrary names, labels and properties when CTest runs. |
| CMake 4.4 `discover_tests()` | CTest runs a discovery command to obtain the tests. |

I exercised the installed `GoogleTest.cmake` with the operations that would generate files replaced by observations. The default mode generated the equivalent of:

```cmake
if(EXISTS "..._tests.cmake")
  include("..._tests.cmake")
else()
  add_test(unit_NOT_BUILT unit_NOT_BUILT)
endif()
```

The `PRE_TEST` variant also included the discovery script when the executable existed and the result needed refreshing. The supplied probe 4 demonstrates the same stale-list problem. CMake 4.4.5 documents the separate `discover_tests()` command in `Help/command/discover_tests.rst`.

Looking for names ending in `_NOT_BUILT` is insufficient. Probe 3 deliberately registers a genuine test with such a name. Looking only for `include()` in the top-level test file is insufficient too.

This also affects the scenario **No test**. A discovery script can register nothing before its program is built.

**Suggested replacement**

> After configuring, the tool SHALL reject a selection with status 2 without building only when it can establish that the current list of tests and labels is complete. A list that may depend on a build or on running a discovery program SHALL be checked after a successful build, including when an earlier build has left a list. When completeness is uncertain, the tool SHALL build before deciding. After the build, an empty list or an invalid selection SHALL end with 1. A failure to obtain the list SHALL end with 1 and name the failing program.

Add scenarios for a newly added test after an earlier build, changed labels, a discovery include in a subfolder, `PRE_TEST`, and CMake 4.4 discovery.

Keep the technical means of proving completeness in `design.md`. This is the hardest part of D03.

### 2. A sanitizer finding can still be reported as a pass

**Test 110–120. Proposal 13. Decision D06.**

The requirement promises that a reported sanitizer error makes a test fail. Setting inherited sanitizer variables cannot guarantee that.

The supplied probe 3 already contains a counterexample. Its `CMakeLists.txt:7` sets:

```cmake
set_tests_properties(own-options PROPERTIES
  ENVIRONMENT "UBSAN_OPTIONS=print_stacktrace=0")
```

With `UBSAN_OPTIONS=halt_on_error=1` in the environment of CTest:

- `overflow` fails.
- `own-options` passes.
- The saved `LastTest.log:31–35` contains the signed overflow diagnostic immediately followed by `Test Passed.`

CTest replaces the entire variable for this test. It does not merge the individual UBSan options.

I also exercised GCC's UBSan runtime directly from children of CTest script mode, supplying the same signed overflow event.

| `UBSAN_OPTIONS` | Diagnostic | Child status |
|---|---|---:|
| `halt_on_error=1` | Yes | 1 |
| `print_stacktrace=0` | Yes | 0 |
| `halt_on_error=1:print_stacktrace=0` | Yes | 1 |
| `halt_on_error=1:halt_on_error=0` | Yes | 0 |
| `halt_on_error=1:exitcode=0` | Yes | 0 |

There are further exceptions. A test can set `ENVIRONMENT_MODIFICATION`, use a wrapper that ignores its child's status, or use `WILL_FAIL` or `PASS_REGULAR_EXPRESSION`. CTest explicitly documents that the latter can ignore the process exit code.

The same limitation applies to `ASAN_OPTIONS` and leak detection. The current caller-options scenario covers only one way to defeat the default.

**Suggested replacement**

> For the tool's `asan` build, the tool SHALL supply sanitizer defaults that stop an instrumented program on a detected error and give it a failing exit status. An option explicitly set by the caller SHALL win over the corresponding default. The project may replace these settings for a test. When the tool knows that a test replaces a sanitizer variable, it SHALL name the affected test and variable and warn that findings can be missed. The result reported for the test SHALL be the result of CTest.

Add scenarios for an unrelated caller option, an explicit caller override, a test with its own `ENVIRONMENT`, and `ENVIRONMENT_MODIFICATION`. Include separate address and leak cases.

If the owner wants the stronger guarantee of D06 even for projects that override their sanitizer settings, that requires a separate decision about what overrides the project's test semantics. The current text cannot deliver it.

### 3. CTest can fail without a failed test

**Test 77–96. CLI 149–150, 165–169. Goal 29–31.**

The success condition is “when no test that ran has failed”. A failure before a test starts satisfies that wording too.

For example:

- A `TEST_INCLUDE_FILES` script cannot be read or calls `message(FATAL_ERROR ...)`.
- A discovery program fails.
- CTest rejects a resource specification.
- A requested test disappears between listing and execution.
- CTest is interrupted or cannot produce trustworthy results.

None requires an ordinary failed test. A wrapper that counts failed tests and ignores the status of CTest can return 0.

There is also a concrete trap in the supplied output. Probe 3's `LastTest.log:40–51` says that the executable `discover_NOT_BUILT` cannot be found and then records `Test Passed.` Its `LastTestsFailed.log` correctly lists that test as failed. Probe 1's log also says `Test Passed.` for disabled and skipped tests.

**Suggested replacement**

> After a successful build, the tool SHALL end with 0 only when CTest has finished successfully and the tool can account for the selected tests and their fixtures. A failure of discovery, a failure of CTest, an incomplete result or a test that could not run for an error SHALL end with 1. The last line SHALL name the failing step and what to do next. When the number of failed tests is unknown, the tool SHALL say so.

Keep the explicit rule for a selection consisting entirely of disabled tests. It is distinguishable from discovery finding nothing. The summary must make that distinction unmistakable.

Add a scenario in which discovery fails before any test starts and one in which the final selection unexpectedly contains no tests.

---

## Important findings

### 4. A query about tests can change the build folder and run project code

**Test 49–75, 99–100, 134–140. CLI 79–83, 129–143.**

The proposed behavior invites using the existing `process.ask()` for `ctest --show-only=json-v1`. Its contract is a short program that changes nothing. This use would violate that contract.

The supplied notes record that listing tests writes `Testing/Temporary/LastTest.log`. Probe 1's saved `b-all` folder contains a 121-byte log with just the start and end of testing, while the failure list still contains four failures.

The installed GoogleTest module confirms that `PRE_TEST` discovery can execute the program. An arbitrary `TEST_INCLUDE_FILES` script can do more. CMake's own documentation illustrates such a script with `execute_process()`.

A dry run that lists tests can therefore run project code and destroy the useful log of an earlier failure. A listing after the actual run can lose the log of the current failure.

**Suggested replacement**

> A dry run SHALL start no discovery program and SHALL ask no CTest command that processes the project's tests. A real run SHALL print a command that processes the project's test definitions before starting it. After running the tests, the tool SHALL leave the logs and rerun information of that execution available to plain CTest.

Add a scenario with a discovery script that records every start, and a previous failure log whose contents must survive a dry run.

### 5. Removing progress lines from a pipe can remove the explanation of a failure

**Test 98–108. Decision D05.**

In the supplied `probe1/out-all.txt:2–17`, starts and completions are interleaved. The output of `bad` immediately follows its failure line, and two passing result lines follow that output.

A failed program could itself print:

```text
    Start 1: good
1/8 Test #1: good .............................   Passed    0.01 sec
```

This is realistic for a test that starts another CTest run. A filter that removes matching lines throughout the stream loses part of the failure. A filter that removes everything following a passing start can lose a different test's failure.

CTest's `--progress` applies to terminals. `--quiet` suppresses the diagnostic as well. Neither solves this problem.

The requirement that the output name no passing test is also too strong. A failed program can mention a passing test, and a printed selection command can contain its name.

**Suggested replacement**

> Without `--verbose`, the tool SHALL show the output of failed tests and the errors of CTest. Into a pipe or a file it SHALL omit CTest's progress and individual success messages when it can distinguish them from diagnostic output. When it cannot do so safely, it SHALL keep the diagnostic output. It SHALL leave CTest's own logs intact.

Change the scenario to require the absence of **CTest's individual progress and success messages** for passing tests.

Add a parallel run with a failure that prints realistic CTest lines, a nested test run, and a diagnostic longer than CTest's normal saved-output limit. Check the beginning and end of the diagnostic.

A structured result can help with classification. CTest has `--output-junit` since 3.21, and Python has XML support. Its availability, completeness and handling of large output still need to be established in the design.

### 6. The numbers in the summary have no single definition

**Test 77–96.**

The supplied `probe1/out-good.txt` contains two passes, one skipped test and one disabled test. CTest prints `100% tests passed out of 3`.

In `out-all.txt` CTest reports four failures out of seven, although eight registrations appear. One failed executable never started.

The specification asks how many **ran**, but its scenario expects four failures out of five when one of the five could not start. A setup fixture that fails also prevents its dependent tests from running.

The wording “one of them says that it is skipped” is insufficient. A program can print `SKIP` and return 0. An individual Qt Test function can be skipped within a passing CTest executable.

**Suggested replacement**

> The summary SHALL count CTest registrations selected for this execution, including automatically added fixtures. It SHALL distinguish passed, failed, skipped and disabled tests. A test that could not start or was prevented from running by a failed fixture SHALL be reported as unsuccessful, with its reason. Disabled tests SHALL be counted separately. The summary SHALL distinguish the number selected from the number started.

> A test is skipped when CTest reports it as skipped.

Use `SKIP_RETURN_CODE` or `SKIP_REGULAR_EXPRESSION` in the scenario. Add all-skipped and failed-fixture examples. Specify whether the latter contributes to the failed count or a separate blocked count.

### 7. Exact selection needs more than literal-looking arguments

**Test 29–63. Decision D02. CLI 79–83.**

The proposed semantics are achievable for ordinary names. The scenarios do not fully establish them.

CTest treats repeated `-L` arguments as an intersection. The proposal requires a union. The supplied probe also confirms that `-R good` runs both `good` and `good.more`.

I checked literal matching through `/bin/sh` and the regular-expression engine of CTest 4.4.5 script mode. The following expression selected only the requested name among similar alternatives:

```sh
-R '^Parser/Numbers\.reads\(1\+1\)$'
```

A single expression such as `-L '^(quick|slow)$'` supplies the intended union. I also checked names containing spaces, quotes, brackets, a dollar sign, a backslash and a leading hyphen.

Other issues remain:

- `--tests-from-file` was added in 3.29. The installed CTest 3.28.3 lacks it. A temporary file that has been removed would also violate CLI 81–83.
- CMake permits tests of the same name in different directories. The CMake 4.4 documentation for `add_test()` explicitly discusses this. An exact name need not identify one registration.
- A command containing one existing name and one misspelling must fail before running either. Testing only whether the final set is empty misses this error.
- Names starting with `-` need a documented argument form.

**Suggested replacement**

> Each given name and each given label SHALL exist in the complete list. Otherwise no selected test SHALL run. A test matches when its name equals any given name and it has any given label, with an omitted kind imposing no restriction. Matching is case-sensitive. All registrations with a matching name count. `--` ends option parsing and allows names beginning with a hyphen.

If D02 is intended to require exactly one registration, specify an ambiguity error for duplicate names instead.

Add scenarios for two labels, two names, both kinds together, a valid and invalid name together, an empty intersection, duplicate names in subfolders, and a pasted command selecting a name containing a shell quote.

### 8. The rerun promise conflicts with fixtures and with CTest's history

**Test 25–27, 31, 79, 90–92. CLI 176–179.**

When `io` fails after its setup fixture has passed, a new run of `io` normally runs its setup and cleanup fixtures too. CTest documents this for `--rerun-failed` as well. The scenario saying “only the tests that have failed run” excludes those required fixtures.

CTest also remembers the most recent failing set even after a subsequent successful run. Its `--rerun-failed` ignores other selection options.

The scenario **Together with CTest** assumes `build/dev`, an available `ctest` in `PATH` and a failure in the preceding run. None follows from the stated preconditions.

There is a further practical limit. In my CTest script-mode experiment, an alternation of 6,000 ordinary test names, about 78 KB, failed with `RegularExpression::compile(): Expression too big.` A rerun command that combines every failure into one expression needs a fallback.

**Suggested replacement**

> After a run with known failed tests, the last line SHALL offer a command of the tool that rebuilds the same project and selects those tests again, together with fixtures CTest adds. It SHALL preserve the build options that still apply. When the list cannot be represented by one working command, the message SHALL give a working alternative and say what it runs.

> Immediately after a failing run, plain CTest in the same build folder SHALL retain its usual ability to rerun the failures.

Test a failed test with a passing setup and cleanup, a custom build folder, and a run started below the project root.

### 9. D09 contradicts the common job rule

**Decision D09, line 15. Test 9–11. CLI 256–267.**

D09 says that without `-j` the tests run one after another and attributes this to `cli`. CLI requires the caller's environment and CTest defaults to apply unchanged.

With `CTEST_PARALLEL_LEVEL=8`, CTest can run eight tests concurrently without a command-line option. Since 3.29 an empty value can select default parallelism and `0` can select unbounded parallelism. The installed CTest documentation confirms these cases.

The existing `tests/rules.py:292` only checks whether some printed command contains `-j`. Passing the option to Ninja alone could satisfy that check.

**Suggested replacement for D09**

> The number of jobs follows the capability `cli`. The same explicit limit applies separately to the build and to CTest. Without it, each program keeps its usual environment and defaults.

Add a scenario with `CTEST_PARALLEL_LEVEL=4` and `-j 2`. Verify actual test overlap and the upper bound, then repeat without `-j`.

### 10. The project controls scheduling and resources

**Test 9–11, 29–31. Project interface 20. Decision D08.**

An implementation that runs CTest separately for each selected test could satisfy every current selection scenario and still break ordinary projects.

For example, two tests with `RESOURCE_LOCK database` must not overlap. A shared fixture must run once for the selected set. `RUN_SERIAL`, `PROCESSORS`, `DEPENDS` and fixture cleanup also affect scheduling.

There is a separate concern for `RESOURCE_GROUPS`. CTest documents that tests can run without resource allocation when no resource specification is supplied. A test preset can supply the missing file, but D08 deliberately excludes test presets.

A test for a GPU could therefore run without the allocation its CI normally provides.

**Suggested replacement**

> CTest SHALL schedule the selected tests together and apply their dependencies, fixtures, time limits and resource settings. The tool SHALL leave resource allocation supplied by the project to CTest. When a test requires a resource specification supplied only by a test preset, the tool does not supply it. The help SHALL explain how to run the printed CTest command with such a specification.

Add a shared fixture with two consumers and one cleanup, two tests with a common resource lock, and an independent pair that can overlap.

This preserves D08. No new option is necessary.

### 11. A successful default build does not ensure that the test program is current

**Test 9–15, 31. Proposal 5–6. Decision D01. Build 10–13.**

`build` builds the default target. CMake allows an executable or subdirectory to be excluded from that target.

For example:

```cmake
add_executable(tst_parser EXCLUDE_FROM_ALL tst_parser.cpp)
add_test(NAME parser COMMAND tst_parser)
```

After a developer has built `tst_parser` manually, a change to its source can leave the previous executable in the build folder. A successful default build can then be followed by a successful test of the old binary.

An analogous problem occurs when the registered command runs a previously installed program. The default build does not install anything.

CMake 4.4 has optional `test_prep` targets controlled by `CMAKE_TEST_BUILD_DEPENDS`. They are neither universal nor available in all supported project versions.

**Suggested replacement**

> The tool SHALL build the default target as `build` does. It SHALL neither install the project nor assume that every registered test command is made current by that target. The help SHALL explain that projects with separate test targets or tests of an installation must arrange those prerequisites. When a registered program cannot be started, the output SHALL name it and suggest checking its build or installation.

For the first scenario, specify that the tested program and changed function are dependencies of the default target.

If freshness of excluded targets is part of the intended guarantee, it needs explicit requirements before implementation. D01 alone cannot guarantee it.

### 12. The environment of discovery and execution is unspecified

**Test 9–11, 110–132. Build 55–65. CLI 101–105, 237–241.**

The build code explicitly passes configure-preset environment changes into the build command in `cmake_commands.py:89–105`. The proposed test requirements do not establish whether CTest receives them.

A preset can supply `QT_PLUGIN_PATH`, `LD_LIBRARY_PATH`, a display variable or a data directory. A discovery program can require the same settings as the actual test.

I verified that CTest 4.4.5 script mode and its child inherited the three supplied variables. I also checked the ASan runtime's reported settings through that child. It saw the supplied `halt_on_error`, `detect_leaks` and `exitcode` values.

CTest's documented order is inherited environment, then `ENVIRONMENT`, then `ENVIRONMENT_MODIFICATION`. Probe 3 confirms replacement of `UBSAN_OPTIONS` in an actual test.

**Suggested replacement**

> Discovery and test execution SHALL receive the environment of the build preset, together with the caller's environment as for `build`. The tool SHALL apply its test defaults to this environment before starting CTest. CTest SHALL apply the project's per-test environment settings in its usual order. The printed commands SHALL show the tool's changes under the rules of `cli`.

Add a test that reports the effective values of all three variables, another with an unrelated `ENVIRONMENT` entry, and another replacing or removing them. Verify that changes for one test do not affect its neighbor.

Also cover a preset that derives a value from a secret of the caller. Verbose reporting must respect the existing disclosure rules.

### 13. Offscreen mode cannot make every window test pass

**Test 122–132. Proposal 14. Decision D07.**

The supplied Qt widget test is good evidence for the proposed default. The general scenario promises more.

I ran Qt 6.8.3's `qtdiag` through CTest script mode with both display variables unset. It identified the platform as `offscreen` and reported:

```text
Unable to create an Open GL context.
```

The same experiment with `minimal` identified the requested platform.

A widget that only needs exposure can pass while a window test that needs an OpenGL context fails. Other tests require a window manager, native interaction or a particular platform plugin.

The text also leaves empty display variables open. An environment containing `DISPLAY=` has no usable display value.

**Suggested replacement**

> When neither display variable has a nonempty value and no platform has been selected, the tool SHALL supply `QT_QPA_PLATFORM=offscreen` for discovery and execution. It SHALL respect an explicit platform and the project's per-test changes. It SHALL show a failure of the selected platform or of a test in the usual way.

Make the scenario use the simple widget of probe 2. Add an explicit per-test platform, an empty display value, and a test that reports its platform.

D07 remains useful with this narrower promise.

### 14. The build-folder lock must cover more than the build

**Test 9–11, 142–147. Build 360–375. CLI 269–285.**

The current build implementation acquires the folder lock at `build.py:210` and releases it when the build command returns. Simply calling the existing `build()` and then starting CTest would leave a race.

A second command could configure the folder, replace test definitions or rebuild a running executable. Test 10–11 forbids another build, but leaves another configuration and another test run unclear.

The absolute guarantee also conflicts with the existing exception for filesystems without working locks.

The stopping requirement omits CLI's exception for a process that has moved into a session of its own. A server started using a detached-process facility can do exactly that.

**Suggested replacement**

> The rule “One build at a time” of `build` SHALL apply from configuration through discovery and test execution, including its rule for filesystems without locks. A second `build` or `test` for the same folder SHALL end at once with 1. The stopping rules of `cli` SHALL apply throughout.

Add a scenario holding a test open while another `build` and another `test` use an alias of the same folder. Add interruption during discovery and a server that ignores termination but stays in the same session.

### 15. Project-controlled test starts need a boundary

**Test 9–19, 30–31, 50–51.**

A project can itself start tests during configuration, from an `ALL` target or a `POST_BUILD` command. It can also run CTest recursively from a registered test.

For example, a post-build command runs the entire suite, followed by `devflow4qt test io`. The project has run tests other than `io` before the tool starts its selected run.

A different build step could fail after those tests have run. The requirement that no test runs after an unsuccessful build cannot describe the observable outcome of this project.

**Suggested replacement**

> The selection and the promise to run no tests after a failed build apply to the CTest execution started by the tool. Commands started by the project's configuration, build, discovery or tests remain under the project's control. Their failures and output SHALL be handled as those of the step that started them.

Add a project whose build starts a test itself. Verify that the tool performs no additional selected run after a build failure.

### 16. An empty list does not reveal why it is empty

**Test 65–75. Project interface 20. Goal 29–31.**

A cached `BUILD_TESTING=OFF` is evidence of a setting. It is not proof that changing it will register tests.

A project can call `enable_testing()` and use `MYPROJECT_TESTS`, require another package, register no tests for the current configuration, or enable testing only inside a subdirectory.

CTest also supports configuration-dependent registrations. I verified in CTest script mode that `CTEST_CONFIGURATION_TYPE` was empty without `-C` and `Debug` with `-C Debug`. A script branching on that value can produce different lists.

The current scenario permits an implementation that always recommends `-DBUILD_TESTING=ON`.

**Suggested replacement**

> When CTest finds no tests, the tool SHALL name the build folder and configuration and suggest checking top-level `enable_testing()` and test registration. When the cache has `BUILD_TESTING` switched off, the tool SHALL offer the command with `-DBUILD_TESTING=ON` as a possible remedy. It SHALL claim a specific cause only when it can establish it.

> Listing and running tests SHALL use the same actual build configuration, when one is known.

Keep the existing scenario where the example project genuinely uses `BUILD_TESTING`. Add a project with a different switch and one with configuration-dependent tests.

---

## Minor findings

### 17. The CTest version should be explicit

**Test 9–11, 25–27. Project interface 20, 30. ADR-0006.**

The project may pin CMake. The CTest on the system in this review is 3.28.3 while the supplied tool's version is 4.4.5. They have different options and discovery features.

A command that accidentally starts `ctest` from `PATH` can work on the implementation machine and fail in a fresh project.

**Suggested replacement**

> The tool SHALL use the CTest that comes with the CMake selected for this build.

Add a scenario with an incompatible `ctest` earlier in `PATH`. Include an older pinned CMake in the compatibility tests.

### 18. The dry-run scenario assumes exactly three commands

**Test 134–140. CLI 129–143. Build 99–101.**

A fresh project can require installation commands for CMake and Ninja. A real run may also require a printed discovery command. A preset's folder may be unknown before CMake is installed.

The requirement for three commands is therefore too specific.

There is a related issue in `tests/rules.py:161–205`. Its existing assumptions expect a real status 2 to agree with the dry run. The proposed `test parsr` can legitimately have dry-run status 0 and real status 2 after configuration.

**Suggested replacement**

> A dry run SHALL print the commands that can be determined, including the intended selection, and name what requires configuration, building or discovery. It SHALL neither validate a selection against an earlier test list nor run project test code.

Change the scenario to require the relevant commands without fixing their total number. Extend the general test rules to distinguish argument syntax errors from errors established by configuration.

### 19. The Qt registration example needs correction

**Test 9–11. Project interface 20.**

`qt_add_test()` appears in the review questions and preparation notes, although the proposed requirement itself does not depend on it.

I searched the installed CMake packages of Qt 6.8.3 and 6.10.1. I also loaded the 6.8.3 test helper in CMake script mode and checked the commands.

| Command | Result |
|---|---|
| `qt_add_test` | Missing |
| `qt6_add_test` | Missing |
| `qt_internal_add_test` | Present |

The internal helper eventually registers tests with `add_test()`. A project can define its own `qt_add_test`, but it is unsafe to assume that the installed public Qt package supplies it.

**Suggested wording for the sample and design**

> Use a Qt Test executable registered with CTest through `add_test()`. A project-specific helper counts through the registrations it produces.

The supplied probe 2 already uses the appropriate public commands.

---

## Scenarios to strengthen before implementation

The following additions would catch wrong implementations that the proposed scenarios currently permit. They require no administrator privileges on an ordinary writable Linux development machine.

| Priority | Scenario | Wrong implementation it catches |
|---|---|---|
| Critical | Add a discovered test after an earlier successful build. | Rejects a valid new name using an old list. |
| Critical | Discovery fails before any test starts. | Returns success because no failed tests were counted. |
| Critical | Overflow in a test with its own sanitizer environment. | Assumes inherited settings always reach the executable. |
| Important | Two valid labels and two names with only one common match. | Uses repeated CTest `-L` or combines both kinds incorrectly. |
| Important | One valid name and one invalid name. | Runs the valid subset and hides the mistake. |
| Important | Failed setup, blocked consumer and passing cleanup. | Counts blocked tests as passes or omits cleanup. |
| Important | Parallel failure printing CTest-like progress. | Filters out the actual failure diagnostic. |
| Important | Shared resource lock and independent parallel tests. | Starts separate CTest runs or ignores scheduling. |
| Important | Second configuration during a long-running test. | Releases the build lock too early. |
| Important | Dry run after a failure with discovery code present. | Executes discovery or replaces the previous log. |
| Important | Custom build folder and rerun from a subfolder. | Offers a command that operates on the wrong project. |
| Important | Test executable excluded from the default target. | Assumes successful building establishes freshness. |
| Important | Display and sanitizer variables changed by the project. | Tests only the caller's environment. |

I found no proposed scenario that inherently requires administrator rights. Some need controlled fixtures. In particular, a sanitizer leak test needs a suitable execution environment. The LeakSanitizer trial in this sandbox failed because its runtime could not perform its process inspection. That result establishes an environmental limitation, not the behavior of a genuine leak.

## What can be simplified

1. **Remove D09's independent default.** Refer to CLI's number-of-jobs rule.
2. **Combine the missing-selection and empty-project rules.** Both depend on establishing the list, deciding when it is complete, and choosing status 2 or 1. Keep separate diagnostic scenarios.
3. **Refer to CLI for stopping.** Retain the test-specific server scenario and add discovery interruption. Repeating the general rule introduces the current exception mismatch.
4. **Define results in terms of CTest registrations.** There is no need to interpret GoogleTest, Qt Test or Qt Quick Test output to count individual framework cases.
5. **Keep test presets out of scope.** Explain their consequences for environment and resources in the help. A general option for arbitrary CTest arguments is unnecessary for this change.
6. **Avoid universal promises about the project's programs.** The tool can guarantee which build it requests, which environment it supplies, which tests it selects and which results it reports. Project-controlled compilation, installation, discovery and execution need explicit boundaries.

## What remains unverified

Because writable temporary storage was unavailable, I could not independently reproduce the complete CTest runs for dynamic discovery, actual per-test environment replacement, concurrent scheduling, fixture failure, log replacement, interruption or JUnit output truncation. The evidence for these findings comes from the supplied runs, installed documentation, implementation inspection and the narrower in-memory experiments described above.

The most valuable outstanding experiment is a real **two-build discovery test** covering stale GoogleTest results, `PRE_TEST`, a nested `TEST_INCLUDE_FILES` script and CMake 4.4 `discover_tests()`. The next is an **output-preservation test** with parallel execution, nested CTest output and a long failure diagnostic.

I would settle findings 1–6 before the design is approved. They determine whether the command can give an honest result, which is the owner's second-highest priority.
