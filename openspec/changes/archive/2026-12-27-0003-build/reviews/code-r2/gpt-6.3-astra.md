---
reviewer: codex:gpt-6.3-astra:high
date: '2026-12-27'
commits: 254f0e3919e5dae70a0d927dc31ca4fcfc083a61..26b00fd97e4505f1fb2a28286b1790d39a561ca7
---

# Independent review of `devflow4qt build`

**Recommendation — request changes.** I found three critical problems involving user files, followed by problems with Qt selection, retries, stopping processes and the reliability of printed commands.

The review started at **03:15:23 UTC** on 2026-12-27. I verified that `HEAD` is `26b00fd97e4505f1fb2a28286b1790d39a561ca7` and that the package and tests match that commit.

File references below are relative to `src/devflow4qt/` unless they start with `tests/` or `openspec/`. I distinguish experiments with real programs, experiments with simulated inputs, and findings from reading alone.

## Critical findings

### 1. CMake can configure a different folder from the one checked and locked

**`build_choice.py:97–103`, `cmake_commands.py:167–175`, `build.py:197–204`**

CMake returns an absolute preset folder. The tool shortens it to a relative path whenever possible, protecting against an initial dash but overlooking CMake's expansion of `~`.

I reproduced this with **both CMake 3.28.3 and 4.4.5**, using an existing preset, its environment and the package's `ask.cmake`.

For a preset whose expanded `binaryDir` is `PROJECT/~/review`, with `HOME=/home/user`, the answers were:

| Question | `CMAKE_BINARY_DIR` |
|---|---|
| Preset without `-B` | `PROJECT/~/review` |
| Preset with `-B '~/review'` | `/home/user/review` |
| Preset with `-B './~/review'` | `PROJECT/~/review` |

The command planner produced `cmake --preset env -B '~/review'`. For a retry it produced `cmake --fresh --preset env -B '~/review'`.

The tool checks ownership, takes its lock and writes its record in the first folder. CMake can change the second folder, including its cache and `CMakeFiles` on a retry. Another run can also be using that second folder.

I tested the path interpretation with `-N` and inspected the generated commands. I did not execute the destructive retry.

**Proposed fix:** Pass the absolute folder returned by CMake to both configure and build. Keep the shortened path separately for messages. Add an integration test that compares the directory actually reported by CMake with the directory whose descriptor was locked.

This violates the folder requirements and design decision 7, which promises that `-B` identifies exactly the checked folder.

### 2. A preset can redirect the answer containing the caller's entire environment into a user file

**`presets.py:282–295`, `data/ask.cmake:4–11`, `data/answer.py:10–17`**

The preset query passes its private communication settings through ordinary environment variables. The preset can change those same variables before `ask.cmake` runs.

In particular, if a preset sets `DEVFLOW4QT_ASK_FILE` to the path of an existing file, `answer.py` opens that path for writing. Its content is the complete environment of the process, including inherited secrets. This happens during preset discovery, including `--dry-run`, before the build folder has been checked.

I verified that CMake applies preset environment values to the helper. I also ran `answer.py` with a simulated environment and intercepted `Path.write_text`. The write targeted the supplied unrelated path and its content included the sample token. No file was written.

The interpreter path in `DEVFLOW4QT_ASK_PYTHON` is subject to the same problem.

**Proposed fix:** Keep the interpreter and answer destination outside the environment that a preset controls. Use a private communication channel or a generated helper in a private temporary directory with fixed, correctly escaped paths. Return only the data needed by the caller. Test collisions with every private setting, including during a dry run.

### 3. A copied cache is sufficient to suggest deleting an unrelated directory

**`folder.py:89–99,143–160`, `found.py:162–173`, `suggest.py:54–59`**

The ownership check gives `Owner.MOVED` priority over `Owner.OTHER_PROJECT`. The subsequent deletion check establishes only that the directory is inside the project and appears to contain no nested build.

I simulated a preset pointing to `PROJECT/docs`, containing a copied diagnostic cache with these two entries:

```text
CMAKE_HOME_DIRECTORY:INTERNAL=/another
CMAKE_CACHEFILE_DIR:INTERNAL=/another/out
```

Using the actual directory traversal on `docs` and the simulated cache, `_check_owner()` returned status 2 with a message ending in:

```text
remove it and build again: rm -r docs && devflow4qt build --preset mine
```

There was no evidence that the documentation directory belonged to this build. Pasting the advice would delete its contents.

`openspec/changes/0003-build/design.md:90` explicitly allows this classification for any project. **The design is wrong here**, given the first priority of `docs/goal.md`.

**Proposed fix:** Separate recognition of a moved cache from permission to suggest removal. Require convincing evidence that the directory is a relocated build of this project, using the record and the relationship between the old project and build paths. In uncertain cases suggest another folder. Add a test containing unrelated files and a copied foreign cache.

## Important findings

### 4. A failed plain-CMake build loses user settings after a Qt refusal

**`found.py:269–280`, `cmake_commands.py:172–175`, `tests/test_build_qt_new.py:894–919`**

The existing test demonstrates the loss directly.

1. Plain CMake configures unsuccessfully with `-DX=1`.
2. The user fixes the project and runs `devflow4qt build --qt-path OLD`.
3. CMake takes another Qt and the tool refuses it.
4. The next `devflow4qt build` uses `--fresh`.

The test explicitly asserts that `X` has disappeared.

The tool warns the user about the impending loss, but proceeds automatically on the next run. A cache originating in plain CMake can contain many settings that the tool never recorded.

This behavior is deliberate in the design, but conflicts with the build requirement at `specs/build/spec.md:11–13` and the project's highest priority.

**Proposed fix:** Restore the previous plain-CMake cache after a refusal. Clear only the conflicting Qt references when trying again, or require an explicit choice of another folder if a clean retry cannot preserve the settings. Reverse the assertion that expects `X` to disappear.

**Evidence:** Code and existing regression test, not independently executed.

### 5. An overridden preset can allow the wrong Qt to pass validation

**`qt_choice.py:119–133,220–224`, `cmake_commands.py:176–186`**

`choice_with_preset()` combines the Qt names from the preset and command line without removing cache variables that `-D` overrides.

I verified with CMake 4.4.5 that `-DCMAKE_PREFIX_PATH=/override` replaces the preset's cache value. I then exercised the command planner and Qt checks using the two real Qt installations.

The folder and preset named Qt 6.8.3. The user supplied:

```sh
devflow4qt build -DCMAKE_PREFIX_PATH=/qt/6.10.1/gcc_64
```

The tool considered **both 6.10.1 and 6.8.3 acceptable**. Its configure command handed over `Qt6_ROOT` and `QT_ROOT` for 6.8.3, and the post-configure check accepted 6.8.3.

The effective cache setting names only 6.10.1. The existing-folder requirement calls for refusal before configuring.

**Proposed fix:** Compute the effective preset cache settings after command-line overrides before identifying Qt candidates. Preserve independently introduced environment settings. Test both conflicting versions and the case where `-D` clears a preset variable.

### 6. A Qt root left by failed plain CMake defeats `--qt-path`

**`cmake_commands.py:208–229`, `qt.py:301–323`**

When plain CMake has failed, `names_of_other_qts()` removes incompatible package directory variables, but leaves `Qt6_ROOT` and `QT_ROOT` in the cache.

I supplied a failed cache with `Qt6_ROOT` and `Qt6_DIR` pointing to 6.10.1, then requested 6.8.3. The generated command contained:

```text
env Qt6_ROOT=…/6.8.3/gcc_64 QT_ROOT=…/6.8.3/gcc_64 cmake -B build/dev -UQt6_DIR …
```

There was no `-UQt6_ROOT`.

The supplied CMake experiment in `probe8.log`, section 4, already demonstrates that the cached root wins over the environment. The result stayed at 6.10.1 until the cached root was removed.

This can lead to an unnecessary refusal followed by the loss in finding 4.

**Proposed fix:** Include conflicting cached roots in the narrowly selected variables to unset, respecting roots explicitly supplied in the current run. Extend the plain-CMake failure tests to use `-DQt6_ROOT`, not only `CMAKE_PREFIX_PATH`.

### 7. `--dry-run` executes a build program supplied by the project

**`build.py:216–234`, `cmake_commands.py:281–296`, `process.py:207–237`**

A dry run reaches `quiet_options()` and starts the program named by `CMAKE_MAKE_PROGRAM` with `--version`.

I ran the CLI with an audit hook, using an existing sample project and simulating only the sandbox's missing write permission.

```sh
devflow4qt build --dry-run -DCMAKE_MAKE_PROGRAM=/usr/bin/echo
```

The audit hook observed an actual process start:

```text
START ['/usr/bin/echo', '--version']
```

The command returned 0 and said that the dry run had changed nothing.

A build program can be a project-specific wrapper. Its `--version` invocation may initialize a toolchain, write files or start other programs. The same path can come from a pre-existing cache.

**Proposed fix:** During a dry run, use a known Ninja version when available. Otherwise omit `--quiet` and give the existing uncertainty notice. Do not execute an arbitrary build program to decide an optional output setting.

### 8. A full output pipe prevents termination

**`output.py:163–178`, `process.py:101–110,116–137`, `cli.py:221–231`**

The signal handler records the request and closes the keeper's pipe. It does not interrupt a blocking write by the tool itself. Python retries the write after the handler returns.

I started a real `devflow4qt build --dry-run` with stderr connected to a full pipe whose reader stayed open.

| Event | Observed result |
|---|---|
| Before SIGTERM | Blocked in `anon_pipe_write` |
| 62 seconds after SIGTERM | Still running in `anon_pipe_write` |
| After the reader drained the pipe | Exited with 1 and `stopped by SIGTERM` |

I also observed the blocking behavior with SIGINT.

An agent that stops reading output, sends SIGTERM and waits for the process can wait indefinitely.

**Proposed fix:** Make writes to pipes interruptible while retaining the safe handling around process creation. Use bounded waits with a signal wake-up mechanism, and allow the final stop message to be abandoned when the stream cannot accept it. Test a full pipe with an open reader in addition to the existing closed-pipe tests.

### 9. A timed-out question can leave descendants running

**`process.py:207–237`, `tests/test_process.py:580–591`**

`subprocess.run(timeout=...)` kills the immediate process when a question times out. Its descendants are outside the keeper's supervision.

I tested `ask()` with a small wrapper that waited for a one-second child. I shortened the question limit to 0.25 seconds.

```text
python gave no answer within 0.25 seconds
returned 0.25
child still running: /bin/sleep 1
```

I waited for and reaped the child.

The previous review rejected this possibility on the assumption that the questions start only well-behaved programs. Finding 7 shows that `ninja --version` can actually be an arbitrary wrapper. The existing timeout test starts `sleep` directly and cannot catch this failure.

**Proposed fix:** Supervise questions capable of starting descendants with the same session cleanup mechanism as other programs, including timeout cleanup. Test a wrapper with a child.

### 10. A preset's valid Ninja path can be overwritten

**`presets.py:28–39`, `cmake_commands.py:183–205,250–253`, `tests/test_build_presets.py:472–486`**

`CMAKE_MAKE_PROGRAM` is missing from `ASKED`.

Consider a folder whose cache names `/gone/ninja`. The developer changes the preset to name an existing `/usr/bin/ninja`.

I simulated the preset data after filtering through `ASKED`, then constructed the configure command. The preset values available to the planner were empty and it emitted:

```text
cmake --preset dev -B build/dev -DCMAKE_MAKE_PROGRAM=/tool/ninja
```

The added `-D` overrides the newly corrected preset. This violates the CLI requirement that a preset naming another available Ninja keeps it.

**Proposed fix:** Ask for `CMAKE_MAKE_PROGRAM` and apply the same effective-setting precedence as for other cache variables. Extend the missing-Ninja test to cover a replacement supplied by the preset.

### 11. A retry overrides settings that the preset should restore

**`cmake_commands.py:172–186`, `found.py:125–128`, `tests/test_build_presets.py:456–469`**

The test uses a preset containing `B=1`. The first run explicitly passes `-DB=2` and fails. The next run omits that option.

The test expects:

```text
cmake --fresh --preset mine -B build/mine … -DB=2
```

It then asserts that the cache contains `B=2`.

The build requirement at `specs/build/spec.md:117–118` says that the preset sets its own values again on the next run. The implementation and this test disagree with it. A setting such as `BUILD_TESTING` or `CMAKE_BUILD_TYPE` can consequently remain different from what the current preset requests.

**Proposed fix:** When replaying failed-run settings, exclude variables supplied by the current preset unless the user explicitly overrides them again in this invocation. Preserve unrelated options. Correct the test accordingly.

**Evidence:** Existing test and code inspection.

### 12. Some printed commands cannot reproduce the build

**`presets.py:326–345`, `build_choice.py:91–96`, `process.py:66–81`, `tests/test_build_presets.py:173–194`**

When a preset condition depends on the caller's environment, the query using marked values can fail. The tool then omits the uncertain variables from the printed command while passing their real values to the build.

The existing test demonstrates this with `CI=true`, `KIND=true!` and `OTHER=abc`. I also exercised the fallback directly:

```text
Actual environment additions: KIND=true!, OTHER=abc
Printed command: cmake --build build/mine
```

The notice acknowledges the omission. Nevertheless, the command on dry-run stdout is incomplete, and a script consuming that stream can silently build something different.

**Proposed fix:** Recover references individually when the combined marker query fails. When reconstruction remains impossible, keep the secret protected and withhold the incomplete executable line, as the tool already does for an unknown preset folder. Explain which settings must be provided.

The design deliberately permits the omission. The stronger printed-command requirement should prevail.

### 13. A dry run can name an executable that the printed installation will never provide

**`programs.py:149–160,190–205`, `tests/test_build_dry_run.py:373–405`**

With a marker-bearing requirement, the dry run assumes an executable below a digest-named installation folder before uv has determined whether the requirement applies.

On Linux I supplied the simulated export line:

```text
cmake==4.4.4 ; sys_platform == 'win32'
```

The dry-run planner returned the executable `cmake-2da3ee3593294d19/cmake/data/bin/cmake`. The real installation path falls back to the tool's CMake when the marker selects no package. The printed installation of the Windows-only requirement cannot provide the executable used by the following lines.

There is a related acknowledged problem for older Ninja packages. The test explicitly expects the dry run and real run to use different executable paths.

**Proposed fix:** Resolve the applicable requirement through uv without installing when possible. Otherwise report the unresolved program and withhold commands that depend on a guessed path. Test pasting the output for a non-applicable marker and an older Ninja distribution.

### 14. The token guarantee fails with an older supported CMake

**`build.py:303–307`, `cmake_commands.py:79–82`, `tests/test_build_presets.py:113–132`**

I tested the existing preset with `API_TOKEN=$penv{CI_TOKEN}` and a harmless sample token.

CMake 3.28.3 printed the following even with `-N --log-level=NOTICE`:

```text
Preset environment variables:

  API_TOKEN="demo_token"
```

CMake 4.4.5 did not print it. The real configuring process inherits the user's output streams.

This is a **previously documented limitation** in the design. It still contradicts the unconditional scenario at `specs/build/spec.md:59–61`. A project pinning an older CMake can expose a CI credential even without verbose output.

**Proposed fix:** Detect versions or behavior that expose preset environments and prevent unsafe output before configuring. If safe execution cannot be provided, refuse the affected combination with a clear explanation. Add a real older-CMake test with a sample token.

### 15. Cleanup can remove unrelated directories in the data folder

**`programs.py:243–244,280–286`, `tests/test_programs.py:189–210`**

`_remove_left_overs()` removes every directory matching `*.tmp` that is older than a day. It does not establish that this installation mechanism created the directory.

I intercepted `shutil.rmtree` and supplied an old `programs/work.tmp`. The function requested its removal.

Installing Ninja can consequently remove an unrelated directory saved under the programs directory. An age threshold also gives no proof that another installation has finished.

**Proposed fix:** Restrict cleanup to the exact naming scheme used by installations and establish ownership with a private installation marker. Protect active installations from cleanup. Test an unrelated old directory alongside genuine leftovers.

## Minor findings

### 16. A full temporary filesystem is reported as an invalid preset

**`data/answer.py:15–17`, `presets.py:171–182,290–295`, `tests/test_presets.py:416–446`**

I ran the actual CMake 4.4.5 question with its answer directed to `/dev/full`. The Python helper printed a traceback ending in `OSError: [Errno 28] No space left on device`. CMake returned 0.

The missing answer becomes `_RefusedError`. For an offered preset, the final message then says that CMake does not take the preset and advises correcting it, with status 2.

**Proposed fix:** Distinguish failure of the query infrastructure from rejection of a preset. Catch expected I/O errors in the helper and report status 1 with a useful suggestion about free space or `TMPDIR`. The existing truncated-answer test should check this distinction.

### 17. The missing-Qt advice can lead directly to another refusal

**`qt_choice.py:339–372`, `build.py:325–330`, `tests/test_build_qt_existing.py:959–994`**

For an existing build with Qt 6.4.2, a project that now requires 6.9, and no suitable Qt in `~/Qt`, the message advises:

```text
install Qt 6.9 or newer and name its folder with --qt-path
```

I exercised this message and the subsequent existing-folder check. Supplying an installed 6.10.1 with `--qt-path` produces status 2 because the folder keeps 6.4.2.

**Proposed fix:** When the folder already has a Qt, include the need for a new build folder in the first message. Offer the safe removal command where permitted and explain which settings would be lost.

### 18. The sanitizer check overlooks a later removal of the assertion macro

**`sanitizers.py:87–102`, `tests/test_build_settings.py:392–462`**

For these flags:

```text
-fsanitize=address,undefined -D_GLIBCXX_ASSERTIONS -U_GLIBCXX_ASSERTIONS
```

`_lacking()` returned an empty set. I verified with the GCC preprocessor that `_GLIBCXX_ASSERTIONS` was absent.

The tool handles later `-fno-sanitize` options but checks macro definitions for presence alone. It can therefore give the user no warning that the standard-library checks are missing.

**Proposed fix:** Track definitions and undefinitions in order. Add a source-specific `-U_GLIBCXX_ASSERTIONS` case to the existing compiler flag tests.

### 19. Leading whitespace can hide a project version

**`programs.py:432–445`, `tests/test_programs.py:430–474`**

For `dev = [" cmake==3.28.4"]`, the installed `packaging` requirement parser recognized `cmake==3.28.4`. The package's `_names_in_group()` returned `{''}`.

The initial name check can consequently skip the lock lookup altogether and select the tool's CMake.

**Proposed fix:** Strip leading whitespace before matching a requirement name. Add an actual uv lock and export test for this spelling. I verified the parser discrepancy, but could not create the corresponding lock file.

### 20. An ordinary unit test depends on the user's installed Qt kits

**`tests/test_qt.py:527–543`**

`test_the_packages_of_the_installed_qts()` reads the real `Path.home()` without using the isolated `home` fixture or the `qt` marker. It also assumes that every matching `Qt6*Tools` directory has a readable `Targets.cmake`.

The test passed on this computer. An incomplete kit, a different Qt packaging layout or an unreadable targets file can fail the ordinary test suite. Without an installation the check silently disappears.

**Proposed fix:** Keep representative module layouts in deterministic fixtures. Move the real installation comparison into the marked Qt tests with explicitly selected kits.

## Structure

Two changes would make the next commands easier to implement and would address several findings above.

- **Represent a checked build location separately from its display name.** `Build.place` currently serves as a CMake argument, a relative display path and an input to destructive advice. Keep the absolute checked location authoritative for operations. Make ownership evidence an explicit input to removal suggestions.
- **Compute effective settings once.** `qt_choice.py`, `found.py` and `cmake_commands.py` independently combine parts of the preset, cache, previous run and current arguments. Give them one shared representation of effective values and their origins. Qt validation, command construction, retries and diagnostics can then follow the same precedence rules.

The separation of command execution, output, cache reading and Qt identification is otherwise useful. I would retain those boundaries.

## Checked without further remarks

- Package entry points, help, version and argument validation.
- Project discovery, including comments, nested projects and worktree boundaries.
- Normal command quoting and separation of standard output from diagnostics.
- The preservation of inherited environment variables for build programs in the ordinary execution path.
- The normal build-folder lock and its transfer to the keeper.
- The revised exclusive creation and atomic replacement of record files.
- Qt version identification for the installed 6.4.2, 6.8.3 and 6.10.1 installations.
- Reading a real CMake file API reply from the supplied experiments.
- The standard-library-only runtime dependency rule.
- Scenario coverage checks for both `0001-add-cli` and `0003-build`.
- `git diff --check` for the requested range.

## Limits of the check

The sandbox made the repository, `/tmp` and other temporary storage read-only. I therefore could not perform `uv sync --locked`, run the complete parallel suite, configure fresh projects, perform installations or compile new Qt examples. Network access was also restricted.

I used the existing Python 3.12.13 environment and ran **149 selected tests successfully**, with bytecode writing and pytest's cache disabled. I also used real CMake 3.28.3 and 4.4.5 queries, GCC preprocessing, real subprocess and signal experiments, and simulated cache, record and preset inputs. I read the supplied experimental notes and previous review verdicts.

The findings identify where an entire build was not independently reproduced. No suggested removal command was executed.

**No files, commits or Git state were changed.**
