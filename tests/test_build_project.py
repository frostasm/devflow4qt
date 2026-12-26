"""Which project `devflow4qt build` builds, started as a user starts it."""

import os
import shlex
import shutil
import subprocess
from collections.abc import Callable
from pathlib import Path
from typing import Final

import pytest

from devflow4qt.cmake import read_cache
from devflow4qt.programs import Program
from tests.support import (
    BUILT,
    ISOLATED,
    STEP,
    Result,
    contents,
    fake_qt,
    paste,
    write_project,
)

type Tool = Callable[..., Result]

SEVERAL: Final = (
    "devflow4qt: several folders from here up are projects; "
    "run again with --project . or --project ../.."
)


def git(folder: Path, *arguments: str) -> None:
    """Run git without what a hook or the settings of the caller would add."""
    env = {
        name: value for name, value in os.environ.items() if not name.startswith("GIT_")
    }
    identity = ("-c", "user.name=test", "-c", "user.email=test@example.com")
    subprocess.run(
        ["git", *identity, *arguments],
        cwd=folder,
        env={**env, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"},
        capture_output=True,
        check=True,
    )


@pytest.mark.scenario("cli", "Subfolder")
def test_a_build_from_a_subfolder(tool: Tool, tmp_path: Path) -> None:
    project = write_project(
        tmp_path / "demo", STEP, files={"src/main.c": "int main(void) {}\n"}
    )
    before = contents(project / "src")
    result = tool("build", cwd=project / "src")
    assert (result.status, result.last) == (0, BUILT)
    # It is named before anything else.
    assert result.err.splitlines()[0] == f"devflow4qt: notice: project: {project}"
    assert (project / "build/dev/built").exists()
    assert contents(project / "src") == before


@pytest.mark.scenario("cli", "Example that is a project of its own")
def test_an_example_that_is_a_project_of_its_own(tool: Tool, tmp_path: Path) -> None:
    project = write_project(tmp_path / "demo", STEP)
    example = write_project(project / "examples/consumer", STEP)
    result = tool("build", cwd=example)
    assert (result.status, result.err) == (2, f"{SEVERAL}\n")
    assert result.out == ""
    assert list(tmp_path.rglob("build")) == []


@pytest.mark.scenario("cli", "Worktree in another checkout")
def test_a_worktree_in_another_checkout(tool: Tool, tmp_path: Path) -> None:
    checkout = write_project(tmp_path / "checkout", STEP)
    git(checkout, "init", "--quiet")
    git(checkout, "add", "CMakeLists.txt")
    git(checkout, "commit", "--quiet", "--message", "project")
    worktree = checkout / "worktrees/feature"
    git(checkout, "worktree", "add", "--quiet", str(worktree))
    result = tool("build", cwd=worktree)
    assert (result.status, result.last) == (0, BUILT)
    assert (worktree / "build/dev/built").exists()
    assert not (checkout / "build").exists()
    # The folder of the outer checkout is in the output only as a part of the worktree.
    assert str(checkout) not in (result.out + result.err).replace(str(worktree), "")


@pytest.mark.scenario("cli", "Project only in a comment")
def test_a_project_that_is_only_in_a_comment(tool: Tool, tmp_path: Path) -> None:
    project = write_project(tmp_path / "demo", STEP)
    commented = "# project(examples)\n#[[\nproject(examples)\n]]\n"
    examples = write_project(project / "examples", files={"CMakeLists.txt": commented})
    result = tool("build", cwd=examples)
    assert (result.status, result.last) == (0, BUILT)
    assert result.err.splitlines()[0] == f"devflow4qt: notice: project: {project}"
    assert (project / "build/dev/built").exists()
    assert not (examples / "build").exists()


@pytest.mark.scenario("cli", "No project")
def test_no_project(tool: Tool, tmp_path: Path) -> None:
    # A project above the folder with `.git` is not looked at.
    write_project(tmp_path, STEP)
    checkout = tmp_path / "checkout"
    lists = {"CMakeLists.txt": "add_subdirectory(src)\n", "src/CMakeLists.txt": ""}
    write_project(checkout, files=lists)
    (checkout / ".git").mkdir()
    result = tool("build", cwd=checkout / "src")
    assert (result.status, result.err) == (
        2,
        f"devflow4qt: no CMakeLists.txt with project() in {checkout / 'src'} or above "
        f"it, up to {checkout}; name the folder of the project with --project FOLDER\n",
    )
    assert list(tmp_path.rglob("build")) == []


@pytest.mark.scenario("cli", "Unusual path")
def test_an_unusual_path(
    tool: Tool, programs: dict[str, Program], tmp_path: Path
) -> None:
    """Also HOME, which holds the programs here: they are installed twice, about 2.5 s."""
    home = tmp_path / "home of 'me' \u00fc"
    data = home / ".local/share/devflow4qt"
    project = write_project(
        tmp_path / "it's a pr\u00f6ject",
        f"add_executable(demo main.c)\n{STEP}",
        languages="C",
        files={"main.c": "int main(void) { return 0; }\n"},
    )
    env = {"HOME": str(home), "XDG_DATA_HOME": ""}
    result = tool("build", cwd=project, env=env)
    assert result.status == 0
    folder = project / "build/dev"
    cmake = data / "programs" / f"cmake-{programs['cmake'].version}"
    cmake /= "cmake/data/bin/cmake"
    assert (folder / "built").exists()
    cache = read_cache(folder)
    assert cache["CMAKE_COMMAND"] == str(cmake)
    lines = [
        line
        for line in result.err.splitlines()
        if line.startswith(("mkdir -p ", f"{shlex.quote(str(cmake))} "))
    ]
    assert len(lines) == 4  # two installations, configuring and building
    shutil.rmtree(data)
    shutil.rmtree(folder)
    paste(lines, project, env)
    assert read_cache(folder) == cache
    assert (folder / "built").exists()


@pytest.mark.scenario("cli", "One of several projects")
def test_one_of_several_projects(tool: Tool, tmp_path: Path) -> None:
    project = write_project(tmp_path / "demo", STEP)
    example = write_project(project / "examples/consumer", STEP)
    result = tool("build", "--project", ".", cwd=example)
    assert (result.status, result.last) == (0, BUILT)
    assert read_cache(example / "build/dev")["CMAKE_HOME_DIRECTORY"] == str(example)
    assert (example / "build/dev/built").exists()
    assert not (project / "build").exists()


@pytest.mark.scenario("cli", "No call of its own")
def test_a_named_project_without_a_call_of_its_own(tool: Tool, tmp_path: Path) -> None:
    """Without `project()` CMake looks for compilers of C and C++."""
    lists = (
        "cmake_minimum_required(VERSION 3.21)\n"
        f"{ISOLATED}find_package(Qt6 REQUIRED COMPONENTS Core)\n{STEP}"
    )
    project = write_project(tmp_path / "demo", files={"CMakeLists.txt": lists})
    qt = fake_qt(tmp_path / "qt", "6.8.3")
    result = tool(
        "build", "--project", ".", cwd=project, env={"CMAKE_PREFIX_PATH": str(qt)}
    )
    assert (result.status, result.last) == (
        0,
        f"devflow4qt: built build/dev (Debug) with Qt 6.8.3 in {qt}",
    )
    assert (project / "build/dev/built").exists()


@pytest.mark.parametrize(
    ("name", "lacks"),
    [("missing", "does not exist"), ("empty", "has no CMakeLists.txt")],
)
@pytest.mark.scenario("cli", "Folder without a project")
def test_a_named_folder_without_a_project(
    name: str, lacks: str, tool: Tool, tmp_path: Path
) -> None:
    project = write_project(tmp_path / "demo", STEP)
    (project / "empty").mkdir()
    result = tool("build", "--project", name, cwd=project)
    assert (result.status, result.err) == (
        2,
        f"devflow4qt: the folder {project / name} {lacks}; "
        "give --project a folder with a CMakeLists.txt\n",
    )
    assert not (project / "build").exists()
