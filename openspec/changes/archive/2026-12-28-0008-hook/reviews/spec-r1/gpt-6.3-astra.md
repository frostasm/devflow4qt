---
reviewer: codex:gpt-6.3-astra:high
date: '2026-12-28'
commits: 4e65bdef0bdb52c893da2f146b335c51217174b7
---

# Requirements review of 0008-hook

**Recommendation — revise before approval.** I agree with the owner's scope and with most of the proposed decisions. The main problems are what a successful push check actually guarantees, how the hook protects the user's files, and what an agent is told to do after a refusal.

I found **4 critical, 14 important and 3 minor findings**. I would resolve the critical and important ones before writing the design.

The review covers `proposal.md`, `specs/hook/spec.md` and `decisions.md` under `openspec/changes/0008-hook/`. Below, `hook:84` means line 84 of that specification. References to `check` are to the requirements of change 0007.

## 1. What a user would experience

This is my reading of the current draft, including places where two reasonable implementations could behave differently.

| Daily case | What would happen or surprise the user |
|---|---|
| First push after cloning, without `build/dev` | D08 suggests that the hook needs `build/dev`. `check` actually falls back to the Qt of a new build. The hook should work without a previous build. |
| Only a new Qt in `~/Qt` | CMake normally does not find it. The push can fail with 3, and the usual advice to use `--qt-path` leads to an option D08 excludes. |
| Staged changes | An unrelated staged change can refuse a push, even one outside the project. The order between this rule and the no-work rule is unclear. |
| Unstaged changes | The runners can put them aside temporarily. A manual invocation sees them and can refuse the same commit. |
| Forgotten new file | A source can include an untracked header and pass locally. The pushed commit can fail in a fresh clone. |
| Another branch | The refusal is reasonable when analysis is due. A branch pointing at the same commit should work. |
| Two branches | A runner can report `Passed` after examining just one ref. The other branch can contain errors. A direct Git hook has different information. |
| Tag | A tag on an already known commit can start no runner hook. An annotated tag of a new commit needs to be resolved to its commit. |
| Rebase and `--force-with-lease` | The two runners can supply different starting points. A conflict resolution during the rebase can introduce new lines outside the last commit. |
| Merge of `main` | Comparing only the destination branch with the tip can charge the user for other people's changes. D02 is right to avoid this. |
| Linked worktree | The hook needs the project, Git information and builds of that worktree. The installed hooks can be shared with other worktrees. |
| One or two projects below the repository root | Git starts at the repository root. Automatic project discovery searches upwards. The draft does not say enough about selecting and isolating these projects. |
| Submodules and Git LFS | The hook can analyze local content that differs from what another checkout receives. A general instruction to bypass the push hook can also bypass LFS. |
| Only `CMakeLists.txt`, `.clang-tidy` or `.ui` changed | No C or C++ line was added. The hook should say that analysis was skipped. The current CMake-error scenario suggests otherwise. |
| Header included by fifty sources | The result can depend on which source was chosen. Configuration, macros and enabled checks can differ between those sources. |
| First push of a large old project | Every line can count. The supplied prototype already took 138 seconds for 23 sources. The push can refuse longstanding findings. |
| Agent gets a refusal | Several scenarios teach the agent to bypass the hook. This can be the easiest command to copy even when the problem is straightforward to fix. |
| Push from an editor | The editor can have a different `PATH`, and the runner can buffer progress until the hook ends. |
| Ctrl-C | `cli` supplies the general termination rule. The hook still needs a promise about reuse of its interrupted build and a second invocation. |

## 2. Critical findings

### C1. A successful runner invocation can conceal an unchecked branch

**Place** — `hook:29–35, 140–150, 156–161, 170–175`, D09, `proposal:11`.

**Problem.** The principal promise concerns the lines of a push. The supplied trials establish that both runners can expose only one ref. D09 confines the warning to help. A user who sees the successful output has no reason to suspect that another branch was omitted.

**Example.** `git push origin a b` updates two branches. The runner supplies `a`, which is clean. Branch `b` introduces an error. The runner says `Passed`.

The hook cannot discover the missing second ref from the information the runner supplies. It can always qualify its result.

**Proposed text**

> Under prek or pre-commit the hook SHALL report the ref and commit that it received. Its result SHALL say that it covers only this ref and that other refs of the same push are unknown to it. The help SHALL advise pushing branches separately when each must be checked.
>
> Started directly by Git, the hook SHALL account for every ref it receives. If any ref that requires analysis cannot be checked, it SHALL refuse the push and name that ref and the reason.

Add a runner scenario with two branches, and a direct-hook scenario where the unchecked-out branch needs analysis. For the latter, the expected status is 1.

The current direct-hook scenario only promises that the output is “about both branches”. It does not settle whether the push succeeds.

### C2. There is insufficient protection for `build/pre-push`

**Place** — `hook:30–31, 109–127`, `docs/project-interface.md:122–135`, D06.

**Problem.** “Only a folder that the hook of this project has made” is necessary but insufficient. A folder that the hook once made can subsequently contain tracked files, a mount, a link to another place, or a toolchain needed by the current run.

The scenario for somebody else's files also has a different meaning from proving ownership of the folder. Establishing who made every file inside an existing CMake build is generally impossible.

`check:240–296` already provides a substantially better contract.

**Example.** After a successful push, a developer adds a tracked fixture under `build/pre-push`, or replaces the folder with a link. Changing Qt triggers automatic emptying.

**Proposed text**

> Before using or emptying an existing `build/pre-push`, the hook SHALL establish that it belongs to a hook run of this project. The protections of `check` for links, mounted folders, files known to Git, paths needed by the run and an uncertain answer from Git SHALL apply here too.
>
> A folder that fails these protections SHALL remain unchanged. The exit status and advice SHALL be those of the corresponding refusal of `check`.
>
> The help SHALL say that a rebuild can remove everything in this folder, including local changes to fetched dependencies.

Add scenarios for a link, a tracked file added after the first run, and two worktrees sharing `build` through a link.

Apply the ownership rule to ordinary reuse too. Configuring in another project's folder can damage it without emptying it first.

### C3. The work-tree check can be defeated by the order of the tests

**Place** — `hook:68–96`, D01, D03.

**Problem.** The requirement for doing nothing and the requirement for refusing a different work tree are both unconditional. The former can cause the latter to be skipped.

**Example.** A pushed commit contains `.clang-tidy` and a new erroneous C++ line. The user has staged removal of `.clang-tidy` for the next commit. Looking for settings on disk first can produce a successful skip.

The same problem arises when pushing `topic` from `main` if the settings exist only on `topic`.

**Proposed text**

> After validating the invocation, the hook SHALL first determine from Git whether the selected project has added C or C++ lines. If it has none, the hook SHALL report that there is nothing to analyze and end with 0.
>
> Otherwise, before using settings or sources from the work tree, the hook SHALL establish that the pushed commit is checked out and that the tracked inputs agree with it. A difference SHALL lead to 1, with the affected path and advice. An inability to establish this agreement SHALL also refuse the push.
>
> Only after this comparison may missing or disabled settings in the work tree lead to a successful skip.

If an inexpensive check of the committed settings can establish that analysis is disabled, that could be an additional early exit. The decision must never depend solely on settings from the wrong checkout.

### C4. The prescribed recovery can bypass other checks and Git LFS

**Place** — `hook:88, 92, 130, 171`, D03.

**Problem.** `git push --no-verify` bypasses the entire Git pre-push hook. It can bypass other checks selected by the project and the upload of Git LFS objects. It also discards the original destination and refspec when copied literally.

This conflicts with the owner's decision that the project chooses its hooks and with the priority of protecting the user's work. It is particularly poor advice for an autonomous agent.

**Example.** A push containing a large LFS-managed file is refused because Qt is missing. The agent follows the last line. Git can publish a commit containing an LFS pointer without the corresponding object having been uploaded through the pre-push hook.

**Proposed text**

> On refusal the hook SHALL name the cause and a way to correct it. It SHALL NOT offer a command that bypasses the checks of the repository.
>
> The help MAY explain how a user can deliberately skip this hook with the runner, and SHALL explain that Git's `--no-verify` bypasses the whole pre-push hook, including other checks and any Git LFS upload performed there.

Remove the mandatory references to `--no-verify` from all refusal scenarios. A user who chooses to override a hook can consult help.

## 3. Important findings

### I1. “What the remote has” is more than the hook can know

**Place** — `hook:45–66, 140–154`, D02, D10.

**Problem.** The hook must ask no remote. Local remote-tracking refs can be missing, stale or restricted by fetch configuration. Git supplies an old object name for an updated ref, but that object can be absent locally. A runner can supply a different starting point.

**Example.** A user has fetched another person's branch. It was subsequently deleted remotely. The local tracking ref still contains the commit being pushed. The hook concludes that the remote already has it.

A push by URL creates another ambiguity. Looking at all configured remotes can exclude changes that the destination has never received.

**Proposed text**

> The comparison SHALL use the locally known history of the destination remote, including the old destination commit when it is supplied and available. The hook SHALL name the destination and say that it uses local information.
>
> A ref of another remote SHALL NOT by itself exclude a line from the comparison. When there is no usable history of the destination, the hook SHALL count all lines and say why. If required objects cannot be read, it SHALL end with 1 and say what history to obtain before retrying.
>
> The hook SHALL NOT fetch objects or update remote-tracking refs.

This also needs a scenario for a shallow or partial clone. A missing comparison object must never silently become “nothing to check”.

### I2. The definition of a changed line is incomplete

**Place** — `hook:45–66`, D02.

**Problem.** The specification speaks of new commits, while clang-tidy examines files at the tip. Those are different sets of changes. The rebase scenario also promises too much.

I independently reproduced the following comparisons with Git 2.43 using in-memory inputs.

| Tip compared with | Unchanged replay of the old topic | Replay with a new conflict resolution |
|---|---|---|
| New `main` | 5, 10 | 5, 10 |
| Old destination tip | 10, 20 | 5, 10, 20 |
| Lines added against both | **10** | **5, 10** |

Line 5 in the second case deserves analysis even though the last commit only added line 10.

**Proposed text**

> Only lines present in the pushed tip SHALL count. A line counts when Git reports it as added against every boundary of the new history and, for a rewritten branch, against the known previous destination tip. A line removed again before the tip does not count.
>
> With no new commits no lines count. With new history and no comparison commit all lines count. A rename alone adds no lines when Git recognizes it as a rename.
>
> A conflict resolution counts to the extent that it introduces lines absent from the compared versions.

Replace “only the lines of this commit” in the rebase scenario with a condition that the replay introduced no other changes. Add change-and-revert and rename-with-one-edit scenarios.

Keep the details of Git commands in the design.

### I3. A finding on a changed line has two possible meanings

**Place** — `hook:29–43, 98–103`, `check:188–218`.

**Problem.** The supplied clang-tidy trials show that a note on a changed line can expose a finding whose principal diagnostic is on an old line. They also show that a compiler error escapes a line filter.

The specification should choose which diagnostic location counts. Neither the exit status of clang-tidy nor the presence of a diagnostic alone answers that question.

**Example.** A changed line moves a value. The warning about using the moved value is on an unchanged line. Only the note points to the changed line.

**Proposed text**

> A finding counts when its principal diagnostic is on a selected line of the selected file. A note alone does not make it count. The rules of `check` for exclusions, duplicate findings and `WarningsAsErrors` SHALL apply to the findings that count.
>
> An error that prevents clang-tidy from reading a source SHALL lead to 1 wherever it occurs. The output SHALL distinguish that failure from a finding on a changed line.

I prefer the principal location because it is a simple, testable reading of the owner's decision. Counting notes instead would also be defensible if the owner explicitly chooses that interpretation.

Include a mixed push with one file containing only removals and another containing additions. The supplied evidence about empty line filters makes this an especially valuable scenario.

### I4. The promise to recognize disabled settings without starting clang-tidy is unrealistic

**Place** — `hook:68–81`, `check:219–238`, D03.

**Problem.** A missing `.clang-tidy` can be recognized without installing anything. Establishing that an existing file enables no checks can require the actual version of clang-tidy, inherited settings, defaults and validation.

The current implementation of `check` uses clang-tidy itself for these questions in `clang_tidy.py:145–183`.

**Example.** A file has `Checks: '-*'`, or inherits settings and names a check unknown to this version. A malformed file may appear to have no checks if read superficially.

**Proposed text**

> With no selected lines, or when no applicable settings file exists, the hook SHALL install no program and start neither CMake nor clang-tidy.
>
> When settings exist, the hook MAY obtain clang-tidy and ask it about them before configuring. If no applicable check is enabled, it SHALL say so and end with 0 without configuring. Invalid settings detected at this point SHALL lead to 2 as in `check`.

Add separate scenarios for missing settings, disabled settings and broken settings.

### I5. The difference between the index, work tree and commit needs a precise contract

**Place** — `hook:83–96`, D01.

**Problem.** “A file that Git tracks differs” leaves several cases open. The index and work tree can disagree with each other. A tracked file can be missing. An interrupted or failed Git comparison provides no proof of agreement. The runners may also hide unstaged edits that a manual invocation sees.

“Before it starts anything” cannot literally hold because the tool must ask Git.

**Example.** `src/a.cpp` is staged, then edited back to its committed contents without changing the index. A comparison of the disk with the commit alone can report agreement.

**Proposed text**

> For an analysis the pushed commit SHALL be the checked-out commit. Both the index and the tracked files visible to the hook SHALL agree with it within the defined scope. A staged addition, removal or change counts as a difference. The hook SHALL refuse a difference with 1 before installing programs, configuring or analyzing.
>
> The help SHALL explain that a runner can temporarily put unstaged changes aside. The tool itself SHALL neither stash, restore nor stage files.
>
> Immediately before reporting success it SHALL check agreement again. A detected difference or a failed comparison SHALL lead to 1 and invalidate the result.

A change made and undone between two observations cannot be guaranteed detectable. Replace the unconditional “changes meanwhile” scenario with a change still observable at the final comparison.

### I6. Untracked inputs, submodules and LFS qualify the result

**Place** — `hook:30–31, 84, 156–161`, D01.

**Problem.** Leaving untracked files and submodule contents out of the cleanliness requirement is reasonable. They can still affect the outcome. The draft does not require disclosure of that limitation.

A local settings file can even disable checks that would otherwise run in another checkout.

**Example.** `src/a.cpp` includes an untracked `local.h`. Alternatively, a submodule is checked out at a different revision or a required LFS source is present only as pointer text.

**Proposed text**

> The hook analyzes the visible work tree. It SHALL NOT claim that the commit builds or passes analysis in a clean checkout. The help SHALL explain that untracked and ignored inputs, local settings and the contents of submodules can affect the result.
>
> A submodule update alone adds no C or C++ line of the containing project. The hook SHALL neither update submodules nor download LFS objects. When required input cannot be read as source, it SHALL refuse the push and name the input and the remedy.

I would additionally require a notice when a local, untracked `.clang-tidy` changes the selection. I would leave general detection of forgotten dependencies to CI.

### I7. Header coverage is unspecified and can be misleading

**Place** — `hook:68–69, 98–107, 156–161`, D04, D05.

**Problem.** One includer does not represent every compilation context. The fifty-source case is common enough to deserve an explicit decision.

There is also a contradiction with `check`. It is the source's settings that drive analysis. A header in `include/` can have no `.clang-tidy` above it while a source in `src/` has one.

**Example.** `src/gui.cpp` defines `WITH_GUI`. `src/core.cpp` does not. Both include `include/options.h`. The new erroneous line is inside `#ifdef WITH_GUI`. Choosing `core.cpp` can produce a clean result without examining the code of interest.

**Proposed text**

> The hook SHALL look at a changed header through at least one eligible source that includes it, directly or indirectly. It SHALL use the settings and compilation options of that source. The exclusions of `check` for headers SHALL apply.
>
> The choice SHALL be repeatable for the same project and build. The output SHALL name the source chosen for a header and say that other compilation contexts may be unexamined. The same finding SHALL be shown once.

I would choose one suitable includer by default, preferring one already being analyzed. Describe the exact selection in the design. A complete analysis of fifty sources belongs in `check`.

### I8. An excluded file and a failed search must have different results

**Place** — `hook:98–107, 129–138`, D03, D05.

**Problem.** The draft allows a successful skip when no source includes a header or the build does not compile a source. It does not distinguish that from an incomplete or unusable description of the build.

The existing `check` deliberately fails for a unity build hiding a source and for missing compilation information. Its `compile_commands.py:60–100` also accepts an entry only when the object already exists. That definition cannot carry over unchanged to this hook.

**Example.** A new build has compilation commands but no object files. A literal reuse of the current definition can skip every changed source. A dependency scan can also miss a header included through a generated header that does not yet exist.

**Proposed text**

> A source absent from a usable description of the selected build, and a header for which a completed search found no eligible includer, SHALL be reported as left out without changing the exit status.
>
> Missing or unusable compilation information, a source hidden by a unity build, and a failed search that prevents the hook from deciding whether it can analyze a file SHALL lead to 1. The output SHALL explain what information is missing and how to obtain it.
>
> When every candidate is left out the result SHALL say that no file was analyzed.

Add a scenario for a header with no includer. D05 currently has no scenario for this half of its decision.

### I9. The partial-build promise is too strong

**Place** — `proposal:11`, `hook:109–127`, D06.

**Problem.** The trials establish that generation can require compiling and linking project programs and their dependencies. A generator can also make files for a whole target at once. The tool cannot always guarantee that nothing unnecessary is generated.

The experimental method depends on an internal feature of CMake's Ninja generator. `check` permits other generators.

**Example.** A changed source includes `table.h`. The program generating it links a library of the project. The supplied trial needed 12 compilations and 2 links. A `strict-gcc` preset using Make can require a different approach.

**Proposed text**

> The hook SHALL configure the selected build and request the prerequisites of the sources used for analysis. This can build programs and libraries needed for generation and can generate files shared by a target. It SHALL avoid requesting a full build solely to run clang-tidy.
>
> When the selected build cannot provide these prerequisites, the hook SHALL explain the limitation and refuse the analysis with 1. A generator known in advance to be unsupported SHALL lead to 2 with advice about a supported preset.

Keep the specific `uic` scenario. Narrow its no-compilation expectation to that sample project.

### I10. Reuse can silently analyze stale generated files

**Place** — `hook:109–119`, D06.

**Problem.** Replacing Qt is only one reason that reuse can become invalid. A branch switch, changed preset, changed CMake option, missing generator rule or old generated header can invalidate a result too.

This is precisely the class of problem for which `check:244–246` starts from an empty folder.

**Example.** The previous push generated `ui_form.h`. The next commit removes the generation rule but still includes the header. A stale copy remains in `build/pre-push`. clang-tidy succeeds where a fresh build would fail.

**Proposed text**

> Reuse SHALL preserve the configuration selected for the current run. A change that makes the previous build incompatible SHALL cause a safe rebuild or a refusal with the reason. The hook SHALL NOT count a prerequisite left solely by an earlier configuration as one provided by the current build.
>
> After an interrupted or failed generation, a later run SHALL establish that the prerequisites are current before reporting success.

Add a scenario comparable to the removed-header scenario of `check`. This is a more valuable test than promising that no unnecessary generation occurs.

### I11. D08 leaves a fresh machine without an obvious recovery

**Place** — `hook:109–119, 129–134`, D08, `check:298–308, 317–331`.

**Problem.** D08 says the Qt is that of `build/dev`. `check` has a more complete order of choice, including a preset, the actual folder of the `dev` build, and the fallback when it has no usable Qt.

The project interface and `openspec/config.yaml:17–19` also say that what the tool discovers can be supplied by an option.

**Example.** There is no `build/dev`. The only installation is `~/Qt/6.10.1/gcc_64`. The developer runs the hook manually, receives status 3 and cannot use the usual `--qt-path` recovery.

**Proposed text**

> The hook SHALL accept `--qt-path` and `-D` with their meanings in `check`. Without them it SHALL choose Qt as `check` chooses it for `strict-gcc`. It SHALL name the Qt used and where the choice came from. It SHALL neither create nor change the daily build.
>
> When Qt is missing, the output SHALL give a usable command for a suitable installation in `~/Qt`, when one is known. It SHALL also explain how to establish the choice for subsequent pushes.

For a fresh clone with no conflicting preset, a useful recovery is `devflow4qt build --qt-path ~/Qt/6.10.1/gcc_64`, followed by retrying the push.

The shared hook configuration need not contain a developer's personal Qt path. Manual options remain useful for diagnosis. If the owner prefers to omit `-D`, I would still retain `--qt-path` and the documented persistent recovery.

### I12. Failure statuses overlap and several are missing

**Place** — `hook:84–96, 121–138, 140–154`, ADR-0002, `openspec/config.yaml:31–35`.

**Problem.** “Settings that CMake does not accept” and “configuring fails” overlap. The treatment of missing Qt is broader than in `build`. Several other failures have no specified status.

**Example.** An invalid preset is identifiable before configuring. An error in `CMakeLists.txt` appears during configuration. The current wording allows 2 for both.

**Proposed text**

> The statuses of `cli`, `build` and `check` SHALL apply to the corresponding failures. Settings known to be wrong before the build SHALL lead to 2. A failure discovered during configuration, generation or analysis SHALL lead to 1 unless the applicable rule of `build` establishes that a prerequisite is missing.

Add the following observable cases, either explicitly or by an unambiguous reference.

| Condition | Status | What the output should tell the user |
|---|---:|---|
| Completed analysis without errors, or a justified skip | 0 | What was analyzed or why nothing was due |
| Finding that counts as an error | 1 | Location, check and correction or retry |
| Different work tree, changed inputs, competing run | 1 | Affected path or running operation |
| Git refuses the repository, missing required object, download failure | 1 | Underlying failure and remedy |
| CMake project error, generation failure, unreadable source, failed analyzer | 1 | Failing program and its message |
| Ctrl-C or termination | 1 | Interrupted operation |
| Wrong invocation, no repository, invalid project or preset, unsafe build folder | 2 | What to correct |
| Previously selected Qt removed from `dev` | 2 | Which build retained it and how to choose again |
| Missing Git, uv, compiler or required Qt under the conditions of `build` | 3 | How to obtain or select it |

These are the statuses of `devflow4qt`. Git, prek, pre-commit and an environment installer can report their own statuses. An agent should be told this distinction.

### I13. The manual command can compare against the wrong remote

**Place** — `hook:140–154`, D10.

**Problem.** “The remote of its branch” can mean the upstream remote or the push destination. Git distinguishes them. Falling back to all remotes can produce a false prediction.

**Example.** A developer fetches from `origin`, pushes to `myfork`, and has a commit already on `origin`. The manual command can say “nothing to push” when `myfork` still lacks it.

A new branch at an already published commit can also have a ref to create even though it has no new lines.

**Proposed text**

> A manual invocation SHALL inspect `HEAD` using the locally known destination of a normal `git push` when Git can determine it. It SHALL name the comparison used. When no destination can be determined it SHALL explain the uncertainty and use the conservative comparison described under Lines of a push.
>
> The manual invocation SHALL read no standard input and contact no remote. It SHALL say “no new lines against the selected history” when that is all it can establish.

Specify detached `HEAD`, an unborn branch, and the absence of any remote. I would treat an unborn branch as having no commit to analyze, with an explicit message and status 0.

### I14. Installation, project selection and formatting need a working end-to-end contract

**Place** — `hook:7–27, 140–150, 170–175`, `proposal:23–30`, D07, D09.

**Problem.** Naming the two hooks in a project does not, by itself, establish that a plain installation registered both Git stages. The example also needs to work when the project lies below the Git root.

The supplied runner trials additionally show why the push hook must run without a list of filenames and why a successful result must be visible.

The formatting promise has another problem. A runner can roll back formatting when it conflicts with unstaged edits. The tool cannot guarantee that both the formatting and the user's unstaged edits remain in every case.

**Example.** A repository contains `apps/editor` and `libs/widgets`. A commit changes both, including a partially staged file in `apps/editor`. Git starts the hooks at the repository root. A formatter invoked without paths can format unrelated files. A push of only `libs/widgets` should not start an analysis of `apps/editor`.

**Proposed text**

> The help SHALL contain a complete example that installs both stages with each supported runner, including `default_install_hook_types` where needed. It SHALL give an example using `--project` for a project below the repository root and explain how to select two projects separately.
>
> Each invocation SHALL analyze or format only the files of its selected project. A push with no added C or C++ line in that project SHALL skip that project's analysis.
>
> The commit hook SHALL give `format` the selected staged paths as paths, including names beginning with a dash. It SHALL never stage files. A formatter failure or a change detected by the runner SHALL prevent the commit. The help SHALL explain how to review and stage the intended changes, and that conflicting unstaged edits can cause the runner to roll back formatting.

For the push hook, require the observable behavior achieved by `always_run: true`, `pass_filenames: false` and visible successful output. The manifest details can go in the design.

Test both runners with an actual published-style hook installation. The supplied trials explicitly did not test the real Python repository hook or the format hook.

## 4. Minor findings

### M1. Results, progress and retry commands need sharper wording

**Place** — `hook:142, 156–161`, `cli:11–14, 79–105, 164–178`, `check:355–379`.

**Problem.** The first line cannot always name a commit and file count. Project discovery can print a line first, a deletion has no new commit, and a direct invocation can receive several refs. “A run that takes longer” has no measurable threshold.

The promise of a command for every source also differs from the normal short output of `check`.

**Example.** A first push has 300 candidate files, 20 skipped files and 40 sources with errors. An agent receives hundreds of command lines. An editor may show none of the progress until completion.

**Proposed text**

> Before analysis begins, standard error SHALL identify the selected commit or commits and the number of candidate files. During analysis it SHALL report progress at least once a minute, also through a pipe. The help SHALL say that a runner can buffer the output.
>
> The result SHALL distinguish changed files, sources used for analysis, files left out, findings and errors. The commands for further investigation SHALL follow the short and verbose output rules of `check`.

A retry command covering the whole source or using the previous line numbers should disclose that limitation. Adding a line above an old finding can otherwise make a fixed line filter misleading.

### M2. A dry run cannot know the final selection

**Place** — `hook:163–168`, `cli:129–146`, `check:412–422`.

**Problem.** The initial set of changed files can be known without CMake. Which sources are configured, which include a header, and which settings the installed analyzer accepts can remain unknown.

**Example.** A fresh clone has a changed Windows-specific source, a header and no build folder. Determining whether either can be analyzed can require configuration.

**Proposed text**

> A dry run SHALL name the candidate files, the comparison used, any known reason for refusal, and what only a real run can establish. It SHALL follow `cli` for commands, changes and exit statuses, and `check` for an unsafe build folder.

A known dirty work tree should produce a preview of refusal and status 0. An unsafe folder identified as invalid should produce 2.

### M3. Several scenarios promise actions outside the tool's control

**Place** — `hook:17–27, 33–43, 71–81, 136–138`, `proposal:11–12`.

**Problem.** A hook can allow a commit or push. It cannot guarantee that Git, another hook or the server accepts it. Several scenarios also omit the prerequisites for their expected outcome.

**Example.** A push changes only `CMakeLists.txt`, which contains a syntax error. The no-work requirement says to skip CMake. The configuration-error scenario says to refuse the push.

**Proposed text**

> In scenarios about Git, “accepted” and “goes through” SHALL mean that this hook does not refuse the operation. Scenarios that expect analysis SHALL have applicable settings and eligible changed lines unless they explicitly test their absence.

Add a changed C++ source to the broken-CMake scenario. Add a separate scenario where only build or analyzer settings change and no analysis is performed.

The proposal should also describe the hook as refusing **findings that count as errors**, consistent with `WarningsAsErrors`.

## 5. Review of every decision

I applied the order in `docs/goal.md`. Protection of work and an honest answer take priority over speed and completeness.

| Decision | Recommendation | Reason |
|---|---|---|
| **D01 — work tree** | **Keep, with stronger conditions.** | The simpler solution is reversible and avoids substantial Git-specific machinery. Require agreement with the selected commit, disclose local inputs, recheck before success and refuse uncertainty. A separate checkout can remain future work. |
| **D02 — changed lines** | **Keep the principle, replace the definition.** | The supplied trials support comparison against all relevant boundaries. Specify surviving added lines, the previous destination tip, the locally known history and the no-new-commits case. |
| **D03 — refuse incomplete analysis** | **Keep. Remove routine bypass advice.** | A failed attempt is materially different from a deliberately excluded file. A missing compiler or failed analysis must refuse a due check. The recovery should solve the problem. |
| **D04 — analyze a header through a source** | **Keep.** | The measured false errors from standalone header analysis are persuasive. A real source supplies the compilation context. Name the chosen source and qualify the coverage. |
| **D05 — excluded headers and sources** | **Keep, with a firm distinction between exclusion and failure.** | A Windows-only source should not prevent daily work on Linux. The same applies to a genuinely unused header. A failed determination of eligibility deserves refusal. |
| **D06 — limited generation** | **Keep the objective, relax the absolute promise.** | Generation can require compiling tools and libraries. Protect the incremental build against stale files and define the outcome when prerequisites cannot be obtained. |
| **D07 — existing `format` command** | **Keep.** | The existing formatter already handles explicit paths, unusual filenames, settings, file preservation and failure statuses. The runner should manage staged content and commit refusal. |
| **D08 — no Qt or CMake options** | **Change.** | The rationale explains why shared configuration should avoid personal paths. It does not explain why the manual command should reject familiar options. Use `check` defaults and provide a working route for a fresh machine. |
| **D09 — one branch under a runner** | **Accept the limitation, reject help-only disclosure.** | The limitation is established by the trials. A result should always identify its actual scope. Direct Git invocation should account for all received refs. |
| **D10 — manual invocation** | **Keep, change the comparison rules.** | A local prediction before pushing is valuable. Use the likely push destination, identify the local evidence and avoid a categorical claim that nothing remains to push. |

### The five decisions I would settle first

**D01.** I would ship the work-tree solution first. A check of the visible project is useful, provided users can tell what it established. I would describe it as a local pre-push analysis and leave a clean checkout to CI. The proposal's statement that a copy would “only turn a refusal into a check” should be removed. A copy can also turn an apparent success into a failure by revealing missing files.

**D03 and D05.** I would use this distinction throughout the specification.

| What happened | Refuse? | Legitimate result |
|---|---|---|
| No relevant added line | No | Nothing to analyze |
| No applicable settings or all checks deliberately disabled | No | Analysis disabled |
| File demonstrably outside this build | No | File left out |
| No eligible includer found after a completed search | No | Header left out |
| Cannot establish which files or commands should be used | Yes | Analysis incomplete |
| Required program missing or cannot run | Yes | Analysis unavailable or failed |
| Finding that counts as an error | Yes | Analysis found errors |
| Only findings that the settings do not make errors | No | Findings shown, no errors |

The important consequence is that **status 0 does not always mean that clang-tidy ran**. A successful skip must say so plainly.

**D08.** A fresh clone is a principal use case of this tool. Requiring an earlier daily build just to discover Qt would be a poor default. Reuse the existing selection rules and allow the developer to supply a known installation.

**D09.** I would keep runner integration and make its scope explicit on every run. I would retain direct Git invocation only with a precise contract for standard input, multiple refs, deletions and refusal. If that contract makes the change too large, direct invocation is the first feature I would consider postponing.

## 6. What can go

The specification can become smaller while resolving the findings.

| Remove or shorten | Replacement |
|---|---|
| Mandatory `--no-verify` advice in three places | One explanation of deliberate override and its consequences in help |
| The general statement that `format` formats C, C++ and CMake correctly | A reference to `format`, followed by the hook-specific rules for staged paths and refusal |
| Repetition of the settings, Qt and environment rules of `check` | A reference to the named requirements of `check`, followed by the exceptions of the hook |
| A separate promise that nothing unnecessary is generated | One requirement about requesting prerequisites for selected analysis |
| “The first line” and the unconditional file-count rule | A statement of scope before analysis, where known |
| A command for every source in normal output | The existing short and verbose policy of `check` |
| “After a correction” as currently written | Combine it with the changed-line scenario and verify that the retry succeeds after a real correction |
| “Branch that is deleted” as currently written | A scenario that distinguishes direct Git input from a runner that starts nothing |
| “Nothing to push” as a categorical prediction | No new lines against the named comparison |
| D01's incident narrative in the proposal | Keep the observable limitation in the proposal and technical evidence in the decision or design |

I would retain the first-push, merge, rebase, partially staged file, foreign folder and generated-header scenarios. Each addresses a distinct risk.

## 7. Additional acceptance scenarios worth having

These are the most useful additions before design. Each can be tested in a temporary repository or a container without administrator rights.

| Scenario | Expected observation |
|---|---|
| Removed `.clang-tidy` staged after the pushed commit | Status 1 before a successful skip can be reported |
| Fresh clone with only a suitable Qt in `~/Qt` | Status 3 when CMake cannot find it, with usable recovery |
| Different branches pointing at the same commit | No refusal solely because of the branch name |
| Two refs through each runner | The result identifies the one supplied ref and the limitation |
| Two refs through Git, one needing analysis of another commit | Status 1 and both refs accounted for |
| No new commits versus new history without boundaries | Zero lines in the first case, all lines in the second |
| Header with two substantially different compilation contexts | Repeatable selection and honest description of coverage |
| Source hidden by unity compilation | Status 1 with advice |
| Only a removal in one file, addition in another | An old finding in the first file cannot refuse the push |
| Dirty or missing prerequisite discovered during analysis | Status 1, no clean result |
| Changed `.ui` or `.clang-tidy` alone | No source analysis, explicitly reported |
| Two projects below the Git root | Correct selection, distinct build folders and no analysis of the unaffected project |
| Interrupted generation followed by a retry | Status 1 on interruption, no remaining child processes, safe retry |
| Two simultaneous pushes from the same worktree | One run cannot empty or configure the folder used by the other |
| Partially staged formatting conflict | User changes preserved, no unintended staging, commit refused |

For concurrency I would adopt the behavior of `check:287–296`. A second run using the same build folder ends promptly with 1 and explains that another run is active. The existing `cli` rules already cover signals, pipes and process termination. The hook needs only the additional guarantees concerning its own persistent build.

## 8. Evidence and limits of the review

### What I did

- Recorded the UTC start time with `date -u` at **02:49:39 UTC**.
- Read `AGENTS.md`, `DEVELOPMENT.md`, the requested project documentation, decision records, OpenSpec rules, the three subject files, the `cli` and `format` specifications, and the specification and design of `check`.
- Inspected the relevant existing Python implementation, particularly source selection, configuration validation, compilation commands, header findings, build-folder protection, Qt selection, reporting and cancellation.
- Examined the supplied `facts.md`. I used the requested trial sections as evidence for runner behavior, line selection, header analysis, generation and timing.
- Checked the installed Git 2.43 documentation for the pre-push protocol, push destination selection and the effect of `--no-verify`.
- Ran read-only history comparisons against the existing repository. An already reachable tip produced no new commits and no boundary. An unknown destination produced new history and no boundary. Those cases need different outcomes.
- Ran Git diff comparisons using in-memory input. I confirmed the rebase example above and verified that `diff.interHunkContext` can include unchanged lines inside a `-U0` hunk.
- Ran a GCC 13.3 dependency-only query through standard input. With `-MM -MG`, a missing generated header yielded status 0 and its name. Without `-MG`, the query failed. The successful query alone establishes nothing about headers that the missing generated file would include.
- Inspected locally installed pre-commit 4.5.1 source for corroborating behavior concerning staged files, runner output and selection. The supplied 4.6.2 trials remain the evidence for the target version.

### What I only reasoned through

I did not perform real pushes, install hooks, construct repositories, change worktrees, create builds, or rerun the supplied experiments. The observations about a large project, Qt selection, LFS, submodules, editor integration, concurrent runs, interrupted builds and formatting conflicts are requirements analysis supported by the supplied facts and existing code where applicable.

I did not use the discarded-copy experiments in parts 2 and 3 to establish behavior of the proposed work-tree implementation.

**No files, commits or Git state were changed.** The review is complete within the requested time limit.
