"""The lines in which CTest tells about the start and the end of each test."""

import re
from collections.abc import Mapping
from typing import Final

# Longer numbers are from a test, and `int()` refuses very long ones.
_NUMBER: Final = "([0-9]{1,9})"
_START: Final = re.compile(rf" *Start +{_NUMBER}: (.*)")
_RESULT: Final = re.compile(rf" *{_NUMBER}/{_NUMBER} Test +#{_NUMBER}: (.*)")
# What follows the name of a test in the line of its result.
_STATUS: Final = re.compile(
    r" \.+(?:(?P<passed> +Passed +[0-9]+\.[0-9]+ sec)|\*\*\*.*)"
)


class Progress:
    """Says of each line of CTest whether it is printed, and which tests are running.

    The lines about the start and the success of a test are left out. A line that CTest
    cannot have printed at this moment is from a test: it stays, and changes nothing.
    """

    def __init__(self, tests: Mapping[int, str]) -> None:
        """Take the number and the name of every test that CTest knows.

        Fixtures belong to them too, since CTest adds them to the chosen tests by itself.
        """
        self._waiting = dict(tests)
        self._running: dict[int, str] = {}
        self._results = 0
        self._total: int | None = None  # the first result tells it

    def __call__(self, line: str) -> bool:
        """Return whether a line without its end is printed."""
        if start := _START.fullmatch(line):
            return not self._note_start(int(start[1]), start[2])
        if result := _RESULT.fullmatch(line):
            count, total, number = map(int, result.groups()[:3])
            return not self._note_end(count, total, number, result[4])
        return True

    @property
    def running(self) -> list[str]:
        """The names of the tests that have started and not ended, in this order."""
        return list(self._running.values())

    def _note_start(self, number: int, text: str) -> bool:
        """Note the start of a test, and return whether the line is left out."""
        name = self._waiting.get(number)
        if name is None or text != name.partition("\n")[0] or self._all_have_started():
            return False
        self._running[number] = self._waiting.pop(number)
        return text == name  # or the rest of the name follows in the next line

    def _all_have_started(self) -> bool:
        """Whether as many tests have ended or are running as the run has."""
        if self._total is None:
            return False
        return self._results + len(self._running) >= self._total

    def _note_end(self, count: int, total: int, number: int, text: str) -> bool:
        """Note the end of a test, and return whether the line is left out."""
        name = self._running.get(number)
        is_next = (count, total) == (self._results + 1, self._total or total)
        if name is None or not is_next or count > total:
            return False
        first, *more = name.split("\n")
        status = _STATUS.fullmatch(text, len(first))
        if more:
            is_result = text == first  # the status stands behind the rest of the name
        else:
            is_result = text.startswith(first) and status is not None
        if not is_result:
            return False
        self._results, self._total = count, total
        del self._running[number]
        return status is not None and status["passed"] is not None
