---
reviewer: codex:gpt-6.2-sol:high
date: '2026-12-27'
commits: 5e59426393fa9361c04c78615fcc9103b7c8f083
---

# Second review of `devflow4qt test`

**Revise the design and shared interfaces before implementation.** The first review fixed several concrete gaps, including early checks for empty test lists, missing executable names, and stop messages that reach the CLI. Five issues still affect correctness. A stale child registration can escape the snapshot, discovery can outlive the lock, an output failure can leave a helper running, the progress filter can mistake project output for CTest output, and a passing fixture can still stand in for a chosen test when discovery changes.

I started at **09:27:16 UTC on 2026-12-27**. I matched all **39 scenarios** to exactly one task. The repository and Git state were untouched.

## Findings

### 1. Critical — Design §2 and D14 — A child can become reachable with an old test file

The proposed `test_files(folder)` snapshots files reachable through the **old** root. A child newly reachable through the **new** root can therefore look freshly created even when its file is old.

**Example.** Configure once with a child whose tests are enabled. Configure again without adding that child, leaving its build files on disk. Then reintroduce `add_subdirectory(child)` before the parent’s `enable_testing()`, with the child’s own testing switched off. The new root can name the child. The pre-configure walk missed its existing file, and the post-configure walk now sees it for the first time. CTest can run those old tests. The saved trial establishes that a referenced child file survives when that child stops generating it. The three-configure sequence is a counterexample derived from the proposed snapshot interface.

**Replacement.** “Record existing candidate `CTestTestfile.cmake` files independently of the old root’s reachability. After configuring, check every file reachable from the new root against that inventory. Keep absence, proven generation, and unknown state distinct. Issue status 2 with a quoted single-file removal command only for a verified stale generated file inside the resolved build folder. If its identity or ownership is uncertain, name the path and the corrective action without offering removal.” Test the disappearing and reappearing child, an unreadable branch, and a child path that resolves outside the build folder. The inode and nanosecond-time pair is useful evidence for the tested generator, with narrower scope than a general generation guarantee.

### 2. Important — Design §§1–2 — Reusing a certain list needs an explicit invalidation path

The revised design says when an early answer may be reused. It leaves open what happens when the test tree changes during the build and what “the same” includes. An early JSON answer is also only an inventory of registrations. An executable can be absent from that answer and available after the build.

**Example.** A build step triggers CMake again, rewriting the root and stopping generation of a child’s test file. That child file was fresh at the first configure. It is now stale, so comparing it only with the snapshot taken before the first configure gives the wrong answer. A simpler case is a previously absent child file appearing during the build while the root bytes stay identical.

**Replacement.** “Cache the early registration inventory together with the accepted configuration and the full reachable graph, including missing child files. After a successful build, reuse its registration facts only if that graph and configuration still match. Otherwise inspect the new generation and list again. An invalid selection discovered at this stage ends with 1. Refuse to run a tree whose current registrations cannot be established.” Define the static subset in terms of complete statements and literal `subdirs()` arguments. A full CMake parser is unnecessary. Deferring an unfamiliar multiline form is reasonable, but it can change an unknown-name refusal from 2 to 1 or let a compiler error take precedence. The verdict should acknowledge that observable consequence.

### 3. Critical — Design §2 and plan `ask()` / `list_tests()` — Discovery can outlive the lock and lose the previous log

The reason for withholding the lock assumes discovery only reads. Discovery writes `LastTest.log` and may execute project code through an include. The current `ask()` has no keeper or lock inheritance. Its `communicate()` also waits for capture descriptors to close. A `finally` in the client cannot restore the log after that client is killed.

**Example.** A discovery include starts a helper that retains stdout and writes into the build folder. Kill the tool after it has moved `LastTest.log` aside. A subsequent `devflow4qt build` can acquire the lock while discovery is still active. I separately verified that the current `ask()` waits for an inherited capture descriptor even when the process that gave the answer has exited. Showing the listing command only on failure also misses the CLI requirement to print a command before it changes something. The final CTest invocation cannot replay a discovery that rejects a selector before that invocation starts.

**Replacement.** “Run CTest discovery through a keeper that inherits the folder lock and keeps it out of CTest and its descendants. Apply the ten-minute limit and bound capture after CTest exits. Print the discovery command before it runs. Restore the previous log before the lock is released, using a keeper-owned transaction or a recovery record handled under the lock before another tool operation uses the folder.” If discovery should remain hidden, the common printed-command requirement needs an explicit exception. See `openspec/specs/cli/spec.md:79`, `process.py:217`, and `keeper.py:39`.

### 4. Critical — Design §5 and plan task A — An output failure can arrive after the keeper has stopped supervising

Closing the control pipe, draining, and joining is the right order when the keeper is still active. The current keeper cleans its session only on a nonzero status. With buffered forwarding, it can exit successfully before `run()` sees an output failure.

**Example.** CTest exits 0 after leaving a same-session helper. The parent then forwards the last queued block and encounters `EPIPE`. Closing the control pipe and joining the already-exited keeper leaves the helper running. I verified the underlying behavior with the current `run()` and a short-lived Python child. `run()` returned 0 while the same-session helper was alive. The new capture path makes this relevant even when the caller sees a failure.

**Replacement.** “For managed test operations, clean up same-session descendants on every exit. Once the keeper starts, any capture, callback, or forwarding exception closes the control writer and takes the cleanup path before it is propagated. After keeper exit, drain a finite snapshot of queued bytes and deliver the final LF-unterminated line. On stop, use one forwarding deadline across the drain, including when a slow reader accepts a little output at a time.” Keep forwarding byte-for-byte and leave stderr on its existing destination. The CLI’s exception for processes that moved to their own sessions still applies. Assign the required `keeper.py` change to task A.

### 5. Critical — Design §5 and the rejection of first-review G6 — The first `1/TOTAL` can come from project code

Taking the total from the first genuine CTest result handles fixture expansion. The proposed filter has no way to establish that the first matching line is genuine. The verdict’s claim that CTest later prints the real line also fails if the run is interrupted before the test finishes.

**Example.** A CTest include invokes `execute_process()` and emits `Start 2: net` followed by `1/1 Test #2: net .... Passed 0.01 sec` before any test starts. I verified in CTest 4.4.5 script mode that an included command can emit these bytes on stdout. Under the proposed rules they can seed the total and mark `net` complete. There is another route after scheduling begins. A failed test emits the next plausible result for a still-running `net`, and SIGTERM arrives before its real result. The filter has discarded failure output and removed `net` from the stop message. Saved output also shows a genuine first result that is **disabled**, so the tracker must consume more than passing results.

**Replacement.** “Suppress progress and update running state only on records whose source is established. Forward ambiguous bytes. Determine the total from the first confirmed result, regardless of outcome.” Verify a source boundary on supported CTest versions before fixing the `Progress` interface. If ordinary CTest output cannot supply that boundary, preserving complete diagnostics and naming only confirmed running tests requires an explicit change to the suppression and stop requirements. Add regressions for a discovery prelude, a matching failed-test line followed by SIGTERM, and a disabled first result.

### 6. Critical — Design §4 and plan `Entry` / `read_report()` — A changing inventory can still produce false success

Counting passes against known fixtures first is conservative for a stable inventory. The verdict also accepts an inventory changing between listing and execution as long as no chosen name is missing. That last check cannot prove that any chosen registration passed.

**Example.** Listing finds chosen `io` and `net`, both labeled `quick`, and a fixture setup named `start`. On the run, the include omits the chosen `io` and registers an unlabeled fixture setup named `io` in place of `start`. The real `net` runs and skips. The report contains a passing `io` and a skipped `net`, satisfying both expected chosen names. The earlier inventory contains no fixture named `io`, so the proposed rule credits the pass to a chosen test. The saved trial demonstrates why JUnit labels cannot repair this. A fixture row inherited `cmake_labels=quick` from another registration with the same name. The observed CTest cycle concerns a different case and does not rule out this example.

**Replacement.** “Establish the chosen registrations and the fixture-expanded schedule for the execution being reported. Reconcile every expected registration with the actual result. Report success only when at least one pass can be attributed to a chosen registration and all required results are accounted for. If registration drift or ambiguous identity prevents that proof, report a CTest failure.” B and E need to agree on evidence for identity. The saved JUnit order is promising for a verified stable schedule, but the examples establish neither a cross-version ordering contract nor protection from a changing schedule.

### 7. Important — Design §§3–4 — The fixed report destination has no ownership rule

Removing a prior report prevents it from being mistaken for the result of a new run. It also destroys data the tool has no proof it owns, and cancellation can leave the advertised CI path empty.

**Example.** A developer previously ran plain CTest with `--output-junit Testing/Temporary/devflow4qt.xml`. The first `devflow4qt test` removes that report and then receives SIGTERM. The saved stop evidence shows that CTest can leave no replacement.

**Replacement.** “Use a fresh report path for each execution. Read only that report. If a stable CI path is exposed, publish a completed report there atomically in a location reserved for the tool.” The correction for missing executables is sound. Saved JUnit has `Unable to find executable` in the skip reason and the executable name only in `system-out`. Retain that extraction and require a regression for the final-line advice when multiple programs are missing.

### 8. Important — Design §§1 and 3, Limits of CTest — The byte limit and the scenario disagree with the compiler

The version floor and a bounded, replayable selection are reasonable decisions. The proposed byte threshold does not establish that the expression compiles, and the scenario sets a different limit from D15.

**Example.** In CTest 4.4.5 script mode, the alternation of 9,000 `a` arguments was rejected at **18,003 bytes**, below the proposed cap. The alternation of the **3,000 distinct decimal names** `0` through `2999` compiled at **13,893 bytes**, although scenario 4.13 demands an early refusal for 3,000 names. The saved ordinary CTest run supplies the separate evidence that an oversized `-R` can end with 0.

**Replacement.** “Deduplicate names and labels within each selector group. Before configuring, check each final expression against a budget that accounts for alternatives and escaped bytes and is verified with the supported CTest versions. Apply the same deterministic checks in dry runs. Use the same expressions for validation and execution.” Align scenario 4.13 with the chosen limit. If a count limit is intended, state it explicitly. Move the known-version check before the known- and unknown-folder paths split. On refusal, name the pinned version, 3.21, and `uv.lock`. The readability argument against `-I` is reasonable once the alternative limit is explicit and reliable.

### 9. Important — Design §§1 and 8 and plan `Ready` / `Steps.foretell()` — A preview needs the inputs used to configure

The two dry-run paths now have hooks. The known-folder path still uses a precedence rule that can invent a configuration, and the unknown-folder hook gets a build command with no explicit configuration or environment information.

**Example.** An accepted plain-CMake folder can have no build type. `Build.build_type` may still be `Debug` because that is the name of the tool’s default for a **new** `dev` folder. Previewing `ctest -C Debug` changes which tests CTest sees. Conversely, a new project preset with no cache entry can get a default from the configure environment or project code. On the unknown-folder path, `-DCMAKE_BUILD_TYPE=Release` is known even when the folder is unknown, but the planned build `Command` carries no configure arguments. The existing dry-run regression also expects pasteable install commands on stdout in this case.

**Replacement.** “Derive forecast facts from the effective configure inputs, including retry definitions and whether the old cache is retained. Distinguish a known empty type, a provisional type, and an unresolved type. Use the same forecast for the CTest line and its notices. If a runnable CTest line cannot be determined, show a labeled template on stderr and preserve independent install commands on stdout.” Pass the forecast context to `Steps.foretell()`. State how this exception to a pasteable CTest line fits “Dry run of the tests.” Preserve `build`’s existing text through its default steps. See `cmake_commands.py:171`, `cmake_commands.py:252`, and `tests/test_build_dry_run.py:791`.

### 10. Important — Design §6 and plan `switched_off_by()` — The warning has no defined fixture set

The order of environment operations is corrected. The plan still exposes only the whole inventory and `chosen()`. Neither is the set of tests for which the tool should warn. The tool also needs an explicit rule for an environment change hidden by `Command.untold`.

**Example.** `test io` adds an unlabeled setup fixture whose `ENVIRONMENT_MODIFICATION` removes `UBSAN_OPTIONS`. Passing `chosen()` misses it. Passing the inventory can warn about an unrelated, disabled test. Separately, I checked that a symbolic `$UBSAN_OPTIONS` can replay correctly and that a value hidden by `untold` is omitted from the shell command. If the tool adds its default to a hidden preset value, the existing notice about the **build** command does not describe how to replay the CTest command.

**Replacement.** “Evaluate overrides for the scheduled registrations, including automatically added fixtures and excluding disabled registrations. Use the effective run value before applying each test’s `ENVIRONMENT` and ordered modifications. Preserve `Command.changes` and `untold` for both CTest commands, and give replay instructions for any relevant value deliberately omitted from the printed command.” Compute the warning from the same schedule evidence used for the result.

### 11. Important — Design §§2, 4 and 7 — Selection diagnostics and recovery need an integration contract

The revised design checks every selector and drops labels from short failure reruns. It still permits implementations that print only the unknown token, while the spec requires a similar name or the available labels. It also leaves “the command of this run” and “no list of names” in conflict when eleven explicitly named tests fail.

**Example.** A valid `io` alongside `parsr` must produce `parsr` and `parser` in the same refusal. A result of `missing(tests, names, labels)` is enough to find `parsr`, but the plan assigns no contract for the hint or for the empty-intersection message. With eleven explicit names, replaying the original invocation necessarily retains those names.

**Replacement.** “For unknown names, report the requested names and their nearest available matches. For unknown labels, report the available labels. When all tokens exist but their intersection is empty, report which names lack the requested labels. For up to ten failed registrations, suggest distinct failed names and clear labels. For more failures, repeat the original selectors and omit the separate list of failed tests.” Use `defines.name_and_value()` for the `BUILD_TESTING` recovery command and cover CMake false spellings such as `0` as well as typed `OFF`. The current separator strategy is workable. I checked the parser approach with options interspersed among names and `--` kept out of argparse’s input.

### 12. Important — Plan tasks A–G and M — Independent work still depends on unresolved contracts

The changes to task order are improvements. D owns the help and its fixture, E follows D, and F follows E. A, B and C still cannot implement the current interfaces independently. Task A lacks ownership of the keeper changes required for cleanup. Task B is assigned stale-file scenarios but has no phase-aware freshness interface. Task M can finish against the E version of the call site while F adds environment and preview paths to that same integration.

**Example.** G can implement every new assertion listed at the end of the plan and still fail a valid case. `check_wrong()` requires the dry and real results to match and the real runs to leave no changes. The misspelling scenario can legitimately configure before returning 2, while its dry run returns 0. `check_dry_run()` also compares printed commands by position. A printed discovery command on a real run introduces a stage absent from the dry run.

**Replacement.** “Freeze the interfaces below before A, B and C start. Give A the keeper and managed execution. Give B discovery, freshness classification and result parsing with the agreed contracts. Give D the status and diagnostic integration. Test mutations on the completed A–F path. In G, compare commands by stage and allow configure-time refusals to change only the allowed build state. Keep the dry-run snapshot assertion, check jobs independently on build and CTest, and inject tool options before `--`.” See `tests/rules.py:92`, `tests/rules.py:161`, and `tests/rules.py:181`.

### 13. Minor — Design §§4 and 7 — A multiline test name breaks the one-line report contract

The correction explicitly handles newlines in JUnit names. The rerun and stop text still need a rendering rule for the original names.

**Example.** `shlex.join()` generates a valid shell command for `line<LF>x`, but the command occupies two physical lines. I replayed this through `/bin/sh`. Pasting just the final line loses the start of the offered command. A literal carriage return in an XML attribute also normalizes to a space in Python’s XML parser, along with the documented tab and LF cases.

**Replacement.** “Retain original names for selection. Normalize XML attribute whitespace only for report reconciliation. Escape control characters in human-readable names and render offered commands as a single replayable shell line.” Test a name with an embedded LF and a name ending in LF.

## Shared interfaces to fix before parallel work

| Owner | Current interface | Required contract |
|---|---|---|
| A | `write(stream: TextIO, text: str \| bytes)` | Specify the binary sink and reuse watched-write behavior, including partial writes, `EPIPE`, `/dev/full` and stop deadlines. Keep the text path usable by existing callers. |
| A | `run(..., lines=None)`, `Lines`, `Stopped(...)` | Type the existing parameters. Define the callback’s LF framing, decoding and exception behavior. Specify managed session cleanup on success and failure, a bounded drain, and readable stop context carried through `stop_by_signals()` to the CLI. |
| A and B | `ask(command, *, limit=...)`, `question(running)`, `list_tests(asking, folder, output)` | Provide managed capture with `lock`, a deadline, and log restoration. Specify discovery argv explicitly. Retain the executable, directory, `-C`, jobs and environment, and remove selectors and execution-only output flags for the full inventory. Keep the existing `ask()` contract available for its other callers. |
| A and B | `Progress(tests)`, `Progress.__call__(line)` | Supply confirmed scheduler events or a proven source boundary, plus the mapping from registration identity to display name. A boolean callback over an undifferentiated line cannot provide that evidence. |
| B | `TestFiles`, `test_files(folder)`, `is_decided(files)` | Provide a pre-configure snapshot and a separate reachability assessment with the effective configuration. Return explicit missing, stale, uncertain and current states, paths for diagnostics, and evidence usable after the build. |
| B, D and E | `Test`, `chosen(...)`, `missing(...)`, `Entry`, `read_report(file)` | Type inventories and selectors explicitly. Define selection diagnostics, registration identity, the fixture-expanded schedule and validated result evidence. `read_report()` can remain a parser if a separate reconciliation interface consumes that evidence. |
| B and D | `expression(words)` | Specify a checked constructor for both selector groups, including deduplication, the validated limit and the status-2 error contract. Call it before configuring and on both dry-run paths. |
| V and D | `platform_variables(preset)`, `sanitizer_options(building)`, `switched_off_by(tests, options)` | Define how the additions merge with the actual `Command`, including `untold`. Pass the scheduled registrations and the effective UBSan value into the warning calculation. `checks_undefined(model)` is sufficient for a real accepted model. |
| C and D | `make(...)`, `Ready`, `Steps.before_configuring(...)`, `Steps.foretell(building)` | Type `make()` and define its failure contract and hook order. Add an entry for version validation before the folder split. Give the preview hook effective configure facts and known or unresolved folder, type and environment. Identify where the accepted cache and registration snapshot are available, and what can be reused after the build. |

## Disposition of the first review

`G` refers to the numbered GPT report and `C` to the numbered Claude report in `reviews/plan-r1/`.

| First-review findings | Second-review assessment |
|---|---|
| G1, C11–12 | Recording inode and time and checking referenced children improves the original design. The newly reachable child case still escapes the proposed interface. See 1. |
| G2, C1–2 | Early enumeration without selectors, full configuration guards, and skipping genuinely absent child files are right. The multiline fallback is defensible with its exit-status consequence stated. Post-build reuse needs the contract in 2. |
| G3, C8 | Ten minutes, matching `-C` and `-j`, and restoring the log on orderly exits are right. The partial rejection of managed discovery is unsound. See 3. |
| G4, C4, C13–14 | Byte forwarding, LF framing and a finite final drain are right. The first review’s cleanup concern now has a specific successful-keeper race. See 4. |
| G5, C3 | The exception and CLI changes address the original loss of text. The names supplied by the tracker still depend on 5. |
| G6, C5 | All registrations are a better starting inventory than only the chosen tests. The rejection of the provenance concern does not hold, including for the first result. See 5. |
| G7 | Fixture-first accounting protects the saved stable example. The partially rejected changing-inventory case still admits false success. See 6. |
| G8, C6 | Missing-program extraction is fixed. Rejecting retention of the previous report is reasonable only after ownership and the report lifecycle are settled. See 7. |
| G9 | The version floor and the choice to keep printed regexes are defensible. The actual preflight still needs 8. |
| G10 | Per-token validation, label removal and typed `-D` replacement are right. Diagnostics and the long-rerun wording need 11. |
| G11, C7 | Both preview paths now have hooks. The hook data and the effective configuration rules still need 9. |
| G12, C16 | Symbolic environment values and ordered operations are right. The scheduled fixture set and replay instructions still need 10. |
| G13, C17 | The separator correction is sound. Finding 13 concerns rendering multiline names introduced into the report contract. |
| G14, C9 | Help ownership and the D → E → F sequence are corrected. Managed-process ownership and mutation timing still need 12. |
| G15 | The added combination tests cover separator placement, jobs and verbosity in intent. Real and dry stages and configure-time status 2 still need explicit rules. See 12. |

## Scenario audit

A route means the revised documents describe how to satisfy the stated example. References identify an unresolved contract that can affect the route.

| Task | Scenario | Route through the design |
|---|---|---|
| 4.2 | Tests after a change | Build succeeds before CTest starts. Use a compiled target in the regression. |
| 4.3 | Error in the code | The failed build prevents CTest from starting even with an old executable present. |
| 4.4 | Build during the tests | Hold the build lock through execution and cleanup. Include discovery in that supervision. See 3–4. |
| 4.5 | Together with CTest | Native CTest logs and `--rerun-failed` provide the route. Protect the prior log through discovery. See 3 and 7. |
| 4.6 | Another build | Use the selected folder and preserve the preset environment in discovery and execution. |
| 4.7 | Tests of a build type | Use the accepted model’s actual type for listing and execution, with the generated guards recognized. |
| 4.8 | Jobs of the tests | Pass `-j N` to both commands when given and omit it otherwise. |
| 4.9 | One test | Use an anchored name match and the raw suffix after `--`. |
| 4.10 | Name with signs | Escape for CTest and quote for the shell. The stated name has a route. |
| 4.11 | Labels and names | One alternation per selector kind, with an intersection between kinds. |
| 4.12 | Fixture | One CTest invocation lets CTest schedule the shared setup once. |
| 4.13 | Too many names | The stated input is not guaranteed to exceed the byte limit. See 8. |
| 4.14 | Older CMake of a project | Validate the resolved `Program` before configuration and name the pin and minimum. See 8. |
| 5.2 | Misspelled name | A current static inventory rejects the misspelling before building. The similarity hint needs 11. |
| 5.3 | Test that was just written | A discovery include defers listing until after a successful build. See 3. |
| 5.4 | Test that was removed | List after the build, reject the removed name with 1, and skip execution. See 2–3. |
| 5.5 | Unknown label | Validate every label against the full inventory and name the available labels. See 11. |
| 5.6 | Name without this label | Validate both tokens, then diagnose their empty intersection. See 11. |
| 5.7 | No test | A missing root or certain empty list stops before building. |
| 5.8 | Tests that are switched off | An old root does not count. Offer a command replacing the disabling definition. |
| 5.9 | Folder that has switched its tests off | The stated, continuously reachable child is caught. The same recovery contract needs to cover a child that becomes reachable again. See 1. |
| 6.2 | All pass | The saved XML supports the four outcome classes and the requested totals. |
| 6.3 | Different failures | The status table covers exceptions, timeout and failed fixtures. Complete diagnostics depend on 4–5. |
| 6.4 | Nothing has passed | The stated distinct-name case works. The changing-inventory variant still permits false success. See 6. |
| 6.5 | Error of CTest | Surface the listing error and end with 1 through managed discovery. See 3. |
| 6.6 | Two failures | Replace the names and clear the label so the unlabeled cleanup is selectable. |
| 6.7 | Many failures | Repeat the invocation without an added list of failed names. The stated invocation has no selectors. |
| 6.8 | Program that the build does not make | Extract the missing executable from its JUnit entry and name the default target in the advice. |
| 7.2 | One failure among many | Native failure output and byte forwarding provide a route. Complete diagnostics and safe suppression still need 4–5. |
| 7.3 | Output that looks like CTest | The stated `inner` line generally fails the identity check. For an outer-shaped line, provenance remains unresolved. See 5. |
| 7.4 | Everything | `-V` and inherited output give the stated behavior. |
| 7.5 | Stopped during a test | Keeper cleanup and enriched `Stopped` give the route. Accurate running names depend on 4–5. |
| 8.2 | Undefined behavior | The model enables the default and the caller’s stack-trace option survives. |
| 8.3 | Option of the caller | The caller’s later `halt_on_error=0` wins. |
| 8.4 | Preset with sanitizers | Use the accepted model’s effective compile flags for project presets too. |
| 8.5 | Option of a test | Apply `ENVIRONMENT` and the ordered modifications. Use the scheduled inventory for notices. See 10. |
| 8.6 | Computer without a display | Add and print `offscreen` for the build and both CTest operations. |
| 8.7 | Platform of the caller | Evaluate the effective display and platform after the preset, and let CTest apply the test’s own properties. |
| 9.2 | Dry run with a name | Print the CTest forecast and the unchecked-name notice without invoking CTest. Unknown configuration and folder handling need 9. |

## Verification

I ran CMake and CTest script checks from anonymous memory, exercised the current Python `run()` and `ask()` with short-lived subprocesses, tested argument and shell round trips, parsed the saved JUnit reports, and checked the scenario-to-task mapping. The ordinary CTest exit status for an oversized selector, the stale-file behavior, and CTest’s native log behavior came from the saved evidence. I read the repository rules, the requirements, both first-review reports and verdicts, the current plan, and the relevant source and test helpers.

I did not rerun the saved configure/build projects or the test suite in the read-only workspace. The reappearing child, inventory drift and progress collision are counterexamples to the proposed contracts. Their full end-to-end regressions remain to be run against the implementation.
