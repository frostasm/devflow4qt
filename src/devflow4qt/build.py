"""The command `build`: configure a project and build it."""

import argparse
import os
import re
import shlex
import shutil
from collections.abc import Generator, Iterable, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Final

from devflow4qt.cmake import CACHE, Model, read_cache, read_model, request_model
from devflow4qt.folder import (
    BUILDS,
    PLACE_VARIABLE,
    RECORD,
    Content,
    Owner,
    Record,
    check_place,
    find_content,
    find_owner,
    home_of,
    is_disposable,
    locked,
    read_record,
    write_record,
)
from devflow4qt.output import COMMAND, Output, Status, ToolError, shown
from devflow4qt.presets import Preset, ask_preset, list_presets
from devflow4qt.process import Command, Value, Variable, ask, run
from devflow4qt.programs import Program, find_programs
from devflow4qt.qt import Qt, qts_of_files, real_path

SUMMARY: Final = "configure the project and build it"

_CMAKE: Final = "cmake"
_NINJA: Final = "ninja"
_DEFAULT_BUILD: Final = "dev"
# The build of the tool whose programs report their errors while they run.
_SANITIZED_BUILD: Final = "asan"
# The builds that the tool sets up itself, with their build types.
_BUILD_TYPES: Final = {
    _DEFAULT_BUILD: "Debug",
    "release": "Release",
    _SANITIZED_BUILD: "Debug",
}
_DEFINE_FORM: Final = "NAME=VALUE"

# The help of the command, beside its options.
DESCRIPTION: Final = """\
Configure a Qt 6 project with CMake and build it with Ninja.

It builds the project of the current folder, or of a folder above it, in the
folder build/NAME of the project, or in the one that the preset NAME of the
project names. It configures in every run and prints each command that it
starts, so plain CMake can work in the same folder. A build folder that is
already there keeps its settings, also one that plain CMake has made; those of
a preset count in every run. The Qt is the one that CMake finds. The first run
installs CMake and Ninja with uv into ~/.local/share/devflow4qt, or below
XDG_DATA_HOME.

Into a pipe or a file, CMake and Ninja are asked to leave out progress and
status messages; warnings, errors and the output of build steps stay. After a
build, the last line on standard error names the folder, build type and Qt.

The build asan of the tool is for finding errors: a program that it has built
reports memory errors, leaks, undefined behavior and wrong use of the standard
library while it runs."""
EXAMPLES: Final = f"""\
examples, in the folder of a project or below it:
  {COMMAND} build
      a Debug build in build/dev
  {COMMAND} build --preset release -j 4
      a Release build in build/release, with at most 4 jobs at the same time
  {COMMAND} build --preset asan
      a Debug build in build/asan, to find errors while its programs run
  {COMMAND} build -DBUILD_TESTING=OFF
      set a variable of CMake; it stays in build/dev
  {COMMAND} build --verbose >build.log 2>&1
      save a complete run, with all that CMake and Ninja print, in build.log
"""

# The variables of CMake for the settings of a new folder.
_GENERATOR: Final = "CMAKE_GENERATOR"
_BUILD_PROGRAM: Final = "CMAKE_MAKE_PROGRAM"
_BUILD_TYPE: Final = "CMAKE_BUILD_TYPE"
_RUN_PATH: Final = "CMAKE_INSTALL_RPATH_USE_LINK_PATH"
_NINJA_GENERATOR: Final = "Ninja"
# The variable of the environment with more folders where CMake looks for programs.
_PROGRAM_FOLDERS: Final = "CMAKE_PROGRAM_PATH"

# What a new cache of `asan` gets, and what each of its targets is searched for.
_SANITIZE: Final = "-fsanitize"
_SANITIZERS: Final = ("address", "undefined")
_ASSERTIONS: Final = "-D_GLIBCXX_ASSERTIONS"  # of the standard library of C++
_CXX_LANGUAGE: Final = "CXX"
_CHECKED_LANGUAGES: Final = ("C", _CXX_LANGUAGE)  # as CMake names them
# The compilers that `asan` takes, by the variables with which a caller names others.
_GCC: Final = {"CC": "gcc", "CXX": "g++"}
# The variables of CMake that name a compiler, or can do so.
_COMPILERS: Final = (
    "CMAKE_C_COMPILER",
    "CMAKE_CXX_COMPILER",
    "CMAKE_TOOLCHAIN_FILE",
)

# What lets CMake and Ninja print less when nobody watches.
_LOG_LEVEL: Final = "--log-level=NOTICE"
_QUIET: Final = ("--", "--quiet")
_QUIET_NINJA: Final = (1, 11)  # the first version that has --quiet


@dataclass(frozen=True)
class _Build:
    """What a run builds.

    Attributes:
        place: The build folder as CMake gets it, from the folder of the project.
        build_type: The build type of a new folder; empty with a preset, which counts
            as it is.
        preset: The preset of the project; None for a build of the tool.
        variables: The variables that configuring gets besides those of the caller.
        tool_build: The name of the build of the tool; empty with a preset.
    """

    place: Path
    build_type: str = ""
    preset: Preset | None = None
    variables: Mapping[str, Value] = field(default_factory=dict)
    tool_build: str = ""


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
    def keeps_settings(self) -> bool:
        """Whether the folder is configured as it is, without settings of the tool."""
        return self.content in (Content.ACCEPTED, Content.PLAIN)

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
        help="the build to make: a preset for configuring of the project, or else "
        "dev (a Debug build), release (a Release build) or asan (a Debug build that "
        "finds memory errors, leaks and undefined behavior) (default: %(default)s)",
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
    chosen = _choose_build(arguments.preset, project, programs, output)
    folder = project / chosen.place
    check_place(folder, project)
    with locked(folder, output) as lock:
        _check_owner(arguments, chosen, project)
        found = _look_into(folder, project)
        options = _configure_options(chosen, found, arguments.defines, ninja)
        if output.short:
            options.append(_LOG_LEVEL)
        with _kept_new(folder, found, project, arguments.defines):
            request_model(folder)
            variables = _configure_variables(chosen, found, options)
            command = Command((cmake, *options), project, variables)
            if run(command, output, lock=lock):
                raise _failure("configuring", chosen)
        model = read_model(folder)
        if model.several:
            # The folder stays new, so another generator can still be chosen for it.
            raise _several(chosen, model, cmake, project)
        qt = next(iter(qts_of_files(model.files)), None)
        write_record(folder, Record(project, accepted=True, qt=qt))
        if chosen.tool_build:
            _report_settings(chosen, model, output)
        options = _build_options(chosen, arguments.jobs)
        if output.short and _can_be_quiet(folder, model, project):
            options += _QUIET
        command = _build_command((cmake, *options), project, chosen.preset)
        if run(command, output, lock=lock):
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


def _choose_build(
    name: str, project: Path, programs: Mapping[str, Program], output: Output
) -> _Build:
    """Return the preset of the project with this name, or else the build of the tool."""
    cmake = programs[_CMAKE].path
    variables = _variables_for_presets(programs[_NINJA].path)
    preset = ask_preset(cmake, project, name, variables, output)
    if preset:
        if preset.untold:
            output.notice(
                f"the printed command for building leaves out {', '.join(preset.untold)} "
                f"of the preset {name!r}, because it is not certain which variables of "
                "the caller are in the values; set them yourself when you paste it"
            )
        place = preset.folder
        if place.is_relative_to(project):
            place = place.relative_to(project)
        return _Build(place, preset=preset, variables=variables)
    lines = list_presets(cmake, project, variables, output)
    presets = ", ".join(map(shown, lines))
    if name not in _BUILD_TYPES:
        choice = f"choose one of {', '.join(_BUILD_TYPES)}"
        if presets:
            choice += f", or a preset of the project: {presets}"
        raise ToolError(f"there is no build {name!r}; {choice}", Status.WRONG)
    if presets and name == _DEFAULT_BUILD:
        output.notice(
            f"the project has presets, but none is {name}, so this is the build of the "
            f"tool; choose one with --preset: {presets}"
        )
    return _Build(Path(BUILDS, name), _BUILD_TYPES[name], tool_build=name)


def _variables_for_presets(ninja: Path) -> dict[str, Value]:
    """Return the variables that give a preset without a generator the Ninja of the tool.

    CMake gets the same ones in every run, because a preset can use them, such as for the
    name of its folder. They change nothing for a preset with a generator.
    """
    variables: dict[str, Value] = {}
    if not os.environ.get(_GENERATOR):
        variables[_GENERATOR] = (_NINJA_GENERATOR,)
    if os.environ.get(_PROGRAM_FOLDERS):
        variables[_PROGRAM_FOLDERS] = (f"{ninja.parent}:", Variable(_PROGRAM_FOLDERS))
    else:
        variables[_PROGRAM_FOLDERS] = (str(ninja.parent),)
    return variables


def _check_owner(arguments: argparse.Namespace, chosen: _Build, project: Path) -> None:
    """Refuse a build folder that is not one of this project, or that was moved.

    It is called behind the lock. That changes nothing in a folder that is there, and a
    folder that is not there is never refused.

    Args:
        arguments: The options of the run.
        chosen: What is built.
        project: The folder of the project.

    Raises:
        ToolError: The folder is refused, or cannot be read.
    """
    folder = project / chosen.place
    cache, record = read_cache(folder), read_record(folder)
    another = (
        f"give the preset {chosen.preset.name!r} another binaryDir"
        if chosen.preset
        else "move that folder away"
    )
    match find_owner(folder, project, cache, record):
        case Owner.OURS | Owner.UNUSED:
            return
        case Owner.MOVED:
            command = _removal(arguments, chosen.place, project)
            helps = f"remove it and build again: {command}" if command else another
            message = (
                "the project or its build folder was moved or copied: CMake refuses "
                f"{shown(folder)}, which was configured as "
                f"{shown(cache[PLACE_VARIABLE])}; {helps}"
            )
        case Owner.OTHER_PROJECT:
            home = shown(str(home_of(cache, record)))
            message = (
                f"{shown(folder)} is the build folder of another project, {home}; "
                f"{another}"
            )
        case Owner.NOBODY:
            message = (
                f"{shown(folder)} is not empty, and no {CACHE} or {RECORD} in it says "
                f"which project it belongs to; {another}"
            )
    raise ToolError(message, Status.WRONG)


def _removal(arguments: argparse.Namespace, place: Path, project: Path) -> str | None:
    """Return the command that removes a build folder and builds again.

    Args:
        arguments: The options of the run.
        place: The build folder as CMake gets it, from the folder of the project.
        project: The folder of the project.

    Returns:
        The command for the folder where the user is; None when no command may be shown
        that removes the folder.
    """
    folder = project / place
    if not is_disposable(folder, project):
        return None
    if not Path.cwd().samefile(project):
        place = folder
    return f"rm -r {shlex.quote(str(place))} && {suggest(arguments)}"


def _look_into(folder: Path, project: Path) -> _Found:
    cache, record = read_cache(folder), read_record(folder)
    # Beside a cache of this project, a record of another one is left from before the
    # project was moved; nothing of it counts, also not its `-D`.
    if record and real_path(record.project) != real_path(project):
        record = None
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
    values: Mapping[str, str] = {}
    if chosen.preset:
        options = ["--preset", chosen.preset.name, *options]
        values = chosen.preset.values
    if found.is_retry:
        # CMake forgets the cache, so it gets the options of the failed runs again.
        options, cache = ["--fresh", *options], {}
        defines = _last_ones([*found.defines, *defines])
    there = {**cache, **values, **dict(map(_parts, defines))}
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
    if not found.keeps_settings:
        settings = {_BUILD_TYPE: chosen.build_type, _RUN_PATH: "ON"}
        if not generator and chosen.preset is None:
            generator = _NINJA_GENERATOR
            options += ["-G", generator]
    program = there.get(_BUILD_PROGRAM, "")
    if generator == _NINJA_GENERATOR and not shutil.which(program):  # none, or gone
        options.append(f"-D{_BUILD_PROGRAM}={ninja}")
    return options + [
        f"-D{name}={value}"
        for name, value in settings.items()
        if value and not there.get(name)
    ]


def _configure_variables(
    chosen: _Build, found: _Found, options: Sequence[str]
) -> Mapping[str, Value]:
    """Return the variables that configuring gets besides those of the caller.

    CMake reads those of the sanitizers only for what its cache does not have yet, so a
    folder that is configured as it is does not get them.

    Args:
        chosen: What is built.
        found: What is in its folder.
        options: The options of CMake for configuring.
    """
    if chosen.tool_build != _SANITIZED_BUILD or found.keeps_settings:
        return chosen.variables
    return {**chosen.variables, **_sanitizer_variables(options)}


def _sanitizer_variables(options: Sequence[str]) -> dict[str, Value]:
    """Return the variables by which CMake makes a new cache with the sanitizers."""
    variables: dict[str, Value] = {}
    # A compiler of the caller counts; an empty variable names none, also for CMake.
    # Another one beside it would bring its own version of the sanitizers.
    names = {_parts(option.removeprefix("-D"))[0] for option in options}
    named = any(map(os.environ.get, _GCC)) or not names.isdisjoint(_COMPILERS)
    if not named and all(map(shutil.which, _GCC.values())):
        variables = {name: (compiler,) for name, compiler in _GCC.items()}
    flags = f"{_SANITIZE}={','.join(_SANITIZERS)} -fno-omit-frame-pointer"
    added = {"CFLAGS": flags, "CXXFLAGS": f"{flags} {_ASSERTIONS}", "LDFLAGS": flags}
    for name, more in added.items():
        if os.environ.get(name):
            variables[name] = (Variable(name), f" {more}")
        else:
            variables[name] = (more,)
    return variables


def _report_settings(chosen: _Build, model: Model, output: Output) -> None:
    """Say what a build of the tool lacks of what its name says, whatever removed it."""
    place, name, wanted = shown(chosen.place), chosen.tool_build, chosen.build_type
    # CMake takes a build type in any case of letters.
    if model.build_type.casefold() != wanted.casefold():
        found = "has no build type"
        if model.build_type:
            found = f"is a {model.build_type} build"
        output.notice(
            f"{place} {found}, but {name} is a {wanted} build; "
            f"-D{_BUILD_TYPE}={wanted} sets it, unless the project sets its own"
        )
    if name == _SANITIZED_BUILD and (lacking := _first_without_checks(model)):
        target, options = lacking
        output.notice(
            f"{place} lacks checks of {name}: target {target} has files compiled "
            f"without {options}; only a new build folder gets them, and not where the "
            "project replaces the compiler flags"
        )


def _first_without_checks(model: Model) -> tuple[str, str] | None:
    """Return a target that lacks checks of `asan`, and the options that it lacks."""
    lacking: dict[str, set[str]] = {}
    for (target, language), texts in model.flags.items():
        if language in _CHECKED_LANGUAGES:
            for text in texts:
                lacking.setdefault(target, set()).update(_lacking(text, language))
    for target, checks in lacking.items():
        if checks:
            sanitizers = ",".join(name for name in _SANITIZERS if name in checks)
            options = [f"{_SANITIZE}={sanitizers}"] if sanitizers else []
            if _ASSERTIONS in checks:
                options.append(_ASSERTIONS)
            return target, " and ".join(options)
    return None


def _lacking(flags: str, language: str) -> set[str]:
    """Return the checks of `asan` that a file with these compiler flags is without."""
    words = flags.split()
    sanitizers: set[str] = set()
    for word in words:  # a later option wins
        option, _, value = word.partition("=")
        if option == _SANITIZE:
            sanitizers.update(value.split(","))
        elif option == "-fno-sanitize":
            off = value.split(",")
            sanitizers = set() if "all" in off else sanitizers.difference(off)
    lacking = set(_SANITIZERS) - sanitizers
    names = {word.partition("=")[0] for word in words}
    if language == _CXX_LANGUAGE and _ASSERTIONS not in names:
        lacking.add(_ASSERTIONS)
    return lacking


def _build_options(chosen: _Build, jobs: int | None) -> list[str]:
    options = ["--build", str(chosen.place)]
    return options if jobs is None else [*options, "-j", str(jobs)]


def _can_be_quiet(folder: Path, model: Model, project: Path) -> bool:
    """Whether the build program of a folder is a Ninja that has `--quiet`."""
    program = read_cache(folder).get(_BUILD_PROGRAM)
    if model.generator != _NINJA_GENERATOR or program is None:
        return False
    answer = ask(Command((program, "--version"), project))
    # Its version begins with two numbers, and can go on with letters.
    numbers = re.findall(r"\d+", answer.stdout)[:2]
    return tuple(map(int, numbers)) >= _QUIET_NINJA


def _build_command(
    args: tuple[str, ...], project: Path, preset: Preset | None
) -> Command:
    """Return a command that builds; `cmake --build` does not know the preset itself."""
    if preset is None:
        return Command(args, project)
    return Command(args, project, preset.changes, preset.untold)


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


def _several(chosen: _Build, model: Model, cmake: str, project: Path) -> ToolError:
    args = (cmake, "--build", str(chosen.place), "--config", model.build_type)
    command = _build_command(args, project, chosen.preset)
    return ToolError(
        f"{shown(chosen.place)} has several configurations, which this command does not "
        "build; choose another preset, or build one of them with CMake: "
        f"{command.text()}",
        Status.WRONG,
    )


def _success(chosen: _Build, model: Model, qt: Qt | None) -> str:
    build_type = model.build_type or "no build type"
    with_qt = f"with Qt {qt.version} in {shown(qt.folder)}" if qt else "without Qt 6"
    return f"built {shown(chosen.place)} ({build_type}) {with_qt}"
