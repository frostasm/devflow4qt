"""The files of the project before and after a run of `check`."""

import os
from collections.abc import Callable
from pathlib import Path
from typing import Final

import pytest

from devflow4qt import check_files
from devflow4qt.check_files import changed, look
from devflow4qt.output import Output, ToolError
from tests.support import git

TIME: Final = 1_000_000_000_123_456_789  # ns


@pytest.fixture
def project(tmp_path: Path) -> Path:
    folder = tmp_path / "project"
    folder.mkdir()
    return folder


@pytest.fixture
def named(monkeypatch: pytest.MonkeyPatch) -> Callable[..., None]:
    """Let these be the files that git names, or this the end of the question."""

    def name(*paths: Path, error: ToolError | None = None) -> None:
        def answer(_project: Path, output: Output) -> frozenset[Path]:
            output.notice("git says: a warning")
            if error:
                output.failure("git ls-files", "fatal: a message")
                raise error
            return frozenset(paths)

        monkeypatch.setattr(check_files, "files_of_the_project", answer)

    return name


def write(path: Path, text: str, time: int = TIME) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    os.utime(path, ns=(time, time))
    return path


def test_look_at_the_named_files(project: Path, named: Callable[..., None]) -> None:
    a = write(project / "a.cpp", "int a;")
    b = write(project / "src/b.h", "", TIME + 1)
    write(project / "other.cpp", "git does not name it")
    link = project / "link"
    link.symlink_to(a)
    os.utime(link, ns=(TIME + 2, TIME + 2), follow_symlinks=False)
    (project / "submodule").mkdir()
    named(a, b, link, project / "submodule", project / "removed.cpp", a / "below")
    assert look(project) == {
        a: (6, TIME),
        b: (0, TIME + 1),
        link: (len(str(a)), TIME + 2),  # the link itself, not what it leads to
    }


@pytest.mark.parametrize("error", [None, ToolError("git refuses")])
def test_a_look_says_nothing(
    error: ToolError | None,
    project: Path,
    named: Callable[..., None],
    capfd: pytest.CaptureFixture[str],
) -> None:
    """The steps that need the files ask git too, and say what it answers."""
    named(error=error)
    assert look(project) == (None if error else {})
    assert capfd.readouterr() == ("", "")


A: Final = Path("/p/a.cpp")
B: Final = Path("/p/b.cpp")
STAMP: Final = (6, TIME)


@pytest.mark.parametrize(
    ("before", "after", "paths"),
    [
        pytest.param({A: STAMP}, {A: STAMP}, (), id="as before"),
        pytest.param({A: STAMP}, {A: (7, TIME)}, (A,), id="another size"),
        pytest.param({A: STAMP}, {A: (6, TIME + 1)}, (A,), id="another time"),
        pytest.param({}, {A: STAMP}, (A,), id="new"),
        pytest.param({A: STAMP}, {}, (A,), id="gone"),
        pytest.param({B: STAMP}, {A: STAMP}, (A, B), id="sorted"),
        pytest.param(None, {A: STAMP}, (), id="no first look"),
        pytest.param(None, None, (), id="no look at all"),
        pytest.param({A: STAMP}, None, None, id="no second look"),
    ],
)
def test_changed(
    before: check_files.Files | None,
    after: check_files.Files | None,
    paths: tuple[Path, ...] | None,
) -> None:
    assert changed(before, after) == paths


@pytest.mark.usefixtures("home")  # git gets no settings of the user
def test_a_change_in_a_repository(project: Path) -> None:
    source = write(project / "a.cpp", "int a;")
    write(project / ".gitignore", "/out/\n")
    write(project / "out/ignored.txt", "")
    write(project / "build/dev/CMakeCache.txt", "")
    assert look(project) is None  # no repository yet
    git(project, "init", "--quiet")
    before = look(project)
    write(source, "int b;", TIME + 1)
    added = write(project / "b.cpp", "")
    write(project / "out/ignored.txt", "a build writes here")
    write(project / "build/dev/CMakeCache.txt", "and here")
    assert changed(before, look(project)) == (source, added)
