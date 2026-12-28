"""gersemi, the formatter for CMake."""

import json
import re
import sys
from collections.abc import Collection, Generator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import replace
from pathlib import Path
from subprocess import CompletedProcess
from typing import Any, Final

from devflow4qt.at_once import at_once
from devflow4qt.formatters import (
    Change,
    Refusal,
    Result,
    no_room,
    read_all,
    wrong_settings,
)
from devflow4qt.keeper import shell_status
from devflow4qt.output import Output, ToolError, listed, shown
from devflow4qt.process import QUESTION_LIMIT, Command, NoAnswerError, ask
from devflow4qt.programs import GERSEMI, Program, gersemi_command
from devflow4qt.qt_definitions import write_definitions
from devflow4qt.replacing import Original
from devflow4qt.sources import Group, LeftOut, Selection

_READER: Final = Path(__file__).with_name("data") / "gersemi_settings.py"
_REFUSED: Final = 3  # the status of the reader for wrong settings
_WRONG: Final = 1  # that of gersemi, which has others for a file and for a signal
# The files in the folder of a group, beside the copies. A killed run leaves them, so they
# do not have the name of a source.
_SETTINGS: Final = "settings"
_QT: Final = "qt"
_DEFINITIONS: Final = "definitions"  # a name in the settings
# What gersemi says about a command that is defined more than once. A path can have line
# breaks.
_CONFLICT: Final = re.compile(
    r"Warning: conflicting definitions for '([^']+)':\n"
    r"(?:\((?:used|ignored)\) .+?:\d+:\d+\n)+",
    re.DOTALL,
)
_UNKNOWN: Final = re.compile(r"unknown command '([^']+)'")
_MOST_NAMES: Final = 10

# None when there was no answer in time.
type _Answer = CompletedProcess[str] | None


class Gersemi:
    """The `Formatter` for `Language.CMAKE`.

    gersemi gets only copies, and settings that the tool has written: so it cannot leave
    half a file, and cannot run an extension. Each group has a folder for them.
    """

    def __init__(self, program: Program, work: Path, output: Output) -> None:
        """Take what a run has.

        Args:
            program: The gersemi of the run, which is installed.
            work: A private temporary folder of the run, which is there and empty.
            output: Where the message about wrong settings goes.
        """
        self._program = program
        self._work = work.resolve()  # as gersemi names it in its messages
        self._output = output
        self._folders: dict[Path, Path] = {}  # those of the groups, by their settings

    def check(self, groups: Sequence[Group]) -> Selection:
        """Look at the settings, as `Formatter` says it."""
        counted: list[Group] = []
        left_out: dict[str, list[Path]] = {}  # by the reason
        for group in groups:
            if reason := self._prepare(group):
                left_out.setdefault(reason, []).extend(group.files)
            else:
                counted.append(group)
        return Selection(
            tuple(counted),
            tuple(LeftOut(reason, tuple(paths)) for reason, paths in left_out.items()),
        )

    def format(self, groups: Sequence[Group]) -> Result:
        """Format the files, as `Formatter` says it."""
        changes: list[Change] = []
        refusals: list[Refusal] = []
        empty: list[Path] = []
        unknown: set[str] = set()
        for group in groups:
            originals, unread = read_all(group.files)
            refusals += unread
            folder = self._folders[group.settings]
            copies = {f"{n:04}": original for n, original in enumerate(originals, 1)}
            failed, warnings = self._format_copies(folder, copies)
            unknown.update(name.lower() for name in _UNKNOWN.findall(warnings))
            for name, original in copies.items():
                with self._temporary_files():
                    content = (folder / name).read_bytes()
                if name in failed:
                    answer = failed[name]
                    # A copy that it refuses stays. A killed one says nothing about room.
                    has_ended = answer is not None and answer.returncode > 0
                    if has_ended and content != original.content:
                        raise self._no_room(f"{GERSEMI} could not write its result")
                    refusals.append(self._refusal(original.path, folder / name, answer))
                    continue
                if original.content and not content:
                    empty.append(original.path)
                elif content != original.content:
                    changes.append(Change(original, content))
        reason = f"{GERSEMI} gives nothing for it"
        return Result(
            sum(len(group.files) for group in groups) - len(empty),
            tuple(changes),
            tuple(refusals),
            left_out=(LeftOut(reason, tuple(empty)),) if empty else (),
            notices=(_notice(unknown),) if unknown else (),
        )

    def _prepare(self, group: Group) -> str:
        """Make the folder of a group, and return why its files are left out, if so."""
        settings = self._read(group.settings)
        if extensions := settings.get("extensions"):
            kind = "a program" if len(extensions) == 1 else "programs"
            return (
                f"{GERSEMI} would run {listed([shown(name) for name in extensions])} "
                f"as {kind}, which {shown(group.settings)} names in extensions"
            )
        folder = self._work / f"group{len(self._folders)}"
        definitions = [*settings.get(_DEFINITIONS, ()), str(folder / _QT)]
        with self._temporary_files():
            folder.mkdir()
            write_definitions(folder / _QT)
            (folder / _SETTINGS).write_text(
                _yaml({**settings, _DEFINITIONS: definitions}), encoding="ascii"
            )
        conflicts = self._ask_about_settings(group, folder)
        if conflicts:  # gersemi would take one of both by its path
            with self._temporary_files():
                write_definitions(folder / _QT, without=conflicts)
        self._folders[group.settings] = folder
        if settings.get("disable_formatting"):
            return f"its {group.settings.name} has disable_formatting: true"
        return ""

    def _read(self, settings: Path) -> dict[str, Any]:
        """Return what a settings file holds, with paths from the root."""
        command = replace(
            gersemi_command(self._program, (), self._work),
            args=(sys.executable, "-P", str(_READER), str(settings)),
        )
        answer = self._ask(command)
        if answer.returncode == _REFUSED:
            self._output.failure(command.text(), answer.stderr)
            raise wrong_settings(settings, self._program)
        if answer.returncode != 0:
            raise self._does_not_work(command.text(), answer)
        found: dict[str, Any] = json.loads(answer.stdout)
        return found

    def _ask_about_settings(self, group: Group, folder: Path) -> set[str]:
        """Let gersemi read the settings of a group, and check what it says.

        Returns:
            The commands that are defined more than once, in small letters.
        """
        command = self._command(("--config", str(folder / _SETTINGS), "-"), folder)
        answer = self._ask(command)
        own, theirs = str(folder / _SETTINGS), str(group.settings.resolve())
        answer.stderr = answer.stderr.replace(own, theirs)
        line = self._line_for(group.files[0])  # the settings of the tool do not stay
        if answer.returncode not in (0, _WRONG):
            raise self._does_not_work(line, answer)
        message = _CONFLICT.sub("", answer.stderr).strip()
        if message or answer.returncode != 0:
            self._output.failure(line, message)
            raise wrong_settings(group.settings, self._program)
        return {name.lower() for name in _CONFLICT.findall(answer.stderr)}

    def _ask(self, command: Command) -> CompletedProcess[str]:
        """Ask about settings; without an answer, blame gersemi and not its Python."""
        try:
            return ask(command, limit=QUESTION_LIMIT)
        except NoAnswerError as error:
            raise NoAnswerError(f"{_no_answer()}; try it again") from error

    def _format_copies(
        self, folder: Path, copies: Mapping[str, Original]
    ) -> tuple[dict[str, _Answer], str]:
        """Write copies into the folder of a group, and format them there.

        Args:
            folder: The folder of the group.
            copies: The file of each copy, by the name of the copy.

        Returns:
            The answers about the copies that gersemi does not accept, by their names; and
            what it says about the others.
        """
        if not copies:
            return {}, ""
        names = tuple(copies)
        self._write_copies(folder, copies)
        answer = self._format_together(folder, names)
        if answer and answer.returncode == 0:
            return {}, answer.stderr
        # A run that failed says nothing about a single copy, which can be cut off.
        self._write_copies(folder, copies)
        failed: dict[str, _Answer] = {}
        warnings = ""
        alone = at_once(lambda name: self._format_together(folder, (name,)), names)
        for name, answer in zip(names, alone, strict=True):
            if answer and answer.returncode == 0:
                warnings += answer.stderr
            else:
                failed[name] = answer
        return failed, warnings

    def _write_copies(self, folder: Path, copies: Mapping[str, Original]) -> None:
        with self._temporary_files():
            for name, original in copies.items():
                (folder / name).write_bytes(original.content)

    def _format_together(self, folder: Path, names: Sequence[str]) -> _Answer:
        """Format copies in one process."""
        config = ("--config", str(folder / _SETTINGS))
        command = self._command((*config, "--in-place", "--", *names), folder)
        try:
            return ask(command, limit=QUESTION_LIMIT)
        except NoAnswerError:
            return None

    def _refusal(self, path: Path, copy: Path, answer: _Answer) -> Refusal:
        """Return the refusal of a file, with what gersemi has said about its copy."""
        if answer is None:
            return Refusal(path, _no_answer())
        message = answer.stderr.strip().replace(str(copy), str(path))
        status = shell_status(answer.returncode)
        message = message or f"{GERSEMI} ended with status {status}"
        return Refusal(path, message, self._line_for(path))

    def _line_for(self, path: Path) -> str:
        """Return a command that shows what gersemi says about a file of the project."""
        arguments = ("--check", "--", str(path))
        return gersemi_command(self._program, arguments, self._work).text()

    def _command(self, arguments: Sequence[str], folder: Path) -> Command:
        """Return a command for a question, whose cache gets into the temporary folder."""
        command = gersemi_command(self._program, arguments, folder)
        cache = {"XDG_CACHE_HOME": (str(self._work / "cache"),)}
        return replace(command, changes={**command.changes, **cache})

    def _does_not_work(self, line: str, answer: CompletedProcess[str]) -> ToolError:
        """Return the end of a run whose gersemi has failed for a reason of its own.

        Args:
            line: A command that shows it again, also when the temporary folder is gone.
            answer: The one of gersemi, or of the reader of its settings.
        """
        self._output.failure(line, answer.stderr)
        folder = self._program.path.parents[1]
        return ToolError(
            f"{GERSEMI} {self._program.version} does not work, it ended with status "
            f"{shell_status(answer.returncode)}; see above, remove {shown(folder)} and "
            "run the command again"
        )

    @contextmanager
    def _temporary_files(self) -> Generator[None]:
        """Say what helps when the block cannot read or write a temporary file."""
        try:
            yield
        except OSError as error:
            raise self._no_room(str(error.strerror)) from error

    def _no_room(self, reason: str) -> ToolError:
        return no_room(self._work, reason)


def _no_answer() -> str:
    return f"{GERSEMI} gave no answer within {QUESTION_LIMIT:g} seconds"


def _yaml(settings: Mapping[str, Any]) -> str:
    """Return settings as JSON that is YAML too, and has only letters of ASCII.

    YAML has more line breaks than JSON, and does not know the two halves of a letter with
    which JSON escapes some of them.
    """
    return re.sub(
        "[^ -~]",
        lambda letter: f"\\U{ord(letter[0]):08x}",
        json.dumps(settings, ensure_ascii=False),
    )


def _notice(unknown: Collection[str]) -> str:
    """Name the commands that gersemi does not know."""
    names = sorted(unknown)
    if len(names) > _MOST_NAMES:
        names = [*names[:_MOST_NAMES], f"{len(names) - _MOST_NAMES} more"]
    one = len(names) == 1
    return (
        f"{GERSEMI} does not know the command{'' if one else 's'} {listed(names)}, and "
        f"leaves {'its' if one else 'their'} arguments as they are; to teach it, list the "
        f"files that define {'it' if one else 'them'} under definitions in .gersemirc"
    )
