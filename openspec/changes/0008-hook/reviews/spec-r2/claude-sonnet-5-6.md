---
reviewer: claude-code:claude-sonnet-5-6:high
date: '2026-12-28'
commits: 431c029582c24a9d364f01cf730c3c7f975dd953
---

# Second review of the requirements of the hooks

**Verdict: not ready to approve yet.** I have 2 critical, 7 important and 10 minor findings. Line numbers are those of `specs/hook/spec.md`.

**Basis.** I ran no hook, push, runner or clang-tidy. "Read" means the spec, its first version, the first review, `facts.md`, the neighbouring specs, the design of `check`, and parts of `suggest.py` and `analyzing.py`. "Thought" means reasoning only. "Memory" means what I remember of pre-commit, not checked here.

## 1. Accepted findings of the first review that are not solved, or only in part

| First review | State | Here |
|---|---|---|
| Claude I3 (offered commands under a runner) | not solved | F8 |
| Claude I6 (uncommitted work by hand) | in part: new files | F7 |
| Claude I8 (untracked files) | in part: build folders are not excluded | F3 |
| Claude I12, gpt I8 (unity build, no compile commands) | in part | F4 |
| Claude I13 (a header that the settings leave out is named) | not solved | F5 |
| Claude I15 (files outside the project) | not solved | F6 |
| Claude m2 (what "by hand" is) | not solved | F2, F8 |
| Claude m5 (fetch no missing object) | not solved | m5 |
| gpt I2 (definition of a changed line) | the new sentence is wrong | F1 |
| gpt M2 (dry run) | the new text contradicts itself | m2 |

## 2. and 3. Findings

### F1. Critical: relanded code does not count
- **Place:** "Lines of a push", line 41.
- **Problem:** the rule is "added against **every commit that a remote had before**". This includes old commits and unrelated branches. A line that any of them holds does not count. The trials (`facts.md` part 4) compared with the boundary commits only, which is another rule.
- **Example:** commit A adds a bad line and is pushed. B reverts it and is pushed. C reverts the revert. `git push` sees the line in A, counts nothing and ends with 0.
- **Text:**
  > A line counts when it is in the pushed commit, and git shows it as added against each commit at which the new history leaves what the remotes have, and against the old tip of a rewritten branch, as the clone knows it.

  Add a scenario "Reverted and added again": the push is refused.
- **Basis:** read, thought.

### F2. Critical, if a trial confirms it: a first push may give the hook no commit
- **Place:** "Which commits", line 174.
- **Problem:** `facts.md` says that FROM is missing for a first push and a push by URL. As I remember pre-commit, it sets `PRE_COMMIT_TO_REF` only together with FROM. The hook then gets no commit, and the spec does not say how to tell this from a start by hand.
- **Example:** `backup` is a new empty remote, `main` is checked out, and `git push backup topic` runs, where `topic` has a bad line that `origin` lacks. If the hook takes this for a start by hand, it looks at `main`, says "no new line" and ends with 0.
- **Text:**
  > A runner that names a remote is a push. The pushed commit is the one that the runner names, or else what its local branch names. When neither gives a commit, the push is refused with 1. A runner that names no remote counts as a start by hand.

  Test "First push of a project" under both runners, also with a branch that is not checked out.
- **Basis:** `facts.md` for FROM; memory for TO. Try this first.

### F3. Important: the build folder of the hook can refuse every push
- **Place:** "Files that are not in the commit", line 94.
- **Problem:** `.gitignore` only "should" name `/build/`. Without that line, `build/pre-push/…/ui_form.h` and fetched headers are used, in the project, not in git and not ignored. "Used" is also not defined: all sources that the include search read, or only those looked at.
- **Example:** a project without `/build/` in `.gitignore` pushes a source that includes `ui_form.h`. The push is refused, and the advice is to add a build output to git.
- **Text:**
  > Used are the files that clang read for the sources looked at, and their `.clang-tidy` files. Files that git ignores, and untracked files below `build/` of the project, do not count. The output says to add the file to git or to ignore it.
- **Basis:** read (`check` has this exception for `build/`), thought.

### F4. Important: a unity build set in `CMakeLists.txt` gives 0
- **Place:** "Headers of a push", line 121; "Build of the hook", line 132.
- **Problem:** "without a unity build" cannot be kept by an option when the project sets the target property `UNITY_BUILD`. The hidden sources are then "sources that the build does not compile", which refuse nothing. A build with no compile commands ends the same way.
- **Example:** `set_target_properties(app PROPERTIES UNITY_BUILD ON)`. Every push says "nothing was looked at" and ends with 0.
- **Text:**
  > A source that counts and is hidden by a unity build, or a build without compile commands, refuses the push with 1, as the step `clang-tidy` of `check` fails.
- **Basis:** read (`analyzing.py:204-220` fails here), thought.

### F5. Important: a file that cannot give a finding counts as looked at
- **Place:** "Headers of a push", lines 120-121; "Output of the hook", line 189.
- **Problem:** only two kinds of left-out files are named: a header without a source and a source that is not compiled. Others exist: a header outside `HeaderFilterRegex`, a source without settings, a source below `Checks: '-*'`, and a module.
- **Example:** `HeaderFilterRegex: 'src/.*'`, and a push changes `include/a.h`. The finding does not count, and the last line says "no finding in the changed lines of 1 file".
- **Text:**
  > A changed file in which no finding can count is named with its reason and is not among the files looked at. When all are such, the last line says that nothing was looked at.
- **Basis:** read, thought.

### F6. Important: shared files outside the project folder
- **Place:** "Work tree of the pushed commit", line 83; "Hook for a push", line 26.
- **Problem:** only files "of the project" are compared and counted.
- **Example:** `app` includes `../common/x.h`. A staged, uncommitted correction is in `x.h`. The push of a changed `app/a.cpp` is judged with the corrected header and ends with 0. A push that changes only `common/x.h` says "no line of C or C++ has changed".
- **Text:**
  > A tracked file or a submodule of the **repository** that differs from the pushed commit refuses the push. When C or C++ lines have changed only outside the project, or also there, the output gives their number and says that they were not looked at.

  Comparing the whole repository needs less code than finding out which outside files a build reads.
- **Basis:** read, thought.

### F7. Important: by hand, a new file is named but not looked at
- **Place:** "Which commits", line 174.
- **Problem:** "lines of the work tree … committed or not" and "name new files that git does not know yet" do not say whether the lines of new files count.
- **Example:** an agent writes `src/new.cpp` with a bad line, adds it to CMake and runs the hook. It can end with 0. The push after the commit is refused.
- **Text:**
  > A C or C++ file that git would add counts with all its lines, as `format` takes such files.
- **Basis:** thought.

### F8. Important: the offered command may not exist in the shell of the user
- **Place:** "Findings of a push", line 109; scenarios "Before the next commit" and "Fresh clone".
- **Problem:** a runner installs the tool in its own environment. pre-commit puts the `bin` of that environment on `PATH`. `suggest.py:179-197` then finds `devflow4qt` there and prints the bare name. `cli`, "Offered commands", is broken, and the spec adds nothing.
- **Example:** after findings the output says `devflow4qt hook pre-push`, and the shell answers "command not found". The same holds for `devflow4qt build --qt-path …`, the only way out of "Fresh clone".
- **Text:**
  > A command that the hook offers does not rely on the `PATH` that a runner has set; it names the tool so that it starts from the shell of the user.

  Test it with a `PATH` without `devflow4qt`.
- **Basis:** read for `suggest.py`; the `PATH` of pre-commit comes from the first review and memory.

### F9. Important: what one run leaves in the cache decides later pushes
- **Place:** "Build of the hook", line 133; D13.
- **Problem:** the folder is emptied only for another Qt or compiler. CMake keeps `-D` values, so a start by hand changes all later pushes. The first review rejected emptying for old generated files; the `-D` of a manual run is a new reason.
- **Example:** `devflow4qt hook pre-push -D WITH_GUI=OFF` runs once. Later pushes of GUI sources say "not compiled" and end with 0. A bad cached value can also fail every push, and no output says to remove `build/pre-push`.
- **Text:**
  > The folder is emptied first when the Qt, the compiler, `-D` or the settings of the preset differ from the last run. When configuring or generating fails in a folder that was used before, it is emptied and tried once more.
- **Basis:** read (`build`: "the value stays in the build folder"), thought.

### Minor

| # | Place | Problem and example | Proposed text | Basis |
|---|---|---|---|---|
| m1 | line 120 | "The same source each time" contradicts "one that is looked at anyway", which depends on the push. | Drop the second half, or write "the same source for the same push". | thought |
| m2 | line 196 | `--dry-run` is a start by hand, and a real start by hand never refuses the work tree. | Drop "and say when a real run would refuse the work tree". | read |
| m3 | lines 68, 83 | Only the scenario "Staged change" says that the work tree is compared before `.clang-tidy` is looked for. | "When there are lines, the work tree is compared first." | read |
| m4 | line 26 | "SHALL change nothing" cannot be kept: a project's CMake can write into its sources, such as a link to `compile_commands.json` or `.qmlls.ini`. | "The tool itself SHALL change nothing…", as in `check`. | thought |
| m5 | lines 41, 163 | In a partial clone `git diff` fetches and writes into `.git` (`facts.md` part 2). No status is given for a missing object. | "The hook fetches no object. When git cannot give the lines, the push is refused with 1, and the output names the fetch." | trial in `facts.md` |
| m6 | line 41 | After `git fetch --depth 1` of a moved `main`, a local branch may reach no remote commit. All lines then count, with old findings. | "When all lines count in a shallow clone, the output says so and names `git fetch --unshallow`." | thought |
| m7 | line 132 | "As `check`" makes GCC warnings errors. A warning in old code of a program that generates a header refuses the push. | "…but warnings of the compiler are no errors." | thought |
| m8 | line 109 | "And otherwise by the rules of `check`" can be read as "a finding elsewhere counts by those rules". | "A finding counts when it counts by the rules of `check`, and its place or a note is in a line of the push." | read |
| m9 | line 83 | "A submodule differs" does not say whether changed or untracked files inside it count. Generated files there could block each push. | "…is at another commit, or has a changed tracked file." | thought |
| m10 | scenario "Finding in an old line" | With findings that are no errors in changed lines, "no finding" would be false. | The last line gives their number, as `check` does. | read |

## 3. What would still surprise in the first week

These follow from the text and known decisions; I tried none of them.
- **Lines never looked at:** a second branch of one push, or a push with `SKIP=`, reaches a remote. Its lines never count again, also by hand. The help should say this and name `devflow4qt check clang-tidy` (D03 and D10 together).
- **A silent long first push:** the runner shows the progress only at the end. From memory, an SSH server can close the waiting connection, so the push fails after the hook has passed.
- **Staged work in progress blocks a push.** The advice should be `git stash`, then `git stash pop --index`, or the staged state is lost.
- **A new empty mirror of an old project** may show nothing under D03 by hand, while the runner starts the hook with all files. F2 decides what happens.
- **The editor changes after a push** when the project's CMake writes files for the editor into the sources (m4).

## 4. What can go

- **The dry run clause about the work tree** (m2). `cli` already gives the rest of the dry run, so one sentence and its scenario are enough.
- **"One that is looked at anyway"** (m1). It saves a few seconds and costs a rule that is hard to test.
- **The line with counts before clang-tidy starts** (line 189). The last line says the same; keep only the progress every minute.
- **The special rule "another Qt or compiler"** can merge into the single rule of F9, "what configures differs".
- **Keep** the comparison at the end, the lock, the start by hand and the refusal for another commit. Without them there is a wrong success or a damaged folder.
- **`-D` and `--qt-path`** could go only if a preset is enough for every project that needs a variable. I would keep them with F9.

## Not done

- No trial with prek or pre-commit. F2, the `PATH` in F8 and the SSH remark need one.
- The permission mode denied my search for the installed pre-commit source and the listing of the trial folder. So I did not read the trial scripts or logs, and I looked no further for them.
- I changed no file, commit or git state.
