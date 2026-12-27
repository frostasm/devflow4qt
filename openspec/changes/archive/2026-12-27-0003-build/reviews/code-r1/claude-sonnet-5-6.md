---
reviewer: claude-code:claude-sonnet-5-6:high
date: '2026-12-26'
commits: eeb0582acef29c9322d1d1fd4548ce73c1cde543..f2a68742354853ace8a4d8d4f8d7177746255a7f
---

# Review of the first modules of `devflow4qt build`

**Nothing was run.** This session only allowed read commands, so `uv`, `pytest`, Python and CMake were unavailable. "Confirmed" below means confirmed from the code, sometimes with the Python 3.12 library source or the files in `~/Qt`. All example outputs are expected, not observed.

I found nothing critical, and no path where the tool removes or overwrites a user's files. There are four important findings.

## Important

**1. Two real Qt libraries are treated as host tools.** `src/devflow4qt/qt.py:224`. Confirmed.
- **Problem:** `package.endswith("Tools")` also excludes `Qt6UiTools` and `Qt6ShaderTools`. Both are shared libraries (`libQt6UiTools.so.6.8.3` and `libQt6ShaderTools.so.6.8.3` in `~/Qt/6.8.3`).
- **Consequence:** one of them can come from another Qt without the mixture being noticed, and the build counts as a success.
- **Example:** `qts_of_cache({"Qt6_DIR": A/…/Qt6, "Qt6UiTools_DIR": B/…/Qt6UiTools})` gives `[A]`; it should give `[A, B]`.
- **Design:** `0003-build/design.md:148` has the same rule, so the design is wrong too.
- **Change:** keep the `Tools` rule but except these two names (`Qt6ShaderToolsTools` stays excluded). Add both to `test_is_module` (`tests/test_qt.py:299`), and correct the design.

**2. An unreadable folder raises `PermissionError`, not `ToolError`.** `src/devflow4qt/qt.py:88`, `:105`, `:135`, `:236`. Confirmed.
- **Problem:** in Python 3.12, `Path.is_file()` re-raises `EACCES` (`pathlib.py:888`). `_version_of` catches only "not found" errors.
- **Example:** `qt_below(Path("/root/Qt"))` as a normal user ends in `PermissionError: [Errno 13]`. This is reachable from `--qt-path`, `CMAKE_PREFIX_PATH` and `~/Qt`.
- **Change:** skip unreadable entries of a prefix path and of `~/Qt`. For a direct name such as `--qt-path`, raise `unreadable(error)`.

**3. Writing the file API query and reading the log raise raw `OSError`.** `src/devflow4qt/cmake.py:110-114`, `:153-156`. Confirmed.
- **Problem:** `request_model` has no handling at all. `ConfigureLog._state` catches only `FileNotFoundError`.
- **Example:** `build/dev/.cmake` belongs to root after `sudo cmake`, or the disk is full. `request_model(folder)` then ends in a traceback. The plan's Review Focus 3 asks for status 1 or 2 with the path.
- **Change:** turn `OSError` into a `ToolError` that names the path, and add tests for both functions.

**4. The keeper hangs when its caller has `SIGCHLD` blocked.** `src/devflow4qt/keeper.py:53-62`. Confirmed from signal semantics; rare trigger.
- **Problem:** the blocked mask is inherited. The handler never runs, so `select` in `ends_itself` never wakes after the program ends.
- **Example:** `env --block-signal=CHLD devflow4qt build` never ends, and the folder stays locked until Ctrl-C.
- **Change:** call `signal.pthread_sigmask(signal.SIG_UNBLOCK, {Signals.SIGCHLD})` in `_note_signals`. Test it like `test_keeper.py:251`, with `--block-signal`.

## Minor: code

**5. The hint repeats the option that was just refused.** `src/devflow4qt/cli.py:49-62`, `:143`. Confirmed; appears once `build` is registered.
- **Example:** `devflow4qt --verbose build` says `unrecognized arguments: --verbose (did you mean --verbose?)`.
- `tests/test_cli.py:222` asserts the same for `--dry build`, where following the hint fails too.
- **Change:** say that the option belongs after the command.

**6. Closed standard streams break the tool.** `src/devflow4qt/output.py:64`, `:105`; `src/devflow4qt/process.py:166-180`. Confirmed from the code; rare.
- `devflow4qt --version >&-`: `sys.stdout` is `None`, so `flush()` ends in an `AttributeError` traceback.
- With `<&-`, `os.pipe()` in `run()` can get descriptor 0. `stdin=DEVNULL` then replaces it in the keeper, which sees its pipe as closed and stops the program at once (status 143).
- When the lock is descriptor 0, it is replaced the same way, and the keeper does not hold the lock.
- **Change:** at the start of `main()`, open `/dev/null` on every closed descriptor 0 to 2 and set the matching `sys` streams.

**7. A path that is not UTF-8 breaks printed commands.** `src/devflow4qt/output.py:68`. Confirmed.
- In a UTF-8 locale, `--dry-run` with such a project path raises `UnicodeEncodeError` on standard output.
- A real run prints `\udcfc` on standard error, so the pasted line names another path.
- **Change:** write command lines with `surrogateescape`, so that the original bytes come out.

**8. A deleted current folder gives a traceback.** `src/devflow4qt/cli.py:159`. Confirmed.
- **Example:** stand in `build/dev`, remove it, run `devflow4qt build`: `Path.cwd()` raises `FileNotFoundError`. The tool's own suggested `rm -r FOLDER && …` can lead there.
- **Change:** raise a `ToolError` that says to change into the project.

**9. A question that times out leaves processes behind.** `src/devflow4qt/process.py:200-217`. Confirmed (`subprocess.run` kills only the direct child).
- **Example:** with a limit of 0.2 s, `ask(… ("sh", "-c", "sleep 100 & wait") …)` raises `ToolError`, and `sleep` goes on.
- **Change:** start the question in its own session and end the whole session on timeout, leader included. Ctrl-C then no longer reaches the question, and the tool waits for it, which design 8 already describes.

**10. A cut-off configure log raises `JSONDecodeError`.** `src/devflow4qt/cmake.py:143-144`. Confirmed.
- **Example:** the log ends in `    name: "Qt` because CMake ran out of memory or disk.
- **Change:** ignore an unterminated value.

**11. A symlink loop raises `RuntimeError`.** `src/devflow4qt/qt.py:54`. Confirmed (`pathlib.py:1236`).
- **Example:** `qts_of_cache({"Qt6_DIR": ".../loop/Qt6"})`, where `loop` links to itself.
- **Change:** use `os.path.realpath`, as `folder._real` does for this reason.

**12. `is_disposable` can raise instead of returning `False`.** `src/devflow4qt/folder.py:297-300`, `:363`, `:371`. Confirmed.
- `read_cache` raises `ToolError`, which `except OSError` does not catch. An unreadable `CMakeCache.txt` would replace the real message with "cannot read …".
- **Change:** catch `ToolError` too.

**13. A leftover record file makes `build/` "nobody's".** `src/devflow4qt/folder.py:349-352`. Confirmed.
- **Example:** `build/asan` holds only `devflow4qt-info.txt.new` after a kill during the write. `find_owner(build/)` gives `NOBODY`, although `build/asan` alone is `UNUSED`.
- **Change:** ignore `_NEW_RECORD` here as well, as line 335 does.

**14. On multiarch systems the wrong Qt below `/usr` can be named.** `src/devflow4qt/qt.py:102`. The ordering is confirmed; what CMake then takes is an assumption.
- With arm64 and x86_64 Qt packages both installed, sorting picks `aarch64-linux-gnu` first. CMake would take x86_64, and the run would be refused.
- **Change:** try this computer's triplet first (`sysconfig.get_config_var("MULTIARCH")`).

**15. Messages and statuses are inconsistent.** Confirmed.
- `project.py:67-70` ends with status 1 for an unreadable file; `output.unreadable()` uses 2 for the same cause.
- `cmake.py:209` puts `{folder}` into the message without `shown()`.
- `process.py:212` ("cannot start …") names no next step, although design 1 and the requirements ask for one.
- `--project ""` silently means the current folder (`cli.py:76`, because `Path("")` is `.`). Refuse an empty value.

## Minor: tests

**16. `test_installed_qts` passes without any version sorting.** `tests/test_qt.py:180-193`. Confirmed.
- The glob order of `6.10.1`, `6.8.3` already equals "newest first".
- **Change:** add `6.9.0/gcc_64` and expect `6.10.1, 6.9.0, 6.8.3`.

**17. Some tests depend on this computer.** Confirmed.
- As root, the permission tests would fail: `test_folder.py:247`, `:257`, `:488`, `:750`, `:772`, `:883` and `test_cmake.py:108`. Only `test_project.py:176` skips for root; use the same mark.
- `test_process.py:526` needs `/usr/bin/sleep`.
- The `ps` case at `test_keeper.py:73` needs `ps`, which slim containers may lack.

I found no test that I can call flaky under load. The tightest limits are the 5-second assertions (`test_process.py:385`, `test_keeper.py:185`, `:213`).

## Designs, documents and comments

| Place | Difference | Which is wrong, and the change |
|---|---|---|
| `0003-build/design.md:148` | `Tools` rule (finding 1) | design and code |
| `0001-add-cli/design.md:24` | says only `output.py` writes to the standard streams; `keeper.py:41` and `cli.py:33` do too | design: name the exceptions |
| `0001-add-cli/design.md:45` | says "a parent parser"; the code and plan use `add_common()` | design: outdated wording |
| `folder.py:77-81` | the docstring calls `NEW` and `TRIED` new folders; the design counts `PLAIN_FAILED` too | docstring: add it, or `build.py` may be written to skip its settings |
| `DEVELOPMENT.md:250` | "only `keeper.main()` is not seen"; `_note_signals()` is only called from it | document (no coverage run to confirm) |

I found no other code that is clearly more than needed, or a function that clearly does several jobs.

## Assumptions to settle in `build.py`

- **`-D Qt6_DIR=<prefix of a Qt>`** names nothing (`qt.py:135`), because the folder has no `Qt6Config.cmake`. I expect CMake to search elsewhere and succeed with another Qt, which would go against "Qt that does not fit". Try it with CMake.
- **`CMAKE_PREFIX_PATH` is split at `:` also for `-D` and preset cache values** (`qt.py:24`), where CMake splits only at `;`. The plan asks for this; a folder with `:` in its name would be misread.

## Checked without remarks

- Signal handling around the keeper start, an ignored `SIGHUP` or `SIGCHLD`, and a killed keeper.
- The lock design, apart from finding 6.
- Record writing, reading and escaping.
- The owner and content tables against the design, and the reserved places.
- The comparison of Qts and `expected_qts`.
- The cache reader, the lexer and the project search.
- The changes to `scripts/check.py` and `pyproject.toml`.
- All 7 commits of the range carry `Generated-by`.

## Not done

- **No tests or experiments:** no `uv sync`, `pytest`, coverage or runs with CMake and Qt. To confirm the findings, start with 1, 2, 4 and 6.
- **Library behaviour:** I read the system's Python 3.12, not the copy that uv installed. The descriptor handling in finding 6 also rests on my knowledge of CPython's C code.
- **Not read:** the sample files in `tests/data/` and the earlier review reports.
