"""How a run of the tests has ended: as data, and as the last line of `test`."""

from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import replace
from pathlib import Path
from typing import Final, NamedTuple

from devflow4qt.build import Ready
from devflow4qt.ctest import (
    Entry,
    Outcome,
    Test,
    check_size,
    read_report,
    same_name,
)
from devflow4qt.output import ToolError, shown
from devflow4qt.process import Command
from devflow4qt.suggest import offered, suggest

# Nobody reads more names of failed tests in a command.
_MOST_NAMED: Final = 10
# How a message calls the tests that have not failed.
_WORDS: Final = {
    Outcome.PASSED: "passed",
    Outcome.SKIPPED: "skipped",
    Outcome.DISABLED: "switched off",
}


class TestRun(NamedTuple):
    """How the tests of a build folder have ended, as far as CTest could run them.

    Attributes:
        passed: How many have passed, the fixtures included.
        failed: The names of those that have failed, one for each, as the report of
            CTest has them.
        skipped: How many have skipped themselves.
        disabled: How many are switched off.
        again: The command of CTest that runs the failed tests alone; None when there
            is none, and when their names cannot stand in such a command.
        building: The command that has built the folder.
        testing: The command of CTest that has run.
        has_passed: Whether a chosen test has passed for certain; without one a run is
            no success, also without a failure.
        not_found: The programs of tests that CTest has not found, each once.
    """

    passed: int
    failed: tuple[str, ...]
    skipped: int
    disabled: int
    again: Command | None
    building: Command
    testing: Command
    has_passed: bool
    not_found: tuple[str, ...]

    def again_line(self) -> str | None:
        """Return the line that builds and runs the failed tests again.

        It names the variables that the run has changed, so ask for it during the run.

        Returns:
            None without `again`.
        """
        if self.again is None:
            return None
        return f"{self.building.text()} && {self.again.text()}"


def read_results(ready: Ready, status: int, report: Path) -> list[Entry]:
    """Return the result of each test of a run.

    Args:
        ready: The build folder.
        status: The status of CTest.
        report: What CTest had to write.

    Raises:
        ToolError: CTest has written no report, or none that can be read.
    """
    try:
        return read_report(report)
    except ToolError as error:
        when = " when what is reported above is corrected" if status else ""
        raise _ctest_failed(ready, f"{error}{when}") from error


def result_of(
    ready: Ready,
    status: int,
    entries: Sequence[Entry],
    chosen: Sequence[Test],
    *,
    testing: Command,
) -> TestRun:
    """Return how the tests have ended.

    Args:
        ready: The build folder.
        status: The status of CTest.
        entries: The result of each test of the run, with the fixtures.
        chosen: The tests that had to run.
        testing: The command of CTest that has run.

    Returns:
        The result, still without the command for the failed tests.

    Raises:
        ToolError: No test has failed, but CTest itself has.
    """
    counts = Counter(entry.outcome for entry in entries)
    failed = [entry for entry in entries if entry.outcome is Outcome.FAILED]
    if not failed:
        _check_ctest(ready, status, entries, chosen)
    return TestRun(
        passed=counts[Outcome.PASSED],
        failed=tuple(entry.name for entry in failed),
        skipped=counts[Outcome.SKIPPED],
        disabled=counts[Outcome.DISABLED],
        again=None,
        building=ready.building,
        testing=testing,
        has_passed=chosen_passed(entries, chosen) > 0,
        not_found=tuple(
            dict.fromkeys(entry.program for entry in failed if entry.program)
        ),
    )


def _check_ctest(
    ready: Ready, status: int, entries: Sequence[Entry], chosen: Sequence[Test]
) -> None:
    """Refuse a run without a failed test that CTest has not done as it should."""
    # With CTEST_NO_TESTS_ACTION=error CTest fails when every test is switched off.
    is_all_off = bool(entries) and all(
        entry.outcome is Outcome.DISABLED for entry in entries
    )
    if status and not is_all_off:
        raise _ctest_failed(
            ready,
            f"it has ended with status {status}, although no test has failed; "
            "correct what is reported above and run the command again",
        )
    names = Counter(same_name(test.name) for test in chosen)
    if lost := list((names - _names(entries)).elements()):
        raise _ctest_failed(
            ready,
            f"it has no result for {_first(list(map(repr, lost)))}; run the command "
            "again, and make sure that CTest finds the same tests every time",
        )


def last_line(ready: Ready, run: TestRun, tests: Sequence[Test]) -> str:
    """Say how the tests have ended.

    Args:
        ready: The build folder.
        run: The result of the run.
        tests: All tests.

    Returns:
        The last line of a success.

    Raises:
        ToolError: A test has failed, or no chosen test has passed.
    """
    if run.failed:
        raise _tests_failed(ready, run, tests)
    if not run.has_passed:
        raise _none_passed(ready, run)
    return f"{told(run)} in {ready.described}"


def told(run: TestRun) -> str:
    """Say how many tests have ended in each way, for a message about a run.

    Without a failure and without a chosen test that has passed, those that have passed
    are fixtures.
    """
    counts = {
        Outcome.PASSED: run.passed,
        Outcome.SKIPPED: run.skipped,
        Outcome.DISABLED: run.disabled,
    }
    rest = (Outcome.SKIPPED, Outcome.DISABLED)
    if run.failed:
        said = [
            f"{_counted(len(run.failed), 'test')} failed",
            *_told(counts, Outcome.PASSED, *rest),
        ]
    elif run.has_passed:
        said = [f"{_counted(run.passed, 'test')} passed", *_told(counts, *rest)]
    else:
        said = _told(counts, *rest)
        if run.passed:
            said.append(f"{_counted(run.passed, 'fixture')} passed")
    return ", ".join(said)


def chosen_passed(entries: Sequence[Entry], chosen: Sequence[Test]) -> int:
    """Return how many chosen tests have passed for certain.

    A fixture can have the name of a chosen test, and the results do not tell them apart.
    So for each name, as many of those that have passed do not count as there are more
    results than chosen tests.
    """
    names = Counter(same_name(test.name) for test in chosen)
    passed = [entry for entry in entries if entry.outcome is Outcome.PASSED]
    # Counters have no numbers below 0.
    return (_names(passed) - (_names(entries) - names)).total()


def _names(entries: Sequence[Entry]) -> Counter[str]:
    return Counter(entry.name for entry in entries)


def _counted(number: int, what: str) -> str:
    return f"{number} {what}{'' if number == 1 else 's'}"


def _told(counts: Mapping[Outcome, int], *ways: Outcome) -> list[str]:
    """Say how many tests have ended in each of these ways, unless there is none."""
    return [f"{counts[way]} {_WORDS[way]}" for way in ways if counts[way]]


def _first(said: Sequence[str]) -> str:
    """Return the first of some names for a message, with the number of the others."""
    more = len(said) - 1
    return f"{said[0]} and {more} more" if more else said[0]


def _ctest_failed(ready: Ready, problem: str) -> ToolError:
    return ToolError(f"CTest itself has failed in {ready.described}: {problem}")


def _tests_failed(ready: Ready, run: TestRun, tests: Sequence[Test]) -> ToolError:
    """Return the end of a run with failed tests, with the command to run them again."""
    text = f"{told(run)} in {ready.described}"
    if about := about_lost_programs(run):
        text += f"; {about}"
    them = "it" if len(run.failed) == 1 else "them"
    if names := _names_to_offer(run.failed, tests):
        # A failed fixture can be without the labels of this run.
        line = suggest(replace(ready.given, names=names, labels=()))
        again = f"{them} again{offered(line)}"
    else:
        again = f"the command again{offered(suggest(ready.given))}"
    return ToolError(f"{text}; correct {them} and run {again}")


def about_lost_programs(run: TestRun) -> str:
    """Say which program CTest has not found, and what to check; empty without one."""
    if not run.not_found:
        return ""
    return (
        f"CTest has not found the program {_first(list(map(shown, run.not_found)))}: "
        "check the command of the test, and whether the default target builds the "
        "program (EXCLUDE_FROM_ALL keeps it out)"
    )


def complete_names(failed: Sequence[str], tests: Sequence[Test]) -> list[str]:
    """Return the names of failed tests for a command, each once.

    Args:
        failed: Their names as the report of the run has them.
        tests: All tests; only here are their names complete.

    Returns:
        The names in the order of all tests; none when a failed test is not among all
        tests, or when one cannot stand in one line.
    """
    if not failed:
        return []  # every run asks, and a large project has many tests
    in_report = set(failed)
    names = [
        name
        for name in dict.fromkeys(test.name for test in tests)
        if same_name(name) in in_report
    ]
    is_complete = len(names) >= len(in_report)
    return names if is_complete and all(map(str.isprintable, names)) else []


def _names_to_offer(failed: Sequence[str], tests: Sequence[Test]) -> list[str]:
    """Return the names of the failed tests for the command that `test` offers.

    Returns:
        As `complete_names()`; none also when they are too many for a reader or for
        CTest.
    """
    names = complete_names(failed, tests)
    if len(failed) > _MOST_NAMED:
        return []
    try:
        check_size(names)  # the offered command would be refused
    except ToolError:
        return []
    return names


def _none_passed(ready: Ready, run: TestRun) -> ToolError:
    """Return the end of a run in which no chosen test has passed and none has failed."""
    if not run.skipped:
        helps = "remove the property DISABLED of a test to run it"
    elif ready.given.verbose:
        helps = "see above why a test is skipped"
    else:
        helps = "run the command with --verbose to see why a test is skipped"
        helps += offered(suggest(replace(ready.given, verbose=True)))
    return ToolError(
        f"no chosen test has passed in {ready.described}: {told(run)}; {helps}"
    )
