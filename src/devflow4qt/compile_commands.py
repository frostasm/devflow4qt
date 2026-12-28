"""The commands with which a build has compiled its sources, and their copy for clang."""

import itertools
import json
import re
import shlex
from collections.abc import Collection, Iterable, Iterator, Sequence
from pathlib import Path
from typing import Any, Final, NamedTuple

from devflow4qt.output import ToolError, shown, unreadable
from devflow4qt.qt import real_path

COMPILE_COMMANDS: Final = "compile_commands.json"
# The folder in that of a build in which the tool writes its copy of this file. A project
# can have a folder `clang-tidy` of its own there.
COPY_FOLDER: Final = "devflow4qt-clang-tidy"

_OBJECT: Final = "-o"
_INCLUDE_FOLDER: Final = "-I"
_WARNINGS_AS_ERRORS: Final = "-Werror"
_NO_WARNINGS: Final = "-w"
# These hand the next argument on, to clang itself, the assembler or another part.
_HANDS_ON: Final = "-X"
# A precompiled header of clang in its binary form, which another version cannot read. The
# file follows in the same way, and then the header as a text.
_BINARY_HEADER: Final = ("-Xclang", "-include-pch")
# What CMake writes for a unity build, by the end of its path, and a line in it.
_UNITY: Final = re.compile(r"/CMakeFiles/[^/]+\.dir/Unity/unity_[^/]*\Z")
_INCLUDED: Final = re.compile(r'^#include "(.+)"$', re.MULTILINE)
# clang refuses other options than GCC only among those for the code, the debugger and the
# processor.
_ASKED: Final = ("-f", "-g", "-m")
# Without them clang warns about the command line itself, where nobody can correct it.
_SILENT: Final = (
    "-Wno-unknown-warning-option",
    "-Wno-ignored-gch",
    "-Wno-ignored-optimization-argument",
    "-Wno-unused-command-line-argument",
    "-Wno-invalid-command-line-argument",
)


class Entry(NamedTuple):
    """How a build has compiled a source; a source can have several entries.

    Attributes:
        file: The source, its links resolved.
        folder: Where the compiler was started.
        arguments: The compiler and its arguments.
        object: The object file, which is there.
    """

    file: Path
    folder: Path
    arguments: tuple[str, ...]
    object: Path


def read_entries(build: Path) -> list[Entry]:
    """Return how the sources of a build were compiled.

    Args:
        build: The build folder.

    Returns:
        An entry for each object file that is there. What was never compiled has none: the
        headers that it needs may not have been made either.

    Raises:
        ToolError: CMake has written no commands, or they cannot be read.
    """
    path = build / COMPILE_COMMANDS
    try:
        written = json.loads(path.read_bytes().decode(errors="surrogateescape"))
        return list(_entries(written))
    except FileNotFoundError as error:
        raise ToolError(
            f"{shown(path)} is not there, so nobody knows how the sources are compiled; "
            "leave CMAKE_EXPORT_COMPILE_COMMANDS switched on, in the project, in the "
            "preset and in -D, and build at least one source"
        ) from error
    except OSError as error:
        raise unreadable(error) from error
    except (ValueError, KeyError, TypeError) as error:
        raise ToolError(
            f"{shown(path)} is no list of commands of a compiler; make sure that only "
            "CMake writes this file"
        ) from error


def _entries(written: Any) -> Iterator[Entry]:  # noqa: ANN401 - whatever the file holds
    """Yield what a list of commands says about the object files that are there."""
    for each in written:
        folder, file = Path(each["directory"]), each["file"]
        arguments = each.get("arguments") or shlex.split(each["command"])
        for option, value in itertools.pairwise(arguments):
            if option == _OBJECT and (folder / value).exists():
                source = real_path(folder / file)
                yield Entry(source, folder, tuple(arguments), folder / value)


def hidden_in_unity(entries: Iterable[Entry]) -> set[Path]:
    """Return the sources that were compiled together in unity builds of CMake.

    Such a build compiles a file that includes some sources, and not these themselves.

    Args:
        entries: Those of the build.

    Returns:
        The sources, their links resolved. They can have entries of their own too.

    Raises:
        ToolError: A file of a unity build cannot be read.
    """
    return {
        source
        for entry in entries
        if _UNITY.search(str(entry.file))
        for source in _included_in(entry)
    }


def _included_in(entry: Entry) -> Iterator[Path]:
    """Yield the files that a file includes by lines of CMake, as the compiler finds them."""
    try:
        text = entry.file.read_bytes().decode(errors="surrogateescape")
    except OSError as error:
        raise unreadable(error) from error
    # With UNITY_BUILD_RELOCATABLE they have relative paths.
    folders = [entry.file.parent] + [
        entry.folder / argument.removeprefix(_INCLUDE_FOLDER)
        for argument in entry.arguments
        if argument.startswith(_INCLUDE_FOLDER)
    ]
    for name in _INCLUDED.findall(text):
        found = (folder / name for folder in folders)
        if path := next(filter(Path.is_file, found), None):
            yield real_path(path)


def options_to_ask(entries: Iterable[Entry]) -> list[str]:
    """Return the options that GCC may know and clang not, each once."""
    # A dict as a set that keeps its order.
    options = {
        words[0]: None
        for entry in entries
        for words in _together(entry.arguments[1:])
        if words[0].startswith(_ASKED)
    }
    return list(options)


def _together(arguments: Iterable[str]) -> Iterator[tuple[str, ...]]:
    """Yield each argument, one that hands the next one on together with that."""
    rest = iter(arguments)
    for argument in rest:
        count = 1 if argument.startswith(_HANDS_ON) else 0
        yield (argument, *itertools.islice(rest, count))


def write_copy(
    entries: Iterable[Entry], refused: Collection[str], folder: Path
) -> None:
    """Write a list of commands that clang-tidy can use.

    The copy has no `-Werror`, because clang warns about more than GCC, no `-w`, with which
    clang-tidy would leave out what the settings want to see, no option that clang refuses,
    and no binary form of a precompiled header.

    Args:
        entries: The commands of the sources that clang-tidy will look at.
        refused: The options that clang refuses.
        folder: Where `compile_commands.json` is written. This makes the folder.

    Raises:
        ToolError: Something is there already, or it cannot be written.
    """
    copy = [
        {
            "directory": str(entry.folder),
            "file": str(entry.file),
            "arguments": _for_clang(entry.arguments, refused),
            "output": str(entry.object),
        }
        for entry in entries
    ]
    text = json.dumps(copy, ensure_ascii=False, indent=1)
    path = folder / COMPILE_COMMANDS
    try:
        # Neither of these follows a link that the build or a test has made there.
        folder.mkdir()
        with path.open("xb") as file:
            file.write(text.encode(errors="surrogateescape"))
    except FileExistsError as error:
        raise ToolError(
            f"{shown(error.filename)} is there already, but only this command may make "
            "it; let the project use another name"
        ) from error
    except OSError as error:
        raise ToolError(
            f"cannot write {shown(error.filename or path)}: {error.strerror}; make room, "
            "or allow writing there"
        ) from error


def _for_clang(arguments: Sequence[str], refused: Collection[str]) -> list[str]:
    """Return a command of the build as clang-tidy gets it."""
    changed: list[str] = []
    dropped = (_WARNINGS_AS_ERRORS, _NO_WARNINGS)
    together = _together(arguments)
    for words in together:
        if words == _BINARY_HEADER:
            next(together, None)  # the file
        elif words[-1].partition("=")[0] in dropped or words[0] in refused:
            pass
        elif words == ("-pedantic-errors",):
            changed.append("-pedantic")
        else:
            changed += words
    return [*changed, *_SILENT]
