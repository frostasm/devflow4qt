---
reviewer: codex:gpt-6.3-astra:high
date: '2026-12-27'
commits: 34091e647bf8e3e3459c77c19e35366018d27ff7
---

# Second requirements review of `devflow4qt check`

**Verdict — revise before approval.** The five steps, positional arguments, separate build folders and distinction between automatic and explicitly requested checks are sound. The corrections address many of the first review's findings. Several remaining problems affect what a successful check means, and two concern the safety of automatic cleanup.

I found **4 critical, 11 important and 3 minor findings**.

I reviewed commit `34091e6` and its differences from `HEAD~1`. References to line numbers below are to `openspec/changes/0007-check/specs/check/spec.md` unless another file is named.

The owner's decisions about the commit-message hook, `typos` and the following change for hooks stand.

## 1. Exit statuses

The main problem is that the requirements distinguish five outcomes for a step, but do not completely define how to choose between them when several things go wrong.

### The result table I recommend

The table assumes that independent steps succeed, and that there is no earlier reason to refuse the whole command.

| State | Automatic `check` | Step explicitly named |
|---|---|---|
| No applicable formatter or analyzer settings | Left out | 2 |
| Settings deliberately exclude every applicable file, known before work starts | Left out | 2 |
| Outside a repository | Git-dependent steps left out | 2 |
| Git needed to select files and missing | 3 | 3 |
| Git refuses the repository | 1 | 1 |
| Applicable settings invalid before the first step | 2 | 2 |
| Invalid settings discovered during work | 1 | 1 |
| A program supplied by the tool cannot be downloaded | 1 | 1 |
| Required uv unavailable | 3 | 3 |
| File would change or formatter refuses it | 1 | 1 |
| GCC unavailable, another usable compiler found | Run with that compiler | Same |
| Required compiler demonstrably missing | 3 | 3 |
| Named compiler fails, or cause uncertain | 1 | 1 |
| Required Qt demonstrably missing, under the rules of `build` | 3 | 3 |
| Invalid explicit Qt folder | 2 | 2 |
| Project rejects the selected Qt during configuration | 1 | 1 |
| Compilation fails | 1 | 1 |
| No registered tests in this configuration | Left out | 2 if established before the first step, otherwise 1 |
| Registered tests all disabled or skipped | 1 | 1 |
| CTest discovery fails, or results are incomplete | 1 | 1 |
| No eligible compiled source, established by building | Left out | 1 |
| Required compilation information missing or unreliable | 1 | 1 |
| Analyzer fails to complete | 1 | 1 |
| Only findings that the project's error policy tolerates | Pass, with count | Same |
| No effective address sanitizer in the tested work | 1 | 1 |

The following selection rules cover the automatic run and all 31 nonempty sets of named steps.

| Selection | Strict build | Sanitizer build |
|---|---|---|
| No names | Yes | Independently determine whether it has tests |
| Only `format` | No | No |
| `asan`, optionally with `format` | No | Yes |
| Any selection containing `build`, `test` or `clang-tidy` | Yes, once | Only if selected |

Other steps enter the run only when selected, automatically enabled, or required as prerequisites. Repeated names and their order change nothing.

I would apply the following precedence to every combination.

1. A wrong argument or applicable setting established before work starts gives 2.
2. Once work starts, any failure gives 1, including a failure alongside a missing prerequisite.
3. Otherwise, an unavailable external prerequisite gives 3.
4. Otherwise, at least one meaningful pass and no unfulfilled requested step give 0.
5. A dry run follows the separate `cli` rule of 0 or 2.

The corrections come close to this. The missing distinctions are below.

### I01 — Important — A named step can become impossible after the first step but before compilation

**Place** — lines 19–33, 54–56, 124–133, 187–189, D04. Compare `test` requirements “No such test” and “Project without tests”.

`Chosen steps` allows 2 before the first step or 1 when only a build shows the absence. Configuration and execution of an earlier independent step fall between these cases.

**Example.** `devflow4qt check format test` runs in a project with formatting settings and ordinary `add_test()` registrations switched off. Formatting finishes. Configuration establishes that there are no tests. The existing `test` command would return 2 before compilation. Here the promised opportunity to return 2 before the first step has passed.

The requirements also leave open whether a named `test` prevents its prerequisite `build` from completing in this case.

**Proposed text**

> A named step that is known before the first step to have no applicable input SHALL end the run with 2. When this is established later, including during configuration or discovery, the step SHALL fail with 1. A requested or prerequisite build that has begun SHALL still build its default target unless configuring or building fails.

### I02 — Important — Absence of tests and failure to discover tests are different

**Place** — lines 20–33, 125, 132, D03. Compare `test/spec.md` lines 81–83 and 132–150.

The correction for different configurations is right. The unconditional promise that nothing is compiled for ASan when a project registers no tests is still too strong.

**Example.** A project uses `gtest_discover_tests()`. The test executable registers zero tests. Only after compilation and discovery is this known. A second project has a broken `TEST_INCLUDE_FILES` script. A third registers tests that are all `DISABLED`.

These require three different observations. Only the first establishes absence.

**Proposed text**

> Each build SHALL determine its own tests. When configuration establishes that there are none, `asan` SHALL compile nothing. Otherwise it SHALL build before deciding. Failure to discover tests or read their results SHALL fail the step. Registered tests with none passed SHALL fail it as in `test`.

Qualify the scenario “Project without tests” with the absence of any later discovery mechanism.

### I03 — Important — A build that could not run is outside the failure rule

**Place** — lines 43–56, 70–85, 187–189, D05.

The rule stops subsequent steps after a *failed* build. The result vocabulary separately defines *could not run*. The latter does not say whether `asan` starts, or whether dependent steps acquire failures of their own.

**Example.** `devflow4qt check test asan clang-tidy` runs without a compiler. The strict build cannot run. Treating the absence of compiled sources as a failure of named `clang-tidy` changes 3 into 1. Treating ASan as independently runnable may discover another failure.

Also, an unavailable analyzer during validation cannot establish that its settings are valid. A failed installation is 1 under `cli`, while a missing external prerequisite is 3.

**Proposed text**

> When `build` fails or cannot run, `test`, `asan` and `clang-tidy` of this run SHALL be reported as not run, without a failure of their own. An independent failure already established SHALL still count. A failed installation counts as 1, a missing external prerequisite as 3. A failure takes precedence over an unavailable prerequisite.

This extends the simplicity of D05 to the remaining case.

### I04 — Important — The compiler scenario promises more than `build` can establish

**Place** — lines 82–85, 99–122, D10, D19.

**Example.** A project fixes CMake 3.28.3 and the computer has no compiler. This version meets the proposed 3.24 minimum. The existing implementation uses CMake's `find-v1` events to establish a missing compiler. Those events require CMake 4.1. The existing tests deliberately expect 1 without this evidence.

An explicitly named nonexistent `CXX` also gives 1 in `build`.

The same issue arises for automatic identification of a missing Qt. An independent `check asan` additionally needs the 3.21 minimum of `test`.

**Proposed text**

> A failure to configure SHALL have the status of `build` for the same evidence. A missing compiler or Qt gives 3 when this run establishes its absence, otherwise 1. A run that needs `build` requires CMake 3.24 or newer. One that needs only `asan` requires 3.21 or newer. `format` needs neither.

Restrict the compiler scenario to a CMake that supplies the evidence.

See `src/devflow4qt/missing.py:101–119` and `tests/test_build_missing.py:295–304,388–404`.

### I05 — Important — Git can be necessary even for `check build`

**Place** — lines 43–52, 207–209.

**Example.** Yesterday `check` passed. Today Git is absent from the computer. The repository and `build/check/asan` still exist. Somebody may have added a tracked file there since yesterday.

The scenario “Computer without git” requires the other steps to run. The cleanup requirement forbids deleting a file that Git knows. The tool cannot establish this condition. Even `check build` can encounter the problem.

`folder.py:314–327` already treats an unsuccessful Git query as uncertainty about disposal.

**Proposed text**

> When safe cleanup requires an answer from git, the tool SHALL obtain it before emptying any folder. Without git it SHALL end with 3 and say how to install it. When git refuses the question it SHALL end with 1 below its message. In either case it SHALL leave the folders unchanged. A folder known to contain a tracked file leads to 2.

Keep the current missing-Git scenario for a fresh checkout with no earlier folders to empty.

## 2. Safety of the build folders

### C01 — Critical — A genuine earlier build can contain new files of the user

**Place** — lines 207–233, D17, modified `build` requirements.

The correction protects tracked files and another build. It still permits automatic deletion of unrelated untracked contents.

**Example.** After a successful check a developer leaves `build/check/asan/reproducer.cpp` there while investigating a failure. `/build/` is ignored. The next check has a genuine record, no other build and no tracked file. It deletes the only copy of the reproducer.

A more serious case is an independent checkout or a mounted directory beneath an earlier build. A mount is not a symbolic link. Ordinary recursive removal can enter it.

The existing `suggest.py:147–154` explicitly acknowledges that user files cannot generally be distinguished from build products. Automatic deletion requires a stronger answer than the warning used for an offered removal command.

**Proposed text**

> Before emptying any folder the tool SHALL establish that all folders to be emptied belong to checks of this project at these places. It SHALL refuse conflicting ownership, an independent checkout, a mounted folder, an input of this run or contents added by the user since the earlier check that it cannot establish are disposable. On doubt it SHALL end with 2 and leave all folders unchanged.

The owner should settle the boundary for ordinary untracked files explicitly. If everything left inside a completed check build is intentionally disposable, that exception to the first priority of `docs/goal.md` needs explicit approval and prominent help.

### C02 — Critical — The rejection of exclusive access is unsafe

**Place** — lines 235–240, rejection of GPT C02, `build` requirement “One build at a time”.

The requirement promises exclusion. The verdict allows continuing without locks.

**Example.** Two CI jobs start in one checkout on a filesystem without working locks. One finishes configuring and begins compilation. The other empties its folder. A test executable, compilation database or result can disappear or be replaced while the first run uses it.

The damage can include a result attributed to the wrong build. The reasoning that only the tool's files are at risk understates the consequence.

**Proposed text**

> A check that builds SHALL establish exclusive use before changing its check folders and retain it until its last program using them has ended. When another run has them, or exclusive use cannot be established, it SHALL end with 1 before cleanup, say why and leave the folders unchanged. A run that builds nothing needs no such exclusion.

I would retain the existing fallback for ordinary `build`, which does not empty its folder.

### I06 — Important — The cleanup and recovery scenarios conflict for ordinary generated contents

**Place** — lines 208–233, D17.

**Example.** `FetchContent` leaves a repository and subsidiary CMake builds under `_deps`. A project also creates a symbolic link to a directory as part of its build. The next run encounters another build or a linked folder. The current wording allows refusal, although the previous check made all of these.

A kill while ownership information is being established or removed can leave the same uncertainty. “Killed at any moment” promises unconditional recovery.

**Proposed text**

> Builds and checkouts made as disposable parts of this check build MAY be removed with it. A link at `build/check` or at a build folder to be emptied SHALL be refused. Links among disposable contents SHALL never be followed. After an interruption the tool SHALL recover only contents whose ownership it can still establish, otherwise end with 2 and explain how to proceed.

Keep the shared-worktree scenario. Allowing `build/` itself to lead to another disk is reasonable with reliable ownership and exclusion.

### I07 — Important — Old reports survive several ordinary subsequent runs

**Place** — lines 215–217, 286, 337, D17.

**Example.** A complete check passes. The next command is `devflow4qt check build`, or `check format`, or a check refused because of invalid settings. An earlier ASan JUnit report can remain. A CI collecting `build/check/**/devflow4qt.xml` publishes an old result.

The help promises that everything in `build/check` is removed by the next run. D17 promises cleanup only of the folders needed by that run.

**Proposed text**

> A run SHALL identify the test reports it has produced, with their paths. Reports in folders that this run has not used belong to earlier runs. The help SHALL say that only the selected builds start from empty folders, that earlier reports can remain elsewhere, and that a dry run or a run refused before cleanup removes nothing.

Do not empty unrelated folders merely to simplify CI collection.

## 3. What a passing check establishes

### C03 — Critical — ASan can pass without an instrumented test

**Place** — lines 131–149, D15, rejection of GPT C03.

The correction fixes complete loss of sanitizer flags. The remaining partial case still permits a misleading success.

**Example.** A project builds an instrumented utility. Its only test runs `parser_test`, compiled without address sanitization, and uses an uninstrumented parser library. The test passes. The step reports success with a notice about missing instrumentation.

Another possibility is an instrumented target excluded from the default build. Its flags can appear in CMake's model although the target was never compiled.

**Proposed text**

> `asan` SHALL establish that address sanitization applies to compiled work exercised by its tests. When none can be established, or a test executable built by this project is known to lack it, the step SHALL fail with 1 and name the affected target or limitation. Other targets without sanitization SHALL be named in the result.

I would allow deliberate exemptions for libraries. I would insist on the narrower protection of actual test executables and meaningful tested work. An unrelated instrumented target is insufficient evidence.

### C04 — Critical — An unusable compilation database can become a successful omission

**Place** — lines 39–41, 151–165, D12, D13.

The distinction between a compilation command and an existing object file is a good correction. It does not distinguish an intentionally unbuilt source from a compiled source whose command cannot be obtained.

**Example.** A project enables `CMAKE_UNITY_BUILD`, or sets `EXPORT_COMPILE_COMMANDS=OFF` on an otherwise ordinary compiled target. A configured source is compiled but has no usable individual command. An automatic check can leave out clang-tidy and return 0.

The installed CMake documentation explicitly warns about the combination of unity builds and compilation database export.

**Proposed text**

> A source outside the build SHALL be left out with a notice. When the build has compiled an eligible source but its compilation settings cannot be obtained reliably, the analyzer step SHALL fail with 1 and explain the limitation. It SHALL use no guessed command. Distinct compilations of one source SHALL be checked or the limitation reported.

There is no need to implement support for every unusual generator or unity build in this version. A clear failure is sufficient.

### I08 — Important — The new `WarningsAsErrors` rule needs an effective configuration

**Place** — lines 167–185, 187–205, D11, D12, D14.

Three cases remain unsettled.

- A missing `WarningsAsErrors` and an explicitly empty one have the same effective value in the configuration dump of both clang-tidy versions I tried.
- `WarningsAsErrors: 'modernize-use-nulptr'` can silently tolerate every intended finding. Both tested versions accepted this spelling with `--verify-config`.
- Two sources can include the same header with different error policies. One treats the finding as an error and the other tolerates it. Deduplication must preserve the consequence.

**Example.** `src/a.cpp` and `tools/b.cpp` include `common.h`. Only the settings of `tools/b.cpp` promote `modernize-use-nullptr`. If only the first observed occurrence counts, reversing the order of analyzer jobs can change the exit status.

**Proposed text**

> The effective `WarningsAsErrors` of each analyzed source SHALL count. An empty value means every eligible finding fails the step. A finding repeated at the same place with the same check and diagnostic SHALL be shown once and fail the step if any occurrence counts as an error. A nonempty error selection that matches no known check SHALL lead to a notice.

Also cover deliberately disabled checks separately from an unknown check that leaves no effective checks enabled.

### I09 — Important — Header settings and analyzer errors still have no complete boundary

**Place** — lines 152–153, 167–185, 188–189.

**Example.** The root `.clang-tidy` enables `modernize-use-nullptr` and has no `HeaderFilterRegex`. Two sources include a project header containing a finding. Plain clang-tidy suppresses it by default. Another project explicitly restricts its header filter to `include/public/`.

Always forcing an inclusive filter overrides the second project's settings. Leaving the default untouched breaks “Finding in a header”.

An error in an excluded header can also prevent analysis of an included source. It cannot be discarded as an excluded finding.

**Proposed text**

> Without a header filter the tool SHALL include eligible project headers. Explicit header filters and exclusions of the source's effective settings SHALL count. A finding is located at its primary diagnostic. A header below settings that disable all checks is excluded. An error that prevents analysis of an eligible source SHALL fail the step wherever it occurs.

Use the same boundary for links, submodules and nested repositories as `format`.

### I10 — Important — D20 promises too much for compiler-specific options

**Place** — lines 151–165, D20.

The new experiments justify `-Wno-error` for the cases tried. They do not justify ignoring every unfamiliar option.

**Example I reproduced.** GCC 13.3 with `-fno-weak` includes the following declaration.

```cpp
#if !__GXX_WEAK__
int *p = 0;
#endif
```

Both clang-tidy 18.1.3 and 20.1.2 rejected `-fno-weak` and missed the `modernize-use-nullptr` finding. Removing the option produced a clean exit. Supplying the corresponding macro value exposed the finding.

I also reproduced a GCC-accepted declaration with `-Werror=unused-variable` for which both analyzer versions still failed despite `--extra-arg=-Wno-error`. A specific warning promotion can survive the general override.

**Proposed text**

> The analyzer SHALL disregard warning promotion added by the strict build. A known incompatible compiler option MAY be omitted with a notice when the analysis remains meaningful. An unsupported option that prevents reliable analysis, an unexplained error or an incomplete analyzer run SHALL fail the step with 1 and name the affected source and option when known.

Keep the scenario with the two GCC options that were actually tried. Remove the universal promise.

### I11 — Important — A project preset has two different meanings

**Place** — lines 99–101, 139–141, 242–256, D09, D19.

The less-strict preset scenario is an improvement. The defaults supplied to a partial preset remain unclear.

**Example.** `strict-gcc` sets only `WITH_DATABASE=ON`. The scenario expects warnings to be errors. A project preset under the existing `build` rules replaces the tool's settings. The existing `Build` object even has an empty default build type when a project supplies the preset.

An `asan` preset that only names Debug, in contrast, must fail for lack of sanitizer flags.

**Proposed text**

> A usable `strict-gcc` preset SHALL supply the settings it names. For settings it leaves open, the tool SHALL request Release, GCC when available and compile warnings as errors. A project `asan` preset supplies its own sanitizer settings as in `build`. `-D` wins over preset values. The result SHALL name effective departures from the defaults.

Describe warning promotion as a request to the compiler. CMake's property concerns compilation, and individual targets and more specific flags can override it.

## 4. Results and retries

### I12 — Important — The suggested retry can change the meaning of the original command

**Place** — lines 303–316, D04, D05.

This is the most significant regression in the corrections.

**Example.** A project has formatting and analyzer settings, but no tests. An automatic check passes formatting and fails compilation. The revised scenario suggests the equivalent of

```sh
devflow4qt check build test asan clang-tidy
```

After the compilation error is corrected, this command requires tests that the original command was entitled to leave out.

The same problem arises when the project has no `.clang-tidy` or its only configured sources turn out to be outside the build.

The original automatic selection cannot in general be expressed by a subset of explicitly mandatory names.

**Proposed text**

> After a failure the last line SHALL offer a command that preserves the obligations and options of the original run. When an automatic run has steps whose applicability is still unknown, it SHALL offer the original automatic command. Otherwise it MAY name only the failed, unavailable and blocked steps and their prerequisites.

Change “After a failed build” accordingly. Repeating a successful formatting check is preferable to changing the result expected of the retry.

### I13 — Important — The short commands cannot always reproduce the check

**Place** — lines 296–327, D23, `cli` requirements “Printed commands” and “Offered commands”.

I agree with offering plain clang-tidy, CMake and CTest commands in the retained folders. The unconditional promise of equivalence is the problem.

**Examples.**

- A finding is in a header included by 100 sources. The relevant command is that of an including source.
- Plain clang-tidy can return 0 with an outstanding finding that `check` treats as a failure, or return 1 for a finding outside the tool's boundary.
- A failed test needs a fixture and a preset environment. Another test was renamed during the correction.
- A preset contains an environment expression that `build` deliberately leaves out of a printed command because it cannot reproduce it safely.
- The caller starts in a subfolder with `--project ..` and relative paths. The short command must be usable there.

**Proposed text**

> The output SHALL offer a short diagnostic command for each source with eligible findings, using an including source for a header, and an incremental build and CTest command for failed tests with their fixtures. It SHALL preserve the relevant environment and settings, name any condition for repeating the result, and offer the full check when a reliable shortcut is unavailable.

The short commands should be described as aids to diagnosis. Only `check` applies its complete result policy.

A related `cli` exception is needed for analyzer commands. The tool cannot know before analysis which sources will produce output. The existing `cli` rule requires printing a command before starting a program whose output the user sees. Permit the analyzer command to be printed immediately before its collected diagnostics, with all commands under `--verbose`.

### M01 — Minor — The last line can lose the action required by `cli`

**Place** — lines 285–316, `cli/spec.md` lines 165–179.

**Example.** CMake cannot find a compiler. The final line lists unavailable and blocked steps and offers a retry. Repeating the same command cannot repair the computer. The common requirement also asks for the failed program and the remedy.

A run refused before its first step has no meaningful step summary either.

**Proposed text**

> The last line SHALL be on standard error and follow “Errors name the next step” of `cli`. A refusal before the first step SHALL give its reason and remedy. After work has begun the line SHALL summarize the selected steps and name the failed program or missing prerequisite and the condition for a useful retry.

## 5. Other findings affecting approval

### M02 — Minor — Two scenarios have the same test identifier

**Place** — lines 183 and 340.

Both scenarios are named `Code of others`. The scenario checker identifies a scenario by capability and heading, and explicitly rejects duplicates in `scripts/check_scenarios.py:148–150`.

**Example.** Even two separate tests marked `@pytest.mark.scenario("check", "Code of others")` cannot satisfy the checker.

**Proposed text**

Rename the scenarios `Excluded headers of a dependency` and `Help for warnings in a dependency`.

This is a testability issue.

### M03 — Minor — An empty parallelism variable is valid

**Place** — modified `specs/cli/spec.md` lines 4–6.

**Example.** `CMAKE_BUILD_PARALLEL_LEVEL= devflow4qt check clang-tidy` leaves the native build program's default in effect according to CMake. The new rule asks clang-tidy to use the value of an empty variable.

**Proposed text**

> Without `--jobs`, clang-tidy SHALL use a positive `CMAKE_BUILD_PARALLEL_LEVEL` when given, otherwise at most the number of processors available to the process, and one when this number is unknown. An empty variable counts as unset.

## 6. Rejections in `verdicts.yaml`

I reviewed all thirteen entries.

| Rejected finding | Verdict | Reason |
|---|---|---|
| Claude I5, partly | Agree | Use the including source's settings for individual checks. A complete exclusion beside a header is a useful additional boundary. See I09. |
| Claude I12, partly | Agree | A regular `devflow4qt test` would use another folder. Retain the shortcuts subject to I13. |
| Claude I14, partly | Agree | Recognizing that all compiler errors originate in dependencies is unnecessary for the first version. |
| Claude I16, partly | Agree with a condition | Refuse a moved project with 2. Offer removal only where the ordinary safety rules permit it. |
| Claude M4, partly | Agree | No need to promise support for `sccache` yet. Adding `GTEST_FILTER` was worthwhile. |
| GPT C01, partly | Agree with a condition | A linked `build/` is useful. The resolved destination, ownership and contents still need the protection of C01 and C02. |
| GPT C02, partly | **Disagree** | Without exclusion one run can remove or replace files being used by another. I insist on C02. |
| GPT C03, partly | **Disagree** | An unrelated sanitized utility can give a green check for completely unsanitized tests. I insist on C03, while allowing library exemptions. |
| GPT I03 | Agree | D05 is a reasonable cost decision. `check asan` remains available independently. The blocked step must be unmistakable. |
| GPT I05, partly | Accept with reservations | The trial gives a genuine reason for using the daily Qt. A conflicting cache, a busy daily folder and an explicit replacement for a missing Qt still need rules. |
| GPT I06, partly | Agree | A project can legitimately choose a less strict preset. Its effective settings must be clear. See I11. |
| GPT I11, partly | Agree with a condition | Explicit inheritance is reasonable. Unknown checks may produce notices, provided they cannot produce a false pass for an empty analysis or silently ineffective error policy. |
| GPT I12, partly | Agree with a condition | Source-generating builds justify retaining the status. A mixed-state result needs a prominent qualification in the final summary. |

The two rejections I would reopen before approval are **GPT C02 and C03**.

### Two qualifications to retain in the requirements

For D07, the existing wording still makes the missing daily Qt refusal sound unconditional.

**Example.** `build/dev` refers to a removed Qt 6.8.3. The user explicitly supplies a valid replacement with `devflow4qt check --qt-path /opt/Qt/6.10.1/gcc_64`.

**Proposed text**

> Only a build that would inherit Qt from `dev` SHALL inspect that choice. An explicit applicable Qt takes precedence. Inheritance requires an unambiguous Qt of this project's actual `dev` folder. An unavailable or conflicting inherited choice SHALL lead to 2 with the folder and `--qt-path`. A busy folder whose choice cannot be established SHALL lead to 1.

For D21, a notice can disappear among thousands of lines.

**Example.** An agent edits an already compiled source while ASan runs and reads only the final line.

**Proposed text**

> When a checked input is found to have changed during the run, the last line SHALL state that the result covers different states of the project. The status stays unchanged. The help SHALL advise against editing during a check and explain that the command gives no result for a particular commit.

## 7. What I would leave out of the first version

I would keep all five steps. The trials justify the cost of the analyzer and the need for a shorter route after a failure.

I would reduce these obligations.

| Candidate | Recommendation |
|---|---|
| D20, every compiler-specific option | Limit support to known, tested exceptions. Give a clear failure for unsupported cases. |
| D21, detecting changes to every project file | Limit the promise to observable changes to relevant inputs. Avoid introducing a general repository snapshot mechanism. |
| D23, a command for every source associated with a repeated header finding | Offer one useful representative command for the finding. Make the other commands available under `--verbose`. |
| Exact incremental rebuilding in “One test” | Require reuse of the existing folder. CMake and the project determine what needs rebuilding. |
| Full reproduction of every analyzer run by an ordinary command | Explain the difference between the raw analyzer result and the policy applied by `check`. |
| Special handling of projects moved between runs | Keep the ordinary refusal and recovery advice. |
| Universal support for recovery after arbitrary interruption | Guarantee recovery where ownership remains established. Refuse ambiguous contents safely. |

I would also reconsider the complexity of D07 during design if reading the daily build reliably requires new locking or recovery machinery. The observed difference between Qt versions is a real need, so I would keep the user-visible behavior for now.

## 8. What would still surprise someone who knows only `--help`

The new help requirement is useful. I would add the following information, in short examples where possible.

- **A successful automatic check may have run only one step.** CI should explicitly name the checks it requires.
- **`check clang-tidy` includes a clean strict build.** `check asan` can run independently. `check format` needs neither build.
- **The command examines the working project**, including eligible untracked files, rather than a particular commit or its changed lines.
- **A project preset can weaken the apparent check.** A Debug build or disabled warning promotion can still pass.
- **The daily Qt can influence the result.** Other options remembered in the daily build are not inherited.
- **The caller's compiler flags, sanitizer options and test filter are removed.** Show how to supply an intentional project setting and how an ASan preset preserves instrumentation.
- **The tool starts project code.** Configuration, compilation and tests can write elsewhere or download dependencies. A separate binary directory cannot prevent that.
- **The retained folders and their reports have limited lifetimes.** Explain which subsequent commands empty them and which reports are current.
- **The short diagnostic commands have limitations.** A complete check remains necessary before treating a correction as verified.

Additionally, the promise that the tool itself changes only `build/check` should preserve the existing `cli` exception for installing its programs. A CI can place `XDG_DATA_HOME` inside the project. This case already appears in the requirements of `format`.

## 9. What I verified

I recorded the start with `date -u` at **2026-12-27 19:58:44 UTC**. The final time check was **20:03:08 UTC**, within the requested limit.

### Verified directly

I read the five subject documents, the requested context, the repository instructions and development guide, both first-round reports, all rejection reasons and the corrections relative to `HEAD~1`. I inspected the four named implementation files and relevant adjacent code and tests.

I counted 24 requirements and 64 scenario headings in the check capability. Two headings have the same identifier.

I also constructed an in-memory status model covering all 32 selections, including the automatic run. It evaluated 14,155,776 combinations of representative Git, format, analyzer, build, test and instrumentation states. This exercised the proposed precedence and identified the retry problem. It cannot establish the behavior of an implementation that does not yet exist.

I ran the following read-only experiments using pipes and syntax-only compilation or preprocessing.

| Experiment | Observed result |
|---|---|
| clang-tidy 18.1.3 and 20.1.2, a finding in an included input | Suppressed by default, reported with an inclusive header filter. |
| Missing and explicitly empty `WarningsAsErrors` | Both produced the same effective empty value in the configuration dump. |
| Misspelled name in `WarningsAsErrors` | Both versions accepted it with `--verify-config`, and the intended finding remained a warning. |
| `Checks: '-*'` and a misspelled sole enabled check | Both had no enabled checks. Configuration verification distinguished them. |
| Unknown `-fno-canonical-system-headers` | Both analyzers returned 1 and could still report an ordinary finding. |
| Unknown option together with a missing included file | The same run produced both errors. Ignoring the entire failure would hide a real problem. |
| GCC 13.3 and `-Werror=unused-variable` | GCC accepted the example. Both analyzers rejected it despite the general `-Wno-error` override. |
| GCC 13.3 and `-fno-weak` | The compiler and analyzers examined different conditional code, as described in I10. |

I checked the installed CMake 3.28 documentation for compilation database export, warning promotion, parallelism and CTest retries.

### Reasoned through only

I did not create projects or files, run an implementation of `check`, exercise concurrent deletion, mount filesystems, kill builds, compile Qt projects, repeat the KeePassXC trials or reproduce the supplied clang-tidy 23.1.8 observations.

The folder-loss, concurrency, instrumentation coverage, report freshness and suggested-command cases are requirements walkthroughs. The compiler classification for older CMake is supported by the existing source and tests.

I did not run uv, pytest, the full project check or OpenSpec validation because of the read-only instruction.

**No files, commits or Git state were changed.** All four review questions are addressed.
