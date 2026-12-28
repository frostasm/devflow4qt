---
reviewer: codex:gpt-6.3-astra:high
date: '2026-12-27'
commits: 744cb7ef8bfd0bc0f6bca8c98169abb032d5af28
---

# Review of the design and tasks of `devflow4qt check`

**Verdict — revise before implementation.**

The five steps, two separate builds, reuse of the existing commands and distinction between automatic and named steps are sound. The design needs corrections before it is safe to implement.

The most serious problems are that the proposed ownership test can authorize deletion of somebody else's files, the lock can disappear while a build is still running, and the analyzer can both miss findings and reject clean code. There are also several places where the existing code cannot supply the information that the design expects.

I found **5 critical, 17 important and 3 minor findings**.

I reviewed `744cb7e`, including the corrections in `7bfc84a`, the verdicts of both requirements reviews, the project rules, the specifications and the implementation named in the request.

References to **design**, **tasks** and **check** below mean the files in `openspec/changes/0007-check/`. References to Python files mean `src/devflow4qt/`.

## 1. Critical findings

### C1. A CMake cache is insufficient proof that `check` made a folder

**Place** — design 58–60, check 236–270, D17, `folder.py:83–117,231–254`, `record.py:41–138`.

`find_owner()` answers whether a folder looks like a build of this project. That is a weaker question than whether this particular `check` may empty it.

There are three problems.

- A nonempty cache takes precedence over the record.
- `Owner.OURS` requires no record at all.
- `Owner.MOVED` includes a build of this project made at **any** other place, even when its relative place differs.

**Example.** Somebody copies `build/dev/CMakeCache.txt` into `build/check/asan`, which also holds unrelated files. There is no record of a run of `check`. The cache names the current project and another build folder. `find_owner()` returns `MOVED`. The folder is inside the project, so the design permits emptying it.

A plain CMake build at the exact destination also qualifies. With a link at `build`, this can contradict the explicit rule for folders outside the project in `docs/project-interface.md`.

**Proposed change.** Give `check` its own positive proof of ownership. Extend the record with the command and build name, or use a separate marker with that information. Require a regular, non-link record, the expected build name, and the expected relationship between the recorded project and folder. A cache may disprove ownership but must never establish it alone.

For the container case, verify the same relative place and the identity of the project as far as the file system permits. State the remaining assumption about a project copied together with its build folders. A copied text record alone cannot prove the history of a directory.

Keep the existing, weaker `find_owner()` for its existing callers.

### C2. The lock of `build/check` does not survive the death of the caller

**Place** — design 37, 57, check 268–284, `build.py:333–387,504`, `process.py:326–355,362–404,490–574`.

`folder.locked()` works because the keeper inherits the locked descriptor. The design adds a second lock, but the existing process interface passes only **one** lock to the keeper. `make()` passes the lock of the individual build folder.

**Example.**

1. `check` holds the parent lock and the lock of `strict-gcc`.
2. Ninja is compiling. The Python process of `check` receives SIGKILL.
3. The keeper still holds `strict-gcc` while stopping its processes. The parent lock is gone.
4. A second `check` locks the parent and begins emptying `strict-gcc`. It tries to acquire the individual lock only later, in `make()`.

This permits deletion during a live build. During analysis there may be no inherited lock at all.

There is another problem with simply giving every analyzer worker a lock. `_Request.pipe` in `process.py` is a single mutable field. Concurrent calls through `_below_keeper()` can replace each other's stop pipe.

**Proposed change.** Make the parent lock the lifetime lock of the entire command, inherited by every keeper working in its folders. Either pass a sequence of descriptors or use the parent descriptor instead of the individual one for these reserved builds. The latter is simpler if all other commands reliably refuse those folders.

Give concurrent workers independent stop pipes or supervise the analyzer workers together. Test SIGKILL of the parent followed immediately by another run, while the first keeper is still stopping programs.

The accepted exception for a file system without locks can stay.

### C3. Opening a folder for deletion does not tie the deletion to the earlier inspection

**Place** — design 57–61, check 236–254, `folder.py:141–158,191–205`, `record.py:67–84`.

Descriptor-relative `rmtree()` protects against some substitutions of symbolic links. It does not establish that the directory being removed is the directory whose ownership and contents were inspected.

`folder._open()` also follows a symbolic link. `read_record()` and `read_cache()` follow links when reading the supposed proof of ownership.

**Example.** Both folders pass inspection. Before the second is emptied, somebody renames `asan` and puts another real directory at its old name. Opening the name anew and using descriptor-relative deletion can remove that other directory perfectly safely as far as `rmtree()` is concerned.

A bind mount directly on the build folder is another case. Looking only for mount points *below* it misses the folder itself. A bind mount can have the same device number as its parent.

The proposed printed `find FOLDER -mindepth 1 -delete` has none of these guards. It can cross a mount and can operate on a directory substituted after the original run.

**Proposed change.**

- Open the parent and selected children without following links, before inspecting their contents. Retain those descriptors through cleanup.
- Read markers relative to the open directories. Check identity again against the names before deletion and before configuration.
- Refuse mounts **at or below** either selected directory. Decode the escaped paths in `mountinfo`. Check mount identity during descent where available. An unreadable mount table is uncertainty, not proof of absence.
- Check tracked files against the containing work tree, using the resolved location and literal paths. Do not let an inner repository hide a file tracked by the outer one.
- Do not print an unguarded recursive deletion as a repeatable command. Print an explanation or a guarded operation that performs the checks again.

Specify the limit of the guarantee. No sequence of inspections followed by recursive deletion provides an atomic guarantee against arbitrary concurrent renames and mounts. The design must say which changes it detects and when it refuses to continue.

### C4. The analyzer's header filter can suppress a real finding before the tool sees it

**Place** — design 73–75, check 184–206, D12.

The proposed expression assumes that clang-tidy matches normalized absolute names. It also assumes that a folder is an adequate description of the files that git tracks or would add.

Neither assumption holds.

**Example, tried.** With clang-tidy 18 and 20, I included the existing `tests/data/signal_at_default.c` using a relative `-include` argument. The diagnostic named `./tests/data/signal_at_default.c`. An absolute filter beginning with the project path produced status 0 with no finding. A filter matching `./tests/` showed the finding and produced status 1.

I also obtained a diagnostic with `../` still in its path.

A project in `/work/a+b`, `/work/lib[2]` or `/work/a.b` has another problem if its name is inserted into a regular expression without escaping it. A folder can contain both an ignored generated header and an ordinary header.

**Proposed change.** Use a permissive filter when the project has supplied none. Preserve an effective project filter. Decide membership afterwards, using the file's identity and its path relative to the actual compilation directory, the git selection, build destinations and disabled subtrees.

Use the regular-expression syntax accepted by LLVM where an expression is necessary. Do not generate a tree of directory expressions as the authority for which files count.

This also simplifies the design considerably.

### C5. A plain clang-tidy command cannot always reproduce the step's exit status

**Place** — design 73–75, 83, check 185–206, 365–375, D11, D12, D23.

The second review corrected the problem of ordinary warnings returning 0. The new promise still fails in both directions.

**Example 1, tried.** I used a read-only virtual filesystem overlay to present an existing source as a generated `main.moc` under the strict build. With `HeaderFilterRegex: '.*'` and `--warnings-as-errors=*`, clang-tidy 18 and 20 returned 1 for a finding solely in this file. The requirement says the step passes. The design retains this filter because it belongs to the project.

**Example 2, reasoned.** `a.cpp` and `b.cpp` include the same header. The finding is a warning for `a.cpp` and an error for `b.cpp`. The design permits the first source as the short command. That command returns 0 while the finding that fails the step is still there.

**Example 3.** The scenario “Finding that is still there” requires a nonzero status for a finding without saying that it is one which makes the step fail. “Findings that are no errors” explicitly allows such a finding with status 0.

**Proposed change.** Make the command use the same classification as the step. A small replay operation using the retained compilation information is the reliable solution. It can still start the project's clang-tidy directly and avoid a rebuild.

If D23 must retain a plain clang-tidy command, qualify the promise wherever the tool applies additional filtering. At least choose a source for which the finding is an error when one exists.

Change the scenario to say “a finding that makes the step fail”.

This needs a decision about the observable behavior. The design cannot satisfy the current combination of promises merely by improving the expression.

## 2. Important findings

### I1. The first half of `make()` is not a read-only preparation operation

**Place** — design 33–42, 46–52, 87, `build.py:318–365,437–475,545–572`.

`make()` calls `check_place()`, which refuses `build/check`. It then acquires a lock that can create directories, reads the existing cache and record, handles failed runs and chooses the Qt that the folder keeps.

All of these differ from a new build in a folder that `check` will empty.

It also discovers multiple configurations in `_accept()`, after configuring. `first_configuration()` is currently used on the dry-run path. The preset question does not reliably supply the generator as a cache variable. `tests/test_presets.py` even checks that a preset naming Ninja need not have `CMAKE_GENERATOR` in its returned values.

**Example.** `strict-gcc` is valid, the `asan` preset selects `Ninja Multi-Config`, and formatting has work to do. The existing flow can discover the refusal after formatting and the strict build.

**Proposed change.** Extract the preparation of a **new** build, taking the selected programs, build, options and environment, with `Found(Content.NEW, {}, None)`. Return the actual plan consumed by execution. Resolve the effective generator separately where it is knowable.

Keep normal folder inspection, retry handling and locking in the existing command path. Make authorization for the exact reserved destination explicit. Retain all the other location checks.

Do not run the preparation twice. Anything knowable only during actual configuration becomes a step failure, never a late 2 of the whole command.

### I2. Program resolution and validation need independent results

**Place** — design 34–36, check 78–97, 111–134, 216–234, `programs.py:111–148,202–240`, `testing.py:187–197`.

`find_programs()` raises on the first unsuccessful installation. A single call cannot describe the programs of all the steps after one installation fails.

The version of an unconditionally pinned program can be known before installation. Calling `Steps.check_cmake()` only after installation can hide a known unsupported version.

**Example.** The project pins CMake 3.22.6, its Ninja is missing, and the network is unavailable. The run already has a reason for 2. An installation failure must not replace it with 1.

Likewise an unavailable clang-tidy must not prevent examination of a bad formatter setting or `--qt-path`.

**Proposed change.** Resolve versions and validate known minimums first. Install each required program once, keeping its result and the list of steps needing it. Continue independent validation. Apply 3.24 to the strict build and 3.21 to an ASan-only build. Distinguish missing uv (3), failed installation (1), and invalid project settings (2).

Specify the precedence when an independent preparation failure has already been established and a later build failure prevents its step from starting.

### I3. A test error can turn a successful strict build into a failed build

**Place** — design 52, check 27–37, 74–80, 136–141, `testing.py:208–229,291–331`, `build.py:382–387`.

A distinct exception for “no test” is useful but insufficient. `before_building()` can also fail while reading test files, listing tests or validating them. Any uncaught exception stops `make()` before compilation.

**Example.** CTest cannot list the tests of the strict build. If this exception escapes the shared call, the command can classify `build` as failed and suppress `asan` and clang-tidy. The corrected scenario requires a failure of the test steps.

**Proposed change.** For the strict build, make compilation independent of every test-only operation. The simplest option is to do strict test discovery after a successful build. This build must compile anyway.

For `asan`, retain early discovery where `ctest.is_decided()` establishes absence without compiling. Distinguish absence, discovery failure, and tests registered with none passing.

Record the successful strict build before entering the test operation. A test exception must never undo that result.

### I4. The ASan check lacks the information needed to identify tested targets

**Place** — design 52, check 143–162, D15, `cmake.py:219–238,281–305`, `ctest.py:120–139,517–528`, `testing.py:307–315`.

`ctest._tests()` discards `command`. `ctest.Test` has no program. The list obtained before building can be reused afterwards even when the executable did not exist at the first question.

The CMake model lists executables and compiler flags but does not identify which targets actually participated in the default build.

**Example.** A sanitized C library and an executable excluded from the default build have the sanitizer. The tests run only an unsanitized C++ executable. Looking at all targets, or at the cached test list without its commands, can give a false success.

A test using `cmake -E env … program` also has a first command which is not the program under test.

**Proposed change.** Preserve the optional command of each CTest entry. Match executable paths to file-API artifacts. Refresh discovery after building when the earlier answer could not identify the program. Exclude disabled tests from evidence that a program was run.

Define what counts as an identifiable test program, including common launchers, and how uncertainty is reported. Arbitrary scripts cannot be analyzed reliably. Use early rejection only when absence of instrumentation is already certain.

Retain D15's accepted rule that some programs may lack the sanitizer.

### I5. The proposed environment removal does not remove every use of the caller's values

**Place** — design 48–50, check 321–330, D16, `sanitizers.py:44–64`, `presets.py:233–253,311–336`, `testing_variables.py:92–108`, `process.py:73–84`.

`Command.changes` affects the child environment. Several decisions are made earlier from `os.environ`. `Variable` pieces are expanded against that original environment.

**Example.** With `CXXFLAGS=-w`, `sanitizer_variables()` constructs a value beginning with `Variable("CXXFLAGS")`. Merging a removal before this value restores `-w`. Merging it afterwards removes the sanitizer flags as well.

`_parts_of_values()` constructs another preset question from a mapping of present variables. Omitting a removed variable from that mapping does not remove it from the actual caller environment.

**Proposed change.** Introduce one effective caller environment for the whole `check` run. Use it for decisions, every preset question, variable expansion, configuration, building, testing and analysis. Distinguish removal of caller values from values deliberately supplied by a preset or the tool. Keep the printed changes relative to the real caller.

Set `CCACHE_DISABLE=1` with an explicit precedence rule. Test a preset that reads `$penv{…}` and one that sets its own value.

### I6. The Qt of `dev` needs a read-only query of its own

**Place** — design 49, check 305–319, `found.py:118–129,153–212`, `qt_ways.py:34–61`, `qt_choice.py:212–276`.

`look_into()` rejects foreign and moved folders. The design says a foreign folder supplies no Qt. `kept_qt()` can return an object whose Qt has disappeared. Its `certain` property then returns `None`, which also resembles a build without a chosen Qt.

**Example.** The record of a configured `dev` names a removed Qt. The cache contains no alternative. `check_names()` need not raise. Falling back to another Qt would violate D07.

A preset can also put `dev` in `out/local`. Reporting `build/dev` as the origin is wrong there.

**Proposed change.** Query `dev` only for builds still needing a Qt, once per run. Read ownership, configuration state and the recorded Qt without taking over retry options or invoking the normal advice for removing a folder. Explicitly distinguish absent, foreign, configured without Qt, valid Qt, and a formerly configured Qt that is gone. Check the latter against the actual installation and return 2 with the real folder and `--qt-path`.

### I7. The precedence of strict settings is right in principle but incomplete in code

**Place** — design 46–48, check 287–303, `build_choice.py:89–133`, `cmake_commands.py:214–233,279–325`.

The proposed precedence is correct according to the revised requirements. For `strict-gcc`, caller `-D` wins over the project's preset, which wins over the tool's defaults. The preset-only `asan` rule is different.

The current implementation returns a preset `Build` with no tool build type. `_settings()` tests the truth of an existing value, which loses the distinction between an explicitly empty value and an absent one. The compiler default code examines command-line options and the original environment without a complete account of the preset.

**Example.** A preset explicitly selects an empty build type or a compiler through its environment. A new default can override the former or change the evaluation of the latter.

**Proposed change.** Pass a mapping of defaults for this build explicitly. Fill only absent keys after inspecting effective preset settings and the final typed `-D` values. Apply compiler defaults using both cache and environment choices. Keep `strict-gcc` out of the public list of built-in builds.

Also specify what happens when a preset or `-D` disables export of compilation commands. A missing database must not turn an intended analysis into a success.

### I8. Cleanup can invalidate a run that has already passed preparation

**Place** — design 34–38, 60–61, check 236–238, `suggest.py:209–243`, `programs.py:310–360`.

The list of protected inputs is incomplete. It also has to be checked across **both** destinations.

**Example.** A preset includes a Conan-generated preset file in the old ASan folder. Preparation reads it successfully. Cleanup removes it. CMake then evaluates the preset again and fails.

Other examples include the current working directory below a selected folder, a formatter definition file, an executable named by the preset, or an installation of a tool under a project-local `XDG_DATA_HOME`.

The existing installation code can also create its data folder and write `.gitignore` inside the project before the folder checks.

**Proposed change.** Collect the known inputs of the whole run and compare them with every selected destination before deletion. Include intermediate links, program paths, the caller's current directory, preset inputs, toolchain files, Qt, formatter definitions and installation locations.

Refuse an unsafe overlap. Qualify “nothing that this run needs” to cover inputs the tool can identify. Arbitrary files that project code will read in the future cannot be predicted without running it.

### I9. Recovery after an interruption is incomplete

**Place** — design 59–61, check 268–270, `record.py:171–177,190–209`, `found.py:393–408`, `folder.py:103–109,238–241`.

Removing the record last is necessary. It does not cover every interruption.

**Example.** The first write of the record is interrupted before its atomic replacement. Only a temporary record exists. Alternatively, CMake is killed with a partially written, nonempty cache that lacks `CMAKE_HOME_DIRECTORY`. `home_of()` then ignores the valid record.

Another interval lies between emptying `asan` at the start of a run and actually using it. The strict build or the project can put files there meanwhile.

**Proposed change.** Define an interruption-safe sequence for claiming an empty folder, publishing its ownership proof, clearing old contents and entering configuration. Preserve the proof until the last old entry is gone. Recognize only the tool's precise temporary-file pattern. Recheck the expected empty state before starting each build.

Test interruptions during initial claim, record replacement, cache creation, deletion of each kind of entry, and between builds.

A refusal discovered after deletion has begun cannot promise that nothing changed. Separate inspection refusals from failures during cleanup.

### I10. The requested order does not guarantee immediate refusal of a concurrent run

**Place** — design 33–38, 57, check 279–284.

The design performs git queries, program installations and validation before trying the parent lock.

**Example.** One check is building. A second check needs a different, uninstalled analyzer. It can spend minutes attempting installation before it reports that the first check is running.

**Proposed change.** Once the project and the requested need for a build are known, try the existing parent lock without waiting. For a new destination, avoid creating it until the non-destructive checks have passed. Acquire and verify the final lock before cleanup.

Retain the exception for `check format`. With no available locking support, issue the promised notice and continue with the same ownership protections.

### I11. The formatter needs separate selection, preparation and execution

**Place** — design 34–36, 65, check 19–25, 47–60, 99–109, 216–218, `formatting.py:116–135,168–187`, `sources.py:121–136,353–368`, `clang_format.py:62–99`.

The proposed `look()` selects and runs formatters. The command needs these operations at different points.

`select(project, None, …)` raises 2 for no files, no settings and no repository. These cases have different meanings in `check`. Configuration can exclude every file, and some exclusions are discovered only during formatting.

**Example.** A repository has `.clang-format` with `DisableFormat: true`. `check format` should return 2 before cleanup. An automatic run should leave the step out. A run with an ignored-only selection must never report a pass for zero files.

A missing git executable presents a further problem. The existing selector asks for git before it can establish whether either step has settings.

**Proposed change.** Share three operations between the commands. First obtain candidate files and reasons for absence, then validate settings, then format the prepared selection without replacing files. Retain the formatter's prepared state and its temporary resources through execution, or explicitly revalidate them.

Define how a named step with zero files discovered only during execution fails. Extend the wording of “Chosen steps” beyond configuring and building to include such late discoveries.

Keep the existing format command's behavior, including its separate replacement checks.

### I12. The compilation database needs a compatibility and completeness rule

**Place** — design 69–71, check 164–182, D12–D13.

CMake 3.24 and 3.25 are allowed by `check`. The `output` field of `compile_commands.json` was added in **CMake 3.26**, as confirmed by the installed CMake release notes.

An entry's file and object can be relative to `directory`. A database can contain several entries for one source. An object can exist for a different target or be absent because the project removes intermediate objects.

**Example.** A project pins CMake 3.25 and compiles `common.cpp` for two targets with different definitions. One target is excluded from the default build. A lookup by source alone can select both commands, neither command, or the wrong one.

The unity test has a related hole. One target compiles `common.cpp` directly, another hides it in a unity source with different definitions. The condition “has no entry of its own” misses the second compilation.

**Proposed change.** Work with compilation entries, including their directories and individual outputs. Support a parsed `-o` fallback for older CMake. Preserve distinct built variants. Detect unity membership before discarding generated entries. Do not treat an unreadable or structurally unusable database as an empty selection.

Use separate outcomes for an intentionally omitted source, an unbuilt entry, a hidden unity compilation and insufficient information.

### I13. One question containing all compiler options is unreliable

**Place** — design 70–72, check 165–174, D20.

**Tried.** With clang-tidy 18 and 20:

- `-Wduplicated-cond` alone produced status 0 and no diagnostic naming the option in the normal output of the restricted check.
- Adding `-fno-canonical-system-headers` produced a locationless `unknown argument` error naming that option.
- `-fanalyzer` produced another spelling, with a suggested replacement.
- A diagnostic probe using `-Werror=unknown-warning-option` exposed the otherwise hidden warning option as well.

The two options in the corrected scenario therefore cannot both be identified by the proposed search for “unknown argument”.

Combining unrelated commands also combines conflicting `-std`, `-x`, target, include and forced-include arguments. A large build can exceed the system's argument limit.

**Proposed change.** Parse the commands into argument vectors, preserving option operands and their order. Probe the selected clang-tidy version on bounded groups of relevant options in compatible compilation contexts. Include unknown warning diagnostics. Remove complete unsupported options, repeat when necessary, and keep a single notice listing them.

Probe C and C++ according to the actual compilation language, including overrides. Do not require a separate system clang of a possibly different version.

### I14. Precompiled headers require an explicit policy

**Place** — design 70–73, D20, tasks 2.7 and 3.4.

Removing `-Werror` solves only one class of precompiled-header failures.

The installed CMake compiler modules show materially different forms. GCC uses `-include` with a generated header and a `.gch`. Clang can use `-Xclang -include-pch -Xclang FILE` together with the textual header.

**Example.** A project is built with one version of clang and analyzed by another. The precompiled binary is incompatible. The analyzer fails even though it could parse the original header. Removing all forced includes instead can make analysis miss definitions or fail in otherwise valid sources.

**Proposed change.** Where CMake supplies both forms, remove the binary PCH operation and preserve the textual inclusion. Leave ordinary forced includes intact. Define the failure and advice when the original header cannot be recovered.

Test an actual GCC PCH and a Clang PCH, including different compiler and analyzer versions, and a mixed C/C++ project.

I inspected the CMake modules and reproduced rejection of an invalid PCH input. I did not build a real PCH during this review.

### I15. The diagnostic parser and duplicate suppression can change the result

**Place** — design 75–76, 88, check 184–214, 343–348.

The proposed diagnostic grammar is incomplete.

**Tried.** clang-tidy prints promoted findings with a suffix such as `[modernize-use-nullptr,-warnings-as-errors]`. It prints locationless compiler errors with `[clang-diagnostic-error]`. It can print compiler errors carrying other `clang-diagnostic-*` names. Analyzer reports also have notes, excerpts and carets.

An error can therefore have a check-like name. Searching only for errors without one is insufficient.

**Example.** Two sources report the same header finding with different `WarningsAsErrors` settings. Keeping the first finding loses a later error. Keeping the raw bracketed names makes the two appear different. A nonzero exit caused entirely by an excluded generated finding must also be distinguished from failure to read the source.

**Proposed change.** Parse diagnostic groups, separating the principal diagnostic, promotion marker, notes, source excerpts and process diagnostics. Normalize the identity of a finding before deduplication. Combine severity across all contributing sources and retain an appropriate source for replay.

Treat compiler errors, incomplete analysis and unexplained failure statuses as failures regardless of the finding filter. Allow excluded promoted findings to explain a nonzero process status.

Print each finding once. Provide final severity counts after all relevant sources have answered.

### I16. Configuration inspection cannot always distinguish the project's choice from a default

**Place** — design 69, 73, check 185–202, 216–234, D12, D14.

Comparing `--dump-config` with the default loses the distinction between an omitted key and an explicit value equal to the default.

**Example.** clang-tidy 18 has an empty default `HeaderFilterRegex`. A project writing that empty value explicitly can mean to exclude headers. The design replaces it with a filter for the project.

**Tried.** Both 18 and 20 accepted `HeaderFilterRegex: '['` in `--dump-config` and `--verify-config`. It silently suppressed the included-file finding in my probe. With an invalid key in a discovered settings file, both could return 0 and report an error on standard error while dumping fallback settings. The proposed `Error parsing` check is useful for this latter case.

A configuration containing only a misspelled positive check after `-*` also yields no enabled checks. That is different from deliberate exclusion.

**Proposed change.** Define the meaning of an empty header filter explicitly. Test actual enabled checks with the analyzer, including inherited settings. Distinguish invalid keys and invalid options from unknown check names. Check effective settings again if they change before analysis. Never silently accept fallback settings.

For settings that the analyzer itself accepts without diagnostics, qualify what “wrong settings” can promise or add a reliable validation method.

### I17. Progress and stopping require more than an ordered callback

**Place** — design 76, tasks 1.3, `formatters.py:94–136`, `process.py:490–588`, check 339–348, modified `cli` job rule.

`at_once()` waits for the futures in submission order. Changing it to call an ordered callback cannot by itself report how many have finished. The ordinary `ask()` limit is 60 seconds.

**Example.** Source 1 needs three minutes. Sources 2 through 100 finish in twenty seconds. An ordered callback has no result to report during the first minute. The ordinary question timeout can fail source 1 before it finishes.

The current worker pool also caps the count at eight, irrespective of the CPU allowance or `CMAKE_BUILD_PARALLEL_LEVEL`.

**Proposed change.** Count completed futures independently of the order in which findings are emitted. Use timed waits in the main thread, with progress from a monotonic clock, and a duration policy suitable for real translation units. Keep ordinary formatter limits separate.

Use `-j`, then a positive `CMAKE_BUILD_PARALLEL_LEVEL`, then the available processors for analysis. Ensure that worker exceptions and signals stop outstanding processes without waiting for another long analysis to finish.

## 3. Results, last line and shorter commands

### I18. The step names, test names and preset names must be separate

**Place** — design 14–16, 81–83, `suggest.py:47–98`, `testing.py:155–162,221–229,329–330`, `testing_result.py:134–190`.

The generic `Arguments` record already uses `names` for tests. `suggest()` emits `--preset` for a non-default preset. The test failure code replaces `names` with failed test names.

**Example.** Passing the arguments of `check test asan` into `_Steps` can cause it to look for tests called `test` and `asan`. Reusing the test failure suggestion can produce `devflow4qt check io`. Passing the internal build name through `Arguments.preset` can produce an invalid `check --preset strict-gcc`.

**Proposed change.** Preserve the original user invocation independently of the two internal build requests. Give the test operation an empty test selection. Return structured test results with failed names, counts and commands before rendering advice.

Use the original invocation for the whole-run retry. Construct a new step selection for a partial retry without changing its build options.

The existing `suggest()` is still useful for quoting and locating the executable.

### I19. The result model needs an explicit transition and output contract

**Place** — design 36–40, 81–83, check 78–97, 332–363, `cli.py:356–408`, `output.py:27–66`.

The five end states and the aggregate status rule are appropriate, but several transitions remain unspecified.

The CLI treats any ordinary return as status 0. A command that returns a failure summary as a string will therefore pass. An unmodified `ToolError` can preserve status 2 after work has begun.

`Stopped` is a `BaseException`. The generic CLI prints only the signal and `Stopped.text`. The design must add the active step there.

**Example.** `format` fails, `build` cannot run without a compiler, and the remaining steps are suppressed. The final status must be 1. Both earlier reasons must remain visible. The command must be that of the original run. A generic final “build failed” message loses the useful distinction.

**Proposed change.** Specify these rules in `check_result.py`.

| Situation | Result |
|---|---|
| Established wrong argument or applicable setting before work | End with 2 |
| Automatic step has no input | Left out |
| Named step is known to have no input before work | End with 2 |
| Named step is found to have no input later | Failed, 1 |
| Required external prerequisite missing | Could not run, 3 |
| Installation fails or the reason is uncertain | Failed, 1 |
| Strict build fails or cannot run | Suppress its selected dependants |
| No step passes in an actual run | Never 0 |
| Request to stop | End with 1, name the active step |
| Dry run | 0 or 2 under the CLI rules |

Emit the start and finish lines at the actual boundaries, repeat the finished lines together, then let the CLI print exactly one final line. Return the success string or raise a final `ToolError` with the aggregate status. Preserve the failing program, actionable reason, named-step limitation, changed-file warning and one retry command.

`LostOutputError` should escape the ordinary per-step recovery logic.

### I20. Short build and test commands need the actual commands that ran

**Place** — design 51, 83, check 365–383, `cmake_commands.py:89–135`, `testing.py:261–289`, `testing_result.py:155–190`, `ctest.py:561–604`.

The proposed abbreviated CMake and CTest commands omit information that affects what they run.

**Example.** A Release-only test is called `Parser/Numbers.reads(1+1) $x`. A bare `ctest -R` can select nothing or other tests. Without `-C Release`, it can see no tests. CTest normally permits an empty selection with status 0.

An ASan test can also require the preset environment, `QT_QPA_PLATFORM=offscreen` and the UBSan options added only to the CTest command.

A failed configuration has no usable build system in which `cmake --build` can continue.

**Proposed change.**

- Retain the actual `Command` for building and the actual CTest command, including program paths, environment changes, working directory, build type and jobs.
- Use `ctest.expression()` and its size check for failed names. Add `--no-tests=error` where supported. Specify a fallback for many failures or unrepresentable names.
- Print commands that work from the original invocation directory, or explicitly change to the project first.
- Offer continued compilation only after successful configuration. After configuration failure, offer configuration followed by building or the whole-run retry.
- Combine Ninja's existing `--quiet` and `-k 20` behind one `--` separator.

The last line remains the retry of `check`. These shorter commands belong beside the particular failure.

### I21. The changed-file measurement begins too late

**Place** — design 34–40, check 385–390, D21, `sources.py:353–385`.

The first snapshot follows program installation, validation and cleanup. The requirement says between the beginning and end of the run.

**Example.** An installation takes five minutes. During this time somebody changes a source file or `.clang-tidy`. The current design can miss the change entirely.

The existing source selection also filters by language. It cannot serve unchanged as a list of every file that git names.

Size, time and inode can miss an in-place edit whose original modification time is restored.

**Proposed change.** Take a separate, unfiltered git snapshot during initial selection and compare it with a fresh one at the end, including additions and removals. Include high-resolution change time or use content comparison where the stronger guarantee is required. Exclude the command's own build products.

Specify what happens when the second git query fails. A missing comparison must not be reported as proof of an unchanged project. Keep D21's decision about the exit status.

### I22. The dry run cannot simply omit the folder and result stages

**Place** — design 42, check 400–406, `cli` “Dry run”, `build.py:390–461`, `foretell.py`.

The dry run must print the folder commands and describe which steps are selected, left out or uncertain. Omitting stages 5 and 8 removes the obvious places for both.

It must also return 2 for visible invalid settings while remaining successful when a program is missing.

**Example.** A selected build folder is an existing symbolic link and no formatter is installed. The link can be detected without modifying anything. Another project has no installed CMake and an included preset. `check` knows its destination even though it cannot determine all preset settings.

**Proposed change.** Run the non-mutating part of folder inspection and planning. Never create, lock for writing or empty a folder. Render the planned operations and use the known `build/check/<name>` destinations. Report unavailable settings, tests and compiler information as unknown.

Use settings-only queries where permissible. Do not analyze or format a project source, ask CTest to enumerate tests, or install a program. Do not calculate an actual-run failure from the absence of passed steps.

## 4. Minor findings

### M1. Compiler and warning reporting need a defined unit

**Place** — design 53, check 298–303, 332–333, `cmake.py:219–238,281–292`.

A target can have several languages and several compilation groups with different flags. Compiler ID and version are optional members of the file API.

**Example.** A library has C files compiled with `-Werror` and C++ files with a later `-Wno-error`. Naming one compiler and treating the target as wholly strict is misleading.

**Proposed change.** Inspect the ordered effective flags of each relevant compilation group. Report a target once when any relevant group lacks the general warning policy. Distinguish general disabling from accepted individual warning exceptions. Name differing compilers by language and say when the version is unknown.

### M2. Help still makes conflicting promises about retained folders

**Place** — check 236–238, 392–398, `docs/project-interface.md:118,132`, `cli.py:50–55`, tasks 4.1.

A stopped run leaves files, and a subsequent partial run can leave another build's old reports. “Nothing is kept of one that was stopped” is misleading. The current overview also says the tool never removes a build folder.

**Example.** A user stops `check`, sees the build files, then runs `check format`. The files and old reports remain.

**Proposed text.**

> A stopped build is not resumed. Its files can remain until the next check that uses this build. That check removes everything in its folder, including changes to fetched libraries. Reports in other build folders can belong to earlier runs.

Update the overview as well as the command help. Include the warnings-as-errors workaround from D09.

### M3. The analysis command needs a supported-version policy

**Place** — design 69–73, tasks 2.6, D14, adr-0006, `programs.py:32–45,232–240`.

The project can pin an older clang-tidy. The design relies on particular inspection options and output forms but names no earliest supported version.

**Example.** A project pins a version that lacks one of the inspection operations. Treating the unknown command-line option as a broken settings file blames the project incorrectly.

**Proposed change.** Establish the earliest tested compatible version or detect the necessary capabilities. If a version cannot meet the requirements, reject it before the first step with the version, origin and remedy, as for gersemi.

## 5. Requirement-by-requirement assessment

The following is my coverage check of all 27 requirements. “Covered” means I found no independent design defect for the stated rule. Some covered rules depend on repairs identified elsewhere.

| Requirement | Assessment | Findings |
|---|---|---|
| Check | Open — honest success and permitted changes | C1–C4, I8, I19 |
| Steps of a project | Open — empty selections and separate discovery | I3, I11 |
| Files that only git can name | Open — selection errors differ from those of `format` | I11 |
| Chosen steps | Open — late absence and separate argument types | I11, I18 |
| After a failure | Open — independent failures and blocked dependants | I2, I3, I19 |
| Step format | Open — selection, validation and zero files | I11 |
| Step build | Open — version, defaults and generator | I1, I2, I7, I20 |
| Step test | Open — separate result from shared build | I3, I18 |
| Step asan | Open — actual programs and instrumentation | I4, I5 |
| Step clang-tidy | Open — compilation entries and compiler options | I12–I14 |
| Findings of clang-tidy | Broken — real findings can disappear | C4, I15 |
| Findings that are errors | Broken — severity across sources and replay | C5, I15 |
| Wrong settings of a step | Open — completeness and timing | I1, I2, I11, I16 |
| Folders of the check | Broken — ownership and deletion | C1, C3, I8, I9 |
| Folders without an answer of git | Covered in principle — use a distinct git result | C3 |
| One check at a time | Broken — parent lock lifetime | C2, I10 |
| Settings of the builds | Open — effective defaults and presets | I7 |
| Warnings that are no errors | Open — partial targets | M1 |
| Qt of the builds | Open — missing versus absent Qt | I6 |
| Variables that would hide an error | Broken with existing environment handling | I5 |
| Result | Open — boundaries, interruption and final status | I3, I19 |
| Output of clang-tidy | Open — diagnostic groups and timed progress | I15, I17 |
| Last line | Open — correct invocation and result rendering | I18, I19, I21 |
| Shorter ways after a failure | Broken — analyzer and CTest command equivalence | C5, I20 |
| Files that change during the check | Open — measurement interval and coverage | I21 |
| Help of the check | Open — stopped and retained builds | M2 |
| Dry run of the check | Open — omitted planning and output | I22 |

The change to the `build` capability is appropriate. It needs the narrow destination authorization in I1. The change to the `cli` capability needs the worker-count implementation in I17.

## 6. Corrections of the second requirements review

I agree with the corrections concerning the following points.

- A named step with no tests discovered during configuration fails independently.
- A failed or unavailable strict build suppresses the subsequent dependent steps.
- After a failed strict build the last command is the original invocation. This resolves the earlier problem of accidentally requesting tests in a project without them.
- An independent installation failure belongs to the step that needs the program.
- The Ninja failure limit is twenty.
- Nested builds made by `ExternalProject` do not by themselves prevent another check.
- An explicitly empty `WarningsAsErrors` uses the default policy.
- The project can weaken warning treatment, and the result must say so.
- The no-lock exception is made explicit.
- The result of a changed project keeps its exit status.

The following corrections still need work.

| Correction | Remaining problem |
|---|---|
| `MOVED` and the container scenario | The current ownership function accepts unrelated placements. C1 |
| Mounted directories and `git ls-files` | The inspection and deletion must refer to the same directories. C3 |
| Programs of tests must have ASan | The current CTest representation discards their commands. I4 |
| Unknown compiler options | The two named examples require different diagnostics. I13 |
| Header filter and generated files | The project's filter can include files that the step must exclude. C4, C5 |
| Header finding shared by several sources | The first source need not reproduce the failing severity. C5 |
| Commands for a failed build | Configuration failure leaves no usable incremental build. I20 |
| Help about interrupted runs | Physical retention differs from reuse. M2 |

I would retain the rejected decisions about user files deliberately left in a verified build of `check`, unavailable locks, partial sanitizer coverage, intentionally disabled command export, unsupported GCC options and changed files. The defects above concern whether the design can implement those decisions safely and honestly.

## 7. The smallest cuts through the existing code

**One call for the strict build and tests, and another for ASan, is feasible.** It requires a few narrower interfaces.

| Existing component | Smallest useful change |
|---|---|
| `build.make()` | Extract preparation of a new build and execution of the resulting plan. Keep normal existing-folder handling in its current path. |
| `Build` and `choose_build()` | Accept a destination and command-specific defaults independently of the public built-in names. |
| `cmake_commands.py` | Merge absent defaults, preset values and caller options. Produce one list of native build-program arguments. |
| `Steps` | Retain the existing hooks. Allow `check` to record completion of the build before invoking the test operation. |
| `testing.py` | Expose prepared test discovery and execution. Give absence a distinct result. Use an empty test selection. |
| `ctest.py` | Preserve the optional executable command and support a refreshed listing. |
| `testing_result.py` | Return structured counts and failed names before rendering the ordinary `test` advice. |
| `process.py` | Support the lifetime lock and safe cancellation of concurrent work. |
| `formatting.py` | Separate selection and settings validation from execution and replacement. |
| `suggest.py` | Keep the user's invocation separate from internal builds and failed test names. |

I would implement the run in this order.

1. Parse and validate arguments, find the project and normalize the selected steps.
2. Detect an existing conflicting check as early as possible.
3. Obtain the initial git snapshot and input selections. Handle absence and git errors separately.
4. Resolve programs, validate known versions and settings, and prepare both new-build plans. Finish the independent checks even after a preparation failure.
5. For a dry run, inspect without mutation, print the plan and stop.
6. Acquire or retain the parent lock. Verify every selected destination, ownership proof, git answer, mount and known input before emptying anything.
7. Empty the selected destinations safely and establish their recoverable state.
8. Run `format`.
9. Execute the strict build. Publish its result. If successful, execute its requested tests.
10. Execute ASan when eligible, with its own discovery and instrumentation checks.
11. Execute clang-tidy when eligible.
12. Compare the final git snapshot, print the grouped results and the final line. Release the lifetime lock only when the associated processes have ended.

This order permits `format` to fail without stopping the builds, and `test` to fail without suppressing ASan or analysis.

## 8. Tasks and parallel implementation

I compared the scenario names mechanically with `tasks.md`. **All 75 scenarios of `check` occur once in group 3.** The additional analyzer jobs scenario of `cli` is assigned too.

The main problem is that several necessary changes fall between tasks.

### Tasks that need splitting or moving

| Task | Problem | Proposed change |
|---|---|---|
| 1.1 | Assumes commands can be built without knowing the result data | Define structured step outcomes, original invocation and retry inputs first |
| 1.2 | Owns orchestration but lacks the preparation and transition contract | Add the status matrix, selected-step closure and interruption tests |
| 1.3 | Ordered callbacks alone do not implement progress or cancellation | Separate scheduler, timed progress and process lifetime |
| 2.1 | `look()` combines operations needed at different times | Split preparation from read-only execution |
| 2.2 | Ownership, locking, mounts and recursive deletion are too much for one task | Split ownership and inspection from deletion and recovery |
| 2.3 | Depends on 2.2 and currently mentions only planted faults in cleanup | Add faults in process supervision and lock inheritance |
| 2.4 | Changes the core of three existing commands at once | Separate new-build preparation, defaults, execution and native build options |
| 2.5 | Mixes file API changes, instrumentation and CTest discovery | Split model extraction from test discovery and result handling |
| 2.6 | Combines program installation, settings inspection and output parsing | Keep installation separate from analyzer behavior |
| 2.7 | The largest task, with too many independent failure modes | Split file membership, compilation entries, option translation, execution, diagnostics and replay |
| 3.1/3.2 | Building is assigned before its settings are settled | Implement settings and preparation before executing the builds |
| 3.4 | Nineteen scenarios in one integration task | Divide by settings, compilation, findings, replay and progress |
| 3.5 | Folder safety is integrated too late | Establish a tested folder operation before real build integration |
| 3.6 | Result behavior is discovered too late | Implement representative end-to-end status and retry tests with the first real steps |
| 3.7 | Dry-run behavior affects every preparation interface | Require each component to demonstrate its dry-run behavior when introduced |
| 4.1 | Documentation and changelog are postponed | Update user-visible documentation with the relevant behavior, as `DEVELOPMENT.md` requires |

Add explicit tasks for `process.py`, `ctest.py`, `testing_result.py`, `testing_variables.py`, preset environment handling, ownership records, retry construction and the unfiltered git snapshot. The module table currently omits several of these.

### Work that can go in parallel

After agreement on the preparation and result interfaces, I would use three implementers as follows.

| Implementer | Own files | Work |
|---|---|---|
| A — execution and safety | `check_folders.py`, `folder.py`, `record.py`, `process.py`, `keeper.py`, `at_once.py` | Ownership, cleanup, lock lifetime, cancellation and scheduling |
| B — builds and tests | `build.py`, `build_choice.py`, `cmake_commands.py`, `cmake.py`, `sanitizers.py`, `presets.py`, `testing.py`, `testing_result.py`, `testing_variables.py`, `ctest.py`, `check_builds.py` | Preparation, strict settings, Qt, ASan, test results |
| C — files and analysis | `sources.py`, `formatting.py`, `formatters.py`, `clang_format.py`, `gersemi.py`, `programs.py`, `data/programs.json`, `clang_tidy.py`, `analyzing.py` | Selection, formatter reuse, installation and analysis |

Finish the extraction of `at_once()` before A and C work independently. Its current imports in both formatters and their tests mean that it is not initially a change to just one file.

Reserve `checking.py`, `check_result.py`, `cli.py` and `suggest.py` for one integrator. Give each implementer separate test modules. Allocate shared test helpers deliberately.

With two implementers, combine execution and orchestration under one owner and schedule the build and analyzer integrations successively with the other. The existing assertion that all parts of group 2 are independent is too strong.

### Missing tests of particular value

- An ordinary CMake cache copied into each reserved destination.
- A partial cache and an interrupted first record write.
- A directory exchanged for another directory, a link and a bind mount between inspection and deletion.
- A mount on the destination itself, including a path containing spaces.
- SIGKILL followed by a second run before the previous keeper has finished.
- A failed formatter alongside a missing compiler and an independently failed analyzer installation.
- A bad ASan argument or preset discovered before any formatting.
- Strict discovery failure followed by successful compilation and analysis.
- CTest commands unavailable until after building, disabled tests, wrapped programs and excluded targets.
- CMake 3.24 or 3.25 compilation commands without `output`.
- Two targets compiling the same source with different definitions.
- A direct and a unity compilation of the same source.
- A project path containing regular-expression metacharacters and a relative header path containing `..`.
- A generated `.moc` included by an ordinary source with an explicit broad project filter.
- One header finding with different severity in two sources, in both processing orders.
- A slow first translation unit with many later units already finished.
- Pasting each class of short command from a project subdirectory.

## 9. What can be simpler

I would remove or avoid five things.

1. **The generated directory expression for headers.** Use exact file membership after receiving diagnostics.
2. **Two separate implementations of build preparation.** Prepare once and consume the plan.
3. **A test-discovery question before the strict build.** It cannot save the compilation that this step owes the user.
4. **Repeated use of the existing-folder recovery machinery for `check`.** Its selected build folders always start fresh. They have no settings or failed `-D` values to recover.
5. **A general-purpose framework for interchangeable steps.** There are five steps, one shared build and a fixed order. A small orchestrator with explicit transitions and structured results is sufficient.

I would keep the dedicated ownership proof, the lifetime lock, the retained compilation database and the distinction between a full retry and a short retry. These serve requirements that the existing commands cannot meet economically on their own.

## 10. What I tried

**Read and checked directly**

- The repository instructions, development guide, goal, project interface, decision records, OpenSpec workflow, existing `build`, `cli` and `test` specifications, the proposed requirements, decisions, design and tasks.
- The requested implementation files, together with the relevant preset, CTest, keeper, Qt and CLI code.
- The corrections between `34091e6` and `7bfc84a` and the review verdicts.
- The assignment of all 75 `check` scenarios to tasks.
- The installed CMake 3.28.3 documentation and compiler modules, including the introduction of the compilation database's `output` field in 3.26.

**Tried with programs**

I ran read-only probes with Ubuntu clang-tidy 18.1.3 and clang-tidy 20, using standard input, existing files and an in-memory virtual filesystem description. These covered relative header matching, generated-file filtering, promoted findings, locationless diagnostics, unknown GCC options, disabled checks, misspelled checks, invalid configuration keys, invalid header expressions and rejection of an invalid PCH input.

The most consequential reproduced results are in C4, C5, I13 and I16.

**Reasoned through without execution**

I did not perform destructive folder experiments, create mounts, kill builds, configure a project, compile a real precompiled header, run a real Qt `moc` build or execute an end-to-end implementation of `check`. I did not run the full project checks, which create caches and other state. The previous trials recorded for clang-tidy 23.1.8, CMake 4.4.5, Qt 6.8.3 and KeePassXC remain evidence from the design authors.

The review started at **23:19:08 UTC on 27 December 2026**, within the specified time limit. No repository files, commits or Git state were changed.
