---
reviewer: codex:gpt-6.3-astra:high
date: '2026-12-26'
commits: eeb0582acef29c9322d1d1fd4548ce73c1cde543..f2a68742354853ace8a4d8d4f8d7177746255a7f
---

# Independent code review

**Recommendation — request changes.** The most serious problems concern possible loss of user files, shutdown races that leave processes running, and undetected mixtures of Qt installations.

The review started at 22:12:17 UTC. I made no repository or Git state changes.

## Critical findings

### 1. Writing the record can destroy an unrelated file

**`src/devflow4qt/folder.py:177–189, 335` · `tests/test_folder.py:410–415`**

`write_record()` writes to the fixed name `devflow4qt-info.txt.new`, replaces the record with it, and unconditionally tries to unlink that name afterwards. `_is_unused()` explicitly disregards any entry with this name.

For example, consider an otherwise unused folder containing:

```text
devflow4qt-info.txt.new -> /path/to/important-file
```

The folder is classified as `Owner.UNUSED`. `Path.write_bytes()` follows the link and truncates its destination. An ordinary file with the same name also loses its contents. Even a failed write can result in the existing directory entry being removed by `finally`.

I confirmed the ownership decision and the sequence of filesystem operations with mocked paths. I did not perform the destructive write.

This violates the highest priority of `docs/goal.md`. The test currently endorses the unsafe ownership decision.

**Proposed fix:** Create an exclusive, uniquely named temporary file in the destination directory, replace the record atomically, and clean up only the temporary file created by this operation. Do not disregard an arbitrary existing `.new` entry when determining ownership. Test regular files, symbolic links and failed writes.

## Important findings

### 2. A shutdown can miss a process created during enumeration

**`src/devflow4qt/keeper.py:98–109, 124–132`**

`end_session()` returns after one enumeration finds no running members. On Python 3.12, `Path.iterdir()` obtains the directory listing before the individual `stat` files are read.

I reproduced the following sequence with real processes, pausing the second enumeration immediately after `os.listdir()` returned.

1. A session member receives SIGTERM.
2. The keeper obtains the next `/proc` listing.
3. The member forks a child and exits.
4. The keeper reads the old member's state after its exit. The new child is absent from the listing.

Observed result:

```text
scans 2
child still in session after end_session True
```

The keeper can release the build lock while a compiler or another build step remains alive. This contradicts both the stopping and one-build-at-a-time requirements.

**Proposed fix:** Require confirmation that the session is empty across successive complete scans, including rescans after processes disappear during enumeration. Add a deterministic regression test for the handover above. Consider stronger Linux process tracking if a strict guarantee is required.

### 3. A successful child exit can conceal a pending stop request

**`src/devflow4qt/keeper.py:43–49, 76–80`**

`ends_itself()` checks `child.poll()` before examining the control and signal pipes. A child that has already exited with zero makes it return `True` without checking either pipe.

I reproduced this by delaying the return from `Popen()` after starting a real shell. The shell started a background job, the control pipe closed while the shell was running, and the shell subsequently exited successfully.

```text
keeper.main() returned 0
background job still running True
```

This is particularly relevant when the tool is killed during startup. A pending stop must take precedence over an otherwise successful exit.

**Proposed fix:** Check pending stop notifications before accepting success, including when the first poll finds an exited child. Preserve the existing behavior for successful programs that legitimately leave a server behind when no stop was requested.

### 4. The keeper can hang or exit without cleaning up its child

**`src/devflow4qt/keeper.py:53–61, 76–79` · `src/devflow4qt/process.py:181–184`**

I reproduced two separate failures.

| Input | Observed result |
|---|---|
| Start the keeper with SIGCHLD blocked, then run `sleep 0.15` | The child became a zombie and the keeper remained blocked in `select()` until I closed the control pipe. |
| Pass the keeper a control pipe with descriptor 1024 | `ValueError: filedescriptor out of range in select()`. The keeper exited with 1 while its shell and job were still running. |

Installing a signal handler does not clear an inherited signal mask. Also, `select.select()` has a descriptor-number limit independent of the operating system's open-file limit.

The parent performs fallback cleanup only for negative keeper return codes. An exception inside the keeper produces a positive status and escapes that protection.

**Proposed fix:** Use `selectors.DefaultSelector` or `poll`, explicitly unblock the signals needed by the keeper, and provide a bounded polling fallback. Protect the period after child creation with cleanup on internal errors. Distinguish an internal keeper failure from a normal program exit.

### 5. Real Qt libraries ending in `Tools` are excluded from mixture detection

**`src/devflow4qt/qt.py:219–229` · `openspec/changes/0003-build/design.md:148`**

The code and design both exclude every package ending in `Tools`. Some such packages contain target libraries.

I checked the installed Qt 6.8.3 kit. Its generated CMake targets include:

```cmake
add_library(Qt6::UiTools SHARED IMPORTED)
add_library(Qt6::ShaderTools SHARED IMPORTED)
```

I then supplied real package paths from two installed kits.

| Package files or cache entries supplied | Versions returned by both detection functions |
|---|---|
| Qt6 6.10.1 and Qt6Core 6.8.3 | 6.10.1, 6.8.3 |
| Qt6 6.10.1 and Qt6UiTools 6.8.3 | 6.10.1 |
| Qt6 6.10.1 and Qt6ShaderTools 6.8.3 | 6.10.1 |

A build using libraries from different installations can therefore pass the Qt check.

**The design is wrong here.** Its exclusion is broader than the requirement that rejects a change of Qt even for one module.

**Proposed fix:** Distinguish host-tool packages from target libraries using reliable package information. At minimum, cover `UiTools`, `ShaderTools`, and their actual host-tool counterparts in regression tests using real Qt installations.

### 6. A build folder containing an independent build can be declared disposable

**`src/devflow4qt/folder.py:355–374` · `tests/test_folder.py:813–837`**

The code assumes that a nested CMake build whose source directory lies inside the outer build directory belongs to the outer build.

For example:

```text
project/build/CMakeCache.txt
project/build/manual/CMakeLists.txt
project/build/manual/out/CMakeCache.txt
```

The inner cache names `project/build/manual` as its source. This can be an independent project configured by hand.

I simulated these cache values and the directory walk. `is_disposable(project/build, project)` returned `True`.

The proposed removal command would remove the independent project and its build. The location of the source alone does not establish that FetchContent or the outer build owns it.

There is a related error at lines 297–300. An unreadable nested cache raises `ToolError` through `read_cache()`, while `is_disposable()` catches only `OSError`. I confirmed that it raises instead of returning `False` as documented.

**Proposed fix:** Treat an independent-looking nested cache as a reason to withhold removal advice unless ownership is established. Return `False` when the inspection cannot be completed, including when `read_cache()` raises `ToolError`.

### 7. Failure to acquire a lock can permit concurrent builds

**`src/devflow4qt/folder.py:303–318` · `openspec/changes/0003-build/design.md:110` · `tests/test_folder.py:704–716`**

Every `OSError` except `BlockingIOError` permits the build to continue without a lock.

I simulated `ENOLCK`. `_lock()` printed a notice and returned `False`, allowing `locked()` to yield `None`.

This also covers temporary lock-resource exhaustion and unexpected descriptor errors. Two runs can then configure the same folder concurrently.

**The design conflicts with the requirement.** The build specification at lines 311–313 unconditionally prohibits concurrent configuration or building in one folder. Proposed decision D36 weakens that guarantee.

**Proposed fix:** Fail with status 1 when exclusive locking cannot be established. If continuing without a lock is intended behavior, obtain approval for the corresponding requirements change. At minimum, never treat arbitrary lock errors as evidence that locking is unsupported.

### 8. A stale record can determine the contents of another project's cache

**`src/devflow4qt/folder.py:104–110, 237–247, 321–326`**

The ownership decision correctly gives the cache precedence. The content decision subsequently trusts an accepted record without checking whether it belongs to the same project.

I supplied the following state:

```text
Cache project: /p
Cache build folder: /p/build
Cache Qt: /B/lib/cmake/Qt6
Record project: /old
Record state: accepted
Record Qt: /A/lib/cmake/Qt6
```

The result was `Owner.OURS` and `Content.ACCEPTED`. This can arise when plain CMake reconfigures an existing folder with `--fresh`, leaving the old record behind.

The later build flow would take the previous project's recorded Qt as authoritative.

Separately, a `tried` record with the default `cache_time=0` matches a cache whose timestamp is the Unix epoch. I confirmed `Content.TRIED` even with a generated-build marker. Zero is documented as unknown, so it cannot prove ownership of a failed cache.

**Proposed fix:** Disregard a record whose project disagrees with the authoritative cache. Require a known cache timestamp before classifying a cache as `TRIED`. Test ownership and contents together.

### 9. Ordinary filesystem failures escape as Python exceptions

**`src/devflow4qt/cmake.py:110–114, 153–156` · `src/devflow4qt/folder.py:108` · `src/devflow4qt/qt.py:234–240` · `src/devflow4qt/process.py:166–180`**

Several expected failure paths lack conversion to `ToolError`.

| Example | Observed exception |
|---|---|
| The command's working directory has disappeared | `FileNotFoundError` |
| A command environment value exceeds the operating system's limit | `OSError`, errno 7 |
| A cache disappears between reading it and checking its timestamp | `FileNotFoundError` |
| A file obstructs the configure-log path | `NotADirectoryError` |
| Permission denied creating the file API query | `PermissionError` |
| Permission denied reading a Qt version file | `PermissionError` |

I used real read-only inputs for the first four cases and injected permission failures for the last two.

`cli._run()` catches `ToolError` only. Without additional handling, these conditions produce tracebacks instead of actionable failures.

**Proposed fix:** Translate expected operating-system errors at the operation that knows the affected path or program. Include the cause and corrective action. Preserve tracebacks for genuine programming errors.

### 10. A full output device produces exit status 120

**`src/devflow4qt/output.py:108–117` · `tests/test_output.py:101–107`**

I ran the equivalent of:

```sh
python -m devflow4qt --help > /dev/full
```

Both `--help` and `--version` produced:

```text
OSError: [Errno 28] No space left on device
Exception ignored in: <_io.TextIOWrapper ...>
```

The exit status was **120**. A simulated command with standard error directed to `/dev/full` also exited with 120.

The test currently requires the raw `OSError` to propagate. This conflicts with the four exit statuses and the review focus on a full disk.

**Proposed fix:** Handle expected output failures at the CLI boundary, prevent another failed flush during interpreter shutdown, and return 1. Report the failure on the remaining usable stream when appropriate. Test the actual process exit status.

### 11. The configure-log reader can reject valid message text

**`src/devflow4qt/cmake.py:125–144` · `tests/test_cmake.py:152–159`**

`_events()` calls `_scalar()` before determining whether the matched line contains a field of interest.

I supplied this YAML:

```yaml
  -
    kind: "message-v1"
    message: |
      note: "foo" is deprecated
```

The result was `JSONDecodeError: Extra data`. The text belongs to a YAML block scalar and must not be parsed as a JSON string.

A log interrupted in the middle of `name: "Qt` also raised `JSONDecodeError`. The existing interrupted-log test ends after a complete scalar.

**Proposed fix:** Decode only recognized fields at their expected locations. Ignore block contents and handle incomplete final events conservatively. An uncertain failure must remain status 1.

### 12. Combining compile groups loses evidence of missing sanitizers

**`src/devflow4qt/cmake.py:213–222` · `tests/test_cmake.py:227–243`**

I supplied a target with two C++ compile groups. The first had sanitizers and assertions, and the second had neither.

The resulting model contained only:

```text
('app', 'CXX'): '-fsanitize=address,undefined -D_GLIBCXX_ASSERTIONS'
```

This is indistinguishable from a target for which every source has those settings. CMake can create separate groups for source-specific compilation options.

The planned interface itself loses information needed for the requirement to report missing sanitizer settings.

**Proposed fix:** Preserve individual compile groups, or compute missing settings for each group before aggregating by target. Add a fixture with two groups of the same language and different flags.

## Minor findings

### 13. Prefix-path parsing conflates CMake lists and environment paths

**`src/devflow4qt/qt.py:23–24, 140–144` · `tests/test_qt.py:216–228`**

With two real kit prefixes joined by `:`, `named_by(..., "-D")` returned both installations. A CMake cache list uses `;`, while an environment path on Linux uses `:`. The distinction matters for literal punctuation in folder names.

The function also returned no name when `Qt6_ROOT` or `CMAKE_PREFIX_PATH` pointed directly at the installed directory containing `Qt6Config.cmake`. CMake's documented search procedure includes the prefix itself.

**Proposed fix:** Pass the origin of the value explicitly, split according to that origin, and consider the configuration directory itself for variables that support it. Test literal separators and direct configuration-directory paths.

### 14. An interrupted command can announce success first

**`src/devflow4qt/cli.py:150` · `src/devflow4qt/process.py:128–135` · `tests/test_process.py:635–641`**

I registered a handler that raised SIGINT and returned `"built"`.

```text
devflow4qt: built
devflow4qt: stopped by SIGINT
```

The status was 1. The existing test checks only the last line, so it accepts this contradictory output.

**Proposed fix:** Check for a pending stop before printing a successful result. Assert the complete output of the interrupted handler.

### 15. Some tests depend on the caller's environment or scheduling

| File and line | Problem and example | Proposed fix |
|---|---|---|
| `tests/test_process.py:176–192` | Reproduced with `PYTHONUNBUFFERED=1`. `before` precedes the printed command, while the command still correctly precedes its program's output. | Control buffering explicitly or assert only the required ordering. |
| `tests/test_process.py:568–576` | Reproduced with `env --ignore-signal=HUP`. The test fails because the implementation correctly preserves the ignored signal. | Account for ignored handlers or establish a known initial signal state. |
| `tests/test_process.py:497–504` | By inspection, a worker paused for more than the one-second grace can resume after legitimate lock release and fail `assert not is_free()`. | Synchronize the observation with a child that explicitly acknowledges shutdown and waits for release. |
| `tests/test_folder.py:247–270, 488–498, 757–778, 883–886` and `tests/test_cmake.py:108–117` | By inspection, permission tests assume that `chmod` prevents the current account from accessing files. This fails under root in common containers. | Check effective access, skip where permission restrictions cannot be established, or inject the error. `tests/test_project.py:176` already recognizes this issue. |
| `tests/test_project.py:98–103` | The test assumes that `/usr/share` and all its ancestors contain neither a project nor `.git`. | Use a controlled filesystem abstraction for the root-search case. |

### 16. The coverage documentation overstates what is measured

**`DEVELOPMENT.md:249–250` · `src/devflow4qt/keeper.py:53–62`**

The guide says only `keeper.main()` is unseen. `_note_signals()` is also called exclusively through the isolated keeper entry point in the reviewed tests.

**Proposed fix:** Describe coverage as excluding code exercised exclusively by the isolated keeper. Alternatively, test signal initialization separately in a controlled subprocess with coverage enabled.

## Checked without further remarks

- The reviewed range contains seven linear commits with `Generated-by` trailers.
- Runtime dependencies remain empty. The new modules use the standard library.
- Project discovery covers comments, bracket arguments, quoting, nested parentheses, worktrees, and explicit project selection.
- The tested CLI parsing, version output, suggestions, output routing, and closed-pipe behavior passed.
- The cache reader preserves embedded `=`, empty values and non-UTF-8 path bytes in the supplied cases.
- I read 71 existing CMake caches and parsed 70 existing configure logs from the supplied experiment directory. None of those logs raised a parsing exception.
- The complete saved file API reply contained 402 input files. Both the reply and its cache identified Qt 6.8.3.
- The installed Qt kits were discovered in the expected order, 6.10.1 before 6.8.3. The system installation was identified as 6.4.2.
- The changes to the four-worker check and subprocess coverage configuration raised no additional issues by inspection.
- `git diff --check` passed for the requested range.

## Limits of the check

The environment enforced read-only filesystem access and restricted network access. No usable temporary directory was available. I therefore could not perform `uv sync --locked`, the complete two-worker pytest run, fresh CMake configurations, or the full coverage and quality checks.

I used the existing Python 3.12.13 environment with the reviewed source directory explicitly selected and bytecode and pytest cache writes disabled. **77 tests that did not require temporary files passed.** I ran additional focused probes with real processes, pipes, signals, installed Qt packages, existing CMake artifacts and in-memory simulations. The findings distinguish these from inspection-only conclusions.

I did not assess the unfinished command orchestration, program installation or later integration tasks as missing implementations. No files, commits or Git state were changed.
