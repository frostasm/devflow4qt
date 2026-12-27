"""Whom a build folder belongs to, where it may be, and its lock."""

import errno
import fcntl
import os
from collections.abc import Generator, Mapping
from contextlib import contextmanager
from enum import Enum, auto
from pathlib import Path
from typing import Final, NoReturn

from devflow4qt.cmake import CACHE, HOME_VARIABLE, read_cache
from devflow4qt.output import Output, Status, ToolError, shown, unreadable
from devflow4qt.qt import real_path
from devflow4qt.record import RECORD, Record, is_leftover, read_record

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


class Owner(Enum):
    """Whom a build folder belongs to, as seen from a project."""

    OURS = auto()
    UNUSED = auto()  # not there, empty, or build/ with only builds of this project
    MOVED = auto()  # made at another place, so CMake refuses it
    OTHER_PROJECT = auto()
    NOBODY = auto()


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
    entries = [entry for entry in folder.iterdir() if not is_leftover(entry)]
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
        if not is_leftover(entry)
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
