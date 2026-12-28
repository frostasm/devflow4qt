"""Build folders that `build` refuses or uses, and two runs in one folder."""

import errno
import fcntl
import os
import shlex
import shutil
import signal
import subprocess
from collections.abc import Callable
from pathlib import Path
from typing import Final

import pytest

from devflow4qt.build_choice import Build
from devflow4qt.cmake import CACHE, read_cache
from devflow4qt.found import Content, Found, check_retry, kept_folder
from devflow4qt.output import Stopped, ToolError
from devflow4qt.programs import Program
from devflow4qt.qt_choice import QtRefusedError
from devflow4qt.record import RECORD, Record, read_record
from devflow4qt.suggest import Arguments
from tests.processes import LIMIT_S, requests_heard, wait_until
from tests.support import (
    BROKEN,
    BUILT,
    EXCHANGE,
    ISOLATED,
    STEP,
    Result,
    cmake_lines,
    fake_qt,
    git,
    lock,
    notices,
    paste,
    plain_cmake,
    removes,
    snapshot,
    write_presets,
    write_project,
    write_pyproject,
)

type Tool = Callable[..., Result]
type Start = Callable[..., subprocess.Popen[bytes]]

# Configuring waits here until the project has the file `go`, after it has left the file
# `configuring`.
WAIT: Final = """\
file(TOUCH "${CMAKE_SOURCE_DIR}/configuring")
execute_process(COMMAND sh -c "while [ ! -e go ]; do sleep 0.01; done"
    WORKING_DIRECTORY "${CMAKE_SOURCE_DIR}")
"""


def preset(folder: str | Path, name: str = "mine") -> dict[str, str]:
    return {"name": name, "binaryDir": str(folder)}


def refused(result: Result, message: str) -> None:
    """Check that a run has ended at the folder, before anything was configured."""
    assert (result.status, result.last) == (2, f"devflow4qt: {message}")
    assert cmake_lines(result.err) == []


@pytest.mark.parametrize("state", ["built", "only its record"])
@pytest.mark.scenario("build", "Folder of another project")
def test_a_folder_of_another_project(state: str, tool: Tool, tmp_path: Path) -> None:
    shared = tmp_path / "shared"
    other = write_project(tmp_path / "other", STEP)
    project = write_project(tmp_path / "demo", STEP)
    for folder in (other, project):
        write_presets(folder, preset(shared))
    assert tool("build", "--preset", "mine", cwd=other).status == 0
    if state == "only its record":  # as after a run that was stopped at first
        (shared / CACHE).unlink()
    before = snapshot(shared), snapshot(project)
    result = tool("build", "--preset", "mine", cwd=project)
    refused(
        result,
        f"{shared} is the build folder of another project, {other}; "
        "give the preset 'mine' another binaryDir",
    )
    assert "rm -r" not in result.err
    assert (snapshot(shared), snapshot(project)) == before


def test_a_build_of_the_tool_in_a_folder_of_another_project(
    tool: Tool, programs: dict[str, Program], tmp_path: Path
) -> None:
    other = write_project(tmp_path / "other", STEP)
    project = write_project(tmp_path / "demo", STEP)
    assert plain_cmake(programs, project, "-S", str(other)).returncode == 0
    before = snapshot(project)
    result = tool("build", cwd=project)
    refused(
        result,
        f"{project / 'build/dev'} is the build folder of another project, {other}; "
        "move that folder away",
    )
    assert "rm -r" not in result.err
    assert snapshot(project) == before


@pytest.mark.parametrize(
    ("folder", "options", "way"),
    [
        pytest.param(
            "notes",
            ["--preset", "mine"],
            "give the preset 'mine' another binaryDir",
            id="preset inside of the project",
        ),
        pytest.param(
            "../notes",
            ["--preset", "mine"],
            "give the preset 'mine' another binaryDir",
            id="preset outside of the project",
        ),
        pytest.param("build/dev", [], "move that folder away", id="build of the tool"),
    ],
)
@pytest.mark.parametrize(
    "files",
    [
        pytest.param({"notes.txt": "mine\n"}, id="a file"),
        pytest.param(
            {CACHE: "X:STRING=1\n", "notes.txt": "mine\n"},
            id="a cache that names no project",
        ),
    ],
)
@pytest.mark.scenario("build", "Folder with other files")
def test_a_folder_with_other_files(
    files: dict[str, str],
    folder: str,
    options: list[str],
    way: str,
    *,
    tool: Tool,
    tmp_path: Path,
) -> None:
    project = write_project(tmp_path / "demo", STEP)
    write_presets(project, preset(f"${{sourceDir}}/{folder}"))
    other_files = Path(os.path.normpath(project / folder))
    other_files.mkdir(parents=True)
    for name, text in files.items():
        (other_files / name).write_text(text, encoding="utf-8")
    before = snapshot(other_files), snapshot(project)
    result = tool("build", *options, cwd=project)
    refused(
        result,
        f"{other_files} is not empty, and no {CACHE} or {RECORD} in it says which "
        f"project it belongs to; {way}",
    )
    assert "rm -r" not in result.err
    assert (snapshot(other_files), snapshot(project)) == before


@pytest.mark.parametrize("there", [False, True], ids=["no build/check", "build/check"])
@pytest.mark.scenario("build", "Reserved folder")
def test_a_link_to_a_reserved_folder(there: bool, tool: Tool, tmp_path: Path) -> None:
    project = write_project(tmp_path / "demo", STEP)
    write_presets(project, preset("${sourceDir}/out"))
    if there:
        (project / "build/check").mkdir(parents=True)
    (project / "out").symlink_to("build/check")
    before = snapshot(project)
    result = tool("build", "--preset", "mine", cwd=project)
    refused(
        result,
        f"the build folder {project / 'out'} is in build/check of the project, "
        "which the tool keeps for itself; choose another build folder",
    )
    assert snapshot(project) == before


@pytest.mark.scenario("build", "Reserved folder")
def test_the_folder_above_the_project(tool: Tool, tmp_path: Path) -> None:
    above = tmp_path / "work"
    project = write_project(above / "demo", STEP)
    write_presets(project, preset("${sourceDir}/.."))
    before = snapshot(above)
    result = tool("build", "--preset", "mine", cwd=project)
    refused(
        result,
        f"the build folder {above} is or holds the folder of the project; "
        "choose another build folder, such as one below build/",
    )
    assert snapshot(above) == before


@pytest.mark.scenario("build", "File system without locks")
def test_a_file_system_without_locks(
    tool: Tool, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    def no_locks(*_: object) -> None:
        raise OSError(errno.ENOLCK, os.strerror(errno.ENOLCK))

    monkeypatch.setattr(fcntl, "flock", no_locks)
    project = write_project(tmp_path / "demo", STEP)
    result = tool("build", cwd=project)
    assert (result.status, result.last) == (0, BUILT)
    assert (project / "build/dev/built").exists()
    assert (
        f"devflow4qt: notice: no lock on {project / 'build/dev'}: "
        f"{os.strerror(errno.ENOLCK)}; a second run in this folder would not be "
        "noticed, so do not start one"
    ) in result.err.splitlines()


@pytest.mark.scenario("build", "Interrupted at first")
def test_interrupted_at_first(start: Start, tool: Tool, tmp_path: Path) -> None:
    project = write_project(tmp_path / "demo", WAIT + STEP)
    with requests_heard():
        first = start("build", cwd=project, stderr=subprocess.PIPE)
    wait_until((project / "configuring").exists)
    first.send_signal(signal.SIGTERM)
    err = first.communicate(timeout=LIMIT_S)[1].decode()
    assert (first.returncode, err.splitlines()[-1]) == (
        1,
        "devflow4qt: stopped by SIGTERM",
    )
    assert not (project / "build/dev" / CACHE).exists()
    (project / "go").touch()
    result = tool("build", cwd=project)
    assert (result.status, result.last) == (0, BUILT)
    cache = read_cache(project / "build/dev")
    assert cache["CMAKE_BUILD_TYPE"] == "Debug"
    assert cache["CMAKE_INSTALL_RPATH_USE_LINK_PATH"] == "ON"
    assert (project / "build/dev/built").exists()


@pytest.mark.scenario("build", "Two at the same time")
def test_two_at_the_same_time(start: Start, tmp_path: Path) -> None:
    project = write_project(tmp_path / "demo", WAIT + STEP)
    write_presets(project, preset("${sourceDir}/build/link"))
    (project / "build").mkdir()
    (project / "build/link").symlink_to("dev")
    first = start("build", cwd=project, stderr=subprocess.PIPE)
    wait_until((project / "configuring").exists)
    second = start("build", "--preset", "mine", cwd=project, stderr=subprocess.PIPE)
    err = second.communicate(timeout=LIMIT_S)[1].decode()
    assert (second.returncode, err.splitlines()[-1]) == (
        1,
        f"devflow4qt: the folder {project / 'build/link'} is in use by another run; "
        "wait for that run to end, which can need up to half a minute after a build "
        "was stopped",
    )
    assert cmake_lines(err) == []
    assert first.poll() is None
    (project / "go").touch()
    err = first.communicate(timeout=LIMIT_S)[1].decode()
    assert (first.returncode, err.splitlines()[-1]) == (0, BUILT)
    assert (project / "build/dev/built").exists()


def paste_suggested(
    result: Result, cwd: Path, programs_home: Path
) -> subprocess.CompletedProcess[str]:
    """Run the command at the end of a message as the user who reads it does."""
    command = result.last.partition("set there: ")[2]
    return subprocess.run(
        ["sh", "-c", command],
        cwd=cwd,
        env={**os.environ, "XDG_DATA_HOME": str(programs_home)},
        capture_output=True,
        text=True,
        check=False,
    )


# The name of the project, which a suggested command has to quote.
MOVED_NAME: Final = "a démo's copy"
WITH_QT: Final = f"{ISOLATED}find_package(Qt6 REQUIRED COMPONENTS Core)\n{STEP}"


def moved_message(
    folder: Path, made_at: Path, what_helps: str, *, cache: bool = True
) -> str:
    was = f"{folder} was configured as {made_at}"
    if cache:
        was = f"CMake refuses {folder}, which was configured as {made_at}"
    return f"the project or its build folder was moved or copied: {was}; {what_helps}"


@pytest.mark.parametrize(
    ("where", "options", "command"),
    [
        pytest.param(
            MOVED_NAME,
            [],
            "rm -rf build/dev && devflow4qt build",
            id="in the folder of the project",
        ),
        pytest.param(
            f"{MOVED_NAME}/sub",
            ["-DA=x y", "-j", "2"],
            "rm -rf {folder} && devflow4qt build '-DA=x y' --jobs 2",
            id="below the folder of the project",
        ),
        pytest.param(
            ".",
            ["--project", MOVED_NAME],
            "rm -rf {folder} && devflow4qt build --project {project}",
            id="outside of the project",
        ),
    ],
)
@pytest.mark.parametrize("cache", [True, False], ids=["cache", "no cache"])
@pytest.mark.scenario("build", "Project that was moved")
def test_a_project_that_was_moved(
    where: str,
    options: list[str],
    command: str,
    *,
    cache: bool,
    tool: Tool,
    programs_home: Path,
    tmp_path: Path,
) -> None:
    old = write_project(tmp_path / "demo", STEP)
    assert tool("build", cwd=old).status == 0
    project = old.rename(tmp_path / MOVED_NAME)
    (project / "sub").mkdir()
    if not cache:  # as CMake asks a user to do it
        (project / "build/dev" / CACHE).unlink()
    before = snapshot(project)
    result = tool("build", *options, cwd=tmp_path / where)
    command = command.format(
        folder=f"""'{tmp_path}/a démo'"'"'s copy/build/dev'""",
        project="""'a démo'"'"'s copy'""",
    )
    refused(
        result,
        moved_message(
            project / "build/dev",
            old / "build/dev",
            f"build anew, {removes()}: {command}",
            cache=cache,
        ),
    )
    assert snapshot(project) == before
    pasted = paste_suggested(result, tmp_path / where, programs_home)
    assert (pasted.returncode, pasted.stderr.splitlines()[-1]) == (0, BUILT)
    values = read_cache(project / "build/dev")
    assert values["CMAKE_CACHEFILE_DIR"] == str(project / "build/dev")


@pytest.mark.parametrize("cache", [True, False], ids=["cache", "no cache"])
@pytest.mark.parametrize(
    ("options", "named"),
    [
        ([], "--qt-path {first}"),
        (["--qt-path", "{second}"], "--qt-path {second}"),
        (["-DQt6_ROOT={second}"], "-DQt6_ROOT={second}"),
        (["-DDEMO=1"], "--qt-path {first} -DDEMO=1"),
    ],
    ids=["nothing", "path", "variable", "another variable"],
)
@pytest.mark.scenario("build", "Project that was moved")
def test_a_moved_project_keeps_the_qt_that_was_named(
    *,
    options: list[str],
    named: str,
    cache: bool,
    tool: Tool,
    programs_home: Path,
    tmp_path: Path,
) -> None:
    """Otherwise the offered line would build with the Qt of the system."""
    qts = {
        name: str(fake_qt(tmp_path / f"qt/{version}", version))
        for name, version in (("first", "6.8.3"), ("second", "6.10.1"))
    }
    old = write_project(tmp_path / "old", WITH_QT)
    assert tool("build", "--qt-path", qts["first"], cwd=old).status == 0
    if not cache:
        (old / "build/dev" / CACHE).unlink()
    project = old.rename(tmp_path / "demo")
    result = tool("build", *(option.format(**qts) for option in options), cwd=project)
    named = named.format(**qts)
    assert result.status == 2
    assert result.last.endswith(f": rm -rf build/dev && devflow4qt build {named}")
    pasted = paste_suggested(result, project, programs_home)
    qt = qts["second" if qts["second"] in named else "first"]
    assert pasted.stderr.splitlines()[-1].endswith(f" in {qt}")


def test_a_moved_project_whose_qt_is_gone(tool: Tool, tmp_path: Path) -> None:
    kit = fake_qt(tmp_path / "old/qt", "6.8.3")
    old = write_project(tmp_path / "old", WITH_QT)
    assert tool("build", "--qt-path", str(kit), cwd=old).status == 0
    result = tool("build", cwd=old.rename(tmp_path / "demo"))
    assert result.last.endswith(": rm -rf build/dev && devflow4qt build")


def test_a_preset_folder_that_was_moved(
    tool: Tool, programs_home: Path, tmp_path: Path
) -> None:
    old = write_project(tmp_path / "old", STEP)
    write_presets(old, preset("${sourceDir}/build/own"))
    assert tool("build", "--preset", "mine", cwd=old).status == 0
    project = old.rename(tmp_path / "demo")
    result = tool("build", "--preset", "mine", cwd=project)
    command = "rm -rf build/own && devflow4qt build --preset mine"
    refused(
        result,
        moved_message(
            project / "build/own",
            old / "build/own",
            f"build anew, {removes('build/own')}: {command}",
        ),
    )
    assert paste_suggested(result, project, programs_home).returncode == 0
    assert read_cache(project / "build/own")["CMAKE_CACHEFILE_DIR"] == str(
        project / "build/own"
    )


def test_a_project_that_begins_with_a_dash(
    tool: Tool, programs_home: Path, tmp_path: Path
) -> None:
    """The line removes a folder, so what follows has to work."""
    old = write_project(tmp_path / "-demo", STEP)
    assert tool("build", "--project=-demo", cwd=tmp_path).status == 0
    project = old.rename(tmp_path / "-moved")
    result = tool("build", "--project=-moved", cwd=tmp_path)
    assert result.last.endswith(
        f": rm -rf {project}/build/dev && devflow4qt build --project=-moved"
    )
    pasted = paste_suggested(result, tmp_path, programs_home)
    assert (pasted.returncode, pasted.stderr.splitlines()[-1]) == (0, BUILT)


def test_a_build_folder_that_begins_with_a_dash(tool: Tool, tmp_path: Path) -> None:
    """CMake and `rm` would take its name for an option."""
    project = write_project(tmp_path / "demo", STEP)
    write_presets(project, preset("${sourceDir}/-out"))
    result = tool("build", "--preset", "mine", cwd=project)
    assert (result.status, (project / "-out/built").exists()) == (0, True)
    assert result.last.startswith(f"devflow4qt: built {project}/-out ")


@pytest.mark.parametrize("name", ["~/out", "~", "~root/out"])
@pytest.mark.scenario("build", "Name of a folder with a tilde")
def test_a_build_folder_that_begins_with_a_tilde(
    name: str, tool: Tool, home: Path, tmp_path: Path
) -> None:
    """CMake would take it for the home folder, in `-B` and in `--build`."""
    project = write_project(tmp_path / "demo", BROKEN)
    write_presets(project, preset(f"${{sourceDir}}/{name}"))
    folder = project / name
    # The second run removes the cache with `--fresh`.
    for body, status in ((BROKEN, 1), (STEP, 0)):
        write_project(project, body)
        assert tool("build", "--preset", "mine", cwd=project).status == status
        assert read_cache(folder)["CMAKE_CACHEFILE_DIR"] == str(folder)
    assert (folder / "built").exists()
    assert list(home.iterdir()) == []
    dry = tool("build", "--preset", "mine", "--dry-run", cwd=project)
    configure, build = dry.out.splitlines()
    assert f" --preset mine -B {shlex.quote(str(folder))} " in configure
    assert f" --build {shlex.quote(str(folder))}" in build


def test_a_name_with_a_tilde_further_down_stays_short(
    tool: Tool, tmp_path: Path
) -> None:
    project = write_project(tmp_path / "demo", STEP)
    write_presets(project, preset("${sourceDir}/out/~/-x"))
    result = tool("build", "--preset", "mine", cwd=project)
    assert result.last == "devflow4qt: built out/~/-x (no build type) without Qt 6"
    assert (project / "out/~/-x/built").exists()


def test_a_moved_folder_outside_of_the_project(tool: Tool, tmp_path: Path) -> None:
    project = write_project(tmp_path / "demo", STEP)
    write_presets(project, preset("${sourceDir}/../out"))
    assert tool("build", "--preset", "mine", cwd=project).status == 0
    shutil.copytree(tmp_path / "out", tmp_path / "copy")
    write_presets(project, preset("${sourceDir}/../copy"))
    before = snapshot(tmp_path / "copy")
    result = tool("build", "--preset", "mine", cwd=project)
    refused(
        result,
        moved_message(
            tmp_path / "copy",
            tmp_path / "out",
            "give the preset 'mine' another binaryDir",
        ),
    )
    assert "rm -r" not in result.err
    assert snapshot(tmp_path / "copy") == before


def test_a_moved_folder_around_other_builds(tool: Tool, tmp_path: Path) -> None:
    old = write_project(tmp_path / "old", STEP)
    write_presets(old, preset("${sourceDir}/build"))
    assert tool("build", "--preset", "mine", cwd=old).status == 0
    assert tool("build", cwd=old).status == 0
    project = old.rename(tmp_path / "demo")
    before = snapshot(project)
    result = tool("build", "--preset", "mine", cwd=project)
    refused(
        result,
        moved_message(
            project / "build",
            old / "build",
            "give the preset 'mine' another binaryDir",
        ),
    )
    assert "rm -r" not in result.err
    assert snapshot(project) == before


@pytest.mark.parametrize("known", ["a file", "build/install"])
def test_a_moved_folder_with_what_is_no_build(
    known: str, tool: Tool, tmp_path: Path
) -> None:
    old = write_project(tmp_path / "old", STEP)
    write_presets(old, preset("${sourceDir}/build"))
    assert tool("build", "--preset", "mine", cwd=old).status == 0
    project = old.rename(tmp_path / "demo")
    if known == "a file":
        (project / "build/package.sh").touch()
        git(project, "init", "--quiet")
        git(project, "add", "--force", "build/package.sh")
    else:
        (project / known).mkdir()
    before = snapshot(project)
    result = tool("build", "--preset", "mine", cwd=project)
    refused(
        result,
        moved_message(
            project / "build",
            old / "build",
            "give the preset 'mine' another binaryDir",
        ),
    )
    assert snapshot(project) == before


@pytest.mark.parametrize("of", ["another project", "this project"])
@pytest.mark.scenario("build", "Copied cache")
def test_a_copied_cache(of: str, tool: Tool, tmp_path: Path) -> None:
    """Somebody keeps it to look at it, beside files of the project."""
    project = write_project(tmp_path / "demo", STEP, files={"docs/a.md": "mine\n"})
    write_presets(project, preset("${sourceDir}/docs"))
    source = project
    if of == "another project":
        source = write_project(tmp_path / "other", STEP)
    assert tool("build", cwd=source).status == 0
    docs = project / "docs"
    shutil.copy(source / "build/dev" / CACHE, docs)
    before = snapshot(project)
    result = tool("build", "--preset", "mine", cwd=project)
    another = "give the preset 'mine' another binaryDir"
    message = f"{docs} is the build folder of another project, {source}; {another}"
    if of == "this project":
        message = moved_message(docs, source / "build/dev", another)
    refused(result, message)
    assert snapshot(project) == before


def test_a_moved_build_of_the_tool_outside_of_the_project(
    tool: Tool, tmp_path: Path
) -> None:
    old = write_project(tmp_path / "old", STEP)
    (tmp_path / "elsewhere").mkdir()
    (old / "build").mkdir()
    (old / "build/dev").symlink_to(tmp_path / "elsewhere")
    assert tool("build", cwd=old).status == 0
    project = old.rename(tmp_path / "demo")
    result = tool("build", cwd=project)
    refused(
        result,
        moved_message(
            project / "build/dev", old / "build/dev", "move that folder away"
        ),
    )
    assert "rm -r" not in result.err


# A retry needs `--fresh`, which CMake has since 3.24.


@pytest.fixture
def old_cmake(
    programs_home: Path, programs: dict[str, Program], tmp_path: Path
) -> dict[str, str]:
    """The variables of a user who has CMake 3.22.6; really it is that of the tool."""
    installed = programs_home / "devflow4qt/programs"
    data = tmp_path / "data/devflow4qt/programs"
    data.mkdir(parents=True)
    for name, version in (("cmake", "3.22.6"), ("ninja", programs["ninja"].version)):
        # Under another name than the tool looks for, a test would load it from the network.
        folder = installed / f"{name}-{programs[name].version}"
        assert folder.is_dir()
        (data / f"{name}-{version}").symlink_to(folder)
    return {"XDG_DATA_HOME": str(tmp_path / "data")}


def project_with_old_cmake(folder: Path, body: str) -> Path:
    project = write_project(folder, body)
    write_pyproject(project, '"cmake==3.22.6"')
    lock(project)
    return project


def no_fresh(place: str) -> str:
    return (
        f"devflow4qt: CMake 3.22.6, the version of uv.lock, cannot configure {place} "
        "anew after a run that did not finish, because only CMake 3.24 or newer has the "
        "option --fresh"
    )


def test_a_retry_with_a_cmake_without_fresh(
    tool: Tool, old_cmake: dict[str, str], tmp_path: Path
) -> None:
    project = project_with_old_cmake(tmp_path / "demo", BROKEN)
    first = tool("build", "-DX=1", "-DY=1", cwd=project, env=old_cmake)
    assert first.status == 1
    assert "/cmake-3.22.6/" in cmake_lines(first.err)[0]
    write_project(project, STEP)
    before = snapshot(project)
    line = "rm -rf build/dev && devflow4qt build -DX=1 -DY=2 --verbose"
    for dry in ([], ["--dry-run"]):
        options = ["build", "-DY=2", "--verbose", *dry]
        result = tool(*options, cwd=project, env=old_cmake)
        assert (result.status, result.last) == (
            2,
            f"{no_fresh('build/dev')}; build anew, {removes()}: {line}",
        )
        assert cmake_lines(result.err + result.out) == []
        assert snapshot(project) == before
    paste([line], project, old_cmake)
    values = read_cache(project / "build/dev")
    assert (values["X"], values["Y"]) == ("1", "2")
    # A folder that was accepted needs no `--fresh`.
    assert tool("build", cwd=project, env=old_cmake).status == 0


@pytest.mark.scenario("build", "Interrupted at first")
def test_a_retry_without_a_cache_and_without_fresh(
    tool: Tool, old_cmake: dict[str, str], tmp_path: Path
) -> None:
    """As after a run that was stopped at first: there is nothing to forget."""
    project = project_with_old_cmake(tmp_path / "demo", BROKEN)
    assert tool("build", "-DX=1", "-DY=1", cwd=project, env=old_cmake).status == 1
    (project / "build/dev" / CACHE).unlink()
    write_project(project, STEP)
    options = ["build", "-DY=2", "--verbose"]
    dry = tool(*options, "--dry-run", cwd=project, env=old_cmake)
    result = tool(*options, cwd=project, env=old_cmake)
    assert (result.status, result.last) == (0, BUILT)
    lines = cmake_lines(result.err)
    assert cmake_lines(dry.out)[0] == lines[0]
    assert "/cmake-3.22.6/" in lines[0]
    assert "cmake -B build/dev -G Ninja " in lines[0]
    assert lines[0].endswith(" -DX=1 -DY=2")
    assert read_cache(project / "build/dev")["CMAKE_BUILD_TYPE"] == "Debug"


def test_a_retry_with_the_qt_of_the_run_before(
    tool: Tool, old_cmake: dict[str, str], tmp_path: Path
) -> None:
    older, newer = (fake_qt(tmp_path / f"qt/{n}", n) for n in ("6.8.3", "6.10.1"))
    project = project_with_old_cmake(tmp_path / "demo", BROKEN)
    options = ["--qt-path", str(older), "-DX=1"]
    assert tool("build", *options, cwd=project, env=old_cmake).status == 1
    for given, qt in ([], older), (["--qt-path", str(newer)], newer):
        result = tool("build", *given, cwd=project, env=old_cmake)
        assert result.last.endswith(
            f": rm -rf build/dev && devflow4qt build --qt-path {qt} -DX=1"
        )


@pytest.mark.parametrize(
    ("version", "is_old"),
    [
        ("3.23.5", True),
        ("3.9", True),
        ("3.24.0rc1", False),
        ("4.0.1", False),
        ("", False),  # a dry run cannot always know it
    ],
)
def test_which_cmake_can_begin_anew(version: str, is_old: bool, tmp_path: Path) -> None:
    chosen, arguments = Build(tmp_path, Path("build/dev")), Arguments("build")
    record = Record(tmp_path, accepted=False)
    cmake = Program("cmake", version, tmp_path / "cmake", "uv.lock")

    def begins_anew(content: Content, record: Record | None = record) -> bool:
        cache = {} if content is Content.NEW else {"X": "1"}
        found = Found(content, cache, record)
        return check_retry(arguments, chosen, found, cmake)

    assert not begins_anew(Content.NEW, None)
    assert not begins_anew(Content.PLAIN_FAILED)
    # Without a cache, `--fresh` still removes what the run has left in `CMakeFiles/`.
    assert begins_anew(Content.NEW) is not is_old
    if is_old:
        with pytest.raises(ToolError):
            begins_anew(Content.TRIED)
    else:
        assert begins_anew(Content.TRIED)


def test_a_retry_without_fresh_in_a_folder_that_must_stay(
    tool: Tool, old_cmake: dict[str, str], tmp_path: Path
) -> None:
    project = project_with_old_cmake(tmp_path / "demo", BROKEN)
    write_presets(project, preset(tmp_path / "out"))
    assert tool("build", "--preset", "mine", cwd=project, env=old_cmake).status == 1
    result = tool("build", "--preset", "mine", cwd=project, env=old_cmake)
    assert (result.status, result.last) == (
        2,
        f"{no_fresh(str(tmp_path / 'out'))}; give the preset 'mine' another binaryDir",
    )


@pytest.mark.parametrize(
    "folder",
    [
        pytest.param("${sourceDir}/build", id="build/ with only builds of the project"),
        pytest.param("${sourceDir}/link", id="a link to a build of the project"),
    ],
)
def test_a_folder_that_is_used(folder: str, tool: Tool, tmp_path: Path) -> None:
    project = write_project(tmp_path / "demo", STEP)
    write_presets(project, preset(folder))
    assert tool("build", cwd=project).status == 0
    (project / "link").symlink_to("build/dev")
    result = tool("build", "--preset", "mine", cwd=project)
    assert result.status == 0, result.err


def test_a_record_of_another_project_gives_nothing(
    tool: Tool, programs: dict[str, Program], tmp_path: Path
) -> None:
    """Such a record stays when plain CMake configures a moved folder anew."""
    old = write_project(tmp_path / "old", BROKEN)
    assert tool("build", "-DFOREIGN=1", cwd=old).status == 1
    project = old.rename(tmp_path / "demo")
    assert plain_cmake(programs, project, "--fresh").returncode == 1
    result = tool("build", "--verbose", cwd=project)
    assert result.status == 1
    assert "FOREIGN" not in "".join(cmake_lines(result.err))
    assert read_record(project / "build/dev") == Record(project, accepted=False)
    write_project(project, STEP)
    assert tool("build", cwd=project).status == 0
    assert "FOREIGN" not in read_cache(project / "build/dev")


def test_the_options_of_a_failed_run_count_after_a_move_that_leaves_a_link(
    tool: Tool, tmp_path: Path
) -> None:
    """The record has the path of the project as it was then, which is a link now."""
    project = write_project(tmp_path / "demo", BROKEN)
    assert tool("build", "-DKIND=mine", cwd=project).status == 1
    moved = project.rename(tmp_path / "moved")
    project.symlink_to(moved)
    write_project(moved, STEP)
    result = tool("build", cwd=moved)
    assert result.status == 0, result.err
    assert notices(result.err) == [
        "the run before did not finish configuring, so its -DKIND=mine counts again"
    ]
    assert read_cache(moved / "build/dev")["KIND"] == "mine"


# --- A folder that is exchanged while CMake runs

CHANGED: Final = (
    "{} was changed by something else during this run; run the command again when nothing "
    "else changes it"
)


@pytest.mark.parametrize("end", ["", BROKEN], ids=["configured", "failed"])
@pytest.mark.parametrize(
    ("command", "place"),
    [(("build",), "build/dev"), (("check", "build"), "build/check/strict-gcc")],
    ids=["build", "check"],
)
def test_a_folder_that_is_exchanged_while_cmake_runs(
    command: tuple[str, ...], place: str, end: str, tool: Tool, tmp_path: Path
) -> None:
    """A record in the new one would prove that the tool may empty it."""
    project = write_project(tmp_path / "demo", EXCHANGE + end)
    result = tool(*command, cwd=project)
    folder = project / place
    assert result.status == 1
    assert CHANGED.format(folder) in result.last
    assert (folder / "notes.txt").read_text(encoding="utf-8") == "mine"
    assert not (folder / RECORD).exists()
    assert read_record(project / "moved") is not None


@pytest.mark.parametrize("is_replaced", [True, False])
@pytest.mark.parametrize(
    "error",
    [
        QtRefusedError("another Qt", "", "name it"),
        Stopped(signal.SIGTERM),
        ToolError("CMake failed"),
    ],
    ids=["a refused Qt", "a stop", "a failure of CMake"],
)
def test_an_error_in_a_folder_that_is_exchanged(
    error: BaseException, is_replaced: bool, tmp_path: Path
) -> None:
    """It says more than the exchange, and the new folder gets no record all the same."""
    chosen = Build(tmp_path, Path("build/dev"))
    chosen.folder.mkdir(parents=True)

    def configure() -> None:
        with kept_folder(chosen, Found(Content.NEW, {}, None), (), None):
            chosen.folder.rename(tmp_path / "moved")
            if is_replaced:
                chosen.folder.mkdir()
            raise error

    with pytest.raises(type(error)) as raised:
        configure()
    assert raised.value is error
    assert chosen.folder.exists() == is_replaced
    assert not (chosen.folder / RECORD).exists()


def nothing(folder: Path) -> None:
    pass


def a_file(folder: Path) -> None:
    folder.write_text("mine", encoding="utf-8")


def a_file_above(folder: Path) -> None:
    folder.parent.rmdir()
    folder.parent.write_text("mine", encoding="utf-8")


def a_link_to_files_of_the_user(folder: Path) -> None:
    user = folder.parents[1] / "user"
    user.mkdir()
    (user / "notes.txt").write_text("mine", encoding="utf-8")
    folder.symlink_to(user)


@pytest.mark.parametrize(
    "leave", [nothing, a_file, a_file_above, a_link_to_files_of_the_user]
)
def test_a_folder_that_is_gone_after_configuring(
    leave: Callable[[Path], None], tmp_path: Path
) -> None:
    """Also without an error of CMake, and nothing gets a record in its place."""
    chosen = Build(tmp_path, Path("build/dev"))
    chosen.folder.mkdir(parents=True)
    after = {}

    def configure() -> None:
        with kept_folder(chosen, Found(Content.NEW, {}, None), (), None):
            chosen.folder.rename(tmp_path / "moved")
            leave(chosen.folder)
            after.update(snapshot(tmp_path))

    with pytest.raises(ToolError) as raised:
        configure()
    assert str(raised.value) == CHANGED.format(chosen.folder)
    assert snapshot(tmp_path) == after
