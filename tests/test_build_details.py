"""The details of `devflow4qt build --verbose`: where each choice comes from, and times."""

import os
import re
import shutil
import subprocess
import sys
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Final

import pytest

from devflow4qt.cmake import read_cache
from devflow4qt.output import Output
from devflow4qt.process import Command, run
from devflow4qt.programs import Program
from tests.support import (
    BROKEN,
    BUILT,
    ISOLATED,
    PREFIXES,
    STEP,
    Result,
    built,
    cmake_lines,
    end,
    fake_qt,
    lock,
    notices,
    plain_cmake,
    write_presets,
    write_project,
    write_pyproject,
)

type Tool = Callable[..., Result]

WITH_QT: Final = f"{ISOLATED}find_package(Qt6 REQUIRED COMPONENTS Core)\n{STEP}"
PACKAGE: Final = "lib/cmake/Qt6"  # the folder of Qt6Config.cmake in a Qt
TOKEN: Final = "token-of-the-caller"
MARK: Final = "devflow4qt: detail: "
# How long a program has run stands at the end of its line.
ENDED: Final = re.compile(
    r"(?P<what>.+) ended with status (?P<status>\d+) after (?P<seconds>\d+\.\d) seconds"
)
HERE: Final = "the current folder"
DEV: Final = (
    "no preset; the build dev that the tool defines, in build/dev (the default)"
)
NO_QT: Final = "no Qt 6 (CMake has read none)"


def details(text: str) -> list[str]:
    """Return the details of an output, without their mark and the durations."""
    lines = [
        line.removeprefix(MARK) for line in text.splitlines() if line.startswith(MARK)
    ]
    return [re.sub(r" after \d+\.\d seconds$", "", line) for line in lines]


def of_the_tool(programs: Mapping[str, Program]) -> list[str]:
    """Return the details of the programs of a build of the tool's own versions."""
    return [
        f"{name} {programs[name].version} at {programs[name].path} "
        "(the version of devflow4qt)"
        for name in ("cmake", "ninja")
    ]


def configured(status: int = 0) -> str:
    """Return the detail for the end of the first program of a build."""
    return f"configuring build/dev with CMake ended with status {status}"


def was_built(status: int = 0) -> str:
    """Return the detail for the end of the second one."""
    return f"building build/dev with CMake ended with status {status}"


@pytest.mark.scenario("cli", "Origin of a choice")
def test_the_origin_of_a_choice(
    tool: Tool, programs: dict[str, Program], tmp_path: Path
) -> None:
    qt = fake_qt(tmp_path / "qt", "6.8.3")
    env = {PREFIXES: str(qt)}
    project = write_project(tmp_path / "demo", WITH_QT)
    of_qt = f"Qt 6.8.3 in {qt} (found by CMake)"
    result = tool("build", "--verbose", cwd=project, env=env)
    assert end(result) == built(qt)
    assert details(result.err) == [
        f"project {project} ({HERE})",
        *of_the_tool(programs),
        DEV,
        configured(),
        of_qt,
        was_built(),
    ]
    locked = write_project(tmp_path / "locked", WITH_QT)
    write_pyproject(locked, '"cmake==4.4.4"')
    lock(locked)
    write_presets(locked, {"name": "dev"})
    data = tmp_path / "data"
    env["XDG_DATA_HOME"] = str(data)
    result = tool("build", "--verbose", cwd=locked, env=env)
    assert result.status == 0
    folder = data / "devflow4qt/programs"
    cmake = f"{folder}/cmake-4.4.4/cmake/data/bin/cmake"
    ninja = f"{folder}/ninja-1.13.2/bin/ninja"
    assert details(result.err) == [
        f"project {locked} ({HERE})",
        "installing cmake==4.4.4 with uv ended with status 0",
        f"cmake 4.4.4 at {cmake} (the version of uv.lock)",
        "installing ninja==1.13.2 with uv ended with status 0",
        f"ninja 1.13.2 at {ninja} (the version of devflow4qt)",
        "preset 'dev' in build/dev (the default)",
        configured(),
        of_qt,
        was_built(),
    ]
    assert MARK not in result.out
    assert MARK not in tool("build", cwd=locked, env=env).err


def test_where_the_project_comes_from(tool: Tool, tmp_path: Path) -> None:
    """The line takes the place of the notice, so the project is not named twice."""
    project = write_project(tmp_path / "demo", STEP, files={"src/a.txt": ""})
    above = tool("build", "--verbose", cwd=project / "src")
    assert details(above.err)[0] == f"project {project} (above the current folder)"
    assert notices(above.err) == []
    named = tool("build", "--verbose", "--project=demo", cwd=tmp_path)
    assert details(named.err)[0] == f"project {project} (named by --project)"
    here = tool("build", "--verbose", "--project=.", cwd=project)
    assert details(here.err)[0] == f"project {project} (named by --project)"


def of_the_qt(result: Result) -> list[str]:
    """Return the details of a run that name a Qt."""
    return [line for line in details(result.err) if re.match(r"Qt |no Qt ", line)]


def test_what_names_the_qt(tool: Tool, tmp_path: Path) -> None:
    old = fake_qt(tmp_path / "6.8.3", "6.8.3")
    new = fake_qt(tmp_path / "6.10.1", "6.10.1")
    project = write_project(tmp_path / "demo", WITH_QT)

    def told(*options: str) -> str:
        result = tool("build", "--verbose", *options, cwd=project)
        assert result.status == 0
        (line,) = of_the_qt(result)
        return line

    variables = {PREFIXES: f"/none;{new}"}
    write_presets(
        project,
        {"name": "direct", "cacheVariables": {"Qt6_DIR": str(old / PACKAGE)}},
        {"name": "folders", "cacheVariables": variables},
    )
    assert told(f"--qt-path={old}") == f"Qt 6.8.3 in {old} (named by --qt-path)"
    kept = f"Qt 6.8.3 in {old} (named by build/dev, which keeps its Qt)"
    assert told() == kept
    assert told(f"--qt-path={old}") == kept
    release = ("--preset", "release", f"-D{PREFIXES}={new}")
    assert told(*release) == f"Qt 6.10.1 in {new} (named by -D{PREFIXES})"
    assert told("--preset=direct") == (
        f"Qt 6.8.3 in {old} (named by the preset 'direct')"
    )
    assert told("--preset=folders") == (
        f"Qt 6.10.1 in {new} (named by the preset 'folders')"
    )


def test_one_of_two_names(tool: Tool, tmp_path: Path) -> None:
    """The name is that of the Qt that CMake has taken, not the first one."""
    qts = [fake_qt(tmp_path / v, v) for v in ("6.8.3", "6.10.1")]
    body = WITH_QT.replace("Qt6 REQUIRED", "Qt6 6.9 REQUIRED")
    project = write_project(tmp_path / "demo", body)
    names = f"-D{PREFIXES}={qts[0]};{qts[1]}"
    result = tool("build", "--verbose", names, cwd=project)
    assert end(result) == built(qts[1], "6.10.1")
    assert of_the_qt(result) == [f"Qt 6.10.1 in {qts[1]} (named by -D{PREFIXES})"]


def test_the_qt_is_told_before_configuring(tool: Tool, tmp_path: Path) -> None:
    """When its name is certain, it is there also when configuring fails."""
    qt = fake_qt(tmp_path / "qt", "6.8.3")
    project = write_project(tmp_path / "demo", BROKEN)
    result = tool("build", "--verbose", f"--qt-path={qt}", cwd=project)
    assert result.status == 1
    assert details(result.err)[-2:] == [
        f"Qt 6.8.3 in {qt} (named by --qt-path)",
        configured(1),
    ]
    assert result.err.index("detail: Qt ") < result.err.index("/cmake -B ")
    assert result.err.index("ended with") > result.err.index("CMake Error")
    again = tool("build", "--verbose", cwd=project)
    assert of_the_qt(again) == [
        f"Qt 6.8.3 in {qt} (named by --qt-path of a failed run)"
    ]


def test_a_qt_that_nobody_can_find(tool: Tool, tmp_path: Path) -> None:
    project = write_project(tmp_path / "demo", STEP)
    result = tool("build", "--verbose", cwd=project)
    assert end(result) == (0, BUILT)
    assert of_the_qt(result) == [NO_QT]


@pytest.mark.parametrize(
    ("options", "line"),
    [
        (["--preset", "mine"], "preset 'mine' in out (named by --preset)"),
        (
            ["--preset", "release"],
            "no preset; the build release that the tool defines, in build/release "
            "(named by --preset)",
        ),
    ],
)
def test_the_preset(options: list[str], line: str, tool: Tool, tmp_path: Path) -> None:
    project = write_project(tmp_path / "demo", STEP)
    write_presets(project, {"name": "mine", "binaryDir": "${sourceDir}/out"})
    result = tool("build", *options, "--verbose", cwd=project)
    assert result.status == 0
    assert line in details(result.err)


def test_the_build_program_of_a_folder(
    tool: Tool, programs: dict[str, Program], tmp_path: Path
) -> None:
    """It is told when it is another one than the Ninja of the tool."""
    project = write_project(tmp_path / "demo", STEP)
    plain = plain_cmake(programs, project, "-G", "Unix Makefiles")
    assert plain.returncode == 0
    make = read_cache(project / "build/dev")["CMAKE_MAKE_PROGRAM"]
    line = f"build program of build/dev: {make} (Unix Makefiles)"
    for options in ([], ["--dry-run"]):
        result = tool("build", "--verbose", *options, cwd=project)
        assert result.status == 0
        assert line in details(result.err)


@pytest.mark.scenario("cli", "Status and duration")
def test_status_and_duration(tool: Tool, tmp_path: Path) -> None:
    """Two seconds, because the scenario names them."""
    body = """\
add_custom_target(step ALL COMMAND sh -c "sleep 2; exit 3" VERBATIM)
"""
    project = write_project(tmp_path / "demo", body)
    result = tool("build", "--verbose", cwd=project)
    last = result.err.splitlines()[-2].removeprefix(MARK)
    found = ENDED.fullmatch(last)
    assert found
    assert found["what"] == "building build/dev with CMake"
    assert found["status"] != "0"
    assert 2 <= float(found["seconds"]) < 30
    assert MARK not in result.out
    assert end(result) == (
        1,
        "devflow4qt: building build/dev with CMake failed; correct what is reported "
        "above and run the command again",
    )


@pytest.mark.scenario("cli", "Details of a dry run")
def test_the_details_of_a_dry_run(tool: Tool, tmp_path: Path) -> None:
    project = write_project(tmp_path / "demo", WITH_QT)
    env = {"XDG_DATA_HOME": str(tmp_path / "data")}
    result = tool("build", "--dry-run", "--verbose", cwd=project, env=env)
    assert result.status == 0
    mark = "devflow4qt: "
    assert [line.removeprefix(mark) for line in result.err.splitlines()] == [
        f"detail: project {project} ({HERE})",
        "detail: cmake 4.4.5, not installed yet (the version of devflow4qt)",
        "detail: ninja 1.13.2, not installed yet (the version of devflow4qt)",
        f"detail: {DEV}",
        "notice: only a real run can find out whether there is a Qt that fits, and "
        "which one CMake takes for build/dev",
        "notice: only a real run can find out the status and duration of each command",
        "a real run would configure build/dev and then build it; "
        "this dry run has changed nothing",
    ]
    assert len(result.out.splitlines()) == 4


def test_the_details_of_a_dry_run_with_all_that_is_known(
    tool: Tool, programs: dict[str, Program], tmp_path: Path
) -> None:
    project = write_project(tmp_path / "demo", WITH_QT)
    qt = fake_qt(tmp_path / "qt", "6.8.3")
    options = [f"--qt-path={qt}", "--verbose"]
    dry = tool("build", *options, "--dry-run", cwd=project)
    assert details(dry.err) == [
        f"project {project} ({HERE})",
        *of_the_tool(programs),
        DEV,
        f"Qt 6.8.3 in {qt} (named by --qt-path)",
    ]
    # A real run adds only what a dry run cannot know.
    real = tool("build", *options, cwd=project)
    assert details(real.err) == [*details(dry.err), configured(), was_built()]


def test_the_details_of_a_dry_run_with_a_new_preset(
    tool: Tool, programs: dict[str, Program], tmp_path: Path
) -> None:
    """Nobody knows its build program yet, so there is no detail about it."""
    project = write_project(tmp_path / "demo", STEP)
    write_presets(project, {"name": "dev"})
    dry = tool("build", "--verbose", "--dry-run", cwd=project)
    assert details(dry.err) == [
        f"project {project} ({HERE})",
        *of_the_tool(programs),
        "preset 'dev' in build/dev (the default)",
    ]


def test_a_version_that_only_uv_can_choose(tool: Tool, tmp_path: Path) -> None:
    project = write_project(tmp_path / "demo", STEP)
    write_pyproject(project, "\"ninja==1.13.2 ; sys_platform == 'linux'\"")
    lock(project)
    env = {"XDG_DATA_HOME": str(tmp_path / "data")}
    dry = tool("build", "--dry-run", "--verbose", cwd=project, env=env)
    assert details(dry.err)[2] == (
        "ninja, whose version is not known yet (uv.lock fixes it)"
    )


@pytest.mark.scenario("cli", "Secret in the environment")
def test_a_secret_in_the_environment(tool: Tool, tmp_path: Path) -> None:
    """Also in what a preset passes on, and in a dry run."""
    project = write_project(tmp_path / "demo", STEP)
    write_presets(
        project,
        {"name": "dev", "environment": {"API_TOKEN": "$penv{CI_TOKEN}"}},
    )
    qt = fake_qt(tmp_path / "qt", "6.8.3")
    env = {
        "CI_TOKEN": TOKEN,
        "OTHER_TOKEN": TOKEN,
        "CMAKE_PROGRAM_PATH": f"/{TOKEN}",
        "CXXFLAGS": f"-D{TOKEN}",
        PREFIXES: f"/{TOKEN}:{qt}",
    }
    for options in (["--dry-run"], [], ["--preset=asan", "--dry-run"]):
        result = tool("build", "--verbose", *options, cwd=project, env=env)
        assert result.status == 0
        assert len(details(result.err)) >= 4
        assert TOKEN not in result.out + result.err
        assert '"$CMAKE_PROGRAM_PATH"' in result.out + result.err or options[1:]


@pytest.mark.scenario("cli", "Everything in a file")
def test_everything_in_a_file(tool: Tool, programs_home: Path, tmp_path: Path) -> None:
    source = "int main(void) { return no_such_name; }\n"
    project = write_project(
        tmp_path / "demo",
        "add_executable(demo main.c)\n",
        languages="C",
        files={"main.c": source},
    )
    said = tool("build", "--help", cwd=tmp_path).out.splitlines()
    (line,) = [line.strip() for line in said if ">build.log" in line]
    scripts = Path(sys.executable).parent  # there is the command `devflow4qt`
    ran = subprocess.run(
        ["sh", "-c", line],
        cwd=project,
        env={
            **os.environ,
            "PATH": f"{scripts}:{os.environ['PATH']}",
            "XDG_DATA_HOME": str(programs_home),
        },
        capture_output=True,
        check=False,
    )
    assert (ran.returncode, ran.stdout, ran.stderr) == (1, b"", b"")
    text = (project / "build.log").read_text(encoding="utf-8")
    configure, build = cmake_lines(text)
    message = next(line for line in text.splitlines() if "main.c:1:" in line)
    assert "error:" in message
    assert source.strip() in text
    in_order = [
        f"{MARK}project {project} ({HERE})\n",
        configure,
        f"{MARK}{configured()} after ",
        build,
        message,
        f"{MARK}{was_built(1)} after ",
        "devflow4qt: building build/dev with CMake failed; ",
    ]
    places = [text.index(part) for part in in_order]
    assert places == sorted(places)
    assert text.splitlines()[-1].startswith(in_order[-1])


def test_the_help_names_the_details(tool: Tool, tmp_path: Path) -> None:
    text = " ".join(tool("build", "--help", cwd=tmp_path).out.split())
    assert (
        "--verbose show all that the programs print, also into a pipe or a file, and "
        "where each choice comes from, with the status and duration of each command "
        "(default: off)" in text
    )
    assert (
        "--dry-run print the commands of a real run to standard output, and change "
        "nothing (default: off)" in text
    )


def test_a_command_that_does_not_say_what_it_does(
    capfd: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    """Then the detail has the name of its program."""
    command = Command((str(shutil.which("true")),), tmp_path)
    assert run(command, Output(verbose=True)) == 0
    assert details(capfd.readouterr().err) == ["true ended with status 0"]
