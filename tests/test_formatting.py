"""The order of a run of `format` and what it prints, without the real formatters.

Stand-ins take the place of both formatters, and note what they are asked for. The files,
git, the programs of the tool and the replacement of a file are real.
"""

import os
import shutil
import signal
import stat
import subprocess
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Final

import pytest

from devflow4qt import formatting
from devflow4qt.formatters import Change, Refusal, Result, read_all, wrong_settings
from devflow4qt.formatting import Formatted, Formatting
from devflow4qt.output import Output, PassingError
from devflow4qt.process import stop_if_asked
from devflow4qt.programs import CLANG_FORMAT, GERSEMI, Program
from devflow4qt.replacing import Original, replace
from devflow4qt.sources import Group, LeftOut, Selection, select
from tests.processes import LIMIT_S
from tests.samples_format import (
    NOTHING_CHANGED,
    OTHER_KIND,
    Start,
    Tool,
    not_installed,
    with_only,
    write,
)
from tests.support import (
    end,
    git_project,
    not_as_root,
    notices,
    snapshot,
    write_pyproject,
)

CPP: Final = ".clang-format"
CMAKE: Final = ".gersemirc"
SETTINGS: Final = {CPP: "", CMAKE: ""}
# Words that the stand-ins obey: in a settings file, and in a source file.
WRONG: Final = "wrong"
OFF: Final = "off"
STOP: Final = "stop"  # a signal comes; for a source file, when it is replaced
REFUSED: Final = "refused"
IGNORED: Final = "ignored"
UNKNOWN: Final = "unknown_command"
EDITED: Final = "edited"  # somebody writes the file after it was read

UNFORMATTED: Final = "a  b\n"
FORMATTED: Final = "a b\n"
CMAKE_IS_OPEN: Final = "only a real run can find out which CMake files it would format"
NOT_INSTALLED: Final = {
    CLANG_FORMAT: not_installed("C and C++", CLANG_FORMAT),
    GERSEMI: not_installed("CMake", GERSEMI),
}


class StandIn:
    """A formatter that takes double spaces out of a file, and obeys the words above.

    What it returns stands in the wrong order, because no formatter promises one.
    """

    def __init__(self, program: Program, output: Output, stage: "Stage") -> None:
        self._program = program
        self._output = output
        self._asked = stage.asked
        self._stage = stage

    def check(self, groups: Sequence[Group]) -> Selection:
        self._asked.append(f"check {self._program.name}")
        kept, left_out = [], []
        for group in groups:
            settings = group.settings.read_text(encoding="utf-8")
            if WRONG in settings:
                self._output.failure("LINE", "MESSAGE")
                raise wrong_settings(group.settings, self._program)
            if STOP in settings:
                signal.raise_signal(signal.SIGTERM)
                stop_if_asked()
            if OFF in settings:
                left_out.append(LeftOut("switched off", group.files))
            else:
                kept.append(group)
        return Selection(tuple(kept), tuple(left_out))

    def format(self, groups: Sequence[Group]) -> Result:
        self._asked.append(f"format {self._program.name}")
        files = [file for group in groups for file in group.files]
        originals, refusals = read_all(files)
        changes, ignored, notes = [], [], []
        for original in originals:
            path, text = original.path, os.fsdecode(original.content)
            if REFUSED in text:
                refusals.append(Refusal(path, f"MESSAGE of {path.name}", "LINE"))
            elif IGNORED in text:
                ignored.append(path)
            elif "  " in text:
                changes.append(Change(original, os.fsencode(text.replace("  ", " "))))
            if UNKNOWN in text:
                notes.append(f"{UNKNOWN} is not known")
            if EDITED in text:
                path.write_text("of the editor", encoding="utf-8")
        left_out = (LeftOut("gives nothing", tuple(ignored[::-1])),) if ignored else ()
        self._stage.meanwhile()
        return Result(
            looked_at=len(files) - len(ignored),
            changes=tuple(changes[::-1]),
            refusals=tuple(refusals[::-1]),
            left_out=left_out,
            notices=tuple(notes),
        )


class Stage:
    """The stand-ins of a run.

    Attributes:
        asked: What was asked for, one after the other, with the replaced files.
        work: The temporary folder that gersemi has got.
        meanwhile: What somebody does while a formatter looks at the files.
    """

    def __init__(self) -> None:
        self.asked: list[str] = []
        self.work: Path | None = None
        self.meanwhile: Callable[[], None] = lambda: None

    def clang_format(self, program: Program, output: Output) -> StandIn:
        return StandIn(program, output, self)

    def gersemi(self, program: Program, work: Path, output: Output) -> StandIn:
        assert stat.S_IMODE(work.stat().st_mode) == 0o700
        assert list(work.iterdir()) == []
        (work / "0001").touch()
        self.work = work
        return StandIn(program, output, self)

    def replace(self, original: Original, content: bytes) -> str | None:
        self.asked.append(f"replace {original.path.name}")
        reason = replace(original, content)
        if STOP.encode() in content:
            signal.raise_signal(signal.SIGTERM)
        return reason


@pytest.fixture
def stage(monkeypatch: pytest.MonkeyPatch) -> Stage:
    stage = Stage()
    monkeypatch.setattr(formatting, "ClangFormat", stage.clang_format)
    monkeypatch.setattr(formatting, "Gersemi", stage.gersemi)
    monkeypatch.setattr(formatting, "replace", stage.replace)
    return stage


@pytest.fixture
def versions(programs: dict[str, Program]) -> dict[str, str]:
    """The name and the version of each formatter, as a message has them."""
    return {name: f"{name} {program.version}" for name, program in programs.items()}


def told(*lines: str) -> str:
    """Return what these lines of the tool are on standard error."""
    return "".join(f"devflow4qt: {line}\n" for line in lines)


def texts(project: Path, names: Sequence[str]) -> dict[str, str]:
    return {name: (project / name).read_text(encoding="utf-8") for name in names}


# --- The order of a run


def test_all_is_looked_at_before_the_first_file_is_replaced(
    stage: Stage, tool: Tool, tmp_path: Path, versions: dict[str, str]
) -> None:
    files = {
        "src/b.cpp": UNFORMATTED,
        "src/a.cpp": UNFORMATTED,
        "src/c.cpp": FORMATTED,
        "cmake/a.cmake": UNFORMATTED,
    }
    project = git_project(tmp_path / "demo", {**SETTINGS, **files})
    result = tool("format", cwd=project)
    assert result == (
        0,
        "cmake/a.cmake\nsrc/a.cpp\nsrc/b.cpp\n",
        told(
            f"{versions[CLANG_FORMAT]}: 3 files, 2 changed",
            f"{versions[GERSEMI]}: 2 files, 1 changed",
            "formatted 3 of 5 files; 2 were formatted already",
        ),
    )
    assert stage.asked == [
        *("check clang-format", "check gersemi"),
        *("format clang-format", "format gersemi"),
        *("replace a.cmake", "replace a.cpp", "replace b.cpp"),
    ]
    assert texts(project, list(files)) == dict.fromkeys(files, FORMATTED)


def test_what_to_do_after_a_refused_commit(
    tool: Tool, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    project = git_project(tmp_path / "demo", {**SETTINGS, "a.cpp": UNFORMATTED})
    monkeypatch.setenv("PRE_COMMIT", "1")
    refused = tool("format", "--", "a.cpp", cwd=project)
    helps = "; look at the change, stage it with git add, and commit again"
    assert refused[2].endswith(f"devflow4qt: formatted 1 of 1 file{helps}\n")
    accepted = tool("format", "--", "a.cpp", cwd=project)
    assert accepted[2].endswith("devflow4qt: 1 file is formatted already\n")


def test_wrong_settings_for_cmake_leave_c_plus_plus_alone(
    stage: Stage, tool: Tool, tmp_path: Path, versions: dict[str, str]
) -> None:
    files = {CPP: "", CMAKE: WRONG, "a.cpp": UNFORMATTED}
    project = git_project(tmp_path / "demo", files)
    before = snapshot(project)
    result = tool("format", cwd=project)
    assert (result.status, result.out) == (2, "")
    line, message, last = result.err.splitlines()
    assert (line, message) == ("LINE", "MESSAGE")
    assert last.startswith(
        f"devflow4qt: {versions[GERSEMI]} does not accept {project / CMAKE}; "
    )
    assert stage.asked == ["check clang-format", "check gersemi"]
    assert snapshot(project) == before


def test_a_wrong_path_comes_before_everything_else(
    stage: Stage, tool: Tool, tmp_path: Path
) -> None:
    """Also before an installation."""
    files = {**SETTINGS, "a.cpp": UNFORMATTED}
    project = git_project(tmp_path / "demo", files)
    data = tmp_path / "data"
    env = {"XDG_DATA_HOME": str(data)}
    result = tool("format", "a.cpp", "b.cpp", cwd=project, env=env)
    assert (result.status, result.out) == (2, "")
    assert result.last.startswith("devflow4qt: b.cpp does not exist")
    assert stage.asked == []
    assert not data.exists()


@pytest.mark.parametrize("options", [(), ("--dry-run",)], ids=["real", "dry run"])
def test_a_formatter_that_no_file_needs(
    options: tuple[str, ...],
    stage: Stage,
    tool: Tool,
    programs: dict[str, Program],
    tmp_path: Path,
) -> None:
    """It is neither installed nor asked, so its settings can be broken."""
    files = {CPP: "", CMAKE: WRONG, "a.cpp": FORMATTED}
    project = git_project(tmp_path / "demo", files)
    env = with_only(programs[CLANG_FORMAT], tmp_path / "data")
    before = snapshot(tmp_path / "data")
    result = tool("format", *options, "a.cpp", cwd=project, env=env)
    assert end(result) == (0, "devflow4qt: 1 file is formatted already")
    assert GERSEMI not in result.err
    assert stage.asked == ["check clang-format", "format clang-format"]
    assert snapshot(tmp_path / "data") == before


def test_no_file_that_counts_needs_no_formatter(
    stage: Stage, tool: Tool, tmp_path: Path
) -> None:
    """So a broken `pyproject.toml`, which can fix their versions, does no harm."""
    files = {**SETTINGS, "README.md": "", "pyproject.toml": "["}
    project = git_project(tmp_path / "demo", files)
    env = {"XDG_DATA_HOME": str(tmp_path / "data")}
    result = tool("format", "README.md", cwd=project, env=env)
    assert result == (
        0,
        "",
        told(
            f"notice: left out: README.md: {OTHER_KIND}",
            "there is nothing to format; what was named is left out",
        ),
    )
    assert stage.asked == []
    assert not (tmp_path / "data").exists()


# --- Settings that change meanwhile


def write_later(name: str, text: str = "new\n") -> Callable[[Path], None]:
    return lambda project: write(project, {name: text})


def remove_later(name: str) -> Callable[[Path], None]:
    return lambda project: (project / name).unlink(missing_ok=True)


def close_later(name: str) -> Callable[[Path], None]:
    return lambda project: (project / name).chmod(0)


def replace_by_a_folder(name: str) -> Callable[[Path], None]:
    def step(project: Path) -> None:
        if (project / name).is_file():
            (project / name).unlink()
            (project / name).mkdir()

    return step


@pytest.mark.parametrize("options", [(), ("--dry-run",)], ids=["real", "dry run"])
@pytest.mark.parametrize(
    ("step", "name"),
    [
        pytest.param(write_later(CPP), CPP, id="another content"),
        pytest.param(write_later(f"src/{CPP}"), f"src/{CPP}", id="nearer settings"),
        pytest.param(write_later("src/_clang-format"), "src/_clang-format", id="name"),
        pytest.param(remove_later(CPP), CPP, id="removed settings"),
        pytest.param(close_later(CPP), CPP, id="closed", marks=not_as_root),
        pytest.param(replace_by_a_folder(CPP), CPP, id="a folder"),
        pytest.param(
            write_later(".clang-format-ignore"), ".clang-format-ignore", id="ignored"
        ),
        # Settings of clang-format can inherit those above, also out of the repository.
        pytest.param(write_later(f"../{CPP}"), f"../{CPP}", id="above the project"),
        pytest.param(write_later(CMAKE), CMAKE, id="gersemi"),
        pytest.param(write_later(f"cmake/{CMAKE}"), f"cmake/{CMAKE}", id="its nearer"),
    ],
)
def test_settings_that_change_meanwhile(
    *,
    step: Callable[[Path], None],
    name: str,
    options: tuple[str, ...],
    stage: Stage,
    tool: Tool,
    tmp_path: Path,
) -> None:
    """Some files would have the old form, or a form that they should not have."""
    files = {"src/a.cpp": UNFORMATTED, "cmake/a.cmake": UNFORMATTED}
    project = git_project(tmp_path / "demo", {**SETTINGS, **files})
    stage.meanwhile = lambda: step(project)
    result = tool("format", *options, cwd=project)
    changed = f"{Path(os.path.normpath(project / name))} has changed meanwhile; run"
    status, last = 1, f"devflow4qt: {changed} the command again"
    if options:
        what = "this dry run could not find out what a real run does"
        status, last = 0, f"devflow4qt: {what}: {changed} the command again"
    assert (*end(result), result.out) == (status, last, "")
    assert texts(project, list(files)) == files
    assert stage.asked[-1] == "format gersemi"


def test_changes_that_do_no_harm(stage: Stage, tool: Tool, tmp_path: Path) -> None:
    """Settings that no file of the run has, and the same content once more."""
    files = {"src/a.cpp": UNFORMATTED, "b/b.cpp": UNFORMATTED}
    project = git_project(tmp_path / "demo", {CPP: "", **files})
    others = {CMAKE: "new\n", f"b/{CPP}": "new\n", CPP: ""}
    stage.meanwhile = lambda: write(project, others)
    result = tool("format", "src/a.cpp", cwd=project)
    assert (result.status, result.out) == (0, "src/a.cpp\n")


# --- The paths of the result


@pytest.mark.usefixtures("stage")
def test_paths_are_counted_from_the_current_folder(tool: Tool, tmp_path: Path) -> None:
    files = {"src/a.cpp": UNFORMATTED, "a\nb.cpp": UNFORMATTED, "c.cpp": UNFORMATTED}
    project = git_project(tmp_path / "demo", {**SETTINGS, **files})
    result = tool("format", cwd=project / "src")
    assert (result.status, result.out) == (0, "'../a\\nb.cpp'\n../c.cpp\na.cpp\n")


@pytest.mark.usefixtures("stage")
def test_paths_have_the_order_of_their_bytes(tool: Tool, tmp_path: Path) -> None:
    """Whatever formats them, and counted from the root of the project."""
    emoji, no_text = "\U0001f600.cpp", os.fsdecode(b"\xff.cpp")
    names = ["B.cpp", "a-b/c.cmake", "a.cpp", "a/b.cpp", "b.cmake", emoji, no_text]
    files = dict.fromkeys(reversed(names), UNFORMATTED)
    project = git_project(tmp_path / "demo", {**SETTINGS, **files})
    result = tool("format", cwd=project)
    assert result.out.splitlines() == [*names[:-1], repr(no_text)]


# --- A dry run


def test_a_dry_run_names_what_a_real_run_replaces(
    stage: Stage, tool: Tool, tmp_path: Path, versions: dict[str, str]
) -> None:
    files = {
        "a.cpp": UNFORMATTED,
        "b.cpp": FORMATTED,
        "cmake/a.cmake": UNFORMATTED,
        "cmake/b.cmake": UNFORMATTED,
    }
    project = git_project(tmp_path / "demo", {**SETTINGS, **files})
    before = snapshot(project)
    dry = tool("format", "--dry-run", cwd=project)
    assert dry == (
        0,
        "a.cpp\ncmake/a.cmake\ncmake/b.cmake\n",
        told(
            f"{versions[CLANG_FORMAT]}: 2 files, 1 would change",
            f"{versions[GERSEMI]}: 3 files, 2 would change",
            f"a real run would format 3 of 5 files; {NOTHING_CHANGED}",
        ),
    )
    assert snapshot(project) == before
    assert not [line for line in stage.asked if line.startswith("replace")]
    assert tool("format", cwd=project).out == dry.out


def test_a_dry_run_without_gersemi(
    alone: Tool, programs: dict[str, Program], versions: dict[str, str], tmp_path: Path
) -> None:
    """Its settings are not looked at either. The formatter for C++ is the real one.

    In the process of the tests, a printed command would not go where a user sees it.
    """
    files = {CPP: "", CMAKE: WRONG, "a.cpp": UNFORMATTED}
    project = git_project(tmp_path / "demo", files)
    env = with_only(programs[CLANG_FORMAT], tmp_path / "data")
    before = [snapshot(folder) for folder in (project, tmp_path / "data")]
    result = alone("format", "--dry-run", cwd=project, env=env)
    assert (result.status, result.out) == (0, "a.cpp\n")
    command, rest = result.err.split("\n", 1)
    assert "pip install" in command
    assert GERSEMI in command
    assert rest == told(
        f"notice: {NOT_INSTALLED[GERSEMI]}",
        f"{versions[CLANG_FORMAT]}: 1 file, 1 would change",
        f"a real run would format 1 of 1 file; {CMAKE_IS_OPEN}; {NOTHING_CHANGED}",
    )
    assert [snapshot(folder) for folder in (project, tmp_path / "data")] == before
    # The last line alone has to be true too, also with nothing to do or with a failure.
    write(project, {"a.cpp": FORMATTED})
    result = alone("format", "--dry-run", cwd=project, env=env)
    assert result.last == (
        f"devflow4qt: 1 file is formatted already; {CMAKE_IS_OPEN}; {NOTHING_CHANGED}"
    )
    write(project, {CPP: "DisableFormat: true\n"})
    result = alone("format", "--dry-run", cwd=project, env=env)
    assert result.last == f"devflow4qt: {CMAKE_IS_OPEN}; {NOTHING_CHANGED}"
    write(project, {CPP: "", "a.cpp": UNFORMATTED})
    (project / "a.cpp").chmod(0o444)
    result = alone("format", "--dry-run", cwd=project, env=env)
    assert result.last == (
        "devflow4qt: a real run would fail, because it cannot format a.cpp; it would "
        f"format 0 of 1 file; {CMAKE_IS_OPEN}; {NOTHING_CHANGED}"
    )


def test_a_dry_run_that_cannot_know_the_versions(
    stage: Stage, tool: Tool, tmp_path: Path
) -> None:
    """Those of the tool are there, but the project has fixed others."""
    files = {**SETTINGS, "a.cpp": UNFORMATTED, "a.cmake": UNFORMATTED, "uv.lock": ""}
    project = git_project(tmp_path / "demo", files)
    write_pyproject(project, '"clang-format==18.1.8"')
    path = tmp_path / "bin"
    path.mkdir()
    (path / "git").symlink_to(shutil.which("git") or "")
    env = {"PATH": str(path), "UV": ""}
    result = tool("format", "--dry-run", cwd=project, env=env)
    assert (result.status, result.out) == (0, "a.cmake\n")
    assert notices(result.err) == [
        f"only a real run can find out which versions {project}/uv.lock fixes, because "
        "uv is not there",
        f"uv is not there, and a real run needs it to read {project}/uv.lock: "
        "https://docs.astral.sh/uv/getting-started/installation/",
        "only a real run can find out which C and C++ files clang-format would change, "
        "because its version is not known",
    ]
    assert result.last == (
        "devflow4qt: a real run would format 1 of 2 files; only a real run can find out "
        f"which C and C++ files it would format; {NOTHING_CHANGED}"
    )
    assert stage.asked == ["check gersemi", "format gersemi"]


def test_a_dry_run_without_any_formatter(alone: Tool, tmp_path: Path) -> None:
    """It says neither that all is formatted nor that there is nothing to format."""
    files = {**SETTINGS, "a.cpp": UNFORMATTED, "notes.txt": ""}
    project = git_project(tmp_path / "demo", files)
    env = {"XDG_DATA_HOME": str(tmp_path / "data")}
    names = ("a.cpp", "CMakeLists.txt", "notes.txt")
    result = alone("format", "--dry-run", *names, cwd=project, env=env)
    assert (result.status, result.out) == (0, "")
    assert notices(result.err) == [
        NOT_INSTALLED[CLANG_FORMAT],
        NOT_INSTALLED[GERSEMI],
        f"left out: notes.txt: {OTHER_KIND}",
    ]
    assert result.last == (
        "devflow4qt: only a real run can find out which files it would format; "
        f"{NOTHING_CHANGED}"
    )
    assert not (tmp_path / "data").exists()


# --- Files that cannot be formatted


@not_as_root
@pytest.mark.usefixtures("stage")
def test_files_that_cannot_be_formatted(
    tool: Tool, tmp_path: Path, versions: dict[str, str]
) -> None:
    """None of them keeps another one from it, and a dry run names the same ones."""
    files = {
        "a.cpp": f"{REFUSED}\n",
        "b.cpp": UNFORMATTED,
        "c.cmake": f"{REFUSED}\n",
        "d.cpp": UNFORMATTED,
        "e.cpp": UNFORMATTED,
        "f.cpp": UNFORMATTED,
    }
    project = git_project(tmp_path / "demo", {**SETTINGS, **files})
    (project / "d.cpp").chmod(0)
    (project / "e.cpp").chmod(0o444)
    names = "a.cpp, c.cmake, d.cpp and e.cpp"
    failures = (
        "LINE\nMESSAGE of a.cpp\nLINE\nMESSAGE of c.cmake\n"
        "devflow4qt: notice: d.cpp cannot be formatted: Permission denied\n"
        "devflow4qt: notice: e.cpp stays as it is: it is write-protected\n"
    )
    assert tool("format", "--dry-run", cwd=project) == (
        0,
        "b.cpp\nf.cpp\n",
        failures
        + told(
            f"{versions[CLANG_FORMAT]}: 5 files, 2 would change",
            f"{versions[GERSEMI]}: 2 files, 0 would change",
            f"a real run would fail, because it cannot format {names}; it would format "
            f"2 of 7 files; {NOTHING_CHANGED}",
        ),
    )
    assert tool("format", cwd=project) == (
        1,
        "b.cpp\nf.cpp\n",
        failures
        + told(
            f"{versions[CLANG_FORMAT]}: 5 files, 2 changed",
            f"{versions[GERSEMI]}: 2 files, 0 changed",
            f"cannot format {names}; see above; formatted 2 of 7 files",
        ),
    )
    (project / "d.cpp").chmod(0o444)
    formatted = {"b.cpp": FORMATTED, "f.cpp": FORMATTED}
    assert texts(project, list(files)) == {**files, **formatted}


@pytest.mark.usefixtures("stage")
def test_a_file_that_has_changed_meanwhile(
    tool: Tool, tmp_path: Path, versions: dict[str, str]
) -> None:
    """It does not count as changed by the formatter, and the next one is replaced."""
    files = {CPP: "", "a.cpp": f"{EDITED}  \n", "b.cpp": UNFORMATTED}
    project = git_project(tmp_path / "demo", files)
    assert tool("format", "a.cpp", "b.cpp", cwd=project) == (
        1,
        "b.cpp\n",
        told(
            "notice: a.cpp stays as it is: it has changed meanwhile; run the command "
            "again",
            f"{versions[CLANG_FORMAT]}: 2 files, 1 changed",
            "cannot format a.cpp; see above; formatted 1 of 2 files",
        ),
    )
    assert texts(project, ["a.cpp"]) == {"a.cpp": "of the editor"}


@pytest.mark.parametrize(
    ("count", "said"),
    [
        (10, "0.cpp, 1.cpp, 2.cpp, 3.cpp, 4.cpp, 5.cpp, 6.cpp, 7.cpp, 8.cpp and 9.cpp"),
        (
            12,
            "0.cpp, 1.cpp, 10.cpp, 11.cpp, 2.cpp, 3.cpp, 4.cpp, 5.cpp, 6.cpp, 7.cpp and "
            "2 more",
        ),
    ],
)
@pytest.mark.usefixtures("stage")
def test_the_last_line_names_ten_files(
    count: int, said: str, tool: Tool, tmp_path: Path
) -> None:
    files = {f"{number}.cpp": REFUSED for number in range(count)}
    project = git_project(tmp_path / "demo", {CPP: "", **files})
    assert end(tool("format", cwd=project)) == (
        1,
        f"devflow4qt: cannot format {said}; see above; formatted 0 of {count} files",
    )


# --- What is left out, and what else there is to say


@pytest.mark.usefixtures("stage")
def test_a_notice_for_each_reason(
    tool: Tool, tmp_path: Path, versions: dict[str, str]
) -> None:
    """Whoever has left the files out, and before what the formatters say."""
    files = {
        "a.txt": "",
        "a/.gersemirc": OFF,
        "a/a.cmake": UNFORMATTED,
        "b/.clang-format": OFF,
        "b/a.cpp": UNFORMATTED,
        "x.cmake": IGNORED,
        "y.cmake": UNKNOWN,
        "z.cpp": IGNORED,
    }
    project = git_project(tmp_path / "demo", {**SETTINGS, **files})
    assert tool("format", "a.txt", ".", cwd=project) == (
        0,
        "",
        told(
            f"notice: left out: a.txt: {OTHER_KIND}",
            "notice: left out: a/a.cmake, b/a.cpp: switched off",
            "notice: left out: x.cmake, z.cpp: gives nothing",
            f"notice: {UNKNOWN} is not known",
            f"{versions[CLANG_FORMAT]}: 0 files, 0 changed",
            f"{versions[GERSEMI]}: 2 files, 0 changed",
            "2 files are formatted already",
        ),
    )


@pytest.mark.parametrize("count", [10, 11])
@pytest.mark.usefixtures("stage")
def test_more_than_ten_files_are_only_counted(
    count: int, tool: Tool, tmp_path: Path
) -> None:
    names = [f"{number:02}.txt" for number in range(count)]
    project = git_project(tmp_path / "demo", dict.fromkeys(names, ""))
    result = tool("format", *reversed(names), cwd=project)
    said = ", ".join(names) if count == 10 else "11 files"
    assert notices(result.err) == [f"left out: {said}: {OTHER_KIND}"]


@pytest.mark.usefixtures("stage")
def test_an_unusual_name_that_is_left_out(tool: Tool, tmp_path: Path) -> None:
    project = git_project(tmp_path / "demo", {"a\nb.txt": ""})
    result = tool("format", "a\nb.txt", cwd=project)
    assert notices(result.err) == [f"left out: 'a\\nb.txt': {OTHER_KIND}"]


@pytest.mark.parametrize("options", [(), ("--dry-run",)], ids=["real", "dry run"])
@pytest.mark.parametrize(
    ("names", "what"),
    [
        ((), "the settings leave out every file of the project"),
        (("a.cpp",), "what was named is left out"),
    ],
    ids=["project", "named"],
)
@pytest.mark.parametrize(
    ("settings", "text"), [(OFF, UNFORMATTED), ("", IGNORED)], ids=[OFF, IGNORED]
)
@pytest.mark.usefixtures("stage")
def test_nothing_is_left(
    *,
    settings: str,
    text: str,
    names: tuple[str, ...],
    what: str,
    options: tuple[str, ...],
    tool: Tool,
    tmp_path: Path,
) -> None:
    """Whether the settings say so, or only formatting shows it."""
    project = git_project(tmp_path / "demo", {CPP: settings, "a.cpp": text})
    result = tool("format", *options, *names, cwd=project)
    last = f"devflow4qt: there is nothing to format; {what}"
    assert (*end(result), result.out) == (0, last, "")


@pytest.mark.parametrize("options", [(), ("--dry-run",)], ids=["real", "dry run"])
@pytest.mark.usefixtures("stage")
def test_nothing_changes(options: tuple[str, ...], tool: Tool, tmp_path: Path) -> None:
    project = git_project(tmp_path / "demo", {**SETTINGS, "a.cpp": FORMATTED})
    result = tool("format", *options, cwd=project)
    last = "devflow4qt: 2 files are formatted already"
    assert (*end(result), result.out) == (0, last, "")


# --- The temporary folder


@pytest.mark.parametrize(
    ("settings", "status"), [("", 0), (WRONG, 2), (STOP, 1)], ids=["done", WRONG, STOP]
)
@pytest.mark.usefixtures("signals")
def test_the_temporary_folder_does_not_stay(
    *,
    settings: str,
    status: int,
    stage: Stage,
    tool: Tool,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """It is private and empty at first, as the stand-in for gersemi makes sure."""
    place = tmp_path / "temporary"
    place.mkdir()
    project = git_project(tmp_path / "demo", {CMAKE: settings})
    with monkeypatch.context() as patch:
        patch.setattr("tempfile.tempdir", str(place))
        result = tool("format", cwd=project)
    assert result.status == status
    assert (result.last == "devflow4qt: stopped by SIGTERM") == (settings == STOP)
    assert stage.work is not None
    assert stage.work.parent == place
    assert stage.work.name.startswith("devflow4qt-")
    assert list(place.iterdir()) == []


@pytest.mark.usefixtures("stage")
def test_no_place_for_a_temporary_folder(
    tool: Tool, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    project = git_project(tmp_path / "demo", SETTINGS)
    with monkeypatch.context() as patch:  # pytest needs such a place too
        patch.setattr("tempfile.tempdir", str(tmp_path / "none"))
        result = tool("format", cwd=project)
    assert end(result) == (
        1,
        "devflow4qt: cannot make a temporary folder: No such file or directory; make "
        "room, or name another place with TMPDIR",
    )


# --- A request to stop


@pytest.mark.usefixtures("stage", "signals")
def test_a_signal_between_two_files(tool: Tool, tmp_path: Path) -> None:
    """What was replaced until then is in the result."""
    files = {"a.cpp": UNFORMATTED, "b.cpp": f"{STOP}  \n", "c.cpp": UNFORMATTED}
    project = git_project(tmp_path / "demo", {CPP: "", **files})
    result = tool("format", cwd=project)
    assert result == (1, "a.cpp\nb.cpp\n", told("stopped by SIGTERM"))
    assert texts(project, ["c.cpp"]) == {"c.cpp": UNFORMATTED}


@pytest.mark.scenario("format", "Reader that has seen enough")
def test_nobody_reads_the_result(start: Start, tmp_path: Path) -> None:
    """As with `format | grep -q .`, which must not leave the other files as they were."""
    files = {"a.cpp": UNFORMATTED, "b.cpp": UNFORMATTED}
    project = git_project(tmp_path / "demo", {CPP: "", **files})
    reader, writer = os.pipe()
    os.close(reader)
    process = start("format", cwd=project, stdout=writer, stderr=subprocess.PIPE)
    os.close(writer)
    _, errors = process.communicate(timeout=LIMIT_S)
    assert process.returncode == 0
    assert errors.endswith(b"\ndevflow4qt: formatted 2 of 2 files\n")
    assert texts(project, list(files)) == dict.fromkeys(files, FORMATTED)


# --- The moments of a run, one at a time, as `check` uses them


@pytest.fixture
def installed(home: Path, programs_home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A test that uses a part of the tool in its own process, with the programs."""
    monkeypatch.setenv("XDG_DATA_HOME", str(programs_home))


def names_and_contents(changes: Sequence[Change]) -> list[tuple[str, bytes]]:
    return [(change.original.path.name, change.content) for change in changes]


@pytest.mark.usefixtures("installed")
def test_formatting_at_three_moments(
    stage: Stage,
    tmp_path: Path,
    versions: dict[str, str],
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Each does only its part, and none writes into the project."""
    files = {"a.cpp": REFUSED, "b.cpp": UNFORMATTED, "c.cmake": UNFORMATTED}
    project = git_project(tmp_path / "demo", {**SETTINGS, **files})
    before = snapshot(project)
    selection = select(project, None, Output())
    with Formatting(project, selection, Output()) as formatting:
        formatting.find_programs()
        assert stage.asked == []
        formatting.check()
        assert stage.asked == ["check clang-format", "check gersemi"]
        assert formatting.has_files
        assert capfd.readouterr() == ("", "")
        formatted = formatting.format()
    assert stage.asked[2:] == ["format clang-format", "format gersemi"]
    assert formatted.looked_at == 4  # also CMakeLists.txt
    assert names_and_contents(formatted.changes) == [
        ("b.cpp", b"a b\n"),
        ("c.cmake", b"a b\n"),
    ]
    assert formatted.refusals == (
        Refusal(project / "a.cpp", "MESSAGE of a.cpp", "LINE"),
    )
    assert formatted.versions == (versions[CLANG_FORMAT], versions[GERSEMI])
    assert isinstance(formatted, Formatted)
    assert capfd.readouterr() == ("", "LINE\nMESSAGE of a.cpp\n")
    assert snapshot(project) == before
    assert stage.work is not None
    assert not stage.work.exists()


@pytest.mark.usefixtures("installed", "stage")
def test_the_left_out_files_are_told_when_asked(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    files = {CPP: OFF, "a.cpp": UNFORMATTED}
    project = git_project(tmp_path / "demo", files)
    (project / "CMakeLists.txt").unlink()
    monkeypatch.chdir(project)
    selection = select(project, None, Output())
    with Formatting(project, selection, Output()) as formatting:
        formatting.find_programs()
        formatting.check()
        assert not formatting.has_files
        assert capfd.readouterr() == ("", "")
        formatting.tell_left_out()
    assert capfd.readouterr() == ("", told("notice: left out: a.cpp: switched off"))


@pytest.mark.usefixtures("installed")
def test_settings_that_change_before_formatting(stage: Stage, tmp_path: Path) -> None:
    """The settings of the moment of the choice count."""
    project = git_project(tmp_path / "demo", {CPP: "", "a.cpp": UNFORMATTED})
    selection = select(project, None, Output())
    with Formatting(project, selection, Output()) as formatting:
        formatting.find_programs()
        formatting.check()
        (project / CPP).write_text("new\n", encoding="utf-8")
        with pytest.raises(PassingError) as error:
            formatting.format()
    assert str(error.value) == (
        f"{project / CPP} has changed meanwhile; run the command again"
    )
    assert stage.asked[-1] == "format clang-format"


@pytest.mark.usefixtures("home", "stage")
def test_a_dry_run_cannot_know_whether_files_are_left(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Without the formatters nobody can say that the settings leave all out."""
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    project = git_project(tmp_path / "demo", {CPP: OFF, "a.cpp": UNFORMATTED})
    (project / "CMakeLists.txt").unlink()
    selection = select(project, None, Output())
    with Formatting(project, selection, Output(dry_run=True)) as formatting:
        formatting.find_programs()
        formatting.check()
        assert formatting.has_files
        assert formatting.unknown == (
            "only a real run can find out which files it would format"
        )
