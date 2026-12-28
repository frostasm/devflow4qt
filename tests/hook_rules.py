"""The general rules of `hook pre-push`, for any combination of its arguments, of a push
and of the states of a clone.

`rules.py` is about the builds of one command; this shares with it the checks of the
output and of folders that stay as they are. What becomes of a run comes from the
`Expected` of a case, which a test derives from a model of its own. The rules of a run:

1. The status follows from the states, and the last line is the one that the model says.
2. A dry run ends with 2 where the real run does and otherwise with 0, changes nothing,
   starts no compiler, prints to standard output the commands of the real run up to the
   one that configures, and names the files with new lines.
3. The same run a second time ends in the same way with the same lines, but for those
   about an emptied folder. What the first one has made stays: no object is compiled again.
4. Nothing changes outside of `build/pre-push`: neither HEAD, the refs or the index of git
   nor a file, also not one that git ignores. A run that does not configure changes
   nothing at all.
5. A finding stands on standard output, a wrong value starts nothing, no traceback, and
   nothing is left in the folder for temporary files.
6. The command that a refusal offers ends in the same way when it is pasted.
7. Each command that builds has the jobs of `--jobs`, and none without it.

Beside these, the folder of an earlier run is kept only with its mark, and has after a run
the `-D` of this run and no option of an earlier one.

No row changes a file while the hook runs, and none needs the second try: the look once
more at the end and that try are tested in the other files of the hook.
"""

import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from enum import Enum, auto
from pathlib import Path
from typing import Final

from devflow4qt.check_folders import FINISHED
from devflow4qt.cmake import read_cache
from devflow4qt.output import Status
from tests.rules import (
    DRY,
    check_defines_kept,
    check_only_build_changed,
    check_output,
    check_unchanged,
)
from tests.support import Result, cmake_lines, snapshot

MARK: Final = "devflow4qt: "
# A file that an earlier run has left in the folder of the hook.
STALE: Final = "stale.txt"
# The variable of CMake that the earlier run was given, and no later one.
EARLIER: Final = "DEVFLOW4QT_TEST_EARLIER"
# In the message about a source that cannot be read in a folder that was used before,
# with the folder as it is reached from the current one.
CAN_BE_OLD: Final = (
    "; or a file in {}, which an earlier run has made, is out of date: remove this "
    "folder and try it again"
)

_AGAIN: Final = "; to look again before the next commit: "
_DETAIL: Final = f"{MARK}detail: "
# Lines that only a run has whose folder had to be emptied.
_EMPTIES: Final = (f"{MARK}empties ", " is emptied, and all is done once more")
# A finding of clang-tidy ends with its checks; a message of a compiler or of clang-tidy
# about its settings does not.
_FINDING: Final = re.compile(r":\d+:\d+: (?:warning|error): .*\[[a-z][^\[\]]*\]$")
_CAN_BE_OLD: Final = re.compile(re.escape(CAN_BE_OLD).replace(r"\{\}", r"\S+"))
_NAMED: Final = re.compile(rf"{MARK}(.+) has new or changed lines")


class End(Enum):
    """What ends a run."""

    WRONG_DEFINE = auto()
    MISSING_COMMIT = auto()
    NOTHING_NEW = auto()
    OTHER_COMMIT = auto()
    CHANGED_FILE = auto()
    NO_SETTINGS = auto()
    NO_CHECKS = auto()
    BROKEN_SETTINGS = auto()
    FOREIGN_FOLDER = auto()
    LINKED_FOLDER = auto()
    NO_COMPILER = auto()
    UNREADABLE = auto()
    UNKNOWN_FILE = auto()
    FINDING = auto()
    CLEAN = auto()


@dataclass(frozen=True)
class Expected:
    """What a case has to end with, as the requirements say it.

    Attributes:
        end: What ends the real run.
        status: That of the real run.
        last: Its last line without the mark.
        dry_status: The status of a dry run.
        dry_last: The last line of a dry run without the mark.
        named: The files that a dry run names as having new lines.
        findings: The first line of each finding on standard output.
        configures: Whether a real run changes `build/pre-push`.
        keeps: Whether a file of an earlier run is still there afterwards.
        is_complete: Whether the run configures the project to its end, so that the folder
            has its mark.
        pasted: The last line, without the mark, of the command that the refusal offers;
            empty when it offers none.
    """

    end: End
    status: int
    last: str
    dry_status: int
    dry_last: str
    named: frozenset[str]
    findings: tuple[str, ...] = ()
    configures: bool = False
    keeps: bool = False
    is_complete: bool = False
    pasted: str = ""


@dataclass(frozen=True)
class Case:
    """A command in folders that are ready for it.

    Attributes:
        run: Runs the hook with these arguments, in the current folder of the case and with
            the variables of its runner.
        paste: Runs a line of a shell in the same folder, without a runner.
        options: The options of the case.
        root: The folder that holds everything that a run could change.
        build: The folder of the hook, `build/pre-push` of the project.
        made_in: The folder in it in which the project is configured.
        temporary: The folder for temporary files of all runs.
        compiled: Returns how often a compiler has been started so far.
        expected: What the model says.
        merged: Whether both outputs go into one.
    """

    run: Callable[[Sequence[str]], Result]
    paste: Callable[[str], Result]
    options: Sequence[str]
    root: Path
    build: Path
    made_in: Path
    temporary: Path
    compiled: Callable[[], int]
    expected: Expected
    merged: bool = False


def check_rules(case: Case) -> None:
    """Run a case, a dry run first, and check every rule."""
    expected = case.expected
    before = snapshot(case.root)
    dry = case.run([DRY, *case.options])
    check_unchanged(before, snapshot(case.root))
    assert case.compiled() == 0, "a dry run has started a compiler"
    check_streams(case, dry)
    first = case.run(case.options)
    check_streams(case, first)
    check_end(expected, dry, first)
    check_dry_run(case, dry, first)
    check_findings(case, first)
    check_rest_unchanged(case, before)
    check_build_jobs(case, first)
    if expected.status == Status.WRONG:
        assert case.compiled() == 0, "a wrong value has started a compiler"
        assert not commands(first.err), f"a wrong value has started: {first.err}"
    check_folder(case, first)
    made = made_files(case.made_in)
    again = case.run(case.options)
    check_streams(case, again)
    check_same(first, again)
    check_findings(case, again)
    check_rest_unchanged(case, before)
    check_made_stays(made, made_files(case.made_in))
    check_pasted(case, first, before)


def check_streams(case: Case, result: Result) -> None:
    """Rule 5: no traceback, the last line has the mark, nothing is left behind."""
    out = "" if case.merged else result.out
    verbose = "--verbose" in case.options
    check_output(Result(result.status, out, result.err), verbose=verbose)
    left = list(case.temporary.iterdir())
    assert not left, f"left in the folder for temporary files: {left}"


def check_end(expected: Expected, dry: Result, first: Result) -> None:
    """Rule 1: the status and the last line are those of the model."""
    assert (first.status, first.last) == (expected.status, MARK + expected.last), (
        first.err
    )
    assert (dry.status, dry.last) == (expected.dry_status, MARK + expected.dry_last), (
        dry.err
    )


def commands(text: str) -> list[str]:
    """Return the lines of an output with which the hook changes and builds its folder."""
    return [
        line
        for line in text.splitlines()
        if line.startswith(("find ", "rm -rf ")) or cmake_lines(line)
    ]


def up_to_configuring(lines: Sequence[str]) -> Sequence[str]:
    """Return the commands up to the first one that configures; none without one."""
    for number, line in enumerate(lines):
        if cmake_lines(line) and " --build " not in line:
            return lines[: number + 1]
    return []


def check_dry_run(case: Case, dry: Result, real: Result) -> None:
    """Rule 2: the dry run has named the files and printed the first commands."""
    named = [match[1] for match in map(_NAMED.fullmatch, dry.err.splitlines()) if match]
    assert sorted(named) == sorted(case.expected.named), dry.err
    foretold = commands(dry.out)
    if not case.merged:
        assert foretold == dry.out.splitlines(), f"not only commands: {dry.out}"
        assert not commands(real.out), f"a command on standard output: {real.out}"
    assert foretold == up_to_configuring(commands(real.err)), f"{dry.out}\n{real.err}"


def findings_of(text: str) -> list[str]:
    """Return the first line of each finding in an output."""
    return [line for line in text.splitlines() if _FINDING.search(line)]


def check_build_jobs(case: Case, result: Result) -> None:
    """Rule 7: the build gets as many jobs as the run was told."""
    builds = [line for line in commands(result.err) if " --build " in line]
    assert builds or not case.expected.is_complete, result.err
    number = None
    if "--jobs" in case.options:
        number = case.options[case.options.index("--jobs") + 1]
    for line in builds:
        if number is None:
            assert " -j " not in line, result.err
        else:
            assert f" -j {number} " in f"{line} ", result.err


def check_findings(case: Case, result: Result) -> None:
    """Rule 5: each finding stands on standard output, once, and nowhere else."""
    assert findings_of(result.out) == list(case.expected.findings), result.err
    if not case.merged:
        assert not findings_of(result.err), result.err


def check_rest_unchanged(case: Case, before: Mapping[str, tuple[int, bytes]]) -> None:
    """Rule 4: nothing but the folder of the hook has changed, when that has."""
    after = snapshot(case.root)
    if case.expected.configures:
        check_only_build_changed(before, after, case.root, case.build)
    else:
        check_unchanged(before, after)


def check_folder(case: Case, first: Result) -> None:
    """A folder is kept only with its mark, and no option of an earlier run counts."""
    expected = case.expected
    configured = bool(up_to_configuring(commands(first.err)))
    assert configured == expected.configures, first.err
    if not expected.configures:
        return
    assert (case.made_in / STALE).exists() == expected.keeps
    assert (case.made_in / FINISHED).exists() == expected.is_complete
    if expected.is_complete:
        cache = read_cache(case.made_in)
        assert EARLIER not in cache, "an option of an earlier run counts"
        check_defines_kept(case.options, cache)


def made_files(folder: Path) -> dict[str, int]:
    """Return when each object and each generated header of a build was written."""
    return {
        str(path.relative_to(folder)): path.stat().st_mtime_ns
        for pattern in ("*.o", "*.h")
        for path in folder.rglob(pattern)
    }


def check_made_stays(first: Mapping[str, int], again: Mapping[str, int]) -> None:
    """Rule 3: the second run has made nothing again, and has lost nothing."""
    assert again == first


def check_same(first: Result, again: Result) -> None:
    """Rule 3: the same run ends in the same way, with the same lines."""
    assert again.status == first.status, f"{first.err}\nagain:\n{again.err}"
    assert _lines(again) == _lines(first), f"{first.err}\nagain:\n{again.err}"


def _lines(result: Result) -> list[str]:
    """Return the lines of the tool that do not depend on what was in the folder.

    After a source that cannot be read, a second run names the folder that the first one
    has made, as the requirements want it.
    """
    return [
        _CAN_BE_OLD.sub("", line)
        for line in result.err.splitlines()
        if line.startswith(MARK)
        and not line.startswith(_DETAIL)
        and not any(words in line for words in _EMPTIES)
    ]


def check_pasted(
    case: Case, first: Result, before: Mapping[str, tuple[int, bytes]]
) -> None:
    """Rule 6: the command that a refusal offers ends in the same way."""
    if not case.expected.pasted:
        assert _AGAIN not in first.last, first.last
        return
    assert _AGAIN in first.last, first.last
    pasted = case.paste(first.last.partition(_AGAIN)[2])
    check_streams(case, pasted)
    end = (first.status, MARK + case.expected.pasted)
    assert (pasted.status, pasted.last) == end, pasted.err
    check_findings(case, pasted)
    check_rest_unchanged(case, before)
