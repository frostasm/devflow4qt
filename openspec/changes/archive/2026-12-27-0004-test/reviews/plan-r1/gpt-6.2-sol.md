---
reviewer: codex:gpt-6.2-sol:high
date: '2026-12-27'
commits: b21b98c0b7789093f079ca95b05fa7a28f9c6705
---

# Review of `devflow4qt test`

**Revise the design and plan before implementation.** All 36 scenarios have exactly one task, but several tasks lack a design that can satisfy them. The most serious gaps allow stale test registrations to run, allow a passing fixture to stand in for a skipped chosen test, or allow the output filter to discard a failure diagnostic. The CTest listing step can also outlive the build lock.

I started at **09:07:25 UTC on 2026-12-27**. The review was read-only. No repository files or Git state changed. Test requirements (`openspec/changes/0004-test/specs/test/spec.md`) · Design (`openspec/changes/0004-test/design.md`) · Tasks (`openspec/changes/0004-test/tasks.md`) · Implementation plan (`.agents-workdir/feat--0004-test/plan.md`)

## Findings

### 1. Critical — §2 treats a timestamp as proof of test generation

**Problem and example.** On a filesystem with coarse timestamps, a second configure can write a valid `CTestTestfile.cmake` within the same timestamp tick. The proposed rule then reports no tests and exits 2. The reverse error is possible even with precise timestamps. Consider a parent that enables testing after `add_subdirectory(child)`, with testing in the child controlled by its own option. A fresh parent file can still reference `child` after the child stops generating its file. CTest can then read the old child file and run removed tests. The saved probe establishes that turning testing off leaves the old root file behind even with `cmake --fresh`. It does not establish the proposed inference for every reachable file or generator.

**Replacement.** Give discovery a per-configure result that distinguishes **absent**, **current**, and **unverified** registrations. Require generation evidence for every reachable generated test file before allowing CTest to consume the tree. Equal timestamps are inconclusive. A fresh root supplies no evidence about a child. An unverified tree cannot justify an early refusal or a successful run using its old entries. Settle how to obtain that evidence before implementation, without deleting files in an existing build as a shortcut. Test same-tick rewrites, a stale child behind a fresh root, and ON → OFF with and without `--fresh` under Ninja and Unix Makefiles. The child case and generator comparison are proposed regressions, not reruns of the saved probe. Design §2 (`openspec/changes/0004-test/design.md:36`) · Saved freshness observations (`.agents-workdir/_shared/next-test.md:78`)

### 2. Important — §2 cannot decide completeness from line prefixes

**Problem and example.** `if(CTEST_CONFIGURATION_TYPE OR EXISTS "built.marker")` passes the prefix rule and can change its answer after the build. I verified with CMake 4.4.5 in script mode that a condition of this form takes the filesystem-dependent branch. In the other direction, a static `add_test()` with a multiline command argument can be rejected by a physical-line scanner even though the registration is fixed. The rule also skips early listing when there are no selectors. A project that calls `enable_testing()` and generates a fresh, empty test file must still get status 2 before building.

**Replacement.** Recognize complete statements in a conservative subset of CMake’s generated files. Accept the generated configuration predicates in their full form, and resolve each literal `subdirs()` reference as CTest does. Treat unrecognized forms, unreadable files, and unproven child references as uncertain. Evaluate an empty selection request early when the static tree can be empty, including when a configuration guard removes its only test. Keep the existing decision about projects that rewrite generated test files during the build. Design §2 (`openspec/changes/0004-test/design.md:36`) · Second review verdict (`openspec/changes/0004-test/reviews/spec-r2/verdicts.yaml:14`)

### 3. Critical — §2 runs project code through a question that can outlive the lock

**Problem and example.** `process.ask()` has a fixed one-minute timeout, waits for EOF on stdout and stderr, and passes no lock to the child. A `PRE_TEST` discovery program can start a helper that retains a capture descriptor. Listing can then wait past CTest’s own exit. If the tool is killed while discovery is running, the lock is released and the code that would restore `LastTest.log` goes with it. Another build can enter while discovery still runs. The proposed ten-minute wait makes that exposure longer. The CLI also requires a command that can change files to be printed before it starts.

**Replacement.** Specify a managed listing operation with the build lock, an explicit timeout, bounded capture after child exit, and stop behavior equivalent to the test run. Print a listing command before it runs when it can execute project code or change files. Protect the prior CTest log through listing success, error, timeout, and interruption, and define recovery after an abrupt client exit before the next run enters the folder. Verify which CTest files listing touches and which output can safely be shown on an error. Give the process task ownership of this interface before the CTest task uses it. Design §2 (`openspec/changes/0004-test/design.md:36`) · `ask()` (`src/devflow4qt/process.py:217`) · CLI printed-command requirement (`openspec/specs/cli/spec.md:79`)

### 4. Critical — §5 leaves pipe shutdown and forwarding underspecified

**Problem and example.** I verified that an exited Python child can leave `b'finished\xff\r\npartial'` queued while a process in another session holds the pipe open. EOF is unavailable after the queued bytes are consumed. Waiting for the keeper before reading can also deadlock when CTest fills the pipe. Reading until the first would-block after keeper exit can run indefinitely if the escaped process keeps writing. A forwarding write that raises `Stopped` on `EPIPE` adds another exit path. If it escapes before the keeper is joined, the CLI can return while tests are still being stopped.

**Replacement.** Keep the keeper’s control pipe independent of captured output. Drain output concurrently with the keeper using bounded nonblocking reads, and preserve stdout and stderr destinations. Forward through the existing watched-write behavior, with a shared deadline for draining after a stop. Once the keeper exits, drain a finite snapshot of queued bytes, flush the partial line, and close the capture descriptor. On output failure or callback failure, close the control writer and wait for cleanup before propagating the error. Preserve bytes through LF framing and forwarding. UTF-8 `surrogateescape` followed by an unrelated output encoding does not guarantee a byte-for-byte round trip. Cover a full pipe, a trickling reader after SIGTERM, `EPIPE`, a partial line, invalid bytes, and an escaped writer. Design §5 (`openspec/changes/0004-test/design.md:84`) · `run()` (`src/devflow4qt/process.py:155`) · Keeper cleanup (`src/devflow4qt/keeper.py:27`) · Watched writes (`src/devflow4qt/output.py:177`)

### 5. Important — adding text to `Stopped` loses it at the CLI boundary

**Problem and example.** Task A assigns “`Stopped` with a text”, but `stop_by_signals()` raises a new `Stopped(signal)` on exit, and `cli.main()` formats only the signal. I sent the current handler SIGTERM, raised a `Stopped` carrying `net`, and verified that the caller received a different exception with no `net`.

**Replacement.** Carry optional stop context through the request and CLI boundary, preserving the first signal. Populate it after the keeper has ended and the bounded drain has updated progress. Have `cli.main()` render it in its one final line. Test the actual CLI with one completed test and two tests still waiting, and check that their same-session descendants have ended before the CLI returns. Signal context manager (`src/devflow4qt/process.py:125`) · CLI final line (`src/devflow4qt/cli.py:212`) · Plan task A (`.agents-workdir/feat--0004-test/plan.md:64`)

### 6. Critical — §5 matches the shape of progress without proving its source

**Problem and example.** Under `-j 2`, `outer` fails while `net` is running. Its output contains `2/2 Test #2: net .... Passed 0.01 sec`. That line can match the next result’s number, total, and test identity. The filter drops it and marks `net` complete. The real result can later differ in elapsed time or say `Timeout`. A SIGTERM in between can omit `net` from the last line. The saved parallel output also shows that the result ordinal and the test number are different fields. A failed, skipped, disabled, or not-run result must update tracking even when its line stays visible.

**Replacement.** Suppress progress and update authoritative running state only from a stream or format with a demonstrated boundary between scheduler records and test output. Keep ambiguous bytes. Establish that boundary with a real CTest regression where a failed test emits the *next valid outer* start and result lines while another test is running. If CTest’s ordinary stream cannot supply it, settle the conservative fallback with the owner before promising both complete diagnostics and complete suppression. Project `testPresets.execution.repeat` is outside the chosen invocation. A nested `ctest --repeat` can still produce repeated progress-shaped diagnostics and belongs in the adversarial test. A tracker that supports outer repeat events needs to distinguish an attempt from a final result. Design §5 (`openspec/changes/0004-test/design.md:84`) · Saved parallel output (`.agents-workdir/_shared/test-questions/probe6/out.txt:1`) · Project test-preset decision (`openspec/changes/0004-test/decisions.md`)

### 7. Critical — §4 reconciles names without proving which registrations passed

**Problem and example.** Let `a/io` have label `quick` and skip, and `b/io` be an automatically added fixture setup that passes. For `test io -L quick`, the XML can contain two `io` rows. Name counts alone cannot establish that a *chosen* registration passed. Similarly, if listing reports `a` and `b` but execution drops a fixture or replaces a registration with another of the same name, the proposed minimum name counts can still pass. An included file is evaluated anew when CTest starts the real run and can return a different set.

**Replacement.** Define the execution contract around a registration identity, the user-selected set, and the fixture-expanded set. Reconcile a fresh report against the expected scheduled registrations and require a pass attributable to the user-selected set. Treat missing, ambiguous, unexpected, unreadable, or malformed result data as a CTest failure when it prevents that proof. Establish which CTest output supplies identity before fixing `read_report()` to return name-only tuples. Where discovery changes between invocations, specify what can be validated before launch and what can only fail closed afterward. Test disappearing registrations and fixtures, and two same-name registrations with different roles and outcomes. Design §4 (`openspec/changes/0004-test/design.md:61`) · Proposed report interface (`.agents-workdir/feat--0004-test/plan.md:37`)

### 8. Important — §§3–4 leave report ownership and missing-program evidence open

**Problem and example.** Unlinking a fixed `Testing/Temporary/devflow4qt.xml` destroys the previous report before the new run produces one. A stopped CTest may produce no report. Separately, I parsed the saved JUnit report for `gone`. Its skip reason is only `Unable to find executable`. The name `nowhere-prog` is in `system-out`, and the listing can omit `command` or return `null`. The proposed tuple and the instruction to ignore the report’s output leave scenario 6.8 without a reliable source for the program name.

**Replacement.** Use a fresh report for each execution and publish the validated report to any documented stable path only after it is complete. Establish ownership of that destination. Read testcase records incrementally and retain structured missing-program evidence, extracting the CTest diagnostic when the JSON command is absent. Use the evidence for the first program, the count of the others, and the default-target advice. Keep the four outcome classifications in §4. The saved report supports them, including `notrun` for both genuine skips and failures to start. Design §§3–4 (`openspec/changes/0004-test/design.md:50`) · Saved JUnit report (`.agents-workdir/_shared/test-questions/probe5/F/b/j.xml:22`)

### 9. Important — §§1 and 3 introduce two unsupported-input policies

**Problem and example.** A valid selection of many names or labels can exceed 20,000 bytes and receive status 2 merely because the chosen representation is large. In CMake 4.4.5 script mode I verified that a 30,003-byte expression compiled and a 60,003-byte expression failed. The saved CTest probe records the more dangerous case of a rejected expression with exit status 0. Separately, selecting a project-pinned CMake below 3.21 can work for `build` but is refused by the proposed `test` flow. The design gives neither the status nor the recovery for that compatibility decision.

**Replacement.** Keep anchored expressions for ordinary selections. Specify a one-run fallback for large selections, such as CTest’s registration-number selection from the same verified list. Verify fixture handling, repeated names, and how its printed command can be replayed before choosing it. Splitting the tests across invocations can run shared fixtures repeatedly. If a range of valid selections or CMake versions must be refused, record that observable limit, status, and recovery explicitly. For versions below the report floor, establish an older reporting path or get agreement on the floor. Keep the CTest paired with the chosen CMake in both cases. Design §1 (`openspec/changes/0004-test/design.md:23`) · Design §3 (`openspec/changes/0004-test/design.md:50`) · Program-version decision (`docs/decisions/0006-the-tool-names-the-versions-of-its-programs.md`)

### 10. Important — §§2, 4 and 7 need explicit selection and rerun rules

**Problem and example.** `chosen()` returning a nonempty list does not distinguish `io parsr` or `-L quick -L fast` from valid input. For reruns, retaining `--label quick` rejects a failed unlabeled fixture cleanup or omits it. For `-DBUILD_TESTING:BOOL=OFF`, appending `-DBUILD_TESTING=ON` while retaining contradictory definitions leaves the proposed command dependent on their ordering. When eleven explicit names fail, repeating the original command necessarily includes its original selector list.

**Replacement.** Check every supplied name and label against the full current inventory, then evaluate the intersection of the two selector groups. Report missing tokens separately from an empty intersection. For at most ten failed registrations, replace the name selection with their distinct names and clear the label selection. Under the existing same-name rule, the rerun can include another registration of a failed name. Above ten failures, repeat the original invocation without appending an extra list. When the accepted cache says `BUILD_TESTING` is off, replace definitions of that cache key, including typed forms, with one enabling definition. Preserve the other options and quote the resulting command through `suggest()`. Selection and rerun requirements (`openspec/changes/0004-test/specs/test/spec.md:45`) · `suggest()` (`src/devflow4qt/suggest.py:57`)

### 11. Important — §§1 and 8 do not cover both dry-run paths or establish command order

**Problem and example.** `_foretell_preset()` returns before there is a `Build` or `Ready` when an uninstalled CMake leaves the preset folder unknown. `after_building()` cannot append the CTest preview on that path. Passing the placeholder `FOLDER` through `run()` would put a fictitious command on stdout, contrary to the existing unknown-preset output contract. On the known-folder path, `Ready.model` is `None`. `chosen.build_type` can say Debug despite an explicit Release setting, and it is empty for a project preset. A dry-run CTest line cannot derive its `-C` from that field alone.

**Replacement.** Define the flow in the plan. On a real run, retain the existing notices through configure and acceptance, then validate the early selection under the lock before printing the build command. After a successful build, list and validate the final selection, issue test notices, print CTest, and report the result. A known-folder dry run prints configure, build, then CTest. It derives a provisional configuration from the effective configure inputs and names what only configuring can settle. An unknown-folder dry run extends the existing stderr notice’s placeholder chain with CTest and leaves stdout for runnable commands. Make the extension receive the actual build `Command`, or a structured preview of it, instead of reconstructing its context from a formatted `last` string. Exercise both dry paths and assert the order against the existing build tests. Current build flow (`src/devflow4qt/build.py:196`) · Unknown-preset preview (`src/devflow4qt/foretell.py:46`) · Existing dry-run regression (`tests/test_build_dry_run.py:801`)

### 12. Important — §6 needs the effective environment and an ordered override check

**Problem and example.** The build command already carries the preset environment as symbolic `changes` and `untold` names. Rebuilding it from resolved strings can expose a caller secret in the printed CTest command. Scanning test properties for `halt_on_error=1` is also insufficient. An `ENVIRONMENT_MODIFICATION` that appends `:halt_on_error=0` defeats the default. A subsequent `reset` can restore it, depending on the value set by `ENVIRONMENT`. Likewise, scanning for any `-fsanitize=undefined` flags a target that later uses `-fno-sanitize=all`.

**Replacement.** Derive CTest’s environment from the actual build `Command`, preserving symbolic values and `untold`. Evaluate `DISPLAY`, `WAYLAND_DISPLAY`, and `QT_QPA_PLATFORM` after preset changes. Add offscreen to the build and both CTest paths when all three are empty. Prepend the UBSan default to the effective preset-or-caller value, and reuse the existing ordered compiler-flag handling. Evaluate each scheduled test’s `ENVIRONMENT`, then its ordered `ENVIRONMENT_MODIFICATION`, including fixtures. Count and name overrides that defeat the default, covering append, reset, unset, and an explicit caller override. Build environment construction (`src/devflow4qt/cmake_commands.py:89`) · Sanitizer flags (`src/devflow4qt/sanitizers.py:89`) · Design §6 (`openspec/changes/0004-test/design.md:101`)

### 13. Important — §7 applies the separator rule after `argparse` has partly applied it

**Problem and example.** On Python 3.12.13, 3.13.13 and 3.14.5, a subparser with `nargs="*"` parsed `test a -j 2 b -- --verbose --` as names `['a']` and leftovers `['b', '--', '--verbose', '--']`. For `test a -- --verbose --`, it consumed the separator and put both later tokens in the names. It also accepted `-4` as a positional before the separator in one placement and left it unknown in another. The top-level parser rejected `parse_known_intermixed_args()` with subparsers on all three versions.

**Replacement.** For `test`, split the original command arguments at the first literal `--` before parsing. Parse options in the prefix and collect its remaining names in order, applying the same dash rule to every prefix name. Append the suffix verbatim, including any later `--`. Keep existing unknown-option diagnostics. Emit offered options first, use `--label=VALUE` for a dash-leading label, and then emit names with the separator when needed. Test round trips through the POSIX shell for `--verbose`, `--`, `-4`, spaces, quotes, and options between names. Design §7 (`openspec/changes/0004-test/design.md:110`) · Current parser entry point (`src/devflow4qt/cli.py:234`)

### 14. Important — the plan assigns dependent interfaces to parallel implementers

**Problem and example.** A and B run in parallel, yet B needs a managed question timeout, capture, lock, and error contract that A does not own in the table. C owns only `build.py`, yet the unknown-preset preview lives in `foretell.py`, and the proposed `Ready` omits the actual build command. E and F both modify `testing.py` after D. E needs to place reporting and stop handling around the same CTest invocation where F needs to add environment, notices, and dry-run handling. Task M can start before F finishes changing that path.

**Replacement.** Resolve the process, listing, and build-context interfaces before their implementers start. Assign the managed-process API to A and make B depend on it, or define a single task that owns both. Give C the files needed for both preview paths. Have one task own integration in `testing.py` at a time. Result parsing and environment calculation can proceed in parallel in separate files against agreed contracts. Run the stop mutations against the final integrated path. Plan interfaces and task table (`.agents-workdir/feat--0004-test/plan.md:23`)

### 15. Important — the planned combination tests encode assumptions that `test` breaks

**Problem and example.** `tests/rules.py` appends `--dry-run` and `--verbose` to the end of argv. For `test -- -x` those become test names, so a supposed dry run can actually build. The helper also expects status 2 and identical output in both dry and real runs for a wrong input, while a name refusal may require a real configure. Its verbosity comparison assumes only CMake’s quiet options change. Its jobs check can pass when `-j 2` reaches CMake and is missing from CTest.

**Replacement.** Put injected options before the separator and classify refusals by stage. Model CTest’s allowed verbosity and preview differences and check jobs independently on both commands. Add the cross-task regressions in findings 1–13 to the named tasks. In particular, require the outer-shaped diagnostic collision, fixture identity collision, shutdown with blocked output, and missing-CMake preview. Include a compiled target in the rebuild and compiler-error cases so the tests can catch a run against a leftover binary. Test rules (`tests/rules.py:88`) · Jobs check (`tests/rules.py:292`) · Tasks 7–10 (`openspec/changes/0004-test/tasks.md:57`)

## Scenario audit

“Covered” means the design has a workable route for the stated example. It does not mean the future implementation passed a test. Numbers refer to the findings above.

| Task | Scenario | Review |
|---|---|---|
| 4.2 | Tests after a change | Covered by the existing configure/build flow. Require a compiled regression (15). |
| 4.3 | Error in the code | Covered if the CTest step is reachable only after build success. Test with an old executable in place (15). |
| 4.4 | Build during the tests | Covered by passing the existing lock through the actual CTest run. Listing needs the same protection (3). |
| 4.5 | Together with CTest | Native CTest logging and `--rerun-failed` provide the route. Protect discovery’s interaction with the logs (3, 8). |
| 4.6 | Another build | Covered by `--test-dir` and the preset environment, provided every listing uses the actual command environment (11–12). |
| 4.7 | Tests of a build type | Covered by using the accepted model’s `-C` for both listing and execution. Recognize generated guards (2, 11). |
| 4.8 | Jobs of the tests | Covered by explicit `-j N` and omission otherwise. Check CTest and the build independently (15). |
| 4.9 | One test | Anchoring covers exact matching. Define separator handling for `-x` (13). |
| 4.10 | Name with signs | Covered by CTest escaping and `Command` shell quoting for the stated name. |
| 4.11 | Labels and names | One alternation per selector group provides OR within each group and AND between them (10). |
| 4.12 | Fixture | CTest adds the shared setup in one run. Account for the fixture in results (7). |
| 5.2 | Misspelled name | Requires an early, current inventory and validation of every supplied name (1, 2, 10). |
| 5.3 | Test that was just written | Covered by deferring an included discovery file until after a successful build (2–3). |
| 5.4 | Test that was removed | Covered by the same deferral and a fresh post-build inventory (1–3). |
| 5.5 | Unknown label | Requires validating `fast` even when `quick` matches (10). |
| 5.6 | Name without this label | Requires an empty-intersection diagnostic after validating both selector groups (10). |
| 5.7 | No test | An absent root is covered. A fresh empty root or static empty tree also needs a pre-build decision (1–2). |
| 5.8 | Tests that are switched off | Depends on generation evidence and a replayable replacement for `BUILD_TESTING=OFF` (1, 10). |
| 6.2 | All pass | The status table covers passed, skipped, and disabled outcomes. |
| 6.3 | Different failures | The status table covers failures to start and missing fixtures. Preserve the individual diagnostics (4, 6–8). |
| 6.4 | Nothing has passed | The stated example with distinct names has a route. The duplicate-name variant can falsely succeed (7). |
| 6.5 | Error of CTest | Covered by the listing error path if it surfaces the CTest diagnostic and exits 1 (3). |
| 6.6 | Two failures | Needs explicit removal of the original label filter in the offered command (10). |
| 6.7 | Many failures | Repeating the original unfiltered invocation satisfies this example (10). |
| 6.8 | Program that the build does not make | The proposed report interface lacks the program name when listing omits the command (8). |
| 7.2 | One failure among many | Requires bounded, lossless forwarding and a proven progress boundary (4, 6). |
| 7.3 | Output that looks like CTest | The stated `inner` name can pass the proposed filter. Matching the outer number and name exposes the requirement gap (6). |
| 7.4 | Everything | Covered by `-V` with direct output inheritance. |
| 7.5 | Stopped during a test | The keeper supplies session cleanup. The new drain, tracking, and final-line path need a contract (4–6). |
| 8.2 | Undefined behavior | The default plus the effective inherited options provides a route, including stack traces (12). |
| 8.3 | Option of the caller | The explicit option must win after the default is prepended (12). |
| 8.4 | Preset with sanitizers | The accepted model supplies compile flags for project presets as well as `asan` (12). |
| 8.5 | Option of a test | Basic replacement and unset are covered in intent. Define ordered property evaluation (12). |
| 8.6 | Computer without a display | Covered when both build and CTest commands receive and print the effective offscreen default (11–12). |
| 8.7 | Platform of the caller | Covered by evaluating the preset environment first and letting CTest apply per-test overrides (12). |
| 9.2 | Dry run with a name | The known-folder route can satisfy it. Specify configuration forecasting, both preview paths, and log immutability checks (11, 15). |

## Complexity to remove

The guessed next ordinal and total in `Progress` add state without establishing provenance. Resolve the CTest output boundary first, then keep only the state that boundary supports. Similarly, reuse the actual build `Command` for CTest’s environment and pass structured build facts to the preview and summary. Deriving those facts again from `Build`, a nullable model, and a formatted last line creates multiple sources for the same settings.

## What I tried and what I read

I exercised `argparse` on the three Python versions listed above. I used the current process code to verify SIGTERM cleanup of a child and same-session helper, and to reproduce the loss of enriched `Stopped` context. I separately verified inherited pipe descriptors, queued bytes, and a partial final line with Python processes. I ran CMake 4.4.5 script-mode checks from anonymous memory descriptors and parsed the saved JUnit report with the standard library.

I read the requested repository rules, decisions, specifications, archived designs, source modules, plan, and the source and saved evidence from probes 1–8. The sandbox refused creation of a temporary directory, so I did not rerun the CTest projects in place. The stale-child example, output collision, changing registration inventory, and duplicate-name fixture case are design counterexamples for integration tests. Their full CTest executions remain unverified.
