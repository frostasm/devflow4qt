"""What CTest says: which tests there are, and how a run of them has ended."""

import itertools
import json
import os
import re
import time
from collections.abc import Generator, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, replace
from enum import Enum, auto
from pathlib import Path
from typing import Final
from xml.etree import ElementTree

from devflow4qt.cmake import CACHE, Executable
from devflow4qt.output import Output, Status, ToolError, shown
from devflow4qt.process import Command, ask

# CTest reads the test files of a whole project before it answers.
LIST_LIMIT: Final = 600.0  # seconds
_WAITS: Final = (
    "the command above shows where it waits, such as in a file of TEST_INCLUDE_FILES"
)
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
# How the part of a test begins in the log of a run; a question names no test there.
_OF_A_TEST: Final = re.compile(rb" *\d+/\d+ Testing: ")

# The properties of a test that belongs to a fixture.
_FIXTURE: Final = frozenset(("FIXTURES_SETUP", "FIXTURES_CLEANUP"))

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
# What a folder of its own build or repository has.
_OF_ANOTHER: Final = frozenset((CACHE, ".git"))

_SPACE: Final = r"[ \t\r\n]"
# A text in brackets ends at the first closing bracket of its own length. The atomic
# groups below keep a text from reaching past its end.
_BRACKET: Final = r"\[(?P<level>=*)\[(?P<bracketed>.*?)\](?P=level)\]"
_QUOTED: Final = r'"(?:[^"\\]++|\\.)*+"'
_WORD: Final = r'(?!\[=*\[)(?:[^ \t\r\n()#"\\]|\\.)++'
_COMMENT: Final = r"#(?!\[=*\[)[^\n]*"  # one to the end of its line
# What can stand between two commands: space, or a comment.
_GAP: Final = re.compile(rf"{_SPACE}++|{_COMMENT}|#{_BRACKET}", re.DOTALL)
_NAME: Final = re.compile(r"(?P<name>\w++)[ \t]*\(")
# The arguments up to a parenthesis: below policy CMP0110, CMake writes the name of a test
# as it is, so there can be parentheses in the arguments.
_UP_TO_PARENTHESIS: Final = re.compile(
    rf"(?>{_SPACE}++|{_QUOTED}|#?{_BRACKET}|{_COMMENT}|{_WORD})*+(?P<sign>[()])",
    re.DOTALL,
)
# CTest wants every command in lines of its own.
_END_OF_LINE: Final = re.compile(rf"[ \t\r]*(?:{_COMMENT})?(?:\n|\Z)")
_SUBDIRS: Final = "subdirs"
# The arguments of a whole `subdirs()`, and one of them. `$` stands for a variable, whose
# value nobody knows here.
_FOLDER: Final = re.compile(rf'"(?P<quoted>(?:[^"\\$]++|\\.)*+)"|{_BRACKET}', re.DOTALL)
_FOLDERS: Final = re.compile(
    rf"(?>{_SPACE}*(?:{_FOLDER.pattern}))+{_SPACE}*", re.DOTALL
)
_ESCAPED: Final = re.compile(r"\\(.)", re.DOTALL)
_ESCAPES: Final = {"t": "\t", "n": "\n", "r": "\r"}
# The other commands that CMake writes into a test file, and the ones that it writes only
# with these arguments.
_WRITTEN: Final = frozenset(
    ("add_test", "set_tests_properties", "set_directory_properties", "else", "endif")
)
_CONDITIONS: Final = frozenset(("if", "elseif"))
_OF_A_BUILD_TYPE: Final = re.compile(
    r'CTEST_CONFIGURATION_TYPE MATCHES "\^\((?:[^"\\]|\\.)*\)\$"'
)

type TestFiles = Mapping[Path, tuple[int, int]]
# The name of each command and its arguments as they are written.
type Commands = Sequence[tuple[str, str]]


@dataclass(frozen=True)
class Marking:
    """What was there before configuring, by which `old_files()` tells an old file.

    Attributes:
        files: The test files that were known; each one that CMake has written has the
            mark.
        begun: When the marking began, as the time of change of a file.
    """

    files: frozenset[Path]
    begun: int


@dataclass(frozen=True)
class Test:
    """A test as CTest lists it.

    Attributes:
        number: Its place in the list, from 1.
        name: Its name, exactly.
        labels: Its labels.
        properties: Its properties by their names, as CTest gives them.
        command: The program and its arguments; empty when CTest names none, as long as
            the program is not built.
    """

    number: int
    name: str
    labels: tuple[str, ...]
    properties: Mapping[str, object]
    command: tuple[str, ...] = ()

    @property
    def is_disabled(self) -> bool:
        """Whether it is switched off, so that no run starts it."""
        return bool(self.properties.get("DISABLED"))

    @property
    def is_fixture(self) -> bool:
        """Whether it sets a fixture up or cleans it up."""
        return not _FIXTURE.isdisjoint(self.properties)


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
        folders += [current / name for name in _subfolders(_commands_of(file))]
    return files


def mark_test_files(folder: Path) -> Marking:
    """Mark the test files of a build folder before it is configured.

    Marked are all that stand below it, also in a folder that is left out just now, but
    not in one with a build or a repository of its own, where another run can be at work.
    Those that they name are marked too, wherever they stand, but for those of another
    build. Only files that CMake has written get the mark.

    Args:
        folder: The build folder.

    Returns:
        What `old_files()` needs after configuring.

    Raises:
        ToolError: A file cannot be read or written.
    """
    try:
        # The time of the file system: a folder of another computer has its own clock.
        os.utime(folder)
        begun = folder.stat().st_mtime_ns
    except OSError as error:
        raise _cannot_mark(folder, error) from error
    files = _reached([folder, *_folders_with_tests(folder)])
    for file in files:
        if not _is_of_another_build(file, folder):
            _mark(file)
    return Marking(frozenset(files), begun)


def _folders_with_tests(build: Path) -> Iterator[Path]:
    """Yield the folders below a build folder that have a test file and belong to it."""
    for current, folders, files in build.walk():
        if current != build and not _OF_ANOTHER.isdisjoint((*folders, *files)):
            folders.clear()  # so `walk()` leaves out what is below too
        elif _TEST_FILE in files:
            yield current


def _is_of_another_build(file: Path, build: Path) -> bool:
    """Whether another run of CMake writes a test file, as for an `ExternalProject`.

    Such a file says nothing about this configuring, also when a file of it names it. A
    link leads to such a file, since CMake makes none here.
    """
    folder = file.parent
    # Unlike those of `Path`, these do not raise for a folder that nobody can search.
    has_cache = os.path.exists(folder / CACHE)  # noqa: PTH110
    is_link = os.path.islink(file)  # noqa: PTH114
    return is_link or (folder != build and has_cache)


def _mark(file: Path) -> None:
    try:
        text = _decoded(file.read_bytes())
        if text.startswith(_GENERATED) and not _is_marked(text):
            start = "" if text.endswith("\n") else "\n"
            with file.open("ab") as added:
                added.write(f"{start}{_MARK}\n".encode())
    except OSError as error:
        raise _cannot_mark(file, error) from error


def _cannot_mark(path: Path, error: OSError) -> ToolError:
    return ToolError(
        f"cannot mark {shown(path)}: {error.strerror}; allow reading and writing it",
        Status.WRONG,
    )


def _is_marked(text: str) -> bool:
    return text.endswith(f"\n{_MARK}\n")


def old_files(files: TestFiles, marking: Marking) -> list[Path]:
    """Return the test files that configuring has not written since they were marked.

    A file of CMake that nobody knew then is old when it was changed last before. One
    below the build folder that only names folders registers no test and is left out;
    that of the build folder itself always counts. The file of another build never does.

    Args:
        files: What `test_files()` returns now.
        marking: What `mark_test_files()` has returned.
    """
    root = next(iter(files), None)
    old = []
    for file, (_, changed) in files.items():
        text = _text(file)
        if text is None or (root and _is_of_another_build(file, root.parent)):
            continue
        is_unknown = file not in marking.files and text.startswith(_GENERATED)
        if _is_marked(text) or (is_unknown and changed < marking.begun):
            commands = _commands(text)
            if file == root or commands is None or _has_tests(commands):
                old.append(file)
    return old


def _has_tests(commands: Commands) -> bool:
    """Whether a test file has more than folders."""
    return any(name != _SUBDIRS for name, _ in commands)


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
        commands = _commands_of(file)
        if commands is None or not all(itertools.starmap(_is_written, commands)):
            return False
    build = next(iter(files), None)  # the file of the build folder
    return build is None or not any(
        build.with_name(name).exists(follow_symlinks=False) for name in _CUSTOM_SCRIPTS
    )


def _is_written(name: str, arguments: str) -> bool:
    """Whether CMake writes such a command into a test file."""
    if name == _SUBDIRS:
        return _FOLDERS.fullmatch(arguments) is not None
    if name in _CONDITIONS:
        return _OF_A_BUILD_TYPE.fullmatch(arguments) is not None
    return name in _WRITTEN


def _decoded(data: bytes) -> str:
    return data.decode(errors="surrogateescape")


def _text(file: Path) -> str | None:
    """Return the text of a test file; None when it cannot be read."""
    try:
        return _decoded(file.read_bytes())
    except OSError:
        return None


def _commands_of(file: Path) -> Commands | None:
    """Return the commands of a test file; None when it cannot be read as such."""
    text = _text(file)
    return None if text is None else _commands(text)


def _commands(text: str) -> Commands | None:
    """Return the commands in a text of CMake.

    Returns:
        None when a part of it is none. CMake runs nothing of a text with an error.
    """
    commands = []
    place = 0
    while place < len(text):
        if gap := _GAP.match(text, place):
            place = gap.end()
            continue
        name = _NAME.match(text, place)
        end = _end_of_arguments(text, name.end()) if name else None
        if name is None or end is None or not _END_OF_LINE.match(text, end):
            return None
        commands.append((name["name"], text[name.end() : end - 1]))
        place = end
    return commands


def _end_of_arguments(text: str, place: int) -> int | None:
    """Return the place behind the parenthesis that ends the arguments of a command.

    Args:
        text: The text of CMake.
        place: Where the arguments begin.
    """
    depth = 1
    while depth:
        part = _UP_TO_PARENTHESIS.match(text, place)
        if part is None:
            return None
        depth += 1 if part["sign"] == "(" else -1
        place = part.end()
    return place


def _subfolders(commands: Commands | None) -> list[str]:
    """Return the folders that the `subdirs()` of a test file name."""
    return [
        _unescaped(name["quoted"]) if name["bracketed"] is None else name["bracketed"]
        for command, arguments in commands or ()
        if command == _SUBDIRS and _FOLDERS.fullmatch(arguments)
        for name in _FOLDER.finditer(arguments)
    ]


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
        try:
            answer = ask(asking, limit=LIST_LIMIT, lock=lock, helps=_WAITS)
        except ToolError:
            output.failure(asking.text(), "")
            raise
    if answer.returncode == 0:
        try:
            return _tests(answer.stdout)
        except (ValueError, KeyError, TypeError, RecursionError):
            pass  # no JSON of this form: a failure as well
    output.failure(asking.text(), answer.stderr)
    raise ToolError(
        "CTest has failed to list the tests; the command above shows what it says"
    )


@contextmanager
def _log_kept(folder: Path) -> Generator[None]:
    """Move the log of the last run aside, and put it back, or remove a new one.

    A question that was killed has left it aside, where it stays now.
    """
    log = folder / _LAST_LOG
    aside = log.with_name(log.name + _ASIDE)
    try:
        if not aside.exists() or _is_of_a_run(log):
            log.replace(aside)
        was_there = True
    except FileNotFoundError:
        was_there = False
    except OSError as error:
        raise ToolError(
            f"cannot move {shown(log)} aside: {error.strerror}; "
            "allow writing in its folder"
        ) from error
    try:
        yield
    finally:
        try:
            if was_there:
                aside.replace(log)
            else:
                log.unlink(missing_ok=True)
        except OSError as error:
            what = f"put {shown(log)} back" if was_there else f"remove {shown(log)}"
            raise ToolError(
                f"cannot {what}: {error.strerror}; allow writing in its folder"
            ) from error


def _is_of_a_run(log: Path) -> bool:
    """Whether a log is there and is that of a run of tests, not of a question."""
    try:
        with log.open("rb") as lines:
            return any(map(_OF_A_TEST.match, lines))
    except FileNotFoundError:
        return False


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
        command = tuple(entry.get("command", ()))
        tests.append(Test(number, entry["name"], labels, properties, command))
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


def programs_of(
    tests: Sequence[Test], targets: Sequence[Executable]
) -> Iterator[Executable | None]:
    """Return the program of the project that each test starts.

    It is the first word of the command that is the file of a target, so also one behind
    `cmake -E env`; the words behind it are only its arguments.

    Args:
        tests: The tests, with their commands.
        targets: The programs of the project.

    Returns:
        For each test its program; None when no word is the file of one, by their real
        paths. A relative word counts from the working folder of the test, when CTest
        names it.
    """
    # Once for all tests: looking up each path again takes seconds in a large project.
    files = {os.path.realpath(target.path): target for target in targets}
    return (_program_in(test, files) for test in tests)


def _program_in(test: Test, files: Mapping[str, Executable]) -> Executable | None:
    """Return the program that a test starts; `files` has each by its real path."""
    folder = test.properties.get("WORKING_DIRECTORY")
    for word in test.command:
        if isinstance(folder, str):
            word = os.path.join(folder, word)  # noqa: PTH118, PLW2901 - a text stays
        if os.path.isabs(word) and (program := files.get(os.path.realpath(word))):  # noqa: PTH117
            return program
    return None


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
