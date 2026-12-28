"""Which files a source includes, as the compiler of its build says it."""

import os
import re
from collections.abc import Iterator, Mapping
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
# miss all that such a file includes.
_ASK: Final = ("-M", "-MT", _TARGET)
# Between two names the compiler can go on in a new line.
_BREAK: Final = " \\\n"
# A space in a name has a backslash before it.
_NAME: Final = re.compile(r"(?:\\ |[^ ])+")
# A space or a tab behind backslashes, which are then doubled, `#` and `$`.
_ESCAPED: Final = re.compile(r"(\\*)\\([ \t])|\\(#)|\$(\$)")


def ask_includes(
    entry: Entry, variables: Mapping[str, Value], lock: int | None
) -> frozenset[Path]:
    """Ask the compiler of a source which files it includes.

    What the source needs has to be made before.

    Args:
        entry: How the build compiles the source.
        variables: Those that the compiler gets besides those of the caller.
        lock: An open folder with a lock that the compiler keeps.

    Returns:
        The source and all that it includes, the links of their folders resolved; a file
        that is a link keeps its name. clang writes a slash for a backslash in a name.

    Raises:
        Stopped: A signal has asked the tool to stop.
        ToolError: The compiler cannot say it; the message is the command and then what
            the compiler has written, as `Output.failure()` shows both. The command does
            not name `variables`. Or the compiler cannot be started, or takes too long,
            and the message is one line.
    """
    arguments = (*for_question(entry.arguments), *_ASK)
    command = Command(arguments, entry.folder, changes=variables)
    answer = ask_bytes(command, limit=LIMIT_S, lock=lock)
    if answer.returncode != 0:
        status = shell_status(answer.returncode)
        message = os.fsdecode(answer.stderr).rstrip()
        message = message or f"{shown(arguments[0])} ended with status {status}"
        # The values of the variables of a preset can be secrets.
        raise ToolError(f"{Command(arguments, entry.folder).text()}\n{message}")
    names = _names(os.fsdecode(answer.stdout))
    paths = (entry.folder / name for name in names)
    return frozenset(real_path(path.parent) / path.name for path in paths)


def _names(rule: str) -> Iterator[str]:
    """Yield the names behind the target of the rule that `_ASK` asks for.

    A line break in a name stands in the rule as it is.
    """
    names = rule.removeprefix(f"{_TARGET}:").removesuffix("\n").replace(_BREAK, "")
    for found in _NAME.finditer(names):
        yield _ESCAPED.sub(_unescaped, found[0])


def _unescaped(found: re.Match[str]) -> str:
    """Return what an escape of `_ESCAPED` stands for."""
    slashes, blank, mark, dollar = found.groups()
    if blank:
        return "\\" * (len(slashes) // 2) + blank
    return mark or dollar
