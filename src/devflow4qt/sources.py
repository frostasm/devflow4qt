"""Which files a run of `format` is about, and which settings count for them."""

from collections.abc import Sequence
from enum import Enum, auto
from pathlib import Path
from typing import NamedTuple

from devflow4qt.output import Output


class Language(Enum):
    """What a source file is written in, as its name says it."""

    C = auto()
    CXX = auto()
    CMAKE = auto()


class Group(NamedTuple):
    """Files of one language for which the same settings file counts.

    Attributes:
        settings: The absolute path of the settings file, by the name that was found: a
            link stays a link.
        language: The language of all the files.
        files: Their absolute paths, sorted, each once.
    """

    settings: Path
    language: Language
    files: tuple[Path, ...]


class LeftOut(NamedTuple):
    """Files and folders that are left out for the same reason.

    Attributes:
        reason: Reads well behind the names, such as "no .gersemirc for it".
        paths: Their absolute paths.
    """

    reason: str
    paths: tuple[Path, ...]


class Selection(NamedTuple):
    """What is formatted, and what is not.

    Attributes:
        groups: The files that count. No group is empty, and no two have the same settings
            and the same language.
        left_out: What the user has to hear about.
    """

    groups: tuple[Group, ...]
    left_out: tuple[LeftOut, ...] = ()


def select(project: Path, names: Sequence[str] | None, output: Output) -> Selection:
    """Return the files of a run.

    Args:
        project: The folder of the project.
        names: The paths as the user has written them, from the current folder; None for
            the whole project. An empty list never comes here.
        output: Where the message of a git that fails goes.

    Raises:
        Stopped: A signal has asked the tool to stop.
        ToolError: A path is wrong, git gives no list, or no file of the whole project
            counts or has settings.
    """
    raise NotImplementedError
