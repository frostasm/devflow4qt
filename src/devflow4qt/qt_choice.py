"""The Qt of a build: what names one, and whether CMake has taken it."""

import os
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Final

from devflow4qt.cmake import Model, is_not_found
from devflow4qt.missing import QtRequest, QtSearches
from devflow4qt.output import Status, ToolError, shown
from devflow4qt.presets import Preset
from devflow4qt.process import Value
from devflow4qt.qt import (
    FOLDER_VARIABLES,
    PREFIX_VARIABLE,
    ROOT_VARIABLES,
    Named,
    Qt,
    expected_qts,
    installed_qts,
    named_by,
    qt_below,
    qts_in,
    qts_of_cache,
    qts_of_files,
)

_OF_QT6, _OF_EITHER = FOLDER_VARIABLES
# In `-D` they have to lead to a Qt 6: CMake would take another one without a word. The
# others can name a Qt 5.
_LEAD_TO_A_QT: Final = (_OF_QT6, ROOT_VARIABLES[0])
# What helps after a refusal, when no command can be offered.
OR_NONE: Final = "name one that it accepts, or none"


class QtRefusedError(ToolError):
    """CMake has not taken a Qt that was named, or has taken two."""


@dataclass(frozen=True)
class Choice:
    """The names of a Qt that count for a run.

    Attributes:
        expected: Those of which CMake has to take one, as `expected_qts` returns them;
            empty when nobody has named a Qt.
        path: `--qt-path` as an absolute path in which links stay; None without it.
    """

    expected: Sequence[Named]
    path: Path | None

    @property
    def is_direct(self) -> bool:
        """Whether the names leave CMake no other Qt to take."""
        return any(name.direct for name in self.expected)

    @property
    def variables(self) -> dict[str, Value]:
        """The variables of the environment with which CMake finds a direct name.

        They count for both names in `find_package(QT NAMES Qt6 Qt5)`, win over
        `CMAKE_PREFIX_PATH`, and leave the other libraries alone.
        """
        if not self.is_direct:
            return {}
        folder = self.path or self.expected[0].qt.cmake_folder
        return dict.fromkeys(ROOT_VARIABLES, (str(folder),))


def choice_of_options(
    path: Path | None, values: Mapping[str, str], project: Path, run: str = ""
) -> Choice:
    """Return the names that are in the options of a run.

    Args:
        path: `--qt-path` as an absolute path.
        values: The variables of `-D`.
        project: The folder of the project, where CMake runs.
        run: Which run it was, for messages; empty for this one.

    Raises:
        ToolError: `--qt-path`, `Qt6_DIR` or `Qt6_ROOT` leads to no Qt 6, or two direct
            names lead to different ones.
    """
    named = []
    if path:
        qt = qt_below(path)
        if qt is None:
            raise _no_qt(f"--qt-path {shown(path)}{run}", path)
        named.append(Named(qt, f"--qt-path{run}", direct=True))
    for name, value in values.items():
        found = named_by(
            {name: value}, f"-D{name}{run}", environment=False, base=project
        )
        is_set = value and not is_not_found(value)
        if not found and is_set and name in _LEAD_TO_A_QT:
            raise _no_qt(f"-D{name}={shown(value)}{run}", project / value)
        named += found
    return Choice(expected_qts(named), path)


def choice_with_preset(choice: Choice, preset: Preset | None, project: Path) -> Choice:
    """Return the names of the options together with those of the preset, if there is one.

    Raises:
        ToolError: Two direct names lead to different Qts.
    """
    if preset is None:
        return choice
    by = f"the preset {preset.name!r}"
    # The preset has only passed them on.
    of_the_caller = map(Path, os.environ.get(PREFIX_VARIABLE, "").split(":"))
    named = [
        *choice.expected,
        *named_by(preset.values, by, environment=False, base=project),
        *named_by(
            preset.environment,
            by,
            environment=True,
            skip=set(of_the_caller),
            base=project,
        ),
    ]
    return replace(choice, expected=expected_qts(named))


def names_a_qt(name: str, value: str, project: Path, *, prefixes: bool) -> bool:
    """Whether a variable of `-D` is there to name a Qt.

    Args:
        name: The variable.
        value: Its value.
        project: The folder of the project, where CMake runs.
        prefixes: Whether a `CMAKE_PREFIX_PATH` with a Qt 6 counts too; it can also
            lead to other libraries.
    """
    if name == PREFIX_VARIABLE:
        named = named_by({name: value}, "", environment=False, base=project)
        return prefixes and bool(named)
    return name in FOLDER_VARIABLES + ROOT_VARIABLES


def check_taken(
    choice: Choice,
    model: Model | None,
    cache: Mapping[str, str],
    *,
    place: str,
    left: Sequence[Qt] | None,
    again: Callable[[Mapping[str, str]], str],
    searches: QtSearches,
    offer: Callable[[QtRequest], str | None],
) -> None:
    """Refuse the Qt that CMake has taken for a new folder when it is not a named one.

    Args:
        choice: What names a Qt.
        model: What CMake has generated; None after a failure.
        cache: The values of the cache after configuring.
        place: The build folder as a message shows it.
        left: The Qts that a failed run of plain CMake has left in the cache, which CMake
            keeps; None when there was no such run.
        again: Returns the command of this run with variables in the place of `--qt-path`.
        searches: The searches of CMake for Qt 6.
        offer: Prints the commands for the Qts of `~/Qt` that a search accepts.

    Raises:
        QtRefusedError: CMake has not taken a Qt that was named, or has taken two.
    """
    if model:
        taken = qts_of_files(model.files)
    else:
        # One that is not there, as in a preset for another computer, was not taken.
        taken = [qt for qt in qts_of_cache(cache) if qt.version]
    is_left = any(qt.is_same(old) for qt in taken for old in left or ())
    problem = _problem(choice, taken, place, is_left=is_left, configured=bool(model))
    failed = searches.failed
    if problem is None and choice.is_direct and failed:
        problem = not_accepted(choice, f"CMake has found no {failed} for {place}")
    if problem is None:
        return
    # Another way to name a Qt does not help with one that is too old.
    too_old = choice.is_direct and searches.rules_out(choice.expected[0].qt)
    if len(taken) > 1 and choice.is_direct:
        helps = (
            f"look for what names another one than {choice.expected[0].by} does, "
            "such as a variable of CMake or a path in CMakeLists.txt"
        )
    elif len(taken) > 1:
        helps = "name one of them with --qt-path"
    else:
        helps = (offer(failed) if failed and too_old else None) or OR_NONE
    if choice.is_direct and not too_old:
        helps += (
            "; if cmake_minimum_required of the project is below 3.12, run: "
            f"{again(_variables_of_cmake(choice, cache))}"
        )
    if left is not None:
        anew = f"configures {place} anew, so give the variables of plain CMake again with -D"
        if is_left:
            helps = f"run the command again, which {anew}"
        else:
            helps += f"; the next run {anew}"
    raise QtRefusedError(f"{problem}; {helps}")


def _problem(
    choice: Choice, taken: Sequence[Qt], place: str, *, is_left: bool, configured: bool
) -> str | None:
    """Return what is wrong with the Qts that CMake has taken; None when nothing is."""
    if len(taken) > 1:
        both = " and ".join(map(str, taken))
        return f"CMake has taken {both} for one build in {place}"
    if taken:
        if not choice.expected or any(
            name.qt.is_same(taken[0]) for name in choice.expected
        ):
            return None
        reason = f"CMake has taken {taken[0]} for {place}"
        if is_left:
            reason = f"{place} has {taken[0]} from plain CMake"
    elif configured and choice.is_direct:
        reason = f"CMake has configured {place} without Qt 6"
    else:
        return None
    return not_accepted(choice, reason)


def not_accepted(choice: Choice, reason: str) -> str:
    """Return what is wrong when the project has not taken the named Qt."""
    named = ", ".join(f"{name.qt} (named by {name.by})" for name in choice.expected)
    return f"the project did not accept {named}: {reason}"


def _variables_of_cmake(choice: Choice, cache: Mapping[str, str]) -> dict[str, str]:
    """Return the variables that name a Qt also in a project with an old policy.

    CMake looks for `QT`, and so has `QT_DIR` in its cache, only in a project with
    `find_package(QT NAMES Qt6 Qt5)`; it would warn about this variable in another one.
    """
    names = [_OF_QT6, _OF_EITHER] if _OF_EITHER in cache else [_OF_QT6]
    return dict.fromkeys(names, str(choice.expected[0].qt.cmake_folder))


def _no_qt(name: str, folder: Path) -> ToolError:
    """Return the end of a run that names a folder without a Qt 6."""
    near = qts_in(folder) or installed_qts(Path.home())
    helps = "name the folder that holds lib/cmake/Qt6 with --qt-path"
    if near:
        folders = " or ".join(shown(qt.folder) for qt in near)
        helps = f"name one with --qt-path: {folders}"
    return ToolError(f"{name} leads to no Qt 6; {helps}", Status.WRONG)
