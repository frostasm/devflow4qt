"""The command `run`: it builds a project and starts its program, as a user does it."""

import shlex
import subprocess
from collections.abc import Callable, Sequence
from dataclasses import replace
from pathlib import Path
from typing import Final

import pytest

from devflow4qt.output import Output
from devflow4qt.programs import Program, find_programs
from tests.support import (
    BROKEN,
    BUILT,
    NEW,
    TELLS,
    Result,
    cmake_lines,
    configure_line,
    end,
    notices,
    plain_cmake,
    snapshot,
    told_start,
    write_project,
)

type Tool = Callable[..., Result]

TELL: Final = {"tell.c": TELLS}
APP: Final = "add_executable(app tell.c)\n"
# A program that loads a plugin of which CMake does not know that it needs it.
LOADS: Final = """\
#include <dlfcn.h>
#include <stdio.h>
int main(void)
{
    void *plugin = dlopen(PLUGIN, RTLD_NOW);
    const char *(*text)(void) = plugin ? (const char *(*)(void))dlsym(plugin, "text") : 0;
    return text ? puts(text()) < 0 : 9;
}
"""


def says(text: str) -> str:
    """Return the source of a program that prints a line."""
    return f'#include <stdio.h>\nint main(void) {{ return puts("{text}") < 0; }}\n'


# The commands of a run.


@pytest.mark.scenario("run", "Only program")
def test_the_only_program(
    alone: Tool, programs: dict[str, Program], tmp_path: Path
) -> None:
    body = "add_library(parser STATIC parser.c)\nadd_executable(example tell.c)\n"
    files = {**TELL, "parser.c": "int parse(void) { return 0; }\n"}
    project = write_project(tmp_path / "demo", body, languages="C", files=files)
    result = alone("run", cwd=project)
    assert result.status == 0
    assert cmake_lines(result.err) == [
        configure_line(programs, f"{NEW} --log-level=NOTICE"),
        f"{programs['cmake'].path} --build build/dev --target all example -- --quiet",
    ]
    assert result.err.splitlines()[-2:] == [BUILT, "build/dev/example"]
    told = told_start(result.out)
    assert (told.arguments, told.folder) == (["build/dev/example"], str(project))
    assert (project / "build/dev/libparser.a").exists()


@pytest.mark.scenario("run", "Another name of the file")
def test_another_name_of_the_file(alone: Tool, tmp_path: Path) -> None:
    body = f"""{APP}
add_executable(gui tell.c)
set_target_properties(gui PROPERTIES
    OUTPUT_NAME "My Player"
    RUNTIME_OUTPUT_DIRECTORY ${{CMAKE_BINARY_DIR}}/bin)
"""
    project = write_project(tmp_path / "demo", body, languages="C", files=TELL)
    result = alone("run", "gui", cwd=project)
    assert end(result) == (0, "'build/dev/bin/My Player'")
    assert told_start(result.out).arguments == ["build/dev/bin/My Player"]


@pytest.mark.scenario("run", "Program outside of the default target")
def test_a_program_outside_of_the_default_target(alone: Tool, tmp_path: Path) -> None:
    body = "add_executable(rare EXCLUDE_FROM_ALL rare.c)\n"
    for text in ("one", "two"):
        files = {"rare.c": says(text)}
        project = write_project(tmp_path / "demo", body, languages="C", files=files)
        result = alone("run", cwd=project)
        assert (result.status, result.out) == (0, f"{text}\n")


@pytest.mark.scenario("run", "Plugin of the project")
def test_a_plugin_of_the_project(alone: Tool, tmp_path: Path) -> None:
    body = r"""
add_library(plugin MODULE plugin.c)
add_executable(app app.c)
target_compile_definitions(app PRIVATE "PLUGIN=\"${CMAKE_BINARY_DIR}/libplugin.so\"")
target_link_libraries(app PRIVATE ${CMAKE_DL_LIBS})
"""
    for text in ("one", "two"):
        plugin = f'const char *text(void) {{ return "{text}"; }}\n'
        files = {"app.c": LOADS, "plugin.c": plugin}
        project = write_project(tmp_path / "demo", body, languages="C", files=files)
        result = alone("run", cwd=project)
        assert (result.status, result.out) == (0, f"{text}\n")


@pytest.mark.parametrize(
    ("body", "source", "failed"),
    [
        pytest.param(
            APP, "int main(void) { return no_such; }\n", "building", id="code"
        ),
        pytest.param(APP + BROKEN, says("new"), "configuring", id="CMakeLists.txt"),
    ],
)
@pytest.mark.scenario("run", "Error in the code")
def test_an_error_starts_no_program(
    body: str, source: str, failed: str, alone: Tool, tmp_path: Path
) -> None:
    project = tmp_path / "demo"
    write_project(project, APP, languages="C", files={"tell.c": says("old")})
    assert alone("run", cwd=project).out == "old\n"
    write_project(project, body, languages="C", files={"tell.c": source})
    result = alone("run", cwd=project)
    assert (*end(result), result.out) == (
        1,
        f"devflow4qt: {failed} build/dev with CMake failed; "
        "correct what is reported above and run the command again",
        "",
    )
    assert (project / "build/dev/app").exists()
    assert "build/dev/app" not in result.err.splitlines()


@pytest.mark.scenario("run", "Status")
@pytest.mark.scenario("cli", "Status and duration")
def test_the_status_of_the_program(alone: Tool, tmp_path: Path) -> None:
    """Nobody is left who could tell its status and duration."""
    files = {"tell.c": "int main(void) { return 3; }\n"}
    project = write_project(tmp_path / "demo", APP, languages="C", files=files)
    result = alone("run", "--verbose", cwd=project)
    assert (result.status, result.out) == (3, "")
    assert "building build/dev with CMake ended with status 0 after " in result.err
    assert result.err.splitlines()[-3:] == [
        BUILT,
        "devflow4qt: detail: program 'app' (the only one of the project)",
        "build/dev/app",
    ]
    result = alone("run", "app", "--verbose", cwd=project)
    detail = "devflow4qt: detail: program 'app' (named in the command)"
    assert result.err.splitlines()[-2:] == [detail, "build/dev/app"]


@pytest.mark.scenario("run", "Arguments")
def test_the_arguments_of_the_program(alone: Tool, tmp_path: Path) -> None:
    project = write_project(tmp_path / "demo", APP, languages="C", files=TELL)
    behind = ("--preset", "my notes.txt", "", "--", "-j", "2")
    result = alone("run", "app", "--preset", "release", "--", *behind, cwd=project)
    line = "build/release/app --preset 'my notes.txt' '' -- -j 2"
    assert end(result) == (0, line)
    assert told_start(result.out).arguments == ["build/release/app", *behind]


@pytest.mark.scenario("run", "Arguments without a name")
def test_arguments_without_a_name(alone: Tool, tmp_path: Path) -> None:
    project = write_project(tmp_path / "demo", APP, languages="C", files=TELL)
    result = alone("run", "--", "--version", cwd=project)
    assert end(result) == (0, "build/dev/app --version")
    assert told_start(result.out).arguments == ["build/dev/app", "--version"]


# A file that several builds can write.

SHARED: Final = "${CMAKE_SOURCE_DIR}/bin"
MAKEFILES: Final = "Unix Makefiles"


def app_in(folder: str) -> str:
    """Return the code for the program `app` with a folder for its file."""
    return (
        f"{APP}set_target_properties(app PROPERTIES "
        f'RUNTIME_OUTPUT_DIRECTORY "{folder}")\n'
    )


def written_by_another(place: str) -> str:
    """Return the notice about the program `app` and the build in this folder."""
    return (
        f"the file of the program 'app' is outside of {place}, so another build can "
        "have written it; give each build a RUNTIME_OUTPUT_DIRECTORY of its own"
    )


@pytest.mark.scenario("run", "File of two builds")
def test_a_file_of_two_builds(
    alone: Tool, programs: dict[str, Program], tmp_path: Path
) -> None:
    """Make takes the file of the other build for its own, and does not link again."""
    body = app_in(SHARED)
    project = write_project(tmp_path / "demo", body, languages="C", files=TELL)
    builds = {"dev": "Debug", "release": "Release"}
    for name, build_type in builds.items():
        options = ("-G", MAKEFILES, f"-DCMAKE_BUILD_TYPE={build_type}")
        folder = f"build/{name}"
        done = plain_cmake(programs, project, *options, folder=folder)
        assert done.returncode == 0
    for name, build_type in builds.items():
        result = alone("run", "--preset", name, cwd=project)
        assert end(result) == (0, "bin/app")
        assert notices(result.err) == [written_by_another(f"build/{name}")]
        assert result.err.splitlines()[-3:] == [
            f"devflow4qt: notice: {written_by_another(f'build/{name}')}",
            f"devflow4qt: built build/{name} ({build_type}) without Qt 6",
            "bin/app",
        ]


@pytest.mark.parametrize(
    ("generator", "folder", "is_told"),
    [
        pytest.param(MAKEFILES, SHARED, True, id="make"),
        pytest.param(MAKEFILES, "${CMAKE_BINARY_DIR}/bin", False, id="own folder"),
        # CMake sees with Ninja that another build has written the file.
        pytest.param("Ninja", SHARED, False, id="ninja"),
    ],
)
def test_who_is_told_about_another_build(
    *,
    generator: str,
    folder: str,
    is_told: bool,
    alone: Tool,
    tool: Tool,
    programs: dict[str, Program],
    tmp_path: Path,
) -> None:
    body = app_in(folder)
    project = write_project(tmp_path / "demo", body, languages="C", files=TELL)
    options = ("-G", generator, "-DCMAKE_BUILD_TYPE=Debug")
    assert plain_cmake(programs, project, *options).returncode == 0
    expected = [written_by_another("build/dev")] if is_told else []
    real = alone("run", cwd=project)
    assert (real.status, notices(real.err)) == (0, expected)
    dry = tool("run", "--dry-run", cwd=project)
    assert dry.out.splitlines()[-1] == real.last
    told = [notice for notice in notices(dry.err) if notice.startswith("the file ")]
    assert told == expected


@pytest.mark.parametrize(
    ("version", "is_told"),
    [("3.30.5", True), ("3.31.0", False), ("4.0.3", False), ("", True)],
)
def test_the_first_cmake_that_sees_the_file_of_another_build(
    *,
    version: str,
    is_told: bool,
    tool: Tool,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """A dry run does not know every version; then it can be an old one."""
    body = app_in(SHARED)
    project = write_project(tmp_path / "demo", body, languages="C", files=TELL)
    assert tool("build", cwd=project).status == 0

    def find(names: Sequence[str], project: Path, output: Output) -> dict[str, Program]:
        found = find_programs(names, project, output)
        return {**found, "cmake": replace(found["cmake"], version=version)}

    monkeypatch.setattr("devflow4qt.build.find_programs", find)
    dry = tool("run", "--dry-run", cwd=project)
    assert dry.out.splitlines()[-1] == "bin/app"
    assert (written_by_another("build/dev") in notices(dry.err)) is is_told


# The printed command.


def pasted(line: str, project: Path) -> tuple[list[str], str]:
    """Paste the line of a program in the folder of the project.

    Returns:
        The arguments and the folder with which the program has started.
    """
    shell = subprocess.run(
        ["sh", "-c", line], cwd=project, capture_output=True, text=True, check=True
    )
    told = told_start(shell.stdout)
    return told.arguments, told.folder


def test_the_line_in_the_folder_of_the_project(alone: Tool, tmp_path: Path) -> None:
    """A shell would look for `here` in PATH, and take `out=1/one` for a variable."""
    places = {
        "app": ("${CMAKE_BINARY_DIR}", "build/dev/app"),
        "here": ("${CMAKE_SOURCE_DIR}", "./here"),
        "one": ("${CMAKE_SOURCE_DIR}/out=1", "./out=1/one"),
        "far": ("${CMAKE_SOURCE_DIR}/../a=b c", f"{tmp_path}/a=b c/far"),
    }
    body = "".join(
        f"add_executable({name} tell.c)\nset_target_properties({name} PROPERTIES "
        f'RUNTIME_OUTPUT_DIRECTORY "{folder}")\n'
        for name, (folder, _) in places.items()
    )
    project = write_project(tmp_path / "de mo", body, languages="C", files=TELL)
    for name, (_, path) in places.items():
        result = alone("run", name, "--", "it's", cwd=project)
        assert end(result) == (0, shlex.join([path, "it's"]))
        told = told_start(result.out)
        assert (told.arguments, told.folder) == ([path, "it's"], str(project))
        assert pasted(result.last, project) == (told.arguments, told.folder)


@pytest.mark.parametrize(
    ("here", "options"), [("de mo/do cs", []), (".", ["--project", "de mo"])]
)
def test_the_line_in_another_folder(
    here: str, options: list[str], alone: Tool, tmp_path: Path
) -> None:
    files = {**TELL, "do cs/a.txt": ""}
    project = write_project(tmp_path / "de mo", APP, languages="C", files=files)
    folder = (tmp_path / here).resolve()
    result = alone("run", *options, "--", "a.txt", cwd=folder)
    program = f"{project}/build/dev/app"
    line = f"(cd {shlex.quote(str(folder))} && '{program}' a.txt)"
    assert end(result) == (0, line)
    told = told_start(result.out)
    assert (told.arguments, told.folder) == ([program, "a.txt"], str(folder))
    assert pasted(line, project) == (told.arguments, told.folder)


def test_a_current_folder_that_a_build_step_removes(
    alone: Tool, tmp_path: Path
) -> None:
    step = "add_custom_target(step ALL COMMAND rmdir ${CMAKE_SOURCE_DIR}/docs)\n"
    files = {"tell.c": says("started")}
    project = write_project(tmp_path / "demo", APP + step, languages="C", files=files)
    docs = project / "docs"
    docs.mkdir()
    result = alone("run", cwd=docs)
    assert not docs.exists()
    assert end(result) == (0, f"(cd {docs} && {project}/build/dev/app)")
    assert result.out == "started\n"


# Runs that start nothing.


def test_a_dry_run_starts_nothing(tool: Tool, tmp_path: Path) -> None:
    project = write_project(tmp_path / "demo", APP, languages="C", files=TELL)
    before = snapshot(project)
    result = tool("run", "--dry-run", cwd=project)
    assert end(result) == (
        0,
        "devflow4qt: a real run would configure build/dev and, if it finds the "
        "program, build and start it; this dry run has changed nothing",
    )
    assert cmake_lines(result.out) == result.out.splitlines()
    assert snapshot(project) == before


def test_a_run_that_ends_early_keeps_standard_output_only_for_itself(
    tool: Tool, tmp_path: Path
) -> None:
    """The fixture `tool` runs in the process of the tests, which go on after it."""
    hello = "add_custom_target(hello ALL COMMAND echo hello)\n"
    project = write_project(tmp_path / "demo", hello + BROKEN)
    assert tool("run", cwd=project).status == 1
    write_project(project, hello)
    result = tool("build", cwd=project)
    assert (*end(result), "hello" in result.out) == (0, BUILT, True)


def test_the_process_of_the_tests_does_not_become_a_program(
    tool: Tool, tmp_path: Path
) -> None:
    """It would end with the status of the program, and nobody would miss the tests."""
    files = {"tell.c": says("started")}
    project = write_project(tmp_path / "demo", APP, languages="C", files=files)
    with pytest.raises(pytest.fail.Exception, match="starts a program"):
        tool("run", cwd=project)
