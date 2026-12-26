"""Whom a build folder belongs to, what is in it, its record, and its lock."""

import contextlib
import fcntl
import os
import re
from collections.abc import Generator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from enum import Enum, auto
from pathlib import Path
from typing import Final, NoReturn

from devflow4qt.cmake import CACHE, is_generated, read_cache
from devflow4qt.output import Output, Status, ToolError, shown, unreadable
from devflow4qt.qt import Qt

RECORD: Final = "devflow4qt-info.txt"
# It takes the place of the record when it is complete.
_NEW_RECORD: Final = f"{RECORD}.new"
_HOME_VARIABLE: Final = "CMAKE_HOME_DIRECTORY"
_PLACE_VARIABLE: Final = "CMAKE_CACHEFILE_DIR"
_BUILDS: Final = "build"
# The folders below build/ that the tool keeps for itself (docs/project-interface.md).
_RESERVED: Final = ("check", "install", "pre-push")

# The names and words of the lines of a record.
_PROJECT: Final = "project"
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


class Owner(Enum):
    """Whom a build folder belongs to, as seen from a project."""

    OURS = auto()
    UNUSED = auto()  # not there, empty, or build/ with only builds of this project
    MOVED = auto()  # made at another place, so CMake refuses it
    OTHER_PROJECT = auto()
    NOBODY = auto()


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
    """

    project: Path
    accepted: bool
    qt: Qt | None = None
    qt_path: str = ""
    defines: tuple[str, ...] = ()
    cache_time: int = 0


class Content(Enum):
    """What is in a build folder that the tool may use.

    `NEW` and `TRIED` are new folders: a record of failed runs counts for both.
    """

    NEW = auto()  # no cache
    ACCEPTED = auto()
    ACCEPTED_WITHOUT_CACHE = auto()
    TRIED = auto()  # the cache that a failed run of the tool has left
    PLAIN = auto()  # plain CMake has made it
    PLAIN_FAILED = auto()  # plain CMake has failed, or the tool was killed


def find_content(
    folder: Path, cache: Mapping[str, str], record: Record | None
) -> Content:
    """Tell what is in a build folder.

    Args:
        folder: The build folder.
        cache: The values of its cache, as `read_cache` returns them.
        record: Its record.

    Returns:
        The first row of the table of the design that fits.
    """
    if record and record.accepted:
        return Content.ACCEPTED if cache else Content.ACCEPTED_WITHOUT_CACHE
    if not cache:
        return Content.NEW
    if record and record.cache_time == (folder / CACHE).stat().st_mtime_ns:
        return Content.TRIED
    return Content.PLAIN if is_generated(folder) else Content.PLAIN_FAILED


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
    return Record(
        project=Path(project),
        accepted=state == _ACCEPTED,
        qt=None if qt == _NO_QT else Qt(Path(qt), values.get(_QT_VERSION, "")),
        qt_path=values.get(_QT_PATH, ""),
        defines=tuple(defines),
        cache_time=int(time) if time.isdecimal() else 0,
    )


def write_record(folder: Path, record: Record) -> None:
    """Replace the record of a build folder as a whole.

    Args:
        folder: The build folder, which has to be there.
        record: What to write; the folder of its Qt is written with links resolved.

    Raises:
        ToolError: The record cannot be written; the old one stays.
    """
    state = _ACCEPTED if record.accepted else _TRIED
    lines = [(_PROJECT, str(record.project)), (_STATE, state)]
    if record.accepted:
        lines += _qt_lines(record.qt)
    if record.qt_path:
        lines.append((_QT_PATH, record.qt_path))
    lines += [(_DEFINE, define) for define in record.defines]
    if record.cache_time:
        lines.append((_CACHE_TIME, str(record.cache_time)))
    text = "".join(f"{name}: {value.translate(_ESCAPES)}\n" for name, value in lines)
    new = folder / _NEW_RECORD
    try:
        new.write_bytes(text.encode(errors="surrogateescape"))
        new.replace(folder / RECORD)
    except OSError as error:
        raise ToolError(
            f"cannot write {shown(folder / RECORD)}: {error.strerror}; "
            "allow writing into its folder and keep space free on its disk"
        ) from error
    finally:
        # It is gone already when it has replaced the record.
        with contextlib.suppress(OSError):
            new.unlink()


def check_place(folder: Path, project: Path) -> None:
    """Refuse a build folder at a place where the tool never builds.

    Args:
        folder: The build folder.
        project: The folder of the project.

    Raises:
        ToolError: With links resolved, the folder is or holds the folder of the
            project, or is in a folder that the tool keeps for itself.
    """
    place = _real(folder)
    if _real(project).is_relative_to(place):
        raise ToolError(
            f"the build folder {shown(folder)} is or holds the folder of the project; "
            "choose another build folder, such as one below build/",
            Status.WRONG,
        )
    for name in _RESERVED:
        if place.is_relative_to(_real(project / _BUILDS / name)):
            raise ToolError(
                f"the build folder {shown(folder)} is in {_BUILDS}/{name} of the "
                "project, which the tool keeps for itself; choose another build folder",
                Status.WRONG,
            )


def find_owner(
    folder: Path, project: Path, cache: Mapping[str, str], record: Record | None
) -> Owner:
    """Tell whom a build folder belongs to.

    Args:
        folder: The build folder.
        project: The folder of the project.
        cache: The values of the cache of the folder, as `read_cache` returns them.
        record: The record of the folder.

    Returns:
        The owner, with links resolved. The cache says it, and only without a cache
        the record.

    Raises:
        ToolError: The folder, or one below `build/`, cannot be read.
    """
    home = _home(cache, record)
    if home is None:
        try:
            unused = _is_unused(folder, project)
        except OSError as error:
            raise unreadable(error) from error
        return Owner.UNUSED if unused else Owner.NOBODY
    made_at = cache.get(_PLACE_VARIABLE)
    if made_at and _real(made_at) != _real(folder):
        return Owner.MOVED
    return Owner.OURS if _real(home) == _real(project) else Owner.OTHER_PROJECT


@contextmanager
def locked(folder: Path, output: Output) -> Generator[int | None]:
    """Make a build folder when it is not there, and keep other runs out of it.

    The lock lasts until every descriptor of the open folder is closed, so a process
    that gets this one, as the keeper does with `pass_fds`, keeps it too.

    Args:
        folder: The build folder.
        output: Where a notice is printed.

    Yields:
        The open folder with the lock; None on a file system without locks.

    Raises:
        ToolError: Another run has the lock, or the folder cannot be made or opened.
    """
    try:
        folder.mkdir(parents=True, exist_ok=True)
        descriptor = os.open(folder, os.O_RDONLY | os.O_DIRECTORY)
    except OSError as error:
        raise ToolError(
            f"cannot use {shown(folder)} as the build folder: {error.strerror}; "
            "remove what is in its way, or allow reading and writing there",
            Status.WRONG,
        ) from error
    try:
        yield descriptor if _lock(descriptor, folder, output) else None
    finally:
        # No LOCK_UN: it would release the lock for the keeper too.
        os.close(descriptor)


def is_disposable(folder: Path, project: Path) -> bool:
    """Whether a command may be shown that removes this build folder.

    Args:
        folder: The build folder.
        project: The folder of the project.

    Returns:
        Whether the folder is inside of the project, with links resolved, and holds no
        other build folder; False when not all of it can be looked through.
    """
    place, root = _real(folder), _real(project)
    if place == root or not place.is_relative_to(root):
        return False
    try:
        return not _holds_another_build(place)
    except OSError:
        return False


def _lock(descriptor: int, folder: Path, output: Output) -> bool:
    """Try once to lock an open folder; False when its file system has no locks."""
    try:
        fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError as error:
        raise ToolError(
            f"the folder {shown(folder)} is in use by another run; wait for that run "
            "to end, which can need up to half a minute after a build was stopped"
        ) from error
    except OSError as error:
        output.notice(
            f"no lock on {shown(folder)}: {error.strerror}; "
            "do not start a second build in this folder"
        )
        return False
    return True


def _home(cache: Mapping[str, str], record: Record | None) -> Path | None:
    """Return the project that a folder was made for, when the folder says it."""
    if cache:
        home = cache.get(_HOME_VARIABLE)
        return Path(home) if home else None
    return record.project if record else None


def _is_unused(folder: Path, project: Path) -> bool:
    """Whether a folder that names no project can be used all the same."""
    if not folder.exists():
        return True
    if not folder.is_dir():
        return False
    entries = [entry for entry in folder.iterdir() if entry.name != _NEW_RECORD]
    if not entries:
        return True
    return _real(folder) == _real(project / _BUILDS) and all(
        entry.is_dir() and (entry.name in _RESERVED or _holds_only_ours(entry, project))
        for entry in entries
    )


def _holds_only_ours(folder: Path, project: Path) -> bool:
    """Whether a folder is a build of the project, or holds nothing but such ones."""
    home = _home(read_cache(folder), read_record(folder))
    if home is not None:
        return _real(home) == _real(project)
    return all(
        entry.is_dir() and _holds_only_ours(entry, project)
        for entry in folder.iterdir()
    )


def _holds_another_build(folder: Path) -> bool:
    """Whether a folder below holds a build that is no part of the build in `folder`.

    A build can have builds of its own below it, such as those of FetchContent: their
    sources are in its folder, and they have no record.
    """
    own = [folder]
    # A folder that was moved names the old place, and so do the builds below it.
    if made_at := read_cache(folder).get(_PLACE_VARIABLE):
        own.append(_real(made_at))
    for below, _, files in folder.walk(on_error=_raise):
        if below == folder:
            continue
        if RECORD in files:
            return True
        if CACHE in files:
            home = read_cache(below).get(_HOME_VARIABLE)
            if not home or not any(_real(home).is_relative_to(place) for place in own):
                return True
    return False


def _raise(error: OSError) -> NoReturn:
    raise error


def _qt_lines(qt: Qt | None) -> list[tuple[str, str]]:
    if qt is None:
        return [(_QT, _NO_QT)]
    return [(_QT, str(_real(qt.cmake_folder))), (_QT_VERSION, qt.version)]


def _real(path: Path | str) -> Path:
    """Return a path with its links resolved.

    Unlike `Path.resolve()` of Python 3.12, this does not raise for a loop of links.
    """
    return Path(os.path.realpath(path))
