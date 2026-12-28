"""The programs of the tool: their versions, their folders and their installation."""

import os
import platform
import re
import shlex
import shutil
import subprocess
import sys
import sysconfig
import time
from collections.abc import Mapping
from pathlib import Path
from typing import Final

import pytest

from devflow4qt.output import Output, Status, ToolError
from devflow4qt.process import ask
from devflow4qt.programs import (
    CLANG_FORMAT,
    CLANG_TIDY,
    GERSEMI,
    Program,
    data_folder,
    find_programs,
    gersemi_command,
)
from tests.support import contents, git, lock, not_as_root, write_pyproject

UV_ADDRESS: Final = "https://docs.astral.sh/uv/getting-started/installation/"
CMAKE_PLACE: Final = "cmake/data/bin/cmake"
NINJA_PLACE: Final = "bin/ninja"
CLANG_FORMAT_PLACE: Final = "clang_format/data/bin/clang-format"
GERSEMI_PLACE: Final = "gersemi/__main__.py"
CLANG_TIDY_PLACE: Final = "clang_tidy/data/bin/clang-tidy"
# What uv is asked for; the parser for YAML is not in the wheel of gersemi.
GERSEMI_REQUIREMENTS: Final = ("gersemi==0.30.0", "pyyaml==6.0.5")
# The first line of `--version`; the Ninja of the package has a longer one.
VERSION_LINES: Final = {"cmake": "cmake version {}", "ninja": "{}.git"}


@pytest.fixture
def data(home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """The folder of data of a test, in which nothing is installed."""
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    return tmp_path / "data/devflow4qt"


@pytest.fixture
def installed(
    home: Path, programs_home: Path, monkeypatch: pytest.MonkeyPatch
) -> dict[str, Program]:
    """The folder of data that has the programs; a test only reads it."""
    monkeypatch.setenv("XDG_DATA_HOME", str(programs_home))
    folder = programs_home / "devflow4qt/programs"
    return {
        "cmake": Program(
            "cmake", "4.4.5", folder / "cmake-4.4.5" / CMAKE_PLACE, "devflow4qt"
        ),
        "ninja": Program(
            "ninja", "1.13.2", folder / "ninja-1.13.2" / NINJA_PLACE, "devflow4qt"
        ),
    }


@pytest.fixture
def project(tmp_path: Path) -> Path:
    folder = tmp_path / "project"
    folder.mkdir()
    return folder


def version_line(program: Path) -> str:
    answer = subprocess.run(
        [program, "--version"], capture_output=True, text=True, check=True
    )
    return answer.stdout.splitlines()[0]


def assert_runs(program: Program) -> None:
    expected = VERSION_LINES[program.name].format(program.version)
    assert version_line(program.path).startswith(expected)


def install_line(data: Path, name: str, requirement: str, uv: str) -> str:
    """Return the line of the design for one program of a version.

    Several requirements stand in one text, with a space between them.
    """
    requirements = " ".join(map(shlex.quote, requirement.split()))
    final = data / "programs" / name
    temporary = f"{final}.{os.getpid()}.tmp"
    quoted = shlex.quote(str(data))
    return (
        f"mkdir -p {quoted} && {shlex.quote(uv)} pip install --directory {quoted} "
        f"--python {shlex.quote(sys.executable)} --only-binary :all: --link-mode copy "
        f"--target {shlex.quote(temporary)} {requirements} "
        f"&& mv -T {shlex.quote(temporary)} {shlex.quote(str(final))}"
    )


def uv_path() -> str:
    found = os.environ.get("UV") or shutil.which("uv")
    assert found
    return found


def uv_that_then(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, more: str) -> None:
    """Let `uv` be the real one, followed by shell code; `$target` is its `--target`."""
    script = tmp_path / "uv"
    script.write_text(
        f'#!/bin/sh\n{shlex.quote(uv_path())} "$@" || exit\n'
        'while [ "$1" != --target ]; do shift; done\ntarget=$2\n'
        f"{more}\n",
        encoding="utf-8",
    )
    script.chmod(0o755)
    monkeypatch.setenv("UV", str(script))


def hide_uv(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (tmp_path / "empty").mkdir()
    monkeypatch.setenv("PATH", str(tmp_path / "empty"))
    monkeypatch.delenv("UV", raising=False)


# --- The folder of data


@pytest.mark.parametrize(
    ("value", "folder"),
    [
        ("/srv/data", "/srv/data/devflow4qt"),
        ("relative", "{home}/.local/share/devflow4qt"),
        ("", "{home}/.local/share/devflow4qt"),
        (None, "{home}/.local/share/devflow4qt"),
    ],
)
def test_data_folder(
    value: str | None, folder: str, home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    if value is not None:
        monkeypatch.setenv("XDG_DATA_HOME", value)
    assert data_folder() == Path(folder.format(home=home))


# --- The installation


def test_install(
    home: Path,
    project: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Two real installations and two of the printed lines: about 3 s."""
    # The printed lines have to work with such a path too.
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data of 'me' $HOME; \u00fc"))
    data = tmp_path / "data of 'me' $HOME; \u00fc/devflow4qt"
    expected = {
        "cmake": Program(
            "cmake", "4.4.5", data / "programs/cmake-4.4.5" / CMAKE_PLACE, "devflow4qt"
        ),
        "ninja": Program(
            "ninja",
            "1.13.2",
            data / "programs/ninja-1.13.2" / NINJA_PLACE,
            "devflow4qt",
        ),
    }
    assert find_programs(("cmake", "ninja"), project, Output()) == expected
    printed = capsys.readouterr()
    lines = printed.err.splitlines()
    assert printed.out == ""
    assert lines == [
        install_line(data, "cmake-4.4.5", "cmake==4.4.5", uv_path()),
        install_line(data, "ninja-1.13.2", "ninja==1.13.2", uv_path()),
    ]
    assert sorted(path.name for path in (data / "programs").iterdir()) == [
        ".gitignore",
        "cmake-4.4.5",
        "ninja-1.13.2",
    ]
    # A CI can want this folder in the project, where git would see all of it.
    git(data.parent, "init", "--quiet")
    git(data.parent, "add", "--all")
    git(data.parent, "diff", "--cached", "--quiet")  # it fails when there is something
    for program in expected.values():
        assert_runs(program)
    shutil.rmtree(data.parent)
    for line in lines:
        subprocess.run(["sh", "-c", line], cwd=project, check=True)
    for program in expected.values():
        assert_runs(program)
    assert contents(project) == {}


def test_an_ignore_file_that_is_there(
    data: Path, project: Path, tmp_path: Path
) -> None:
    """The folder of data can be one of the user, such as a checkout of this project."""
    of_the_user, elsewhere = data / ".gitignore", tmp_path / "rules"
    (data / "programs").mkdir(parents=True)
    for path in (of_the_user, elsewhere):
        path.write_text("/build/\n", encoding="utf-8")
    find_programs(("ninja",), project, Output())
    ours = data / "programs/.gitignore"
    assert ours.read_text(encoding="utf-8") == "*\n"
    # Nor does the next installation change it, or what it leads to.
    ours.unlink()
    ours.symlink_to(elsewhere)
    find_programs(("cmake",), project, Output())
    assert ours.readlink() == elsewhere
    assert of_the_user.read_text(encoding="utf-8") == "/build/\n"
    assert elsewhere.read_text(encoding="utf-8") == "/build/\n"


def test_install_the_formatters(
    data: Path, project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The folder of gersemi does not have its version alone: more is in it."""
    programs = find_programs((CLANG_FORMAT, GERSEMI), project, Output())
    folders = sorted(path.name for path in (data / "programs").glob("[!.]*"))
    assert folders[0] == "clang-format-23.1.8"
    assert re.fullmatch(r"gersemi-[0-9a-f]{16}", folders[1])
    assert len(folders) == 2
    clang_format, gersemi = (data / "programs" / name for name in folders)
    assert programs == {
        "clang-format": Program(
            "clang-format", "23.1.8", clang_format / CLANG_FORMAT_PLACE, "devflow4qt"
        ),
        "gersemi": Program("gersemi", "0.30.0", gersemi / GERSEMI_PLACE, "devflow4qt"),
    }
    assert capsys.readouterr().err.splitlines() == [
        install_line(data, folders[0], "clang-format==23.1.8", uv_path()),
        install_line(data, folders[1], " ".join(GERSEMI_REQUIREMENTS), uv_path()),
    ]
    assert "clang-format version 23.1.8" in version_line(programs[CLANG_FORMAT].path)
    answer = ask(gersemi_command(programs[GERSEMI], ("--version",), project))
    assert answer.stdout.startswith("gersemi 0.30.0\n")
    assert contents(project) == {}


@pytest.mark.usefixtures("installed")
def test_a_second_call_for_the_formatters_starts_nothing(
    programs: Mapping[str, Program],
    project: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    hide_uv(tmp_path, monkeypatch)
    found = find_programs((CLANG_FORMAT, GERSEMI), project, Output(verbose=True))
    assert found == {name: programs[name] for name in (CLANG_FORMAT, GERSEMI)}
    assert capsys.readouterr().err == (
        "devflow4qt: detail: clang-format 23.1.8 at "
        f"{found[CLANG_FORMAT].path} (the version of devflow4qt)\n"
        "devflow4qt: detail: gersemi 0.30.0 at "
        f"{found[GERSEMI].path} (the version of devflow4qt)\n"
    )


@pytest.mark.parametrize("changed", ["Python", "computer"])
def test_gersemi_belongs_to_a_python_and_a_computer(
    changed: str, data: Path, project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A part of it is compiled for one minor version of Python."""

    def folders() -> list[str]:
        names = (CLANG_FORMAT, GERSEMI)
        found = find_programs(names, project, Output(dry_run=True))
        return [
            str(found[name].path.relative_to(data / "programs")).partition("/")[0]
            for name in names
        ]

    clang_format, gersemi = folders()
    if changed == "Python":
        monkeypatch.setattr(platform, "python_version", lambda: "3.99.0")
    else:
        monkeypatch.setattr(sysconfig, "get_platform", lambda: "linux-aarch64")
    assert folders()[0] == clang_format
    assert folders()[1] != gersemi


@pytest.mark.parametrize(
    ("marker", "is_kept"),
    [
        ("sys_platform == 'linux'", True),
        ("python_full_version >= '3.12.1'", False),
        ("implementation_version >= '3.12.1'", False),
    ],
)
def test_the_last_number_of_the_version_of_python(
    marker: str,
    is_kept: bool,
    data: Path,
    project: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A runner can have another Python than a start by hand, and needs no other folder.

    Only a marker that compares all of the version lets uv choose by its last number.
    """

    def folder() -> str:
        ninja = find_programs(("ninja",), project, Output(dry_run=True))["ninja"]
        return ninja.path.parent.parent.name

    write_pyproject(project, f'"ninja==1.13.2 ; {marker}"')
    lock(project)
    monkeypatch.setattr(platform, "python_version", lambda: "3.99.0")
    first = folder()
    monkeypatch.setattr(platform, "python_version", lambda: "3.99.1")
    assert (folder() == first) is is_kept


@pytest.mark.usefixtures("home")  # gersemi makes a folder for its cache there
def test_the_start_of_gersemi(
    programs: Mapping[str, Program], project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """No file of the project and no package of the user takes the place of its own."""
    for name in [name for name in os.environ if name.startswith("PYTHON")]:
        monkeypatch.delenv(name)
    for folder in (project, project / "of the user"):
        folder.mkdir(exist_ok=True)
        (folder / "yaml.py").write_text("raise SystemExit(9)\n", encoding="utf-8")
    monkeypatch.setenv("PYTHONPATH", str(project / "of the user"))
    (project / ".gersemirc").write_text("indent: 2\n", encoding="utf-8")
    (project / "a.cmake").write_text("if(A)\n  set(B 1)\nendif()\n", encoding="utf-8")
    monkeypatch.setenv("PYTHONVERBOSE", "1")  # it would print much more
    command = gersemi_command(programs[GERSEMI], ("--check", "a.cmake"), project)
    place = programs[GERSEMI].path.parent.parent
    assert command.text() == (
        f"env -u PYTHONVERBOSE PYTHONPATH={shlex.quote(str(place))} "
        f"{shlex.quote(sys.executable)} "
        "-P -m gersemi --no-cache --check a.cmake"
    )
    answer = ask(command)
    assert (answer.returncode, answer.stdout, answer.stderr) == (0, "", "")
    # What a user pastes does the same.
    pasted = subprocess.run(
        ["sh", "-c", command.text()], cwd=project, capture_output=True, check=False
    )
    assert (pasted.returncode, pasted.stdout, pasted.stderr) == (0, b"", b"")


def test_a_second_call_starts_nothing(
    installed: Mapping[str, Program],
    project: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    hide_uv(tmp_path, monkeypatch)
    assert find_programs(("cmake", "ninja"), project, Output()) == installed
    assert capsys.readouterr() == ("", "")


def test_left_overs(data: Path, project: Path) -> None:
    old = [
        *("cmake-4.4.5.1.tmp", "ninja-fedcba9876543210.22.tmp"),
        *("clang-format-23.1.8.1.tmp", "gersemi-0123456789abcdef.1.tmp"),
        "clang-tidy-23.1.8.1.tmp",
    ]
    new = "cmake-4.4.5.2.tmp"
    # Nothing that has another name is from an installation, however old it is.
    of_others = [
        *("cmake-.1.tmp", "cmake-4.4.5.old.tmp", "clang-query-1.1.tmp"),
        *("my-cmake-4.4.5.1.tmp", "ninja-1.13.2.1.tmp.tmp", "work.tmp"),
        *("cmake-backup.2026.tmp", "ninja-fedcba987654321.22.tmp"),
    ]
    day_ago = time.time() - 25 * 60 * 60
    for name in (*old, new, *of_others):
        folder = data / "programs" / name
        (folder / "bin").mkdir(parents=True)
        if name != new:
            os.utime(folder, (day_ago, day_ago))
    find_programs(("ninja",), project, Output())
    left = {path.name for path in (data / "programs").iterdir()}
    assert left == {new, *of_others, "ninja-1.13.2", ".gitignore"}


def test_a_left_over_of_the_same_process_is_not_used(data: Path, project: Path) -> None:
    left = data / f"programs/ninja-1.13.2.{os.getpid()}.tmp"
    left.mkdir(parents=True)
    (left / "from-before").touch()
    ninja = find_programs(("ninja",), project, Output())["ninja"]
    assert not (ninja.path.parent.parent / "from-before").exists()


def test_two_at_the_same_time(
    data: Path, project: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Another run has its folder in place just before this one renames its own.
    uv_that_then(
        tmp_path,
        monkeypatch,
        'cp -r "$target" "${target%.*.tmp}" && touch "${target%.*.tmp}/first"',
    )
    ninja = find_programs(("ninja",), project, Output())["ninja"]
    assert_runs(ninja)
    programs = data / "programs"
    assert {path.name for path in programs.iterdir()} == {".gitignore", "ninja-1.13.2"}
    assert (programs / "ninja-1.13.2/first").exists()


def test_an_incomplete_folder(data: Path, project: Path) -> None:
    folder = data / "programs/cmake-4.4.5"
    folder.mkdir(parents=True)
    with pytest.raises(ToolError) as error:
        find_programs(("cmake",), project, Output())
    assert error.value.status == Status.FAILED
    assert str(error.value) == (
        f"{folder} has no program cmake; remove this folder and run the command again"
    )


def test_a_link_to_nothing_in_the_place_of_the_folder(
    data: Path, project: Path, tmp_path: Path
) -> None:
    folder = data / "programs/ninja-1.13.2"
    folder.parent.mkdir(parents=True)
    folder.symlink_to(tmp_path / "gone")
    with pytest.raises(ToolError) as error:
        find_programs(("ninja",), project, Output())
    assert error.value.status == Status.FAILED
    assert str(error.value) == (
        f"cannot make {folder}: Not a directory; "
        "allow writing there or set XDG_DATA_HOME"
    )


@pytest.mark.parametrize(
    ("name", "place", "package"),
    [
        ("ninja", NINJA_PLACE, "ninja==1.13.2"),
        # Its folder is named by its package, as `clang_format-23.1.8.dist-info`.
        (CLANG_FORMAT, CLANG_FORMAT_PLACE, "clang-format==23.1.8"),
        (GERSEMI, GERSEMI_PLACE, " ".join(GERSEMI_REQUIREMENTS)),
    ],
)
def test_a_package_without_the_program(
    *,
    name: str,
    place: str,
    package: str,
    data: Path,
    project: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    uv_that_then(tmp_path, monkeypatch, f'rm "$target/{place}"')
    with pytest.raises(ToolError) as error:
        find_programs((name,), project, Output())
    assert error.value.status == Status.FAILED
    assert str(error.value) == (
        f"the package {package} has no program {name} at the known places; "
        "report this to devflow4qt"
    )
    assert [path.name for path in (data / "programs").iterdir()] == [".gitignore"]


def test_a_folder_of_data_that_cannot_be_made(
    home: Path, project: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "file").touch()
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "file"))
    with pytest.raises(ToolError) as error:
        find_programs(("ninja",), project, Output())
    assert error.value.status == Status.FAILED
    assert str(error.value) == (
        f"cannot make {tmp_path}/file/devflow4qt/programs: Not a directory; "
        "allow writing there or set XDG_DATA_HOME"
    )


@not_as_root
def test_a_folder_of_data_that_cannot_be_searched(
    home: Path, project: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    closed = tmp_path / "closed"
    closed.mkdir()
    monkeypatch.setenv("XDG_DATA_HOME", str(closed))
    closed.chmod(0)
    try:
        with pytest.raises(ToolError) as error:
            find_programs(("ninja",), project, Output())
    finally:
        closed.chmod(0o755)
    assert error.value.status == Status.FAILED
    assert str(error.value) == (
        f"cannot make {closed}/devflow4qt/programs/ninja-1.13.2: Permission denied; "
        "allow writing there or set XDG_DATA_HOME"
    )


@pytest.mark.parametrize("locked", [False, True], ids=["install", "export"])
def test_no_uv(
    locked: bool,
    data: Path,
    project: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    if locked:
        write_pyproject(project, '"ninja==1.13.2"')
        (project / "uv.lock").touch()
    hide_uv(tmp_path, monkeypatch)
    with pytest.raises(ToolError) as error:
        find_programs(("ninja",), project, Output())
    assert error.value.status == Status.MISSING
    assert str(error.value) == f"uv is not there; install it: {UV_ADDRESS}"
    assert not data.exists()


def test_uv_that_the_variable_names_and_that_is_not_there(
    data: Path, project: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The uv in PATH is not taken instead of it.
    monkeypatch.setenv("UV", str(tmp_path / "gone/uv"))
    with pytest.raises(ToolError) as error:
        find_programs(("ninja",), project, Output())
    assert error.value.status == Status.MISSING


def test_uv_of_the_path(
    data: Path,
    project: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    uv_that_then(tmp_path, monkeypatch, "")
    monkeypatch.delenv("UV")
    monkeypatch.setenv("PATH", f"{tmp_path}:{os.environ['PATH']}")
    find_programs(("ninja",), project, Output(dry_run=True))
    line = install_line(data, "ninja-1.13.2", "ninja==1.13.2", str(tmp_path / "uv"))
    assert capsys.readouterr().out == f"{line}\n"


def test_no_network(
    data: Path,
    project: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("UV_OFFLINE", "1")
    monkeypatch.setenv("UV_CACHE_DIR", str(tmp_path / "cache"))
    with pytest.raises(ToolError) as error:
        find_programs(("ninja",), project, Output())
    assert error.value.status == Status.FAILED
    assert str(error.value) == (
        "uv could not install ninja==1.13.2; see its message above, "
        "and run the command again when the reason is gone"
    )
    assert "network was disabled" in capfd.readouterr().err
    assert [path.name for path in (data / "programs").iterdir()] == [".gitignore"]


# --- A dry run


def test_a_dry_run_installs_nothing(
    data: Path, project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    programs = find_programs(("cmake", "ninja"), project, Output(dry_run=True))
    assert programs == {
        "cmake": Program(
            "cmake", "4.4.5", data / "programs/cmake-4.4.5" / CMAKE_PLACE, "devflow4qt"
        ),
        "ninja": Program(
            "ninja",
            "1.13.2",
            data / "programs/ninja-1.13.2" / NINJA_PLACE,
            "devflow4qt",
        ),
    }
    out = (
        f"{install_line(data, 'cmake-4.4.5', 'cmake==4.4.5', uv_path())}\n"
        f"{install_line(data, 'ninja-1.13.2', 'ninja==1.13.2', uv_path())}\n"
    )
    assert capsys.readouterr() == (out, "")
    assert not data.parent.exists()


def test_a_dry_run_names_the_formatters(
    data: Path, project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    names = (CLANG_FORMAT, GERSEMI)
    programs = find_programs(names, project, Output(dry_run=True))
    folder = programs[GERSEMI].path.parents[1]
    assert programs == {
        "clang-format": Program(
            "clang-format",
            "23.1.8",
            data / "programs/clang-format-23.1.8" / CLANG_FORMAT_PLACE,
            "devflow4qt",
        ),
        "gersemi": Program("gersemi", "0.30.0", folder / GERSEMI_PLACE, "devflow4qt"),
    }
    out = (
        f"{install_line(data, 'clang-format-23.1.8', 'clang-format==23.1.8', uv_path())}\n"
        f"{install_line(data, folder.name, ' '.join(GERSEMI_REQUIREMENTS), uv_path())}\n"
    )
    assert capsys.readouterr() == (out, "")
    assert not data.parent.exists()


@pytest.mark.parametrize("is_there", [False, True], ids=["empty", "full"])
@pytest.mark.usefixtures("data")
def test_a_dry_run_without_uv(
    *,
    is_there: bool,
    programs_home: Path,
    project: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Nobody knows the version, so that of the tool is neither installed nor asked."""
    if is_there:
        monkeypatch.setenv("XDG_DATA_HOME", str(programs_home))
    write_pyproject(project, '"ninja==1.11.1.4"')
    (project / "uv.lock").touch()
    hide_uv(tmp_path, monkeypatch)
    output = Output(dry_run=True, verbose=True)
    ninja = find_programs(("ninja",), project, output)["ninja"]
    place = data_folder() / "programs/ninja-VERSION" / NINJA_PLACE
    assert ninja == Program("ninja", "", place, "uv.lock")
    assert not place.exists()
    assert capsys.readouterr() == (
        "",
        "devflow4qt: notice: only a real run can find out which versions "
        f"{project}/uv.lock fixes, because uv is not there\n"
        "devflow4qt: notice: uv is not there, and a real run needs it to read "
        f"{project}/uv.lock: {UV_ADDRESS}\n"
        "devflow4qt: detail: ninja, whose version is not known yet (uv.lock fixes it)\n",
    )


@pytest.mark.parametrize(
    ("name", "requirement"),
    [
        ("ninja", "ninja==1.13.2 ; sys_platform == 'linux'"),
        ("cmake", "cmake==4.4.4 ; sys_platform == 'win32'"),
    ],
)
def test_a_dry_run_cannot_tell_which_line_counts(
    name: str,
    requirement: str,
    data: Path,
    project: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    write_pyproject(project, f'"{requirement}"')
    lock(project)
    program = find_programs((name,), project, Output(dry_run=True))[name]
    assert (program.version, program.origin) == ("", "uv.lock")
    folder = program.path
    while folder.parent != data / "programs":
        folder = folder.parent
    assert re.fullmatch(rf"{name}-[0-9a-f]{{16}}", folder.name)
    out, err = capsys.readouterr()
    assert out.endswith(f" {folder}\n")
    assert err == (
        f"devflow4qt: notice: only a real run can find out which version of {name} "
        "is for this computer\n"
    )
    assert not data.parent.exists()


# --- The group `dev` without a lock file


@pytest.mark.parametrize(
    ("toml", "names"),
    [
        ('[dependency-groups]\ndev = ["cmake==4.4.4"]', "cmake"),
        ('[dependency-groups]\ndev = ["CMake>=4"]', "cmake"),
        ("[dependency-groups]\ndev = ['cmake[x] ; python_version>\"3\"']", "cmake"),
        ('[dependency-groups]\nDev = ["ninja", "cmake"]', "cmake and ninja"),
        (
            '[dependency-groups]\ndev = [{include-group = "build"}]\nbuild = ["ninja"]',
            "ninja",
        ),
        (
            '[dependency-groups]\ndev = [{include-group = "a"}]\n'
            'a = ["cmake", {include-group = "B_c"}]\n'
            'b-c = [{include-group = "dev"}, "Ninja"]',
            "cmake and ninja",
        ),
        ('[dependency-groups]\ndev = ["cmake-format", "pytest"]', ""),
        ('[dependency-groups]\ntest = ["cmake"]', ""),
        ('[project]\nname = "demo"', ""),
        ("dependency-groups = 1", ""),
        ('[dependency-groups]\ndev = "cmake"', ""),
        ('[dependency-groups]\ndev = [1, "", {include-group = 2}]', ""),
    ],
)
def test_names_in_the_group(
    toml: str,
    names: str,
    installed: Mapping[str, Program],
    project: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    (project / "pyproject.toml").write_text(toml, encoding="utf-8")
    assert find_programs(("cmake", "ninja"), project, Output()) == installed
    notice = (
        f"devflow4qt: notice: the versions of {names} in the group dev of "
        f"{project}/pyproject.toml do not count without uv.lock; "
        "run uv lock to fix them\n"
    )
    assert capsys.readouterr() == ("", notice if names else "")


@pytest.mark.parametrize(
    "content", [b"dev = [", b"# \xfc"], ids=["not TOML", "not UTF-8"]
)
def test_a_pyproject_that_cannot_be_understood(
    content: bytes, installed: Mapping[str, Program], project: Path
) -> None:
    (project / "pyproject.toml").write_bytes(content)
    with pytest.raises(ToolError) as error:
        find_programs(("cmake",), project, Output())
    assert error.value.status == Status.WRONG
    message = str(error.value)
    assert message.startswith(f"{project}/pyproject.toml is no valid TOML: ")
    assert message.endswith("; correct it")


@not_as_root
def test_a_pyproject_that_cannot_be_read(
    installed: Mapping[str, Program], project: Path
) -> None:
    write_pyproject(project, '"cmake"')
    path = project / "pyproject.toml"
    path.chmod(0)
    with pytest.raises(ToolError) as error:
        find_programs(("cmake",), project, Output())
    assert error.value.status == Status.WRONG
    assert (
        str(error.value) == f"cannot read {path}: Permission denied; allow reading it"
    )


# --- Versions of the project


@pytest.mark.parametrize("space", [" ", "\\t ", "\\n"], ids=["space", "tab", "line"])
def test_white_space_before_a_requirement(
    space: str, data: Path, project: Path
) -> None:
    """Uv takes it, so the version of the project counts."""
    write_pyproject(project, f'"{space}cmake==4.4.4"')
    lock(project)
    cmake = find_programs(("cmake",), project, Output(dry_run=True))["cmake"]
    assert (cmake.version, cmake.origin) == ("4.4.4", "uv.lock")


def test_version_of_a_project(data: Path, project: Path) -> None:
    """A real `uv.lock` and a real installation of another CMake."""
    write_pyproject(project, '"cmake==4.4.4", "cmake-format==0.6.13"')
    lock(project)
    before = contents(project)
    cmake = find_programs(("cmake",), project, Output())["cmake"]
    assert cmake == Program(
        "cmake", "4.4.4", data / "programs/cmake-4.4.4" / CMAKE_PLACE, "uv.lock"
    )
    assert_runs(cmake)
    assert contents(project) == before


def test_variables_of_uv_that_would_hide_the_group(
    data: Path, project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    write_pyproject(project, '"ninja==1.11.1.4"')
    lock(project)
    monkeypatch.setenv("UV_FROZEN", "1")
    monkeypatch.setenv("UV_NO_DEV", "1")
    monkeypatch.setenv("UV_NO_GROUP", "dev")
    ninja = find_programs(("ninja",), project, Output())["ninja"]
    assert (ninja.version, ninja.origin) == ("1.11.1.4", "uv.lock")
    # The program of this package leaves the fourth number out.
    assert version_line(ninja.path).startswith("1.11.1.git")


def test_a_package_whose_bin_holds_a_script(data: Path, project: Path) -> None:
    write_pyproject(project, '"ninja==1.11.1.1"')
    lock(project)
    ninja = find_programs(("ninja",), project, Output())["ninja"]
    assert ninja.path == data / "programs/ninja-1.11.1.1/ninja/data/bin/ninja"
    assert version_line(ninja.path).startswith("1.11.1.git")


def test_only_a_program_that_the_group_names_gets_its_version(
    installed: Mapping[str, Program],
    project: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    # A lock that does not fit is not looked at when the group names no program.
    write_pyproject(project, '"iniconfig"')
    (project / "uv.lock").write_text("not a lock", encoding="utf-8")
    assert find_programs(("cmake", "ninja"), project, Output()) == installed
    assert capsys.readouterr() == ("", "")


def test_lock_that_does_not_fit(
    data: Path, project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    write_pyproject(project, '"ninja==1.11.1.4"')
    lock(project)
    write_pyproject(project, '"ninja==1.13.2"')
    with pytest.raises(ToolError) as error:
        find_programs(("ninja",), project, Output(dry_run=True))
    assert error.value.status == Status.WRONG
    assert str(error.value) == (
        f"{project}/uv.lock does not give the versions of the group dev; see the "
        f"message of uv above, and run uv lock in {project} when the file is out of date"
    )
    out, err = capsys.readouterr()
    command, *message = err.splitlines()
    assert out == ""
    assert command == (
        "env -u UV_FROZEN -u UV_NO_DEV -u UV_NO_GROUP UV_PYTHON_DOWNLOADS=never "
        f"{shlex.quote(uv_path())} export --locked --only-group dev --no-emit-project "
        f"--no-header --no-annotate --no-hashes --project {project}"
    )
    assert "needs to be updated" in "\n".join(message)
    assert not data.exists()


def test_member_of_a_workspace(data: Path, tmp_path: Path) -> None:
    root = tmp_path / "workspace"
    root.mkdir()
    (root / "pyproject.toml").write_text(
        '[tool.uv.workspace]\nmembers = ["libs/member"]\n', encoding="utf-8"
    )
    member = root / "libs/member"
    write_pyproject(member, '"ninja==1.11.1.4"')
    lock(member)
    assert (root / "uv.lock").is_file()
    ninja = find_programs(("ninja",), member, Output())["ninja"]
    assert (ninja.version, ninja.origin) == ("1.11.1.4", "uv.lock")


@pytest.mark.parametrize(
    ("above", "locked"),
    [
        ('[project]\nname = "other"', True),
        ("[tool.uv.workspace]\nmembers = []", False),
        ("not TOML [", True),
    ],
    ids=["no workspace", "workspace without a lock", "a file that is no TOML"],
)
def test_only_the_lock_of_a_workspace_counts(
    above: str,
    locked: bool,
    installed: Mapping[str, Program],
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    (tmp_path / "pyproject.toml").write_text(above, encoding="utf-8")
    if locked:
        (tmp_path / "uv.lock").touch()
    member = tmp_path / "member"
    write_pyproject(member, '"ninja"')
    assert find_programs(("cmake", "ninja"), member, Output()) == installed
    assert "without uv.lock" in capsys.readouterr().err


@pytest.mark.parametrize(
    "dev",
    [
        "\"ninja==1.13.2 ; sys_platform == 'linux'\", "
        "\"ninja==1.11.1.4 ; sys_platform != 'linux'\"",
        "\"ninja==1.13.2 ; sys_platform == 'linux'\"",
    ],
    ids=["several lines", "one line with a marker"],
)
def test_lines_that_uv_has_to_choose_from(
    dev: str, data: Path, project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # The folder of this version is there, but a marker can mean another one elsewhere.
    find_programs(("ninja",), project, Output())
    write_pyproject(project, dev)
    lock(project)
    capsys.readouterr()
    ninja = find_programs(("ninja",), project, Output())["ninja"]
    folder = ninja.path.parent.parent
    assert ninja == Program("ninja", "1.13.2", folder / NINJA_PLACE, "uv.lock")
    assert folder.parent == data / "programs"
    assert re.fullmatch(r"ninja-[0-9a-f]{16}", folder.name)
    assert_runs(ninja)
    assert len(capsys.readouterr().err.splitlines()) == 1
    assert find_programs(("ninja",), project, Output())["ninja"] == ninja
    assert capsys.readouterr() == ("", "")


@pytest.mark.parametrize("changed", ["lines", "Python", "computer"])
def test_another_choice_gets_another_folder(
    changed: str, data: Path, project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def folder() -> str:
        ninja = find_programs(("ninja",), project, Output(dry_run=True))["ninja"]
        return ninja.path.parent.parent.name

    write_pyproject(project, "\"ninja==1.13.2 ; sys_platform == 'linux'\"")
    lock(project)
    first = folder()
    assert folder() == first
    if changed == "lines":
        write_pyproject(project, "\"ninja==1.13.2 ; sys_platform != 'win32'\"")
        lock(project)
    elif changed == "Python":
        monkeypatch.setattr(platform, "python_version", lambda: "3.99.0")
    else:
        monkeypatch.setattr(sysconfig, "get_platform", lambda: "linux-aarch64")
    assert folder() != first


@pytest.mark.parametrize(
    "marker",
    ["sys_platform == 'win32'", "python_version < '3'"],
    ids=["another computer", "no line at all"],
)
def test_no_line_for_this_computer(
    marker: str, data: Path, project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    write_pyproject(project, f'"ninja==1.11.1.4 ; {marker}"')
    lock(project)
    notice = (
        f"devflow4qt: notice: no line of {project}/uv.lock for ninja is for this "
        "computer; the version of the tool is used\n"
    )
    expected = Program(
        "ninja", "1.13.2", data / "programs/ninja-1.13.2" / NINJA_PLACE, "devflow4qt"
    )
    assert find_programs(("ninja",), project, Output())["ninja"] == expected
    assert notice in capsys.readouterr().err
    assert find_programs(("ninja",), project, Output())["ninja"] == expected
    assert capsys.readouterr() == ("", notice)


# --- The formatters of a project

# gersemi takes `--config` from this version on, and the tool hands it its settings so.
OLDEST_GERSEMI: Final = "0.28.0"


def test_the_oldest_clang_format(data: Path, project: Path) -> None:
    """Older packages have the program at another place."""
    write_pyproject(project, '"clang-format==6.0.1"')
    lock(project)
    found = find_programs((CLANG_FORMAT,), project, Output())[CLANG_FORMAT]
    path = data / "programs/clang-format-6.0.1/clang_format/bin/clang-format"
    assert found == Program(CLANG_FORMAT, "6.0.1", path, "uv.lock")
    assert version_line(path).startswith("clang-format version 6.0.1")


def test_a_dry_run_cannot_tell_where_clang_format_is(
    data: Path, project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    write_pyproject(project, '"clang-format==18.1.8"')
    lock(project)
    find_programs((CLANG_FORMAT,), project, Output(dry_run=True))
    assert capsys.readouterr().err == (
        "devflow4qt: notice: only a real run can find out where the package of "
        "clang-format 18.1.8 has its program; the commands name the place of newer "
        "packages\n"
    )


def test_the_oldest_gersemi(data: Path, project: Path) -> None:
    write_pyproject(project, f'"gersemi=={OLDEST_GERSEMI}"')
    lock(project)
    found = find_programs((GERSEMI,), project, Output())[GERSEMI]
    assert (found.version, found.origin) == (OLDEST_GERSEMI, "uv.lock")
    (project / "settings.json").write_text('{"indent": 2}', encoding="utf-8")
    (project / "a.cmake").write_text("IF(A)\nset(B 1)\nENDIF()\n", encoding="utf-8")
    arguments = ("--config", "settings.json", "-i", "a.cmake")
    answer = ask(gersemi_command(found, arguments, project))
    assert (answer.returncode, answer.stderr) == (0, "")
    assert (project / "a.cmake").read_text(encoding="utf-8") == (
        "if(A)\n  set(B 1)\nendif()\n"
    )


def test_gersemi_and_its_parser_come_from_the_lock(
    data: Path, project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    write_pyproject(project, '"gersemi==0.29.0", "pyyaml==6.0.2"')
    lock(project)
    found = find_programs((GERSEMI,), project, Output(dry_run=True))[GERSEMI]
    folder = found.path.parents[1]
    assert found == Program(GERSEMI, "0.29.0", folder / GERSEMI_PLACE, "uv.lock")
    assert re.fullmatch(r"gersemi-[0-9a-f]{16}", folder.name)
    requirements = "gersemi==0.29.0 pyyaml==6.0.2"
    line = install_line(data, folder.name, requirements, uv_path())
    assert capsys.readouterr() == (f"{line}\n", "")


def test_a_parser_that_the_lock_chooses_for_gersemi(
    data: Path, project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The group names gersemi alone; the lock still fixes its PyYAML."""
    constraint = '[tool.uv]\nconstraint-dependencies = ["pyyaml==6.0.2"]\n'
    write_pyproject(project, '"gersemi==0.29.0"', constraint)
    lock(project)
    find_programs((GERSEMI,), project, Output(dry_run=True))
    assert " gersemi==0.29.0 pyyaml==6.0.2 && " in capsys.readouterr().out


def test_a_lock_without_the_parser(
    data: Path, project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A project can take it out of its lock; the parser of the tool is used then."""
    excluded = '[tool.uv]\nexclude-dependencies = ["pyyaml"]\n'
    write_pyproject(project, '"gersemi==0.29.0"', excluded)
    lock(project)
    find_programs((GERSEMI,), project, Output(dry_run=True))
    assert " gersemi==0.29.0 pyyaml==6.0.5 && " in capsys.readouterr().out


def test_no_line_of_gersemi_for_this_computer(
    data: Path, project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A line of the parser alone does not make a version of the project."""
    write_pyproject(project, '"gersemi==0.29.0 ; sys_platform == \'win32\'", "pyyaml"')
    lock(project)
    found = find_programs((GERSEMI,), project, Output())[GERSEMI]
    assert (found.version, found.origin) == ("0.30.0", "devflow4qt")
    assert (
        f"devflow4qt: notice: no line of {project}/uv.lock for gersemi is for this "
        "computer; the version of the tool is used\n"
    ) in capsys.readouterr().err


def too_old(project: Path, version: str) -> str:
    return (
        f"{project}/uv.lock fixes gersemi {version}, and devflow4qt needs "
        f"{OLDEST_GERSEMI} or newer; name gersemi>={OLDEST_GERSEMI} in the group dev "
        "of pyproject.toml, and run uv lock"
    )


@pytest.mark.parametrize("dry_run", [False, True], ids=["real", "dry"])
@pytest.mark.parametrize("version", ["0.27.7", "0.9.0"])
def test_a_gersemi_that_is_too_old(
    version: str, dry_run: bool, data: Path, project: Path
) -> None:
    """Nothing is installed: 0.9.0 could not be, its parser has no wheel."""
    write_pyproject(project, f'"gersemi=={version}"')
    lock(project)
    with pytest.raises(ToolError) as error:
        find_programs((GERSEMI,), project, Output(dry_run=dry_run))
    assert str(error.value) == too_old(project, version)
    assert error.value.status == Status.WRONG
    assert not data.exists()


def test_a_gersemi_that_turns_out_too_old(data: Path, project: Path) -> None:
    """With a marker, only the installation tells which version uv has chosen."""
    write_pyproject(project, "\"gersemi==0.27.7 ; sys_platform == 'linux'\"")
    lock(project)
    with pytest.raises(ToolError) as error:
        find_programs((GERSEMI,), project, Output())
    assert str(error.value) == too_old(project, "0.27.7")
    assert error.value.status == Status.WRONG


# --- clang-tidy

# The first version that says with `--verify-config` which checks it does not know.
OLDEST_CLANG_TIDY: Final = "15"


def test_the_clang_tidy_of_the_tool(
    programs: Mapping[str, Program], programs_home: Path
) -> None:
    folder = programs_home / "devflow4qt/programs/clang-tidy-23.1.8"
    assert programs[CLANG_TIDY] == Program(
        "clang-tidy", "23.1.8", folder / CLANG_TIDY_PLACE, "devflow4qt"
    )
    answer = subprocess.run(
        [programs[CLANG_TIDY].path, "--version"],
        capture_output=True,
        text=True,
        check=True,
    )
    assert "LLVM version 23.1.8" in answer.stdout


def test_an_old_clang_tidy_of_a_project(data: Path, project: Path) -> None:
    """A release of the oldest version that the tool works with."""
    write_pyproject(project, '"clang-tidy==15.0.2.1"')
    lock(project)
    found = find_programs((CLANG_TIDY,), project, Output())[CLANG_TIDY]
    path = data / "programs/clang-tidy-15.0.2.1" / CLANG_TIDY_PLACE
    assert found == Program(CLANG_TIDY, "15.0.2.1", path, "uv.lock")
    answer = subprocess.run(
        [path, "--version"], capture_output=True, text=True, check=True
    )
    assert "LLVM version 15.0.2" in answer.stdout


@pytest.mark.parametrize("dry_run", [False, True], ids=["real", "dry"])
def test_a_clang_tidy_that_is_too_old(dry_run: bool, data: Path, project: Path) -> None:
    write_pyproject(project, '"clang-tidy==14.0.6"')
    lock(project)
    with pytest.raises(ToolError) as error:
        find_programs((CLANG_TIDY,), project, Output(dry_run=dry_run))
    assert str(error.value) == (
        f"{project}/uv.lock fixes clang-tidy 14.0.6, and devflow4qt needs "
        f"{OLDEST_CLANG_TIDY} or newer; name clang-tidy>={OLDEST_CLANG_TIDY} in the "
        "group dev of pyproject.toml, and run uv lock"
    )
    assert error.value.status == Status.WRONG
    assert not data.exists()
