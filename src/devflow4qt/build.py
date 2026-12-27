"""The command `build`: configure a project and build it."""

import argparse
import os
import re
import shlex
import shutil
from collections.abc import Callable, Generator, Iterable, Mapping, Sequence
from contextlib import contextmanager, nullcontext
from dataclasses import dataclass, field, replace
from functools import cached_property, partial
from pathlib import Path
from typing import Final, NamedTuple

from devflow4qt.cmake import (
    CACHE,
    ConfigureLog,
    Model,
    is_not_found,
    read_cache,
    read_model,
    request_model,
)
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
    kept_cache,
    locked,
    read_record,
    write_record,
)
from devflow4qt.foretell import (
    UNKNOWN_FOLDER,
    foretell,
    presets_in_files,
    tell_unknown_preset,
    tell_unknown_program,
)
from devflow4qt.missing import (
    COMPILERS,
    QtRequest,
    QtSearches,
    missing_compilers,
    qt_searches,
)
from devflow4qt.output import COMMAND, Output, Status, ToolError, shown
from devflow4qt.presets import Preset, ask_preset, list_presets
from devflow4qt.process import Command, Value, Variable, ask, run
from devflow4qt.programs import Program, find_programs
from devflow4qt.project import folder_argument
from devflow4qt.qt import (
    FOLDER_VARIABLES,
    Qt,
    installed_qts,
    names_of_other_qts,
    qts_of_cache,
    qts_of_files,
    real_path,
)
from devflow4qt.qt_choice import (
    OR_NONE,
    Choice,
    KeptQt,
    QtRefusedError,
    check_taken,
    choice_of_options,
    choice_with_preset,
    names_a_qt,
    not_accepted,
)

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
a preset count in every run. The first run installs CMake and Ninja with uv
into ~/.local/share/devflow4qt, or below XDG_DATA_HOME.

The Qt of a new build folder is that of --qt-path, else the one that a preset
or -D names, else the one that CMake finds. The folder keeps it.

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
  {COMMAND} build --qt-path ~/Qt/6.8.3/gcc_64
      build with this Qt in a new build folder
  {COMMAND} build --verbose >build.log 2>&1
      save a complete run, with all that CMake and Ninja print, in build.log
  {COMMAND} build --dry-run
      print the commands of a build in build/dev, and change nothing
"""

# The variables of CMake for the settings of a new folder.
_GENERATOR: Final = "CMAKE_GENERATOR"
_BUILD_PROGRAM: Final = "CMAKE_MAKE_PROGRAM"
_BUILD_TYPE: Final = "CMAKE_BUILD_TYPE"
_RUN_PATH: Final = "CMAKE_INSTALL_RPATH_USE_LINK_PATH"
_NINJA_GENERATOR: Final = "Ninja"
# The one with several configurations that CMake has on every system.
_SEVERAL_GENERATOR: Final = "Ninja Multi-Config"
_CONFIGURATIONS: Final = "CMAKE_CONFIGURATION_TYPES"
# With NEW, `Qt6_ROOT` counts also below `cmake_minimum_required(VERSION 3.12)`.
_POLICY: Final = "CMAKE_POLICY_DEFAULT_CMP0074"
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

    @cached_property
    def qt(self) -> Qt | None:
        """The Qt that the folder keeps, maybe a gone one; None when it can get any."""
        if self.is_new:
            return None
        if self.record and self.record.qt:
            return self.record.qt
        # Plain CMake can also have given one to a folder that had none. A Qt that is not
        # there does not count then: it can be from a preset for another computer.
        is_plain = self.content is Content.PLAIN
        of_cache = qts_of_cache(self.cache)
        return next((qt for qt in of_cache if is_plain or qt.version), None)

    @property
    def is_retry(self) -> bool:
        """Whether a run has failed here, and nobody has changed its cache since."""
        return self.record is not None and self.content in (Content.NEW, Content.TRIED)

    @property
    def defines(self) -> tuple[str, ...]:
        """The `-D` of the failed runs."""
        return self.record.defines if self.record else ()

    @property
    def qt_path(self) -> Path | None:
        """`--qt-path` of the runs before, unless plain CMake has configured since."""
        plain = self.content in (Content.PLAIN, Content.PLAIN_FAILED)
        if plain or self.record is None or not self.record.qt_path:
            return None
        return Path(self.record.qt_path)


class _BuildProgram(NamedTuple):
    """What builds a folder.

    Attributes:
        generator: The generator of CMake; empty when a dry run cannot know it.
        path: The build program as the cache names it; empty without one.
    """

    generator: str
    path: str


class _Configured(NamedTuple):
    """What the rest of a run needs to know after configuring.

    Attributes:
        program: What builds the folder.
        last: The last line of the run, unless building fails.
    """

    program: _BuildProgram
    last: str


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
    parser.add_argument(
        "--qt-path",
        metavar="FOLDER",
        type=folder_argument,
        help="folder of the Qt for a new build folder, such as ~/Qt/6.8.3/gcc_64 "
        "(default: the Qt that a preset or -D names, else the one that CMake finds)",
    )


def build(arguments: argparse.Namespace, project: Path, output: Output) -> str:
    """Configure the project and build it; a dry run only prints how.

    Args:
        arguments: The options of the command.
        project: The folder of the project.
        output: Where the commands and notices go.

    Returns:
        The last line: what was built, or would be, and with which Qt.

    Raises:
        Stopped: A signal has asked the tool to stop.
        ToolError: A setting is wrong, something is missing, or configuring or building
            has failed.
    """
    qt_path = arguments.qt_path and arguments.qt_path.absolute()
    choice = choice_of_options(qt_path, _values(arguments.defines), project)
    programs = find_programs((_CMAKE, _NINJA), project, output)
    cmake, ninja = (str(programs[name].path) for name in (_CMAKE, _NINJA))
    chosen = _choose_build(arguments.preset, project, programs, output)
    if chosen is None:
        return _foretell_preset(arguments, programs, choice, project, output)
    choice = choice_with_preset(choice, chosen.preset, project)
    folder = project / chosen.place
    check_place(folder, project)
    with locked(folder, output) as lock:
        _check_owner(arguments, chosen, project)
        found, choice = _count_failed_runs(
            _look_into(folder, project), choice, arguments.defines, project
        )
        kept = _kept_qt(arguments, chosen, found, choice, project)
        options, program = _configure_options(
            chosen, found, choice, arguments.defines, ninja
        )
        if output.short:
            options.append(_LOG_LEVEL)
        variables = _configure_variables(chosen, found, options, kept or choice)
        command = Command((cmake, *options), project, variables)
        qt = (kept or choice).certain
        if qt:
            output.detail(str(qt))
        if output.dry_run:
            named = choice.expected
            last = foretell(shown(chosen.place), qt, named, output)
            run(command, output)
            if program.generator == _SEVERAL_GENERATOR:
                first = _first_configuration(found, arguments.defines)
                raise _several(chosen, first, command)
            configured = _Configured(program, last)
        else:
            configured = _configure_and_accept(
                arguments,
                chosen,
                found,
                choice,
                kept,
                command=command,
                output=output,
                lock=lock,
            )
        program, place = configured.program, shown(chosen.place)
        if program.path not in ("", ninja):
            output.detail(
                f"build program of {place}: {shown(program.path)} ({program.generator})"
            )
        options = _build_options(chosen.place, arguments.jobs)
        if output.short and _can_be_quiet(program, programs[_NINJA], project, output):
            options += _QUIET
        command = _build_command((cmake, *options), project, chosen.preset)
        building = f"building {place} with CMake"
        if run(command, output, lock=lock, what=building):
            raise _failure(building)
    return configured.last


def _foretell_preset(
    arguments: argparse.Namespace,
    programs: Mapping[str, Program],
    choice: Choice,
    project: Path,
    output: Output,
) -> str:
    """Say what a dry run knows about a preset before CMake is installed.

    Only CMake can say whether this computer has the preset, and which folder.

    Args:
        arguments: The options of the run.
        programs: The programs of the tool.
        choice: What names a Qt in the options.
        project: The folder of the project.
        output: Where the notices go.

    Returns:
        The last line of the run.
    """
    name, cmake = arguments.preset, str(programs[_CMAKE].path)
    options = ["--preset", name, "-B", UNKNOWN_FOLDER]
    options += _define_options(arguments.defines)
    if output.short:
        options.append(_LOG_LEVEL)
    variables = _variables_for_presets(programs[_NINJA].path) | choice.variables
    configuring = Command((cmake, *options), project, variables)
    options = _build_options(Path(UNKNOWN_FOLDER), arguments.jobs)
    tell_unknown_preset(name, configuring, Command((cmake, *options), project), output)
    if output.short:
        tell_unknown_program(output)
    if choice.certain:
        output.detail(str(choice.certain))
    what, named = f"the preset {name!r}", choice.expected
    return foretell(what, choice.certain, named, output)


def _configure_and_accept(
    arguments: argparse.Namespace,
    chosen: _Build,
    found: _Found,
    choice: Choice,
    kept: KeptQt | None,
    *,
    command: Command,
    output: Output,
    lock: int | None,
) -> _Configured:
    """Configure the build folder, and write down that it has the Qt of CMake.

    The arguments and the errors are those of `_configure()`; several configurations are
    refused too.
    """
    model = _configure(
        arguments,
        chosen,
        found,
        choice,
        kept,
        command=command,
        output=output,
        lock=lock,
    )
    if model.several:
        # The folder stays new, so another generator can still be chosen for it.
        raise _several(chosen, model.build_type, command)
    project = command.folder
    folder = project / chosen.place
    qt = next(iter(qts_of_files(model.files)), None)
    kept_path = str(choice.path or found.qt_path or "")
    kept_qt = qt or found.qt  # also when the project was told to do without it
    write_record(folder, Record(project, accepted=True, qt=kept_qt, qt_path=kept_path))
    if (kept or choice).certain is None:
        output.detail(_described_qt(qt, choice))
    if qt and found.is_new and not choice.expected:
        _name_other_qts(
            arguments, found, qt, chosen.place, project=project, output=output
        )
    if chosen.tool_build:
        _report_settings(chosen, model, output)
    path = read_cache(folder).get(_BUILD_PROGRAM, "")
    program = _BuildProgram(model.generator, path)
    return _Configured(program, _success(chosen, model, qt))


def _described_qt(qt: Qt | None, choice: Choice) -> str:
    """Return the detail for the Qt that CMake has taken, with what has named it."""
    if qt is None:
        return "no Qt 6 (CMake has read none)"
    named = (str(name) for name in choice.expected if name.qt.is_same(qt))
    return next(named, f"{qt} (found by CMake)")


def _configure(
    arguments: argparse.Namespace,
    chosen: _Build,
    found: _Found,
    choice: Choice,
    kept: KeptQt | None,
    *,
    command: Command,
    output: Output,
    lock: int | None,
) -> Model:
    """Configure the build folder, and refuse a wrong Qt that CMake has taken.

    Args:
        arguments: The options of the run.
        chosen: What is built.
        found: What is in its folder.
        choice: What names a Qt.
        kept: The Qt that the folder keeps; None when it can still get any.
        command: The command, which starts in the folder of the project.
        output: Where commands and notices go.
        lock: The open build folder with its lock.

    Returns:
        What CMake has generated.

    Raises:
        Stopped: A signal has asked the tool to stop.
        ToolError: Something is missing, the Qt is refused, or configuring has failed.
    """
    project, place = command.folder, shown(chosen.place)
    configuring = f"configuring {place} with CMake"
    folder = project / chosen.place
    is_lost = arguments.defines and not found.is_new
    lost = "the -D of this run were not kept" if is_lost else ""
    is_told = _POLICY in _values([*found.defines, *arguments.defines])
    for_an_old_project = partial(
        _for_an_old_project, arguments, chosen, choice, project
    )
    offer = partial(
        _offer_qts, arguments, chosen, found, project=project, output=output
    )
    with (
        _kept_new(folder, found, project, arguments.defines, choice.path),
        nullcontext() if found.is_new else kept_cache(folder),
    ):
        request_model(folder)
        log = ConfigureLog(folder)
        failed = run(command, output, lock=lock, what=configuring)
        model = None if failed else read_model(folder)
        # The proofs of this run, read before the cache of before can be put back.
        events, cache = log.events(), read_cache(folder)
        searches = qt_searches(events, cache)
        if kept:
            kept.check_taken(model, cache, lost)
        else:
            check_taken(
                choice,
                model,
                cache,
                place=place,
                is_plain=found.content is Content.PLAIN_FAILED,
                lost=lost,
                again=None if is_told else for_an_old_project,
                searches=searches,
                offer=offer,
            )
        no_qt = _no_qt(searches, choice, place, offer=offer, lost=lost if kept else "")
        if kept and no_qt:
            # CMake has forgotten the Qt of the folder, so the cache has to come back.
            raise no_qt
    if model:
        return model
    if languages := missing_compilers(events, cache):
        raise _no_compiler(languages, place)
    if no_qt:
        raise no_qt
    _name_qts(cache, place, output)
    raise _failure(configuring)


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
    if options.qt_path is not None:
        words += ["--qt-path", str(options.qt_path)]
    words += _define_options(options.defines)
    if options.jobs is not None:
        words += ["--jobs", str(options.jobs)]
    if options.verbose:
        words.append("--verbose")
    return shlex.join(words)


def _choose_build(
    name: str, project: Path, programs: Mapping[str, Program], output: Output
) -> _Build | None:
    """Return the preset of the project with this name, or else the build of the tool.

    None when only CMake can say whether there is such a preset, and a dry run has not
    installed it.
    """
    cmake = programs[_CMAKE].path
    variables = _variables_for_presets(programs[_NINJA].path)
    origin = "the default" if name == _DEFAULT_BUILD else "named by --preset"
    is_there = cmake.exists()
    preset = None
    if is_there:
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
        output.detail(f"preset {name!r} in {shown(place)} ({origin})")
        return _Build(place, preset=preset, variables=variables)
    lines = (
        list_presets(cmake, project, variables, output)
        if is_there
        else presets_in_files(name, _BUILD_TYPES, project, output)
    )
    if lines is None:
        return None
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
    place = Path(BUILDS, name)
    output.detail(f"no preset; the build {name} of the tool in {place} ({origin})")
    return _Build(place, _BUILD_TYPES[name], tool_build=name)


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
    another = _way_to_another_folder(chosen)
    match find_owner(folder, project, cache, record):
        case Owner.OURS | Owner.UNUSED:
            return
        case Owner.MOVED:
            command = _remove_and(chosen.place, project, suggest(arguments))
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


def _way_to_another_folder(chosen: _Build) -> str:
    """Return what helps when a build folder must be neither used nor removed."""
    if chosen.preset:
        return f"give the preset {chosen.preset.name!r} another binaryDir"
    return "move that folder away"


def _way_to_build_with(
    arguments: argparse.Namespace,
    chosen: _Build,
    choice: Choice,
    project: Path,
    qt: Qt,
) -> str:
    """Return the way to a build with another Qt than that of the build folder.

    Args:
        arguments: The options of the run.
        chosen: What is built.
        choice: The names of a Qt in this run.
        project: The folder of the project.
        qt: The other Qt.
    """
    command = suggest(arguments)
    if not any(name.qt.is_same(qt) for name in choice.expected):
        if choice_with_preset(Choice((), None), chosen.preset, project).is_direct:
            # Beside it `--qt-path` would be a second name.
            return f"name Qt {qt.version} in the preset {arguments.preset!r}"
        others = _without_names(arguments.defines, project)
        command = suggest(arguments, qt_path=qt.folder, defines=others)
    if line := _remove_and(chosen.place, project, command):
        return (
            f"build anew with Qt {qt.version}, which loses the variables set in the "
            f"folder: {line}"
        )
    return f"{_way_to_another_folder(chosen)} for Qt {qt.version}"


def _kept_qt(
    arguments: argparse.Namespace,
    chosen: _Build,
    found: _Found,
    choice: Choice,
    project: Path,
) -> KeptQt | None:
    """Return the Qt that the build folder keeps, after a look at what names others.

    Args:
        arguments: The options of the run.
        chosen: What is built.
        found: What is in its folder.
        choice: The names of a Qt in this run.
        project: The folder of the project.

    Returns:
        The Qt; None when the folder can still get any.

    Raises:
        ToolError: Only another Qt is named.
    """
    if found.qt is None:
        return None
    kept = KeptQt(
        found.qt,
        choice,
        earlier=found.qt_path,
        place=shown(chosen.place),
        build_with=partial(_way_to_build_with, arguments, chosen, choice, project),
    )
    kept.check_names(found.cache)
    return kept


def _look_into(folder: Path, project: Path) -> _Found:
    cache, record = read_cache(folder), read_record(folder)
    # Beside a cache of this project, a record of another one is left from before the
    # project was moved; nothing of it counts, also not its `-D`.
    if record and real_path(record.project) != real_path(project):
        record = None
    return _Found(find_content(folder, cache, record), cache, record)


def _count_failed_runs(
    found: _Found, choice: Choice, defines: Sequence[str], project: Path
) -> tuple[_Found, Choice]:
    """Let the names of a Qt of the failed runs count when this run has none.

    Args:
        found: What is in the build folder.
        choice: The names of this run.
        defines: The `-D` of this run.
        project: The folder of the project.

    Returns:
        What was found, without the names of the failed runs when this run has its own,
        and the names that count.

    Raises:
        ToolError: A Qt that a failed run was given is gone.
    """
    if choice.expected and found.is_new and found.record:
        # A direct name wins over CMAKE_PREFIX_PATH, so other libraries in it can stay.
        record = _without_qt(found.record, project, prefixes=not choice.is_direct)
        return replace(found, record=record), choice
    if found.is_retry:
        values = _values([*found.defines, *defines])
        choice = choice_of_options(found.qt_path, values, project, " of a failed run")
    return found, choice


def _without_qt(record: Record, project: Path, *, prefixes: bool) -> Record:
    """Return a record without what names a Qt, as `names_a_qt` tells it."""
    others = _without_names(record.defines, project, prefixes=prefixes)
    return replace(record, qt_path="", defines=others)


def _without_names(
    defines: Iterable[str], project: Path, *, prefixes: bool = False
) -> tuple[str, ...]:
    """Return the `-D` that name no Qt, as `names_a_qt` tells it."""
    return tuple(
        define
        for define in defines
        if not names_a_qt(*_parts(define), project, prefixes=prefixes)
    )


def _configure_options(
    chosen: _Build,
    found: _Found,
    choice: Choice,
    defines: Sequence[str],
    ninja: str,
) -> tuple[list[str], _BuildProgram]:
    """Return the options of CMake for configuring.

    Args:
        chosen: What is built.
        found: What is in its folder.
        choice: What names a Qt.
        defines: The `-D` of this run.
        ninja: The Ninja of the tool.

    Returns:
        The options, and what builds the folder with them, as far as it is known before
        CMake has run.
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
    given = {**values, **_values(defines)}
    # `-U` would remove a value that this run gives too.
    options += [
        f"-U{name}"
        for name in _searched_again(found, cache, choice)
        if name not in given
    ]
    there = {**cache, **given}
    program = _build_program(chosen, found, there, ninja)
    options += _settings(chosen, found, there, program)
    return options + _define_options(defines), program


def _build_program(
    chosen: _Build, found: _Found, there: Mapping[str, str], ninja: str
) -> _BuildProgram:
    """Return what builds the folder, as far as it is known before CMake runs.

    Args:
        chosen: What is built.
        found: What is in its folder.
        there: The variables that have a value without the tool.
        ninja: The Ninja of the tool.
    """
    generator, path = there.get(_GENERATOR, ""), there.get(_BUILD_PROGRAM, "")
    if not (generator or found.keeps_settings or chosen.preset):
        generator = _NINJA_GENERATOR
    if generator == _NINJA_GENERATOR and not shutil.which(path):  # none, or gone
        path = ninja
    return _BuildProgram(generator, path)


def _searched_again(
    found: _Found, cache: Mapping[str, str], choice: Choice
) -> list[str]:
    """Return the variables of the cache that CMake has to forget.

    It writes into its log only what differs from the cache, so it has to look again for
    what it has not found. And it would keep the Qt that a failed run of plain CMake has
    found, although another one is named now.

    Args:
        found: What is in the build folder.
        cache: The values of the cache that CMake reads.
        choice: What names a Qt.
    """
    names = [
        name
        for name in (*FOLDER_VARIABLES, *COMPILERS)
        if is_not_found(cache.get(name, ""))
    ]
    if found.content is Content.PLAIN_FAILED and choice.expected:
        names += names_of_other_qts(cache, [name.qt for name in choice.expected])
    return names


def _settings(
    chosen: _Build,
    found: _Found,
    there: Mapping[str, str],
    program: _BuildProgram,
) -> list[str]:
    """Return the options for the settings of the tool that count for this run.

    Args:
        chosen: What is built.
        found: What is in its folder.
        there: The variables that have a value without the tool; an empty one is none.
        program: What has to build the folder.
    """
    options: list[str] = []
    settings: dict[str, str] = {}
    if not found.keeps_settings:
        settings = {_BUILD_TYPE: chosen.build_type, _RUN_PATH: "ON"}
    if program.generator != there.get(_GENERATOR, ""):
        options += ["-G", program.generator]
    if program.path != there.get(_BUILD_PROGRAM, ""):
        options.append(f"-D{_BUILD_PROGRAM}={program.path}")
    return options + [
        f"-D{name}={value}"
        for name, value in settings.items()
        if value and not there.get(name)
    ]


def _configure_variables(
    chosen: _Build, found: _Found, options: Sequence[str], qt: Choice | KeptQt
) -> Mapping[str, Value]:
    """Return the variables that configuring gets besides those of the caller.

    CMake reads those of the sanitizers only for what its cache does not have yet, so a
    folder that is configured as it is does not get them.

    Args:
        chosen: What is built.
        found: What is in its folder.
        options: The options of CMake for configuring.
        qt: The Qt that the folder keeps, or else what names one.
    """
    variables = dict(chosen.variables)
    if chosen.tool_build == _SANITIZED_BUILD and not found.keeps_settings:
        variables |= _sanitizer_variables(options)
    return variables | qt.variables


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


def _build_options(place: Path, jobs: int | None) -> list[str]:
    options = ["--build", str(place)]
    return options if jobs is None else [*options, "-j", str(jobs)]


def _can_be_quiet(
    program: _BuildProgram, ninja: Program, project: Path, output: Output
) -> bool:
    """Whether a build program is a Ninja that has `--quiet`.

    Args:
        program: The build program.
        ninja: The Ninja of the tool, whose version is known without a question.
        project: The folder of the project.
        output: Where a dry run says that it cannot know it; then the answer is no.
    """
    is_ours = program.path == str(ninja.path)
    if not program.generator or (is_ours and not ninja.version):
        tell_unknown_program(output)
        return False
    if program.generator != _NINJA_GENERATOR or not program.path:
        return False
    version = ninja.version
    if not is_ours:
        version = ask(Command((program.path, "--version"), project)).stdout
    # A version begins with two numbers, and can go on with letters.
    numbers = re.findall(r"\d+", version)[:2]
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
    folder: Path,
    found: _Found,
    project: Path,
    defines: Sequence[str],
    qt_path: Path | None,
) -> Generator[None]:
    """Let a new folder stay new, however configuring ends inside.

    The record is there before CMake starts, so a run that is killed leaves a folder that
    belongs to the project. Only a record that is written afterwards accepts the folder.

    Args:
        folder: The build folder.
        found: What was in it; one that is not new keeps its record.
        project: The folder of the project.
        defines: The `-D` of this run.
        qt_path: The `--qt-path` that counts for this run.
    """
    if not found.is_new:
        yield
        return
    tried = Record(
        project,
        accepted=False,
        qt_path=str(qt_path or ""),
        defines=_last_ones([*found.defines, *defines]),
        cache_time=found.record.cache_time if found.record else 0,
    )
    write_record(folder, tried)
    # A cache with variables from plain CMake stays one of plain CMake: the next run must
    # not forget them.
    is_ours = found.content is not Content.PLAIN_FAILED
    try:
        yield
    except QtRefusedError:
        # But neither a refused Qt nor its name may come back.
        tried, is_ours = _without_qt(tried, project, prefixes=True), True
        raise
    finally:
        if is_ours:
            write_record(folder, replace(tried, cache_time=_cache_time(folder)))


def _for_an_old_project(
    arguments: argparse.Namespace, chosen: _Build, choice: Choice, project: Path
) -> str:
    """Return the command of a run by which an old project takes the named Qt too.

    `Qt6_DIR` does not help there: CMake would take the tools, such as `moc`, from
    another Qt.

    Args:
        arguments: The options of the run.
        chosen: What is built.
        choice: What names a Qt, maybe since a failed run.
        project: The folder of the project.
    """
    defines = _last_ones([*arguments.defines, f"{_POLICY}=NEW"])
    if choice_with_preset(Choice((), None), chosen.preset, project).is_direct:
        return suggest(arguments, defines=defines)
    return suggest(
        arguments,
        qt_path=arguments.qt_path or choice.expected[0].qt.folder,
        defines=_without_names(defines, project),
    )


def _name_other_qts(
    arguments: argparse.Namespace,
    found: _Found,
    qt: Qt,
    place: Path,
    *,
    project: Path,
    output: Output,
) -> None:
    """Tell which other Qts are in `~/Qt`, after nobody has named the one that was taken.

    The notice has the command that builds with the newest of them.

    Args:
        arguments: The options of the run.
        found: What was in the build folder.
        qt: The Qt that CMake has taken for it.
        place: The build folder, from the folder of the project.
        project: The folder of the project.
        output: Where the notice goes.
    """
    others = [other for other in installed_qts(Path.home()) if not other.is_same(qt)]
    if not others:
        return
    newest = others[0]
    defines = _last_ones([*found.defines, *arguments.defines])
    command = suggest(arguments, qt_path=newest.folder, defines=defines)
    helps = "a new build folder gets one with --qt-path FOLDER"
    if line := _remove_and(place, project, command):
        helps = f"to build with Qt {newest.version}: {line}"
        if found.content is Content.PLAIN_FAILED:
            helps = f"the variables of plain CMake get lost; {helps}"
    output.notice(
        f"CMake has taken {qt} for {shown(place)}, and ~/Qt also has "
        f"{', '.join(map(str, others))}; {helps}"
    )


def _no_compiler(languages: Sequence[str], place: str) -> ToolError:
    """Return the end of a run in which CMake has found no compiler for languages."""
    package = "g++" if "C++" in languages else "gcc"
    return ToolError(
        f"CMake has found no {' and '.join(languages)} compiler for {place}; "
        f"install one, on Ubuntu with: sudo apt install {package}",
        Status.MISSING,
    )


def _no_qt(
    searches: QtSearches,
    choice: Choice,
    place: str,
    *,
    offer: Callable[[QtRequest], str | None],
    lost: str,
) -> ToolError | None:
    """Return the end of a run in which a required search for Qt 6 has found none.

    Args:
        searches: The searches for Qt 6.
        choice: What names a Qt.
        place: The build folder as a message shows it.
        offer: Prints the commands for the Qts of `~/Qt` that a search accepts.
        lost: What of this run gets lost; empty for nothing.

    Returns:
        None when the run shows no such search.
    """
    request = searches.failed
    if request is None:
        return None
    wanted = f"CMake has found no {request} for {place}"
    if choice.is_direct:
        status, wanted = Status.FAILED, not_accepted(choice, wanted)
        too_old = searches.rules_out(choice.expected[0].qt)
        helps = (offer(request) if too_old else None) or OR_NONE
    else:
        status = Status.MISSING
        helps = offer(request) or (
            f"install {request} and name its folder with --qt-path"
        )
    return ToolError("; ".join(filter(None, (wanted, lost, helps))), status)


def _offer_qts(
    arguments: argparse.Namespace,
    chosen: _Build,
    found: _Found,
    request: QtRequest,
    *,
    project: Path,
    output: Output,
) -> str | None:
    """Print the commands that build with the Qts of `~/Qt` that a search accepts.

    Args:
        arguments: The options of the run.
        chosen: What is built.
        found: What was in the build folder.
        request: What the search accepts.
        project: The folder of the project.
        output: Where the commands go.

    Returns:
        What helps, for the last line; None when no command can help: there is no
        such Qt, or the preset names another one.
    """
    qts = [qt for qt in installed_qts(Path.home()) if request.accepts(qt)]
    of_the_preset = choice_with_preset(Choice((), None), chosen.preset, project)
    if not qts or of_the_preset.is_direct:
        return None
    # A name of -D beside --qt-path would be a second one.
    given = _last_ones([*found.defines, *arguments.defines])
    defines = _without_names(given, project)
    commands = []
    for qt in qts:
        command = suggest(arguments, qt_path=qt.folder, defines=defines)
        if found.qt:
            line = _remove_and(chosen.place, project, command)
            if line is None:
                folders = " or ".join(shown(qt.folder) for qt in qts)
                return f"a new build folder gets one with --qt-path: {folders}"
            command = line
        commands.append(command)
    for command in commands:
        output.command(command)
    return "build with a Qt of ~/Qt by one of the commands above, the newest first"


def _name_qts(cache: Mapping[str, str], place: str, output: Output) -> None:
    """Name the Qt of a failed configuring and the others; a missing module is usual."""
    qt = next((qt for qt in qts_of_cache(cache) if qt.version), None)
    if qt is None:
        return
    text = f"{place} has {qt}"
    others = [other for other in installed_qts(Path.home()) if not other.is_same(qt)]
    if others:
        text += (
            f", and ~/Qt also has {', '.join(map(str, others))}; "
            "--qt-path names one of them for a new build folder"
        )
    output.notice(text)


def _remove_and(place: Path, project: Path, command: str) -> str | None:
    """Return the line that removes a build folder and then runs a command.

    Args:
        place: The build folder, from the folder of the project.
        project: The folder of the project.
        command: What follows, for the folder where the user is.

    Returns:
        The line; None when the tool may not show one that removes this folder.
    """
    if not is_disposable(project / place, project):
        return None
    folder = place if Path.cwd().samefile(project) else project / place
    return f"rm -r {shlex.quote(str(folder))} && {command}"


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


def _values(defines: Iterable[str]) -> dict[str, str]:
    """Return the value of each variable; the last one counts."""
    return dict(map(_parts, defines))


def _define_options(defines: Iterable[str]) -> list[str]:
    return [f"-D{define}" for define in defines]


def _failure(step: str) -> ToolError:
    return ToolError(
        f"{step} failed; correct what is reported above and run the command again"
    )


def _first_configuration(found: _Found, defines: Sequence[str]) -> str:
    """Return the first of several configurations that a dry run finds."""
    values = {**found.cache, **_values(defines)}
    return values.get(_CONFIGURATIONS, "").partition(";")[0] or "Debug"


def _several(chosen: _Build, build_type: str, configuring: Command) -> ToolError:
    """Return the end of a run for a folder with several configurations.

    Args:
        chosen: What is built.
        build_type: The first of them.
        configuring: The command that has configured the folder.
    """
    cmake = configuring.args[0]
    args = (cmake, "--build", str(chosen.place), "--config", build_type)
    command = _build_command(args, configuring.folder, chosen.preset)
    return ToolError(
        f"{shown(chosen.place)} has several configurations, which this command does not "
        "build; choose another preset, or build one of them with CMake: "
        f"{command.text()}",
        Status.WRONG,
    )


def _success(chosen: _Build, model: Model, qt: Qt | None) -> str:
    build_type = model.build_type or "no build type"
    with_qt = f"with {qt}" if qt else "without Qt 6"
    return f"built {shown(chosen.place)} ({build_type}) {with_qt}"
