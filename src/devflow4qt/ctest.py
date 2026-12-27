"""What CTest says: which tests there are, and how a run of them has ended."""

import itertools
import json
import os
import re
import time
from collections.abc import Generator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, replace
from enum import Enum, auto
from pathlib import Path
from typing import Final
from xml.etree import ElementTree

from devflow4qt.output import Output, Status, ToolError, shown
from devflow4qt.process import Command, ask

# CTest reads the test files of a whole project before it answers.
LIST_LIMIT: Final = 600.0  # seconds
# CTest compiles an expression into at most 65535 bytes. A larger one it calls too big,
# and then it runs nothing and ends with 0.
EXPRESSION_LIMIT: Final = 60_000
# What a word counts there besides a byte for each byte of it, and what a sign with a
# backslash counts more, at most.
_WORD_COST: Final = 7
_ESCAPE_COST: Final = 8
# The other signs of a name that need no backslash in an expression.
_PLAIN_SIGNS: Final = "_-/"

# The options of a run, each with its value, that the question has too.
_ASKED_OPTIONS: Final = ("--test-dir", "-C", "-j")
_SHOW_ONLY: Final = "--show-only=json-v1"
# The log that also a question writes anew, and where it waits meanwhile.
_LAST_LOG: Final = Path("Testing/Temporary/LastTest.log")
_ASIDE: Final = ".devflow4qt"

# What CTest writes into its report, of a test that it has not run.
_NOT_RUN: Final = "notrun"
_SKIPPED_BECAUSE: Final = "SKIP_"  # the begin of the reason of a skipped test
_NO_PROGRAM: Final = "Unable to find executable"
# The report has no tab or newline in a name, and no carriage return.
_IN_REPORT: Final = str.maketrans({"\t": " ", "\n": " ", "\r": None})

_TEST_FILE: Final = "CTestTestfile.cmake"
_GENERATED: Final = "# CMake generated Testfile for"  # how CMake begins one
# CTest runs these scripts of the build folder, also when it only lists the tests.
_CUSTOM_SCRIPTS: Final = ("CTestCustom.cmake", "CTestCustom.ctest")
# The tool adds this line before configuring. CMake writes a marked file anew where
# testing is still on; below CMake 4.0 it leaves a file with the same content alone.
_MARK: Final = "# devflow4qt: from an earlier run"
# An argument in brackets ends at the first closing bracket of its own length.
_BRACKET: Final = r"\[(?P<level>=*)\[(?P<bracketed>.*?)\](?P=level)\]"
_QUOTED: Final = r'"(?:[^"\\]|\\.)*+"'
_WORD: Final = r'(?!\[=*\[)[^ \t()#"\\]+'
# `$` stands for a variable, whose value nobody knows here.
_NAME: Final = r'"(?P<quoted>(?:[^"\\$]|\\.)*+)"'
# A line with the whole `subdirs()`, and one of the names in it. The atomic groups keep
# an argument from reaching past its end.
_SUBDIRS: Final = re.compile(
    rf"[ \t]*subdirs\((?P<names>(?>[ \t]*(?:{_NAME}|{_BRACKET}))+)[ \t]*\)"
)
_A_NAME: Final = re.compile(rf"{_NAME}|{_BRACKET}")
_ESCAPED: Final = re.compile(r"\\(.)")
_ESCAPES: Final = {"t": "\t", "n": "\n", "r": "\r"}
# Empty, or a comment that is not one in brackets, which could end before a command.
_COMMENT: Final = re.compile(r"[ \t]*(?:#(?!\[=*\[).*)?")
_WITHOUT_A_TEST: Final = (_SUBDIRS, _COMMENT)
# All that CMake writes into a test file.
_WRITTEN: Final = (
    *_WITHOUT_A_TEST,
    re.compile(
        r"[ \t]*(?:add_test|set_tests_properties|set_directory_properties)\("
        rf"(?>[ \t]*(?:{_QUOTED}|{_BRACKET}|{_WORD}))*[ \t]*\)"
    ),
    re.compile(
        r"[ \t]*(?:if|elseif)\(CTEST_CONFIGURATION_TYPE MATCHES "
        r'"\^\((?:[^"\\]|\\.)*\)\$"\)'
    ),
    re.compile(r"[ \t]*(?:else|endif)\(\)"),
)

type TestFiles = Mapping[Path, tuple[int, int]]


@dataclass(frozen=True)
class Test:
    """A test as CTest lists it.

    Attributes:
        number: Its place in the list, from 1.
        name: Its name, exactly.
        labels: Its labels.
        properties: Its properties by their names, as CTest gives them.
    """

    number: int
    name: str
    labels: tuple[str, ...]
    properties: Mapping[str, object]


class Outcome(Enum):
    """How a test of a run has ended."""

    PASSED = auto()
    FAILED = auto()
    SKIPPED = auto()
    DISABLED = auto()


# The statuses of the report that say it all.
_OUTCOMES: Final = {
    "run": Outcome.PASSED,
    "fail": Outcome.FAILED,
    "disabled": Outcome.DISABLED,
}


@dataclass(frozen=True)
class Entry:
    """A test in the report of a run.

    Attributes:
        name: Its name, as `same_name()` gives it.
        outcome: How it has ended.
        reason: Why CTest has not run it, else empty.
        program: The program that CTest has not found, else empty.
    """

    name: str
    outcome: Outcome
    reason: str
    program: str


def test_files(folder: Path) -> TestFiles:
    """Return the test files that CTest reads in a build folder.

    Args:
        folder: The build folder.

    Returns:
        The inode and the time of change of each file, the one of the build folder
        first; empty when this one is not there. A file that nobody can look at has
        inode 0 and a time that no other call returns.
    """
    return _reached([folder])


def _reached(starts: Sequence[Path]) -> dict[Path, tuple[int, int]]:
    """Return the test files of these folders and of those that they name."""
    files: dict[Path, tuple[int, int]] = {}
    seen: set[tuple[int, int]] = set()
    folders = list(reversed(starts))  # so the first one is read first
    while folders:
        current = folders.pop()
        file = current / _TEST_FILE
        try:
            status = file.stat()
        except (FileNotFoundError, NotADirectoryError):
            continue  # CTest goes on without a word
        except OSError:
            files[file] = (0, time.monotonic_ns())
            continue
        # A folder can be named twice, also by another path.
        if (status.st_dev, status.st_ino) in seen:
            continue
        seen.add((status.st_dev, status.st_ino))
        files[file] = (status.st_ino, status.st_mtime_ns)
        folders += [current / name for name in _subfolders(_lines(file) or [])]
    return files


def mark_test_files(folder: Path) -> None:
    """Mark the test files of a build folder before it is configured.

    Marked are all that stand below it, also in a folder that is left out just now, and
    those that they name elsewhere. Only files that CMake has written get the mark.

    Args:
        folder: The build folder.

    Raises:
        ToolError: A file cannot be read or written.
    """
    below = [current for current, _, names in folder.walk() if _TEST_FILE in names]
    for file in _reached([folder, *below]):
        _mark(file)


def _mark(file: Path) -> None:
    try:
        text = file.read_bytes().decode(errors="surrogateescape")
        if text.startswith(_GENERATED) and not _is_marked(text.split("\n")):
            start = "" if text.endswith("\n") else "\n"
            with file.open("ab") as added:
                added.write(f"{start}{_MARK}\n".encode())
    except OSError as error:
        raise ToolError(
            f"cannot mark {shown(file)}: {error.strerror}; allow reading and writing it",
            Status.WRONG,
        ) from error


def _is_marked(lines: list[str]) -> bool:
    return lines[-2:] == [_MARK, ""]


def old_files(files: TestFiles) -> list[Path]:
    """Return the test files that configuring has not written since they were marked.

    A file below the build folder that only names folders registers no test and is left
    out; that of the build folder itself always counts.

    Args:
        files: What `test_files()` returns now.
    """
    root = next(iter(files), None)
    return [
        file
        for file in files
        if (lines := _lines(file)) is not None
        and _is_marked(lines)
        and (file == root or not _all_of(lines, _WITHOUT_A_TEST))
    ]


def _all_of(lines: list[str], forms: Sequence[re.Pattern[str]]) -> bool:
    """Whether each line has one of these forms."""
    return all(any(form.fullmatch(line) for form in forms) for line in lines)


def is_decided(files: TestFiles) -> bool:
    """Whether the test files hold only what CMake writes, and CTest runs no script.

    Then configuring alone has decided which tests there are, and asking CTest for them
    starts nothing of the project.

    Args:
        files: What `test_files()` returns.

    Returns:
        False also when a file cannot be read.
    """
    for file in files:
        lines = _lines(file)
        if lines is None or not _all_of(lines, _WRITTEN):
            return False
    build = next(iter(files), None)  # the file of the build folder
    return build is None or not any(
        build.with_name(name).exists(follow_symlinks=False) for name in _CUSTOM_SCRIPTS
    )


def _lines(file: Path) -> list[str] | None:
    """Return the lines of a test file; None when it cannot be read."""
    try:
        data = file.read_bytes()
    except OSError:
        return None
    return data.decode(errors="surrogateescape").split("\n")


def _subfolders(lines: list[str]) -> list[str]:
    """Return the folders that the `subdirs()` of a test file name."""
    names = []
    for line in lines:
        if command := _SUBDIRS.fullmatch(line):
            for name in _A_NAME.finditer(command["names"]):
                if name["quoted"] is None:
                    names.append(name["bracketed"])
                else:
                    names.append(_unescaped(name["quoted"]))
    return names


def _unescaped(text: str) -> str:
    """Return what a quoted text of CMake stands for."""
    return _ESCAPED.sub(lambda sign: _ESCAPES.get(sign[1], sign[1]), text)


def question(running: Command) -> Command:
    """Return the command that asks which tests there are for a run of CTest.

    Args:
        running: The command of the run.

    Returns:
        It with the same folder, build type, jobs and variables, but without the choice
        of tests and without the report.
    """
    program, *arguments = running.args
    kept: list[str] = []
    for option, value in itertools.pairwise(arguments):
        if option in _ASKED_OPTIONS:
            kept += [option, value]
    return replace(running, args=(program, _SHOW_ONLY, *kept))


def list_tests(
    asking: Command, folder: Path, output: Output, lock: int | None
) -> list[Test]:
    """Ask CTest which tests there are; the log of the last run stays.

    Args:
        asking: What `question()` returns.
        folder: The build folder.
        output: Where a failure is shown.
        lock: The open build folder with its lock, which is kept until nothing that CTest
            has started runs any more.

    Returns:
        The tests in the order of their numbers.

    Raises:
        Stopped: A signal has asked the tool to stop.
        ToolError: CTest has failed or takes too long, or the log cannot be kept.
    """
    with _log_kept(folder):
        answer = ask(asking, limit=LIST_LIMIT, lock=lock)
    if answer.returncode == 0:
        try:
            return _tests(answer.stdout)
        except (ValueError, KeyError, TypeError):
            pass  # no JSON of this form: a failure as well
    output.failure(asking.text(), answer.stderr)
    raise ToolError(
        "CTest has failed to list the tests; the command above shows what it says"
    )


@contextmanager
def _log_kept(folder: Path) -> Generator[None]:
    """Move the log of the last run aside, and put it back, or remove a new one."""
    log = folder / _LAST_LOG
    aside = log.with_name(log.name + _ASIDE)
    try:
        log.replace(aside)
        was_there = True
    except FileNotFoundError:
        was_there = False
    except OSError as error:
        raise ToolError(
            f"cannot move {shown(log)} aside: {error.strerror}; "
            "allow writing in its folder",
            Status.WRONG,
        ) from error
    try:
        yield
    finally:
        if was_there:
            aside.replace(log)
        else:
            log.unlink(missing_ok=True)


def _tests(answer: str) -> list[Test]:
    # An included file can print before the JSON, with `execute_process()`.
    lines = answer.split("\n")
    listing = json.loads("\n".join(lines[lines.index("{") :]))
    tests = []
    for number, entry in enumerate(listing["tests"], start=1):
        properties = {
            each["name"]: each["value"] for each in entry.get("properties", [])
        }
        labels = tuple(properties.get("LABELS", ()))
        tests.append(Test(number, entry["name"], labels, properties))
    return tests


def chosen(
    tests: Sequence[Test], names: Sequence[str], labels: Sequence[str]
) -> list[Test]:
    """Return the tests that have one of the names and one of the labels.

    Args:
        tests: All tests.
        names: The given names; without one, every name fits.
        labels: The given labels; without one, every test fits.
    """
    return [
        test
        for test in tests
        if (not names or test.name in names)
        and (not labels or not set(labels).isdisjoint(test.labels))
    ]


def missing(
    tests: Sequence[Test], names: Sequence[str], labels: Sequence[str]
) -> tuple[list[str], list[str]]:
    """Return the given names and the given labels that no test has, each once."""
    known_names = {test.name for test in tests}
    known_labels = {label for test in tests for label in test.labels}
    return (
        [name for name in dict.fromkeys(names) if name not in known_names],
        [label for label in dict.fromkeys(labels) if label not in known_labels],
    )


def expression(words: Sequence[str]) -> str:
    """Return the expression of CTest that fits exactly these names or labels.

    Args:
        words: The names or the labels; each stands in it once, in the order of its
            first place.

    Raises:
        ToolError: CTest would call it too big.
    """
    check_size(words)
    return f"^({'|'.join(map(_escaped, dict.fromkeys(words)))})$"


def _is_plain(sign: str) -> bool:
    return sign.isalnum() or sign in _PLAIN_SIGNS


def _escaped(word: str) -> str:
    return "".join(sign if _is_plain(sign) else f"\\{sign}" for sign in word)


def check_size(words: Sequence[str]) -> None:
    """Refuse names or labels whose expression CTest would call too big.

    Args:
        words: The names or the labels, as `expression()` gets them.

    Raises:
        ToolError: They count more than `EXPRESSION_LIMIT`.
    """
    size = sum(
        _WORD_COST
        + len(os.fsencode(word))
        + _ESCAPE_COST * sum(not _is_plain(sign) for sign in word)
        for word in dict.fromkeys(words)
    )
    if size > EXPRESSION_LIMIT:
        raise ToolError(
            f"the names or labels are too many for CTest: they count {size}, and it "
            f"takes {EXPRESSION_LIMIT}; give fewer names or labels, or choose the "
            "tests with --label",
            Status.WRONG,
        )


def read_report(file: Path) -> list[Entry]:
    """Read the report that CTest has written with `--output-junit`.

    Args:
        file: The report.

    Returns:
        Its entries in their order.

    Raises:
        ToolError: It is not there, or cannot be read.
    """
    entries = []
    try:
        # CTest has written it, so it is no XML of a stranger.
        for _, element in ElementTree.iterparse(file):  # noqa: S314
            if element.tag == "testcase":
                entries.append(_entry(element))
                element.clear()  # the output of a test can be large
    except (OSError, ElementTree.ParseError, KeyError) as error:
        reason = (
            error.strerror
            if isinstance(error, OSError)
            else f"it is not the report that CTest writes ({error})"
        )
        raise ToolError(
            f"cannot read the report of CTest {shown(file)}: {reason}; "
            "run the command again"
        ) from error
    return entries


def _entry(case: ElementTree.Element) -> Entry:
    status = case.attrib["status"]
    skipped = case.find("skipped")
    reason = "" if skipped is None else skipped.get("message", "")
    if status != _NOT_RUN:
        outcome = _OUTCOMES[status]
    elif reason.startswith(_SKIPPED_BECAUSE):
        outcome = Outcome.SKIPPED
    else:
        outcome = Outcome.FAILED
    program = ""
    if reason == _NO_PROGRAM:
        _, _, program = case.findtext("system-out", "").partition(f"{_NO_PROGRAM}: ")
    return Entry(case.attrib["name"], outcome, reason, program)


def same_name(name: str) -> str:
    """Return the name of a test as the report of a run has it."""
    return name.translate(_IN_REPORT)
