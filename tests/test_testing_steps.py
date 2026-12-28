"""The tests of a build as another command than `test` gets them: the result as data.

The command of these tests has the options of `build`. It runs as a user starts it and
uses the steps of `test` for its build, as `check` does, but keeps what they return.
"""

import argparse
import shlex
import subprocess
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from typing import Final, override

import pytest

# The modules are imported as a whole: pytest would take `Test`, `TestSteps` and
# `TestRun` for tests.
from devflow4qt import cli, ctest, testing, testing_result
from devflow4qt.build import Ready, Steps, make, plan_new
from devflow4qt.build_choice import OwnBuild
from devflow4qt.output import Output, Status, ToolError
from devflow4qt.process import Command
from devflow4qt.programs import Program
from devflow4qt.suggest import Arguments
from tests.support import (
    STEP,
    Result,
    end,
    notices,
    write_presets,
    write_project,
)

type Tool = Callable[..., Result]

CHECK: Final = Arguments("check", names=("test", "asan"))  # its names are the steps
REPORT: Final = "Testing/Temporary/devflow4qt.xml"
# `ends(NAME STATUS [PROPERTY VALUE]...)`: a test that ends with this status, and is
# skipped with 77.
ENDS: Final = """\
enable_testing()
function(ends name status)
    add_test(NAME "${name}" COMMAND sh -c "exit ${status}")
    set_tests_properties("${name}" PROPERTIES SKIP_RETURN_CODE 77 ${ARGN})
endfunction()
"""
# A test that notes its run, and passes only when the project has the file `fixed`.
NOTING: Final = """\
enable_testing()
function(noting name)
    add_test(NAME "${name}" COMMAND sh -c
        "echo '${name}' >>'${CMAKE_BINARY_DIR}/ran'; ${ARGN}")
endfunction()
noting(good true)
noting("not yet" "test -e '${CMAKE_SOURCE_DIR}/fixed'")
"""


class Checking(testing.TestSteps):
    """The steps of `test` as `check` uses them for a build with its tests."""

    def __init__(self, output: Output) -> None:
        super().__init__(CHECK, output)
        self.ready: Ready | None = None
        # The tests as they are asked for after the build, and when asked anew.
        self.listed: list[list[ctest.Test]] = []
        self.result: testing_result.TestRun | None = None
        self.again: str | None = None

    @override
    def after_building(self, ready: Ready) -> str:
        self.ready = ready
        self.listed = [
            self.tests_after_building(ready),
            self.tests_after_building(ready, anew=True),
        ]
        self.result = self.run_tests(ready, self.listed[-1])
        # As a command has to do it: during the run, which knows the variables.
        self.again = self.result.again_line()
        return "the tests have run"


class Later(Steps):
    """A build without tests, and then the tests of its folder, as a step of its own."""

    def __init__(self, output: Output) -> None:
        self.output = output
        self.result: testing_result.TestRun | None = None

    @override
    def after_building(self, ready: Ready) -> str:
        steps = testing.TestSteps(CHECK, self.output)
        self.result = steps.run_tests(ready, steps.tests_after_building(ready))
        return "the tests have run"


class Checked[Kept: Steps]:
    """A run of the command with some steps, and what it has raised."""

    def __init__(
        self,
        tool: Tool,
        monkeypatch: pytest.MonkeyPatch,
        project: Path,
        steps: Callable[[Output], Kept],
        *options: str,
    ) -> None:
        self.errors: list[ToolError] = []
        made: list[Kept] = []

        def command(
            arguments: argparse.Namespace, project: Path, output: Output
        ) -> str:
            made.append(steps(output))
            try:
                return make(arguments, project, output, made[0])
            except ToolError as error:
                self.errors.append(error)
                raise

        monkeypatch.setattr(cli, "COMMANDS", {"build": command})
        self.run = tool("build", *options, cwd=project)
        self.steps = made[0]


def ctest_of(ready: Ready, *more: str) -> Command:
    """Return the command of CTest that the run of all tests in `build/dev` starts."""
    args = (
        str(ready.cmake.path.with_name("ctest")),
        *("--test-dir", "build/dev", "-C", "Debug", "--output-on-failure"),
        *("--output-junit", REPORT),
    )
    return replace(ready.building, args=(*args, *more))


def test_the_result_of_a_run(
    tool: Tool, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """All tests run: the names of `Arguments` are the steps of `check`."""
    body = f"""{ENDS}\
ends(good 0)
ends(bad 1)
ends("two words" 1)
ends(skips 77)
ends(off 0 DISABLED TRUE)
ends(start 0 FIXTURES_SETUP server)
add_test(NAME lost COMMAND nowhere-1)
add_test(NAME gone COMMAND nowhere-1)
"""
    project = write_project(tmp_path / "demo", body)
    checked = Checked(tool, monkeypatch, project, Checking)
    assert checked.run.status == 0, checked.run.err
    ready = checked.steps.ready
    assert ready is not None
    again = ctest_of(ready, "-R", "^(bad|two\\ words|lost|gone)$", "--no-tests=error")
    assert checked.steps.result == testing_result.TestRun(
        passed=2,
        failed=("bad", "two words", "lost", "gone"),
        skipped=1,
        disabled=1,
        again=again,
        building=ready.building,
        testing=ctest_of(ready),
        has_passed=True,
        not_found=("nowhere-1",),
    )
    assert checked.steps.again == f"{ready.building.text()} && {again.text()}"


@pytest.mark.parametrize(
    ("tests", "passed", "skipped", "has_passed"),
    [
        pytest.param("ends(a 0)\nends(b 0)\n", 2, 0, True, id="all passed"),
        pytest.param("ends(a 77)\n", 0, 1, False, id="all skipped"),
        pytest.param(
            "ends(a 77 FIXTURES_REQUIRED f)\nends(start 0 FIXTURES_SETUP f)\n",
            1,
            1,
            True,
            id="all of `check`, so a fixture counts",
        ),
    ],
)
def test_a_run_without_a_failure(
    *,
    tests: str,
    passed: int,
    skipped: int,
    has_passed: bool,
    tool: Tool,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    project = write_project(tmp_path / "demo", ENDS + tests)
    checked = Checked(tool, monkeypatch, project, Checking)
    result = checked.steps.result
    assert result is not None
    assert (result.passed, result.failed, result.skipped, result.disabled) == (
        passed,
        (),
        skipped,
        0,
    )
    assert (result.has_passed, result.again, checked.steps.again) == (
        has_passed,
        None,
        None,
    )


@pytest.mark.parametrize(
    ("body", "failed"),
    [
        pytest.param('ends("two\nlines" 1)\n', ("two lines",), id="a line break"),
        pytest.param(
            "string(REPEAT a 61000 name)\nends(${name} 1)\n",
            ("a" * 61000,),
            id="too long for CTest",
        ),
    ],
)
def test_no_line_to_run_the_failed_tests_again(
    body: str,
    failed: tuple[str, ...],
    tool: Tool,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    project = write_project(tmp_path / "demo", ENDS + body)
    checked = Checked(tool, monkeypatch, project, Checking)
    result = checked.steps.result
    assert result is not None
    assert (result.failed, result.again, checked.steps.again) == (failed, None, None)


def test_the_line_that_runs_the_failed_tests_again(
    tool: Tool, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """It builds first, runs only the failed tests, and ends as they do."""
    project = write_project(tmp_path / "demo", NOTING + STEP)
    checked = Checked(tool, monkeypatch, project, Checking)
    line = checked.steps.again
    assert line is not None, checked.run.err
    notes, built = project / "build/dev/ran", project / "build/dev/built"

    def paste() -> int:
        notes.unlink()
        built.unlink(missing_ok=True)
        run = subprocess.run(
            ["sh", "-c", line], cwd=project, capture_output=True, check=False
        )
        assert built.exists()
        assert notes.read_text(encoding="utf-8").splitlines() == ["not yet"]
        return run.returncode

    assert paste() != 0
    (project / "fixed").touch()
    assert paste() == 0


def test_the_tests_of_a_folder_that_is_built_already(
    tool: Tool, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The step `test` of `check` gets the folder after the step `build`."""
    project = write_project(tmp_path / "demo", f"{ENDS}ends(a 0)\nends(b 1)\n")
    checked = Checked(tool, monkeypatch, project, Later)
    result = checked.steps.result
    assert result is not None, checked.run.err
    assert (result.passed, result.failed) == (1, ("b",))


def test_the_commands_of_the_tests_after_the_build(
    tool: Tool,
    monkeypatch: pytest.MonkeyPatch,
    programs: dict[str, Program],
    tmp_path: Path,
) -> None:
    """Only asking anew tells them, because the test files stay the same."""
    body = (
        "enable_testing()\nadd_executable(app main.c)\nadd_test(NAME a COMMAND app)\n"
    )
    project = write_project(
        tmp_path / "demo",
        body,
        languages="C",
        files={"main.c": "int main(void) { return 0; }\n"},
    )
    checked = Checked(tool, monkeypatch, project, Checking)
    ready = checked.steps.ready
    assert ready is not None, checked.run.err
    (before,), (after,) = checked.steps.listed
    assert before.command == ()
    assert after.command == (str(project / "build/dev/app"),)
    assert ready.model is not None
    (program,) = ctest.programs_of([after], ready.model.programs)
    assert program is not None
    assert program.name == "app"


def test_no_name_is_looked_up_without_a_failed_test(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A run that passes does not go through all tests for it."""

    def looked(name: str) -> str:
        pytest.fail(f"the name {name!r} is looked at")

    monkeypatch.setattr(testing_result, "same_name", looked)
    tests = [ctest.Test(1, "a", (), {})]
    assert testing_result.complete_names((), tests) == []


# Registers no test, but CTest has to be asked after the build to know it.
MAYBE_LATER: Final = """\
enable_testing()
file(WRITE ${CMAKE_BINARY_DIR}/later.cmake "")
set_property(DIRECTORY APPEND PROPERTY TEST_INCLUDE_FILES ${CMAKE_BINARY_DIR}/later.cmake)
"""


@pytest.mark.parametrize(
    ("body", "options", "status", "is_built"),
    [
        pytest.param("", [], Status.WRONG, False, id="testing is off"),
        pytest.param("enable_testing()\n", [], Status.WRONG, False, id="no test"),
        pytest.param(
            "enable_testing()\nadd_test(NAME a COMMAND true CONFIGURATIONS Debug)\n",
            ["-DCMAKE_BUILD_TYPE=Release"],
            Status.WRONG,
            False,
            id="none for the build type",
        ),
        pytest.param(MAYBE_LATER, [], Status.FAILED, True, id="known after the build"),
    ],
)
def test_no_test_at_all(
    *,
    body: str,
    options: list[str],
    status: Status,
    is_built: bool,
    tool: Tool,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    project = write_project(tmp_path / "demo", body + STEP)
    checked = Checked(tool, monkeypatch, project, Checking, *options)
    (error,) = checked.errors
    assert (type(error), error.status) == (testing.NoTestError, status)
    assert (project / "build/dev/built").exists() == is_built


@pytest.mark.parametrize(
    "body",
    [
        pytest.param(
            'file(WRITE ${CMAKE_BINARY_DIR}/bad.cmake "no_such_command()\\n")\n'
            "set_property(DIRECTORY PROPERTY TEST_INCLUDE_FILES "
            "${CMAKE_BINARY_DIR}/bad.cmake)\n",
            id="it cannot list the tests",
        ),
        pytest.param(
            "file(WRITE ${CMAKE_BINARY_DIR}/CTestCustom.cmake\n"
            '    "set(CTEST_CUSTOM_POST_TEST \\"false\\")\\n")\n',
            id="an error after the tests",
        ),
    ],
)
def test_an_error_of_ctest_is_no_missing_test(
    body: str, tool: Tool, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    project = write_project(tmp_path / "demo", f"{ENDS}ends(a 0)\n{body}")
    checked = Checked(tool, monkeypatch, project, Checking)
    (error,) = checked.errors
    assert (type(error), error.status) == (ToolError, Status.FAILED)


def test_a_dry_run_before_cmake_is_installed(
    tool: Tool, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """CTest gets the folder of a build of the command, which is known."""
    project = write_project(tmp_path / "demo")
    write_presets(project, {"name": "asan"})
    own = OwnBuild(
        name="asan",
        place=Path("build/check/asan"),
        build_type="Debug",
        defaults={},
        fills_preset=False,
        is_sanitized=True,
        prefers_gcc=True,
    )

    def command(_: argparse.Namespace, project: Path, output: Output) -> str:
        steps = testing.TestSteps(CHECK, output)
        planned = plan_new(CHECK, own, project, output, steps, qt_of_dev=lambda: None)
        assert planned is None
        return "planned"

    monkeypatch.setattr(cli, "COMMANDS", {"build": command})
    data = tmp_path / "data"
    env = {"XDG_DATA_HOME": str(data), "DISPLAY": ":0"}
    dry = tool("build", "--dry-run", cwd=project, env=env)
    assert end(dry) == (0, "devflow4qt: planned")
    (said,) = [
        commands
        for notice in notices(dry.err)
        if (commands := notice.partition(" what the preset leaves open: ")[2])
    ]
    ctest_program = f"{data}/devflow4qt/programs/cmake-4.4.5/cmake/data/bin/ctest"
    assert said.split(" && ")[-1] == shlex.join(
        [
            ctest_program,
            *("--test-dir", "build/check/asan", "--output-on-failure"),
            *("--output-junit", REPORT),
        ]
    )
