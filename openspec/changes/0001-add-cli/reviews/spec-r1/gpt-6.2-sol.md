---
reviewer: codex:gpt-6.2-sol:high
date: '2026-12-26'
commits: 374ff0d72ef694be1e2722ed76dd9e549594d162..e527d42ee6e914026620a4fa85e4cfcf3b1d11e0
---

I would return `add-cli` for correction before approval. The project rule excludes some CMake projects covered by the public interface, and the program-selection rules give conflicting instructions for a build that already names its Ninja.

## Critical

### 1. The discovery marker becomes an extra condition for project support

> “A project is a folder whose `CMakeLists.txt` calls `project()` itself.”

The explicit `--project` scenario also rejects a folder without that call. The project interface and OpenSpec configuration promise support for projects whose `CMakeLists.txt` asks for Qt 6. CMake documents that it warns and supplies an implicit `project(Project)` when the direct call is absent. A project CMake can configure can therefore be refused even when the user names its root. CLI spec, lines 11 and 45 (`openspec/changes/add-cli/specs/cli/spec.md:11`) · Project interface, line 3 (`docs/project-interface.md:3`) · OpenSpec config, line 17 (`openspec/config.yaml:17`) · [CMake `project()` usage](https://cmake.org/cmake/help/v3.28/command/project.html#usage)

**Correction.** Define a literal `project(...)` invocation as an automatic discovery marker in `docs/project-interface.md` and refer to it from the spec. Let `--project` select a folder with a readable `CMakeLists.txt` and leave project validation to the command. Specify that discovery inspects CMake syntax without executing it. The supplied probe regex matched `project(...)` inside both a bracket comment and a bracket argument in an in-memory check. Add those negative cases and an explicit-selection case with an implicit CMake project. Discovery probe, line 12 (`.agents-workdir/feat--add-cli/probes/project-root/roots.py:12`) · [CMake language grammar](https://cmake.org/cmake/help/v3.28/manual/cmake-language.7.html#command-invocations)

### 2. The managed Ninja requirement conflicts with an explicit Ninja path

> “The tool SHALL start CMake, Ninja, the formatters and the analyzers in the versions that adr-0006 … names.”

The project interface says a preset or existing build folder that names another Ninja keeps it. CMake uses the cached `CMAKE_MAKE_PROGRAM` to launch Ninja and documents undefined behavior if that value is changed after the generator initializes it. An implementer could force the managed Ninja or preserve the project’s chosen Ninja. Those choices produce different builds and can invalidate an existing configuration. CLI spec, line 123 (`openspec/changes/add-cli/specs/cli/spec.md:123`) · Project interface, line 47 (`docs/project-interface.md:47`) · [CMake `CMAKE_MAKE_PROGRAM`](https://cmake.org/cmake/help/v3.28/variable/CMAKE_MAKE_PROGRAM.html)

**Correction.** State that ADR-0006 governs managed tools, with the explicit Ninja path exception defined in the project interface. Verify both cases with distinguishable executables. A configured Ninja path is preserved, and an ambient `PATH` entry cannot replace the managed Ninja selected for a fresh build.

## Important

### 3. Dry-run validation can require the execution that dry run must avoid

> “It SHALL … end … with 2 when the arguments or the settings of the project are wrong.”

The next sentence allows deferring validation of an *argument*, while project settings can also require executing CMake to evaluate. An implementation that configures in a temporary build directory can still write to the source tree because CMake code can call `file(WRITE)` on an explicit source path. An implementation that skips configuration preserves the tree but can miss a setting the text requires it to reject. The cold-run scenario checks only the project tree and does not catch bootstrap writes into the tool’s data directory. CLI spec, lines 85–94 (`openspec/changes/add-cli/specs/cli/spec.md:85`) · ADR-0005, line 58 (`docs/decisions/0005-cmake-tells-which-qt-a-project-needs.md:58`) · [CMake `file(WRITE)`](https://cmake.org/cmake/help/v3.28/command/file.html#writing)

**Correction.** Require status 2 for errors detectable without running a mutating step. Require the plan to state which arguments **or settings** remain unverified. Test a cold run with uv absent, a statically detectable error, and a project whose configure script would write to the source tree. Check the tool data and configured output directories as well as the source tree.

### 4. The cancellation guarantee extends beyond the processes the tool can control

> “SHALL stop the program that it has started together with all that were started by this one.”

A child can call `setsid()` and leave the process group that receives a group kill. Terminal hangup also does not deliver `SIGHUP` to every process, and `nohup` deliberately starts its command with that signal ignored. The current scenarios can pass with process-group cleanup while the literal requirement still promises cleanup of detached descendants. The half-minute deadline appears only in one scenario. CLI spec, lines 173–189 (`openspec/changes/add-cli/specs/cli/spec.md:173`) · [Linux `setsid(2)`](https://man7.org/linux/man-pages/man2/setsid.2.html) · [Linux `kill(2)`](https://man7.org/linux/man-pages/man2/kill.2.html) · [GNU `nohup`](https://www.gnu.org/software/coreutils/manual/html_node/nohup-invocation.html)

**Correction.** Define cancellation on receipt of `SIGINT`, `SIGTERM`, or `SIGHUP`, preserving an inherited ignored `SIGHUP`. Require the tool to stop children and descendants in the process groups it manages before exiting with 1, with a stated grace period before escalation. Limit the first-release guarantee to those groups. Test delivered `SIGHUP` both normally and under `nohup`, plus a grandchild that ignores the initial stop signal.

### 5. The stale-lock scenario uses the order of edits as its trigger

> “`pyproject.toml` was changed after `uv.lock` was made.”

uv checks whether the lock would change after resolution. Appending a TOML comment changes the file after the lock was made and leaves its dependency inputs intact. A timestamp-based implementation could pass the scenario and reject valid clones. The text also leaves open whether an unrelated Python lock mismatch should prevent a CMake command that uses no tool overrides. CLI spec, lines 140–146 (`openspec/changes/add-cli/specs/cli/spec.md:140`) · [uv `lock --check`](https://docs.astral.sh/uv/reference/cli/#uv-lock)

**Correction.** Define staleness by uv’s lock validation. Test an incompatible change to a managed tool dependency and a comment-only edit. State when the command consults the lock. I would consult it when applicable `dev` entries supply managed-tool overrides, return 2 with `uv lock` for a confirmed stale lock, and apply the ordinary failure rules when validation itself cannot complete.

### 6. A locked tool version leaves its package source and install scope unsettled

> “The group `dev` names `cmake==4.4.4`, `uv.lock` fixes it.”

One implementer can extract the version and install it from the tool’s normal source. Another can install the exact artifact selected by the project lock, potentially a different wheel with the same version. Both pass the scenario. Exporting and installing the entire `dev` group can also make CMake depend on unrelated Python packages. The supplied probe covers two ordinary index packages. uv documents that its hash-required install mode rejects Git and editable dependencies, among others. The probe therefore does not establish that its export-and-install approach works for an arbitrary `dev` group. CLI spec, line 136 (`openspec/changes/add-cli/specs/cli/spec.md:136`) · ADR-0006, line 33 (`docs/decisions/0006-the-tool-names-the-versions-of-its-programs.md:33`) · Dependency-group probe, lines 4–10 (`.agents-workdir/docs--foundations/probes/dev-group-programs/notes.md:4`) · [uv hash-required installs](https://docs.astral.sh/uv/reference/cli/#uv-pip-install--require-hashes)

**Correction.** State whether an override selects a version from the managed source or the project’s locked artifact and source. Require installation of the selected tool and its required dependencies. Specify how included groups and environment markers affect selection. Use an override distinct from the default and put an unrelated local dependency in the test group.

### 7. The offline scenario can pass with tools installed only in uv’s cache

> “A project was built, the network is not reachable any more … the other project is built with the same programs.”

The first project can have an override that the second project cannot use. Even with identical versions, a test that leaves uv’s cache populated can pass when the implementation relies on that cache for executable paths. ADR-0006 requires a persistent environment because CMake and Ninja paths are recorded in build folders and the uv cache can be emptied. CLI spec, lines 129–134 (`openspec/changes/add-cli/specs/cli/spec.md:129`) · ADR-0006, lines 29–36 (`docs/decisions/0006-the-tool-names-the-versions-of-its-programs.md:29`)

**Correction.** Build the first fixture with default pins, give the second fixture the same effective pins, and run with an empty test cache and no network. Verify that both use the same executables under the tool’s data directory. Add a distinct-pins case to catch accidental reuse of the last project’s installation.

### 8. Project search lacks a stopping rule for source trees without `.git`

> “Up to and including the first one that holds `.git`.”

A source archive can have no `.git` anywhere above it. One implementer could search to the filesystem root. Another could require `--project` when Git discovery fails. A separate inconsistency arises for commands exempt from `--project`: the shared ambiguity rule still directs their users to that option. CLI spec, lines 11–14 and 36–38 (`openspec/changes/add-cli/specs/cli/spec.md:11`) · Project interface, line 16 (`docs/project-interface.md:16`) · [Git worktree details](https://git-scm.com/docs/git-worktree#_details)

**Correction.** Specify a walk to the filesystem root when there is no Git marker, with a `.git` directory or worktree/submodule gitfile serving as an inclusive boundary. Add a source-archive fixture invoked from a child directory. Limit `--project` recovery advice to commands that accept it and require commands with a separate project-selection rule to document their applicable recovery.

### 9. The copy-and-paste promise leaves temporary inputs and log routing unspecified

> “Pasted into a POSIX shell in the folder of the project, the line SHALL do the same.”

A printed installer command that reads a temporary requirements file works during the invocation and fails after cleanup. The supplied uv probe uses an exported requirements file. The log exception also permits two readings for a command that both logs and displays child output. It can print the command to stderr or leave the reader with unexplained child output. The replay scenario can pass using an already configured build and simple arguments. CLI spec, lines 71–83 (`openspec/changes/add-cli/specs/cli/spec.md:71`) · Dependency-group probe, lines 6–7 (`.agents-workdir/docs--foundations/probes/dev-group-programs/notes.md:6`)

**Correction.** Apply replayability to commands with durable or recreated inputs. Label invocations that depend on discarded temporary state and state what is needed to repeat them. Put the command in the log when that child’s output goes exclusively there. Keep the stderr command line when output is live. Test replay from equivalent clean state with a different working directory, a quoted argument, and an environment variable the command removes.

### 10. `--jobs` controls work scheduled by a tool, while the scenario measures compiler processes

> “How many compilers, tests and analyses run at the same time.”

CMake passes a job limit to the native build tool. A single CMake custom build command can run a script that launches several compilers. The native scheduler counts that invocation as one job. Conversely, the scenario’s “no more than two” would pass if the implementation ignored `-j 2` and always ran one job. CLI spec, lines 160–167 (`openspec/changes/add-cli/specs/cli/spec.md:160`) · [CMake build options](https://cmake.org/cmake/help/v3.28/manual/cmake.1.html#build-a-project) · [CTest options](https://cmake.org/cmake/help/v3.28/manual/ctest.1.html#options) · [CMake custom commands](https://cmake.org/cmake/help/v3.28/command/add_custom_command.html)

**Correction.** Describe `N` as the requested parallel job limit for the scheduler of each applicable step. Test the effective value of 2 with the environment set to 8, and test that omitting the option preserves the environment and native defaults.

### 11. The failure footer is ambiguous for a forwarded application status

> “When the tool ends with a status other than 0 for a reason that it knows … [the last line shall] name the command or the change that helps.”

ADR-0002 preserves the executed application’s status for `run`. An application can deliberately return 42 with no output. I verified that behavior with a POSIX shell child. The CLI knows the status but may have no reason or remedy to print. One implementation could forward status and streams verbatim. Another could append a devflow4qt diagnostic that a caller sees on stderr. The existing failed-program scenario would also pass with only `devflow4qt: build failed`, even though the requirement calls for the program name and an action. CLI spec, lines 96–120 (`openspec/changes/add-cli/specs/cli/spec.md:96`) · ADR-0002, line 34 (`docs/decisions/0002-four-exit-statuses.md:34`)

**Correction.** Scope the footer to failures diagnosed by devflow4qt, including a failure to launch an application. Specify that a successfully launched application’s normal exit is passed through with its output. Add a silent nonzero child fixture and strengthen the managed-program failure scenario to assert the program name and a concrete next step.

### 12. The arm64 scenario promises successful execution on an unsupported platform

> “The output says that the tool was not tested on this system, and the project is built.”

The OpenSpec configuration expressly excludes an arm64 promise. The fixture provides a compiler and Qt, which does not establish that all required managed tools are available. The shared observable behavior is the warning and the decision to proceed with normal checks. CLI spec, lines 191–197 (`openspec/changes/add-cli/specs/cli/spec.md:191`) · OpenSpec config, lines 10–11 (`openspec/config.yaml:10`)

**Correction.** Test the unsupported-platform branch with controlled prerequisites. Assert one stderr warning and continuation into the normal command path. Use the ordinary failure statuses if a required component is unavailable.

## Minor

### 13. A successful dry run does not prove a help example works

> “THEN the exit status is 0 in a project that has the files, programs and tests that the example names.”

Dry run can return 0 while leaving the named target or test unverified. The supplied CTest probe found test commands that were known only after the build. An example naming a mistyped test can pass this scenario. CLI spec, lines 63–65 and 88–89 (`openspec/changes/add-cli/specs/cli/spec.md:63`) · Target discovery probe, lines 5–7 (`.agents-workdir/docs--foundations/probes/ask-targets/notes.md:5`)

**Correction.** Require command changes to run their help examples against disposable fixtures and assert the stated outcome. For examples that show dry run itself, assert the intended plan and any stated uncertainty.

### 14. The file-write promise includes Python’s first-import bytecode cache as written

> “All of them … SHALL change no file.”

uv installs without compiling bytecode by default. Python can write `.pyc` files on the first import of the CLI, before its argument handler runs. With a writable project `.venv`, this also affects the dry-run assertion covering ignored files in the project. CLI spec, lines 49–51 and 91–94 (`openspec/changes/add-cli/specs/cli/spec.md:49`) · [uv bytecode behavior](https://docs.astral.sh/uv/reference/cli/#uv-pip-install--compile-bytecode) · [Python `-B`](https://docs.python.org/3.12/using/cmdline.html#cmdoption-B)

**Correction.** Scope the promise to writes caused by command behavior and explicitly account for interpreter startup caches. Disable bytecode writes in the filesystem assertion fixtures so those tests still catch any writes performed by the command.

### 15. The proposal’s follow-on grouping conflicts with the repository rule

> “Each command follows in a change of its own.”

The repository puts `hook` in `check` and defines separate changes for selected parts of `setup`. The sentence gives a later author a conflicting instruction about how to submit those requirements. Proposal, lines 5–7 (`openspec/changes/add-cli/proposal.md:5`) · OpenSpec config, lines 28–30 (`openspec/config.yaml:28`)

**Correction.** Say that command-specific requirements follow in the changes defined by `openspec/config.yaml`.

## Nested projects

I recommend keeping the refusal to guess. The probe found several candidate roots in 207 of 2,767 directories in one application and 2,009 of 2,747 in a Qt module. The small library also had nested consumer projects. Taking the nearest root can pick a bundled project when the caller intended the enclosing product. Taking the outermost can skip a deliberately independent example. Both can return success for the wrong project. Print usable `--project` choices in nearest-first order so a person or script can select once and repeat the command. The figures measure sampled directory layouts. The probe’s lexical matcher and its directory exclusions limit what can be inferred about actual invocations. Project-root probe, lines 3–9 (`.agents-workdir/feat--add-cli/probes/project-root/notes.md:3`) · Probe implementation, lines 11–19 and 29–31 (`.agents-workdir/feat--add-cli/probes/project-root/roots.py:11`)

## Checks and limits

I read the four changed files in full, along with `AGENTS.md`, `DEVELOPMENT.md`, `openspec/README.md`, `openspec/config.yaml`, `README.md`, `docs/roadmap.md`, `docs/todo.md`, all of `docs/decisions/`, `src/devflow4qt/cli.py`, the project-root probe and its script, and all four requested foundation probe notes.

OpenSpec 2.4.2 strict validation passed and `git diff --check` was clean. The metadata, single `cli` capability, linked-worktree boundary, and standalone help and version entry points raised no further concerns. I used the installed tools’ documentation and in-memory checks. Live downloads, an arm64 run, a full Qt build, and command-level tests of the proposed behavior remain unverified.

The review started at **14:50:54 UTC** on 26 December 2026. The final read-only Git check at **14:56:19 UTC** showed the same refs and a clean worktree. No repository files or Git state changed.
