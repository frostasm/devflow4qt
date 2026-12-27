"""`devflow4qt run --dry-run`: what it prints and says, and that it changes nothing."""

import subprocess
from collections.abc import Callable
from pathlib import Path
from typing import Final

import pytest

from devflow4qt.programs import Program
from tests.rules import check_dry_run
from tests.support import (
    TELLS,
    Result,
    cmake_lines,
    end,
    notices,
    paste,
    plain_cmake,
    snapshot,
    told_start,
    write_presets,
    write_project,
)

type Tool = Callable[..., Result]

DRY: Final = "--dry-run"
# What a dry run says when the last configuring does not tell which program is meant.
WHICH_PROGRAM: Final = (
    "only a real run can find out which program starts, and the --target with its "
    "name in the command that builds"
)
LAST: Final = (
    "devflow4qt: a real run would configure build/dev and, if it finds the program, "
    "build and start it; this dry run has changed nothing"
)
APP: Final = "add_executable(app tell.c)\n"
TELL: Final = {"tell.c": TELLS}


@pytest.mark.scenario("run", "Known program")
def test_a_known_program(tool: Tool, tmp_path: Path) -> None:
    body = "add_executable(app EXCLUDE_FROM_ALL tell.c)\n"
    files = {**TELL, "docs/notes.txt": ""}
    project = write_project(tmp_path / "demo", body, languages="C", files=files)
    assert tool("build", cwd=project).status == 0
    docs, program = project / "docs", project / "build/dev/app"
    of_build = notices(tool("build", DRY, cwd=docs).err)
    before = snapshot(tmp_path)
    result = tool("run", DRY, "app", "--", "a b", cwd=docs)
    assert snapshot(tmp_path) == before
    assert end(result) == (0, LAST)
    assert notices(result.err) == of_build
    *cmake, line = result.out.splitlines()
    assert cmake_lines(result.out) == cmake
    assert cmake[-1].endswith(" --build build/dev --target all app -- --quiet")
    assert line == f"(cd {docs} && {program} 'a b')"
    assert not program.exists()
    paste(cmake, project)
    shell = subprocess.run(
        ["sh", "-c", line], cwd=project, capture_output=True, text=True, check=True
    )
    told = told_start(shell.stdout)
    assert (told.arguments, told.folder) == ([str(program), "a b"], str(docs))


def test_the_commands_are_those_of_the_real_run(
    tool: Tool, alone: Tool, tmp_path: Path
) -> None:
    project = write_project(tmp_path / "demo", APP, languages="C", files=TELL)
    assert tool("build", cwd=project).status == 0
    dry = tool("run", DRY, "--verbose", cwd=project)
    real = alone("run", "--verbose", cwd=project)
    assert dry.out.splitlines() == [*cmake_lines(real.err), "build/dev/app"]
    detail = "devflow4qt: detail: program 'app' (the only one of the project)"
    assert detail in dry.err.splitlines()


@pytest.mark.parametrize(
    "options",
    [pytest.param([], id="new clone"), pytest.param(["-DWITH_GUI=OFF"], id="-D")],
)
@pytest.mark.scenario("run", "New clone")
def test_a_program_that_only_a_real_run_can_find(
    options: list[str], tool: Tool, alone: Tool, tmp_path: Path
) -> None:
    body = f'option(WITH_GUI "" ON)\n{APP}'
    project = write_project(tmp_path / "demo", body, languages="C", files=TELL)
    if options:
        assert tool("build", cwd=project).status == 0
    of_build = notices(tool("build", DRY, *options, cwd=project).err)
    before = snapshot(tmp_path)
    dry = tool("run", DRY, *options, "--", "a b", cwd=project)
    assert snapshot(tmp_path) == before
    assert end(dry) == (0, LAST)
    assert notices(dry.err) == [*of_build, WHICH_PROGRAM]
    assert cmake_lines(dry.out) == dry.out.splitlines()
    check_dry_run(dry, alone("run", *options, "--", "a b", cwd=project), cmake_lines)


@pytest.mark.parametrize(
    ("body", "words"),
    [
        # A line with this name as a target would install the project.
        pytest.param(f"{APP}install(TARGETS app)\n", ["install"], id="install"),
        pytest.param(APP, ["gone", "--", "x"], id="unknown name"),
        pytest.param(f"{APP}add_executable(other tell.c)\n", [], id="several"),
        pytest.param("add_library(parser STATIC tell.c)\n", [], id="none"),
        pytest.param("add_executable(--clean-first tell.c)\n", [], id="an option"),
    ],
)
def test_a_program_that_the_last_configuring_does_not_tell(
    body: str, words: list[str], tool: Tool, tmp_path: Path
) -> None:
    """It is no error: the project can have changed since."""
    project = write_project(tmp_path / "demo", body, languages="C", files=TELL)
    assert tool("build", cwd=project).status == 0
    of_build = notices(tool("build", DRY, cwd=project).err)
    dry = tool("run", DRY, *words, cwd=project)
    assert end(dry) == (0, LAST)
    assert notices(dry.err) == [*of_build, WHICH_PROGRAM]
    assert cmake_lines(dry.out) == dry.out.splitlines()
    assert "--target" not in dry.out


def test_a_folder_that_plain_cmake_has_configured(
    tool: Tool, programs: dict[str, Program], tmp_path: Path
) -> None:
    """Nobody has asked CMake there for its programs."""
    project = write_project(tmp_path / "demo", APP, languages="C", files=TELL)
    assert plain_cmake(programs, project, "-G", "Ninja").returncode == 0
    dry = tool("run", DRY, "app", cwd=project)
    assert end(dry) == (0, LAST)
    assert WHICH_PROGRAM in notices(dry.err)
    assert "--target" not in dry.out


def test_a_preset_before_cmake_is_installed(tool: Tool, tmp_path: Path) -> None:
    project = write_project(tmp_path / "demo", APP, languages="C", files=TELL)
    write_presets(project, {"name": "mine", "binaryDir": "${sourceDir}/out"})
    env = {"XDG_DATA_HOME": str(tmp_path / "data")}
    before = snapshot(project)
    result = tool("run", "--preset", "mine", DRY, "app", cwd=project, env=env)
    assert (result.status, snapshot(project)) == (0, before)
    first, second, *_ = notices(result.err)
    assert first == WHICH_PROGRAM
    assert " a real run then starts: " in second
    assert "--target" not in second
