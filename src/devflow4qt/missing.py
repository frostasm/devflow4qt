"""What a run of CMake shows to be missing: a compiler, or a Qt 6 that fits.

Only what the run has added to the log of CMake proves something, together with what the
cache says. Without this proof nothing is called missing.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Final, override

from devflow4qt.cmake import is_not_found
from devflow4qt.output import Status, ToolError
from devflow4qt.qt import Qt

_LANGUAGES: Final = {"CMAKE_C_COMPILER": "C", "CMAKE_CXX_COMPILER": "C++"}
# The variables of the cache with a compiler.
COMPILERS: Final = tuple(_LANGUAGES)


@dataclass(frozen=True)
class QtRequest:
    """The versions of Qt that a search of CMake accepts.

    Attributes:
        version: The lowest one, or a range such as `6.5...<6.8`; empty for every one.
        exact: Whether only this version will do.
    """

    version: str = ""
    exact: bool = False

    def accepts(self, qt: Qt) -> bool:
        """Whether a search takes this Qt, as far as its version counts."""
        low, is_range, high = self.version.partition("...")
        if self.exact:
            return qt.version == low
        version = _numbers(qt.version)
        if version < _numbers(low):
            return False
        if not is_range:
            return True
        if high.startswith("<"):
            return version < _numbers(high.removeprefix("<"))
        return version <= _numbers(high)

    @override
    def __str__(self) -> str:
        """Return what is asked for, as a message says it."""
        if self.exact:
            return f"Qt {self.version} exactly"
        if "..." in self.version:
            return f"Qt in the range {self.version}"
        if _numbers(self.version) > _numbers("6"):
            return f"Qt {self.version} or newer"
        return "Qt 6"


@dataclass(frozen=True)
class QtSearches:
    """The searches for Qt 6 of a run of CMake.

    Attributes:
        asked: What each of them accepts.
        failed: What the required one accepts that has stopped CMake without a Qt; None
            when the run shows no such one.
    """

    asked: tuple[QtRequest, ...]
    failed: QtRequest | None

    def rules_out(self, qt: Qt) -> bool:
        """Whether one of the searches cannot take this Qt because of its version."""
        return not all(request.accepts(qt) for request in self.asked)


def qt_searches(
    events: Sequence[Mapping[str, str]], cache: Mapping[str, str]
) -> QtSearches:
    """Return the searches for Qt 6 that a run of CMake has added to its log.

    Args:
        events: The events of the run, as `ConfigureLog` returns them.
        cache: The values of the cache after the run.
    """
    searches = [event for event in events if event["kind"] == "find_package-v1"]
    of_qt = [event for event in searches if _is_for_qt6(event)]
    failed = None
    # A required search that finds nothing ends the run, so it is the last one.
    last = searches[-1] if searches else None
    if (
        last
        and _is_for_qt6(last)
        and last["required"].startswith("required")
        and last["found"] == "null"
        and is_not_found(cache.get(f"{last['name']}_DIR", ""))
    ):
        failed = _request(last)
    return QtSearches(tuple(map(_request, of_qt)), failed)


def missing_compilers(
    events: Sequence[Mapping[str, str]], cache: Mapping[str, str]
) -> list[str]:
    """Return the languages for which a run of CMake has found no compiler.

    Args:
        events: The events of the run, as `ConfigureLog` returns them.
        cache: The values of the cache after the run.
    """
    found = {
        event["variable"]: event["found"]
        for event in events
        if event["kind"] == "find-v1"
    }
    return [
        language
        for variable, language in _LANGUAGES.items()
        if found.get(variable) == "false" and is_not_found(cache.get(variable, ""))
    ]


def no_compiler(languages: Sequence[str], place: str) -> ToolError:
    """Return the end of a run in which CMake has found no compiler for languages.

    Args:
        languages: The languages, as `missing_compilers` returns them.
        place: The build folder as a message shows it.
    """
    package = "g++" if "C++" in languages else "gcc"
    return ToolError(
        f"CMake has found no {' and '.join(languages)} compiler for {place}; "
        f"install one, on Ubuntu with: sudo apt install {package}",
        Status.MISSING,
    )


def _is_for_qt6(event: Mapping[str, str]) -> bool:
    # find_package(QT NAMES Qt6 Qt5) looks for QT.
    name, names = event["name"], event["names"].split(";")
    return name == "Qt6" or (name == "QT" and "Qt6" in names)


def _request(event: Mapping[str, str]) -> QtRequest:
    return QtRequest(event["version"], event["exact"] == "true")


def _numbers(version: str) -> tuple[int, ...]:
    """Return a version as CMake compares it: what is left out counts as 0."""
    numbers = [int(number) for number in version.split(".") if number]
    return (*numbers, 0, 0, 0, 0)[:4]
