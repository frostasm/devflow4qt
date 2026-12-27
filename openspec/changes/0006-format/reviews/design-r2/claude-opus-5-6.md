---
reviewer: claude-code:claude-opus-5-6:high
date: '2026-12-27'
commits: dc487388389e26aa6459b33f3a98709c7ae68646
---

# Second review of the design of `devflow4qt format`

Started 17:31 UTC, last clock reading 17:36 UTC. All five questions are covered.

**Basis**
- **Tried:** only `git ls-tree --name-only HEAD -- PATH…` with a missing path. It leaves the path out and ends without an error.
- **Read:** everything I say about `process.py`, `output.py`, `cli.py`, `programs.py`, `folder.py` and the tests, also on `feat/0005-run`.
- **Thought through only:** everything about clang-format, gersemi, LLVM, the kernel and the standard library of Python. I could start no program. I say so where a finding rests on memory.

**Result:** the new approach is right, and simpler than the mirror. One critical gap is left: nothing ties the output of clang-format to the bytes that the tool compares. Four findings are important, and all have small fixes.

## Critical

### C1. The result of clang-format can come from other bytes than those compared
**Place:** design 4 and 7; `verdicts.yaml`, "taken_over: all others".

**Problem:** the tool reads the file, and clang-format reads it again by itself. Two things are missing:
- The design does not say that the tool reads first.
- The last look compares content, mode, owner, group and number of names. It does not notice a file that was changed and then changed back.

**Example 1, wrong order:**
1. clang-format reads version A.
2. An editor saves version B.
3. The tool now reads the file "once" and gets B.
4. The last look finds B unchanged, so formatted A replaces B, and the user's edit is lost.

**Example 2, right order, shortened file:**
1. The tool reads A.
2. An editor saves the same text again by emptying and rewriting the file.
3. clang-format reads in the middle of this and formats the first half, with status 0.
4. The last look finds A again, and half a file replaces the whole one.

`git stash` followed by `git stash pop` can do the same with a whole other version.

**Change** in design 7:
> The tool opens the file, asks `fstat()`, and reads it, all before a formatter starts. The last look also compares device, inode, size, `st_mtime_ns` and `st_ctime_ns`. If one differs, the file stays, unless it already has the new content.

- Every write, `chmod` and `setfacl` changes `st_ctime_ns`. So this also catches an access list that changes meanwhile, which the present comparison misses.
- An editor that saves the same content then causes status 1. That is honest and rare.
- Standard input would tie the two together too. But whether every version, also 18, applies `.clang-format-ignore` there has to be tried first.
- gersemi is safe if its copies are written from the bytes already read. The design should say so.

**Test:** a stand-in for clang-format that changes the file, prints a part of it, and restores it.

## Important

### I1. Paths for clang-format must be absolute, and `--dump-config` has no `--`
**Place:** design 3, `clang-format --dump-config FILE`; design 4, `clang-format -- FILE`.

**Problem and examples:**
- `-x.cpp` in the project folder sorts first, so it is likely the file that stands for its group. Given as a relative path, clang-format takes it for an option and ends with 1. The run then ends with 2 and blames `.clang-format`. This breaks the scenario "Unusual names".
- As I remember, LLVM replaces an argument `@a.cpp` by the *content* of the file `a.cpp`, and `--` does not stop this. With both files in one folder, words of a source would become arguments.

**Change:** "Every formatter gets absolute paths, also in the printed commands and in `--config`." That solves both.

### I2. A timeout looks the same as a program that cannot start
**Place:** design 4, "no answer in 60 seconds: the file is refused"; design 5, a failed run of several files.

**Problem:** `ask()` raises the same `ToolError` with status 1 for both (`process.py:484-502`). Catching it for each file also hides "too many open files" or a missing program.

**Example:** `ulimit -n` is low and eight programs start at once. Some files are then called "refused by clang-format", although clang-format never saw them.

**Change:** a class `NoAnswerError(ToolError)` that `_no_answer()` returns. Only this one means "refused". Any other `ToolError` ends the run before a file changes. The text for a timeout is that of the tool, because there is no message of the formatter.

### I3. One header can decide for all C++ files of a group
**Place:** design 3, "with a file of the group".

**Problem:** clang-format chooses the language of a `.h` from its content too (from memory). `spec-r2/verdicts.yaml` records as tried that settings with only `Language: Cpp` refuse a `.mm` with status 1. A header with `@interface` should meet the same refusal.

**Examples:**
- If that header is the file that is asked, the whole run ends with 2. If another file is asked, only the header is refused. The result depends on the order of the names.
- If a section for Objective-C has `DisableFormat: true`, all C++ files of the group are left out.

**Change:** ask with a file that is no `.h` when the group has one. When it has only headers and the answer is an error or `DisableFormat: true`, ask for each header. Try it first with a header that has `@interface`.

### I4. Tasks 2.1 to 2.7 are not independent
**Place:** `tasks.md`, group 2. Details are under question 5.

**Problem:**
- 2.3, 2.4 and 2.7 need the real formatters, which only 2.2 can install.
- The pool belongs to no task of group 1, but 2.3 and 2.4 both need it.
- 2.7 and 2.4 both write the question about conflicting definitions.

**Change:** move the pool and the installation of the tool's own versions into group 1. Give 2.7 a module of its own.

## Minor

- **M1. Warnings of gersemi about settings (design 3.2).** The tool looks for lines that begin with the path of the settings file. If gersemi prints a resolved path for a linked `.gersemirc`, or another version words it differently, a misspelled `disable_formating` goes unnoticed. The files that it should protect are then formatted. With empty input, treat *every* line that is not about conflicting definitions as status 2.
- **M2. `gersemi_settings.py` can fail before gersemi speaks (design 3.1).** Broken YAML, or a date that JSON does not have, would show a traceback of our script instead of gersemi's message. When the script cannot read the file, go on to step 2. If gersemi then accepts the file, end with 2 all the same. Also write `yaml.safe_load` into the design: another loader can run code that a `.gersemirc` names, also in a dry run.
- **M3. The printed command names a temporary cache folder.** With `XDG_CACHE_HOME=/tmp/…` in the line, pasting it makes this folder again. Put the variable into `Command.untold`.
- **M4. Ignore rules for the copies of gersemi.** Its handling of ignore files was not tried for copies. If `TMPDIR` is in an ignored folder of the project and gersemi skips such files, the tool would report "unchanged" although nothing was formatted. Try it once.
- **M5. `cli.py` needs more than `--`.** The table leaves out three things:
  - the help of `--dry-run`, which promises commands on standard output (`cli.py:176-181`);
  - `allow_fallback(allowed=False)`, or a message of the tool can reach the list of paths when standard error is broken;
  - a flag such as `has_result` in `Own`, because `keep_output()` is called only for `starts_program` and never in a dry run.
- **M6. An error can come only at `close()`,** as on network drives. Say that the new file is closed without an error before `os.replace()`.

## Question 1: wrong content, lost rights, foreign code

- **Content:** C1, and in a rare case I1. I found no other way. The copies of gersemi are safe: they are written anew, only status 0 counts, and an empty result is not taken.
- **Rights:** the order owner, attributes, mode is right. The one gap is an access list that changes meanwhile, closed by C1.
- **Code of the project in a dry run:** none found, provided that M2 uses `safe_load`. `extensions` never reach gersemi, `-P` keeps the current folder out, and definitions are only parsed.

## Question 2: `ask()` in up to eight threads

`Output` has no lock today, and it needs none if only the main thread writes.

| Part | In a worker |
|---|---|
| `_request.signal` | Safe: the workers only read it. Each `ask()` looks every 0.1 s and kills its own session |
| `_request.pipe` | **Breaks** with `run()` or `ask(lock=…)`: there is one pipe for the process, and a second keeper overwrites it. Plain `ask()` does not touch it |
| `Output`, `write()` | **Breaks**: `_watched()` calls `signal.signal()` (`output.py`), which raises `ValueError` outside of the main thread |
| Signal handler | Runs in the main thread, also while it waits for a result. Linux prefers the main thread for a signal to the process |
| `Stopped` | Safe in a pool: a future keeps a `BaseException` and raises it again in the main thread. In a bare `Thread` it would be lost |
| `Popen` with its own session | Safe: pipes are not inherited, there is no `preexec_fn`, and `end_session()` runs before the process is collected |

**The smallest right way**, in `formatters.py`:

```python
def at_once[T, R](work: Callable[[T], R], items: Sequence[T]) -> list[R]:
    count = min(8, len(os.sched_getaffinity(0)))
    with ThreadPoolExecutor(count) as pool:
        return list(pool.map(work, items))
```

- `pool.map()` keeps the order of the items and cancels what has not begun when one raises. The `with` waits for the rest, so no worker is left when `stop_by_signals()` resets the signal.
- **Rule for the design:** "A worker calls only `ask()` without a lock and returns a value. It prints nothing and calls neither `run()` nor `find_programs()`. The main thread prints, in the order of the names."
- **Tests:** SIGTERM while eight stand-ins sleep, after which none is running and the status is 1. One worker that cannot start its program. One that times out while the others succeed.

## Question 3: scenarios

I went through all 43.

| Scenario | Why it does not pass, or not surely |
|---|---|
| Unusual names | I1: fails for a name with a dash in the project folder if the path is relative |
| Edited at the same time | C1: passes only if the tool reads before the formatter does, which the design does not say |
| Broken settings | Passes. The same requirement fails for a broken `.gersemirc`, which no scenario covers (M2) |

The others pass as designed. For "Changed files" the design names no line, but the one in `reviews/spec-r2/claude-opus-5-6.md` fits, and `verdicts.yaml` there says that it was tried.

## Question 4: the rejections

| Rejected | Right? |
|---|---|
| Descriptors of folders | Yes. With C1 a changed file is noticed anyway |
| Limit of memory | Yes |
| List of attributes that must not be kept | Yes: what cannot be set again is a refusal |
| Time for a command of `Output.failure()` | Yes, it is the same in the other commands |
| `quiet` | Yes for 0.30.0. Let the test with the oldest version try it too |
| `fsync()` | Yes: the requirement promises only what happens when the tool is killed |

**"taken_over: all others" is not right.** These are in neither the design nor the list of rejections:
- gpt-6.3-astra I5: compare identity and the times in nanoseconds. This is the fix for C1. claude-opus-5-6 S2 proposed the opposite, and the conflict is not recorded.
- claude-opus-5-6 C2: the help of `--dry-run` (M5).
- gpt-6.3-astra I9: `safe_load` (M2).
- gpt-6.3-astra M2: the trial of the help with agents, step 9 of `openspec/README.md`. `tasks.md` does not have it.

## Question 5: types, signatures and shared files

Fix these in group 1:

```python
# process.py
class NoAnswerError(ToolError): ...
def ask_bytes(command: Command, *, limit: float = QUESTION_LIMIT) -> CompletedProcess[bytes]: ...

# replacing.py
class Snapshot(NamedTuple): path: Path; content: bytes; stat: os.stat_result
def read(path: Path) -> Snapshot: ...                      # OSError: cannot be read
def why_not(old: Snapshot) -> str | None: ...
def replace(old: Snapshot, new: bytes) -> str | None: ...  # why the file has stayed

# sources.py
class Kind(Enum): C, CXX, CMAKE
class Group(NamedTuple): settings: Path; kind: Kind; files: tuple[Path, ...]  # absolute
class LeftOut(NamedTuple): reason: str; paths: tuple[Path, ...]
class Sources(NamedTuple): groups: tuple[Group, ...]; left_out: tuple[LeftOut, ...]
def find_sources(project: Path, here: Path, paths: Sequence[str] | None, output: Output) -> Sources: ...
    # None: the whole project; empty: nothing

# formatters.py
class Refusal(NamedTuple): path: Path; why: str; command: Command | None; message: str
class Outcome(NamedTuple):
    looked_at: int
    changed: tuple[tuple[Snapshot, bytes], ...]
    refused: tuple[Refusal, ...]
    left_out: tuple[LeftOut, ...]
    unknown_commands: tuple[str, ...]
def at_once(...): ...

# clang_format.py and gersemi.py, the same two functions in both
def check(program: Program, groups: Sequence[Group], project: Path, output: Output) -> Sources: ...
def format_files(program: Program, groups: Sequence[Group], project: Path) -> Outcome: ...

# programs.py
def command_of(program: Program, arguments: Sequence[str], folder: Path) -> Command: ...
    # for gersemi with -P, -m and PYTHONPATH

# qt_definitions.py, new, for 2.7
def write_definitions(file: Path, without: Collection[str]) -> None: ...
```

`check()` and `format_files()` have to be separate, because the settings of *both* formatters are checked before the first file is formatted.

**Files that two would change**

| File | Tasks | What to do |
|---|---|---|
| `formatters.py` | 2.3, 2.4 | finish it in group 1, with the pool |
| `gersemi.py` and its tests | 2.4, 2.7 | one person, or `qt_definitions.py` for 2.7 |
| `replacing.py` and its tests | 2.5, 2.6 | one person |
| `programs.py`, `programs.json` | 2.2, and needed by 2.3, 2.4, 2.7 | the tool's own versions and `command_of()` in group 1; `uv.lock` and the oldest versions stay in 2.2 |
| `tests/conftest.py` | 2.2, 2.3, 2.4 | a fixture with both formatters in group 1 |
| `folder.py` | 2.1 | make `_OF_A_HOOK` and `_REPOSITORY` public in group 1 |

**A division for three**
- **A:** 2.1 and 2.3
- **B:** 2.4 and 2.7
- **C:** the rest of 2.2, then 2.5 and 2.6

Only group 1 and group 3 change `cli.py`, `formatting.py`, `process.py` and `output.py`.
