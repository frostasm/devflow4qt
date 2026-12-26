"""The HOME of a test and the programs of the tool."""

import fcntl
import os
import re
import subprocess
from pathlib import Path
from typing import Final

import pytest

from devflow4qt.output import Output
from devflow4qt.programs import Program, find_programs

PROGRAMS: Final = ("cmake", "ninja")
# Variables that change what CMake, Qt, a compiler or uv do; a test sets its own.
_OF_THE_TEST: Final = re.compile(r"CMAKE_.*|Qt.*|QT.*|CC|CXX|.*FLAGS|XDG_\w+_HOME")


@pytest.fixture(scope="session")
def uv_cache() -> str:
    """The real cache of uv, so that no test loads the same package again."""
    return (
        os.environ.get("UV_CACHE_DIR")
        or subprocess.run(
            [os.environ.get("UV", "uv"), "cache", "dir"],
            capture_output=True,
            text=True,
            check=True,
        ).stdout.strip()
    )


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, uv_cache: str) -> Path:
    """An empty HOME, without the variables of the caller that would change a result."""
    folder = tmp_path / "home"
    folder.mkdir()
    for name in [name for name in os.environ if _OF_THE_TEST.fullmatch(name)]:
        monkeypatch.delenv(name)
    monkeypatch.setenv("HOME", str(folder))
    monkeypatch.setenv("UV_CACHE_DIR", uv_cache)
    return folder


@pytest.fixture(scope="session")
def programs_home(tmp_path_factory: pytest.TempPathFactory, uv_cache: str) -> Path:
    """A XDG_DATA_HOME in which the tool has installed CMake and Ninja, once."""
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
        patch.setenv("UV_CACHE_DIR", uv_cache)
        find_programs(PROGRAMS, folder, Output())
    return folder


@pytest.fixture(scope="session")
def programs(programs_home: Path) -> dict[str, Program]:
    """The CMake and the Ninja of the tool."""
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("XDG_DATA_HOME", str(programs_home))
        return find_programs(PROGRAMS, programs_home, Output())
