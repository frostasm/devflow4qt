"""Which files a source includes, as the compiler of its build says it."""

import os
import re
import shlex
from collections.abc import Iterator, Mapping
from contextlib import suppress
from pathlib import Path
from typing import Final

from devflow4qt.compile_commands import Entry, for_question
from devflow4qt.keeper import shell_status
from devflow4qt.output import ToolError, shown
from devflow4qt.process import Command, Value, ask_bytes
from devflow4qt.qt import real_path

LIMIT_S: Final = 120.0  # for one source
# The name of the target in the rule, so that its end is known; no file gets it.
_TARGET: Final = "devflow4qt"
# The answer is a rule of a Makefile on standard output, with all files that the source
# includes. Without `-MG` a file that is not there is an error: with it, the answer would
# miss all that such a file includes. `-MF` and `-o` win over options in a file that the
# command names with `@`, which could write into a file of the project; with `-MD` there
# clang writes the source as it is after preprocessing besides. A file with a warning in
# the message would count as a place of what is wrong; `-M` alone silences GCC and clang,
# and `-w` says it for others.
_ASK: Final = ("-M", "-MT", _TARGET, "-MF", "-", "-o", os.devnull, "-w")
# What stands behind the path of a file in a message, and what gives this path a color. A
# name can have the same in it.
_LINE_NUMBER: Final = re.compile(r":(?=[0-9])")
_COLOR: Final = re.compile(r"\x1b\[[0-9;]*[mK]")
# Between two names the compiler can go on in a new line.
_BREAK: Final = " \\\n"
# With `-MP` in such a file a rule without a source follows for each header.
_OTHER_RULES: Final = ":\n"
_END: Final = re.compile(r"(?<!\\)\n")
# A space in a name has a backslash before it.
_NAME: Final = re.compile(r"(?:\\ |[^ ])+")
# A space or a tab behind backslashes, which are then doubled, `#` and `$`.
_ESCAPED: Final = re.compile(r"(\\*)\\([ \t])|\\(#)|\$(\$)")


class RefusedError(ToolError):
    """The compiler has refused the question about a source.

    Attributes:
        said: What it has written, without the command.
    """

    def __init__(self, line: str, said: str) -> None:
        """Take the command, as `line`, and what the compiler has written."""
        super().__init__(f"{line}\n{said}")
        self.said = said


def ask_includes(
    entry: Entry,
    variables: Mapping[str, Value],
    lock: int | None,
    *,
    untold: tuple[str, ...] = (),
) -> frozenset[Path]:
    """Ask the compiler of a source which files it includes.

    What the source needs has to be made before.

    Args:
        entry: How the build compiles the source.
        variables: Those that the compiler gets besides those of the caller.
        lock: An open folder with a lock that the compiler keeps.
        untold: Names in `variables` whose value may not be shown.

    Returns:
        The source and all that it includes, the links of their folders resolved; a file
        that is a link keeps its name. The links to folders on the way to them are there
        too, each in the same form. clang writes a slash for a backslash in a name.

    Raises:
        Stopped: A signal has asked the tool to stop.
        RefusedError: The compiler cannot say it; the message is the command and then
            what the compiler has written, as `Output.failure()` shows both.
        ToolError: Its answer has not all that was asked for, with such a message. Or the
            compiler cannot be started, or takes too long, and the message is one line.
    """
    arguments = (*for_question(entry.arguments), *_ASK)
    command = Command(arguments, entry.folder, changes=variables, untold=untold)
    line = f"(cd {shlex.quote(str(entry.folder))} && {command.text()})"
    answer = ask_bytes(command, limit=LIMIT_S, lock=lock)
    if answer.returncode != 0:
        status = shell_status(answer.returncode)
        message = os.fsdecode(answer.stderr).rstrip()
        message = message or f"{shown(arguments[0])} ended with status {status}"
        raise RefusedError(line, message)
    paths = [entry.folder / name for name in _names(os.fsdecode(answer.stdout))]
    # The source stands first.
    if not paths or real_path(paths[0]) != real_path(entry.file):
        raise ToolError(
            f"{line}\n{shown(arguments[0])} does not say which files this source "
            "includes; an option such as -Wp,-MD in a file that the command names with @ "
            "can be the reason"
        )
    # Thousands of files share a few folders.
    folders = {path.parent for path in paths}
    real = {folder: real_path(folder) for folder in folders}
    above = {each for folder in folders for each in (folder, *folder.parents)}
    links = {real_path(each.parent) / each.name for each in above if each.is_symlink()}
    return frozenset(real[path.parent] / path.name for path in paths) | links


def places_in(message: str, folder: Path) -> frozenset[Path]:
    """Return the files that a message of a compiler names with the number of a line.

    These are the file with an error, and those by which the compiler has come to it. The
    words of the message are not read, because they can be in any language.

    Args:
        message: What the compiler has written, without its command.
        folder: Where it was started.

    Returns:
        The files, their links resolved.
    """
    ends = set[str]()
    for line in _COLOR.sub("", message).split("\n"):
        for number in _LINE_NUMBER.finditer(line):
            # Nobody knows which spaces are in the path and which before it.
            words = line[: number.start()].split(" ")
            ends.update(" ".join(words[first:]) for first in range(len(words)))
    return frozenset(real_path(folder / end) for end in ends if _is_file(folder / end))


def _is_file(path: Path) -> bool:
    """Whether a file is there; words of a message can be too long for its name."""
    with suppress(OSError):
        return path.is_file()
    return False


def _names(rule: str) -> Iterator[str]:
    """Yield the names behind the target of the rule that `_ASK` asks for.

    A line break in a name stands in the rule as it is.
    """
    names = rule.partition(f"{_TARGET}:")[2]
    if names.endswith(_OTHER_RULES):
        names = _END.split(names, maxsplit=1)[0]
    names = names.removesuffix("\n").replace(_BREAK, "")
    for found in _NAME.finditer(names):
        yield _ESCAPED.sub(_unescaped, found[0])


def _unescaped(found: re.Match[str]) -> str:
    """Return what an escape of `_ESCAPED` stands for."""
    slashes, blank, mark, dollar = found.groups()
    if blank:
        return "\\" * (len(slashes) // 2) + blank
    return mark or dollar
