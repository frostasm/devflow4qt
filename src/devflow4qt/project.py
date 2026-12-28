"""The folder of the project of a command."""

import argparse
import re
import shlex
from collections.abc import Iterator
from contextlib import suppress
from pathlib import Path
from typing import Final

from devflow4qt.output import Status, ToolError, shown

_CMAKE_LISTS: Final = "CMakeLists.txt"
_MOST_NAMED: Final = 3  # projects right below the current folder, in a hint
# The pieces of CMake code that can hold a parenthesis or the text of a command.
# A bracket opens a comment or an argument only at the start of a piece: inside of
# an argument without quotes it is text, which `word` takes as a whole.
_PIECE: Final = re.compile(
    r"""
      \#?\[(?P<equals>=*)\[ .*? (?:\](?P=equals)\]|\Z)  # bracket comment or argument
    | \#[^\n]*                                          # line comment
    | "(?:\\.|[^"\\])*"?                                # quoted argument
    | (?P<open>\()
    | (?P<close>\))
    | (?P<word>(?:\\.|[^\s()\#"\\])+)                   # name or unquoted argument
    """,
    re.DOTALL | re.VERBOSE,
)


def folder_argument(text: str) -> Path:
    """Accept the value FOLDER of an option of the command line."""
    if text:
        return Path(text)
    raise argparse.ArgumentTypeError("FOLDER must not be empty")


def command_names(text: str) -> Iterator[str]:
    """Yield the names of the commands that CMake code calls.

    Args:
        text: The content of a file such as `CMakeLists.txt`. Unclosed comments,
            quotes and parentheses last up to its end.

    Yields:
        Each name in lower case, because CMake ignores the case of commands.
    """
    depth = 0
    for piece in _PIECE.finditer(text):
        if piece["open"]:
            depth += 1
        elif piece["close"]:
            depth = max(depth - 1, 0)
        elif piece["word"] and depth == 0:
            yield piece["word"].lower()


def find_project(start: Path, named: Path | None) -> Path:
    """Return the folder of the project of a command.

    Args:
        start: The current folder.
        named: The folder that the user has named, counted from `start`. Without
            one, the folder is searched from `start` up.

    Returns:
        The folder of the project.

    Raises:
        ToolError: The named folder is no project, the search finds none or
            several, or a file cannot be read.
    """
    try:
        if named is None:
            return _searched_project(start)
        return _named_project(start / named)
    except OSError as error:
        raise ToolError(
            f"cannot read {shown(error.filename)}: {error.strerror}; "
            "allow reading it, or name another folder with --project",
            Status.WRONG,
        ) from error


def _named_project(folder: Path) -> Path:
    if not folder.is_dir():
        lack = "is not a folder" if folder.exists() else "does not exist"
    elif not (folder / _CMAKE_LISTS).is_file():
        lack = f"has no {_CMAKE_LISTS}"
    else:
        return folder.resolve()
    raise ToolError(
        f"the folder {shown(folder)} {lack}; "
        f"give --project a folder with a {_CMAKE_LISTS}",
        Status.WRONG,
    )


def _searched_project(start: Path) -> Path:
    """Return the one folder from `start` up that calls `project()`."""
    folders = _searched_folders(start)
    found = [(steps, folder) for steps, folder in enumerate(folders) if _calls(folder)]
    if len(found) == 1:
        return found[0][1]
    if found:
        # How the user names a folder that is `steps` above the current one.
        choices = [f"--project {'/'.join(['..'] * steps) or '.'}" for steps, _ in found]
        raise ToolError(
            "several folders from here up are projects; "
            f"run again with {' or '.join(choices)}",
            Status.WRONG,
        )
    where = shown(start)
    if len(folders) > 1:
        where += f" or above it, up to {shown(folders[-1])}"
    helps = "name the folder of the project with --project FOLDER"
    below = _projects_right_below(start)
    if 0 < len(below) <= _MOST_NAMED:
        choices = [f"--project {shlex.quote(name)}" for name in below]
        helps = f"run again with {' or '.join(choices)}"
    raise ToolError(
        f"no {_CMAKE_LISTS} with project() in {where}; {helps}", Status.WRONG
    )


def _projects_right_below(folder: Path) -> list[str]:
    """Return the names of the folders in a folder that call `project()`, for a hint.

    What cannot be read is left out, and so are hidden folders.
    """
    found = []
    with suppress(OSError):
        for path in sorted(folder.iterdir()):
            with suppress(OSError):
                if not path.name.startswith(".") and _calls(path):
                    found.append(path.name)
    return [name for name in found if name.isprintable()]


def _searched_folders(start: Path) -> list[Path]:
    """Return `start` and the folders above, up to the first one with `.git`."""
    folders = []
    for folder in (start, *start.parents):
        folders.append(folder)
        if (folder / ".git").exists():  # a file in a worktree
            break
    return folders


def _calls(folder: Path) -> bool:
    """Tell whether the `CMakeLists.txt` of a folder calls `project()` itself."""
    lists = folder / _CMAKE_LISTS
    if not lists.is_file():
        return False
    # CMake takes a byte order mark, and any encoding of comments and texts.
    text = lists.read_text(encoding="utf-8-sig", errors="replace")
    return "project" in command_names(text)
