---
reviewer: codex:gpt-6.3-astra:high
date: '2026-12-28'
commits: 431c029582c24a9d364f01cf730c3c7f975dd953
---

# Second requirements review of 0008-hook

**Recommendation — revise before approval.** The rewrite resolves much of the first review. The remaining problems concern which lines count, whether the checked files represent the pushed commit, and whether a reused build still represents the requested configuration.

I found **5 critical, 11 important and 4 minor findings**.

Reviewed commit `431c029`. References such as `hook:41` are to `openspec/changes/0008-hook/specs/hook/spec.md`. `check` refers to change 0007.

For outstanding first-review findings, **G** means `gpt-6.3-astra` and **S** means `claude-sonnet-5-6`. I name only unresolved or partly resolved findings. Examples are reasoned through unless explicitly identified as tried.

## Critical

### C1. Every earlier commit is the wrong comparison

**Place** — `hook:40–65`, D03. Outstanding G I2.

**Problem.** The rewrite says “against every commit that a remote had before”. The trials established a comparison against the **boundaries** of the new history. These give different answers. Comparing with every earlier commit can exclude a newly introduced error because similar code existed years ago.

**Example.** A remote branch once contained `return *p;`. Somebody corrected it, pushed the correction and subsequently reintroduced the erroneous line. The line is new against the current remote boundary, but absent from the additions against the older commit.

**Tried.** I found this difference in the actual repository. Comparing `431c029` with `origin/main` identifies line 14 of `docs/project-interface.md` as added. Comparing it with the older `bb65dc9` does not. The same distinction applies to source code.

**Proposed text**

> The hook SHALL consider the commits reachable from the selected tip that are unreachable from any locally known remote-tracking branch. A line in the tip counts when Git reports it as added against every parent at the boundary between this new history and the known history.
>
> When there is no new commit, no line counts. When there are new commits and no boundary, all lines count. A recognized rename alone adds no lines.

Keep D03's choice of all remotes. Add a scenario for reintroducing a previously corrected line.

### C2. A first push can supply no commit ID at all

**Place** — `hook:7–16, 82–91, 173–178`, D10. Outstanding G C1, G I14, S m2.

**Problem.** “Take the pushed commit from prek or pre-commit” assumes information that a runner may not supply. An absent `FROM_REF` can also mean an absent `TO_REF`. Falling back to `HEAD` can check another branch.

**Example.** With `main` checked out, `git push newremote topic` publishes a history previously unknown to that remote. The runner supplies the local ref but no revision IDs. The hook checks `main` and reports success for `topic`.

**Tried.** I exercised the installed pre-commit 4.5.1 `_pre_push_ns` with simulated input and read-only Git queries. The new destination produced `all_files=True`, the local branch name and **neither** revision ID. The supplied 4.6.2 trials establish the missing starting revision and the one-ref limitation.

**Proposed text**

> The push hook SHALL run once for the ref selected by the runner, independently of the file names the runner supplies. It SHALL use the supplied local object ID, or resolve the supplied local ref when there is no ID. It SHALL resolve an annotated tag to its commit.
>
> When a push is indicated but its commit cannot be established, the hook SHALL end with 1 and explain which information is missing. It SHALL never substitute the checked-out branch for another ref.

Specify that the reported result covers the resolved commit. Test first pushes, pushes by URL and pushes of an unchecked-out branch with both runners.

### C3. A settings file can disable the very check that would refuse it

**Place** — `hook:68, 83, 94`, D02. Outstanding G C3, G I6, S I8.

**Problem.** The order is still ambiguous. The no-settings rule requires success when no check is switched on. The forgotten-file rule requires refusal when an untracked settings file was used.

**Example.** A committed `.clang-tidy` enables checks. An untracked `src/.clang-tidy` contains `Checks: '-*'`. The pushed source has an error. One interpretation returns 0 before examining whether the settings belong to the commit.

An equivalent problem exists for a staged change that disables checks without removing the file.

**Proposed text**

> After finding added lines, the hook SHALL establish agreement with the pushed commit before using work-tree settings to decide that analysis is unnecessary.
>
> An untracked, non-ignored settings file that affects the choice or the settings of analysis SHALL lead to 1, also when it disables all checks. Only after these checks may the hook report a successful skip.

Add separate scenarios for staged disabling, untracked disabling and committed disabling.

### C4. The definition of an eligible source still allows a completely unchecked push

**Place** — `hook:3, 119–145, 163`, D05–D08. Outstanding G I8, S I12.

**Problem.** `check:165–166` considers sources that the build compiled. Its design at line 89 and `compile_commands.py:60–100` require an existing object file. The hook deliberately avoids compiling those sources.

In addition, setting `CMAKE_UNITY_BUILD=OFF` does not prevent a project from enabling the target property itself. A project can also suppress compilation commands for individual targets.

**Example.** On a fresh clone, CMake exports a correct command for `src/a.cpp`. No object exists. Applying `check`'s eligibility rule leaves the source out and permits the push. A subsequent run might give a different answer because a generator happened to compile that source.

**Proposed text**

> For the hook, a source belongs to the selected build when the current configuration supplies its compilation command. Its object file need not exist.
>
> A source demonstrably excluded from this build SHALL be named and left out. Missing or unusable compilation information, or a unity build that hides a required source, SHALL lead to 1 with the reason and a remedy.

The fresh-build scenario should require analysis of an ordinary source without its object. Add another scenario with a project that forces unity compilation.

### C5. Manual options can silently change later pushes

**Place** — `hook:131–141`, D07, D13, `check:298–331`, `build:103–144`.

**Problem.** The combination of the newly accepted manual options and persistent build folder introduces a new problem. `check` starts with an empty cache. `build` deliberately retains `-D` values. The hook refers to both behaviours without choosing between them.

**Example.**

1. An agent runs `devflow4qt hook pre-push -DWITH_GUI=OFF`.
2. It commits an erroneous change to a GUI source.
3. `git push` runs without that option.
4. CMake retains `WITH_GUI=OFF`. The source is left out under D06.

The Qt and compiler have not changed. The hook can keep passing on that computer while checking a different build from the project's default.

**Proposed text**

> Each invocation SHALL use the configuration requested by this invocation, with the defaults and preset of `check`. Options of an earlier manual invocation SHALL NOT silently affect a later push. When the retained configuration is incompatible, the hook SHALL safely configure anew or refuse with an explanation and a usable recovery.

Add a manual-then-push scenario in which an option removes a target.

This concerns the effective configuration, independently of the accepted limitation concerning leftover generated headers in D07.

## Important

### I1. The rebase promise still lacks its necessary qualification

**Place** — `hook:41, 51–53`, D03. Outstanding G I2.

**Problem.** After a rebase the previous branch tip is normally outside the ancestry of the new tip. A boundary comparison alone includes replayed changes. The runners can give different starting revisions, as the supplied trials show.

**Example.** The old topic introduced line 5, the new `main` introduced line 20, and the rebased topic then introduces line 10. Comparing with the boundary alone selects 5 and 10. Comparing with the previous destination tip too leaves 10. Without that tip the promised answer is unavailable.

**Proposed text**

> For a rewritten branch, the hook SHALL additionally compare with the previous destination tip when that tip is known locally. When it is unavailable, replayed lines can count, and the output SHALL say so. A conflict resolution counts when it adds lines absent from the compared versions.

Limit the current rebase scenario to a known previous tip and an unchanged replay. Add a conflict-resolution scenario.

### I2. Shallow history, missing objects and binary diffs need separate answers

**Place** — `hook:41, 59–68, 162–171`. Outstanding G I12, S I18, S m5.

**Problem.** A shallow root can be a valid end of the available history. An unreadable object is a failed comparison. A binary diff can report a changed file without reporting any lines. Treating all three as an empty diff gives incorrect success.

**Example.** A shallow clone has no reachable remote boundary, or a partial clone lacks the old blob of `a.cpp`. Separately, `.gitattributes` sets `-diff` for this file.

**Tried.** Git 2.43 reported only `Binary files … differ` for an existing text-file comparison with a deliberately small `core.bigFileThreshold`. Explicit text mode produced ten hunks. The installed Git documentation confirms the corresponding effect of `-diff`.

**Proposed text**

> The hook SHALL use the available local history without fetching missing objects. A shallow end with no known boundary counts like a first push, and the output SHALL explain this.
>
> Failure to read a required object or determine the added lines SHALL lead to 1, naming the file or missing history and what to obtain. A changed source for which Git reports no textual comparison SHALL never be taken as proof that no line changed.

A conservative alternative for an unreadable *comparison* is to check all readable lines of the affected file and announce that choice.

### I3. Manual comparison needs a definition of the final work tree

**Place** — `hook:41, 83–94, 174–186`, D12. Outstanding S I6, S m2.

**Problem.** The manual command promises uncommitted lines but does not define its comparison when `HEAD` is already published, when there is no commit, or when the index differs from both disk and `HEAD`.

**Example.** `HEAD` equals `origin/main`. An agent stages a faulty edit, corrects it on disk and runs the hook. The checked content must be the correction. A new untracked `a.cpp` has no ordinary Git diff at all.

**Proposed text**

> By hand, the hook SHALL treat the files on disk as the final state after `HEAD`. When `HEAD` is already known to a remote, it SHALL compare these files with `HEAD`. Otherwise it SHALL use the comparisons of the new history.
>
> New non-ignored source files count with all their lines. Without a commit or a known remote history all eligible lines count. A detached `HEAD` is a commit like any other. The refusal for differences from the pushed commit applies only to a push.

Specify that a runner invoked manually without push metadata uses manual mode on the files visible to it. It must read no standard input.

### I4. The work-tree test needs an observable beginning and end

**Place** — `hook:82–106`. Outstanding G I5, S I9.

**Problem.** “Differs … staged or not” does not explicitly require independent agreement of the index and disk. The final test names only tracked files. The scenario promises detection of every change during the run, including one made and undone between observations.

**Example.** A staged edit is restored on disk without changing the index. Alternatively, a user switches `HEAD` to another commit with the same project files during analysis, or changes a submodule's checked-out revision.

**Proposed text**

> Immediately before analysis and before reporting success, the checked-out commit, index, tracked project files and required submodule revisions SHALL agree with the selected commit. A detected difference or an unsuccessful comparison SHALL lead to 1.
>
> The hook SHALL report differences visible at either observation. It cannot guarantee detection of changes made and undone between them.

Also define an uninitialized required submodule. Give `git submodule update --init --recursive` as appropriate advice. A missing file in a sparse checkout must not silently become an excluded source.

### I5. Inputs above a selected project escape both protections

**Place** — `hook:14–16, 83, 94`, `check:20`, `docs/project-interface.md:52`. Outstanding G I6, S I15.

**Problem.** The cleanliness rules stop at the project folder. Analyzer settings and workspace lock files can legitimately be above it.

**Example.** A repository has `app/`, `tool/` and a shared `.clang-tidy` at its root. A staged edit to the root settings disables a check. `hook pre-push --project app` sees a clean `app/` and analyzes with the uncommitted settings.

**Proposed text**

> The comparison SHALL also cover repository files outside the selected project that determine this run's settings or program versions, including applicable ancestor settings and the workspace lock file. Unrelated changes in another project SHALL not refuse this run.

Add this case to the existing two-project scenario.

### I6. The forgotten-file rule can refuse its own generated inputs

**Place** — `hook:94–98, 132–145`, D02. Outstanding S I8.

**Problem.** The draft has lost the first review's explicit exception for `build/pre-push`. `.gitignore` is recommended, not required.

**Example.** A project has no `.gitignore`. The hook generates `build/pre-push/…/ui_form.h` and reads it. This is an untracked, non-ignored header in the project. The forgotten-header rule requires refusal and potentially tells the developer to commit generated code.

“Has used” is also unlimited. An arbitrary CMake script can read files the tool cannot enumerate.

**Proposed text**

> The forgotten-file rule applies to selected project sources, their identified header dependencies and the settings that determine analysis. Files supplied by the hook's own build are excluded. A detected forgotten input SHALL lead to 1 with its path.
>
> The help SHALL explain that ignored inputs and other files read by project programs can affect a local result.

Make the generated-header scenario work without `.gitignore`. Require no `.gitignore` as an additional condition for using the hook.

### I7. An incomplete header search can pass as a successful exclusion

**Place** — `hook:119–129, 132`, D05–D06. Outstanding G I7–I8, S I13.

**Problem.** Finding no includer after a successful search differs from failing to determine the includers. A source with disabled settings or an excluding `HeaderFilterRegex` may also be chosen ahead of a usable one.

**Example.** `a.cpp` includes generated `bridge.h`, which includes changed `public.h`. Before generation a dependency scan sees only the missing `bridge.h`. The hook reports that nobody includes `public.h`.

**Tried.** GCC's dependency query with `-MM -MG` returned 0 and named a missing header. Without `-MG` it failed. The successful query cannot establish what the missing header includes.

**Proposed text**

> The hook SHALL choose a repeatable eligible source whose settings permit analysis of the header, preferring one already selected. It SHALL say through which source the header was examined.
>
> A completed search with no eligible includer permits a named skip. An incomplete search that prevents this determination SHALL lead to 1 with the reason.

Distinguish “no includer”, “excluded by settings” and “could not determine” in output.

### I8. The generation promise is still stronger than the evidence

**Place** — `proposal:11`, `hook:132, 143–145`, D07. Outstanding G I9.

**Problem.** A Ninja prerequisite can generate files for a whole target. It can build libraries as well as the generator program. CMake's automatic generation can inherit further dependencies.

**Example.** In supplied trial 6, making prerequisites for `app` required 12 compilations and two links. A target with two forms can generate both when only one related source changed.

**Proposed text**

> The hook SHALL request the prerequisites of the sources selected for analysis. This may generate files shared by a target and compile programs and libraries needed for generation. It SHALL avoid requesting a full project build solely for analysis.

Keep the no-compilation expectation for the particular `uic` sample where no other prerequisite requires compilation.

### I9. Reuse needs rules for a changed or unusable build folder

**Place** — `hook:133–141, 152–160`, `check:240–296`. Outstanding G C2, G I11.

**Problem.** The rule imports the folder requirements of `check`, including starting empty, while requiring reuse. “Nothing … that the run needs” literally includes cached build inputs the hook intends to reuse. The draft does not settle an interrupted or moved build.

**Example.** A project is moved after a successful push. The retained `CMakeCache.txt` names the old path. CMake refuses configuration. Qt and compiler are unchanged, so repeated pushes encounter the same cache.

**Read.** CMake documents that `CC` and `CXX` normally select the compiler only on first configuration. Reconfiguring an existing folder cannot by itself establish the compiler a new invocation requested.

**Proposed text**

> The ownership, link, mount, Git and locking protections of `check` SHALL apply before reuse or emptying. Its requirement to begin empty does not apply to compatible reuse. The protection of required inputs applies before emptying.
>
> A moved, interrupted or incompatible build SHALL be safely re-established when ownership permits, otherwise the hook SHALL name the reason and a recovery that preserves the user's files.

Define compiler changes by the selected compiler, and Qt changes by `build`'s existing identity rule. Retain the lock until the last process using the folder has ended.

The help must warn that rebuilding removes everything in the folder, including edits to fetched dependencies.

### I10. Several failure statuses still depend on interpretation

**Place** — `hook:68, 149, 163–171, 196–200`, ADR-0002. Outstanding G I12, G M2, S I18.

**Problem.** The abbreviated rule “3 when something is missing” is broader than `build:224–252`. Git can fail before the hook knows whether there are lines to check.

**Example.** CMake finds Qt but lacks a requested module. `build` returns 1. The hook's wording also permits 3. An invalid analyzer configuration discovered after configuration cannot have status 2 under ADR-0002.

**Proposed text**

> The statuses of `cli`, `build` and `check` SHALL apply to corresponding failures, including their distinctions about Qt. In addition, the following rules apply to the hook.

| Condition | Status | Required advice |
|---|---:|---|
| Manual run outside a Git repository | 2 | Select a project in a repository |
| Git missing | 3 | Install Git |
| Git refuses the repository or cannot establish the comparison | 1 | Show the failure and the remedy |
| Invalid settings found before building | 2 | Name the settings and correction |
| Invalid settings discovered during generation or analysis | 1 | Show the failing operation |
| Installation failure, timeout or incomplete analysis | 1 | Name the program and recovery |
| Known unsafe build folder, including a dry run | 2 | Preserve it and explain what to move |
| Dry run predicts an ordinary work-tree refusal | 0 | Explain what a real run would refuse |

The statuses belong to `devflow4qt`. Git and the runners can return different statuses.

### I11. The suggested recovery may exist only inside the runner

**Place** — `hook:109, 147–149, 180–182, 203`, `cli:175–182`, D13. Outstanding S I3, G I11.

**Problem.** The project may take the hooks without installing the command itself. The runner can put its own environment first in `PATH`.

**Example.** A fresh clone has a suitable Qt in `~/Qt`. The hook offers `devflow4qt build --qt-path …`. In the developer's shell the command is unavailable. A manual `hook pre-push --qt-path …` can also succeed without establishing the Qt for the next actual push.

**Read.** The installed pre-commit Python environment modifies `PATH`. `suggest.py:179–197` can consequently select the bare command name.

**Proposed text**

> Commands offered by a runner invocation SHALL be usable from the repository in the user's shell, including a project that has installed only the hooks. They SHALL preserve project selection and applicable options.
>
> The hook SHALL distinguish a manual choice for this invocation from establishing the Qt of the daily build for later pushes.

Use `check`'s actual Qt precedence, including a `dev` preset with another folder. State the remedy when that daily build retains a Qt that has been removed.

## Minor

### M1. The formatter still needs a contract for passing paths

**Place** — `hook:14–23`, D09, `format:53–67`. Outstanding G I14.

A staged file named `-draft.cpp` can be parsed as an option. Putting `--` in the manifest entry before runner-supplied `args` can instead turn `--project app` into paths. An empty list must never select the whole project.

**Proposed text**

> The formatter SHALL receive only the selected staged paths, interpreted as paths even when they begin with a dash. Project options SHALL retain their meaning. An empty selection changes nothing. A formatter failure or a change of the files refuses the commit.

Test these cases through both runners.

### M2. The scenarios confuse findings with errors

**Place** — `hook:28–34, 111–125`, `check:208–218`. Outstanding S I13.

With `WarningsAsErrors: 'bugprone-*'`, a `modernize-*` finding on a changed line is reported and permits the push. Several scenarios currently require refusal whenever clang-tidy finds something.

**Proposed text**

> In scenarios expecting refusal for a finding, the finding counts as an error under the settings of the selected source. A finding that counts only as a warning SHALL be shown and permit the push.

Add a scenario with one such warning. A compiler error anywhere remains a separate failure.

### M3. The last line promises too much information

**Place** — `hook:121, 174, 189–193, 203`, `cli:164–168`. Outstanding G M1.

A first push can exclude hundreds of files. An early Git failure may leave the commit and the file count unknown. Listing every omission on the last line conflicts with a short, actionable failure report.

Also, `check clang-tidy` does not “look at everything”. It excludes sources outside the chosen build, disabled settings and unsupported modules.

**Proposed text**

> The last line SHALL identify the known scope, the number of changed files analyzed and left out, and the outcome. Earlier notices SHALL give names and reasons, using the limits of `check`. On failure the last line follows `cli`.
>
> The help SHALL say that `check clang-tidy` checks all eligible sources of its build without the hook's restriction to changed lines.

### M4. Two help claims need qualification

**Place** — `hook:203–204`, D09–D10. Outstanding part of S C3, S m8.

The installed pre-commit 4.5.1 source uses `stash = not args.all_files and not args.files`. Its first-push path selects `all_files`. A blanket promise that runners always set unstaged edits aside is therefore unreliable across invocations and versions.

An editor can also start a push with a `PATH` that lacks an installed uv.

**Proposed text**

> The help SHALL say that a runner can temporarily set unstaged changes aside. Users should avoid editing tracked files until it finishes, because restoring those changes can discard concurrent edits.
>
> When uv cannot be found, the message SHALL say that uv is unavailable in the hook's `PATH`.

The first sentence completes the help portion accepted in the verdicts. No change to the runner architecture is needed.

## What I would remove from the first version

| Remove or shorten | Keep instead |
|---|---|
| The unrestricted historical comparison | Boundary comparisons and the known previous destination tip |
| The unconditional promise about replayed lines | A qualified rebase scenario with known history |
| “Only the files that the sources need” | Request prerequisites and explain target-wide generation |
| The unconditional promise to observe changes during a run | Agreement at two defined observations |
| Every omitted filename on the last line | Counts and bounded notices |
| A separate general dry-run contract | `cli` and `check`, plus the candidate files and predicted work-tree refusal |
| “The same source each time” without qualification | A repeatable choice among eligible sources for the same inputs |
| “`check clang-tidy` looks at everything” | Its actual analysis scope |

I would retain manual invocation, one eligible includer per header, the all-remotes decision, incremental builds and the two-runner integration. They are useful daily behaviours. I would also keep refusal when a required comparison or analysis cannot be completed.

## Evidence and limits

- Recorded the start with `date -u` at **03:00:57 UTC**, 28 December 2026.
- Read the repository instructions, development guide, requested documentation, specifications, both first-review reports, their verdicts and the supplied trial report.
- Inspected the existing implementations of source selection, compilation commands, analyzer settings, Qt selection, folder protection and suggested commands.
- Ran read-only Git history and diff comparisons. This included distinguishing no new history from history without a boundary, testing a merge with two boundaries and comparing additions against earlier ancestors.
- Exercised the installed pre-commit 4.5.1 ref-selection function with simulated input. The supplied trials remain the evidence for prek 0.5.7 and pre-commit 4.6.2.
- Ran GCC dependency-only queries through standard input. Read the installed CMake and Git documentation.
- Reasoned through the proposed hook behaviour, including actual pushes, installations, manual corrections, submodules, shallow and partial clones, Qt changes, cache reuse and interrupted builds. I did not run those operations or the proposed hooks.

The review is complete within the time limit. **No files, commits or Git state were changed.**
