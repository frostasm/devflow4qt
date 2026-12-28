"""Whom a build folder belongs to, what is in it, its record, and its lock."""

import errno
import fcntl
import os
import resource
import secrets
import signal
import stat
import subprocess
import sys
from collections.abc import Callable, Generator
from contextlib import contextmanager
from pathlib import Path

import pytest

from devflow4qt.cmake import read_cache
from devflow4qt.folder import (
    LOCAL_TO_GIT,
    Owner,
    check_place,
    find_owner,
    is_disposable,
    locked,
)
from devflow4qt.found import Content, find_content
from devflow4qt.output import Output, Status, Stopped, ToolError
from devflow4qt.qt import Qt
from devflow4qt.record import (
    RECORD,
    Record,
    is_leftover,
    kept_cache,
    read_record,
    write_record,
)
from tests.support import git, not_as_root

CACHE = "CMakeCache.txt"
# The name of a new record that a killed write has left.
LEFTOVER = f"{RECORD}.0123456789abcdef"
GENERATED = "CMakeFiles/TargetDirectories.txt"
IN_USE = (
    "wait for that run to end, which can need up to half a minute after a build "
    "was stopped"
)

# A piece of the files of a test, made below the folder of the test.
Step = Callable[[Path], None]


def a_folder(name: str) -> Step:
    return lambda root: (root / name).mkdir(parents=True, exist_ok=True)


def a_file(name: str) -> Step:
    def step(root: Path) -> None:
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text("", encoding="utf-8")

    return step


def a_link(name: str, target: str) -> Step:
    def step(root: Path) -> None:
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).symlink_to(root / target)

    return step


def a_cache(folder: str, home: str, made: str = "") -> Step:
    """Return the step that writes the cache of a project `home` into `folder`.

    `made` is the place of the build folder that the cache names, else `folder`.
    """

    def step(root: Path) -> None:
        (root / folder).mkdir(parents=True, exist_ok=True)
        (root / folder / CACHE).write_text(
            f"CMAKE_CACHEFILE_DIR:INTERNAL={root / (made or folder)}\n"
            f"CMAKE_HOME_DIRECTORY:INTERNAL={root / home}\n",
            encoding="utf-8",
        )

    return step


def a_cache_without_a_project(folder: str) -> Step:
    def step(root: Path) -> None:
        (root / folder).mkdir(parents=True, exist_ok=True)
        (root / folder / CACHE).write_text("X:STRING=1\n", encoding="utf-8")

    return step


def a_record(folder: str, project: str, made: str = "") -> Step:
    """Return the step that writes the record of a project into `folder`.

    `made` is the build folder that the record names, else `folder`.
    """

    def step(root: Path) -> None:
        for name in (folder, made or folder):
            (root / name).mkdir(parents=True, exist_ok=True)
        place = root / (made or folder)
        write_record(place, Record(root / project, accepted=False))
        if made:
            (place / RECORD).rename(root / folder / RECORD)

    return step


def a_known_file(name: str, repository: str = "project") -> Step:
    """Return the step that writes a file and tells git about it, but commits nothing."""

    def step(root: Path) -> None:
        a_file(name)(root)
        git(root / repository, "init", "--quiet")
        git(root / repository, "add", "--force", str(root / name))

    return step


def made(root: Path, *steps: Step) -> Path:
    """Make the files of a test and return the folder of its project."""
    (root / "project").mkdir(exist_ok=True)
    for step in steps:
        step(root)
    return root / "project"


def failure(call: Callable[[], object]) -> tuple[Status, str]:
    """Return the status and the message of a call that ends the command."""
    with pytest.raises(ToolError) as error:
        call()
    return error.value.status, str(error.value)


@contextmanager
def without_permission(path: Path, mode: int) -> Generator[None]:
    before = path.stat().st_mode
    path.chmod(mode)
    try:
        yield
    finally:
        path.chmod(before)


def names(folder: Path) -> list[str]:
    return [entry.name for entry in folder.iterdir()]


# The record.

QT = Qt(Path("/opt/qt/lib/cmake/Qt6"), "6.8.3")
PROJECT = Path("/home/user/a project")


@pytest.mark.parametrize(
    "record",
    [
        pytest.param(Record(PROJECT, accepted=True, qt=QT), id="accepted"),
        pytest.param(
            Record(PROJECT, accepted=True, qt=QT, qt_path="../my Qt"), id="qt-path"
        ),
        pytest.param(Record(PROJECT, accepted=True), id="without Qt"),
        pytest.param(Record(PROJECT, accepted=False), id="tried"),
        pytest.param(
            Record(
                PROJECT,
                accepted=False,
                qt_path="/opt/q t ",
                defines=(
                    "A=b=c",
                    "SPACE= a b ",
                    "LINES=one\ntwo\r\nthree",
                    r"BACKSLASH=a\n\\b\\",
                    "EMPTY=",
                    "PAIR: x",
                    "UMLAUT=\u00fc\u2028\x0c",
                ),
                cache_time=1_790_000_000_123_456_789,
            ),
            id="tried with everything",
        ),
        pytest.param(
            Record(Path(os.fsdecode(b"/p/\xff\nq")), accepted=False), id="any bytes"
        ),
    ],
)
def test_a_record_is_read_as_it_was_written(record: Record, tmp_path: Path) -> None:
    write_record(tmp_path, record)
    found = read_record(tmp_path)
    assert found == record
    assert found.folder == tmp_path
    assert names(tmp_path) == [RECORD]


def test_the_lines_of_a_record(tmp_path: Path) -> None:
    write_record(tmp_path, Record(PROJECT, accepted=True, qt=QT, qt_path="qt"))
    assert (tmp_path / RECORD).read_text(encoding="utf-8") == (
        "project: /home/user/a project\n"
        f"folder: {tmp_path}\n"
        "state: accepted\n"
        "qt: /opt/qt/lib/cmake/Qt6\n"
        "qt-version: 6.8.3\n"
        "qt-path: qt\n"
    )


def test_a_record_of_a_failed_run_names_no_qt(tmp_path: Path) -> None:
    write_record(
        tmp_path, Record(PROJECT, accepted=False, defines=("A=1", "B=2"), cache_time=7)
    )
    assert (tmp_path / RECORD).read_text(encoding="utf-8") == (
        "project: /home/user/a project\n"
        f"folder: {tmp_path}\n"
        "state: tried\n"
        "define: A=1\n"
        "define: B=2\n"
        "cache-time: 7\n"
    )


def test_the_folder_in_a_record_is_as_the_run_has_named_it(tmp_path: Path) -> None:
    folder = tmp_path / "a\nb"
    folder.mkdir()
    link = tmp_path / "link"
    link.symlink_to(folder)
    for name in (folder, link):
        write_record(name, Record(PROJECT, accepted=False))
        record = read_record(folder)
        assert record is not None
        assert record.folder == name


def test_a_record_without_its_folder(tmp_path: Path) -> None:
    (tmp_path / RECORD).write_text("project: /p\nstate: tried\n", encoding="utf-8")
    record = read_record(tmp_path)
    assert record is not None
    assert record.folder is None


def test_a_record_has_the_qt_with_links_resolved(tmp_path: Path) -> None:
    (tmp_path / "real/lib/cmake/Qt6").mkdir(parents=True)
    (tmp_path / "link").symlink_to(tmp_path / "real")
    qt = Qt(tmp_path / "link/lib/cmake/Qt6", "6.8.3")
    write_record(tmp_path, Record(PROJECT, accepted=True, qt=qt))
    record = read_record(tmp_path)
    assert record is not None
    assert record.qt == Qt(tmp_path / "real/lib/cmake/Qt6", "6.8.3")


@pytest.mark.parametrize(
    ("text", "record"),
    [
        pytest.param(
            "project: /p\nstate: accepted\ncolor: red\n\nno separator\n",
            Record(Path("/p"), accepted=True),
            id="unknown lines",
        ),
        pytest.param(
            "state: tried\nproject: /p\n",
            Record(Path("/p"), accepted=False),
            id="only what is always there",
        ),
        pytest.param(
            "project: /p\nstate: accepted\nqt: /q/Qt6\n",
            Record(Path("/p"), accepted=True, qt=Qt(Path("/q/Qt6"), "")),
            id="no version",
        ),
        pytest.param(
            "project: /p\nstate: tried\ncache-time: soon\n",
            Record(Path("/p"), accepted=False),
            id="a time that is no number",
        ),
        pytest.param(
            "project: /p\nno separator\nstate: tried\n",
            Record(Path("/p"), accepted=False),
            id="an unknown line before what counts",
        ),
        pytest.param("", None, id="empty"),
        pytest.param("\0\0\0", None, id="zeros"),
        pytest.param("state: tried\n", None, id="no project"),
        pytest.param("project: \nstate: tried\n", None, id="empty project"),
        pytest.param("project: /p\n", None, id="no state"),
        pytest.param("project: /p\nstate: done\n", None, id="unknown state"),
    ],
)
def test_what_a_record_leaves_open(
    text: str, record: Record | None, tmp_path: Path
) -> None:
    (tmp_path / RECORD).write_text(text, encoding="utf-8")
    assert read_record(tmp_path) == record


@pytest.mark.parametrize("folder", [".", "missing", "file"])
def test_no_record(folder: str, tmp_path: Path) -> None:
    (tmp_path / "file").write_text("", encoding="utf-8")
    assert read_record(tmp_path / folder) is None


@not_as_root
def test_a_record_that_cannot_be_read(tmp_path: Path) -> None:
    write_record(tmp_path, Record(PROJECT, accepted=False))
    with without_permission(tmp_path / RECORD, 0o000):
        status, message = failure(lambda: read_record(tmp_path))
    assert (status, message) == (
        Status.WRONG,
        f"cannot read {tmp_path / RECORD}: Permission denied; allow reading it",
    )


@not_as_root
def test_the_old_record_stays_when_writing_fails(tmp_path: Path) -> None:
    old = Record(PROJECT, accepted=True, qt=QT)
    write_record(tmp_path, old)
    with without_permission(tmp_path, 0o500):
        status, message = failure(
            lambda: write_record(tmp_path, Record(PROJECT, accepted=False))
        )
    assert (status, message) == (
        Status.FAILED,
        f"cannot write {tmp_path / RECORD}: Permission denied; "
        "allow writing into its folder and keep space free on its disk",
    )
    assert read_record(tmp_path) == old
    assert names(tmp_path) == [RECORD]


@contextmanager
def no_room_beyond(size: int) -> Generator[None]:
    """Let no file grow beyond `size` bytes, as on a full disk.

    Python ignores the signal of this limit, so the write fails.
    """
    before = resource.getrlimit(resource.RLIMIT_FSIZE)
    resource.setrlimit(resource.RLIMIT_FSIZE, (size, before[1]))
    try:
        yield
    finally:
        resource.setrlimit(resource.RLIMIT_FSIZE, before)


def test_the_old_record_stays_when_the_disk_is_full(tmp_path: Path) -> None:
    old = Record(PROJECT, accepted=True, qt=QT)
    write_record(tmp_path, old)
    with no_room_beyond(10):
        status, message = failure(
            lambda: write_record(tmp_path, Record(PROJECT, accepted=False))
        )
    assert status == Status.FAILED
    assert message.startswith(f"cannot write {tmp_path / RECORD}: File too large; ")
    assert read_record(tmp_path) == old
    assert names(tmp_path) == [RECORD]


def test_a_stop_while_writing_leaves_the_old_record(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    old = Record(PROJECT, accepted=True)
    write_record(tmp_path, old)

    def stop(*_: object) -> None:
        raise Stopped(signal.SIGTERM)

    monkeypatch.setattr(Path, "replace", stop)
    with pytest.raises(Stopped):
        write_record(tmp_path, Record(PROJECT, accepted=False))
    assert read_record(tmp_path) == old
    assert names(tmp_path) == [RECORD]


@pytest.mark.parametrize("name", [f"{RECORD}.new", f"{RECORD}.bak", LEFTOVER])
@pytest.mark.parametrize("link", [False, True])
def test_writing_leaves_the_files_beside_the_record(
    name: str, link: bool, tmp_path: Path
) -> None:
    folder = tmp_path / "folder"
    folder.mkdir()
    mine = tmp_path / "mine" if link else folder / name
    mine.write_text("precious", encoding="utf-8")
    if link:
        (folder / name).symlink_to(mine)
    write_record(folder, Record(PROJECT, accepted=False))
    assert mine.read_text(encoding="utf-8") == "precious"
    assert (folder / name).is_symlink() is link
    assert sorted(names(folder)) == sorted([RECORD, name])


@pytest.mark.parametrize("link", [False, True])
def test_a_name_that_is_taken_is_not_written(
    link: bool, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # By chance the name of the new record is that of a file that is there.
    monkeypatch.setattr(secrets, "token_hex", lambda _: "0123456789abcdef")
    folder = tmp_path / "folder"
    folder.mkdir()
    mine = tmp_path / "mine"
    if link:
        (folder / LEFTOVER).symlink_to(mine)
    else:
        mine = folder / LEFTOVER
        mine.write_text("", encoding="utf-8")
    status, message = failure(
        lambda: write_record(folder, Record(PROJECT, accepted=False))
    )
    assert status == Status.FAILED
    assert message.startswith(f"cannot write {folder / RECORD}: File exists; ")
    assert names(folder) == [LEFTOVER]
    assert (folder / LEFTOVER).is_symlink() is link
    assert mine.exists() is not link


def test_a_record_has_the_rights_of_an_ordinary_new_file(tmp_path: Path) -> None:
    before = os.umask(0o027)
    try:
        write_record(tmp_path, Record(PROJECT, accepted=False))
    finally:
        os.umask(before)
    assert stat.S_IMODE((tmp_path / RECORD).stat().st_mode) == 0o640


# A cache that is put back.


def stop_after(change: Callable[[], object], folder: Path) -> None:
    """Change something while the cache of a folder is kept, and stop as by a signal."""
    with kept_cache(folder):
        change()
        raise Stopped(signal.SIGTERM)


def test_a_cache_that_is_put_back_is_newer(tmp_path: Path) -> None:
    cache = tmp_path / CACHE
    cache.write_bytes(b"old\xff")
    os.utime(cache, ns=(0, 0))
    times = []

    def change() -> None:
        cache.write_bytes(b"new")
        times.append(cache.stat().st_mtime_ns)

    with pytest.raises(Stopped):
        stop_after(change, tmp_path)
    assert cache.read_bytes() == b"old\xff"
    assert cache.stat().st_mtime_ns >= times[0]
    assert names(tmp_path) == [CACHE]


@pytest.mark.parametrize(
    ("error", "expected"), [(ValueError, b"old"), (KeyError, b"new")]
)
def test_a_cache_that_comes_back_only_after_one_error(
    error: type[Exception], expected: bytes, tmp_path: Path
) -> None:
    cache = tmp_path / CACHE
    cache.write_bytes(b"old")

    def fail() -> None:
        with kept_cache(tmp_path, after=ValueError):
            cache.write_bytes(b"new")
            raise error

    with pytest.raises(error):
        fail()
    assert cache.read_bytes() == expected


@not_as_root
def test_a_cache_that_was_not_changed_is_not_written(tmp_path: Path) -> None:
    """So the reason for the end is told, and not that the cache cannot be written."""
    (tmp_path / CACHE).write_bytes(b"old")
    before = (tmp_path / CACHE).stat()
    with without_permission(tmp_path, 0o500), pytest.raises(Stopped):
        stop_after(lambda: None, tmp_path)
    assert (tmp_path / CACHE).stat() == before


@pytest.mark.parametrize("before", [b"old", None])
def test_a_new_cache_stays_when_all_goes_well(
    before: bytes | None, tmp_path: Path
) -> None:
    cache = tmp_path / CACHE
    if before is not None:
        cache.write_bytes(before)
    with kept_cache(tmp_path):
        cache.write_bytes(b"new")
    assert cache.read_bytes() == b"new"


@pytest.mark.parametrize("new", [False, True])
def test_a_folder_that_had_no_cache_has_none_again(new: bool, tmp_path: Path) -> None:
    change = a_file(CACHE) if new else a_folder("CMakeFiles")
    with pytest.raises(Stopped):
        stop_after(lambda: change(tmp_path), tmp_path)
    assert not (tmp_path / CACHE).exists()


@not_as_root
@pytest.mark.parametrize(
    ("before", "message"),
    [
        (
            b"old",
            "cannot write {}: Permission denied; "
            "allow writing into its folder and keep space free on its disk",
        ),
        (
            None,
            "cannot remove {}: Permission denied; allow writing into its folder",
        ),
    ],
)
def test_a_cache_that_cannot_be_put_back(
    before: bytes | None, message: str, tmp_path: Path
) -> None:
    cache = tmp_path / CACHE
    if before is not None:
        cache.write_bytes(before)

    def change() -> None:
        cache.write_bytes(b"new")
        tmp_path.chmod(0o500)

    try:
        end = failure(lambda: stop_after(change, tmp_path))
    finally:
        tmp_path.chmod(0o700)
    assert end == (Status.FAILED, message.format(cache))
    assert cache.read_bytes() == b"new"


def test_the_new_cache_stays_whole_when_the_disk_is_full(tmp_path: Path) -> None:
    cache = tmp_path / CACHE
    cache.write_bytes(b"old, longer than the limit")

    def change() -> None:
        cache.write_bytes(b"new")

    with no_room_beyond(10):
        status, message = failure(lambda: stop_after(change, tmp_path))
    assert status == Status.FAILED
    assert message.startswith(f"cannot write {cache}: File too large; ")
    assert cache.read_bytes() == b"new"
    assert names(tmp_path) == [CACHE]


@not_as_root
def test_a_cache_that_cannot_be_read(tmp_path: Path) -> None:
    cache = tmp_path / CACHE
    cache.write_bytes(b"old")
    with without_permission(cache, 0o000):
        end = failure(lambda: stop_after(lambda: pytest.fail("started"), tmp_path))
    assert end == (
        Status.WRONG,
        f"cannot read {cache}: Permission denied; allow reading it",
    )


# Whom does it belong to?

OTHER_HOME = a_cache("build/dev", "other")


@pytest.mark.parametrize(
    ("folder", "steps", "owner"),
    [
        pytest.param("project/build/dev", [], Owner.UNUSED, id="not there"),
        pytest.param(
            "project/build/dev",
            [a_folder("project/build/dev")],
            Owner.UNUSED,
            id="empty",
        ),
        pytest.param(
            "project/build/dev",
            [a_record("project/build/dev", "project")],
            Owner.OURS,
            id="only our record",
        ),
        pytest.param(
            "outside",
            [a_cache("outside", "project")],
            Owner.OURS,
            id="cache of this project",
        ),
        pytest.param(
            "outside",
            [a_link("also", "project"), a_cache("outside", "also")],
            Owner.OURS,
            id="cache of this project through a link",
        ),
        pytest.param(
            "outside",
            [a_cache("outside", "other")],
            Owner.OTHER_PROJECT,
            id="cache of another project",
        ),
        pytest.param(
            "outside",
            [
                a_folder("outside"),
                a_link("way", "outside"),
                a_cache("outside", "other", "way"),
            ],
            Owner.OTHER_PROJECT,
            id="another project that names the folder through a link",
        ),
        pytest.param(
            "project/build/dev",
            [a_cache("project/build/dev", "old", "old/build/dev")],
            Owner.MOVED,
            id="moved with its project",
        ),
        pytest.param(
            "new/out",
            [a_cache("new/out", "old/demo", "old/out")],
            Owner.OTHER_PROJECT,
            id="a cache beside another project",
        ),
        pytest.param(
            "out",
            [a_cache("out", "old/project", "old/out")],
            Owner.MOVED,
            id="moved with its project, beside which it is",
        ),
        pytest.param(
            "project/docs",
            [a_cache("project/docs", "other", "other/out")],
            Owner.OTHER_PROJECT,
            id="copy of a cache of another project",
        ),
        pytest.param(
            "project/docs",
            [a_cache("project/docs", "other", "docs")],
            Owner.OTHER_PROJECT,
            id="copy of a cache from beside another project",
        ),
        pytest.param(
            "project/build/copy",
            [a_cache("project/build/copy", "project", "project/build/dev")],
            Owner.MOVED,
            id="copy of a build of this project",
        ),
        pytest.param(
            "project/build/dev",
            [a_record("project/build/dev", "old", "old/build/dev")],
            Owner.MOVED,
            id="only its record, moved with its project",
        ),
        pytest.param(
            "project/build/copy",
            [a_record("project/build/copy", "project", "project/build/dev")],
            Owner.MOVED,
            id="only our record, copied",
        ),
        pytest.param(
            "project/out",
            [a_record("project/out", "old", "old/build/dev")],
            Owner.OTHER_PROJECT,
            id="only the record of another place in another project",
        ),
        pytest.param(
            "project/build/dev",
            [
                a_folder("project/build/dev"),
                a_link("way", "project/build/dev"),
                a_record("project/build/dev", "project"),
                lambda root: write_record(
                    root / "way", Record(root / "project", accepted=False)
                ),
            ],
            Owner.OURS,
            id="only our record, which names the folder through a link",
        ),
        pytest.param(
            "project/build/dev",
            [
                a_record("project/build/dev", "old", "old/build/dev"),
                a_cache("project/build/dev", "project"),
            ],
            Owner.OURS,
            id="moved, and configured anew by plain CMake",
        ),
        pytest.param(
            "project/build/dev",
            [
                a_record("project/build/dev", "old", "old/build/dev"),
                lambda root: (root / "project/build/dev" / CACHE).write_text(
                    f"CMAKE_HOME_DIRECTORY:INTERNAL={root / 'project'}\n",
                    encoding="utf-8",
                ),
            ],
            Owner.OURS,
            id="a cache that does not name its place, and a record of another one",
        ),
        pytest.param(
            "project/build/dev",
            [
                a_record("project/build/dev", "old", "old/build/dev"),
                a_cache("project/build/dev", "other"),
            ],
            Owner.OTHER_PROJECT,
            id="a cache of this place answers before the record of another one",
        ),
        pytest.param(
            "project/build/dev",
            [
                a_record("project/build/dev", "other"),
                a_cache("project/build/dev", "project"),
            ],
            Owner.OURS,
            id="record of another project, cache of this one",
        ),
        pytest.param(
            "project/build/dev",
            [
                a_record("project/build/dev", "project"),
                a_cache("project/build/dev", "other"),
            ],
            Owner.OTHER_PROJECT,
            id="record of this project, cache of another one",
        ),
        pytest.param(
            "outside",
            [a_record("outside", "other")],
            Owner.OTHER_PROJECT,
            id="record of another project",
        ),
        pytest.param(
            "project/build/dev",
            [
                a_folder("project/build/dev"),
                lambda root: (root / "project/build/dev" / RECORD).write_text(
                    "project: /old\nstate: tried\n", encoding="utf-8"
                ),
            ],
            Owner.OTHER_PROJECT,
            id="record of another project that does not say where it was made",
        ),
        pytest.param(
            "project/build/dev",
            [a_folder("project/build/dev/CMakeFiles")],
            Owner.NOBODY,
            id="CMakeFiles alone",
        ),
        pytest.param(
            "outside", [a_file("outside/notes.txt")], Owner.NOBODY, id="a file"
        ),
        pytest.param(
            "outside",
            [a_file("outside/notes.txt"), a_file(f"outside/{CACHE}")],
            Owner.NOBODY,
            id="an empty cache beside a file",
        ),
        pytest.param(
            "outside",
            [a_record("outside", "project"), a_file("outside/notes.txt")],
            Owner.OURS,
            id="our record beside a file",
        ),
        pytest.param(
            "outside",
            [a_record("outside", "project"), a_file(f"outside/{CACHE}")],
            Owner.OURS,
            id="our record beside an empty cache",
        ),
        pytest.param(
            "outside",
            [a_record("outside", "project"), a_cache_without_a_project("outside")],
            Owner.NOBODY,
            id="a cache that names no project answers before our record",
        ),
        pytest.param(
            "outside", [a_file("outside")], Owner.NOBODY, id="a file in its place"
        ),
        pytest.param(
            "outside",
            [a_file(f"outside/{LEFTOVER}")],
            Owner.UNUSED,
            id="only what a killed write of the record has left",
        ),
        pytest.param(
            "outside",
            [a_file(f"outside/{RECORD}.new")],
            Owner.NOBODY,
            id="a file of the user named like the record",
        ),
        *(
            pytest.param(
                "outside",
                [a_file(f"outside/{name}")],
                Owner.NOBODY,
                id=f"a file of the user named {name}",
            )
            for name in (
                f"{LEFTOVER}0",
                f"{LEFTOVER}.bak",
                f"{RECORD}.0123456789",
                f"{RECORD}.0123456789abcdeg",
                LEFTOVER.replace(".txt", "-txt"),
            )
        ),
        pytest.param(
            "outside",
            [a_file("mine"), a_link(f"outside/{LEFTOVER}", "mine")],
            Owner.NOBODY,
            id="a link named like a leftover",
        ),
        pytest.param(
            "outside",
            [a_folder(f"outside/{LEFTOVER}")],
            Owner.NOBODY,
            id="a folder named like a leftover",
        ),
        pytest.param(
            "project/build",
            [
                a_file(f"project/build/{LEFTOVER}"),
                a_file(f"project/build/asan/{LEFTOVER}"),
                a_file(f"project/build/linux/debug/{LEFTOVER}"),
            ],
            Owner.UNUSED,
            id="build/ with leftovers, also further below",
        ),
        pytest.param(
            "project/build",
            [a_file("mine"), a_link(f"project/build/asan/{LEFTOVER}", "mine")],
            Owner.NOBODY,
            id="build/ with a link named like a leftover below",
        ),
        pytest.param(
            "project/build",
            [
                a_cache("project/build/dev", "project"),
                a_record("project/build/asan", "project"),
                a_folder("project/build/check"),
                a_folder("project/build/install"),
                a_folder("project/build/pre-push"),
            ],
            Owner.UNUSED,
            id="build/ with builds of ours and reserved folders",
        ),
        pytest.param(
            "also/build",
            [a_link("also", "project"), a_cache("project/build/dev", "project")],
            Owner.UNUSED,
            id="build/ through a link",
        ),
        pytest.param(
            "project/build",
            [
                a_cache("project/build/dev", "project"),
                a_cache("project/build/x", "other"),
            ],
            Owner.NOBODY,
            id="build/ with a folder of another project",
        ),
        pytest.param(
            "project/build",
            [
                a_cache("project/build/dev", "project"),
                a_cache("project/build/x", "zoo"),
            ],
            Owner.NOBODY,
            id="build/ with a folder of another project whose name sorts after",
        ),
        pytest.param(
            "project/build",
            [
                a_cache("project/build/dev", "project"),
                a_file("project/build/install/bin/demo"),
            ],
            Owner.UNUSED,
            id="build/ with what is installed in a reserved folder",
        ),
        pytest.param(
            "project/build",
            [a_cache("project/build/dev", "project"), a_file("project/build/a/b/c")],
            Owner.NOBODY,
            id="build/ with a file two folders below",
        ),
        pytest.param(
            "project/build",
            [a_cache("project/build/dev", "project"), a_file("project/build/notes")],
            Owner.NOBODY,
            id="build/ with a file",
        ),
        pytest.param(
            "project/build",
            [a_file("project/build/check")],
            Owner.NOBODY,
            id="build/ with a file in a reserved place",
        ),
        pytest.param(
            "project/build",
            [
                a_cache("project/build/linux/debug", "project"),
                a_folder("project/build/linux/empty"),
            ],
            Owner.UNUSED,
            id="build/ with builds of ours further below",
        ),
        pytest.param(
            "project/build",
            [
                a_cache("project/build/linux/debug", "project"),
                a_file("project/build/linux/notes"),
            ],
            Owner.NOBODY,
            id="build/ with a file further below",
        ),
        pytest.param(
            "project/out",
            [a_cache("project/out/dev", "project")],
            Owner.NOBODY,
            id="our builds below another folder than build/",
        ),
        pytest.param(
            "project/out/build",
            [a_cache("project/out/build/dev", "project")],
            Owner.NOBODY,
            id="our builds below a build/ that is not that of the project",
        ),
    ],
)
def test_owner(folder: str, steps: list[Step], owner: Owner, tmp_path: Path) -> None:
    project = made(tmp_path, *steps)
    path = tmp_path / folder
    found = find_owner(path, project, read_cache(path), read_record(path))
    assert found is owner


@not_as_root
def test_nobody_asks_where_a_link_named_like_a_leftover_leads(tmp_path: Path) -> None:
    """Not in a list of a folder, and not for a path; the place can be closed."""
    project = made(
        tmp_path, a_file("closed/file"), a_link(f"project/{LEFTOVER}", "closed/file")
    )
    with without_permission(tmp_path / "closed", 0), os.scandir(project) as entries:
        (entry,) = entries
        assert not is_leftover(entry)
        assert not is_leftover(project / LEFTOVER)


@not_as_root
@pytest.mark.parametrize("closed", ["outside", "project/build/dev"])
def test_a_folder_that_cannot_be_read(closed: str, tmp_path: Path) -> None:
    project = made(
        tmp_path, a_file("outside/x"), a_cache("project/build/dev", "project")
    )
    folder = tmp_path / ("outside" if closed == "outside" else "project/build")
    with without_permission(tmp_path / closed, 0o000):
        status, message = failure(lambda: find_owner(folder, project, {}, None))
    assert status == Status.WRONG
    assert message.startswith(f"cannot read {tmp_path / closed}")
    assert message.endswith(": Permission denied; allow reading it")


# What is in it?

TIME = 1_790_000_000_000_000_000
OURS = Record(PROJECT, accepted=True, qt=QT)
TRIED = Record(PROJECT, accepted=False, cache_time=TIME)
CHANGED = Record(PROJECT, accepted=False, cache_time=TIME - 1)
KILLED = Record(PROJECT, accepted=False)
LATER = Record(PROJECT, accepted=False, cache_time=TIME + 1)


@pytest.mark.parametrize(
    ("record", "cache", "generated", "content"),
    [
        # Each row of the table, and below it what a later row would also fit.
        pytest.param(OURS, True, False, Content.ACCEPTED, id="accepted"),
        pytest.param(OURS, True, True, Content.ACCEPTED, id="accepted, generated"),
        pytest.param(OURS, False, False, Content.ACCEPTED_WITHOUT_CACHE, id="no cache"),
        pytest.param(
            OURS, False, True, Content.ACCEPTED_WITHOUT_CACHE, id="no cache, generated"
        ),
        pytest.param(None, False, False, Content.NEW, id="nothing"),
        pytest.param(None, False, True, Content.NEW, id="nothing, generated"),
        pytest.param(TRIED, False, False, Content.NEW, id="tried, no cache"),
        pytest.param(TRIED, True, False, Content.TRIED, id="tried"),
        pytest.param(TRIED, True, True, Content.TRIED, id="tried, generated"),
        pytest.param(None, True, True, Content.PLAIN, id="plain CMake"),
        pytest.param(CHANGED, True, True, Content.PLAIN, id="changed after a try"),
        pytest.param(KILLED, True, True, Content.PLAIN, id="no time, generated"),
        pytest.param(LATER, True, True, Content.PLAIN, id="an older one is back"),
        pytest.param(None, True, False, Content.PLAIN_FAILED, id="plain CMake failed"),
        pytest.param(
            CHANGED, True, False, Content.PLAIN_FAILED, id="failed after a try"
        ),
        pytest.param(KILLED, True, False, Content.PLAIN_FAILED, id="tool was killed"),
    ],
)
def test_content(
    record: Record | None,
    cache: bool,
    generated: bool,
    content: Content,
    tmp_path: Path,
) -> None:
    if cache:
        a_cache("dev", str(PROJECT))(tmp_path)
        os.utime(tmp_path / "dev" / CACHE, ns=(TIME, TIME))
    if generated:
        a_file(f"dev/{GENERATED}")(tmp_path)
    folder = tmp_path / "dev"
    assert find_content(folder, read_cache(folder), record) is content


def test_a_time_that_is_unknown_equals_no_time(tmp_path: Path) -> None:
    a_cache("dev", str(PROJECT))(tmp_path)
    a_file(f"dev/{GENERATED}")(tmp_path)
    os.utime(tmp_path / "dev" / CACHE, ns=(0, 0))
    folder = tmp_path / "dev"
    assert find_content(folder, read_cache(folder), KILLED) is Content.PLAIN


def test_a_cache_that_vanishes_between_two_looks(tmp_path: Path) -> None:
    a_cache("dev", str(PROJECT))(tmp_path)
    folder = tmp_path / "dev"
    cache = read_cache(folder)
    (folder / CACHE).unlink()
    assert failure(lambda: find_content(folder, cache, TRIED)) == (
        Status.FAILED,
        f"cannot read {folder / CACHE}: No such file or directory; "
        "run the command again when nothing else changes the folder",
    )


# Reserved places.

LINKED = [a_folder("project/build/check"), a_link("outside", "project/build/check")]
RESERVED = "choose another build folder"


@pytest.mark.parametrize(
    ("folder", "steps", "reserved"),
    [
        pytest.param("project/build/check", [], "build/check", id="check"),
        pytest.param("project/build/check/a/b", [], "build/check", id="below check"),
        pytest.param("project/build/install", [], "build/install", id="install"),
        pytest.param("project/build/pre-push", [], "build/pre-push", id="pre-push"),
        pytest.param("project/build/x/../check", [], "build/check", id="dots"),
        pytest.param("outside", LINKED, "build/check", id="a link to check"),
        pytest.param(
            "project/build/check",
            [a_folder("outside"), a_link("project/build", "outside")],
            "build/check",
            id="build/ is a link",
        ),
        pytest.param(
            "outside/x",
            [a_folder("outside"), a_link("project/build/check", "outside")],
            "build/check",
            id="below the target of a reserved link",
        ),
    ],
)
def test_a_reserved_place(
    folder: str, steps: list[Step], reserved: str, tmp_path: Path
) -> None:
    project = made(tmp_path, *steps)
    path = tmp_path / folder
    assert failure(lambda: check_place(path, project)) == (
        Status.WRONG,
        f"the build folder {path} is in {reserved} of the project, which the tool "
        f"keeps for itself; {RESERVED}",
    )


@pytest.mark.parametrize(
    ("folder", "steps"),
    [
        pytest.param("project", [], id="the project"),
        pytest.param("project/build/..", [], id="the project through dots"),
        pytest.param(".", [], id="above the project"),
        pytest.param("way", [a_link("way", "project")], id="a link to the project"),
    ],
)
def test_a_folder_that_holds_the_project(
    folder: str, steps: list[Step], tmp_path: Path
) -> None:
    project = made(tmp_path, *steps)
    path = tmp_path / folder
    assert failure(lambda: check_place(path, project)) == (
        Status.WRONG,
        f"the build folder {path} is or holds the folder of the project; "
        "choose another build folder, such as one below build/",
    )


@pytest.mark.parametrize(
    "folder",
    [
        "project/build",
        "project/build/dev",
        "project/build/checks",
        "project/build/dev/check",
        "project/check",
        "outside/build/check",
    ],
)
def test_a_place_that_is_free(folder: str, tmp_path: Path) -> None:
    check_place(tmp_path / folder, made(tmp_path))


OWN = "project/build/check/asan"
LINKED_BUILDS = [a_folder("outside"), a_link("project/build", "outside")]


@pytest.mark.parametrize("steps", [[], LINKED_BUILDS], ids=["build/", "a link to it"])
def test_the_place_of_a_build_of_the_command(steps: list[Step], tmp_path: Path) -> None:
    project = made(tmp_path, *steps)
    check_place(tmp_path / OWN, project, is_own=True)
    with pytest.raises(ToolError, match="keeps for itself"):
        check_place(tmp_path / OWN, project)


@pytest.mark.parametrize(
    ("link", "steps"),
    [
        pytest.param(OWN, [a_link(OWN, "outside")], id="to nothing"),
        pytest.param(
            OWN, [a_folder("outside"), a_link(OWN, "outside")], id="to a folder"
        ),
        pytest.param(OWN, [a_link(OWN, "project")], id="to the project"),
        pytest.param(OWN, [a_link(OWN, f"{OWN}-2")], id="to another build"),
        pytest.param(
            "project/build/check",
            [a_folder("outside"), a_link("project/build/check", "outside")],
            id="above it",
        ),
        pytest.param(
            OWN, [*LINKED_BUILDS, a_link("outside/check/asan", "x")], id="in a link"
        ),
    ],
)
def test_a_link_at_the_place_of_a_build_of_the_command(
    link: str, steps: list[Step], tmp_path: Path
) -> None:
    """A link would lead the build out of the folder that the tool keeps for it."""
    project = made(tmp_path, *steps)
    assert failure(lambda: check_place(tmp_path / OWN, project, is_own=True)) == (
        Status.WRONG,
        f"{tmp_path / link} is a link, but a build of this command needs a folder of "
        "its own there; remove the link",
    )


def test_a_place_of_the_command_that_holds_the_project(tmp_path: Path) -> None:
    project = tmp_path / "check/asan/project"
    project.mkdir(parents=True)
    (project / "build").symlink_to(tmp_path)
    path = project / "build/check/asan"
    status, message = failure(lambda: check_place(path, project, is_own=True))
    assert status == Status.WRONG
    assert message.startswith(f"the build folder {path} is or holds the folder of ")


# The lock.


def test_one_run_at_a_time(tmp_path: Path) -> None:
    folder = tmp_path / "build"
    (tmp_path / "way").symlink_to(folder)
    with locked(folder, Output()):

        def second() -> None:
            with locked(tmp_path / "way", Output()):
                pytest.fail("the folder was locked twice")

        assert failure(second) == (
            Status.FAILED,
            f"the folder {tmp_path / 'way'} is in use by another run; {IN_USE}",
        )
    with locked(tmp_path / "way", Output()) as lock:
        assert lock is not None


def test_the_folder_is_made(tmp_path: Path) -> None:
    folder = tmp_path / "build/dev"
    with locked(folder, Output()) as lock:
        assert lock is not None
        assert os.path.samestat(os.fstat(lock), folder.stat())
    assert names(folder) == []


def is_free(folder: Path) -> bool:
    descriptor = os.open(folder, os.O_RDONLY)
    try:
        fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        return False
    finally:
        os.close(descriptor)
    return True


@pytest.mark.parametrize("passed", [True, False])
def test_the_lock_goes_only_to_a_program_that_gets_it(
    passed: bool, tmp_path: Path
) -> None:
    with locked(tmp_path, Output()) as lock:
        assert lock is not None
        assert not os.get_inheritable(lock)
        child = subprocess.Popen(
            [sys.executable, "-I", "-S", "-c", "print(flush=True); input()"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            close_fds=passed,
            pass_fds=[lock] if passed else [],
        )
    with child:
        # A new program closes what it does not get shortly after `Popen()` returns.
        assert child.stdout is not None
        assert child.stdout.readline() == b"\n"
        # The tool has closed its end; only a child that has one keeps the lock.
        assert is_free(tmp_path) is not passed
        child.communicate(b"\n")
    assert is_free(tmp_path)


def test_closing_releases_the_lock_and_nothing_else(tmp_path: Path) -> None:
    with locked(tmp_path, Output()) as lock:
        assert lock is not None
        copy = os.dup(lock)
    try:
        assert not is_free(tmp_path)
    finally:
        os.close(copy)
    assert is_free(tmp_path)


def test_a_failure_while_locked_stays_as_it_is(tmp_path: Path) -> None:
    with pytest.raises(PermissionError), locked(tmp_path, Output()):
        raise PermissionError
    assert is_free(tmp_path)


def flock_fails(monkeypatch: pytest.MonkeyPatch, number: int) -> None:
    def refuse(*_: object) -> None:
        raise OSError(number, os.strerror(number))

    monkeypatch.setattr(fcntl, "flock", refuse)


@pytest.mark.parametrize(
    "number",
    # ENOTSUP is EOPNOTSUPP on Linux.
    [errno.ENOLCK, errno.ENOTSUP, errno.ENOSYS, errno.EINVAL],
)
def test_a_file_system_without_locks(
    number: int,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    flock_fails(monkeypatch, number)
    with locked(tmp_path, Output()) as lock:
        assert lock is None
    assert capsys.readouterr().err == (
        f"devflow4qt: notice: no lock on {tmp_path}: {os.strerror(number)}; "
        "a second run in this folder would not be noticed, so do not start one\n"
    )


@pytest.mark.parametrize("number", [errno.EBADF, errno.EIO, errno.ENOMEM])
def test_a_lock_that_fails(
    number: int, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    flock_fails(monkeypatch, number)

    def use() -> None:
        with locked(tmp_path, Output()):
            pytest.fail("the folder was used without a lock")

    assert failure(use) == (
        Status.FAILED,
        f"cannot lock {tmp_path}: {os.strerror(number)}; "
        "try again, or choose another build folder",
    )


# A folder that cannot be used.


@pytest.mark.parametrize(
    ("folder", "steps", "reason"),
    [
        pytest.param("build", [a_file("build")], "File exists", id="a file"),
        pytest.param("build/dev", [a_file("build")], "Not a directory", id="above"),
        pytest.param(
            "build", [a_link("build", "build")], "File exists", id="a link to itself"
        ),
    ],
)
def test_something_in_the_way(
    folder: str, steps: list[Step], reason: str, tmp_path: Path
) -> None:
    made(tmp_path, *steps)
    path = tmp_path / folder

    def use() -> None:
        check_place(path, tmp_path / "project")
        with locked(path, Output()):
            pytest.fail("the folder was locked")

    assert failure(use) == (
        Status.WRONG,
        f"cannot use {path} as the build folder: {reason}; "
        "remove what is in its way, or allow reading and writing there",
    )


@pytest.mark.parametrize("dry_run", [False, True], ids=["run", "dry run"])
def test_a_link_to_nothing_above_the_folder(dry_run: bool, tmp_path: Path) -> None:
    a_link("build", "nowhere/below")(tmp_path)

    def use() -> None:
        with locked(tmp_path / "build/dev", Output(dry_run=dry_run)):
            pytest.fail("the folder was locked")

    status, message = failure(use)
    assert status == Status.WRONG
    assert message.startswith(
        f"cannot use {tmp_path / 'build/dev'} as the build folder"
    )
    assert not (tmp_path / "nowhere").exists()


@not_as_root
@pytest.mark.parametrize(
    ("folder", "mode"),
    [
        pytest.param("closed/dev", 0o500, id="no permission to make it"),
        pytest.param("closed", 0o300, id="no permission to open it"),
    ],
)
def test_a_folder_without_permission(folder: str, mode: int, tmp_path: Path) -> None:
    (tmp_path / "closed").mkdir()
    with without_permission(tmp_path / "closed", mode):

        def use() -> None:
            with locked(tmp_path / folder, Output()):
                pytest.fail("the folder was locked")

        status, message = failure(use)
    assert status == Status.WRONG
    assert message.startswith(
        f"cannot use {tmp_path / folder} as the build folder: Permission denied; "
    )


@not_as_root
def test_a_folder_without_write_permission(tmp_path: Path) -> None:
    with without_permission(tmp_path, 0o500), locked(tmp_path, Output()):
        status, message = failure(
            lambda: write_record(tmp_path, Record(PROJECT, accepted=False))
        )
    assert status == Status.FAILED
    assert message.startswith(f"cannot write {tmp_path / RECORD}: Permission denied; ")


def test_a_message_stays_one_line(tmp_path: Path) -> None:
    project = made(tmp_path)
    folder = project / "build/check/a\nb"
    _, message = failure(lambda: check_place(folder, project))
    assert message.startswith(f"the build folder {str(folder)!r} is in build/check ")
    assert "\n" not in message


# A folder that a command may remove.

SUB_BUILD = "_deps/a-subbuild"


def a_build(folder: str, project: str = "project") -> Step:
    """Return the step that makes what CMake leaves in a build folder."""

    def step(root: Path) -> None:
        a_cache(folder, project)(root)
        a_file(f"{folder}/{GENERATED}")(root)

    return step


@pytest.mark.parametrize(
    ("folder", "steps", "disposable"),
    [
        pytest.param(
            "project/build/dev",
            [a_build("project/build/dev"), a_record("project/build/dev", "project")],
            True,
            id="a build",
        ),
        pytest.param(
            "project/build/dev",
            [a_build("project/build/dev")],
            True,
            id="a build of plain CMake",
        ),
        pytest.param(
            "project/build/dev",
            [a_record("project/build/dev", "project")],
            True,
            id="only a record",
        ),
        pytest.param(
            "project/docs",
            [a_cache("project/docs", "project", "project/build/dev")],
            False,
            id="no build, but a copied cache",
        ),
        pytest.param(
            "project/docs",
            [a_file("project/docs/CMakeFiles"), a_folder(f"project/docs/{RECORD}")],
            False,
            id="no build, but names that look like one",
        ),
        pytest.param(
            "project/build/dev",
            [a_folder("project/build/dev")],
            False,
            id="an empty folder",
        ),
        pytest.param(
            "project/build/dev",
            [
                a_build("project/build/dev"),
                a_cache(
                    f"project/build/dev/{SUB_BUILD}",
                    f"project/build/dev/{SUB_BUILD}",
                ),
            ],
            True,
            id="with a build of its own below",
        ),
        pytest.param(
            "project/build/dev",
            [
                a_cache("project/build/dev", "old", "old/build/dev"),
                a_record("project/build/dev", "old", "old/build/dev"),
                a_cache(
                    f"project/build/dev/{SUB_BUILD}",
                    f"old/build/dev/{SUB_BUILD}",
                    f"old/build/dev/{SUB_BUILD}",
                ),
            ],
            True,
            id="moved with a build of its own below",
        ),
        pytest.param(
            "project/build",
            [a_build("project/build"), a_build("project/build/dev")],
            False,
            id="build/ with another build",
        ),
        pytest.param(
            "project/build",
            [a_build("project/build"), a_record("project/build/x", "project")],
            False,
            id="another build with only a record",
        ),
        pytest.param(
            "project/build",
            [a_build("project/build"), a_cache("project/build/linux/x", "project")],
            False,
            id="another build further down",
        ),
        pytest.param(
            "project/build",
            [a_build("project/build"), a_file(f"project/build/dev/{CACHE}")],
            False,
            id="another cache that names no project",
        ),
        pytest.param(
            "project/build",
            [
                a_build("project/build"),
                a_cache("project/build/manual/out", "project/build/manual"),
            ],
            False,
            id="another build of sources inside of the folder",
        ),
        pytest.param(
            "project/build",
            [
                a_build("project/build"),
                a_cache("project/build/x/_deps/y", "project/build/x/_deps/y"),
            ],
            False,
            id="what another folder has in its _deps/",
        ),
        pytest.param(
            "project/build/dev",
            [
                a_build("project/build/dev"),
                a_cache(
                    "project/build/dev/CMakeFiles/CMakeScratch/a",
                    "project/build/dev/CMakeFiles/CMakeScratch/a",
                ),
            ],
            True,
            id="with what try_compile has left",
        ),
        pytest.param(
            "project/build/dev",
            [
                a_build("project/build/dev"),
                a_record("project/build/dev/_deps/a", "project"),
            ],
            False,
            id="another record in _deps/",
        ),
        *(
            pytest.param(
                "project/build",
                [a_build("project/build"), a_folder(f"project/build/{name}")],
                False,
                id=f"build/ with build/{name}",
            )
            for name in ("check", "install", "pre-push")
        ),
        pytest.param(
            "project/build",
            [
                a_folder("project/build"),
                a_build("project/build"),
                a_link("project/build/install", "nowhere"),
            ],
            False,
            id="build/ with a link in a reserved place",
        ),
        pytest.param(
            "project/out",
            [
                a_folder("project/out/install"),
                a_link("project/build", "project/out"),
                a_build("project/out"),
            ],
            False,
            id="a reserved folder through a link",
        ),
        pytest.param(
            "project/build/dev",
            [
                a_folder("project/build/install"),
                a_folder("project/build/dev/install"),
                a_build("project/build/dev"),
            ],
            True,
            id="a reserved folder beside it, and one with such a name in it",
        ),
        pytest.param(
            "project/build",
            [a_build("project/build"), a_known_file("project/build/package.sh")],
            False,
            id="a file that git knows",
        ),
        pytest.param(
            "project/build",
            [
                a_build("project/build"),
                a_known_file("project/build/sub/package.sh", "."),
            ],
            False,
            id="a file that a repository above the project knows",
        ),
        pytest.param(
            "project/build",
            [a_build("project/build"), a_known_file("project/CMakeLists.txt")],
            True,
            id="a file that git knows beside it",
        ),
        pytest.param(
            "project/build",
            [
                a_build("project/build"),
                a_known_file("project/build/tool/x", "project/build/tool"),
            ],
            False,
            id="a repository in it",
        ),
        pytest.param(
            "project/build",
            [
                a_build("project/build"),
                a_known_file("project/build/notes", "project/build"),
            ],
            False,
            id="the folder is a repository",
        ),
        pytest.param(
            "project/build",
            [a_build("project/build"), a_file("project/build/tree/.git")],
            False,
            id="a worktree in it",
        ),
        pytest.param(
            "project/build/dev",
            [
                a_build("project/build/dev"),
                a_file("project/build/dev/generators/CMakePresets.json"),
            ],
            False,
            id="presets that Conan has written for the project to include",
        ),
        pytest.param(
            "project/build/dev",
            [
                a_build("project/build/dev"),
                a_file("project/build/dev/_deps/a-src/CMakePresets.json"),
            ],
            True,
            id="with sources in _deps/ that have presets",
        ),
        pytest.param(
            "project/build/dev",
            [
                a_build("project/build/dev"),
                a_known_file(
                    "project/build/dev/_deps/a-src/x", "project/build/dev/_deps/a-src"
                ),
            ],
            True,
            id="with sources that FetchContent has taken with git",
        ),
        pytest.param(
            "project/build/dev",
            [
                a_build("project/build/dev"),
                a_known_file("project/build/dev/package.sh", "."),
                a_known_file("project/CMakeLists.txt"),
            ],
            False,
            id="with a file that a repository around that of the project knows",
        ),
        pytest.param(
            "project/build",
            [a_build("project/build"), a_file("project/.git")],
            False,
            id="git gives no answer",
        ),
        pytest.param(
            "project/build/dev",
            [
                a_build("project/build/dev"),
                a_file("project/build/dev/stage/bin/demo"),
                a_link("project/build/install", "project/build/dev/stage"),
            ],
            False,
            id="a reserved folder that is a link into it",
        ),
        pytest.param(
            "project/build/dev",
            [
                a_build("project/build/dev"),
                a_folder("outside"),
                a_link("project/build/install", "outside"),
            ],
            True,
            id="a reserved folder that is a link to elsewhere",
        ),
        pytest.param("outside", [a_build("outside")], False, id="outside"),
        pytest.param("project", [a_build("project")], False, id="the project"),
        pytest.param(".", [a_build(".")], False, id="above the project"),
        pytest.param(
            "project/build",
            [
                a_folder("outside"),
                a_link("project/build", "outside"),
                a_build("outside"),
            ],
            False,
            id="a link that leads outside",
        ),
    ],
)
def test_disposable(
    folder: str, steps: list[Step], disposable: bool, tmp_path: Path
) -> None:
    project = made(tmp_path, *steps)
    assert is_disposable(tmp_path / folder, project) is disposable


@pytest.mark.parametrize("known", [False, True])
def test_disposable_in_a_hook_of_git(
    known: bool, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Git tells its hooks another index and repository than those of the folder."""
    # The tests can run in such a hook too, and their own git must not follow it either.
    monkeypatch.setenv("GIT_DIR", str(tmp_path / "other/.git"))
    monkeypatch.setenv("GIT_WORK_TREE", str(tmp_path / "other"))
    monkeypatch.setenv("GIT_INDEX_FILE", str(tmp_path / "none"))
    monkeypatch.setenv("GIT_COMMON_DIR", str(tmp_path / "none"))
    project = made(
        tmp_path,
        a_build("project/build"),
        a_known_file(f"project/{'build/' if known else ''}package.sh"),
        a_known_file("other/x", "other"),
    )
    assert is_disposable(project / "build", project) is not known


def test_the_variables_that_git_gives_to_its_hooks(tmp_path: Path) -> None:
    """Git itself names them; one that knows more of them fails here.

    Two are no part of a repository: git hands on those of `git -c`, with which a CI can
    say that a repository is safe. Three more change the answers of git.
    """
    answer = subprocess.run(
        ["git", "rev-parse", "--local-env-vars"],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=True,
    )
    settings = {"GIT_CONFIG_PARAMETERS", "GIT_CONFIG_COUNT"}
    others = {"GIT_DIFF_OPTS", "GIT_EXTERNAL_DIFF", "GIT_NAMESPACE"}
    named = set(answer.stdout.split())
    assert {"GIT_DIR", "GIT_INDEX_FILE", *settings} <= named
    assert named - settings | others <= {*LOCAL_TO_GIT}
    assert not settings & {*LOCAL_TO_GIT}


@pytest.mark.parametrize("repository", [False, True])
def test_disposable_without_git(
    repository: bool, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    project = made(tmp_path, a_build("project/build"))
    if repository:
        a_known_file("project/CMakeLists.txt")(tmp_path)
    monkeypatch.setenv("PATH", str(tmp_path))
    assert is_disposable(project / "build", project) is not repository


@pytest.mark.parametrize(
    "program", ["", "#!/bin/sh\nkill -9 $$\n"], ids=["does not start", "is killed"]
)
def test_disposable_with_a_git_that_gives_no_answer(
    program: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    project = made(
        tmp_path, a_build("project/build"), a_known_file("project/a"), a_file("git")
    )
    (tmp_path / "git").write_text(program, encoding="utf-8")
    (tmp_path / "git").chmod(0o755)
    monkeypatch.setenv("PATH", str(tmp_path))
    assert not is_disposable(project / "build", project)


@not_as_root
@pytest.mark.parametrize(
    ("below", "disposable"), [("manual", False), ("_deps/a", True)]
)
def test_disposable_reads_no_cache_below(
    below: str, disposable: bool, tmp_path: Path
) -> None:
    project = made(
        tmp_path,
        a_build("project/build/dev"),
        a_file(f"project/build/dev/{below}/{CACHE}"),
    )
    folder = project / "build/dev"
    with without_permission(folder / below / CACHE, 0o000):
        assert is_disposable(folder, project) is disposable


@not_as_root
def test_a_folder_that_cannot_be_looked_through_is_kept(tmp_path: Path) -> None:
    project = made(
        tmp_path, a_build("project/build/dev"), a_folder("project/build/dev/closed")
    )
    with without_permission(project / "build/dev/closed", 0o000):
        assert not is_disposable(project / "build/dev", project)
