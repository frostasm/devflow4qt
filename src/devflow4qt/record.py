"""What the tool writes into a build folder: its record, and a cache put back."""

import contextlib
import os
import re
import secrets
import stat
from collections.abc import Generator
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Final

from devflow4qt.cmake import CACHE
from devflow4qt.output import ToolError, shown, unreadable
from devflow4qt.qt import Qt, real_path

RECORD: Final = "devflow4qt-info.txt"
# A new record takes the place of the old one when it is complete. Its name is that of
# the record with random digits behind it; a killed run can leave such a file.
_SUFFIX_BYTES: Final = 8
_LEFTOVER: Final = re.compile(rf"{re.escape(RECORD)}\.[0-9a-f]{{{2 * _SUFFIX_BYTES}}}")

# The names and words of the lines of a record.
_PROJECT: Final = "project"
_FOLDER: Final = "folder"
_STATE: Final = "state"
_QT: Final = "qt"
_QT_VERSION: Final = "qt-version"
_QT_PATH: Final = "qt-path"
_DEFINE: Final = "define"
_CACHE_TIME: Final = "cache-time"
_ACCEPTED: Final = "accepted"
_TRIED: Final = "tried"
_NO_QT: Final = "none"

# A value stays in its line: a line break and a backslash are written with a backslash.
_ESCAPES: Final = str.maketrans({"\\": "\\\\", "\n": "\\n", "\r": "\\r"})
_ESCAPE: Final = re.compile(r"\\(.)")
_LINE_BREAKS: Final = {"n": "\n", "r": "\r"}


@dataclass(frozen=True)
class Record:
    """What the tool has written down about a build folder.

    Attributes:
        project: The folder of the project.
        accepted: Whether a run has accepted the folder; else a run has only tried.
        qt: The Qt of an accepted folder; None for one that was built without Qt 6.
        qt_path: `--qt-path` as it was written.
        defines: The `-D` of the failed runs.
        cache_time: `st_mtime_ns` of the `CMakeCache.txt` that a failed run of the tool
            has left; 0 when unknown.
        folder: The build folder where the record was written, as that run has named it;
            None when unknown. `write_record` knows it, so a new record has none, and two
            with the same content are equal.
    """

    project: Path
    accepted: bool
    qt: Qt | None = None
    qt_path: str = ""
    defines: tuple[str, ...] = ()
    cache_time: int = 0
    folder: Path | None = field(default=None, compare=False)


def read_record(folder: Path) -> Record | None:
    """Return the record of a build folder.

    Args:
        folder: The build folder.

    Returns:
        The record; None without one, and for one that names no project or no state.

    Raises:
        ToolError: The record cannot be read.
    """
    try:
        data = (folder / RECORD).read_bytes()
    except (FileNotFoundError, NotADirectoryError):
        return None
    except OSError as error:
        raise unreadable(error) from error
    return _record_of(data)


def read_record_in(folder: int, path: Path) -> Record | None:
    """Return the record of an open folder, whatever its path leads to by now.

    Args:
        folder: The number of the open folder.
        path: Its path, for a message.

    Returns:
        As `read_record()`; None too when a link or something else that is no file has the
        name of the record.

    Raises:
        ToolError: The record cannot be read.
    """
    try:
        status = os.stat(RECORD, dir_fd=folder, follow_symlinks=False)
        if not stat.S_ISREG(status.st_mode):
            return None
        number = os.open(RECORD, os.O_RDONLY | os.O_NOFOLLOW, dir_fd=folder)
        with os.fdopen(number, "rb") as file:
            return _record_of(file.read())
    except FileNotFoundError:
        return None
    except OSError as error:
        error.filename = path / RECORD
        raise unreadable(error) from error


def _record_of(data: bytes) -> Record | None:
    """Return what the content of a record says; None as in `read_record()`."""
    values: dict[str, str] = {}
    defines: list[str] = []
    for line in data.decode(errors="surrogateescape").split("\n"):
        name, separator, text = line.partition(": ")
        if not separator:
            continue
        value = _ESCAPE.sub(lambda found: _LINE_BREAKS.get(found[1], found[1]), text)
        if name == _DEFINE:
            defines.append(value)
        else:
            values[name] = value
    project, state = values.get(_PROJECT), values.get(_STATE)
    if not project or state not in (_ACCEPTED, _TRIED):
        return None
    qt = values.get(_QT, _NO_QT)
    time = values.get(_CACHE_TIME, "")
    place = values.get(_FOLDER)
    return Record(
        project=Path(project),
        accepted=state == _ACCEPTED,
        qt=None if qt == _NO_QT else Qt(Path(qt), values.get(_QT_VERSION, "")),
        qt_path=values.get(_QT_PATH, ""),
        defines=tuple(defines),
        cache_time=int(time) if time.isdecimal() else 0,
        folder=Path(place) if place else None,
    )


def write_record(folder: Path, record: Record) -> None:
    """Replace the record of a build folder as a whole.

    Args:
        folder: The build folder, which has to be there.
        record: What to write besides this folder; the folder of its Qt is written with
            links resolved.

    Raises:
        ToolError: The record cannot be written; the old one stays.
    """
    state = _ACCEPTED if record.accepted else _TRIED
    lines = [
        (_PROJECT, str(record.project)),
        (_FOLDER, str(folder)),
        (_STATE, state),
    ]
    if record.accepted:
        lines += _qt_lines(record.qt)
    if record.qt_path:
        lines.append((_QT_PATH, record.qt_path))
    lines += [(_DEFINE, define) for define in record.defines]
    if record.cache_time:
        lines.append((_CACHE_TIME, str(record.cache_time)))
    text = "".join(f"{name}: {value.translate(_ESCAPES)}\n" for name, value in lines)
    _replace(folder / RECORD, text.encode(errors="surrogateescape"))


@contextmanager
def kept_cache(
    folder: Path, after: type[BaseException] = BaseException
) -> Generator[None]:
    """Put the cache of a build folder back when what runs inside raises something.

    One that was changed gets the content of before and a new time. So it is newer than
    what CMake has generated from the other one, and the next build begins with
    configuring, also without the tool.

    Args:
        folder: The build folder. When it has no cache, a new one is removed.
        after: What has to be raised; after everything else the new cache stays.

    Raises:
        ToolError: The cache cannot be read, or not be put back; then the new one stays.
    """
    cache = folder / CACHE
    before = _content(cache)
    try:
        yield
    except after:
        if _content(cache) != before:
            if before is None:
                remove_file(cache)
            else:
                _replace(cache, before)
        raise


def is_leftover(entry: Path | os.DirEntry[str]) -> bool:
    """Whether this is a new record that a killed write has left.

    A link is not, and nobody asks where it leads.
    """
    if _LEFTOVER.fullmatch(entry.name) is None:
        return False
    if isinstance(entry, Path):  # its `is_file()` follows a link before Python 3.13
        return not entry.is_symlink() and entry.is_file()
    return entry.is_file(follow_symlinks=False)


def _content(path: Path) -> bytes | None:
    """Return the content of a file; None when it is not there."""
    try:
        return path.read_bytes()
    except FileNotFoundError:
        return None
    except OSError as error:
        raise unreadable(error) from error


def _replace(path: Path, content: bytes) -> None:
    """Give a file of the tool or of CMake a new content, as a whole or not at all."""
    new = path.with_name(f"{path.name}.{secrets.token_hex(_SUFFIX_BYTES)}")
    try:
        # "x" opens only a file that it has made itself, and follows no link, so no
        # file of the user is written, and only our own one is removed.
        with new.open("xb") as file:
            try:
                file.write(content)
                file.close()  # a full disk can show only here
                new.replace(path)
            finally:
                # It is gone already when it has replaced the old one.
                with contextlib.suppress(OSError):
                    new.unlink()
    except OSError as error:
        raise ToolError(
            f"cannot write {shown(path)}: {error.strerror}; "
            "allow writing into its folder and keep space free on its disk"
        ) from error


def remove_file(path: Path) -> None:
    """Remove a file that a failed run has left in a build folder, if it is there.

    Raises:
        ToolError: It cannot be removed.
    """
    try:
        path.unlink(missing_ok=True)
    except OSError as error:
        raise ToolError(
            f"cannot remove {shown(path)}: {error.strerror}; "
            "allow writing into its folder"
        ) from error


def _qt_lines(qt: Qt | None) -> list[tuple[str, str]]:
    if qt is None:
        return [(_QT, _NO_QT)]
    return [(_QT, str(real_path(qt.cmake_folder))), (_QT_VERSION, qt.version)]
