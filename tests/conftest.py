"""The HOME of a test, the programs of the tool, and runs of the tool."""

import fcntl
import os
import re
import subprocess
import sys
from collections.abc import Callable, Collection, Generator, Mapping
from contextlib import ExitStack
from pathlib import Path
from typing import Final, cast

import pytest

from devflow4qt.check_builds import HIDING
from devflow4qt.cli import main
from devflow4qt.output import COMMAND, Output, _Kept
from devflow4qt.programs import (
    CLANG_FORMAT,
    CLANG_TIDY,
    GERSEMI,
    Program,
    find_programs,
)
from tests.processes import LIMIT_S, requests_restored
from tests.support import Result

PROGRAMS: Final = ("cmake", "ninja", CLANG_FORMAT, GERSEMI, CLANG_TIDY)
# Variables that change what CMake, Qt, a compiler, uv or git do, or how wide a help is; a
# test sets its own.
# Git gives those of the repository to its hooks, and prek tells them of the push: one of
# them runs the tests.
_OF_THE_TEST: Final = re.compile(
    r"CMAKE_.*|CTEST_.*|Qt.*|QT.*|CC|CXX|.*FLAGS|XDG_\w+_HOME|GIT_.*|PRE_COMMIT.*|"
    r"COLUMNS|LINES"
)


@pytest.fixture(scope="session")
def folders_of_uv() -> dict[str, str]:
    """The variables that lead uv to its real cache and Pythons, whatever HOME is.

    So no test loads the same package again, or needs a Python of the system.
    """
    commands = {"UV_CACHE_DIR": "cache", "UV_PYTHON_INSTALL_DIR": "python"}
    return {
        variable: subprocess.run(
            [os.environ.get("UV", "uv"), command, "dir"],
            capture_output=True,
            text=True,
            check=True,
        ).stdout.strip()
        for variable, command in commands.items()
    }


@pytest.fixture(scope="session")
def tool_in_path(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """A folder for PATH in which the user has the tool, as `uv tool install` links it."""
    folder = tmp_path_factory.mktemp("tool_in_path")
    (folder / COMMAND).symlink_to(Path(sys.executable).parent / COMMAND)
    return folder


@pytest.fixture
def home(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    folders_of_uv: dict[str, str],
    tool_in_path: Path,
) -> Path:
    """An empty HOME, without the variables of the caller that would change a result.

    The tool is in PATH, so the lines that it offers begin with its name.
    """
    folder = tmp_path / "home"
    folder.mkdir()
    for name in list(os.environ):
        # Also what `check` ignores: a shell that has it would change expected lines.
        if _OF_THE_TEST.fullmatch(name) or name in HIDING:
            monkeypatch.delenv(name)
    monkeypatch.setenv("HOME", str(folder))
    monkeypatch.setenv("GIT_CONFIG_SYSTEM", os.devnull)
    monkeypatch.setenv("PATH", f"{tool_in_path}{os.pathsep}{os.environ['PATH']}")
    for name, value in folders_of_uv.items():
        monkeypatch.setenv(name, value)
    return folder


@pytest.fixture
def signals() -> Generator[None]:
    """For a test that stops a part of the tool in the process of the tests itself."""
    with requests_restored():
        yield


@pytest.fixture(scope="session")
def programs_home(
    tmp_path_factory: pytest.TempPathFactory, folders_of_uv: dict[str, str]
) -> Path:
    """A XDG_DATA_HOME in which the tool has installed all its programs, once."""
    root = tmp_path_factory.getbasetemp()
    if "PYTEST_XDIST_WORKER" in os.environ:
        root = root.parent  # shared by the workers, as pytest-xdist describes it
    folder = root / "programs_home"
    folder.mkdir(exist_ok=True)
    with (
        (root / "programs_home.lock").open("w") as lock,
        pytest.MonkeyPatch.context() as patch,
    ):
        fcntl.flock(lock, fcntl.LOCK_EX)
        patch.setenv("XDG_DATA_HOME", str(folder))
        for name, value in folders_of_uv.items():
            patch.setenv(name, value)
        find_programs(PROGRAMS, folder, Output())
    return folder


@pytest.fixture(scope="session")
def programs(programs_home: Path) -> dict[str, Program]:
    """The CMake, the Ninja, the formatters and the clang-tidy of the tool."""
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("XDG_DATA_HOME", str(programs_home))
        return find_programs(PROGRAMS, programs_home, Output())


@pytest.fixture
def tool(
    home: Path,
    programs_home: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> Callable[..., Result]:
    """Run the tool in this process, as `tool("build", "-DX=1", cwd=project, env={})`.

    It has its programs, an empty HOME and no terminal. `run` keeps standard output for a
    program, so this gets its place back after each run, and what has kept it is closed.
    A run that starts the program fails: it needs `alone`.
    """

    def become(path: bytes, *_: object) -> None:
        pytest.fail(f"it starts a program in the process of the tests: {path!r}")

    def run(*arguments: str, cwd: Path, env: Mapping[str, str] = {}) -> Result:
        with monkeypatch.context() as patch:
            patch.chdir(cwd)
            patch.setattr(os, "execve", become)
            for name, value in {"XDG_DATA_HOME": str(programs_home), **env}.items():
                patch.setenv(name, value)
            capfd.readouterr()  # what the test itself has printed
            patch.setattr(_Kept, "number", -1, raising=False)
            output = os.dup(1)
            try:
                status = main(arguments)
            except SystemExit as end:
                status = cast("int", end.code)
            finally:
                os.dup2(output, 1)
                os.close(output)
                if _Kept.number >= 0:
                    os.close(_Kept.number)  # no program takes it here
        return Result(status, *capfd.readouterr())

    return run


@pytest.fixture
def start(
    home: Path, programs_home: Path
) -> Generator[Callable[..., subprocess.Popen[bytes]]]:
    """Start the tool as a process of its own; one that is left is killed at the end."""
    with ExitStack() as stack:

        def run(
            *arguments: str,
            cwd: Path,
            env: Mapping[str, str] = {},
            stdin: int = subprocess.DEVNULL,
            stdout: int | None = None,
            stderr: int | None = None,
            pass_fds: Collection[int] = (),
        ) -> subprocess.Popen[bytes]:
            process = stack.enter_context(
                subprocess.Popen(
                    [sys.executable, "-m", "devflow4qt", *arguments],
                    cwd=cwd,
                    env={**os.environ, "XDG_DATA_HOME": str(programs_home), **env},
                    stdin=stdin,
                    stdout=stdout,
                    stderr=stderr,
                    pass_fds=pass_fds,
                )
            )
            stack.callback(process.kill)
            return process

        yield run


@pytest.fixture
def alone(start: Callable[..., subprocess.Popen[bytes]]) -> Callable[..., Result]:
    """Run the tool as a process of its own, which can become a program.

    As `alone("run", "--", "x", cwd=project, env={}, stdin=b"", pass_fds=())`. Its input
    is a pipe with these bytes. The end by a signal gives the number of this signal as a
    negative status.
    """

    def run(
        *arguments: str,
        cwd: Path,
        env: Mapping[str, str] = {},
        stdin: bytes = b"",
        pass_fds: Collection[int] = (),
    ) -> Result:
        pipe = subprocess.PIPE
        process = start(
            *arguments,
            cwd=cwd,
            env=env,
            stdin=pipe,
            stdout=pipe,
            stderr=pipe,
            pass_fds=pass_fds,
        )
        texts = process.communicate(stdin, LIMIT_S)
        return Result(
            process.returncode, *(text.decode(errors="replace") for text in texts)
        )

    return run


@pytest.fixture(scope="session")
def tell_start(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """A program that tells how it was started; `told_start()` reads what it says."""
    program = tmp_path_factory.mktemp("tell_start") / "tell_start"
    source = Path(__file__).with_name("data") / "tell_start.c"
    subprocess.run(["cc", "-Wall", "-Werror", source, "-o", program], check=True)
    return program
