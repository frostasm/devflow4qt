"""The command `build`: configure a project and build it."""

import argparse
from dataclasses import dataclass
from functools import partial
from pathlib import Path
from typing import Final

from devflow4qt.build_choice import (
    DEFAULT_BUILD,
    Build,
    choose_build,
    tell_values_for_one_run,
    variables_for_presets,
)
from devflow4qt.cmake import (
    ConfigureLog,
    Model,
    read_cache,
    read_model,
    request_model,
)
from devflow4qt.cmake_commands import (
    BUILD_TYPE,
    LOG_LEVEL,
    build_command,
    configure_command,
    configured_program,
    first_configuration,
    quiet_options,
)
from devflow4qt.defines import (
    DEFINE_FORM,
    define_argument,
    define_options,
    values_of,
)
from devflow4qt.folder import check_place, locked
from devflow4qt.foretell import (
    UNKNOWN_FOLDER,
    foretell,
    tell_unknown_preset,
    tell_unknown_program,
)
from devflow4qt.found import (
    Found,
    accept_folder,
    check_retry,
    count_failed_runs,
    keep_without_cache,
    kept_folder,
    look_into,
    tell_failed_runs,
)
from devflow4qt.missing import missing_compilers, no_compiler, qt_searches
from devflow4qt.output import COMMAND, Output, Status, ToolError, shown
from devflow4qt.process import Command, run
from devflow4qt.programs import Program, find_programs
from devflow4qt.project import folder_argument
from devflow4qt.qt import Qt, qts_of_files
from devflow4qt.qt_choice import (
    Choice,
    KeptQt,
    check_taken,
    choice_of_options,
    choice_with_preset,
    no_qt_found,
    variable_of_the_caller,
)
from devflow4qt.qt_ways import (
    for_an_old_project,
    kept_qt,
    name_other_qts,
    name_qts,
    offer_qts,
    with_path,
)
from devflow4qt.sanitizers import report_lacking_checks
from devflow4qt.suggest import Arguments

SUMMARY: Final = "configure the project and build it"

_CMAKE: Final = "cmake"
_NINJA: Final = "ninja"

# The help of the command, beside its options.
DESCRIPTION: Final = """\
Configure a Qt 6 project with CMake and build it with Ninja.

It builds the project of the current folder, or of a folder above it, in the
folder build/NAME of the project, or in the binaryDir of its preset NAME. It
configures in every run and prints each command that it starts, so plain CMake
can work in the same folder. A build folder that is already there keeps its
settings, also one that plain CMake has made; a preset sets its own values
again in every run. The first run installs CMake and Ninja with uv into
~/.local/share/devflow4qt, or below XDG_DATA_HOME.

Each build folder has a Qt of its own. A new one gets that of --qt-path, else
the one that a preset or -D names, else the one that CMake finds, which can be
an older one of the system. The folder keeps it: for another Qt it has to be
removed first, and the output then has the command for it.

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
      set a variable of CMake; later builds in build/dev keep the value
  {COMMAND} build --qt-path ~/Qt/6.8.3/gcc_64
      build with this Qt in a new build folder
  {COMMAND} build --verbose >build.log 2>&1
      save all that a run prints, with the reasons of its choices, in build.log
  {COMMAND} build --dry-run
      print the commands for build/dev as it is now, and change nothing
"""


@dataclass(frozen=True)
class _Plan:
    """What a run knows and has decided before CMake configures.

    Attributes:
        arguments: What an offered command repeats of the run.
        chosen: What is built.
        found: What is in its folder.
        choice: What names a Qt.
        kept: The Qt that the folder keeps; None when it can still get any.
        command: The command that configures.
    """

    arguments: Arguments
    chosen: Build
    found: Found
    choice: Choice
    kept: KeptQt | None
    command: Command


def add_arguments(parser: argparse.ArgumentParser) -> None:
    """Add the options that only this command has."""
    parser.add_argument(
        "--preset",
        metavar="NAME",
        default=DEFAULT_BUILD,
        help="the build to make: a preset for configuring of the project, or else "
        "dev (a Debug build), release (a Release build) or asan (a Debug build that "
        "finds memory errors, leaks and undefined behavior) (default: %(default)s)",
    )
    parser.add_argument(
        "-D",
        dest="defines",
        metavar=DEFINE_FORM,
        action="append",
        type=define_argument,
        default=[],
        help="set a variable of CMake; later builds in the folder keep the value, "
        "unless a preset sets its own; can be given several times (default: none)",
    )
    parser.add_argument(
        "--qt-path",
        metavar="FOLDER",
        type=folder_argument,
        help="folder of the Qt, such as ~/Qt/6.8.3/gcc_64, for a build folder that "
        "has none yet "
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
    given = Arguments.of(arguments)
    defines: list[str] = arguments.defines
    qt_path = arguments.qt_path and arguments.qt_path.absolute()
    values = values_of(defines)
    choice = choice_of_options(qt_path, values, project)
    programs = find_programs((_CMAKE, _NINJA), project, output)
    cmake, ninja = programs[_CMAKE].path, programs[_NINJA]
    chosen = choose_build(arguments.preset, project, cmake, ninja.path, output)
    if chosen is None:
        return _foretell_preset(
            arguments, cmake, ninja, choice, project=project, output=output
        )
    choice = choice_with_preset(choice, chosen.preset, values, project)
    check_place(chosen.folder, project)
    with locked(chosen.folder, output) as lock:
        found, choice = count_failed_runs(
            look_into(given, chosen, choice), choice, defines, chosen
        )
        tell_failed_runs(found, defines, output)
        fresh = check_retry(given, chosen, found, programs[_CMAKE])
        kept = kept_qt(given, chosen, found, choice)
        tell_values_for_one_run(chosen, defines, output)
        command, program = configure_command(
            cmake,
            ninja,
            chosen,
            found,
            choice,
            kept=kept,
            defines=defines,
            fresh=fresh,
            short=output.short,
        )
        qt = (kept or choice).certain
        if qt:
            output.detail(str(qt))
        if output.dry_run:
            last = foretell(shown(chosen.place), qt, choice.expected, output)
            run(command, output)
            if first := first_configuration(program, chosen, found, defines):
                raise _several(chosen, first, command)
        else:
            plan = _Plan(given, chosen, found, choice, kept, command)
            model = _configure(plan, output, lock)
            last = _accept(plan, model, output)
            program = configured_program(chosen.folder, model)
        place = shown(chosen.place)
        if program.path not in ("", str(ninja.path)):
            output.detail(
                f"build program of {place}: {shown(program.path)} ({program.generator})"
            )
        quiet = quiet_options(program, ninja, project, output)
        command = build_command(cmake, chosen, arguments.jobs, *quiet)
        building = f"building {place} with CMake"
        if run(command, output, lock=lock, what=building):
            raise _failure(building)
    return last


def _foretell_preset(
    arguments: argparse.Namespace,
    cmake: Path,
    ninja: Program,
    choice: Choice,
    *,
    project: Path,
    output: Output,
) -> str:
    """Say what a dry run knows about a preset before CMake is installed.

    Only CMake can say whether this computer has the preset, and which folder.

    Args:
        arguments: The options of the run.
        cmake: Where CMake will be.
        ninja: The Ninja of the tool.
        choice: What names a Qt in the options.
        project: The folder of the project.
        output: Where the notices go.

    Returns:
        The last line of the run.
    """
    name = arguments.preset
    options = ["--preset", name, "-B", UNKNOWN_FOLDER]
    options += define_options(arguments.defines)
    if output.short:
        options.append(LOG_LEVEL)
    variables = variables_for_presets(ninja.path) | choice.variables
    configuring = Command((str(cmake), *options), project, variables)
    unknown = Build(project, Path(UNKNOWN_FOLDER))
    building = build_command(cmake, unknown, arguments.jobs)
    tell_unknown_preset(name, configuring, building, output)
    if output.short:
        tell_unknown_program(output)
    if choice.certain:
        output.detail(str(choice.certain))
    what, named = f"the preset {name!r}", choice.expected
    return foretell(what, choice.certain, named, output)


def _configure(plan: _Plan, output: Output, lock: int | None) -> Model:
    """Configure the build folder, and refuse a wrong Qt that CMake has taken.

    Args:
        plan: What the run knows, with the command.
        output: Where commands and notices go.
        lock: The open build folder with its lock.

    Returns:
        What CMake has generated.

    Raises:
        Stopped: A signal has asked the tool to stop.
        ToolError: Something is missing, the Qt is refused, or configuring has failed.
    """
    arguments, chosen, found = plan.arguments, plan.chosen, plan.found
    choice, kept = plan.choice, plan.kept
    folder, place = chosen.folder, shown(chosen.place)
    configuring = f"configuring {place} with CMake"
    # After a refusal, only a new folder that is one of the tool keeps them.
    is_lost = arguments.defines and (not found.is_new or found.plain_has_failed)
    lost = "the -D of this run were not kept" if is_lost else ""
    offer = partial(offer_qts, arguments, chosen, found, output=output)
    with kept_folder(chosen, found, arguments.defines, choice.path):
        request_model(folder)
        log = ConfigureLog(folder)
        failed = run(plan.command, output, lock=lock, what=configuring)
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
                lost=lost,
                variable=partial(
                    variable_of_the_caller,
                    preset=chosen.preset,
                    project=chosen.project,
                ),
                with_path=partial(with_path, arguments, chosen, found),
                again=partial(for_an_old_project, arguments, chosen, found, choice),
                searches=searches,
                offer=offer,
            )
        no_qt = no_qt_found(
            choice, searches, place=place, lost=lost if kept else "", offer=offer
        )
        if kept and no_qt:
            # CMake has forgotten the Qt of the folder, so the cache has to come back.
            raise no_qt
    if model:
        return model
    keep_without_cache(chosen, found)
    if languages := missing_compilers(events, cache):
        raise no_compiler(languages, place)
    if no_qt:
        raise no_qt
    name_qts(cache, place, output)
    raise _failure(configuring)


def _accept(plan: _Plan, model: Model, output: Output) -> str:
    """Accept the build folder with the Qt of CMake, and say what the user should know.

    Args:
        plan: What the run has known before CMake has configured.
        model: What CMake has generated.
        output: Where the notices go.

    Returns:
        The last line of the run, unless building fails.

    Raises:
        ToolError: The folder has several configurations, or cannot be written.
    """
    chosen, found, choice = plan.chosen, plan.found, plan.choice
    if model.several:
        # The folder stays new, so another generator can still be chosen for it.
        raise _several(chosen, model.build_type, plan.command)
    qt = next(iter(qts_of_files(model.files)), None)
    accept_folder(chosen, found, qt, choice.path)
    if (plan.kept or choice).certain is None:
        output.detail(_described_qt(qt, choice))
    if qt and found.is_new and not choice.expected:
        name_other_qts(plan.arguments, chosen, found, qt, output)
    if chosen.tool_build:
        _report_build_type(chosen, model, output)
        report_lacking_checks(chosen, model, output)
    return _success(chosen, model, qt)


def _described_qt(qt: Qt | None, choice: Choice) -> str:
    """Return the detail for the Qt that CMake has taken, with what has named it."""
    if qt is None:
        return "no Qt 6 (CMake has read none)"
    named = (str(name) for name in choice.expected if name.qt.is_same(qt))
    return next(named, f"{qt} (found by CMake)")


def _report_build_type(chosen: Build, model: Model, output: Output) -> None:
    """Say when a build of the tool has another build type than its name says."""
    place, wanted = shown(chosen.place), chosen.build_type
    # CMake takes a build type in any case of letters.
    if model.build_type.casefold() != wanted.casefold():
        found = "has no build type"
        if model.build_type:
            found = f"is a {model.build_type} build"
        output.notice(
            f"{place} {found}, but {chosen.tool_build} is a {wanted} build; "
            f"-D{BUILD_TYPE}={wanted} sets it, unless the project sets its own"
        )


def _failure(step: str) -> ToolError:
    return ToolError(
        f"{step} failed; correct what is reported above and run the command again"
    )


def _several(chosen: Build, build_type: str, configuring: Command) -> ToolError:
    """Return the end of a run for a folder with several configurations.

    Args:
        chosen: What is built.
        build_type: The first of them.
        configuring: The command that has configured the folder.
    """
    cmake = Path(configuring.args[0])
    command = build_command(cmake, chosen, None, "--config", build_type)
    return ToolError(
        f"{shown(chosen.place)} has several configurations, which this command does not "
        "build; choose another preset, or build one of them with CMake: "
        f"{command.text()}",
        Status.WRONG,
    )


def _success(chosen: Build, model: Model, qt: Qt | None) -> str:
    build_type = model.build_type or "no build type"
    with_qt = f"with {qt}" if qt else "without Qt 6"
    return f"built {shown(chosen.place)} ({build_type}) {with_qt}"
