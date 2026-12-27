"""Whom a build folder belongs to, what is in it, its record, and its lock."""

import contextlib
import errno
import fcntl
import os
import re
import secrets
from collections.abc import Generator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from enum import Enum, auto
from pathlib import Path
from typing import Final, NoReturn

from devflow4qt.cmake import CACHE, HOME_VARIABLE, is_generated, read_cache
from devflow4qt.output import Output, Status, ToolError, shown, unreadable
from devflow4qt.qt import Qt, real_path

RECORD: Final = "devflow4qt-info.txt"
# A new record takes the place of the old one when it is complete. Its name is that of
# the record with random digits behind it; a killed run can leave such a file.
_SUFFIX_BYTES: Final = 8
_LEFTOVER: Final = re.compile(rf"{re.escape(RECORD)}\.[0-9a-f]{{{2 * _SUFFIX_BYTES}}}")
PLACE_VARIABLE: Final = "CMAKE_CACHEFILE_DIR"  # where the cache was configured
BUILDS: Final = "build"  # the folder of a project for its build folders
# The folders below build/ that the tool keeps for itself (docs/project-interface.md).
_RESERVED: Final = ("check", "install", "pre-push")
# The folders of a build in which CMake makes builds of its own: those of FetchContent
# and of try_compile.
_OWN_BUILDS: Final = ("_deps", "CMakeFiles")
# The errors of flock() that say that a file system has no locks.
_NO_LOCKS: Final = (
    errno.ENOLCK,
    errno.ENOTSUP,
    errno.EOPNOTSUPP,
    errno.ENOSYS,
    errno.EINVAL,
)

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
    `PLAIN_FAILED` is configured with the settings of a new folder that its cache lacks.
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
        record: Its record. It counts only when the cache names no other project.

    Returns:
        The first row of the table of the design that fits.

    Raises:
        ToolError: The folder cannot be read, or its cache has gone meanwhile.
    """
    home = cache.get(HOME_VARIABLE)
    if record and home and real_path(home) != real_path(record.project):
        record = None
    if record and record.accepted:
        return Content.ACCEPTED if cache else Content.ACCEPTED_WITHOUT_CACHE
    if not cache:
        return Content.NEW
    if record and record.cache_time and record.cache_time == _cache_time(folder):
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
    _replace(folder / RECORD, text.encode(errors="surrogateescape"))


@contextmanager
def kept_cache(folder: Path) -> Generator[None]:
    """Put the cache of a build folder back when what runs inside raises something.

    One that was changed gets the content of before and a new time. So it is newer than
    what CMake has generated from the other one, and the next build begins with
    configuring, also without the tool.

    Args:
        folder: The build folder. When it has no cache, a new one is removed.

    Raises:
        ToolError: The cache cannot be read, or not be put back; then the new one stays.
    """
    cache = folder / CACHE
    before = _content(cache)
    try:
        yield
    except BaseException:
        if _content(cache) != before:
            if before is None:
                _remove(cache)
            else:
                _replace(cache, before)
        raise


def check_place(folder: Path, project: Path) -> None:
    """Refuse a build folder at a place where the tool never builds.

    Args:
        folder: The build folder.
        project: The folder of the project.

    Raises:
        ToolError: With links resolved, the folder is or holds the folder of the
            project, or is in a folder that the tool keeps for itself.
    """
    place = real_path(folder)
    if real_path(project).is_relative_to(place):
        raise ToolError(
            f"the build folder {shown(folder)} is or holds the folder of the project; "
            "choose another build folder, such as one below build/",
            Status.WRONG,
        )
    for name in _RESERVED:
        if place.is_relative_to(real_path(project / BUILDS / name)):
            raise ToolError(
                f"the build folder {shown(folder)} is in {BUILDS}/{name} of the "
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
    home = home_of(cache, record)
    if home is None:
        try:
            unused = _is_unused(folder, project)
        except OSError as error:
            raise unreadable(error) from error
        return Owner.UNUSED if unused else Owner.NOBODY
    made_at = cache.get(PLACE_VARIABLE)
    if made_at and real_path(made_at) != real_path(folder):
        return Owner.MOVED
    return Owner.OURS if real_path(home) == real_path(project) else Owner.OTHER_PROJECT


@contextmanager
def locked(folder: Path, output: Output) -> Generator[int | None]:
    """Make a build folder when it is not there, and keep other runs out of it.

    A dry run does neither. It only sees whether the folder could be used.

    The lock lasts until every descriptor of the open folder is closed, so a process
    that gets this one, as the keeper does with `pass_fds`, keeps it too.

    Args:
        folder: The build folder.
        output: Where a notice is printed.

    Yields:
        The open folder with the lock; None on a file system without locks, and in a
        dry run.

    Raises:
        ToolError: Another run has the lock, the folder cannot be made or opened, or
            locking it fails.
    """
    try:
        if output.dry_run:
            _check_usable(folder)
        descriptor = None if output.dry_run else _open(folder)
    except OSError as error:
        raise ToolError(
            f"cannot use {shown(folder)} as the build folder: {error.strerror}; "
            "remove what is in its way, or allow reading and writing there",
            Status.WRONG,
        ) from error
    if descriptor is None:
        yield None
        return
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
    place, root = real_path(folder), real_path(project)
    if place == root or not place.is_relative_to(root):
        return False
    try:
        return not _holds_another_build(place)
    except OSError:
        return False


def _open(folder: Path) -> int:
    folder.mkdir(parents=True, exist_ok=True)
    return os.open(folder, os.O_RDONLY | os.O_DIRECTORY)


def _check_usable(folder: Path) -> None:
    """Raise the `OSError` of `_open()`, but make no folder."""
    if folder.exists(follow_symlinks=False):
        os.close(_open(folder))  # makes nothing, whatever is there
        return
    above = next(p for p in folder.parents if p.exists(follow_symlinks=False))
    if not above.is_dir():
        raise NotADirectoryError(errno.ENOTDIR, os.strerror(errno.ENOTDIR))
    if not os.access(above, os.W_OK | os.X_OK):
        raise PermissionError(errno.EACCES, os.strerror(errno.EACCES))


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
        if error.errno not in _NO_LOCKS:
            raise ToolError(
                f"cannot lock {shown(folder)}: {error.strerror}; "
                "try again, or choose another build folder"
            ) from error
        output.notice(
            f"no lock on {shown(folder)}: {error.strerror}; "
            "a second run in this folder would not be noticed, so do not start one"
        )
        return False
    return True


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


def _remove(path: Path) -> None:
    try:
        path.unlink()
    except OSError as error:
        raise ToolError(
            f"cannot remove {shown(path)}: {error.strerror}; "
            "allow writing into its folder"
        ) from error


def _cache_time(folder: Path) -> int:
    """Return `st_mtime_ns` of the cache that has just been read."""
    try:
        return (folder / CACHE).stat().st_mtime_ns
    except OSError as error:
        raise ToolError(
            f"cannot read {shown(folder / CACHE)}: {error.strerror}; "
            "run the command again when nothing else changes the folder"
        ) from error


def home_of(cache: Mapping[str, str], record: Record | None) -> Path | None:
    """Return the project that a folder was made for, when the folder says it.

    Args:
        cache: The values of the cache of the folder, as `read_cache` returns them.
        record: The record of the folder; it counts only without a cache.
    """
    if cache:
        home = cache.get(HOME_VARIABLE)
        return Path(home) if home else None
    return record.project if record else None


def _is_unused(folder: Path, project: Path) -> bool:
    """Whether a folder that names no project can be used all the same."""
    if not folder.exists():
        return True
    if not folder.is_dir():
        return False
    entries = [entry for entry in folder.iterdir() if not _is_leftover(entry)]
    if not entries:
        return True
    return real_path(folder) == real_path(project / BUILDS) and all(
        entry.is_dir() and (entry.name in _RESERVED or _holds_only_ours(entry, project))
        for entry in entries
    )


def _holds_only_ours(folder: Path, project: Path) -> bool:
    """Whether a folder is a build of the project, or holds nothing but such ones."""
    home = home_of(read_cache(folder), read_record(folder))
    if home is not None:
        return real_path(home) == real_path(project)
    return all(
        entry.is_dir() and _holds_only_ours(entry, project)
        for entry in folder.iterdir()
        if not _is_leftover(entry)
    )


def _is_leftover(entry: Path) -> bool:
    """Whether this is a new record that a killed write has left; a link is not."""
    return (
        _LEFTOVER.fullmatch(entry.name) is not None
        and entry.is_file()
        and not entry.is_symlink()
    )


def _holds_another_build(folder: Path) -> bool:
    """Whether a folder below holds a build that is no part of the build in `folder`."""
    for below, _, files in folder.walk(on_error=_raise):
        if below == folder:
            continue
        if RECORD in files:
            return True
        if CACHE in files and below.relative_to(folder).parts[0] not in _OWN_BUILDS:
            return True
    return False


def _raise(error: OSError) -> NoReturn:
    raise error


def _qt_lines(qt: Qt | None) -> list[tuple[str, str]]:
    if qt is None:
        return [(_QT, _NO_QT)]
    return [(_QT, str(real_path(qt.cmake_folder))), (_QT_VERSION, qt.version)]
