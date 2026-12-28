"""What `check` says about its steps: a line for each, the last line, the exit status and
the command that runs again what has not passed."""

from collections.abc import Sequence
from dataclasses import replace
from pathlib import Path
from typing import Final, NamedTuple

import pytest

from devflow4qt.check_result import (
    Outcome,
    State,
    Step,
    finish,
    line_of,
    outcome_of,
)
from devflow4qt.output import Status, ToolError
from devflow4qt.suggest import Arguments

PASSED: Final = State.PASSED
FAILED: Final = State.FAILED
MISSING: Final = State.MISSING
NOT_RUN: Final = State.NOT_RUN
LEFT_OUT: Final = State.LEFT_OUT

FORMAT: Final = Step.FORMAT
BUILD: Final = Step.BUILD
TEST: Final = Step.TEST
ASAN: Final = Step.ASAN
TIDY: Final = Step.CLANG_TIDY

NOT_FORMATTED: Final = "src/a.cpp is not formatted; format it with: devflow4qt format"
BUILD_FAILED: Final = "the build with CMake failed; correct what is reported above"
NO_COMPILER: Final = "there is no C++ compiler; install one with: sudo apt install g++"
TEST_FAILED: Final = "1 of 3 tests failed: net"
NO_GIT: Final = "git is not there; install git"
NO_ANSWER: Final = "git cannot read the repository; see its message above"
NO_QT: Final = "CMake has found no Qt6 6.9 for build/check/strict-gcc"
FINDINGS: Final = "2 findings of bugprone-use-after-move"
CHANGED_STATE: Final = (
    "the result is not for one state of the project, because src/a.cpp changed during "
    "the run"
)


class Case(NamedTuple):
    """A run of `check`: the named steps, the outcome of each step, and what it ends with.

    Attributes:
        states: The steps of the run, each with its state and, when it has not passed,
            its text.
        status: None for a success, whose answer the last line is.
        last: The whole last line, without its mark.
    """

    named: tuple[Step, ...]
    states: Sequence[tuple[Step, State, str]]
    status: Status | None
    last: str
    changed: str = ""
    given: Arguments = Arguments("check")


def passed(*steps: Step) -> list[tuple[Step, State, str]]:
    return [(step, PASSED, "") for step in steps]


def left_out(step: Step) -> tuple[Step, State, str]:
    return (step, LEFT_OUT, "no settings")


def not_run(*steps: Step) -> list[tuple[Step, State, str]]:
    return [(step, NOT_RUN, "build has failed") for step in steps]


def named(*steps: Step) -> Arguments:
    return Arguments("check", names=tuple(step.value for step in steps))


CASES: Final = {
    "all passed": Case(
        (), passed(FORMAT, BUILD, TEST, ASAN, TIDY), None, "5 steps passed"
    ),
    "one left out": Case(
        (),
        [*passed(FORMAT, BUILD, TEST, ASAN), left_out(TIDY)],
        None,
        "4 steps passed; clang-tidy was left out",
    ),
    "two left out": Case(
        (),
        [left_out(FORMAT), *passed(BUILD, TEST, ASAN), left_out(TIDY)],
        None,
        "3 steps passed; format and clang-tidy were left out",
    ),
    "one named step": Case(
        (FORMAT,),
        passed(FORMAT),
        None,
        "1 step passed; only format was checked",
        given=named(FORMAT),
    ),
    "named step with what it needs": Case(
        (TEST,),
        passed(BUILD, TEST),
        None,
        "2 steps passed; only build and test were checked",
        given=named(TEST),
    ),
    "all steps named": Case(
        (FORMAT, BUILD, TEST, ASAN, TIDY),
        passed(FORMAT, BUILD, TEST, ASAN, TIDY),
        None,
        "5 steps passed",
        given=named(FORMAT, BUILD, TEST, ASAN, TIDY),
    ),
    "success while files change": Case(
        (),
        passed(FORMAT, BUILD, TEST, ASAN, TIDY),
        None,
        f"5 steps passed; {CHANGED_STATE}",
        changed="src/a.cpp",
    ),
    "one failure": Case(
        (),
        [*passed(FORMAT, BUILD), (TEST, FAILED, TEST_FAILED), *passed(ASAN, TIDY)],
        Status.FAILED,
        f"test failed; 4 steps passed; test: {TEST_FAILED}; "
        "to check again: devflow4qt check test",
    ),
    "two failures": Case(
        (),
        [
            (FORMAT, FAILED, NOT_FORMATTED),
            *passed(BUILD),
            (TEST, FAILED, TEST_FAILED),
            *passed(ASAN, TIDY),
        ],
        Status.FAILED,
        "format and test failed; 3 steps passed; "
        "to check again: devflow4qt check format test",
    ),
    "build failed": Case(
        (),
        [*passed(FORMAT), (BUILD, FAILED, BUILD_FAILED), *not_run(TEST, ASAN, TIDY)],
        Status.FAILED,
        "build failed; test, asan and clang-tidy did not run; 1 step passed; "
        f"build: {BUILD_FAILED}; to check again: devflow4qt check",
    ),
    "build failed in a run of named steps with options": Case(
        (TEST, ASAN),
        [(BUILD, FAILED, BUILD_FAILED), *not_run(TEST, ASAN)],
        Status.FAILED,
        "build failed; test and asan did not run; no step passed; only build was "
        f"checked; build: {BUILD_FAILED}; to check again: devflow4qt check "
        "--project '../a b' --qt-path /opt/qt -DWITH_TESTS=ON --jobs 2 --verbose "
        "test asan",
        given=Arguments(
            "check",
            project=Path("../a b"),
            qt_path=Path("/opt/qt"),
            defines=("WITH_TESTS=ON",),
            jobs=2,
            verbose=True,
            names=("test", "asan"),
        ),
    ),
    "a named step that could not run": Case(
        (FORMAT,),
        [(FORMAT, MISSING, NO_GIT)],
        Status.MISSING,
        f"format could not run; no step passed; format: {NO_GIT}; "
        "to check again: devflow4qt check format",
        given=named(FORMAT),
    ),
    "no compiler": Case(
        (),
        [*passed(FORMAT), (BUILD, MISSING, NO_COMPILER), *not_run(TEST, ASAN, TIDY)],
        Status.MISSING,
        "build could not run; test, asan and clang-tidy did not run; 1 step passed; "
        f"build: {NO_COMPILER}; to check again: devflow4qt check",
    ),
    "a failure and no compiler": Case(
        (),
        [
            (FORMAT, FAILED, NOT_FORMATTED),
            (BUILD, MISSING, NO_COMPILER),
            *not_run(TEST, ASAN, TIDY),
        ],
        Status.FAILED,
        "format failed; build could not run; test, asan and clang-tidy did not run; "
        f"no step passed; format: {NOT_FORMATTED}; to check again: devflow4qt check",
    ),
    "one step could not run": Case(
        (),
        [(FORMAT, MISSING, NO_GIT), *passed(BUILD, TEST, ASAN, TIDY)],
        Status.MISSING,
        f"format could not run; 4 steps passed; format: {NO_GIT}; "
        "to check again: devflow4qt check format",
    ),
    "two steps could not run": Case(
        (),
        [
            (FORMAT, MISSING, NO_GIT),
            *passed(BUILD, TEST, ASAN),
            (TIDY, MISSING, NO_GIT),
        ],
        Status.MISSING,
        "format and clang-tidy could not run; 3 steps passed; "
        "to check again: devflow4qt check format clang-tidy",
    ),
    "one failed and one could not run": Case(
        (),
        [
            *passed(FORMAT, BUILD),
            (TEST, MISSING, NO_GIT),
            (ASAN, FAILED, TEST_FAILED),
            *passed(TIDY),
        ],
        Status.FAILED,
        "asan failed; test could not run; 3 steps passed; "
        f"asan: {TEST_FAILED}; to check again: devflow4qt check test asan",
    ),
    "failure after a left out step": Case(
        (),
        [
            left_out(FORMAT),
            *passed(BUILD, TEST, ASAN),
            (TIDY, FAILED, FINDINGS),
        ],
        Status.FAILED,
        "clang-tidy failed; 3 steps passed; format was left out; "
        f"clang-tidy: {FINDINGS}; to check again: devflow4qt check clang-tidy",
    ),
    "failure of named steps": Case(
        (FORMAT, TIDY),
        [(FORMAT, FAILED, NOT_FORMATTED), *passed(BUILD, TIDY)],
        Status.FAILED,
        "format failed; 2 steps passed; only format, build and clang-tidy were "
        f"checked; format: {NOT_FORMATTED}; to check again: devflow4qt check format",
        given=named(FORMAT, TIDY),
    ),
    "failure while files change": Case(
        (),
        [*passed(FORMAT, BUILD), (TEST, FAILED, TEST_FAILED), *passed(ASAN, TIDY)],
        Status.FAILED,
        f"test failed; 4 steps passed; {CHANGED_STATE}; test: {TEST_FAILED}; "
        "to check again: devflow4qt check test",
        changed="src/a.cpp",
    ),
    "nothing has passed": Case(
        (),
        [left_out(FORMAT), left_out(TIDY)],
        Status.FAILED,
        "no step passed; format and clang-tidy were left out; "
        "to check again: devflow4qt check",
    ),
    "a command that does not fit into one line": Case(
        (),
        [(FORMAT, FAILED, NOT_FORMATTED)],
        Status.FAILED,
        f"format failed; no step passed; format: {NOT_FORMATTED}",
        given=Arguments("check", project=Path("a\nb")),
    ),
}


@pytest.mark.usefixtures("home")  # the tool is in PATH, so the command names it
def test_the_last_line_has_one_command() -> None:
    """The command that helps stands only in the line of the step."""
    error = ToolError(NOT_FORMATTED, reason="src/a.cpp is not formatted")
    outcome = replace(outcome_of(FORMAT, error), seconds=1.0)
    assert line_of(outcome) == f"format failed after 1 s: {NOT_FORMATTED}"
    with pytest.raises(ToolError) as ended:
        finish([outcome], named(FORMAT), named=(FORMAT,), changed="")
    assert str(ended.value) == (
        "format failed; no step passed; only format was checked; "
        "format: src/a.cpp is not formatted; to check again: devflow4qt check format"
    )


@pytest.mark.usefixtures("home")
def test_a_step_that_has_not_begun_has_checked_nothing() -> None:
    """Such as when git has refused the repository before the first step."""
    outcomes = [Outcome(FORMAT, FAILED, NO_ANSWER), Outcome(BUILD, PASSED, "", 1.0)]
    given = named(FORMAT, BUILD)
    with pytest.raises(ToolError) as ended:
        finish(outcomes, given, named=(FORMAT, BUILD), changed="")
    assert str(ended.value) == (
        "format failed; 1 step passed; only build was checked; "
        f"format: {NO_ANSWER}; to check again: devflow4qt check format"
    )
    with pytest.raises(ToolError) as ended:
        finish(outcomes[:1], given, named=(FORMAT,), changed="")
    assert str(ended.value) == (
        f"format failed; no step passed; format: {NO_ANSWER}; "
        "to check again: devflow4qt check format"
    )


# The end of a build that needs another Qt.
OFFERS_QTS: Final = Outcome(
    BUILD,
    MISSING,
    f"{NO_QT}; build with a Qt of ~/Qt by one of the commands above",
    reason=NO_QT,
    needs_other_arguments=True,
)


@pytest.mark.usefixtures("home")
@pytest.mark.parametrize(
    ("outcomes", "status", "last"),
    [
        pytest.param(
            [OFFERS_QTS],
            Status.MISSING,
            f"build could not run; no step passed; build: {NO_QT}; "
            "what helps stands above, in what build says",
            id="alone",
        ),
        pytest.param(
            [Outcome(FORMAT, FAILED, NOT_FORMATTED, reason="3 files"), OFFERS_QTS],
            Status.FAILED,
            "format failed; build could not run; no step passed; format: 3 files; "
            "what helps stands above, in what build says",
            id="beside another failure",
        ),
        pytest.param(
            [
                Outcome(step, FAILED, "WHY AND HOW", needs_other_arguments=True)
                for step in (TEST, ASAN)
            ],
            Status.FAILED,
            "test and asan failed; no step passed; "
            "what helps stands above, in what test and asan say",
            id="two steps",
        ),
    ],
)
def test_a_run_that_can_only_fail_again(
    outcomes: Sequence[Outcome], status: Status, last: str
) -> None:
    """Its last line does not offer it, but says where the reader finds what helps."""
    with pytest.raises(ToolError) as ended:
        finish(outcomes, Arguments("check", jobs=2), named=(), changed="")
    assert (ended.value.status, str(ended.value)) == (status, last)


@pytest.mark.usefixtures("home")
@pytest.mark.parametrize("case", CASES.values(), ids=CASES)
def test_finish(case: Case) -> None:
    outcomes = [
        Outcome(step, state, text, 1.0 if state in (PASSED, FAILED) else None)
        for step, state, text in case.states
    ]
    if case.status is None:
        last = finish(outcomes, case.given, named=case.named, changed=case.changed)
        assert last == case.last
        return
    with pytest.raises(ToolError) as error:
        finish(outcomes, case.given, named=case.named, changed=case.changed)
    assert (str(error.value), error.value.status) == (case.last, case.status)


@pytest.mark.parametrize(
    ("outcome", "line"),
    [
        (
            Outcome(BUILD, PASSED, "build/check/strict-gcc, Release, Qt 6.8.3", 312.4),
            "build passed after 312 s: build/check/strict-gcc, Release, Qt 6.8.3",
        ),
        (Outcome(FORMAT, PASSED, ""), "format passed"),
        (Outcome(ASAN, PASSED, "", 0.2), "asan passed after 0 s"),
        (
            Outcome(TEST, FAILED, TEST_FAILED, 4.6),
            f"test failed after 5 s: {TEST_FAILED}",
        ),
        (Outcome(TIDY, MISSING, NO_GIT), f"clang-tidy could not run: {NO_GIT}"),
        (
            Outcome(ASAN, NOT_RUN, "build has failed"),
            "asan did not run: build has failed",
        ),
        (
            Outcome(TIDY, LEFT_OUT, "no source has a .clang-tidy"),
            "clang-tidy was left out: no source has a .clang-tidy",
        ),
    ],
)
def test_line_of(outcome: Outcome, line: str) -> None:
    assert line_of(outcome) == line


@pytest.mark.parametrize(
    ("status", "state"),
    [
        (Status.FAILED, FAILED),
        (Status.WRONG, FAILED),
        (Status.MISSING, MISSING),
    ],
)
def test_outcome_of(status: Status, state: State) -> None:
    error = ToolError(BUILD_FAILED, status)
    assert outcome_of(BUILD, error) == Outcome(BUILD, state, BUILD_FAILED)
    error = ToolError(NO_QT, status, reason="WHY", needs_other_arguments=True)
    assert outcome_of(BUILD, error) == Outcome(
        BUILD, state, NO_QT, reason="WHY", needs_other_arguments=True
    )
