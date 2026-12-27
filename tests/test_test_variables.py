"""The variables that `devflow4qt test` gives to the tests, and what they change there."""

import re
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Final

import pytest

from tests.support import (
    NOTED_TESTS,
    Result,
    cmake_lines,
    ctest_lines,
    end,
    notices,
    write_presets,
    write_project,
)

type Tool = Callable[..., Result]

MARK: Final = "devflow4qt: "
ASAN: Final = ("test", "--preset", "asan")
IN_ASAN: Final = "in build/asan (Debug) without Qt 6"
# A finding of the sanitizer for undefined behavior in line 4. The program ends with 0.
OVERFLOW: Final = """\
#include <limits.h>
int main(void) {
    volatile int number = INT_MAX;
    number = number + 1;
    return 0;
}
"""
FINDING: Final = re.compile(r"/number\.c:4:\d+: runtime error: signed integer overflow")
STACK: Final = re.compile(r"#0 0x\w+ in main \S+/number\.c:4$", re.MULTILINE)
# `checked(NAME PROGRAM [PROPERTY VALUE]...)`: a test, which can change its variables.
CHECKED: Final = """\
enable_testing()
add_executable(number number.c)
function(checked name program)
    add_test(NAME "${name}" COMMAND ${program})
    if(ARGN)
        set_tests_properties("${name}" PROPERTIES ${ARGN})
    endif()
endfunction()
checked(plain number)
"""
# The tests with a finding that set the variable themselves, and others that do so.
OWN_OPTIONS: Final = r"""
checked(quiet number ENVIRONMENT UBSAN_OPTIONS=print_stacktrace=0)
checked(unset number ENVIRONMENT_MODIFICATION UBSAN_OPTIONS=unset:)
checked(strict number ENVIRONMENT UBSAN_OPTIONS=halt_on_error=1)
checked(fails false ENVIRONMENT UBSAN_OPTIONS=)
checked(skips true ENVIRONMENT UBSAN_OPTIONS= SKIP_RETURN_CODE 0)
checked("tab\tin" true ENVIRONMENT UBSAN_OPTIONS=)
checked(start true ENVIRONMENT UBSAN_OPTIONS= FIXTURES_SETUP server)
checked(needs true FIXTURES_REQUIRED server)
"""


@pytest.fixture(scope="module")
def overflows(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """A project with a finding, whose build `asan` the runs share, one after the other."""
    return write_project(
        tmp_path_factory.mktemp("overflows") / "demo",
        CHECKED + OWN_OPTIONS,
        languages="C",
        files={"number.c": OVERFLOW},
    )


@pytest.fixture(autouse=True)
def no_options(monkeypatch: pytest.MonkeyPatch) -> None:
    """A caller without options of its own for the sanitizer."""
    monkeypatch.delenv("UBSAN_OPTIONS", raising=False)


def goes_on(who: str) -> str:
    """Return the notice about tests that go on after a finding."""
    return (
        f"UBSAN_OPTIONS is changed by the test {who}, so undefined behavior there is only "
        "a message in LastTest.log and no failure; halt_on_error=1 in this variable makes "
        "it one"
    )


# Findings of the sanitizer.


@pytest.mark.parametrize("options", ["", "print_stacktrace=1"])
@pytest.mark.scenario("test", "Undefined behavior")
def test_undefined_behavior(options: str, tool: Tool, overflows: Path) -> None:
    env = {"UBSAN_OPTIONS": options} if options else {}
    result = tool(*ASAN, "plain", cwd=overflows, env=env)
    assert end(result) == (
        1,
        f"{MARK}1 test failed {IN_ASAN}; correct it and run it again: "
        "devflow4qt test --preset asan plain",
    )
    assert FINDING.search(result.out)
    assert bool(STACK.search(result.out)) is bool(options)
    assert notices(result.err) == []


@pytest.mark.scenario("test", "Option of the caller")
def test_the_option_of_the_caller(tool: Tool, overflows: Path) -> None:
    """Also the test that changes the variable is not named: it takes nothing away."""
    env = {"UBSAN_OPTIONS": "halt_on_error=0"}
    result = tool(*ASAN, "plain", "quiet", cwd=overflows, env=env)
    assert end(result) == (0, f"{MARK}2 tests passed {IN_ASAN}")
    assert notices(result.err) == []


@pytest.mark.scenario("test", "Preset with sanitizers")
def test_a_preset_with_sanitizers(tool: Tool, tmp_path: Path) -> None:
    project = write_project(
        tmp_path / "demo", CHECKED, languages="C", files={"number.c": OVERFLOW}
    )
    flags = {"CMAKE_C_FLAGS": "-fsanitize=undefined"}
    write_presets(project, {"name": "mine", "cacheVariables": flags})
    result = tool("test", "--preset", "mine", cwd=project)
    assert end(result) == (
        1,
        f"{MARK}1 test failed in build/mine (no build type) without Qt 6; "
        "correct it and run it again: devflow4qt test --preset mine plain",
    )
    assert FINDING.search(result.out)


# Tests that go on after a finding.


@pytest.mark.parametrize(
    ("name", "status", "expected"),
    [
        ("quiet", 0, [goes_on("'quiet'")]),
        ("unset", 0, [goes_on("'unset'")]),
        ("strict", 1, []),
    ],
)
@pytest.mark.scenario("test", "Option of a test")
def test_the_option_of_a_test(
    name: str, status: int, expected: list[str], tool: Tool, overflows: Path
) -> None:
    result = tool(*ASAN, name, cwd=overflows)
    assert (result.status, notices(result.err)) == (status, expected)
    log = overflows / "build/asan/Testing/Temporary/LastTest.log"
    assert FINDING.search(log.read_text(encoding="utf-8"))


@pytest.mark.parametrize(
    ("names", "expected"),
    [
        pytest.param(
            ["plain", "unset", "quiet"],
            [goes_on("'quiet' and 1 more")],
            id="two of three",
        ),
        pytest.param(["fails", "skips", "quiet"], [goes_on("'quiet'")], id="passed"),
        pytest.param(["fails", "skips"], [], id="none has passed"),
        pytest.param(["needs"], [goes_on("'start'")], id="fixture"),
        pytest.param(["tab\tin"], [goes_on(r"'tab\tin'")], id="tab"),
        pytest.param(
            ["quiet", "unset", "needs", "tab\tin"],
            [goes_on("'quiet' and 3 more")],
            id="all",
        ),
    ],
)
def test_who_goes_on_after_a_finding(
    names: list[str], expected: list[str], tool: Tool, overflows: Path
) -> None:
    result = tool(*ASAN, *names, cwd=overflows)
    assert notices(result.err) == expected
    if expected:  # behind the run, and before the last line
        *_, notice, last = result.err.splitlines()
        assert notice == f"{MARK}notice: {expected[0]}"
        assert last == result.last


def test_without_the_sanitizer_nobody_goes_on(tool: Tool, tmp_path: Path) -> None:
    """Nothing in this build reads the variable, whatever the caller has in it."""
    body = f"{NOTED_TESTS}noted_test(io ENVIRONMENT UBSAN_OPTIONS=)\n"
    project = write_project(tmp_path / "demo", body)
    result = tool("test", cwd=project, env={"UBSAN_OPTIONS": "halt_on_error=1"})
    assert (result.status, notices(result.err)) == (0, [])


def test_options_of_a_preset_that_cannot_be_shown(tool: Tool, tmp_path: Path) -> None:
    """The tests get them behind that of the tool; the printed command names neither."""
    project = write_project(
        tmp_path / "demo", CHECKED, languages="C", files={"number.c": OVERFLOW}
    )
    options = "print_stacktrace=1"
    write_presets(
        project,
        {
            "name": "mine",
            "condition": {"type": "equals", "lhs": "$penv{MINE}", "rhs": options},
            "cacheVariables": {"CMAKE_C_FLAGS": "-fsanitize=undefined -g"},
            "environment": {"UBSAN_OPTIONS": "$penv{MINE}"},
        },
    )
    result = tool("test", "--preset", "mine", cwd=project, env={"MINE": options})
    assert result.status == 1
    assert STACK.search(result.out)
    assert notices(result.err) == [
        "the printed commands that follow the one for configuring leave out "
        "UBSAN_OPTIONS of the preset 'mine', because it is not certain which variables "
        "of the caller are in the values; set them yourself when you paste one"
    ]
    (line,) = ctest_lines(result.err)
    assert "halt_on_error" not in line
    assert options not in result.err


# The platform of Qt.

PRINTS: Final = 'echo "${QT_QPA_PLATFORM-none}" >"$1"\n'
WINDOW: Final = "add_test(NAME window COMMAND sh ${CMAKE_SOURCE_DIR}/print.sh tested)\n"


def platforms(folder: Path) -> list[str]:
    """Return the platform that a build step has got, and that of the test."""
    return [
        (folder / name).read_text(encoding="utf-8").strip()
        for name in ("built", "tested")
    ]


@pytest.fixture
def no_display(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DISPLAY", "")
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)


@pytest.mark.usefixtures("no_display")
@pytest.mark.scenario("test", "Computer without a display")
def test_a_computer_without_a_display(tool: Tool, tmp_path: Path) -> None:
    """The question for the tests gets the platform too: only then there is a test."""
    body = """\
enable_testing()
add_custom_target(step ALL COMMAND sh ${CMAKE_SOURCE_DIR}/print.sh built)
file(CONFIGURE OUTPUT more.cmake CONTENT [==[
if("$ENV{QT_QPA_PLATFORM}" STREQUAL "offscreen")
    add_test(window sh "@CMAKE_SOURCE_DIR@/print.sh" tested)
endif()
]==] @ONLY)
set_property(DIRECTORY PROPERTY TEST_INCLUDE_FILES ${CMAKE_BINARY_DIR}/more.cmake)
"""
    project = write_project(tmp_path / "demo", body, files={"print.sh": PRINTS})
    result = tool("test", cwd=project)
    assert end(result) == (
        0,
        f"{MARK}1 test passed in build/dev (Debug) without Qt 6",
    )
    assert platforms(project / "build/dev") == ["offscreen", "offscreen"]
    configure, build = cmake_lines(result.err)
    assert "QT_QPA_PLATFORM" not in configure
    (test,) = ctest_lines(result.err)
    for line in (build, test):
        assert line.startswith("env QT_QPA_PLATFORM=offscreen ")
    dry = tool("test", "--dry-run", cwd=project)
    assert dry.out.splitlines()[-2:] == [build, test]


@pytest.mark.parametrize(
    ("caller", "preset", "of_test", "expected"),
    [
        pytest.param(
            {"QT_QPA_PLATFORM": "minimal"}, {}, "", ["minimal", "minimal"], id="caller"
        ),
        pytest.param(
            {}, {"QT_QPA_PLATFORM": "minimal"}, "", ["minimal", "minimal"], id="preset"
        ),
        pytest.param({}, {}, "minimal", ["offscreen", "minimal"], id="test"),
        pytest.param({}, {"DISPLAY": ":99"}, "", ["none", "none"], id="display"),
    ],
)
@pytest.mark.usefixtures("no_display")
@pytest.mark.scenario("test", "Platform of the caller")
def test_a_platform_that_is_there(
    caller: Mapping[str, str],
    preset: Mapping[str, str],
    of_test: str,
    expected: list[str],
    *,
    tool: Tool,
    tmp_path: Path,
) -> None:
    body = f"""\
enable_testing()
add_custom_target(step ALL COMMAND sh ${{CMAKE_SOURCE_DIR}}/print.sh built)
{WINDOW}"""
    if of_test:
        body += (
            "set_tests_properties(window PROPERTIES "
            f"ENVIRONMENT QT_QPA_PLATFORM={of_test})\n"
        )
    project = write_project(tmp_path / "demo", body, files={"print.sh": PRINTS})
    write_presets(project, {"name": "dev", "environment": preset})
    result = tool("test", cwd=project, env=caller)
    assert result.status == 0
    assert platforms(project / "build/dev") == expected
