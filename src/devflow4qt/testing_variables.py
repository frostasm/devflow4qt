"""The variables that the tests get besides those of the build."""

import os
import re
from collections import Counter
from collections.abc import Mapping, Sequence
from enum import Enum
from typing import Final, cast

from devflow4qt import ctest
from devflow4qt.build import Ready
from devflow4qt.output import Output
from devflow4qt.presets import Preset
from devflow4qt.process import Command, Value, Variable
from devflow4qt.sanitizers import checks_undefined

_PLATFORM: Final = "QT_QPA_PLATFORM"
# Without a value in any of them, a test with a window has nowhere to show it.
_WINDOWING: Final = ("DISPLAY", "WAYLAND_DISPLAY", _PLATFORM)

UBSAN_OPTIONS: Final = "UBSAN_OPTIONS"
_HALT_NAME: Final = "halt_on_error"
HALT: Final = f"{_HALT_NAME}=1"
_ON: Final = ("1", "true", "yes")
_BETWEEN_OPTIONS: Final = re.compile(r"[:,\s]+")


class _Operation(Enum):
    """What `ENVIRONMENT_MODIFICATION` can do with a variable, as CTest names it."""

    RESET = "reset"
    SET = "set"
    UNSET = "unset"
    STRING_APPEND = "string_append"
    STRING_PREPEND = "string_prepend"
    PATH_LIST_APPEND = "path_list_append"
    PATH_LIST_PREPEND = "path_list_prepend"
    CMAKE_LIST_APPEND = "cmake_list_append"
    CMAKE_LIST_PREPEND = "cmake_list_prepend"


# What the operations that add to a value put between the old one and theirs.
_SEPARATORS: Final = {
    _Operation.STRING_APPEND: "",
    _Operation.STRING_PREPEND: "",
    _Operation.PATH_LIST_APPEND: os.pathsep,
    _Operation.PATH_LIST_PREPEND: os.pathsep,
    _Operation.CMAKE_LIST_APPEND: ";",
    _Operation.CMAKE_LIST_PREPEND: ";",
}
_PREPENDING: Final = (
    _Operation.STRING_PREPEND,
    _Operation.PATH_LIST_PREPEND,
    _Operation.CMAKE_LIST_PREPEND,
)


def platform_variables(preset: Preset | None) -> Mapping[str, Value]:
    """Return the variable by which the tests with windows need no display.

    Args:
        preset: The preset of the run, whose variables lie over those of the caller.

    Returns:
        `QT_QPA_PLATFORM=offscreen` when there is no display and nobody names a platform
        of Qt, else nothing.
    """
    variables = {**os.environ, **(preset.environment if preset else {})}
    if any(map(variables.get, _WINDOWING)):
        return {}
    return {_PLATFORM: ("offscreen",)}


def looks_for_undefined(ready: Ready, *, dry_run: bool) -> bool | None:
    """Whether a target of a build has the sanitizer for undefined behavior.

    Args:
        ready: The build folder.
        dry_run: Whether it is as the last run has left it, so that a `-D` of this run
            can still change how its targets are compiled.

    Returns:
        None when only a real run can find it out.
    """
    if ready.model and not (dry_run and ready.given.defines):
        return checks_undefined(ready.model)
    if ready.chosen.is_sanitized and not ready.keeps_settings:
        return True
    return None


def sanitizer_options(building: Command) -> Mapping[str, Value]:
    """Return `UBSAN_OPTIONS` by which a finding of the sanitizer makes a test fail.

    Args:
        building: The command that builds.

    Returns:
        The option that ends a program at its first finding, and behind it the options
        that the build gets, which win.
    """
    if not building.environment(os.environ).get(UBSAN_OPTIONS):
        return {UBSAN_OPTIONS: (HALT,)}
    # Without a change the build has that of the caller, which is only named.
    own = building.changes.get(UBSAN_OPTIONS) or (Variable(UBSAN_OPTIONS),)
    return {UBSAN_OPTIONS: (f"{HALT}:", *own)}


def switched_off_by(tests: Sequence[ctest.Test], options: str) -> list[str]:
    """Return the tests that go on after a finding, although the run would not.

    Args:
        tests: The tests.
        options: The value of `UBSAN_OPTIONS` in the run.

    Returns:
        The names, in the order of the tests, of those whose own properties take
        `halt_on_error` away; none when the run does not have it.
    """
    if not _halts(options):
        return []
    return [
        test.name for test in tests if not _halts(_value_in_test(test, options) or "")
    ]


def tell_who_goes_on(
    tests: Sequence[ctest.Test],
    entries: Sequence[ctest.Entry],
    options: str,
    output: Output,
) -> None:
    """Name the tests that have passed, but would do so with a finding too.

    Args:
        tests: All tests.
        entries: The result of each test of the run.
        options: The value of `UBSAN_OPTIONS` in the run.
        output: Where the notice goes.
    """
    passed = Counter(
        entry.name for entry in entries if entry.outcome is ctest.Outcome.PASSED
    )
    # The report does not tell two tests of one name apart, so a name counts only when
    # each of them takes halt_on_error away.
    keeping = {
        ctest.same_name(test.name)
        for test in tests
        if not switched_off_by([test], options)
    }
    counting = passed.keys() - keeping
    names = switched_off_by(
        [test for test in tests if ctest.same_name(test.name) in counting], options
    )
    if not names:
        return
    # Of two tests of one name, only one may have run.
    number = sum(passed[name] for name in set(map(ctest.same_name, names)))
    more = f" and {number - 1} more" if number > 1 else ""
    output.notice(
        f"{UBSAN_OPTIONS} is changed by the test {names[0]!r}{more}, so undefined "
        "behavior there is only a message in LastTest.log and no failure; "
        f"{HALT} in this variable makes it one"
    )


def _halts(options: str) -> bool:
    """Whether a sanitizer with these options ends a program at its first finding."""
    value = ""
    for option in _BETWEEN_OPTIONS.split(options):
        name, _, given = option.partition("=")
        if name == _HALT_NAME:  # the last one counts
            value = given
    return value in _ON


def _value_in_test(test: ctest.Test, value: str) -> str | None:
    """Return the `UBSAN_OPTIONS` that CTest gives to a test; None when it has none.

    Args:
        test: The test.
        value: That of the run.
    """
    before: str | None = value
    for entry in _entries(test, "ENVIRONMENT"):
        name, separator, given = entry.partition("=")
        if name == UBSAN_OPTIONS:  # without `=` it removes the variable
            before = given if separator else None
    after = before
    for entry in _entries(test, "ENVIRONMENT_MODIFICATION"):
        name, _, change = entry.partition("=")
        if name == UBSAN_OPTIONS:
            after = _modified(after, change, before)
    return after


def _entries(test: ctest.Test, name: str) -> list[str]:
    return cast("list[str]", test.properties.get(name, []))


def _modified(value: str | None, change: str, before: str | None) -> str | None:
    """Return a value after one `OPERATION:VALUE`.

    Args:
        value: The value so far; None without the variable.
        change: The operation with its value.
        before: What `reset:` leads back to.
    """
    word, _, given = change.partition(":")
    try:
        operation = _Operation(word)
    except ValueError:
        return value  # CTest does not run a test with an operation that it lacks
    match operation:
        case _Operation.RESET:
            return before
        case _Operation.SET:
            return given
        case _Operation.UNSET:
            return None
    # After `unset:`, CTest 4.4 adds to nothing; 4.0 and older add to `before`.
    if not value:
        return given
    parts = (given, value) if operation in _PREPENDING else (value, given)
    return _SEPARATORS[operation].join(parts)
