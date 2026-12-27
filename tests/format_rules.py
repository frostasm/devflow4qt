"""The general rules of `format`, for any combination of its arguments and of a project.

`rules.py` is about builds; this shares with it the checks of the output, of a wrong value
and of an unchanged folder. What is about which files comes from the `Expected` of a case,
which a test derives from a model of its own and from the formatters started alone.
"""

import contextlib
import os
import re
import shlex
import stat
import subprocess
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Final

from tests.processes import LIMIT_S
from tests.rules import check_output, check_unchanged, check_wrong
from tests.support import Result

# The content of a file, what else makes it the same file, and when it was written.
type Snapshot = Mapping[str, tuple[int, bytes]]

MARK: Final = "devflow4qt: "
_NOTICE: Final = f"{MARK}notice: "
_FAILS: Final = "a real run would fail"
CLANG: Final = "clang-format"
GERSEMI: Final = "gersemi"


@dataclass(frozen=True)
class Expected:
    """What a case has to end with, as the requirements and the formatters say it.

    Attributes:
        status: That of a real run.
        wrong: A path or a setting is wrong.
        printed: The paths of the files that change, as standard output has them, in the
            order of the files.
        written: The new content of these files, by their absolute paths.
        failed: The paths, as shown, of the files that cannot be formatted or replaced.
        noticed: The paths, as shown, that a notice has to name: what is left out, and
            the files that cannot be read or replaced.
        counts: For each formatter that is used: the files that it looks at, and those
            that it changes.
        unknown: Whether a notice has to name a command that gersemi does not know.
    """

    status: int
    wrong: bool = False
    printed: tuple[str, ...] = ()
    written: Mapping[Path, bytes] = field(default_factory=dict)
    failed: tuple[str, ...] = ()
    noticed: tuple[str, ...] = ()
    counts: Mapping[str, tuple[int, int]] = field(default_factory=dict)
    unknown: bool = False


@dataclass(frozen=True)
class Case:
    """A command in folders that are ready for it.

    Attributes:
        run: Runs the command with these first arguments before those of the case. The
            output is decoded as `os.fsdecode()` does it.
        root: The folder that holds all that a run could change, but the data of the tool.
        project: The folder of the project.
        temporary: The folder that the runs have for temporary files.
        installed: Returns the names of the programs in the folder of data.
        dry: What a dry run has to say.
        real: What a real run has to say.
        installs: The programs that a real run installs, beside those that are there.
        output: Where the outputs go: `pipes`, `file`, `errors`, `both` or `closed`.
        verbose: Whether `--verbose` is given.
        names: The paths of all files below `root`, as standard output would have them.
    """

    run: Callable[[Sequence[str]], Result]
    root: Path
    project: Path
    temporary: Path
    installed: Callable[[], set[str]]
    dry: Expected
    real: Expected
    installs: set[str]
    output: str
    verbose: bool
    names: frozenset[str]


def snapshot(root: Path) -> Snapshot:
    """Return all below a folder: what tells a write, a new mode or another link."""
    found = {}
    for folder, names, files in os.walk(root):
        for name in [*names, *files]:
            path = Path(folder) / name
            status = path.lstat()
            if stat.S_ISDIR(status.st_mode):
                found[str(path.relative_to(root))] = (0, b"%o" % status.st_mode)
                continue
            if stat.S_ISLNK(status.st_mode):
                content = os.fsencode(path.readlink())
            elif status.st_mode & stat.S_IRUSR:
                content = path.read_bytes()
            else:
                content = b"unreadable"
            same = (status.st_mode, status.st_nlink, status.st_ino, status.st_ctime_ns)
            found[str(path.relative_to(root))] = (
                status.st_mtime_ns,
                b"%d %d %d %d\n" % same + content,
            )
    return found


def check_rules(case: Case) -> None:
    """Run a case, a dry run, a real run and the same again, and check every rule."""
    before = snapshot(case.root)
    programs = case.installed()
    dry = case.run(["--dry-run"])
    check_unchanged(before, snapshot(case.root))
    assert case.installed() == programs, "a dry run has installed a program"
    _check_temporary(case)
    first = case.run([])
    after = snapshot(case.root)
    _check_temporary(case)
    assert case.installed() == programs | case.installs, (
        f"installed: {case.installed()}, before: {programs}: {first.err}"
    )
    _check_streams(dry, case)
    _check_streams(first, case)

    if case.real.wrong:
        check_unchanged(before, after)
    else:
        _check_files(case, before, after)
    _check_result(case, dry, case.dry, is_dry=True)
    _check_result(case, first, case.real, is_dry=False)

    again = case.run([])
    check_unchanged(after, snapshot(case.root))
    _check_temporary(case)
    _check_streams(again, case)
    assert again.status == first.status, f"{first.err}\nagain:\n{again.err}"
    if case.output not in ("both", "closed"):
        assert again.out == "", f"the second run prints: {again.out}"
    if case.dry.wrong and case.output != "both" and not case.installs:
        check_wrong(dry, first, again)
    _check_pasted(case, first, after)


def _check_temporary(case: Case) -> None:
    left = list(case.temporary.iterdir())
    assert not left, f"left in the temporary folder: {left}"


def _check_streams(result: Result, case: Case) -> None:
    """Check the output of a run: the mark of the last line, the status, no secret."""
    out = "" if case.output in ("both", "closed") else result.out
    check_output(Result(result.status, out, result.err), verbose=case.verbose)


def _check_files(case: Case, before: Snapshot, after: Snapshot) -> None:
    """Check that exactly the expected files have their new content, and nothing else."""
    written = {
        str(path.relative_to(case.root)): content
        for path, content in case.real.written.items()
    }
    changed = sorted(
        name
        for name in before.keys() | after.keys()
        if before.get(name) != after.get(name)
    )
    assert changed == sorted(written), (
        f"changed: {changed}, expected: {sorted(written)}"
    )
    for name, content in written.items():
        head, _, new = after[name][1].partition(b"\n")
        assert new == content, f"{name}: {new!r} is not {content!r}"
        mode, names = before[name][1].split(b" ")[:2]
        assert head.split(b" ")[:2] == [mode, names], f"mode or names of {name}"


def _check_result(
    case: Case, result: Result, expected: Expected, *, is_dry: bool
) -> None:
    """Check the status, standard output and the lines of one run."""
    kind = "dry run" if is_dry else "real run"
    # A dry run ends with 0 also when a real run would fail.
    is_foreseen = is_dry and expected.status in (1, 3)
    status = 0 if is_foreseen else expected.status
    assert result.status == status, (
        f"{kind}: {result.status}, not {status}: {result.err}"
    )
    merged = case.output == "both"
    if case.output == "closed":  # nobody sees the paths, and all else stays the same
        expected = replace(expected, printed=())
    printed = [
        line
        for line in result.out.split("\n")
        if line and (not merged or line in case.names)
    ]
    assert printed == list(expected.printed), (
        f"{kind} prints {printed}, not {list(expected.printed)}: {result.err}"
    )
    lines = result.err.split("\n")
    notices = [line for line in lines if line.startswith(_NOTICE)]
    last = result.last
    assert (_FAILS in last) == is_foreseen, f"{kind}: {last}"
    if expected.status not in (0, 1):
        return  # the run has ended before the files
    for name in expected.failed:
        assert name in last, f"{kind}: the last line does not name {name}: {last}"
    for name in expected.noticed:
        assert any(name in line for line in notices), (
            f"{kind}: no notice names {name}: {result.err}"
        )
    for program, (looked_at, changes) in expected.counts.items():
        files = f"{looked_at} file{'' if looked_at == 1 else 's'}"
        verb = "would change" if is_dry else "changed"
        line = re.compile(
            rf"^{MARK}{program} [\d.]+: {files}, {changes} {verb}$", re.MULTILINE
        )
        assert line.search(result.err), (
            f"{kind}: no '{program}: {files}, {changes} {verb}': {result.err}"
        )
    others = {CLANG, GERSEMI} - expected.counts.keys()
    for program in others:
        assert not re.search(rf"^{MARK}{program} [\d.]+: ", result.err, re.MULTILINE), (
            f"{kind}: a line for {program}: {result.err}"
        )
    if expected.unknown:
        assert any("does not know the command" in line for line in notices), result.err
    looked_at = sum(files for files, _ in expected.counts.values())
    if not expected.failed and not looked_at:
        assert re.search(
            r"nothing to format|no file is named|only a real run can find out", last
        ), f"{kind}: {last}"


def _check_pasted(case: Case, first: Result, after: Snapshot) -> None:
    """Paste each printed command: it shows its message again, and changes nothing."""
    if case.output == "both":
        return
    lines = first.err.split("\n")
    for number, line in enumerate(lines):
        is_command = line.startswith("env ") or "/clang-format " in line
        if not is_command or line.startswith((MARK, "mkdir ")):
            continue
        command, rest = _whole_command(lines[number:])
        message = next((one for one in rest if one and not one.startswith(MARK)), None)
        assert message, f"no message below {command}: {first.err}"
        pasted = subprocess.run(
            ["sh", "-c", os.fsencode(command)],
            cwd=case.project,
            env={**os.environ, "TMPDIR": str(case.temporary)},
            capture_output=True,
            timeout=LIMIT_S,
            check=False,
        )
        shown = os.fsdecode(pasted.stdout + pasted.stderr)
        assert message in shown, f"{command} shows {shown!r}, not {message!r}"
        check_unchanged(after, snapshot(case.root))


def _whole_command(lines: Sequence[str]) -> tuple[str, Sequence[str]]:
    """Return a command whose quoted words can have line breaks, and what follows it."""
    for count in range(1, len(lines) + 1):
        command = "\n".join(lines[:count])
        with contextlib.suppress(ValueError):  # a quote that is not closed yet
            shlex.split(command)
            return command, lines[count:]
    raise AssertionError(f"no end of the command {lines[0]}")
