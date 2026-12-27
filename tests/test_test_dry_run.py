"""`devflow4qt test --dry-run`: what it prints and says, and that it changes nothing."""

from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Final, NamedTuple

import pytest

from devflow4qt.cmake_commands import BUILD_TYPE
from devflow4qt.programs import Program
from tests.support import (
    NOTED_TESTS,
    Result,
    ctest_lines,
    end,
    notices,
    plain_cmake,
    snapshot,
    write_presets,
    write_project,
)

type Tool = Callable[..., Result]

DRY: Final = "--dry-run"
# With a display the tool sets no platform of Qt.
WITH_DISPLAY: Final = {"DISPLAY": ":0"}
# What only a real run can find out.
ONLY: Final = "only a real run can find out "
WHICH_BUILD_TYPE: Final = f"{ONLY}the build type, which CTest gets with -C"
WHICH_SANITIZER: Final = (
    f"{ONLY}whether a target is compiled with the sanitizer for undefined behavior; "
    "CTest then gets halt_on_error=1 in UBSAN_OPTIONS"
)
# How both of them stand in the line of a real run.
OPTIONS: Final = "env UBSAN_OPTIONS=halt_on_error=1 "
RELEASE: Final = "-C Release "


def whether_there_are(tests: str) -> str:
    """Return the notice about the tests that a dry run has not looked for."""
    return f"{ONLY}whether there are {tests}, because a dry run does not ask CTest"


ANY_TESTS: Final = whether_there_are("any tests")


@pytest.mark.scenario("test", "Dry run with a name")
def test_a_dry_run_with_a_name(tool: Tool, tmp_path: Path) -> None:
    """A question to CTest would write a file and the log, and the mark a test file."""
    body = r"""
enable_testing()
add_test(NAME io COMMAND sh -c "echo this is io; exit 1")
file(WRITE ${CMAKE_BINARY_DIR}/more.cmake
    "file(APPEND \"${CMAKE_BINARY_DIR}/asked\" x)\nadd_test(net true)\n")
set_property(DIRECTORY PROPERTY TEST_INCLUDE_FILES ${CMAKE_BINARY_DIR}/more.cmake)
"""
    project = write_project(tmp_path / "demo", body)
    assert tool("test", cwd=project).status == 1
    before = snapshot(tmp_path)
    folder = "demo/build/dev"
    logs = f"{folder}/Testing/Temporary"
    assert b"this is io" in before[f"{logs}/LastTest.log"][1]
    assert before[f"{logs}/LastTestsFailed.log"][1] == b"2:io\n"
    assert before[f"{folder}/asked"][1] == b"xx"  # for the question and for the run
    result = tool("test", DRY, "io", cwd=project, env=WITH_DISPLAY)
    assert snapshot(tmp_path) == before
    assert end(result) == (
        0,
        "devflow4qt: a real run would configure build/dev, build it and run its tests; "
        "this dry run has changed nothing",
    )
    last = result.out.splitlines()[-1]
    assert ctest_lines(last)
    assert last.endswith(
        " --test-dir build/dev -C Debug --output-on-failure "
        "--output-junit Testing/Temporary/devflow4qt.xml -R '^(io)$'"
    )
    assert whether_there_are("tests with the given names") in notices(result.err)


@pytest.mark.parametrize(
    ("words", "tests"),
    [
        ([], "any tests"),
        (["io"], "tests with the given names"),
        (["-L", "quick"], "tests with the given labels"),
        (["io", "-L", "quick"], "tests with the given names and labels"),
    ],
)
def test_the_tests_that_were_not_looked_for(
    words: list[str], tests: str, tool: Tool, tmp_path: Path
) -> None:
    project = write_project(tmp_path / "demo", f"{NOTED_TESTS}noted_test(net)\n")
    of_build = notices(tool("build", DRY, cwd=project).err)
    said = notices(tool("test", DRY, *words, cwd=project).err)
    assert said == [*of_build, whether_there_are(tests), WHICH_SANITIZER]


class Step(NamedTuple):
    """A dry run and then a real one, in the folder that the steps before have left."""

    options: Sequence[str]
    notices: Sequence[str]  # beside those of `build` and that about the tests
    is_checked: bool  # whether the tests of the real run get `UBSAN_OPTIONS`


UNDEFINED: Final = "-DCMAKE_C_FLAGS=-fsanitize=undefined"
IN_ASAN: Final = ("--preset", "asan")
IN_MINE: Final = ("--preset", "mine")


@pytest.mark.parametrize(
    "steps",
    [
        pytest.param(
            [
                Step([], [WHICH_SANITIZER], is_checked=False),
                Step([], [], is_checked=False),
                Step([UNDEFINED], [WHICH_SANITIZER], is_checked=True),
                Step([], [], is_checked=True),
            ],
            id="dev",
        ),
        pytest.param(
            [
                Step(IN_ASAN, [], is_checked=True),
                Step(IN_ASAN, [], is_checked=True),
                Step([*IN_ASAN, "-DX=1"], [WHICH_SANITIZER], is_checked=True),
            ],
            id="asan",
        ),
        pytest.param(
            [
                Step(IN_MINE, [WHICH_BUILD_TYPE, WHICH_SANITIZER], is_checked=True),
                Step(IN_MINE, [], is_checked=True),
                Step(
                    [*IN_MINE, f"-D{BUILD_TYPE}=Release"],
                    [WHICH_SANITIZER],
                    is_checked=True,
                ),
            ],
            id="preset",
        ),
    ],
)
def test_the_command_of_a_dry_run_is_that_of_the_real_one(
    steps: Sequence[Step], tool: Tool, tmp_path: Path
) -> None:
    """But for what the notices name: that is not in the line of the dry run."""
    body = f"""\
if(NOT {BUILD_TYPE})
    set({BUILD_TYPE} Release CACHE STRING "" FORCE)
endif()
add_executable(check check.c)
enable_testing()
add_test(NAME answer COMMAND check)
"""
    files = {"check.c": "int main(void) { return 0; }\n"}
    project = write_project(tmp_path / "demo", body, languages="C", files=files)
    flags = {"CMAKE_C_FLAGS": "-fsanitize=undefined"}
    write_presets(project, {"name": "mine", "cacheVariables": flags})
    for options, own, is_checked in steps:
        of_build = notices(tool("build", *options, DRY, cwd=project).err)
        dry = tool("test", *options, DRY, cwd=project, env=WITH_DISPLAY)
        real = tool("test", *options, cwd=project, env=WITH_DISPLAY)
        assert (dry.status, real.status) == (0, 0), real.err
        (line,) = ctest_lines(real.err)
        assert line.startswith(OPTIONS) is is_checked
        if WHICH_SANITIZER in own:
            line = line.removeprefix(OPTIONS)
        if WHICH_BUILD_TYPE in own:
            assert RELEASE in line
            line = line.replace(RELEASE, "")
        assert ctest_lines(dry.out) == [line]
        assert notices(dry.err) == [*of_build, ANY_TESTS, *own]


def test_a_folder_that_plain_cmake_has_configured(
    tool: Tool, programs: dict[str, Program], tmp_path: Path
) -> None:
    """Nobody has asked CMake there, so nothing says how its targets are compiled."""
    project = write_project(tmp_path / "demo", f"{NOTED_TESTS}noted_test(io)\n")
    assert plain_cmake(programs, project, "-G", "Ninja").returncode == 0
    of_build = notices(tool("build", DRY, cwd=project).err)
    dry = tool("test", DRY, cwd=project, env=WITH_DISPLAY)
    assert notices(dry.err) == [*of_build, ANY_TESTS, WHICH_SANITIZER]
    real = tool("test", cwd=project, env=WITH_DISPLAY)
    assert ctest_lines(dry.out) == ctest_lines(real.err)


@pytest.mark.parametrize(
    ("options", "expected"),
    [
        ([], [WHICH_BUILD_TYPE, WHICH_SANITIZER]),
        ([f"-D{BUILD_TYPE}=Release"], [WHICH_SANITIZER]),
    ],
)
def test_a_preset_before_cmake_is_installed(
    options: list[str], expected: list[str], tool: Tool, tmp_path: Path
) -> None:
    """Its folder is not known, and what else is open is said all the same."""
    project = write_project(tmp_path / "demo", f"{NOTED_TESTS}noted_test(io)\n")
    write_presets(project, {"name": "mine", "binaryDir": "${sourceDir}/out"})
    env = {**WITH_DISPLAY, "XDG_DATA_HOME": str(tmp_path / "data")}
    before = snapshot(project)
    run = ("test", *IN_MINE, *options, DRY, "io")
    result = tool(*run, cwd=project, env=env)
    assert (result.status, snapshot(project)) == (0, before)
    named = whether_there_are("tests with the given names")
    said = notices(result.err)
    assert said[: 1 + len(expected)] == [named, *expected]
    assert " a real run then starts: " in said[1 + len(expected)]


@pytest.mark.parametrize("options", [[], [DRY]], ids=["real", "dry"])
def test_the_details_name_ctest(options: list[str], tool: Tool, tmp_path: Path) -> None:
    """Behind the program CMake, whose folder and version are its own too."""
    project = write_project(tmp_path / "demo", f"{NOTED_TESTS}noted_test(io)\n")
    result = tool("test", "--verbose", *options, cwd=project)
    assert result.status == 0
    details = [
        line.removeprefix("devflow4qt: detail: ")
        for line in result.err.splitlines()
        if line.startswith("devflow4qt: detail: ")
    ]
    cmake = next(line for line in details if line.startswith("cmake "))
    text = "ctest beside this cmake, of the same version"
    assert details.index(cmake) < details.index(text)
