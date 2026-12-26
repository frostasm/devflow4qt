---
reviewer: codex:gpt-6.2-sol:high
date: '2026-12-26'
commits: f2ea2f56a0989b97aff5503cf054aa39a04f4a56..6c9e30b4534fa3fc1fd2887adb48ee33fb4dd068
---

# Review of `devflow4qt build`

Started at 20:08:16 UTC on 26 December 2026. The final workspace check was at 20:14:02 UTC. The worktree and Git state were unchanged.

The commit is missing the build specification, and strict OpenSpec validation fails. I reviewed the draft in the shared folder as well. Its companion proposal and decisions match the committed copies byte for byte. References to **Draft** below refer to that shared copy.

## Critical

### 1. The commit cannot serve as the approved requirements

OpenSpec 2.4.2 reports “Change must have at least one delta.” `git ls-tree` confirms the delta is absent, and `git check-ignore` identifies the unanchored `build/` rule as applying to `openspec/changes/0003-build/specs/build/spec.md`. An implementer working from the commit would have the proposed decisions but none of the build scenarios. The project expressly requires the delta before approval and implementation. `.gitignore`, line 13 (`.gitignore:13`) · OpenSpec workflow, line 44 (`openspec/README.md:44`)

> Track the reviewed requirements in `openspec/changes/0003-build/specs/build/spec.md`. Exempt that capability directory from the ignore rule and require `openspec validate 0003-build --strict` to pass before approval.

## Important

### 2. The destination and generator must be resolved before configure

The folder refusal and concurrency promises depend on knowing where CMake will write. I ran CMake 4.4.5 against the supplied included-preset fixture and an anonymous preset file. `--list-presets=configure` returned names. `--preset NAME -N -LA` returned the same empty cache listing for two valid presets with different destinations and generator settings. A synthetic build-preset lookup aimed at a nonexistent directory exposed the expanded path in an error. That confirmed that `$penv`, `$env`, `${presetName}` and `${generator}` affected the result, but it supplies neither a general configure-preset query nor a portable interface across project-pinned CMake versions. A raw JSON lookup can miss an inherited destination in a reserved folder or an inherited multi-config generator. Reading the destination from successful configure output is already too late. Draft, lines 31, 165 and 182 (`.agents-workdir/_shared/build-questions/draft/spec.md:31`) · Project interface, line 28 (`docs/project-interface.md:28`)

> Before configuring, resolve the destination and generator under the rules of the selected CMake, including the user presets file, includes, inheritance, conditions and macros. Use `build/NAME` only when the resolved preset omits `binaryDir`. If the tool cannot establish the destination and generator for a valid preset, end with 1 before writing to the destination and show how to invoke the preset with plain CMake. In a dry run, identify any resolution that requires a real run. Test an inherited path with competing parents, a user preset, and a generator omitted from the preset.

### 3. Folder protection must cover aliases, concurrent configure and recovery

The draft forbids reserved and foreign destinations, but its concurrency scenario starts the second invocation only after the first is building. Two invocations can both see an empty directory before either configures it. A symlink such as `out/fast` pointing at `build/check` can also pass a check based on the spelling of the path. Separately, the Qt mismatch message is required to show commands that remove the entire folder. An adopted plain-CMake folder can contain files the tool never created. Knowing its source project does not establish that its contents can be discarded. These are consequences of the draft wording and do not depend on an implementation already existing. Draft, lines 139 and 165 (`.agents-workdir/_shared/build-questions/draft/spec.md:139`) · Project interface, lines 107–114 (`docs/project-interface.md:107`)

> Check reserved paths and identify the build folder using its resolved destination. Before CMake can write there, acquire exclusive use of that destination against other `devflow4qt` invocations. Hold it through configure and build. Refuse foreign or unrecognized nonempty folders with 2 and concurrent use with 1. Tell the user how to use the original Qt or configure a separate folder. Give removal instructions only for a folder whose disposable ownership is established. Test two invocations during the first configure, using different spellings of the same destination.

### 4. `Qt6_DIR` supplies a search hint, so `--qt-path` needs verification

I set `Qt6_DIR` to Qt 6.8.3, put 6.10.1 on `CMAKE_PREFIX_PATH`, and requested Qt 6.10. CMake reached the **6.10.1** config before stopping at a command unavailable in script mode. That proves the lookup escaped the specified directory. The supplied successful configure shows that the hint works for one compatible project. It does not establish that every component comes from the same installation. Qt's config can reuse an already-found component or search for it separately. The draft also leaves precedence open when `--qt-path` and `-DQt6_DIR` disagree. An implementation could build with the other Qt and print the requested path. Draft, lines 77 and 89–108 (`.agents-workdir/_shared/build-questions/draft/spec.md:77`) · Project interface, lines 46–49 (`docs/project-interface.md:46`)

> Resolve `--qt-path` from the caller's current directory. Accept an installation prefix with `lib/cmake/Qt6` or a directory containing `Qt6Config.cmake`, which also permits a distribution's multiarch layout. The explicit option wins over preset and environment hints. Reject conflicting explicit overrides with 2. Keep search paths for other packages. Before building, establish that CMake selected the requested Qt for the build. If it selected another copy or the requested selection cannot be verified, explain what CMake selected or what remains unknown and stop. Test a Qt that is too old alongside a compatible alternative.

### 5. Cached Qt, effective Qt and the last successful Qt are different facts

The draft promises to refuse a change before touching the folder when the option or cache names another Qt. That covers detectable conflicts, such as the `--fresh` example with a saved prior identity. It cannot cover every switch before configure. In a live script, the cached `Qt6_DIR` named system Qt while a normal variable redirected the lookup to 6.10.1. I also observed a successful Qt 5 lookup with a valid-looking Qt 6 cache entry. A preset edit, toolchain change or CMake code can therefore defeat a preflight based on that entry. The retry scenario has a related gap. An initial failed configure can leave files without proving any Qt was adopted, and fixing Qt alone cannot recover a run that failed because the compiler was missing. Draft, lines 135–163 (`.agents-workdir/_shared/build-questions/draft/spec.md:135`) · Project interface, lines 101–108 (`docs/project-interface.md:101`)

> Record the canonical Qt location and observed version after successful configuration and before the build starts. Compare a verifiable prior identity with the current cache and explicit options before configuring. If a change becomes apparent only during configure, stop before building and say that configure ran. Preserve the last verified identity on a failed reconfigure. Allow a retry in the same folder after a failed first configure when the tool can establish that the folder belongs to this project and the user fixes the failure. When adopting a plain-CMake folder, report an unknown prior Qt if the available evidence cannot establish it.

### 6. A `NOTFOUND` entry does not establish why configure failed

I ran `find_package(Qt6 99 QUIET CONFIG)` followed by a successful CLI-only branch and then, in a separate run, by an unrelated fatal project error. Both had `Qt6_DIR-NOTFOUND`. A separate lookup selected Qt 5 with that same Qt 6 marker. The supplied successful Qt 6.8.3 configure also contains a `NOTFOUND` entry for an optional Qt tool package. Conversely, the recorded `qt_standard_project_setup(REQUIRES 6.9)` failure leaves `Qt6_DIR` populated. Compiler failures need the same distinction. The supplied restricted-`PATH` probe shows genuine compiler discovery failure. A named compiler that runs but fails its link test does not establish that the compiler is missing. D11’s “only when” also needs to preserve the shared CLI’s status 3 for missing uv. Draft, lines 110–137 (`.agents-workdir/_shared/build-questions/draft/spec.md:110`) · D11, line 18 (`openspec/changes/0003-build/decisions.md:18`) · CLI, line 220 (`openspec/changes/0001-add-cli/specs/cli/spec.md:220`)

> Use status 3 when the current configure failed because CMake could not find a required compiler or an acceptable Qt 6, and the reason is established. Keep CMake's diagnostic and give the next step. A failed optional lookup, a cache entry on its own, or a compiler that fails its test is insufficient evidence. Use 1 for unresolved failures and preserve the shared CLI's prerequisite statuses. If the project takes a supported Qt-free branch, describe that outcome explicitly. If it selects Qt 5, stop before building and explain that this command supports Qt 6. Test the same optional lookup followed by success, an unrelated fatal error and a Qt 5 fallback.

### 7. The patch-update exception assumes Ninja will invalidate old outputs

D04 says Ninja notices changed headers in place. That depends on the inputs Ninja observes. In a read-only Ninja dry run, I used an existing executable as the output and, in turn, a header from each Qt installation as the dependency. Both headers had installation timestamps older than the output, and Ninja reported no work in both cases. This models the timestamp issue. I did not perform an in-place patch upgrade. An installer that preserves older timestamps can leave output from the previous Qt while the tool reports the version read from the current installation. D04, line 11 (`openspec/changes/0003-build/decisions.md:11`) · Draft, lines 139 and 186 (`.agents-workdir/_shared/build-questions/draft/spec.md:139`)

> When the observed Qt patch version changes at the same location, report the change. Reuse the folder only when affected outputs will be rebuilt. Otherwise end with 2 before building and show how to configure a separate folder.

### 8. Preset environment settings can disappear between configure and build

D12's decision to build the default targets leaves an environment question open. A configure preset can set `CC`, `CXX` or `PATH` for a dependency built by `ExternalProject`. CMake's preset manual documents that an independent build invocation does not inherit those configure-preset variables. The top-level project can therefore configure with the intended tools and build a dependency with different tools. Applying the configure environment does not require taking a build preset's targets or job settings. D12, line 19 (`openspec/changes/0003-build/decisions.md:19`) · Draft, lines 10 and 44 (`.agents-workdir/_shared/build-questions/draft/spec.md:10`)

> For a selected configure preset, apply its effective environment to configure and to the default build. Preserve caller variables except where the preset sets or removes them. Ignore build-preset settings. The printed commands reproduce the environment changes. Test a configure-preset variable consumed only during the build.

### 9. Generator and build-tool compatibility need an explicit policy

The project interface allows usable single-config presets, so `Unix Makefiles` is in scope as written. CMake 4.4.5 on this host defaults to it when ordinary generator discovery supplies no override. The draft's output rules and the CLI jobs scenarios speak in terms of Ninja. An implementation could pass Ninja arguments to another backend or force Ninja over an existing Makefiles cache. The shared CLI also preserves a cached Ninja as long as it exists, but leaves recovery open when it disappears. CMake documents changing an initialized `CMAKE_MAKE_PROGRAM` as undefined behavior. Draft, lines 165 and 186 (`.agents-workdir/_shared/build-questions/draft/spec.md:165`) · CLI, lines 224–250 (`openspec/changes/0001-add-cli/specs/cli/spec.md:224`)

> Preserve the existing generator and any usable native build program it already names. For a new preset build, use the preset's generator or CMake's normal selection when it omits one. Pass the jobs limit through `cmake --build`. Refuse an incompatible generator change with 2 and name a separate destination. If a required native build program is demonstrably missing, end with 3 and explain how to restore it or configure a fresh folder. Use backend-specific output controls only when the selected program supports them.

### 10. Cache preservation needs a precedence rule, including what happens when a preset entry is removed

The main requirement says existing variables are kept and changed settings count. The supplied reconfigure proves a more specific rule. `-DCMAKE_BUILD_TYPE=Release` won for one run, the next preset run put `Debug` back, and a separate `EXTRA` value persisted. If the developer then removes a preset entry, CMake can retain its old cache value. Configuring every time does not mean the cache mirrors the current preset. A plain-CMake Debug folder selected as `asan` can also succeed without sanitizers under the preservation rule. A summary that reports only `Debug` cannot tell the user whether the requested instrumentation was applied. Draft, lines 10–13 and 57–83 (`.agents-workdir/_shared/build-questions/draft/spec.md:10`) · D15, line 22 (`openspec/changes/0003-build/decisions.md:22`)

> Apply built-in defaults only to a new folder. On each configure, use the current preset and let explicit `-D` values override it, subject to the folder and Qt checks. Keep unrelated cache entries. Removing a preset entry does not clear a cached value. Report the effective build type, including when it is unset, and say when a built-in profile's defaults were skipped for an existing folder.

### 11. The installed-program scenario promises more than the RPATH default provides

CMake documents `CMAKE_INSTALL_RPATH_USE_LINK_PATH` as initializing a target property and adding link directories **outside the project**. A project that locates Qt under `vendor/qt` can say nothing about RPATH and still produce an installed executable that cannot locate that Qt. Verifying that an installed executable starts also needs an install and an execution, neither of which is part of `build`. A test that merely starts a binary on a host with another compatible Qt could pass for the wrong reason. Draft, lines 65–75 (`.agents-workdir/_shared/build-questions/draft/spec.md:65`) · Project interface, lines 53–59 (`docs/project-interface.md:53`)

> For a new build where neither the user nor the project chooses the install RPATH behavior, default `CMAKE_INSTALL_RPATH_USE_LINK_PATH` to on. Verify the setting with a fixture that links to Qt outside the source tree. Verify installed runtime behavior under `install`, including which Qt the installed executable loads.

## Minor

### 12. A disabled preset can collide with a built-in name

The draft promises `dev`, `release` and `asan` when there is no matching preset, yet its unknown-name scenario rejects a disabled or hidden name. A Linux project with a Windows-only preset named `dev` could therefore either receive the fallback or fail on a bare `build`. The interface's “names of the table below are always there” also reads as exposing the two check-only names. The proposal can state the effective rule once instead of saying “every preset.” Draft, lines 31–63 (`.agents-workdir/_shared/build-questions/draft/spec.md:31`) · Project interface, lines 28 and 38–44 (`docs/project-interface.md:28`)

> An available configure preset takes precedence over a built-in of the same name. A hidden or disabled preset does not shadow `dev`, `release` or `asan`. Other unavailable names end with 2 and list the usable choices. An invalid presets file is an error, even when a built-in would otherwise be available. Test a disabled `dev` and an explicitly requested disabled custom name.

### 13. Some scenarios can pass while the promised behavior is broken

The ASan scenario still passes if the implementation omits the leak and undefined-behavior settings and standard-library assertions. The shared CLI's “at most two jobs” scenario passes if every build is serial. The real-project scenario's `git status` check misses writes to ignored files, including files outside the intended build folder. The unconditional “nothing has changed” scenario also overpromises for a project that intentionally regenerates source on every build. Draft, lines 19, 40 and 211 (`.agents-workdir/_shared/build-questions/draft/spec.md:19`) · CLI, line 248 (`openspec/changes/0001-add-cli/specs/cli/spec.md:248`)

> Check all promised `asan` settings on the fixture's effective compile and link commands, and run its address-error case. Use independent jobs in the jobs fixture and show that the build reaches two concurrent jobs without exceeding two. For the real-project scenario, check named build artifacts and compare the source tree before and after, including ignored files. Limit the no-recompile scenario to an up-to-date fixture with no always-run source generation.

### 14. Short output can suppress progress without classifying arbitrary diagnostics

D10 says the pipe contains only commands, warnings, errors and a final line. The draft says to omit progress and keep every warning and error. A compiler launcher or custom command can emit a multiline diagnostic on stdout without a recognizable prefix. Ninja's `--quiet` suppresses its progress while leaving command output, as the supplied probe shows. A text filter that tries to enforce D10 could drop the useful part of the diagnostic. D10, line 17 (`openspec/changes/0003-build/decisions.md:17`) · Draft, lines 186–205 (`.agents-workdir/_shared/build-questions/draft/spec.md:186`)

> In a pipe, suppress progress through controls supported by the selected programs. Preserve compiler and custom-command output. Show normal progress in a terminal and with `--verbose`. Test a multiline diagnostic on stdout and a backend without the quiet control.

## Checks without remarks and limits

- The proposal's single build capability, Linux-first rollout, default-target choice, lack of a target option, and deferral of Qt installation fit the roadmap and scope. The supplied probe supports configuring on every real run for the tested project. The proposal introduces no Python runtime dependency and requires no project template.
- I read the complete committed diff, the shared draft, the CLI specification, the project interface, the goal, the OpenSpec rules, the roadmap and all owner decision records. I also read the supplied probe script, log and relevant caches. I did not rerun the supplied script because it creates and modifies its `work` tree.
- I ran strict OpenSpec validation and read-only CMake 4.4.5 and Ninja 1.13.2 probes. The preset, Qt lookup and Ninja examples above distinguish those live results from the supplied configure and build results. Conventional `CMakeUserPresets.json` discovery, installation, an in-place Qt upgrade and end-to-end `devflow4qt build` were not exercised. The proposed negative scenarios can use restricted search paths, temporary project trees, symlinks and child processes on unprivileged Linux. Testing two real Qt installations can use the supplied installations or a prepared container.
