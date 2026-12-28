"""How CMake is started: the commands that configure and build a folder."""

import re
import shlex
import shutil
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Final, NamedTuple

from devflow4qt.build_choice import GENERATOR, NINJA_GENERATOR, Build, OwnBuild
from devflow4qt.cmake import Model, is_not_found, read_cache
from devflow4qt.defines import define_options, name_and_value, values_of
from devflow4qt.foretell import tell_unknown_program
from devflow4qt.found import Found
from devflow4qt.missing import COMPILERS
from devflow4qt.output import Output, listed, shown
from devflow4qt.process import Command, Value, ask
from devflow4qt.programs import Program
from devflow4qt.qt import FOLDER_VARIABLES, names_of_other_qts
from devflow4qt.qt_choice import Choice, KeptQt
from devflow4qt.sanitizers import gcc_variables, sanitizer_variables

# The variables of CMake for the settings of a new folder, beside `GENERATOR`.
BUILD_TYPE: Final = "CMAKE_BUILD_TYPE"
_BUILD_PROGRAM: Final = "CMAKE_MAKE_PROGRAM"
_RUN_PATH: Final = "CMAKE_INSTALL_RPATH_USE_LINK_PATH"
# The generator with several configurations that CMake has on every system.
_SEVERAL_GENERATOR: Final = "Ninja Multi-Config"
_GENERATORS_OF_NINJA: Final = (NINJA_GENERATOR, _SEVERAL_GENERATOR)
_CONFIGURATIONS: Final = "CMAKE_CONFIGURATION_TYPES"

# What lets CMake and Ninja print less when nobody watches.
LOG_LEVEL: Final = "--log-level=NOTICE"
_QUIET: Final = "--quiet"
_QUIET_NINJA: Final = (1, 11)  # the first version that has --quiet


class BuildProgram(NamedTuple):
    """What builds a folder.

    Attributes:
        generator: The generator of CMake; empty when a dry run cannot know it.
        path: The build program as the cache names it; empty without one.
    """

    generator: str
    path: str


def configure_command(
    cmake: Path,
    ninja: Program,
    chosen: Build,
    found: Found,
    choice: Choice,
    *,
    kept: KeptQt | None,
    defines: Sequence[str],
    fresh: bool,
    short: bool,
) -> tuple[Command, BuildProgram]:
    """Return the command that configures the folder of a build.

    Args:
        cmake: The program CMake.
        ninja: The Ninja of the tool.
        chosen: What is built.
        found: What is in its folder.
        choice: What names a Qt.
        kept: The Qt that the folder keeps; None when it can still get any.
        defines: The `-D` of this run.
        fresh: Whether CMake has to forget what a failed run has left.
        short: Whether CMake has to print little.

    Returns:
        The command, and what builds the folder after it, as far as that is known before
        CMake has run.
    """
    options, program = _configure_options(
        chosen, found, choice, defines, str(ninja.path)
    )
    if fresh:
        options.insert(0, "--fresh")
    if short:
        options.append(LOG_LEVEL)
    variables = _configure_variables(chosen, found, options, kept or choice)
    return Command((str(cmake), *options), chosen.project, variables), program


def build_command(
    cmake: Path,
    chosen: Build,
    jobs: int | None,
    *more: str,
    targets: Sequence[str] = (),
    variables: Mapping[str, Value] = {},
) -> Command:
    """Return a command that builds; `cmake --build` does not know the preset itself.

    Args:
        cmake: The program CMake.
        chosen: What is built.
        jobs: How many jobs may run at the same time; None leaves it to CMake.
        more: The last options.
        targets: The targets to build, which stand before `more`; none is the default
            target.
        variables: The variables that it gets besides those of the preset; they win.
    """
    options = ["--build", str(chosen.place)]
    if jobs is not None:
        options += ["-j", str(jobs)]
    if targets:
        options += ["--target", *targets]
    args = (str(cmake), *options, *more)
    project, preset = chosen.project, chosen.preset
    if preset is None:
        return Command(args, project, variables)
    return Command(args, project, {**preset.changes, **variables}, preset.untold)


def quiet_options(
    program: BuildProgram, ninja: Program, project: Path, output: Output
) -> tuple[str, ...]:
    """Return the options of a build program that prints less when nobody watches.

    Args:
        program: The build program.
        ninja: The Ninja of the tool, whose version is known without a question.
        project: The folder of the project.
        output: How much is shown, and where a dry run says that it cannot know whether
            the program has such an option; then there are none.
    """
    if output.short and _can_be_quiet(program, ninja, project, output):
        return (_QUIET,)
    return ()


def go_on_options(program: BuildProgram, failures: int = 20) -> tuple[str, ...]:
    """Return the options of a build program that goes on after an error, if it is Ninja.

    Args:
        program: The build program.
        failures: How many commands may fail before it ends.
    """
    return ("-k", str(failures)) if program.generator == NINJA_GENERATOR else ()


def tell_unknown_go_on(place: Path, output: Output) -> None:
    """Say that nobody knows yet whether a build will go on after an error.

    Args:
        place: Its folder.
        output: Where the notice goes.
    """
    options = " ".join(go_on_options(BuildProgram(NINJA_GENERATOR, "")))
    output.unknown(
        f"whether the command that builds {shown(place)} has {options} behind --, with "
        "which Ninja goes on after an error"
    )


def configured_program(folder: Path, model: Model) -> BuildProgram:
    """Return what builds a folder that CMake has configured."""
    return BuildProgram(model.generator, read_cache(folder).get(_BUILD_PROGRAM, ""))


def first_configuration(
    program: BuildProgram, chosen: Build, found: Found, defines: Sequence[str]
) -> str | None:
    """Return the first of several configurations that a dry run finds.

    Args:
        program: What is going to build the folder.
        chosen: What is built.
        found: What is in its folder.
        defines: The `-D` of this run.

    Returns:
        Its name; None when the generator is not known to have several ones.
    """
    if program.generator != _SEVERAL_GENERATOR:
        return None
    of_preset = chosen.preset.values if chosen.preset else {}
    values = {**found.cache, **of_preset, **values_of(defines)}
    return values.get(_CONFIGURATIONS, "").partition(";")[0] or "Debug"


def last_options(
    own: OwnBuild | None, program: BuildProgram, defines: Sequence[str]
) -> list[str]:
    """Return the last options of a command that configures.

    What a build of the command sets itself stands behind the `-D` of the run, and wins
    over them and over the preset. A `-D` with another value is left out, because CMake
    refuses to configure with two generators.

    Args:
        own: The build that the command makes for itself; None for one of the user.
        program: What has to build the folder.
        defines: The `-D` of this run.
    """
    overrides = _overrides(own, program)
    pairs = [(define, *name_and_value(define)) for define in defines]
    options = define_options(
        define for define, name, value in pairs if overrides.get(name, value) == value
    )
    for name, value in overrides.items():
        options += ["-G", value] if name == GENERATOR else [f"-D{name}={value}"]
    return [*options, *(own.options if own else ())]


def tell_overridden(
    configuring: Command, defines: Sequence[str], output: Output
) -> list[str]:
    """Name the `-D` of a run that the command replaces with its own values.

    Args:
        configuring: The command that configures the folder.
        defines: The `-D` of this run.
        output: Where the notice goes.

    Returns:
        The others.
    """
    counting = _values_in(configuring)
    lost = [
        name
        for name, value in values_of(defines).items()
        if counting.get(name) != value
    ]
    if lost:
        does, it = ("does", "it itself") if len(lost) == 1 else ("do", "them itself")
        options = listed([shlex.quote(f"-D{name}") for name in lost])
        output.notice(f"{options} {does} not count, because this command sets {it}")
    return [define for define in defines if name_and_value(define)[0] not in lost]


def known_build_type(configuring: Command, chosen: Build, found: Found) -> str | None:
    """Return the build type of a folder, as far as it is known before CMake runs.

    An option wins over the preset, and the preset over the cache. That of the tool is
    among the options when the folder gets it.

    Args:
        configuring: The command that configures the folder.
        chosen: What is built.
        found: What is in its folder.

    Returns:
        The build type; empty when it is certain that nobody has set one, and None for a
        folder with new settings that lack one: the project or the caller can set it.
    """
    of_preset = chosen.preset.values if chosen.preset else {}
    given = {**of_preset, **_values_in(configuring)}
    if BUILD_TYPE in given:
        return given[BUILD_TYPE]
    if found.keeps_settings:
        return found.cache.get(BUILD_TYPE, "")
    # CMake forgets what a failed run of the tool has left, but not that of plain CMake.
    cache = found.cache if found.plain_has_failed else {}
    return cache.get(BUILD_TYPE) or None


def _values_in(configuring: Command) -> dict[str, str]:
    """Return the variables that the options of a command that configures set."""
    return values_of(
        option.removeprefix("-D")
        for option in configuring.args
        if option.startswith("-D")
    )


def _overrides(own: OwnBuild | None, program: BuildProgram) -> dict[str, str]:
    """Return the variables whose values win over the preset and `-D`.

    Args:
        own: The build that the command makes for itself; None for one of the user.
        program: What has to build the folder.
    """
    if own is None:
        return {}
    of_program = {GENERATOR: program.generator, _BUILD_PROGRAM: program.path}
    return {**(of_program if own.generator else {}), **own.overrides}


def _configure_options(
    chosen: Build,
    found: Found,
    choice: Choice,
    defines: Sequence[str],
    ninja: str,
) -> tuple[list[str], BuildProgram]:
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
    if found.is_retry:  # then there is none, or CMake forgets it
        cache = {}
    # No cache has the options of the failed runs, so CMake gets them again.
    defines = found.defines_with(defines)
    given = {**values, **values_of(defines)}
    # `-U` would remove a value that this run gives too.
    options += [
        f"-U{name}"
        for name in _searched_again(found, cache, choice)
        if name not in given
    ]
    there = {**cache, **given}
    program = _build_program(chosen, found, there, ninja)
    there |= _overrides(chosen.own, program)
    options += _settings(chosen, found, there, program)
    return options + last_options(chosen.own, program, defines), program


def _build_program(
    chosen: Build, found: Found, there: Mapping[str, str], ninja: str
) -> BuildProgram:
    """Return what builds the folder, as far as it is known before CMake runs.

    Args:
        chosen: What is built.
        found: What is in its folder.
        there: The variables that have a value without the tool.
        ninja: The Ninja of the tool.
    """
    if chosen.own and chosen.own.generator:
        # Nobody knows the generator of a preset, so its program can be one for make.
        return BuildProgram(chosen.own.generator, ninja)
    generator, path = there.get(GENERATOR, ""), there.get(_BUILD_PROGRAM, "")
    if not (generator or found.keeps_settings or chosen.preset):
        generator = NINJA_GENERATOR
    if generator in _GENERATORS_OF_NINJA and not shutil.which(path):  # none, or gone
        path = ninja
    return BuildProgram(generator, path)


def _searched_again(
    found: Found, cache: Mapping[str, str], choice: Choice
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
    if found.plain_has_failed and choice.expected:
        names += names_of_other_qts(cache, [name.qt for name in choice.expected])
    return names


def _settings(
    chosen: Build,
    found: Found,
    there: Mapping[str, str],
    program: BuildProgram,
) -> list[str]:
    """Return the options for the settings of the tool that count for this run.

    Args:
        chosen: What is built.
        found: What is in its folder.
        there: The variables that have a value without the tool. An empty one is none,
            unless the command makes this build for itself.
        program: What has to build the folder.
    """
    options: list[str] = []
    settings: dict[str, str] = {}
    named = {name for name, value in there.items() if value}
    if not found.keeps_settings:
        settings = {BUILD_TYPE: chosen.build_type, _RUN_PATH: "ON"}
        if own := chosen.filled_by:
            settings |= {BUILD_TYPE: own.build_type, **own.defaults}
            named = set(there)
    if program.generator != there.get(GENERATOR, ""):
        options += ["-G", program.generator]
    if program.path != there.get(_BUILD_PROGRAM, ""):
        options.append(f"-D{_BUILD_PROGRAM}={program.path}")
    return options + [
        f"-D{name}={value}"
        for name, value in settings.items()
        if value and name not in named
    ]


def _configure_variables(
    chosen: Build, found: Found, options: Sequence[str], qt: Choice | KeptQt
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
    if chosen.is_sanitized and not found.keeps_settings:
        variables |= sanitizer_variables(options)
    elif chosen.filled_by and chosen.filled_by.prefers_gcc:
        variables |= gcc_variables(options, chosen.preset)
    return variables | qt.variables


def _can_be_quiet(
    program: BuildProgram, ninja: Program, project: Path, output: Output
) -> bool:
    """Whether a build program is a Ninja that has `--quiet`."""
    is_ours = program.path == str(ninja.path)
    if not program.generator or (is_ours and not ninja.version):
        tell_unknown_program(output)
        return False
    if program.generator != NINJA_GENERATOR or not program.path:
        return False
    version = ninja.version
    if not is_ours:
        if output.dry_run:  # nobody knows what this program does when it starts
            tell_unknown_program(output)
            return False
        version = ask(Command((program.path, "--version"), project)).stdout
    # A version begins with two numbers, and can go on with letters.
    numbers = re.findall(r"\d+", version)[:2]
    return tuple(map(int, numbers)) >= _QUIET_NINJA
