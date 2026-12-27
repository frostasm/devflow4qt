"""clang-format, the formatter for C and C++."""

import os
import re
from collections.abc import Sequence
from itertools import chain
from pathlib import Path
from typing import Final

from devflow4qt.formatters import (
    Change,
    Refusal,
    Result,
    at_once,
    read_all,
    wrong_settings,
)
from devflow4qt.keeper import shell_status
from devflow4qt.output import Output
from devflow4qt.process import QUESTION_LIMIT, Command, NoAnswerError, ask_bytes
from devflow4qt.programs import CLANG_FORMAT, Program
from devflow4qt.replacing import Original
from devflow4qt.sources import Group, Language, LeftOut, Selection

_LIMIT: Final = QUESTION_LIMIT  # seconds for one run of clang-format
# A name of this kind of source, to ask which settings count for it; it need not be there.
_ASSUMED: Final = {Language.C: "file.c", Language.CXX: "file.cpp"}
# The same for headers alone, which clang-format takes for C when only C has settings.
_HEADER: Final = ".h"
# The line of `--dump-config` that says so.
_SWITCHED_OFF: Final = re.compile(rb"^DisableFormat:\s+true$", re.MULTILINE)
# What it says about a header in a language that the settings do not have.
_NO_SECTION: Final = re.compile(
    rb"^Configuration file\(s\) do\(es\) not support ([^:]+): "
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
        files = tuple(chain.from_iterable(group.files for group in groups))
        originals, refusals = read_all(files)
        changes, left_out = [], []
        answers = at_once(self._formatted, originals)
        for original, answer in zip(originals, answers, strict=True):
            match answer:
                case Refusal():
                    refusals.append(answer)
                case LeftOut():
                    left_out.append(answer)
                case content if content != original.content:
                    changes.append(Change(original, content))
        looked_at = len(files) - len(left_out)
        return Result(looked_at, tuple(changes), tuple(refusals), tuple(left_out))

    def _configuration(self, group: Group) -> bytes:
        """Return the settings of a group as clang-format reads them.

        Raises:
            ToolError: clang-format cannot read them, below its message.
        """
        folder = group.settings.parent
        assumed = folder / _ASSUMED[group.language]
        if all(file.suffix == _HEADER for file in group.files):
            assumed = assumed.with_suffix(_HEADER)
        command = self._command(
            "--dump-config", f"--assume-filename={assumed}", folder=folder
        )
        answer = ask_bytes(command, limit=_LIMIT)
        if answer.returncode != 0:
            self._output.failure(command.text(), os.fsdecode(answer.stderr))
            raise wrong_settings(group.settings, self._program)
        return answer.stdout

    def _formatted(self, original: Original) -> bytes | LeftOut | Refusal:
        """Return what clang-format makes of a file, or why it makes nothing of it."""
        path = original.path
        # The path is absolute: clang-format takes `@a.cpp` for a file of arguments.
        command = self._command("--", str(path), folder=path.parent)
        try:
            answer = ask_bytes(command, limit=_LIMIT)
        except NoAnswerError as error:
            return Refusal(path, str(error), command.text())
        if answer.returncode == 0:
            if original.content and not answer.stdout:
                return LeftOut(_NOTHING_GIVEN, (path,))
            return answer.stdout
        if language := _NO_SECTION.match(answer.stderr):
            reason = f"its settings have no section for {language[1].decode()}"
            return LeftOut(reason, (path,))
        message = os.fsdecode(answer.stderr).rstrip() or (
            f"{CLANG_FORMAT} ended with status {shell_status(answer.returncode)} "
            "and no message"
        )
        return Refusal(path, message, command.text())

    def _command(self, *arguments: str, folder: Path) -> Command:
        return Command((str(self._program.path), *arguments), folder)
