"""The command `build`: configure a project and build it."""

import argparse
import shlex
import shutil
from collections.abc import Generator, Iterable, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Final

from devflow4qt.cmake import CACHE, Model, read_cache, read_model, request_model
from devflow4qt.folder import (
    Content,
    Record,
    find_content,
    locked,
    read_record,
    write_record,
)
from devflow4qt.output import COMMAND, Output, Status, ToolError, shown
from devflow4qt.process import Command, run
from devflow4qt.programs import find_programs
from devflow4qt.qt import Qt, qts_of_files

SUMMARY: Final = "configure the project and build it"

_CMAKE: Final = "cmake"
_NINJA: Final = "ninja"
_DEFAULT_BUILD: Final = "dev"
# The builds that the tool sets up itself, with their build types.
_BUILD_TYPES: Final = {_DEFAULT_BUILD: "Debug", "release": "Release"}
_DEFINE_FORM: Final = "NAME=VALUE"

# The variables of CMake for the settings of a new folder.
_GENERATOR: Final = "CMAKE_GENERATOR"
_BUILD_PROGRAM: Final = "CMAKE_MAKE_PROGRAM"
_BUILD_TYPE: Final = "CMAKE_BUILD_TYPE"
_RUN_PATH: Final = "CMAKE_INSTALL_RPATH_USE_LINK_PATH"
_NINJA_GENERATOR: Final = "Ninja"


@dataclass(frozen=True)
class _Build:
    """What a run builds.

    Attributes:
        place: The build folder as CMake gets it, from the folder of the project.
        build_type: The build type of a new folder.
    """

    place: Path
    build_type: str


@dataclass(frozen=True)
class _Found:
    """What a run has found in its build folder.

    Attributes:
        content: What is in it.
        cache: The values of its cache.
        record: Its record.
    """

    content: Content
    cache: Mapping[str, str]
    record: Record | None

    @property
    def is_new(self) -> bool:
        """Whether CMake has not configured the folder yet with a Qt that counts."""
        return self.content in (Content.NEW, Content.TRIED, Content.PLAIN_FAILED)

    @property
    def is_retry(self) -> bool:
        """Whether a run has failed here, and nobody has changed its cache since."""
        return self.record is not None and self.content in (Content.NEW, Content.TRIED)

    @property
    def defines(self) -> tuple[str, ...]:
        """The `-D` of the failed runs."""
        return self.record.defines if self.record else ()


def add_arguments(parser: argparse.ArgumentParser) -> None:
    """Add the options that only this command has."""
    parser.add_argument(
        "--preset",
        metavar="NAME",
        default=_DEFAULT_BUILD,
        help=f"the build to make, one of {', '.join(_BUILD_TYPES)} "
        "(default: %(default)s)",
    )
    parser.add_argument(
        "-D",
        dest="defines",
        metavar=_DEFINE_FORM,
        action="append",
        type=_define,
        default=[],
        help="set a variable of CMake, which stays in the build folder; "
        "can be given several times (default: none)",
    )


def build(arguments: argparse.Namespace, project: Path, output: Output) -> str:
    """Configure the project and build it.

    Args:
        arguments: The options of the command.
        project: The folder of the project.
        output: Where the commands and notices go.

    Returns:
        The last line: what was built, and with which Qt.

    Raises:
        Stopped: A signal has asked the tool to stop.
        ToolError: A setting is wrong, something is missing, or configuring or building
            has failed.
    """
    programs = find_programs((_CMAKE, _NINJA), project, output)
    cmake, ninja = (str(programs[name].path) for name in (_CMAKE, _NINJA))
    chosen = _choose_build(arguments.preset)
    folder = project / chosen.place
    with locked(folder, output) as lock:
        found = _look_into(folder)
        options = _configure_options(chosen, found, arguments.defines, ninja)
        with _kept_new(folder, found, project, arguments.defines):
            request_model(folder)
            if run(Command((cmake, *options), project), output, lock=lock):
                raise _failure("configuring", chosen)
        model = read_model(folder)
        qt = next(iter(qts_of_files(model.files)), None)
        write_record(folder, Record(project, accepted=True, qt=qt))
        options = _build_options(chosen, arguments.jobs)
        if run(Command((cmake, *options), project), output, lock=lock):
            raise _failure("building", chosen)
    return _success(chosen, model, qt)


def suggest(arguments: argparse.Namespace, **changes: object) -> str:
    """Return the command line of a run for a message, with some options changed.

    Paths stay as the user has written them, so the line fits the folder where the user
    is. `--dry-run` is left out: whoever pastes the line wants the build.

    Args:
        arguments: The options of the run.
        changes: New values of options by their names in `arguments`.
    """
    options = argparse.Namespace(**{**vars(arguments), **changes})
    words = [COMMAND, options.command]
    if options.project is not None:
        words += ["--project", str(options.project)]
    if options.preset != _DEFAULT_BUILD:
        words += ["--preset", options.preset]
    words += _define_options(options.defines)
    if options.jobs is not None:
        words += ["--jobs", str(options.jobs)]
    if options.verbose:
        words.append("--verbose")
    return shlex.join(words)


def _choose_build(name: str) -> _Build:
    if name not in _BUILD_TYPES:
        raise ToolError(
            f"there is no build {name!r}; choose one of {', '.join(_BUILD_TYPES)}",
            Status.WRONG,
        )
    return _Build(Path("build", name), _BUILD_TYPES[name])


def _look_into(folder: Path) -> _Found:
    cache, record = read_cache(folder), read_record(folder)
    return _Found(find_content(folder, cache, record), cache, record)


def _configure_options(
    chosen: _Build, found: _Found, defines: Sequence[str], ninja: str
) -> list[str]:
    """Return the options of CMake for configuring.

    Args:
        chosen: What is built.
        found: What is in its folder.
        defines: The `-D` of this run.
        ninja: The Ninja of the tool.
    """
    options, cache = ["-B", str(chosen.place)], found.cache
    if found.is_retry:
        # CMake forgets the cache, so it gets the options of the failed runs again.
        options, cache = ["--fresh", *options], {}
        defines = _last_ones([*found.defines, *defines])
    there = {**cache, **dict(map(_parts, defines))}
    options += _settings(chosen, found, there, ninja)
    return options + _define_options(defines)


def _settings(
    chosen: _Build, found: _Found, there: Mapping[str, str], ninja: str
) -> list[str]:
    """Return the options for the settings of the tool that count for this run.

    Args:
        chosen: What is built.
        found: What is in its folder.
        there: The variables that have a value without the tool; an empty one is none.
        ninja: The Ninja of the tool.
    """
    options: list[str] = []
    settings: dict[str, str] = {}
    generator = there.get(_GENERATOR)
    if found.content not in (Content.ACCEPTED, Content.PLAIN):
        settings = {_BUILD_TYPE: chosen.build_type, _RUN_PATH: "ON"}
        if not generator:
            generator = _NINJA_GENERATOR
            options += ["-G", generator]
    program = there.get(_BUILD_PROGRAM, "")
    if generator == _NINJA_GENERATOR and not shutil.which(program):  # none, or gone
        options.append(f"-D{_BUILD_PROGRAM}={ninja}")
    return options + [
        f"-D{name}={value}" for name, value in settings.items() if not there.get(name)
    ]


def _build_options(chosen: _Build, jobs: int | None) -> list[str]:
    options = ["--build", str(chosen.place)]
    return options if jobs is None else [*options, "-j", str(jobs)]


@contextmanager
def _kept_new(
    folder: Path, found: _Found, project: Path, defines: Sequence[str]
) -> Generator[None]:
    """Let a new folder stay new, however configuring ends inside.

    The record is there before CMake starts, so a run that is killed leaves a folder that
    belongs to the project. Only a record that is written afterwards accepts the folder.

    Args:
        folder: The build folder.
        found: What was in it; one that is not new keeps its record.
        project: The folder of the project.
        defines: The `-D` of this run.
    """
    if not found.is_new:
        yield
        return
    tried = Record(
        project,
        accepted=False,
        defines=_last_ones([*found.defines, *defines]),
        cache_time=found.record.cache_time if found.record else 0,
    )
    write_record(folder, tried)
    try:
        yield
    finally:
        # A cache with variables from plain CMake stays one of plain CMake: the next run
        # must not forget them.
        if found.content is not Content.PLAIN_FAILED:
            write_record(folder, replace(tried, cache_time=_cache_time(folder)))


def _cache_time(folder: Path) -> int:
    """Return when the cache of a folder was changed; 0 without a cache."""
    try:
        return (folder / CACHE).stat().st_mtime_ns
    except FileNotFoundError:
        return 0


def _define(text: str) -> str:
    """Accept the value of `-D`."""
    if "=" in text and _parts(text)[0]:
        return text
    raise argparse.ArgumentTypeError(f"it has to be {_DEFINE_FORM}, not {text!r}")


def _parts(define: str) -> tuple[str, str]:
    """Return the variable and the value of NAME=VALUE or NAME:TYPE=VALUE."""
    name, _, value = define.partition("=")
    return name.partition(":")[0], value


def _last_ones(defines: Iterable[str]) -> tuple[str, ...]:
    """Return the values that count: the last one for each variable."""
    return tuple({_parts(define)[0]: define for define in defines}.values())


def _define_options(defines: Iterable[str]) -> list[str]:
    return [f"-D{define}" for define in defines]


def _failure(step: str, chosen: _Build) -> ToolError:
    return ToolError(
        f"{step} {shown(chosen.place)} with CMake failed; "
        "correct what is reported above and run the command again"
    )


def _success(chosen: _Build, model: Model, qt: Qt | None) -> str:
    build_type = model.build_type or "no build type"
    with_qt = f"with Qt {qt.version} in {shown(qt.folder)}" if qt else "without Qt 6"
    return f"built {shown(chosen.place)} ({build_type}) {with_qt}"
