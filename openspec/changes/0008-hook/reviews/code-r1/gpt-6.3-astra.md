---
reviewer: codex:gpt-6.3-astra:high
date: '2026-12-28'
commits: 36fc71de88a6c1ee9906463d0229fbb87491fd8f
---

# Code review — `devflow4qt hook pre-push`

**Recommendation: hold the merge.** I found two critical issues involving files outside the hook's ownership, several ways for a push to pass without the required analysis, and problems with recovery from an earlier build.

The most important fixes are to protect the ownership record throughout configuration, make compiler dependency queries genuinely read-only, and distinguish an incomplete build from a completed analysis that found errors.

All Python file references below are relative to `src/devflow4qt/`, unless another directory is shown.

## Critical findings

### C1. A replacement directory can acquire permission to be emptied

**Files:** `hook_build.py:210–215`, `build.py:738–742,801`, `found.py:394–408`, `record.py:228–242`, `check_folders.py:387–422`.

`Held.begin()` verifies the identity of the open directory. Configuration then writes the ownership record through its pathname. In particular, `_kept_new()` writes the record again in its `finally` block, including after CMake fails.

**Example**

1. Start configuration in `build/pre-push/strict-gcc`.
2. While CMake is running, move that directory elsewhere and put a directory containing `notes.txt` in its place.
3. Let configuration fail.
4. `_kept_new()` writes `devflow4qt-info.txt` into the replacement directory.
5. Start the hook again. The replacement now has a record naming the expected project and folder, and no finished mark. The ownership checks can accept it and empty it, including `notes.txt`.

The later identity check cannot undo the ownership record already written into the replacement.

This differs from the rejected design finding about a program of the project writing through a link. Here the tool itself writes the evidence that authorizes a later deletion. No link is necessary.

**Proposed change:** Pass the verified directory descriptor into the operations that write the ownership record. Create, replace and remove its temporary files relative to that descriptor. Recheck directory identity before starting subsequent programs. Add a test that replaces the directory during configuration, including the exceptional exit, and runs the hook a second time.

### C2. Compiler response files can redirect dependency output into a user's file

**Files:** `compile_commands.py:28–39,253–272`, `includers.py:21,53–64,72–74`.

`for_question()` removes visible compiler options that write files. It leaves response files such as `@flags.rsp` untouched. The compiler expands these after the filtering.

**Example**

A target supplies an argument through CMake:

```cmake
target_compile_options(demo PRIVATE "@${CMAKE_SOURCE_DIR}/flags.rsp")
```

The response file contains:

```text
-MF /home/user/project/dependencies.txt
```

The dependency query becomes equivalent to:

```sh
g++ -MF /home/user/project/dependencies.txt a.cpp -M -MT devflow4qt
```

GCC can overwrite that file. It can also return success with empty standard output. `_names()` accepts the empty response, so the hook can conclude that the source includes no headers.

I confirmed in memory that `for_question()` preserves the response argument and that `_names("")` produces an empty list. I did not execute the writing compiler command.

**Proposed change:** Safely expand and filter supported response files, including nested ones, or refuse a query whose writing options cannot be determined. Explicitly direct dependency output to standard output with `-MF -`. Validate the returned rule and require the source to be present. Preserve support for the module map files described in the trial reports.

## Important findings

### I1. A broken retained build can let a header-only push pass

**Files:** `hook_look.py:161–179,285–292`, `hook_build.py:167–179,304–314`.

All sources considered solely because a header changed are asked for with `is_needed=False`. `Made.make_for()` catches `NotMadeError` in that case, even when the folder is being reused.

The exception therefore never reaches the code responsible for emptying the folder and retrying.

**Example:** Adapt `tests/test_hook_run.py:618–629`. Break `.ninja_log` in the retained build as that test does. Change only `include/behind.h`, adding a finding. Its source needs the generated `written.h`.

The failed attempt to make the prerequisite can result in a notice, no selected source, and status 0. A clean build would find the error.

I confirmed in memory that a failed optional Ninja query in a reused build returns `False` and still reaches `finish()`.

**Proposed change:** Allow a recoverable failure in a reused folder to trigger the one clean retry before accepting an unresolved header. If the clean attempt still cannot establish an includer, apply D19.

D19 permits an unavailable optional source. It does not remove the requirement to recover from a broken retained folder. The implementation conflicts with the design at `design.md:80` and the requirement at `specs/hook/spec.md:200`.

### I2. A finished mark can be written before the prerequisites are known

**Files:** `hook_build.py:221–231,276–280`, `tests/test_hook_build.py:271–276,1005–1012,1448–1464`.

The broad `except ToolError` around construction of `Made` and execution of `step()` treats several incomplete operations as a completed build.

**Example:** CMake exits successfully but produces no `compile_commands.json`. `Made.__init__()` raises `ToolError`. `_once()` writes the finished mark before propagating the error.

I reproduced this control flow with an in-memory substitute for the missing database. The recorded call was:

```text
finish('strict-gcc', 'without Qt 6, compiled by GCC 13.3')
```

The existing missing-database tests check the error and its status, leaving the mark unchecked.

**Proposed change:** Make completion of prerequisite preparation an explicit state. Permit reuse after ordinary findings and analysis failures only after reaching that state. Cover missing and malformed command databases, unsuccessful prerequisite queries and interrupted preparation.

The design at `design.md:76` requires the mark after the necessary files have been made.

### I3. Git and clang-tidy can number the same changed code differently

**Files:** `changed_lines.py:121–145,206–214`, `hook_look.py:53–56`, `work_tree.py:64`.

The hook compares line numbers in Git's patch directly with line numbers reported for the files on disk. A clean Git status does not establish that these coordinate systems agree.

**Example:** A `.gitattributes` filter adds a generated banner on checkout and removes it when cleaning the file. A newly introduced error on line 7 of the committed blob is on line 8 in the work tree. Git reports line 7, clang-tidy reports line 8, and `Changed.has()` rejects the finding.

Another example uses a bare carriage return inside a Git line:

```text
// banner\rint *p = 0;\n
```

Git's LF-based patch has one added line. Clang can recognize two source lines. I supplied that patch and a finding at `2:10` to the unchanged parser and predicate. The result was `False`.

Ordinary CRLF conversion alone does not create the extra line in this example.

**Proposed change:** Establish that the committed and checked-out forms have corresponding line numbers, or translate the locations. Refuse the push with an explanation when reliable correspondence is unavailable. Test clean/smudge filters, hydrated files and bare carriage returns, including notes.

### I4. Local Git replacement objects can hide the actual pushed change

**Files:** `folder.py:41–58`, `sources.py:838–856`, `pushed.py:125–138`, `changed_lines.py:121–145`.

The hook removes `GIT_NO_REPLACE_OBJECTS` from its environment. Its Git commands do not disable replacement objects themselves.

**Example:** Let `B` be the remote tip and `H` its child containing a new error. Create another commit `T` whose parent is `B` and whose tree matches `B`. A local replacement of `H` with `T` makes the comparison of `B` and `H` appear empty.

The hook can take the early success path for no changed lines. The replacement reference is local and the ordinary push transfers the original commit.

**Proposed change:** Use Git's `--no-replace-objects` consistently for hook history, tree and work-tree questions. Add a test with replacement commits whose trees differ from the actual objects.

This is a separate case from the verdict about remote fetch mappings.

### I5. One failing compilation command discards evidence from successful commands

**Files:** `hook_look.py:186–201,285–298`.

`_Includes._answer()` collects the answers for every compilation command in one list comprehension. One exception discards all the successful answers.

**Example:** `a.cpp` belongs to two targets. The first command successfully reports that it includes `changed.h`. The second enables an optional feature and fails because an additional header is unavailable.

For a push changing only `changed.h`, the hook records the whole source as unknown. It can report that no source is known to include the header and pass.

I reproduced the loss of the successful answer with two in-memory compilation entries. `_answer()` returned only `ToolError`.

**Proposed change:** Collect successful dependencies and failed queries independently for each entry. Preserve positive evidence that a header is included. Once the source is selected, apply the normal rules for analyzing its compilation commands and reporting unreadable sources.

The rejected proposal to bind a header to a single compilation does not address this case. Here an established inclusion is discarded.

### I6. New clang-tidy settings are missed at the final comparison

**Files:** `hooking.py:237–244`, `hook_look.py:118–120`, `clang_tidy.py:278–287`.

The hook checks untracked settings before configuration. At the end it checks the intersection of untracked files and `looked.used`. That set contains compilation sources and dependencies, without the settings files.

**Example:** The repository's root `.clang-tidy` enables `modernize-use-nullptr`. A push adds `int *p = 0;` to `src/a.cpp`. While configuration runs, a new untracked `src/.clang-tidy` appears, enabling only an unrelated check.

Clang-tidy can read the nearer settings and find nothing. The final comparison does not reject the new settings.

**Proposed change:** Obtain the final unknown-file set once and run both `check_settings_known()` and the used-file check on it. Extend `tests/test_hooking.py:602–621` with a settings file created during the run.

The design at `design.md:68` needs the same correction. This concerns the existing final comparison after a potentially long analysis, a different case from the rejected extra comparison before an early exit.

### I7. A sparse checkout can remove the settings that make a check mandatory

**Files:** `work_tree.py:169–177`, `hooking.py:283–307`, `sources.py:519–536,668–694`.

Only files with changed lines are checked explicitly for presence. Settings discovery uses the disk.

**Example:** A non-cone sparse checkout contains `CMakeLists.txt` and `src/a.cpp` but excludes the tracked root `.clang-tidy`. The pushed commit changes `src/a.cpp` and the missing settings enable a check that would find an error.

Git can report a clean work tree. The source exists. Settings discovery then produces the successful “nothing was looked at” result.

**Proposed change:** Check for tracked settings missing from the relevant ancestor directories before deciding that no settings exist or falling back to more distant settings. Give sparse-checkout advice naming the missing file.

The new reason here is loss of the project's analysis policy. It does not require reopening the decision about intentionally hidden ordinary file modifications.

### I8. An untracked directory link used by an include is lost during resolution

**Files:** `includers.py:62–64`, `hook_look.py:118–120,190–201`, `work_tree.py:80–81,180–184`.

The dependency reader resolves the parent directory of each name. It preserves a link at the final component, but loses links traversed on the way there.

**Example:**

```text
include/api.h          tracked
src/alias              untracked link to ../include
src/a.cpp              newly includes "alias/api.h"
```

The compiler can report `src/alias/api.h`. The hook records `include/api.h`. Git reports the unknown path `src/alias`. The sets do not intersect.

The push passes with a dependency that is unavailable in a fresh checkout.

**Proposed change:** Preserve the original dependency spelling long enough to collect link components used to reach it. Check those components as well as the resolved file against the unknown paths.

This differs from the known limitation concerning a source whose build command has already lost the link name. Here the compiler's dependency answer supplies the name.

### I9. The retained-build identity is only a display string

**Files:** `hook_build.py:216–220,425–429`, `check_builds.py:622–628`, `cmake.py:329–340`, `qt.py:52–73`.

The mark is made from the human-readable descriptions of Qt and the compilers. Compiler paths, language assignments and further identity information are lost.

I confirmed that the following three compiler sets all produce exactly the same mark:

```text
C only, GCC 13.3
C++ only, GCC 13.3
C and C++, GCC 13.3

without Qt 6, compiled by GCC 13.3
```

**Example:** Two compiler installations or wrappers report GNU 13.3 and use the same command spelling through a link. One supplies different target defaults or definitions. Ninja can retain the old generator executable, which then supplies a header controlling conditional compilation.

The additional test mentioned in the request covers a different compiler version. Equal reported versions remain indistinguishable.

**Proposed change:** Store a versioned, structured identity separately from the description for messages. Include the language, compiler identity, version, resolved executable and evidence of changes behind a stable path. Use the actual Qt CMake directory for Qt identity.

The design's choice of display text at `design.md:76–77` is insufficient for the requirement that another compiler or Qt causes an empty build.

### I10. A large header search can exceed the operating system's argument limit

**Files:** `hook_build.py:318–329,344–347,367–372`, `process.py:676–688`.

Every object in a candidate group is placed in one `ninja -t query` invocation. The resulting prerequisites can likewise be passed to one build command.

**Example:** A header whose stem matches no source forces the search across 16,000 compilation entries. Using realistic nested object names, I constructed the query in memory and measured **2,501,026 bytes of arguments**, excluding environment variables and the pointer table.

That exceeds the common Linux argument limit of about 2 MiB. The resulting advice to give shorter arguments or unset long variables offers little help because the hook constructed the arguments.

**Proposed change:** Query and build in bounded batches, accounting for encoded argument sizes and the environment. Combine the results before choosing sources. Preserve deterministic ordering and the one-retry rule.

### I11. The advice for a removed Qt can lead to the same refusal on every push

**Files:** `check_builds.py:266–298`, `hook_build.py:112–115`, `hooking.py:127–134`.

The shared code advises the user to name another Qt “for this command with `--qt-path`” when the Qt of `build/dev` has disappeared.

**Example:**

1. Remove the Qt used by `build/dev`.
2. Push and receive the advice.
3. Run `devflow4qt hook pre-push --qt-path /new/Qt`. It succeeds.
4. Push again. The hook takes the missing Qt from `build/dev` again.

The existing `check` test at `tests/test_checking_builds.py:896–910` explicitly expects that advice. It is suitable for a single `check` invocation.

**Proposed change:** Give the hook a persistent recovery instruction covering the existing `build/dev` folder and the command that selects a replacement Qt for future pushes. Preserve the existing advice for `check`. Test the subsequent push without passing `--qt-path`.

### I12. Some printed compiler commands cannot reproduce the failure

**Files:** `includers.py:53–61`, `process.py:91–110`, `tests/test_includers.py:253–263`.

The dependency compiler runs in `entry.folder` with preset environment changes. Its failure message constructs another `Command` without those changes. `Command.text()` assumes that the shell is already in its working directory.

**Example:** A command uses `-I../include` relative to the build folder and a preset supplies `CPATH`. The compiler finds `first.h` and complains about `second.h`. The printed command, pasted in the project directory, can fail on `first.h` instead.

I confirmed in memory that the actual command receives the environment and build directory while the displayed line contains neither.

**Proposed change:** Print a command with a quoted change of directory and the reproducible environment changes. Apply the existing protection for preset values that cannot be printed safely, and explain any omissions. Test the displayed line by executing it from the project directory.

The current test requires omission of all preset changes. That expectation conflicts with the common CLI requirement for reproducible commands at `openspec/specs/cli/spec.md:79–87`.

## Minor findings

### M1. The dry run promises an analysis count it cannot know

**Files:** `hooking.py:335–338`, `hook_build.py:142–145`.

**Example:** A change includes `a.cpp` and `module.cppm`. The dry run can say that a real run would look at two files, although the module will be left out. Unbuilt sources and headers without an includer have the same problem.

**Proposed change:** Report the number of files **with changed lines** and say that the configured build determines which can be analyzed. Keep the existing individual file list.

### M2. Required names disappear after the tenth file

**Files:** `hook_look.py:375–377,401–404`, `looking.py:226–228`.

`named()` deliberately shortens lists to ten entries.

**Example:** Twelve changed headers are included through the same source. The header report ends with `a10.h and 2 more`. The user cannot determine which source was chosen for the other two from this report. The same shortening affects files left out for a common reason.

I confirmed the truncation with twelve synthetic paths.

**Proposed change:** Keep the short description for summaries. Print the complete mapping in bounded groups for the hook's required per-file reports. The hook specification at lines 167 and 178 requires the names.

### M3. The suggested rerun can resolve `--project` in the wrong directory

**Files:** `hook_look.py:441–444`, `suggest.py:76–89`, `hooking.py:77–84`.

**Example:** The runner starts at the repository root with `--project app`. The user issued `git push` from `app/src`. The suggested command retains `--project app`; pasted there, it searches for `app/src/app`.

The fallback to the runner's Python can be correct while the project argument still points to the wrong place.

**Proposed change:** Use an absolute project path for commands offered by a runner, or prefix them with a quoted change to the repository root. Extend the runner test to paste the command from a nested directory.

### M4. The README understates what a push can check and build

**Files:** `README.md:183–186`, `hooking.py:104–107,127–134,145–152`.

“Old lines do not count” omits the first-push case and findings on old lines whose notes are on new lines. “A push does not build the project” can surprise users whose generated headers require compiling a substantial executable or library.

The help also mentions headers included only by clang. D18 describes the reverse problem too, where the build compiler includes a header that clang does not see.

**Example:** A newly cloned project with no comparison commit needs a generator program before examining its headers. The first push can compile that program and report pre-existing findings throughout the project.

**Proposed change:** Explain these exceptions in the README and describe both directions of the accepted compiler disagreement in the help. The implementation may retain D18.

### M5. `check` pays for note processing that only the hook uses

**Files:** `clang_tidy.py:299–335`, `looking.py:90–91,153–160`, `analyzing.py:166–170`.

Every diagnostic note is parsed and its path resolved during an ordinary `check`, although the default finding predicate accepts every finding without consulting its notes.

**Example:** With synthetic diagnostic output containing 1,000 findings, I measured the following in the current implementation.

| Notes per finding | Path resolutions | Parsing time |
|---:|---:|---:|
| 0 | 1,000 | 0.064 s |
| 10 | 11,000 | 0.645 s |

These are isolated parser measurements. They do not establish the difference in complete command runtime against `main`.

**Proposed change:** Extract note locations lazily or request them only for the hook. This also makes the division of responsibilities between the shared diagnostic reader and the push-specific line filter clearer.

## Tests and portability

### M6. The end-to-end preservation test overlooks other build directories

**File:** `tests/test_hook_run.py:205–224`.

`Demo._state()` excludes everything below `build/`. The hook is permitted to change only its own build.

**Example:** A faulty implementation that removes `build/dev`, changes `build/check`, or overwrites `build/notes.txt` can pass this particular preservation assertion.

**Proposed change:** Put sentinel files in sibling directories and exclude only the permitted hook subtree. Compare the remaining project and repository state before and after successful, failed and retried runs.

### M7. The module-scanning test assumes that finding clang++ is sufficient

**File:** `tests/test_hook_build.py:81,584–604`.

**Example:** A Debian or Ubuntu installation has `clang++-18` but lacks the separately packaged matching `clang-scan-deps`. The test proceeds and can fail while CMake or Ninja attempts the module scan.

**Proposed change:** Check the availability and compatibility of the scanner as well as the compiler, or make the complete toolchain an explicit test-environment requirement. Report which capability is missing.

### M8. Compiler diagnostic tests depend on the user's locale and installation

**Files:** `tests/test_includers.py:28–29,78–80,276–282`, `tests/conftest.py:33–36`.

**Example:** GCC with translated diagnostics need not produce the literal `error:` expected by the test. A compiler using a different sysroot can supply its predefined header from somewhere other than `/usr/include/stdc-predef.h`.

**Proposed change:** Give compiler tests a controlled locale and environment. Establish their compiler's implicit dependencies with an empty-source probe, or compare only the relevant project dependencies where that is what the test intends to establish.

## Requirements, design and existing commands

The discrepancies that most need decisions are these:

| Area | Assessment |
|---|---|
| Ownership throughout configuration | The implementation falls short of the safety requirement. The assumption in the second design review about descriptor-relative tool writes is incomplete. |
| Retry and finished mark | The implementation falls short of the approved design and reuse requirement. |
| Settings appearing during analysis | Both the design and implementation need to account for the final comparison. |
| Compiler identity | The design's display-string comparison needs strengthening to meet the requirement. |
| Dependency query output | The implementation does not establish the design's promise that the question writes no file. |
| Printed commands | The compiler failure output and its test conflict with the common CLI requirement. |

I found no additional definite status or ordering regression in `build`, `test`, `run` or `format` from the code I examined. The extra diagnostic processing in `check` is the measurable shared-code concern. I would also retain explicit compatibility tests for existing presets whose binary directories are under the reserved `build/pre-push` path.

For maintainability, the two changes with the clearest benefit are separating build identity from its printed description and making prerequisite completion explicit in `HookBuild._once()`. Both remove ambiguity that currently affects correctness.

## What I tried

- Recorded the start with `date -u` at **06:28:25 UTC on 28 December 2026**.
- Read the repository instructions, development guidance, goal, applicable requirements, hook design and decisions, all four review verdict files, and both trial reports.
- Examined the supplied implementation, documentation, hook manifest and relevant tests.
- Parsed all 59 Python source files and 106 Python test files with Python's AST parser. They parsed successfully.
- Rendered the hook help from the argument parser in memory, supplying the package metadata from `pyproject.toml`.
- Exercised the unchanged parsing and selection code with synthetic inputs. Used in-memory substitutes for external commands and folder operations to check the retry, mark and command-reporting paths.
- Measured diagnostic parsing and constructed the large Ninja argument list without starting Ninja.

**No files, commits or Git state were changed.**

## What I could not verify

The execution environment permitted filesystem reads only. I could not create an isolated temporary project or environment, so I did not run `uv sync`, pytest, real Git histories, either hook runner, CMake, Ninja or clang-tidy.

I also did not run Git against this checkout or inspect the repository metadata outside it, in accordance with the request. Consequently, I could not independently reconstruct the complete `main..HEAD` diff or perform before-and-after runtime comparisons.

The examples involving actual filesystem replacement, Git replacement objects, compiler writes, sparse checkout and real build recovery are findings from tracing the code, supported where indicated by in-memory probes. They still need end-to-end reproduction. The known exclusions in the request are not counted as findings.
