---
reviewer: codex:gpt-6.3-astra:high
date: '2026-12-26'
commits: 2fcb13883d4b66e33be8dd101d08a67bb9f1aff7..ab331de438baf89989263010aafa575df0a743d0
---

# Review of the build plan and corrected design

**The plan is not ready for implementation.** The remaining blockers include loss of user settings on retry, acceptance of an unverified Qt, inconsistent preset evaluation, and dependencies between tasks that prevent the proposed tests-first workflow.

I found three critical, twelve important and four minor findings.

References below use the following abbreviations.

- **Plan** — `feat--0003-build/plan.md` in the supplied agents’ working directory.
- **CLI** — `openspec/changes/0001-add-cli/`.
- **Build** — `openspec/changes/0003-build/`.

Line numbers refer to `ab331de` and the supplied plan. **Tried** means I ran a read-only experiment. **Read** means the finding follows from the documents, existing files or supplied results.

## Critical

### 1. Retry still removes settings that belong to the user

**Build `design.md` lines 102–107, Plan lines 257–258 and 327–331**

The exception for `Qt6Keychain_DIR` corrects only one of the problems with the wildcards. `-U 'QT_FEATURE_*'` still removes user assignments. `-U QT_DIR` also removes a directory of Qt 5, which the proposed Qt reader deliberately excludes from Qt 6.

There is a further problem when the exception is selected by inspecting the cache. A preset can introduce a new `Qt6Keychain_DIR` that was absent from the cache. The wildcard then removes the preset's assignment too.

**Tried.** CMake 4.4.5 in view mode produced these results.

| Assignment | Before `-U` | After `-U` |
|---|---|---|
| `QT_FEATURE_demo` | `ON` | empty |
| `QT_DIR` | `/sdk/lib/cmake/Qt5` | empty |
| `Qt6Keychain_DIR` supplied by a preset | `/opt/custom` | empty |

An unrelated control variable survived.

There is also an ambiguity concerning `Qt6_DIR-NOTFOUND`. It lies in no Qt, but must be removed to obtain the event required for a second missing-Qt diagnosis. `probe7.log` lines 2–7 demonstrates this necessity.

This contradicts Build `specs/build/spec.md` lines 11–13 and 116–118.

**Replacement text**

> Before a retry, identify the individual cache entries produced by the unsuccessful Qt search. Clear failed search entries ending in `-NOTFOUND` and entries belonging to the rejected Qt. Preserve assignments of the user and the current preset, including unrelated `QT_FEATURE_*` and `Qt6*_DIR` entries. Record enough information to distinguish user assignments from generated entries. Test all three cases, including a preset that introduces a setting only on the retry.

### 2. Reading `Qt6Config.cmake` does not prove that Qt was accepted

**Build `design.md` lines 125–140, Plan lines 138–140 and 167–169**

The corrected design treats the presence of `Qt6Config.cmake` in `cmakeFiles-v1` as proof of a successful Qt selection. A package configuration file can be read and subsequently reject the package.

**Tried.** With CMake 4.4.5 and the actual Qt 6.8.3 configuration files, I asked for an optional package with a nonexistent required component.

```cmake
find_package(Qt6 QUIET COMPONENTS NoSuchModule)
```

For this read-only script experiment I disabled target creation, supplied the Threads dependency and suppressed Qt's deferred target promotion. CMake traced the execution of `Qt6Config.cmake` line 244, where Qt sets `Qt6_FOUND` to false. The result was:

```text
Qt6_FOUND=0
Qt6_VERSION=6.8.3
Qt6_CONFIG=
Qt6_DIR=<prefix>/lib/cmake/Qt6
```

The supplied `probe8.py` lines 142–146 tries a different case. A version that fails the version check prevents the package configuration file from being loaded at all.

**Consequence inferred from the design.** A project can take its fallback branch without Qt, while `build --qt-path ...` reports success with the named Qt and records it as accepted. The ordinary package search in the supplied `work2/log-module` fixture also shows why merely finding a package path in the configure log is insufficient.

**Replacement text**

> The file API identifies the package configuration files that CMake read. Establish separately whether the project's Qt search succeeded. Before relying on this proof, try an optional Qt with a missing required component, a rejected version and a successful search. With a named Qt, an unsuccessful or unverifiable selection ends with 1 and leaves the folder new. Without a named Qt, a project that proceeds without Qt reports that fact.

The design needs a demonstrated way to obtain this distinction before implementation.

### 3. A mixture of Qts can pass when nobody named one

**Build `design.md` lines 118–120 and 125–140, Plan lines 137–140 and 318**

The comparison is conditional on an expected Qt. For a new folder without a named Qt, the expected list is empty. There is no independent rule that requires all Qt configurations and modules to belong to one installation.

**Tried.** With the same read-only Qt script setup, I gave the caller `QT_ROOT` for 6.8.3 and `Qt6_ROOT` for 6.10.1 and ran:

```cmake
find_package(QT NAMES Qt6 Qt5 REQUIRED)
find_package(Qt6 REQUIRED)
```

Both searches succeeded. `QT_VERSION` was 6.8.3 and `Qt6_VERSION` was 6.10.1. The two directories differed too.

This is particularly relevant because the environment of the caller deliberately does not count as a named Qt. The rule also fails to say whether two different installations are acceptable when both occur in a list of expected prefixes.

**Replacement text**

> After every successful configure, first establish that all selected Qt 6 configurations and their modules belong to one Qt. A mixture ends with 1 before building, also when no Qt was named and when several alternatives were named. Then compare this single Qt with the expected alternatives or the existing folder's Qt. Record only a selection that passed both checks.

## Important

### 4. The environment of a preset depends on the answer to the question being asked

**Build `design.md` lines 44–59 and 146–155, Plan lines 109–110 and 302–305**

The question must have the environment of configuring. The command table supplies `CMAKE_GENERATOR=Ninja` and `CMAKE_PROGRAM_PATH` only for a new folder. Whether the folder is new cannot be known until the question has determined its path.

`list_presets()` has no parameter for these changes either.

**Tried.** With CMake 4.4.5, a preset whose folder was `${sourceDir}/out/$penv{CMAKE_GENERATOR}` answered `out` without the variable and `out/Ninja` with it. A condition testing that variable against `Ninja` made a preset disappear from one listing and appear in the other.

An explicit `-B` protects the selected destination during that configure. It does not make the selection stable across invocations.

**Replacement text**

> Define the environment for preset discovery independently of the state of its folder. Use the same environment for listing, asking and expanding the preset on each run. Specify how a generator default is supplied without changing the expansion of the preset between discovery and reuse. Pass that environment explicitly to `list_presets` and `ask_preset`. Test two consecutive runs, a condition and a folder that depend on the generator variable.

### 5. The previous provisional Qt can override a new selection

**Build `design.md` lines 100 and 113–120, Plan lines 145 and 331**

Line 100 says that the recorded selection counts while this run names none. The table makes it a direct name when none of the preceding rows applies. The prefix-path row follows it.

**Example from reading.** A configure with `--qt-path A` fails before acceptance. The next invocation supplies `-DCMAKE_PREFIX_PATH=B`, where B contains a suitable Qt. According to the table, A becomes a direct name and B is discarded. According to line 100, B is a new selection.

The same conflict occurs when a developer changes a preset's prefix path. The planned retry test covers only direct replacements.

**Replacement text**

> Collect all selections of the current run first, including prefix paths. Consult a provisional record only when this collection is empty and the folder is still new. A successful configuration by plain CMake supersedes the provisional selection. Test replacements through `--qt-path`, `-D`, a preset cache variable and a preset environment variable.

### 6. The recovery command for an old CMake policy is incomplete

**Build `design.md` lines 97–109, Plan line 321**

The proposed replacement for `--qt-path` supplies only `-DQt6_DIR`. The design itself explains that the first lookup in projects supporting Qt 5 and 6 ignores that variable.

**Tried.** With a policy minimum of 3.10, requesting 6.8.3 through `Qt6_DIR`, while `CMAKE_PREFIX_PATH` led to 6.10.1, made the `QT NAMES` lookup select 6.10.1. CMake reported that it ignored `QT_ROOT`. Supplying both directory variables made both lookups select 6.8.3.

The real Qt script experiment used the limited setup described in finding 2. The supplied `probe5.log` also confirms the policy behavior for the ordinary `Qt6` lookup.

**Replacement text**

> When CMP0074 prevents the root variables from taking effect, suggest the original command with the selected Qt configuration directory assigned to `Qt6_DIR` and, for a `QT NAMES` lookup, to `QT_DIR` too. Test that the suggested command builds both forms of project and that their reported versions and modules agree.

### 7. An accepted record without a cache has no corresponding command rule

**Build `design.md` lines 78–86, 100 and 144–158, Plan line 342**

The design says that an accepted record establishes the folder's Qt. The command table gives the tool's settings only to new folders. Task 14 explicitly expects an accepted folder without `CMakeCache.txt` to receive the tool's settings and its old Qt.

**Example from reading.** A plain CMake folder using Qt A is adopted by the tool. Its cache is removed, the environment now leads to B, and `devflow4qt build` runs. The record contains A but no explicit selection. The command for a folder that is not new supplies neither A nor the defaults.

The rollback rule also assumes that old cache bytes exist.

**Replacement text**

> Decide separately whether a cache exists and whether a Qt is bound. Without a cache, apply the settings of a new folder. An accepted record still binds its Qt, which is handed over even when it was originally found without an option. Define recovery when there was no cache to restore. Test this after adopting a folder of plain CMake and after changing the caller's environment.

### 8. Restoring the cache does not restore a successfully generated build system

**Build `design.md` lines 134–140, Build `decisions.md` D34, Plan line 339**

The supplied rollback experiment covers a failed configure. Its previous file API reply remained in place. Task 14 also requires recovery after a successful configure with the wrong Qt, which is a different case.

**Checked.** The supplied Ninja rules contain the actual Qt paths in their compile and link commands. CMake 4.4.5 documents that `CMAKE_SUPPRESS_REGENERATION=ON` removes regeneration checks.

**Example inferred from those facts.** The old build uses A. A changed project successfully generates rules for B. The tool rejects B and writes back the cache of A. With regeneration suppressed, a following plain `cmake --build` can use the rules for B, even though the cache and record name A.

Comparing cache bytes alone passes in this situation.

**Replacement text**

> Distinguish a failed configure from a successful generation with a rejected Qt. After the latter, the generated build system may still describe the rejected Qt. Define how the folder is made safe for subsequent use, including plain CMake, and explain any required recovery command. Test the actual generated build and its Qt, with regeneration enabled and suppressed. Verify the cache bytes as an additional check.

### 9. A missing compiler can be reported as a rejected Qt

**Build `design.md` lines 31–33, 134–140 and 165–172, Plan lines 318 and 327**

The Qt comparison runs before diagnosis of configure failure. An expected Qt with no evidence of selection ends with 1. This includes failures that occurred before CMake attempted to find Qt.

**Example from reading.** A new project enables C++ in `project()`. The user supplies a valid `--qt-path`. No C++ compiler is available. CMake stops before `find_package`, leaving no Qt entry.

The proposed flow reports a rejected Qt despite having the compiler evidence required by the specification for status 3. The supplied missing-compiler cache and configure log contain that evidence.

**Replacement text**

> A detected change or mixture of Qt takes precedence over other configure diagnostics. Absence of a Qt alone does not prove rejection when configuring failed before the search. Check the missing-compiler proof independently. Test a missing compiler with and without `--qt-path`, including `asan`, and an unrelated configure error before the Qt search.

### 10. The preset listing cannot always be parsed into names, and the plan rejects valid names

**Build `design.md` lines 44–52, Plan lines 32 and 302–306**

**Tried.** CMake 4.4.5 printed exactly the same listing for these two different presets.

| Name | Display name |
|---|---|
| `a` | `test" - Hello` |
| `a" - test` | `Hello` |

Both produced:

```text
  "a" - test" - Hello
```

No parser of that line can recover the correct name in both cases. The planned test with quotes and spaces does not settle this ambiguity.

CMake also accepted `a/b` as a preset name with an explicit `binaryDir` inside the project. The plan requires unconditional refusal, although the requirement offers every usable configure preset.

**Replacement text**

> Use CMake's answer for the requested name to establish whether the preset is usable. Do not rely on parsing the human-readable listing alone. Preserve ambiguous listing text for diagnostics when necessary. Validate a name as a single safe directory component only when constructing `build/NAME` as a fallback. Validate an explicit `binaryDir` by the ordinary folder rules. Test both ambiguous listings and a slash in a name with an explicit safe folder.

### 11. Printed environment assignments can change the meaning of a command

**CLI `design.md` lines 86–94, Plan lines 70–79 and 218–220**

The revised representation correctly retains the origin of a value. Its rendering ignores the order in which the shell evaluates assignments.

**Tried.** A preset with `TEST=new` and `OTHER=$penv{TEST}` gave `OTHER=old` when the caller had `TEST=old`. On this system's POSIX shell:

```sh
TEST=new OTHER="$TEST" env
```

gave `OTHER=new`. In contrast, `env TEST=new OTHER="$TEST" env` gave `OTHER=old`.

The current tests cover references and changes separately.

**Replacement text**

> Expand every reference against the original caller environment. Render dependent assignments in a form that preserves this rule when pasted, for example with `env`. Test a variable changed by the command and referenced by another assignment, including a cycle of references to the caller's original values.

### 12. The program cache can bypass evaluation of a single marker

**CLI `design.md` lines 63–65 and 75–80, Plan lines 236–244**

The revised digest handles several exported lines. One conditional line still uses the ordinary version directory.

**Example from reading.** A first project installs CMake 4.4.4 without conditions. A second project exports only `cmake==4.4.4 ; sys_platform == 'darwin'`. On Linux, the existing directory looks complete. Reusing it without invoking uv bypasses the marker and selects 4.4.4 instead of the tool's 4.4.5.

There is a related first-installation problem. The printed command uses `uv ... --directory DATA` before establishing that `DATA` exists. I confirmed that uv 0.11.16 fails when asked to change into a nonexistent directory. An empty existing directory in the planned replay test does not cover this case.

**Replacement text**

> Evaluate every conditional requirement for the selected interpreter and platform before reusing an installation, including a single conditional line. Test both cold and already populated data directories. Ensure the installation command printed for a new computer also creates its required parent directory. Replay it with the entire data directory absent.

### 13. The CLI interfaces and task order do not form an implementable sequence

**Plan lines 80–83, 154–155, 185–199, 275–280 and 310–358, both `tasks.md` files**

Several tasks require an interface or behavior scheduled later.

| Consumer | Missing or incompatible prerequisite |
|---|---|
| Task 1 | Its `Stopped` test needs Task 3's exception, although both tasks are independent. |
| Task 1 and Task 7 | `COMMANDS` accepts a callable taking `(Namespace, Output)`, while `build` takes `(Namespace, Path, Output)`. There is no registration or project-resolution adapter. |
| Task 7 | The exact command table includes short-output behavior assigned to Task 8. |
| Task 11 | The moved-project scenario needs removal and recovery commands. `suggest()` first appears in Task 12. |
| Task 12 | Repeated rejected configurations and the old-policy recovery need the retry logic assigned to Task 13. |
| Task 13 | The missing-compiler scenario explicitly includes `asan`, whose implementation is assigned to Task 15. |

Task 5 also depends on Task 1's error type if it is to implement the specified failure of `read_model`.

**Replacement text**

> Establish the common exceptions and the command registration contract first. State which function resolves the project and adapts the command signature. Run independent tasks only after these shared names exist. Introduce the command suggestion helper with the first refusal that needs it. Implement retry preparation before testing repeated Qt selections. Schedule the `asan` missing-compiler case with the first task that provides the sanitizer build. Assign each exact command assertion to the task that completes its behavior.

### 14. The tests-first rule cannot be followed literally for several tasks

**Plan lines 20, 185–186, 193–199, 290–295 and 353–358, CLI `tasks.md` lines 10, 29–36 and 48–79**

The plan requires each new test to fail before its code exists. It also schedules command-level scenarios after the behavior has already been implemented.

**Confirmed by reading.** `tests/test_cli.py` lines 26–30 already tests `--version` against the installed distribution. Task 1's Version scenario therefore has working code and a test already.

Likewise, Task 1 implements shortened-option and jobs validation before Task 7's corresponding marked tests. Tasks 9 and 16 explicitly say to add code only where a scenario fails.

This encourages artificial failures or duplicate tests. It also conflicts with the order required by `openspec/README.md` lines 51–53.

**Replacement text**

> Write each marked scenario test before the first task that implements its observable behavior. Mark an existing test when it already demonstrates the scenario. Record such cases as existing coverage. For integration and regression tests added later, demonstrate that they detect the intended fault through a controlled mutation when the correct behavior already passes.

### 15. The real-Qt tests have no complete CI environment

**Build `design.md` lines 192–195, Plan lines 166–179 and 367–373, Build `tasks.md` lines 67–70 and 124–127**

The design requires two versions in `DEVFLOW4QT_TEST_QT`. The proposed CI has separate jobs for Ubuntu's Qt and a downloaded 6.8.3. Neither job is specified to provide both versions together. The example variable also names 6.10.1, which neither job installs.

The `/usr` scenario is assigned to Task 12, where stand-ins are expected. A stand-in under a temporary prefix cannot establish the behavior of `/usr/lib/x86_64-linux-gnu/cmake/Qt6`.

**Tried.** In CMake script mode, `/usr` did not discover the architecture-specific Qt configuration without `CMAKE_LIBRARY_ARCHITECTURE`. Setting it to `x86_64-linux-gnu` made the configuration appear among the candidates. The supplied `probe8.log` lines 24–27 also shows two unsuccessful real-Qt configurations with `LANGUAGES NONE`.

**Replacement text**

> Define fixtures and CI jobs by the Qt installations each test requires. Run the `/usr` scenario with Ubuntu's real Qt and C++ enabled. Provide at least one job containing both a system Qt and a suitable downloaded Qt for replacement, modules and run-path tests. State explicitly which tests require 6.10.1 and install it for those tests, or use two versions sufficient for their scenarios. Fail a required CI job when any required installation is missing.

## Minor

### 16. The proposed grace-period override has no effect

**Plan lines 216 and 358**

**Tried with Python 3.12.** A default argument `grace=GRACE` retains `30.0` after changing the module variable to `1.0`. Default arguments are evaluated when the function is defined.

The planned test can consequently take 30 seconds despite its override.

**Replacement text**

> Use `grace: float | None = None` and read `GRACE` inside `run()` when the argument is absent, or pass a shorter grace explicitly through the test starter. Verify the value received by the keeper and synchronize the test with a ready signal from the child.

### 17. The output tests miss failures at the actual stream boundary

**CLI `design.md` lines 33–35, Plan lines 175–176, 197, 221 and 288**

Raising an exception from a mocked `last()` does not exercise a closed stdout pipe, subprocess output, or Python's final stream flush.

**Tried.** With Python 3.12, catching `BrokenPipeError` from a flushed write and exiting with 1 still produced an interpreter shutdown diagnostic and exit status 120. A process that wrote one line and then used only standard error finished successfully after the stdout reader closed.

The in-process runner also needs file-descriptor capture for child output. Python stream capture alone cannot collect inherited subprocess descriptors.

**Replacement text**

> Use file-descriptor capture for the in-process command runner and a separate process for pipe closure, signal and terminal tests. Close a real reader after the first line while a child is active. Assert the final process status, absence of shutdown diagnostics and termination of the child. Handle failed stream flushing through interpreter shutdown. Define whether reader closure without any subsequent write has to be detected.

### 18. Several command-level tests can pass without proving the promised behavior

**Plan lines 287–288, 312–313, 322, 339 and 364–365**

The following assertions need stronger observations.

| Test | Wrong implementation that can pass |
|---|---|
| Help completeness | A default or choice appears elsewhere in the help, under a different argument. |
| Interrupted first configure | The signal arrives before CMake starts or after the intended interruption point. |
| Refused twice, then plain CMake | The tool continues to prefer the provisional record on the next invocation, which the test never runs. |
| Cache restoration | The old cache bytes return while generated rules still describe another Qt. |
| Dry run changes nothing | Existing files are rewritten without changing their names. |
| Dry-run command equality | The comparison accepts guessed values or expects exact values that depend on an unavailable program or an installation PID. |

**Replacement text**

> Check each help action against its own description. Synchronize interruption tests with an explicit readiness event. Follow plain CMake with another invocation of the tool and verify its selected Qt. Check generated behavior as well as cache bytes. Compare file contents, relevant metadata and links before and after a dry run. Compare exact commands where all inputs are known, and check explicitly documented unknowns elsewhere.

### 19. The plan omits the combination tests and final verification steps

**Build `design.md` line 192, Plan lines 24, 185–186 and 367–373**

No task owns the PICT combinations promised by the design. The individual task check also omits the scenario comparison for both active changes, coverage and the full project check.

`openspec/README.md` lines 52–58 additionally requires mutation testing and trials using only help. These may belong to the orchestrator, but the plan gives that responsibility to nobody.

**Replacement text**

> Assign the folder, selection and configure-result combinations to Tasks 12–14. Generate them with PICT and retain the useful cases with independently written expected outcomes. After the last implementation task, the orchestrator checks scenarios for both changes, runs the full check, performs the required mutation checks and arranges the help-only trials. Keep these development steps outside the runtime dependencies.

## Checked without remarks

- All **48 CLI scenarios and 68 build scenarios** occur exactly once in their respective task lists. I compared the headings programmatically.
- The corrected separation of preset values, cached values and current `-D` arguments addresses the earlier cache-contamination problem.
- Explicit `-B` on every configure protects the chosen destination once it has been determined.
- The revised rules for nonblocking folder locks, inherited descriptors, ignored SIGHUP and exclusion of the keeper from its own termination sweep are consistent with the intended Linux implementation.
- The supplied probes support using the file API for the effective build type and using `TargetDirectories.txt` with the tested generators when installation rules are disabled.
- The distinction between patch updates and a different minor version is consistent across the requirements and plan.
- The changed project-interface wording records the run-path decision.
- Both commits have the appropriate generation and review trailers. `git diff --check` passed.

I found no reason to remove the keeper, the file API queries or the independent preset questions. The unnecessary work is mainly duplicate testing of already implemented behavior, unconditional restrictions on preset names, and exact-output assertions where the design deliberately leaves information unknown.

## Scope and limits

I read the complete plan, both designs and specifications, both task lists, the decisions, the earlier reports and verdicts, the project rules and relevant development documents. I also examined the supplied notes, probe scripts and logs, existing caches, generated Ninja rules, file API replies and relevant CMake and Qt sources.

I independently ran read-only experiments with CMake 4.4.5, Qt 6.8.3 and 6.10.1 configuration files, Ninja's inspection commands, uv 0.11.16, Python 3.12 and the POSIX shell. The Qt script experiments establish lookup behavior within the limitations described above. They do not establish complete compilation or installation behavior.

I did not run a write-producing configure, installation, build, pytest, mutation test or CI job. The proposed implementation does not yet exist. Consequently, the state transitions and integration failures identified from the design remain predictions to be verified during implementation.

Started at **20:50:49 UTC** on 26 December 2026. The final Git check at **20:57:52 UTC** showed a clean working tree at `ab331de`. No files, commits or Git state were changed.
