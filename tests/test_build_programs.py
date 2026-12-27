"""The programs and the environment of `devflow4qt build`, started as a user starts it.

Where the tool has to install something, XDG_DATA_HOME is a folder of the test, and the
packages come from the cache of uv.
"""

import os
import shlex
import shutil
import signal
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace
from typing import Final

import pytest

from devflow4qt.cmake import read_cache
from devflow4qt.programs import Program
from tests.processes import marked, requests_heard, unique_mark, wait_until
from tests.support import (
    BUILT,
    ISOLATED,
    STEP,
    Result,
    contents,
    fake_qt,
    lock,
    plain_cmake,
    write_project,
    write_pyproject,
)

type Tool = Callable[..., Result]
type Start = Callable[..., subprocess.Popen[bytes]]

# Where the folder of data has the programs of the tool.
CMAKE: Final = "cmake-4.4.5/cmake/data/bin/cmake"
NINJA: Final = "ninja-1.13.0/bin/ninja"
# A CMake that a project names, in the group `dev` of its `pyproject.toml`.
PINNED: Final = '"cmake==4.4.4"'
PINNED_CMAKE: Final = "cmake-4.4.4/cmake/data/bin/cmake"
# CMake code that writes down which CMake has configured.
VERSION: Final = 'file(WRITE "${CMAKE_BINARY_DIR}/version" "${CMAKE_VERSION}")\n'
# A package of the project that `uv lock` can read and that nobody can install.
BROKEN_PACKAGE: Final = """\
[project]
name = "broken"
version = "1"
requires-python = ">=3.12"

[build-system]
requires = []
build-backend = "there_is_no_backend"
"""
BROKEN_SOURCE: Final = '[tool.uv.sources]\nbroken = { path = "broken" }\n'
# Nothing listens on this port, so uv cannot reach its index.
NO_NETWORK: Final = {
    "UV_DEFAULT_INDEX": "http://127.0.0.1:9/simple",
    "UV_HTTP_RETRIES": "0",
}


def private_data(folder: Path) -> tuple[dict[str, str], Path]:
    """Return the variables for an empty folder of data, and where its programs go."""
    return {"XDG_DATA_HOME": str(folder)}, folder / "devflow4qt/programs"


def programs_of(folder: Path) -> tuple[str, str]:
    """Return the CMake and the Ninja of a build folder."""
    cache = read_cache(folder)
    return cache["CMAKE_COMMAND"], cache["CMAKE_MAKE_PROGRAM"]


def installed(programs: Path) -> tuple[str, str]:
    """Return the CMake and the Ninja of the tool below a folder of programs."""
    return str(programs / CMAKE), str(programs / NINJA)


def names(folder: Path) -> list[str]:
    return sorted(path.name for path in folder.iterdir())


def script(path: Path, body: str) -> Path:
    """Write a script of a POSIX shell."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"#!/bin/sh\n{body}", encoding="utf-8")
    path.chmod(0o755)
    return path


def real_uv() -> str:
    """Return the uv of this computer; `uv run` names it, but not every caller of pytest."""
    return os.environ.get("UV") or str(shutil.which("uv"))


def uv_that_then(folder: Path, more: str) -> str:
    """Return a `uv` that runs the real one and then shell code with its `$target`."""
    uv = shlex.quote(real_uv())
    body = (
        f'{uv} "$@" || exit\n'
        'while [ "$1" != --target ]; do shift; done\ntarget=$2\n'
        f"{more}"
    )
    return str(script(folder / "uv", body))


def project_with_pinned_cmake(folder: Path) -> Path:
    """Write a project that names another CMake than the tool, and lock it."""
    project = write_project(folder, VERSION + STEP)
    write_pyproject(project, PINNED)
    lock(project)
    return project


@pytest.mark.scenario("cli", "First build on a computer")
def test_the_first_build_on_a_computer(tool: Tool, tmp_path: Path) -> None:
    """Without a CMake and a Ninja in PATH, and with a compiler."""
    path = tmp_path / "bin"
    path.mkdir()
    for name in ("sh", "cc", "c++", "as", "ld", "ar", "ranlib"):
        (path / name).symlink_to(str(shutil.which(name)))
    project = write_project(
        tmp_path / "demo",
        f"{ISOLATED}find_package(Qt6 REQUIRED COMPONENTS Core)\n"
        "add_executable(demo main.cpp)\n",
        languages="CXX",
        files={"main.cpp": "int main() { return 0; }\n"},
    )
    qt = fake_qt(tmp_path / "qt", "6.8.3")
    env, programs = private_data(tmp_path / "data")
    result = tool(
        "build",
        cwd=project,
        env={
            **env,
            "PATH": str(path),
            "UV": real_uv(),
            "CMAKE_PREFIX_PATH": str(qt),
        },
    )
    assert (result.status, result.last) == (
        0,
        f"devflow4qt: built build/dev (Debug) with Qt 6.8.3 in {qt}",
    )
    assert names(programs) == [".gitignore", "cmake-4.4.5", "ninja-1.13.0"]
    assert programs_of(project / "build/dev") == installed(programs)
    assert subprocess.run([project / "build/dev/demo"], check=False).returncode == 0
    assert names(project) == ["CMakeLists.txt", "build", "main.cpp"]  # no .venv


@pytest.mark.scenario("cli", "Without the network")
def test_without_the_network(tool: Tool, tmp_path: Path) -> None:
    env, programs = private_data(tmp_path / "data")
    # Whatever the caller likes, the programs must not depend on the cache of uv.
    env["UV_LINK_MODE"] = "symlink"
    first = write_project(tmp_path / "first", STEP)
    assert tool("build", cwd=first, env=env).status == 0
    assert [path for path in programs.rglob("*") if path.is_symlink()] == []
    cache = tmp_path / "empty cache"
    cache.mkdir()
    second = write_project(tmp_path / "second", STEP)
    result = tool(
        "build", cwd=second, env={**env, **NO_NETWORK, "UV_CACHE_DIR": str(cache)}
    )
    assert (result.status, result.last) == (0, BUILT)
    assert (second / "build/dev/built").exists()
    assert programs_of(second / "build/dev") == programs_of(first / "build/dev")
    assert list(cache.iterdir()) == []  # uv was not asked for anything


@pytest.mark.parametrize("number", [signal.SIGINT, signal.SIGKILL])
@pytest.mark.scenario("cli", "Interrupted installation")
def test_an_interrupted_installation(
    number: signal.Signals, tool: Tool, start: Start, tmp_path: Path
) -> None:
    env, programs = private_data(tmp_path / "data")
    project = write_project(tmp_path / "demo", STEP)
    installing = tmp_path / "installing"
    with unique_mark() as mark:
        # The program is there and empty, as in an installation that is not finished.
        uv = uv_that_then(
            tmp_path,
            ': > "$target/cmake/data/bin/cmake"\n'
            f"touch {shlex.quote(str(installing))}\n"
            f"exec sleep {mark}\n",
        )
        with requests_heard():
            first = start(
                "build",
                cwd=project,
                env={**env, "UV": uv},
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        wait_until(installing.exists)
        first.send_signal(number)
        assert first.wait(timeout=30) != 0
        wait_until(lambda: not marked(mark))
    assert not (project / "build").exists()
    result = tool("build", cwd=project, env=env)
    assert (result.status, result.last) == (0, BUILT)
    assert (project / "build/dev/built").exists()
    for program in installed(programs):
        subprocess.run([program, "--version"], capture_output=True, check=True)


@pytest.mark.scenario("cli", "Two installations at the same time")
def test_two_installations_at_the_same_time(start: Start, tmp_path: Path) -> None:
    env, programs = private_data(tmp_path / "data")
    installing = tmp_path / "installing"
    installing.mkdir()
    folder = shlex.quote(str(installing))
    # Each run has installed CMake and waits until the other one has done so too.
    env["UV"] = uv_that_then(
        tmp_path,
        'case "$target" in */cmake-*)\n'
        f"    touch {folder}/$$\n"
        "    tries=0\n"
        f'    while [ "$(ls {folder} | wc -l)" -lt 2 ] && [ "$tries" -lt 1000 ]; do\n'
        "        sleep 0.01\n"
        "        tries=$((tries + 1))\n"
        "    done\n"
        "esac\n",
    )
    projects = [write_project(tmp_path / name, STEP) for name in ("one", "two")]
    runs = [
        start(
            "build",
            cwd=project,
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        for project in projects
    ]
    for project, process in zip(projects, runs, strict=True):
        err = process.communicate(timeout=60)[1].decode()
        assert (process.returncode, err.splitlines()[-1]) == (0, BUILT)
        assert (project / "build/dev/built").exists()
    assert len(names(installing)) == 2  # both have installed CMake
    assert names(programs) == [".gitignore", "cmake-4.4.5", "ninja-1.13.0"]


@pytest.mark.scenario("cli", "Version of the project")
def test_the_version_of_the_project(tool: Tool, tmp_path: Path) -> None:
    project = write_project(tmp_path / "demo", VERSION + STEP)
    write_pyproject(project, f'{PINNED}, "broken"', BROKEN_SOURCE)
    (project / "broken").mkdir()
    (project / "broken/pyproject.toml").write_text(BROKEN_PACKAGE, encoding="utf-8")
    lock(project)
    uv = os.environ.get("UV", "uv")
    subprocess.run(
        [uv, "venv", "--quiet", "--python", sys.executable], cwd=project, check=True
    )
    before = contents(project)
    env, programs = private_data(tmp_path / "data")
    result = tool("build", cwd=project, env=env)
    assert (result.status, result.last) == (0, BUILT)
    folder = project / "build/dev"
    assert programs_of(folder)[0] == str(programs / PINNED_CMAKE)
    assert (folder / "version").read_text(encoding="utf-8") == "4.4.4"
    after = contents(project)
    assert {
        name: content
        for name, content in after.items()
        if Path(name).parts[0] != "build"
    } == before


@pytest.mark.scenario("cli", "Version without a lock file")
def test_a_version_without_a_lock_file(
    tool: Tool, programs: dict[str, Program], tmp_path: Path
) -> None:
    project = write_project(tmp_path / "demo", VERSION + STEP)
    write_pyproject(project, PINNED)
    result = tool("build", cwd=project)
    assert (result.status, result.last) == (0, BUILT)
    folder = project / "build/dev"
    assert programs_of(folder)[0] == str(programs["cmake"].path)
    assert (folder / "version").read_text(encoding="utf-8") == "4.4.5"
    assert (
        "devflow4qt: notice: the versions of cmake in the group dev of "
        f"{project}/pyproject.toml do not count without uv.lock; "
        "run uv lock to fix them" in result.err.splitlines()
    )
    assert not (project / "uv.lock").exists()


@pytest.mark.parametrize("unfit", ["for CMake", "for another package"])
@pytest.mark.scenario("cli", "Lock file that does not fit")
def test_a_lock_file_that_does_not_fit(unfit: str, tool: Tool, tmp_path: Path) -> None:
    project = write_project(tmp_path / "demo", STEP)
    (project / "broken").mkdir()
    (project / "broken/pyproject.toml").write_text(BROKEN_PACKAGE, encoding="utf-8")
    write_pyproject(project, '"cmake==4.4.5"' if unfit == "for CMake" else PINNED)
    lock(project)
    if unfit == "for CMake":
        write_pyproject(project, PINNED)
    else:
        write_pyproject(project, f'{PINNED}, "broken"', BROKEN_SOURCE)
    before = contents(project)
    result = tool("build", cwd=project)
    assert (result.status, result.last) == (
        2,
        f"devflow4qt: {project}/uv.lock does not give the versions of the group dev; "
        f"see the message of uv above, and run uv lock in {project} when the file is "
        "out of date",
    )
    assert contents(project) == before  # no build folder either


@pytest.mark.scenario("cli", "Member of a workspace")
def test_a_member_of_a_workspace(tool: Tool, tmp_path: Path) -> None:
    root = tmp_path / "workspace"
    root.mkdir()
    (root / "pyproject.toml").write_text(
        '[tool.uv.workspace]\nmembers = ["libs/member"]\n', encoding="utf-8"
    )
    member = project_with_pinned_cmake(root / "libs/member")
    assert (root / "uv.lock").is_file()
    assert not (member / "uv.lock").exists()
    env, programs = private_data(tmp_path / "data")
    result = tool("build", cwd=member, env=env)
    assert (result.status, result.last) == (0, BUILT)
    folder = member / "build/dev"
    assert programs_of(folder)[0] == str(programs / PINNED_CMAKE)
    assert (folder / "version").read_text(encoding="utf-8") == "4.4.4"


@pytest.mark.scenario("cli", "Lock file that does not matter")
def test_a_lock_file_that_does_not_matter(
    tool: Tool, programs: dict[str, Program], tmp_path: Path
) -> None:
    project = write_project(tmp_path / "demo", STEP)
    (project / "broken").mkdir()
    (project / "broken/pyproject.toml").write_text(BROKEN_PACKAGE, encoding="utf-8")
    write_pyproject(project, "")
    lock(project)
    write_pyproject(project, '"broken"', BROKEN_SOURCE)  # the lock does not fit now
    result = tool("build", cwd=project)
    assert (result.status, result.last) == (0, BUILT)
    assert programs_of(project / "build/dev")[0] == str(programs["cmake"].path)


@pytest.mark.scenario("cli", "Programs cannot be downloaded")
def test_programs_that_cannot_be_downloaded(tool: Tool, tmp_path: Path) -> None:
    project = write_project(tmp_path / "demo", STEP)
    env, programs = private_data(tmp_path / "data")
    cache = str(tmp_path / "empty cache")
    result = tool(
        "build", cwd=project, env={**env, **NO_NETWORK, "UV_CACHE_DIR": cache}
    )
    assert (result.status, result.last) == (
        1,
        "devflow4qt: uv could not install cmake==4.4.5; see its message above, "
        "and run the command again when the reason is gone",
    )
    assert "Failed to fetch: `http://127.0.0.1:9/simple/cmake/`" in result.err
    assert names(programs) == [".gitignore"]
    assert not (project / "build").exists()


@pytest.mark.scenario("cli", "Computer without uv")
def test_a_computer_without_uv(
    tool: Tool, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    project = write_project(tmp_path / "demo", STEP)
    empty = tmp_path / "bin"
    empty.mkdir()
    env, programs = private_data(tmp_path / "data")
    monkeypatch.delenv("UV", raising=False)  # `uv run` sets it
    result = tool("build", cwd=project, env={**env, "PATH": str(empty)})
    assert (result.status, result.last) == (
        3,
        "devflow4qt: uv is not there; install it: "
        "https://docs.astral.sh/uv/getting-started/installation/",
    )
    assert not programs.exists()
    assert not (project / "build").exists()


@pytest.mark.scenario("cli", "Environment of another project")
def test_the_environment_of_another_project(start: Start, tmp_path: Path) -> None:
    other = tmp_path / "other"
    used = tmp_path / "used"
    for name in ("cmake", "ninja"):
        script(other / "bin" / name, f"touch {shlex.quote(str(used))}\nexit 1\n")
    packages = tmp_path / "packages"
    (packages / "cmake").mkdir(parents=True)
    (packages / "cmake/__init__.py").write_text(
        'raise SystemExit("the package of the user")\n', encoding="utf-8"
    )
    project = write_project(
        tmp_path / "demo",
        "add_custom_target(step ALL COMMAND sh ${CMAKE_SOURCE_DIR}/step.sh)\n",
        files={"step.sh": 'echo "PYTHONPATH=$PYTHONPATH"\n'},
    )
    env, programs = private_data(tmp_path / "data")
    process = start(
        "build",
        cwd=project,
        env={
            **env,
            "PATH": f"{other / 'bin'}:{os.environ['PATH']}",
            "VIRTUAL_ENV": str(other),
            "PYTHONPATH": str(packages),
        },
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    out, err = (stream.decode() for stream in process.communicate(timeout=60))
    assert (process.returncode, err.splitlines()[-1]) == (0, BUILT)
    assert f"PYTHONPATH={packages}" in out.splitlines()
    assert programs_of(project / "build/dev") == installed(programs)
    assert not used.exists()


@pytest.mark.scenario("cli", "Ninja of plain CMake")
def test_the_ninja_of_plain_cmake(
    tool: Tool, programs: dict[str, Program], tmp_path: Path
) -> None:
    used = tmp_path / "used"
    ninja = script(
        tmp_path / "system/ninja",
        f"touch {shlex.quote(str(used))}\n"
        f'exec {shlex.quote(str(programs["ninja"].path))} "$@"\n',
    )
    env = {"PATH": f"{ninja.parent}:{os.environ['PATH']}"}
    project = write_project(tmp_path / "demo", STEP)
    plain = plain_cmake(programs, project, "-G", "Ninja", env=env)
    assert plain.returncode == 0
    assert programs_of(project / "build/dev")[1] == str(ninja)
    used.unlink(missing_ok=True)
    result = tool("build", cwd=project, env=env)
    assert result.status == 0
    assert (project / "build/dev/built").exists()
    assert used.exists()
    assert programs_of(project / "build/dev")[1] == str(ninja)


@pytest.mark.scenario("cli", "Ninja of an earlier version")
def test_the_ninja_of_an_earlier_version(
    tool: Tool, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The earlier version is the tool with another `programs.json`."""
    earlier = tmp_path / "earlier"
    (earlier / "data").mkdir(parents=True)
    (earlier / "data/programs.json").write_text(
        '{"cmake": "4.4.5", "ninja": "1.11.1.4"}', encoding="utf-8"
    )
    env, programs = private_data(tmp_path / "data")
    project = write_project(tmp_path / "demo", STEP)
    with monkeypatch.context() as patch:
        # Only the module of the programs looks for its data there.
        patch.setattr(
            "devflow4qt.programs.resources", SimpleNamespace(files=lambda _: earlier)
        )
        assert tool("build", cwd=project, env=env).status == 0
    old = programs_of(project / "build/dev")[1]
    assert Path(old).is_relative_to(programs / "ninja-1.11.1.4")
    (project / "build/dev/built").unlink()
    result = tool("build", cwd=project, env=env)
    assert (result.status, result.last) == (0, BUILT)
    assert (project / "build/dev/built").exists()
    assert programs_of(project / "build/dev")[1] == old
    assert tool("build", "--preset", "release", cwd=project, env=env).status == 0
    assert programs_of(project / "build/release")[1] == str(programs / NINJA)
