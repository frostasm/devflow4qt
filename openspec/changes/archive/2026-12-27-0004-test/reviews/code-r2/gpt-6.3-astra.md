---
reviewer: codex:gpt-6.3-astra:high
date: '2026-12-27'
commits: 1c48a9400336f056aedff34b21cf787190e7b75f
---

# Second code review of `devflow4qt test`

**Recommendation: request changes.** I found 2 critical, 5 important and 4 minor issues in `7881783..1c48a94`. An obsolete test can still produce exit status 0, and another project's files can still be changed.

Paths below are relative to `src/devflow4qt/` unless stated otherwise.

## Critical

1. **Equal timestamps can hide an old test list.** `ctest.py:218–220,277–278`

   An unknown file is accepted when its modification time equals the marking time. On a filesystem with coarse timestamps, an external child can disappear and return with testing disabled within one clock tick. A clock ahead on another filesystem has the same effect.

   I simulated the equality using saved stale registrations and reports from nine CMake versions. All nine produced `2 tests passed`, including the disabled child.

   **Fix:** Treat equal timestamps and incomparable clocks as inconclusive. Establish freshness before running, for example by marking the newly discovered file and configuring again.

2. **Valid CMake syntax can hide a marked child.** `ctest.py:339–365`, `testing.py:298–315`

   A build step can replace the root list with valid CMake text such as:

   ```cmake
   subdirs("child")
   add_test("io" # explanation
            "true")
   ```

   `_commands()` returns `None` and `_subfolders()` returns `[]`. The marked child disappears from the freshness check, although CTest can still read it. Its old tests can pass alongside `io`.

   **Fix:** Support comments inside arguments and distinguish unsupported syntax from invalid CMake. Do not accept an incomplete inventory as evidence of freshness.

## Important

3. **Inactive directory references can affect another project.** `ctest.py:196,223–225,359–366`

   For `if(FALSE)` followed by `subdirs("/other/build")` and `endif()`, the scanner returns `/other/build`. It can mark that project's generated list or offer `rm /other/build/CTestTestfile.cmake`, although CTest never enters it.

   **Fix:** Follow only references whose execution is established. Treat uncertain control flow as insufficient grounds for marking or removal advice.

4. **A symbolic link bypasses the folder exclusions.** `ctest.py:185,229–244`

   An otherwise unrelated `build/dev/archive/CTestTestfile.cmake` linked to another build's generated list passes the header check. Opening it in append mode changes the target, even when the other build has its own cache and lock.

   **Fix:** Reject linked test files before marking and use a no-follow open. Check ownership before offering removal.

5. **Log recovery can overwrite unrelated contents.** `ctest.py:437–454`

   With an interrupted run's backup present, suppose somebody has since put diagnostic text in `LastTest.log`. Without an `N/M Testing:` line, the new text is discarded and the backup restored. I reproduced this with an in-memory filesystem model.

   **Fix:** Preserve both files when the current log cannot positively be identified as a listing log. Report the ambiguity.

6. **Discovery loses its keeper on filesystems without locks.** `folder.py:155`, `process.py:415–429`, `ctest.py:413`

   When locking is unsupported, `lock=None` selects ordinary `Popen`. I killed a client during an equivalent `ask()` call. Its child was still sleeping 0.4 seconds later. With a descriptor, it had ended.

   **Fix:** Make keeper supervision independent of whether a lock descriptor exists.

7. **The progress filter can still hide diagnostics and name the wrong running test.** `testing.py:360`, `progress.py:48–60`

   Run `test outer net` with registrations `1: outer`, `2: inner`, `3: net` and no fixtures. After `outer` fails with result `1/2`, its output contains `Start 2: inner`. The filter hides it, rejects the genuine start of `net`, and reports `inner` as running.

   I reproduced this directly with `Progress`.

   **Fix:** Restrict eligible starts to chosen tests and possible fixtures, at least when no fixtures exist.

## Minor

8. **The sanitizer notice overcounts duplicate names.** `testing_variables.py:140–155`, `tests/test_testing_variables.py:358–369`

   Two registrations named `io` both disable halting, but only one runs and passes. The notice says `'io' and 1 more`. The new test explicitly expects this incorrect count.

   **Fix:** Count passing report entries for eligible names.

9. **A discovery timeout still loses stderr.** `process.py:448–455`, `ctest.py:414–416`

   A discovery command that prints `loading tests from child` to stderr and hangs produces only the command and timeout message. I confirmed that the exception retains no captured output.

   **Fix:** Preserve and print stderr collected before the timeout.

10. **A name-label mismatch omits the build type.** `testing.py:464–467`

    `test io --label slow` says `'io' does not have the label 'slow'` without mentioning Debug, contrary to the revised requirement.

    **Fix:** Add the build-type prefix after constructing every selection error.

11. **The help still overpromises.** `testing.py:49–65,67–73`

    “Builds its default target first, in every run” contradicts early rejection of misspelled names and dry runs. The accepted warning about `--verbose` exposing project-defined test environment values is also missing.

    **Fix:** Remove “in every run” and add a short warning about those values.

## First-round corrections

The corrections for partial blocking writes, descriptor allocation failures, Linux keeper collection order, oversized rerun expressions, report-removal status and the original multiline-argument example look sound. The ordinary post-build stale-list check and interrupted-log recovery are improved. The findings above identify remaining cases.

I found no additional false success involving a missing chosen result with a stable inventory and an ordinary CTest report.

## Verification and limits

- **185 tests passed** in a read-only pytest subset using Python 3.12.13.
- Additional checks covered descriptor exhaustion, startup failures, large replies, timeouts, signals during startup and collection, killed keepers, and slow pipes. Both buffered Python and `python -u` delivered all 80,001 bytes.
- I checked the parser, diagnostics and result calculation directly. The timestamp and log-recovery cases used saved evidence or in-memory simulations.
- The repository and `/tmp` were mounted read-only. I could not run `uv sync --locked`, the complete parallel suite, or fresh end-to-end CMake projects. The filesystem and removal examples were reviewed by inspection.

No files, commits or Git state were changed. The review began at **13:55:24 UTC** and finished within the requested limit.
