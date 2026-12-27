"""The presets of a project, as CMake understands them."""

import json
import os
import re
import sys
from collections.abc import Callable, Generator, Mapping
from contextlib import contextmanager, suppress
from dataclasses import dataclass
from functools import partial
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Final, NamedTuple

from devflow4qt.folder import BUILDS, PRESETS
from devflow4qt.output import (
    COMMAND,
    Output,
    Status,
    ToolError,
    shown,
    unreadable,
)
from devflow4qt.process import Command, Value, Variable, ask
from devflow4qt.qt import real_path

_FILES: Final = (PRESETS, "CMakeUserPresets.json")
_QUESTION: Final = Path(__file__).with_name("data") / "ask.cmake"
# The variables that tell ask.cmake where to write the answer, and with which Python.
_ANSWER_FILE: Final = "DEVFLOW4QT_ASK_FILE"
_ANSWER_PYTHON: Final = "DEVFLOW4QT_ASK_PYTHON"
# What answer.py says when it could not write, with the reason.
_NOT_WRITTEN: Final = re.compile(rf"^{_ANSWER_FILE}: (.*)$", re.MULTILINE)
# Stands for the value of a variable of the caller. A shell knows no other names.
_MARK: Final = re.compile(r"<<([A-Za-z_][A-Za-z0-9_]*)>>")

type _Changes = Mapping[str, Value | None]


@dataclass(frozen=True)
class Preset:
    """A preset for configuring that CMake offers for a project on this computer.

    Attributes:
        name: Its name.
        folder: Its build folder: `build/NAME` in the project when it names none.
        values: The variables of CMake that it sets, also those without a value, and the
            few that CMake always has: `CMAKE_ROOT` and the paths of its programs.
        environment: The variables of the environment that it changes, as programs get
            them.
        changes: The same variables, with the variables of the caller in them only named.
        untold: Names in `changes` for which that is not possible, so that the value must
            not be shown.
    """

    name: str
    folder: Path
    values: Mapping[str, str]
    environment: Mapping[str, str]
    changes: Mapping[str, Value]
    untold: tuple[str, ...]


class _RefusedError(Exception):
    """CMake has not answered a question about a preset; the text is its error output."""


class _Answer(NamedTuple):
    """What CMake says about a preset.

    Attributes:
        folder: The build folder.
        values: The variables of CMake.
        environment: The variables of the environment.
    """

    folder: str
    values: dict[str, str]
    environment: dict[str, str]


def list_presets(
    cmake: Path, project: Path, changes: _Changes, output: Output
) -> list[str]:
    """Return what CMake says about the presets that it offers on this computer.

    Args:
        cmake: The program CMake.
        project: The folder of the project.
        changes: The variables that configuring with a preset gets too.
        output: Where the message of CMake goes when it fails.

    Returns:
        `"NAME"` or `"NAME" - TEXT` for each preset, only for messages: a name can hold
        quotes too. Empty in a project without presets.

    Raises:
        Stopped: A signal has asked the tool to stop.
        ToolError: CMake cannot read the presets.
    """
    if not _has_presets(project):
        return []
    command = Command((str(cmake), "--list-presets=configure"), project, changes)
    answer = ask(command)
    if answer.returncode != 0:
        output.failure(command.text(), answer.stderr)
        read_files(project)  # it names a file that is no valid JSON
        raise ToolError(
            "CMake cannot read the presets of the project; "
            "correct what it reports above",
            Status.WRONG,
        )
    # CMake pads the names to the same width.
    return [
        re.sub('" +- ', '" - ', line.strip(), count=1)
        for line in answer.stdout.splitlines()
        if line.startswith('  "')
    ]


def read_files(project: Path) -> tuple[list[str], bool]:
    """Read the files with the presets of a project without CMake.

    What is in the files that they include, and which conditions a preset has, only CMake
    can say.

    Args:
        project: The folder of the project.

    Returns:
        The names of the presets that are not hidden, and whether other files are included.

    Raises:
        ToolError: A file cannot be read or is no valid JSON.
    """
    names: list[str] = []
    has_includes = False
    for file in _FILES:
        content = _read_json(project / file)
        match content:
            case {"include": [_, *_]}:
                has_includes = True
        match content:
            case {"configurePresets": [*presets]}:
                names += filter(None, map(_offered_name, presets))
    return names, has_includes


def ask_preset(
    cmake: Path, project: Path, name: str, changes: _Changes, output: Output
) -> Preset | None:
    """Ask CMake what a preset sets; this makes no file in the project.

    Args:
        cmake: The program CMake.
        project: The folder of the project.
        name: The name of the preset.
        changes: The variables that configuring with this preset gets too.
        output: Where the message of CMake goes when it fails.

    Returns:
        The preset; None when CMake offers none with this name on this computer.

    Raises:
        Stopped: A signal has asked the tool to stop.
        ToolError: The presets or this one are wrong, or there is no place for a
            temporary folder.
    """
    # CMake ignores an empty name.
    if not name or not _has_presets(project):
        return None
    try:
        with _temporary_folder() as place:
            return _answers(cmake, project, name, changes, place)
    except _RefusedError as refused:
        message = str(refused)
    line = f'"{name}"'
    offered = list_presets(cmake, project, changes, output)
    if not any(text == line or text.startswith(f"{line} - ") for text in offered):
        return None
    command = Command((str(cmake), "--preset", name, "-N"), project, changes)
    output.failure(command.text(), message)
    raise ToolError(
        f"CMake does not take the preset {name!r}; correct what it reports above",
        Status.WRONG,
    )


def _has_presets(project: Path) -> bool:
    return any((project / file).exists() for file in _FILES)


def _read_json(path: Path) -> object:
    """Return the content of a JSON file; None when there is no such file."""
    try:
        return json.loads(path.read_bytes())
    except FileNotFoundError:
        return None
    except OSError as error:
        raise unreadable(error) from error
    except (ValueError, RecursionError) as error:  # the latter: nested too deep
        raise ToolError(
            f"{shown(path)} is no valid JSON: {error}; correct it", Status.WRONG
        ) from error


def _offered_name(preset: object) -> str | None:
    """Return the name of a preset in a file; None for a hidden one."""
    match preset:
        case {"hidden": True}:
            return None
        case {"name": str(name)}:
            return name
    return None


@contextmanager
def _temporary_folder() -> Generator[Path]:
    try:
        folder = TemporaryDirectory(prefix=f"{COMMAND}-")
    except OSError as error:
        raise _no_place("make", str(error.strerror)) from error
    with folder as name:
        yield Path(name)


def _no_place(action: str, reason: str) -> ToolError:
    """Return the end of a run that cannot use a temporary folder."""
    return ToolError(
        f"cannot {action} a temporary folder: {reason}; "
        "make room, or name another place with TMPDIR"
    )


def _answers(
    cmake: Path, project: Path, name: str, changes: _Changes, place: Path
) -> Preset:
    """Ask CMake about a preset.

    Args:
        cmake: The program CMake.
        project: The folder of the project.
        name: The name of the preset.
        changes: The variables that CMake gets besides those of the caller.
        place: An empty folder where it starts.

    Raises:
        _RefusedError: CMake has failed.
        ToolError: The preset names no build folder, and its own name cannot be one; or
            there is no room for an answer.
    """
    command = (str(cmake), "-S", str(project), "--preset", name)
    folder = Path(_question(command, place, changes).folder)
    if real_path(folder) == real_path(place):  # that is what CMake takes without one
        folder = project / _own_folder(name)
    # A folder that is not there has no cache, whose values would count too.
    alone = partial(_question, (*command, "-B", "unused"), place)
    answer = alone(changes)
    before = _environment(changes, os.environ)
    environment = {
        variable: value
        for variable, value in answer.environment.items()
        if before.get(variable) != value
    }
    parts, untold = _parts_of_values(environment, changes, alone)
    return Preset(
        name=name,
        folder=folder,
        values=answer.values,
        environment=environment,
        changes=parts,
        untold=untold,
    )


def _question(command: tuple[str, ...], place: Path, variables: _Changes) -> _Answer:
    """Return what a run of CMake with a preset has, without configuring anything.

    Args:
        command: CMake with the preset.
        place: The folder where it starts.
        variables: The variables that it gets besides those of the caller.

    Raises:
        _RefusedError: CMake has failed.
        ToolError: There is no room for the answer.
    """
    file = place / "answer.json"
    file.unlink(missing_ok=True)
    # A preset cannot change what `-D` sets. In the environment it could lead the answer,
    # with all variables of the caller, into a file of the user.
    own = (f"-D{_ANSWER_FILE}={file}", f"-D{_ANSWER_PYTHON}={sys.executable}")
    run = ask(Command((*command, *own, "-N", "-C", str(_QUESTION)), place, variables))
    if failure := _NOT_WRITTEN.search(run.stderr):
        raise _no_place("write into", failure[1])
    try:
        return _Answer(**json.loads(file.read_text(encoding="utf-8")))
    except (FileNotFoundError, ValueError):
        # The status does not tell it: with -N it is 0 also after an error in ask.cmake.
        raise _RefusedError(run.stderr) from None


def _own_folder(name: str) -> Path:
    """Return the build folder of a preset that names none."""
    if name == ".." or Path(name).name != name:
        raise ToolError(
            f"the preset {name!r} names no build folder, and "
            f"{shown(f'{BUILDS}/{name}')} is no place for one; give it a binaryDir",
            Status.WRONG,
        )
    return Path(BUILDS, name)


def _parts_of_values(
    values: Mapping[str, str],
    changes: _Changes,
    question: Callable[[_Changes], _Answer],
) -> tuple[dict[str, Value], tuple[str, ...]]:
    """Tell which variables of the caller the values of a preset are made of.

    Args:
        values: The variables that the preset changes.
        changes: The variables that CMake gets besides those of the caller.
        question: Returns what a preset makes of other variables of the environment.

    Returns:
        The parts of each value, and the names of those whose parts are not certain: their
        only part is the value.
    """
    if not values:
        return {}, ()
    # CMake puts each value together from marks instead of the values of the caller. A
    # condition of the preset sees the marks too, so only what can be a part gets one.
    caller = {
        name: f"<<{name}>>"
        if part and any(part in value for value in values.values())
        else part
        for name, part in os.environ.items()
    }
    marked = _environment(changes, caller)
    texts: Mapping[str, str] = {}
    with suppress(_RefusedError):
        texts = question({name: (text,) for name, text in marked.items()}).environment
    parts: dict[str, Value] = {}
    untold = []
    for name, value in values.items():
        # Every second piece is the name in a mark.
        pieces = enumerate(_MARK.split(texts.get(name, "")))
        parts[name] = tuple(
            Variable(piece) if index % 2 else piece for index, piece in pieces if piece
        )
        if _environment({name: parts[name]}, os.environ)[name] != value:
            parts[name] = (value,)
            untold.append(name)
    return parts, tuple(untold)


def _environment(changes: _Changes, caller: Mapping[str, str]) -> dict[str, str]:
    return Command((), Path(), changes).environment(caller)
