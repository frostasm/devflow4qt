---
reviewer: codex:gpt-6.3-astra:high
date: '2026-12-26'
commits: 6d9091023e26266083d5fe00efb8cbde3837190c..d6a57dd41ec40931e78f3f5a8a4f12e088e3a51b
---

# Second review of `add-cli`

**Recommendation: correct the requirements before approval.** I found 8 Important and 6 Minor issues. No Critical findings.

The revision resolves several problems from the first review. The remaining issues concern principally the boundaries of the guarantees that every command inherits.

`spec.md` below means `openspec/changes/add-cli/specs/cli/spec.md`. Line numbers refer to `d6a57dd`.

## Important

### 1. The environment requirement conflicts with project settings

**Where:** `spec.md:176–184`, `docs/project-interface.md:25`

> Compilers, generators and tests of the project SHALL still get these variables as the user has set them.

The interface promises to use the settings of a configure preset. [CMake's preset documentation](https://cmake.org/cmake/help/v3.28/manual/cmake-presets.7.html#configure-preset) explicitly allows a preset to replace variables in the parent environment. [CTest's `ENVIRONMENT` property](https://cmake.org/cmake/help/v3.28/prop_test/ENVIRONMENT.html) likewise allows a project to change variables for an individual test.

For example, a project's test can set `PYTHONPATH` to its own generated Python modules. One implementer follows CTest and preserves the project's setting. Another enforces the quoted requirement and restores the caller's value. The second can break a test that passes with plain CTest.

The new scenario exercises only a project without such settings.

**Correction:** Require the tool to preserve the environment it received for project processes, subject to changes made by the project, its presets and its build and test programs. Limit the guarantee about selecting executables to the programs managed by devflow4qt. Add a scenario with a project-defined `PYTHONPATH` that differs from the caller's.

### 2. The precedence of a recorded Ninja path and a new version is unresolved

**Where:** `spec.md:131–132, 178–188`, `docs/project-interface.md:47`

> The tool SHALL start CMake, Ninja, the formatters and the analyzers in the versions that adr-0006 (`docs/decisions/`) names.

> A preset or a build folder that already names the path of another Ninja SHALL keep it.

The second sentence resolves the case of a build folder configured with plain CMake. It leaves another common case open.

A developer builds with the Ninja supplied by devflow4qt, then changes the locked Ninja version or upgrades devflow4qt to a release with another version. The existing folder still names the old executable.

[CMake documents](https://cmake.org/cmake/help/v3.28/variable/CMAKE_MAKE_PROGRAM.html) that the Ninja generator stores `CMAKE_MAKE_PROGRAM` in the cache and that `cmake --build` uses it.

One implementation keeps the old executable indefinitely. Another switches to the newly selected version. Both have a SHALL to justify their choice. Two developers on the same revision can consequently use different versions depending on whether their build folders already existed.

**Correction:** Explicitly give the existing-path rule precedence and say whether it includes paths previously supplied by devflow4qt. Consistent with the present project interface, I would preserve an existing path, use the newly selected version for a fresh folder, and tell the user when these differ. Add a scenario that changes the managed version between two invocations.

### 3. The new lock-file scenarios omit a mixed case

**Where:** `spec.md:152–166`

> the group `dev` names `cmake==4.4.4`, `uv.lock` still fixes 4.4.3

> the group `dev` names none of the programs, `uv.lock` does not fit `pyproject.toml`

There is a third case. The group names CMake, its locked version is still correct, and an unrelated Python dependency has changed without updating the lock file.

`uv help export` in uv 0.11.16 confirms that `--locked` requires an up-to-date lock file, whereas `--frozen` exports without checking whether it needs updating. The supplied `dev-group-programs` probe uses `--locked`.

An implementer using whole-project lock validation returns 2. An implementer checking the applicable program entries builds the project. The present scenarios permit both.

**Correction:** State which changes invalidate a managed-program override. I recommend rejecting an inconsistent applicable override with 2 and `uv lock`, while disregarding unrelated changes. Add a scenario with a correctly locked CMake and an unrelated stale dependency.

### 4. A locked version still does not uniquely identify the program to install

**Where:** `docs/project-interface.md:26`, `spec.md:152–154`

> versions in the group `dev` of the `pyproject.toml` in the folder of the project, not of one above it, fixed by `uv.lock`

The revision correctly limits where the declaration comes from, and the new unrelated-package scenario improves installation isolation. Three selection questions remain.

- A uv workspace member can have its own `pyproject.toml` and share the workspace's lock file. Does that lock count?
- A lock can contain different versions of one package for different Python versions or platforms. Which entry counts?
- A project can select a particular package source. Does the tool install that artifact or obtain the corresponding version from its normal source?

The [uv workspace documentation](https://docs.astral.sh/uv/concepts/projects/workspaces/) describes the shared lock. The installed `uv help export` confirms that a workspace export selects the root by default. `uv help tree --universal` explicitly describes multiple versions of a package in one resolution. The supplied probe says that local dependencies and private indexes were not tried.

These choices affect which executable runs and whether reuse of an already installed environment is correct.

**Correction:** Define an applicable override in the project interface. Specify the treatment of workspace locks, included groups and environment markers, and whether the override selects a version alone or also its locked source. Add a scenario with two locked CMake versions under mutually exclusive markers, choosing a version distinct from the tool's default.

### 5. The `nohup` scenario promises something the tool cannot guarantee

**Where:** `spec.md:204–207, 217–223`

> closing the terminal sends SIGHUP to every process of this job
> the build goes on to its end

`nohup` starts the command with SIGHUP ignored. A descendant can replace that disposition. This matters for an ordinary Ninja build.

I checked the installed Ninja 1.11.1 and the cached Ninja 1.13.2 executable. Both install a handler for SIGHUP using the same handler as SIGINT and SIGTERM. See also Ninja's [POSIX subprocess implementation](https://github.com/ninja-build/ninja/blob/v1.11.1/src/subprocess-posix.cc).

I additionally ran a file-free experiment under `nohup` in `/tmp`. The parent inherited an ignored SIGHUP. A child restored the default disposition and terminated with SIGHUP, producing return code `-1` in Python.

The [Linux signal documentation](https://man7.org/linux/man-pages/man7/signal.7.html) explains why this is possible. The [session documentation](https://man7.org/linux/man-pages/man2/setsid.2.html) also distinguishes terminal hangup from delivery to every descendant.

A tool can protect its children from an ordinary terminal hangup by controlling how it launches them. It cannot guarantee their survival when the scenario expressly delivers the signal to every one of them.

**Correction:** Require preserving an inherited ignored SIGHUP and protecting the build from the ordinary hangup of the launching terminal. Test this by closing a controlling terminal after starting the command through an interactive shell with `nohup`. Remove the condition that every descendant receives SIGHUP. For normal cancellation, specify the received signals and observable cleanup deadline.

### 6. Project discovery does not define what counts as a call

**Where:** `docs/project-interface.md:16`, `spec.md:11–14, 37–46`

> whose `CMakeLists.txt` calls `project()` itself

This can mean a literal command invocation in the file or an invocation that executes under the current configuration. They differ, for example, inside `if(FALSE)`.

There is also a concrete problem with the supplied probe. I tested its regular expression in memory. It recognized both of these as projects:

```cmake
#[[
project(dummy)
]]
```

```cmake
message([=[
project(dummy)
]=])
```

Neither contains a `project()` command invocation under the [CMake language grammar](https://cmake.org/cmake/help/v3.28/manual/cmake-language.7.html). A false positive now has a significant consequence because discovering a second candidate forces refusal.

Executing CMake to settle the question would introduce another problem. CMake files can execute programs during configuration, as documented by [`execute_process`](https://cmake.org/cmake/help/v3.28/command/execute_process.html).

The correction allowing an explicit folder without a direct `project()` call is sound. [CMake itself supplies an implicit project](https://cmake.org/cmake/help/v3.28/command/project.html#usage) in that case. However, no scenario requires that newly allowed case to succeed.

**Correction:** Define automatic discovery in the project interface using a literal, case-insensitive command invocation in the file, excluding comments and argument content, without evaluating CMake code. State whether conditional invocations count. Add negative scenarios for the two examples above and a positive `--project` scenario with no direct call.

### 7. The exceptions for `hook` disagree with the common-command decision

**Where:** `openspec/changes/add-cli/proposal.md:11–13`, `spec.md:94, 191–193`

> the same help, printed commands, dry run, exit statuses, errors, number of jobs and way to stop in every command

> Every command that changes a file, except `hook`

> Every command that builds or tests, except `hook`

The owner's stated common-command decision does not make these exceptions. They matter in practice. `docs/project-interface.md:59–60, 96` describes hooks that format files and a hook with its own build folder.

An implementation following the two exceptions can reject a dry run of an operation that changes files and reject a job limit for an operation that builds. That breaks the uniform interface on which an agent or wrapper can rely.

**Correction:** Remove both occurrences of “except `hook`”. Retain the existing applicability conditions concerning file changes, builds and tests. The requirements of `check` can describe how its hooks are invoked.

### 8. The dry-run scenario does not test two important guarantees

**Where:** `spec.md:93–102`

> change neither the project nor the folder of data of the tool nor the system

> no file in the project was created or changed, not even one that git ignores

An implementation can install the managed tools into their permanent data folder, configure a temporary build, print the required lines and pass the scenario. Installation into that data folder would violate the requirement.

The scenario also has no deliberately invalid setting or unavailable fact. An implementation that always returns 0 after parsing arguments can pass it.

The difference is material because a dry run is supposed to be usable before preparing the computer. Configuring even in a temporary directory is insufficient protection against project code that uses [`file(WRITE)`](https://cmake.org/cmake/help/v3.28/command/file.html#writing) to change a source file.

**Correction:** Extend the cold-run scenario to check the tool's data folder and any named external output folders. Include a fixture whose configuration would write a source-tree marker. Add separate scenarios for a detectable error returning 2 and an unavailable fact explicitly reported as unverified with status 0. Include a direct invocation without uv.

## Minor

### 9. The jobs requirement describes actual concurrency instead of a scheduling limit

**Where:** `spec.md:191–197`

> how many jobs Ninja and CTest start at the same time

> Ninja builds with two jobs, and without `-j 2` with eight

[CMake documents `--parallel`](https://cmake.org/cmake/help/v3.28/manual/cmake.1.html#build-a-project) as a maximum. [Ninja pools](https://ninja-build.org/manual.html#ref_pool) can impose a smaller limit. CTest's [`RUN_SERIAL`](https://cmake.org/cmake/help/v3.28/prop_test/RUN_SERIAL.html) and [`PROCESSORS`](https://cmake.org/cmake/help/v3.28/prop_test/PROCESSORS.html) also restrict scheduling.

A correct implementation need never have eight jobs running. Conversely, a test that merely counts running jobs may miss an incorrect limit. There is no scenario for CTest's environment variable.

**Correction:** Specify the parallel job limit requested from each scheduler. Check effective limits of 2 and 8 with controlled independent work, and add the corresponding `CTEST_PARALLEL_LEVEL` case. State that omitting the option preserves native scheduling defaults.

### 10. A failed program can pass its scenario without giving a next step

**Where:** `spec.md:120–128`, `openspec/config.yaml:33`

> say what is wrong, and name the command or the change that helps

> the last line begins with `devflow4qt:` and says that the build with CMake failed

The line `devflow4qt: the build with CMake failed` passes every assertion in the revised scenario. It contains no next step. A failing child can also produce no message, contrary to the assumption that its message always stands above.

**Correction:** Require the final line in the scenario to give an actionable next step as well as the failed program and operation. Change “whose own message stands above” to “whose diagnostic, if any, is preserved”. Add a silent failure of a managed program.

### 11. The replay scenario can pass without a replayable installation command

**Where:** `spec.md:72–79`

> it needs no file that the tool has removed

The revision addresses deleted temporary files. It still allows a weak test using a previously installed toolset and a configured build folder.

For example, `uv help pip install` confirms that `-r -` consumes requirements from standard input. An installer can receive those requirements from devflow4qt while printing only the `uv pip install` command. Pasting that line will not reproduce the installation, although it names no deleted file.

**Correction:** Require printed commands to include any input supplied by the tool that affects their result. Test replay from an equivalent fresh state, including installation, a quoted path, a changed working directory and an environment change. Distinguish executable lines from notices in that test.

### 12. Help examples are checked only for acceptance

**Where:** `spec.md:63–65, 94–97`

> the tool accepts it, and the exit status is 0 in a project that has the files and programs that the example names

The scenario is still called “Examples are true”. A dry run expressly permits success when facts are unavailable. An example naming a nonexistent target or test can therefore pass.

The `ask-targets` probe confirms that some test commands become available only after building.

**Correction:** Keep the dry-run check for argument acceptance. Require each command's examples to be exercised against suitable disposable fixtures and verify the result that the example claims. An example of dry run itself should verify the plan and its stated uncertainties.

### 13. The exception for Python caches is inconsistent

**Where:** `spec.md:49–51, 95–102`

> All of them SHALL work outside of a project and without uv, and SHALL change no file.

> Caches of uv and Python and temporary folders do not count.

The revision adds an exception to dry run but leaves the help guarantee absolute and the cold-run scenario excluding all new project files.

`uv help pip install --compile-bytecode` documents lazy compilation upon first import by default. Python's [`-B` documentation](https://docs.python.org/3.12/using/cmdline.html#cmdoption-B) confirms that normal imports can write `.pyc` files. This can happen in a writable project `.venv/` while importing the CLI.

**Correction:** Define the interpreter-cache exception once for all non-mutating invocations. Apply it consistently to help, version and dry-run scenarios. Run filesystem assertions with bytecode writing disabled so that avoidable command writes still fail the tests.

### 14. The new data-folder location can fall inside the project

**Where:** `docs/project-interface.md:112`

> Outside of the project the tool writes into its folder of data, which is `devflow4qt/` in `XDG_DATA_HOME` or else in `~/.local/share`

The [XDG Base Directory Specification](https://specifications.freedesktop.org/basedir/latest/) requires absolute paths and directs applications to ignore relative values.

With `XDG_DATA_HOME=.` one implementation can create `./devflow4qt/` in the checkout. Another uses the default location. Even a valid absolute path can point into the project. The latter case conflicts with the owner's decision about keeping the programs outside the project.

**Correction:** Use an absolute, nonempty `XDG_DATA_HOME`, otherwise the standard fallback. Define what happens when the resulting data directory lies inside the selected project. I recommend refusing before installation, naming the conflicting directory and explaining how to choose an external one.

## Checked without further remarks

- The single `cli` capability and the revised division of subsequent changes agree with the OpenSpec rules.
- The nearest-first refusal for multiple project roots agrees with the owner's decision. The supplied measurements support the relevance of this case.
- The inclusive Git boundary, linked-worktree case and search without `.git` are consistent.
- The new rule selecting the project's own `pyproject.toml` resolves the earlier ambiguity about an enclosing project's declarations.
- The distinctions between missing uv, failed downloads and ordinary build failures agree with ADR-0002.
- The offline scenario now removes uv's cache, an important improvement over the previous version.
- The separation of notices from standard output and the exception for a forwarded application status are consistent with the stated interface.
- The unsupported-platform scenario now requires continuation without promising a successful build.
- The deferred version warning in `docs/todo.md` is consistent with the owner's decision.
- The three commits have the applicable AI trailers.
- OpenSpec 2.4.2 passed `validate --all --strict`. `git diff --check` passed.

## Scope and limits

**Read completely:** all five changed files, `AGENTS.md`, `DEVELOPMENT.md`, `README.md`, `openspec/README.md`, `openspec/config.yaml`, `docs/roadmap.md`, `docs/todo.md`, `docs/project-interface.md`, every file in `docs/decisions/`, `src/devflow4qt/cli.py`, `tests/test_cli.py`, the project-root probe and its script, and the four requested foundation probe notes.

I examined both the complete requested diff and the corrections from `fa2d21f` to `80d7b83`. I consulted the first review reports only after preparing my independent list.

**Limits:** I used installed documentation, executable inspection and file-free experiments. I did not create temporary projects, install packages, run a Qt build, reproduce concurrent installations, or perform a complete terminal-hangup experiment with Ninja. The proposed commands have no implementation to exercise yet.

The review started at **18:42:53 UTC** on 26 December 2026. The final read-only Git check at **18:46:53 UTC** confirmed the requested branch tips and unchanged reviewed files. No files, commits or Git state were changed.
