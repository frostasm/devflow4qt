"""The command `build`: configure a project and build it."""

import argparse
from collections.abc import Callable, Mapping, Sequence
from contextlib import suppress
from dataclasses import dataclass, replace
from functools import partial
from pathlib import Path
from typing import Final, NamedTuple

from devflow4qt.build_choice import (
    DEFAULT_BUILD,
    Build,
    OwnBuild,
    choose_build,
    choose_own_build,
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
    BuildProgram,
    build_command,
    configure_command,
    configured_program,
    first_configuration,
    go_on_options,
    known_build_type,
    last_options,
    quiet_options,
    tell_overridden,
    tell_unknown_go_on,
)
from devflow4qt.defines import (
    DEFINE_FORM,
    define_argument,
    values_of,
)
from devflow4qt.folder import check_place, locked
from devflow4qt.foretell import (
    UNKNOWN_FOLDER,
    foretell,
    tell_unknown_own_preset,
    tell_unknown_preset,
    tell_unknown_program,
)
from devflow4qt.found import (
    Content,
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
from devflow4qt.presets import Preset
from devflow4qt.process import Command, Value, run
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
class Plan:
    """What a run knows and has decided before CMake configures.

    Attributes:
        arguments: What an offered command repeats of the run.
        chosen: What is built.
        found: What is in its folder.
        choice: What names a Qt.
        kept: The Qt that the folder keeps; None when it can still get any.
        command: The command that configures.
        program: What builds the folder, as far as it is known before CMake has run.
        cmake: The program CMake.
        ninja: The Ninja of the tool.
    """

    arguments: Arguments
    chosen: Build
    found: Found
    choice: Choice
    kept: KeptQt | None
    command: Command
    program: BuildProgram
    cmake: Program
    ninja: Program


class _Wanted(NamedTuple):
    """Which build a run makes, before a look into its folder.

    Attributes:
        given: What an offered command repeats of the run.
        chosen: What is built.
        choice: What names a Qt.
        cmake: The program CMake.
        ninja: The Ninja of the tool.
    """

    given: Arguments
    chosen: Build
    choice: Choice
    cmake: Program
    ninja: Program


@dataclass(frozen=True)
class Ready:
    """A build folder that is configured, or would be in a dry run.

    Attributes:
        given: What an offered command repeats of the run.
        chosen: What is built.
        cmake: The program CMake.
        lock: The open folder with the lock of the run, that of the build unless the
            command has one for several builds; None without one, as in a dry run.
        building: The command that builds, with all its variables.
        build_type: The build type; empty without one, None when a dry run cannot know it.
        model: What CMake has generated. In a dry run it is from the last configuring,
            and None when the folder is not configured or has no reply of CMake.
        keeps_settings: Whether the folder was configured before this run and keeps its
            settings, as `Found` says it.
        described: The folder for a message, in a real run with its build type and Qt.
        last: The last line that `build` prints.
    """

    given: Arguments
    chosen: Build
    cmake: Program
    lock: int | None
    building: Command
    build_type: str | None
    model: Model | None
    keeps_settings: bool
    described: str
    last: str


class Steps:
    """What a command adds to configuring and building: nothing, unless it overrides it.

    Each method can end the run with a `ToolError`.

    Attributes:
        task: What a real run would do after configuring, as a dry run says it.
        builds: Whether a real run builds `targets()` then, with a command that a dry run
            can tell. Otherwise only the configured folder says what is built.
    """

    task: str = " and then build it"
    builds: bool = True

    def check_cmake(self, cmake: Program) -> None:
        """Look at the program CMake, before anything is said about the build.

        Args:
            cmake: The program; its version can be empty in a dry run.
        """

    def before_configuring(self, chosen: Build) -> None:
        """Prepare the build folder, behind its lock; a dry run leaves this out.

        Args:
            chosen: What is built.
        """

    def variables(self, preset: Preset | None) -> Mapping[str, Value]:
        """Return the variables that the command that builds gets besides its own.

        Args:
            preset: The preset of the project; None without one, and when a dry run does
                not know it yet.
        """
        return {}

    def targets(self, chosen: Build, model: Model | None) -> Sequence[str]:
        """Return the targets to build; none is the default target.

        A dry run calls it too, unless it does not know the folder. It can have no model.

        Args:
            chosen: What is built.
            model: What CMake has generated.
        """
        return ()

    def before_building(self, ready: Ready) -> None:
        """Look at the configured folder; a dry run leaves this out."""

    def building_failed(self, ready: Ready) -> None:
        """Say what helps after an error of the build, which then ends the run."""

    def after_building(self, ready: Ready) -> str:
        """Do the rest, still behind the lock, and return the last line.

        A dry run calls it too, unless it does not know the folder.
        """
        return ready.last

    def foretell(self, building: Command, build_type: str | None) -> Sequence[Command]:
        """Return the commands after the build, for a dry run without the folder.

        Args:
            building: The command that builds. Its folder is `UNKNOWN_FOLDER`, unless
                the command makes this build for itself.
            build_type: The build type of the options; None when they have none.
        """
        return ()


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
        "has none yet, and then keeps it "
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
    return make(arguments, project, output, Steps())


def make(
    arguments: argparse.Namespace, project: Path, output: Output, steps: Steps
) -> str:
    """Configure a project and build it, with what a command adds to it.

    Args:
        arguments: The options of the command, among them all of `build`.
        project: The folder of the project.
        output: Where the commands and notices go.
        steps: What the command adds.

    Returns:
        The last line of the run.

    Raises:
        Stopped: A signal has asked the tool to stop.
        ToolError: As for `build()`, or a step has ended the run.
    """
    wanted = _choose(Arguments.of(arguments), project, output, steps)
    if isinstance(wanted, str):
        return wanted
    with locked(wanted.chosen.folder, output) as lock:
        found = look_into(wanted.given, wanted.chosen, wanted.choice)
        return carry_out(_plan(wanted, found, output), lock, output, steps)


def plan_new(
    given: Arguments,
    own: OwnBuild,
    project: Path,
    output: Output,
    steps: Steps,
    *,
    qt_of_dev: Callable[[], Choice | None],
    programs: Mapping[str, Program] | None = None,
) -> Plan | None:
    """Plan a build in a new folder, which this neither changes nor looks into.

    Args:
        given: What an offered command repeats of the run; it has no preset.
        own: Which build it is.
        project: The folder of the project.
        output: Where the commands and notices go.
        steps: What the command adds.
        qt_of_dev: Returns the Qt of the build `dev`. It is asked only when neither
            `--qt-path` nor `-D` nor the preset names one. The project need not take it.
        programs: CMake and Ninja, as `find_programs()` returns them; None to look for
            them here.

    Returns:
        The plan for `carry_out()`. None in a dry run that has no CMake to ask about a
        preset; what is known then has been said.

    Raises:
        Stopped: A signal has asked the tool to stop.
        ToolError: As for `make()` before it configures.
    """
    wanted = _choose(given, project, output, steps, own=own, programs=programs)
    if isinstance(wanted, str):
        return None
    if not wanted.choice.expected and (of_dev := qt_of_dev()):
        wanted = wanted._replace(choice=replace(of_dev, is_optional=True))
    plan = _plan(wanted, Found(Content.NEW, {}, None), output)
    _refuse_several(plan)
    return plan


@dataclass(frozen=True)
class Configured:
    """A build folder that a real run has configured.

    Attributes:
        plan: What was decided before.
        model: What CMake has generated.
        program: What builds the folder.
        described: The folder with its build type and its Qt, for a message.
        lock: The open folder with the lock behind which this runs; None without one.
    """

    plan: Plan
    model: Model
    program: BuildProgram
    described: str
    lock: int | None


def configure(plan: Plan, lock: int | None, output: Output) -> Configured:
    """Configure a build as planned, in a real run.

    Args:
        plan: What the run has decided. Its folder has to be there.
        lock: The open folder with the lock behind which this runs; None without one.
        output: Where the command and notices go.

    Raises:
        Stopped: A signal has asked the tool to stop.
        ToolError: Something is missing, or configuring has failed.
    """
    model = _configure(plan, output, lock)
    described = _accept(plan, model, output)
    program = configured_program(plan.chosen.folder, model)
    return Configured(plan, model, program, described, lock)


def build_targets(
    configured: Configured, targets: Sequence[str], output: Output
) -> None:
    """Build some targets of a folder, for a command that needs only a part of it.

    Args:
        configured: What `configure()` has returned.
        targets: Their names. With Ninja a file that a command makes is one too, with its
            path from the build folder. Without a target nothing starts.
        output: Where the command and details go.

    Raises:
        Stopped: A signal has asked the tool to stop.
        ToolError: Building has failed.
    """
    if not targets:
        return
    plan = configured.plan
    building = _building(plan, configured.program, {}, output, targets=targets)
    what = f"building {shown(plan.chosen.place)} with CMake"
    if run(building, output, lock=configured.lock, what=what):
        raise _failure(what, plan.chosen)


def carry_out(plan: Plan, lock: int | None, output: Output, steps: Steps) -> str:
    """Configure and build as planned; a dry run only prints how.

    Args:
        plan: What the run has decided. In a real run its folder has to be there.
        lock: The open folder with the lock behind which this runs; None without one, as
            in a dry run.
        output: Where the commands and notices go.
        steps: What the command adds.

    Returns:
        The last line of the steps.

    Raises:
        Stopped: A signal has asked the tool to stop.
        ToolError: Something is missing, configuring or building has failed, or a step
            has ended the run.
    """
    chosen, found, program = plan.chosen, plan.found, plan.program
    if output.dry_run:
        last = _foretell_folder(plan, steps.task, output)
        model = _last_model(chosen, found)
        build_type = known_build_type(plan.command, chosen, found)
        described = shown(chosen.place)
    else:
        steps.before_configuring(chosen)
        configured = configure(plan, lock, output)
        model, program = configured.model, configured.program
        described = configured.described
        last = f"built {described}"
        build_type = model.build_type
    targets = steps.targets(chosen, model)
    more = steps.variables(chosen.preset)
    building = _building(plan, program, more, output, targets=targets)
    ready = Ready(
        given=plan.arguments,
        chosen=chosen,
        cmake=plan.cmake,
        lock=lock,
        building=building,
        build_type=build_type,
        model=model,
        keeps_settings=found.keeps_settings,
        described=described,
        last=last,
    )
    if not output.dry_run:
        steps.before_building(ready)
    what = f"building {shown(chosen.place)} with CMake"
    if run(building, output, lock=lock, what=what):
        steps.building_failed(ready)
        raise _failure(what, chosen)
    return steps.after_building(ready)


def _choose(
    given: Arguments,
    project: Path,
    output: Output,
    steps: Steps,
    *,
    own: OwnBuild | None = None,
    programs: Mapping[str, Program] | None = None,
) -> _Wanted | str:
    """Return which build a run makes, with its programs and what names its Qt.

    Args:
        given: The arguments of the run.
        project: The folder of the project.
        output: Where the commands and notices go.
        steps: What the command adds.
        own: The build that the command makes for itself; None for that of `--preset`.
        programs: CMake and Ninja; None to look for them.

    Returns:
        The build, or the last line of a dry run that has no CMake to ask about it.
    """
    qt_path = given.qt_path and given.qt_path.absolute()
    values = values_of(given.defines)
    choice = choice_of_options(qt_path, values, project)
    programs = programs or find_programs((_CMAKE, _NINJA), project, output)
    cmake, ninja = programs[_CMAKE], programs[_NINJA]
    steps.check_cmake(cmake)
    if own:
        chosen = choose_own_build(own, project, cmake.path, ninja.path, output)
    else:
        chosen = choose_build(given.preset, project, cmake.path, ninja.path, output)
    if chosen is None:
        return _foretell_preset(
            given,
            cmake.path,
            ninja,
            choice,
            steps,
            own=own,
            project=project,
            output=output,
        )
    choice = choice_with_preset(choice, chosen.preset, values, project)
    check_place(chosen.folder, project, is_own=own is not None)
    return _Wanted(given, chosen, choice, cmake, ninja)


def _plan(wanted: _Wanted, found: Found, output: Output) -> Plan:
    """Decide how the folder of a build is configured, and say what the user should know.

    Args:
        wanted: Which build it is.
        found: What is in its folder.
        output: Where the notices go.
    """
    given, chosen, choice, cmake, ninja = wanted
    defines = given.defines
    found, choice = count_failed_runs(found, choice, defines, chosen)
    tell_failed_runs(found, defines, output)
    fresh = check_retry(given, chosen, found, cmake)
    kept = kept_qt(given, chosen, found, choice)
    command, program = configure_command(
        cmake.path,
        ninja,
        chosen,
        found,
        choice,
        kept=kept,
        defines=defines,
        fresh=fresh,
        short=output.short,
    )
    tell_values_for_one_run(chosen, tell_overridden(command, defines, output), output)
    if qt := (kept or choice).certain:
        output.detail(str(qt))
    return Plan(
        arguments=given,
        chosen=chosen,
        found=found,
        choice=choice,
        kept=kept,
        command=command,
        program=program,
        cmake=cmake,
        ninja=ninja,
    )


def _foretell_preset(
    given: Arguments,
    cmake: Path,
    ninja: Program,
    choice: Choice,
    steps: Steps,
    *,
    own: OwnBuild | None,
    project: Path,
    output: Output,
) -> str:
    """Say what a dry run knows about a preset before CMake is installed.

    Only CMake can say whether this computer has the preset, and which folder. That of a
    build of the command is known.

    Args:
        given: The arguments of the run.
        cmake: Where CMake will be.
        ninja: The Ninja of the tool.
        choice: What names a Qt in the options.
        steps: What the command adds.
        own: The build that the command makes for itself; None for that of `--preset`.
        project: The folder of the project.
        output: Where the notices go.

    Returns:
        The last line of the run.
    """
    name = own.name if own else given.preset
    place = own.place if own else Path(UNKNOWN_FOLDER)
    options = ["--preset", name, "-B", str(place)]
    # Whatever the preset says, a generator of the command itself takes this Ninja.
    program = BuildProgram(own.generator if own else "", str(ninja.path))
    options += last_options(own, program, given.defines)
    if output.short:
        options.append(LOG_LEVEL)
    variables = variables_for_presets(ninja.path) | choice.variables
    configuring = Command((str(cmake), *options), project, variables)
    tell_overridden(configuring, given.defines, output)
    commands = [configuring]
    if steps.builds:
        more = steps.variables(None)
        chosen = Build(project, place)
        building = build_command(cmake, chosen, given.jobs, variables=more)
        build_type = values_of(given.defines).get(BUILD_TYPE)
        commands += [building, *steps.foretell(building, build_type)]
    if own:
        tell_unknown_own_preset(name, commands, output)
        if steps.builds:
            tell_unknown_go_on(place, output)
    else:
        tell_unknown_preset(name, commands, output)
    if output.short and steps.builds:
        tell_unknown_program(output)
    if choice.certain:
        output.detail(str(choice.certain))
    what = str(place) if own else f"the preset {name!r}"
    return foretell(what, choice.certain, choice.expected, steps.task, output)


def _foretell_folder(plan: Plan, task: str, output: Output) -> str:
    """Print how the build folder would be configured, and say what is not known.

    Args:
        plan: What the run knows, with the command.
        task: What a real run would do after configuring.
        output: Where the command and the notices go.

    Returns:
        The last line of the run.

    Raises:
        ToolError: The folder would have several configurations.
    """
    chosen, choice = plan.chosen, plan.choice
    qt = (plan.kept or choice).certain
    last = foretell(shown(chosen.place), qt, choice.expected, task, output)
    run(plan.command, output)
    _refuse_several(plan)
    return last


def _refuse_several(plan: Plan) -> None:
    """Refuse a folder that is going to have several configurations, if that is known."""
    chosen, defines = plan.chosen, plan.arguments.defines
    if first := first_configuration(plan.program, chosen, plan.found, defines):
        raise _several(chosen, first, plan.command)


def _last_model(chosen: Build, found: Found) -> Model | None:
    """Return what CMake has generated for a folder that is configured already.

    None when the next run configures it with the settings of a new one, and when CMake
    was not asked or its reply is broken: a dry run goes on without it.
    """
    if not found.keeps_settings:
        return None
    # The last three are for JSON in another form than that of CMake.
    with suppress(ToolError, LookupError, TypeError, AttributeError):
        return read_model(chosen.folder)
    return None


def _configure(plan: Plan, output: Output, lock: int | None) -> Model:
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
    raise _failure(configuring, chosen)


def _accept(plan: Plan, model: Model, output: Output) -> str:
    """Accept the build folder with the Qt of CMake, and say what the user should know.

    Args:
        plan: What the run has known before CMake has configured.
        model: What CMake has generated.
        output: Where the notices go.

    Returns:
        The folder with its build type and its Qt, for the last line.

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
    if qt and found.is_new and not choice.expected and not chosen.own:
        name_other_qts(plan.arguments, chosen, found, qt, output)
    if chosen.tool_build:
        _report_build_type(chosen, model, output)
    if chosen.tool_build and not chosen.own:
        report_lacking_checks(chosen, model, output)
    return _described(chosen, model, qt)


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


def _building(
    plan: Plan,
    program: BuildProgram,
    more: Mapping[str, Value],
    output: Output,
    *,
    targets: Sequence[str],
) -> Command:
    """Return the command that builds the folder of a run.

    Args:
        plan: What the run has known before CMake configures.
        program: What builds the folder.
        more: The variables that the command adds.
        output: Where the details go, and what a dry run cannot know.
        targets: The targets to build; none is the default target.
    """
    chosen, ninja = plan.chosen, plan.ninja
    if program.path not in ("", str(ninja.path)):
        output.detail(
            f"build program of {shown(chosen.place)}: {shown(program.path)} "
            f"({program.generator})"
        )
    options = quiet_options(program, ninja, chosen.project, output)
    if chosen.own:
        options += go_on_options(program)
        if not program.generator:
            tell_unknown_go_on(chosen.place, output)
    if options:
        options = ("--", *options)
    jobs = plan.arguments.jobs
    return build_command(
        plan.cmake.path, chosen, jobs, *options, targets=targets, variables=more
    )


def _failure(step: str, chosen: Build) -> ToolError:
    helps = "correct what is reported above"
    if not chosen.own:  # a command that brings a build along says itself what to run
        helps += " and run the command again"
    return ToolError(f"{step} failed; {helps}")


def _several(chosen: Build, build_type: str, configuring: Command) -> ToolError:
    """Return the end of a run for a folder with several configurations.

    Args:
        chosen: What is built.
        build_type: The first of them.
        configuring: The command that has configured the folder.
    """
    problem = (
        f"{shown(chosen.place)} has several configurations, which this command does not "
        "build"
    )
    if chosen.own:
        helps = "choose a generator with only one, such as Ninja"
        return ToolError(f"{problem}; {helps}", Status.WRONG)
    cmake = Path(configuring.args[0])
    command = build_command(cmake, chosen, None, "--config", build_type)
    return ToolError(
        f"{problem}; choose another preset, or build one of them with CMake: "
        f"{command.text()}",
        Status.WRONG,
    )


def _described(chosen: Build, model: Model, qt: Qt | None) -> str:
    build_type = model.build_type or "no build type"
    with_qt = f"with {qt}" if qt else "without Qt 6"
    return f"{shown(chosen.place)} ({build_type}) {with_qt}"
