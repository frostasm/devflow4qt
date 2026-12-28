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
from devflow4qt.process import Command, ask
from devflow4qt.qt import real_path
from devflow4qt.record import RECORD, Record, is_leftover, read_record

PLACE_VARIABLE: Final = "CMAKE_CACHEFILE_DIR"  # where the cache was configured
BUILDS: Final = "build"  # the folder of a project for its build folders
PRESETS: Final = "CMakePresets.json"
# The folders below build/ that the tool keeps for itself (docs/project-interface.md).
RESERVED: Final = ("check", "install", "pre-push")
_CMAKE_FILES: Final = "CMakeFiles"
# The folders of a build in which CMake makes builds of its own: those of FetchContent
# and of try_compile.
_OWN_BUILDS: Final = ("_deps", _CMAKE_FILES)
REPOSITORY: Final = ".git"  # a folder, or a file in a worktree and a submodule
# The variables by which git tells its hooks another repository than that of a folder.
HOOK_VARIABLES: Final = (
    "GIT_DIR",
    "GIT_WORK_TREE",
    "GIT_INDEX_FILE",
    "GIT_COMMON_DIR",
    "GIT_PREFIX",
)
# The variables of the caller that do not count for the hook for a push, also not for the
# git that a build of the project starts. All of `git rev-parse --local-env-vars` from git
# 2.43 to 2.56 are here but the two for settings, GIT_CONFIG_PARAMETERS and
# GIT_CONFIG_COUNT: git keeps them itself when it enters another repository, and a CI sets
# `safe.directory` with them. The last three change what git answers.
LOCAL_TO_GIT: Final = (
    *HOOK_VARIABLES,
    "GIT_ALTERNATE_OBJECT_DIRECTORIES",
    "GIT_CONFIG",
    "GIT_GRAFT_FILE",
    "GIT_IMPLICIT_WORK_TREE",
    "GIT_NO_REPLACE_OBJECTS",
    "GIT_OBJECT_DIRECTORY",
    "GIT_REPLACE_REF_BASE",
    "GIT_SHALLOW_FILE",
    "GIT_DIFF_OPTS",
    "GIT_EXTERNAL_DIFF",
    "GIT_NAMESPACE",
)
# What every question to git about files begins with. Git starts no program that the
# setting `core.fsmonitor` can name, and takes no name for a pattern: unlike `:(literal)`,
# this option also wins over `GIT_LITERAL_PATHSPECS` of the caller. A replacement of
# `git replace` is only in this clone, so git is asked about the objects themselves.
GIT_OPTIONS: Final = (
    *("-c", "core.fsmonitor=false"),
    *("--literal-pathspecs", "--no-replace-objects"),
)
# The variables of the caller that such a question does not get: those of a hook, and
# those that git refuses beside `--literal-pathspecs`.
NOT_FOR_GIT: Final = (
    *HOOK_VARIABLES,
    "GIT_GLOB_PATHSPECS",
    "GIT_ICASE_PATHSPECS",
)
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
    MOVED = auto()  # a build of this project that was made at another place
    OTHER_PROJECT = auto()
    NOBODY = auto()


def check_place(folder: Path, project: Path, *, is_own: bool = False) -> None:
    """Refuse a build folder at a place where the tool never builds.

    Args:
        folder: The build folder.
        project: The folder of the project.
        is_own: Whether the command itself has chosen this place below `build/`. Then it
            can be in a folder that the tool keeps for itself, but a link below `build/`
            may not lead it elsewhere.

    Raises:
        ToolError: With links resolved, the folder is or holds the folder of the
            project, or is in a folder that the tool keeps for itself; or there is such
            a link.
    """
    place = real_path(folder)
    if is_own:
        builds = project / BUILDS
        if place != real_path(builds) / folder.relative_to(builds):
            link = next(
                (p for p in (folder, *folder.parents) if p.is_symlink()), folder
            )
            raise ToolError(
                f"{shown(link)} is a link, but a build of this command needs a folder "
                "of its own there; remove the link",
                Status.WRONG,
            )
    if real_path(project).is_relative_to(place):
        raise ToolError(
            f"the build folder {shown(folder)} is or holds the folder of the project; "
            "choose another build folder, such as one below build/",
            Status.WRONG,
        )
    for name in () if is_own else RESERVED:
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
        the record. What was made at another place is a build of this project when it
        names this project, or when its place in the project that it names is the same;
        any other one can be a cache that somebody has copied.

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
    is_ours = real_path(home) == real_path(project)
    made_at = place_of(cache, record)
    if made_at and real_path(made_at) != real_path(folder):
        # The old folders can be gone, so their links say nothing.
        same_way = os.path.relpath(made_at, home) == os.path.relpath(folder, project)
        if is_ours or same_way:
            return Owner.MOVED
    return Owner.OURS if is_ours else Owner.OTHER_PROJECT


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
            check_usable(folder)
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
    in_use = (
        f"the folder {shown(folder)} is in use by another run; wait for that run "
        "to end, which can need up to half a minute after a build was stopped"
    )
    try:
        yield descriptor if lock_folder(descriptor, folder, output, in_use) else None
    finally:
        # No LOCK_UN: it would release the lock for the keeper too.
        os.close(descriptor)


def is_disposable(folder: Path, project: Path) -> bool:
    """Whether a command may be shown that removes this build folder.

    Args:
        folder: The build folder.
        project: The folder of the project.

    Returns:
        Whether the folder is inside of the project, with links resolved, looks like a
        build, and holds nothing else: no other build folder, no folder that the tool
        keeps for itself, no repository, no presets and no file that git knows; False in
        doubt, as when not all of it can be looked through.

    Raises:
        Stopped: A signal has asked the tool to stop.
    """
    place, root = real_path(folder), real_path(project)
    if place == root or not place.is_relative_to(root):
        return False
    try:
        return (
            _looks_like_a_build(place)
            and not _holds_a_reserved_folder(place, root)
            and not _holds_more_than_a_build(place)
            and not _may_hold_files_of_git(place)
        )
    except OSError:
        return False


def _open(folder: Path) -> int:
    folder.mkdir(parents=True, exist_ok=True)
    return os.open(folder, os.O_RDONLY | os.O_DIRECTORY)


def check_usable(folder: Path) -> None:
    """Raise the `OSError` of making and opening a folder, but make none."""
    if folder.exists(follow_symlinks=False):
        os.close(_open(folder))  # makes nothing, whatever is there
        return
    above = next(p for p in folder.parents if p.exists(follow_symlinks=False))
    if not above.is_dir():
        raise NotADirectoryError(errno.ENOTDIR, os.strerror(errno.ENOTDIR))
    if not os.access(above, os.W_OK | os.X_OK):
        raise PermissionError(errno.EACCES, os.strerror(errno.EACCES))


def lock_folder(
    descriptor: int,
    folder: Path,
    output: Output,
    in_use: str,
    another: str = "choose another build folder",
) -> bool:
    """Try once to lock an open folder.

    Args:
        descriptor: The number of the open folder.
        folder: Its path, for a message.
        output: Where a notice is printed.
        in_use: The message when another run has the lock.
        another: What helps when no lock can be had there.

    Returns:
        Whether it is locked; False when its file system has no locks.

    Raises:
        ToolError: Another run has the lock, or locking fails.
    """
    try:
        fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError as error:
        raise ToolError(in_use) from error
    except OSError as error:
        if error.errno not in _NO_LOCKS:
            raise ToolError(
                f"cannot lock {shown(folder)}: {error.strerror}; try again, or {another}"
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


def place_of(cache: Mapping[str, str], record: Record | None) -> Path | None:
    """Return where a build folder was made, when it says it itself.

    Args:
        cache: The values of the cache of the folder, as `read_cache` returns them.
        record: The record of the folder; it counts only without a cache.
    """
    if cache:
        place = cache.get(PLACE_VARIABLE)
        return Path(place) if place else None
    return record.folder if record else None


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
        entry.is_dir() and (entry.name in RESERVED or _holds_only_ours(entry, project))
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


def _looks_like_a_build(folder: Path) -> bool:
    return (folder / RECORD).is_file() or (folder / _CMAKE_FILES).is_dir()


def _holds_a_reserved_folder(folder: Path, project: Path) -> bool:
    """Whether a reserved place is in a folder, or is a link to something in it."""
    builds = real_path(project / BUILDS)
    return any(
        place.exists(follow_symlinks=False)
        and (builds.is_relative_to(folder) or real_path(place).is_relative_to(folder))
        for place in (builds / name for name in RESERVED)
    )


def _holds_more_than_a_build(folder: Path) -> bool:
    """Whether a folder holds another build, a repository or presets.

    Conan writes such presets there, and those of the project include them: without them
    CMake cannot read any preset.
    """
    for below, folders, files in folder.walk(on_error=_raise):
        way = below.relative_to(folder).parts
        is_own = bool(way) and way[0] in _OWN_BUILDS
        if not is_own and (REPOSITORY in (*folders, *files) or PRESETS in files):
            return True
        if way and (RECORD in files or (CACHE in files and not is_own)):
            return True
    return False


def _may_hold_files_of_git(folder: Path) -> bool:
    """Whether git knows a file in a folder, or gives no answer."""
    try:
        answers = [ask(question) for question in questions_for_git(folder)]
    except ToolError:
        return True
    return any(answer.returncode != 0 or answer.stdout for answer in answers)


def questions_for_git(folder: Path) -> list[Command]:
    """Return the commands that name the files in a folder that git knows.

    One for each repository around the folder, the nearest first: a repository says nothing
    about the files that only one around it knows. Of a submodule, that one knows only the
    folder. Each has the names from the root of its work tree, with a zero byte behind each.
    That is `folder` of the command, unless `core.worktree` leads elsewhere. When the folder
    is outside of this work tree, git refuses to answer.

    Args:
        folder: The folder, with links resolved.
    """
    question = (*GIT_OPTIONS, "ls-files", "-z", "--", str(folder))
    return [
        # With -C the line can be pasted in any folder.
        Command(("git", "-C", str(root), *question), root, dict.fromkeys(NOT_FOR_GIT))
        for root in (folder, *folder.parents)
        if (root / REPOSITORY).exists()
    ]


def leads_into(path: Path, folder: Path) -> bool:
    """Whether something is there, and is in a folder or reached through it.

    Args:
        path: The path; a value that can be none is not there.
        folder: The folder, with links resolved.
    """
    # Unlike `Path.exists()`, this does not raise for a value that is no path.
    return os.path.exists(path) and any(  # noqa: PTH110
        real_path(way).is_relative_to(folder) for way in (path, *path.parents)
    )


def _raise(error: OSError) -> NoReturn:
    raise error
