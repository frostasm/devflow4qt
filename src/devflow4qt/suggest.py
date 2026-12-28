"""The commands of the tool that a message offers, for the shell of the user."""

import argparse
import os
import re
import shlex
import shutil
import sys
from collections.abc import Iterator, Mapping, Sequence
from contextlib import suppress
from dataclasses import dataclass, fields, replace
from pathlib import Path
from typing import Final, Self

from devflow4qt.build_choice import DEFAULT_BUILD, Build
from devflow4qt.cmake import read_cache
from devflow4qt.defines import define_options, values_of
from devflow4qt.folder import PLACE_VARIABLE, is_disposable, leads_into
from devflow4qt.output import COMMAND, shown
from devflow4qt.qt import path_as_cmake, real_path

IN_A_HOOK: Final = "PRE_COMMIT"  # what prek and pre-commit set for a hook
_TOOLCHAIN: Final = "CMAKE_TOOLCHAIN_FILE"
_COMPILERS: Final = ("CC", "CXX")
_OF_CMAKE: Final = "CMAKE_"  # how the names of its own variables begin
_LAUNCHER: Final = "_COMPILER_LAUNCHER"  # behind the name of a language
# How the variables end that name a folder of a package, as in `Qt6_ROOT` and `fmt_DIR`.
_OF_PACKAGES: Final = ("_ROOT", "_DIR")
# One of them says that a folder of the environment of the tool is in PATH only for this
# run: `uv run` and `uvx` set the first one, prek and pre-commit the other for a hook.
_ONLY_FOR_US: Final = ("UV", IN_A_HOOK)
# An environment that uv removes after the run, as with `uv run --with` or `--isolated`.
_TEMPORARY: Final = re.compile(r"/builds-v\d+/\.tmp")


@dataclass(frozen=True)
class Arguments:
    """What an offered command repeats of the run; one for every command of the tool.

    `--dry-run` is not among them: whoever pastes a line wants the build, unless the line
    only corrects what was typed.

    Attributes:
        command: The command, such as `build`.
        project: `--project` as the user has written it; None without it.
        preset: `--preset`.
        qt_path: `--qt-path` as the user has written it; None without it.
        defines: The `-D`, each as NAME=VALUE.
        jobs: `--jobs`; None without it.
        verbose: Whether there is `--verbose`.
        names: What the command works on, such as the names of tests.
        labels: Each `--label`.
        behind: The arguments of the program that the command starts, which stand
            behind `--`.
    """

    command: str
    project: Path | None = None
    preset: str = DEFAULT_BUILD
    qt_path: Path | None = None
    defines: Sequence[str] = ()
    jobs: int | None = None
    verbose: bool = False
    names: Sequence[str] = ()
    labels: Sequence[str] = ()
    behind: Sequence[str] = ()

    @classmethod
    def of(cls, options: argparse.Namespace) -> Self:
        """Return those of a run; an option that its command does not have is not given."""
        there = vars(options)
        names = (field.name for field in fields(cls))
        return cls(**{name: there[name] for name in names if name in there})


def suggest(arguments: Arguments, *, dry_run: bool = False) -> str:
    """Return the command line of a run for a message.

    Paths stay as the user has written them, so the line fits the folder where the user
    is.

    Args:
        arguments: Those of the run.
        dry_run: Whether it has `--dry-run`.
    """
    # When nothing starts the tool again, its name still tells what to run.
    words = [*(_start() or [COMMAND]), arguments.command]
    if arguments.project is not None:
        words += _option("--project", str(arguments.project))
    if arguments.preset != DEFAULT_BUILD:
        words += _option("--preset", arguments.preset)
    if arguments.qt_path is not None:
        words += _option("--qt-path", str(arguments.qt_path))
    words += define_options(arguments.defines)
    if arguments.jobs is not None:
        words += ["--jobs", str(arguments.jobs)]
    if arguments.verbose:
        words.append("--verbose")
    if dry_run:
        words.append("--dry-run")
    for label in arguments.labels:
        words += _option("--label", label)
    if any(name.startswith("-") for name in arguments.names):
        words.append("--")
    words += arguments.names
    if arguments.behind:
        words += ["--", *arguments.behind]
    return shlex.join(words)


def offered(line: str) -> str:
    """Return a command line for the end of a message, unless it does not fit in one line.

    Args:
        line: The line, such as that of `suggest()`.

    Returns:
        The line behind a colon; empty when a sign of it, such as a newline, cannot stand
        in the line of a message.
    """
    return f": {line}" if line.isprintable() else ""


def remove_and(chosen: Build, arguments: Arguments) -> str | None:
    """Return the line that removes a build folder and then runs the tool.

    When the user is in this folder, the line first changes into that of the project. In
    the place of `run` it only builds: the program could need a file that is removed.

    Args:
        chosen: What is built, and in which folder.
        arguments: Those of the run that follows, for the folder where the user is.

    Returns:
        The line; None when the tool may not show one that removes this folder, when the
        run that follows needs what is in it or cannot start, or when a sign of it cannot
        stand in the line of a message.
    """
    if arguments.command == "run":
        arguments = replace(arguments, command="build", names=(), behind=())
    here, folder, project = Path.cwd(), chosen.folder, chosen.project
    change, name = "", folder
    if here.is_relative_to(real_path(folder)):
        change = f"cd {shlex.quote(str(project))} && "
        arguments = _from_the_project(arguments, project)
    elif here.samefile(project):
        name = chosen.place
    if _start() is None or _needs(chosen, arguments):
        return None
    if not is_disposable(folder, project):
        return None
    # Without -f, `rm` asks for what nobody may write, as the objects of git.
    line = f"{change}rm -rf {shlex.quote(str(name))} && {suggest(arguments)}"
    return line if line.isprintable() else None


def what_goes(chosen: Build) -> str:
    """Return what every message says about the line of `remove_and`.

    Files of the user among those of the build cannot be told from what a build step has
    made, so the message is all that protects them.
    """
    place = shown(chosen.place)
    return f"which removes everything in {place}, also the variables set there"


def way_to_another_folder(chosen: Build) -> str:
    """Return what helps when a build folder must be neither used nor removed."""
    if chosen.preset:
        return f"give the preset {chosen.preset.name!r} another binaryDir"
    return "move that folder away"


def _start() -> list[str] | None:
    """Return the words with which the shell of the user starts this same tool.

    None when they cannot be known, because the environment of the tool is gone then.
    """
    own = real_path(Path(sys.executable).parent)
    folders = os.environ.get("PATH", "").split(os.pathsep)
    # A relative one leads elsewhere when the line changes the folder.
    folders = [folder for folder in folders if Path(folder).is_absolute()]
    if any(name in os.environ for name in _ONLY_FOR_US):
        folders = [folder for folder in folders if real_path(folder) != own]
    found = shutil.which(COMMAND, path=os.pathsep.join(folders))
    if found and real_path(found).parent == own:
        return [COMMAND]
    if _TEMPORARY.search(sys.executable):
        return None
    # Without -P a file of the project, such as json.py, would hide a module of Python.
    return [sys.executable, "-P", "-m", COMMAND]


def _option(name: str, value: str) -> list[str]:
    """Return an option; as one word when its value looks like an option itself."""
    return [f"{name}={value}"] if value.startswith("-") else [name, value]


def _from_the_project(arguments: Arguments, project: Path) -> Arguments:
    """Return the arguments for a user who changes into the folder of the project."""
    qt_path = arguments.qt_path
    return replace(
        arguments,
        project=arguments.project and project,
        qt_path=qt_path and _absolute(qt_path),
    )


def _absolute(path: Path) -> Path:
    """Return a path from the root, without the current folder in it that `..` leaves."""
    folder, parts = Path.cwd(), list(path.parts)
    while parts[:1] == [".."]:
        folder = folder.parent
        del parts[0]
    return folder.joinpath(*parts)


def _needs(chosen: Build, arguments: Arguments) -> bool:
    """Whether a run needs what is in the build folder, or gets there through it."""
    place = real_path(chosen.folder)
    paths = needed_paths(chosen, arguments, read_cache(chosen.folder))
    return any(leads_into(path, place) for path in paths)


def needed_paths(
    chosen: Build, arguments: Arguments, cache: Mapping[str, str] = {}
) -> Iterator[Path]:
    """Yield what can be a path of a run: its Python, its options and its variables.

    Also what an option replaces in the preset: the run after this one needs it again. Of
    the caller only the variables count that CMake itself reads.

    Args:
        chosen: What is built, and in which folder.
        arguments: Those of the run.
        cache: The values of the cache of the folder when the run needs what they name;
            not when every run begins with an empty folder.
    """
    yield Path(sys.executable)
    for path in (arguments.project, arguments.qt_path):
        if path is not None:
            yield Path.cwd() / path
    environment = {
        name: value for name, value in os.environ.items() if _is_read_by_cmake(name)
    }
    values = list(values_of(arguments.defines).items())
    if chosen.preset:
        environment |= chosen.preset.environment
        values += chosen.preset.values.items()
    for name, value in environment.items():
        yield from _paths_of(name, value, os.pathsep, chosen.project)
    values += [(_TOOLCHAIN, each.get(_TOOLCHAIN, "")) for each in (cache, environment)]
    for name, value in values:
        yield from _paths_of(name, value, ";", chosen.project)
        if name == _TOOLCHAIN and value:
            # CMake looks for it in the build folder first, and Conan writes it there. The
            # cache names the place of before when the folder was moved.
            below = value.removeprefix(f"{cache.get(PLACE_VARIABLE, '')}/")
            yield chosen.folder / below


def _is_read_by_cmake(name: str) -> bool:
    """Whether a variable of the caller can lead CMake to something for a new build."""
    return (
        name in _COMPILERS or name.startswith(_OF_CMAKE) or name.endswith(_OF_PACKAGES)
    )


def _paths_of(name: str, value: str, separator: str, project: Path) -> Iterator[Path]:
    """Yield what can be a path in a variable with which a build is configured.

    Args:
        name: The name of the variable.
        value: Its value.
        separator: What stands between the paths of a list.
        project: The folder of the project, where CMake runs.
    """
    yield from (path_as_cmake(project, item) for item in value.split(separator))
    is_launcher = name.startswith(_OF_CMAKE) and name.endswith(_LAUNCHER)
    if name in _COMPILERS or is_launcher:
        for word in _words(value):
            yield path_as_cmake(project, word)
            if found := shutil.which(word):
                yield Path(found)


def _words(command: str) -> Iterator[str]:
    """Yield what can be a program in the command of a compiler or of a launcher.

    The arguments follow the program, as in `ccache g++` or `"/opt/my gcc/g++" -m64`. In a
    launcher `;` stands between the words.
    """
    for part in (command, *command.split(";")):
        yield part
        yield from part.split()
        with suppress(ValueError):  # a quote without its end
            yield from shlex.split(part)
