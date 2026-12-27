"""How `devflow4qt test` ends: its status, its last line and the command in it."""

import re
import subprocess
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Final

import pytest

from devflow4qt import ctest
from devflow4qt.programs import Program
from devflow4qt.testing_result import chosen_passed
from tests.support import (
    NOTED_TESTS,
    STEP,
    Result,
    cmake_lines,
    ctest_lines,
    end,
    ran,
    run_as_user,
    write_project,
)

type Tool = Callable[..., Result]

MARK: Final = "devflow4qt: "
IN_DEV: Final = "in build/dev (Debug) without Qt 6"
CTEST_FAILED: Final = f"{MARK}CTest itself has failed {IN_DEV}: "
REPORT: Final = "Testing/Temporary/devflow4qt.xml"
CHECK_PROGRAM: Final = (
    "check the command of the test, and whether the default target builds the program "
    "(EXCLUDE_FROM_ALL keeps it out)"
)

# `ends(NAME STATUS [PROPERTY VALUE]...)`: a test that ends with this status, and is
# skipped with 77.
ENDS: Final = """\
enable_testing()
function(ends name status)
    add_test(NAME "${name}" COMMAND sh -c "exit ${status}")
    set_tests_properties("${name}" PROPERTIES SKIP_RETURN_CODE 77 ${ARGN})
endfunction()
"""
# Tests that end in every way; `waits` needs the fixture that `start` sets up.
MIXED: Final = f"""{ENDS}\
ends(good 0)
ends(bad 1 LABELS red)
ends(worse 1 LABELS red)
ends(skips 77)
ends(off 0 DISABLED TRUE)
ends(start 0 FIXTURES_SETUP server)
ends(waits 77 FIXTURES_REQUIRED server)
add_test(NAME lost COMMAND nowhere-1)
add_test(NAME gone COMMAND nowhere-1)
add_test(NAME away COMMAND nowhere-2)
ends("two\nlines" 1 LABELS odd)
ends("tab\tin" 1 LABELS odd)
"""


@pytest.fixture(scope="module")
def mixed(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The project `MIXED`, whose build folder the runs share, one after the other."""
    return write_project(tmp_path_factory.mktemp("mixed") / "demo", MIXED)


@pytest.mark.parametrize(
    ("words", "status", "last"),
    [
        pytest.param(["good"], 0, f"1 test passed {IN_DEV}", id="passed"),
        pytest.param(
            ["good", "start", "skips", "off"],
            0,
            f"2 tests passed, 1 skipped, 1 switched off {IN_DEV}",
            id="some have not run",
        ),
        pytest.param(
            ["bad", "good"],
            1,
            f"1 test failed, 1 passed {IN_DEV}; correct it and run it again: "
            "devflow4qt test bad",
            id="one failure",
        ),
        pytest.param(
            ["worse", "off", "bad", "skips", "good", "bad"],
            1,
            f"2 tests failed, 1 passed, 1 skipped, 1 switched off {IN_DEV}; "
            "correct them and run them again: devflow4qt test bad worse",
            id="failures in the order of the list",
        ),
        pytest.param(
            ["-DX=1", "-j", "2", "--verbose", "-L", "red"],
            1,
            f"2 tests failed {IN_DEV}; correct them and run them again: "
            "devflow4qt test -DX=1 --jobs 2 --verbose bad worse",
            id="other options",
        ),
        pytest.param(
            ["skips"],
            1,
            f"no chosen test has passed {IN_DEV}: 1 skipped; "
            "run the command with --verbose to see why a test is skipped: devflow4qt test --verbose skips",
            id="only skipped",
        ),
        pytest.param(
            ["skips", "--verbose"],
            1,
            f"no chosen test has passed {IN_DEV}: 1 skipped; "
            "see above why a test is skipped",
            id="only skipped, with its output",
        ),
        pytest.param(
            ["off"],
            1,
            f"no chosen test has passed {IN_DEV}: 1 switched off; "
            "remove the property DISABLED of a test to run it",
            id="only switched off",
        ),
        pytest.param(
            ["off", "waits"],
            1,
            f"no chosen test has passed {IN_DEV}: 1 skipped, 1 switched off, "
            "1 fixture passed; "
            "run the command with --verbose to see why a test is skipped: devflow4qt test --verbose off waits",
            id="only a fixture has passed",
        ),
        pytest.param(
            ["lost", "good"],
            1,
            f"1 test failed, 1 passed {IN_DEV}; CTest has not found the program "
            f"nowhere-1: {CHECK_PROGRAM}; correct it and run it again: "
            "devflow4qt test lost",
            id="one program",
        ),
        pytest.param(
            ["bad", "lost", "gone", "away"],
            1,
            f"4 tests failed {IN_DEV}; CTest has not found the program "
            f"nowhere-1 and 1 more: {CHECK_PROGRAM}; correct them and run them again: "
            "devflow4qt test bad lost gone away",
            id="two programs of three tests",
        ),
        pytest.param(
            ["-L", "odd"],
            1,
            f"2 tests failed {IN_DEV}; correct them and run the command again: "
            "devflow4qt test --label odd",
            id="names that cannot stand in one line",
        ),
        pytest.param(
            ["tab\tin"],
            1,
            f"1 test failed {IN_DEV}; correct it and run the command again",
            id="given name that cannot stand in one line",
        ),
    ],
)
def test_the_end_of_a_run(
    words: list[str], status: int, last: str, mixed: Path, tool: Tool
) -> None:
    assert end(tool("test", *words, cwd=mixed)) == (status, MARK + last)


def test_only_switched_off_tests_for_a_strict_ctest(mixed: Path, tool: Tool) -> None:
    """CTest itself fails then, but the reason is that all tests are switched off."""
    env = {"CTEST_NO_TESTS_ACTION": "error"}
    result = tool("test", "off", cwd=mixed, env=env)
    assert end(result) == (
        1,
        f"{MARK}no chosen test has passed {IN_DEV}: 1 switched off; "
        "remove the property DISABLED of a test to run it",
    )


# The scenarios.


@pytest.mark.scenario("test", "All pass")
def test_all_pass(tool: Tool, tmp_path: Path) -> None:
    body = f"{ENDS}ends(io 0)\nends(net 0)\nends(gui 77)\nends(old 1 DISABLED TRUE)\n"
    result = tool("test", cwd=write_project(tmp_path / "demo", body))
    assert end(result) == (
        0,
        f"{MARK}2 tests passed, 1 skipped, 1 switched off {IN_DEV}",
    )


@pytest.mark.scenario("test", "Different failures")
def test_different_failures(tool: Tool, tmp_path: Path) -> None:
    body = f"""{ENDS}\
ends(good 0)
ends(bad 1)
add_test(NAME crash COMMAND sh -c "kill -SEGV $$")
add_test(NAME late COMMAND sleep 60)
set_tests_properties(late PROPERTIES TIMEOUT 0.2)
ends(start 1 FIXTURES_SETUP server)
ends(needs 0 FIXTURES_REQUIRED server)
"""
    result = tool("test", cwd=write_project(tmp_path / "demo", body))
    assert end(result) == (
        1,
        f"{MARK}5 tests failed, 1 passed {IN_DEV}; correct them and run them again: "
        "devflow4qt test bad crash late start needs",
    )
    said = re.findall(r"Test +#\d: (\w+) \.+\*\*\*(.*?) +\d", result.out)
    assert dict(said) == {
        "bad": "Failed",
        "crash": "Exception: SegFault",
        "late": "Timeout",
        "start": "Failed",
        "needs": "Not Run",
    }


@pytest.mark.scenario("test", "Nothing has passed")
def test_nothing_has_passed(tool: Tool, tmp_path: Path) -> None:
    body = f"""{ENDS}\
ends(start-server 0 FIXTURES_SETUP server)
ends(io 77 FIXTURES_REQUIRED server)
"""
    result = tool("test", "io", cwd=write_project(tmp_path / "demo", body))
    assert "100% tests passed" in result.out
    assert end(result) == (
        1,
        f"{MARK}no chosen test has passed {IN_DEV}: 1 skipped, 1 fixture passed; "
        "run the command with --verbose to see why a test is skipped: devflow4qt test --verbose io",
    )


# A file that CTest includes. Reading it notes that somebody has asked, so the run can
# get something else than the question before it.
INCLUDED: Final = """\
enable_testing()
file(WRITE ${CMAKE_BINARY_DIR}/more.cmake "
add_test(io true)
if(NOT EXISTS \\"${CMAKE_BINARY_DIR}/asked\\")
    file(TOUCH \\"${CMAKE_BINARY_DIR}/asked\\")
    @FIRST@
else()
    @THEN@
endif()
")
set_property(DIRECTORY PROPERTY TEST_INCLUDE_FILES ${CMAKE_BINARY_DIR}/more.cmake)
"""


def included(folder: Path, first: str = "", then: str = "") -> Path:
    """Write a project with the test `io` and with more code of CMake for CTest.

    Args:
        folder: The folder of the project.
        first: What the question reads.
        then: What the run reads.
    """
    body = INCLUDED.replace("@FIRST@", first).replace("@THEN@", then)
    return write_project(folder, body)


@pytest.mark.parametrize(
    ("first", "last"),
    [
        (
            True,
            f"{MARK}CTest has failed to list the tests; "
            "the command above shows what it says",
        ),
        (
            False,
            f"{CTEST_FAILED}cannot read the report of CTest @REPORT@: No such file or "
            "directory; run the command again when what is reported above is corrected",
        ),
    ],
    ids=["for the question", "for the run"],
)
@pytest.mark.scenario("test", "Error of CTest")
def test_an_error_of_ctest(first: bool, last: str, tool: Tool, tmp_path: Path) -> None:
    error = "no_such_command()"
    project = included(tmp_path / "demo", error if first else "", error)
    result = tool("test", cwd=project)
    report = project / "build/dev" / REPORT
    assert end(result) == (1, last.replace("@REPORT@", str(report)))
    assert 'Unknown CMake command "no_such_command".' in result.err


@pytest.mark.scenario("test", "Two failures")
def test_two_failures(tool: Tool, programs_home: Path, tmp_path: Path) -> None:
    """The cleanup of the fixture is one of them; both pass as soon as `fixed` is there."""
    body = f"""{NOTED_TESTS}{STEP}\
noted_test(start FIXTURES_SETUP server)
function(until_fixed name)
    add_test(NAME ${{name}} COMMAND sh -c "echo ${{name}} >>ran; test -e fixed")
    set_tests_properties(${{name}} PROPERTIES ${{ARGN}})
endfunction()
until_fixed(io LABELS quick FIXTURES_REQUIRED server)
noted_test(net LABELS quick)
until_fixed(stop FIXTURES_CLEANUP server)
noted_test(gui LABELS quick)
"""
    project = write_project(tmp_path / "demo", body)
    folder = project / "build/dev"
    result = tool("test", "--label", "quick", cwd=project)
    assert ran(folder) == ["gui", "io", "net", "start", "stop"]
    line = "devflow4qt test io stop"
    assert end(result) == (
        1,
        f"{MARK}2 tests failed, 3 passed {IN_DEV}; "
        f"correct them and run them again: {line}",
    )
    (folder / "fixed").touch()
    (folder / "built").unlink()
    run_as_user(line, project, programs_home)
    assert ran(folder) == ["io", "start", "stop"]
    assert (folder / "built").exists()


@pytest.mark.scenario("test", "Many failures")
def test_many_failures(tool: Tool, tmp_path: Path) -> None:
    tests = "".join(f"add_test(case{number:04} false)\n" for number in range(3000))
    project = write_project(tmp_path / "demo", f"enable_testing()\n{tests}")
    result = tool("test", "-j", "4", cwd=project)
    assert end(result) == (
        1,
        f"{MARK}3000 tests failed {IN_DEV}; "
        "correct them and run the command again: devflow4qt test --jobs 4",
    )


@pytest.mark.scenario("test", "Program that the build does not make")
def test_a_program_that_the_build_does_not_make(tool: Tool, tmp_path: Path) -> None:
    body = """\
enable_testing()
add_executable(check EXCLUDE_FROM_ALL check.c)
add_test(NAME answer COMMAND check)
"""
    project = write_project(
        tmp_path / "demo",
        body,
        languages="C",
        files={"check.c": "int main(void) { return 0; }\n"},
    )
    assert end(tool("test", cwd=project)) == (
        1,
        f"{MARK}1 test failed {IN_DEV}; CTest has not found the program "
        f"{project}/build/dev/check: {CHECK_PROGRAM}; "
        "correct it and run it again: devflow4qt test answer",
    )


def test_an_old_program_outside_of_the_default_target(
    tool: Tool, programs: dict[str, Program], tmp_path: Path
) -> None:
    """Nobody builds it again, so the help must not say that no old program is tested."""
    body = """\
enable_testing()
add_executable(check EXCLUDE_FROM_ALL check.c)
add_test(NAME answer COMMAND check)
"""
    source = "int main(void) { return 0; }\n"
    project = write_project(
        tmp_path / "demo", body, languages="C", files={"check.c": source}
    )
    assert tool("test", cwd=project).status == 1  # the program is not there yet
    subprocess.run(
        [programs["cmake"].path, "--build", "build/dev", "--target", "check"],
        cwd=project,
        capture_output=True,
        check=True,
    )
    (project / "check.c").write_text(source.replace("0", "1"), encoding="utf-8")
    assert end(tool("test", cwd=project)) == (0, f"{MARK}1 test passed {IN_DEV}")
    said = " ".join(tool("test", "--help", cwd=project).out.split())
    assert (
        "It configures the project and builds its default target first, in the folder"
    ) in said
    assert (
        "A test of a program outside of this target (EXCLUDE_FROM_ALL), or of an "
        "installation, runs what is there, which can be old."
    ) in said


# Names in the offered command.


def test_at_most_ten_names(tool: Tool, tmp_path: Path) -> None:
    body = f"""{ENDS}\
foreach(number RANGE 10 19)
    ends(case${{number}} 1 LABELS ten)
endforeach()
ends(eleventh 1)
"""
    project = write_project(tmp_path / "demo", body)
    names = " ".join(f"case{number}" for number in range(10, 20))
    assert end(tool("test", "-L", "ten", cwd=project)) == (
        1,
        f"{MARK}10 tests failed {IN_DEV}; "
        f"correct them and run them again: devflow4qt test {names}",
    )
    assert end(tool("test", cwd=project)) == (
        1,
        f"{MARK}11 tests failed {IN_DEV}; "
        "correct them and run the command again: devflow4qt test",
    )


@pytest.mark.parametrize(("length", "offered"), [(6665, True), (6666, False)])
def test_the_offered_names_are_not_too_many_for_ctest(
    length: int, offered: bool, tool: Tool, tmp_path: Path
) -> None:
    """A dot costs 9 of the 60 000 that CTest takes in one expression."""
    name = "." * length
    body = f"enable_testing()\nadd_test(NAME {name} COMMAND false)\n"
    project = write_project(tmp_path / "demo", body)
    again = f"it again: devflow4qt test {name}"
    if not offered:
        again = "the command again: devflow4qt test"
    assert end(tool("test", cwd=project)) == (
        1,
        f"{MARK}1 test failed {IN_DEV}; correct it and run {again}",
    )


def test_twelve_failures_with_six_names(tool: Tool, tmp_path: Path) -> None:
    """The failed tests count, not their names."""
    six = "foreach(number RANGE 1 6)\n    ends(case${number} 1)\nendforeach()\n"
    body = f"{ENDS}{six}add_subdirectory(more)\n"
    project = write_project(tmp_path / "demo", body, files={"more/CMakeLists.txt": six})
    assert end(tool("test", cwd=project)) == (
        1,
        f"{MARK}12 tests failed {IN_DEV}; "
        "correct them and run the command again: devflow4qt test",
    )


@pytest.mark.parametrize("name", ["Parser/Numbers.reads(1+1) $x", "-x"])
def test_the_offered_command_with_an_unusual_name(
    name: str, tool: Tool, programs_home: Path, tmp_path: Path
) -> None:
    body = f"""{NOTED_TESTS}\
noted_test(io)
add_test(NAME [==[{name}]==] COMMAND sh -c "echo unusual >>ran; test -e fixed")
"""
    project = write_project(tmp_path / "demo", body)
    folder = project / "build/dev"
    result = tool("test", cwd=project)
    start = f"{MARK}1 test failed, 1 passed {IN_DEV}; correct it and run it again: "
    assert result.last.startswith(start)
    assert ran(folder) == ["io", "unusual"]
    (folder / "fixed").touch()
    run_as_user(result.last.removeprefix(start), project, programs_home)
    assert ran(folder) == ["unusual"]


def test_a_failed_test_that_was_not_in_the_list(tool: Tool, tmp_path: Path) -> None:
    """Nobody can name it then, so the whole run is offered."""
    project = included(tmp_path / "demo", then="add_test(new false)")
    assert end(tool("test", cwd=project)) == (
        1,
        f"{MARK}1 test failed, 1 passed {IN_DEV}; "
        "correct it and run the command again: devflow4qt test",
    )


# Two tests with one name. CTest gives what a file sets for a name to all tests of this
# name that it has read so far, so the first `io` has both labels.

TWINS: Final = {
    "CMakeLists.txt": "cmake_minimum_required(VERSION 3.21)\n"
    f"project(demo LANGUAGES NONE)\n{ENDS}"
    "add_subdirectory(one)\nadd_subdirectory(two)\n",
    "one/CMakeLists.txt": "ends(io 77 LABELS quick)\nends(same 1)\n",
    "two/CMakeLists.txt": "ends(io 0 LABELS slow)\nends(same 1)\n",
}


@pytest.mark.parametrize(
    ("words", "status", "last"),
    [
        (["io"], 0, f"1 test passed, 1 skipped {IN_DEV}"),
        (["-L", "slow"], 0, f"1 test passed, 1 skipped {IN_DEV}"),
        (
            ["-L", "quick"],
            1,
            f"no chosen test has passed {IN_DEV}: 1 skipped; "
            "run the command with --verbose to see why a test is skipped: devflow4qt test --verbose --label quick",
        ),
        (
            ["same"],
            1,
            f"2 tests failed {IN_DEV}; correct them and run them again: "
            "devflow4qt test same",
        ),
    ],
)
def test_two_tests_of_one_name(
    words: list[str], status: int, last: str, tool: Tool, tmp_path: Path
) -> None:
    project = write_project(tmp_path / "demo", files=TWINS)
    assert end(tool("test", *words, cwd=project)) == (status, MARK + last)


@pytest.mark.parametrize(
    ("results", "chosen", "passed"),
    [
        pytest.param(["io+", "net+"], ["io", "net"], 2, id="all"),
        pytest.param(["io+", "net-"], ["io", "net"], 1, id="one"),
        pytest.param(["start+", "io-"], ["io"], 0, id="only a fixture"),
        pytest.param(["io+", "io-"], ["io"], 0, id="perhaps the fixture"),
        pytest.param(["io+", "io+"], ["io"], 1, id="also the fixture"),
        pytest.param(["io+", "io+", "io-"], ["io"], 0, id="perhaps two fixtures"),
        pytest.param(["io+", "io+", "io-"], ["io", "io"], 1, id="one of two"),
        pytest.param(["io-", "io-", "net+"], ["io", "net"], 1, id="another name"),
        pytest.param(["a b+"], ["a\tb"], 1, id="tab"),
        pytest.param([], ["io"], 0, id="no result"),
    ],
)
def test_the_chosen_tests_that_have_passed(
    results: Sequence[str], chosen: Sequence[str], passed: int
) -> None:
    """A fixture that CTest has added can have the name of a chosen test.

    CTest 4.4.5 does not add such a one, so no run can show it.

    Args:
        results: Each name in the report, with `+` when the test has passed.
        chosen: The names of the chosen tests.
        passed: How many of them have passed for certain.
    """
    outcomes = {"+": ctest.Outcome.PASSED, "-": ctest.Outcome.SKIPPED}
    entries = [ctest.Entry(text[:-1], outcomes[text[-1]], "", "") for text in results]
    tests = [
        ctest.Test(number, name, (), {}) for number, name in enumerate(chosen, start=1)
    ]
    assert chosen_passed(entries, tests) == passed


# CTest itself.


@pytest.mark.parametrize(
    ("script", "problem"),
    [
        pytest.param(
            f"rm {REPORT}",
            "cannot read the report of CTest @REPORT@: No such file or directory; "
            "run the command again",
            id="gone",
        ),
        pytest.param(
            f"head -n -1 {REPORT} >cut && mv cut {REPORT}",
            "cannot read the report of CTest @REPORT@: it is not the report that CTest "
            "writes (no element found: line N, column 0); run the command again",
            id="cut off",
        ),
        pytest.param(
            "exit 3",
            "it has ended with status 8, although no test has failed; "
            "correct what is reported above and run the command again",
            id="error after the tests",
        ),
    ],
)
def test_ctest_itself_fails(
    script: str, problem: str, tool: Tool, tmp_path: Path
) -> None:
    """The test has passed; then CTest runs a script of the project."""
    body = f"""{ENDS}\
ends(io 0)
file(WRITE ${{CMAKE_BINARY_DIR}}/CTestCustom.cmake
    "set(CTEST_CUSTOM_POST_TEST \\"sh ${{CMAKE_SOURCE_DIR}}/after.sh\\")\\n")
"""
    project = write_project(tmp_path / "demo", body, files={"after.sh": script})
    result = tool("test", cwd=project)
    assert "100% tests passed" in result.out
    report = str(project / "build/dev" / REPORT)
    last = re.sub(r"line \d+", "line N", result.last)
    assert (result.status, last) == (
        1,
        CTEST_FAILED + problem.replace("@REPORT@", report),
    )
    assert len(ctest_lines(result.err)) == 1


@pytest.mark.parametrize(
    ("more", "tests"),
    [("add_test(net true)", "'net'"), ("add_test(net true)\nadd_test(gui true)", "")],
)
def test_chosen_tests_without_a_result(
    more: str, tests: str, tool: Tool, tmp_path: Path
) -> None:
    project = included(tmp_path / "demo", first=more)
    result = tool("test", cwd=project)
    assert "100% tests passed" in result.out
    assert end(result) == (
        1,
        f"{CTEST_FAILED}it has no result for {tests or "'net' and 1 more"}; "
        "run the command again, and make sure that CTest finds the same tests every "
        "time",
    )


def test_a_failure_wins_over_a_test_without_a_result(
    tool: Tool, tmp_path: Path
) -> None:
    project = included(tmp_path / "demo", "add_test(net true)", "add_test(gui false)")
    result = tool("test", cwd=project)
    assert cmake_lines(result.err)
    assert result.last.startswith(f"{MARK}1 test failed, 1 passed {IN_DEV}; ")
