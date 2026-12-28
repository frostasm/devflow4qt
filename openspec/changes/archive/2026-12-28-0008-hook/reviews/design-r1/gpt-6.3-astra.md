---
reviewer: codex:gpt-6.3-astra:high
date: '2026-12-28'
commits: ad64839a0e48d5d71bac9c25c66383d8ef0e0d0b
---

# Review of the hook design and implementation plan

**Verdict — revise before implementation.** The design has a sound starting point in `check`, but several decisions can produce a successful push without examining the required lines. The folder lifecycle and the interfaces between the three implementers need another pass.

Reviewed commit `ad64839`, the preceding requirements correction `bc18ac7`, the second review's verdicts, the supplied plan and trials, and the relevant changes to `check` available separately in `4ef8be5` and its successors.

Started at 03:15:23 UTC. All work was read-only.

## 1. Requirements coverage

The numbers below refer to the findings in this report. A requirement marked covered has no independent finding.

| Requirement | Assessment |
|---|---|
| Hooks of a project | Covered, subject to the runner tests |
| Hook for a commit | Open, C1 |
| Hook for a push | Broken in some cases, C2–C6, I6, I13 |
| Lines of a push | Broken or ambiguous, C2, C3, I1–I3 |
| Nothing to look at | Open, I4, I5 |
| Work tree of the pushed commit | Open, I5 |
| Files that are not in the commit | Broken in some cases, C5, I4, I6 |
| Findings of a push | Open, C6, I14, I15 |
| Sources of a push | Open, C4, I11, I16 |
| Headers of a push | Broken in some cases, C5, C6, I12–I14 |
| Files that are not looked at | Open, C6, I12, I16 |
| Build of the hook | Broken in some cases, I9–I11 |
| Build that is used again | Broken in some cases, C4, I7, I8 |
| Folder of the hook | Open, C7, I7 |
| Check that cannot be done | Open, I8, I13, I17 |
| Which commits | Open, C2 |
| Start by hand | Open, I2–I4 |
| Output of the hook | Open, I15, I17 |
| Dry run of the hook | Open, I17 |
| Help of the hook | Covered, subject to the examples being exercised |
| Limits in the help | Contradicts the corrected line rule, I1 |

## 2. Critical findings

### C1. A filename can select another project and format files outside the commit

**Place —** Design 8, line 94. `cli.py:392–407`, `formatting.py:124–137`. Second review M1.

The rejection of M1 assumes that a filename beginning with a dash produces status 2. This is false for a filename that is itself a valid option.

**Example.** A repository has a project directory `other.cpp/` and a staged regular file named `--project=other.cpp`. The proposed hook can invoke `devflow4qt format --project=other.cpp`. There is no remaining path argument, so `format` selects the whole other project. An earlier `--project app` is overridden too.

I reproduced the argument interpretation with Python's argparse and checked the selection in the existing code. I did not run the formatter.

**Change.** Put `args: [--]` in the manifest and show `args: [--project, app, --]` in the example for a subproject, provided both runners preserve that order. Alternatively add a small entry point that separates options from paths. Test an option-shaped filename and verify that unrelated files stay byte-for-byte unchanged.

This is a reason to reconsider the rejected finding because the design permits unintended changes.

### C2. The old destination tip is looked up under the wrong name and can also be stale

**Place —** Design 2, lines 46–51. Plan A1. Requirement lines 45, 59–61 and 233.

Both trial logs give `PRE_COMMIT_REMOTE_BRANCH=refs/heads/feat`. The literal construction in the design produces `refs/remotes/origin/refs/heads/feat`. The ordinary tracking ref is `refs/remotes/origin/feat`.

Even after removing the prefix, a tracking ref is only the clone's last observation. A custom fetch refspec can put it elsewhere. An old tracking ref can survive deletion and recreation of the destination.

**Example.** A branch is rebased onto pushed `main`. The failed lookup brings back every replayed change. Conversely, an obsolete tracking ref containing a newly introduced bad line can remove that line from the intersection.

**Change.** Resolve the destination ref through its remote's fetch mapping, with an explicit rule for ordinary branches, tags, URLs and an absent mapping. Distinguish a locally known tracking tip from the actual previous remote tip. The runners do not always supply enough information to identify the latter.

Correct the requirement to promise the locally known destination tip. Never substitute the checked-out branch for an unresolved pushed ref. Treat a runner that identifies a push but supplies no usable local ref as a failure.

I verified the full ref names in the supplied logs. The stale-ref histories are reasoned examples.

### C3. The two Git answers cannot be paired as specified

**Place —** Design 3, lines 55–58. Plan A1.

The first question includes deletions and type changes. The second selects `AMR`. A change from a link to a regular file is `T`, and is absent from the second answer. A change involving a gitlink also requires mode information that `--name-status` does not provide.

**Example.** In existing commit `7071287`, the first command returned 26 records and the second 14 patches. Pairing them directly assigns later hunks to the wrong paths. I also compared an existing link and a regular file with `git diff --no-index`. Git returned one `T` record, two unfiltered patches and no `AMR` patch.

**Change.** Read raw records with modes, NUL-delimited paths and rename destinations. Prefer one invocation with `--raw -z -p` and explicitly defined handling of type changes, or identical filtering in the two invocations plus a separate treatment of `T`. Force short submodule output. Reject an unexplained mismatch in the number of records and patches.

A final regular file replacing a link or gitlink needs its own all-lines treatment. A final link or gitlink contributes no lines.

### C4. Equal configuration text does not establish equal builds

**Place —** Design 5, lines 70–72. Plan B2, lines 123–125. `build.py:397,513–543`, `found.py:329–359`.

The command describes requested settings. CMake also makes choices and remembers them in its cache. The text proposed in the design captures neither all those choices nor subsequent changes to the cache.

**Examples.**

- `CXX=g++` stays the same while `PATH` selects another compiler. The existing cache still names the original executable.
- Qt is replaced by a different minor version at the same path. The environment handed to CMake can be identical.
- Plain CMake changes `WITH_GUI` in the hook folder. The next hook invocation has unchanged text and keeps the changed value.
- A project stops exporting compile commands, or removes the last compiled target. A database from the previous configuration can remain and describe a build that no longer exists.

`Found(Content.NEW, {}, None)` bypasses the checks that distinguish these states. A successful reconfiguration can therefore still use the wrong build.

**Change.** Keep separate evidence of ownership, requested configuration and accepted configuration. Record the effective compiler paths and identities, accepted Qt path and minor version, generator, relevant cache state and effective preset. Confirm the cache and record before reuse and confirm the result after configuring. Require a compilation database produced by the current configuration.

Use the standard library to store a versioned digest of normalized inputs. Avoid writing the caller's environment in clear text.

### C5. The dependency search can silently miss the only includer

**Place —** Design 6, lines 79–81. Plan `Includes` and `ask_includes()`. Requirements lines 110 and 155.

The proposed second pass revisits only sources whose first answer named a missing file. C and C++ can change their include graph without naming any missing file.

**Example.**

```cpp
#if __has_include("bridge.h")
#include "bridge.h"
#endif
```

The build generates `bridge.h`, which includes the changed `a.h`. Before generation both GCC and Clang returned successful dependency answers without `bridge.h`. The proposed `missing` flag is false. The source is never asked again.

An existing generated header can also change its includes during generation. The same problem then arises without `__has_include`.

**Change.** Treat dependency answers obtained before generation as provisional. After making prerequisites, invalidate the answers of affected candidates, including successful answers with no missing file. Never conclude that there is no includer from an incomplete pass. Check forgotten headers from the final dependency graph of every source actually analyzed.

I reproduced the `__has_include` case with GCC 13.3 and Clang 18.1.3.

### C6. Python can exclude a header that clang-tidy would analyze

**Place —** Design 6, lines 80–82. Plan `lets_through()`. Requirement lines 155–174.

The design says Python is used only to report exclusions, but its result also decides which source is selected. A false negative prevents clang-tidy from running with the right source.

I reproduced two disagreements with clang-tidy 18.1.3.

- The expression `\dlfcn\.h$` matched `dlfcn.h` in LLVM. Python interpreted `\d` as a digit and rejected the path.
- LLVM matched `^/usr/include/\.\./include/dlfcn\.h$` against a header included using that spelling. The canonical path would not match. The reverse disagreement occurs with an expression for the canonical path.

Both expressions compile in Python and contain no `[[:`.

**Change.** Remove Python regular expressions from the decision that excludes a candidate. Obtain the effective filter from clang-tidy, including the actual YAML scalar value and applicable exclusion settings. Use LLVM's own behavior to decide eligibility, or establish a deliberately limited subset for which equivalence is proved and treat everything else as unknown.

If eligibility cannot be established, do not report that the header has been checked or definitively excluded. This needs a decision about the promise in the requirements before implementation.

### C7. Reusing a folder introduces writes through paths that were previously guaranteed new

**Place —** Design 5 and 7. Plan B1, B2 and C1. `compile_commands.py:189–203`, `cmake.py:190–204`, `check_folders.py:186–240`.

The existing `check` empties its build before writing. `write_copy()` deliberately refuses an existing directory. Replacing its file by rename protects the final filename, but does not protect an intermediate directory that is a link.

**Example.** A previous build leaves `devflow4qt-clang-tidy` pointing outside the build. Replacing `devflow4qt-clang-tidy/compile_commands.json` can overwrite a user's database elsewhere. An ordinary write to a linked `devflow4qt-pre-push.txt` has the same risk. The file API query uses existing directories and `touch()` too.

**Change.** Specify safe creation and replacement for every file the tool writes into a reused build. Use directories opened without following links, exclusive temporary files and replacement relative to the verified directory. Refuse unsafe paths before writing. Include the marker, command database and CMake query directory in the fault tests.

The build's own programs can write files independently. That does not excuse unsafe writes by the tool itself.

## 3. Important findings

### I1. The boundary rule can still suppress an error that comes back

**Place —** Corrected requirement lines 45–61 and 284. Design 2. D03.

Consider the following history.

```text
A (bad) ---- B (corrected, remote main)
 \             \
  T ------------ M (bad again)
```

`T` starts from `A`. The merge `M` introduces the original bad line again. Both `A` and `B` can be boundary commits. The intersection excludes the line because it was already in `A`.

I verified the underlying Git behavior in this repository. With `cfe388f` as the excluded history, `git rev-list --boundary HEAD --not cfe388f` returned both `cfe388f` and its ancestor `bb65dc9`. The intersection really does discard some additions relative to `cfe388f`.

**Change.** Decide whether the literal boundary definition or the expectation about returning errors wins in this history. If the latter wins, consider removing boundaries reachable from another boundary and test the resulting merge cases. Otherwise document this limit.

Also replace “lines ... which never count again” in the help requirement. A later revert can add such a line again. The simple linear correction scenario explicitly requires it to count.

### I2. Git configuration can change the selected lines

**Place —** Design 3 and Risks, lines 55 and 104. Plan A1.

`-U0` does not guarantee that every new-side line of a hunk was added.

**Example.** With `diff.interHunkContext=10`, two separate changes at lines 26 and 29 of the reviewed specification became part of a hunk covering new lines 26–54. Reading only the hunk header counts old lines. I also verified that `diff.relative=true` from `src/` excluded all six files of the requirements correction.

**Change.** Start from the repository root. Force `--no-relative`, `--inter-hunk-context=0` and `--submodule=short`. Either fix the other relevant diff settings or explicitly define which Git choices count. Set `--no-optional-locks` for all Git queries and disable automatic index refresh for work-tree diffs.

Keep whole-repository rename detection and apply the project restriction afterwards. That part of the design is right.

### I3. The work-tree comparison by hand needs a separate file inventory

**Place —** Design 2–3. Plan `Push`, `added_lines()` and A1.

An absent `@{push}` is normal with a detached `HEAD`, no upstream or an ambiguous push destination. It cannot be treated like an unresolved pushed commit.

`git diff BASE` also uses the index when looking at the work tree. The additions from `ls-files --others` alone do not establish the final type, existence and contents of every file.

**Example.** A new link called `a.cpp`, an empty untracked source, a deleted file restored on disk, or a staged rename edited again can be selected incorrectly. An empty file has no changed line. An unstaged move can legitimately appear as a deletion and an untracked addition under the approved rule.

**Change.** Define the no-base inventory explicitly for both modes. Use committed tree modes for a push and actual regular files on disk by hand. Include staged and untracked additions once, exclude missing files and links, and distinguish an unborn `HEAD` from a failed Git query. Treat an unavailable manual push destination as absence of that extra comparison.

### I4. Looking only above changed files loses settings that decide a header-only push

**Place —** Design 1 and 4. Plan `settings_files()`, `forgotten()`. Requirements lines 80, 110 and 155.

**Example.** Only `include/a.h` changes. The only applicable source is `src/a.cpp`, whose settings are in `src/.clang-tidy`. Looking above the changed header finds nothing. Conversely an untracked `src/.clang-tidy` can disable the only includer before it is considered.

**Change.** Establish the eligible source inventory using the existing source selection before deciding that there are no settings. Check the settings that can decide the eligibility of those sources, including inherited settings. Make the precedence of forgotten settings explicit.

For `forgotten()`, return immediately for an empty path collection. The current `_Git._command()` omits `--` and the path list when empty, which would otherwise ask about every untracked file. Batch large collections to avoid the operating system's argument limit.

### I5. A clean Git status is insufficient evidence in some supported checkouts

**Place —** Design 1 and 4. Plan A1.

Git can omit tracked changes under `assume-unchanged` and `skip-worktree`. A sparse checkout can lack the pushed source entirely while reporting a clean status.

**Example.** A changed source is missing in a sparse checkout. Source selection finds no settings-bearing source and exits successfully. An uninitialized submodule is similarly harmless only when none of its contents was needed.

**Change.** Check the presence and type of the pushed files that must be read. Detect index flags that invalidate the intended comparison and refuse when agreement cannot be established. Distinguish an unused uninitialized submodule from one whose contents are required.

Repeat the commit and status checks before **every successful exit after the first comparison**, including the no-settings and no-enabled-check exits. The sequence currently returns before step 7 in these cases.

### I6. The environment of Git and the compiler questions needs one owner

**Place —** Design 1, line 34. `process.py:173–190`, `folder.py:29–35`. Plan `ask_includes()`.

`ignore_of_caller()` replaces `_Caller.changes` on each call. Calling it once for Git and again through `ignore_hiding_variables()` loses part of the information used to print commands. The existing `HOOK_VARIABLES` also covers only five of Git's local environment variables.

**Example.** `GIT_OBJECT_DIRECTORY` or `GIT_ALTERNATE_OBJECT_DIRECTORIES` reaches Git started by `FetchContent`. A preset sets `CPATH`, which clang-tidy receives, while the proposed compiler question receives only an entry and a lock.

**Change.** Remove the relevant local Git variables and the hiding variables in one operation, or make the removal cumulative. Preserve the runner's `PRE_COMMIT_*` information. Pass the effective preset environment to dependency questions through the same command construction used for the analysis.

### I7. A killed run can leave a reusable-looking incomplete folder

**Place —** Design 5. Plan B1 and B2. `check_folders.py:393–403`, `found.py:393–408`.

The ownership record is removed last during emptying. Nothing says when the reuse marker is invalidated. `_kept_new()` writes a record in the tried state before configuring, and the ownership proof also accepts a tried record.

**Example.** A run starts emptying a previously accepted folder, removes some generated files and is killed before removing the marker. The next invocation has the original configuration text. Another interruption can happen during reconfiguration while the old marker remains.

**Change.** Invalidate the reuse marker before the first destructive operation and before a reused configuration starts. Publish it atomically only after accepting the configuration and its database. Require both valid ownership and complete reuse evidence.

Keep the parent lock for the entire lifecycle, including both attempts, dependency probes and analysis. Acquire an existing lock early enough to satisfy the immediate refusal requirement.

Also resolve the parent-folder discrepancy. `Held` proves `strict-gcc`, but the scenario at lines 209–211 refuses somebody else's files directly in `build/pre-push`. A parent containing only `my-notes.txt` currently passes the proposed child check.

### I8. The retry is placed below the code whose decisions must be repeated

**Place —** Design 5, line 72. Plan `HookBuild.make_for()`, lines 66–77.

A method that empties and reconfigures internally, then returns `None`, leaves its caller with entries and selections from the first configuration.

**Example.** The old cache selects target `gui`. A clean configuration selects `desktop`, with different definitions and different generated headers. Retrying `cmake_object_order_depends_target_gui` repeats the wrong request or leaves clang-tidy using the original entries.

**Change.** Put the single retry around configuration, database reading, target selection, generation and dependency discovery. Discard all results of the first attempt. Repeat only for an eligible failure of a reused build. Never retry a safety refusal, interruption or ordinary finding as a build failure.

Preserve the final diagnosis. A clean retry that establishes a missing compiler or Qt still ends with 3.

### I9. The configuration overrides do not fit the current build machinery

**Place —** Design 5, line 70. Plan B2. `build_choice.py:37–61`, `cmake_commands.py:238–276,318–334`.

`OwnBuild.defaults` fills missing values. It cannot force a generator or override an explicit unity setting. `plan_new()` can reject a multi-configuration preset before a later hook-specific change to the command.

**Example.** `strict-gcc` selects Ninja Multi-Config, sets unity on and names a build program for another generator. Appending `-G Ninja` after planning leaves the program model and possibly its executable inconsistent.

**Change.** Express mandatory generator and cache overrides before `BuildProgram` and the plan are calculated. Verify the generator in the resulting model. Define how conflicting `-D` values and `CMAKE_MAKE_PROGRAM` are handled.

Clarify whether “without making warnings errors” means omitting the tool's default or overriding the project's property too. CMake offers `--compile-no-warning-as-error` for the latter, which still does not remove explicit compiler flags.

### I10. The guessed Ninja target is not a complete description of object prerequisites

**Place —** Design 5, line 73. Facts 6.

The trial establishes useful behavior for those projects. It does not establish a general CMake interface.

**Example.** An object can have a direct generated dependency through `OBJECT_DEPENDS`. CMake 3.28's CMP0154 also permits private generated dependencies for targets using file sets. A public order target can exist and succeed while the source's actual compilation edge needs another prerequisite.

**Change.** Check the actual Ninja edges of the selected object, including private order dependencies and direct generated inputs. Investigate `ninja -t query` for the pinned versions. Refuse explicitly when the dependency structure is unsupported. Test a file-set target and an object-specific generated dependency.

A successful invocation of the guessed target is insufficient evidence. A missing target is only one failure mode.

### I11. Disabling autogen dependency forwarding changes a project's build

**Place —** Design 5, line 70. D07–D08.

CMake documents that disabling `AUTOGEN_ORIGIN_DEPENDS` can require additional `AUTOGEN_TARGET_DEPENDS`.

**Example.** `add_dependencies(gui generate_types)` ensures that a generated header is there before `moc` reads it. Turning forwarding off can let `moc` run first. Parallel builds can then fail intermittently, and both attempts use the same broken setting.

**Change.** Keep the project's default dependency ordering. Measure the cost on the trial projects. Only introduce the optimization when its prerequisites can be established, or let the project choose it. A few avoided compilations do not justify changing the graph on which correctness depends.

### I12. The header search conflicts with the corrected build requirement

**Place —** Design 6, line 81. Corrected requirements lines 155 and 177. Proposal, “What Changes”.

For an orphan header the design makes prerequisites for all sources. The build requirement permits only prerequisites of sources actually analyzed.

**Example.** A change to `unused.h` causes a generator executable and its libraries to be compiled for another target. No source is ultimately analyzed. The build also fails the push if that unrelated generator is broken.

**Change.** Reconcile the two promises explicitly. Permit the prerequisites of eligible candidates needed to establish whether a header has an includer, with a defined rule for failures during that search. Narrow candidates before generation. Do not include generated, disabled or foreign sources indiscriminately.

The correction from “sources” to “targets of the sources” does not resolve this contradiction.

### I13. `-MM -MG` is insufficient for forgotten files and real compile commands

**Place —** Design 4 and 6. Plan C1, lines 106–107.

`-MM` deliberately omits system headers. A project can mark one of its own directories `SYSTEM`. This affects diagnostics but does not make an untracked required header part of the commit.

**Example.** I verified that both compilers omitted a header found through `-isystem` with `-MM` and returned it with `-M`. I also reproduced a failed Clang dependency probe with a missing `-include-pch` file despite `-MG`.

The original command can contain `-MF`, `-MD`, `-MP`, `-MJ` and other output options. Removing only `-c` and `-o` can redirect output, create files or produce multiple dependency rules.

**Change.** Construct a side-effect-free dependency command. Remove output-producing options, force dependency output to stdout, handle binary PCH options and parse Make escaping and continuations. Use complete dependencies for forgotten-file checks and distinguish them from diagnostic eligibility. A failed or unreadable answer cannot establish absence.

### I14. A source path does not identify a compilation or a selected header analysis

**Place —** Design 6–7. Plan `choose_includers()`, `Look` and `counts`.

`check` retains multiple database entries for one source. The proposed result maps a header to a path, and the predicate receives only a finding.

**Example.** `common.cpp` is compiled by targets A and B with different `FEATURE` definitions. Only B includes `a.h`. Alternatively two changed sources include the same changed header under different definitions. Both are run anyway, but the header was assigned to just one.

The current interfaces cannot reliably associate the diagnostic with the selected compilation. They also cannot prevent another analyzed source from counting a finding in a header that was assigned elsewhere.

**Change.** Define whether the unit of selection is a source or a particular compilation. Keep the matching entries and their object targets. Pass source identity to the finding predicate. Specify the deterministic tie-break and how findings from other analyzed sources affect the selected header's result.

Keep the approved one-includer policy. Make it implementable.

### I15. The finding predicate loses part of `check`'s eligibility rule

**Place —** Design 7. Plan lines 47–55. `analyzing.py:288–314,360–377`, `clang_tidy.py:275–315`.

The existing `_Look` takes `files`, which the proposed constructor drops. That collection excludes findings in generated and foreign files. The corrected requirement deliberately applies the rules of `check` before considering a changed note.

**Example.** A warning in a generated header has an expansion note in a changed source. The note alone must not make that warning count. A real clang error in the same generated header must fail the run regardless of its location.

**Change.** Preserve the existing eligibility checks and apply the added-line predicate afterwards. Keep compiler errors and unexplained process failures outside the predicate. Parse located notes as part of a particular diagnostic block, resolve them relative to the compilation directory, and filter before deduplication.

Test two occurrences of the same warning where only the second has a qualifying note, and another where only the second is promoted to an error.

### I16. Unity detection and reasons for exclusions need explicit ownership

**Place —** Design 6. Plan C1–C2. `analyzing.py:204–220`.

The existing `check` tests unity only for sources without a direct entry. The hook requirement says that a unity build hiding a changed source leads to refusal.

**Example.** A source has a normal entry in one target and is hidden in a unity file in another. Reusing `_compiled()` unchanged accepts the normal entry and overlooks the hidden one.

The includer interface also returns only successful choices. It cannot distinguish no includer, settings disabled, filter excluded and an incomplete search.

**Change.** Define the mixed unity case and test it. Return a decision with a reason for each changed file. Preserve the distinction between no database, an empty database, no matching entry, a module and a disabled file.

### I17. The order of a run leaves the dry run and some last lines undefined

**Place —** Design 1, lines 34–42. Plan A2 and E2. `cli.py:421–437`.

The dry run reaches planning through settings and program discovery. A missing clang-tidy must not prevent the remaining preview. The hook must name changed files even when a subsequent step cannot run.

**Example.** A fresh computer has a project with presets and settings but none of the tool's programs. Another run has no enabled checks. Returning early without the changed-file list fails the dry-run requirement.

A Git failure before resolving a commit also leaves no branch or file count for the promised last line.

**Change.** Emit the dry-run inventory immediately after line selection. Reuse `check`'s treatment of unavailable programs and configurations. Define output for unknown scope, zero scope, exclusions, failure and success. Use the actual changed-file count separately from the number of translation units.

Retain the existing 30-second progress mechanism. The runner can buffer it, so promise periodic output by the command and visibility after completion by the runner.

## 4. Tasks, interfaces and parallel work

### I18. The proposed build interface cannot express the lifecycle

**Place —** Plan lines 41–46, 66–77. `check_builds.py:155–209`, `build.py:402–454`.

`Builds.plan()` returns nothing and keeps plans in a private mapping. `Builds.carry_out()` calls `held.begin()` and performs the complete build. `HookBuild.configure()` returning `Build` loses the model, effective program, accepted description and lock. Neither its constructor nor its methods establish who owns the `Held` context.

**Example.** A header search needs a second generation request after the first one. Calling `carry_out()` again reconfigures the project. Passing an empty target sequence builds the default target.

**Change.** Make the smallest cut through `carry_out()` at line 433, after configuration and acceptance, before `steps.targets()`.

- Extract configuration into a function returning a configured build with its plan, model, program, description and lock.
- Extract execution of explicitly requested targets using `_building()` and the existing process machinery.
- Retain `carry_out()` as the adapter for existing commands, with their existing `Steps` behavior.
- Let the hook own one `Held` context and the bounded retry. Do not execute a build command for an empty selection.

Expose the required planning and Qt-of-dev functionality through `check_builds.py`. Add that file and `cmake_commands.py` to B2's ownership.

### I19. Wave 2 has dependencies that the plan calls parallel

**Place —** Tasks 2.1–2.3. Plan lines 7–11, 111–132.

A2 and C2 both edit `hooking.py`. C2 depends on A2 and the behavior of B2. B2's command-level scenarios already need C2 for generated headers, source selection and analysis.

**Example.** B2 cannot demonstrate that `ui_form.h` was generated and the changed source was analyzed through the command while A2 still substitutes a stand-in for the analysis.

**Change.** Give A sole ownership of `hooking.py` and CLI integration. Give B the build lifecycle and C a separate analysis module. Agree the following values before wave 2.

| From | To | Required information |
|---|---|---|
| A | B and C | Project and repository roots, changed lines, settings and run options |
| B | C | Configured build, compilation entries, effective environment, lock and generation operation |
| C | A | Per-file decisions, selected includers, diagnostics, unread sources and counts |
| B and C | A | A distinguishable failure that permits one clean retry |

Run component tests independently, then give one owner the real command-level integration tests after all three parts exist.

### I20. Tasks 1.7 and 2.2 are too large, and some required work is missing

**Place —** `tasks.md:10–23`. Plan B1, B2, C1 and E1.

Task 1.7 combines database reading, safe replacement, compiler command construction, Make dependency parsing and includer selection. Task 2.2 combines planning, persistence, recovery and generation.

**Example.** A fault in replacement through a linked directory is unrelated to choosing a source for a header. Testing both only through the final command makes the safety property difficult to isolate.

**Change.** Split 1.7 into database handling, dependency questions and deterministic selection. Split 2.2 into configuration, reuse evidence, generation and retry. Add explicit tasks for the environment, final work-tree verification, safe metadata writes and missing Git modes.

Extend fault injection to marker invalidation, replacement, both sides of configuration acceptance, retry and lock inheritance. Include `uv.lock` in E1 if pre-commit is added to the development group.

I checked the scenario inventory mechanically. **All 55 named scenarios are present in the tasks.** The gaps concern behavior between those scenarios.

### I21. The runner integration fixture can test a different revision

**Place —** Plan E1, line 140.

A runner that installs a repository at a revision sees committed files at that revision. An implementation test referring to the current `HEAD` cannot see an uncommitted manifest or package changes.

**Example.** The required failing test continues to fail after adding the manifest locally because the runner is installing the preceding commit. A cached environment can conceal the opposite problem.

**Change.** Build a disposable fixture repository from the implementation under test and commit that snapshot inside the fixture. Pin the runner to its resulting revision and isolate the caches. Separately test the released form in CI.

## 5. Minor findings

### M1. Presentation options unnecessarily invalidate the build

**Place —** Design 5, line 71. Plan B2, line 123. `cmake_commands.py:81–85`, `output.py:90–93`.

`--verbose` and whether stdout is a terminal change `--log-level=NOTICE`. The complete command text therefore changes although B2 promises otherwise.

**Change.** Compare normalized configuration inputs. Exclude display options, job limits and runner-only environment differences that cannot affect configuration.

### M2. A suggested command can start another installation

**Place —** Design 8, line 97. `suggest.py:179–197`.

Another `devflow4qt` on `PATH` can be an older installation without the hook command. The existing `_start()` deliberately checks that the executable belongs to the same installation.

**Change.** Preserve that check. Ignore the runner's temporary `PATH` entry and use the runner environment's persistent Python when necessary. Test a different installed version as well as no installation.

## 6. What can be simpler

- Keep the current `format` implementation. Solve the separation of options and paths in the runner integration.
- Keep whole-repository Git comparisons, rename detection, the intersection of final line numbers and the special all-lines value. Give the patch parser one explicit contract.
- Keep `check`'s source discovery, settings validation, diagnostic eligibility, aggregation, progress and error handling. Add a source-aware predicate and a separate result for the hook.
- Remove the default `CMAKE_AUTOGEN_ORIGIN_DEPENDS=OFF` optimization until there is evidence that the project's dependency graph permits it.
- Remove Python regex matching as an authority for excluding headers.
- Keep one parent lock and one bounded retry controlled by the command. Avoid a second implementation of folder ownership.
- Keep the runner limitation of one ref and the decision to use the work tree. Neither needs reopening to address these findings.

## 7. Verification and limits

**Tried during this review**

- Read-only Git 2.43 queries against existing commits, merges, renames, deletions and file types.
- Compared the two proposed diff outputs across 218 first-parent commit pairs. After filtering the name records to `AMR`, all 1,976 corresponding paths agreed in order. This supports the ordinary case, but does not establish the proposed unrestricted pairing.
- Reproduced inter-hunk context, relative diff selection, redundant boundary ancestry and the link-to-file type change.
- Exercised GCC 13.3 and Clang 18.1.3 dependency generation through standard input, including missing includes, conditional includes, system headers and a missing binary PCH.
- Exercised LLVM header filtering with clang-tidy 18.1.3 and compared it with Python matching.
- Checked the scenario inventory, runner logs, requirements corrections and the separately available corrections to `check`.

**Reasoned through**

The remaining histories, cache changes, interrupted writes, simultaneous runs, target-generation failures, cross-target diagnostics and runner installation cases are design analysis. The supplied trials establish the specific projects and versions described in `facts.md`.

**Not performed**

I created no temporary repository because the instruction prohibited creating files or commits, including outside the worktree. I did not run builds, install programs, run hooks, inject faults or execute the project test suite. No files, commits or Git state were changed.
