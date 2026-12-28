---
reviewer: claude-code:claude-sonnet-5-6:high
date: '2026-12-28'
commits: 4e65bdef0bdb52c893da2f146b335c51217174b7
---

# Review: requirements of `devflow4qt hook pre-push` and `devflow4qt-format`

**Verdict: not ready to approve.** There are 4 critical, 18 important and 8 minor findings. In the critical ones, the push is silently not checked, or the user's work or HEAD is at risk.

**How to read "Basis":**
- **tried**: a trial recorded in `facts.md`. I repeated none of them.
- **read**: I read it in this repository or in the installed pre-commit source.
- **thought**: reasoning only.

I ran no hook, push, prek or clang-tidy, and changed nothing. I did not read prek's source.

## Critical

### C1. `prek install` does not install the push hook
- **Place:** spec, "Hooks of a project", scenario "Project with both hooks"; "Help of the hook"; proposal, "Not part of this change".
- **Problem:** plain `prek install` or `pre-commit install` installs only the commit hook, unless the config has `default_install_hook_types`.
- **Example:** a user copies the two hook lines and runs `prek install`. Every push goes through unchecked, and nothing says so.
- **Text:**
  > WHEN a project names both hooks, its `.pre-commit-config.yaml` has `default_install_hook_types: [pre-commit, pre-push]`, `prek install` ran, and somebody commits and pushes

  Add to "Help of the hook": "The example SHALL have the line `default_install_hook_types: [pre-commit, pre-push]`."
- **Basis:** read (`docs/project-interface.md:101` says it; pre-commit `install_uninstall.py`, `_hook_types`).

### C2. Git's hook variables can reach CMake
- **Place:** "Build of the hook"; "Hook for a push" ("nothing in the repository").
- **Problem:** in a linked worktree git sets `GIT_DIR` for hooks. The tool clears these variables only for its own git questions (`sources.py:762`, `folder.py:373`). A git command that CMake starts would act on the user's repository.
- **Example:** a project uses `FetchContent`. The push from a linked worktree configures `build/pre-push`, and the dependency's `git checkout` moves the user's HEAD.
- **Text:**
  > No program that the hook starts SHALL get the variables by which git names a repository to a hook.

  > **Scenario:** WHEN a project fetches a dependency with git while it is configured, and is pushed from a linked worktree THEN HEAD, index and branches of the user are unchanged.
- **Basis:** tried that `git -C other checkout` with `GIT_DIR` rewrites the user's HEAD; read for the clearing; thought for `FetchContent`. Try this before approval.

### C3. The runner can discard edits made while the hook runs
- **Place:** "Hook for a push", "Work tree of another commit", scenario "Files that change meanwhile".
- **Problem:** prek and pre-commit remove unstaged changes from the work tree until the hook ends. pre-commit then applies them as a patch. If that conflicts, it runs `git checkout -- .` and applies the patch again, so what was written meanwhile is gone.
- **Example:** a file has unstaged changes, and the user pushes from an editor. The editor shows the file without them for minutes. The user keeps typing and saves. At the end the patch conflicts, and the new edits to tracked files are lost.
- **Why here:** this matters much more for a hook that runs for minutes (goal 1).
- **Text:** the tool cannot prevent it, so say it:
  > The tool itself SHALL change nothing in the project but `build/pre-push`. The help SHALL say that prek and pre-commit set unstaged changes aside until the hook has ended, and that what is written to tracked files meanwhile can be lost.

  The owner should know this risk before approving. Installing the push hook without a runner avoids it.
- **Basis:** read (`staged_files_only.py:81-96`; `commands/run.py:344`, `:420`); tried that both runners set changes aside; the loss itself is thought.

### C4. A changed header can pass without being looked at
- **Place:** "Nothing to look at".
- **Problem:** the rule asks for a `.clang-tidy` above the *changed file*. `check` uses the settings of the *source*, and counts headers that have none above them.
- **Example:** there is `src/.clang-tidy`, and `include/app/a.h` lies outside `src/`. A push changes only `a.h`. The hook exits 0, but `check` would report the finding.
- **Text:**
  > When a push adds no line in a C or C++ file, or no source of the project has a `.clang-tidy` in its folder or above it …

  A changed header is then judged by the settings of the source through which it is looked at. See also I10.
- **Basis:** read (spec and design §5 of `check`, `analyzing.py:267-273`).

## Important

### I1. Two rules contradict each other about order
- **Place:** "Nothing to look at" and "Work tree of another commit".
- **Example:** `main` is checked out and dirty, and the user pushes a branch that changes only `README.md`. One rule says exit 0 and "look at nothing else in the work tree". The other says exit 1 "before it starts anything". The same applies to tags and deletions without a runner.
- **Text:**
  > The hook SHALL first find out whether there is a line to look at. Only then SHALL it compare the work tree.
- **Basis:** read.

### I2. Forks and new remotes bring other people's lines
- **Place:** "Lines of a push".
- **Problem:** only branches of *this* remote are excluded.
- **Examples:**
  - A large old project: the user runs `git remote add fork …` and pushes before any fetch of it. All lines of the whole project count.
  - A fork: the user merges `upstream/main` and pushes to `origin`, whose `main` is older. All upstream lines count.
  - A push by URL: there are no tracking branches, so all lines count.
- **Text:**
  > …its new commits: the commits that no branch of any remote has, as the clone knows them.

  Adjust "First push of a project" to "a project with no other remote".
- **Trade-off:** lines already published elsewhere are not looked at again.
- **Basis:** read (pre-commit `_pre_push_ns` uses `--remotes=NAME`); thought for the examples.

### I3. Offered commands will not work under a runner
- **Place:** "Result of the hook", "Check that cannot be done", proposal ("A user can start it by hand").
- **Problem:** pre-commit puts its environment's `bin` first on `PATH`. `suggest.py:_start()` then finds `devflow4qt` there and prints the bare name, which the user's shell does not have. This breaks `cli`, "Offered commands". A project that only takes the hooks also has no command to start "by hand".
- **Example:** the hook says `devflow4qt build --qt-path …`, and the shell answers "command not found".
- **Text:**
  > A command that the hook offers SHALL work in the user's shell, also when a runner has installed the tool in an environment of its own.

  The help says how to start the hook by hand in such a project.
- **Basis:** read (`suggest.py:179-197`, pre-commit `languages/python.py:60`); not run.

### I4. `--no-verify` is the wrong way out to offer
- **Place:** "Work tree of another commit", "Check that cannot be done", help.
- **Problem:**
  - `--no-verify` skips *every* push hook, including Git LFS's upload of objects.
  - An agent that reads it in each refusal will use it.
  - `SKIP=devflow4qt-pre-push git push` skips only this hook.
- **Text:**
  > Under a runner the output SHALL name `SKIP=devflow4qt-pre-push git push`, without one `git push --no-verify`. It SHALL name it last, and say that nothing then looks at the lines.
- **Basis:** read (`SKIP` in pre-commit `run.py:129`); thought for LFS.

### I5. "A command for each source, as in `check`" does not work
- **Place:** "Result of the hook".
- **Problems:**
  - `check` prints the command for the first source only, and the others with `--verbose`. A hook user cannot add that without editing the config.
  - `check`'s command looks at whole files. It reports old findings that the hook ignored, so it may never end with 0.
  - A filter by line numbers would be stale after the correction.
- **Text:**
  > After findings the output SHALL say: correct, commit, push again; and SHALL have the command that runs the hook again before the commit.

  This needs I6.
- **Basis:** read (`analyzing.py:379-396`, `check` "Shorter ways after a failure").

### I6. By hand, uncommitted work is refused
- **Place:** "Which commits", "Work tree of another commit" (D10).
- **Example:** an agent gets a finding, corrects it, and runs `devflow4qt hook pre-push`. It is refused because the file differs from HEAD, so the agent must commit before it can verify. With nothing committed yet, the hook says "nothing to push" although there are changed lines.
- **Text:**
  > Started by hand, the hook SHALL look at the lines of the work tree that no remote has, committed or not, and say which part is not committed.

  Only a push refuses a work tree that differs.
- **Basis:** read; thought.

### I7. "Files that change meanwhile" contradicts `check`
- **Problem:** for `check` this is a notice without a status change, "because a build of the project can write into its sources". The hook refuses.
- **Example:** a generator that D06 runs rewrites a tracked header. Every push is refused.
- **Text:**
  > When a file that the hook has looked at has another content at the end, it SHALL end with 1. Any other changed file gets a notice, as in `check`.
- **Basis:** read.

### I8. Untracked files make "no finding" say too much
- **Place:** "Work tree of another commit" (D01).
- **Examples:**
  - `a.cpp` includes a new `b.h` that was never added. The hook passes, but the pushed commit does not compile.
  - An untracked `src/.clang-tidy` changes which checks run. These are not "the settings of the project" that were pushed.
- **Text:**
  > When a file that the hook has read, a source, a header or a `.clang-tidy`, is in the project and git does not know it, the push SHALL be refused and the file named. Ignored files and those of `build/pre-push` do not count.

  The includer search (`-MM`) already gives the list of headers.
- **Basis:** read (D01 admits the price); thought.

### I9. A submodule at another commit is ignored
- **Problem:** "a file in a submodule … SHALL NOT count".
- **Example:** the push moves the submodule pointer, but the submodule was not updated. clang-tidy reads the old headers and passes.
- **Text:**
  > Changes inside a submodule SHALL NOT count. A submodule whose checked-out commit is not that of the pushed commit SHALL count.
- **Basis:** thought.

### I10. A promise that cannot be kept: no clang-tidy before "nothing to look at"
- **Problem:** whether a `.clang-tidy` switches a check on depends on inheritance, globs and defaults. `check` asks clang-tidy (`--list-checks`), and the standard library has no YAML parser.
- **Text:**
  > When a push adds no line of C or C++, or there is no `.clang-tidy` file, the hook SHALL start neither CMake nor clang-tidy. Whether a file switches a check on, clang-tidy says.
- **Basis:** read (design §5 of `check`).

### I11. No rule for two runs at once
- **Problem:** `build` and `check` have a lock; the hook has none.
- **Example:** an agent starts the hook by hand while a push runs. One empties `build/pre-push` under the other.
- **Text:**
  > A second run of the hook in the same project SHALL end at once with 1 and say that the hook is running.
- **Basis:** read.

### I12. Unity builds and other generators
- **Problem:** the hook has no `-D`. With `CMAKE_UNITY_BUILD`, every source is one "that the build does not compile", so D05 lets every push through. `check` fails here. With a Makefiles preset, the way D06 generates files does not exist.
- **Text:**
  > The hook SHALL configure `build/pre-push` with Ninja and without a unity build, whatever the preset says.
- **Basis:** read (`check` "Unity build"); tried that the Ninja targets are what D06 relies on.

### I13. "A finding in a changed line" is not defined
- **Problems:**
  - clang-tidy shows a finding when only a *note* is on a changed line, so it can stand in an "old line".
  - An error of clang shows whatever the filter says.
  - "as in `check`" is said only about which findings are errors, not about which count (`HeaderFilterRegex`, untracked or generated files).
  - Removing a line can create a finding (a reset after `std::move`), which stays hidden.
- **Text:**
  > A finding counts as in `check`, and when its place or one of its notes is in a line of the push. An error of clang counts wherever it stands. When a push also removes lines, the last line SHALL say that what a removal breaks elsewhere was not looked at. A changed header that the settings leave out SHALL be named.
- **Basis:** tried (`facts.md` part 4); read.

### I14. "SHALL say how far it is" is not seen under a runner
- **Problem:** pre-commit prints a hook's output only after the hook ends.
- **Example:** the first push of a large project downloads CMake, Ninja and clang-tidy, then runs silently. 23 sources took 138 s under load, so 1000 sources could take about an hour (rough extrapolation). An agent's command timeout kills the push. From memory and unchecked: an SSH server may also close the idle connection, so the push fails after the hook passes.
- **Text:**
  > While clang-tidy runs, standard error SHALL say at least once a minute how many sources are done. The help SHALL say that prek and pre-commit show this only at the end, and that a first run can take many minutes.
- **Basis:** read (`run.py:193-232`); tried for the time.

### I15. A project in a folder of a larger repository is left open
- **Problem:** git starts hooks at the top of the repository. The spec does not say what happens to C++ files outside the project, or whether a dirty sibling project refuses the push. It also gives no rule for two projects, which need two entries with `args: [--project, …]` and two names. The format hook needs `args` too.
- **Text:**
  > Only lines below the folder of the project count; a notice names the number of other changed C and C++ files. A file outside of the project that differs from the pushed commit counts only when the hook has read it.

  > **Scenario:** two projects, each with its own entry and `--project`.
- **Also for design:** an `entry` that ends in `--` would turn `args` into paths.
- **Basis:** tried (cwd is the top); thought.

### I16. Success covers more than was looked at with two refs
- **Place:** D09, "Result of the hook".
- **Example:** `git push origin a b` shows "no finding", and `b` was never seen.
- **Text:**
  > The last line SHALL name the branch or tag that was looked at, and under a runner say that the hook was told of this one only.
- **Basis:** tried.

### I17. The commit hook's promise is false for overlapping changes
- **Place:** "Hook for a commit": "with the changed files in the work tree".
- **Example:** a line is staged, and also edited without staging. The formatting conflicts with the unstaged patch, so the runner **rolls the formatting back**. "Add again and commit" then fails forever.
- **Text:**
  > …SHALL be refused, with the formatted files in the work tree. When the formatting touches lines that also have unstaged changes, prek and pre-commit take it back; the user stages or sets aside these changes first.
- **Basis:** read (`DEVELOPMENT.md:232-236` describes exactly this; `staged_files_only.py`). `facts.md` lists the format hook under "Not tried", although D07 says "(tried)".

### I18. Failures without an exit status
- **Problem:** `openspec/config.yaml` asks for a status for every failure. Missing:

| Case | Status |
|---|---|
| Folder of somebody else in `build/pre-push` | 2 |
| Files changed meanwhile | 1 |
| Second run at once | 1 |
| Program of the tool cannot be installed | 1 |
| git is missing | 3 |
| CMake or clang-tidy of `uv.lock` too old | 2 |
| Qt of `build/dev` is gone | 2 |
| clang-tidy exceeds its time limit | 1 |

- **Text:** name these, or write "as the step `clang-tidy` of `check` does" and list the differences.
- **Basis:** read.

## Minor

| # | Place | Problem and example | Proposed text | Basis |
|---|---|---|---|---|
| m1 | "Project that cannot be configured" | A push of only a broken `CMakeLists.txt` is "nothing to look at" (0), but the scenario says refused. | "WHEN a push changes a source and `CMakeLists.txt` with an error" | read |
| m2 | "Which commits" | The spec does not say how "from git" differs from "by hand". An agent's open stdin could block. It also omits `prek run --hook-stage pre-push`, which sets `PRE_COMMIT` but no refs. | "With the arguments `REMOTE URL` it reads the refs from standard input; without them it never reads it. A runner that names no ref counts as by hand." | read; thought |
| m3 | D08 and `cli`, "Number of jobs" | `cli` requires `--jobs` on every command that builds. | "The hook accepts `--jobs`." | read |
| m4 | "Hook without a runner" | One of the two branches is not checked out, so the push must be refused. The scenario only says the output is about both. | "…and the push is refused, naming the branch that is not checked out" | read |
| m5 | Wording | "number of files" (changed, or looked at?); "takes longer" (than what?); "nothing is generated again that it does not need" (untestable); "ask no remote" (`FetchContent` uses the network; a partial clone's `git diff` fetches). | "number of sources"; drop the generation clause; "ask no remote of the repository, and fetch no missing object" | read; tried for partial clones |
| m6 | "Build of the hook" | The folder is reused, so old cache values and copied headers survive, and it can pass where `check` fails. | Say this in the help. | thought |
| m7 | "Hook for a commit" | The output of a passed hook is hidden, so "left out: no `.gersemirc`" is never seen. | Set `verbose` on it too, or say it in the help. | read |
| m8 | "Check that cannot be done" | An editor's `PATH` may lack `~/.local/bin`, and "uv is not there; install it" misleads. | "uv is not in PATH" | thought |

## Question 1: the daily cases

| Case | What the user meets | Finding |
|---|---|---|
| First push of a clone without `build/dev` | Works if CMake finds a Qt. Tools download inside a silent push. | I14 |
| Only a new Qt in `~/Qt` | Exit 3. The hook has no `--qt-path`, and the offered command may not run. | I3, D08 |
| Staged, not committed | Refused, even if the file is unrelated or the push has only docs. | I1 |
| Unstaged, under a runner | Set aside, and at risk if edited meanwhile. | C3 |
| Another branch | Refused; correct, apart from `--no-verify`. | I4 |
| Two branches | One is checked; "success". | I16 |
| Tag | Tag on a known commit: the runner does not start the hook. Annotated tag of a new commit not checked out: refused. | I1 |
| `--force-with-lease` after rebase | Fine while the old tip is known. Conflict resolutions count. | – |
| After a merge of `main` | Fine for this remote; wrong for `upstream`. | I2 |
| Linked worktree | Git variables reach CMake. | C2 |
| Folder of a repository, two projects | Undefined. | I15 |
| Submodules | A stale checkout passes. | I9 |
| Git LFS | `--no-verify` also skips the LFS upload. | I4 |
| Change of `CMakeLists.txt`, `.clang-tidy` or `.ui` alone | Passes with "no line of C++". That is honest, but the help should say the hook is no build check. | m1 |
| Header used in fifty sources | One source is looked at, so a finding under other definitions is missed. | D04 |
| First push of a large old project | A very long silent run, then many findings. | I2, I14 |
| Agent gets a refusal | Takes `--no-verify`, or cannot verify a fix without committing. | I4–I6 |
| Editor without a terminal | No input needed. `PATH` and late output are the traps. | m8, C3 |
| Ctrl-C | `cli` covers stopping. pre-commit restores changes on the way out; a second Ctrl-C might interrupt that (thought). | C3 |

## Question 3: the decisions

| ID | My view | What I would do, and why |
|---|---|---|
| D01 | **Agree with the work tree, not with the reason** | Keep it, with I8 and I9. The reason cites "easier to undo and simpler", but `goal.md` uses that only when nothing else decides. Here goal 2 applies: it favours the copy unless untracked files and submodules are caught. With them caught, the simpler way wins. A copy would not avoid C3. |
| D02 | **Change** | Exclude commits of *any* remote (I2). |
| D03 | **Agree** | "What was due and not done refuses" is right. Name `SKIP=` (I4). Apply the same honesty to C4, I12 and I16. |
| D04 | **Agree** | Also say in the last line when a header was looked at through one of several sources, such as "through 1 of 50". Prefer the source with the same name. |
| D05 | **Agree** | A refusal with no possible fix teaches users to bypass. But when *nothing* was looked at, the last line must say that, not "no finding", and unity builds must not fall under this (I12). |
| D06 | **Agree** | Fix the generator and unity build (I12). `cmake_object_order_depends_target_*` is internal to CMake, so test it against each new CMake. The 3 to 6 s come from a 23-source project; the includer search grows with project size. |
| D07 | **Agree** | Correct the promise (I17) and the word "tried". |
| D08 | **Agree for the config, not for the message** | No option is needed, because the hook inherits the environment. A refusal for a missing Qt should name `CMAKE_PREFIX_PATH=FOLDER git push` for each Qt in `~/Qt`, which needs no command on `PATH`. Also say what happens to `build/pre-push` when `build/dev` is removed. Keep `--jobs` (m3). |
| D09 | **Agree it cannot be fixed under a runner** | But "only the help says so" is not enough (I16). The help should also show the runner-free install. |
| D10 | **Disagree in part** | Same command, but accept uncommitted work by hand (I6). |

## Question 4: what can go

- **"Partly staged file"**: it tests prek and pre-commit, not the tool, and says nothing about the case that fails (I17).
- **"Commit without such files"**: also the runner's behaviour. Keep it only as a test of the manifest.
- **"Dry run of the hook"**: `cli` covers it. Keep one sentence: it says when a real run would refuse the work tree.
- **"Second push"**: its second clause is untestable. "Only the sources of this push are looked at" belongs in "Build of the hook".
- **"After a correction"**: it adds little beyond "Finding in a changed line". Replace it with the fix-and-run-by-hand loop (I6).
- **"Branch that is deleted"**: runners never start the hook for it. One line in "Nothing to look at" is enough.
- **"Files that change meanwhile"**: refer to `check` and state only the difference (I7).

## Not done

- I ran no trials, so C2, the loss in C3 and I3 should each be tried before the text is fixed.
- I checked no prek source. What I say about prek comes from `facts.md` and `DEVELOPMENT.md`.
- I did not read the trial scripts or logs behind `facts.md`.
