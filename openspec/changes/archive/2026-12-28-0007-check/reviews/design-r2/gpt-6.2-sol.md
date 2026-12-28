---
reviewer: codex:gpt-6.2-sol:xhigh
date: '2026-12-27'
commits: a416bce8458b7c2bce66d54e2848caaaf811defa
---

# Second review of `devflow4qt check`

**Started at 23:33:10 UTC on 27 December 2026.** I would resolve the ownership and directory-identity findings before implementing cleanup. The main analyzer gaps are reproducible with clang-tidy 18 and 20. The revised task list covers all 79 `check` scenarios, but group 3 still needs explicit file ownership for three parallel implementers.

## Folders, builds and tests

### 1. Critical — The relocation rule can accept another worktree’s build

The record is the right proof. The relocation exception needs a stronger condition. Suppose worktrees A and B both link `build` to an ignored directory inside B. A runs first. From B, the resolved destination is inside B and the recorded project has a different path. The second clause in the design can therefore admit the very folder that **Folder that two projects share** requires B to refuse.

**Proposed change.** When the record resolves to the current build directory, require the recorded project to resolve to the current project. For relocation, require the same reserved build name and positive evidence that the old and new project paths identify the same worktree. Record filesystem identity where it survives the supported bind-mount case, and refuse when identity cannot be established. Explicitly scope the container scenario to that case. Design §3 (`openspec/changes/0007-check/design.md:64`) · Folder scenarios (`openspec/changes/0007-check/specs/check/spec.md:264`)

I found one literal state with neither a published record nor an empty folder. SIGKILL during the first `_replace()` can leave a temporary record. In the existing `found.py` and `record.py` sequence, that is the only residue before publication. The record is in place before the File API query or CMake writes, and later replacements leave the previous record in place until rename. If recovery keeps this exception, allow it only when **every** entry is a regular, non-link record temporary and the other cleanup checks pass. `is_leftover()` recognizes a filename pattern. It supplies no ownership evidence for any other entry. Record replacement (`src/devflow4qt/record.py:171`) · Initial record write (`src/devflow4qt/found.py:393`)

### 2. Critical — The open folders protect deletion, but execution goes back through the pathname

Holding the verified child descriptor is a sound correction for deletion. The current `locked()` helper opens by pathname and follows links. Later, `_configure()` writes the record and File API query through `chosen.folder`, and CMake receives a path in `-B`. If the child is renamed after the empty-directory check and a link takes its place, those writes can reach the replacement. If `build/check` itself is replaced, a second invocation can also acquire a lock on a different inode.

**Proposed change.** Open `check` and its children without following links, relative to the verified parent. Bind the record, Git and mount checks to the directory identities being emptied. Recheck the parent and child identities at the handoff to each build, and refuse a replacement. State the limit of that check explicitly for subprocesses that reopen the path. Also preserve the record-last rule in the printed cleanup command. With the proposed `find -delete`, the record can be deleted before a later permission error, leaving a partly emptied folder that the next run refuses. Design §3 (`openspec/changes/0007-check/design.md:64`) · Directory open (`src/devflow4qt/folder.py:191`) · Configure writes (`src/devflow4qt/build.py:478`)

### 3. Important — One inherited lock works, but the keeper path needs per-job cancellation

Passing the parent lock through `pass_fds` and closing it without `LOCK_UN` fits the existing code. The problem is reusing the current keeper path from parallel workers. `_Request` stores a single `pipe`, and every `_below_keeper()` overwrites it. I ran two concurrent keeper-backed queries. The first timed out, closed the second query’s pipe, and waited for its own child to finish. The second returned 143. I also observed a keeper return 0 while a same-session descendant was still running. A CTest command that backgrounds a helper can therefore outlive the lock even without a SIGKILL.

**Proposed change.** Give each keeper its own stop pipe. A timeout closes that pipe only, and a run-wide stop cancels all live jobs. For check-owned commands, hold the lock until same-session descendants finish or have been stopped, including after direct-child success. Keep the existing exception for processes that move into their own session. Test a timeout beside a healthy worker as well as SIGKILL during analysis. Stop pipe (`src/devflow4qt/process.py:111`) · Keeper handoff (`src/devflow4qt/process.py:380`) · Keeper exit (`src/devflow4qt/keeper.py:27`)

### 4. Important — A plan can pass preflight and then lose or change its inputs

The three-way split of `make()` fits the code. `Found(Content.NEW, {}, None)` correctly keeps the old cache and retry options out of the plan. The plan still runs `cmake --preset NAME`, which reads the live preset again. For example, if a user adds `CMAKE_COMPILE_WARNING_AS_ERROR=OFF` to the preset during `format`, the saved command can still carry the old default `-D…=ON` and override the new setting. Cleanup itself can invalidate a plan. An included preset in the other build’s folder or a `.clang-tidy` symlink into an old build is absent from `suggest._paths()`. There is also a write before cleanup validation. With `XDG_DATA_HOME` under `build/check/asan`, program installation can create files there before any ownership record exists.

**Proposed change.** Check the resolved data destination before installation. Collect identifiable inputs from both plans and the prepared formatters and analyzer, and check them against **both** cleanup destinations. Before execution, revalidate the preset inputs used to create the saved command and fail the affected step if they changed. Keep one plan per build. Ordinary source edits can still use the existing changed-files notice. Run order and plans (`openspec/changes/0007-check/design.md:33`) · Preset command (`src/devflow4qt/cmake_commands.py:194`) · Protected paths (`src/devflow4qt/suggest.py:209`) · Installer writes (`src/devflow4qt/programs.py:302`)

### 5. Important — The effective environment and the printed command can differ

Removing the caller variables in the tool works for the current readers. Preset inspection and reconstruction, compiler and sanitizer selection, and CTest’s sanitizer options all consult `os.environ`. `become()` is the exception that reads the original Linux environment, and `check` does not call it. The remaining issue is replay. `Command.text()` renders only explicit changes, and the shell expands `$NAME` before `env` applies its removals and assignments. I verified that `env CCACHE_DISABLE=1 COPY="$CCACHE_DISABLE" …` gives `COPY=0` when the caller has `CCACHE_DISABLE=0`. A preset can produce exactly that dependency through `$penv{CCACHE_DISABLE}`. I also verified that `env -u CXXFLAGS CXXFLAGS=-O2 …` preserves a literal project replacement.

**Proposed change.** Make the scrubbed and forced values an explicit baseline for execution and command rendering. Resolve references to forced or removed values against that baseline before quoting, or establish the baseline in the shell before it expands dependent assignments. Let presets restore the seven scrubbed variables and enforce the ccache setting separately. Exercise a preset that both reads a caller value and sets a value of its own. Design §2 (`openspec/changes/0007-check/design.md:55`) · Command rendering (`src/devflow4qt/process.py:73`) · Preset reconstruction (`src/devflow4qt/presets.py:295`) · CTest environment (`src/devflow4qt/testing_variables.py:92`)

### 6. Important — Give the inherited Qt its own read-only lookup and semantics

The record can supply the last accepted Qt without taking over old `-D` values. Resolve `dev` once for the builds that need it and retain the actual preset destination. Two cases still need an explicit rule. Plain CMake can configure `build/dev` with Qt 6.8.3 and leave no record. The requirement promises the Qt of a `dev` build made at this place, while the design falls back to whatever a new build finds. Also, passing inherited Qt as the existing direct `Choice` would refuse a successful `-DWITH_GUI=OFF` configuration that uses no Qt, which the design expressly permits.

**Proposed change.** Define whether the promise covers plain CMake. If it does, use the cache as the read-only fallback for a verified, configured `dev` at this place. Keep an accepted record as the first source and check that its Qt still exists before work. Apply the inherited Qt independently to each otherwise unnamed build, and permit a successful configure that uses no Qt. Use the effective build preset’s name in Qt advice. `qt_ways.py` currently takes that name from `Arguments.preset`, which `check` has no reason to set. Qt requirement (`openspec/changes/0007-check/specs/check/spec.md:317`) · Plain CMake Qt lookup (`src/devflow4qt/found.py:118`) · Direct choice validation (`src/devflow4qt/qt_choice.py:452`) · Preset advice (`src/devflow4qt/qt_ways.py:85`)

### 7. Important — A test argument can be mistaken for a sanitized executable

The all-words rule can make `asan` pass when no test exercises a sanitized program. For example, `add_test(NAME smoke COMMAND unsanitized_app "$<TARGET_FILE:sanitized_tool>")` can pass the tool’s path as data. Both targets exist, but only the unsanitized one runs. The existing CTest code also reuses a pre-build listing when the test files are unchanged. That is insufficient for executable detection because an artifact can appear without any change to the test files.

**Proposed change.** Match the executable in each enabled test command. Unwrap the supported forms such as `cmake -E env` explicitly and resolve relative executables in the test’s working directory. Treat opaque wrappers as unknown. Refresh the listing after the build when executable evidence was unavailable before it. Design §2 (`openspec/changes/0007-check/design.md:57`) · ASan requirement (`openspec/changes/0007-check/specs/check/spec.md:143`) · CTest listing reuse (`src/devflow4qt/testing.py:307`)

### 8. Important — The short CTest command uses an option absent from supported versions

`--no-tests=error` was added in CTest 3.26. D10 permits `check asan` with 3.21 and strict builds with 3.24. A user on 3.24 can fix the one failing test and still get an option error from the printed retry. The design also names `ctest.expression()`’s limit without giving a fallback when that function rejects the names.

**Proposed change.** Gate `--no-tests=error` on the actual CTest version. For older versions or unrepresentable selections, state the limit and offer a supported retry. The retained CTest command should carry the actual build type, environment and working directory. Add **One test** coverage at the minimum supported CTest version. Design §6 (`openspec/changes/0007-check/design.md:101`) · D10 (`openspec/changes/0007-check/decisions.md:16`) · [CTest option documentation](/usr/share/cmake-3.28/Help/manual/ctest.1.rst:429)

## Analyzer

### 9. Important — An excluded finding can mask a real compiler error

The proposed diagnostic grammar requires a file, line and column. In both tested versions, one invocation produced a locationless `error: unsupported argument '2' to option '-flto=' [clang-diagnostic-error]` and a promoted header finding with a location. If the header is generated and the parser recognizes only the second line, it can explain status 1 with the excluded finding and report success despite the compiler error.

**Proposed change.** Recognize locationless primary diagnostics as well as located ones. Handle genuine compiler errors and tool failures before filtering by file. Discard a nonzero exit as a finding-only result only when the outcome and **all** relevant diagnostics support that interpretation. Add a mixed-output test. Diagnostic rules (`openspec/changes/0007-check/design.md:91`) · Findings requirement (`openspec/changes/0007-check/specs/check/spec.md:208`)

### 10. Important — The four command changes still reject clean projects

GCC accepted `-flto=2` in a syntax-only check. Both clang-tidy versions refused it with `unsupported argument`, which the two proposed `unknown argument` patterns miss. An option outside `-f` and `-m`, `-gctf`, also produced an unknown-argument error on clang-tidy 18. Separately, `--param=max-inline-insns-single=200` returned 1 when the project enabled `clang-diagnostic-*`. The driver’s unused-option warning was promoted. Adding `-Wno-unused-command-line-argument` restored status 0 in both versions. The two suppressions in the design do not cover that warning.

**Proposed change.** Use the installed clang-tidy’s driver for the probe. Preserve option operands and effective target and language context. Define which driver-only diagnostics are safe to suppress or remove, and how to report a flag that cannot be translated without changing the source Clang sees. Align the requirement’s unconditional “SHALL NOT make the step fail” with this limit. Command changes (`openspec/changes/0007-check/design.md:85`) · Step requirement (`openspec/changes/0007-check/specs/check/spec.md:164`)

### 11. Important — Clang can suppress findings before the tool can count them

With `--header-filter=.*`, both tested versions reported a finding in a repository file included with `-I` and suppressed it when the same directory was passed with `-isystem`. `--system-headers` made the finding visible again. A project-owned header in a CMake `SYSTEM` include directory can therefore pass silently under the design, although D12 says all project headers count absent a project filter.

**Proposed change.** Request system-header diagnostics when needed to fulfill the project-file rule, then filter by Git membership as designed. Define how an explicit project setting for `SystemHeaders` or `ExcludeHeaderFilterRegex` affects that rule. Add a test using a tracked header in a `SYSTEM` include directory. D12 (`openspec/changes/0007-check/decisions.md:18`) · Findings requirement (`openspec/changes/0007-check/specs/check/spec.md:188`)

### 12. Important — A suffix cannot always reproduce the single-source result

Both versions matched the filter name `start.c` against `tests/data/tell_start.c`. An absolute-looking filter did not match that same diagnostic when Clang emitted a relative path. Thus a tracked `src/config.h` reported by its relative name and an ignored generated `build/generated/src/config.h` can both match `src/config.h`. After the tracked finding is fixed, the pasted command can still fail on the generated one, contrary to D23.

**Proposed change.** Keep plain clang-tidy for cases where the diagnostic spelling can be made unambiguous. Add a replay test with two headers whose spellings share the required suffix. If the plain command cannot distinguish them, qualify the short-command promise and give the full `check clang-tidy` retry for that case. The previous `.moc` trial establishes the case with distinct names. Replay design (`openspec/changes/0007-check/design.md:95`) · D23 (`openspec/changes/0007-check/decisions.md:29`)

### 13. Important — The coverage and version promises still differ

**Precompiled header** requires a clean GCC project using `target_precompile_headers()` to pass. D24 admits clang-tidy 15–17, and the design records that those versions fail on GCC PCH. This scenario has a direct counterexample under the supported versions. The source list also drops `.ixx` and `.cppm`, which `format` already recognizes. An empty but present `compile_commands.json` can reach the same result as a valid database with no eligible sources unless the design distinguishes them.

**Proposed change.** Align the PCH scenario and minimum version. If 15–17 stay supported, document their PCH limitation in the requirement and test the diagnostic. Select compiled C++ module sources through the database, or give an explicit unsupported result. Fail for an empty or unusable database and leave the step out when a usable database shows no eligible built sources. Likewise, state the accepted direct-plus-unity exception in the requirement itself. A direct compile with different definitions from the unity variant only checks one of those contexts. Analyzer design (`openspec/changes/0007-check/design.md:80`) · Analyzer scenarios (`openspec/changes/0007-check/specs/check/spec.md:164`) · Source types (`src/devflow4qt/sources.py:69`)

### 14. Minor — Job defaults, printed commands and the final notice need explicit wiring

- The existing worker pool caps itself at eight. The amended CLI requirement uses `-j`, then a positive `CMAKE_BUILD_PARALLEL_LEVEL`, then CPU affinity for clang-tidy. With the variable set to 12, the old cap silently changes the promised default. Put that precedence in task 1.4 and test a value above eight. Keep the existing formatter policy. CLI jobs requirement (`openspec/changes/0007-check/specs/cli/spec.md:3`) · Worker pool (`src/devflow4qt/formatters.py:94`)
- The common CLI requires a command to be printed before visible program output. `check` wants only the commands for sources with findings in ordinary output, which it can know only after they run. Add an explicit exception for captured clang-tidy output. Print actual invocations before launch in verbose mode and show the short retry beside the finding. Printed commands (`openspec/specs/cli/spec.md:79`) · Shorter ways (`openspec/changes/0007-check/specs/check/spec.md:377`)
- Excluding all of `build/` hides changes to tracked files such as `build/README.md`. Exclude the run’s generated products, retain tracked files in the snapshot, and carry the change notice into the actual last line without changing the status. Snapshot design (`openspec/changes/0007-check/design.md:105`) · Changed-files requirement (`openspec/changes/0007-check/specs/check/spec.md:397`)

## Tasks and scope

**Important — Group 3 needs file owners.** I found no explicit same-group production-file overlap in groups 1 and 2 as listed. Task 2.2 depends on 2.1, and 2.5 and 2.6 need an agreed interface between command rewriting and probing. If 2.1 and 2.7 both extend the Git queries in `sources.py`, they will overlap there. Give task 1.5 ownership of the shared query interface. Group 3 has the following overlaps when implemented as described. Tasks (`openspec/changes/0007-check/tasks.md:5`)

| File | Tasks that need it |
|---|---|
| `check_builds.py` | 3.2, 3.3 and 3.4, plus the build preview in 3.9 |
| `analyzing.py` | 3.5 and 3.6 |
| `checking.py` | 3.1, 3.7, 3.8 and 3.9 |
| `cli.py` | 3.1 and the CLI part of 3.5. The shared help also comes back in 4.1 |

Give one implementer `check_builds.py`, one `analyzing.py`, and one `checking.py` and `cli.py`. Assign each lane distinct test files and let the integration owner wire the step entry points. For example, 3.5 can own the analyzer jobs behavior and its scenario while 3.1 owns CLI argument transport. `git apply --3way` can merge disjoint hunks, but it cannot reconcile two independently changed orchestration contracts. Also assign `record.py`, `keeper.py` and the Qt advice changes explicitly. All 79 `check` scenarios are assigned exactly once, the analyzer jobs scenario is assigned, and the other modified `build` and `cli` scenarios already have test marks.

**What is still too much.** The blanket demand for a unit test for every function in groups 1 and 2 duplicates the scenario and coverage goals for simple helpers. Keep focused tests at the boundaries where a mistake can delete data, leave a process running, or hide a failure. PICT is part of the repository workflow. I would also avoid a general interpreter for CTest wrappers or a general GCC-to-Clang translator. Support the concrete forms the command promises, and give a clear result when it cannot establish coverage. The fixed step order, the three-way cut through `make()`, the shared formatter preparation, and one inherited lock are enough structure. Task test rule (`openspec/changes/0007-check/tasks.md:3`) · OpenSpec workflow (`openspec/README.md:45`)

## Verification

I read the first-round reports, verdicts, revised documents and the existing code paths. The corrections for preflight before cleanup, separate formatter preparation, recording strict-build success before CTest, keeping `-D` and preset values ahead of defaults, combining Ninja arguments behind one `--`, and using the original invocation after a strict-build failure fit the current code. The new dry-run refusal for foreign contents also fits, subject to the cleanup findings above.

I ran read-only probes with clang-tidy **18.1.3** and **20.1.2**, GCC **13.3.0**, the POSIX shell and the existing Python keeper. They covered mixed diagnostics, option handling, `SYSTEM` headers, suffix matching, environment replay, parallel cancellation and surviving descendants. I checked the scenario assignments mechanically and confirmed the CTest option’s introduction in the installed manual. Folder swaps, mounts, kill points in record publication, preset changes, real PCH builds and Qt inheritance were reviewed by tracing the code and requirements. I did not run an end-to-end build or the full test suite during this read-only review. No files, commits or Git state changed.
