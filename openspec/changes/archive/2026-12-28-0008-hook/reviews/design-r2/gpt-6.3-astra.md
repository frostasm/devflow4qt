---
reviewer: codex:gpt-6.3-astra:high
date: '2026-12-28'
commits: 1aad228799202a5f1db29e8c94fca852b533dda6
---

# Second design review of the hooks

**Verdict — revise before fixing the wave 1 interfaces.** The revised design still permits successful pushes that have missed findings. Reusing a build also introduces a risk to files outside it.

The references C1–C7 and I1–I21 below are to the first GPT review. S1–S21 refer to the first Sonnet review. I list only outstanding or partly resolved findings and new problems.

## Critical

### 1. A retained directory can lead writes outside the build
**Place —** Design 5 and 7, plan B1, `cmake.py:190–204`, `check_folders.py:186–205`. C7, S20.

`Held.look()` verifies the build folder itself. Its protection against links inside that folder comes from the removal procedure. Keeping the contents loses that protection.

**Example.** An earlier build leaves `.cmake/api/v1/query/client-devflow4qt` pointing outside the build. `request_model()` follows it and touches files there. More seriously, an old generated directory `gen` points outside the build. A subsequent configuration makes `gen/config.h` an output of a generator that overwrites it. The user's file is lost.

**Change.** Protect the file API directory as well as the clang-tidy copy. Refuse unsafe retained paths before configuring or generating through them. Where safe reuse cannot be established, empty the verified folder. Include these cases in the planted faults. Give B1 ownership of the necessary changes in `cmake.py`.

### 2. An accepted configuration can contain unfinished generated files
**Place —** Design 5, lines 73–78, plan B1/B2, `build.py:425–435,710–730`, `found.py:393–408`. I7, S10.

The new record transition protects emptying and configuring. `accept_folder()` still publishes `accepted` before the first generator runs.

**Example.** Run A successfully generates `bridge.h`. Run B changes a generator option, overwrites that header and is killed before Ninja records successful completion. Run C returns to A's option. The old successful command in Ninja's log can match again, while the surviving output contains B's definitions. A valid but incomplete header can hide the changed code.

**Change.** Keep ownership proof throughout, but publish reuse eligibility only after all prerequisite generation has finished successfully. Invalidate it before further generation. A normal finding need not invalidate a complete build. B1 must let the hook defer acceptance independently of ordinary `build`.

### 3. Removing the cache does not establish a current compilation database
**Place —** Design 5, lines 73–78, design 6, line 84, plan B2/C1. C4, S2.

The proposed removal leaves `compile_commands.json` from the previous configuration. Reading a nonempty database proves neither its origin nor its completeness.

**Example.** A project previously exported commands. It changes its targets and disables export inside `CMakeLists.txt`, overriding the command-line initial value. If the old database remains, a newly built source can be reported as having no command. The hook succeeds without examining it.

**Change.** Remove the old database safely before configuring. Require a newly produced, readable, nonempty database. Treat a missing or unusable database in a reused build as an eligible failure of the first attempt. Verify the effective generator too.

### 4. A compiler change can leave the old generator executable in use
**Place —** Design 5, lines 73–74, D07, requirement “Build that is used again”, `facts-2.md` part 9. C4.

The trials actually found retained objects of `gen_table` when the compiler behind the same link changed. This affects more than `moc_predefs.h`.

**Example.** A generator program uses `#ifdef __clang__` to select the definitions written into a header. The compiler link changes from GCC to Clang. CMake identifies Clang, but Ninja sees the same command, retains the generator executable, and the header selects the old code. Neither generation nor clang-tidy has to fail.

**Change.** Invalidate affected products when the effective compiler identity changes, including a replacement at the same path. Emptying on such a change is simpler. Include the Qt identity where a replacement at the same location can have the same effect.

### 5. The newest independent boundaries still hide a returning error
**Place —** Design 2, lines 49–51, D03, requirement “Lines of a push”, scenarios “Error that a merge brings back” and “Rebased branch”. I1.

**Example.** A contains an error. Remote `main` advances to F, which corrects it. Remote `topic` advances independently from A to T, changing another file. A merge M of T and F retains the error. F and T are independent boundaries. The comparison with T removes the erroneous line from the intersection.

The same happens after rebasing T onto F and adding a commit that reintroduces the error. The additional comparison with the old tip T removes the line again.

**Change.** Resolve the conflict between the intersection rule and the scenarios before A1 fixes its expected results. If returning errors must count, distinguish an old topic's own additions from lines merely inherited from its ancestor. Comparing with the entire old tree cannot make that distinction.

### 6. A later group can invalidate an earlier negative dependency answer
**Place —** Design 6, lines 85–87, plan C2. C5, S12.

**Example.** Only `a.h` changes. `a.cpp` conditionally includes `bridge.h` using `__has_include`. Another target, examined in the last group, generates that header into a shared include directory. `bridge.h` includes `a.h`. The first group sees no bridge. The last group makes it, but none of its own sources includes it.

The hook reports no includer. The next identical push can select `a.cpp` because the bridge now exists.

**Change.** Revalidate earlier negative answers after later generation before concluding absence. Revalidate the preferred groups too when a later group finds an includer. Apply the same rule to forgotten-header checks.

### 7. A successful compiler answer can describe different code from clang-tidy
**Place —** Design 4 and 6, plan `ask_includes()`. C5, I13.

**Example.** The build uses GCC. `a.cpp` includes `a.h` under `#ifdef __clang__`. GCC successfully reports no dependency on `a.h`. Clang sees it. A `.clang-tidy` with `ExtraArgs` defining a feature can cause the same discrepancy. An untracked header used only during analysis can escape the forgotten-file check too.

**Change.** Establish dependencies for the effective analysis configuration, including its preprocessing options. Where the compiler and analyzer can disagree, obtain an analyzer-side answer before excluding the header. Keep build dependencies for generation.

## Important

### 8. `-MG` conceals an incomplete dependency search
**Place —** Design 6, lines 85–87, plan C1. C5, I13, S3.

**Example.** A missing generated `bridge.h` would define `FEATURE`, which enables the inclusion of changed `a.h`. With `-M -MG`, both compilers I tried returned 0 and listed the missing bridge. Neither could discover what it would include or define. The planned `frozenset[Path]` has lost that distinction.

**Change.** Drop `-MG` now that generation precedes the question. Retain failures per entry until every candidate has been considered. A failed question for a source actually analyzed must also prevent a successful forgotten-header check.

### 9. A unity build hides the only includer of a changed header
**Place —** Design 6, line 84, plan C2, `analyzing.py:204–220`. I16, a different case from the rejected mixed-entry case.

**Example.** Only `a.h` changes. Its sole includer `a.cpp` is hidden in a target's unity source. The database contains the generated unity source, which is absent from the project's settings-bearing source inventory. No changed source triggers the proposed unity refusal.

**Change.** When a header remains unresolved, check whether eligible candidates were hidden in unity sources. Refuse an incomplete search with the existing unity advice.

### 10. Resolved paths lose the identity of untracked files
**Place —** Plan A1, lines 47–53, design 4, `sources.py:_settings_in()`. I4.

**Example.** An untracked `src/.clang-tidy` links to a tracked file named `settings/disabled`. Resolving the unknown paths erases the `.clang-tidy` name. The settings reader follows the link and can disable all checks. Conversely, an unrelated untracked link to a tracked source can make that source appear untracked.

**Change.** Preserve the repository-relative names and types returned by Git. Use resolved paths separately for matching compiler answers. Check settings by their actual directory entries.

### 11. The untracked-file inventory goes stale during the run
**Place —** Design 1 and 4, plan `Changed.unknown`, requirement “Files that are not in the commit”.

**Example.** A user creates `src/local.h` after step 3, before the compiler reads it. A changed source includes it. The original inventory lacks it, and the final `status --untracked-files=no` cannot report it.

**Change.** Obtain a fresh inventory when checking the files actually used, and check it again at completion. Preserve the build exclusions. Pass a way to refresh the inventory across the A1/C2 boundary.

### 12. A manual run without a base cannot use the committed inventory
**Place —** Design 2–3, lines 52, 58–61, plan A1. I3.

**Example.** Before the first commit, `a.cpp` is staged and contains a finding. It is absent from `ls-files --others`, and there is no tree for `ls-tree`. With an existing unpushed root commit, a newly staged source is likewise absent from that commit's tree.

**Change.** In this mode enumerate cached and untracked names, then examine the actual regular files on disk. Exclude empty files, links and removed files. For a pushed tree, obtain sizes too, since a mode alone cannot distinguish an empty file.

### 13. The copied index still depends on a Git setting
**Place —** Design 3, line 58, plan A1, `facts-2.md` part 6. C3, I2, S1.

**Example.** With `diff.autoRefreshIndex=false`, a touched but unchanged file can produce a raw record without a patch. Copying the index preserves the setting. The count check then refuses an otherwise clean manual run repeatedly.

**Change.** Force `-c diff.autoRefreshIndex=true` for the diff against the private index. Also account for split indexes in the promise of no repository writes. Git documents that reading a split index refreshes the shared index's modification time.

### 14. The split through `carry_out()` cannot preserve its callers as specified
**Place —** Plan B1, lines 73–77, `build.py:402–454`, `testing.py:226–240`. I18, S14.

**Example.** Ordinary `build` gives no targets and must build the default target. The new `build_targets()` does nothing for that argument. It also lacks the step variables, the `Ready` value and the callbacks that testing and `check` use.

**Change.** Extract configuration and the construction of the build command. Keep the existing step lifecycle in `carry_out()`. Give the hook a separate operation for explicit targets with the empty-list guard.

### 15. A valid build program for the old generator can survive the override
**Place —** Design 5, line 72, plan B1, `cmake_commands.py:258–276`. I9.

**Example.** The preset selects Unix Makefiles and sets `CMAKE_MAKE_PROGRAM=/usr/bin/make`. The current selection code keeps an executable that exists. Forcing the generator alone can leave Ninja paired with Make on both attempts.

**Change.** Override the build program together with the generator before computing the plan. Use the same effective Ninja for configuring, querying and building.

### 16. The subproject scenario still permits an option-shaped filename
**Place —** Hook specification line 15, design 8, lines 102–103, `cli.py:392–407`. C1.

**Example.** The scenario gives `args: [--project, app]`. A project's `args` replaces the manifest defaults. A staged `--project=other.cpp` can therefore override the intended project and leave no file argument.

**Change.** Use `args: [--project, app, --]` for the format hook in the scenario as well as in the help. Keep the push hook's arguments separate.

## What to change first

| Wave | First changes |
|---|---|
| A1 | Resolve the history conflict, preserve Git names alongside resolved paths, handle the manual inventory and force the private-index setting. |
| B1 | Protect retained writes, separate ownership from completed generation, preserve the current build lifecycle and force the Ninja executable. |
| C1 | Remove `-MG`, retain dependency failures, allow the effective analysis configuration in the dependency interface, and prefer the database's `output` field for object identity. |

## What can go

- The `-MG` option and the resulting need to interpret missing-file tokens as dependencies.
- The obligation for ordinary `carry_out()` to use the hook's explicit-target operation.
- A second implementation of settings discovery or diagnostic aggregation. The proposed extraction from `analyzing.py` is sufficient.

## Verification and limits

I started at **04:29:17 UTC**. I read the project rules, specifications, design, decisions, plan, verdicts, earlier findings, corrections, trial reports and relevant implementation.

I ran read-only Git comparisons on 241 parent-to-commit pairs. All 2,192 records matched their patch sections in order, including 151 renames. A separate link-to-file comparison produced one type-change record and two patches. I found no further pairing defect.

I tried boundary reduction on existing history, dependency questions with GCC 13.3 and Clang 18, and Ninja 1.11.1 queries using input from a pipe. Ninja also returned status 0 with a warning when a dynamic dependency file was missing.

The new histories, interrupted builds, retained links, CMake reconfiguration sequences, runner configurations and complete header searches were reasoned through. I created no repository or build, ran no hooks or project tests, and changed no files or Git state.
