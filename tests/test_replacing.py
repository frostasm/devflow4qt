"""A source file of the user: why it cannot be replaced, and how it gets a new content."""

import errno
import os
import re
import select
import signal
import stat
import struct
import subprocess
import sys
import threading
from collections.abc import Callable, Generator
from contextlib import contextmanager
from pathlib import Path
from typing import Final

import pytest

from devflow4qt import replacing
from devflow4qt.replacing import (
    Original,
    _cannot_give,
    _give_owner,
    read,
    replace,
    why_not,
)
from tests.processes import LIMIT_S, started, wait_until
from tests.support import not_as_root

OLD: Final = b"int  a ;\r\n\xff"
NEW: Final = b"int a;\r\n\xff"

CHANGED: Final = "it has changed meanwhile; run the command again"
GONE: Final = "it cannot be found any more: No such file or directory"
PROTECTED: Final = "it is write-protected"
LINKED: Final = (
    "it has a second name, a hard link, that would keep the old content; "
    "make one of them a copy"
)
CLOSED_FOLDER: Final = "no new file can be made in its folder; allow writing there"
OTHER_USER: Final = "it belongs to another user; change its owner with chown"
OTHER_GROUP: Final = (
    "it belongs to a group that you are not in; change its group with chgrp"
)


def failed(number: int) -> str:
    """Return the reason that names an error of the system."""
    return (
        "it cannot be replaced by a new file with the same owner, permissions and "
        f"attributes: {os.strerror(number)}"
    )


# The name of a new file that a killed run has left.
LEFT_OVER: Final = re.compile(r"\.devflow4qt-[a-z0-9_]{8}")

ACCESS_LIST: Final = "system.posix_acl_access"
# What a folder gives to each new file in it.
DEFAULT_LIST: Final = "system.posix_acl_default"
ATTRIBUTE: Final = "user.devflow4qt"
READ: Final = 4
READ_AND_WRITE: Final = 6
# One that only root can give, as a label of SELinux often is.
LABEL: Final = "trusted.devflow4qt"


def access_list(rights: int) -> bytes:
    """Return a list that names one more user, here that of the tests, with some rights.

    It has the form of the system. The mode of a file with it is 664, whatever they are.
    """
    nobody = 0xFFFFFFFF
    owner, user, group, mask, others = 0x01, 0x02, 0x04, 0x10, 0x20
    entries = (
        (owner, 6, nobody),
        (user, rights, os.geteuid()),
        (group, 4, nobody),
        (mask, 6, nobody),
        (others, 4, nobody),
    )
    return struct.pack("<I", 2) + b"".join(
        struct.pack("<HHI", *each) for each in entries
    )


def give(path: Path, name: str, value: bytes) -> None:
    """Give a file an attribute, which can be an access list."""
    try:
        os.setxattr(path, name, value)
    except OSError as error:
        if error.errno != errno.ENOTSUP:
            raise
        pytest.skip(f"the file system of the tests has no {name}")


def attributes(path: Path) -> dict[str, bytes]:
    return {
        name: os.getxattr(path, name, follow_symlinks=False)
        for name in os.listxattr(path, follow_symlinks=False)
    }


def names(folder: Path) -> list[str]:
    return sorted(path.name for path in folder.iterdir())


def tree(folder: Path) -> dict[str, object]:
    """Return all that is below a folder, without the new files of the tool.

    The time of the last change of its status tells for a file also that nobody has
    touched its rights, its attributes and its names.
    """
    found: dict[str, object] = {}
    for path in folder.rglob("*"):
        status = path.lstat()
        name = str(path.relative_to(folder))
        if path.is_symlink():
            found[name] = path.readlink()
        elif path.is_dir():
            found[name] = "folder"
        elif path.is_fifo():
            found[name] = "pipe"
        elif not LEFT_OVER.fullmatch(path.name):
            found[name] = (status.st_ino, status.st_ctime_ns, path.read_bytes())
    return found


def left_overs(folder: Path) -> list[Path]:
    """Return the files that are neither sources nor other files of a test."""
    return [path for path in folder.rglob(".*") if not path.is_dir()]


@pytest.fixture
def source(tmp_path: Path) -> Path:
    """A file that is not formatted, in a folder of its own."""
    path = tmp_path / "src" / "a.cpp"
    path.parent.mkdir()
    path.write_bytes(OLD)
    path.chmod(0o664)
    return path


def read_before(path: Path) -> Original:
    """Read a file so long ago that every change from now on has a later time.

    Before Linux 6.13 the clock of a file system goes on only every few milliseconds.
    """
    original = read(path)
    clock = path.parents[1] / "clock"

    def goes_on() -> bool:
        clock.write_bytes(b"")
        return clock.stat().st_ctime_ns > original.status.st_ctime_ns

    wait_until(goes_on, pause_s=0.001)
    clock.unlink()
    return original


# --- Reading


def test_a_change_while_the_file_is_read_is_noticed(
    source: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Its status is asked first, so it is older than what is read."""
    read_before(source)
    fstat = os.fstat

    def and_then_somebody_saves(descriptor: int) -> os.stat_result:
        status = fstat(descriptor)
        source.write_bytes(b"int mine;\n")
        return status

    with monkeypatch.context() as patch:
        patch.setattr(os, "fstat", and_then_somebody_saves)
        original = read(source)
    assert original.content == b"int mine;\n"
    assert replace(original, NEW) == CHANGED
    assert source.read_bytes() == b"int mine;\n"


def test_a_folder_that_has_become_a_link(source: Path, tmp_path: Path) -> None:
    """Such as by a switch of the branch, after the files were chosen."""
    others = tmp_path / "others"
    source.parent.rename(others)
    source.parent.symlink_to(others)
    with pytest.raises(OSError, match="its folder is behind a link now"):
        read(source)


@contextmanager
def nobody_waits_for_a_pipe(path: Path) -> Generator[None]:
    """Fail when the block waits for somebody who writes into a pipe with this name.

    Opening one can wait for ever, also after a request to stop. So somebody comes in the
    end, and the test does not hang.
    """

    def let_it_go_on() -> None:
        os.close(os.open(path, os.O_WRONLY | os.O_NONBLOCK))

    rescue = threading.Timer(LIMIT_S, let_it_go_on)
    rescue.start()
    try:
        yield
        assert rescue.is_alive()
    finally:
        rescue.cancel()


def test_a_pipe_with_the_name_of_a_source(source: Path) -> None:
    source.unlink()
    os.mkfifo(source)
    with (
        nobody_waits_for_a_pipe(source),
        pytest.raises(OSError, match="it is no regular file"),
    ):
        read(source)


# --- Why not


def test_nothing_is_in_the_way(source: Path, tmp_path: Path) -> None:
    before = tree(tmp_path)
    assert why_not(read(source)) is None
    assert tree(tmp_path) == before
    assert left_overs(tmp_path) == []


def protect(mode: int) -> Callable[[Path], None]:
    return lambda path: path.chmod(mode)


def close_the_folder(path: Path) -> None:
    path.parent.chmod(0o555)


def link_twice(path: Path) -> None:
    (path.parents[1] / "second.cpp").hardlink_to(path)


@pytest.mark.parametrize(
    ("prepare", "reason"),
    [
        pytest.param(protect(0o444), PROTECTED, id="nobody may write"),
        pytest.param(protect(0o555), PROTECTED, id="a program that nobody may write"),
        pytest.param(
            protect(0o466), PROTECTED, id="only others may write", marks=not_as_root
        ),
        pytest.param(link_twice, LINKED, id="a second name"),
        pytest.param(
            close_the_folder, CLOSED_FOLDER, id="a closed folder", marks=not_as_root
        ),
    ],
)
def test_why_a_file_cannot_be_replaced(
    prepare: Callable[[Path], None], reason: str, source: Path, tmp_path: Path
) -> None:
    prepare(source)
    before = tree(tmp_path)
    original = read(source)
    try:
        assert why_not(original) == reason
        assert replace(original, NEW) == reason
        assert tree(tmp_path) == before
        assert left_overs(tmp_path) == []
    finally:
        source.parent.chmod(0o755)


@pytest.mark.parametrize("mode", [0o200, 0o020, 0o002], ids=oct)
def test_one_bit_is_enough_to_write(
    mode: int, source: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The system answers root, who may write everything, whatever the mode is."""
    source.chmod(0o444 | mode)
    monkeypatch.setattr(os, "access", lambda *_: True)
    assert why_not(read(source)) is None


def test_a_write_protected_file_stays_for_root_too(
    source: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source.chmod(0o444)
    monkeypatch.setattr(os, "access", lambda *_: True)
    original = read(source)
    assert why_not(original) == PROTECTED
    assert replace(original, NEW) == PROTECTED
    assert source.read_bytes() == OLD


def test_another_owner_is_told_before_the_write_protection(
    source: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """For a file of root in a folder of the user it is the better hint."""
    source.chmod(0o444)
    user = os.geteuid() + 1
    monkeypatch.setattr(os, "geteuid", lambda: user)
    assert why_not(read(source)) == OTHER_USER


def owned_by(user: int, group: int) -> os.stat_result:
    """Return the status of a file of somebody."""
    return os.stat_result((0o100664, 1, 1, 1, user, group, 0, 0, 0, 0))


@pytest.mark.parametrize(
    ("status", "user", "groups", "reason"),
    [
        pytest.param(owned_by(1000, 1000), 1000, {1000}, None, id="mine"),
        pytest.param(owned_by(1000, 27), 1000, {27, 1000}, None, id="one of my groups"),
        pytest.param(owned_by(1001, 1000), 1000, {1000}, OTHER_USER, id="another user"),
        pytest.param(owned_by(0, 0), 1000, {1000}, OTHER_USER, id="of root"),
        pytest.param(owned_by(1000, 0), 1000, {1000}, OTHER_GROUP, id="another group"),
        pytest.param(owned_by(1000, 1001), 0, {0}, None, id="root can give everything"),
    ],
)
def test_whose_files_can_be_replaced(
    status: os.stat_result, user: int, groups: set[int], reason: str | None
) -> None:
    assert _cannot_give(status, user, groups) == reason


@pytest.mark.parametrize(
    ("answers", "reason"),
    [
        pytest.param({"geteuid": os.geteuid() + 1}, OTHER_USER, id="user"),
        pytest.param(
            {"getegid": -1, "getgroups": []}, OTHER_GROUP, id="group", marks=not_as_root
        ),
        pytest.param({"getegid": -1, "getgroups": [os.getegid()]}, None, id="groups"),
        pytest.param({"getgroups": []}, None, id="first group"),
        pytest.param(
            {"geteuid": 0, "getegid": -1, "getgroups": []}, None, id="as root"
        ),
    ],
)
def test_who_runs_the_tool(
    answers: dict[str, object],
    reason: str | None,
    source: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    os.chown(source, -1, os.getegid())  # the folder of the tests can have another group
    for name, answer in answers.items():
        monkeypatch.setattr(os, name, lambda answer=answer: answer)
    original = read(source)
    assert why_not(original) == reason
    assert replace(original, NEW) == reason
    assert source.read_bytes() == (OLD if reason else NEW)


# --- The new content


def test_a_file_gets_its_new_content(source: Path) -> None:
    """Its name leads to another file, so nobody ever sees a part of the content."""
    with source.open("rb") as before:
        assert replace(read(source), NEW) is None
        assert before.read() == OLD
    assert source.read_bytes() == NEW
    assert names(source.parent) == ["a.cpp"]


def test_a_large_file(source: Path) -> None:
    content = os.urandom(3_000_001)
    assert replace(read(source), content) is None
    assert source.read_bytes() == content


def test_any_name(tmp_path: Path) -> None:
    folder = tmp_path / os.fsdecode(b"a\nb\xff")
    path = folder / os.fsdecode(b"-\n\xff .cpp")
    folder.mkdir()
    path.write_bytes(OLD)
    assert replace(read(path), NEW) is None
    assert path.read_bytes() == NEW
    assert list(folder.iterdir()) == [path]


# --- The rights


@pytest.mark.parametrize("mode", [0o751, 0o600, 0o666, 0o4751, 0o2751], ids=oct)
@pytest.mark.parametrize("umask", [0, 0o077], ids=oct)
def test_the_mode_stays(mode: int, umask: int, source: Path) -> None:
    os.chown(source, -1, os.getegid())
    source.chmod(mode)
    before = os.umask(umask)
    try:
        assert replace(read(source), NEW) is None
    finally:
        os.umask(before)
    assert source.read_bytes() == NEW
    assert stat.S_IMODE(source.stat().st_mode) == mode


def test_the_new_file_is_private_until_it_is_complete(
    source: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source.chmod(0o666)
    seen = []
    fchmod = os.fchmod

    def look_first(descriptor: int, mode: int) -> None:
        (new,) = left_overs(source.parent)
        seen.append((stat.S_IMODE(new.stat().st_mode), new.read_bytes()))
        assert LEFT_OVER.fullmatch(new.name)
        fchmod(descriptor, mode)

    monkeypatch.setattr(os, "fchmod", look_first)
    before = os.umask(0)
    try:
        assert replace(read(source), NEW) is None
    finally:
        os.umask(before)
    assert seen == [(0o600, NEW)]
    assert stat.S_IMODE(source.stat().st_mode) == 0o666


def give_second_group(path: Path) -> int:
    """Give a file another group of the user than a new file beside it gets."""
    others = sorted({*os.getgroups()} - {path.stat().st_gid})
    try:
        os.chown(path, -1, others[0])
    except (IndexError, OSError):
        pytest.skip("the user of the tests has no second group")
    return others[0]


def test_the_group_stays(source: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A new file has the first group of the user, and gets that of the old one."""
    group = give_second_group(source)
    source.chmod(0o2660)
    given = []
    fchown = os.fchown

    def note(descriptor: int, user: int, group: int) -> None:
        given.append((user, group))
        fchown(descriptor, user, group)

    monkeypatch.setattr(os, "fchown", note)
    assert replace(read(source), NEW) is None
    after = source.stat()
    assert source.read_bytes() == NEW
    assert (after.st_uid, after.st_gid) == (os.geteuid(), group)
    assert stat.S_IMODE(after.st_mode) == 0o2660
    assert given == [(os.geteuid(), group)]


def test_the_mode_stays_of_a_file_of_another_group(source: Path) -> None:
    """To give a group takes set-user-ID and set-group-ID away, so the mode comes later."""
    group = give_second_group(source)
    source.chmod(0o6771)
    assert replace(read(source), NEW) is None
    after = source.stat()
    assert (after.st_gid, stat.S_IMODE(after.st_mode)) == (group, 0o6771)


def test_the_group_is_given_before_the_access_list(
    source: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Else the list would let the first group of the user read for a moment."""
    group = give_second_group(source)
    give(source, ACCESS_LIST, access_list(READ))
    seen = []
    setxattr = os.setxattr

    def look_first(
        path: Path, name: str, value: bytes, *, follow_symlinks: bool = True
    ) -> None:
        seen.append((name, path.stat().st_gid))
        setxattr(path, name, value, follow_symlinks=follow_symlinks)

    monkeypatch.setattr(os, "setxattr", look_first)
    assert replace(read(source), NEW) is None
    assert seen == [(ACCESS_LIST, group)]


def test_the_list_of_the_folder_is_gone_before_the_mode_is_given(
    source: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The mode would let those whom the list of the folder names write for a moment."""
    give(source.parent, DEFAULT_LIST, access_list(READ_AND_WRITE))
    seen = []
    fchmod = os.fchmod

    def look_first(descriptor: int, mode: int) -> None:
        (new,) = left_overs(source.parent)
        seen.append(attributes(new))
        fchmod(descriptor, mode)

    monkeypatch.setattr(os, "fchmod", look_first)
    assert replace(read(source), NEW) is None
    assert seen == [{}]


@pytest.mark.parametrize(
    ("user", "group", "is_given"), [(0, 0, False), (1, 0, True), (0, 1, True)]
)
def test_only_another_owner_is_given(
    user: int, group: int, is_given: bool, source: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Only root can do it, so a stand-in notes what the system would be asked for."""
    given = []
    monkeypatch.setattr(os, "fchown", lambda *numbers: given.append(numbers))
    with source.open("rb") as file:
        now = os.fstat(file.fileno())
        old = owned_by(now.st_uid + user, now.st_gid + group)
        _give_owner(file.fileno(), old)
        expected = [(file.fileno(), old.st_uid, old.st_gid)]
    assert given == (expected if is_given else [])


def test_an_access_list_and_attributes_stay(source: Path) -> None:
    give(source, ACCESS_LIST, access_list(READ))
    give(source, ATTRIBUTE, b"\xff\0")
    give(source, f"{ATTRIBUTE}.empty", b"")
    before = attributes(source)
    assert replace(read(source), NEW) is None
    assert source.read_bytes() == NEW
    assert attributes(source) == before
    assert before[ACCESS_LIST] == access_list(READ)
    assert stat.S_IMODE(source.stat().st_mode) == 0o664


@pytest.mark.parametrize("has_list", [False, True])
def test_the_access_list_of_the_folder_is_not_added(
    has_list: bool, source: Path
) -> None:
    give(source.parent, DEFAULT_LIST, access_list(READ_AND_WRITE))
    if has_list:
        give(source, ACCESS_LIST, access_list(READ))
    before = attributes(source)
    assert before == ({ACCESS_LIST: access_list(READ)} if has_list else {})
    assert replace(read(source), NEW) is None
    assert source.read_bytes() == NEW
    assert attributes(source) == before
    assert stat.S_IMODE(source.stat().st_mode) == 0o664


def test_a_file_system_without_attributes(
    source: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def refuse(*_: object, **__: object) -> list[str]:
        raise OSError(errno.ENOTSUP, os.strerror(errno.ENOTSUP))

    monkeypatch.setattr(os, "listxattr", refuse)
    source.chmod(0o751)
    assert replace(read(source), NEW) is None
    assert source.read_bytes() == NEW
    assert stat.S_IMODE(source.stat().st_mode) == 0o751


def test_a_system_whose_python_knows_no_attributes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for name in ("listxattr", "getxattr", "setxattr", "removexattr"):
        monkeypatch.delattr(os, name)  # as on macOS
    path = tmp_path / "a.cpp"
    path.write_bytes(b"old")
    path.chmod(0o751)
    assert replace(read(path), b"new") is None
    assert path.read_bytes() == b"new"
    assert stat.S_IMODE(path.stat().st_mode) == 0o751


@pytest.mark.parametrize(
    ("label", "reason"),
    [
        pytest.param(b"old", None, id="the same"),
        pytest.param(b"new", failed(errno.EPERM), id="another one", marks=not_as_root),
    ],
)
def test_an_attribute_that_a_user_cannot_give(
    label: bytes, reason: str | None, source: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The system gives a label to each new file, which most often is that of the old."""
    listxattr, getxattr = os.listxattr, os.getxattr

    def with_label(path: Path, *, follow_symlinks: bool = True) -> list[str]:
        return [*listxattr(path, follow_symlinks=follow_symlinks), LABEL]

    def value_or_label(path: Path, name: str, *, follow_symlinks: bool = True) -> bytes:
        if name != LABEL:
            return getxattr(path, name, follow_symlinks=follow_symlinks)
        return b"old" if path == source else label

    monkeypatch.setattr(os, "listxattr", with_label)
    monkeypatch.setattr(os, "getxattr", value_or_label)
    assert replace(read(source), NEW) == reason
    assert source.read_bytes() == (OLD if reason else NEW)
    assert names(source.parent) == ["a.cpp"]


# --- A file that changes meanwhile


def save(content: bytes) -> Callable[[Path], None]:
    """Return what an editor does that writes into the file."""

    def change(path: Path) -> None:
        path.write_bytes(content)

    return change


def save_and_take_back(path: Path) -> None:
    path.write_bytes(NEW)
    path.write_bytes(OLD)


def give_another_list(path: Path) -> None:
    before = path.stat().st_mode
    give(path, ACCESS_LIST, access_list(READ))
    assert path.stat().st_mode == before


def give_an_attribute(path: Path) -> None:
    give(path, ATTRIBUTE, b"x")


def put_another_file(content: bytes) -> Callable[[Path], None]:
    """Return what an editor does that writes a new file and renames it."""

    def change(path: Path) -> None:
        new = path.with_name("saved")
        new.write_bytes(content)
        new.chmod(0o664)
        new.replace(path)

    return change


def put_a_link(content: bytes) -> Callable[[Path], None]:
    def change(path: Path) -> None:
        target = path.parents[1] / "target.cpp"
        target.write_bytes(content)
        path.unlink()
        path.symlink_to(target)

    return change


def put_a_folder(path: Path) -> None:
    path.unlink()
    path.mkdir()


def put_a_pipe(path: Path) -> None:
    path.unlink()
    os.mkfifo(path)


def rename_the_folder(path: Path) -> None:
    path.parent.rename(path.parents[1] / "renamed")


def exchange_the_folder(path: Path) -> None:
    rename_the_folder(path)
    path.parent.mkdir()
    path.write_bytes(OLD)


def put_a_file_for_the_folder(path: Path) -> None:
    rename_the_folder(path)
    path.parent.write_bytes(b"")


# What can happen to a file, and what the tool says then.
MEANWHILE: Final = [
    pytest.param(save(b"int mine;\n"), CHANGED, id="saved"),
    pytest.param(save(b"x" * len(OLD)), CHANGED, id="saved with the same size"),
    # Only the very new content means that there is nothing to do.
    pytest.param(save(b"x" * len(NEW)), CHANGED, id="saved with the new size"),
    pytest.param(save(NEW + b"int mine;\n"), CHANGED, id="the new content and more"),
    pytest.param(save_and_take_back, CHANGED, id="changed and changed back"),
    pytest.param(protect(0o600), CHANGED, id="another mode"),
    pytest.param(give_another_list, CHANGED, id="another access list, the same mode"),
    pytest.param(give_an_attribute, CHANGED, id="another attribute"),
    pytest.param(link_twice, CHANGED, id="a second name"),
    pytest.param(put_another_file(OLD), CHANGED, id="another file, the same bytes"),
    pytest.param(put_a_link(OLD), CHANGED, id="a link"),
    pytest.param(put_a_link(NEW), CHANGED, id="a link to the new content"),
    pytest.param(put_a_folder, CHANGED, id="a folder"),
    pytest.param(put_a_pipe, CHANGED, id="a pipe"),
    pytest.param(Path.unlink, GONE, id="removed"),
    pytest.param(rename_the_folder, GONE, id="its folder renamed"),
    pytest.param(exchange_the_folder, CHANGED, id="another folder with the same name"),
    pytest.param(
        put_a_file_for_the_folder,
        "it cannot be found any more: Not a directory",
        id="a file for its folder",
    ),
    # Another run, or an editor that formats what it saves: there is nothing to do.
    pytest.param(save(NEW), None, id="the new content"),
    pytest.param(put_another_file(NEW), None, id="another file, the new content"),
]


@pytest.mark.parametrize(("change", "reason"), MEANWHILE)
def test_a_file_that_has_changed_since_it_was_read(
    change: Callable[[Path], None], reason: str | None, source: Path, tmp_path: Path
) -> None:
    original = read_before(source)
    change(source)
    before = tree(tmp_path)
    with nobody_waits_for_a_pipe(source):
        assert replace(original, NEW) == reason
        assert tree(tmp_path) == before
        assert left_overs(tmp_path) == []
        # A dry run does not know the new content.
        assert why_not(original) == (reason or CHANGED)
    assert tree(tmp_path) == before


@contextmanager
def just_before_the_last_look(
    source: Path, monkeypatch: pytest.MonkeyPatch, step: Callable[[Path], None]
) -> Generator[None]:
    """Do something to a file when the new one is complete and has its rights.

    It comes when the tool asks the system for the old file again.
    """
    lstat, fchmod = os.lstat, os.fchmod
    is_complete, is_done = False, False

    def give_rights(descriptor: int, mode: int) -> None:
        nonlocal is_complete
        fchmod(descriptor, mode)
        is_complete = True

    def look(path: Path) -> os.stat_result:
        nonlocal is_done
        if is_complete and not is_done and path == source:
            is_done = True
            step(source)
        return lstat(path)

    with monkeypatch.context() as patch:
        patch.setattr(os, "fchmod", give_rights)
        patch.setattr(os, "lstat", look)
        yield
    assert is_done


@pytest.mark.parametrize(("change", "reason"), MEANWHILE)
def test_a_file_that_changes_at_the_last_moment(
    change: Callable[[Path], None],
    reason: str | None,
    source: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    before: dict[str, object] = {}

    def change_it(path: Path) -> None:
        change(path)
        before.update(tree(tmp_path))

    original = read_before(source)
    with (
        just_before_the_last_look(source, monkeypatch, change_it),
        nobody_waits_for_a_pipe(source),
    ):
        assert replace(original, NEW) == reason
    assert tree(tmp_path) == before
    # The tool looks for its new file where it has made it, and finds no renamed folder.
    has_moved = (tmp_path / "renamed").exists()
    assert [path.parent for path in left_overs(tmp_path)] == (
        [tmp_path / "renamed"] if has_moved else []
    )


def test_a_file_that_is_saved_while_the_new_one_is_written(
    source: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The last look comes when the new file is complete."""
    fchmod = os.fchmod

    def and_somebody_saves(descriptor: int, mode: int) -> None:
        source.write_bytes(b"int mine;\n")
        fchmod(descriptor, mode)

    original = read_before(source)
    monkeypatch.setattr(os, "fchmod", and_somebody_saves)
    assert replace(original, NEW) == CHANGED
    assert source.read_bytes() == b"int mine;\n"
    assert names(source.parent) == ["a.cpp"]


def test_a_file_that_was_moved_away_and_linked(
    source: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Not every file system has a time of the status: then only the link itself tells."""
    original = read(source)
    moved = source.parents[1] / "moved.cpp"
    source.rename(moved)
    source.symlink_to(moved)

    def with_the_old_time(
        look: Callable[..., os.stat_result],
    ) -> Callable[..., os.stat_result]:
        def answer(path: Path, **options: bool) -> os.stat_result:
            old = original.status.st_ctime_ns
            return with_number(look(path, **options), "st_ctime_ns", old)

        return answer

    with monkeypatch.context() as patch:
        patch.setattr(os, "stat", with_the_old_time(os.stat))
        patch.setattr(os, "lstat", with_the_old_time(os.lstat))
        assert replace(original, NEW) == CHANGED
    assert source.is_symlink()
    assert moved.read_bytes() == OLD


def test_a_change_that_the_status_does_not_tell(
    source: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Two writes can have the same time, and one into a mapped file need not have one."""
    original = read(source)
    mine = b"x" * len(OLD)
    source.write_bytes(mine)
    monkeypatch.setattr(os, "lstat", lambda _: original.status)
    assert why_not(original) == CHANGED
    assert replace(original, NEW) == CHANGED
    assert source.read_bytes() == mine
    assert names(source.parent) == ["a.cpp"]


def test_the_attributes_of_another_file_are_not_given(
    source: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Else its access list could open the content of the first one to somebody."""
    source.chmod(0o600)
    original = read_before(source)
    put_another_file(b"int mine;\n")(source)
    give(source, ACCESS_LIST, access_list(READ))
    given = []
    monkeypatch.setattr(os, "setxattr", lambda *arguments, **_: given.append(arguments))
    # It came after the first look.
    monkeypatch.setattr(replacing, "why_not", lambda _: None)
    assert replace(original, NEW) == CHANGED
    assert given == []
    assert source.read_bytes() == b"int mine;\n"


def with_another(status: os.stat_result, name: str) -> os.stat_result:
    """Return the status of a file in which only one number is another."""
    return with_number(status, name, getattr(status, name) + 1)


def with_number(status: os.stat_result, name: str, number: int) -> os.stat_result:
    """Return the status of a file with a given value for one of its numbers."""
    visible = ("mode", "ino", "dev", "nlink", "uid", "gid", "size", "atime", "mtime")
    fields = {
        field: getattr(status, field)
        for field in (
            *(f"st_{field}" for field in (*visible, "ctime")),
            *("st_atime_ns", "st_mtime_ns", "st_ctime_ns"),
        )
    }
    assert name in fields
    fields[name] = number
    return os.stat_result(
        [fields[f"st_{field}"] for field in (*visible, "ctime")], fields
    )


@pytest.mark.parametrize(
    ("name", "is_change"),
    [
        ("st_dev", True),
        ("st_ino", True),
        ("st_size", True),
        ("st_mtime_ns", True),
        ("st_ctime_ns", True),
        ("st_atime_ns", False),  # to read a file changes nothing
    ],
)
def test_what_tells_a_change(name: str, is_change: bool, source: Path) -> None:
    """Not every file system changes all of these numbers with every write."""
    original = read(source)
    other = Original(source, original.content, with_another(original.status, name))
    assert why_not(other) == (CHANGED if is_change else None)


# --- What fails


@pytest.mark.parametrize(
    "step",
    ["listxattr", "getxattr", "setxattr", "removexattr", "fchmod", "replace"],
)
def test_a_step_that_fails(
    step: str, source: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    give(source, ATTRIBUTE, b"x")
    # A new file gets a list from its folder, so there is something to remove too.
    give(source.parent, DEFAULT_LIST, access_list(READ))
    before = tree(tmp_path)

    def fail(*_: object, **__: object) -> None:
        raise OSError(errno.EIO, os.strerror(errno.EIO))

    with monkeypatch.context() as patch:
        patch.setattr(os, step, fail)
        assert replace(read(source), NEW) == failed(errno.EIO)
    assert tree(tmp_path) == before
    assert left_overs(tmp_path) == []


def test_an_owner_that_cannot_be_given(
    source: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """In a container, root can meet a file of a user whom it does not know."""
    before = tree(tmp_path)
    fstat = os.fstat

    def of_somebody_else(descriptor: int) -> os.stat_result:
        return with_another(fstat(descriptor), "st_uid")

    def refuse(*_: object) -> None:
        raise OSError(errno.EINVAL, os.strerror(errno.EINVAL))

    original = read(source)
    with monkeypatch.context() as patch:
        patch.setattr(os, "fstat", of_somebody_else)
        patch.setattr(os, "fchown", refuse)
        assert replace(original, NEW) == failed(errno.EINVAL)
    assert tree(tmp_path) == before
    assert left_overs(tmp_path) == []


def test_an_error_that_only_closing_shows(
    source: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A network drive can say only then that it has not taken the content."""
    before = tree(tmp_path)
    monkeypatch.setattr(os, "fchmod", lambda descriptor, _: os.close(descriptor))
    assert replace(read(source), NEW) == failed(errno.EBADF)
    assert tree(tmp_path) == before
    assert left_overs(tmp_path) == []


@not_as_root
def test_a_folder_that_only_the_system_calls_closed(
    source: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(os, "access", lambda *_: True)
    source.parent.chmod(0o555)
    try:
        before = tree(tmp_path)
        assert replace(read(source), NEW) == failed(errno.EACCES)
        assert tree(tmp_path) == before
        assert left_overs(tmp_path) == []
    finally:
        source.parent.chmod(0o755)


@not_as_root
def test_a_folder_that_is_closed_at_the_last_moment(
    source: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Then nobody can remove the new file, and the reason is still told."""
    try:
        with just_before_the_last_look(source, monkeypatch, close_the_folder):
            assert replace(read(source), NEW) == failed(errno.EACCES)
        assert source.read_bytes() == OLD
        assert len(left_overs(source.parent)) == 1
    finally:
        source.parent.chmod(0o755)


@pytest.mark.parametrize("step", ["listxattr", "fchmod", "replace"])
def test_nothing_is_left_of_a_run_that_breaks_off(
    step: str, source: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    before = tree(tmp_path)

    def break_off(*_: object, **__: object) -> None:
        raise KeyboardInterrupt

    with monkeypatch.context() as patch:
        patch.setattr(os, step, break_off)
        with pytest.raises(KeyboardInterrupt):
            replace(read(source), NEW)
    assert tree(tmp_path) == before
    assert left_overs(tmp_path) == []


# Its first write takes only a part of the content, as on a disk that gets full. The limit
# does not hold for what coverage writes when the process ends.
WITH_A_LIMIT: Final = """
import resource
import sys
from pathlib import Path

from devflow4qt.replacing import read, replace

path, limit, size = Path(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3])
original = read(path)
before = resource.getrlimit(resource.RLIMIT_FSIZE)
resource.setrlimit(resource.RLIMIT_FSIZE, (limit, before[1]))
reason = replace(original, b"x" * size)
resource.setrlimit(resource.RLIMIT_FSIZE, before)
print(reason)
"""


@pytest.mark.parametrize(
    ("size", "reason"),
    [
        pytest.param(1000, None, id="enough room"),
        pytest.param(1001, failed(errno.EFBIG), id="a small file"),
        pytest.param(5_000_000, failed(errno.EFBIG), id="a large file"),
    ],
)
def test_no_room(size: int, reason: str | None, source: Path) -> None:
    run = subprocess.run(
        [sys.executable, "-c", WITH_A_LIMIT, str(source), "1000", str(size)],
        capture_output=True,
        text=True,
        check=True,
    )
    assert run.stdout == f"{reason}\n"
    assert source.read_bytes() == (OLD if reason else b"x" * size)
    assert names(source.parent) == ["a.cpp"]


# --- Killed

# Ends itself just before or after a function of the system.
KILLED_AT: Final = """
import os
import signal
import sys
from pathlib import Path

from devflow4qt.replacing import read, replace

path, moment, name, content = Path(sys.argv[1]), *sys.argv[2:]
original = read(path)
real = getattr(os, name)


def killed(*arguments, **options):
    if moment == "after":
        real(*arguments, **options)
    os.kill(os.getpid(), signal.SIGKILL)


setattr(os, name, killed)
replace(original, os.fsencode(content))
"""


@pytest.mark.parametrize(
    ("moment", "step", "is_replaced"),
    [
        ("before", "listxattr", False),
        ("before", "fchmod", False),
        ("after", "fchmod", False),
        ("before", "replace", False),
        ("after", "replace", True),
    ],
)
def test_killed_at_a_step(
    moment: str, step: str, is_replaced: bool, source: Path
) -> None:
    script = [sys.executable, "-c", KILLED_AT]
    run = subprocess.run(
        [*script, str(source), moment, step, os.fsdecode(NEW)], check=False
    )
    assert run.returncode == -signal.SIGKILL
    assert source.read_bytes() == (NEW if is_replaced else OLD)
    beside = [path.name for path in source.parent.iterdir() if path != source]
    assert len(beside) == (0 if is_replaced else 1)
    assert all(LEFT_OVER.fullmatch(name) for name in beside)


# Reads after how many seconds it has to kill a process of its own that replaces files, and
# says how this one has ended. With CERTAIN in the place of a number, the process stops when
# it has made its first temporary file, and is killed then.
KILLED_OFTEN: Final = """
import os
import signal
import sys
import tempfile
import time
from itertools import cycle, islice
from pathlib import Path

from devflow4qt.replacing import read, replace

size, files = int(sys.argv[1]), [Path(name) for name in sys.argv[2:]]
reader, writer = os.pipe()
make = tempfile.mkstemp


def make_and_stop(*arguments, **options):
    make(*arguments, **options)
    os.write(writer, b"made")
    signal.pause()


def replace_often():
    for letter in islice(cycle((b"b", b"a")), 1000):  # it ends too when nobody kills it
        for file in files:
            reason = replace(read(file), letter * size)
            if reason:
                sys.exit(reason)


for line in sys.stdin:
    is_certain = line.strip() == "CERTAIN"
    process = os.fork()
    if not process:
        if is_certain:
            tempfile.mkstemp = make_and_stop
        replace_often()
        sys.exit("nobody has killed it")
    if is_certain:
        os.read(reader, 4)
    else:
        time.sleep(float(line))
    os.kill(process, signal.SIGKILL)
    print(os.waitstatus_to_exitcode(os.waitpid(process, 0)[1]), flush=True)
"""


def test_killed_at_any_moment(tmp_path: Path) -> None:
    size = 1_000_000
    contents = {letter * size for letter in (b"a", b"b")}
    folder = tmp_path / "src"
    folder.mkdir()
    files = [folder / name for name in ("a.cpp", "b.h", "CMakeLists.txt")]
    for file in files:
        file.write_bytes(b"a" * size)
    script = [sys.executable, "-c", KILLED_OFTEN, str(size), *map(str, files)]
    with started(*script, cwd=tmp_path, stdin=subprocess.PIPE) as process:
        assert process.stdin is not None
        assert process.stdout is not None
        moments = [str(number * 0.000_17) for number in range(100)]
        for moment in ("CERTAIN", *moments):
            process.stdin.write(f"{moment}\n")
            process.stdin.flush()
            assert select.select([process.stdout], [], [], LIMIT_S)[0]
            assert process.stdout.readline() == f"{-signal.SIGKILL}\n"
            assert all(file.read_bytes() in contents for file in files)
            left = {*folder.iterdir()} - {*files}
            assert len(left) == 1 if moment == "CERTAIN" else len(left) <= 1
            for path in left:
                assert LEFT_OVER.fullmatch(path.name)
                path.unlink()
        assert process.communicate(timeout=LIMIT_S) == ("", "")
    assert process.returncode == 0
