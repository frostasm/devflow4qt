"""How a run of the tests has ended: the last line of `test`, or why it has failed."""

from collections import Counter
from collections.abc import Sequence
from dataclasses import replace
from pathlib import Path
from typing import Final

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
from devflow4qt.suggest import offered, suggest

# Nobody reads more names of failed tests in a command.
_MOST_NAMED: Final = 10
# How a message calls the tests that have not failed.
_WORDS: Final = {
    Outcome.PASSED: "passed",
    Outcome.SKIPPED: "skipped",
    Outcome.DISABLED: "switched off",
}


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


def last_line(
    ready: Ready,
    status: int,
    entries: Sequence[Entry],
    tests: Sequence[Test],
    chosen: Sequence[Test],
) -> str:
    """Say how the tests have ended.

    Args:
        ready: The build folder.
        status: The status of CTest.
        entries: The result of each test of the run, with the fixtures.
        tests: All tests.
        chosen: Those of them that had to run.

    Returns:
        The last line of a success.

    Raises:
        ToolError: A test or CTest itself has failed, or no chosen test has passed.
    """
    counts = Counter(entry.outcome for entry in entries)
    if counts[Outcome.FAILED]:
        raise _tests_failed(ready, counts, entries, tests)
    # With CTEST_NO_TESTS_ACTION=error CTest fails when every test is switched off.
    is_all_off = 0 < counts[Outcome.DISABLED] == len(entries)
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
    if not chosen_passed(entries, chosen):
        raise _none_passed(ready, counts)
    told = [
        f"{_counted(counts[Outcome.PASSED], 'test')} passed",
        *_told(counts, Outcome.SKIPPED, Outcome.DISABLED),
    ]
    return f"{', '.join(told)} in {ready.described}"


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


def _told(counts: Counter[Outcome], *ways: Outcome) -> list[str]:
    """Say how many tests have ended in each of these ways, unless there is none."""
    return [f"{counts[way]} {_WORDS[way]}" for way in ways if counts[way]]


def _first(said: Sequence[str]) -> str:
    """Return the first of some names for a message, with the number of the others."""
    more = len(said) - 1
    return f"{said[0]} and {more} more" if more else said[0]


def _ctest_failed(ready: Ready, problem: str) -> ToolError:
    return ToolError(f"CTest itself has failed in {ready.described}: {problem}")


def _tests_failed(
    ready: Ready,
    counts: Counter[Outcome],
    entries: Sequence[Entry],
    tests: Sequence[Test],
) -> ToolError:
    """Return the end of a run with failed tests, with the command to run them again."""
    failed = [entry for entry in entries if entry.outcome is Outcome.FAILED]
    told = [
        f"{_counted(len(failed), 'test')} failed",
        *_told(counts, Outcome.PASSED, Outcome.SKIPPED, Outcome.DISABLED),
    ]
    text = f"{', '.join(told)} in {ready.described}"
    programs = dict.fromkeys(shown(entry.program) for entry in failed if entry.program)
    if programs:
        text += (
            f"; CTest has not found the program {_first(list(programs))}: check the "
            "command of the test, and whether the default target builds the program "
            "(EXCLUDE_FROM_ALL keeps it out)"
        )
    them = "it" if len(failed) == 1 else "them"
    if names := _names_to_offer(failed, tests):
        # A failed fixture can be without the labels of this run.
        line = suggest(replace(ready.given, names=names, labels=()))
        again = f"{them} again{offered(line)}"
    else:
        again = f"the command again{offered(suggest(ready.given))}"
    return ToolError(f"{text}; correct {them} and run {again}")


def _names_to_offer(failed: Sequence[Entry], tests: Sequence[Test]) -> list[str]:
    """Return the names of the failed tests for a command, each once.

    Args:
        failed: The results of these tests.
        tests: All tests; only here are their names complete.

    Returns:
        The names in the order of all tests; none when they are too many for a reader or
        for CTest, when one cannot stand in one line, or when a failed test is not among
        all tests.
    """
    in_report = {entry.name for entry in failed}
    names = [
        name
        for name in dict.fromkeys(test.name for test in tests)
        if same_name(name) in in_report
    ]
    is_complete = len(names) >= len(in_report)
    is_short = len(failed) <= _MOST_NAMED
    if not (is_complete and is_short and all(map(str.isprintable, names))):
        return []
    try:
        check_size(names)  # the offered command would be refused
    except ToolError:
        return []
    return names


def _none_passed(ready: Ready, counts: Counter[Outcome]) -> ToolError:
    """Return the end of a run in which no chosen test has passed and none has failed."""
    told = _told(counts, Outcome.SKIPPED, Outcome.DISABLED)
    if fixtures := counts[Outcome.PASSED]:
        told.append(f"{_counted(fixtures, 'fixture')} passed")
    if not counts[Outcome.SKIPPED]:
        helps = "remove the property DISABLED of a test to run it"
    elif ready.given.verbose:
        helps = "see above why a test is skipped"
    else:
        helps = "run the command with --verbose to see why a test is skipped"
        helps += offered(suggest(replace(ready.given, verbose=True)))
    return ToolError(
        f"no chosen test has passed in {ready.described}: {', '.join(told)}; {helps}"
    )
