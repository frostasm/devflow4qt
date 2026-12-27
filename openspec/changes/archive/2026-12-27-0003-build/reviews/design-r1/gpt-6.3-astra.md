---
reviewer: codex:gpt-6.3-astra:high
date: '2026-12-26'
commits: 71120fcf3a369e7fd1111da2dd4654c43abcc98a..2fcb13883d4b66e33be8dd101d08a67bb9f1aff7
---

# Design review of `devflow4qt build`

**The design is not ready for implementation.** The main blockers are writes to a folder other than the one checked, disclosure of environment values, successful builds with an unverified Qt, and gaps in the lifetime of the keeper.

I reviewed all 48 CLI scenarios and 68 build scenarios. I assessed the build requirements themselves only where they changed since `71120fc`.

References below use **CLI design** for `openspec/changes/0001-add-cli/design.md`, **Build design** for `openspec/changes/0003-build/design.md`, and **Build spec** for `openspec/changes/0003-build/specs/build/spec.md`.

## Critical

### 1. CMake can configure outside the checked and locked folder

**Build design, §1 and §6, lines 45–50 and 107–116**

The command for an accepted preset omits `-B`, including when the preset has no `binaryDir`. On the first run the tool supplies `-B build/dev`. On the second run CMake can configure in the source directory while the tool locks and subsequently builds `build/dev`.

There is another way to reach the wrong folder. The preset question and the real configure can run with different environments.

**Tried.** With CMake 4.4.5, a preset using `${sourceDir}/build/$penv{CMAKE_GENERATOR}` answered `build` without the variable and `build/Ninja` with the proposed environment. An omitted `binaryDir` answered with the working directory. Explicit `-B` overrode both.

The claim that an omitted folder cannot be distinguished from an explicitly named source directory is also incorrect. I ran the question from another directory with `-S` naming the project. The omitted folder followed the working directory, while `${sourceDir}` still identified the project.

**Replacement text**

> Ask CMake with the source directory explicitly set and with the environment intended for configure. Use a separate working directory to distinguish an omitted `binaryDir` from the source directory. Refuse a destination containing the project. Pass the checked destination explicitly with `-B` on every configure, including every reuse of a preset. Build that same destination.

This also simplifies the command table. There is no need for separate rules about when to repeat `-B`.

### 2. The folder rules can admit unrelated files and suggest removing the wrong directory

**Build design, §2 and §9, lines 60–70 and 145–148; Build spec, lines 267–302**

A folder containing only `.cmake/` or `CMakeFiles/` is treated as interrupted without evidence that this project owns it. The special rule for `build/` accepts a child merely because it contains a cache or record, without checking which project it names.

The suggested `rm -r build/dev` also has a different frame of reference from the preserved arguments. From `src/`, or with `--project ../other`, that command can remove an unrelated `build/dev`.

**Inferred from the proposed rules.** These cases violate the first priority in `docs/goal.md` even though the tool never runs `rm` itself.

**Replacement text**

> Establish ownership with a matching cache or a valid record naming this project. Neither a directory name nor an incomplete record establishes ownership. Write the initial record before any other file in a new folder. Apply the same ownership check to every ordinary build folder counted under `build/`. Generate removal instructions using the actual resolved destination, quoted for the shell and independent of the caller’s working directory. Apply the existing restrictions on removal instructions to that destination.

### 3. The secret-handling algorithm cannot keep its promise

**CLI design, §6, lines 83–88; Build design, §1, lines 48–52; Build spec, lines 59–61**

The rule that substitutes environment values of at least eight characters leaks shorter values. Comparing expanded strings also loses their origin. Two variables with the same value can produce a printed reference to the wrong variable.

There is a second disclosure outside `Command.text()`.

**Tried.** System CMake 3.28.3 printed the preset environment, including its values, with `--preset mine -N`, also with `--log-level=NOTICE` and `--log-level=ERROR`. CMake 4.4.5 printed it at `VERBOSE`. A project may select the older CMake under adr-0006.

Even a perfect command renderer cannot prevent that disclosure by itself.

**Replacement text**

> Preserve references to caller variables when constructing printed environment assignments, without a minimum value length. Do not infer their origin by substring matching. Ensure that preset diagnostics produced by the selected CMake cannot disclose those values. When safe reproduction is impossible, omit the affected value, explain why, and do not print an unsafe command. Test short values, equal values in different variables, and a project-pinned CMake that prints its preset environment.

The last fallback needs agreement with the printed-command requirement before implementation.

### 4. The Qt check can accept a mixed Qt or a named Qt that was never loaded

**Build design, §5 and §8, lines 98–103 and 140–143; Build spec, lines 166–177 and 255–265**

The final check uses `Qt6_DIR` and `Qt6<Module>_DIR`. It omits `QT_DIR`, although the first lookup in a project supporting Qt 5 and 6 uses that entry.

**Tried.** In the supplied `work2/names/Qt6_DIR` fixture, the cache contains:

| Entry | Qt |
|---|---|
| `QT_DIR` | 6.4.2 |
| `Qt6_DIR` | 6.8.3 |
| `Qt6Core_DIR` | 6.8.3 |

Ninja’s read-only command listing contains include paths from both installations. Its dependency listing contains both `Qt6Config.cmake` files. The proposed check accepts the entries it examines.

I also ran an optional Qt lookup disabled through `CMAKE_DISABLE_FIND_PACKAGE_Qt6`, with `Qt6_DIR` supplied on the command line. `Qt6_FOUND` was empty, while the cache still named the supplied Qt. This is a new-folder counterexample to *Named Qt that is not needed*, separate from the earlier verdict about stale summaries.

**Replacement text**

> Check `QT_DIR` as well as `Qt6_DIR` and the module directories. For a named Qt, require evidence from the current configure that CMake loaded it. Request `cmakeFiles-v1` alongside the code model and examine the Qt configuration files used by this configure. A missing, mixed, different or unverifiable required selection ends with 1 before the build. Preserve the last accepted identity.

The file API approach needs a trial with both ordinary Qt lookup patterns and the supported CMake versions.

### 5. Cancellation can lose the keeper or terminate it before its children

**CLI design, §7–8, lines 98–107 and 118–120**

A Python signal handler that raises an exception can interrupt `Popen` after the child exists and before the caller has received its handle. Closing the pipe ultimately starts cleanup, but the tool may already have returned.

The instruction to signal *all processes of the session* includes its leader, the keeper. A keeper with the normal SIGTERM disposition can therefore end before escalating to SIGKILL.

**Tried.** On Python 3.12, I injected SIGTERM immediately after the child was created inside `Popen`. The caller had no process handle, and `waitpid` confirmed a live child. I also verified that a Python session leader with the default disposition terminates on SIGTERM.

Questions without a keeper have another gap. A question can start descendants, including `answer.py`. Neither the proposed cancellation protocol nor the abrupt-end guarantee covers them.

**Replacement text**

> Signal handlers record cancellation without raising through process creation or cleanup. Register the keeper and its pipe before acting on cancellation. On cancellation close the pipe and wait for the keeper before returning 1. The keeper excludes itself from every signal sweep, checks for surviving and newly created session members after escalation, and exits only after cleanup. Apply the same cancellation guarantees to questions that can start descendants.

## Important

### 6. The preset question merges three sources that must be compared separately

**Build design, §1 and §5, lines 45–52 and 94–98**

`cmake --preset NAME [-D …] -N -C ask.cmake` exposes effective values. The design needs to distinguish the preset, command-line overrides and existing cache.

**Tried.** The supplied changed-prefix fixture answered with cached `Qt6_DIR` for 6.8.3 and preset `CMAKE_PREFIX_PATH` for 6.10.1. The direct-name rule can therefore discard the changed prefix. Asking against an unused `-B` destination removed the cached 6.8.3 value. In another fixture, `-DQt6_DIR=other` hid the preset’s original `Qt6_DIR`.

This breaks *Preset with a new Qt* and prevents reliable diagnosis of conflicting names.

**Replacement text**

> Obtain the preset’s settings independently of the existing cache and user `-D` arguments, using an unused destination for that question. Read the actual cache separately under the lock. Keep the source of each explicit Qt selection. Compare the independent selections before combining them for configure.

### 7. `cmake_install.cmake` is not a reliable state marker

**Build design, §2, lines 60–70**

CMake explicitly supports `CMAKE_SKIP_INSTALL_RULES=ON`. Its documentation says that no `cmake_install.cmake` files are generated in that case. A successful build can consequently remain classified as tried forever.

Conversely, an old install script can survive a subsequent failed configure. The proposed table also leaves overlapping states for a refused configure that generated an install script, and for a moved project whose cache and record still name its old path.

**Confirmed** by the CMake 4.4.5 variable documentation. The resulting transitions are inferred.

**Replacement text**

> A valid accepted record establishes the last accepted Qt and settings independently of installation rules. Preserve it across failed and refused reconfigurations. A tried or refused record remains eligible for retry until a configure has been accepted. Define separate adoption rules for plain-CMake folders using their matching cache and generated build system. Classify moved or copied folders before reporting a conflicting source path.

Also record both the original spelling of a persistent Qt selection and its resolved identity. Otherwise *Link to another Qt* depends on whether CMake happened to retain the link spelling.

### 8. Retry can discard user settings or become impossible

**Build design, §4 and §6, lines 84–88 and 109–119, and Risks, line 163**

The design already acknowledges losing `Qt6Keychain_DIR`. That contradicts the requirement to retain user variables.

**Tried.** CMake’s view mode removed both `Qt6Keychain_DIR=/custom` and a user-defined `QT_FEATURE_myflag=ON` with the proposed wildcards. It kept an unrelated control variable.

A second problem follows from the state flow. A first configure with `--qt-path A` can fail at step 7, before step 8 records refusal. On retry with `--qt-path B`, the retained direct selection of A can conflict with B. The same problem applies to previously supplied defaults such as `-DCMAKE_BUILD_TYPE=Release` when the retry supplies Debug again.

**Replacement text**

> Before first acceptance, current explicit selections replace earlier provisional selections. Preserve user cache assignments across retries, including assignments that override built-in defaults. Clear only identified Qt-generated state belonging to the rejected attempt. Never erase an unrelated user assignment solely because its name matches a wildcard.

### 9. A failed configure bypasses the required Qt-change diagnosis

**Build design, flow, lines 31–33, and §7, lines 125–136; Build spec, lines 259–265**

Step 7 ends the command on configure failure. Step 8 performs the Qt comparison.

**Confirmed in the supplied `probe6` results.** After the project began requiring 6.9, configure exited 1 with `Qt6_DIR` at 6.10.1 while `QT_DIR` and the modules still named 6.8.3. The actual CMake diagnostic concerned partially defined targets.

The status happens to be correct, but the required explanation naming both Qts and the recovery instructions are lost.

**Replacement text**

> After every configure attempt, inspect the evidence it left, including when CMake failed. Diagnose a detected change or mixture of Qt versions before producing the final error. Never replace the last accepted record on that path. Only a successful configure with an accepted selection may proceed to build.

### 10. The lock can be released early or silently omitted

**Build design, §3, lines 72–77; Build spec, lines 304–315**

Proceeding without a lock violates the unconditional exclusion requirement. Waiting one second also allows a second invocation to succeed when the first finishes during that second, although the second invocation was required to refuse immediately.

The lock-sharing protocol needs an explicit rule about releasing the descriptor.

**Tried.** With Linux `flock`, explicitly issuing `LOCK_UN` in the parent released the lock while the keeper still held its inherited descriptor. Closing only the parent’s descriptor retained exclusion until the keeper exited.

**Replacement text**

> Acquire an exclusive nonblocking lock on the resolved directory before reading or changing its state. Refuse with 1 if it is busy or exclusion cannot be established. The parent holds the descriptor throughout the operation. Each keeper inherits it. Release it by closing descriptors, never by explicitly unlocking the shared open file description. Keep it until all relevant session members have stopped.

The filesystem fallback must fail clearly when safe exclusion is unavailable.

### 11. `CMAKE_PROGRAM_PATH` does not guarantee the selected Ninja

**Build design, §6, lines 109–118**

CMake’s `find_program` searches prefixes before `CMAKE_PROGRAM_PATH`, including within the environment search.

**Tried.** I loaded CMake 4.4.5’s own `CMakeNinjaFindMake` module with the supplied Ninja-only directory in `CMAKE_PROGRAM_PATH`. It found that Ninja normally. Adding `CMAKE_PREFIX_PATH=/usr` selected `/usr/bin/ninja`.

This violates the shared program-version rule in an ordinary environment.

**Replacement text**

> For a new Ninja build without an explicit build program, supply the selected Ninja by absolute path. Preserve an explicit preset program and the existing usable program of an adopted folder. Do not inject Ninja into a different generator. Verify the resulting generator and build program before building, and report a mismatch.

The design still needs a way to establish the generator of a new preset before applying that default. The current question returns an empty generator in that case.

### 12. The installation key can select the wrong program or publish an incomplete installation

**CLI design, §4–5, lines 53–76**

A digest of the exported requirement lines identifies the alternatives, not the alternative selected on this computer. Two Python versions sharing a data directory can select different versions from identical marker-bearing lines.

A single requirement with a false marker can also leave no executable to publish. Finally, respecting user uv settings permits `UV_LINK_MODE=symlink`.

**Confirmed by uv 0.11.16 documentation.** The help explicitly warns that clearing the cache breaks installations made with symlink mode. The marker examples are inferred.

**Replacement text**

> Resolve the applicable program version for the selected interpreter and platform before choosing its installation key. If no project requirement applies, use the tool’s version. Install with a cache-independent link mode, validate the expected executable and version, and only then publish the directory atomically. Validate an existing final directory before reusing it.

This preserves the sharing benefit of D32 without sharing incompatible selections.

### 13. Dry-run behavior is undefined when information is unavailable

**CLI design, §5 and §9, lines 73–76 and 124–125; Build design, lines 37 and 54**

Reading names from the two top-level JSON files cannot establish that a preset is absent. An included file can define the entire preset. An apparent built-in name can also be supplied by an included preset.

The single flow still expects a concrete folder for steps 4–6 and the build command. The added dry-run scenario expressly forbids inventing one.

There is also a side-effect risk with `uv export --locked`. uv supports automatic Python downloads unless disabled.

**Replacement text**

> Represent unresolved choices explicitly. Without the selected CMake, validate the JSON that is available, but leave preset availability, destination and dependent settings unresolved where includes, conditions or expansion can affect them. Skip checks requiring those values. Print the known commands and label unresolved parts of the plan. Disable Python downloads for uv questions during a dry run. Missing prerequisites remain unknown rather than becoming project errors.

### 14. The sanitizer notice checks only one part of the promised build

**Build design, §8, lines 140–141; Build spec, lines 91–110**

The proposed check looks for `-fsanitize=address`. A project retaining address instrumentation while dropping undefined-behavior instrumentation or `_GLIBCXX_ASSERTIONS` passes it.

**Tried.** GCC preprocessing with address instrumentation alone defined `__SANITIZE_ADDRESS__` without `_GLIBCXX_ASSERTIONS`. Appending `-fno-sanitize=all -U_GLIBCXX_ASSERTIONS` removed both indicators despite the earlier positive flags still appearing in the command.

**Replacement text**

> For the built-in `asan` build, check effective compile settings for each applicable language and target, including address and undefined-behavior instrumentation and the C++ library assertions. Account for later disabling options and check the necessary link settings. Report missing or unverifiable settings specifically.

### 15. A missing environment compiler does not prove why configure failed

**Build design, §7, lines 127–134**

The second compiler test requires only an unavailable `CC` or `CXX` and an absent cache entry.

**Example, inferred.** A `LANGUAGES NONE` project, or a C-only project, fails because of an unknown CMake command. The caller has an obsolete `CXX`. There is no C++ compiler cache entry because the project never requested one. The proposed test returns 3 for an unrelated failure.

**Replacement text**

> An unavailable `CC` or `CXX` establishes status 3 only when this configure attempted to enable the corresponding language and failed to locate that compiler. An absent cache entry alone is insufficient. When the cause cannot be established, return 1.

### 16. The RPATH default can override an explicit project choice

**Build design, §6, lines 109–114; `docs/project-interface.md`, lines 53–54**

The command table supplies `-DCMAKE_INSTALL_RPATH_USE_LINK_PATH=ON` before the project runs. An ordinary project cache default of `OFF` then cannot take effect.

**Tried.** With the proposed command-line assignment, CMake’s `set(CMAKE_INSTALL_RPATH_USE_LINK_PATH OFF CACHE BOOL "project setting")` retained `ON`.

**Replacement text**

> Define which project settings take precedence over the tool’s RPATH default. Test an explicit project cache default of `OFF`, a normal project variable, a preset value and a user `-D` value. Do not promise preservation of a project cache default while supplying an overriding command-line assignment.

The simpler alternative is to document the command-line default as overriding project cache defaults. That loses the current interface promise and requires approval of that change.

## Minor

### 17. The pipe commands omit the verbose exception

**Build design, §6, lines 114 and 123**

Both quiet controls are specified whenever output is a pipe. *Everything in a pipe* requires full output with `--verbose`.

**Replacement text**

> Add `--log-level=NOTICE` and the supported Ninja quiet option only when standard output is not a terminal and `--verbose` was not given.

### 18. The scenario checker silently ignores valid collected tests

**`scripts/check_scenarios.py`, lines 41–56**

The new implementation counts only synchronous, module-level `test_*` functions in `test_*.py`. Pytest also collects test methods and files named `*_test.py` under the current configuration. A scenario mark on a collected method can therefore be missed.

**Read only.** The added regression test covers an empty class and a helper, but no collected method.

**Replacement text**

> Count marks associated with collected test functions, including methods of collected test classes. Ignore marks on helpers and classes with no collected tests. Cover both default pytest filename patterns, or explicitly configure and document a narrower project convention.

## Checked without remarks

- The owner’s priority order, dependency restrictions and four exit statuses are suitable for this change.
- The project search boundary, explicit project selection, default-target build, configure-on-every-run policy, and separation of configure and build presets are consistent with the scenarios.
- The supplied probes support using the file API for the effective build type, retaining Unix Makefiles, and native Ninja progress suppression.
- The revised requirements address the earlier gaps concerning system Qt, version filtering, repeated failures, missing Qt modules, multi-configuration refusal and the built-in build names.
- The proposed keeper is justified by Ninja’s separate job groups. Removing it would lose cleanup following abrupt termination of the wrapper. The replacement needed is a more precise lifecycle protocol.
- The commit trailers for the reviewed range are consistent with the recorded reviews.

I found no reason to reopen the decisions about patch updates, supporting Qt-free builds, or showing removal instructions under D21’s restrictions.

## Checks and limits

I independently ran read-only probes using CMake 4.4.5 and 3.28.3, Ninja 1.13.0, Python 3.12 and GCC. I examined uv 0.11.16’s command documentation, the supplied probe scripts, logs, caches, generated Ninja rules and file API replies. I read both previous review rounds and their verdicts after forming my own findings.

I did not rerun configure, compilation, installation, the write-producing probe scripts, pytest or the full project check. There is no command implementation to exercise end to end. The signal experiments demonstrate the underlying Python and Linux behavior, rather than testing an implemented keeper.

`git diff --check` passed. The final working-tree check was clean at `2fcb13883d4b66e33be8dd101d08a67bb9f1aff7`. No files, commits or Git state were changed.

Started at 20:36:10 UTC on 26 December 2026. The final workspace check was at 20:41:47 UTC.
