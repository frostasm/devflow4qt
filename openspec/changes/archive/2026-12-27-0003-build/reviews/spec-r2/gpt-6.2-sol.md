---
reviewer: codex:gpt-6.2-sol:high
date: '2026-12-26'
commits: f2ea2f56a0989b97aff5503cf054aa39a04f4a56..71120fcf3a369e7fd1111da2dd4654c43abcc98a
---

# Second review of `devflow4qt build`

The requirements need revision before implementation. The highest-risk gaps are the instructions to remove build folders and the checks that would let a build succeed with the wrong Qt.

## Critical

### 1. Recovery instructions can lead users to delete source files or other builds

The folder rules allow `build/` itself as a preset destination. They also allow a directory whose CMake cache identifies the project, which can include a source directory previously configured in place. The Qt-switch and moved-project scenarios then require a command that removes the entire folder. For example, a user following that advice for a preset rooted at `build/` could lose `build/release`, installation output and files saved there by hand. The warning about lost variables understates the loss. A matching cache or ownership marker identifies a project. It gives no assurance that the whole directory is disposable. This is a gap in D20 and D21 under the goal’s first priority. [Build spec, lines 186–198 and 212–234](openspec/changes/0003-build/specs/build/spec.md#L186) · [Decisions, lines 28–29](openspec/changes/0003-build/decisions.md#L28) · [Project interface, lines 107–114](docs/project-interface.md#L107)

> Refuse a resolved build destination that is the source directory or one of its ancestors. When a build folder records a different source path or Qt, name the recorded and current values and show how to configure in a separate folder. Describe the recorded source path as such, since a copied cache can look like a moved project. Show a removal command only when the whole directory is known to be disposable. A CMake cache or project marker alone is insufficient. Test this with a preset rooted at `build/` that contains a second build and a user file.

## Important

### 2. The Qt check must establish what CMake selected in this run

I ran Ninja’s read-only command listing on the supplied preset fixture. Its cache names Qt 6.8.3 in `Qt6_DIR`, while the generated link command uses Qt Core 6.10.1 and the compile command includes paths from both. Comparing only `Qt6_DIR` would let that build pass and report 6.8.3. A cache entry can also survive when a project turns Qt off. The spec distinguishes status 2 for a conflict known before configure and status 1 for a fallback in a new directory, but leaves open what to do when a switch in an existing directory can only be seen during configure. The preset-conflict scenario also needs to say whether it is testing a new or an existing directory. [Build spec, lines 111–122, 173–198 and 252–255](openspec/changes/0003-build/specs/build/spec.md#L111)

> Reject conflicting direct Qt selections from `--qt-path`, the effective preset, or `-D` with status 2 before configure when the conflict is known then. Apply the same rule to a known conflict with the folder’s recorded Qt. Before building, verify the Qt selected by the current configure, including its selected components. If configure reveals a different or mixed Qt, or cannot verify a required selection, end with 1, say that configure ran, and leave the last accepted Qt record intact. Report “without Qt 6” only when that outcome is established. Test a stale `Qt6_DIR`, a mixed component selection, and a reconfigure whose project code switches Qt.

### 3. Retry needs a defined state before the first accepted configure

The supplied interruption probe left `CMakeFiles/` without a cache. The folder is then nonempty, but the written interface only describes an ownership record containing the project and Qt. The retry probe also shows why the recovery policy matters. Clearing only Qt directory entries leaves feature state from the earlier Qt, while CMake documents that `--fresh` removes the entire cache. A user who passed `-DKEPT=1` could lose that setting. There is a second ambiguity when CMake exits 0 with an unwanted fallback Qt. That is a successful CMake configure, but accepting it as the folder’s Qt would block the next attempt with the intended Qt. [Build spec, lines 83–89, 136–139, 177–184 and 228–230](openspec/changes/0003-build/specs/build/spec.md#L83) · [Project interface, lines 101–108](docs/project-interface.md#L101)

> A new or empty folder receives the applicable defaults. Establish ownership before CMake first writes there. Bind the Qt only after configure succeeds and its result is accepted, before starting the build. A failed, interrupted or rejected first configure leaves the folder eligible for retry. When changing Qt on retry, preserve the user’s settings and discard incomplete Qt-generated state only where ownership is established. If that cannot be done safely, end with 2 and show how to start in a separate folder. Test a retry that keeps a prior `-D` value and a retry after CMake exited 0 with the wrong Qt.

### 4. Killing the wrapper can leave the folder in use

I killed a Linux parent process with `SIGKILL` and confirmed its child was still running. The same can happen when a user kills only `devflow4qt` while CMake or Ninja is active. A lock that ends with the wrapper would let the retry write into the live build. Holding the lock correctly means an immediate retry can still have to return 1, contrary to the unconditional success in “After an abrupt end.” The current concurrency scenario also allows a lock keyed by preset name to pass. [Build spec, lines 240–250](openspec/changes/0003-build/specs/build/spec.md#L240)

> Keep exclusive use of the resolved build folder from before the first write until its configure or build processes have stopped. If a retry finds the folder still in use after the wrapper was killed, end with 1 and tell the user to try again after the remaining processes exit. Test by holding a configure child at a known point, killing only the wrapper, and retrying through a second preset or symlink to the same folder. Verify that the retry is refused while the child is active and succeeds after it exits.

### 5. Dry-run output needs a rule for unresolved presets

The shared CLI requires lines for a real run even when CMake is unavailable. A preset can inherit a destination through an included file and expand the caller’s environment. In the live CMake 4.4.5 probe, an omitted `binaryDir` followed the query’s working directory, while the inherited `mine` destination stayed fixed. A dry run without CMake that prints a concrete `build/NAME` could therefore direct the user to the wrong folder. The same problem applies when CMake is needed to determine whether a preset is usable. [Build spec, lines 36–39 and 50–53](openspec/changes/0003-build/specs/build/spec.md#L36) · [CLI spec, lines 129–143](openspec/changes/0001-add-cli/specs/cli/spec.md#L129)

> In a build dry run, print the known commands and settings. When the selected CMake is unavailable and a preset’s availability, environment or destination depends on it, identify the unresolved values and label dependent lines as a plan. A settings error that can already be established still ends with 2. Test a valid inherited destination and invalid preset JSON with CMake absent.

### 6. Missing-prerequisite diagnosis needs evidence from the failing configure

The supplied logs distinguish a required Qt search from an optional Qt search followed by a different failure. CMake’s manual also says that configure events are appended and that `find_package` events were added in 4.1. A project may pin an older CMake under adr-0006. An earlier required Qt failure can remain in the log after the current run fails earlier for another reason. Reading the last recorded Qt search or a stale `NOTFOUND` entry can therefore return 3 for the wrong failure. “Every other failure” also needs to be scoped to configure diagnosis so the separate status 2 and missing-uv rules still apply. [Build spec, lines 144–171](openspec/changes/0003-build/specs/build/spec.md#L144) · [CLI spec, lines 216–222](openspec/changes/0001-add-cli/specs/cli/spec.md#L216) · [adr-0006](docs/decisions/0006-the-tool-names-the-versions-of-its-programs.md)

> For a failed configure, return 3 only when evidence from that invocation establishes that a missing required compiler or acceptable Qt 6 caused the failure. Use 1 for an uncertain cause or a missing Qt module. Keep the status rules for arguments, presets and tool prerequisites. Present the discovered Qt kits as candidates to try and preserve the other arguments in each suggested command. Test an unrelated failure after a prior required Qt failure in the same folder.

### 7. The scenario checker can count a helper as a test

I passed the checker an in-memory `tests/helpers.py` containing a function that returns `pytest.mark.scenario("build", "First build")`. `find_marks` counted it as a matching test mark even though pytest would collect no test from it. The full check can therefore accept an uncovered scenario when implementation begins. [Scenario checker, lines 41–79](scripts/check_scenarios.py#L41) · [Development guide, lines 253–260](DEVELOPMENT.md#L253)

> Count a scenario only when its mark is attached to a test collected by pytest, including marks inherited by collected tests. Add a regression case where a helper contains a matching mark and the scenario is still reported as missing.

## Minor

### 8. Pipe output promises both brevity and preservation of project messages

I ran CMake 4.4.5 with `--log-level=NOTICE`. It kept a warning and suppressed a project-authored `message(STATUS ...)`. A project can use that same level to tell the user that a feature or dependency was disabled. The current requirement says to keep everything except progress, while the scenario expects at most a few CMake lines. Classifying arbitrary CMake text to meet both promises would add maintenance for little gain. [Build spec, lines 252–267](openspec/changes/0003-build/specs/build/spec.md#L252)

> In a non-verbose pipe, use native progress controls when the selected build program supports them. Pass through CMake diagnostics and project messages, and preserve compiler and build-step output. The quiet fixture SHALL show the full warning and omit Ninja’s per-file progress. Include a project-authored CMake status message in the fixture.

### 9. The project interface overstates the built-in choices and the RPATH default

The preset table says all names in the builds table are always available, which implies that `build --preset coverage` works without a project preset. The build spec allows only `dev`, `release` and `asan` as fallbacks. The RPATH paragraph also directs the tool to switch the setting on in any folder where it is unset, while the build spec preserves the settings of an existing plain-CMake folder. [Project interface, lines 28 and 38–54](docs/project-interface.md#L28) · [Build spec, lines 36–39 and 83–93](openspec/changes/0003-build/specs/build/spec.md#L83)

> The fallback names for `build` are `dev`, `release` and `asan`. `strict-gcc` and `coverage` are defaults for `check`. For a new build folder, default `CMAKE_INSTALL_RPATH_USE_LINK_PATH` to on when the user and project leave the choice open. Test an installed executable that actually links to Qt outside the source tree and test preservation of an explicit RPATH choice.

### 10. Two scenarios leave promised behavior untested

The no-change scenario passes if the wrapper skips configure on an up-to-date build. The sanitizer scenario can pass with leak detection omitted, and it only asks for an error from the vector test, so another sanitizer can mask missing standard-library assertions. Both are observable without administrator rights. [Build spec, lines 10–26 and 45–48](openspec/changes/0003-build/specs/build/spec.md#L10) · [Project interface, line 42](docs/project-interface.md#L42)

> In the no-change fixture, record each configure in the build directory and verify that the second run configures without recompiling. In the `asan` fixture, verify distinct diagnostics for an address error, a leak, signed overflow and a standard-library bounds assertion.

## Checked without remarks

The build delta is tracked, and strict OpenSpec validation passed for both changes. The default-target scope, the decision to ignore build presets, and the refusal of multi-config builds fit the goal. The tested CMake preset query resolved the inherited destination and environment without creating paths. The supplied file API replies support the effective build-type scenarios. I found no build scenario that inherently requires administrator rights. The system-Qt cases can run in a prepared container.

## Limits of the check

I started at **20:19:12 UTC on 26 December 2026**. The final workspace check was at **20:24:42 UTC** and showed a clean worktree at the requested commit. I ran OpenSpec validation, `git diff --check`, the scenario checker and its in-memory counterexample, the CMake queries, Ninja’s command listing, and the Linux parent-child signal check. I read the supplied configure and build logs, the relevant CMake manuals, the owner’s decisions and, after forming my findings, both first-round reports. The sandbox rejected creation of a temporary directory, so I did not rerun the configure, build or install fixtures or run the full pytest suite. No repository files or Git state were changed.
