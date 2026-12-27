---
reviewer: codex:gpt-6.3-astra:high
date: '2026-12-27'
commits: a0a29cec9004f34888fa9df8982bed17a32ca3a9
---

# Second code review of `devflow4qt format`

**Verdict: Changes requested.** The corrections resolve several substantial problems from the first review, but three remaining cases can overwrite user data or format files that were never requested. Two of those cases are introduced by the corrections.

The review started on 2026-12-27 at 19:43:56 UTC. I made no changes to files, commits or Git state.

## Scope

`git log --format='%h %s' bb65dc9..HEAD` returned 18 commits. The relevant three, in reverse chronological order, are:

```text
a0a29ce fix: say what users of format had to guess
74ad2c0 test: check combinations of all options of format
d860bc7 fix: correct format after a review of its code
```

I inspected both fixes with `git show`, the intervening test commit, and their combined changes against `5ed8a5d`.

| Commit | Files changed | Insertions | Deletions |
|---|---:|---:|---:|
| `d860bc7` | 30 | 1,532 | 259 |
| `74ad2c0` | 6 | 1,241 | 2 |
| `a0a29ce` | 18 | 92 | 50 |

I read the requested requirements, design, decisions, project rules, first review reports and verdicts. Findings below concern the corrections or unresolved parts of those findings.

## Critical findings

### C1. Installing a program can overwrite an unrelated file

**Where:** `src/devflow4qt/programs.py:330–338`

The new installation step unconditionally executes:

```python
(data / _IGNORED).write_text("*\n", encoding="utf-8")
```

This truncates an existing `.gitignore` and follows a symbolic link at that location. It also happens before uv has successfully installed anything.

**Example:** A CI uses `XDG_DATA_HOME` inside its checkout. Its existing `devflow4qt/.gitignore` contains custom rules, or is a link to the checkout's `.gitignore`.

```sh
XDG_DATA_HOME="$PWD/.cache" devflow4qt format
```

When a formatter needs installation, the existing file or the target of the link becomes just `*` followed by a newline. The operation can lose its previous contents even if installation subsequently fails.

The same problem applies to `build`, `test` and `run` through `find_programs()`.

**Proposed change:** Create the ignore file exclusively, without following an existing link or truncating an existing file. Handle existing files separately. Independently exclude the tool's data directory from automatic source discovery.

**Evidence:** Code inspection. I did not perform a destructive reproduction.

### C2. A missing path can select the entire project

**Where:** `src/devflow4qt/sources.py:293–319`

The new exception for a link to the project also applies when the original `lstat()` failed. In that case `mode` is `None`, but the code resolves a nonexistent path lexically and replaces `mode` with the status of the existing project.

**Example:** `../alias` is a link to the project and `../missing` does not exist.

```sh
devflow4qt format ../missing/../alias
```

The expected result is status 2 without changes. Instead the project becomes a named folder and all its eligible files can be formatted.

I reproduced this using the existing Linux link `/proc/self/cwd`, without creating a link or a file.

```text
Input                         Exists    Selected whole project
/proc/self/cwd                yes       yes
/proc/self/no-such-dir/../cwd no        yes
```

The second input was rejected by the previous implementation.

**Proposed change:** Apply the exception only when the original lookup succeeded and established that the final component is a symbolic link. Preserve a failed lookup as a missing path. Resolve the target once.

**Evidence:** Reproduced with `_Run.take_names()` against both revisions.

### C3. The bytes formatted by clang-format can belong to another file

**Where:** `src/devflow4qt/clang_format.py:77–91,128–141`, `src/devflow4qt/replacing.py:45–61,105–115,174–190`

The content comparison proves that the original bytes are present at the final check. It does not prove that clang-format read those bytes.

The formatter still opens the pathname independently.

**Example:**

1. The tool reads `src/a.cpp` with content A.
2. Another operation temporarily moves `src` aside and puts another directory at `src`.
3. clang-format reads the other directory's `a.cpp`, with content B.
4. The original directory is restored before replacement.
5. The original file still has its original inode, timestamps and content A.

The final check succeeds. The tool can replace A with formatted B and print `src/a.cpp`.

Renaming the containing directory does not require changing the inode or timestamps of the file inside it. This sequence also works without a symbolic link. If B was private and A had broader permissions, the result can expose B.

This occurs before the acknowledged final replacement gap in D06.

**Proposed change:** Bind formatting to the captured source bytes. For versions supporting separate ignore queries, determine whether the file is ignored and format the captured bytes with the appropriate assumed filename. For older versions, verify the path-based result against formatting the captured bytes or use an equivalent mechanism that establishes the input identity. Refuse a result whose provenance cannot be established.

**Evidence:** Code inspection of the two independent reads and replacement checks. I did not perform a directory swap.

## Important findings

### I1. The settings recheck misses real changes to the effective language

**Where:** `src/devflow4qt/clang_format.py:62–73,92–125`

The configuration saved for a group is that of a synthetic filename. A header's actual language can differ from that filename's language.

I tried clang-format 23.1.8 with these settings:

```yaml
Language: Cpp
---
Language: ObjC
IndentWidth: 2
```

I then changed only `IndentWidth` in the Objective-C section to 8.

For `--dump-config --assume-filename=file.h`, both configurations produced identical output. For a header containing `@interface`, the formatted indentation changed from two spaces to eight.

I also exercised the actual `ClangFormat.check()` and `format()` logic with these responses. It accepted the result formatted under the original settings after the Objective-C settings had changed.

The reverse problem occurs when the C++ section has `DisableFormat: true` but the Objective-C section has `DisableFormat: false`. The group is discarded before clang-format sees the header.

**Proposed change:** Record and recheck the actual settings files, including inherited settings and relevant ignore files. Determine language-dependent exclusion using the actual source. A disabled synthetic configuration cannot establish that every header is disabled.

**Evidence:** Reproduced with real clang-format and an in-memory formatter harness.

### I2. Newly introduced settings and ignore rules escape the final check

**Where:** `src/devflow4qt/clang_format.py:77–98,154–157`, `src/devflow4qt/sources.py:387–401`

The final query asks about the same previously selected settings path. It never checks whether that path is still the nearest one.

**Example:** The project initially has only a root `.clang-format`. During formatting a branch switch introduces:

```text
third_party/.clang-format
```

containing:

```yaml
DisableFormat: true
```

The root configuration remains unchanged. The tool continues to pass the root configuration explicitly and can rewrite files in `third_party`.

Likewise, a change to `.clang-format-ignore` does not appear in `--dump-config`.

**Proposed change:** Repeat settings discovery without the cached folder answers before accepting results, and verify the identity and content of the settings and ignore files that govern each source. Abort before writing when the selection has changed.

**Evidence:** Code inspection. The new branch-switch test changes the already selected settings file only.

### I3. Older clang-format versions have lost an existing language-exclusion behavior

**Where:** `src/devflow4qt/clang_format.py:32–40,121–125,146–161`

Before the correction, the implementation recognized the diagnostic beginning with:

```text
Configuration file(s) do(es) not support Objective-C:
```

The new implementation recognizes only a diagnostic ending in `: Unsuitable`. Versions before 14 still search for settings themselves and can produce the earlier diagnostic.

**Example:** A project fixes clang-format 13.0.1, has settings only for C++, and contains an Objective-C header.

With the earlier diagnostic, the previous formatting code left the header out. The corrected code treats it as a refusal, producing status 1. A corresponding failure during configuration can produce status 2.

I verified that the cached 13.0.1 binary contains the earlier diagnostic and supplied it to both revisions.

| Implementation | Left out | Refused |
|---|---:|---:|
| Before | 1 | 0 |
| Corrected | 0 | 1 |

The new detection worked with the actual missing-language responses from versions 14 through 23.

**Proposed change:** Retain both diagnostic forms and test real older versions with uncovered languages. Document the unavoidable earlier-version search behavior separately.

**Evidence:** Actual formatter probes for versions 14–23, binary inspection and simulated diagnostic for version 13.

### I4. A dry run can still claim the wrong program version and use the wrong CMake

**Where:** `src/devflow4qt/programs.py:132–147,187–199,278–288`, `src/devflow4qt/build.py:323–330`, `src/devflow4qt/build_choice.py:89–113`

An unknown locked version first goes through `_program_of_the_tool()`. Only afterwards is its version replaced with the empty string.

By then the dry run may already have printed an installation command for the tool's default version. If that version is installed, its actual executable path survives.

**Example:** A project fixes clang-format 18.1.8 and CMake 3.28.3, has a lock file, and uv is unavailable.

```sh
devflow4qt format --dry-run --verbose
devflow4qt build --dry-run --verbose
```

The preview can print installation commands containing `clang-format==23.1.8` and `cmake==4.4.5`.

`format` correctly avoids asking the unknown formatter. However, `build`, `test` and `run` pass the retained CMake path to `choose_build()`, which tests its existence and can ask that version about presets.

The new test at `tests/test_programs.py:555–576` explicitly expects an installation command for the wrong Ninja version.

**Proposed change:** Represent unresolved locked programs before provisioning defaults. Do not print guessed installation requirements or probe an unrelated installed CMake. Use the existing preview path for unavailable CMake.

**Evidence:** Reproduced the installation output and the preset-probe decision with mocked program discovery. Traced all three build callers.

### I5. Failure to preserve standard output is reported as a successful dry run

**Where:** `src/devflow4qt/output.py:225–232`, `src/devflow4qt/cli.py:394–405`

`keep_output()` still raises an ordinary `ToolError`. Consequently the new dry-run handler converts this failure into status 0.

**Example:** Simulating `os.dup()` failing with `EMFILE` during:

```sh
devflow4qt format --dry-run --
```

produced:

```text
devflow4qt: a real run would fail: cannot keep standard output: Too many open files; allow more of them with ulimit -n, or close other programs
```

The returned status was **0**. The preview itself had failed.

There is a related problem at `output.py:351–355`. `needs_reader=False` suppresses every `EIO`, including I/O errors from a regular output file. Such an error need not mean that a reader has gone away.

**Proposed change:** Raise `LostOutputError` for failures preserving or redirecting output. Restrict the special reader-disappearance behavior to a broken pipe and verified terminal disconnection. Preserve genuine storage failures as status 1.

**Evidence:** Reproduced the descriptor failure and simulated an `EIO` write. Separately verified that the intended closed-pipe behavior works.

### I6. The data-directory exclusion depends on a new installation

**Where:** `src/devflow4qt/programs.py:274–299,330–338`, `src/devflow4qt/sources.py:369–383`

The `.gitignore` is created only inside `_install()`. An existing installation made by the previous revision has none. Source selection also happens before installation.

**Example:** A CI retains an existing data directory under the checkout containing:

```text
.cache/devflow4qt/programs/cmake-4.4.5/.../Modules/FindQt.cmake
```

The project has a root `.gersemirc`. All required programs are already present.

```sh
XDG_DATA_HOME="$PWD/.cache" devflow4qt format
```

Git can list the installed module and the tool can format it. No installation occurs to create the missing ignore file.

The new test at `tests/test_format_files.py:141–156` begins with a fresh installation and therefore misses this case.

**Proposed change:** Exclude the resolved data directory from automatic discovery independently of installation history, including during the first run after an upgrade.

**Evidence:** Code inspection.

### I7. Git warnings can still cause unrequested changes

**Where:** `src/devflow4qt/sources.py:431–434,468–485`, `openspec/changes/0006-format/reviews/code-r1/verdicts.yaml:22–24`

The rejection of first-review finding I4 says that files formatted by mistake have lost nothing. That conflicts with the first priority in `docs/goal.md`, which also protects against unrequested changes.

**Example:** Git cannot read a configured exclusion file. It returns status 0, a permission warning, and an otherwise ignored generated `generated.cpp`. The tool prints the warning and formats the file.

The first review established this Git behavior experimentally.

**Proposed change:** Treat uncertain untracked-file selection conservatively. One possible implementation is to request stable Git diagnostics for this query and distinguish exclusion failures from ordinary traversal warnings. Another is to omit uncertain untracked files and explain how to name them explicitly.

**Evidence:** Code inspection and the first review's recorded experiment.

### I8. The diagnostic command for gersemi can still be unusable or unsafe to paste

**Where:** `src/devflow4qt/gersemi.py:169–178,234–261`, `openspec/changes/0006-format/reviews/code-r1/verdicts.yaml:31–33`

Two parts of the first review's I11 remain.

- `_does_not_work()` can print a command referring to the temporary settings file that is removed before the user can paste it.
- `_line_for()` offers `gersemi --check` against the live project settings. Those settings can subsequently acquire an extension.

**Example:** A run refuses `a.cmake`. Before the developer investigates the saved log, they switch branches. The new `.gersemirc` contains:

```yaml
extensions: [./format.py]
```

Pasting the offered command can now run that program. No concurrent editing during the paste is necessary.

The general CLI requirement explicitly excludes printed commands that depend on files the tool has already removed.

**Proposed change:** Distinguish source diagnostics from operational failures. Provide a reproducible command using validated settings for source diagnostics, and an appropriate installation diagnostic for a broken formatter. Avoid offering an unrestricted reread of potentially executable settings.

**Evidence:** Code inspection.

## Minor findings

### M1. A settings change can return the wrong status

**Where:** `src/devflow4qt/clang_format.py:92–97,120–125`, `tests/test_clang_format.py:268–279`

A second configuration query that cannot parse the new settings raises `wrong_settings()` immediately.

**Example:** A valid `.clang-format` becomes one containing `BogusKey: foo` while files are being formatted. The result is status 2. The newly added scenario “Settings that change meanwhile” requires status 1.

The removal test explicitly expects status 2.

**Proposed change:** Distinguish initial invalid settings from settings that became invalid or disappeared after validation. Update the removal test and add a valid-to-invalid transition.

**Evidence:** Reproduced with a simulated settings transition and real clang-format responses.

### M2. The preview and replacement disagree about content-only changes

**Where:** `src/devflow4qt/replacing.py:79–93,105–115`, `src/devflow4qt/formatting.py:216–225`

The real replacement compares content. The preview calls only `why_not()`, which compares metadata.

**Example:** An editor changes a mapped file without changing the observed metadata. A preview can print `a.cpp` as replaceable, while a real replacement refuses it with `it has changed meanwhile`.

**Proposed change:** Use the content comparison for changed files in the preview too.

**Evidence:** Reproduced with a synthetic `Original` having unchanged metadata and different bytes, with write permission simulated.

### M3. A moderately sized argument can still cause a traceback

**Where:** `src/devflow4qt/sources.py:195–207,335–340`, `openspec/changes/0006-format/reviews/code-r1/verdicts.yaml:25–27`

The ordinary `missing/..` case is fixed. The recursive folder lookup remains unbounded.

**Example:**

```sh
devflow4qt format "$(python3 -c 'print("x/" * 1010 + "file.cpp")')"
```

The pathname is 2,028 characters long. None of its directories needs to exist.

I reproduced:

```text
RecursionError: maximum recursion depth exceeded
```

The rejection assumes that hundreds of actual directories must exist. They do not.

**Proposed change:** Walk upward iteratively until a cached folder or the root is reached, then populate the answers downward. Check the root boundary explicitly.

**Evidence:** Reproduced on Python 3.12.13 against both revisions.

### M4. Explicit YAML null still passes as an empty settings document

**Where:** `src/devflow4qt/data/gersemi_settings.py:24–29`

The correction rejects false-valued lists, numbers and booleans. It still treats explicit null values as an empty document.

I tried the reader with PyYAML 6.0.5.

| Input | Before | Corrected |
|---|---|---|
| Empty document | `{}` | `{}` |
| `[]` | `{}` | Refused |
| `false` | `{}` | Refused |
| `0` | `{}` | Refused |
| `null` | `{}` | `{}` |
| `~` | `{}` | `{}` |

The design permits an empty document and otherwise requires a mapping.

**Proposed change:** Distinguish a document without a YAML node from an explicit null scalar, for example using the parser's representation of the document before construction.

**Evidence:** Reproduced against both revisions.

### M5. The new help promises exclusions unavailable in supported versions

**Where:** `src/devflow4qt/formatting.py:28–31,48–51`, `docs/project-interface.md:35–38`, `tests/test_help.py:281`

The help tells users to use `.clang-format-ignore` without its minimum version. The test comments correctly identify version 18 as the minimum.

The project interface also promises that only the nearest language settings count, although versions before 14 can continue searching above the repository.

**Example:** A project fixes clang-format 17 and follows the help to exclude `generated.cpp`. The file can still change. With version 13 the documented settings boundary can also fail.

**Proposed change:** State both version limits in the help and project interface. Include the bracket-path limitation from `docs/known-issues.md` in the exclusion guidance.

**Evidence:** Code, design and documentation comparison.

### M6. The changed-files example can report success after Git fails

**Where:** `src/devflow4qt/formatting.py:62–70`, `tests/test_help.py:290–347`

The example still feeds two Git queries into `xargs` without preserving failure of either Git query.

**Example:** In a repository without its first commit, `git diff ... HEAD` fails. The second query may succeed, and `xargs` can finish with status 0.

The example also explicitly names untracked generated files, bypassing the automatic build-folder exclusion. From a subdirectory it selects only that part of the repository.

**Proposed change:** Provide an example that checks both Git queries before formatting, and explicitly describe its directory scope and treatment of generated files. Extend the help test with an unborn `HEAD` and an unignored build folder.

**Evidence:** Shell and source-selection inspection.

### M7. Uniform carriage-return line endings remain outside the corrected rule

**Where:** `openspec/changes/0006-format/specs/format/spec.md:174–176`, `src/devflow4qt/clang_format.py:139–141`

The amended requirement allows normalization for files containing both kinds of line endings. Uniform carriage returns still violate the general promise.

**Example:** I supplied clang-format 23.1.8 with LLVM settings and these bytes:

```text
int  a;\rint  b;\r
```

The result was:

```text
int a;\r\nint b;\r\n
```

**Proposed change:** Define the supported uniform line endings explicitly, or refuse a formatter result that changes unsupported line endings without a project setting requesting it.

**Evidence:** Reproduced with the real formatter.

### M8. A concurrency test can fail solely because of scheduling

**Where:** `tests/test_replacing.py:1094–1101,1117–1132`

The new `assert in_the_middle` requires at least one of 100 children to be killed while a temporary file exists.

The parent waits between zero and approximately 17 milliseconds after `fork()`. It never establishes whether the child has begun a replacement.

**Example:** On a sufficiently busy machine, every child can be killed before creating its temporary file. All files remain valid and the implementation is correct, but the final assertion fails.

**Proposed change:** Synchronize at least one iteration explicitly after temporary-file creation. Retain the randomly timed interruption trials for additional coverage.

**Evidence:** Code inspection.

### M9. The gersemi timeout test relies on execution speed

**Where:** `tests/test_gersemi.py:539–547`, `src/devflow4qt/process.py:34,577–590`

Setting `QUESTION_LIMIT` to zero does not guarantee a timeout. `_answer_of()` first waits up to 100 milliseconds and checks the deadline only after `TimeoutExpired`.

**Example:** A question that completes within that first interval succeeds even with a zero limit. I verified this with `ask()` and a fast command. A sufficiently fast settings reader and formatter could therefore make the test fail.

**Proposed change:** Simulate `NoAnswerError` in this message test, or provide a stand-in that deliberately waits. Test the deadline mechanism separately.

**Evidence:** Reproduced the zero-limit behavior. The actual settings reader timed out in my three probes.

### M10. An environment-dependent assertion rejects correct gersemi commands

**Where:** `tests/test_programs.py:265–285`, `tests/conftest.py:21–28,60–76`

The test expects exactly one `-u` argument for `PYTHONVERBOSE`. The implementation removes every inherited variable beginning with `PYTHON`.

**Example:**

```sh
PYTHONDONTWRITEBYTECODE=1 uv run --locked pytest -k test_the_start_of_gersemi
```

The generated command begins with:

```text
env -u PYTHONDONTWRITEBYTECODE -u PYTHONVERBOSE PYTHONPATH=...
```

The expected literal command does not contain the first removal.

**Proposed change:** Clear the relevant inherited variables in the fixture or derive the expected removals from the test environment.

**Evidence:** Reproduced command generation without starting pytest.

### M11. The PICT rules miss some cases they claim to cover

**Where:** `tests/data/format.pict:8–13`, `tests/test_format_rules.py:329–376,440–495`, `tests/format_rules.py:193–203`

I evaluated the selection model for all 87 committed rows.

- No broken CMake source reaches the formatting expectation.
- No malformed `~broken` CMake settings reach validation.
- No selected CMake file uses the `defs` configuration.
- With merged streams, unexpected paths are filtered away before comparison.

**Example:** An expected result containing only `a.cpp` accepted this simulated merged output:

```text
a.cpp
extra.cpp
devflow4qt: clang-format 23.1.8: 1 file, 1 changed
devflow4qt: formatted 1 of 1 file
```

Both the stream check and result check passed.

**Proposed change:** Verify coverage after applying the selection model, add rows for unreachable cases, and detect unexpected path lines in merged output. Give diagnostic-command subprocesses at `tests/format_rules.py:251–257` and formatter subprocesses at `tests/test_format_rules.py:510–512` a timeout too.

**Evidence:** Reproduced with the actual table, selection model and result checker, without creating test projects.

## Corrections that appear sound

| Correction | Assessment |
|---|---|
| Explicit `--style=file:PATH` | Correct for the tested versions from 14 onward, subject to I1 and I2. |
| Missing-language diagnostic from version 14 onward | Confirmed with versions 14 through 23. |
| Empty formatter answer after a source was emptied | The new check handles an observable size or timestamp change. |
| Nonblocking source opening | Correctly addresses the ordinary FIFO case. |
| Refusing a source behind a directory link | Confirmed for a link that remains present during the read. |
| Comparing bytes before replacement | Correctly catches the unchanged-metadata case during real replacement. |
| Checking before applying attributes | Improves the original access-list problem. The independent pathname operations still matter for C3. |
| Independent folder facts | Corrects the earlier suppression of unrelated repository, build and settings information. |
| Absolute Git executable | Correctly preserves the executable selected in the caller's working directory. |
| Removing inherited Python variables | Correctly isolates gersemi and its reader from the specified variables. |
| Temporary Qt definitions without a source suffix | Correctly prevents automatic selection of the generated definitions. |
| Refusing truncated gersemi results | The changed single-file failure path avoids accepting a partial result. |
| Partial-preview final lines | The missing formatter is now included in the final result. |
| Continuing after a closed result pipe | Confirmed with two result writes. The previous implementation stopped, and the corrected implementation completed. |

## Shared callers and exit statuses

I traced `build.make()`, `testing.test()`, `running.run()`, their CMake and Ninja version consumers, output routing and the formatting caller.

I also exercised the common dry-run handler with injected failures for each command.

| Failure | `build` | `test` | `run` | `format` |
|---|---:|---:|---:|---:|
| Ordinary failure, status 1 | 0 | 0 | 0 | 0 |
| Wrong arguments or settings | 2 | 2 | 2 | 2 |
| Missing program, status 3 | 0 | 0 | 0 | 0 |
| `LostOutputError` | 1 | 1 | 1 | 1 |

These results agree with the requested general rule. The exceptions are the incorrectly classified output failures in I5 and the unresolved-version behavior in I4.

The new `needs_reader=False` argument is confined to `Output.result()`. The ordinary command, notice and forwarded-program output paths retain their earlier behavior.

## First-review verdicts reconsidered

| Earlier finding | Assessment |
|---|---|
| C1, directory links | The partial rejection is unsound. A directory can be restored before the final check. See C3. |
| I2, content changes | The residual gap after the last comparison is correctly acknowledged by D06. The preview still needs M2. |
| I4, Git warnings | The rejection conflicts with the stated priority against unrequested changes. See I7. |
| I6, deep paths | The rejection assumes actual directories are necessary. M3 demonstrates otherwise. |
| I10, another process writes the same result | The revised design explains the intention, but the requirement at `specs/format/spec.md:199` still speaks of replaced files. Clarify that the result includes files independently brought to the desired content, or distinguish those outcomes. |
| I11, diagnostic commands | The rejection overlooks delayed investigation of recorded output and the explicit CLI requirement. See I8. |
| Opus answer 7, temporary-folder wording | The distinction between creating a temporary folder and writing into it is reasonable. |

## Test effectiveness and verification limits

Several new regression tests directly exercise defects present before the correction. I confirmed earlier-versus-current behavior for the missing `..` path, directory links, false-valued YAML settings, diagnostic classification and closed result pipes.

The remaining tests require qualification:

- Some changed tests improve coverage of behavior that already existed. They would not necessarily fail against the earlier implementation.
- The version-boundary stand-in checks the command arguments but cannot establish actual older-version diagnostic behavior.
- The signal-restoration fixture addresses the earlier leaked signal dispositions.
- The interruption and timeout tests retain the scheduling issues described in M8 and M9.
- The PICT table provides useful breadth, with the gaps identified in M11.

I did not find an additional factual error in the README or changelog beyond the qualifications discussed above. I did not independently reproduce the bracket-path behavior recorded in `docs/known-issues.md`.

**Read-only verification:** I used Git inspection, source inspection, Python 3.12.13 with bytecode generation disabled, in-memory simulations, existing formatter binaries, pipes and the existing PyYAML parser. I did not run the full pytest suite, installations, branch switches, replacement operations or destructive race experiments because those would create or modify files.

No repository file or Git state was changed.
