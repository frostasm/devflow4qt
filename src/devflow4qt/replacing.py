"""Read a source file of the user, and replace it as a whole."""

import contextlib
import errno
import os
import stat
import tempfile
from collections.abc import Collection, Mapping
from dataclasses import dataclass
from operator import attrgetter
from pathlib import Path
from typing import Final

from devflow4qt.output import COMMAND

# The beginning of the name of a new file, which a killed run can leave: no name of a
# source.
_NEW: Final = f".{COMMAND}-"
_ROOT: Final = 0
_ANYBODY_WRITES: Final = stat.S_IWUSR | stat.S_IWGRP | stat.S_IWOTH
# What is another one after a change of a file. The time of its status tells a change of its
# content, its rights, its access list and its names, also one that was taken back. Not
# every file system has such a time, so the others count too. For the content they are only
# the quick look: see `_last_look()`.
_state: Final = attrgetter("st_dev", "st_ino", "st_size", "st_mtime_ns", "st_ctime_ns")
_CHANGED: Final = "it has changed meanwhile; run the command again"


@dataclass(frozen=True, slots=True)
class Original:
    """A file as it was before a formatter looked at it.

    Attributes:
        path: Its absolute path; the last part is no link.
        content: Its bytes. The result of a formatter belongs to exactly these.
        status: That of the open file, asked before its content was read, so a change
            since then can be seen.
    """

    path: Path
    content: bytes
    status: os.stat_result


def read(path: Path) -> Original:
    """Read a file before a formatter sees it.

    Args:
        path: Its absolute path, which had no link in it when the file was chosen.

    Raises:
        OSError: It cannot be read, it is no regular file any more, or there is a link in
            its path now, which could lead out of the project.
    """
    with open(path, "rb", opener=_at_once_and_without_links) as file:
        status = os.fstat(file.fileno())
        if not stat.S_ISREG(status.st_mode):
            raise OSError(errno.EINVAL, "it is no regular file")
        if os.path.realpath(path.parent) != str(path.parent):
            raise OSError(errno.ELOOP, "its folder is behind a link now")
        return Original(path, file.read(), status)


def _at_once_and_without_links(path: str, flags: int) -> int:
    """Open a file; a pipe with its name would wait for somebody who writes into it."""
    return os.open(path, flags | os.O_NOFOLLOW | os.O_NONBLOCK)


def why_not(original: Original) -> str | None:
    """Return why a file cannot be replaced, as far as a dry run can see it.

    Args:
        original: The file as the formatter has seen it.

    Returns:
        The reason for a message, or None when nothing is in the way.
    """
    path, status = original.path, original.status
    groups = {os.getegid(), *os.getgroups()}
    reason = change_of(original) or _cannot_give(status, os.geteuid(), groups)
    if reason:
        return reason
    # The system lets root write everything, but who takes the right away means it.
    if not status.st_mode & _ANYBODY_WRITES or not os.access(path, os.W_OK):
        return "it is write-protected"
    if status.st_nlink > 1:
        return (
            "it has a second name, a hard link, that would keep the old content; "
            "make one of them a copy"
        )
    if not os.access(path.parent, os.W_OK):
        return "no new file can be made in its folder; allow writing there"
    return None


def change_of(original: Original) -> str | None:
    """Return what has happened to a file since it was read; None when nothing has."""
    try:
        now = os.lstat(original.path)
    except OSError as error:
        return f"it cannot be found any more: {error.strerror}"
    return None if _state(now) == _state(original.status) else _CHANGED


def _last_look(original: Original) -> str | None:
    """Do what `change_of()` does, and compare the content too.

    Two writes in a row can have the same time, and a program that has the file in its
    memory can change it without a new one.
    """
    if change := change_of(original):
        return change
    if not _has(original.path, original.content):
        return _CHANGED
    return change_of(original)  # reading has taken a while


def _cannot_give(
    status: os.stat_result, user: int, groups: Collection[int]
) -> str | None:
    """Return why a new file cannot have the owner and the group of an old one.

    Args:
        status: That of the old file.
        user: Who makes the new file.
        groups: The groups of this user.
    """
    if user == _ROOT:
        return None
    if status.st_uid != user:
        return "it belongs to another user; change its owner with chown"
    if status.st_gid not in groups:
        return "it belongs to a group that you are not in; change its group with chgrp"
    return None


def replace(original: Original, content: bytes) -> str | None:
    """Give a file a new content as a whole, unless something is in the way.

    Whenever it is killed, the file has its old or its new content. An editor that saves it
    in the very moment of the replacement is not noticed.

    Args:
        original: The file as the formatter has seen it.
        content: Its new content, which is another one.

    Returns:
        Why the file has stayed as it is, such as a reason of `why_not()`, or somebody has
        changed it meanwhile; None when it has the new content, whoever has written it.
    """
    reason = why_not(original)
    if reason is None:
        try:
            reason = _put_in_place(original, content)
        except OSError as error:
            reason = (
                "it cannot be replaced by a new file with the same owner, permissions "
                f"and attributes: {error.strerror}"
            )
    return None if reason and _has(original.path, content) else reason


def _put_in_place(original: Original, content: bytes) -> str | None:
    """Write a new file beside the old one, and give it the name of this one.

    Returns:
        What has happened to the old file meanwhile, so that it has stayed.

    Raises:
        OSError: A step has failed, and the old file has stayed.
    """
    path, status = original.path, original.status
    # Only the user can read it until it has the rights of the old one.
    descriptor, name = tempfile.mkstemp(prefix=_NEW, dir=path.parent)
    new = Path(name)
    try:
        with os.fdopen(descriptor, "wb") as file:
            file.write(content)
            file.flush()  # a later write would take rights such as set-user-ID away
            _give_owner(descriptor, status)
            attributes = _attributes(path)
            if change := change_of(original):  # they can be those of another file
                return change
            _give_attributes(new, attributes)
            os.fchmod(descriptor, stat.S_IMODE(status.st_mode))
        # Closed, because some errors come only then. Nothing stands between the last look
        # and the replacement.
        change = _last_look(original)
        if change is None:
            new.replace(path)
        return change
    finally:
        with contextlib.suppress(OSError):  # gone, when it has the name of the old one
            new.unlink()


def _give_owner(new: int, old: os.stat_result) -> None:
    """Give an open file the owner and the group of another one, if it has others."""
    now = os.fstat(new)
    if (now.st_uid, now.st_gid) != (old.st_uid, old.st_gid):
        os.fchown(new, old.st_uid, old.st_gid)


def _give_attributes(new: Path, wanted: Mapping[str, bytes]) -> None:
    """Give a file exactly the extended attributes of the old one.

    An access list is one of them. A new file can have got one from its folder.
    """
    given = _attributes(new)
    for name, value in wanted.items():
        # The system gives some of them, such as a label, that a user may not set.
        if given.get(name) != value:
            os.setxattr(new, name, value, follow_symlinks=False)
    for name in given.keys() - wanted.keys():
        os.removexattr(new, name, follow_symlinks=False)


def _attributes(path: Path) -> dict[str, bytes]:
    """Return the extended attributes of a file; none where the file system has none."""
    if not hasattr(os, "listxattr"):
        return {}  # Python does not know them on macOS, where they get lost
    try:
        names = os.listxattr(path, follow_symlinks=False)
    except OSError as error:
        if error.errno == errno.ENOTSUP:
            return {}
        raise
    return {name: os.getxattr(path, name, follow_symlinks=False) for name in names}


def _has(path: Path, content: bytes) -> bool:
    """Whether a file has a content; False when it is no file or cannot be read."""
    try:
        return read(path).content == content
    except OSError:
        return False
