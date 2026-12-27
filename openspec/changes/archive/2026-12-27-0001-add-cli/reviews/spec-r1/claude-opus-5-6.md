---
reviewer: claude-code:claude-opus-5-6:high
date: '2026-12-26'
commits: 374ff0d72ef694be1e2722ed76dd9e549594d162..e527d42ee6e914026620a4fa85e4cfcf3b1d11e0
---

# Review of the requirements of `add-cli`

No Critical findings, 8 Important and 7 Minor. I could only read files here, not start `uv`, `cmake` or a shell test. Each finding says where its evidence comes from, and assumptions stand in a section of their own.

`spec.md` below is `openspec/changes/add-cli/specs/cli/spec.md`.

## Undecided point: several projects above the current folder

**Recommendation: keep the refusal.**

- **Either guess is wrong in a common case.** The nearest project is wrong for a plugin that the outer project adds with `add_subdirectory()`. The outermost one is wrong for `examples/consumer`.
- **The cost is small in ordinary projects.** The probe `project-root` counts 207 of 2767 folders in a program and 3 of 10 in a small library. It is high only in repositories like a module of Qt (2009 of 2747).
- **It can be changed later.** Replacing a refusal by a choice breaks no script. Replacing one choice by another does.

One condition is finding 1: `hook` cannot follow the advice that the refusal gives.

## Important

### 1. `hook` must obey the search but may not have the way out

- **Where:** `spec.md:11-13` and `spec.md:37`
- **Quote:** "A command that works on a project SHALL look for it in the current folder and in those above"; "Every command that works on a project, except `hook`, SHALL accept `--project FOLDER`"
- **Evidence:** pre-commit and prek start hooks in the root of the git repository. If the CMake project lies in `app/`, the search starts at the root, finds nothing and ends with 2. The message then names `--project`, which `hook` does not accept.
- **Consequence:** in such a repository a hook that needs the project, such as clang-tidy before a push, always fails, and the user cannot repair it.
- **Correction:** delete "except `hook`" in line 37, so that a project can write `args: [--project, app]`. Or add to line 14: "`hook` has a rule of its own for finding the project", and leave it to the change `check`.

### 2. "SHALL NOT change which ones are started" contradicts the rule for an existing Ninja

- **Where:** `spec.md:123-125`, against `docs/project-interface.md:47`
- **Quote:** "Programs of the same name in `PATH` … SHALL NOT change which ones are started." The interface says: "A preset or a build folder that already names the path of another one keeps it."
- **Evidence:** a folder that plain CMake configured has the Ninja from `PATH` in its cache. The CMake 3.28 help for `CMAKE_MAKE_PROGRAM` says that `cmake --build` uses this value, and that "changing the value has undefined behavior".
- **Consequence:** an implementer who follows the spec overwrites the value in a folder that developers share with plain CMake. One who follows the interface breaks a SHALL.
- **Correction:** add after line 125: "A preset or a build folder that already names another Ninja keeps it (`docs/project-interface.md`)." Add a scenario: a folder configured by plain CMake with another Ninja is built with that one.

### 3. Nothing says which environment the project's own build steps get

- **Where:** `spec.md:124-125`, `148-150`
- **Quote:** "an active Python environment and `PYTHONPATH` SHALL NOT change which ones are started"
- **Evidence:** in the wheel `cmake` 4.4.4 the command `cmake` is a Python entry point (`cmake = cmake:cmake`), which imports the package `cmake`. So `PYTHONPATH` can redirect it, and an implementer has two ways out:
  - remove `PYTHONPATH` and the active environment for the whole process tree;
  - start the binary `cmake/data/bin/cmake` directly and leave the environment alone.
- **Consequence:** with the first way, a code generator in the project that needs `PYTHONPATH` or the active environment works with plain CMake and fails with the tool. The scenario passes in both cases.
- **Correction:** add: "The compilers, generators, tests and programs of the project SHALL get these variables as the user has set them." Extend the scenario with a build step that prints `PYTHONPATH`.

### 4. An interrupted or doubled installation is not covered

- **Where:** `spec.md:123-134`
- **Quote:** "It SHALL install those that are missing without a question … and use them later without the network."
- **Evidence:** the text defines no state between "missing" and "installed". The folder of data is shared by all projects (adr-0006), and agents work in several worktrees at once. An implementation that only checks whether the folder exists passes every scenario.
- **Consequence:** after Ctrl-C during the first build, that implementation takes half an environment for a complete one, and every later command fails. Two first builds at the same time write into the same folder.
- **Correction:** add: "An installation that was interrupted SHALL count as missing, and two commands that install at the same time SHALL both succeed." Add one scenario for each.

### 5. The scenario for a stale lock file refuses too much

- **Where:** `spec.md:144-146`
- **Quote:** "`pyproject.toml` was changed after `uv.lock` was made … the exit status is 2, nothing is built"
- **Evidence:** taken literally, a new line in `[tool.typos]` is such a change, although the lock still fits. The text is also silent about a project whose group `dev` names none of the tool's programs. adr-0006 gives `uv.lock` a role only for versions that the project names.
- **Consequence:** one implementer refuses the C++ build of a mixed Python and Qt project because an unrelated Python dependency is not locked. Another one builds it.
- **Correction:** "**WHEN** the group `dev` names a program of the tool, `uv.lock` does not fit `pyproject.toml` any more, and `devflow4qt build` runs". Add: "When the group names none of them, `uv.lock` is not looked at."

### 6. Which `pyproject.toml` counts is open for a project inside another one

- **Where:** `spec.md:136-142`, together with `spec.md:40-42`
- **Quote:** "the group `dev` names `cmake==4.4.4`, `uv.lock` fixes it"
- **Evidence:** uv searches upwards by itself (`probes/…/start/notes.md`: "uv finds `pyproject.toml` upwards"). `build --project .` in `examples/consumer/` has no such file of its own, but the outer project has one.
- **Consequence:** an implementation that starts uv in the folder of the project takes the versions of the outer project. One that reads the file itself takes those of the tool. The same command then builds with different versions of CMake.
- **Correction:** add to line 123: "Only a `pyproject.toml` in the folder of the project itself counts, not one above it." If the outer one should count, say that, with the same limit at `.git`.

### 7. A dry run cannot always know that the settings are wrong

- **Where:** `spec.md:87-89`
- **Quote:** "with 2 when the arguments or the settings of the project are wrong. It SHALL say so when only a real run can find out whether an argument is right."
- **Evidence:** `docs/project-interface.md:120` names a preset that CMake cannot read as something wrong. On a new computer CMake is not there, and a dry run must not install it into the folder of data. The exception covers only arguments, not settings.
- **Consequence:** one implementer writes a preset reader of their own, one fetches CMake into the cache of uv, and one ends with 0 in silence.
- **Correction:** "… whether an argument or a setting of the project is right, and SHALL then end with 0."

### 8. The scenario for a closed terminal lets wrong implementations pass

- **Where:** `spec.md:174-176`, `187-189`
- **Quote:** "After … the closing of its terminal, the tool SHALL stop the program"; "Started with `nohup`, it SHALL go on after the terminal is closed."
- **Evidence:**
  - No scenario covers the first sentence. If the tool starts Ninja in a session of its own, as `scripts/check.py:52` does for its steps, and does not handle SIGHUP, the tool dies and Ninja goes on. All scenarios still pass.
  - For `nohup`, a test that sends SIGHUP only to the tool proves too little, because a shell signals the whole process group. See assumption A.
- **Correction:** add a scenario: "**WHEN** the terminal of a running `devflow4qt build` is closed **THEN** no Ninja and no compiler of this build is running half a minute later." In the scenario with `nohup` say: "and SIGHUP reaches every process of the job".

## Minor

### 9. The arm64 scenario promises what `config.yaml` forbids

- **Where:** `spec.md:195-197`, against `openspec/config.yaml:10-11`
- **Quote:** "and the project is built". The rule says: "do not promise Windows, macOS, arm64 or Clang".
- **Also:** "SHALL say once" can mean once per run or once per computer. The second needs a stored state.
- **Correction:** "**THEN** the output says that the tool was not tested on this system, and the command goes on as on x64". In line 192 write "once in every run".

### 10. The stream of notices is open

- **Where:** `spec.md:142` and the other scenarios with "the output says"
- **Evidence:** standard error is fixed for the project, the commands, the last line and the untested system. It is not fixed for the notice about a missing `uv.lock`.
- **Consequence:** a script that reads standard output may get an unexpected line.
- **Correction:** one sentence for all: "Notices of the tool go to standard error; standard output holds only what was asked for and the output of the programs."

### 11. The place of the folder of data is named nowhere

- **Where:** `spec.md:87`, `129`; also absent from adr-0006 and `docs/project-interface.md:112`
- **Consequence:** a CI job that caches the programs and a user who wants to delete them need the path. Two implementers can choose different ones.
- **Correction:** name it in `docs/project-interface.md`, for example `$XDG_DATA_HOME/devflow4qt`, otherwise `~/.local/share/devflow4qt`, and refer to it here.

### 12. Printed lines can name files that are gone, and a dry run may print something else

- **Where:** `spec.md:73-74`, `86`
- **Quote:** "Pasted into a POSIX shell in the folder of the project, the line SHALL do the same"
- **Evidence:** the tried installation (`probes/…/dev-group-programs/`) writes a requirements file with `uv export` and installs from it. If that file is temporary, the printed line fails when it is pasted. Nothing says that a dry run prints the same lines as the real run.
- **Correction:** "No line SHALL depend on a file that the tool has removed. A dry run SHALL print the lines that a real run would print, as far as they are known."

### 13. Status 1 after a stop contradicts the rule for `run`

- **Where:** `spec.md:175`, against adr-0002 and `openspec/config.yaml:20-21`
- **Quote:** "SHALL end with status 1". adr-0002 says: "`run` ends with the status of the program that it has started."
- **Consequence:** a server that ends cleanly with 0 after Ctrl-C gives 1 by one text and 0 by the other. The exception in lines 176-177 covers only programs that must not be killed.
- **Correction:** "… with status 1, except `run`, which has a rule of its own."

### 14. A project needs more than the interface page says

- **Where:** `spec.md:11`, `45`, against `docs/project-interface.md:3`
- **Quote:** "A project needs one thing for the tool: a `CMakeLists.txt` that asks for Qt 6"
- **Evidence:** the CMake help for `project()` says that without a literal call CMake warns and pretends that there is one. So plain CMake builds such a project, while the tool refuses it even with `--project`. The note in the probe that CMake "demands" the call is too strong.
- **Correction:** keep the rule, and add "and calls `project()` itself" to line 3 of the interface page.

### 15. Three sentences belong to `check`

- **Where:** `spec.md:74-75` (logs), `97-98` (steps with 1 and 3), `161-163` (analyses)
- **Evidence:** only `check` is described with logs (`docs/project-interface.md:95`) and with independent steps. For analyses, "the defaults of CMake and CTest" give no number, because neither program starts them, so the default is undefined here.
- **Correction:** move the first two to the change `check`. Here write: "A command that starts other programs in parallel names its default in its own requirements."

## Assumptions, not proved here

- **A. Ninja and SIGHUP.** From memory of Ninja's source (`src/subprocess-posix.cc`), Ninja installs its own SIGHUP handler and so undoes the effect of `nohup`. It also puts each compile command into a process group of its own. If so, the tool must keep SIGHUP away from Ninja, and killing Ninja's group does not reach the compilers. Both can be solved, but try them before `design.md`.
- **B. Status 1 after Ctrl-C in a script.** Bash usually continues a script when a child handles Ctrl-C and exits normally. Then `devflow4qt build; devflow4qt test` would start the tests after an interrupted build. This is worth a try and a sentence in the help.

## Checked without remarks

- `--parallel` wins over `CMAKE_BUILD_PARALLEL_LEVEL`, as `spec.md:162` demands (CMake 3.28 help).
- Status 1 for a failed download and status 3 for a missing uv fit adr-0002.
- Programs in the folder of data and an untouched `.venv/` fit adr-0006.
- The limit at `.git` handles worktrees and submodules.
- The new row in `docs/project-interface.md` agrees with the requirement, and the point was removed from "Open".
- `--version` and the start without a command agree with `cli.py` and its tests.

## Limits of the check

- **Read completely:** the three changed documents, `AGENTS.md`, `DEVELOPMENT.md`, `README.md`, `openspec/README.md`, `openspec/config.yaml`, `docs/roadmap.md`, `docs/todo.md`, `docs/known-issues.md`, all of `docs/decisions/`, `src/devflow4qt/cli.py`, `tests/test_cli.py`, `scripts/check.py`, the notes of the five named probes, and `roots.py`.
- **Read in part:** the CMake 3.28 help and the Python wrapper of the `cmake` 4.4.4 wheel.
- **Not done:** no try in a temporary folder, because the allowed commands include neither `uv`, `cmake`, `ninja` nor a shell script. `openspec validate` was not run either. Statements about uv rest on the notes of the probes, and those about pre-commit and shells on general knowledge.
- **Seen besides the sources:** I also read `.agents-workdir/feat--add-cli/progress.md`, which holds the author's notes on this change.
