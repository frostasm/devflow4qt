---
reviewer: codex:gpt-6.3-astra:high
date: '2026-12-27'
commits: f326a7738e7b23a471c3941770c119ead6091440
---

# Requirements review of `devflow4qt check`

**Verdict — revise before approval.** The five steps make a useful command. I would keep them, the positional step names, the separate build folders and the distinction between an automatic run and a run with named steps.

Three things need settling before design begins.

1. What `check` may remove, including after an interruption and during another run.
2. Exactly what a successful result certifies, especially for tests, sanitizers and clang-tidy.
3. Which settings determine the result on a developer's computer and in a fresh CI checkout.

I found **3 critical, 14 important and 4 minor findings**. The most consequential proposed decisions to change are D05, D07, D09, D12 and D15.

I used the priorities in `docs/goal.md`, in particular preservation of the user's files, an honest answer, and working with an existing project. I treated the owner's decisions about hooks and `typos` as settled.

## 1. What a user would experience

The following is my reading of the proposed requirements, before the corrections below. These are walkthroughs, not executions of `check`, which does not exist yet.

| Daily case | What would happen or surprise the user |
|---|---|
| Small project without settings | With tests, one command means two clean builds and two test runs. Without tests, a single Release build can give 0. Both are reasonable if the help explains them. |
| First `.clang-tidy`, 300 findings | Adding a settings file turns a passing CI into a failing one. The proposal requires showing every finding, offers no concise way to understand their distribution and leaves the treatment of header filters open. |
| Large project | The supplied KeePassXC trials suggest about 44 minutes for the three expensive parts together, at the respective job counts tried. The next run pays the cost again. Even `check clang-tidy` starts with a clean Release build. |
| `FetchContent` library | A warning in a dependency can stop the entire check before any test or analysis. `SYSTEM` alone does not solve that. The proposed advice also depends on the CMake version. |
| Submodule | Its files should be outside formatting and analysis, but its compiled targets can still stop the build. Its headers can produce findings when included from the project. The boundaries are insufficiently explicit. |
| Project without tests | Automatic `check` can pass. `check test` cannot. A project with tests only in Debug may look like a project without tests. |
| Fresh CI clone | CMake can choose a different Qt from the developer's run. The same command can also build different features because `build/dev` contributes Qt but none of its other options. |
| Agent checking its last change | `check` examines the working project, including unrelated changes and eligible untracked files. Neither a commit nor its changed lines are the unit of work. A green result for a subset is particularly easy to mistake for a full result. |
| `check` twice | Both runs rebuild from scratch. The second can remove evidence of the first failure. Reports of steps omitted in the second run may still look current. |
| Developer continues editing | The formatter, compiler, tests and analyzer can examine different contents. Another `build` may run, but that does not give `check` a consistent view of the sources. |
| Project inside a larger repository | The parent repository can supply settings. Sibling projects should contribute neither sources nor findings. The meaning of a project header and inherited analyzer settings needs clarification. |
| Computer with only Clang | The requirement calls for GCC, while the existing sanitizer selection can leave the compiler to CMake when GCC is unavailable. Whether this runs, fails with 3 or silently checks with Clang is unclear. |

The existing `cli` help requirement is necessary, but `check` needs a requirement about the particular facts that its help must explain, as `format` has.

## 2. Critical findings

### C01 · Proof of ownership is insufficient for automatic deletion

**Place** — `check/spec.md` lines 158–176, modified `build/spec.md` lines 3–5, D17.

**Problem.** Having evidence that a previous run made a folder does not establish that everything currently in it is disposable. The existing `folder.py` distinguishes ownership from whether it is safe even to *suggest* removal. The proposed automatic removal has a weaker stated condition.

**Example.** After a successful check, a developer puts a tracked file, a separate build, a toolchain file needed by the next run, or another checkout into `build/check/asan`. The earlier record is still genuine. Another example is a real `build/check` reached through a link at `build/`, outside the project.

The existing link scenario does not settle the latter case. A blanket refusal of every link anywhere beneath a build would also reject ordinary generated library links.

**Proposed text**

> Before removing anything, `check` SHALL establish that each folder it will empty is a build of this project made by `check` at this place. It SHALL refuse an uncertain owner, a copied or conflicting record, a link on the way from the project to that folder, a tracked project file, another independent build or checkout, and a folder containing an input needed by this run. It SHALL never follow a link while removing contents. On refusal it SHALL end with 2 before the first step, name the place and the reason, and leave the folders unchanged.
>
> The help SHALL say which folders are disposable, including files that a user leaves in them between runs.

Distinguish build-owned contents of `FetchContent` from an independent checkout. Add scenarios for a linked `build/`, a copied record, a tracked file added after a valid check and a needed input inside the folder.

### C02 · The exclusion of simultaneous runs must survive cleanup and a killed process

**Place** — `check/spec.md` lines 158–180 and 225–227, `build` requirement “One build at a time”, `folder.py` lines 120–158 and 208–228.

**Problem.** The existing lock belongs to an open folder. It cannot protect a replacement folder with the same path. The current build contract also lets work proceed without locks on some file systems. Automatic deletion makes that fallback unsafe.

The scenario “After an abrupt end” promises immediate normal operation even when descendants of the killed process may still have the folder in use.

**Example.** A check is killed during its ASan build. Another check starts while Ninja's children still run. Alternatively, a second run starts during removal and recreation of a build folder.

**Proposed text**

> From before the first change to its folders until all programs using them have ended, a real `check` SHALL exclude another `check` of the same project, including during cleanup and between steps. Another run SHALL end at once with 1 and say when to try again. If exclusive use cannot be established, the tool SHALL end with 1 without emptying a folder.
>
> After an abrupt end, a later run SHALL recover the folders that it can establish belong to the interrupted check. While programs of the earlier run still use them, the rule for simultaneous runs applies.

Retain the existing `cli` stopping rules, including the exception for a process that has established its own session. Test termination with several analyzer workers, a blocked output pipe and a retry during cleanup.

### C03 · A successful ASan step can certify an uninstrumented test

**Place** — `check/spec.md` lines 111–121 and 182–184, D15, `build` requirement “Settings of a new folder”, `sanitizers.py` lines 67–81 and 114–137.

**Problem.** The explicit failure concerns only a project preset *without* address sanitization. It leaves open partial instrumentation, a project replacing flags, `-D` removing them, and an instrumented unrelated target beside an uninstrumented test.

The existing build command warns about lost flags in a build of the tool. It does not enforce them. The proposed check needs a stronger contract.

**Example.** An `asan` preset instruments the application but leaves `parser_test` and the library under test without address sanitization. CTest passes. Finding `-fsanitize=address` somewhere in the build proves very little.

**Proposed text**

> For `asan`, the tool SHALL establish which C and C++ targets of the project in this build have address sanitization. When a target under test or a test program that the project builds lacks it, or the tool cannot establish that the requested check took place, the step SHALL fail with 1. It SHALL name the first affected target, the number of others and the setting to check. This applies equally to settings of the tool, a preset, `-D` and the project.
>
> The result SHALL say which of the other checks of the `asan` build are missing. It SHALL NOT claim that an external program or an uninstrumented library was checked.

Decide explicitly whether undefined behavior and standard-library assertions are also mandatory for a green `asan`. I would require the advertised checks for the tool's own build and describe any permitted reduction in a project preset.

## 3. Important findings

### I01 · Release cannot decide whether Debug has tests

**Place** — `check/spec.md` lines 19–29, 39–41 and 104–121, D03–D05.

**Problem.** “When CTest knows a test” has no single answer for a project. It has an answer for each configuration. The existing `test` specification already has a scenario for this.

**Example.** A project registers all tests with `CONFIGURATIONS Debug`. Release has none. If that prevents the ASan build, an automatic check can pass without trying the project's only tests. The reverse is possible too.

**Proposed text**

> The tool SHALL decide separately for each build whether it has tests. The absence of Release tests SHALL NOT establish the absence of tests in the `asan` build. When configuring alone establishes that a build has no tests, the tool need not compile that build solely to look for them. When discovery needs the build, it SHALL build first.
>
> A test step with no registered tests is left out in an automatic run. For a named step the rule for a missing test of `test` applies.

Replace “nothing is built for `asan`” with a scenario where configuring that build establishes that there are no tests. Add Debug-only, Release-only and delayed-discovery scenarios.

### I02 · Distinguish absence, failure and absence of evidence

**Place** — `check/spec.md` lines 7–9, 19–41 and 59–61, D04, ADR-0002.

**Problem.** There are several materially different reasons why a step might perform no work. Only some justify a successful automatic run.

**Example.** All registered tests are disabled, CTest cannot list tests, every source is excluded from analysis, or every formatter is disabled by settings. At present these can be interpreted as either omissions or passes.

**Proposed text**

> A step passes only after it has checked at least one applicable input and satisfied its own success condition. A step with no applicable input SHALL be reported as left out, with the reason, unless its capability defines this as a failure. An inability to determine the inputs or results SHALL NOT count as an omission.
>
> A real automatic run ends with 0 only when all applicable steps passed, at least one passed, and none was prevented by a missing requirement or an error.

I recommend the following observable outcomes.

| State | Automatic run | Explicitly requested step |
|---|---|---|
| No applicable settings | Left out | 2 |
| No repository for a Git-based step | Left out | 2 |
| Git needed but unavailable | 3 unless another failure takes precedence | 3 |
| Git refuses the repository | 1 | 1 |
| No registered tests | Left out | 2 before building, 1 when established only afterwards |
| All registered tests skipped or disabled | 1 | 1 |
| CTest discovery or reporting fails | 1 | 1 |
| No eligible compiled source, established after building | Left out, with reason | 1 |
| Failure to obtain reliable information about compiled sources | 1 | 1 |

The last two rows are particularly important for CI.

### I03 · The independent ASan build is treated as a dependency

**Place** — `proposal.md` line 14, `check/spec.md` lines 39–41 and 59–69, D05 and D13.

**Problem.** `asan` can run by itself. A failed Release build does not logically prevent it. The proposal promises that independent work continues, while the spec makes an exception based on an assumption about repeated errors.

**Example.** `devflow4qt check build asan` fails on a Release-only warning. Debug would compile and reveal a use-after-free, but the requested ASan step is suppressed.

**Proposed text**

> A failed Release build prevents its `test` and `clang-tidy` steps. A failure of another step SHALL NOT prevent an independent step. In an automatic run the tool MAY leave `asan` unstarted after a failed Release build to avoid another expensive build. In that case it SHALL say why and offer `devflow4qt check asan`. An explicitly requested `asan` SHALL still run when its own prerequisites are available.

For a simpler single rule, I would also accept always continuing with independent ASan. I prefer the explicit-step exception because of the measured cost of a large failed build.

### I04 · The precedence of failures is incomplete

**Place** — `check/spec.md` lines 39–41, 59–74 and 147–156, ADR-0002, `cli` requirements “Programs of the tool” and “Exit status”.

**Problem.** A failure with status 1, a missing external program with 3 and a bad setting with 2 can coexist. Download failures are also different from missing external prerequisites. Some settings are only knowable after configuring.

**Example.** Formatting would fail, a project has no tests, and the compiler is missing. Or clang-tidy has not been installed and uv cannot download it. The latter is 1 under `cli`, even though the program is missing locally.

**Proposed text**

> A wrong argument or a wrong setting established before the run starts its work ends the run with 2. A failure to obtain a program the tool provides counts as a failure under `cli`. A known missing external prerequisite counts as 3. Once work has started, a failure, an uncertain cause or a setting found wrong only after building counts as 1. A failure with 1 takes precedence over 3. Independent work continues where possible.
>
> The output SHALL report all causes that the run established, including those that did not determine its exit status.

Add a scenario for a failed formatter installation alongside successful independent work and one for a late invalid setting after an earlier failure.

### I05 · Inheriting Qt from `dev` weakens reproducibility

**Place** — `check/spec.md` lines 182–192, D07 and D08, `build` requirements “Qt of a new build folder” and “Qt of an existing build folder”.

**Problem.** D07 gives a previous local build influence over an otherwise clean run. D08 removes precisely that influence for all other options. The reason given for D08 applies to Qt too.

There is also ambiguity between a build called `dev` and the literal folder `build/dev`.

**Example.** Two worktrees have identical source files. One has a previous `dev` build with Qt 6.8.3. The other finds Qt 6.4.2. A third has a preset `dev` whose folder is `out/debug`, or a `dev` record that disagrees with a cache rewritten by plain CMake.

**Proposed text**

> Each build of `check` SHALL choose Qt as a new build folder of `build` does, with the options of this run and the applicable preset. It SHALL NOT inherit settings from an earlier build. It SHALL name the version, folder and origin of the Qt actually used by each build.
>
> When the tool knows that the daily build uses another Qt, it MAY name the difference and offer the command with `--qt-path` for that Qt.

This gives the most predictable behavior in CI and avoids examining or locking daily build state.

If the owner keeps D07, require an unambiguous, accepted, still-existing Qt of the current project's actual `dev` folder. Define the result for a stale, moved, conflicting or busy folder and for two presets naming different Qts. Never silently substitute another Qt after promising the inherited one.

### I06 · Presets can contradict the names of the checks

**Place** — `check/spec.md` lines 88–90, 111–113 and 182–200, D09 and D15.

**Problem.** A preset counts “with everything but its folder”. A `strict-gcc` preset may select Debug or turn warning errors off. A caller may specify `-DCMAKE_BUILD_TYPE=Debug`, which is passed to both builds. D09 explicitly permits disabling strictness globally, while the preset scenario promises warnings remain errors.

**Example.** `devflow4qt check -DCMAKE_BUILD_TYPE=Release` can make both builds Release. A green summary can then be read as evidence of both Release and Debug behavior.

**Proposed text**

> A project preset supplies the settings of its build except its folder. The settings required by the selected step SHALL still hold. A conflicting option or preset known before work starts SHALL lead to 2 and name the conflict. When the effective configuration contradicts a required setting, the step SHALL fail with 1 and name the actual and required settings.
>
> A `-D` of this run counts for each selected build to which it applies. No setting of an earlier `check` is carried over.

State which properties are required and which are defaults in `docs/project-interface.md`. In particular, settle build type, compiler, warnings and sanitizers.

### I07 · “Every warning” promises more than CMake provides

**Place** — `check/spec.md` lines 88–102, D09 and D10.

**Problem.** `CMAKE_COMPILE_WARNING_AS_ERROR` initializes a target property. It applies to compilation, has compiler-specific support and can be overridden. A project can also use `-Wno-error=...`. It says nothing about linker warnings, CMake warnings or warnings from custom commands.

Furthermore, the target property `SYSTEM` and the `SYSTEM` argument of `FetchContent_Declare` are from CMake **3.25**, while the proposed minimum is **3.24**.

**Example.** With GCC 13.3 I confirmed that an unused variable still gives a warning and status 0 with `-Wall -Wno-error=unused-variable -Werror`.

**Proposed text**

> The Release build SHALL request that the compiler treat enabled compile warnings as errors for the project's targets. The project chooses the warnings and can exempt dependency targets. The output SHALL explain known exceptions that weaken this check. It SHALL NOT describe success as the absence of all warnings.
>
> The help SHALL distinguish the compilation of a dependency from warnings in its headers when used by another target. It SHALL give advice that works with the named version of CMake.

Keep 3.24 for the warning property. Explain that `SYSTEM` as proposed requires 3.25. Do not recommend disabling warning errors globally as a way to obtain an ordinary strict pass.

### I08 · The Release warning scenario does not demonstrate the promised failure

**Place** — `check/spec.md` lines 92–94.

**Problem.** I tried the stated case with GCC 13.3 and both Qt 6.4.2 and 6.8.3. In both, the disabled `Q_ASSERT` still contains its expression in `false && (cond)`. GCC considers a variable in that expression used.

**Example.** `int i = 1; Q_ASSERT(i == 1);` compiled with `-DQT_NO_DEBUG -Wall -Werror` without the intended warning.

**Proposed scenario**

> **WHEN** a local variable is used only inside `#ifndef QT_NO_DEBUG`, the project asks for `-Wall`, and `devflow4qt check build` runs
> **THEN** the Release build fails with the unused-variable diagnostic and the exit status is 1.

I confirmed this replacement produces the intended difference. The separate test involving the side effect of a call inside `Q_ASSERT()` remains useful.

### I09 · The analyzer's source set cannot be inferred from one condition

**Place** — `check/spec.md` lines 123–145, D12 and D13, `format` requirement “Files of the project”.

**Problem.** “Compiled” and “has a compilation command” differ. CMake can describe targets outside the default build, omit export of commands for a target, use unity builds, or compile the same source with different definitions. A missing compilation database is different from an optional example being switched off.

**Example.** A project sets `CMAKE_UNITY_BUILD=ON`. The database contains generated unity sources. Excluding generated files and sources without their own command can leave no original source to analyze. Another project compiles `shared.cpp` twice with different feature definitions.

**Proposed text**

> The analyzer takes project sources from the file selection of `format`, restricted to C and C++ and independent of formatter settings. It SHALL use the actual compilation settings of the selected Release build and SHALL NOT accept a guessed command. For a source compiled in materially different ways it SHALL check each applicable compilation or report the limitation.
>
> A source outside this build is left out with a notice. Missing, unreadable or unusable compilation information for work that the step is meant to check SHALL fail the step with 1. A step that checked no source SHALL NOT pass.

Add scenarios for unity builds, missing compilation information, a target excluded from the default build, and one source built with two sets of definitions. A clear unsupported-case failure is sufficient for uncommon configurations.

### I10 · Findings in headers and exclusions need one consistent boundary

**Place** — `check/spec.md` lines 123–137, D11 and D12.

**Problem.** clang-tidy normally does not display most included-header diagnostics. Its configuration can restrict or exclude headers. The settings used for a translation unit also do not automatically give an included header the exclusions of a separate `.clang-tidy` beside that header.

“No file below `third_party/` is looked at” cannot hold when compiling or analyzing a source that includes one of its headers.

**Example.** `src/a.cpp` includes `third_party/lib.h`, and `third_party/.clang-tidy` has `Checks: '-*'`. The header has to be read. The requirement does not settle whether its finding counts. Likewise, `apps/editor` can include a header from `libs/common` in the same repository but outside the selected project.

**Proposed text**

> The analyzer SHALL report enabled findings in eligible project sources and included project headers. The boundary for counting a finding is the project folder, with the exclusions for generated files, links and other repositories defined by the project interface. The help SHALL state how header filters and exclusions in the project's settings affect this rule.
>
> An excluded folder supplies no source for a separate analysis. Findings located in its excluded files do not count. An error that prevents analysis of an eligible source still fails the step, wherever the error was reported.

I would include project headers by default, respect explicit project restrictions and report restricted coverage. Define the location as that of the primary diagnostic, with related notes kept with it.

### I11 · Disabled checks, invalid settings and inherited settings can be confused

**Place** — `check/spec.md` lines 31–33, 135–137 and 147–156, D14.

**Problem.** A deliberate exclusion and a misspelled check can both yield “no checks enabled”. A `.clang-tidy` can also request inheritance from above the repository. The scenario about a settings file above the repository covers only the absence of an in-repository file.

**Example.** With clang-tidy 18.1.3, both `Checks: '-*'` and `Checks: '-*,readability-typooooo'` gave status 1 from `--list-checks`. `--verify-config` accepted the former and rejected the latter. `--dump-config` returned 0 for both.

**Proposed text**

> Before the first step, the tool SHALL reject an unreadable or invalid applicable analyzer configuration, an unknown key or check reported by the selected analyzer version, and an invalid inherited configuration, with 2. It SHALL show the diagnostic, the file, the version and how to choose another version.
>
> An intentional disabling of all checks for a folder counts as an exclusion. It SHALL NOT hide an invalid configuration. Settings above the root of the work tree SHALL NOT affect the result, including through inheritance.

If bounding inheritance is impractical for a particular supported version, refuse that configuration with a useful diagnostic. Keep the mechanism of checking YAML and analyzer diagnostics for the design.

### I12 · The command can pass on several different versions of the sources

**Place** — `check/spec.md` lines 7–17, 147–156 and 178–180, `format` scenario “Settings that change meanwhile”.

**Problem.** The project can change during a long run. The separate build folders protect build state, but they do not protect the inputs.

**Example.** Formatting checks `a.cpp`. A developer edits it while Release compiles another file. The tests run the earlier executable and clang-tidy reads the edited source. All steps can pass although the final contents were never checked together.

**Proposed text**

> `check` works on the files on disk. The help SHALL say that the files and settings being checked should remain unchanged during the run. When the tool detects a change to an input that can invalidate an earlier result, it SHALL end with 1, name the changed input or its group and ask for another run. It SHALL NOT describe the result as a check of a particular commit.

Include a test with an edit during compilation and another with changed analyzer settings after validation. Avoid promising an atomic snapshot. A separate checkout is unnecessary for this command.

### I13 · The promise to change nothing outside `build/check` is too broad

**Place** — `proposal.md` line 13, `check/spec.md` lines 8–13 and 182–200, `cli` requirement “Programs of the tool”.

**Problem.** A CMake project can write into its source tree, run a generator, update a golden test file or direct build outputs into `build/dev`. A caller can place `XDG_DATA_HOME` in the project. The tool cannot guarantee the absence of all those changes simply by choosing another binary directory.

**Example.** A `strict-gcc` preset sets `CMAKE_RUNTIME_OUTPUT_DIRECTORY` to the daily build's directory. Another project has no `.gitignore`. The new check folders alone change `git status` in the latter.

**Proposed text**

> The tool itself SHALL NOT edit project sources or reuse a daily build folder for the builds of `check`. Its own build files SHALL be confined to its check folders. The usual installation of programs under `cli` still applies. The help SHALL say that configuring, building and testing run commands of the project, which can write elsewhere.
>
> In a project whose build and tests write only to their build folders, no other project file is changed.

Test preservation of existing files, including ignored files. Restrict the unchanged `git status` assertion to a fixture where the output folders are ignored.

### I14 · Environment precedence can reintroduce the errors that D16 intends to prevent

**Place** — `check/spec.md` lines 202–211, D16, `test` requirement “Findings of the sanitizers”, `cli` requirements “Printed commands” and “Environment of the caller”.

**Problem.** Removing the six caller variables is sensible, but the text does not say when this happens relative to preset evaluation. The preset can expand `$penv{CXXFLAGS}`, set `ASAN_OPTIONS=detect_leaks=0`, or change ccache settings. Test properties can change sanitizer options again.

**Example.** The caller has `CXXFLAGS=-w`. A preset sets `CXXFLAGS` from `$penv{CXXFLAGS}`. The tool prints a notice that it ignored the caller's variable while the compiler receives it.

**Proposed text**

> For the builds and tests of `check`, the six named caller variables SHALL be absent when the tool evaluates presets and starts programs. The project can supply its own settings. The required properties of a selected step still apply. The tool SHALL disable ccache for these builds, including when a preset selects it.
>
> The output SHALL name the caller variables that were removed, without their values. Printed commands SHALL reproduce the changes. The result SHALL disclose known settings of a preset or test that prevent a promised sanitizer check.

Keep `CC`, `CXX`, toolchain selection and unrelated environment variables. The `cli` environment rule specifically protects variables such as `PATH` and `PYTHONPATH`; D16 need not contradict it.

### I15 · Compiler selection needs a rule for a computer with only Clang

**Place** — `check/spec.md` lines 71–73 and 88–90, D19, `sanitizers.py` lines 44–64, `openspec/config.yaml`.

**Problem.** The existing sanitizer helper chooses GCC only when both GCC programs are available and a compiler has not been named. Otherwise CMake can choose one. D19 promises GCC by default and allows the caller to name another compiler. The proposal goes further and describes a result about GCC.

**Example.** Only Clang is installed and neither `CC` nor `CXX` is set. A successful Clang build cannot establish that GCC accepted the source.

**Proposed text**

> With no compiler or toolchain named by the caller or the applicable preset, the check builds SHALL use GCC for the languages needed. If the required compiler is known to be missing, the tool SHALL end with 3 and say how to obtain it or name another compiler. The output SHALL name the compiler actually used for each build.
>
> An explicitly selected compiler other than GCC MAY be used. The tool SHALL say that this configuration was not tested and SHALL make no claim about GCC.

Include `CC=gcc-14 CXX=g++-14`, an explicit Clang selection, a preset toolchain, and a C++-only project. An uncertain compiler configuration failure remains 1.

### I16 · Results and retries can hide incomplete coverage

**Place** — `check/spec.md` lines 213–227, D04, D11 and D18, `cli` requirements “Printed commands”, “Errors name the next step” and “Offered commands”.

**Problem.** The last line must carry failures, omitted and blocked steps, Qt, commands, sometimes file names and counts. It does not distinguish steps outside the request from steps prevented by failure. Nor does it require the retry to restore the originally intended coverage.

**Example.** A complete check fails during Release. The suggested retry is `check build`. It passes. An agent now has a green result despite never having tested or analyzed the repaired project.

Another example is 300 analyzer findings, each potentially accompanied by a long command and diagnostic context.

**Proposed text**

> At the start of each selected step, the tool SHALL name it on standard error. At the end it SHALL distinguish passed, failed, unavailable, blocked by another step, and left out by the project. Steps outside the request need no result.
>
> The last line SHALL identify a partial run as such. It SHALL give a concise result, counts of findings and omissions where applicable, and the required next action. When a failure prevented later checks, the offered command SHALL repeat the original selection. Otherwise it MAY repeat only failed steps and their prerequisites.
>
> For clang-tidy the ordinary output SHALL give each distinct finding once, grouped in a stable order, with a short summary by check. Full diagnostic context and progress for successful work may be left to `--verbose`.

Keep the existing rule that an offered command works in the original invocation directory and preserves applicable options. Give a concrete example for `--project`, relative `--qt-path`, repeated `-D`, and `-j`.

Define a duplicate finding by file, location, check and diagnostic, so two different findings on the same line are retained. A crash, incomplete run or unreadable analyzer result fails with 1 even if no finding was collected.

### I17 · Reports and dry runs must describe the current run

**Place** — `check/spec.md` lines 158–160, 213–215 and 229–235, D17 and D18, `test` requirements “Result of the tests” and “Dry run of the tests”.

**Problem.** Leaving build folders supports diagnosis, but CI may collect a previous JUnit report for a step that did not start. A dry run must also avoid using old contents as evidence for the forthcoming clean build.

**Example.** Yesterday both test suites passed. Today Release fails to compile and ASan never starts. A CI job collecting `build/check/**/devflow4qt.xml` can still publish yesterday's ASan results.

**Proposed text**

> A report identified as the result of a test step SHALL belong to this run. A run SHALL make clear which reports it produced and which earlier reports, if retained, do not belong to it.
>
> A dry run SHALL plan each selected build as an empty folder, show the steps whose applicability is still unknown as conditional, and leave all folders, reports and logs unchanged. It SHALL NOT start CTest discovery or run a project program. Its exit status follows the dry-run rule of `cli`.

Choose and document stable report paths if CI is expected to collect them. Add a second-run scenario with an earlier successful report and a newly blocked step.

## 4. Minor findings

### M01 · The help needs to explain the cost and the scope

**Place** — `check/spec.md` lines 39–49 and 88–90, D02 and D06.

**Example.** An agent types `check clang-tidy` expecting a fast analysis of its last edit. It gets a complete Release build and project-wide analysis.

**Proposed text**

> The help SHALL describe the five steps, their prerequisites, how a project switches them on, the difference between automatic and named steps, the effect of a partial run on the result, the two clean builds and their retained folders. It SHALL say that the command checks the working project, including eligible new files, and can take much longer than `build`. It SHALL give examples of a full run, a CI run with required steps, a smaller run and a preview.

Useful examples would include `check format`, `check test`, `check asan`, and `check build test asan clang-tidy --qt-path FOLDER -j 2`. Point an agent seeking one test to `devflow4qt test NAME`.

### M02 · The default number of analyzer jobs is ambiguous

**Place** — modified `cli/spec.md` lines 4–6.

**Example.** A CI container sees 32 processors on the host but is allowed to run on two. Starting 32 instances of clang-tidy can exhaust memory.

**Proposed text**

> Without `--jobs`, clang-tidy SHALL run at most one analysis at a time per processor available to the process, and at least one when work is available. When the number is unknown it SHALL use one. The help SHALL explain that the environment variables of CMake and CTest do not limit clang-tidy.

I would measure memory use in the large trial before fixing a higher default. Keep the current `-j 1` scenario and add one for the default under a restricted processor set.

### M03 · Several scenarios assume results the fixture does not guarantee

**Place** — `check/spec.md` lines 11–13, 23–29, 63–65, 107–117 and 217–219.

**Example.** A test can lose memory that is still reachable, use an allocator the sanitizer does not observe, or run without source information. A diagnostic need not name the allocation line in every such case.

**Proposed text**

> In the leak scenario, use a program built with source information that makes an unreachable allocation detectable by LeakSanitizer and otherwise passes. The sanitizer diagnostic is shown and the step fails with 1. When the diagnostic has a source location, the output retains it.

Likewise, qualify fixtures that expect all five steps to run with the applicable settings, available programs and successful independent prerequisites. The test about a Release-only failure should say that nothing else fails.

### M04 · The proposal overstates what the command establishes

**Place** — `proposal.md` lines 5–7 and 22, `check/spec.md` line 3.

**Example.** A passing suite exercises only a small part of the program, or the project has no tests. It cannot establish that no test makes an invalid memory access in general, let alone that the project is ready for release.

**Proposed text**

> `check` runs the applicable formatting, compilation, test and analysis checks of a Qt project in clean build folders. It reports which checks passed, which failed and what it did not check.

The purpose can still describe the handover use case. Avoid making readiness itself the certified result.

## 5. Review of all decisions

The recommendations below are my review of the proposed decisions. They do not reopen the owner's decisions.

| ID | Verdict | What I would do and why |
|---|---|---|
| D01 | Agree | Separate the hooks. A check of the working tree and a check of pushed commits have different inputs and safety properties. Update the process documents as proposed. |
| D02 | Agree | Keep five steps. They catch different classes of problems. Defer coverage and QML checking. The owner's exclusions of `typos` and the commit-message hook stand. |
| D03 | Agree with qualification | A project should work without a tool-specific settings file. Discover tests separately for each build. |
| D04 | Agree with qualification | Automatic omission can give 0 when something meaningful passed and every applicable step completed. Named steps must require actual work. Distinguish missing settings, missing programs, failed discovery and late absence. CI should be shown how to name mandatory steps. |
| D05 | Change | Continue independent steps. Keep the expensive automatic ASan shortcut only with a clear reason and a direct retry. Honor an explicitly requested independent ASan step. |
| D06 | Agree | Positional step names fit the existing commands. Keep fixed execution order and deduplication. No additional selection options are needed. |
| D07 | Change | Use the Qt selection of a new build folder. A previous daily build introduces hidden local state and additional failure and concurrency cases. Offer the daily Qt explicitly when useful. |
| D08 | Agree | A previous `-D` is unsuitable as an implicit input to CI. This is also my main reason for changing D07. |
| D09 | Change | Require meaningful strict compilation and let the project choose warnings. Explain per-target exemptions. Narrow the claim about every warning and reject a globally disabled strict check. |
| D10 | Agree with qualification | Require CMake 3.24 for steps needing strict compilation. `check format` should require no CMake. An independent `check asan` needs only the minimum of its actual capabilities. |
| D11 | Agree | Each enabled, in-scope finding fails the step, regardless of clang-tidy's normal exit behavior. A project selects what it wants checked. Avoid a baseline or a tolerated count in this version. Make large results navigable. |
| D12 | Agree with changes | Exclude generated and genuinely unbuilt code. Expose coverage and distinguish absent targets from lost compilation information. Define the boundary for included headers. |
| D13 | Agree | A finished build gives generated headers and a realistic compilation context. The supplied trials justify its cost. State the cost in the help. |
| D14 | Agree with qualification | Validate applicable settings before expensive work. Cover invalid YAML, unknown checks, intended exclusions, inheritance and the selected version. Avoid promising validation of program behavior that only a real build can reveal. |
| D15 | Strengthen | Require actual address instrumentation independently of who supplied the flags. State the treatment of partial coverage and the other advertised checks. |
| D16 | Agree with qualification | Remove the named caller variables and disable ccache. Define preset expansion and precedence, preserve unrelated settings, and disclose effective exceptions. The reported incorrect cache hits outweigh the speed benefit. |
| D17 | Agree with safeguards | Retain folders for diagnosis and start each build clean. Specify ownership, exclusion, interruption and report freshness. Explain that the next run can remove the previous evidence. |
| D18 | Agree | No new log mechanism is needed. Preserve the existing build and test output behavior and reports. Make progress and the final summary useful for a long analyzer run. |
| D19 | Agree with clarification | Use GCC by default and respect an explicit compiler or toolchain. Report the actual selection. Explain the missing-GCC and untested-compiler cases. |

### About 300 existing findings

I would **not** introduce a baseline, a changed-lines mode, `--allow-failures` or a threshold into this change. They introduce several more meanings of success and require maintaining another interface.

A project adopting clang-tidy can enable a manageable set of checks in `.clang-tidy` and expand it over time. The command should make that path obvious. The future push hook is the appropriate place for the owner's changed-lines behavior.

## 6. What can go

| Candidate | Recommendation |
|---|---|
| Implicit Qt inheritance | Remove D07 and its current scenario. Use the existing new-build rule, with an optional notice about the daily Qt. |
| A global warning-error opt-out in D09 | Remove it from the recommended remedies. Keep an explanation of target-specific exemptions. |
| Repeating general rules for stopping programs | Refer to `cli`. Keep the parallel-analyzer and interrupted-cleanup scenarios because those exercise new behavior. |
| Repeating build and test output contracts | Refer to the capabilities. Specify only their composition, the summary, report freshness and retry behavior. |
| “Before the first step” for every possible program setting | Restrict it to settings that can be validated without running project work. Include explicit rules for later discoveries. |
| A result line for every unrequested step | Omit these lines. Distinguish a partial run in the summary. |
| “Nothing is built for `asan`” as a universal no-tests promise | Replace it with the conditional discovery rule in I01. |
| Exact allocation-line promises | Preserve diagnostics that the sanitizer supplies. Use a controlled fixture for the source-line scenario. |
| The `git status` assertion as the entire preservation test | Replace it with direct assertions about source and daily-build contents. It misses ignored files and depends on `.gitignore`. |
| A general solution to changed-lines checking | Leave it to the future push hook. |
| Additional logs, settings files, version-mismatch notices and coverage | Keep them out. The current scope is already substantial. |

I would **keep** the two small modified capabilities. The change to the removal rule needs a precise boundary, and `--jobs` belongs in `cli`. Their unchanged scenarios are appropriate in complete `MODIFIED` requirements.

I would also update `docs/project-interface.md` as part of this change, as the proposal already anticipates. In particular, remove the deferred coverage build, the message hook and spelling settings from the target interface, settle the open point about trying libraries from another project or explicitly defer it, and document the check folders, report paths, compiler selection, exclusions and analyzer version selection.

## 7. What I tried

I recorded the start with `date -u` at **2026-12-27 19:43:58 UTC**. The review was completed within the requested time limit.

### Verified directly

I read all five subject documents, the requested context, the repository instructions and development guide, the five named implementation files, and relevant adjacent code for sanitizer flags, preset selection, Qt selection, program installation, records and printed commands.

I compared the modified `cli` and `build` requirements with their existing versions. Both retain their existing scenarios. The new `check` specification has 15 requirements and 43 scenarios. I checked the headings and the presence of `WHEN` and `THEN` in memory. This was a structural comparison, not an OpenSpec validation run.

I also ran the following read-only experiments, supplying source through pipes and using syntax-only compilation where applicable.

| Experiment | Observed result |
|---|---|
| GCC 13.3, Qt 6.4.2 and 6.8.3, a variable used only by disabled `Q_ASSERT` | No unused-variable error. |
| Same programs, use inside `#ifndef QT_NO_DEBUG` | Release case failed with the intended diagnostic. Debug case passed. |
| GCC 13.3, `-Wno-error=unused-variable` together with `-Werror` | Warning remained a warning. Status 0. |
| clang-tidy 18.1.3, `modernize-use-nullptr` | Finding with status 0 ordinarily, status 1 with `--warnings-as-errors=*`. |
| Same finding in an included input | Suppressed by default, reported with an inclusive header filter. |
| Intentional disabling and a misspelled check | Both could give no enabled checks. Configuration verification distinguished the two examples. |
| Missing compilation database with sufficient explicit language information | clang-tidy reported that it was running without flags and returned 0 on clean input. |

I checked the installed CMake 3.28 documentation for warning properties, `SYSTEM`, compilation database export, unity builds and CTest properties. It confirms the 3.24 and 3.25 distinction.

### Reasoned through only

I did not create sample projects, execute `devflow4qt check`, build KeePassXC, repeat the timing trials, run signal or concurrent deletion experiments, or reproduce the supplied clang-tidy 23.1.8 observations. The review uses the supplied evidence for those cases. The proposed behavior for fresh CI runs, interrupted cleanup, stale reports and changing inputs is a requirements analysis.

I did not run uv, the project checks or OpenSpec validation because the task required leaving all files and Git state untouched.

**No files, commits or Git state were changed.**

The first approval round should settle C01–C03, the automatic versus explicit result table, and D07. Those choices determine much of the subsequent design and are the most expensive to correct after implementation.
