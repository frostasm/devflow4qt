"""The lines of CTest: which are left out, and which tests are running."""

import os
import subprocess
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Final

import pytest

from devflow4qt.programs import Program
from devflow4qt.progress import Progress
from tests.support import configure, write_project

# What CTest 4.4.5 has printed for `ctest -j3 -R '^(slow|bad|io|net)$'`: `start` is a
# fixture that it has added, and two tests have the name `io`. The failed one tells that
# it has started a CTest itself.
RUN: Final = """\
Test project /demo/build
    Start 4: start
    Start 2: slow
1/6 Test #4: start ............................   Passed    0.00 sec
    Start 5: io
    Start 3: bad
2/6 Test #5: io ...............................   Passed    0.00 sec
    Start 6: io
3/6 Test #3: bad ..............................***Failed    0.00 sec
    Start 1: inner
1/1 Test #1: inner ............................   Passed    0.01 sec

    Start 7: net
4/6 Test #6: io ...............................***Skipped   0.00 sec
5/6 Test #7: net ..............................   Passed   12.25 sec
6/6 Test #2: slow .............................   Passed 1200.50 sec

83% tests passed, 1 tests failed out of 6
"""
TESTS: Final = {1: "late", 2: "slow", 3: "bad", 4: "start", 5: "io", 6: "io", 7: "net"}
LEFT: Final = """\
Test project /demo/build
3/6 Test #3: bad ..............................***Failed    0.00 sec
    Start 1: inner
1/1 Test #1: inner ............................   Passed    0.01 sec

4/6 Test #6: io ...............................***Skipped   0.00 sec

83% tests passed, 1 tests failed out of 6
"""

# A few tests of a project whose lines have a form of their own.
NAMES: Final = (
    *("spaces in it", " around ", "dots...", "dots ...", "tab\tin", "\u00fc" * 9),
    *("x ....   Passed    0.01 sec", "long-" * 60),
)
FORMS: Final = """\
enable_testing()
add_test(NAME good COMMAND ${CMAKE_COMMAND} -E true)
add_test(NAME failed COMMAND sh -c "printf 'why it has failed'; exit 3")
add_test(NAME skipped COMMAND sh -c "exit 77")
add_test(NAME crashed COMMAND sh -c "kill -SEGV $$")
add_test(NAME late COMMAND sleep 60)
add_test(NAME missing COMMAND nowhere-prog)
add_test(NAME disabled COMMAND nowhere-prog)
add_test(NAME setup COMMAND sh -c "exit 1")
add_test(NAME needs COMMAND ${CMAKE_COMMAND} -E true)
add_test(NAME expected COMMAND sh -c "exit 1")
add_test(NAME regex COMMAND ${CMAKE_COMMAND} -E echo abc)
add_test(NAME "two
lines" COMMAND ${CMAKE_COMMAND} -E true)
set_tests_properties(skipped PROPERTIES SKIP_RETURN_CODE 77)
set_tests_properties(late PROPERTIES TIMEOUT 0.2)
set_tests_properties(disabled PROPERTIES DISABLED ON)
set_tests_properties(setup PROPERTIES FIXTURES_SETUP fixture)
set_tests_properties(needs PROPERTIES FIXTURES_REQUIRED fixture)
set_tests_properties(expected PROPERTIES WILL_FAIL ON)
set_tests_properties(regex PROPERTIES PASS_REGULAR_EXPRESSION xyz)
"""
# The tests in `FORMS`, in their order; two of them pass.
OF_FORMS: Final = (
    *("good", "failed", "skipped", "crashed", "late", "missing", "disabled"),
    *("setup", "needs", "expected", "regex", "two\nlines"),
)


def left(progress: Progress, lines: Iterable[str]) -> list[str]:
    """Return the lines that are printed."""
    return [line for line in lines if progress(line)]


def begun() -> Progress:
    """Return what knows a run in which `late` has passed, and `slow` and `io` run."""
    progress = Progress({1: "late", 2: "slow", 3: "bad", 4: "io", 5: "x" * 5})
    lines = [
        "    Start 1: late",
        "    Start 2: slow",
        "    Start 4: io",
        "1/4 Test #1: late .......   Passed    0.00 sec",
    ]
    assert left(progress, lines) == []
    return progress


def test_the_lines_about_a_success_are_left_out() -> None:
    progress = Progress(TESTS)
    assert left(progress, RUN.splitlines()) == LEFT.splitlines()
    assert progress.running == []


def test_running_tests_in_the_order_of_their_start() -> None:
    progress = Progress(TESTS)
    running = []
    for line in RUN.splitlines():
        progress(line)
        running.append(progress.running)
    assert running == [
        [],
        ["start"],
        ["start", "slow"],
        ["slow"],
        ["slow", "io"],
        ["slow", "io", "bad"],
        ["slow", "bad"],
        ["slow", "bad", "io"],
        *[["slow", "io"]] * 4,  # also while the output of `bad` comes
        ["slow", "io", "net"],
        ["slow", "net"],
        ["slow"],
        *[[]] * 3,
    ]


@pytest.mark.parametrize(
    "line",
    [
        "    Start 1: late",  # has ended
        "    Start 2: slow",  # has started
        "    Start 3: slow",
        "    Start 3: b",
        "    Start 3: bad ",
        "    Start 3: bad\r",
        "    Start 6: bad",
        "    Start 0: bad",
        f"    Start {'3' * 5000}: bad",
        "a   Start 3: bad",
        "Start",
        "3/4 Test #2: slow ...   Passed    0.00 sec",
        "1/4 Test #2: slow ...   Passed    0.00 sec",
        "2/5 Test #2: slow ...   Passed    0.00 sec",
        "2/3 Test #2: slow ...   Passed    0.00 sec",
        "2/4 Test #1: late ...   Passed    0.00 sec",  # has ended
        "2/4 Test #3: bad ...   Passed    0.00 sec",  # has not started
        "2/4 Test #6: slow ...   Passed    0.00 sec",
        "2/4 Test #4: slow ...   Passed    0.00 sec",
        "2/4 Test #2: slo ...   Passed    0.00 sec",
        "2/4 Test #2: slower ...   Passed    0.00 sec",
        "2/4 Test #2: slow",
        "2/4 Test #2:  ...***Failed    0.00 sec",
        "2/4 Test #2: slow ...",
        "2/4 Test #2: slow ...   Passed",
        "2/4 Test #2: slow ...   Passed    0.00 sec and more",
        "2/4 Test #2: slow . .   Passed    0.00 sec",
        "a 2/4 Test #2: slow ...   Passed    0.00 sec",
        f"{'2' * 5000}/4 Test #2: slow ...   Passed    0.00 sec",
        "3/4 Test #2: slow ...***Failed    0.00 sec",
        "2/5 Test #2: slow ...***Failed    0.00 sec",
        "2/4 Test #2: slower ...***Failed    0.00 sec",
        "2/4 Test #3: bad ...***Failed    0.00 sec",
        "",
        "\ufffd",
    ],
    ids=lambda line: line[:60],
)
def test_a_line_that_is_from_a_test_stays_and_changes_nothing(line: str) -> None:
    progress = begun()
    assert progress(line)
    assert progress.running == ["slow", "io"]
    genuine = [
        "2/4 Test #4: io .........   Passed    0.00 sec",
        "    Start 3: bad",
        "3/4 Test #2: slow .......   Passed    0.00 sec",
    ]
    assert left(progress, genuine) == []
    assert progress.running == ["bad"]


@pytest.mark.parametrize(
    "status",
    [
        "   Passed    0.00 sec",
        "***Not Run (Disabled)   0.00 sec",
        "***Skipped   0.00 sec",
    ],
)
def test_the_first_result_says_the_total(status: str) -> None:
    progress = Progress({1: "a", 2: "b", 3: "c"})
    begin = ["    Start 1: a", "    Start 2: b", "    Start 3: c"]
    # The first result has the number 1.
    wrong = "2/2 Test #1: a ...   Passed    0.00 sec"
    assert left(progress, [*begin, wrong]) == [wrong]
    first = f"1/9 Test #2: b ...{status}"
    assert progress(first) is not status.startswith(" ")
    assert progress.running == ["a", "c"]
    results = [
        "2/3 Test #1: a ...   Passed    0.00 sec",
        "2/9 Test #1: a ...   Passed    0.00 sec",
        "3/9 Test #3: c ...   Passed    0.00 sec",
    ]
    assert left(progress, results) == [results[0]]
    assert progress.running == []


@pytest.mark.parametrize(
    "result",
    [
        "***Failed    0.01 sec",
        "   Passed    0.01 sec",
    ],
    ids=["failed", "passed"],
)
def test_no_test_starts_when_all_have_started(result: str) -> None:
    """A failed test can print the lines of a CTest of its own."""
    progress = Progress({1: "outer", 2: "inner"})
    progress("    Start 1: outer")
    progress(f"1/1 Test #1: outer ....{result}")
    lines = ["    Start 2: inner", "2/1 Test #2: inner ....   Passed    0.01 sec"]
    assert left(progress, lines) == lines
    assert progress.running == []


def test_those_that_run_count_like_those_that_have_ended() -> None:
    progress = Progress({1: "a", 2: "b", 3: "c"})
    begin = [
        "    Start 1: a",
        "    Start 2: b",
        "1/2 Test #1: a ...   Passed    0.00 sec",
    ]
    assert left(progress, begin) == []
    assert progress("    Start 3: c")
    assert progress.running == ["b"]


def test_no_result_has_a_count_above_the_total() -> None:
    progress = Progress({1: "a", 2: "b"})
    begin = [
        "    Start 1: a",
        "    Start 2: b",
        "1/1 Test #1: a ...   Passed    0.00 sec",
    ]
    assert left(progress, begin) == []
    assert progress("2/1 Test #2: b ...   Passed    0.00 sec")
    assert progress.running == ["b"]


@pytest.mark.parametrize(
    "status",
    [
        "***Failed    0.00 sec",
        "***Failed  Required regular expression not found. Regex=[xyz",
        "***Not Run   0.00 sec",
        "***Not Run (Disabled)   0.00 sec",
        "***Skipped   0.00 sec",
        "***Timeout   0.21 sec",
        "***Exception: SegFault  0.00 sec",
    ],
)
def test_a_test_that_has_not_passed(status: str) -> None:
    progress = begun()
    line = f"2/4 Test #2: slow ...{status}"
    assert left(progress, [line]) == [line]
    assert progress.running == ["io"]
    assert not progress("3/4 Test #4: io ...   Passed    0.00 sec")


@pytest.mark.parametrize("name", NAMES)
def test_an_unusual_name(name: str) -> None:
    progress = Progress({12: name})
    assert not progress(f"          Start  12: {name}")
    assert progress.running == [name]
    assert not progress(f"  1/120 Test  #12: {name} ...   Passed    0.01 sec")
    assert progress.running == []


def ctest_lines(
    programs: Mapping[str, Program], project: Path, *options: str
) -> list[str]:
    """Configure a project, run its tests, and return the lines of CTest."""
    assert configure(programs, project).returncode == 0
    ctest = programs["cmake"].path.with_name("ctest")
    result = subprocess.run(
        [ctest, "--test-dir", project / "build", "--output-on-failure", *options],
        env={"PATH": os.environ["PATH"]},  # without what changes the number of jobs
        stdout=subprocess.PIPE,
        encoding="utf-8",
        check=False,
    )
    return result.stdout.split("\n")


def test_every_form_of_the_real_ctest(
    programs: Mapping[str, Program], tmp_path: Path
) -> None:
    lines = ctest_lines(programs, write_project(tmp_path / "demo", FORMS))
    progress = Progress(dict(enumerate(OF_FORMS, start=1)))
    shown = left(progress, lines)
    assert progress.running == []
    # Of a name with two lines everything stays.
    starts = [line for line in shown if line.lstrip().startswith("Start ")]
    assert starts == ["      Start 12: two"]
    results = [line.partition(": ")[2] for line in shown if "/12 Test" in line]
    assert [result.partition(" ")[0] for result in results] == [
        *("failed", "skipped", "crashed", "late", "missing", "disabled"),
        *("setup", "needs", "regex", "two"),
    ]
    assert "why it has failed" in shown


def test_many_and_unusual_names_of_the_real_ctest(
    programs: Mapping[str, Program], tmp_path: Path
) -> None:
    names = [*NAMES, *(f"n{number}" for number in range(100))]
    # The fixture has the longest name of all, and is not among the chosen ones.
    names.append("fixture-" * 50)
    body = "enable_testing()\n" + "".join(
        f"add_test(NAME [==[{name}]==] COMMAND ${{CMAKE_COMMAND}} -E true)\n"
        for name in names
    )
    body += f"set_tests_properties({names[-1]} PROPERTIES FIXTURES_SETUP f)\n"
    body += "set_tests_properties(n1 PROPERTIES FIXTURES_REQUIRED f)\n"
    project = write_project(tmp_path / "demo", body)
    options = ("-j", "2", "-R", "^[^f]")
    lines = ctest_lines(programs, project, *options)
    progress = Progress(dict(enumerate(names, start=1)))
    shown = left(progress, lines)
    assert progress.running == []
    assert len(lines) - len(shown) == 2 * len(names)
    assert not any("Start" in line or "Passed" in line for line in shown)
