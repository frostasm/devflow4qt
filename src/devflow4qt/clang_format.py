"""clang-format, the formatter for C and C++."""

import os
import re
from collections.abc import Sequence
from pathlib import Path
from subprocess import CompletedProcess
from tempfile import TemporaryFile, gettempdir
from typing import Final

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
from devflow4qt.output import Output
from devflow4qt.process import QUESTION_LIMIT, Command, NoAnswerError, ask_bytes
from devflow4qt.programs import CLANG_FORMAT, Program
from devflow4qt.replacing import CHANGED, Original, change_of
from devflow4qt.sources import Group, Language, LeftOut, Selection

_LIMIT: Final = QUESTION_LIMIT  # seconds for one run of clang-format
# A name of this kind of source, to ask which settings count for it; it need not be there.
_ASSUMED: Final = {Language.C: "file.c", Language.CXX: "file.cpp"}
# The same for headers alone, which clang-format takes for C when only C has settings.
_HEADER: Final = ".h"
# The line of `--dump-config` that says so.
_SWITCHED_OFF: Final = re.compile(rb"^DisableFormat:\s+true$", re.MULTILINE)
# The first version that can be told which settings file counts. An older one looks for it
# itself, also above the root of the work tree, when the nearest lacks a language.
_IS_TOLD: Final = 14
# What it says about a file in a language that the settings do not have: the first about the
# settings file that it was told, the second about those that it has looked for itself, also
# because the first one inherits them.
_UNSUITABLE: Final = re.compile(
    rb": Unsuitable\s*\Z|^Configuration file\(s\) do\(es\) not support ", re.MULTILINE
)
_NO_SECTION: Final = (
    "clang-format sees a language in it for which its {name} has no section, such as "
    "Objective-C in a header"
)
# clang-format gives nothing for a file that it ignores, and also for one with only spaces.
_NOTHING_GIVEN: Final = (
    "clang-format gives nothing for it, as for a file that .clang-format-ignore names"
)


class ClangFormat:
    """The `Formatter` for `Language.C` and `Language.CXX`."""

    def __init__(self, program: Program, output: Output) -> None:
        """Take what a run has.

        Args:
            program: The clang-format of the run, which is installed.
            output: Where the message about wrong settings goes.
        """
        self._program = program
        self._output = output

    def check(self, groups: Sequence[Group]) -> Selection:
        """Look at the settings, as `Formatter` says it."""
        kept, left_out = [], []
        for group in groups:
            if _SWITCHED_OFF.search(self._configuration(group)):
                reason = f"its {group.settings.name} has DisableFormat: true"
                left_out.append(LeftOut(reason, group.files))
            else:
                kept.append(group)
        return Selection(tuple(kept), tuple(left_out))

    def format(self, groups: Sequence[Group]) -> Result:
        """Format the files, as `Formatter` says it."""
        settings = {path: group.settings for group in groups for path in group.files}
        originals, refusals = read_all(settings)
        changes, left_out = [], []
        answers = at_once(
            lambda original: self._formatted(original, settings[original.path]),
            originals,
        )
        for original, answer in zip(originals, answers, strict=True):
            match answer:
                case Refusal():
                    refusals.append(answer)
                case LeftOut():
                    left_out.append(answer)
                case content if content != original.content:
                    changes.append(Change(original, content))
        looked_at = len(settings) - len(left_out)
        return Result(looked_at, tuple(changes), tuple(refusals), tuple(left_out))

    def _configuration(self, group: Group) -> bytes:
        """Return the settings of a group as clang-format reads them.

        They are empty when there are none for the language that the name of a file tells.
        A header can have another one, so clang-format has to see each file.

        Raises:
            ToolError: clang-format cannot read them, below its message.
        """
        folder = group.settings.parent
        assumed = folder / _ASSUMED[group.language]
        if all(file.suffix == _HEADER for file in group.files):
            assumed = assumed.with_suffix(_HEADER)
        command = self._command(
            group.settings,
            "--dump-config",
            f"--assume-filename={assumed}",
            folder=folder,
        )
        answer = ask_bytes(command, limit=_LIMIT)
        if _is_unsuitable(answer):
            return b""
        if answer.returncode != 0:
            self._output.failure(command.text(), os.fsdecode(answer.stderr))
            raise wrong_settings(group.settings, self._program)
        return answer.stdout

    def _formatted(
        self, original: Original, settings: Path
    ) -> bytes | LeftOut | Refusal:
        """Return what clang-format makes of a file, or why it makes nothing of it."""
        path = original.path
        # The path is absolute: clang-format takes `@a.cpp` for a file of arguments.
        command = self._command(settings, "--", str(path), folder=path.parent)
        try:
            answer = ask_bytes(command, limit=_LIMIT)
            if answer.returncode == 0 and (answer.stdout or not original.content):
                return self._checked(answer.stdout, original, settings)
        except NoAnswerError as error:
            return Refusal(path, str(error), command.text())
        if answer.returncode == 0:
            # An editor can empty a file before it writes, and nobody ignores this one.
            if change := change_of(original):
                return Refusal(path, change)
            return LeftOut(_NOTHING_GIVEN, (path,))
        if _is_unsuitable(answer):
            return LeftOut(_NO_SECTION.format(name=settings.name), (path,))
        message = os.fsdecode(answer.stderr).rstrip() or (
            f"{CLANG_FORMAT} ended with status {shell_status(answer.returncode)} "
            "and no message"
        )
        return Refusal(path, message, command.text())

    def _checked(
        self, content: bytes, original: Original, settings: Path
    ) -> bytes | Refusal:
        """Return a new content only when it comes from the bytes that the tool has read.

        clang-format has opened the file itself, and another one can have stood there for
        a moment. The bytes alone are not enough: only for a file every version knows
        whether it is ignored.
        """
        if content == original.content:
            return content
        path = original.path
        name = f"--assume-filename={path}"
        command = self._command(settings, name, folder=path.parent)
        try:
            with TemporaryFile() as file:
                file.write(original.content)
                file.seek(0)
                answer = ask_bytes(command, limit=_LIMIT, stdin=file)
        except OSError as error:
            raise no_room(Path(gettempdir()), str(error.strerror)) from error
        return content if answer.stdout == content else Refusal(path, CHANGED)

    def _command(self, settings: Path, *arguments: str, folder: Path) -> Command:
        is_told = int(self._program.version.partition(".")[0]) >= _IS_TOLD
        style = (f"--style=file:{settings}",) if is_told else ()
        return Command((str(self._program.path), *style, *arguments), folder)


def _is_unsuitable(answer: CompletedProcess[bytes]) -> bool:
    return answer.returncode != 0 and bool(_UNSUITABLE.search(answer.stderr))
