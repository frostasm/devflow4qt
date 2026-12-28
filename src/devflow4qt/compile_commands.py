"""The commands with which a build has compiled its sources, and their copy for clang."""

import functools
import itertools
import json
import os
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
# The text of one that CMake writes, by the end of its path. By this line in it clang takes
# all headers in it for those of the system, in which clang-tidy shows no finding.
_PRECOMPILED: Final = re.compile(r"/CMakeFiles/[^/]+\.dir/cmake_pch[^/]*\.hx{0,2}\Z")
_SYSTEM_HEADER: Final = re.compile(
    rb"^#pragma (?:GCC|clang) system_header$", re.MULTILINE
)
_SYSTEM_FOLDER: Final = "-isystem"
# A line that includes a file by its path from the folder of the file with the line.
_RELATIVE_INCLUDE: Final = re.compile(rb'^#include "([^/\n"][^\n"]*)"$', re.MULTILINE)
# A line with the number 3 behind it marks what follows as code of the system.
_OF_THE_SYSTEM: Final = rb'# 1 "others" 3\n\g<0>\n# 1 "ours"'
# Options that let the compiler write a file, or that change what `-M` writes.
_WRITING: Final = ("-c", "-M", "-MM", "-MD", "-MMD", "-MP", "-MG", "-ftime-trace")
# These take a file or a name as the next argument; all but the last two also joined.
_WRITING_TO: Final = (
    *("-o", "-MF", "-MT", "-MQ", "-MJ"),
    *("-serialize-diagnostics", "--serialize-diagnostics"),
)
# The beginnings of more of them, with their value in the same argument.
_WRITING_JOINED: Final = (
    *_WRITING_TO,
    *("-Wp,-M", "-ftime-trace=", "-fdiagnostics-format="),
)
_PEDANTIC_ERRORS: Final = "-pedantic-errors"
# What CMake writes for a unity build, by the end of its path, and a line in it.
_UNITY: Final = re.compile(r"/CMakeFiles/[^/]+\.dir/Unity/unity_[^/]*\Z")
_INCLUDED: Final = re.compile(r'^#include "(.+)"$', re.MULTILINE)
# The file of a module of C++20 for clang and for GCC, at the end of a name or among the
# options that the scan of a source has written into a file beside its object.
MODULE_FILE: Final = re.compile(r"\.(?:pcm|gcm)(?=[\"\s]|\Z)")
# The argument by which a command names this file for clang and for GCC.
_NAMES_THE_SCAN: Final = re.compile(r"(?:@|-fmodule-mapper=).*\.modmap\Z")
_OF_THE_SCAN: Final = ".modmap"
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
        object: The object file. It is there unless `read_entries()` was asked for every
            entry.
    """

    file: Path
    folder: Path
    arguments: tuple[str, ...]
    object: Path


def read_entries(build: Path, *, only_compiled: bool = True) -> list[Entry]:
    """Return how the sources of a build are compiled.

    Args:
        build: The build folder.
        only_compiled: Whether only an entry whose object file is there counts. What was
            never compiled may need headers that have not been made either.

    Returns:
        An entry for each object file that a command names.

    Raises:
        ToolError: CMake has written no commands, or they cannot be read.
    """
    path = build / COMPILE_COMMANDS
    try:
        written = json.loads(path.read_bytes().decode(errors="surrogateescape"))
        return list(_entries(written, only_compiled=only_compiled))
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


def _entries(written: Any, *, only_compiled: bool) -> Iterator[Entry]:  # noqa: ANN401
    """Yield the object files of a list of commands, as `read_entries()` wants them."""
    for each in written:
        folder, file = Path(each["directory"]), each["file"]
        arguments = each.get("arguments") or shlex.split(each["command"])
        for value in _objects(each, arguments):
            if not only_compiled or (folder / value).exists():
                source = real_path(folder / file)
                yield Entry(source, folder, tuple(arguments), folder / value)


def _objects(written: Any, arguments: Sequence[str]) -> list[str]:  # noqa: ANN401
    """Return the object files of one command, as paths from its folder or absolute.

    `output`, which CMake writes from 3.26 on, is the file that the build tool knows. In
    the command itself CMake can escape the name, such as `$$` for a `$`.
    """
    if "output" in written:
        return [written["output"]]
    return [
        value for option, value in itertools.pairwise(arguments) if option == _OBJECT
    ]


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


def uses_module(entry: Entry) -> bool:
    """Whether a source is a module of C++20 or imports one, by the scan of its build.

    What the source needs has to be made before. A scan that the command does not name is
    one of an earlier run.
    """
    if not any(map(_NAMES_THE_SCAN.match, entry.arguments)):
        return False
    try:
        options = Path(f"{entry.object}{_OF_THE_SCAN}").read_bytes()
    except FileNotFoundError:
        return False
    return MODULE_FILE.search(os.fsdecode(options)) is not None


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
    and no binary form of a precompiled header. Its text is there once more beside the
    commands, so that findings in its headers are shown, with the files that it names by a
    path from its own place.

    Args:
        entries: The commands of the sources that clang-tidy will look at.
        refused: The options that clang refuses.
        folder: Where `compile_commands.json` is written. This makes the folder.

    Raises:
        ToolError: Something is there already, or it cannot be written, or a precompiled
            header cannot be read.
    """
    headers: dict[bytes, str] = {}
    copy = [
        {
            "directory": str(entry.folder),
            "file": str(entry.file),
            "arguments": [
                _open_header(each, entry.arguments, folder, headers)
                for each in _for_clang(entry.arguments, refused)
            ],
            "output": str(entry.object),
        }
        for entry in entries
    ]
    text = json.dumps(copy, ensure_ascii=False, indent=1)
    files = {COMPILE_COMMANDS: text.encode(errors="surrogateescape")}
    files |= {name: content for content, name in headers.items()}
    path = folder
    try:
        # Neither of these follows a link that the build or a test has made there.
        folder.mkdir()
        for name, content in files.items():
            path = folder / name
            with path.open("xb") as file:
                file.write(content)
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
        elif words == (_PEDANTIC_ERRORS,):
            changed.append("-pedantic")
        else:
            changed += words
    return [*changed, *_SILENT]


def _open_header(
    argument: str, command: Sequence[str], folder: Path, headers: dict[bytes, str]
) -> str:
    """Return an argument for clang-tidy, which sees the headers in a precompiled one.

    Args:
        argument: One of the command. Only the path of a text that CMake has written for a
            precompiled header becomes that of a copy.
        command: The whole command of the build.
        folder: Where the copies will be.
        headers: The name of each copy by its content, to which this adds a new one.
    """
    if not _PRECOMPILED.search(argument):
        return argument
    path = Path(argument)
    try:
        text, count = _SYSTEM_HEADER.subn(b"", path.read_bytes())
    except FileNotFoundError:
        return argument
    except OSError as error:
        raise unreadable(error) from error
    if not count:
        return argument
    text = _RELATIVE_INCLUDE.sub(functools.partial(_from_place_of, path), text)
    for option, value in itertools.pairwise(command):
        if option == _SYSTEM_FOLDER:
            named = rb'^#include "' + re.escape(os.fsencode(value)) + rb'/.*"$'
            text = re.sub(named, _OF_THE_SYSTEM, text, flags=re.MULTILINE)
    return str(folder / headers.setdefault(text, f"{len(headers)}-{path.name}"))


def _from_place_of(file: Path, found: re.Match[bytes]) -> bytes:
    """Return a line of a precompiled header as its copy has it.

    The compiler looks first beside the file for what such a line names, and the copy is in
    another folder.
    """
    path = file.parent / os.fsdecode(found[1])
    return b'#include "%s"' % os.fsencode(path) if path.is_file() else found[0]


def for_question(arguments: Sequence[str]) -> list[str]:
    """Return a command of the build for a question to its own compiler.

    It writes no file, no warning is an error, and no binary form of a precompiled header
    is named, which need not be there.
    """
    kept: list[str] = []
    together = _together(arguments)
    for words in together:
        option = words[0]
        if words == _BINARY_HEADER or option in _WRITING_TO:
            next(together, None)  # the file or the name
            continue
        is_error = words[-1].partition("=")[0] in (
            _WARNINGS_AS_ERRORS,
            _PEDANTIC_ERRORS,
        )
        if not (is_error or option in _WRITING or option.startswith(_WRITING_JOINED)):
            kept += words
    return kept
