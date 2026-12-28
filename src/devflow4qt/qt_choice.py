"""The Qt of a build: what names one, and whether CMake has taken it."""

import os
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Final

from devflow4qt.cmake import CACHE, Model, is_not_found
from devflow4qt.defines import name_and_value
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
    qt_at,
    qt_below,
    qt_of_cache,
    qts_in,
    qts_of_cache,
    qts_of_files,
)
from devflow4qt.suggest import offered

_OF_QT6, _OF_EITHER = FOLDER_VARIABLES
# In `-D` they have to lead to a Qt 6: CMake would take another one without a word. The
# others can name a Qt 5.
_LEAD_TO_A_QT: Final = (_OF_QT6, ROOT_VARIABLES[0])
# What helps after a refusal, when no command can be offered.
_NAME_ONE: Final = "name one that it accepts"


class QtRefusedError(ToolError):
    """CMake has taken another Qt than the right one, or two, or none."""

    def __init__(
        self, problem: str, lost: str, helps: str, status: Status = Status.FAILED
    ) -> None:
        """Say what is wrong with the Qt.

        Args:
            problem: What CMake has taken, or not.
            lost: What of this run gets lost; empty for nothing.
            helps: How the right Qt can be named, such as a command.
            status: The exit status of the tool.
        """
        reason = "; ".join(filter(None, (problem, lost)))
        super().__init__(
            f"{reason}; {helps}", status, reason=reason, needs_other_arguments=True
        )


@dataclass(frozen=True)
class Choice:
    """The names of a Qt that count for a run.

    Attributes:
        expected: Those of which CMake has to take one, as `expected_qts` returns them;
            empty when nobody has named a Qt.
        path: `--qt-path` as an absolute path in which links stay; None without it.
        of_preset: What the preset names in a run without options.
        is_optional: Whether CMake may also take no Qt at all, because the user has named
            none for this build.
    """

    expected: Sequence[Named]
    path: Path | None
    of_preset: Sequence[Named] = ()
    is_optional: bool = False

    @property
    def is_direct(self) -> bool:
        """Whether the names leave CMake no other Qt to take."""
        return any(name.direct for name in self.expected)

    def names(self, qt: Qt) -> bool:
        """Whether this Qt is one of which CMake has to take one."""
        return any(name.qt.is_same(qt) for name in self.expected)

    @property
    def certain(self) -> Named | None:
        """The Qt that CMake has to take; None when that is open before it runs."""
        return self.expected[0] if self.is_direct and not self.is_optional else None

    @property
    def what_helps(self) -> str:
        """What helps when the project does not take the named Qt."""
        return (
            f"{_NAME_ONE} with --qt-path"
            if self.is_optional
            else f"{_NAME_ONE}, or none"
        )

    @property
    def variables(self) -> dict[str, Value]:
        """The variables of the environment with which CMake finds a direct name.

        They count for both names in `find_package(QT NAMES Qt6 Qt5)`, win over
        `CMAKE_PREFIX_PATH`, and leave the other libraries alone.
        """
        if not self.is_direct:
            return {}
        return _handing_over(self.expected[0].qt)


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


def choice_with_preset(
    choice: Choice, preset: Preset | None, given: Collection[str], project: Path
) -> Choice:
    """Return the names of the options together with those of the preset, if there is one.

    Args:
        choice: The names in the options.
        preset: The preset.
        given: The variables of `-D`, which replace those of the preset.
        project: The folder of the project, where CMake runs.

    Raises:
        ToolError: Two direct names lead to different Qts.
    """
    if preset is None:
        return choice
    by = f"the preset {preset.name!r}"
    # The preset has only passed them on.
    of_the_caller = map(Path, os.environ.get(PREFIX_VARIABLE, "").split(":"))
    of_environment = named_by(
        preset.environment,
        by,
        environment=True,
        skip=set(of_the_caller),
        base=project,
    )

    def named(values: Mapping[str, str]) -> list[Named]:
        return named_by(values, by, environment=False, base=project) + of_environment

    left = {name: value for name, value in preset.values.items() if name not in given}
    return replace(
        choice,
        expected=expected_qts([*choice.expected, *named(left)]),
        of_preset=named(preset.values),
    )


def defines_without_qt(
    defines: Iterable[str], project: Path, *, prefixes: bool = False
) -> tuple[str, ...]:
    """Return the `-D` that name no Qt, also one that takes back a name of a preset.

    Args:
        defines: The `-D`, each as NAME=VALUE.
        project: The folder of the project, where CMake runs.
        prefixes: Whether the folders with a Qt 6 in `CMAKE_PREFIX_PATH` are left out
            too; the others in it stay, which can lead to other libraries.
    """
    others = []
    for define in defines:
        name, value = name_and_value(define)
        is_set = value and not is_not_found(value)
        if is_set and name in FOLDER_VARIABLES + ROOT_VARIABLES:
            continue
        if is_set and name == PREFIX_VARIABLE and prefixes:
            left = _folders_without_qt(value, project)
            if not left:
                continue
            others.append(f"{define.partition('=')[0]}={left}")
        else:
            others.append(define)
    return tuple(others)


def _folders_without_qt(value: str, project: Path) -> str:
    """Return a `CMAKE_PREFIX_PATH` of `-D` without the folders that have a Qt 6."""

    def has_qt(folder: str) -> bool:
        values = {PREFIX_VARIABLE: folder}
        return bool(named_by(values, "", environment=False, base=project))

    return ";".join(folder for folder in value.split(";") if not has_qt(folder))


@dataclass(frozen=True)
class KeptQt:
    """The Qt of a build folder, which stays because files made with it are there.

    Attributes:
        qt: The Qt; it can be gone.
        choice: What names a Qt in this run.
        earlier: `--qt-path` of an earlier run; None without it. A link can lead to
            another Qt since then.
        place: The build folder as a message shows it.
        build_with: Returns the way to a build with another Qt.
    """

    qt: Qt
    choice: Choice
    earlier: Path | None
    place: str
    build_with: Callable[[Qt], str]

    @property
    def _is_there(self) -> bool:
        now = qt_at(self.qt.cmake_folder)
        return now is not None and now.is_same(self.qt)

    @property
    def certain(self) -> Named | None:
        """The Qt as one that the folder names; None when it is gone."""
        by = f"{self.place}, which keeps its Qt"
        return Named(self.qt, by, direct=True) if self._is_there else None

    @property
    def variables(self) -> dict[str, Value]:
        """The variables of the environment with which CMake finds this Qt again.

        The cache leads CMake to it only for what was searched for before, and only when
        this has succeeded. All other searches would follow the variables of the caller.
        A link in `--qt-path` stays one, as in the cache.
        """
        path = self.choice.path or self.earlier
        named = qt_below(path) if path else None
        return _handing_over(named if named and named.is_same(self.qt) else self.qt)

    def check_names(self, cache: Mapping[str, str]) -> None:
        """Refuse another Qt before CMake is started.

        Args:
            cache: The values of the cache of the folder.

        Raises:
            ToolError: The cache, this run, or else the earlier one names only another Qt.
        """
        to_keep = ""
        others = [
            Named(qt, f"its {CACHE}", direct=True)
            for name in FOLDER_VARIABLES
            if (qt := qt_of_cache(cache, name))
            and qt.version
            and not qt.is_same(self.qt)
        ]
        named = self.choice.expected
        if not others and named:
            if any(name.qt.is_same(self.qt) for name in named):
                return
            others, to_keep = list(named), _without_names(self.choice, self.qt)
        elif (
            not others
            and self.earlier
            and (qt := qt_below(self.earlier))
            and not qt.is_same(self.qt)
        ):
            others = [Named(qt, "--qt-path of an earlier run", direct=True)]
            to_keep = f"name {shown(self.qt.folder)} with --qt-path"
        if not others:
            return
        names = ", ".join(
            dict.fromkeys(f"{name.by} names {name.qt}" for name in others)
        )
        ways = [self.build_with((named or others)[0].qt)]
        has = f"{self.place} has {self.qt}"
        if not self._is_there:
            has += ", which is gone"
        elif to_keep:
            ways.insert(0, f"{to_keep} to keep the Qt of the folder")
        raise ToolError(f"{has}, but {names}; {', or '.join(ways)}", Status.WRONG)

    def check_taken(
        self, model: Model | None, cache: Mapping[str, str], lost: str
    ) -> None:
        """Refuse another Qt that CMake has taken.

        Args:
            model: What CMake has generated; None after a failure.
            cache: The values of the cache after configuring.
            lost: What of this run gets lost with a refusal; empty for nothing.

        Raises:
            QtRefusedError: CMake has taken another Qt, or none although one was named.
        """
        choice, taken = self.choice, _taken(model, cache)
        others = [qt for qt in taken if not qt.is_same(self.qt)]
        if not others:
            is_configured = model is not None
            problem = _problem(choice, taken, self.place, configured=is_configured)
            if problem is None:
                return
            way = f"{_without_names(choice, None)} to build without Qt 6"
        else:
            both = " and ".join(map(str, taken))
            problem = f"CMake has taken {both} for {self.place}, "
            if not self._is_there:
                problem += f"whose {self.qt} is gone"
                way = "put that Qt back"
            else:
                problem += f"which has {self.qt}"
                way = f"let the project take Qt {self.qt.version} again"
            way += f", or {self.build_with(others[0])}"
        raise QtRefusedError(problem, lost, way)


def check_taken(
    choice: Choice,
    model: Model | None,
    cache: Mapping[str, str],
    *,
    place: str,
    lost: str,
    variable: Callable[[Qt], str | None],
    with_path: Callable[[Qt], str],
    again: Callable[[], str | None],
    searches: QtSearches,
    offer: Callable[[QtRequest], str | None],
) -> None:
    """Refuse the Qt that CMake has taken for a folder without one when it was not named.

    Args:
        choice: What names a Qt.
        model: What CMake has generated; None after a failure.
        cache: The values of the cache after configuring.
        place: The build folder as a message shows it.
        lost: What of this run gets lost with a refusal; empty for nothing.
        variable: Returns the variable of the caller that leads CMake to a Qt.
        with_path: Returns the command that names a Qt with `--qt-path`.
        again: Returns the command by which an old project takes the named Qt too; None
            when this run was already told so.
        searches: The searches of CMake for Qt 6.
        offer: Prints the commands for the Qts of `~/Qt` that a search accepts.

    Raises:
        QtRefusedError: CMake has not taken a Qt that was named, or has taken two.
    """
    taken = _taken(model, cache)
    problem = _problem(choice, taken, place, configured=bool(model))
    failed = searches.failed
    if problem is None and choice.is_direct and failed:
        problem = _not_accepted(choice, f"CMake has found no {failed} for {place}")
    if problem is None:
        return
    others = [qt for qt in taken if not choice.names(qt)]
    hidden = _hidden_name(choice, searches)
    if hidden and len(others) == 1 and (by := variable(others[0])):
        reason = f"because the variable {by} of the caller leads to"
        if len(taken) > 1:
            problem = f"{problem}, {reason} Qt {others[0].version}"
        else:
            problem = f"CMake has taken {taken[0]} for {place} instead of {hidden}, "
            problem += f"{reason} it"
        line = offered(with_path(hidden.qt))
        way = f"run{line}" if line else "name it with --qt-path"
        helps = f"to build with Qt {hidden.qt.version}, {way}"
        raise QtRefusedError(problem, lost, helps)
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
        helps = (offer(failed) if failed and too_old else None) or choice.what_helps
    command = again() if choice.is_direct and not too_old else None
    if command and (line := offered(command)):
        helps += f"; if cmake_minimum_required of the project is below 3.12, run{line}"
    raise QtRefusedError(problem, lost, helps)


def _hidden_name(choice: Choice, searches: QtSearches) -> Named | None:
    """Return a name that CMake has maybe not looked at, because a variable wins.

    That can only be one in `CMAKE_PREFIX_PATH`, and none that a search has ruled out.
    """
    if choice.is_direct:
        return None
    names = (name for name in choice.expected if not searches.rules_out(name.qt))
    return next(names, None)


def variable_of_the_caller(qt: Qt, preset: Preset | None, project: Path) -> str | None:
    """Return the variable of the caller that leads CMake to a Qt; None without one.

    Args:
        qt: The Qt.
        preset: The preset, which can replace a variable of the caller.
        project: The folder of the project, where CMake runs.
    """
    replaced = preset.environment if preset else {}
    for name in ROOT_VARIABLES + FOLDER_VARIABLES:
        values = {name: os.environ.get(name, "")}
        named = named_by(values, name, environment=True, base=project)
        if name not in replaced and any(found.qt.is_same(qt) for found in named):
            return name
    return None


def no_qt_found(
    choice: Choice,
    searches: QtSearches,
    *,
    place: str,
    lost: str,
    offer: Callable[[QtRequest], str | None],
) -> QtRefusedError | None:
    """Return the end of a run in which a required search for Qt 6 has found none.

    Args:
        choice: What names a Qt.
        searches: The searches of CMake for Qt 6.
        place: The build folder as a message shows it.
        lost: What of this run gets lost; empty for nothing.
        offer: Prints the commands for the Qts of `~/Qt` that a search accepts.

    Returns:
        The error; None when the run shows no such search.
    """
    request = searches.failed
    if request is None:
        return None
    wanted = f"CMake has found no {request} for {place}"
    if choice.is_direct:
        status, wanted = Status.FAILED, _not_accepted(choice, wanted)
        too_old = searches.rules_out(choice.expected[0].qt)
        helps = (offer(request) if too_old else None) or choice.what_helps
    else:
        status = Status.MISSING
        helps = offer(request) or (
            f"install {request} and name its folder with --qt-path"
        )
    return QtRefusedError(wanted, lost, helps, status)


def _taken(model: Model | None, cache: Mapping[str, str]) -> list[Qt]:
    """Return the Qts that CMake has taken, by the best proof that there is."""
    if model:
        return qts_of_files(model.files)
    # One that is not there, as in a preset for another computer, was not taken.
    return [qt for qt in qts_of_cache(cache) if qt.version]


def _problem(
    choice: Choice, taken: Sequence[Qt], place: str, *, configured: bool
) -> str | None:
    """Return what is wrong with the Qts that CMake has taken; None when nothing is."""
    if len(taken) > 1:
        both = " and ".join(map(str, taken))
        return f"CMake has taken {both} for one build in {place}"
    if taken:
        if not choice.expected or choice.names(taken[0]):
            return None
        reason = f"CMake has taken {taken[0]} for {place}"
    elif configured and choice.certain:
        reason = f"CMake has configured {place} without Qt 6"
    else:
        return None
    return _not_accepted(choice, reason)


def _not_accepted(choice: Choice, reason: str) -> str:
    """Return what is wrong when the project has not taken the named Qt."""
    named = ", ".join(map(str, choice.expected))
    return f"the project did not accept {named}: {reason}"


def _without_names(choice: Choice, qt: Qt | None) -> str:
    """Return what a user does so that a run names no other Qt than this one.

    Args:
        choice: The names of a Qt in this run.
        qt: The Qt; with None the run may name one only in `CMAKE_PREFIX_PATH`.
    """
    names = dict.fromkeys(name.by for name in choice.expected)
    options = [name for name in names if name.startswith("-")]
    ways = [f"leave out {' and '.join(options)}"] if options else []
    # Without the options, all that the preset names counts again.
    left = [name for name in choice.of_preset if name.direct]
    if qt and not left:
        left = list(choice.of_preset)
    if left and not (qt and any(name.qt.is_same(qt) for name in left)):
        ways.append(f"take it out of {left[0].by}")
    return " and ".join(ways)


def _handing_over(qt: Qt) -> dict[str, Value]:
    """Return the variables of the environment with which CMake finds a Qt.

    They have the folder below which its tools are too, packages of their own. CMake would
    not find these from the folder of `Qt6Config.cmake`, and then take those of another Qt
    to which the variables of the caller lead. When that folder has several Qts, only the
    other one names this one.
    """
    found = qt_below(qt.folder)
    folder = qt.folder if found and found.is_same(qt) else qt.cmake_folder
    return dict.fromkeys(ROOT_VARIABLES, (str(folder),))


def _no_qt(name: str, folder: Path) -> ToolError:
    """Return the end of a run that names a folder without a Qt 6."""
    near = qts_in(folder) or installed_qts(Path.home())
    helps = "name the folder that holds lib/cmake/Qt6 with --qt-path"
    if near:
        folders = " or ".join(shown(qt.folder) for qt in near)
        helps = f"name one with --qt-path: {folders}"
    return ToolError(f"{name} leads to no Qt 6; {helps}", Status.WRONG)
