"""The folders that `check` empties: whose they are, what stays, and their lock.

What is tested here removes files. So every test works only below `tmp_path`, which is also
the current folder, and nothing gets a path from anywhere else.
"""

import errno
import fcntl
import os
import shlex
import shutil
import signal
import stat
import subprocess
import sys
import threading
from collections.abc import Callable, Generator, Iterable, Sequence
from contextlib import contextmanager
from functools import partial
from pathlib import Path
from typing import Final

import pytest

from devflow4qt import check_folders
from devflow4qt.build_choice import Build
from devflow4qt.check_folders import FINISHED, HOOK, Held, held
from devflow4qt.output import Output, Status, Stopped, ToolError
from devflow4qt.presets import Preset
from devflow4qt.process import stop_by_signals
from devflow4qt.programs import programs_folder
from devflow4qt.record import (
    RECORD,
    Record,
    read_record,
    read_record_in,
    write_record,
)
from devflow4qt.suggest import Arguments, needed_paths
from tests.processes import LIMIT_S, read_until, started
from tests.support import (
    PATHSPEC_VARIABLES,
    git,
    git_project,
    not_as_root,
    paste,
    snapshot,
)

# Where the folders of a test are. `either_place` changes it, `held` and the messages.
PLACE = "build/check"
STRICT: Final = "strict-gcc"
ASAN: Final = "asan"
BOTH: Final = (STRICT, ASAN)
# The name of a new record that a killed write has left.
LEFTOVER: Final = f"{RECORD}.0123456789abcdef"
LOOK: Final = "look into it, and move it away or remove it"
NO_PROOF: Final = f"{{asan}} is not empty, and no {RECORD} in it says that a check has made it; {LOOK}"
OTHER_PROOF: Final = (
    f"{{asan}} is not empty, and its {RECORD} is not that of a check of this project: it "
    f"names {{folder}} of the project {{project}}; {LOOK}"
)
IS_LINK: Final = (
    "{path} is a link, but a build of this command needs a folder of its own there; "
    "remove the link"
)
CHANGED: Final = (
    "{path} was changed by something else during this run; run the command again when "
    "nothing else changes it"
)


# The folder of the hook for a push.
PUSHES: Final = "build/pre-push"
held_by_the_hook: Final = partial(held, place=Path(PUSHES), words=HOOK)


@pytest.fixture(autouse=True)
def own_place(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Let a path from the current folder stay in the folder of the test too."""
    here = tmp_path / "here"
    here.mkdir()
    monkeypatch.chdir(here)
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    for name in [name for name in os.environ if name.startswith("GIT_")]:
        monkeypatch.delenv(name)
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", os.devnull)
    monkeypatch.setenv("GIT_CONFIG_SYSTEM", os.devnull)


@pytest.fixture(params=["check", "hook"])
def either_place(
    request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Run a test for the folders of `check`, and once more for those of the hook."""
    if request.param == "check":
        return
    here = sys.modules[__name__]
    monkeypatch.setattr(here, "PLACE", PUSHES)
    monkeypatch.setattr(here, "held", held_by_the_hook)
    for name, message in {"NO_PROOF": NO_PROOF, "OTHER_PROOF": OTHER_PROOF}.items():
        assert "a check" in message
        monkeypatch.setattr(here, name, message.replace("a check", "the hook"))


in_both_places: Final = pytest.mark.usefixtures("either_place")


@pytest.fixture
def project(tmp_path: Path) -> Path:
    folder = tmp_path / "demo"
    folder.mkdir()
    (folder / "CMakeLists.txt").write_text("project(demo)\n", encoding="utf-8")
    return folder


def a_file(path: Path, text: str = "mine") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def a_build(project: Path, name: str = ASAN, *, place: str | None = None) -> Path:
    """Make what a run of the tool has left in a build folder of a project."""
    folder = project / (place or PLACE) / name
    a_file(folder / "CMakeCache.txt", "A:STRING=1\n")
    a_file(folder / "src/main.o")
    write_record(folder, Record(project, accepted=True))
    return folder


def names(folder: Path) -> list[str]:
    return sorted(entry.name for entry in folder.iterdir())


def empty(
    project: Path,
    folders: Sequence[str] = (ASAN,),
    needed: Iterable[Path] = (),
    output: Output = Output(),  # noqa: B008 - it cannot change
) -> None:
    """Do what a run does before its first step."""
    with held(project, output) as found:
        found.look(folders, needed)
        found.empty()


def refusal(call: Callable[[], object]) -> tuple[Status, str]:
    with pytest.raises(ToolError) as error:
        call()
    return error.value.status, str(error.value)


@contextmanager
def nothing_changes(root: Path) -> Generator[None]:
    before = snapshot(root)
    yield
    assert snapshot(root) == before


# What stands above the first line that empties a folder.
EMPTIES: Final = "devflow4qt: empties what the last check has left:\n"
WOULD_EMPTY: Final = "devflow4qt: would empty what the last check has left:\n"


def find_line(folder: Path) -> str:
    return f"find {folder} -xdev -mindepth 1 '!' -path {folder}/{RECORD} -delete\n"


# What is emptied.


def test_a_new_project_gets_its_folders(project: Path) -> None:
    with held(project, Output()) as found:
        assert found.lock is None
        with nothing_changes(project):
            found.look(BOTH, ())
        found.empty()
        assert found.lock is not None
        assert os.path.samestat(os.fstat(found.lock), (project / "build/check").stat())
        for name in BOTH:
            found.begin(name)
    assert names(project / "build") == ["check"]
    assert names(project / "build/check") == [ASAN, STRICT]
    assert names(project / "build/check/asan") == []
    assert names(project / "build/check/strict-gcc") == []


def test_a_run_that_ends_before_emptying_makes_nothing(project: Path) -> None:
    with nothing_changes(project), held(project, Output()) as found:
        found.look(BOTH, ())


@pytest.fixture
def full(project: Path, tmp_path: Path) -> Path:
    """A folder of an earlier check with all that a build can leave in it."""
    folder = a_build(project)
    fetched = folder / "_deps/net-src"
    a_file(fetched / "net.cpp")
    git(fetched, "init", "--quiet")
    git(fetched, "add", "--all")
    git(fetched, "commit", "--quiet", "--message", "first")
    a_file(folder / "ext/build/CMakeCache.txt")
    write_record(folder / "ext/build", Record(fetched, accepted=True))
    a_file(folder / f"ext/{LEFTOVER}")
    outside = a_file(tmp_path / "outside/file").parent
    for name, target in {
        "to a file": outside / "file",
        "to a folder": outside,
        "to nothing": tmp_path / "nothing",
        "to itself": folder / "to itself",
        "above": project,
    }.items():
        (folder / name).symlink_to(target)
        (fetched / name).symlink_to(target)
    a_file(folder / "protected/below/file").chmod(0o400)
    (folder / "protected/below").chmod(0o500)
    (folder / "protected").chmod(0o500)
    os.mkfifo(folder / "pipe")
    (folder / "a\nb").mkdir()
    (folder / os.fsdecode(b"\xff")).mkdir()
    a_file(folder / os.fsdecode(b"\xff/\xfe"))
    a_file(folder / "-rf")
    return folder


def test_a_folder_of_an_earlier_check(
    full: Path, project: Path, tmp_path: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    a_build(project, STRICT)
    a_build(project, "dev", place="build")
    others = (
        tmp_path / "outside",
        project / "build/dev",
        project / "build/check/strict-gcc",
        project / "CMakeLists.txt",
    )
    before = [snapshot(other) for other in others]
    number = full.stat().st_ino
    with held(project, Output()) as found:
        found.look([ASAN], ())
        found.empty()
        found.begin(ASAN)
    assert names(full) == []
    assert (
        full.stat().st_ino == number
    )  # the lock and the builds would lose another one
    assert [snapshot(other) for other in others] == before
    assert capfd.readouterr() == ("", EMPTIES + find_line(full))


def test_all_folders_of_a_run(project: Path, capfd: pytest.CaptureFixture[str]) -> None:
    folders = [a_build(project, name) for name in BOTH]
    empty(project, BOTH)
    assert [names(folder) for folder in folders] == [[], []]
    assert capfd.readouterr() == ("", EMPTIES + "".join(map(find_line, folders)))


def test_a_folder_with_nothing_but_its_record(project: Path) -> None:
    folder = project / "build/check/asan"
    folder.mkdir(parents=True)
    write_record(folder, Record(project, accepted=False))
    empty(project)
    assert names(folder) == []


def test_a_folder_in_which_a_killed_run_has_begun_a_record(
    project: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    folder = a_file(project / f"build/check/asan/{LEFTOVER}").parent
    with held(project, Output()) as found:
        found.look([ASAN], ())
        found.empty()
        found.begin(ASAN)
    # Nothing goes without the proof whose folder it is; a build does not mind this file.
    assert names(folder) == [LEFTOVER]
    assert capfd.readouterr() == ("", "")


# Whose folder is it?


def moved(project: Path, tmp_path: Path) -> None:
    """The project is under another path now, as in a container."""
    old = tmp_path / "old"
    project.rename(old)
    a_build(old)
    old.rename(project)


def copied(project: Path, tmp_path: Path) -> None:
    old = tmp_path / "old"
    project.rename(old)
    a_build(old)
    shutil.copytree(old, project)


def in_a_container(project: Path, tmp_path: Path) -> None:
    """Its record names a path that nobody can look at here."""
    folder = a_build(project)
    (folder / RECORD).write_text(
        f"project: /work\nfolder: /work/{PLACE}/asan\nstate: accepted\n",
        encoding="utf-8",
    )


def with_a_path_that_is_none(project: Path, tmp_path: Path) -> None:
    folder = a_build(project)
    (folder / RECORD).write_text(
        f"project: /a\0b\nfolder: /a\0b/{PLACE}/asan\nstate: tried\n",
        encoding="utf-8",
    )


def behind_a_link(project: Path, tmp_path: Path) -> None:
    (tmp_path / "disk").mkdir()
    (project / "build").symlink_to(tmp_path / "disk")
    a_build(project)


def named_through_a_link(project: Path, tmp_path: Path) -> None:
    (tmp_path / "way").symlink_to(project)
    a_build(tmp_path / "way")


@in_both_places
@pytest.mark.parametrize(
    "prepare",
    [
        moved,
        copied,
        in_a_container,
        with_a_path_that_is_none,
        behind_a_link,
        named_through_a_link,
    ],
)
def test_a_folder_of_this_project(
    prepare: Callable[[Path, Path], None], project: Path, tmp_path: Path
) -> None:
    prepare(project, tmp_path)
    folder = project / f"{PLACE}/asan"
    assert (folder / "src/main.o").exists()
    empty(project)
    assert names(folder) == []


def only_files(project: Path, tmp_path: Path) -> str:
    a_file(project / f"{PLACE}/asan/notes")
    return NO_PROOF


def plain_cmake(project: Path, tmp_path: Path) -> str:
    folder = a_build(project)
    cache = (
        f"CMAKE_CACHEFILE_DIR:INTERNAL={folder}\n"
        f"CMAKE_HOME_DIRECTORY:INTERNAL={project}\n"
    )
    a_file(folder / "CMakeCache.txt", cache)
    (folder / RECORD).unlink()
    return NO_PROOF


def linked_record(project: Path, tmp_path: Path) -> str:
    folder = a_build(project)
    (folder / RECORD).rename(tmp_path / "record")
    (folder / RECORD).symlink_to(tmp_path / "record")
    return NO_PROOF


def folder_as_record(project: Path, tmp_path: Path) -> str:
    folder = a_build(project)
    (folder / RECORD).unlink()
    (folder / RECORD).mkdir()
    return NO_PROOF


def broken_record(project: Path, tmp_path: Path) -> str:
    a_file(a_build(project) / RECORD, f"project: {project}\n")
    return NO_PROOF


def record_without_its_folder(project: Path, tmp_path: Path) -> str:
    a_file(a_build(project) / RECORD, f"project: {project}\nstate: accepted\n")
    return NO_PROOF


def linked_leftover(project: Path, tmp_path: Path) -> str:
    folder = project / f"{PLACE}/asan"
    folder.mkdir(parents=True)
    (folder / LEFTOVER).symlink_to(a_file(tmp_path / "file"))
    return NO_PROOF


def leftover_that_leads_to_itself(project: Path, tmp_path: Path) -> str:
    link = project / f"{PLACE}/asan/{LEFTOVER}"
    link.parent.mkdir(parents=True)
    link.symlink_to(link)
    return NO_PROOF


def folder_as_leftover(project: Path, tmp_path: Path) -> str:
    (project / f"{PLACE}/asan/{LEFTOVER}").mkdir(parents=True)
    return NO_PROOF


def copy_of_dev(project: Path, tmp_path: Path) -> str:
    dev = a_build(project, "dev", place="build")
    shutil.copytree(dev, project / f"{PLACE}/asan")
    return OTHER_PROOF.format(asan="{asan}", folder=dev, project=project)


def copy_of_the_other_build(project: Path, tmp_path: Path) -> str:
    strict = a_build(project, STRICT)
    shutil.copytree(strict, project / f"{PLACE}/asan")
    return OTHER_PROOF.format(asan="{asan}", folder=strict, project=project)


def copy_of_dev_before_a_rename(project: Path, tmp_path: Path) -> str:
    old = tmp_path / "old"
    project.rename(old)
    dev = a_build(old, "dev", place="build")
    shutil.copytree(dev, old / f"{PLACE}/asan")
    old.rename(project)
    return OTHER_PROOF.format(asan="{asan}", folder=dev, project=old)


def shared_outside(project: Path, tmp_path: Path) -> str:
    """Two projects share a folder beside them for their builds."""
    (tmp_path / "disk").mkdir()
    first = tmp_path / "first"
    first.mkdir()
    for one in (first, project):
        (one / "build").symlink_to(tmp_path / "disk")
    folder = a_build(first)
    return OTHER_PROOF.format(asan="{asan}", folder=folder, project=first)


def shared_inside(project: Path, tmp_path: Path) -> str:
    """The builds of another work tree are in this one."""
    first = tmp_path / "first"
    first.mkdir()
    (project / "build").mkdir()
    (first / "build").symlink_to(project / "build")
    folder = a_build(first)
    return OTHER_PROOF.format(asan="{asan}", folder=folder, project=first)


def shared_with_one_that_was_renamed(project: Path, tmp_path: Path) -> str:
    first = tmp_path / "first"
    first.mkdir()
    (tmp_path / "disk").mkdir()
    for one in (first, project):
        (one / "build").symlink_to(tmp_path / "disk")
    folder = a_build(first)
    first.rename(tmp_path / "second")
    return OTHER_PROOF.format(asan="{asan}", folder=folder, project=first)


def copy_of_the_same_build_of_the_other_command(project: Path, tmp_path: Path) -> str:
    """The hook and `check` name their builds alike."""
    other = PUSHES if PLACE == "build/check" else "build/check"
    made = a_build(project, place=other)
    shutil.copytree(made, project / f"{PLACE}/asan")
    return OTHER_PROOF.format(asan="{asan}", folder=made, project=project)


def link_as_check(project: Path, tmp_path: Path) -> str:
    a_build(project)
    (project / PLACE).rename(tmp_path / "moved")
    (project / PLACE).symlink_to(tmp_path / "moved")
    return IS_LINK.format(path=project / PLACE)


def link_as_folder(project: Path, tmp_path: Path) -> str:
    """The folder behind the link has the right record."""
    a_build(project).rename(tmp_path / "moved")
    (project / f"{PLACE}/asan").symlink_to(tmp_path / "moved")
    return IS_LINK.format(path="{asan}")


def link_to_nothing(project: Path, tmp_path: Path) -> str:
    (project / PLACE).mkdir(parents=True)
    (project / f"{PLACE}/asan").symlink_to(tmp_path / "nothing")
    return IS_LINK.format(path="{asan}")


def check_that_leads_to_nothing(project: Path, tmp_path: Path) -> str:
    (project / "build").mkdir()
    (project / PLACE).symlink_to(tmp_path / "nothing")
    return IS_LINK.format(path=project / PLACE)


def file_as_folder(project: Path, tmp_path: Path) -> str:
    a_file(project / f"{PLACE}/asan")
    return (
        "cannot use {asan} as the build folder: Not a directory; "
        "remove what is in its way, or allow reading and writing there"
    )


def file_as_builds(project: Path, tmp_path: Path) -> str:
    a_file(project / "build")
    return (
        f"cannot use {project / PLACE} as the build folder: Not a directory; "
        "remove what is in its way, or allow reading and writing there"
    )


@in_both_places
@pytest.mark.parametrize("dry_run", [False, True], ids=["run", "dry run"])
@pytest.mark.parametrize(
    "prepare",
    [
        only_files,
        plain_cmake,
        linked_record,
        folder_as_record,
        broken_record,
        record_without_its_folder,
        linked_leftover,
        leftover_that_leads_to_itself,
        folder_as_leftover,
        copy_of_dev,
        copy_of_the_other_build,
        copy_of_dev_before_a_rename,
        copy_of_the_same_build_of_the_other_command,
        shared_outside,
        shared_inside,
        shared_with_one_that_was_renamed,
        link_as_check,
        link_as_folder,
        link_to_nothing,
        check_that_leads_to_nothing,
        file_as_folder,
        file_as_builds,
    ],
)
def test_a_folder_that_is_not_emptied(
    prepare: Callable[[Path, Path], str],
    dry_run: bool,
    project: Path,
    tmp_path: Path,
    capfd: pytest.CaptureFixture[str],
) -> None:
    message = prepare(project, tmp_path).format(asan=project / f"{PLACE}/asan")
    with nothing_changes(tmp_path):
        end = refusal(lambda: empty(project, output=Output(dry_run=dry_run)))
    assert end == (Status.WRONG, message)
    assert capfd.readouterr() == ("", "")


@in_both_places
def test_the_second_folder_is_refused_before_the_first_is_emptied(
    project: Path, tmp_path: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    a_build(project, STRICT)
    asan = a_file(project / f"{PLACE}/asan/notes").parent

    def run() -> None:
        with held(project, Output()) as found:
            try:
                found.look(BOTH, ())
            finally:
                found.empty()  # not even now

    with nothing_changes(tmp_path):
        assert refusal(run) == (Status.WRONG, NO_PROOF.format(asan=asan))
    assert capfd.readouterr() == ("", "")


@in_both_places
def test_a_second_look_that_fails_forgets_the_first(
    project: Path, tmp_path: Path
) -> None:
    a_build(project, STRICT)
    a_file(project / f"{PLACE}/asan/notes")
    with nothing_changes(tmp_path), held(project, Output()) as found:
        found.look([STRICT], ())
        assert refusal(lambda: found.look([ASAN], ()))[0] is Status.WRONG
        found.empty()


@in_both_places
@not_as_root
@pytest.mark.parametrize(
    ("closed", "message"),
    [
        (
            "asan",
            "cannot use {} as the build folder: Permission denied; "
            "remove what is in its way, or allow reading and writing there",
        ),
        (
            f"asan/{RECORD}",
            "cannot read {}: Permission denied; allow reading it",
        ),
    ],
)
def test_a_folder_that_cannot_be_read(closed: str, message: str, project: Path) -> None:
    a_build(project)
    path = project / PLACE / closed
    mode = path.stat().st_mode
    path.chmod(0)
    try:
        end = refusal(lambda: empty(project))
    finally:
        path.chmod(mode)
    assert end == (Status.WRONG, message.format(path))
    assert (project / f"{PLACE}/asan/src/main.o").exists()


@in_both_places
def test_a_message_stays_one_line(tmp_path: Path) -> None:
    project = tmp_path / "a\nb"
    folder = a_file(project / f"{PLACE}/asan/notes").parent
    _, message = refusal(lambda: empty(project))
    assert message == NO_PROOF.format(asan=repr(str(folder)))


# What git knows.


@in_both_places
@pytest.mark.parametrize("where", ["the project", "above it", "the folder itself"])
def test_a_file_that_git_knows(where: str, project: Path, tmp_path: Path) -> None:
    """The repository needs no commit for that."""
    folder = a_build(project)
    known = a_file(folder / "a b/tool.sh")
    roots = {"the project": project, "above it": tmp_path, "the folder itself": folder}
    root = roots[where]
    git(root, "init", "--quiet")
    git(root, "add", "--force", str(known))
    with nothing_changes(project):
        end = refusal(lambda: empty(project))
    assert end == (
        Status.WRONG,
        f"{folder} cannot be emptied, because git knows a b/tool.sh in it; "
        "move that to another place with git mv",
    )


@in_both_places
def test_a_file_that_git_knows_behind_a_link(project: Path, tmp_path: Path) -> None:
    """The repository is around the disk to which `build` leads, not around the link."""
    repository = tmp_path / "repository"
    (repository / "disk").mkdir(parents=True)
    (project / "build").symlink_to(repository / "disk")
    a_build(project)
    git(repository, "init", "--quiet")
    git(repository, "add", "--force", f"disk/{Path(PLACE).name}/asan/src/main.o")
    with nothing_changes(tmp_path):
        status, message = refusal(lambda: empty(project))
    assert status is Status.WRONG
    assert "git knows src/main.o in it" in message


@in_both_places
def test_a_file_that_only_the_nearest_repository_knows(
    project: Path, tmp_path: Path
) -> None:
    folder = a_build(project)
    in_a_repository(project)
    git(project, "add", "--force", str(folder / "src/main.o"))
    git(tmp_path, "init", "--quiet")
    with nothing_changes(tmp_path):
        status, message = refusal(lambda: empty(project))
    assert status is Status.WRONG
    assert "git knows src/main.o in it" in message


@in_both_places
@pytest.mark.parametrize("inner", ["the folder itself", "the project"])
def test_a_file_that_only_an_outer_repository_knows(
    inner: str, project: Path, tmp_path: Path
) -> None:
    """The one that is nearest answers with an empty list."""
    folder = a_build(project)
    known = a_file(folder / "a b/notes")
    outer = project if inner == "the folder itself" else tmp_path
    git(outer, "init", "--quiet")
    git(outer, "add", "--force", str(known))
    git(folder if inner == "the folder itself" else project, "init", "--quiet")
    with nothing_changes(tmp_path):
        end = refusal(lambda: empty(project))
    assert end == (
        Status.WRONG,
        f"{folder} cannot be emptied, because git knows a b/notes in it; "
        "move that to another place with git mv",
    )


@in_both_places
def test_a_repository_whose_work_tree_is_not_beside_it(tmp_path: Path) -> None:
    """Its names begin in the work tree, and not in the folder that has `.git`."""
    outer = tmp_path / "outer"
    project = outer / "work/demo"
    known = a_file(a_build(project) / "notes")
    git(outer, "init", "--quiet")
    git(outer, "config", "core.worktree", str(outer / "work"))
    git(outer / "work", f"--git-dir={outer}/.git", "add", "--force", str(known))
    git(project, "init", "--quiet")
    with nothing_changes(tmp_path):
        status, message = refusal(lambda: empty(project))
    assert status is Status.WRONG
    assert f"git knows demo/{PLACE}/asan/notes in it" in message


@in_both_places
def test_an_outer_repository_that_gives_no_answer(
    project: Path, tmp_path: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    """The printed line has the same end in the folder of the project."""
    folder = a_build(project)
    in_a_repository(project)
    a_file(tmp_path / ".git", "gitdir: /none/of/these\n")
    with nothing_changes(tmp_path):
        end = refusal(lambda: empty(project))
    assert end == (
        Status.FAILED,
        f"git does not say whether it knows a file in {folder}; see its message above",
    )
    line, _, message = capfd.readouterr().err.partition("\n")
    assert message.startswith("fatal: ")  # the rest depends on the version of git
    pasted = subprocess.run(
        ["sh", "-c", line], cwd=project, capture_output=True, text=True, check=False
    )
    assert (pasted.returncode, pasted.stderr) == (128, message)


@in_both_places
def test_a_dry_run_starts_no_program_that_the_settings_of_git_name(
    project: Path, tmp_path: Path
) -> None:
    """Git starts the one of `core.fsmonitor` to look for changes."""
    a_build(project)
    in_a_repository(project)
    log = tmp_path / "log"
    program = a_file(tmp_path / "monitor", f"#!/bin/sh\necho started >>'{log}'\n")
    program.chmod(0o755)
    git(project, "config", "core.fsmonitor", str(program))
    git(project, "ls-files")
    assert log.exists()  # so git would start it
    log.unlink()
    empty(project, output=Output(dry_run=True))
    assert not log.exists()


@in_both_places
def test_a_project_that_is_a_submodule(project: Path, tmp_path: Path) -> None:
    """The outer repository knows only the submodule, and nothing in it."""
    in_a_repository(project)
    git(project, "commit", "--quiet", "--message", "first")
    git(tmp_path, "init", "--quiet")
    git(tmp_path, "submodule", "--quiet", "add", "./demo", "demo")
    folder = a_build(project)
    empty(project)
    assert names(folder) == []


@in_both_places
def test_a_submodule_in_the_folder(project: Path, tmp_path: Path) -> None:
    """The project says that it is there, so it is no part of a build."""
    folder = a_build(project)
    in_a_repository(project)
    git_project(folder / "dep")
    git(project, "add", "--force", str(folder / "dep"))
    with nothing_changes(tmp_path):
        status, message = refusal(lambda: empty(project))
    assert status is Status.WRONG
    assert "git knows dep in it" in message


@in_both_places
def test_a_name_that_git_could_take_for_a_pattern(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Nor does a variable of the caller change how git reads it."""
    project = tmp_path / ":(top)d*"
    a_build(tmp_path / "demo")
    folder = a_build(project)
    git(tmp_path, "init", "--quiet")
    git(tmp_path, "add", "--force", "demo")
    empty(project)
    assert names(folder) == []

    a_build(project)
    git(tmp_path, "add", "--force", ".")
    monkeypatch.setenv("GIT_LITERAL_PATHSPECS", "1")
    status, message = refusal(lambda: empty(project))
    assert status is Status.WRONG
    assert "git knows CMakeCache.txt in it" in message


@in_both_places
@pytest.mark.parametrize("name", ["d*", "d?mo", "d[e]mo"])
def test_a_project_whose_name_is_a_pattern_of_another(
    name: str, tmp_path: Path
) -> None:
    """As a pattern, the path of the folder would name a file of `demo`."""
    a_file(tmp_path / f"demo/{PLACE}/asan")
    folder = a_build(tmp_path / name)
    git(tmp_path, "init", "--quiet")
    git(tmp_path, "add", "--force", "demo")
    empty(tmp_path / name)
    assert names(folder) == []


def in_a_repository(project: Path) -> None:
    git(project, "init", "--quiet")
    git(project, "add", "CMakeLists.txt")


@in_both_places
def test_files_that_git_knows_beside_the_folder(project: Path) -> None:
    folder = a_build(project)
    in_a_repository(project)
    empty(project)
    assert names(folder) == []


@in_both_places
@pytest.mark.parametrize("variable", PATHSPEC_VARIABLES)
def test_a_variable_that_changes_how_git_reads_a_name(
    variable: str, project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Git refuses each of them beside `--literal-pathspecs`."""
    folder = a_build(project)
    in_a_repository(project)
    monkeypatch.setenv(variable, "1")
    empty(project)
    assert names(folder) == []


@in_both_places
def test_the_variables_of_a_hook_name_no_other_repository(
    project: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    folder = a_build(project)
    git(project, "init", "--quiet")
    git(project, "add", "--force", str(folder / "src/main.o"))
    other = tmp_path / "other"
    other.mkdir()
    git(other, "init", "--quiet")
    monkeypatch.setenv("GIT_DIR", str(other / ".git"))
    monkeypatch.setenv("GIT_WORK_TREE", str(other))
    monkeypatch.setenv("GIT_INDEX_FILE", str(other / ".git/index"))
    status, message = refusal(lambda: empty(project))
    assert status is Status.WRONG
    assert "git knows src/main.o in it" in message


@in_both_places
@pytest.mark.parametrize("dry_run", [False, True], ids=["run", "dry run"])
def test_git_that_is_not_there(
    dry_run: bool, project: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    folder = a_build(project)
    in_a_repository(project)
    monkeypatch.setenv("PATH", str(tmp_path / "nothing"))
    with nothing_changes(tmp_path):
        end = refusal(lambda: empty(project, output=Output(dry_run=dry_run)))
    assert end == (
        Status.MISSING,
        "git is not there, and only git tells whether it knows a file in "
        f"{folder}; install git, or move that folder away",
    )


@in_both_places
@pytest.mark.parametrize("has_repository", [False, True])
def test_nobody_asks_git_without_need(
    has_repository: bool,
    project: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Outside of a repository git knows no file, and in an empty folder there is none."""
    folder = project / f"{PLACE}/asan"
    if has_repository:
        folder.mkdir(parents=True)
        in_a_repository(project)
    else:
        a_build(project)
    monkeypatch.setenv("PATH", str(tmp_path / "nothing"))
    empty(project, BOTH)
    assert names(folder) == []


@in_both_places
def test_git_that_refuses_the_repository(
    project: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    folder = a_build(project)
    in_a_repository(project)
    monkeypatch.setenv("GIT_TEST_ASSUME_DIFFERENT_OWNER", "1")
    with nothing_changes(tmp_path):
        end = refusal(lambda: empty(project))
    assert end == (
        Status.FAILED,
        f"git does not say whether it knows a file in {folder}; see its message above",
    )
    out, err = capfd.readouterr()
    assert out == ""
    assert f"git config --global --add safe.directory {project}" in err


@in_both_places
def test_git_that_does_not_start(
    project: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    a_build(project)
    in_a_repository(project)
    a_file(tmp_path / "bin/git", "").chmod(0o755)
    monkeypatch.setenv("PATH", str(tmp_path / "bin"))
    with nothing_changes(tmp_path):
        status, message = refusal(lambda: empty(project))
    assert status is Status.FAILED
    assert message.startswith("cannot start git: ")


# What is mounted.


def a_mount(tmp_path: Path, place: Path | None = None) -> Path:
    """Write what the system says about its mounts, one of them at this place."""
    lines = [
        r"22 1 8:1 / / rw,relatime shared:1 - ext4 /dev/sda1 rw",
        r"23 22 0:5 / /with\040a\011tab\134 rw shared:2 - tmpfs tmpfs rw",
    ]
    if place:
        text = str(place).replace("\\", r"\134").replace(" ", r"\040")
        lines.append(rf"24 22 8:1 /disk {text} rw shared:1 - ext4 /dev/sda1 rw")
    return a_file(tmp_path / "mountinfo", "".join(f"{line}\n" for line in lines))


@in_both_places
@pytest.mark.parametrize("is_empty", [False, True], ids=["with files", "empty"])
@pytest.mark.parametrize("below", [".", "a b", "_deps/x\\y/z"])
def test_a_mounted_folder(
    below: str,
    is_empty: bool,
    project: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    folder = project / f"{PLACE}/asan"
    if is_empty:
        folder.mkdir(parents=True)
    else:
        a_build(project)
    info = a_mount(tmp_path, folder / below)
    monkeypatch.setattr(check_folders, "_MOUNTS", info)
    with nothing_changes(tmp_path):
        end = refusal(lambda: empty(project))
    assert end == (
        Status.WRONG,
        f"{folder} cannot be emptied, because {folder / below} is mounted there; "
        "unmount it",
    )


@in_both_places
def test_a_mount_behind_a_link(
    project: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    behind_a_link(project, tmp_path)
    mount = tmp_path / f"disk/{Path(PLACE).name}/asan/x"
    monkeypatch.setattr(check_folders, "_MOUNTS", a_mount(tmp_path, mount))
    status, message = refusal(lambda: empty(project))
    assert status is Status.WRONG
    assert f"because {mount} is mounted there" in message


@in_both_places
def test_a_mount_in_a_project_with_a_return_in_its_name(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Only a line break ends a line of the mounts; the system writes this one as it is."""
    folder = a_build(tmp_path / "de\rmo")
    info = a_mount(tmp_path, folder / "x")
    monkeypatch.setattr(check_folders, "_MOUNTS", info)
    with nothing_changes(tmp_path):
        end = refusal(lambda: empty(tmp_path / "de\rmo"))
    assert end == (
        Status.WRONG,
        f"{str(folder)!r} cannot be emptied, because {str(folder / 'x')!r} is mounted "
        "there; unmount it",
    )


@in_both_places
@pytest.mark.parametrize(
    "place", ["build", "build/check", "build/check/strict-gcc", "build/check/asan2"]
)
def test_a_mount_beside_or_above_the_folder(
    place: str, project: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    folder = a_build(project)
    info = a_mount(tmp_path, project / place.replace("build/check", PLACE))
    monkeypatch.setattr(check_folders, "_MOUNTS", info)
    empty(project)
    assert names(folder) == []


@in_both_places
def test_a_system_that_does_not_tell_its_mounts(
    project: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    info = tmp_path / "nothing"
    monkeypatch.setattr(check_folders, "_MOUNTS", info)
    (project / f"{PLACE}/strict-gcc").mkdir(parents=True)
    empty(project, [STRICT])  # there is nothing to lose
    folder = a_build(project)
    with nothing_changes(tmp_path):
        end = refusal(lambda: empty(project))
    assert end == (
        Status.WRONG,
        f"{folder} cannot be emptied, because {info} does not say what is mounted "
        f"there; {LOOK}",
    )


# What the run needs.


@in_both_places
@pytest.mark.parametrize("below", [".", "src"])
def test_the_current_folder_is_not_emptied(
    below: str, project: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    folder = a_build(project)
    monkeypatch.chdir(folder / below)
    with nothing_changes(tmp_path):
        end = refusal(lambda: empty(project))
    assert end == (
        Status.WRONG,
        f"{folder} cannot be emptied, because the current folder is in it; "
        f"change into another one, such as {project}",
    )


@in_both_places
def test_the_current_folder_behind_a_link_is_not_emptied(
    project: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    behind_a_link(project, tmp_path)
    folder = project / f"{PLACE}/asan"
    monkeypatch.chdir(folder)
    with nothing_changes(tmp_path):
        status, message = refusal(lambda: empty(project))
    assert status is Status.WRONG
    assert "because the current folder is in it" in message


def needed_refusal(folder: Path, needed: Path) -> tuple[Status, str]:
    return (
        Status.WRONG,
        f"{folder} cannot be emptied, because this run needs {needed}, which is in it; "
        "move that to another place",
    )


@in_both_places
def test_what_a_run_needs_is_not_removed(project: Path, tmp_path: Path) -> None:
    folder = a_build(project)
    a_file(folder / "qt/lib/cmake/Qt6/Qt6Config.cmake")
    (tmp_path / "qt").symlink_to(folder / "qt")
    (project / "back").symlink_to(project / "CMakeLists.txt")
    around = folder / "src/way"
    around.symlink_to(tmp_path / "here")
    for needed in (folder, folder / "qt", tmp_path / "qt/lib", around):
        others = (project / "back", tmp_path / "not there", folder / "not there")
        with nothing_changes(tmp_path):
            end = refusal(partial(empty, project, [ASAN], [*others, needed]))
        assert end == needed_refusal(folder, needed)


@in_both_places
def test_a_path_that_is_only_needed_once(project: Path, tmp_path: Path) -> None:
    """The paths can come from an iterator, and count for each folder."""
    a_build(project, STRICT)
    folder = a_build(project)
    needed = folder / "src"
    with nothing_changes(tmp_path):
        end = refusal(lambda: empty(project, BOTH, iter([needed])))
    assert end == needed_refusal(folder, needed)


@in_both_places
def test_what_a_run_needs_elsewhere_does_not_matter(
    project: Path, tmp_path: Path
) -> None:
    folder = a_build(project)
    beside = a_file(project / f"{PLACE}/asan2/file")
    empty(project, needed=[beside, project, tmp_path / "x\0y", project / "build"])
    assert names(folder) == []


@in_both_places
def test_the_programs_of_the_tool_are_not_removed(
    project: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    folder = a_build(project)
    monkeypatch.setenv("XDG_DATA_HOME", str(folder / "data"))
    a_file(programs_folder() / "cmake/bin/cmake")
    with nothing_changes(tmp_path):
        end = refusal(lambda: empty(project))
    assert end == needed_refusal(folder, programs_folder())


@in_both_places
def test_a_project_in_the_folder_is_not_removed(tmp_path: Path) -> None:
    """`build` can lead to a folder in which the project itself is."""
    project = tmp_path / Path(PLACE).name / "asan/demo"
    project.mkdir(parents=True)
    (project / "build").symlink_to(tmp_path)
    folder = a_build(project)
    with nothing_changes(tmp_path):
        end = refusal(lambda: empty(project))
    assert end == needed_refusal(folder, project)


@pytest.mark.parametrize("named", [False, True], ids=["cache", "option"])
def test_a_toolchain_file_of_the_folder(named: bool, project: Path) -> None:
    """Only one that this run names is needed: a build can fetch its own, as vcpkg does."""
    folder = a_build(project)
    toolchain = a_file(folder / "_deps/vcpkg/vcpkg.cmake")
    a_file(folder / "CMakeCache.txt", f"CMAKE_TOOLCHAIN_FILE:FILEPATH={toolchain}\n")
    chosen = Build(project, Path("build/check/asan"))
    defines = [f"CMAKE_TOOLCHAIN_FILE={toolchain}"] if named else []
    needed = list(needed_paths(chosen, Arguments("check", defines=defines)))
    assert Path(sys.executable) in needed
    if named:
        end = refusal(lambda: empty(project, needed=needed))
        assert end == needed_refusal(folder, toolchain)
    else:
        empty(project, needed=needed)
        assert names(folder) == []


@pytest.mark.parametrize(
    ("name", "value", "needed"),
    [
        ("CMAKE_TOOLCHAIN_FILE", "{folder}/tools/file", "tools/file"),
        ("CMAKE_TOOLCHAIN_FILE", "build/check/asan/tools/file", "tools/file"),
        # CMake looks for it in the build folder first.
        ("CMAKE_TOOLCHAIN_FILE", "tools/file", "tools/file"),
        ("CMAKE_TOOLCHAIN_FILE", "~/tools/file", "tools/file"),
        ("CMAKE_PREFIX_PATH", "/none:{folder}/tools", "tools"),
        ("CMAKE_PREFIX_PATH", "/none:~/tools", "tools"),
        ("Qt6_DIR", "{folder}/tools", "tools"),
        ("QT_DIR", "{folder}/tools", "tools"),
        ("Qt6_ROOT", "/none:{folder}/tools", "tools"),
        ("QT_ROOT", "{folder}/tools", "tools"),
        ("CC", "{folder}/tools/file -m64", "tools/file"),
        ("CXX", "ccache {folder}/tools/file", "tools/file"),
        ("CXX", "{folder}/my tools/file", "my tools/file"),
        ("CXX", "~/tools/file -m64", "tools/file"),  # a command with `~`
        ("CC", "gcc-of-the-folder -m64", "tools/gcc-of-the-folder"),
        ("CXX", '"{folder}/my tools/file" -m64', "my tools/file"),
        ("CXX", "{folder}/my\\ tools/file -m64", "my tools/file"),
        ("CXX", "{folder}/tools/file -DX=it's", "tools/file"),  # no words of a shell
        ("CMAKE_CXX_COMPILER_LAUNCHER", "{folder}/tools/file", "tools/file"),
        ("CMAKE_C_COMPILER_LAUNCHER", "env;{folder}/my tools/file", "my tools/file"),
        (
            "CMAKE_CXX_COMPILER_LAUNCHER",
            "env '{folder}/my tools/file'",
            "my tools/file",
        ),
        (
            "CMAKE_C_COMPILER_LAUNCHER",
            "A=1;gcc-of-the-folder",
            "tools/gcc-of-the-folder",
        ),
        ("CMAKE_INCLUDE_PATH", "/none:{folder}/tools", "tools"),
        ("CMAKE_LIBRARY_PATH", "{folder}/tools", "tools"),
        ("CMAKE_PROGRAM_PATH", "{folder}/tools", "tools"),
        ("Boost_ROOT", "{folder}/tools", "tools"),
        ("BOOST_ROOT", "{folder}/tools", "tools"),
        ("fmt_DIR", "{folder}/tools", "tools"),
    ],
)
def test_what_a_variable_of_the_caller_names(
    *,
    name: str,
    value: str,
    needed: str,
    project: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """CMake reads it for a new folder, so the run needs what it names."""
    folder = a_build(project)
    a_file(folder / "tools/file")
    a_file(folder / "my tools/file")
    a_file(folder / "tools/gcc-of-the-folder").chmod(0o755)
    monkeypatch.setenv("HOME", str(folder))
    monkeypatch.setenv("PATH", f"{os.environ['PATH']}{os.pathsep}{folder}/tools")
    monkeypatch.setenv(name, value.format(folder=folder))
    chosen = Build(project, Path("build/check/asan"))
    with nothing_changes(tmp_path):
        paths = list(needed_paths(chosen, Arguments("check")))
        end = refusal(lambda: empty(project, needed=paths))
    assert end == needed_refusal(folder, folder / needed)


@pytest.mark.parametrize(
    ("value", "needed"),
    [
        ("env;{folder}/my tools/file", "my tools/file"),
        ("env;'{folder}/my tools/file'", "my tools/file"),
        ("gcc-of-the-folder", "tools/gcc-of-the-folder"),
    ],
)
@pytest.mark.parametrize("by", ["preset", "environment of a preset", "option"])
def test_a_launcher_of_the_compiler(
    *,
    by: str,
    value: str,
    needed: str,
    project: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Its program can stand behind quotes, or be found by `PATH`."""
    folder = a_build(project)
    a_file(folder / "my tools/file")
    a_file(folder / "tools/gcc-of-the-folder").chmod(0o755)
    monkeypatch.setenv("PATH", f"{os.environ['PATH']}{os.pathsep}{folder}/tools")
    name = "CMAKE_CXX_COMPILER_LAUNCHER"
    launcher = {name: value.format(folder=folder)}
    preset = Preset(
        name=ASAN,
        folder=folder,
        values=launcher if by == "preset" else {},
        environment=launcher if by == "environment of a preset" else {},
        changes={},
        untold=(),
    )
    defines = [f"{name}={launcher[name]}"] if by == "option" else []
    chosen = Build(project, Path("build/check/asan"), preset=preset)
    paths = list(needed_paths(chosen, Arguments("check", defines=defines)))
    with nothing_changes(tmp_path):
        end = refusal(lambda: empty(project, needed=paths))
    assert end == needed_refusal(folder, folder / needed)


def test_a_variable_of_the_caller_that_cmake_does_not_read(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    folder = a_build(project)
    monkeypatch.setenv("NOTES", str(folder / "src/main.o"))
    chosen = Build(project, Path("build/check/asan"))
    empty(project, needed=needed_paths(chosen, Arguments("check")))
    assert names(folder) == []


@pytest.mark.parametrize(
    ("variable", "of_the_caller", "of_the_preset", "needed"),
    [
        ("Qt6_DIR", "{folder}/tools", {"CC": "gcc"}, "tools"),
        # The value of the preset is the one that CMake gets.
        ("CC", "/none/gcc", {"CC": "{folder}/tools/file"}, "tools/file"),
    ],
    ids=["beside a preset", "replaced by a preset"],
)
def test_a_variable_of_the_caller_and_the_environment_of_a_preset(
    *,
    variable: str,
    of_the_caller: str,
    of_the_preset: dict[str, str],
    needed: str,
    project: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    folder = a_build(project)
    a_file(folder / "tools/file")
    monkeypatch.setenv(variable, of_the_caller.format(folder=folder))
    environment = {
        name: value.format(folder=folder) for name, value in of_the_preset.items()
    }
    preset = Preset(
        name=ASAN,
        folder=folder,
        values={},
        environment=environment,
        changes={},
        untold=(),
    )
    chosen = Build(project, Path("build/check/asan"), preset=preset)
    paths = list(needed_paths(chosen, Arguments("check")))
    with nothing_changes(tmp_path):
        end = refusal(lambda: empty(project, needed=paths))
    assert end == needed_refusal(folder, folder / needed)


def test_an_option_that_names_the_home_folder(
    project: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The shell leaves `~` in the value of `-D` as it is, and CMake replaces it."""
    folder = a_build(project)
    toolchain = a_file(folder / "tools/file")
    monkeypatch.setenv("HOME", str(project))
    defines = ["CMAKE_TOOLCHAIN_FILE=~/build/check/asan/tools/file"]
    chosen = Build(project, Path("build/check/asan"))
    paths = list(needed_paths(chosen, Arguments("check", defines=defines)))
    with nothing_changes(tmp_path):
        end = refusal(lambda: empty(project, needed=paths))
    assert end == needed_refusal(folder, toolchain)


# While something else changes the folders.


def exchange(folder: Path, away: Path) -> dict[str, tuple[int, bytes]]:
    """Put another folder in the place of one, and return what is in it."""
    folder.rename(away)
    a_file(folder / "precious/file")
    return snapshot(folder)


def test_a_folder_that_is_exchanged_before_it_is_emptied(
    project: Path, tmp_path: Path
) -> None:
    folder = a_build(project)
    before = snapshot(folder)
    with held(project, Output()) as found:
        found.look([ASAN], ())
        there = exchange(folder, tmp_path / "kept")
        end = refusal(found.empty)
    assert end == (Status.FAILED, CHANGED.format(path=folder))
    assert snapshot(folder) == there
    assert snapshot(tmp_path / "kept") == before


@pytest.mark.parametrize("call", ["unlink", "rmdir", "scandir"])
def test_a_folder_that_is_exchanged_while_it_is_emptied(
    call: str, project: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The removal goes on in the folder of the check, wherever it is now."""
    folder = a_build(project)
    there: list[dict[str, tuple[int, bytes]]] = []
    real = getattr(os, call)

    def exchanging(*arguments: object, **options: object) -> object:
        monkeypatch.setattr(os, call, real)
        there.append(exchange(folder, tmp_path / "moved"))
        return real(*arguments, **options)

    with held(project, Output()) as found:
        found.look([ASAN], ())
        monkeypatch.setattr(os, call, exchanging)
        found.empty()
        end = refusal(lambda: found.begin(ASAN))
    assert end == (Status.FAILED, CHANGED.format(path=folder))
    assert [snapshot(folder)] == there
    assert names(tmp_path / "moved") == []


def test_a_folder_that_becomes_a_link_while_it_is_emptied(
    project: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A folder in the build was listed, and a link is there when it is opened."""
    folder = a_build(project)
    outside = a_file(tmp_path / "outside/file").parent
    before = snapshot(outside)
    real = os.open

    def exchanging(path: str, *arguments: int, **options: int) -> int:
        if path == "src" and not (folder / "src").is_symlink():
            (folder / "src").rename(tmp_path / "src")
            (folder / "src").symlink_to(outside)
        return real(path, *arguments, **options)

    monkeypatch.setattr(os, "open", exchanging)
    end = refusal(lambda: empty(project))
    assert end == (
        Status.FAILED,
        f"cannot remove {folder / 'src'}: Not a directory; allow it, or remove that "
        "yourself, and run the command again",
    )
    assert snapshot(outside) == before
    assert names(tmp_path / "src") == ["main.o"]
    assert read_record(folder) is not None


def test_a_folder_that_comes_after_the_look(project: Path) -> None:
    folder = project / "build/check/asan"
    with held(project, Output()) as found:
        found.look([ASAN], ())
        a_file(folder / "file")
        end = refusal(found.empty)
    assert end == (Status.FAILED, CHANGED.format(path=folder))
    assert names(folder) == ["file"]


def test_a_file_that_comes_after_the_look_goes_too(project: Path) -> None:
    """On Btrfs an open folder does not show it without more ado."""
    folder = a_build(project)
    with held(project, Output()) as found:
        found.look([ASAN], ())
        a_file(folder / "file")
        a_file(folder / "folder/file")
        found.empty()
    assert names(folder) == []


def test_a_file_that_comes_into_an_empty_folder_after_the_look(project: Path) -> None:
    folder = project / "build/check/asan"
    folder.mkdir(parents=True)
    with held(project, Output()) as found:
        found.look([ASAN], ())
        a_file(folder / "file")
        found.empty()
        assert names(folder) == ["file"]
        status, message = refusal(lambda: found.begin(ASAN))
    assert status is Status.FAILED
    assert message.startswith(f"{folder / 'file'} has come into the build folder ")


def test_a_check_folder_that_is_exchanged_before_the_look(
    project: Path, tmp_path: Path
) -> None:
    """The look goes on in the folder that has the lock, and another one stays."""
    a_build(project)
    with held(project, Output()) as found:
        (project / "build/check").rename(tmp_path / "kept")
        folder = a_build(project)
        there = snapshot(folder)
        found.look([ASAN], ())
        end = refusal(found.empty)
    assert end == (Status.FAILED, CHANGED.format(path=folder))
    assert snapshot(folder) == there


def test_a_check_folder_that_is_exchanged_before_a_folder_is_made(
    project: Path, tmp_path: Path
) -> None:
    check = project / "build/check"
    check.mkdir(parents=True)
    with held(project, Output()) as found:
        found.look([ASAN], ())
        check.rename(tmp_path / "kept")
        check.mkdir()
        found.empty()
        end = refusal(lambda: found.begin(ASAN))
    assert end == (Status.FAILED, CHANGED.format(path=check))
    assert names(check) == []
    assert names(tmp_path / "kept") == [ASAN]


def test_the_record_is_that_of_the_open_folder(
    project: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A folder with a proof takes the place of one without, as its record is read."""
    a_build(project).rename(tmp_path / "proven")
    folder = a_file(project / "build/check/asan/notes").parent
    real = read_record_in

    def exchanging(number: int, path: Path) -> Record | None:
        folder.rename(tmp_path / "unproven")
        (tmp_path / "proven").rename(folder)
        return real(number, path)

    monkeypatch.setattr(check_folders, "read_record_in", exchanging)
    end = refusal(lambda: empty(project))
    assert end == (Status.WRONG, NO_PROOF.format(asan=folder))
    assert names(tmp_path / "unproven") == ["notes"]


def test_a_record_is_opened_in_the_open_folder(
    project: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The folder is exchanged between the look at its record and the opening."""
    a_build(project).rename(tmp_path / "proven")
    folder = project / "build/check/asan"
    strict = a_build(project, STRICT).rename(folder)
    real = os.stat

    def exchanging(
        path: str, *, dir_fd: int | None = None, follow_symlinks: bool = True
    ) -> os.stat_result:
        status = real(path, dir_fd=dir_fd, follow_symlinks=follow_symlinks)
        if path == RECORD and not (tmp_path / "unproven").exists():
            strict.rename(tmp_path / "unproven")
            (tmp_path / "proven").rename(folder)
        return status

    monkeypatch.setattr(os, "stat", exchanging)
    end = refusal(lambda: empty(project))
    made = project / "build/check" / STRICT
    message = OTHER_PROOF.format(asan=folder, folder=made, project=project)
    assert end == (Status.WRONG, message)


@not_as_root
def test_rights_are_given_to_the_open_folder_only(
    project: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Another folder takes the place while a protected one in it is made writable."""
    folder = a_build(project)
    (folder / "src").chmod(0o500)
    real = os.access

    def exchanging(path: str, mode: int, *, dir_fd: int | None = None) -> bool:
        allowed = real(path, mode, dir_fd=dir_fd)
        if path == "." and not (tmp_path / "moved").exists():
            folder.rename(tmp_path / "moved")
            (folder / "src").mkdir(parents=True)
            (folder / "src").chmod(0o500)
        return allowed

    monkeypatch.setattr(os, "access", exchanging)
    try:
        empty(project)
        assert stat.S_IMODE((folder / "src").stat().st_mode) == 0o500
    finally:
        (folder / "src").chmod(0o700)
    assert names(tmp_path / "moved") == []


def test_a_record_that_becomes_a_link_while_it_is_read(
    project: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The record was a file, and a link is there when it is opened."""
    folder = a_build(project)
    real = os.stat

    def exchanging(
        path: str, *, dir_fd: int | None = None, follow_symlinks: bool = True
    ) -> os.stat_result:
        status = real(path, dir_fd=dir_fd, follow_symlinks=follow_symlinks)
        if path == RECORD and not (folder / RECORD).is_symlink():
            (folder / RECORD).rename(tmp_path / "record")
            (folder / RECORD).symlink_to(tmp_path / "record")
        return status

    monkeypatch.setattr(os, "stat", exchanging)
    end = refusal(lambda: empty(project))
    assert end == (
        Status.WRONG,
        f"cannot read {folder / RECORD}: Too many levels of symbolic links; "
        "allow reading it",
    )
    assert (folder / "src/main.o").exists()


def test_a_pipe_is_no_record(project: Path) -> None:
    folder = a_build(project)
    record = folder / RECORD
    content = record.read_bytes()
    record.unlink()
    os.mkfifo(record)
    # Who reads the pipe gets a good record, and does not wait for ever.
    writer = threading.Thread(target=record.write_bytes, args=(content,), daemon=True)
    writer.start()
    try:
        end = refusal(lambda: empty(project))
    finally:
        if record.is_fifo():  # let the writer end that still waits
            reader = os.open(record, os.O_RDONLY | os.O_NONBLOCK)
            writer.join(LIMIT_S)
            os.close(reader)
    assert end == (Status.WRONG, NO_PROOF.format(asan=folder))


@pytest.fixture
def as_on_btrfs(monkeypatch: pytest.MonkeyPatch) -> None:
    """Let an open folder list only what was there when it was opened or rewound."""
    known: dict[int, set[str]] = {}
    real_open, real_lseek, real_scandir = os.open, os.lseek, os.scandir

    def opened(path: str, *arguments: int, **options: int) -> int:
        number = real_open(path, *arguments, **options)
        known.pop(number, None)
        if stat.S_ISDIR(os.fstat(number).st_mode):
            known[number] = set(os.listdir(number))  # noqa: PTH208
        return number

    def rewound(number: int, position: int, how: int) -> int:
        end = real_lseek(number, position, how)
        if number in known:
            known[number] = set(os.listdir(number))
        return end

    @contextmanager
    def listed(folder: int | str) -> Generator[Iterable[os.DirEntry[str]]]:
        with real_scandir(folder) as entries:
            if isinstance(folder, int):
                yield [entry for entry in entries if entry.name in known[folder]]
            else:
                yield entries

    monkeypatch.setattr(os, "open", opened)
    monkeypatch.setattr(os, "lseek", rewound)
    monkeypatch.setattr(os, "scandir", listed)


@pytest.mark.usefixtures("as_on_btrfs")
def test_a_file_that_an_open_folder_does_not_show_at_once(project: Path) -> None:
    """The same as on Btrfs, wherever the tests run."""
    folder = a_build(project)
    with held(project, Output()) as found:
        found.look([ASAN], ())
        a_file(folder / "file")
        found.empty()
    assert names(folder) == []


# What the system refuses while the folders are emptied.


def test_a_link_that_comes_in_the_place_of_build_check(
    project: Path, tmp_path: Path
) -> None:
    (project / "build").mkdir()
    check = project / "build/check"
    with held(project, Output()) as found:
        found.look([ASAN], ())
        check.symlink_to(tmp_path / "nothing")
        end = refusal(found.empty)
    assert end == (Status.FAILED, IS_LINK.format(path=check))


# The begin of a build.


@pytest.mark.parametrize("what", ["a file", "a record", "a link", "a folder"])
def test_a_build_does_not_begin_in_a_folder_with_something(
    what: str, project: Path, tmp_path: Path
) -> None:
    folder = a_build(project)
    with held(project, Output()) as found:
        found.look([ASAN], ())
        found.empty()
        path = folder / "new"
        if what == "a file":
            a_file(path)
        elif what == "a record":
            write_record(folder, Record(project, accepted=False))
            path = folder / RECORD
        elif what == "a link":
            path = folder / LEFTOVER
            path.symlink_to(a_file(tmp_path / "file"))
        else:
            path.mkdir()
        with nothing_changes(tmp_path):
            end = refusal(lambda: found.begin(ASAN))
    assert end == (
        Status.FAILED,
        f"{path} has come into the build folder after the tool has emptied it; "
        "move it to another place, and run the command again",
    )


@pytest.mark.parametrize("place", ["build/check/asan", "build/check", "build"])
@pytest.mark.parametrize("how", ["exchanged", "a link", "gone"])
def test_a_build_does_not_begin_in_another_folder(
    how: str, place: str, project: Path, tmp_path: Path
) -> None:
    a_build(project)
    path = project / place
    with held(project, Output()) as found:
        found.look([ASAN], ())
        found.empty()
        found.begin(ASAN)
        path.rename(tmp_path / "moved")
        if (
            how == "exchanged"
        ):  # by empty folders, as they are after a run of another tool
            (project / "build/check/asan").mkdir(parents=True)
        elif how == "a link":  # which leads to the right folder
            path.symlink_to(tmp_path / "moved")
        if (how, place) == ("a link", "build"):
            found.begin(ASAN)  # this one may be a link
            return
        with nothing_changes(tmp_path):
            end = refusal(lambda: found.begin(ASAN))
    changed = project / ("build/check" if place == "build" else place)
    assert end == (Status.FAILED, CHANGED.format(path=changed))


# What goes wrong.


@not_as_root
def test_what_cannot_be_removed(
    project: Path, tmp_path: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    folder = a_build(project)
    closed = a_file(folder / "src/closed/file").parent
    closed.chmod(0)
    try:
        end = refusal(lambda: empty(project))
    finally:
        closed.chmod(0o700)
    assert end == (
        Status.FAILED,
        f"cannot remove {closed}: Permission denied; allow it, or remove that yourself, "
        "and run the command again",
    )
    assert (closed / "file").exists()
    # The proof stays, so the next run can go on.
    assert read_record(folder) == Record(project, accepted=True)
    empty(project)
    assert names(folder) == []


@not_as_root
def test_a_folder_that_was_protected_itself(project: Path) -> None:
    """Only the folders in it are made writable, because nobody else can want them."""
    folder = a_build(project)
    folder.chmod(0o500)
    try:
        status, message = refusal(lambda: empty(project))
        assert stat.S_IMODE(folder.stat().st_mode) == 0o500
    finally:
        folder.chmod(0o700)
    assert status is Status.FAILED
    assert message.startswith(f"cannot remove {folder}/")
    assert message.endswith(
        ": Permission denied; allow it, or remove that yourself, and run the command again"
    )
    assert RECORD in names(folder)


@not_as_root
def test_a_place_where_no_folder_can_be_made(project: Path) -> None:
    project.chmod(0o500)
    try:
        end = refusal(lambda: empty(project))
    finally:
        project.chmod(0o700)
    assert end == (
        Status.WRONG,
        f"cannot use {project / 'build/check'} as the build folder: Permission denied; "
        "remove what is in its way, or allow reading and writing there",
    )


@not_as_root
@pytest.mark.parametrize("folders", [(ASAN,), BOTH], ids=["first", "second"])
def test_a_folder_that_cannot_be_made_while_others_are_emptied(
    folders: Sequence[str], project: Path
) -> None:
    """One could be empty by now, so this is no wrong start of the command any more."""
    emptied = a_build(project, STRICT)
    check = project / "build/check"
    check.chmod(0o500)
    try:
        end = refusal(lambda: empty(project, folders))
    finally:
        check.chmod(0o700)
    assert end == (
        Status.FAILED,
        f"cannot use {check / ASAN} as the build folder: Permission denied; "
        "remove what is in its way, or allow reading and writing there",
    )
    assert (names(emptied) == []) is (folders == BOTH)


@not_as_root
def test_a_check_folder_that_cannot_be_made_after_the_look(project: Path) -> None:
    with held(project, Output()) as found:
        found.look([ASAN], ())
        project.chmod(0o500)
        try:
            status, message = refusal(found.empty)
        finally:
            project.chmod(0o700)
    assert status is Status.FAILED
    assert message.startswith(f"cannot use {project / 'build/check'} as the build ")


def test_folders_that_are_nested_too_deep(
    project: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    folder = a_build(project)
    below = os.open(folder, os.O_RDONLY)
    for _ in range(sys.getrecursionlimit()):  # a path so long cannot be written
        os.mkdir("d", dir_fd=below)
        above, below = below, os.open("d", os.O_RDONLY, dir_fd=below)
        os.close(above)
    os.close(below)
    try:
        end = refusal(lambda: empty(project))
        assert read_record(folder) is not None
    finally:
        # What the message says; pytest could not remove these folders either.
        paste([find_line(folder)], project)
    assert end == (
        Status.FAILED,
        f"cannot empty {folder}: its folders are nested too deep for this tool; run the "
        "line above instead, in the folder of the project, and then the command again",
    )
    assert capfd.readouterr().err == EMPTIES + find_line(folder)
    empty(project)
    assert names(folder) == []


def test_a_request_to_stop_ends_the_emptying(
    project: Path, tmp_path: Path, signals: None
) -> None:
    a_build(project)
    before = snapshot(tmp_path)

    ends = []

    def run() -> None:
        with stop_by_signals(), held(project, Output()) as found:
            found.look([ASAN], ())
            os.kill(os.getpid(), signal.SIGTERM)
            with pytest.raises(Stopped) as stopped:
                found.empty()
            ends.append(stopped.value.signal)

    with pytest.raises(Stopped):
        run()
    assert ends == [signal.SIGTERM]
    assert snapshot(tmp_path) == before


# The process of a test that is killed: it ends itself before it removes one entry more
# than its second argument says. A folder lists the record first, as a system can.
KILLED: Final = """\
import contextlib, os, signal, sys
from pathlib import Path
from devflow4qt.check_folders import held
from devflow4qt.output import Output
from devflow4qt.record import RECORD

left = int(sys.argv[2])


def counted(call):
    def end_or_call(*arguments, **options):
        global left
        if not left:
            os.kill(os.getpid(), signal.SIGKILL)
        left -= 1
        return call(*arguments, **options)

    return end_or_call


real_scandir = os.scandir


@contextlib.contextmanager
def record_first(folder):
    with real_scandir(folder) as entries:
        yield sorted(entries, key=lambda entry: entry.name != RECORD)


os.scandir = record_first
os.unlink, os.rmdir = counted(os.unlink), counted(os.rmdir)
with held(Path(sys.argv[1]), Output()) as found:
    found.look(["asan"], ())
    found.empty()
print("emptied")
"""


def test_a_run_that_is_killed_at_any_moment(project: Path) -> None:
    folder = project / "build/check/asan"
    ends = []
    for left in range(6):
        a_build(project)
        entries = len(snapshot(folder)) - 1
        run = subprocess.run(
            [sys.executable, "-c", KILLED, project, str(left)],
            capture_output=True,
            text=True,
            check=False,
            timeout=LIMIT_S,
        )
        ends.append((run.returncode, run.stdout))
        assert len(snapshot(folder)) - 1 == max(entries - left, 0)
        # All that is left has its proof, so the next run can go on.
        if names(folder):
            assert read_record(folder) == Record(project, accepted=True)
        empty(project)
        assert names(folder) == []
    # `src/main.o`, `src`, the cache and the record: the fifth run has nothing to end it.
    killed, emptied = (-signal.SIGKILL, ""), (0, "emptied\n")
    assert ends == [killed] * 4 + [emptied] * 2


# The lock.

HOLDS: Final = """\
import sys
from pathlib import Path
from devflow4qt.check_folders import held
from devflow4qt.output import Output

with held(Path(sys.argv[1]), Output()) as found:
    if sys.argv[2] == "new":
        found.look(["asan"], ())
        found.empty()
    print("held", flush=True)
    input()
"""


def is_running(project: Path) -> tuple[Status, str]:
    return (
        Status.FAILED,
        f"a check is running in {project}; wait until it has ended, and after one that "
        "was killed until its last program has",
    )


@pytest.mark.parametrize("first", ["new", "there"])
def test_a_second_run_ends_at_once(first: str, project: Path) -> None:
    """The first one has the lock from its begin, or since it has made the folder."""
    if first == "there":
        a_build(project)
    code = (sys.executable, "-c", HOLDS, str(project), first)
    with started(*code, cwd=project, stdin=subprocess.PIPE) as other:
        assert other.stdout is not None
        assert read_until(other.stdout, b"\n") == b"held\n"
        with nothing_changes(project):
            assert refusal(lambda: empty(project)) == is_running(project)
        # Nothing is changed by a dry run, so it does not mind.
        empty(project, output=Output(dry_run=True))
        assert other.communicate("\n", LIMIT_S)[0] == ""
    empty(project)


def test_two_runs_that_both_make_the_folder(project: Path) -> None:
    with held(project, Output()) as first, held(project, Output()) as second:
        for found in (first, second):
            found.look([ASAN], ())
        first.empty()
        with nothing_changes(project):
            assert refusal(second.empty) == is_running(project)
        assert second.lock is None


def test_a_program_that_is_left_keeps_the_lock(project: Path) -> None:
    a_build(project)
    code = "print(flush=True); input()"
    with held(project, Output()) as found:
        assert found.lock is not None
        assert not os.get_inheritable(found.lock)
        left = subprocess.Popen(
            [sys.executable, "-I", "-S", "-c", code],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            pass_fds=[found.lock],
        )
    with left:
        try:
            assert left.stdout is not None
            assert read_until(left.stdout, b"\n") == b"\n"
            assert refusal(lambda: empty(project)) == is_running(project)
            left.communicate(b"\n", LIMIT_S)
        except BaseException:
            left.kill()
            raise
    empty(project)


def flock_fails(monkeypatch: pytest.MonkeyPatch, number: int) -> None:
    def refuse(*_: object) -> None:
        raise OSError(number, os.strerror(number))

    monkeypatch.setattr(fcntl, "flock", refuse)


@pytest.mark.parametrize("is_new", [False, True])
def test_a_disk_without_locks(
    is_new: bool,
    project: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    lines = "" if is_new else EMPTIES + find_line(a_build(project))
    flock_fails(monkeypatch, errno.ENOLCK)
    with held(project, Output()) as found:
        found.look([ASAN], ())
        found.empty()
        found.begin(ASAN)
        assert found.lock is None
    assert names(project / "build/check/asan") == []
    notice = (
        f"devflow4qt: notice: no lock on {project / 'build/check'}: No locks available; "
        "a second run in this folder would not be noticed, so do not start one\n"
    )
    assert capfd.readouterr().err == notice + lines


def test_a_lock_that_fails(project: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    a_build(project)
    flock_fails(monkeypatch, errno.EIO)
    with nothing_changes(project):
        end = refusal(lambda: empty(project))
    assert end == (
        Status.FAILED,
        f"cannot lock {project / 'build/check'}: Input/output error; "
        "try again, or lead build to another disk with a link",
    )


# The dry run.


def test_a_dry_run_prints_how_a_folder_is_emptied(
    full: Path, project: Path, tmp_path: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    (project / "build/check/strict-gcc").mkdir()
    with (
        nothing_changes(tmp_path),
        held(project, Output(dry_run=True)) as found,
    ):
        found.look((*BOTH, "other"), ())
        found.empty()
        for name in (*BOTH, "other"):
            found.begin(name)
        assert found.lock is None
    assert capfd.readouterr() == (find_line(full), WOULD_EMPTY)


def test_a_dry_run_in_a_new_project(
    project: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    with nothing_changes(project):
        empty(project, BOTH, output=Output(dry_run=True))
    assert capfd.readouterr() == ("", "")


def test_the_printed_line_leaves_the_proof(
    full: Path, project: Path, tmp_path: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    for folder in (full / "protected", full / "protected/below"):
        folder.chmod(0o700)  # `find` does not do this itself
    outside = snapshot(tmp_path / "outside")
    empty(project, output=Output(dry_run=True))
    paste([capfd.readouterr().out], project)
    assert names(full) == [RECORD]
    assert snapshot(tmp_path / "outside") == outside
    empty(project)
    assert names(full) == []


def test_the_printed_line_in_the_folder_of_another_project(
    tmp_path: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    """It empties the folder that was looked at, whatever signs are in its path."""
    project, other = tmp_path / "a [b]*?\\c", tmp_path / "other"
    folder, foreign = a_build(project), a_build(other)
    empty(project, output=Output(dry_run=True))
    with nothing_changes(foreign):
        paste([capfd.readouterr().out], other)
    assert names(folder) == [RECORD]


# A folder that is kept for the next run, as the hook does it.

HOOK_EMPTIES: Final = "devflow4qt: empties what the last run of the hook has left:\n"
HOOK_WOULD_EMPTY: Final = HOOK_EMPTIES.replace("empties", "would empty")


def texts(root: Path) -> dict[str, bytes]:
    """Return what `snapshot()` does, but for the times."""
    return {name: content for name, (_, content) in snapshot(root).items()}


@pytest.fixture
def pushed(project: Path) -> Path:
    """The folder of the hook after a push."""
    folder = a_build(project, STRICT, place=PUSHES)
    a_file(folder / FINISHED, "as it was")
    return folder


@contextmanager
def keeping(
    project: Path, needed: Iterable[Path] = (), *, dry_run: bool = False
) -> Generator[Held]:
    """Do what the hook does until a build begins in the folder of an earlier push."""
    with held_by_the_hook(project, Output(dry_run=dry_run)) as found:
        found.look([STRICT], needed)
        found.keep(STRICT)
        found.empty()
        found.begin(STRICT)
        yield found


def test_a_folder_that_is_kept(
    project: Path, pushed: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    """What was made in it stays, and a build may begin; the other one is emptied."""
    other = a_build(project, place=PUSHES)
    before = snapshot(pushed)
    with held_by_the_hook(project, Output()) as found:
        found.look(BOTH, ())
        found.keep(STRICT)
        found.empty()
        for name in BOTH:
            found.begin(name)
    assert snapshot(pushed) == before
    assert names(other) == []
    assert capfd.readouterr() == ("", HOOK_EMPTIES + find_line(other))


def test_another_look_forgets_what_was_kept(project: Path, pushed: Path) -> None:
    with keeping(project) as found:
        found.look([STRICT], ())
        found.empty()
    assert names(pushed) == []


@pytest.mark.parametrize("is_there", [False, True], ids=["not there", "empty"])
def test_a_folder_that_has_nothing_to_keep(is_there: bool, project: Path) -> None:
    """Without anything in it, nothing says whose it is."""
    if is_there:
        (project / PUSHES / STRICT).mkdir(parents=True)
    with held_by_the_hook(project, Output()) as found:
        found.look([STRICT], ())
        with pytest.raises(AssertionError):
            found.keep(STRICT)


@pytest.mark.parametrize("place", [f"{PUSHES}/{STRICT}", PUSHES, "build"])
@pytest.mark.parametrize("how", ["exchanged", "a link", "gone"])
def test_a_build_does_not_go_on_in_another_folder(
    how: str, place: str, project: Path, pushed: Path, tmp_path: Path
) -> None:
    """Nor is this other one emptied, or anything in it written or removed."""
    path = project / place
    with keeping(project) as found:
        path.rename(tmp_path / "moved")
        if how == "exchanged":
            a_build(project, STRICT, place=PUSHES)
        elif how == "a link":  # which leads to the right folder
            path.symlink_to(tmp_path / "moved")
        if (how, place) == ("a link", "build"):
            found.begin(STRICT)  # this one may be a link
            return
        with nothing_changes(tmp_path):
            ends = [
                refusal(call)
                for call in (
                    lambda: found.begin(STRICT),
                    lambda: found.empty_again(STRICT),
                    lambda: found.remove_in(STRICT, "CMakeCache.txt"),
                    lambda: found.finish(STRICT, "x"),
                )
            ]
    changed = project / (PUSHES if place == "build" else place)
    assert ends == [(Status.FAILED, CHANGED.format(path=changed))] * 4


def test_a_folder_that_is_exchanged_while_entries_of_it_are_removed(
    project: Path, pushed: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """That can take long, and what comes next writes into the folder by its path."""
    a_file(pushed / ".cmake/reply/old.json")
    there: list[dict[str, tuple[int, bytes]]] = []
    real = os.unlink

    def exchanging(path: str, *, dir_fd: int | None = None) -> None:
        monkeypatch.setattr(os, "unlink", real)
        there.append(exchange(pushed, tmp_path / "moved"))
        real(path, dir_fd=dir_fd)

    with keeping(project) as found:
        monkeypatch.setattr(os, "unlink", exchanging)
        end = refusal(lambda: found.remove_in(STRICT, ".cmake", "src"))
    assert end == (Status.FAILED, CHANGED.format(path=pushed))
    assert [snapshot(pushed)] == there
    # What was to be removed is gone from the folder of the hook all the same.
    assert names(tmp_path / "moved") == ["CMakeCache.txt", FINISHED, RECORD]


# The mark that a run has finished.

CANNOT_WRITE: Final = (
    "cannot write {path}: {why}; allow writing into its folder and keep space free on "
    "its disk"
)


def test_a_mark_for_the_next_run(project: Path) -> None:
    """It is there for a folder that is new, and for one that was kept."""
    folder = project / PUSHES / STRICT
    ends = []
    # Bytes that are no UTF-8, as they can be in a path, and line breaks stay as they are.
    for text in ("1\r\n2\n", os.fsdecode(b"/a\xff")):
        with held_by_the_hook(project, Output()) as found:
            found.look([STRICT], ())
            ends.append(found.finished(STRICT))
            if ends[-1]:
                found.keep(STRICT)
            found.empty()
            found.begin(STRICT)
            write_record(folder, Record(project, accepted=True))
            found.finish(STRICT, text)
            ends.append(found.finished(STRICT))
    assert ends == [None, "1\r\n2\n", "1\r\n2\n", os.fsdecode(b"/a\xff")]
    assert names(folder) == [FINISHED, RECORD]
    assert (folder / FINISHED).read_bytes() == b"/a\xff"
    assert not (folder / FINISHED).stat().st_mode & 0o111  # it is no program


def without_a_mark(folder: Path) -> None:
    pass


def an_empty_mark(folder: Path) -> None:
    """A run was killed when it had just made the file."""
    a_file(folder / FINISHED, "")


def a_linked_mark(folder: Path) -> None:
    (folder / FINISHED).symlink_to(a_file(folder / "file"))


def a_folder_as_mark(folder: Path) -> None:
    (folder / FINISHED).mkdir()


def a_pipe_as_mark(folder: Path) -> None:
    os.mkfifo(folder / FINISHED)


@pytest.mark.parametrize(
    "prepare",
    [without_a_mark, an_empty_mark, a_linked_mark, a_folder_as_mark, a_pipe_as_mark],
)
def test_a_folder_without_a_mark(
    prepare: Callable[[Path], None], project: Path
) -> None:
    """Its record alone, which `build` writes too, does not say that it can be kept."""
    folder = a_build(project, STRICT, place=PUSHES)
    prepare(folder)
    with nothing_changes(project), held_by_the_hook(project, Output()) as found:
        found.look([STRICT], ())
        assert found.finished(STRICT) is None


@not_as_root
def test_a_mark_that_cannot_be_read(project: Path, pushed: Path) -> None:
    (pushed / FINISHED).chmod(0)
    with held_by_the_hook(project, Output()) as found:
        found.look([STRICT], ())
        end = refusal(lambda: found.finished(STRICT))
    message = f"cannot read {pushed / FINISHED}: Permission denied; allow reading it"
    assert end == (Status.WRONG, message)


def test_a_new_mark_follows_no_link(
    project: Path, pushed: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Neither one that is there, nor one that comes when the old mark is gone."""
    outside = a_file(tmp_path / "outside")
    mark = pushed / FINISHED
    mark.unlink()
    mark.symlink_to(outside)
    real = os.unlink

    def exchanging(path: str, *, dir_fd: int | None = None) -> None:
        real(path, dir_fd=dir_fd)
        mark.symlink_to(outside)

    with keeping(project) as found:
        found.finish(STRICT, "new")
        assert (mark.is_symlink(), mark.read_bytes()) == (False, b"new")
        monkeypatch.setattr(os, "unlink", exchanging)
        end = refusal(lambda: found.finish(STRICT, "newer"))
    assert end == (Status.FAILED, CANNOT_WRITE.format(path=mark, why="File exists"))
    assert outside.read_text(encoding="utf-8") == "mine"


def test_a_mark_that_cannot_be_written(project: Path, pushed: Path) -> None:
    mark = pushed / FINISHED
    mark.unlink()
    a_file(mark / "file")
    with keeping(project) as found, nothing_changes(project):
        end = refusal(lambda: found.finish(STRICT, "x"))
    assert end == (Status.FAILED, CANNOT_WRITE.format(path=mark, why="Is a directory"))


@pytest.mark.parametrize("mark", [None, "of another one"], ids=["none", "other"])
def test_the_mark_is_read_in_the_open_folder(
    mark: str | None, project: Path, pushed: Path, tmp_path: Path
) -> None:
    """Another folder takes the place after the look."""
    with held_by_the_hook(project, Output()) as found:
        found.look([STRICT], ())
        exchange(pushed, tmp_path / "kept")
        if mark:
            a_file(pushed / FINISHED, mark)
        assert found.finished(STRICT) == "as it was"


def test_a_folder_that_is_not_there_has_no_mark(project: Path) -> None:
    """Nor does it take that of the current folder."""
    a_file(Path(FINISHED), "of the current folder")
    with held_by_the_hook(project, Output()) as found:
        found.look([STRICT], ())
        assert found.finished(STRICT) is None


def test_a_mark_that_becomes_a_link_while_it_is_read(
    project: Path, pushed: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    outside = a_file(tmp_path / "outside", "of another one")
    mark = pushed / FINISHED
    real = os.stat

    def exchanging(
        path: str, *, dir_fd: int | None = None, follow_symlinks: bool = True
    ) -> os.stat_result:
        status = real(path, dir_fd=dir_fd, follow_symlinks=follow_symlinks)
        if path == FINISHED:
            mark.unlink()
            mark.symlink_to(outside)
        return status

    with held_by_the_hook(project, Output()) as found:
        found.look([STRICT], ())
        monkeypatch.setattr(os, "stat", exchanging)
        status, message = refusal(lambda: found.finished(STRICT))
    assert status is Status.WRONG
    assert message.startswith(f"cannot read {mark}: ")


def test_the_mark_is_written_in_the_open_folder(
    project: Path, pushed: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Another folder takes the place as the old mark is removed."""
    there: list[dict[str, tuple[int, bytes]]] = []
    real = os.unlink

    def exchanging(path: str, *, dir_fd: int | None = None) -> None:
        monkeypatch.setattr(os, "unlink", real)
        exchange(pushed, tmp_path / "kept")
        a_file(pushed / FINISHED, "of another one")
        there.append(snapshot(pushed))
        real(path, dir_fd=dir_fd)

    with keeping(project) as found:
        monkeypatch.setattr(os, "unlink", exchanging)
        found.finish(STRICT, "new")
    assert [snapshot(pushed)] == there
    assert (tmp_path / "kept" / FINISHED).read_text(encoding="utf-8") == "new"


# After a failure in a folder that was kept.


def test_a_kept_folder_that_is_emptied_after_all(
    project: Path, pushed: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    number = pushed.stat().st_ino
    with keeping(project) as found:
        assert capfd.readouterr() == ("", "")
        a_file(pushed / "made/file")
        # The record of a run that has failed, and one of a project that was moved.
        write_record(pushed, Record(project, accepted=False, defines=("A=1",)))
        found.empty_again(STRICT)
        assert names(pushed) == []
        found.begin(STRICT)
        # From now on it is like one that was emptied at once.
        a_file(pushed / "file")
        found.remove_in(STRICT, "file")
        status, message = refusal(lambda: found.begin(STRICT))
    assert status is Status.FAILED
    assert message.startswith(f"{pushed / 'file'} has come into the build folder ")
    assert pushed.stat().st_ino == number  # the lock and the builds would lose another
    assert capfd.readouterr() == ("", HOOK_EMPTIES + find_line(pushed))


def git_has_come_to_know_it(folder: Path, monkeypatch: pytest.MonkeyPatch) -> str:
    project = folder.parents[2]
    git(project, "init", "--quiet")
    git(project, "add", "--force", str(folder / "src/main.o"))
    return "because git knows src/main.o in it"


def it_was_mounted(folder: Path, monkeypatch: pytest.MonkeyPatch) -> str:
    info = a_mount(folder.parents[3], folder / "src")
    monkeypatch.setattr(check_folders, "_MOUNTS", info)
    return f"because {folder / 'src'} is mounted there"


def it_is_the_current_folder(folder: Path, monkeypatch: pytest.MonkeyPatch) -> str:
    monkeypatch.chdir(folder / "src")
    return "because the current folder is in it"


def it_has_what_the_run_needs(folder: Path, monkeypatch: pytest.MonkeyPatch) -> str:
    needed = a_file(folder / "qt/Qt6Config.cmake")
    return f"because this run needs {needed}, which is in it"


def it_has_lost_its_proof(folder: Path, monkeypatch: pytest.MonkeyPatch) -> str:
    (folder / RECORD).unlink()
    return f"no {RECORD} in it says that the hook has made it"


def it_has_the_proof_of_dev(folder: Path, monkeypatch: pytest.MonkeyPatch) -> str:
    dev = a_build(folder.parents[2], "dev", place="build")
    shutil.copy(dev / RECORD, folder / RECORD)
    return f"its {RECORD} is not that of the hook of this project"


@pytest.mark.parametrize(
    "happens",
    [
        git_has_come_to_know_it,
        it_was_mounted,
        it_is_the_current_folder,
        it_has_what_the_run_needs,
        it_has_lost_its_proof,
        it_has_the_proof_of_dev,
    ],
)
def test_a_kept_folder_that_may_not_be_emptied_any_more(
    happens: Callable[[Path, pytest.MonkeyPatch], str],
    project: Path,
    pushed: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """All that `look()` has seen can be another way after a build has worked there."""
    needed = [pushed / "qt/Qt6Config.cmake"]  # not there at the first look
    with keeping(project, iter(needed)) as found:
        reason = happens(pushed, monkeypatch)
        with nothing_changes(tmp_path):
            status, message = refusal(lambda: found.empty_again(STRICT))
    assert status is Status.WRONG
    assert message.startswith(f"{pushed} ")
    assert reason in message


def test_a_kept_folder_that_is_exchanged_while_it_is_looked_at_again(
    project: Path, pushed: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    there: list[dict[str, tuple[int, bytes]]] = []

    def exchanging(number: int, path: Path) -> Record | None:
        record = read_record_in(number, path)
        there.append(exchange(pushed, tmp_path / "kept"))
        return record

    with keeping(project) as found:
        before = snapshot(pushed)
        monkeypatch.setattr(check_folders, "read_record_in", exchanging)
        end = refusal(lambda: found.empty_again(STRICT))
    assert end == (Status.FAILED, CHANGED.format(path=pushed))
    assert [snapshot(pushed)] == there
    assert snapshot(tmp_path / "kept") == before


def test_a_place_that_is_exchanged_while_a_folder_is_looked_at_again(
    project: Path, pushed: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The message names what was changed, and nothing goes."""

    def exchanging(number: int, path: Path) -> Record | None:
        record = read_record_in(number, path)
        pushed.parent.rename(tmp_path / "kept")
        a_file(pushed / "precious/file")
        return record

    with keeping(project) as found:
        before = snapshot(pushed)
        monkeypatch.setattr(check_folders, "read_record_in", exchanging)
        end = refusal(lambda: found.empty_again(STRICT))
    assert end == (Status.FAILED, CHANGED.format(path=pushed.parent))
    assert names(pushed) == ["precious"]
    assert snapshot(tmp_path / "kept" / STRICT) == before


# The process of a test that is killed: it ends itself before it removes one entry more
# than its second argument says. A folder lists the mark last, as a system can.
KILLED_AGAIN: Final = """\
import contextlib, os, signal, sys
from pathlib import Path
from devflow4qt.check_folders import FINISHED, HOOK, held
from devflow4qt.output import Output

left = int(sys.argv[2])


def counted(call):
    def end_or_call(*arguments, **options):
        global left
        if not left:
            os.kill(os.getpid(), signal.SIGKILL)
        left -= 1
        return call(*arguments, **options)

    return end_or_call


real_scandir = os.scandir


@contextlib.contextmanager
def mark_last(folder):
    with real_scandir(folder) as entries:
        yield sorted(entries, key=lambda entry: entry.name == FINISHED)


os.scandir = mark_last
os.unlink, os.rmdir = counted(os.unlink), counted(os.rmdir)
place = Path("build/pre-push")
with held(Path(sys.argv[1]), Output(), place=place, words=HOOK) as found:
    found.look(["strict-gcc"], ())
    if sys.argv[3] == "kept":
        found.keep("strict-gcc")
    found.empty()
    if sys.argv[3] == "kept":
        found.begin("strict-gcc")
        found.empty_again("strict-gcc")
print("emptied")
"""


@pytest.mark.parametrize("how", ["kept", "not kept"])
def test_a_run_that_is_killed_while_it_empties_a_finished_folder(
    how: str, project: Path
) -> None:
    """What it leaves is whole, or has no mark, so the next run empties it."""
    folder = project / PUSHES / STRICT
    ends, marks = [], []
    for left in range(7):
        a_file(a_build(project, STRICT, place=PUSHES) / FINISHED, "done")
        entries = len(snapshot(folder)) - 1
        run = subprocess.run(
            [sys.executable, "-c", KILLED_AGAIN, project, str(left), how],
            capture_output=True,
            text=True,
            check=False,
            timeout=LIMIT_S,
        )
        ends.append((run.returncode, run.stdout))
        assert len(snapshot(folder)) - 1 == max(entries - left, 0)
        with held_by_the_hook(project, Output()) as found:
            found.look([STRICT], ())
            marks.append(found.finished(STRICT))
            found.empty()
        assert names(folder) == []
    # The mark, `src/main.o`, `src`, the cache and the record.
    killed, emptied = (-signal.SIGKILL, ""), (0, "emptied\n")
    assert ends == [killed] * 5 + [emptied] * 2
    assert marks == ["done"] + [None] * 6


# Some entries of a folder that is kept.


def rm_line(*paths: Path) -> str:
    return f"rm -rf {shlex.join(map(str, paths))}\n"


@pytest.mark.parametrize(
    "removed",
    [
        ["CMakeCache.txt"],
        ["src"],
        ["to a folder"],
        ["-rf"],
        ["pipe"],
        [FINISHED, "CMakeCache.txt", "src"],
    ],
)
def test_entries_that_are_removed(
    removed: list[str],
    project: Path,
    pushed: Path,
    tmp_path: Path,
    capfd: pytest.CaptureFixture[str],
) -> None:
    outside = a_file(tmp_path / "outside/file").parent
    (pushed / "to a folder").symlink_to(outside)
    (pushed / "src/way").symlink_to(outside)
    a_file(pushed / "-rf")
    os.mkfifo(pushed / "pipe")
    paths = [pushed / name for name in removed]
    left = {
        name: content
        for name, content in texts(tmp_path).items()
        if not any((tmp_path / name).is_relative_to(path) for path in paths)
    }
    with keeping(project) as found:
        found.remove_in(STRICT, *removed, "not there")
        found.begin(STRICT)
    assert texts(tmp_path) == left
    assert capfd.readouterr() == ("", rm_line(*paths))


@pytest.mark.parametrize("name", ["other", "src/main.o", "..", ".", "../beside", ""])
def test_nothing_but_an_entry_of_the_folder_is_removed(
    name: str,
    project: Path,
    pushed: Path,
    tmp_path: Path,
    capfd: pytest.CaptureFixture[str],
) -> None:
    a_file(pushed.parent / "beside")
    with keeping(project) as found, nothing_changes(tmp_path):
        found.remove_in(STRICT, name)
    assert capfd.readouterr() == ("", "")


def test_nothing_is_removed_in_a_folder_that_is_not_kept(
    project: Path, pushed: Path, tmp_path: Path
) -> None:
    """Something can have come into an empty one, and no proof says whose that is."""
    shutil.rmtree(pushed)
    pushed.mkdir()
    with held_by_the_hook(project, Output()) as found:
        found.look([STRICT], ())
        a_file(pushed / "CMakeCache.txt")
        with nothing_changes(tmp_path):
            found.remove_in(STRICT, "CMakeCache.txt")
            found.empty()
            found.remove_in(STRICT, "CMakeCache.txt")


def test_the_mark_goes_first(
    project: Path, pushed: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The entries are removed in the order of the call."""
    gone = []
    real = os.unlink

    def noting(path: str, *, dir_fd: int | None = None) -> None:
        gone.append(path)
        real(path, dir_fd=dir_fd)

    with keeping(project) as found:
        monkeypatch.setattr(os, "unlink", noting)
        found.remove_in(STRICT, FINISHED, "CMakeCache.txt")
        a_file(pushed / FINISHED)
        a_file(pushed / "CMakeCache.txt")
        found.remove_in(STRICT, "CMakeCache.txt", FINISHED)
    assert gone == [FINISHED, "CMakeCache.txt", "CMakeCache.txt", FINISHED]


@not_as_root
def test_an_entry_that_cannot_be_removed(project: Path, pushed: Path) -> None:
    with keeping(project) as found:
        pushed.chmod(0o500)
        try:
            end = refusal(lambda: found.remove_in(STRICT, "CMakeCache.txt"))
        finally:
            pushed.chmod(0o700)
    assert end == (
        Status.FAILED,
        f"cannot remove {pushed / 'CMakeCache.txt'}: Permission denied; allow it, or "
        "remove that yourself, and run the command again",
    )


# The lock and the dry run of the hook.


def test_a_second_run_of_the_hook_ends_at_once(project: Path, pushed: Path) -> None:
    """A `check` has another folder, so it can run meanwhile."""

    def second() -> None:
        with held_by_the_hook(project, Output()):
            pytest.fail("two runs have the same folder")

    with keeping(project) as found:
        assert found.lock is not None
        assert os.path.samestat(os.fstat(found.lock), pushed.parent.stat())
        with nothing_changes(project):
            end = refusal(second)
        empty(project)
    assert end == (
        Status.FAILED,
        f"the hook is running in {project}; wait until it has ended, and after a run "
        "that was killed until its last program has",
    )


def test_a_dry_run_of_the_hook(
    project: Path, pushed: Path, tmp_path: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    with nothing_changes(tmp_path), keeping(project, dry_run=True) as found:
        assert found.finished(STRICT) == "as it was"
        found.remove_in(STRICT, FINISHED, "CMakeCache.txt", "not there")
        found.finish(STRICT, "x")
        found.empty_again(STRICT)
    assert capfd.readouterr() == (
        rm_line(pushed / FINISHED, pushed / "CMakeCache.txt"),
        "",
    )
    with (
        nothing_changes(tmp_path),
        held_by_the_hook(project, Output(dry_run=True)) as found,
    ):
        found.look([STRICT], ())
        found.empty()
    assert capfd.readouterr() == (find_line(pushed), HOOK_WOULD_EMPTY)
